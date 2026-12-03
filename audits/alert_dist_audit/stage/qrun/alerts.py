"""告警候选写入（只写文件，不发 Telegram）。
Telegram 出口归 Whale Bot；本模块只向 /workspace/shared/fusion/alerts.jsonl 追加候选。
Whale 会跳过 as_of 超过 10 分钟、或缺少 px_now/levels 的行。
只在 cascade 文档阈值内的标记成立时发出：cascade_risk（累计高/可能）、local_over_bin（局部超档）。
不编造、不补数；深度只有区间时在 summary 写明。
r4 (2026-10-29)：只看 1x 日波幅内（dailyrange：14 日中位 HL 日内高低幅）的档；取"最近"的风险档而不是最远档；
措辞为"若触及可能加速"（不是目标价）；high 需要从现价到该档的深度全部为精确值(exact)，否则降为 possible；
日波幅不可用 → 不出候选（不猜）。按日波幅缩放是本项目自研设计，不是行业标准。数据类型=模型估算。"""
import json, os, time, fcntl

OUT = "/workspace/shared/fusion/alerts.jsonl"
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run", "alerts_state.json")
SOURCE = "quant-bot/fusion/cascade"
REFRESH_S = 900          # 同一 id 至少隔 15 分钟再复述（Whale 可再按 id 去重）
MIN_LIQ_USD = 50_000     # 档内清算额太小不发（避免噪声）
DR_TOL = 1.05            # 档外沿 ≤ 1.05x 日波幅视为"1x 内"（0.5% 档宽的取整容差）


def _price(mid, side, dist_pct_far):
    """档外沿价格：多头清算在 mid 下方，空头在上方。"""
    if side == "long":
        return round(mid * (1 - dist_pct_far / 100), 4)
    return round(mid * (1 + dist_pct_far / 100), 4)


def _coverage_payload(cov):
    if not cov or not cov.get("available"):
        return {"available": False, "note": (cov or {}).get("note") or "覆盖率未知"}
    out = {"available": True, "long_cov": cov.get("long_cov"), "short_cov": cov.get("short_cov"),
           "source": cov.get("source"), "basis": cov.get("basis")}
    if cov.get("whale_published"):
        out["whale_published"] = {k: cov["whale_published"].get(k)
                                  for k in ("long_cov", "short_cov", "n_long", "n_short", "age_s", "stale")}
    return out


def _depth_note(bins):
    qs = {b["depth_q"] for b in bins if b.get("depth_q")}
    if qs == {"exact"}:
        return "深度为精确值"
    if "bounds" in qs and "exact" not in qs:
        return "深度仅有区间(bounds)，比值给上下界，不做插值"
    if "bounds" in qs:
        return "深度部分档为区间(bounds)"
    if "null" in qs:
        return "部分档深度缺失(null)"
    return "深度状态见档位"


def _unknown_note(s):
    u = (s or {}).get("liq_unknown") or {}
    sh = u.get("share_usd")
    if sh is None:
        return "清算价缺失占比未知"
    return "该方向清算价缺失占 %.0f%% 名义(未计入，清算额为下限)" % (sh * 100)


def _cov_txt(cov):
    if cov.get("available") and cov.get("long_cov") is not None and cov.get("short_cov") is not None:
        return "覆盖 多%.0f%%/空%.0f%%" % (cov["long_cov"] * 100, cov["short_cov"] * 100)
    return "覆盖率不可用"


