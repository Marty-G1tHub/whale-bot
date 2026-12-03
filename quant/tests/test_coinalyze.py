import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import coinalyze_collector as C


class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s


def test_budget_blocks_until_window_frees():
    clk = FakeClock()
    b = C.Budget(8, clock=clk, sleep=clk.sleep)
    b.wait_for(4); b.wait_for(4)
    assert b.used() == 8
    b.wait_for(4)               # must wait ~60s
    assert clk.t >= 1060
    assert b.used() == 4


def test_closed_bars_dedupe_and_open_bar_excluded():
    h = [{"t": 120, "c": 2}, {"t": 60, "c": 1}, {"t": 180, "c": 3}]
    out = C.closed_bars(h, 60, 239, last_t=60, grace_s=0)
    assert [b["t"] for b in out] == [120]  # 60 already written, 180 still open


def test_fnum_null_not_fabricated():
    assert C.fnum(None) is None and C.fnum("1.2") is None and C.fnum(True) is None
    assert C.fnum(0) == 0.0


class FakeClient:
    def __init__(self, now_s, fail=()):
        self.now_s, self.fail, self.calls = now_s, set(fail), []
    def get(self, path, params, units):
        self.calls.append((path, units))
        if path in self.fail:
            raise RuntimeError("HTTP 500 on " + path)
        S = params["symbols"].split(",")
        t0 = (self.now_s // 60) * 60
        if path == "open-interest":
            return [{"symbol": s, "value": 1e9, "update": self.now_s * 1000} for s in S]
        if path in ("funding-rate", "predicted-funding-rate"):
            return [{"symbol": s, "value": 0.01, "update": self.now_s * 1000} for s in S if s != "ZECUSDT_PERP.A"]
        if path == "open-interest-history":
            return [{"symbol": s, "history": [{"t": t0 - 120, "o": 1, "h": 2, "l": 1, "c": 2}, {"t": t0, "o": 2, "h": 2, "l": 2, "c": 2}]} for s in S]
        if path == "liquidation-history":
            return [{"symbol": s, "history": [{"t": t0 - 180, "l": 100.0, "s": 0}, {"t": t0 - 60, "l": 0, "s": 50.0}]} for s in S]
        if path == "long-short-ratio-history":
            return [{"symbol": s, "history": [{"t": t0 - 600, "r": 1.5, "l": 60, "s": 40}]} for s in S]


def test_cycle_outputs_and_nulls(tmp_path, monkeypatch):
    now_s = 1_800_000_030
    monkeypatch.setattr(C.time, "time", lambda: now_s)
    fc = FakeClient(now_s)
    col = C.Collector(fc, out=str(tmp_path))
    errs = col.run_cycle(first=True)
    assert errs == []
    # budget per cycle: 6 endpoints x 4 symbols
    assert sum(u for _, u in fc.calls) == 24
    z = json.load(open(tmp_path / "latest" / "ZECUSDT_PERP.A.json"))
    assert z["funding_rate_pct"] == {"value": None, "update_ms": None, "ok": False}  # missing symbol -> null
    b = json.load(open(tmp_path / "latest" / "BTCUSDT_PERP.A.json"))
    assert b["oi_usd"]["value"] == 1e9 and b["funding_rate_pct"]["value"] == 0.01
    assert b["oi_1m_last_closed"]["t"] == (now_s // 60) * 60 - 120   # open bar excluded
    w5 = b["liquidations_closed_window"]["5m"]
    assert w5["long_usd"] == 100.0 and w5["short_usd"] == 50.0 and w5["n_bars"] == 2
    assert b["history_fetch_ok"]["lsr_5m"] is True
    # second cycle: no duplicate bars, lsr not polled
    fc.calls.clear()
    col.run_cycle()
    assert sum(u for _, u in fc.calls) == 20
    lines = open(tmp_path / "BTCUSDT_PERP.A.liq_1m.jsonl").read().splitlines()
    assert len(lines) == 2
    b = json.load(open(tmp_path / "latest" / "BTCUSDT_PERP.A.json"))
    assert b["history_fetch_ok"]["lsr_5m"] is None


def test_failed_endpoint_gives_null(tmp_path, monkeypatch):
    now_s = 1_800_000_030
    monkeypatch.setattr(C.time, "time", lambda: now_s)
    col = C.Collector(FakeClient(now_s, fail={"open-interest", "liquidation-history"}), out=str(tmp_path))
    errs = col.run_cycle(first=True)
    assert len(errs) == 2
    b = json.load(open(tmp_path / "latest" / "BTCUSDT_PERP.A.json"))
    assert b["oi_usd"] == {"value": None, "update_ms": None, "ok": False}
    assert b["liquidations_closed_window"]["5m"] is None


def test_cascade_binance_perp_ref(tmp_path):
    import cascade
    assert cascade.binance_perp_ref("xyz:GOLD", 0, str(tmp_path)) is None
    r = cascade.binance_perp_ref("BTC", 0, str(tmp_path))
    assert r["ok"] is False
    json.dump({"fetch_ts": 1000, "oi_usd": {"value": 5.0}, "funding_rate_pct": {"value": None},
               "liquidations_closed_window": {"60m": None}}, open(tmp_path / "BTCUSDT_PERP.A.json", "w"))
    r = cascade.binance_perp_ref("BTC", 61000, str(tmp_path))
    assert r["oi_usd"] == 5.0 and r["funding_rate_pct"] is None and r["liq_60m_long_usd"] is None
    assert r["age_s"] == 60.0 and r["stale"] is False
