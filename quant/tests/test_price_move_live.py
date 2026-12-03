import json, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import price_move as pm
import price_move_live as PL


def _row(ts, mid, ok=True, stale=False, venue="hyperliquid"):
    return json.dumps({"ts": ts, "ok": ok, "stale": stale, "venue": venue, "mid": mid, "coin": "BTC"}) + "\n"


def test_midtail_filters_and_last_of_minute(tmp_path, monkeypatch):
    monkeypatch.setattr(PL, "DEPTH", str(tmp_path))
    p = tmp_path / "BTC.jsonl"
    m0 = 29_000_000 * 60_000
    p.write_text(_row(m0 + 5_000, 100.0) + _row(m0 + 25_000, 101.0) + _row(m0 + 45_000, 999.0, stale=True)
                 + _row(m0 + 50_000, 999.0, ok=False) + _row(m0 + 55_000, 999.0, venue="okx")
                 + _row(m0 + 65_000, 102.0) + '{"ts": 1, "venue":"hyperliquid"')  # last line incomplete
    t = PL.MidTail("BTC"); t.poll(0)
    assert t.bars == {m0 // 60000: (m0 + 25_000, 101.0), m0 // 60000 + 1: (m0 + 65_000, 102.0)}
    with open(p, "a") as f:
        f.write(', "ok": true, "stale": false, "mid": 103.0}\n')
    t.poll(0)  # incomplete line completed later is still parsed (ts=1 < min_ts filtered only if min_ts>1)
    assert t.rows_ok == 4


def _live_with(series_mid, series_candle=None):
    L = PL.Live(write=False)
    end = 29_000_000
    n = len(next(iter(series_mid.values())))
    for c in PL.ALL:
        L.mids[c].bars = {}
    for j in range(n):
        m = end - n + 1 + j
        for c in PL.ALL:
            v = series_mid[c][j]
            if np.isfinite(v):
                L.mids[c].bars[m] = (m * 60000 + 30_000, float(v))
            if series_candle is not None and np.isfinite(series_candle[c][j]):
                L.cf.bars[c][m] = float(series_candle[c][j])
    return L, end


def _series(n, jump_at=None, coins=("BTC", "ETH"), size=0.02):
    rng = np.random.default_rng(3)
    out = {}
    for k, c in enumerate(PL.ALL):
        s = pm.SIGMA_REF[c]
        x = 100 * np.exp(np.cumsum(rng.normal(0, s, n)))
        if jump_at is not None and c in coins:
            x[jump_at:] *= (1 + size)
        out[c] = x
    return out


def test_live_emits_strong_on_fresh_mid_bar_with_group():
    n = PL.HIST_MIN
    s = _series(n, jump_at=n - 1)
    L, end = _live_with(s)
    mins, close, src = L.grid(end)
    stc = {c: pm.window_stats(close[c], L.pc) for c in PL.CRYPTO}
    stx = {c: pm.window_stats(close[c], L.px) for c in PL.XYZ}
    asof = {c: L.mids[c].bars[end][0] for c in PL.ALL}
    rows = L.process_bar(end, mins, close, src, stc, stx, True, asof)
    strong = [r for r in rows if r["tier"] == "strong"]
    strong = [r for r in strong if r["coin"] in ("BTC", "ETH")]
    assert {r["coin"] for r in strong} == {"BTC", "ETH"}
    for r in strong:
        assert r["direction"] == "up" and r["move_pct"] > 0 and r["px_now"] == r["levels"][1]
        assert r["push_group"] == strong[0]["push_group"] and r["push_role"] == "lead"
        assert r["coverage"]["bar_source"] == "hl_mid_20s_last_of_minute" and r["coverage"]["missing_bars_24h"] == 0
        assert r["as_of"] == end * 60000 + 30_000 and r["ts"] == (end + 1) * 60000
        assert "side" not in r


def test_live_no_alert_when_bar_is_candle_or_missing():
    n = PL.HIST_MIN
    s = _series(n, jump_at=n - 1)
    mid = {c: v.copy() for c, v in s.items()}
    for c in PL.ALL:
        mid[c][-1] = np.nan                 # no live mid for the last bar
    L, end = _live_with(mid, series_candle=s)   # candle has the jump
    mins, close, src = L.grid(end)
    stc = {c: pm.window_stats(close[c], L.pc) for c in PL.CRYPTO}
    stx = {c: pm.window_stats(close[c], L.px) for c in PL.XYZ}
    rows = L.process_bar(end, mins, close, src, stc, stx, True, {c: None for c in PL.ALL})
    assert rows == [] and L.n_dropped_candle_bar >= 2
    # fully missing history -> sigma NaN -> nothing at all
    L2, end2 = _live_with({c: np.full(n, np.nan) for c in PL.ALL})
    L2.mids["BTC"].bars[end2] = (end2 * 60000, 100.0)
    mins, close, src = L2.grid(end2)
    stc = {c: pm.window_stats(close[c], L2.pc) for c in PL.CRYPTO}
    stx = {c: pm.window_stats(close[c], L2.px) for c in PL.XYZ}
    assert L2.process_bar(end2, mins, close, src, stc, stx, True, {c: end2 * 60000 for c in PL.ALL}) == []


def test_follow_role_within_5min_chain():
    L = PL.Live(write=False)
    L.chain = {"group": "price_move:crypto:1", "ts_first": 1000, "ts_last": 1000}
    n = PL.HIST_MIN
    s = _series(n, jump_at=n - 1, coins=("HYPE",), size=0.05)
    L2, end = _live_with(s)
    L2.chain = {"group": "g0", "ts_first": end * 60000 - 120_000, "ts_last": end * 60000 - 120_000}
    mins, close, src = L2.grid(end)
    stc = {c: pm.window_stats(close[c], L2.pc) for c in PL.CRYPTO}
    stx = {c: pm.window_stats(close[c], L2.px) for c in PL.XYZ}
    rows = [r for r in L2.process_bar(end, mins, close, src, stc, stx, True, {c: end * 60000 for c in PL.ALL}) if r["tier"] == "strong"]
    assert rows and rows[0]["push_group"] == "g0" and rows[0]["push_role"] == "follow"
