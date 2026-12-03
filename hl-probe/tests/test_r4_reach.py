"""r4 (2026-10-29) 可达价位 / 日波幅 / 清算逼近触发 规则测试。
运行: cd /workspace/hl-probe && /workspace/whale-bot/.venv/bin/python -m pytest -q tests
ALERTS_DIR 环境变量可指向暂存目录。"""
import json, os, sys, time
D = os.environ.get("ALERTS_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, "/workspace/whale-bot/lib"); sys.path.insert(0, "/workspace/hl-probe"); sys.path.insert(0, D)
import pytest
import dailyrange, reach


def P(side, liq, pv, addr, ok=True):
    return dict(side=side, liq=liq, pv=pv, addr=addr, liq_ok=ok)


# ── dailyrange ──
def test_dailyrange_missing_or_stale_is_none(tmp_path, monkeypatch):
    f = tmp_path / "dr.json"
    monkeypatch.setattr(dailyrange, "PATH", str(f)); dailyrange._cache[0] = None
    assert dailyrange.pct("BTC") is None                       # 文件不存在
    now = time.time()
    f.write_text(json.dumps({"coins": {"BTC": {"pct": 2.0, "computed_ts": now}, "ETH": {"pct": 3.0, "computed_ts": now - 40 * 3600}}}))
    dailyrange._cache[0] = None
    assert dailyrange.pct("BTC") == 2.0
    assert dailyrange.pct("ETH") is None                       # >36h 过期 → None，不沿用
    assert dailyrange.pct("SOL") is None


def test_dailyrange_compute_median(monkeypatch):
    now = 100 * 86400000
    rs = [50, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]                   # HL 按时间升序；最旧的是 50
    cs = [dict(t=now - (15 - i) * 86400000, T=now - (14 - i) * 86400000 - 1, o=100, h=100 + r, l=100, v=1) for i, r in enumerate(rs)]
    cs.append(dict(t=now, T=now + 86400000 - 1, o=100, h=199, l=100, v=1))    # 当天未完成 → 不计
    monkeypatch.setattr(dailyrange, "_post", lambda body, proc: cs)
    r = dailyrange.compute("BTC", now_ms=now)
    assert r["n_days"] == 14 and r["pct"] == pytest.approx(7.5)   # 只取最近 14 个完整日（丢掉最旧的 50）
    monkeypatch.setattr(dailyrange, "_post", lambda body, proc: cs[:5])
    assert dailyrange.compute("BTC", now_ms=now) is None        # 不足 10 天 → None


# ── reach.side_view ──
def test_side_view_levels_within_1x_tiered_and_spaced():
    mk, dr = 100.0, 4.0
    pos = [P("long", 99.0, 5e6, "a"), P("long", 98.9, 4e6, "b"), P("long", 97.0, 3e6, "c"), P("long", 90.0, 9e7, "d"),
           P("long", 99.5, 50.0, "e"), P("long", 0, 1e6, "f", ok=False)]
    v = reach.side_view(sorted(pos, key=lambda p: -p["pv"]), mk, dr, "long")
    assert v["levels"] and all(l["x"] <= 1.0 for l in v["levels"])           # >1x 不列价位
    assert all(l["tier"] in ("日内", "当日") for l in v["levels"])
    xs = [l["x"] for l in v["levels"]]
    assert all(b - a >= reach.MIN_GAP_X - 1e-9 for a, b in zip(xs, xs[1:]))   # 相邻价位不挤/不重复
    assert len(v["levels"]) <= 3
    assert v["beyond_1x"]["pv"] == 9e7                                        # >1x 只给合计
    assert v["nearest"]["px"] == 99.5 and v["nearest"]["pv"] == 50.0          # 最近爆仓用全部采样（含小仓），带金额
    assert v["unknown_share"] == pytest.approx(1e6 / sum(p["pv"] for p in pos))
    b = v["bands"]; assert [x["hi_x"] for x in b] == [0.5, 1.0, 2.0] and b[-1]["cum"] == pytest.approx(sum(x["pv"] for x in b))


def test_side_view_ex_top20_and_no_dr():
    mk = 100.0
    pos = [P("short", 101.0 + i * 0.01, 1e7 - i, "w%d" % i) for i in range(20)] + [P("short", 103.0, 1e3, "small")]
    v = reach.side_view(pos, mk, 4.0, "short")
    assert v["nearest"]["px"] == 101.0
    assert v["nearest_ex_top"]["px"] == 103.0                                 # 剔除前 20 大后的最近
    v0 = reach.side_view(pos, mk, None, "short")
    assert v0["levels"] is None and v0["bands"] is None and v0["nearest"]["x"] is None   # 无日波幅 → 不分层（null）


# ── reach.walls_from_books ──
def _book(bids, asks):
    return {"levels": [[{"px": str(p), "sz": str(s), "n": 1} for p, s in bids], [{"px": str(p), "sz": str(s), "n": 1} for p, s in asks]]}


def test_walls_filter_and_coverage_null():
    mk, dr = 100.0, 2.0
    bids = [(99.9, 1), (99.8, 1), (99.5, 20), (99.0, 1), (98.5, 1), (97.9, 1)]
    asks = [(100.1, 1), (100.2, 1), (100.5, 1)]                               # 卖盘只到 +0.5% < 1x
    r = reach.walls_from_books({5: _book(bids, asks)}, mk, dr)
    assert [w["px"] for w in r["bid"]["walls"]] == [99.5]                     # ≥20% 本侧 且 ≥10% 最大档
    assert r["bid"]["full"] is True and r["bid"]["note"] is None
    assert r["ask"]["full"] is False and "null" in r["ask"]["note"]           # 盘口没覆盖到 → 明说 null
    assert all(w["x"] <= 1.0 for w in r["bid"]["walls"])


def test_book_walls_timeout_gives_none(monkeypatch):
    def boom(*a, **k): raise TimeoutError("hlrate wait > 8s")
    monkeypatch.setattr(reach, "_l2", boom)
    assert reach.book_walls("BTC", 100.0, 2.0) is None
    assert reach.book_walls("BTC", 100.0, None) is None


# ── alerts.liq_info（按日波幅缩放的触发） ──
@pytest.fixture
def A():
    import alerts
    return alerts


def _cfg():
    return {"liq": dict(near_min_usd=300000, band2_oi_pct=0.5, band2_min_usd=1500000, near_x=0.5, band_x=1.0)}


def _mv(dr):
    return dict(mark=100.0, oi_usd=1e8, reach=dict(dr=dr))


def test_liq_never_fires_beyond_1x(A):
    L = [P("long", 90.0, 5e8, "x")]                                           # 10% 外，远超 1x(4%)
    info = A.liq_info(None, "BTC", _mv(4.0), _cfg(), pos=(L, []))
    assert info["sides"] == []


def test_liq_near_and_band(A):
    L = [P("long", 98.5, 4e5, "a"), P("long", 97.0, 2e6, "b")]                # a: 1.5% ≤ 0.5x(2%); 累计 1x 内 2.4M ≥ 1.5M
    info = A.liq_info(None, "BTC", _mv(4.0), _cfg(), pos=(L, []))
    s = info["sides"][0]
    assert s["side"] == "long" and s["band"] == 0.5 and len(s["reasons"]) == 2
    assert "日内可达" in s["reasons"][0] and "1x 日波幅" in s["reasons"][1]


def test_liq_no_dr_no_trigger(A):
    L = [P("long", 99.9, 5e8, "a")]
    info = A.liq_info(None, "BTC", _mv(None), _cfg(), pos=(L, []))
    assert info["sides"] == [] and info["dr"] is None
