#!/usr/bin/env python3
"""常驻采集器: WS trades 累积地址 + 排行榜全量种子 + 限速轮询 clearinghouseState(dex=xyz) -> SQLite"""
import asyncio, json, threading, time, random, sys, traceback, collections
import requests, websockets, os
import db
sys.path.insert(0, "/workspace/whale-bot/lib"); import hlrate as H   # 2026-10-29: 跨进程共享 HL 限速器(rest 通道)

INFO = "https://api.hyperliquid.xyz/info"; WS = "wss://api.hyperliquid.xyz/ws"
DEX = "xyz"
BUDGET = 1000          # [2026-10-29 起不再使用] 预算改由共享限速器 /workspace/whale-bot/run/hlrate_config.json 控制(proc_caps.collector)
CHS_W = 2
MAIN_COINS_N = 25      # 订阅 main dex 成交额前 N 的资产
S = requests.Session()
wlock = threading.RLock()
conn = None
CTX = {}               # coin -> dict(mark, oracle, oi_coin)
CTX_TS = [0]           # r3: 最近一次 ctx 刷新(墙钟 ms)
COV_EVERY_S = 120      # r3: 覆盖率间隔(原 time.sleep(300); box 挂起恢复后会按单调时钟续睡, 覆盖率最多再晚 300s)
stats = collections.Counter()
STOP = False

def log(*a): print(time.strftime("%m-%d %H:%M:%S"), *a, flush=True)

def post(body, timeout=25, bulk=False):
    """所有 REST info 请求都先向共享限速器申请 weight(官方权重); 429 -> 全局冷却(所有 HL 进程一起退避).
    bulk=True 仅用于持仓轮询, 让出 bulk_reserve 给 ctx/meta."""
    H.acquire(H.weight_of(body), "collector", "rest", bulk=bulk)
    r = S.post(INFO, json=body, timeout=timeout)
    if r.status_code == 429:
        cd = H.report_429("collector", "rest"); stats["429"] += 1; raise RuntimeError(f"429 (全局冷却 {cd:.0f}s)")
    r.raise_for_status(); j = r.json()
    H.add_extra(H.extra_weight(body, j), "collector", "rest"); return j

class Bucket:
    def __init__(self, per_min_calls): self.gap = 60.0 / per_min_calls; self.t = 0.0; self.l = threading.Lock(); self.penalty_until = 0
    def wait(self):
        with self.l:
            now = time.time()
            if now < self.penalty_until: time.sleep(self.penalty_until - now)
            d = self.t + self.gap - time.time()
            if d > 0: time.sleep(d)
            self.t = time.time()
    def penalize(self, s): self.penalty_until = time.time() + s
BUCKET = Bucket(BUDGET / CHS_W)

# ---------- ctx ----------
def refresh_ctx():
    meta, ctxs = post({"type": "metaAndAssetCtxs", "dex": DEX})
    ts = db.now_ms(); rows = []
    for a, c in zip(meta["universe"], ctxs):
        if a.get("isDelisted"): continue
        CTX[a["name"]] = dict(mark=float(c["markPx"]), oracle=float(c["oraclePx"]), oi_coin=float(c["openInterest"]), maxLev=a["maxLeverage"])
        rows.append((ts, a["name"], float(c["markPx"]), float(c["oraclePx"]), float(c["openInterest"])))
    with wlock:
        conn.executemany("INSERT INTO marks VALUES(?,?,?,?,?)", rows); conn.commit()
    CTX_TS[0] = ts

def ctx_loop():
    while not STOP:
        try: refresh_ctx()
        except Exception as e: log("ctx err", e)
        time.sleep(20)

# ---------- 排行榜种子 ----------
def lb_loop():
    while not STOP:
        try:
            rows = requests.get("https://stats-data.hyperliquid.xyz/Mainnet/leaderboard", timeout=180).json()["leaderboardRows"]
            ts = db.now_ms()
            with wlock:
                conn.executemany("""INSERT INTO addrs(addr,src,first_seen,lb_av,prio) VALUES(?, 'lb', ?, ?, 1)
                    ON CONFLICT(addr) DO UPDATE SET lb_av=excluded.lb_av""",
                    [(r["ethAddress"].lower(), ts, float(r["accountValue"])) for r in rows])
                conn.commit()
            log(f"leaderboard 种子 {len(rows)} 行")
        except Exception as e: log("lb err", e)
        time.sleep(6 * 3600)

# ---------- WS trades ----------
def main_top_coins():
    meta, ctxs = post({"type": "metaAndAssetCtxs"})
    z = sorted(zip(meta["universe"], ctxs), key=lambda x: -float(x[1]["dayNtlVlm"]))
    return [a["name"] for a, _ in z[:MAIN_COINS_N]]

