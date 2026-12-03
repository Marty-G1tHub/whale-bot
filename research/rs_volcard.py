"""rs_volcard: (1) 1 分钟 HL mark bar 档案 (DB 只保留 7 天, 评估需要自己的价格档案);
(2) 每整点波动/区间状态卡 (资金费极端 + 已实现波动), 只描述状态, 不预测方向。
只读 DB; 追加写 data/bars_1m/YYYYMM.jsonl 与 data/volcard.jsonl。缺失 = null。预注册: research_advanced/preregistration.md §0 §1"""
import argparse, math, time
from common import *

NAME = "rs_volcard"; OUT = os.path.join(DATA, "volcard.jsonl"); COINS = CRYPTO + XYZ
BAR_LAG = 90_000; HIST_N = 30 * 24; MIN_HIST = 168

def bar_path(t): return os.path.join(DATA, "bars_1m", dt.datetime.fromtimestamp(t / 1000, dt.UTC).strftime("%Y%m") + ".jsonl")

def do_bars(st):
    upto = (now_ms() - BAR_LAG) // MIN * MIN   # 最后一个已收盘分钟起点(不含)
    for coin in COINS:
        last = st["bar_last"].get(coin)
        if last is None:
            src, path, tbl = marks_src(coin); c = ro(path)
            mn = c.execute(f"SELECT min(ts) FROM {tbl} WHERE coin=?", (coin,)).fetchone()[0]; c.close()
            if mn is None: continue
            last = mn // MIN * MIN - MIN
        t0 = last + MIN
        if t0 >= upto: continue
        t1 = min(upto, t0 + 2 * DAY)
        b = bars_1m(coin, t0, t1); src = marks_src(coin)[0]
        rows = [{"t": m, "coin": coin, "px": b[m], "src": src} for m in sorted(b)]
        byf = {}
        for r in rows: byf.setdefault(bar_path(r["t"]), []).append(r)
        for p, rr in byf.items(): append(p, rr)
        st["bar_last"][coin] = t1 - MIN

def rv_range(bars, t_end, hours):
    n = hours * 60; mins = [t_end - (i + 1) * MIN for i in range(n)][::-1]   # (t_end-W, t_end] 的分钟起点
    px = [bars.get(m) for m in mins]; have = sum(p is not None for p in px); cov = have / n
    if cov < 0.80: return None, None, round(cov, 3)
    r2 = [math.log(b / a) ** 2 for a, b in zip(px, px[1:]) if a and b]
    vals = [p for p in px if p]
    return math.sqrt(sum(r2)), math.log(max(vals) / min(vals)), round(cov, 3)

