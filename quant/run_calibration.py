"""Final calibration run for price_move. Offline; reads data/*.csv only; writes data/calibration_results.json."""
import json, math, datetime as dt, numpy as np
import price_move as pm, price_move_backtest as B

CRYPTO = ["BTC", "ETH", "HYPE", "ZEC"]
CST = B.CST
T_TODAY = int(dt.datetime(2026, 10, 27, 18, 0, tzinfo=CST).timestamp() * 1000)

def chosen_params(sig, z_watch=3.5):
    z = 5.0
    return pm.Params(z_strong={5: z, 15: z, 30: z}, z_watch={5: z_watch, 15: z_watch, 30: z_watch},
                     z_sync=3.0, sync_min_coins=2, sync_windows=(15, 30), sync_floor_k=2.0,
                     floor_k=2.0, watch_floor_k=1.2, esc_z=5.0, esc_min_bps=15.0, sigma_ref=sig)

def gold_params(sig, z_watch=3.5):
    z = 5.0
    return pm.Params(z_strong={5: z, 15: z, 30: z}, z_watch={5: z_watch, 15: z_watch, 30: z_watch},
                     floor_k=3.0, watch_floor_k=1.8, esc_z=5.0, esc_min_bps=10.0, sigma_ref=sig)

def today_first(alerts, ts_start=T_TODAY, until=None, bar_ms=60_000):
    out = {}
    for a in alerts:
        if a["ts"] < ts_start: continue
        if until and a["ts"] > until: continue
        key = a["coin"] + "|" + a["tier"] + ("|esc" if a["escalation"] else "")
        if key not in out: out[key] = (B.fmt(a["ts"])[6:], a["window_min"], a["z"], a["move_bps"], a["via_sync"])
    return out

def daily_counts(alerts_or_pushes, ts_list_start, ts_end):
    d = {}
    for x in alerts_or_pushes:
        d[B.day_key(x["ts"])] = d.get(B.day_key(x["ts"]), 0) + 1
    return d

def pct(v, q): return float(np.percentile(v, q))

