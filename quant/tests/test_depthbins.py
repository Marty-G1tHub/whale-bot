import os, sys, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import depthbins as D
import venues as V
import depth_collector as C


def test_hl_width():
    assert abs(D.hl_width(3997, 4) - 1) < 1e-9
    assert abs(D.hl_width(3997, 3) - 10) < 1e-9
    assert abs(D.hl_width(79734, 3) - 100) < 1e-9
    assert abs(D.hl_width(2309.8, 5) - 0.1) < 1e-9


def test_book_bins_exact_and_null():
    mid = 100.0
    # ask levels at +0.1%, +0.4%, +0.6%, +1.2%
    asks = [(100.1, 10), (100.4, 5), (100.6, 2), (101.2, 1)]
    segs, cov = D.book_segments(asks, "ask", mid)
    bins = D.make_bins(segs, cov, mid, "ask", n=4, w=0.5)
    assert bins[0]["q"] == "exact"
    assert abs(bins[0]["usd"] - (10 * 100.1 + 5 * 100.4)) < 1e-6
    assert abs(bins[1]["usd"] - 2 * 100.6) < 1e-6
    assert bins[2]["q"] == "null" and bins[2]["usd"] is None   # 1.0~1.5 未被覆盖到 1.5 -> null，不补 0
    assert bins[3]["usd"] is None


def test_empty_but_covered_bin_is_zero():
    # 覆盖到 1.2%，0.5~1.0 档确实没有挂单 -> 真实 0，不是 null
    segs, cov = D.book_segments([(100.1, 1), (101.2, 1)], "ask", 100.0)
    b = D.make_bins(segs, cov, 100.0, "ask", n=2, w=0.5)
    assert b[1]["usd"] == 0.0 and b[1]["q"] == "exact"


def test_bid_distance():
    segs, cov = D.book_segments([(99.9, 1), (99.0, 3)], "bid", 100.0)
    assert abs(segs[0].near - 0.1) < 1e-9 and abs(segs[1].near - 1.0) < 1e-9


def test_hl_stitch_bounds_not_fabricated():
    mid = 1000.0
    # 细源 ns=4 (宽 1 => 0.1%)：ask 桶 (1000,1001] 覆盖到 +0.1%
    fine = D.hl_segments([(1001.0, 5.0)], "ask", mid, 4)
    # 粗源 ns=3 (宽 10 => 1%)：桶 (1000,1010] sz=8, (1010,1020] sz=4
    coarse = D.hl_segments([(1010.0, 8.0), (1020.0, 4.0)], "ask", mid, 3)
    segs, cov, w = D.stitch([fine, coarse])
    # 粗桶(1000,1010]里细数据已有 5 -> 余量 3，位于 0.1%~1%
    rem = [s for s in segs if s.far > 0.5 and s.near > 0.09][0]
    assert abs(rem.sz - 3.0) < 1e-9
    bins = D.make_bins(segs, cov, mid, "ask", n=3, w=0.5)
    # 桶 (0.1,1.0] 跨 0~0.5 与 0.5~1.0 两档 -> 只给区间，不插值
    assert bins[1]["q"] == "bounds" and bins[1]["usd"] is None
    assert bins[1]["lo"] == 0.0 and bins[1]["hi"] > 0


def test_stitch_negative_remainder_warns():
    mid = 1000.0
    fine = D.hl_segments([(1001.0, 50.0)], "ask", mid, 4)
    coarse = D.hl_segments([(1010.0, 8.0)], "ask", mid, 3)
    _, _, w = D.stitch([fine, coarse])
    assert "stitch_negative_remainder" in w


def _fake_hl(sym):
    lv = lambda p0, step, sgn: [{"px": str(p0 + sgn * step * i), "sz": "1.0", "n": 1} for i in range(20)]
    return None


