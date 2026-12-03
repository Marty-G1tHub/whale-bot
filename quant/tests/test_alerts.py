import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import alerts as A


def _base(flag="low", local=False, stale=False, q="bounds", cum_hi=10e6, cum_lo=5e6, liq=0, hi=1e6, lo=0.5e6):
    bins = []
    cum = 0
    for k in range(10):
        this_liq = liq if (local and k == 8) or (flag != "low" and k == 5) else 0
        cum += this_liq
        b = {"k": k+1, "dist_pct": [k*0.5, (k+1)*0.5], "liq_usd": this_liq, "liq_n": 1 if this_liq else 0,
             "depth_q": q, "depth_usd": None, "depth_lo": lo, "depth_hi": hi,
             "ratio_min": None, "ratio_max": None,
             "cum_liq_usd": cum if this_liq or cum else 0, "cum_depth_lo": cum_lo, "cum_depth_hi": cum_hi,
             "cum_ratio_min": (cum/cum_hi if cum and flag != "low" else 0.1),
             "cum_ratio_max": (cum/cum_lo if cum and flag != "low" else 0.2),
             "near": (k+1)*0.5 <= 3, "flag": "low", "flag_why": "", "local_exceeds": False}
        bins.append(b)
    if flag in ("high", "possible"):
        for b in bins[5:]:
            b["flag"] = flag
            b["cum_liq_usd"] = 12e6
            b["cum_ratio_min"] = 1.2 if flag == "high" else 0.6
            b["cum_ratio_max"] = 2.0
    if local:
        bins[8]["local_exceeds"] = True
        bins[8]["liq_usd"] = 2e6
        bins[8]["depth_hi"] = 1e6
        bins[8]["depth_lo"] = 0.2e6
        bins[8]["flag"] = "low"
        bins[8]["cum_ratio_min"] = 0.2
        bins[8]["cum_ratio_max"] = 0.5
    return {"ok": True, "coin": "xyz:GOLD", "generated_ts": 1_800_000_000_000, "daily_range": {"pct": 5.0},
            "depth": {"mid": 4000.0, "stale": stale, "fetch_ts": 1_800_000_000_000},
            "positions": {"n_with_liq": 100, "coverage": {"available": True, "long_cov": 0.8, "short_cov": 0.9,
                                                          "source": "test", "basis": "t"}},
            "long": {"bins": bins}, "short": {"bins": [{"k": i+1, "dist_pct": [i*0.5,(i+1)*0.5], "liq_usd": 0, "liq_n": 0,
                "depth_q": "exact", "depth_lo": 1, "depth_hi": 1, "cum_liq_usd": 0, "cum_depth_lo": 1, "cum_depth_hi": 1,
                "cum_ratio_min": 0, "cum_ratio_max": 0, "near": True, "flag": "none", "local_exceeds": False} for i in range(10)]}}


def test_no_alert_when_all_low():
    assert A.candidates_from_cascade(_base()) == []


def test_no_alert_when_stale_or_not_ok():
    r = _base(flag="high"); r["depth"]["stale"] = True
    assert A.candidates_from_cascade(r) == []
    r = _base(flag="high"); r["ok"] = False
    assert A.candidates_from_cascade(r) == []


def test_cascade_risk_emits_required_fields():
    rows = A.candidates_from_cascade(_base(flag="high"))
    assert len(rows) == 1 and rows[0]["kind"] == "cascade_risk"
    for k in ("id", "coin", "kind", "px_now", "levels", "as_of", "source", "sample_n", "coverage", "summary"):
        assert rows[0].get(k) is not None and rows[0].get(k) != []
    assert "bounds" in rows[0]["summary"] or "区间" in rows[0]["summary"]
    assert rows[0]["px_now"] == 4000.0 and rows[0]["levels"]


def test_local_over_bin_says_not_cascade():
    rows = A.candidates_from_cascade(_base(local=True))
    assert len(rows) == 1 and rows[0]["kind"] == "local_over_bin"
    assert "不等于连环" in rows[0]["summary"]
    assert "bounds" in rows[0]["summary"] or "区间" in rows[0]["summary"]


def test_append_skips_missing_px(tmp_path):
    p = str(tmp_path / "a.jsonl")
    c = A.candidates_from_cascade(_base(flag="possible"))[0]
    c["px_now"] = None
    assert A.append_alerts([c], path=p) == []
    c["px_now"] = 1; c["levels"] = []
    assert A.append_alerts([c], path=p) == []