def main():
    R = {}
    # ---------------- crypto, OKX 30d ----------------
    ts, close = B.load("okx", CRYPTO + ["GOLD"])
    R["coverage_okx"] = B.coverage(ts, close); R["okx_range"] = [B.fmt(ts[0]), B.fmt(ts[-1])]
    base = pm.Params()
    sig = {c: pm.median_sigma(close[c], base) for c in close}
    R["sigma_ref_bps_per_min"] = {c: round(v * 1e4, 3) for c, v in sig.items()}
    start_i = 1470; days = (len(ts) - start_i) / 1440; R["eval_days"] = round(days, 2)
    R["eval_range"] = [B.fmt(ts[start_i]), B.fmt(ts[-1])]
    cc = {c: close[c] for c in CRYPTO}
    stats_c = {c: pm.window_stats(cc[c], base) for c in CRYPTO}
    out_w = {}
    for zw in (3.0, 3.5, 4.0):
        p = chosen_params(sig, zw)
        al = pm.run(ts, cc, p, start_i=start_i, stats=stats_c)
        out_w[zw] = round(sum(1 for a in al if a["tier"] == "watch") / days, 2)
    R["watch_per_day_by_zwatch"] = out_w
    p_c = chosen_params(sig, 3.5)
    al_c = pm.run(ts, cc, p_c, start_i=start_i, stats=stats_c)
    st_c = [a for a in al_c if a["tier"] == "strong"]
    pu_c = [x for x in pm.merge_pushes(al_c) if x["group"] == "crypto"]
    R["crypto"] = dict(
        strong_alerts_per_day=round(len(st_c) / days, 2),
        per_coin_per_day={c: round(sum(1 for a in st_c if a["coin"] == c) / days, 2) for c in CRYPTO},
        escalations_per_day=round(sum(a["escalation"] for a in st_c) / days, 2),
        sync_path_share=round(sum(1 for a in st_c if a["via_sync"]) / max(1, len(st_c)), 2),
        merged_pushes_per_day=round(len(pu_c) / days, 2),
        pushes_with_ncoins={n: sum(1 for x in pu_c if len(x["coins"]) == n) for n in (1, 2, 3, 4)},
        watch_per_day=round(sum(1 for a in al_c if a["tier"] == "watch") / days, 2),
        today=today_first(al_c, until=int(dt.datetime(2026, 10, 27, 18, 56, tzinfo=CST).timestamp() * 1000)))
    # ---------------- gold OKX 30d ----------------
    gc = {"GOLD": close["GOLD"]}
    stats_g = {"GOLD": pm.window_stats(gc["GOLD"], base)}
    p_g = gold_params(sig, 3.5)
    al_g = pm.run(ts, gc, p_g, start_i=start_i, stats=stats_g)
    st_g = [a for a in al_g if a["tier"] == "strong"]
    R["gold_okx"] = dict(strong_per_day=round(len(st_g) / days, 2), esc_per_day=round(sum(a["escalation"] for a in st_g) / days, 2),
                         watch_per_day=round(sum(1 for a in al_g if a["tier"] == "watch") / days, 2),
                         today=today_first(al_g))
    # ---------------- cap binding ----------------
    pu_g = pm.merge_pushes(al_g)
    allp = sorted(pu_c + pu_g, key=lambda x: x["ts"])
    R["cap"] = dict(
        crypto_dropped_per_day_2ph=round(pm.cap_binding(pu_c, 2) / days, 2), crypto_dropped_total=pm.cap_binding(pu_c, 2),
        all_dropped_per_day_2ph=round(pm.cap_binding(allp, 2) / days, 2), all_dropped_total=pm.cap_binding(allp, 2),
        total_pushes=len(allp), pushes_per_day_total=round(len(allp) / days, 2))
    hrs = {}
    for x in allp: hrs[x["ts"] // 3_600_000] = hrs.get(x["ts"] // 3_600_000, 0) + 1
    R["cap"]["clock_hours_with_push"] = len(hrs)
    R["cap"]["clock_hours_gt2"] = sum(1 for v in hrs.values() if v > 2)
    R["cap"]["max_pushes_in_clock_hour"] = max(hrs.values())
    R["cap"]["hours_per_day_gt2"] = round(R["cap"]["clock_hours_gt2"] / days, 2)
    # ---------------- clustering ----------------
    dk = [B.day_key(t) for t in ts[start_i:]]
    alld = sorted(set(dk))
    r1 = np.log(close["BTC"][start_i:] / np.roll(close["BTC"], 1)[start_i:])
    dvol = {}
    for d in alld:
        m = np.array([x == d for x in dk]); n = int(m.sum())
        if n >= 1200: dvol[d] = float(np.nanstd(r1[m]) * math.sqrt(1440) * 1e4)
    cnt = {d: 0 for d in dvol}
    for x in allp:
        k = B.day_key(x["ts"])
        if k in cnt: cnt[k] += 1
    order = sorted(dvol, key=lambda d: -dvol[d]); k20 = max(1, round(len(order) * 0.2))
    tot = sum(cnt.values())
    top_vol = order[:k20]; top_cnt = sorted(cnt, key=lambda d: -cnt[d])[:3]
    import pandas as pd
    rho_v = float(pd.Series([dvol[d] for d in order]).rank().corr(pd.Series([cnt[d] for d in order]).rank()))
    R["clustering"] = dict(n_days=len(dvol), total_pushes_in_days=tot, top20pct_vol_days=top_vol,
                           share_in_top20pct_vol_days=round(sum(cnt[d] for d in top_vol) / max(1, tot), 2),
                           top3_count_days={d: cnt[d] for d in top_cnt}, share_top3_count_days=round(sum(cnt[d] for d in top_cnt) / max(1, tot), 2),
                           daily_push_counts=cnt, median_daily=float(np.median(list(cnt.values()))), max_daily=max(cnt.values()),
                           days_zero=sum(1 for v in cnt.values() if v == 0), spearman_rho_vol_vs_count=round(rho_v, 2), n_for_rho=len(order),
                           btc_daily_vol_bps_top=[(d, round(dvol[d])) for d in order[:6]], median_daily_vol_bps=round(float(np.median(list(dvol.values()))), 0))
    # ---------------- forward look ----------------
    def lead(x): return x["first"]
    fl_c = B.forward(close, [lead(x) for x in pu_c if not lead(x)["escalation"]])
    fl_g = B.forward(close, [lead(x) for x in pu_g if not lead(x)["escalation"]])
    R["forward"] = dict(crypto_push_lead_alert=fl_c, gold=fl_g)
    # ---------------- missed moves ----------------
    mm = B.missed_report(close, ts, al_c, CRYPTO, start_i, k=10) + B.missed_report(close, ts, al_g, ["GOLD"], start_i, k=10)
    R["top_moves_30m"] = mm
    R["missed_moves"] = [m for m in mm if m["strong"] is None]
    R["n_top_moves"] = len(mm)
    json.dump(R, open(B.os.path.join(B.DATA, "calibration_results.json"), "w"), indent=1, default=str)
    return R

if __name__ == "__main__":
    R = main()
    print(json.dumps({k: v for k, v in R.items() if k not in ("top_moves_30m", "missed_moves")}, indent=1, default=str)[:9000])
    print("TOP MOVES (strong catch?)")
    for m in R["top_moves_30m"]: print(m)
