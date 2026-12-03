import os, sys, json, sqlite3
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cascade as C


def mkdb(path, rows):
    c = sqlite3.connect(path)
    c.execute("create table pos_now(addr TEXT, coin TEXT, ts INTEGER, szi REAL, entry REAL, pv REAL, upnl REAL, liq REAL, margin REAL, lev_type TEXT, lev INTEGER, PRIMARY KEY(addr,coin))")
    c.execute("create table cov(ts INTEGER, coin TEXT, long_usd REAL, short_usd REAL, oi_usd REAL, n_long INTEGER, n_short INTEGER, n_polled INTEGER, n_pool INTEGER, n_holders INTEGER)")
    for r in rows:
        c.execute("insert into pos_now values(?,?,?,?,?,?,?,?,?,?,?)", r)
    c.commit(); c.close()


def mkdepth(d, mid, bid_bins, ask_bins, ts):
    os.makedirs(os.path.join(d, "latest"))
    def mk(vals):
        out = []
        for i, v in enumerate(vals):
            if v is None:
                out.append({"k": i + 1, "c": 0, "usd": None, "lo": None, "hi": None, "res": None, "q": "null"})
            elif isinstance(v, tuple):
                out.append({"k": i + 1, "c": 0, "usd": None, "lo": v[0], "hi": v[1], "res": 0.25, "q": "bounds"})
            else:
                out.append({"k": i + 1, "c": 0, "usd": v, "lo": v, "hi": v, "res": 0.0, "q": "exact"})
        return out
    rec = {"ok": True, "venue": "hyperliquid", "ts": ts, "exch_ts": ts, "stale": False, "mid": mid, "endpoint": "T",
           "coverage_pct": {"bid": 5, "ask": 5}, "warnings": [], "bid": mk(bid_bins), "ask": mk(ask_bins), "symbol": "x", "coin": "xyz:T"}
    json.dump({"hyperliquid": rec}, open(os.path.join(d, "latest", "xyz_T.json"), "w"))


def test_cascade_flags(tmp_path):
    now = 1_700_000_000_000
    db = str(tmp_path / "t.db")
    # mid=100：多头A清算价 98.7 (1.3% -> bin3) pv=5M；多头B 无清算价；空头C 清算价 99(异常侧)
    mkdb(db, [("A", "xyz:T", now, 10, 100, 5e6, 0, 98.7, 0, "cross", 5),
              ("B", "xyz:T", now, 10, 100, 1e6, 0, None, 0, "cross", 5),
              ("C", "xyz:T", now, -10, 100, 2e6, 0, 99.0, 0, "cross", 5)])
    d = str(tmp_path / "depth")
    mkdepth(d, 100.0, [1e6, 1e6, 1e6] + [None] * 7, [1e6] * 10, now - 5000)
    r = C.analyze("xyz:T", db, d, now_ms=now, snap_dir=str(tmp_path / "nosnap"))
    assert r["ok"]
    lb = r["long"]["bins"]
    assert lb[2]["liq_n"] == 1 and lb[2]["liq_usd"] == 5e6
    assert lb[2]["cum_ratio_min"] == 1.6667 and lb[2]["flag"] == "high"   # 5M / 3M 累计深度
    assert lb[3]["flag"] == "unknown" and lb[3]["cum_ratio_min"] is None   # 深度缺失 -> 未知，不是 0
    assert r["long"]["liq_unknown"]["n"] == 1
    assert r["short"]["liq_wrong_side"]["n"] == 1
    assert lb[2]["local_exceeds"] is True


def test_bounds_ratio(tmp_path):
    now = 1_700_000_000_000
    db = str(tmp_path / "t.db")
    mkdb(db, [("A", "xyz:T", now, 10, 100, 2e6, 0, 99.7, 0, "cross", 5)])
    d = str(tmp_path / "depth")
    mkdepth(d, 100.0, [(1e6, 4e6)] + [1e6] * 9, [1e6] * 10, now - 1000)
    r = C.analyze("xyz:T", db, d, now_ms=now, snap_dir=str(tmp_path / "nosnap"))
    b = r["long"]["bins"][0]
    assert b["ratio_min"] == 0.5 and b["ratio_max"] == 2.0 and b["flag"] == "possible"


def test_missing_hl_depth(tmp_path):
    d = str(tmp_path / "depth"); os.makedirs(d + "/latest")
    json.dump({"okx": {"ok": True}}, open(d + "/latest/xyz_T.json", "w"))
    r = C.analyze("xyz:T", str(tmp_path / "x.db"), d)
    assert r["ok"] is False and r["reasons"]


def test_readonly_connection(tmp_path):
    db = str(tmp_path / "t.db"); mkdb(db, [])
    con = C.ro_db(db)
    try:
        con.execute("insert into cov values(1,'a',1,1,1,1,1,1,1,1)")
        assert False
    except sqlite3.OperationalError:
        pass


