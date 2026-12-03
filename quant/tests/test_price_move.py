import math, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import price_move as pm

def make_series(n=2000, vol=0.0004, seed=1, start=100.0):
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(0, vol, n)))

def grid(n): return np.arange(n, dtype=np.int64) * 60_000

def test_z_uses_vol_before_window():
    c = np.full(1600, 100.0); rng = np.random.default_rng(0)
    c[:1500] = 100 * np.exp(np.cumsum(rng.normal(0, 0.0005, 1500)))
    c[1500:] = c[1499]
    c[1599] = c[1594] * 1.01   # jump in last 5 minutes (the 5m window)
    st = pm.window_stats(c, pm.Params())
    sig5 = st[5][0][1599]
    # sigma excludes the window: close to 0.0005 (+ small effect of flat tail), not inflated by the 1% jump
    assert 0.0002 < sig5 < 0.0006
    z = st[5][2][1599]
    assert z > 8

def test_nan_gap_gives_nan_not_signal():
    c = make_series(2000); c[1900:1950] = np.nan
    st = pm.window_stats(c, pm.Params())
    assert not np.isfinite(st[5][2][1952]) or np.isfinite(st[5][1][1952])  # no crash
    assert not np.isfinite(st[5][2][1925])

def test_quiet_series_no_alerts():
    c = make_series(3000, vol=0.0003)
    al = pm.run(grid(3000), {"BTC": c}, start_i=1500)
    assert [a for a in al if a["tier"] == "strong"] == []

def test_spike_triggers_strong_up_and_down():
    c = make_series(3000, vol=0.0003)
    c[2500:] *= 1.01  # +100bp instantly
    al = pm.run(grid(3000), {"BTC": c}, start_i=1500)
    s = [a for a in al if a["tier"] == "strong"]
    assert s and s[0]["direction"] == "up" and s[0]["idx"] == 2500 and s[0]["ts"] == 2500 * 60_000 + 60_000
    d = make_series(3000, vol=0.0003); d[2500:] *= 0.99
    al = pm.run(grid(3000), {"BTC": d}, start_i=1500)
    assert [a for a in al if a["tier"] == "strong"][0]["direction"] == "down"

def test_min_bps_floor_blocks_tiny_move_in_dead_market():
    c = make_series(3000, vol=0.00002)  # extremely quiet -> huge z for small moves
    c[2500:] *= 1.0012  # 12 bps
    al = pm.run(grid(3000), {"BTC": c}, start_i=1500)
    assert [a for a in al if a["tier"] == "strong"] == []

def test_cooldown_and_single_escalation():
    p = pm.Params()
    dd = pm.Dedup(p)
    sig = 0.0003
    assert dd.admit(("BTC", 1, "strong"), 100, 100.0, sig, 1) == "new"
    assert dd.admit(("BTC", 1, "strong"), 105, 100.05, sig, 1) is None   # tiny extension
    big = 100.0 * math.exp(0.0100)
    assert dd.admit(("BTC", 1, "strong"), 110, big, sig, 1) == "escalation"
    assert dd.admit(("BTC", 1, "strong"), 115, big * 1.02, sig, 1) is None  # only one escalation
    assert dd.admit(("BTC", 1, "strong"), 111 + 30, big * 1.02, sig, 1) == "new"  # cooldown over (from escalation time 110)
    # opposite direction independent
    assert dd.admit(("BTC", -1, "strong"), 112, 99.0, sig, -1) == "new"

def test_extension_must_be_same_direction():
    dd = pm.Dedup(pm.Params())
    dd.admit(("BTC", 1, "strong"), 0, 100.0, 0.0003, 1)
    assert dd.admit(("BTC", 1, "strong"), 5, 95.0, 0.0003, 1) is None

def _ramp(c, start, length, total_log):
    c = c.copy()
    c[start:start + length] *= np.exp(np.linspace(0, total_log, length))
    c[start + length:] *= math.exp(total_log)
    return c

def test_sync_bonus_promotes_moderate_moves():
    n = 3000
    tot = 0.0003 * math.sqrt(30) * 3.4   # ~3.4 sigma over 30m, below strong z=4, above sync z=2.5
    base = {k: _ramp(make_series(n, vol=0.0003, seed=i), 2500, 30, tot) for i, k in enumerate(["BTC", "ETH"])}
    single = pm.run(grid(n), {"BTC": base["BTC"]}, start_i=1500)
    both = pm.run(grid(n), base, start_i=1500)
    assert not [a for a in single if a["tier"] == "strong"]
    assert [a for a in both if a["tier"] == "strong" and a["via_sync"]]