def test_collector_writes_ok_and_fail(tmp_path):
    def good(sym):
        segs_b = D.book_segments([(99.9, 1)], "bid", 100.0)
        segs_a = D.book_segments([(100.1, 1)], "ask", 100.0)
        return {"endpoint": "TEST", "symbol": sym, "mid": 100.0, "best_bid": 99.9, "best_ask": 100.1,
                "exch_ts": C.now_ms(), "srcs": {"bid": [segs_b], "ask": [segs_a]}, "usd_basis": "t", "levels_note": "t"}

    def bad(sym):
        raise V.FetchError("http_451")
    col = C.Collector(str(tmp_path), ["BTC"], ["hyperliquid", "okx"], 20, fetchers={"hyperliquid": good, "okx": bad})
    col.cycle()
    col.cycle()  # okx 处于退避中，第二轮不应再请求/写入
    lines = [json.loads(l) for l in open(tmp_path / "BTC.jsonl")]
    oks = [l for l in lines if l["ok"]]
    fails = [l for l in lines if not l["ok"]]
    assert len(oks) == 2 and len(fails) == 1
    assert fails[0]["reason"] == "http_451" and fails[0]["bid"] is None
    r = oks[0]
    for k in ("ts", "exch_ts", "venue", "endpoint", "fetch_ts_start", "stale", "mid", "bid", "ask", "coverage_pct"):
        assert k in r
    st = json.load(open(tmp_path / "status.json"))
    assert st["items"]["BTC|hyperliquid"]["healthy"] is True
    assert st["items"]["BTC|okx"]["healthy"] is False
    assert os.path.exists(tmp_path / "latest" / "BTC.json")


def test_stale_flag(tmp_path):
    res = {"endpoint": "T", "symbol": "x", "mid": 100.0, "best_bid": 99.9, "best_ask": 100.1,
           "exch_ts": 1000, "srcs": {"bid": [D.book_segments([(99.9, 1)], "bid", 100.0)],
                                     "ask": [D.book_segments([(100.1, 1)], "ask", 100.0)]},
           "usd_basis": "t", "levels_note": "t"}
    rec = C.build_record("BTC", "okx", res, 100_000, 100_100)
    assert rec["stale"] is True


def test_crossed_book_rejected():
    try:
        V.check_book([(101, 1)], [(100, 1)])
        assert False
    except V.FetchError as e:
        assert e.reason == "crossed_book"


def test_no_nan_in_json(tmp_path):
    w = C.Writer(str(tmp_path))
    try:
        w.append({"coin": "BTC", "x": float("nan")})
        assert False
    except ValueError:
        pass


# ---------------- Binance SPOT venue ----------------
def _spot_book(mid=100.0):
    bids = [["%.2f" % (mid * (1 - d / 100)), "2"] for d in (0.1, 0.6, 1.2, 4.9)]
    asks = [["%.2f" % (mid * (1 + d / 100)), "1"] for d in (0.1, 0.7, 2.3)]
    return {"lastUpdateId": 42, "bids": bids, "asks": asks}


def test_binance_spot_record_schema_and_labels():
    V._SPOT_LAST_WEIGHT.update(w=None, ts=0)
    fake = lambda url, timeout=10: (_spot_book(), {"x-mbx-used-weight-1m": "250"})
    res = V.fetch_binance_spot("BTCUSDT", http=fake)
    rec = C.build_record("BTC", "binance_spot", res, 1000, 1500)
    assert rec["venue"] == "binance_spot" and rec["market_type"] == "spot"
    assert rec["exch_ts"] is None and rec["stale"] is False      # 无交易所时间戳 -> 不编造，按抓取耗时判断
    assert rec["used_weight_1m"] == 250 and rec["request_weight"] == 250 and rec["last_update_id"] == 42
    assert "data-api.binance.vision/api/v3/depth?symbol=BTCUSDT&limit=5000" in rec["endpoint"]
    # 与 HL/OKX 相同的分档结构
    assert rec["bin_pct"] == 0.5 and rec["n_bins"] == 10 and len(rec["bid"]) == 10 and len(rec["ask"]) == 10
    assert rec["bid"][0]["q"] == "exact" and abs(rec["bid"][0]["usd"] - 2 * 99.9) < 1e-6
    assert rec["bid"][8]["q"] == "exact" and rec["bid"][8]["usd"] == 0.0   # 覆盖到 4.9%：4.0~4.5 档真 0
    assert rec["bid"][9]["q"] == "null"           # 4.5~5.0 未完整覆盖 -> null，不补造
    assert rec["ask"][5]["q"] == "null" and rec["ask"][5]["usd"] is None   # ask 只覆盖到 2.3% -> 2.5% 以外 null
    # 旧字段全部保留
    for k in ("schema", "ts", "fetch_ts_start", "fetch_ts_end", "ok", "reason", "coin", "symbol", "mid",
              "best_bid", "best_ask", "spread_bps", "coverage_pct", "warnings", "usd_basis", "levels_note"):
        assert k in rec


