#!/usr/bin/env python3
"""Hyperliquid 主市场(BTC/ETH/SOL/HYPE... 默认 dex)大户持仓采集 + 强平确认 + 大额成交.
- 地址池: 只读 hl.db.addrs(排行榜 + collector 积累) + 本进程 WS 大额成交发现的地址 -> whale.db.m_state
- 查询: 走 Hyperliquid WebSocket 'post' 通道发 info 请求(与 REST 1200 权重/分钟/IP 的预算是否共享官方未明说;
  实测 450 个并发 post 未触发 collector 的 REST 429) -> 本进程保守限速 RATE 次/分钟, 并发<=40, 监测 429/超时自动降速.
- 强平: 持仓消失/大幅减少且此前清算价贴近现价 -> 用 userFillsByTime 查带 liquidation 字段的成交, 仅确认过的才写入 hl_liq(status=confirmed)
- 数据断线/过期: 心跳写 hb 表(status stale/down), 过期时不写覆盖率快照
只读公开接口, 无任何交易密钥."""
import asyncio, json, time, os, collections, random
import websockets, sys
import wcommon as W
sys.path.insert(0, "/workspace/whale-bot/lib"); import hlrate as H   # 2026-10-29: 跨进程共享 HL 限速器(ws 通道记账 + 全局 429 冷却)

COMP = "hlmain"
WS = "wss://api.hyperliquid.xyz/ws"
RATE = float(os.environ.get("HLMAIN_RATE", 450))        # 次/分钟 (WS post)
MAX_INFLIGHT = 40
BIG_USD = {"BTC": 300_000, "ETH": 300_000}; BIG_DEFAULT = 100_000
BIG_COINS_N = 12
MON = {"BTC", "ETH", "HYPE", "ZEC"}   # 2026-10-29: 监控标的(主市场). 轮询间隔只按这些币的持仓名义算; 大额成交只订阅这些币
CLAIM_CAP = 20.0                      # 迟到倍数封顶(见 claim)
LIQ_NEAR = 0.05          # 清算价距现价 <=5% 才触发强平核查
CTX = {}; CTX_TS = [0]
# r3 (10-29): box 会被宿主整机挂起(冻结)数十分钟, 恢复后 WS 半开、各 sleep 按单调时钟续睡 -> 标记价/覆盖率过期.
# 用墙钟-单调时钟差检测恢复, 恢复后立即断开重连 WS、立刻刷新 ctx 和覆盖率.
COV_EVERY_S = 120          # 覆盖率快照间隔(原 300s; 300s+15s tick 会让年龄超过 300s)
CTX_WAKE = None            # asyncio.Event, 恢复时唤醒 ctx_loop
COV_NOW = [False]          # 恢复后 ctx 刷新成功 -> 立刻算一次覆盖率
TRADES_WS = [None]
stats = collections.Counter()
conn = None

def interval_ms(val):
    if val >= 5_000_000: return 60_000
    if val >= 1_000_000: return 120_000
    if val >= 200_000: return 300_000
    if val >= 20_000: return 900_000
    return 3_600_000