def candidates_from_cascade(r):
    """从一次 cascade 分析结果生成告警候选（0~N 条）。不满足条件返回空列表。
    需要 r["daily_range"]["pct"]（cascade.analyze 附上）；缺失 → []。"""
    if not r or not r.get("ok"):
        return []
    d = r.get("depth") or {}
    if d.get("stale"):
        return []
    mid = d.get("mid")
    if mid is None:
        return []
    dr = (r.get("daily_range") or {}).get("pct")
    if not dr or dr <= 0:
        return []
    lim = dr * DR_TOL
    pos = r.get("positions") or {}
    cov = _coverage_payload(pos.get("coverage") or {})
    sample_n = pos.get("n_with_liq")
    if sample_n is None:
        return []
    as_of = r.get("generated_ts") or d.get("fetch_ts")
    if as_of is None:
        return []
    dtype = "数据类型：模型估算（采样持仓清算价 × HL 盘口深度快照），%s" % _cov_txt(cov)
    out = []
    for side, title in (("long", "多头清算→砸 bid"), ("short", "空头清算→吃 ask")):
        s = r.get(side) or {}
        bins = sorted(s.get("bins") or [], key=lambda b: b["dist_pct"][1])
        inview = [b for b in bins if b["dist_pct"][1] <= lim]
        # --- cascade_risk：1x 日波幅内、累计标记 high / possible 的最近一档 ---
        risk_bins = [b for b in inview if b.get("flag") in ("high", "possible") and b.get("cum_liq_usd", 0) >= MIN_LIQ_USD]
        if risk_bins:
            pick = risk_bins[0]
            path = [b for b in inview if b["dist_pct"][1] <= pick["dist_pct"][1]]
            exact = all(b.get("depth_q") == "exact" for b in path)
            flag = pick["flag"]
            downgraded = flag == "high" and not exact
            if downgraded:
                flag = "possible"
            levels = [_price(mid, side, b["dist_pct"][1]) for b in risk_bins[:3]]
            near = any(b.get("near") for b in risk_bins)
            dnote = _depth_note(path)
            x = pick["dist_pct"][1] / dr
            f = lambda v: "—" if v is None else ("%.2f" % v)
            summary = ("%s %s：若价格触及 %s（距现价 %.1f%%，%.2fx 日波幅，当日可达）可能加速清算（非目标价）；累计清算/挡板深度 乐观~悲观=%s~%s，标记=%s%s%s；"
                       "样本有可用清算价 %d 个；%s；%s；%s。日波幅 %.2f%%（14 日中位，自研口径）。阈值为经验设定、未经回测，非交易建议。"
                       % (r["coin"], title, levels[0], pick["dist_pct"][1], x, f(pick.get("cum_ratio_min")), f(pick.get("cum_ratio_max")),
                          flag, "（深度非全精确，high 降为 possible）" if downgraded else "", "（近）" if near else "",
                          sample_n, _unknown_note(s), dnote, dtype, dr))
            out.append({
                "id": "cascade_risk:%s:%s" % (r["coin"], side),
                "kind": "cascade_risk",
                "coin": r["coin"],
                "px_now": mid,
                "levels": levels,
                "as_of": as_of,
                "source": SOURCE,
                "sample_n": sample_n,
                "coverage": cov,
                "summary": summary,
                "side": side,
                "flag": flag,
                "evidence": {"cum_liq_usd": pick["cum_liq_usd"], "cum_depth_lo": pick.get("cum_depth_lo"),
                             "cum_depth_hi": pick.get("cum_depth_hi"), "cum_ratio_min": pick.get("cum_ratio_min"),
                             "cum_ratio_max": pick.get("cum_ratio_max"), "near": near, "raw_flag": pick["flag"],
                             "depth_exact": exact, "dr_pct": dr, "pick_x": round(x, 3), "pick_dist_pct": pick["dist_pct"],
                             "data_type": "model_estimate",
                             "bins": [{"k": b["k"], "dist_pct": b["dist_pct"], "flag": b["flag"],
                                       "liq_usd": b["liq_usd"], "depth_q": b["depth_q"]} for b in risk_bins]},
            })
        # --- local_over_bin：1x 内、档内清算额 ≥ 该档深度上界；不等于连环爆仓 ---
        for b in inview:
            if not b.get("local_exceeds"):
                continue
            if b.get("liq_usd", 0) < MIN_LIQ_USD:
                continue
            if b.get("depth_q") in (None, "null"):
                continue
            lo, hi = b["dist_pct"]
            px = _price(mid, side, (lo + hi) / 2)
            edge = _price(mid, side, hi)
            dnote = _depth_note([b])
            f = lambda v: "—" if v is None else ("%.2f" % (v / 1e6))
            summary = ("%s %s：%.1f–%.1f%% 档（≤%.2fx 日波幅）局部超档（清算 %.2fM ≥ 深度上界 %sM，下界 %sM，q=%s）；若触及可能加速，"
                       "累计标记仍为 %s（乐观~悲观=%s~%s），不等于连环爆仓；样本有可用清算价 %d 个；%s；%s；%s。非交易建议。"
                       % (r["coin"], title, lo, hi, hi / dr, b["liq_usd"] / 1e6, f(b.get("depth_hi")), f(b.get("depth_lo")),
                          b["depth_q"], b.get("flag"),
                          "—" if b.get("cum_ratio_min") is None else "%.2f" % b["cum_ratio_min"],
                          "—" if b.get("cum_ratio_max") is None else "%.2f" % b["cum_ratio_max"],
                          sample_n, _unknown_note(s), dnote, dtype))
            out.append({
                "id": "local_over_bin:%s:%s:k%d" % (r["coin"], side, b["k"]),
                "kind": "local_over_bin",
                "coin": r["coin"],
                "px_now": mid,
                "levels": [px, edge],
                "as_of": as_of,
                "source": SOURCE,
                "sample_n": sample_n,
                "coverage": cov,
                "summary": summary,
                "side": side,
                "flag": "local_exceeds",
                "evidence": {"k": b["k"], "dist_pct": b["dist_pct"], "liq_usd": b["liq_usd"], "liq_n": b["liq_n"],
                             "depth_q": b["depth_q"], "depth_lo": b.get("depth_lo"), "depth_hi": b.get("depth_hi"),
                             "ratio_min": b.get("ratio_min"), "ratio_max": b.get("ratio_max"),
                             "cum_flag": b.get("flag"), "near": b.get("near"), "dr_pct": dr, "x": round(hi / dr, 3),
                             "data_type": "model_estimate"},
            })
    return out


