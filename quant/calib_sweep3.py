import itertools, numpy as np, price_move as pm, price_move_backtest as B
coins = ["BTC", "ETH", "HYPE", "ZEC"]
ts, close = B.load("okx", coins)
base = pm.Params()
sig = {c: pm.median_sigma(close[c], base) for c in coins}
stats = {c: pm.window_stats(close[c], base) for c in coins}
start_i = 1470; days = (len(ts) - start_i) / 1440
today0 = int(np.searchsorted(ts, B.dt.datetime(2026, 10, 27, 18, 0, tzinfo=B.CST).timestamp() * 1000))
print("zs zsync nmin sync_windows | strong/day | merged/day | esc/day | today")
for zs, zy, nm, sw in itertools.product((5.0,), (2.5, 2.75, 3.0), (2, 3), ((15, 30), (30,), (15,))):
    p = pm.Params(z_strong={5: zs, 15: zs, 30: zs}, z_sync=zy, sync_min_coins=nm, sync_windows=sw, sigma_ref=sig, sync_floor_k=2.0, esc_z=5.0)
    al = pm.run(ts, close, p, start_i=start_i, stats=stats)
    st = [a for a in al if a["tier"] == "strong"]; pu = pm.merge_pushes(al)
    td = [f"{a['coin']}@{B.fmt(a['ts'])[6:]}" for a in st if a["idx"] >= today0][:3]
    print(f"{zs} {zy} {nm} {sw} | {len(st)/days:5.2f} | {len(pu)/days:5.2f} | {sum(a['escalation'] for a in st)/days:4.2f} | {td}", flush=True)