def fund_at(c, coin, B):
    r = c.execute("SELECT ts, funding, oi_coin, mark FROM m_marks WHERE coin=? AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (coin, B, B - 10 * MIN)).fetchone()
    return r
def cex_fund_at(c, coin, B):
    out = {}
    for v, ts, rate, ih in c.execute("SELECT venue, ts, rate, interval_h FROM cex_fund WHERE coin=? AND ts<=? AND ts>? ORDER BY ts", (coin, B, B - 30 * MIN)).fetchall():
        out[v] = {"hourly": rate / ih if (rate is not None and ih) else None, "ts": ts}
    return out
def cz_fund_at(coin, B):
    p = os.path.join(CZ, f"{coin}USDT_PERP.A.snapshot.jsonl"); best = None
    try:
        with open(p) as f:
            for ln in f:
                try: j = json.loads(ln)
                except Exception: continue
                ft = j.get("fetch_ts") or 0
                if B - 10 * MIN < ft <= B: best = j
                elif ft > B: break
    except FileNotFoundError: return None
    if not best: return None
    v = (best.get("funding_rate_pct") or {}); return {"funding_rate_pct": v.get("value") if v.get("ok") else None, "fetch_ts": best["fetch_ts"]}

def card(coin, rv24, rvp, rng, f, fp, ext):
    s = f"{coin} | RV24h " + (f"{rv24*100:.2f}%" if rv24 is not None else "null") + (f" (30d分位 {rvp:.2f})" if rvp is not None else " (分位: 历史不足)")
    s += " | 过去24h区间 " + (f"{rng*100:.2f}%" if rng is not None else "null")
    if not coin.startswith("xyz:"):
        s += " | HL资金费 " + (f"{f*100:.4f}%/h" if f is not None else "null") + (f" 分位 {fp:.2f}" if fp is not None else " 分位: 历史不足")
        s += " | 资金费状态: " + {True: "极端", False: "正常", None: "未知(历史不足/缺失)"}[ext]
    return s + " | 只描述波动状态, 不预测方向"

def do_hours(st):
    now = now_ms(); hist = st.setdefault("hist", {})
    nxt = st.get("hour_last")
    if nxt is None:
        c = ro(WHALE); mn = c.execute("SELECT min(ts) FROM m_marks WHERE coin='BTC'").fetchone()[0]; c.close()
        nxt = (mn // HOUR) * HOUR
    B = nxt + HOUR
    while B <= now - 60_000:
        rows = []; cw = ro(WHALE)
        try:
            for coin in COINS:
                bars = bars_1m(coin, B - DAY, B + 1)   # 用 ts<=B 的 mark: 分钟起点 < B
                bars = {m: p for m, p in bars.items() if m < B}
                rv1, _, cv1 = rv_range(bars, B, 1); rv4, _, cv4 = rv_range(bars, B, 4); rv24, rng24, cv24 = rv_range(bars, B, 24)
                h = hist.setdefault(coin, {"f": [], "okx": [], "rv": []})
                f = fr = okx = czf = None; extra = {}
                if not coin.startswith("xyz:"):
                    fr = fund_at(cw, coin, B); f = fr[1] if fr else None
                    cf = cex_fund_at(cw, coin, B); okx = (cf.get("OKX") or {}).get("hourly")
                    czf = cz_fund_at(coin, B)
                    extra = {"funding_cex_hourly": {v: d["hourly"] for v, d in cf.items()},
                             "funding_cex_median_hourly": median(d["hourly"] for d in cf.values()),
                             "funding_cz_binance_pct_raw": czf["funding_rate_pct"] if czf else None,
                             "hl_oi_usd": (fr[2] * fr[3]) if fr and fr[2] is not None and fr[3] else None}
                fh = [x for x in h["f"] if x is not None]; oh = [x for x in h["okx"] if x is not None]; rh = [x for x in h["rv"] if x is not None]
                fp = pctl(fh, f) if len(fh) >= MIN_HIST else None
                op = pctl(oh, okx) if len(oh) >= MIN_HIST else None
                rvp = pctl(rh, rv24) if len(rh) >= MIN_HIST else None
                ext = None if fp is None else (fp >= 0.9 or fp <= 0.1)
                row = {"schema": 1, "rec": "volcard", "ts": B, "ts_iso": iso(B), "written_ms": now_ms(), "late_s": round((now_ms() - B) / 1000),
                       "backfill": now_ms() - B > 10 * MIN, "coin": coin, "mark": bars.get(B - MIN),
                       "rv_1h": rv1, "rv_4h": rv4, "rv_24h": rv24, "range_past24h": rng24, "cov_1h": cv1, "cov_4h": cv4, "cov_24h": cv24,
                       "rv_24h_pctl30d": rvp, "rv_hist_n": len(rh),
                       "funding_hl_hourly": f, "funding_hl_pctl30d": fp, "funding_hist_n": len(fh),
                       "funding_okx_hourly": okx, "funding_okx_pctl30d": op, "funding_extreme": ext,
                       "funding_extreme_side": None if ext is None else ("high" if fp >= 0.9 else "low" if fp <= 0.1 else None), **extra,
                       "card": card(coin, rv24, rvp, rng24, f, fp, ext),
                       "src": {"price": marks_src(coin)[0] + " (1m last mark)", "funding_hl": None if coin.startswith("xyz:") else "whale.db m_marks.funding (hourly)",
                               "funding_cex": None if coin.startswith("xyz:") else "whale.db cex_fund rate/interval_h", "funding_cz": None if coin.startswith("xyz:") else "shared/coinalyze snapshot funding_rate_pct (Binance, 原始%)"}}
                rows.append(clean(row))
                for k, v in (("f", f), ("okx", okx), ("rv", rv24)):
                    h[k].append(v); h[k] = h[k][-HIST_N:]
        finally: cw.close()
        append(OUT, rows); st["hour_last"] = B; save_state(NAME, st)
        log(NAME, "hour", iso(B), "rows", len(rows), "backfill" if rows and rows[0]["backfill"] else "")
        B += HOUR

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--loop", type=int, default=30); ap.add_argument("--once", action="store_true"); a = ap.parse_args()
    pidfile(NAME); st = load_state(NAME, {"bar_last": {}}); st.setdefault("bar_last", {})
    log(NAME, "start pid", os.getpid())
    while True:
        try: do_bars(st); save_state(NAME, st); do_hours(st)
        except Exception as e:
            import traceback; log(NAME, "ERR", repr(e)); traceback.print_exc()
        if a.once: break
        time.sleep(a.loop)
main()
