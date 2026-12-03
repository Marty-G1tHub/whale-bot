"""Whale Bot 大户净流向窗口导出 (只读 DB, 不调 API): /workspace/shared/whale/flow_windows.json, 每 60s 原子重写.
来源: whale.db m_pos_hist (主市场 BTC/ETH/HYPE/ZEC) / hl.db pos_hist (xyz). 口径与 wevents.py 的 whale_flow 一致:
  每行 = 某地址相邻两次轮询间某币仓位变化 (prev_szi -> szi); 同向变化: |新|>|旧| 为 add 否则 cut; 跨零(多<->空)拆成 旧方向 cut + 新方向 add;
  usd = 变化张数 * 该行记录的标记价. 不设最小金额(全部样本地址的变化都计), 观测间隔 >6h 的行不计(时点不可信).
  net_long_usd = long_add - long_cut + short_cut - short_add  (多头加仓/空头平仓为正=偏多; 多头减仓/空头加仓为负).
注意: 这是轮询差分(每个地址约每几分钟被轮询一次), 不是逐笔; 窗口内的变化按"被观测到的时刻"归窗, 不是成交时刻.
缺失语义: 数据源不新鲜(最近轮询>300s前 / 标记价过期) -> 该币 stale=true 且各窗口数值为 null; 历史不足以覆盖窗口 -> 该窗口数值 null (span_ok=false);
  数据新鲜且窗口内确无变化 -> 各 usd 为真正的 0, n_changes=0. coverage 为各币最新覆盖率快照(约 300s 更新一次), 取不到则 null.
只读分析, 不下单, 无交易密钥."""
import json, os, sys, time, traceback
import wcommon as W, wmetrics as M

COMP = "wflow"
OUT = os.path.join(W.SHARED, "flow_windows.json")
INTERVAL_S = 60
COINS = ["BTC", "ETH", "HYPE", "ZEC", "xyz:GOLD", "xyz:XYZ100", "xyz:SP500", "xyz:CL"]
WINDOWS = {"5m": 300_000, "15m": 900_000, "30m": 1_800_000}
POLL_FRESH_MS = 300_000
MAX_GAP_S = 6 * 3600

def atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, path)

def flow_rows(conn, tbl, coin, t0, t1):
    return conn.execute(f"SELECT ts,addr,szi,mark,prev_szi,prev_ts FROM {tbl} WHERE coin=? AND ts>? AND ts<=?", (coin, t0, t1)).fetchall()

def agg(rows):
    la = lc = sa = sc = 0.0; n = 0; addrs = set(); nomark = 0; gap = 0
    for r in rows:
        mk = r["mark"]; prev = r["prev_szi"] or 0.0; new = r["szi"]
        if abs(new - prev) < 1e-12: continue
        if not mk or mk <= 0: nomark += 1; continue
        if r["prev_ts"] and (r["ts"] - r["prev_ts"]) / 1000 > MAX_GAP_S: gap += 1; continue
        if prev * new < 0: parts = [("long" if prev > 0 else "short", "cut", abs(prev)), ("long" if new > 0 else "short", "add", abs(new))]
        else:
            side = "long" if (new if new != 0 else prev) > 0 else "short"
            parts = [(side, "add" if abs(new) > abs(prev) else "cut", abs(abs(new) - abs(prev)))]
        for side, act, sz in parts:
            u = sz * mk
            if side == "long":
                if act == "add": la += u
                else: lc += u
            else:
                if act == "add": sa += u
                else: sc += u
        n += 1; addrs.add(r["addr"])
    return dict(long_add_usd=round(la, 2), long_cut_usd=round(lc, 2), short_add_usd=round(sa, 2), short_cut_usd=round(sc, 2),
                net_long_usd=round(la - lc + sc - sa, 2), n_changes=n, n_addrs=len(addrs), n_skipped_no_mark=nomark, n_skipped_gap=gap)

NULL_W = dict(long_add_usd=None, long_cut_usd=None, short_add_usd=None, short_cut_usd=None, net_long_usd=None, n_changes=None, n_addrs=None, n_skipped_no_mark=None, n_skipped_gap=None)