def test_filter_fresh_dedupes(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "STATE", str(tmp_path / "st.json"))
    c = A.candidates_from_cascade(_base(flag="high"))
    assert len(A.filter_fresh(c, now_ms=1000, refresh_s=900)) == 1
    assert len(A.filter_fresh(c, now_ms=2000, refresh_s=900)) == 0
    assert len(A.filter_fresh(c, now_ms=1000 + 901_000, refresh_s=900)) == 1


def test_filter_fresh_ignores_level_and_ratio_changes():
    """回归：价位/比值每分钟变化不能让同一 id 在 15 分钟内重写（10-29 bug：~1167 行/小时）。"""
    st = {}
    a = {"id": "cascade_risk:BTC:long:to_5.0", "flag": "possible", "levels": [100.0], "summary": "x ratio 1.20"}
    assert len(A.filter_fresh([a], now_ms=0, state=st)) == 1
    for m in range(1, 15):
        b = dict(a, levels=[100.0 + m], summary="x ratio %.2f" % (1.2 + m / 100))
        assert A.filter_fresh([b], now_ms=m * 60_000, state=st) == [], m
    # 降级也不重写
    assert A.filter_fresh([dict(a, flag="possible")], now_ms=14 * 60_000, state=st) == []
    # 15 分钟到期后复述
    assert len(A.filter_fresh([a], now_ms=900_000, state=st)) == 1


def test_filter_fresh_flag_escalation_bypasses_refresh():
    st = {}
    a = {"id": "cascade_risk:ETH:short:to_3.0", "flag": "possible", "levels": [1.0], "summary": "s"}
    assert len(A.filter_fresh([a], now_ms=0, state=st)) == 1
    up = dict(a, flag="high")
    assert len(A.filter_fresh([up], now_ms=60_000, state=st)) == 1       # 升级立即写
    assert A.filter_fresh([up], now_ms=120_000, state=st) == []          # 升级后同级不再重复
    assert A.filter_fresh([a], now_ms=180_000, state=st) == []           # 回落不写


def test_filter_fresh_legacy_state_format():
    st = {"last": {"x": {"ts": 0, "sig": "{\"flag\": \"high\"}"}}}
    a = {"id": "x", "flag": "high", "levels": [1.0], "summary": "s"}
    assert A.filter_fresh([a], now_ms=60_000, state=st) == []


# ───── r4：1x 日波幅、最近档、exact 才 high、措辞 ─────
def test_r4_no_daily_range_no_candidates():
    r = _base(flag="high", q="exact"); r["daily_range"] = None
    assert A.candidates_from_cascade(r) == []
    r = _base(flag="high", q="exact"); del r["daily_range"]
    assert A.candidates_from_cascade(r) == []


def test_r4_bins_beyond_1x_never_fire():
    r = _base(flag="high", q="exact", local=True); r["daily_range"] = {"pct": 2.0}   # 风险档从 3.0% 起、局部超档在 4.5%
    assert A.candidates_from_cascade(r) == []


def test_r4_pick_nearest_and_wording():
    r = _base(flag="possible", q="bounds"); r["daily_range"] = {"pct": 4.0}
    rows = A.candidates_from_cascade(r)
    assert len(rows) == 1
    row = rows[0]
    assert row["evidence"]["pick_dist_pct"] == [2.5, 3.0]           # 最近的风险档
    assert all(b["dist_pct"][1] <= 4.0 * A.DR_TOL for b in row["evidence"]["bins"])
    assert row["levels"][0] == round(4000 * (1 - 0.03), 4)
    assert "若价格触及" in row["summary"] and "可能加速" in row["summary"] and "非目标价" in row["summary"]
    assert "模型估算" in row["summary"] and "覆盖 多80%/空90%" in row["summary"]
    assert row["id"] == "cascade_risk:xyz:GOLD:long"


def test_r4_high_requires_exact_depth():
    rows = A.candidates_from_cascade(_base(flag="high", q="bounds"))
    assert rows[0]["flag"] == "possible" and rows[0]["evidence"]["raw_flag"] == "high"
    assert "降为 possible" in rows[0]["summary"]
    rows = A.candidates_from_cascade(_base(flag="high", q="exact"))
    assert rows[0]["flag"] == "high" and rows[0]["evidence"]["depth_exact"] is True