async def ws_run():
    while not STOP:
        try:
            xyz = [c for c in CTX if c.startswith(DEX + ":")]
            main = await asyncio.to_thread(main_top_coins)   # 不在事件循环里阻塞等限速器
            log(f"WS 连接: {len(xyz)} xyz 资产 + {len(main)} main 资产")
            async with websockets.connect(WS, ping_interval=20, max_size=2**24) as ws:
                for c in xyz + main:
                    await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))
                    await asyncio.sleep(0.02)
                buf_f, buf_a = [], {}
                last_flush = time.time()
                while not STOP:
                    try: m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                    except asyncio.TimeoutError:
                        await ws.send(json.dumps({"method": "ping"})); m = {}
                    if m.get("channel") == "trades":
                        for t in m["data"]:
                            coin = t["coin"]; isx = coin.startswith(DEX + ":")
                            b, s = t["users"][0].lower(), t["users"][1].lower()
                            stats["trades"] += 1
                            if isx:
                                buf_f.append((t["tid"], coin, t["time"], float(t["px"]), float(t["sz"]), t["side"], b, s))
                            for u in (b, s):
                                e = buf_a.get(u)
                                buf_a[u] = (e[0] or isx, max(e[1], t["time"]) if isx else e[1]) if e else (isx, t["time"] if isx else 0)
                    if time.time() - last_flush > 1.0:
                        flush(buf_f, buf_a); buf_f, buf_a = [], {}; last_flush = time.time()
        except Exception as e:
            log("WS err", repr(e)); await asyncio.sleep(3)

def flush(buf_f, buf_a):
    if not buf_f and not buf_a: return
    ts = db.now_ms()
    with wlock:
        if buf_f: conn.executemany("INSERT OR IGNORE INTO fills VALUES(?,?,?,?,?,?,?,?)", buf_f)
        for u, (isx, lt) in buf_a.items():
            conn.execute("""INSERT INTO addrs(addr,src,first_seen,last_xyz_trade,prio) VALUES(?,?,?,?,?)
                ON CONFLICT(addr) DO UPDATE SET
                  last_xyz_trade=MAX(last_xyz_trade, excluded.last_xyz_trade),
                  src=CASE WHEN excluded.last_xyz_trade>0 AND addrs.src!='ws_xyz' AND addrs.last_poll=0 THEN 'ws_xyz' ELSE addrs.src END,
                  prio=CASE WHEN excluded.last_xyz_trade>0 AND addrs.last_poll=0 THEN 4 ELSE addrs.prio END,
                  next_poll=CASE WHEN excluded.last_xyz_trade>0 THEN MIN(addrs.next_poll, MAX(addrs.last_poll+30000, 0)) ELSE addrs.next_poll END""",
                (u, "ws_xyz" if isx else "ws_main", ts, lt, 4 if isx else 1))
        conn.commit()

def _xyz_assets(action):
    out = []
    t = action.get("type")
    if t == "order":
        out = [o.get("a") for o in action.get("orders", [])]
    elif t in ("cancel", "cancelByCloid"):
        out = [o.get("a", o.get("asset")) for o in action.get("cancels", [])]
    elif t == "batchModify":
        out = [m.get("order", {}).get("a") for m in action.get("modifies", [])]
    elif t == "modify":
        out = [action.get("order", {}).get("a")]
    elif t == "updateLeverage":
        out = [action.get("asset")]
    return any(isinstance(a, int) and 110000 <= a < 120000 for a in out)

async def explorer_run():
    """rpc.hyperliquid.xyz/ws explorerTxs: 每笔链上动作带 user, 下单/撤单涉及 xyz 资产的用户即入池"""
    while not STOP:
        try:
            async with websockets.connect("wss://rpc.hyperliquid.xyz/ws", ping_interval=20, max_size=2**25) as ws:
                await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "explorerTxs"}}))
                buf, last = {}, time.time()
                while not STOP:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                    if isinstance(m, list):
                        for t in m:
                            stats["expl_txs"] += 1
                            try:
                                if _xyz_assets(t.get("action", {})):
                                    buf[t["user"].lower()] = (True, t["time"]); stats["expl_xyz"] += 1
                            except Exception: pass
                    if time.time() - last > 1.0:
                        flush([], buf); buf = {}; last = time.time()
        except Exception as e:
            log("explorer err", repr(e)); await asyncio.sleep(3)

def ws_thread():
    asyncio.run(ws_run())

def expl_thread():
    asyncio.run(explorer_run())

# ---------- 轮询 ----------
XYZ_MON = {"xyz:GOLD", "xyz:SP500", "xyz:XYZ100", "xyz:CL"}   # 2026-10-29: 监控标的; 轮询间隔只按这些币的持仓名义算
CLAIM_CAP = 20.0
CLAIMQ = collections.deque()
def interval_ms(val):
    if val >= 1_000_000: return 60_000
    if val >= 200_000: return 180_000
    if val >= 20_000: return 600_000
    return 3_600_000

