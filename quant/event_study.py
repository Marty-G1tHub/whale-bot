#!/usr/bin/env python3
"""初步事件研究：Whale Bot 的 whale_flow（大户调仓）事件之后的价格路径。

数据：
  - 事件：/workspace/shared/whale/events.jsonl（kind=whale_flow）。先看 health.json：过期/组件非 ok 则**跳过**（不用旧数据）。
    events.jsonl 缺失/不可读时才回退 hl.db.pos_hist（只读，仅 xyz 市场，且明确标注）。
  - 成交方向：side=持仓方向、action=add/cut → long add=买, long cut=卖, short add=卖, short cut=买（无法判定的丢弃并计数）。
  - 起点时刻：有 fill_ts 用 fill_ts，否则 observed_ts；两组**分开报告**。有 fill_ts 的组另给“从 observed_ts 起算”
    （= 实盘能知道事件的时刻，更接近可用信息）。
  - 价格：xyz:GOLD 用 hl.db.marks（HL mark，~20s）；主市场 hl.db 无 marks，用本项目 shared/depth 的 HL 盘口 mid（ok 且非陈旧，~20s）。
统计：同向 300s 去重；视界 1/5/15 分钟；符号化收益 bps；块自助法 CI（n≥10，复用 stat_validation）；n<30 一律“不足以下结论”。
限制（写进输出）：价格是 mark/mid 不是成交价；样本窗口很短；事件之间并非独立。
"""
import argparse, json, os, sqlite3, statistics, sys, time, bisect
import whale_io as W
import logcap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))  # stat_validation.py 复制自 quant-bot/improved/analysis（10-29 迁移）
try:
    import stat_validation as SV
except Exception:  # 缺依赖就退化为无 CI，并在输出里说明
    SV = None

DB = "/workspace/hl-probe/data/hl.db"
WHALE_DIR = W.WHALE_DIR
DEPTH_DIR = "/workspace/shared/depth"
COINS_DEFAULT = "xyz:GOLD,BTC,ETH,SOL,HYPE"
OUT_DIR = "/workspace/shared/fusion"
HORIZONS_MIN = [1, 5, 15]
DEDUP_S = 300
MAX_MARK_GAP_MS = 45_000
MIN_N_CLAIM = 30


def ro_db(path=DB):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)


def load_pos_hist_events(con, coin):
    rows = con.execute("select ts,addr,szi,mark,prev_szi,prev_ts from pos_hist where coin=? order by ts", (coin,)).fetchall()
    ev = []
    for ts, addr, szi, mark, prev, pts in rows:
        if prev is None or mark is None:
            continue
        d = szi - prev
        if d == 0:
            continue
        ev.append({"ts": ts, "addr": addr, "usd": abs(d) * mark, "side": 1 if d > 0 else -1,
                   "detect_lag_s": (ts - pts) / 1000 if pts else None})
    return ev


def dedup(events, sep_s=DEDUP_S):
    out, last = [], {}
    for e in sorted(events, key=lambda x: x["ts"]):
        k = e["side"]
        if k in last and e["ts"] - last[k] < sep_s * 1000:
            continue
        last[k] = e["ts"]
        out.append(e)
    return out


def nearest(ts_list, px_list, t):
    i = bisect.bisect_left(ts_list, t)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(ts_list):
            if best is None or abs(ts_list[j] - t) < abs(ts_list[best] - t):
                best = j
    if best is None or abs(ts_list[best] - t) > MAX_MARK_GAP_MS:
        return None
    return px_list[best]


def fwd_returns(events, ts_list, px_list, h_min):
    rets = []
    for e in events:
        p0 = nearest(ts_list, px_list, e["ts"])
        p1 = nearest(ts_list, px_list, e["ts"] + h_min * 60_000)
        if p0 is None or p1 is None or e["ts"] + h_min * 60_000 > ts_list[-1]:
            continue
        rets.append(e["side"] * (p1 / p0 - 1) * 1e4)
    return rets


def summarize(rets, seed=0):
    n = len(rets)
    out = {"n": n}
    if n == 0:
        return out
    out.update(mean_bps=round(statistics.mean(rets), 2), median_bps=round(statistics.median(rets), 2),
               hit_rate=round(sum(1 for r in rets if r > 0) / n, 3))
    if n >= 10 and SV is not None:
        m, lo, hi = SV.block_bootstrap_ci(rets, n_resamples=2000, seed=seed)
        out["mean_ci95_bps"] = [round(lo, 2), round(hi, 2)]
    else:
        out["mean_ci95_bps"] = None
        out["ci_note"] = "n<10 或缺少 stat_validation，不给置信区间"
    return out


