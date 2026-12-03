"""Cross-checks: (1) larger missed-move list on OKX 30d; (2) HL 1m 3.5d re-run incl. today's first triggers;
(3) HL 5m ~17d for SP500/XYZ100/CL/GOLD rates; (4) live-spliced replay (HL 1m history + live 20s mids per minute)."""
import json, math, datetime as dt, numpy as np
import price_move as pm, price_move_backtest as B
import run_calibration as RC

R = {}
CRYPTO = RC.CRYPTO
END_TODAY = int(dt.datetime(2026, 10, 27, 18, 56, tzinfo=B.CST).timestamp() * 1000)

# ---- (1) bigger missed list
ts, close = B.load("okx", CRYPTO + ["GOLD"])
base = pm.Params(); sig = {c: pm.median_sigma(close[c], base) for c in close}
start_i = 1470; days = (len(ts) - start_i) / 1440
cc = {c: close[c] for c in CRYPTO}
al_c = pm.run(ts, cc, RC.chosen_params(sig), start_i=start_i)
al_g = pm.run(ts, {"GOLD": close["GOLD"]}, RC.gold_params(sig), start_i=start_i)
rows = B.missed_report(close, ts, al_c, CRYPTO, start_i, k=40) + B.missed_report(close, ts, al_g, ["GOLD"], start_i, k=40)
R["moves_checked"] = len(rows)
R["by_coin"] = {}
for c in CRYPTO + ["GOLD"]:
    rr = [r for r in rows if r["coin"] == c]
    R["by_coin"][c] = dict(n=len(rr), missed_strong=sum(1 for r in rr if r["strong"] is None),
                          min_abs_bps_checked=min(abs(r["bps"]) for r in rr),
                          late=sum(1 for r in rr if r["strong"] is not None and r["lead_min"] < 0))
R["missed"] = sorted([r for r in rows if r["strong"] is None], key=lambda r: -abs(r["bps"]))
lead = [r["lead_min"] for r in rows if r["strong"] is not None]
R["lead_min_quantiles"] = dict(n=len(lead), p25=float(np.percentile(lead, 25)), median=float(np.median(lead)), p75=float(np.percentile(lead, 75)))

# ---- (2) HL 1m
tsh, ch = B.load("hl", CRYPTO + ["GOLD", "SP500", "XYZ100", "CL"])
R["hl1m_range"] = [B.fmt(tsh[0]), B.fmt(tsh[-1])]; R["hl1m_cov"] = B.coverage(tsh, ch)
sigh = {c: pm.median_sigma(ch[c], base) for c in ch}
R["hl1m_sigma_bps"] = {c: round(v * 1e4, 3) for c, v in sigh.items()}
# use the OKX-derived sigma_ref for crypto/gold (calibration table), HL-derived for the 3 other xyz coins
sig_use = dict(sig); sig_use.update({c: sigh[c] for c in ("SP500", "XYZ100", "CL")})
si = 1470
R["hl1m_eval_days"] = round((len(tsh) - si) / 1440, 2)
alh_c = pm.run(tsh, {c: ch[c] for c in CRYPTO}, RC.chosen_params(sig_use), start_i=si)
R["hl1m_crypto_today"] = RC.today_first(alh_c, until=END_TODAY)
R["hl1m_crypto_pushes_per_day"] = round(len([x for x in pm.merge_pushes(alh_c)]) / R["hl1m_eval_days"], 2)
R["hl1m_crypto_strong_per_day"] = round(sum(1 for a in alh_c if a["tier"] == "strong") / R["hl1m_eval_days"], 2)
# same window OKX for comparison
j0 = int(np.searchsorted(ts, tsh[si]))
alo = pm.run(ts, cc, RC.chosen_params(sig), start_i=max(j0, start_i))
R["okx_same_window_pushes_per_day"] = round(len(pm.merge_pushes(alo)) / ((len(ts) - max(j0, start_i)) / 1440), 2)
R["hl1m_gold_xyz_today"] = {}
for c in ("GOLD", "SP500", "XYZ100", "CL"):
    al = pm.run(tsh, {c: ch[c]}, RC.gold_params(sig_use), start_i=si)
    R["hl1m_gold_xyz_today"][c] = dict(strong_per_day=round(sum(1 for a in al if a["tier"] == "strong") / R["hl1m_eval_days"], 2),
                                      first_today=RC.today_first(al, until=END_TODAY))