def test_gold_never_syncs():
    n = 3000
    tot = 0.0003 * math.sqrt(30) * 3.4
    g = _ramp(make_series(n, vol=0.0003, seed=5), 2500, 30, tot)
    b = _ramp(make_series(n, vol=0.0003, seed=6), 2500, 30, tot)
    al = pm.run(grid(n), {"BTC": b, "GOLD": g}, start_i=1500)
    assert not [a for a in al if a["via_sync"]]          # one crypto coin + gold is NOT a sync
    assert all(a["sync_n"] == 0 for a in al if a["coin"] == "GOLD")

def test_merge_pushes_and_cap():
    A = lambda ts, c, t="strong": dict(ts=ts * 60_000, coin=c, tier=t)
    al = [A(10, "BTC"), A(12, "ETH"), A(40, "BTC"), A(41, "GOLD"), A(45, "BTC"), A(50, "ZEC")]
    pu = pm.merge_pushes(al)
    crypto = [p for p in pu if p["group"] == "crypto"]
    # 10,12 merge; 40,45,50 chain-merge (each within 5 min of the previous)
    assert len(crypto) == 2 and crypto[0]["coins"] == {"BTC", "ETH"} and crypto[1]["coins"] == {"BTC", "ZEC"}
    assert len([p for p in pu if p["group"] == "xyz"]) == 1
    # pushes at 10, 40, 41(gold): cap 2/h -> third dropped
    assert pm.cap_binding(pu, 2) == 1

def test_watch_suppressed_when_strong_in_cooldown():
    c = make_series(3000, vol=0.0003)
    c[2500:] *= 1.01
    al = pm.run(grid(3000), {"BTC": c}, start_i=1500)
    first = [a for a in al if a["idx"] <= 2503]
    assert any(a["tier"] == "strong" for a in first)
    assert not any(a["tier"] == "watch" and a["direction"] == "up" and 2500 < a["idx"] < 2530 for a in al)

def test_to_alert_contract():
    c = make_series(3000, vol=0.0003); c[2500:] *= 1.01
    al = pm.run(grid(3000), {"BTC": c}, start_i=1500)
    a = [x for x in al if x["tier"] == "strong"][0]
    o = pm.to_alert(a, {"BTC": c}, grid(3000))
    assert o["kind"] == "price_move" and o["direction"] == "up" and o["move_pct"] > 0 and "side" not in o
    for k in ("id", "ts", "coin", "tier", "escalation", "window_min", "z", "px_now", "levels", "as_of", "source",
              "sample_n", "coverage", "summary"):
        assert k in o
    d = make_series(3000, vol=0.0003); d[2500:] *= 0.99
    a = [x for x in pm.run(grid(3000), {"ETH": d}, start_i=1500) if x["tier"] == "strong"][0]
    o = pm.to_alert(a, {"ETH": d}, grid(3000))
    assert o["direction"] == "down" and o["move_pct"] < 0

def test_bar5_equivalent_scale():
    # same process sampled every 5 minutes: z normalisation per-minute sigma must be ~equal
    c1 = make_series(20000, vol=0.0003, seed=3)
    s1 = pm.window_stats(c1, pm.Params(), bar_min=1)[15][0]
    s5 = pm.window_stats(c1[::5], pm.Params(), bar_min=5)[15][0]
    assert abs(np.nanmedian(s1) / np.nanmedian(s5) - 1) < 0.1

def test_sigma_ref_floor():
    p = pm.Params(sigma_ref={"BTC": 0.0005})
    assert abs(pm._floor(p, "BTC", 15, "strong") - 2.0 * 0.0005 * math.sqrt(15) * 1e4) < 1e-9
    assert pm._floor(p, "ETH", 15, "strong") == p.min_bps[15]