def baseline(ts_list, px_list, h_min):
    """同一窗口内所有 mark 时刻的无条件前向收益（不带方向）——用来看样本窗口本身有没有趋势。"""
    rets = []
    for t, p in zip(ts_list, px_list):
        p1 = nearest(ts_list, px_list, t + h_min * 60_000)
        if p1 is not None and t + h_min * 60_000 <= ts_list[-1]:
            rets.append((p1 / p - 1) * 1e4)
    return {"n": len(rets), "mean_bps_unsigned": round(statistics.mean(rets), 2) if rets else None}


def load_whale_flow(coin, whale_dir=WHALE_DIR):
    """从 events.jsonl 取 whale_flow。返回 (events, stats)；events=None 表示文件不可读。
    每个事件: ts_fill(或 None), ts_obs, ts_start(=fill_ts 否则 observed_ts), group('fill'|'observed'), side(成交方向±1), usd。"""
    rows, st = W.iter_events(whale_dir)
    if rows is None:
        return None, st
    out, seen = [], set()
    st.update(n_flow_coin=0, dropped_no_direction=0, dropped_no_time=0, dropped_stale_flag=0, dropped_duplicate=0, dropped_bad_usd=0)
    for e in rows:
        if e.get("kind") != "whale_flow" or e.get("coin") != coin:
            continue
        st["n_flow_coin"] += 1
        if e.get("stale"):
            st["dropped_stale_flag"] += 1; continue
        sg = W.flow_trade_sign(e)
        if sg == 0:
            st["dropped_no_direction"] += 1; continue
        usd = e.get("usd")
        if not isinstance(usd, (int, float)) or usd <= 0:
            st["dropped_bad_usd"] += 1; continue
        fts, ots = e.get("fill_ts"), e.get("observed_ts")
        start = fts if fts is not None else (ots if ots is not None else e.get("ts"))
        if start is None:
            st["dropped_no_time"] += 1; continue
        key = (e.get("addr"), start, e.get("side"), e.get("action"), round(usd, 2))
        if key in seen:
            st["dropped_duplicate"] += 1; continue
        seen.add(key)
        out.append({"ts": int(start), "ts_fill": fts, "ts_obs": ots if ots is not None else None, "side": sg, "usd": float(usd),
                    "group": "fill" if fts is not None else "observed", "fill_match": e.get("fill_match"),
                    "addr": e.get("addr")})
    return out, st


def load_depth_mid_series(coin, depth_dir=DEPTH_DIR):
    """HL 盘口 mid 序列（只取 venue=hyperliquid, ok=true, stale=false 的记录；时间用 exch_ts）。"""
    p = os.path.join(depth_dir, coin.replace(":", "_") + ".jsonl")
    pts = {}
    try:
        with open(p) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("venue") == "hyperliquid" and r.get("ok") and not r.get("stale") and r.get("mid") and r.get("exch_ts"):
                    pts[r["exch_ts"]] = r["mid"]
    except OSError:
        return [], []
    ks = sorted(pts)
    return ks, [pts[k] for k in ks]


def _group_result(sel, ts_list, px_list, thresholds):
    res = {}
    for th in thresholds:
        s_ = dedup([e for e in sel if e["usd"] >= th])
        row = {"n_events_before_dedup": sum(1 for e in sel if e["usd"] >= th), "n_events_dedup": len(s_),
               "n_buy": sum(1 for e in s_ if e["side"] > 0), "n_sell": sum(1 for e in s_ if e["side"] < 0), "horizons": {}}
        for h in HORIZONS_MIN:
            s = summarize(fwd_returns(s_, ts_list, px_list, h))
            s["enough_for_claim"] = s["n"] >= MIN_N_CLAIM
            s["baseline_unsigned_drift"] = baseline(ts_list, px_list, h)
            row["horizons"][str(h) + "m"] = s
        res["usd>=%d" % th] = row
    return res