class WSPost:
    def __init__(self): self.ws = None; self.pend = {}; self.nid = 0; self.up = asyncio.Event(); self.last_msg = 0
    async def run(self):
        back = 1
        while True:
            try:
                async with websockets.connect(WS, ping_interval=20, max_size=2**25, open_timeout=15) as ws:
                    self.ws = ws; self.up.set(); back = 1; W.log(COMP, "WS post 已连接")
                    async def _ping(w=ws):
                        while True:
                            await asyncio.sleep(25)
                            try: await w.send('{"method":"ping"}')
                            except Exception: return
                    pt = asyncio.create_task(_ping())
                    async for m in ws:
                        self.last_msg = time.time()
                        try: d = json.loads(m)
                        except Exception: continue
                        if d.get("channel") == "post":
                            x = d["data"]; f = self.pend.pop(x["id"], None)
                            if f and not f.done():
                                r = x["response"]
                                if r.get("type") == "info": f.set_result(r["payload"]["data"])
                                else: f.set_exception(RuntimeError("post err " + str(r)[:150]))
                pt.cancel()
                W.log(COMP, "WS post 正常结束 code=", getattr(ws, "close_code", None), getattr(ws, "close_reason", None))
            except Exception as e:
                W.log(COMP, "WS post 断开", repr(e)[:100])
            self.up.clear(); self.ws = None
            for f in self.pend.values():
                if not f.done(): f.set_exception(ConnectionError("ws closed"))
            self.pend.clear(); await asyncio.sleep(min(back, 30)); back *= 2
    async def call(self, payload, timeout=25, bulk=False):
        if not self.ws: raise ConnectionError("ws down")
        w = H.weight_of(payload); dl = time.monotonic() + max(timeout, 30)
        while True:                                   # 共享限速器: ws 通道 60s 滑动窗口 + 全局 429 冷却
            d = H.try_acquire(w, COMP, "ws", bulk)
            if d == 0: break
            if time.monotonic() + d > dl: stats["rl_wait_timeout"] += 1; raise TimeoutError("hl_rate_limiter_wait")
            stats["rl_wait"] += 1; await asyncio.sleep(d)
        if not self.ws: raise ConnectionError("ws down")
        self.nid += 1; i = self.nid; f = asyncio.get_running_loop().create_future(); self.pend[i] = f
        try:
            await self.ws.send(json.dumps({"method": "post", "id": i, "request": {"type": "info", "payload": payload}}))
            r = await asyncio.wait_for(f, timeout)
            H.add_extra(H.extra_weight(payload, r), COMP, "ws")
            return r
        except RuntimeError as e:
            if "429" in str(e) or "rate" in str(e).lower(): H.report_429(COMP, "ws")
            raise
        finally: self.pend.pop(i, None)

P = WSPost()

# ---------------- ctx ----------------
async def ctx_loop():
    while True:
        try:
            await P.up.wait()
            meta, ctxs = await P.call({"type": "metaAndAssetCtxs"}, 30)
            ts = W.now_ms(); rows = []
            for a, c in zip(meta["universe"], ctxs):
                if a.get("isDelisted"): continue
                mk = float(c["markPx"]); CTX[a["name"]] = dict(mark=mk, oracle=float(c["oraclePx"]), oi_coin=float(c["openInterest"]),
                    funding=float(c.get("funding") or 0), vlm=float(c.get("dayNtlVlm") or 0), maxLev=a.get("maxLeverage"))
            CTX_TS[0] = ts
            top = sorted(CTX.items(), key=lambda kv: -kv[1]["oi_coin"] * kv[1]["mark"])[:80]
            conn.executemany("INSERT INTO m_marks VALUES(?,?,?,?,?,?,?)", [(ts, k, v["mark"], v["oracle"], v["oi_coin"], v["funding"], v["vlm"]) for k, v in top])
            conn.commit(); stats["ctx"] += 1
            if CTX_WAKE.is_set(): CTX_WAKE.clear(); COV_NOW[0] = True
        except Exception as e:
            stats["ctx_err"] += 1; W.log(COMP, "ctx err", repr(e)[:100])
            if CTX_WAKE.is_set(): await asyncio.sleep(2); continue     # 恢复期: 快速重试
        try: await asyncio.wait_for(CTX_WAKE.wait(), 30)
        except asyncio.TimeoutError: pass

async def resume_watch():
    """检测宿主挂起恢复: 墙钟前进量比单调时钟多 >20s 即视为刚恢复."""
    w0, m0 = time.time(), time.monotonic()
    while True:
        await asyncio.sleep(2)
        w1, m1 = time.time(), time.monotonic()
        jump = (w1 - w0) - (m1 - m0); w0, m0 = w1, m1
        if jump > 20:
            stats["resumes"] += 1
            W.log(COMP, f"检测到挂起恢复(墙钟跳 {jump:.0f}s), 重连 WS 并立即刷新 ctx/覆盖率")
            CTX_WAKE.set()
            for ws in (P.ws, TRADES_WS[0]):
                if ws is not None:
                    try: await asyncio.wait_for(ws.close(), 3)
                    except Exception: pass

# ---------------- 地址池 ----------------
def sync_pool():
    h = W.hlro()
    rows = h.execute("SELECT addr, lb_av, src FROM addrs").fetchall(); h.close()
    conn.executemany("INSERT INTO m_state(addr,src,lb_av,prio) VALUES(?,?,?,1) ON CONFLICT(addr) DO UPDATE SET lb_av=excluded.lb_av",
                     [(r[0], r[2], r[1] or 0) for r in rows])
    conn.commit(); return len(rows)


