"""Whale Bot 事件导出器: whale.db / hl.db(只读) -> /workspace/shared/whale/{events.jsonl,health.json,coverage.json,README.md}
只读分析, 不下单/不使用任何交易密钥. 数据源过期/断线 -> 不产生该源事件(不补旧值), health.json 标 stale."""
import json, os, time, sys, math, traceback
import wcommon as W, wmetrics as M

COMP = "wevents"
EV_FILE = os.path.join(W.SHARED, "events.jsonl")
HEALTH_FILE = os.path.join(W.SHARED, "health.json")
COV_FILE = os.path.join(W.SHARED, "coverage.json")
README = os.path.join(W.SHARED, "README.md")

HL_COINS = ["xyz:GOLD", "xyz:SP500", "xyz:XYZ100", "xyz:CL", "BTC", "ETH", "HYPE", "ZEC"]   # 2026-10-29: 8 个监控标的(去 SOL, 加 ZEC/SP500/XYZ100/CL)
CEX_BASES = ["XAU", "BTC", "ETH", "HYPE", "ZEC"]   # SP500/XYZ100/CL 无 CEX 永续强平源
# 阈值(USD) —— 全部写进事件的 threshold_usd 字段, 便于下游自行再过滤. 注意: 这些是配置值(人为设定), 不是数据;
# 2026-10-29 新增币(ZEC/SP500/XYZ100/CL)的阈值为初始配置, 未经历史回测校准.
CLUSTER_MIN = {"xyz:GOLD": 1e6, "xyz:SP500": 1e6, "xyz:XYZ100": 1e6, "xyz:CL": 5e5, "BTC": 5e6, "ETH": 3e6, "HYPE": 1e6, "ZEC": 1e6}
FLOW_MIN = {"xyz:GOLD": 1e5, "xyz:SP500": 1e5, "xyz:XYZ100": 1e5, "xyz:CL": 1e5, "BTC": 5e5, "ETH": 5e5, "HYPE": 2e5, "ZEC": 2e5}
HLLIQ_MIN = 5e4
BURST_MIN = {"XAU": 5e4, "BTC": 3e5, "ETH": 3e5, "HYPE": 1.5e5, "ZEC": 1.5e5}   # 5 分钟桶内, 单方向跨所合计
CEXLIQ_BIG = {"XAU": 3e4, "BTC": 1e5, "ETH": 1e5, "HYPE": 5e4, "ZEC": 5e4}
CEXBIG_MIN = {"XAU": 3e5, "BTC": 1e6, "ETH": 1e6, "HYPE": 3e5, "ZEC": 3e5}
BURST_MS = 300_000
BLOCKED = ["Binance(451 地域封锁, 未绕过; 由 Quant Bot 自采 forceOrder)", "Bybit(403 地域封锁, 未绕过)"]

conn = None; fh = None
STATE = {"lc": {}, "suppressed": {}, "emitted": {}, "errors": {}}
LAST_EMIT = {}