def test_to_alert_ts_is_bar_close():
    d = make_series(3000, vol=0.0003, seed=5)
    d[2000:] *= 1.02  # +2% jump at bar 2000
    a = [x for x in pm.run(grid(3000), {"ETH": d}, start_i=1500) if x["tier"] == "strong"][0]
    o = pm.to_alert(a, {"ETH": d}, grid(3000))
    assert o["ts"] == a["ts"] == int(grid(3000)[a["idx"]]) + 60_000  # bar close, stamped once (no double shift)

def test_frozen_profiles_are_option_A():
    """A = calib_today3.py bundle LATE (Marty chose A 2026-10-29). Mirrors calib_today.mk(...) args exactly."""
    c, x = pm.chosen_crypto_params(), pm.chosen_xyz_params()
    assert c == pm.Params(z_strong={5: 6, 15: 6, 30: 6}, z_watch={5: 3.5, 15: 3.5, 30: 3.5}, z_sync=3.0,
                          sync_min_coins=2, sync_windows=(15,), floor_k=2.5, sync_floor_k=2.5, watch_floor_k=1.2,
                          esc_z=5.0, esc_min_bps=15.0, sigma_ref=pm.SIGMA_REF)
    assert x == pm.Params(z_strong={5: 5.5, 15: 99, 30: 99}, z_watch={5: 3.0, 15: 3.0, 30: 3.0}, z_sync=99,
                          sync_min_coins=99, sync_windows=(), floor_k=3.0, sync_floor_k=3.0, watch_floor_k=1.8,
                          esc_z=5.0, esc_min_bps=10.0, sigma_ref=pm.SIGMA_REF)
    assert c.cooldown_min == x.cooldown_min == 30 and c.vol_lookback == 1440 and c.vol_min_periods == 720
    # sigma_ref (bps/min) as documented in PRICE_MOVE_CALIBRATION.md
    want = {"BTC": 4.527, "ETH": 6.242, "HYPE": 8.422, "ZEC": 15.302, "GOLD": 2.421, "SP500": 0.918, "XYZ100": 1.502, "CL": 3.414}
    assert {k: round(v * 1e4, 3) for k, v in pm.SIGMA_REF.items()} == want
    # caller-provided sigma_ref overrides, and the module constant is not shared/mutated
    assert pm.chosen_crypto_params({"BTC": 1e-4}).sigma_ref == {"BTC": 1e-4}
    assert pm.chosen_crypto_params().sigma_ref is not pm.SIGMA_REF


def test_frozen_A_catches_1027_event():
    """Regression on the real OKX 1m data: A must fire GOLD at 18:46 and BTC+ETH at 18:47 CST on 10-27."""
    import pytest, datetime as dt
    import price_move_backtest as B
    try:
        ts, close = B.load("okx", ["BTC", "ETH", "HYPE", "ZEC", "GOLD"])
    except OSError:
        pytest.skip("okx csv not present")
    t0 = int(dt.datetime(2026, 10, 27, 17, 45, tzinfo=B.CST).timestamp() * 1000)
    t1 = int(dt.datetime(2026, 10, 27, 18, 58, tzinfo=B.CST).timestamp() * 1000)
    si = int(np.searchsorted(ts, t0)) - 120
    cr = pm.run(ts, {c: close[c] for c in ("BTC", "ETH", "HYPE", "ZEC")}, pm.chosen_crypto_params(), start_i=si)
    gd = pm.run(ts, {"GOLD": close["GOLD"]}, pm.chosen_xyz_params(), start_i=si)
    first = {}
    for a in cr + gd:
        if a["tier"] == "strong" and t0 <= a["ts"] <= t1:
            first.setdefault(a["coin"], B.fmt(a["ts"])[6:11])
    assert first == {"GOLD": "18:46", "BTC": "18:47", "ETH": "18:47"}, first


def test_step_matches_run():
    d = make_series(3000, vol=0.0003, seed=7); d[2500:] *= 1.03
    e = make_series(3000, vol=0.0003, seed=8); e[2500:] *= 1.03
    cl = {"BTC": d, "ETH": e}; g = grid(3000); p = pm.Params()
    ref = pm.run(g, cl, p, start_i=1500)
    st = {c: pm.window_stats(cl[c], p) for c in cl}; dd = pm.Dedup(p); out = []
    for i in range(1500, 3000):
        out += pm.step(i, list(cl), st, cl, p, dd, int(g[i] // 60_000), int(g[i]) + 60_000)
    assert out == ref and ref