claim_n = [0]; CLAIMQ = collections.deque()
def claim():
    """2026-10-29 改: 需求(~1200+ 次/分) 远大于容量(~430 次/分), 原 "prio DESC, next_poll ASC" 让所有 holder 轮转、大户与小户一样 ~35min 才刷新.
    现在按 "迟到倍数" 排序: s=(now-last_poll)/计划间隔(next_poll-last_poll, 下限 30s), 封顶 CLAIM_CAP; 非持仓/仅持非监控币地址权重 0.5.
    饱和时所有地址按同一倍数拉长间隔(大户 60s 目标 -> 约 F*60s), 而不是大户也排 35 分钟. 未探索地址(last_poll=0)优先(当前为 0 个). 每次批量取 20 个."""
    now = W.now_ms(); claim_n[0] += 1
    if not CLAIMQ:
        rows = conn.execute("SELECT addr FROM m_state WHERE last_poll=0 AND next_poll<=? ORDER BY prio DESC, lb_av DESC LIMIT 5", (now,)).fetchall()
        rows += conn.execute("""SELECT addr FROM m_state WHERE last_poll>0 AND next_poll<=?
            ORDER BY MIN((?-last_poll)*1.0/MAX(next_poll-last_poll,30000), ?) * (CASE WHEN prio>=3 THEN 1.0 ELSE 0.5 END) DESC, next_poll ASC LIMIT 20""", (now, now, CLAIM_CAP)).fetchall()
        if rows:
            conn.executemany("UPDATE m_state SET next_poll=? WHERE addr=?", [(now + 120_000, r[0]) for r in rows]); conn.commit()
            CLAIMQ.extend(r[0] for r in rows)
    return CLAIMQ.popleft() if CLAIMQ else None

# ---------------- 快照 ----------------
def store_snapshot(addr, data):
    ts = W.now_ms(); pos = {}
    for ap in data.get("assetPositions", []):
        p = ap["position"]; szi = float(p["szi"])
        if szi == 0: continue
        liq = p.get("liquidationPx"); lev = p.get("leverage", {})
        pos[p["coin"]] = (szi, float(p["entryPx"] or 0), float(p["positionValue"]), float(p["unrealizedPnl"]),
                          float(liq) if liq else None, float(p["marginUsed"]), lev.get("type"), lev.get("value"))
    old = {r["coin"]: r for r in conn.execute("SELECT * FROM m_pos_now WHERE addr=?", (addr,))}
    lp = conn.execute("SELECT last_poll FROM m_state WHERE addr=?", (addr,)).fetchone()
    prev_ts = lp[0] if lp else 0; baseline = (prev_ts == 0); liq_checks = []
    for coin, v in pos.items():
        o = old.get(coin)
        if o is None or abs(o["szi"] - v[0]) > 1e-12 or abs(o["entry"] - v[1]) > 1e-9:
            mk = CTX.get(coin, {}).get("mark", 0)
            if not baseline:
                conn.execute("INSERT INTO m_pos_hist VALUES(?,?,?,?,?,?,?,?)", (ts, addr, coin, v[0], v[1], mk, o["szi"] if o else 0.0, prev_ts))
        conn.execute("INSERT OR REPLACE INTO m_pos_now VALUES(?,?,?,?,?,?,?,?,?,?,?)", (addr, coin, ts, *v))
    for coin, o in old.items():
        n = pos.get(coin); mk = CTX.get(coin, {}).get("mark", 0)
        gone = n is None
        shrunk = (not gone) and (n[0] * o["szi"] > 0) and abs(n[0]) < 0.5 * abs(o["szi"])
        if gone or shrunk:
            if o["liq"] and mk and abs(mk - o["liq"]) / mk <= LIQ_NEAR and o["pv"] >= 50_000:
                liq_checks.append((addr, coin, o["szi"], prev_ts))
        if gone:
            conn.execute("INSERT INTO m_pos_hist VALUES(?,?,?,?,?,?,?,?)", (ts, addr, coin, 0.0, o["entry"], mk, o["szi"], prev_ts))
            conn.execute("DELETE FROM m_pos_now WHERE addr=? AND coin=?", (addr, coin))
        elif shrunk:
            pass
    val = sum(v[2] for v in pos.values())
    mval = sum(v[2] for c, v in pos.items() if c in MON)    # 2026-10-29: 间隔只按监控币持仓名义; 仅持非监控币的地址 3h 一次, prio=2
    if pos and mval > 0: conn.execute("UPDATE m_state SET last_poll=?, next_poll=?, has_main=1, main_val=?, prio=3, fails=0 WHERE addr=?", (ts, ts + interval_ms(mval), val, addr))
    elif pos: conn.execute("UPDATE m_state SET last_poll=?, next_poll=?, has_main=1, main_val=?, prio=2, fails=0 WHERE addr=?", (ts, ts + 3 * 3600_000, val, addr))
    else:
        lb = conn.execute("SELECT lb_av FROM m_state WHERE addr=?", (addr,)).fetchone()
        nxt = 3 * 3600_000 if (lb and lb[0] >= 1_000_000) else 12 * 3600_000
        conn.execute("UPDATE m_state SET last_poll=?, next_poll=?, has_main=0, main_val=0, prio=1, fails=0 WHERE addr=?", (ts, ts + nxt, addr))
    conn.commit(); stats["polled"] += 1; stats["holders"] += 1 if pos else 0
    return liq_checks

