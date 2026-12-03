import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import event_study as E


def test_dedup_same_side_only():
    ev = [{"ts": 0, "side": 1, "usd": 1}, {"ts": 100_000, "side": 1, "usd": 1},
          {"ts": 100_000, "side": -1, "usd": 1}, {"ts": 400_000, "side": 1, "usd": 1}]
    out = E.dedup(ev, 300)
    assert [(e["ts"], e["side"]) for e in out] == [(0, 1), (100_000, -1), (400_000, 1)]


def test_fwd_returns_signed_and_gaps():
    ts = list(range(0, 600_001, 20_000)); px = [100 + i * 0.01 for i in range(len(ts))]
    ev = [{"ts": 0, "side": 1}, {"ts": 0, "side": -1}]
    r = E.fwd_returns(ev, ts, px, 1)
    assert r[0] > 0 and abs(r[0] + r[1]) < 1e-9
    # 窗口末尾之后的事件不应被计入（不外推）
    assert E.fwd_returns([{"ts": 590_000, "side": 1}], ts, px, 5) == []


def test_missing_price_gap_returns_none():
    assert E.nearest([0, 1_000_000], [1, 2], 500_000) is None


def test_summarize_small_n_no_ci():
    s = E.summarize([1.0, 2.0, 3.0])
    assert s["n"] == 3 and s["mean_ci95_bps"] is None