def _snap(dirp, coin, now, positions, stale=False, ts=None, mark_ts=None):
    os.makedirs(dirp, exist_ok=True)
    fn = coin.replace(":", "_")
    json.dump({"schema": "whale_positions/v1", "coin": coin, "ts": ts if ts is not None else now - 5000, "mark": 100.0,
               "mark_ts": mark_ts if mark_ts is not None else now - 8000, "n": len(positions), "positions": positions},
              open(os.path.join(dirp, fn + ".json"), "w"))
    json.dump({"coins": {coin: {"stale": stale, "stale_reason": "x" if stale else None}}}, open(os.path.join(dirp, "latest_index.json"), "w"))


def _p(side, usd, liq, status):
    return {"addr_hash": "h", "side": side, "notional_usd": usd, "liq": liq, "liq_raw": liq, "liq_status": status, "updated_ts": 1_700_000_000_000 - 1000}


def test_snapshot_status_classification(tmp_path):
    now = 1_700_000_000_000
    sd = str(tmp_path / "snap")
    _snap(sd, "xyz:T", now, [
        _p("short", 1e6, 101.0, "ok"),            # 距 mid 1% -> bin3
        _p("short", 7e6, None, "far_gt60pct"),    # 远端 -> >5% 桶
        _p("short", 2e6, None, "wrong_side"),     # 方向矛盾 -> 不可用，不进 >5%
        _p("short", 3e6, None, "missing"),        # 缺失 -> unknown，不进 >5%
        _p("long", 4e6, 98.7, "ok")])
    d = str(tmp_path / "depth")
    mkdepth(d, 100.0, [1e6] * 10, [1e6] * 10, now - 5000)
    r = C.analyze("xyz:T", str(tmp_path / "none.db"), d, now_ms=now, snap_dir=sd)
    assert r["ok"] and r["positions"]["source"]["source_kind"] == "whale_snapshot"
    s = r["short"]
    assert s["liq_beyond_5pct"]["n"] == 1 and s["liq_beyond_5pct"]["usd"] == 7e6 and s["liq_beyond_5pct"]["far_gt60pct"]["n"] == 1
    assert s["liq_wrong_side"]["n"] == 1 and s["liq_wrong_side"]["usd"] == 2e6
    assert s["liq_unknown"]["n"] == 1 and s["liq_unknown"]["usd"] == 3e6
    assert s["bins"][1]["liq_n"] == 1 or s["bins"][2]["liq_n"] == 1
    assert r["positions"]["n_with_liq"] == 2 and r["positions"]["n_total"] == 5


def test_snapshot_stale_falls_back_labeled(tmp_path):
    now = 1_700_000_000_000
    db = str(tmp_path / "t.db")
    mkdb(db, [("A", "xyz:T", now, 10, 100, 5e6, 0, 98.7, 0, "cross", 5)])
    d = str(tmp_path / "depth"); mkdepth(d, 100.0, [1e6] * 10, [1e6] * 10, now - 5000)
    for kw in ({"stale": True}, {"ts": now - 400_000}, {"mark_ts": now - 300_000}):
        sd = str(tmp_path / ("s%d" % len(kw) + str(sorted(kw)))); _snap(sd, "xyz:T", now, [_p("long", 1e6, 98.0, "ok")], **kw)
        r = C.analyze("xyz:T", db, d, now_ms=now, snap_dir=sd)
        assert r["positions"]["source"]["source_kind"] == "hl.db_fallback"
        assert any("回退" in x for x in r["reasons"])
    r = C.analyze("xyz:T", db, d, now_ms=now, snap_dir=str(tmp_path / "missingdir"))
    assert r["positions"]["source"]["source_kind"] == "hl.db_fallback"


def test_load_positions_main_uses_whale_db_fresh_only(tmp_path):
    """10-29: 主市场回退读 whale.db.m_pos_now，只取 3h 内刷新的仓位（pos_main 已停更）。"""
    import sqlite3
    import cascade as C
    wdb = tmp_path / "whale.db"
    w = sqlite3.connect(wdb)
    w.execute("CREATE TABLE m_pos_now(addr TEXT, coin TEXT, ts INTEGER, szi REAL, entry REAL, pv REAL, upnl REAL, liq REAL, margin REAL, lev_type TEXT, lev INTEGER)")
    now = 10_000_000_000
    w.executemany("INSERT INTO m_pos_now VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
        ("a", "BTC", now - 60_000, 1.0, 1, 100.0, 0, 50.0, 0, "cross", 5),
        ("b", "BTC", now - 4 * 3600_000, -1.0, 1, 200.0, 0, 90.0, 0, "cross", 5),   # 超过 3h，排除
        ("c", "ETH", now - 60_000, 1.0, 1, 300.0, 0, 0.0, 0, "cross", 5)])
    w.commit(); w.close()
    h = sqlite3.connect(":memory:")
    tbl, pos = C.load_positions(h, "BTC", now, whale_db=str(wdb))
    assert tbl == "whale.db.m_pos_now"
    assert [p["addr"] for p in pos] == ["a"] and pos[0]["side"] == "long" and pos[0]["liq"] == 50.0