LIQQ = asyncio.Queue(maxsize=500)
async def liq_confirm_loop():
    while True:
        addr, coin, szi, prev_ts = await LIQQ.get()
        try:
            fills = await P.call({"type": "userFillsByTime", "user": addr, "startTime": max(prev_ts - 120_000, 0), "endTime": W.now_ms() + 60_000}, 30)
            n = 0
            for f in fills:
                lq = f.get("liquidation")
                if not lq or f["coin"] != coin or str(lq.get("liquidatedUser", "")).lower() != addr: continue
                d = f.get("dir", ""); side = "long" if "Long" in d else ("short" if "Short" in d else ("long" if f["side"] == "A" else "short"))
                px = float(f["px"]); sz = float(f["sz"]); k = f"{addr}:{coin}:{f['tid']}"
                cur = conn.execute("INSERT OR IGNORE INTO hl_liq VALUES(?,?,?,?,?,?,?,?,?,?,?)", (k, f["time"], addr, coin, side, sz, px, px * sz, "confirmed", "HL info:userFillsByTime(liquidation 字段)", W.now_ms()))
                n += cur.rowcount
            conn.commit()
            if n: stats["liq_confirmed"] += n; W.log(COMP, f"强平确认 {coin} {addr[:10]} +{n} 笔")
            else: stats["liq_checked_none"] += 1
        except Exception as e: W.log(COMP, "liq confirm err", repr(e)[:100])
        await asyncio.sleep(0.5)

async def xyz_liq_watch():
    """xyz 市场强平确认: 读 hl.db.pos_hist(只读), 仓位消失/缩减>50% 且原名义>=$100k -> 查 userFillsByTime 的 liquidation 字段. 只存确认的."""
    cur = W.now_ms()
    while True:
        await asyncio.sleep(20)
        try:
            h = W.hlro(); t0 = cur; cur = W.now_ms() - 5000
            rows = h.execute("SELECT ts,addr,coin,szi,prev_szi,prev_ts,mark FROM pos_hist WHERE ts>? AND ts<=? AND coin LIKE 'xyz:%' AND ABS(szi)<0.5*ABS(prev_szi) AND ABS(prev_szi)*mark>=100000", (t0, cur)).fetchall(); h.close()
            for r in rows:
                try: LIQQ.put_nowait((r[1], r[2], r[3], r[5]))
                except asyncio.QueueFull: pass
            stats["xyz_cand"] = stats.get("xyz_cand", 0) + len(rows)
        except Exception as e: W.log(COMP, "xyz liq watch err", repr(e)[:100])

async def poll_one(sem, addr):
    try:
        data = await P.call({"type": "clearinghouseState", "user": addr}, 25, bulk=True)
        for lc in store_snapshot(addr, data):
            try: LIQQ.put_nowait(lc)
            except asyncio.QueueFull: pass
    except Exception as e:
        stats["err"] += 1
        if "hl_rate_limiter_wait" in str(e): pass            # r3: 本地限速器等待超时(不是 HL 429), 计在 rl_wait_timeout
        elif "429" in str(e) or "rate" in str(e).lower(): stats["rl"] += 1
        conn.execute("UPDATE m_state SET fails=fails+1, next_poll=? WHERE addr=?", (W.now_ms() + 60_000, addr)); conn.commit()
    finally: sem.release()