claim_lock = threading.Lock(); pick_n = [0]
def claim():
    """50% 取到期的, 50% 取未探索种子(按 accountValue 降序)"""
    with claim_lock:
        now = db.now_ms(); pick_n[0] += 1
        explore = (pick_n[0] % 10) < 5
        with wlock:
            for ex in ((explore, not explore) if True else ()):
                if ex: q = "SELECT addr FROM addrs WHERE last_poll=0 AND prio<4 AND next_poll<=? ORDER BY lb_av DESC LIMIT 1"; row = conn.execute(q, (now,)).fetchone()
                else:
                    # 2026-10-29 改: 按 "迟到倍数" 排序(同 hlmain.claim): s=(now-last_poll)/计划间隔(下限 30s), 封顶 CLAIM_CAP,
                    # 非持仓/仅持非监控币权重 0.5; 新 xyz 交易者(prio=4, 未轮询过)最优先. 批量取 20 个.
                    if not CLAIMQ:
                        rows = conn.execute("""SELECT addr FROM addrs WHERE next_poll<=? AND (last_poll>0 OR prio=4)
                            ORDER BY (prio=4 AND last_poll=0) DESC, MIN((?-last_poll)*1.0/MAX(next_poll-last_poll,30000), ?) * (CASE WHEN prio>=3 THEN 1.0 ELSE 0.5 END) DESC, next_poll ASC LIMIT 20""",
                            (now, now, CLAIM_CAP)).fetchall()
                        if rows:
                            conn.executemany("UPDATE addrs SET next_poll=? WHERE addr=?", [(now + 120_000, r[0]) for r in rows]); conn.commit()
                            CLAIMQ.extend(r[0] for r in rows)
                    if CLAIMQ: return CLAIMQ.popleft()
                    row = None
                if row:
                    conn.execute("UPDATE addrs SET next_poll=? WHERE addr=?", (now + 120_000, row[0])); conn.commit()
                    return row[0]
    return None