def test_binance_spot_slow_fetch_is_stale():
    V._SPOT_LAST_WEIGHT.update(w=None, ts=0)
    fake = lambda url, timeout=10: (_spot_book(), {})
    res = V.fetch_binance_spot("HYPEUSDT", http=fake)
    assert "limit=1000" in res["endpoint"]
    rec = C.build_record("HYPE", "binance_spot", res, 0, C.STALE_MS + 1)
    assert rec["stale"] is True and rec["used_weight_1m"] is None


def test_binance_spot_weight_guard():
    import time as _t
    V._SPOT_LAST_WEIGHT.update(w=V.BINANCE_SPOT_WEIGHT_GUARD + 1, ts=_t.time())
    called = []
    def fake(url, timeout=10):
        called.append(url); return _spot_book(), {}
    try:
        V.fetch_binance_spot("BTCUSDT", http=fake)
        assert False, "should raise"
    except V.FetchError as e:
        assert e.reason.startswith("weight_guard")
    assert not called
    V._SPOT_LAST_WEIGHT.update(w=None, ts=0)


def test_binance_spot_symbol_map_and_skip():
    assert V.COINS["BTC"][V.VENUES["binance_spot"][1]] == "BTCUSDT"
    assert V.COINS["ZEC"][V.VENUES["binance_spot"][1]] == "ZECUSDT"
    for c in ("xyz:GOLD", "xyz:SP500", "xyz:XYZ100", "xyz:CL"):
        assert V.COINS[c][V.VENUES["binance_spot"][1]] is None
    # 原有映射不变
    assert V.COINS["BTC"][:3] == ("BTC", "BTC-USDT-SWAP", "BTCUSDT")


def test_collector_writes_binance_spot_alongside(tmp_path):
    V._SPOT_LAST_WEIGHT.update(w=None, ts=0)
    fake_spot = lambda sym: V.fetch_binance_spot(sym, http=lambda u, timeout=10: (_spot_book(), {"x-mbx-used-weight-1m": "10"}))
    def fake_okx(sym):
        raise V.FetchError("http_500")
    col = C.Collector(str(tmp_path), ["BTC", "xyz:GOLD"], ["okx", "binance_spot"], 20,
                      fetchers={"okx": fake_okx, "binance_spot": fake_spot})
    col.cycle()
    lines = [json.loads(l) for l in open(tmp_path / "BTC.jsonl")]
    assert {r["venue"] for r in lines} == {"okx", "binance_spot"}
    latest = json.load(open(tmp_path / "latest" / "BTC.json"))
    assert set(latest) == {"binance_spot"}
    gold = [json.loads(l) for l in open(tmp_path / "xyz_GOLD.jsonl")]
    assert all(r["venue"] == "okx" for r in gold)      # GOLD 现货无映射 -> 不抓、不写记录
    st = json.load(open(tmp_path / "status.json"))
    assert st["items"]["BTC|binance_spot"]["n_ok"] == 1
    assert st["items"]["xyz:GOLD|binance_spot"]["n_ok"] == 0 and st["items"]["xyz:GOLD|binance_spot"]["n_err"] == 0


def test_sidecar_thread_runs_spot_independently(tmp_path):
    import threading, time as _t
    V._SPOT_LAST_WEIGHT.update(w=None, ts=0)
    calls = {"hl": 0, "spot": 0}
    def slow_hl(sym):
        calls["hl"] += 1; _t.sleep(0.3); raise V.FetchError("http_500")
    def spot(sym):
        calls["spot"] += 1
        return V.fetch_binance_spot(sym, http=lambda u, timeout=10: (_spot_book(), {}))
    col = C.Collector(str(tmp_path), ["BTC"], ["hyperliquid", "binance_spot"], 0.2,
                      fetchers={"hyperliquid": slow_hl, "binance_spot": spot})
    assert col.main_venues() == ["hyperliquid"] and col.side_venues() == ["binance_spot"]
    th = threading.Thread(target=col.run); th.start()
    _t.sleep(2.6); col.stop = True; th.join(5)
    assert calls["spot"] >= 3
    st = json.load(open(tmp_path / "status.json"))
    assert st["items"]["BTC|binance_spot"]["n_ok"] >= 3