async def poll_loop():
    sem = asyncio.Semaphore(MAX_INFLIGHT); tokens = 0.0; last = time.time(); rate = RATE
    last_err = 0
    while True:
        await asyncio.sleep(0.2)
        now = time.time(); tokens += rate * (now - last) / 60; last = now; tokens = min(tokens, 20)
        if not P.ws or not CTX or W.now_ms() - CTX_TS[0] > 120_000: continue
        # 自适应: 近 60s 内超时/限流占比高则降速
        if now - last_err > 60:
            last_err = now
            tot = stats["polled"] + stats["err"]
            if stats["err"] - stats.get("_e0", 0) > 30: rate = max(60, rate * 0.6); W.log(COMP, f"错误偏多, 降速到 {rate:.0f}/min")
            elif rate < RATE: rate = min(RATE, rate * 1.2)
            stats["_e0"] = stats["err"]
        while tokens >= 1:
            if sem.locked(): break
            a = claim()
            if not a: break
            await sem.acquire(); tokens -= 1
            asyncio.create_task(poll_one(sem, a))

# ---------------- 大额成交 (WS trades) ----------------
async def big_trades_loop():
    while True:
        try:
            while not CTX: await asyncio.sleep(2)
            coins = [k for k, v in sorted(CTX.items(), key=lambda kv: -kv[1]["oi_coin"] * kv[1]["mark"]) if k in MON][:BIG_COINS_N]
            async with websockets.connect(WS, ping_interval=20, max_size=2**24, open_timeout=15) as ws:
                TRADES_WS[0] = ws
                for c in coins:
                    await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}})); await asyncio.sleep(0.05)
                W.log(COMP, f"大额成交订阅 {coins}")
                async for m in ws:
                    d = json.loads(m)
                    if d.get("channel") != "trades": continue
                    stats["trade_msgs"] += 1
                    rows = []; addrs = set()
                    for t in d["data"]:
                        coin = t["coin"]; px = float(t["px"]); sz = float(t["sz"]); usd = px * sz
                        if usd >= BIG_USD.get(coin, BIG_DEFAULT):
                            b, s = t["users"][0].lower(), t["users"][1].lower()
                            rows.append((t["time"], coin, px, sz, usd, "buy" if t["side"] == "B" else "sell", b, s, t["tid"])); addrs.update((b, s))
                    if rows:
                        conn.executemany("INSERT OR IGNORE INTO m_big VALUES(?,?,?,?,?,?,?,?,?)", rows)
                        now = W.now_ms()
                        for a in addrs:
                            conn.execute("""INSERT INTO m_state(addr,src,prio,next_poll) VALUES(?, 'ws_big', 4, 0)
                                ON CONFLICT(addr) DO UPDATE SET prio=4, next_poll=CASE WHEN m_state.last_poll<?-120000 THEN 0 ELSE m_state.next_poll END""", (a, now))
                        conn.commit(); stats["big_trades"] += len(rows)
                    stats["_big_last"] = time.time()
        except Exception as e:
            W.log(COMP, "大额成交 WS 断开", repr(e)[:100]); await asyncio.sleep(3)

# ---------------- 覆盖率 / 心跳 ----------------
def coverage_once():
    if not CTX or W.now_ms() - CTX_TS[0] > 120_000: return 0
    ts = W.now_ms()
    n_pool = conn.execute("SELECT COUNT(*) FROM m_state").fetchone()[0]
    n_polled = conn.execute("SELECT COUNT(*) FROM m_state WHERE last_poll>0").fetchone()[0]
    n_hold = conn.execute("SELECT COUNT(*) FROM m_state WHERE has_main=1").fetchone()[0]
    rows = conn.execute("""SELECT coin, SUM(CASE WHEN szi>0 THEN ABS(szi) ELSE 0 END) ls, SUM(CASE WHEN szi<0 THEN ABS(szi) ELSE 0 END) ss,
        SUM(szi>0) nl, SUM(szi<0) ns FROM m_pos_now GROUP BY coin""").fetchall()
    out = []
    for r in rows:
        c = CTX.get(r["coin"])
        if not c: continue
        m = c["mark"]; out.append((ts, r["coin"], r["ls"] * m, r["ss"] * m, c["oi_coin"] * m, r["nl"], r["ns"], n_polled, n_pool, n_hold))
    conn.executemany("INSERT INTO m_cov VALUES(?,?,?,?,?,?,?,?,?,?)", out); conn.commit(); return len(out)