# ---- (3) HL 5m
ts5, c5 = B.load("hl", ["GOLD", "SP500", "XYZ100", "CL", "BTC"], iv="5m")
R["hl5m_range"] = [B.fmt(ts5[0]), B.fmt(ts5[-1])]; R["hl5m_cov"] = B.coverage(ts5, c5)
s5 = 288 + 6
d5 = (len(ts5) - s5) / 288
R["hl5m_eval_days"] = round(d5, 2)
R["hl5m"] = {}
for c in ("GOLD", "SP500", "XYZ100", "CL"):
    sg = pm.median_sigma(c5[c], base, bar_min=5)
    al = pm.run(ts5, {c: c5[c]}, RC.gold_params({c: sg}), start_i=s5, bar_min=5)
    st = [a for a in al if a["tier"] == "strong"]
    R["hl5m"][c] = dict(sigma_bps_per_min=round(sg * 1e4, 3), strong_per_day=round(len(st) / d5, 2),
                       esc_per_day=round(sum(a["escalation"] for a in st) / d5, 2), watch_per_day=round(sum(1 for a in al if a["tier"] == "watch") / d5, 2),
                       pushes_per_day=round(len(st) / d5, 2))
# xyz combined pushes/day on 5m grid (4 instruments)
allx = []
for c in ("GOLD", "SP500", "XYZ100", "CL"):
    sg = pm.median_sigma(c5[c], base, bar_min=5)
    allx += [a for a in pm.run(ts5, {c: c5[c]}, RC.gold_params({c: sg}), start_i=s5, bar_min=5) if a["tier"] == "strong"]
R["hl5m_xyz_total_strong_per_day"] = round(len(allx) / d5, 2)
# crypto BTC check on same 5m grid for resolution sensitivity: pm run on 5m BTC alone (z only)
# ---- (4) live-spliced replay
import os
live = {}
for c, f in (("BTC", "BTC"), ("ETH", "ETH"), ("HYPE", "HYPE"), ("ZEC", "ZEC"), ("GOLD", "xyz_GOLD"), ("SP500", "xyz_SP500"), ("XYZ100", "xyz_XYZ100"), ("CL", "xyz_CL")):
    p = f"/workspace/shared/depth/{f}.jsonl"
    if not os.path.exists(p): continue
    rows_ = [json.loads(l) for l in open(p)]
    rows_ = [r for r in rows_ if r.get("ok") and not r.get("stale") and r.get("mid")]
    if not rows_: continue
    byminute = {}
    for r in rows_: byminute[r["ts"] // 60000 * 60000] = r["mid"]   # last mid within the minute
    live[c] = byminute
R["live_first_ts"] = {c: B.fmt(min(v)) for c, v in live.items()}
R["live_n_minutes"] = {c: len(v) for c, v in live.items()}
# splice: HL 1m candle closes before the first live minute, then live mids
sp = {}
for c in live:
    t0 = min(live[c]); arr = ch[c].copy()
    for i, t in enumerate(tsh):
        if t >= t0 and (t in live[c]): arr[i] = live[c][t]
        elif t >= t0: arr[i] = np.nan
    sp[c] = arr
# live bar timestamp: minute label t holds the last mid within minute [t, t+60s)
lc = [c for c in CRYPTO if c in sp]
al_l = pm.run(tsh, {c: sp[c] for c in lc}, RC.chosen_params(sig_use), start_i=int(np.searchsorted(tsh, dt.datetime(2026, 10, 27, 17, 30, tzinfo=B.CST).timestamp() * 1000)))
R["live_spliced_crypto_today"] = RC.today_first(al_l, until=END_TODAY)
R["live_spliced_gold_today"] = RC.today_first(pm.run(tsh, {"GOLD": sp["GOLD"]}, RC.gold_params(sig_use), start_i=int(np.searchsorted(tsh, dt.datetime(2026, 10, 27, 17, 30, tzinfo=B.CST).timestamp() * 1000))), until=END_TODAY) if "GOLD" in sp else None
json.dump(R, open(B.os.path.join(B.DATA, "crosscheck_results.json"), "w"), indent=1, default=str)
print(json.dumps({k: v for k, v in R.items() if k != "missed"}, indent=1, default=str))
print("MISSED"); [print(m) for m in R["missed"]]