def run(coin, db=DB, whale_dir=WHALE_DIR, depth_dir=DEPTH_DIR, thresholds=(50_000, 100_000), now_ms=None):
    now_ms = now_ms or int(time.time() * 1000)
    res = {"coin": coin, "generated_ts": now_ms, "preliminary": True, "dedup_s": DEDUP_S, "min_n_claim": MIN_N_CLAIM,
           "skipped": False, "groups": {}}
    ok, why, health = W.gate(coin, whale_dir, now_ms)
    fallback = False
    ev, st = load_whale_flow(coin, whale_dir)
    if ev is None:
        # events.jsonl 缺失/不可读：才允许回退到 hl.db（只读，仅 xyz）
        if coin.startswith("xyz:"):
            fallback = True
            res["event_source"] = "hl.db.pos_hist（回退：events.jsonl 不可读：%s）" % st.get("error")
        else:
            res.update(skipped=True, skip_reason="events.jsonl 不可读(%s)且主市场无 hl.db 回退" % st.get("error"), event_source=None)
            return res
    else:
        res["event_source"] = "shared/whale/events.jsonl"
        res["events_file"] = st
        res["whale_health"] = {"gate_ok": ok, "health_age_s": None if health is None else health.get("_age_s"),
                               "overall": None if health is None else health.get("overall"),
                               "not_ok": None if health is None else health.get("not_ok")}
        if not ok:
            res.update(skipped=True, skip_reason="Whale 数据不可用，已跳过事件研究（不使用旧数据）：" + why)
            return res
    # 价格
    if coin.startswith("xyz:"):
        con = ro_db(db)
        marks = con.execute("select ts,mark from marks where coin=? and mark is not null order by ts", (coin,)).fetchall()
        if fallback:
            ev = load_pos_hist_events(con, coin)
            for e in ev:
                e["group"] = "observed"; e["ts_fill"] = None; e["ts_obs"] = e["ts"]
        con.close()
        ts_list = [m[0] for m in marks]; px_list = [m[1] for m in marks]
        res["price_source"] = "hl.db.marks (HL mark price, ~20s)"
    else:
        ts_list, px_list = load_depth_mid_series(coin, depth_dir)
        res["price_source"] = "shared/depth HL l2Book mid (ok 且 stale=false, ~20s; mid 不是成交价)"
    res["window"] = {"start": ts_list[0] if ts_list else None, "end": ts_list[-1] if ts_list else None,
                     "minutes": round((ts_list[-1] - ts_list[0]) / 60000, 1) if ts_list else 0, "n_marks": len(ts_list),
                     "last_price_age_s": round((now_ms - ts_list[-1]) / 1000, 1) if ts_list else None}
    res["caveats"] = ["初步结果：窗口只有几十分钟~几小时，单一行情段，不能外推",
                      "价格是 mark/mid，不是成交价；起点价取最近一条（距离>%ds 的事件丢弃，不外推）" % (MAX_MARK_GAP_MS // 1000),
                      "observed 组的起点是“轮询发现”的时刻，真实成交更早(最多一个轮询间隔)，起点价与事件方向之间有偏",
                      "事件之间相关（同一批大户/同一波行情），CI 低估不确定性",
                      "cut 可能是主动减仓也可能含被动平仓，这里不区分",
                      "n<%d 的格子只是描述，不构成结论" % MIN_N_CLAIM]
    if not ts_list:
        res.update(skipped=True, skip_reason="无价格数据")
        return res
    if res["window"]["last_price_age_s"] > 180:
        res["caveats"].append("价格序列已陈旧 %.0fs，最近事件的后续收益不可算" % res["window"]["last_price_age_s"])
    res["n_events_raw"] = len(ev)
    fill = [e for e in ev if e["group"] == "fill"]
    obs = [e for e in ev if e["group"] == "observed"]
    res["n_groups_raw"] = {"fill_ts": len(fill), "observed_only": len(obs)}
    lags = [(e["ts_obs"] - e["ts_fill"]) / 1000 for e in fill if e["ts_obs"] is not None]
    if lags:
        res["observed_minus_fill_s"] = {"n": len(lags), "median": round(statistics.median(lags), 1), "max": round(max(lags), 1)}
    lag2 = [e["detect_lag_s"] for e in ev if e.get("detect_lag_s") is not None]
    if lag2:
        res["detect_lag_s_median"] = round(statistics.median(lag2), 1)
    res["groups"]["fill_ts_from_fill"] = {"label": "有 fill_ts，从成交时刻起算（描述性，实盘当时并不知道）", "results": _group_result(fill, ts_list, px_list, thresholds)}
    fill_obs = [dict(e, ts=e["ts_obs"]) for e in fill if e["ts_obs"] is not None]
    res["groups"]["fill_ts_from_observed"] = {"label": "有 fill_ts，从 observed_ts 起算（实盘能知道事件的时刻）", "results": _group_result(fill_obs, ts_list, px_list, thresholds)}
    res["groups"]["observed_only"] = {"label": "无 fill_ts，从 observed_ts 起算", "results": _group_result(obs, ts_list, px_list, thresholds)}
    return res


def to_md(r):
    L = ["# %s whale_flow 事件后价格路径（**初步，样本小，勿据此交易**）" % r["coin"], ""]
    if r.get("skipped"):
        return "\n".join(L + ["**本次跳过**：%s（生成于 UTC ms %d）" % (r.get("skip_reason"), r["generated_ts"])]) + "\n"
    L.append("- 事件来源：%s；价格：%s" % (r["event_source"], r["price_source"]))
    w = r["window"]
    L.append("- 价格窗口：%s 分钟，%d 个价格点；原始 whale_flow 事件 %d 个（有 fill_ts %d / 仅 observed_ts %d）；同向 %ds 去重"
             % (w["minutes"], w["n_marks"], r["n_events_raw"], r["n_groups_raw"]["fill_ts"], r["n_groups_raw"]["observed_only"], r["dedup_s"]))
    if "events_file" in r:
        e = r["events_file"]
        L.append("- events.jsonl：%d 行，坏行 %d；本币 whale_flow %d，丢弃：无法判定方向 %d / 无时间 %d / 重复 %d / stale 标记 %d / usd 无效 %d"
                 % (e["lines"], e["bad_lines"], e["n_flow_coin"], e["dropped_no_direction"], e["dropped_no_time"], e["dropped_duplicate"], e["dropped_stale_flag"], e["dropped_bad_usd"]))
    if "observed_minus_fill_s" in r:
        o = r["observed_minus_fill_s"]
        L.append("- observed_ts − fill_ts：中位 %ss，最大 %ss（n=%d）" % (o["median"], o["max"], o["n"]))
    if "detect_lag_s_median" in r:
        L.append("- 检测延迟中位数 %ss" % r["detect_lag_s_median"])
    for gk, g in r["groups"].items():
        L += ["", "## 分组：" + g["label"]]
        for th, row in g["results"].items():
            L += ["", "### 阈值 %s：去重前 %d → 去重后 %d（买 %d / 卖 %d）" % (th, row["n_events_before_dedup"], row["n_events_dedup"], row["n_buy"], row["n_sell"]),
                  "", "| 视界 | n | 均值bps(顺大户成交方向) | 中位数 | 胜率 | 95%CI | 同窗无条件漂移(n) | 可下结论 |", "|---|---|---|---|---|---|---|---|"]
            for h, s in row["horizons"].items():
                if s["n"] == 0:
                    L.append("| %s | 0 | — | — | — | — | — | 否 |" % h); continue
                L.append("| %s | %d | %s | %s | %s | %s | %s(%d) | %s |" % (h, s["n"], s["mean_bps"], s["median_bps"], s["hit_rate"],
                         s["mean_ci95_bps"] or "n/a", s["baseline_unsigned_drift"]["mean_bps_unsigned"], s["baseline_unsigned_drift"]["n"],
                         "是" if s["enough_for_claim"] else "否(n<%d)" % r["min_n_claim"]))
    L += ["", "## 局限"] + ["- " + c for c in r["caveats"]]
    return "\n".join(L) + "\n"


def write_result(r, out_dir=OUT_DIR):
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, r["coin"].replace(":", "_") + "_event_study")
    for ext, content in (("json", json.dumps(r, ensure_ascii=False, indent=1, allow_nan=False)), ("md", to_md(r))):
        tmp = "%s.%s.tmp.%d" % (base, ext, os.getpid())
        with open(tmp, "w") as f:
            f.write(content)
        os.replace(tmp, "%s.%s" % (base, ext))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coins", default=COINS_DEFAULT)
    ap.add_argument("--loop", type=float, default=0, help="每 N 秒刷新；0=只跑一次")
    ap.add_argument("--pidfile")
    a = ap.parse_args()
    if a.pidfile:
        open(a.pidfile, "w").write(str(os.getpid()))
    while True:
        logcap.rotate_own_stdout()
        for c in a.coins.split(","):
            try:
                r = run(c)
                write_result(r)
                if not a.loop:
                    print(to_md(r))
            except Exception as e:
                print("event_study failed", c, repr(e), file=sys.stderr, flush=True)
        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