async def maint_loop():
    last_h = time.monotonic(); p0 = 0; last_log = 0
    while True:
        await asyncio.sleep(5 if COV_NOW[0] else 15)
        try:
            age = (W.now_ms() - CTX_TS[0]) / 1000 if CTX_TS[0] else None
            ws_ok = P.ws is not None
            status = "ok" if (ws_ok and age is not None and age < 90) else ("stale" if ws_ok else "down")
            n_pool = conn.execute("SELECT COUNT(*) FROM m_state").fetchone()[0]
            n_polled = conn.execute("SELECT COUNT(*) FROM m_state WHERE last_poll>0").fetchone()[0]
            n_hold = conn.execute("SELECT COUNT(*) FROM m_state WHERE has_main=1").fetchone()[0]
            big_age = time.time() - stats.get("_big_last", 0) if stats.get("_big_last") else None
            W.heartbeat(conn, COMP, status, ws_post=ws_ok, ctx_age_s=age, pool=n_pool, polled=n_polled, holders=n_hold,
                        polls_total=stats["polled"], errors=stats["err"], rate_limited=stats["rl"], liq_confirmed=stats["liq_confirmed"],
                        big_trades=stats["big_trades"], big_ws_last_msg_age_s=big_age)
        except Exception as e: W.log(COMP, "hb err", repr(e)[:100])
        due = time.monotonic() - last_h >= COV_EVERY_S
        if COV_NOW[0] and CTX_TS[0] and W.now_ms() - CTX_TS[0] < 60_000: due = True; COV_NOW[0] = False
        if due:
            last_h = time.monotonic()
            try:
                n = coverage_once()
                conn.execute("DELETE FROM m_marks WHERE ts<?", (W.now_ms() - 7 * 86400_000,))
                conn.execute("DELETE FROM m_big WHERE ts<?", (W.now_ms() - 14 * 86400_000,)); conn.commit()
                cv = {r["coin"]: r for r in conn.execute("SELECT * FROM m_cov WHERE ts=(SELECT MAX(ts) FROM m_cov) AND coin IN ('BTC','ETH','HYPE','ZEC')")}
                s = " ".join(f"{k} L{v['long_usd']/(v['oi_usd']/2)*100:.0f}% S{v['short_usd']/(v['oi_usd']/2)*100:.0f}%" for k, v in cv.items())
                if time.monotonic() - last_log < 290: continue
                last_log = time.monotonic()
                d = {k: stats[k] - p0 for k in ("polled",)}; p0 = stats["polled"]
                W.log(COMP, f"pool={n_pool} polled={n_polled} holders={n_hold} polls(5m)={d['polled']} err={stats['err']} rl={stats['rl']} lim_to={stats['rl_wait_timeout']} resumes={stats['resumes']} liq确认={stats['liq_confirmed']} 大单={stats['big_trades']} | {s}")
            except Exception as e: W.log(COMP, "cov err", repr(e)[:100])

async def main():
    global conn, CTX_WAKE
    conn = W.winit(); CTX_WAKE = asyncio.Event()
    W.log(COMP, "启动; 池同步中"); n = sync_pool(); W.log(COMP, f"池 {n} 地址")
    async def pool_sync():
        while True:
            await asyncio.sleep(300)
            try: sync_pool()
            except Exception as e: W.log(COMP, "pool err", repr(e)[:100])
    tasks = [P.run(), ctx_loop(), pool_sync(), poll_loop(), liq_confirm_loop(), xyz_liq_watch(), big_trades_loop(), maint_loop(), resume_watch()]
    await asyncio.gather(*tasks)

if __name__ == "__main__":
    while True:
        try: asyncio.run(main())
        except Exception as e: print("main 崩溃重启", repr(e), flush=True); time.sleep(5)
