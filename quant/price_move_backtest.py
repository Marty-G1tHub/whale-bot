"""Calibration/backtest for price_move on real 1m candles (OKX 30d; HL ~3.4d cross-check). Offline, read-only."""
import csv, os, sys, json, datetime as dt, math
import numpy as np
import price_move as pm

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CST = dt.timezone(dt.timedelta(hours=8))

def fmt(ms): return dt.datetime.fromtimestamp(ms / 1000, CST).strftime("%m-%d %H:%M")

def load(src, coins, iv="1m"):
    step = int(iv[:-1]) * 60_000
    raw = {}
    for c in coins:
        rows = list(csv.reader(open(os.path.join(DATA, f"{src}_{c}_{iv}.csv"))))[1:]
        if src == "hl":
            rows = rows[:-1]  # last HL candle is still forming
        raw[c] = {int(r[0]): float(r[4]) for r in rows}
    t0 = max(min(v) for v in raw.values()); t1 = min(max(v) for v in raw.values())
    ts = np.arange(t0, t1 + 1, step, dtype=np.int64)
    close = {c: np.array([raw[c].get(int(t), np.nan) for t in ts]) for c in coins}
    return ts, close

def coverage(ts, close):
    return {c: dict(n_expected=len(ts), n_present=int(np.isfinite(v).sum()), missing=int((~np.isfinite(v)).sum()),
                    max_gap_min=int(max_gap(v))) for c, v in close.items()}

def max_gap(v):
    best = cur = 0
    for x in ~np.isfinite(v):
        cur = cur + 1 if x else 0; best = max(best, cur)
    return best

def day_key(ms): return dt.datetime.fromtimestamp(ms / 1000, CST).strftime("%Y-%m-%d")

def per_day(alerts, ts, start_i, end_i):
    ndays = (end_i - start_i) / 1440.0
    return ndays

def forward(close, alerts, horizons=(30, 60)):
    """Descriptive: same-direction return (bps) after first (non-escalation) strong alerts, from alert-minute close."""
    out = {}
    for h in horizons:
        v = []
        for a in alerts:
            i = a["idx"]; c = close[a["coin"]]
            if i + h < len(c) and np.isfinite(c[i]) and np.isfinite(c[i + h]):
                d = 1 if a["direction"] == "up" else -1
                v.append(d * math.log(c[i + h] / c[i]) * 1e4)
        v = np.array(v)
        out[h] = dict(n=len(v)) if len(v) == 0 else dict(
            n=len(v), median=float(np.median(v)), p25=float(np.percentile(v, 25)), p75=float(np.percentile(v, 75)),
            p10=float(np.percentile(v, 10)), p90=float(np.percentile(v, 90)), frac_pos=float((v > 0).mean()))
    return out

def top_moves(close, coin, ts, start_i, k=12, w=30, sep=60):
    c = close[coin]
    ret = np.log(c[w:] / c[:-w]) * 1e4  # ret[j] = move from j to j+w
    idx = np.argsort(-np.nan_to_num(np.abs(ret)))
    chosen = []
    for j in idx:
        if j + w < start_i: continue
        if all(abs(j - q) >= sep for q in chosen):
            chosen.append(int(j))
        if len(chosen) >= k: break
    return [(j, j + w, float(ret[j])) for j in sorted(chosen)]

def missed_report(close, ts, alerts_all, coins, start_i, k=12):
    """For each coin's largest 30-min moves: did a STRONG alert (same coin, same direction) fire in [start-30m, end]?"""
    rows = []
    for c in coins:
        for j0, j1, bps in top_moves(close, c, ts, start_i, k=k):
            d = "up" if bps > 0 else "down"
            hits = [a for a in alerts_all if a["coin"] == c and a["tier"] == "strong" and a["direction"] == d
                    and j0 - 30 <= a["idx"] <= j1]
            wh = [a for a in alerts_all if a["coin"] == c and a["tier"] == "watch" and a["direction"] == d
                  and j0 - 30 <= a["idx"] <= j1]
            rows.append(dict(coin=c, start=fmt(ts[j0]), end=fmt(ts[j1]), bps=round(bps, 1),
                             strong=(fmt(hits[0]["ts"]) if hits else None),
                             lead_min=(int((ts[j1] - hits[0]["ts"]) / 60000) if hits else None),
                             watch=(fmt(wh[0]["ts"]) if wh else None)))
    return rows