# ---------------- 基础 ----------------
def emit(key, ev):
    ev["collected_ts"] = W.now_ms(); ev.setdefault("stale", False)
    line = json.dumps(ev, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    cur = conn.execute("INSERT OR IGNORE INTO ev(key,ts,line) VALUES(?,?,?)", (key, ev["ts"], line))
    if cur.rowcount:
        fh.write(line + "\n"); fh.flush(); STATE["emitted"][ev["kind"]] = STATE["emitted"].get(ev["kind"], 0) + 1
    return cur.rowcount

def cur_get(name, default):
    r = conn.execute("SELECT ts FROM ev WHERE key=?", ("cursor:" + name,)).fetchone()
    return r[0] if r else default
def cur_set(name, v): conn.execute("INSERT OR REPLACE INTO ev(key,ts,line) VALUES(?,?,'')", ("cursor:" + name, v))

def rnd(x, n=6):
    return None if x is None else (round(x, n) if abs(x) < 1000 else round(x, 2))

# ---------------- 健康 ----------------
def health():
    now = W.now_ms(); c = W.wconn(ro=True); comps = {}
    for r in c.execute("SELECT comp,ts,status,detail FROM hb"):
        d = json.loads(r["detail"] or "{}"); name = r["comp"]
        if name.startswith("cex:"):
            last = d.get("last_ok_ms"); sa = d.get("stale_after_s", 120)
            age = (now - last) / 1000 if last else None
            st = "ok" if (age is not None and age <= sa and r["status"] == "ok") else ("stale" if age is not None and age > sa else r["status"])
            if age is None: st = "down"
            comps[name] = dict(status=st, last_ok_age_s=None if age is None else round(age, 1), stale_after_s=sa, consecutive_errors=d.get("consecutive_errors"), total_errors=d.get("total_errors"),
                               last_error=d.get("last_error"), detail={k: v for k, v in d.items() if k not in ("last_ok_ms", "stale_after_s", "consecutive_errors", "total_errors", "last_error")})
        else:
            age = (now - r["ts"]) / 1000
            st = r["status"] if age < 60 else "down"
            comps[name] = dict(status=st, heartbeat_age_s=round(age, 1), detail=d)
    # 现有 xyz 采集器(只读 hl.db 判断新鲜度)
    h = W.hlro()
    r = h.execute("SELECT MAX(ts) FROM marks").fetchone(); a = (now - r[0]) / 1000 if r and r[0] else None
    comps["hl_xyz_collector"] = dict(status="ok" if a is not None and a < 120 else ("stale" if a is not None else "down"), last_data_age_s=None if a is None else round(a, 1), source="hl.db marks")
    r = h.execute("SELECT MAX(ts) FROM fills").fetchone(); a = (now - r[0]) / 1000 if r and r[0] else None
    comps["hl_xyz_fills_ws"] = dict(status="ok" if a is not None and a < 600 else ("stale" if a is not None else "down"), last_data_age_s=None if a is None else round(a, 1), source="hl.db fills", note="xyz 成交 WS; 低频时段可能自然间隔较长")
    h.close(); c.close()
    comps[COMP] = dict(status="ok", heartbeat_age_s=0.0)
    bad = [k for k, v in comps.items() if v["status"] != "ok"]
    return dict(ts=now, generated_by=COMP, overall="ok" if not bad else "degraded", not_ok=bad, components=comps, blocked_sources=BLOCKED,
                events_emitted_since_start=STATE["emitted"], events_suppressed=STATE["suppressed"], errors=STATE["errors"], note="stale/down 的源不产生事件, 不用旧值填充")

def ok(comps, name): return comps.get(name, {}).get("status") == "ok"

# ---------------- 覆盖率 ----------------
def coverage_file():
    out = {}
    for coin in HL_COINS:
        try: r = M.coverage_row(coin)
        except Exception: r = None
        if r: r["stale"] = r["age_s"] > 600   # 覆盖率每 300s 重算一次, >600s 即异常
        out[coin] = r
    return dict(ts=W.now_ms(), definition="单边覆盖率 = 样本内该方向持仓名义(USD, 按当前标记价) / (OI_usd/2); 总覆盖率=(多+空)/OI_usd. oi_usd=交易所 openInterest*markPx, 按双边合计处理(样本多/空 szi 与 OI 之比多币触顶≈0.5 的实测支持, 非官方文档; 详见 README). 样本=我们已轮询到的地址, 未覆盖的地址持仓未知.", coins=out)

def cov_obj(coin, side, cl=None):
    c = M.coverage_row(coin)
    if not c: return None
    return dict(side_cov=c["long_cov" if side == "long" else "short_cov"], sample_addrs_side=c["n_long" if side == "long" else "n_short"], sample_usd_side=c["sample_long_usd" if side == "long" else "sample_short_usd"],
                oi_usd=c["oi_usd"], n_polled=c["n_polled"], n_pool=c["n_pool"], cov_ts=c["ts"], cov_age_s=c["age_s"])

def mk_event(kind, coin, venue, ts, px, ref, ref_ts, usd, side, source, **kw):
    ev = dict(ts=ts, coin=coin, base=M.base_of(coin), venue=venue, kind=kind, px=rnd(px), dist_pct=None if (ref is None or px is None) else round((px - ref) / ref * 100, 4),
              usd=round(usd, 2), side=side, action=None, source=source, ref_px=rnd(ref), ref_px_ts=ref_ts)
    ev.update(kw); return ev

# ---------------- 1) HL 清算价筹码簇 ----------------
def gen_clusters(comps, ch, cw):
    xyz_ok = ok(comps, "hl_xyz_collector"); main_ok = ok(comps, "hlmain")
    now = W.now_ms()
    for coin in HL_COINS:
        if M.is_xyz(coin) and not xyz_ok: STATE["suppressed"][f"liq_cluster:{coin}"] = "hl_xyz_collector 非 ok"; continue
        if not M.is_xyz(coin) and not main_ok: STATE["suppressed"][f"liq_cluster:{coin}"] = "hlmain 非 ok"; continue
        res = M.liq_clusters(coin, ch=ch, cw=cw)
        if not res["ok"]: STATE["suppressed"][f"liq_cluster:{coin}"] = res.get("reason"); continue
        STATE["suppressed"].pop(f"liq_cluster:{coin}", None)
        ldb = M.liq_depth_bins(coin, ch=ch, cw=cw)
        for side, sd in res["sides"].items():
            for cl in sd["clusters"]:
                if cl["usd"] < CLUSTER_MIN[coin]: continue
                sk = (coin, side, cl["bin"]); last = LAST_EMIT.get(sk)
                if last and now - last[0] < 900_000 and abs(cl["usd"] - last[1]) / last[1] < 0.25: continue
                LAST_EMIT[sk] = (now, cl["usd"])
                pk = None
                if ldb["ok"]:
                    cand = [x for x in ldb["bins"][side] if cl["lo"] - 1e-9 <= x["c"] + ldb["depth_mid"] * 0.0025 and x["c"] - ldb["depth_mid"] * 0.0025 <= cl["hi"] + 1e-9]
                    pk = max(cand, key=lambda x: x["liq_usd"]) if cand else None
                ev = mk_event("liq_cluster", coin, "Hyperliquid", now, cl["px"], res["mark"], res["mark_ts"], cl["usd"], side,
                              "Hyperliquid info:clearinghouseState(liquidationPx) 聚合" + ("; 价格/OI 来自 xyz 采集器 hl.db" if M.is_xyz(coin) else "; WS post info 轮询 whale.db"),
                              side_basis="position_szi_sign", lo=rnd(cl["lo"]), hi=rnd(cl["hi"]), sample_n=cl["n"], n_positions=cl["n"],
                              coverage=cov_obj(coin, side), side_sample_usd=round(sd["sample_usd"], 2), side_sample_addrs=sd["sample_n"],
                              liq_null_share=None if sd["liq_null_share"] is None else round(sd["liq_null_share"], 4), pos_age_p50_s=round(cl["age_p50_s"]), bin_width=res["width"],
                              threshold_usd=CLUSTER_MIN[coin], depth_status=ldb["depth_status"], depth_venue="hyperliquid",
                              depth_peak_bin=(dict(k=pk["k"], center_px=pk["c"], q=pk["q"], liq_usd=round(pk["liq_usd"], 2), depth_usd=pk["usd"], depth_lo=pk["lo"], depth_hi=pk["hi"],
                                                   liq_to_depth=None if pk["ratio"] is None else round(pk["ratio"], 4), liq_to_depth_min=None if pk["ratio_min"] is None else round(pk["ratio_min"], 4),
                                                   liq_to_depth_max=None if pk["ratio_max"] is None else round(pk["ratio_max"], 4)) if pk else None))
                emit(f"lc:{coin}:{side}:{cl['bin']}:{now // 60000}", ev)

# ---------------- 2) HL 大户加减仓 ----------------
def match_fills(src, coin, addr, buying, t0, t1, ch, cw):
    if src == "xyz":
        rows = ch.execute("SELECT ts,px,sz FROM fills WHERE coin=? AND ts>? AND ts<=? AND " + ("buyer=?" if buying else "seller=?") + " ORDER BY ts", (coin, t0 - 5000, t1 + 5000, addr)).fetchall()
    else:
        rows = cw.execute("SELECT ts,px,sz FROM m_big WHERE coin=? AND ts>? AND ts<=? AND " + ("buyer=?" if buying else "seller=?") + " ORDER BY ts", (coin, t0 - 5000, t1 + 5000, addr)).fetchall()
    return rows

def gen_flow(comps, ch, cw):
    now = W.now_ms()
    for src, tbl, conn_, okname in (("xyz", "pos_hist", ch, "hl_xyz_collector"), ("main", "m_pos_hist", cw, "hlmain")):
        if not ok(comps, okname): STATE["suppressed"][f"whale_flow:{src}"] = f"{okname} 非 ok"; continue
        STATE["suppressed"].pop(f"whale_flow:{src}", None)
        coins = [c for c in HL_COINS if M.is_xyz(c) == (src == "xyz")]
        cur = cur_get("flow_" + src, now - 30 * 60_000); cur = max(cur, now - 30 * 60_000)
        q = f"SELECT ts,addr,coin,szi,entry,mark,prev_szi,prev_ts FROM {tbl} WHERE ts>? AND coin IN ({','.join('?' * len(coins))}) ORDER BY ts"
        rows = conn_.execute(q, (cur, *coins)).fetchall(); mx = cur
        for r in rows:
            mx = max(mx, r["ts"]); coin = r["coin"]; mk = r["mark"]; prev = r["prev_szi"] or 0.0; new = r["szi"]
            if not mk or mk <= 0 or abs(new - prev) < 1e-12: continue
            gap = (r["ts"] - r["prev_ts"]) / 1000 if r["prev_ts"] else None
            if gap is not None and gap > 6 * 3600: continue      # 观测间隔 >6h, 变化时点不可信, 不出事件
            parts = []
            if prev * new < 0: parts = [("long" if prev > 0 else "short", "cut", abs(prev)), ("long" if new > 0 else "short", "add", abs(new))]
            else:
                side = "long" if (new if new != 0 else prev) > 0 else "short"
                parts = [(side, "add" if abs(new) > abs(prev) else "cut", abs(abs(new) - abs(prev)))]
            ref = M.mark_of(coin, ch, cw)
            for side, act, sz in parts:
                usd = sz * mk
                if usd < FLOW_MIN[coin]: continue
                buying = (side == "long") == (act == "add")
                t0 = r["prev_ts"] or (r["ts"] - 3600_000)
                fl = match_fills(src, coin, r["addr"], buying, t0, r["ts"], ch, cw)
                if fl:
                    fsz = sum(f["sz"] for f in fl); vw = sum(f["px"] * f["sz"] for f in fl) / fsz; fts = fl[-1]["ts"]
                    ratio = fsz / sz; fmatch = "full" if 0.8 <= ratio <= 1.25 else "partial"
                    px, pxb = vw, "fill_vwap"
                else: fts = None; fsz = 0; ratio = None; fmatch = "none"; px, pxb = mk, "mark_at_observation"
                posnow = (ch if src == "xyz" else cw).execute("SELECT liq,entry,szi,ts FROM " + ("pos_now" if src == "xyz" else "m_pos_now") + " WHERE addr=? AND coin=?", (r["addr"], coin)).fetchone()
                liq = None
                if posnow and (posnow["szi"] > 0) == (side == "long") and M.valid_liq(side, posnow["liq"], mk): liq = posnow["liq"]
                ev = mk_event("whale_flow", coin, "Hyperliquid", fts or r["ts"], px, ref[0] if ref else None, ref[1] if ref else None, usd, side,
                              "Hyperliquid info:clearinghouseState 轮询差分(position change)" + ("; fill_ts 来自 xyz WS trades(hl.db.fills)" if src == "xyz" else "; fill_ts 仅能匹配 WS trades 大额成交(m_big)"),
                              side_basis="position_szi_sign", sample_n=1, coverage=cov_obj(coin, side), action=act, fill_ts=fts, observed_ts=r["ts"], px_basis=pxb,
                              fill_match=fmatch, fill_sz_ratio=None if ratio is None else round(ratio, 3), observed_gap_s=gap, addr=r["addr"], liq_px=rnd(liq), liq_px_basis="current_position_liq (null=无/不可用)",
                              entry_px=rnd(r["entry"]), pos_usd_after=round(abs(new) * mk, 2), threshold_usd=FLOW_MIN[coin])
                emit(f"wf:{src}:{r['addr']}:{coin}:{r['ts']}:{act}:{side}", ev)
        cur_set("flow_" + src, mx)

# ---------------- 3) HL 已确认强平 ----------------
def gen_hl_liq(comps, ch, cw):
    if not ok(comps, "hlmain"): STATE["suppressed"]["hl_liq"] = "hlmain 非 ok"; return
    STATE["suppressed"].pop("hl_liq", None)
    cur = cur_get("hl_liq", W.now_ms() - 3600_000)
    rows = cw.execute("SELECT * FROM hl_liq WHERE collected>? AND status='confirmed' AND usd>=? ORDER BY collected", (cur, HLLIQ_MIN)).fetchall(); mx = cur
    for r in rows:
        mx = max(mx, r["collected"])
        if r["coin"] not in HL_COINS: continue      # 只导出 8 个监控标的(原先 kPEPE/xyz:GOOGL 等会混入)
        ref = M.mark_of(r["coin"], ch, cw)
        fresh = ref and W.now_ms() - ref[1] < M.STALE_MARK_MS
        ev = mk_event("hl_liq", r["coin"], "Hyperliquid", r["ts"], r["px"], ref[0] if fresh else None, ref[1] if fresh else None, r["usd"], r["side"], r["src"],
                      side_basis="fill_dir(Long/Short Liquidated)", sample_n=1, addr=r["addr"], sz=r["sz"], threshold_usd=HLLIQ_MIN, coverage=None)
        emit("hl:" + r["k"], ev)
    cur_set("hl_liq", mx)

# ---------------- 4) CEX 强平 / 大单 ----------------
def cex_ref(base, ch, cw):
    hc = {v: k for k, v in W.XYZ_ALIAS.items()}.get(base, base); m = M.mark_of(hc, ch, cw)
    if m and W.now_ms() - m[1] < M.STALE_MARK_MS: return m[0], m[1], f"Hyperliquid mark({hc})"
    return None, None, None

def gen_cex(comps, ch, cw):
    now = W.now_ms()
    liq_src = [n for n in comps if n in ("cex:okx_rest_liq", "cex:okx_ws", "cex:gate", "cex:dydx", "cex:deribit_trades")]
    fresh = [n for n in liq_src if ok(comps, n)]; stale = [n for n in liq_src if not ok(comps, n)]
    if not fresh: STATE["suppressed"]["cex_liq"] = "全部强平源非 ok"; return
    STATE["suppressed"].pop("cex_liq", None)
    covobj = dict(sources_ok=fresh, sources_stale_or_down=stale, venues_not_connected=BLOCKED, note="OKX 为主, Gate/dYdX/Deribit 为辅; Binance/Bybit 未接入, 合计偏低")
    # 突发: 已闭合 5 分钟桶
    end_ok = (now - 45_000) // BURST_MS * BURST_MS            # 小于该时刻的桶已闭合 45s
    cur = cur_get("burst", end_ok - 30 * 60_000); cur = max(cur, end_ok - 30 * 60_000)
    if cur < end_ok:
        for base in CEX_BASES:
            rows = cw.execute("SELECT venue,ts,side,px,usd,src FROM cex_liq WHERE coin=? AND ts>=? AND ts<?", (base, cur, end_ok)).fetchall()
            buckets = {}
            for r in rows: buckets.setdefault((r["ts"] // BURST_MS * BURST_MS, r["side"]), []).append(r)
            ref, rts, rsrc = cex_ref(base, ch, cw)
            for (bt, side), rs in buckets.items():
                usd = sum(x["usd"] for x in rs)
                if usd < BURST_MIN[base]: continue
                vw = sum(x["px"] * x["usd"] for x in rs) / usd; byv = {}
                for x in rs: byv[x["venue"]] = round(byv.get(x["venue"], 0) + x["usd"], 2)
                ev = mk_event("cex_liq_burst", base, "+".join(sorted(byv)), bt + BURST_MS, vw, ref, rts, usd, side, "; ".join(sorted({x["src"] for x in rs})),
                              side_basis="exchange_reported(OKX posSide / Gate size 符号 / Deribit M-T / dYdX taker 推断)", sample_n=len(rs), window_ms=BURST_MS, window_start_ts=bt,
                              usd_by_venue=byv, max_single_usd=round(max(x["usd"] for x in rs), 2), coverage=covobj, ref_px_src=rsrc, threshold_usd=BURST_MIN[base])
                emit(f"burst:{base}:{side}:{bt}", ev)
        cur_set("burst", end_ok)
    # 单笔大额强平 + 大成交(按新采集时间游标)
    cur = cur_get("cexbig", now - 30 * 60_000); cur = max(cur, now - 30 * 60_000)
    for base in CEX_BASES:
        ref, rts, rsrc = cex_ref(base, ch, cw)
        for r in cw.execute("SELECT * FROM cex_liq WHERE coin=? AND collected>? AND usd>=?", (base, cur, CEXLIQ_BIG[base])).fetchall():
            ev = mk_event("cex_liq_big", base, r["venue"], r["ts"], r["px"], ref, rts, r["usd"], r["side"], r["src"], side_basis="exchange_reported", sample_n=1, inst=r["inst"], qty=r["qty"],
                          ref_px_src=rsrc, threshold_usd=CEXLIQ_BIG[base], coverage=None)
            emit(f"cl:{r['venue']}:{r['k']}", ev)
        if ok(comps, "cex:okx_ws") or ok(comps, "cex:deribit_trades"):
            for r in cw.execute("SELECT * FROM cex_big WHERE coin=? AND ts>? AND usd>=?", (base, cur, CEXBIG_MIN[base])).fetchall():
                ev = mk_event("cex_big_trade", base, r["venue"], r["ts"], r["px"], ref, rts, r["usd"], None, r["src"], side_basis="none(taker 方向不等于持仓方向)", taker_side=r["side"],
                              sample_n=1, qty=r["qty"], ref_px_src=rsrc, threshold_usd=CEXBIG_MIN[base], coverage=None)
                emit(f"cb:{r['venue']}:{r['k']}", ev)
    cur_set("cexbig", now)

# ---------------- 主循环 ----------------
def tick():
    ch = W.hlro(); cw = W.wconn(ro=True)
    try:
        hd = health(); comps = hd["components"]
        for name, fn in (("clusters", gen_clusters), ("flow", gen_flow), ("hl_liq", gen_hl_liq), ("cex", gen_cex)):
            try: fn(comps, ch, cw); STATE["errors"].pop(name, None)
            except Exception as e: STATE["errors"][name] = repr(e)[:200]; W.log(COMP, name, "err", traceback.format_exc()[-400:])
        conn.commit()
        hd["events_emitted_since_start"] = STATE["emitted"]; hd["events_suppressed"] = STATE["suppressed"]; hd["errors"] = STATE["errors"]
        tmp = HEALTH_FILE + ".tmp"; open(tmp, "w").write(json.dumps(hd, ensure_ascii=False, indent=1)); os.replace(tmp, HEALTH_FILE)
        return hd
    finally: ch.close(); cw.close()

def main():
    global conn, fh
    os.makedirs(W.SHARED, exist_ok=True); conn = W.winit(); fh = open(EV_FILE, "a", buffering=1)
    from wreadme import TEXT; open(README, "w").write(TEXT)
    W.log(COMP, "启动"); last_cov = 0; last_prune = 0
    while True:
        t = time.time()
        try:
            hd = tick()
            if t - last_cov > 30:
                last_cov = t; tmp = COV_FILE + ".tmp"; open(tmp, "w").write(json.dumps(coverage_file(), ensure_ascii=False, indent=1)); os.replace(tmp, COV_FILE)
            if t - last_prune > 3600:
                last_prune = t; conn.execute("DELETE FROM ev WHERE ts<? AND key NOT LIKE 'cursor:%'", (W.now_ms() - 14 * 86400_000,)); conn.commit()
            W.heartbeat(conn, COMP, "ok", emitted=STATE["emitted"], errors=STATE["errors"])
        except Exception as e: W.log(COMP, "tick err", traceback.format_exc()[-500:])
        time.sleep(max(1, 10 - (time.time() - t)))

if __name__ == "__main__":
    while True:
        try: main()
        except Exception as e: print("崩溃重启", repr(e), flush=True); time.sleep(5)
