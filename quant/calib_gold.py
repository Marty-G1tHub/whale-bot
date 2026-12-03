import itertools, numpy as np, price_move as pm, price_move_backtest as B
ts, close = B.load("okx", ["GOLD"])
base = pm.Params(); sig = {"GOLD": pm.median_sigma(close["GOLD"], base)}
stats = {"GOLD": pm.window_stats(close["GOLD"], base)}
start_i = 1470; days = (len(ts) - start_i) / 1440
today0 = int(np.searchsorted(ts, B.dt.datetime(2026, 10, 27, 18, 0, tzinfo=B.CST).timestamp() * 1000))
for zs, fk, ez in itertools.product((4.0, 4.25, 4.5, 5.0), (2.0, 3.0), (5.0,)):
    p = pm.Params(z_strong={5: zs, 15: zs, 30: zs}, sigma_ref=sig, floor_k=fk, esc_z=ez)
    al = pm.run(ts, close, p, start_i=start_i, stats=stats)
    st = [a for a in al if a["tier"] == "strong"]
    td = [f"w{a['window_min']} z{a['z']} {B.fmt(a['ts'])[6:]}" for a in st if a["idx"] >= today0][:2]
    print(f"zs {zs} fk {fk} esc_z {ez}: strong/day {len(st)/days:.2f} esc {sum(a['escalation'] for a in st)/days:.2f} today {td}")
