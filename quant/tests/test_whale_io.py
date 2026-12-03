import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import whale_io as W
import event_study as E
import cascade as C


def _mk(tmp_path, health_age_s=5, hlmain="ok", wevents="ok", events=(), cov=None, now=1_800_000_000_000):
    d = tmp_path / "w"; d.mkdir()
    (d / "health.json").write_text(json.dumps({"ts": now - health_age_s * 1000, "overall": "ok", "components": {
        "wevents": {"status": wevents}, "hlmain": {"status": hlmain}, "hl_xyz_collector": {"status": "ok"}}}))
    with open(d / "events.jsonl", "w") as f:
        for e in events:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")
    if cov is not None:
        (d / "coverage.json").write_text(json.dumps(cov))
    return str(d)


def test_trade_sign_mapping():
    f = W.flow_trade_sign
    assert f({"side": "long", "action": "add"}) == 1 and f({"side": "long", "action": "cut"}) == -1
    assert f({"side": "short", "action": "add"}) == -1 and f({"side": "short", "action": "cut"}) == 1
    assert f({"side": None, "action": "add"}) == 0 and f({"side": "long", "action": None}) == 0


def test_gate_conditions(tmp_path):
    now = 1_800_000_000_000
    d1 = _mk(tmp_path, health_age_s=500)
    ok, why, _ = W.gate("BTC", d1, now)
    assert not ok and "陈旧" in why
    os.makedirs(tmp_path / "x"); d2 = _mk(tmp_path / "x", hlmain="stale")
    ok, why, _ = W.gate("BTC", d2, now)
    assert not ok and "hlmain" in why
    assert W.gate("BTC", str(tmp_path / "nonexist"), now)[0] is False


def test_load_whale_flow_groups_and_drops(tmp_path):
    base = {"kind": "whale_flow", "coin": "BTC", "usd": 200000.0, "addr": "a"}
    ev = [dict(base, side="long", action="add", fill_ts=1000, observed_ts=5000, ts=1000),
          dict(base, side="short", action="cut", fill_ts=None, observed_ts=7000, ts=7000, addr="b"),
          dict(base, side="long", action="add", fill_ts=1000, observed_ts=5000, ts=1000),  # 重复
          dict(base, side="long", action=None, observed_ts=9000, addr="c"),  # 无法判定方向
          dict(base, side="long", action="add", observed_ts=9000, usd=None, addr="d"),
          "{坏行", dict(base, coin="ETH", side="long", action="add", observed_ts=1)]
    d = _mk(tmp_path, events=ev)
    out, st = E.load_whale_flow("BTC", d)
    assert [(e["group"], e["ts"], e["side"]) for e in out] == [("fill", 1000, 1), ("observed", 7000, 1)]
    assert st["bad_lines"] == 1 and st["dropped_duplicate"] == 1 and st["dropped_no_direction"] == 1 and st["dropped_bad_usd"] == 1


def test_run_skips_when_health_stale(tmp_path):
    d = _mk(tmp_path, health_age_s=900, events=[])
    r = E.run("BTC", whale_dir=d, now_ms=1_800_000_000_000)
    assert r["skipped"] and "跳过" in r["skip_reason"]


def test_missing_events_main_market_skipped_no_fallback(tmp_path):
    d = tmp_path / "w2"; d.mkdir()
    r = E.run("BTC", whale_dir=str(d), now_ms=1_800_000_000_000)
    assert r["skipped"]


def test_coverage_own_sample_vs_published(tmp_path):
    now = 1_800_000_000_000
    cov = {"ts": now, "coins": {"BTC": {"ts": now - 10_000, "oi_usd": 1000.0, "long_cov": 0.5, "short_cov": 0.6, "n_long": 5, "n_short": 6,
                                        "sample_long_usd": 250.0, "sample_short_usd": 300.0, "stale": False}}}
    d = _mk(tmp_path, cov=cov)
    pos = [{"side": "long", "pv": 100.0}, {"side": "short", "pv": 50.0}]
    c = C.coverage_info(None, "BTC", pos, now, d)
    assert c["long_cov"] == 0.2 and c["short_cov"] == 0.1          # 100/(1000/2), 50/(1000/2)
    assert c["whale_published"]["long_cov"] == 0.5 and c["same_sample_as_whale"] is False
    assert W.read_coverage("SOL", d, now)[0] is None               # 缺失币种 -> None+原因，不编造