def store_snapshot(addr, data):
    ts = db.now_ms(); pos = {}
    for ap in data.get("assetPositions", []):
        p = ap["position"]
        if not p["coin"].startswith(DEX + ":"): continue
        szi = float(p["szi"])
        if szi == 0: continue
        liq = p.get("liquidationPx"); lev = p.get("leverage", {})
        pos[p["coin"]] = (float(szi), float(p["entryPx"] or 0), float(p["positionValue"]), float(p["unrealizedPnl"]),
                          float(liq) if liq else None, float(p["marginUsed"]), lev.get("type"), lev.get("value"))
    with wlock:
        old = {r["coin"]: r for r in conn.execute("SELECT coin,szi,entry FROM pos_now WHERE addr=?", (addr,))}
        lp = conn.execute("SELECT last_poll FROM addrs WHERE addr=?", (addr,)).fetchone()
        prev_ts = lp[0] if lp else 0
        baseline = (prev_ts == 0)   # 首次轮询只作基线, 不记为加仓
        for coin, v in pos.items():
            o = old.get(coin)
            if o is None or abs(o["szi"] - v[0]) > 1e-12 or abs(o["entry"] - v[1]) > 1e-9:
                mk = CTX.get(coin, {}).get("mark", 0)
                if not baseline:
                    conn.execute("INSERT INTO pos_hist VALUES(?,?,?,?,?,?,?,?)", (ts, addr, coin, v[0], v[1], mk, o["szi"] if o else 0.0, prev_ts))
            conn.execute("INSERT OR REPLACE INTO pos_now VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (addr, coin, ts, v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7]))
        for coin, o in old.items():
            if coin not in pos:
                mk = CTX.get(coin, {}).get("mark", 0)
                conn.execute("INSERT INTO pos_hist VALUES(?,?,?,?,?,?,?,?)", (ts, addr, coin, 0.0, o["entry"], mk, o["szi"], prev_ts))
                conn.execute("DELETE FROM pos_now WHERE addr=? AND coin=?", (addr, coin))
        val = sum(v[2] for v in pos.values())
        mval = sum(v[2] for c, v in pos.items() if c in XYZ_MON)
        if pos and mval > 0:
            conn.execute("UPDATE addrs SET last_poll=?, next_poll=?, has_xyz=1, xyz_val=?, prio=3, fails=0 WHERE addr=?",
                         (ts, ts + interval_ms(mval), val, addr))
        elif pos:   # 只持有非监控 xyz 币: 3h 一次, prio=2
            conn.execute("UPDATE addrs SET last_poll=?, next_poll=?, has_xyz=1, xyz_val=?, prio=2, fails=0 WHERE addr=?",
                         (ts, ts + 3 * 3600_000, val, addr))
        else:
            conn.execute("UPDATE addrs SET last_poll=?, next_poll=?, has_xyz=0, xyz_val=0, prio=1, fails=0 WHERE addr=?",
                         (ts, ts + 12 * 3600_000, addr))
        conn.commit()
    stats["polled"] += 1; stats["holders_seen"] += 1 if pos else 0

def poll_worker():
    while not STOP:
        a = claim()
        if not a: time.sleep(1); continue
        try:
            data = post({"type": "clearinghouseState", "user": a, "dex": DEX}, bulk=True)
            store_snapshot(a, data)
        except Exception as e:
            stats["err"] += 1
            if "429" in str(e): log(str(e))
            with wlock:
                conn.execute("UPDATE addrs SET fails=fails+1, next_poll=? WHERE addr=?", (db.now_ms() + 60_000, a)); conn.commit()
            time.sleep(1)

# ---------- 覆盖率 ----------
def coverage_once():
    ts = db.now_ms()
    with wlock:
        n_pool = conn.execute("SELECT COUNT(*) FROM addrs").fetchone()[0]
        n_polled = conn.execute("SELECT COUNT(*) FROM addrs WHERE last_poll>0").fetchone()[0]
        n_hold = conn.execute("SELECT COUNT(*) FROM addrs WHERE has_xyz=1").fetchone()[0]
        rows = conn.execute("""SELECT coin, SUM(CASE WHEN szi>0 THEN ABS(szi) ELSE 0 END) ls, SUM(CASE WHEN szi<0 THEN ABS(szi) ELSE 0 END) ss,
            SUM(szi>0) nl, SUM(szi<0) ns FROM pos_now GROUP BY coin""").fetchall()
        out = []
        for r in rows:
            c = CTX.get(r["coin"]);
            if not c: continue
            m = c["mark"]; out.append((ts, r["coin"], r["ls"] * m, r["ss"] * m, c["oi_coin"] * m, r["nl"], r["ns"], n_polled, n_pool, n_hold))
        conn.executemany("INSERT INTO cov VALUES(?,?,?,?,?,?,?,?,?,?)", out); conn.commit()
    return out

def cov_loop():
    last = time.time()
    while not STOP:
        time.sleep(5)
        # 按墙钟计时(挂起恢复后立刻到期), 但必须等 ctx 在 60s 内刷新过, 避免用旧标记价算覆盖率
        if time.time() - last < COV_EVERY_S or db.now_ms() - CTX_TS[0] > 60_000: continue
        last = time.time()
        try:
            coverage_once()
            with wlock:
                conn.execute("DELETE FROM marks WHERE ts<?", (db.now_ms() - 7 * 86400_000,))
                conn.execute("DELETE FROM fills WHERE ts<?", (db.now_ms() - 14 * 86400_000,)); conn.commit()
        except Exception as e: log("cov err", e)

def stat_loop():
    last = collections.Counter(stats)
    while not STOP:
        time.sleep(60)
        with wlock:
            n_pool = conn.execute("SELECT COUNT(*) FROM addrs").fetchone()[0]
            n_polled = conn.execute("SELECT COUNT(*) FROM addrs WHERE last_poll>0").fetchone()[0]
            n_hold = conn.execute("SELECT COUNT(*) FROM addrs WHERE has_xyz=1").fetchone()[0]
            cv = {r["coin"]: r for r in conn.execute("SELECT * FROM cov WHERE ts=(SELECT MAX(ts) FROM cov) AND coin IN ('xyz:GOLD','xyz:XYZ100')")}
        d = {k: stats[k] - last[k] for k in stats}; last = collections.Counter(stats)
        cs = " ".join(f"{k.split(':')[1]} L{v['long_usd']/v['oi_usd']*100:.0f}% S{v['short_usd']/v['oi_usd']*100:.0f}%" for k, v in cv.items())
        log(f"pool={n_pool} polled={n_polled} holders={n_hold} | 近1min trades={d.get('trades',0)} expl={d.get('expl_txs',0)}/{d.get('expl_xyz',0)}xyz polls={d.get('polled',0)} err={d.get('err',0)} | {cs}")

def main():
    global conn
    conn = db.init()
    refresh_ctx(); log(f"xyz 资产 {len(CTX)} 个")
    for fn in (ctx_loop, lb_loop, ws_thread, expl_thread, cov_loop, stat_loop):
        threading.Thread(target=fn, daemon=True).start()
    ths = [threading.Thread(target=poll_worker, daemon=True) for _ in range(8)]
    for t in ths: t.start()
    while True: time.sleep(3600)

if __name__ == "__main__": main()