def build(ch, cw, now):
    coins = {}; tmin = {}
    tmin["xyz"] = ch.execute("SELECT MIN(ts) FROM pos_hist").fetchone()[0]
    tmin["main"] = cw.execute("SELECT MIN(ts) FROM m_pos_hist").fetchone()[0]
    lp_x = ch.execute("SELECT MAX(last_poll) FROM addrs").fetchone()[0]
    lp_m = cw.execute("SELECT MAX(last_poll) FROM m_state").fetchone()[0]
    for coin in COINS:
        xyz = M.is_xyz(coin); src = "xyz" if xyz else "main"; conn = ch if xyz else cw; tbl = "pos_hist" if xyz else "m_pos_hist"
        lp = lp_x if xyz else lp_m
        mk = M.mark_of(coin, ch, cw); reasons = []
        if not mk: reasons.append("no_mark")
        elif now - mk[1] > M.STALE_MARK_MS: reasons.append(f"stale_mark_{round((now-mk[1])/1000)}s")
        if not lp or now - lp > POLL_FRESH_MS: reasons.append("poll_stale")
        stale = bool(reasons)
        cov = None
        try:
            c = M.coverage_row(coin, ch, cw)
            if c: cov = dict(long_cov=round(c["long_cov"], 4), short_cov=round(c["short_cov"], 4), age_s=c["age_s"], ts=c["ts"], basis="单边覆盖率=样本方向名义/(OI/2); 约 300s 更新一次")
        except Exception: cov = None
        wins = {}
        for name, w in WINDOWS.items():
            span_ok = bool(tmin[src] and tmin[src] <= now - w)
            if stale or not span_ok: d = dict(NULL_W)
            else: d = agg(flow_rows(conn, tbl, coin, now - w, now))
            d.update(span_ok=span_ok, window_start_ts=now - w, window_end_ts=now); wins[name] = d
        coins[coin] = dict(src=("hl.db pos_hist" if xyz else "whale.db m_pos_hist"), mark=mk[0] if mk else None, mark_ts=mk[1] if mk else None,
                           last_poll_ts=lp, stale=stale, stale_reason=",".join(reasons) or None, coverage=cov, windows=wins)
    return dict(schema="whale_flow_windows/v1", ts=now, as_of=now, interval_s=INTERVAL_S, stale=all(v["stale"] for v in coins.values()),
                definition="net_long_usd = long_add - long_cut + short_cut - short_add (USD, 名义=变化张数*记录的标记价); 正=大户净偏多",
                note="仅样本内地址的轮询差分(地址约每几分钟被轮询一次, 非逐笔), 偏向大户, 非全市场; 窗口按观测时刻归属; stale=true 或 span_ok=false 时数值为 null(不是 0); 新鲜且无变化时为真 0 且 n_changes=0",
                coins=coins)

def run_once():
    ch = W.hlro(); cw = W.wconn(ro=True)
    try: doc = build(ch, cw, W.now_ms())
    finally: ch.close(); cw.close()
    os.makedirs(W.SHARED, exist_ok=True); atomic(OUT, doc); return doc

def replay(t0, t1, coins):
    ch = W.hlro(); cw = W.wconn(ro=True); out = {}
    for coin in coins:
        xyz = M.is_xyz(coin); out[coin] = agg(flow_rows(ch if xyz else cw, "pos_hist" if xyz else "m_pos_hist", coin, t0, t1))
    ch.close(); cw.close(); return out

def main():
    conn = W.winit(); W.log(COMP, "启动 interval", INTERVAL_S)
    while True:
        t = time.time()
        try:
            doc = run_once(); bad = [k for k, v in doc["coins"].items() if v["stale"]]
            W.heartbeat(conn, COMP, "ok" if not bad else "degraded", stale_coins=bad)
        except Exception: W.log(COMP, "err", traceback.format_exc()[-500:])
        time.sleep(max(1, INTERVAL_S - (time.time() - t)))

if __name__ == "__main__":
    if "--once" in sys.argv: print(json.dumps(run_once()["coins"]["BTC"], ensure_ascii=False, indent=1))
    elif "--replay" in sys.argv:   # --replay <start_ms> <end_ms> coin,coin
        a = sys.argv; i = a.index("--replay"); print(json.dumps(replay(int(a[i+1]), int(a[i+2]), a[i+3].split(",")), ensure_ascii=False, indent=1))
    else:
        while True:
            try: main()
            except Exception as e: print("崩溃重启", repr(e), flush=True); time.sleep(5)
