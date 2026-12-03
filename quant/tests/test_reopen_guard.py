import datetime as dt, os, sys, importlib.util
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import price_move as pm
import price_move_live as PL
from test_price_move_live import _series

CST = dt.timezone(dt.timedelta(hours=8))
def ms(s): return int(dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=CST).timestamp() * 1000)


def test_weekly_reopen_edt_1026():
    assert pm.reopen_guard(ms("2026-10-26 05:59")) is None
    g = pm.reopen_guard(ms("2026-10-26 06:00"))
    assert g["reopen"] == "weekly" and g["reopen_ts"] == ms("2026-10-26 06:00") and g["guard_until_ts"] == ms("2026-10-26 08:00")
    assert pm.reopen_guard(ms("2026-10-26 07:59"))["minutes_since_reopen"] == 119
    assert pm.reopen_guard(ms("2026-10-26 08:00")) is None


def test_weekly_reopen_est_1102_shifts_to_0700_cst():
    assert pm.reopen_guard(ms("2026-11-02 06:30")) is None
    g = pm.reopen_guard(ms("2026-11-02 07:00"))
    assert g["reopen"] == "weekly" and g["guard_until_ts"] == ms("2026-11-02 09:00")
    assert pm.reopen_guard(ms("2026-11-02 09:00")) is None


def test_daily_reopen_tue_fri_not_sat_sun():
    assert pm.reopen_guard(ms("2026-10-28 06:30"))["reopen"] == "daily"     # Tue 18:00 EDT Mon->Tue CST
    assert pm.reopen_guard(ms("2026-10-30 07:59"))["reopen"] == "daily"     # Thu 18:00 ET (Fri CST)
    assert pm.reopen_guard(ms("2026-10-31 06:30")) is None                  # Fri 18:00 ET: closed for weekend
    assert pm.reopen_guard(ms("2026-11-01 06:30")) is None                  # Sat 18:00 ET
    assert pm.reopen_guard(ms("2026-11-03 07:30"))["reopen"] == "daily"
    assert pm.reopen_guard(ms("2026-10-27 12:00")) is None


def test_crypto_never_guarded():
    t = ms("2026-10-26 06:30")
    assert pm.is_guarded("xyz:GOLD", t) and pm.is_guarded("CL", t)
    for c in ("BTC", "ETH", "HYPE", "ZEC"):
        assert not pm.is_guarded(c, t)


def _live_at(series, end):
    L = PL.Live(write=False)
    n = len(next(iter(series.values())))
    for c in PL.ALL:
        L.mids[c].bars = {end - n + 1 + j: ((end - n + 1 + j) * 60000 + 30_000, float(series[c][j])) for j in range(n)}
    return L


def _rows(end, coins):
    n = PL.HIST_MIN
    s = _series(n, jump_at=n - 1, coins=coins)
    L = _live_at(s, end)
    mins, close, src = L.grid(end)
    stc = {c: pm.window_stats(close[c], L.pc) for c in PL.CRYPTO}
    stx = {c: pm.window_stats(close[c], L.px) for c in PL.XYZ}
    return [r for r in L.process_bar(end, mins, close, src, stc, stx, True, {c: end * 60000 + 30_000 for c in PL.ALL}) if r["tier"] == "strong"]


def test_live_xyz_row_flagged_in_guard_crypto_not():
    end = ms("2026-10-26 06:30") // 60000 - 1
    rows = _rows(end, ("BTC", "GOLD"))
    by = {r["coin"]: r for r in rows}
    assert "xyz:GOLD" in by and "BTC" in by
    assert by["xyz:GOLD"]["push_suppressed"] == "reopen_guard" and by["xyz:GOLD"]["reopen_guard"]["reopen"] == "weekly"
    assert "push_suppressed" not in by["BTC"]


def test_live_xyz_row_not_flagged_outside_guard():
    end = ms("2026-10-26 08:30") // 60000 - 1
    rows = {r["coin"]: r for r in _rows(end, ("GOLD",))}
    assert "xyz:GOLD" in rows and "push_suppressed" not in rows["xyz:GOLD"]


def test_fusion_handle_price_records_suppressed_without_queue():
    p = "/workspace/hl-probe/fusion_alerts.py"
    if not os.path.exists(p):
        return
    sys.path.insert(0, "/workspace/hl-probe")
    spec = importlib.util.spec_from_file_location("fusion_alerts_t", p); FA = importlib.util.module_from_spec(spec); spec.loader.exec_module(FA)
    st = {"pm_seen": {}, "pm_watch": {}, "pm_pending": []}
    out = []
    rec = lambda d, why=None, ex=None: out.append((d, why, ex))
    base = dict(id="x1", kind="price_move", coin="xyz:GOLD", ts=1, as_of=1, tier="strong", direction="up", move_pct=0.5,
                px_now=1.0, levels=[1, 1], summary="s")
    FA.handle_price(dict(base, push_suppressed="reopen_guard"), st, {"price": {}}, rec, 1000)
    FA.handle_price(dict(base, id="x2", tier="watch", push_suppressed="reopen_guard"), st, {"price": {}}, rec, 1000)
    assert st["pm_pending"] == [] and st["pm_watch"] == {}
    assert [o[:2] for o in out] == [("recorded", "push_suppressed:reopen_guard")] * 2
    FA.handle_price(dict(base, id="x3"), st, {"price": {}}, rec, 1000)
    assert len(st["pm_pending"]) == 1
