"""Threshold sweep for price_move. Usage: python3 calib_sweep.py crypto|gold"""
import sys, time, itertools, numpy as np
import price_move as pm, price_move_backtest as B

def sweep_crypto(coins):
    ts, close = B.load("okx", coins)
    base = pm.Params()
    sig = {c: pm.median_sigma(close[c], base) for c in coins}
    stats = {c: pm.window_stats(close[c], base) for c in coins}
    start_i = 1440 + 30
    days = (len(ts) - start_i) / 1440
    today0 = int(np.searchsorted(ts, B.dt.datetime(2026, 10, 27, 18, 0, tzinfo=B.CST).timestamp() * 1000))
    print("eval days", round(days, 2), B.fmt(ts[start_i]), "->", B.fmt(ts[-1]))
    print("median sigma1m bps:", {c: round(v * 1e4, 2) for c, v in sig.items()})
    print("zs zsync nmin | crypto strong/day | merged pushes/day | esc/day | watch/day | today first strong")
    for zs, zy, nm in itertools.product((4.5, 5.0, 6.0, 99), (2.5, 3.0, 3.5, 4.0), (2, 3)):
        if zs == 99 and zy == 99: continue
        p = pm.Params(z_strong={5: zs, 15: zs, 30: zs}, z_sync=zy, sync_min_coins=nm, sigma_ref=sig)
        al = pm.run(ts, close, p, start_i=start_i, stats=stats)
        st = [a for a in al if a["tier"] == "strong"]
        pu = pm.merge_pushes(al)
        td = [f"{a['coin']}@{B.fmt(a['ts'])[6:]}" for a in st if a["idx"] >= today0][:3]
        print(f"{zs:4} {zy:4} {nm} | {len(st)/days:5.2f} | {len(pu)/days:5.2f} | {sum(a['escalation'] for a in st)/days:4.2f} | {sum(1 for a in al if a['tier']=='watch')/days:5.1f} | {td}", flush=True)

def sweep_gold():
    ts, close = B.load("okx", ["GOLD"])
    base = pm.Params(); sig = {"GOLD": pm.median_sigma(close["GOLD"], base)}
    stats = {"GOLD": pm.window_stats(close["GOLD"], base)}
    start_i = 1470; days = (len(ts) - start_i) / 1440
    print("eval days", round(days, 2), "median sigma bps", round(sig["GOLD"] * 1e4, 2))
    for zs in (3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0):
        for fk in (2.0, 3.0):
            p = pm.Params(z_strong={5: zs, 15: zs, 30: zs}, sigma_ref=sig, floor_k=fk)
            al = pm.run(ts, close, p, start_i=start_i, stats=stats)
            st = [a for a in al if a["tier"] == "strong"]
            print(f"zs {zs} floor_k {fk}: strong/day {len(st)/days:.2f} (esc {sum(a['escalation'] for a in st)/days:.2f}) watch/day {sum(1 for a in al if a['tier']=='watch')/days:.1f}", flush=True)

if __name__ == "__main__":
    if sys.argv[1] == "gold": sweep_gold()
    else: sweep_crypto(sys.argv[2:] or ["BTC", "ETH", "HYPE"])