def _load_state():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"last": {}}


def _save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


FLAG_RANK = {"possible": 1, "local_exceeds": 1, "high": 2}


def filter_fresh(cands, now_ms=None, refresh_s=REFRESH_S, state=None):
    """同一 id 在 refresh_s（15 分钟）内不重复写出；唯一例外是 flag 升级（possible→high）。
    2026-10-29 修复：旧签名含 levels（随 mid 每分钟变）和 summary 前 80 字（含比值），
    导致同一 id 几乎每分钟重写（实测 ~1167 行/小时）。现在价位/比值变化不再触发重写。
    state 参数仅供测试注入（dict）；默认读写 run/alerts_state.json。"""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    st = state if state is not None else _load_state()
    last = st.setdefault("last", {})
    keep = []
    for c in cands:
        prev = last.get(c["id"])
        rank = FLAG_RANK.get(c.get("flag"), 0)
        if prev and (now_ms - prev.get("ts", 0)) < refresh_s * 1000:
            prank = prev.get("rank")
            if prank is None:          # 旧格式状态：按 flag 推回 rank
                prank = FLAG_RANK.get(prev.get("flag"), rank)
            if rank <= prank:
                continue
        keep.append(c)
        last[c["id"]] = {"ts": now_ms, "flag": c.get("flag"), "rank": rank}
    if keep:
        # 清掉过期状态（>24h）
        st["last"] = {k: v for k, v in last.items() if now_ms - v.get("ts", 0) < 86_400_000}
        if state is None:
            _save_state(st)
    return keep


def append_alerts(cands, path=OUT, now_ms=None):
    """追加写入。返回实际写入的行。必填字段齐全才会写；缺 px_now/levels 的丢弃（Whale 也会跳过）。"""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    written = []
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass
        for c in cands:
            if c.get("px_now") is None or not c.get("levels"):
                continue
            if c.get("as_of") is None or c.get("id") is None or c.get("coin") is None or c.get("kind") is None:
                continue
            if c.get("summary") is None or c.get("sample_n") is None or c.get("coverage") is None:
                continue
            row = {"id": c["id"], "ts": now_ms, "coin": c["coin"], "kind": c["kind"],
                   "px_now": c["px_now"], "levels": c["levels"], "as_of": c["as_of"],
                   "source": c.get("source") or SOURCE, "sample_n": c["sample_n"],
                   "coverage": c["coverage"], "summary": c["summary"],
                   "side": c.get("side"), "flag": c.get("flag"), "evidence": c.get("evidence")}
            f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            written.append(row)
        f.flush()
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
    return written


def emit_from_cascade(r, now_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    cands = filter_fresh(candidates_from_cascade(r), now_ms=now_ms)
    return append_alerts(cands, now_ms=now_ms)
