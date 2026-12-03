#!/usr/bin/env python3
"""清算密集区 x 挡板深度 融合分析（只读；不下单；不碰任何密钥）。

输入：
  1) Whale Bot 的 /workspace/hl-probe/data/hl.db（只读 URI mode=ro）：pos_now(xyz 市场)；主市场回退读 whale.db m_pos_now（10-29 起，pos_main 已停更）
  2) 本项目深度采集器输出 /workspace/shared/depth/latest/<coin>.json
输出：/workspace/shared/fusion/<coin>_latest.json 和 <coin>_latest.md

数据真实性原则：
  - 深度缺失/只有区间 -> 比值给区间或 null，不补数；
  - 清算价缺失的仓位单独计入 liq_unknown，不参与比值；
  - 输出里写明样本量、覆盖率、陈旧度、规则阈值；不做超出数据支持的结论。
"""
import argparse, json, os, sqlite3, time, sys
import whale_io as W
import alerts as A
sys.path.insert(0, "/workspace/whale-bot/lib")
import dailyrange as _DR
import logcap

DB = "/workspace/hl-probe/data/hl.db"
DEPTH_DIR = "/workspace/shared/depth"
OUT_DIR = "/workspace/shared/fusion"
N_BINS, BIN_PCT = 10, 0.5
# 规则阈值（写入输出，便于复核；不是回测出来的最优值）
RULES = {"high": "累计清算额/累计挡板深度上界 >= 1.0（即使按最大可能深度也挡不住）",
         "possible": "累计清算额/累计挡板深度下界 >= 1.0（按最小可能深度会被吃穿）或 上界比值>=0.5",
         "near_pct": 3.0, "note": "near=该档外沿距 mid <= near_pct%；阈值为经验设定，未经回测验证"}
STALE_DEPTH_S = 90
OLD_POS_S = 600
COINALYZE_LATEST = "/workspace/shared/coinalyze/latest"
BINANCE_PERP_SYM = {"BTC": "BTCUSDT_PERP.A", "ETH": "ETHUSDT_PERP.A", "HYPE": "HYPEUSDT_PERP.A", "ZEC": "ZECUSDT_PERP.A"}
BINANCE_STALE_S = 180


def binance_perp_ref(coin, now_ms, latest_dir=None):
    """币安 USDT 永续参考字段（Coinalyze 采集器 latest/，只读）。不参与任何比值/告警；缺失为 None。"""
    sym = BINANCE_PERP_SYM.get(coin)
    if not sym:
        return None
    try:
        d = json.load(open(os.path.join(latest_dir or COINALYZE_LATEST, sym + ".json")))
    except (OSError, ValueError) as e:
        return {"symbol": sym, "ok": False, "reason": "latest 不可读: %s" % type(e).__name__}
    age = (now_ms - d["fetch_ts"]) / 1000 if isinstance(d.get("fetch_ts"), (int, float)) else None
    v = lambda k: (d.get(k) or {}).get("value")
    liq = (d.get("liquidations_closed_window") or {}).get("60m")
    return {"symbol": sym, "ok": True, "source": "Coinalyze (Binance)", "fetch_ts": d.get("fetch_ts"),
            "age_s": None if age is None else round(age, 1), "stale": age is None or age > BINANCE_STALE_S,
            "oi_usd": v("oi_usd"), "funding_rate_pct": v("funding_rate_pct"),
            "predicted_funding_rate_pct": v("predicted_funding_rate_pct"),
            "liq_60m_long_usd": liq.get("long_usd") if liq else None,
            "liq_60m_short_usd": liq.get("short_usd") if liq else None,
            "lsr_5m_ratio": (d.get("lsr_5m_last_closed") or {}).get("ratio"),
            "note": "仅参考：资金费率单位为 %（Coinalyze 文档）；OI/清算为 USD；HL 清算冲击仍只用 HL 盘口评估"}


def fname(coin):
    return coin.replace(":", "_")


def ro_db(path=DB):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)


SNAP_DIR = "/workspace/shared/whale/positions"
SNAP_MAX_AGE_S = 180      # 快照每 60s 重写；超过 180s 视为 Whale 快照器已停
SNAP_MARK_MAX_AGE_S = 120  # 快照内标记价超过 120s 视为陈旧


WHALE_DB = "/workspace/hl-probe/data/whale.db"
MAIN_POS_MAX_AGE_MS = 3 * 3600 * 1000   # 与 Whale 快照同口径：只用 3h 内刷新过的主市场仓位


def load_positions(con, coin, now_ms, whale_db=None):
    """【回退路径】返回 (来源表名, list of dict(side, pv, liq, status, ts))。
    xyz:* 用 hl.db.pos_now（collector 实时写）；主市场用 whale.db.m_pos_now（hlmain 实时写，只取 3h 内刷新）。
    10-29 起 main_collector 已停，hl.db.pos_main 不再更新，不再使用。
    注意：回退表里没有 liq_status，无法区分“远端(>60%)”和“缺失”，两者都只能算 unknown。"""
    if coin.startswith("xyz:"):
        tbl = "hl.db.pos_now"
        rows = con.execute("select addr,szi,pv,liq,ts,lev_type,lev from pos_now where coin=?", (coin,)).fetchall()
    else:
        tbl = "whale.db.m_pos_now"
        w = ro_db(whale_db or WHALE_DB)
        try:
            rows = w.execute("select addr,szi,pv,liq,ts,lev_type,lev from m_pos_now where coin=? and ts>?",
                             (coin, now_ms - MAIN_POS_MAX_AGE_MS)).fetchall()
        finally:
            w.close()
    out = []
    for addr, szi, pv, liq, ts, lt, lev in rows:
        if not szi or pv is None:
            continue
        out.append({"addr": addr, "side": "long" if szi > 0 else "short", "pv": abs(pv),
                    "liq": liq if (liq is not None and liq > 0) else None, "status": None, "ts": ts, "lev_type": lt})
    return tbl, out


def load_snapshot(coin, now_ms, snap_dir=None):
    """读 Whale 的 positions/<coin>.json（只读）。返回 (info, positions, None) 或 (None, None, 不可用原因)。
    闸门：index 中该币 stale=false；文件 schema 正确；文件 ts 年龄 <=180s；标记价年龄 <=120s。"""
    sd = snap_dir or SNAP_DIR
    fn = os.path.join(sd, coin.replace(":", "_") + ".json")
    try:
        idx = json.load(open(os.path.join(sd, "latest_index.json")))
    except (OSError, ValueError) as e:
        return None, None, "latest_index.json 不可读(%s)" % type(e).__name__
    ent = (idx.get("coins") or {}).get(coin)
    if not ent:
        return None, None, "latest_index.json 无 %s" % coin
    if ent.get("stale"):
        return None, None, "index 标记 stale: %s" % ent.get("stale_reason")
    try:
        d = json.load(open(fn))
    except (OSError, ValueError) as e:
        return None, None, "%s 不可读(%s)" % (os.path.basename(fn), type(e).__name__)
    if d.get("schema") != "whale_positions/v1" or d.get("coin") != coin or not isinstance(d.get("positions"), list):
        return None, None, "快照 schema/coin 不符"
    age = (now_ms - d.get("ts", 0)) / 1000
    if age > SNAP_MAX_AGE_S:
        return None, None, "快照已陈旧 %.0fs(>%ds)" % (age, SNAP_MAX_AGE_S)
    mage = (now_ms - d.get("mark_ts", 0)) / 1000 if d.get("mark_ts") else None
    if mage is None or mage > SNAP_MARK_MAX_AGE_S:
        return None, None, "快照标记价陈旧或缺失(%s s)" % (None if mage is None else round(mage))
    pos, bad = [], 0
    for p in d["positions"]:
        n, sd_ = p.get("notional_usd"), p.get("side")
        if not isinstance(n, (int, float)) or n <= 0 or sd_ not in ("long", "short"):
            bad += 1
            continue
        liq = p.get("liq")
        pos.append({"addr": p.get("addr_hash"), "side": sd_, "pv": float(n),
                    "liq": liq if (isinstance(liq, (int, float)) and liq > 0) else None,
                    "status": p.get("liq_status"), "ts": p.get("updated_ts"), "lev_type": p.get("lev_type")})
    info = {"source_kind": "whale_snapshot", "path": fn, "snapshot_ts": d["ts"], "snapshot_age_s": round(age, 1),
            "mark": d.get("mark"), "mark_ts": d.get("mark_ts"), "mark_age_s": round(mage, 1),
            "n_declared": d.get("n"), "n_rows_dropped_invalid": bad,
            "whale_liq_null_share": d.get("liq_null_share"), "excluded_older_than_3h": d.get("excluded_older_than_3h")}
    return info, pos, None


def coverage_info(con, coin, pos, now_ms, whale_dir=None, same_sample=None):
    """覆盖率：优先 Whale 的 coverage.json（口径：样本名义/(OI/2)，每侧）。
    另按“本分析实际使用的样本”(hl.db 表里的仓位) 自算一遍同口径覆盖率——主市场 hl.db.pos_main 只是 Whale 新采集器样本的子集，
    两者不是同一个样本，所以不能把 coverage.json 的数直接当作本分析样本的覆盖率。hl.db.cov 仅在 coverage.json 不可用时作回退。"""
    wd = whale_dir or W.WHALE_DIR
    wc, err = W.read_coverage(coin, wd, now_ms)
    out = {"available": False}
    long_usd = sum(p["pv"] for p in pos if p["side"] == "long")
    short_usd = sum(p["pv"] for p in pos if p["side"] == "short")
    if wc:
        half = (wc["oi_usd"] or 0) / 2
        out.update(available=True, source="shared/whale/coverage.json",
                   whale_published={"long_cov": round(wc["long_cov"], 4), "short_cov": round(wc["short_cov"], 4),
                                    "n_long": wc["n_long"], "n_short": wc["n_short"], "oi_usd": wc["oi_usd"],
                                    "sample_long_usd": wc["sample_long_usd"], "sample_short_usd": wc["sample_short_usd"],
                                    "age_s": wc["age_s_now"], "stale": wc["stale_flag_local"], "definition": wc["definition"]},
                   long_cov=round(long_usd / half, 4) if half else None, short_cov=round(short_usd / half, 4) if half else None,
                   own_sample_usd={"long": round(long_usd, 2), "short": round(short_usd, 2)},
                   basis="long_cov/short_cov=本分析所用持仓样本(Whale 快照；回退时为 hl.db)名义 /(coverage.json 的 oi_usd/2)；whale_published=Whale 自己样本的覆盖率",
                   same_sample_as_whale=bool(coin.startswith("xyz:")) if same_sample is None else bool(same_sample),
                   note=("本分析使用 Whale 持仓快照，与 coverage.json 同一样本（时点不同步）" if same_sample else
                         "xyz：hl.db.pos_now 即 Whale 采集样本，两者应接近" if coin.startswith("xyz:") else
                         "主市场回退：whale.db.m_pos_now（hlmain 3h 内刷新）与 Whale 快照同源但未经快照闸门，本分析的覆盖率以 long_cov/short_cov 为准；Whale 完整样本的覆盖在 whale_published"))
        if wc["stale_flag_local"]:
            out["warning"] = "coverage.json 中该币记录陈旧(%ss，阈值 %ds)，覆盖率仅供参考" % (wc["age_s_now"], W.COVERAGE_MAX_AGE_S)
        return out
    out["coverage_json_error"] = err
    try:
        if con is None:
            raise sqlite3.Error("no db")
        r = con.execute("select ts,long_usd,short_usd,oi_usd,n_polled,n_pool,n_holders from cov where coin=? order by ts desc limit 1", (coin,)).fetchone()
    except sqlite3.Error:
        r = None
    if not r:
        out["note"] = "coverage.json 不可用且 hl.db 无该币种覆盖率记录；样本占全市场 OI 的比例未知"
        return out
    ts, lu, su, oi, npol, npool, nh = r
    out.update(available=True, source="hl.db.cov（回退）", ts=ts, oi_usd=oi,
               long_cov=round(lu / oi, 4) if oi else None, short_cov=round(su / oi, 4) if oi else None,
               basis="回退口径：样本名义/OI（注意：与 Whale 的 样本/(OI/2) 不同，数值约小一倍）", n_polled=npol, n_pool=npool)
    return out


def whale_clusters(coin, now_ms, whale_dir=None, max_age_s=1800):
    """Whale liq_cluster 事件的最新快照（按 side+lo+hi 取最新一条），仅作交叉参考，不参与本模块比值。
    health.json 不通过则返回 None+原因。"""
    wd = whale_dir or W.WHALE_DIR
    ok, why, _ = W.gate(coin, wd, now_ms)
    if not ok:
        return {"available": False, "reason": "Whale 数据不可用: " + why}
    rows, st = W.iter_events(wd)
    if rows is None:
        return {"available": False, "reason": st.get("error")}
    latest = {}
    for e in rows:
        if e.get("kind") != "liq_cluster" or e.get("coin") != coin or e.get("stale"):
            continue
        k = (e.get("side"), e.get("lo"), e.get("hi"))
        if k not in latest or (e.get("collected_ts") or 0) >= (latest[k].get("collected_ts") or 0):
            latest[k] = e
    out = []
    for e in sorted(latest.values(), key=lambda x: (x["side"], x["px"])):
        age = (now_ms - (e.get("collected_ts") or 0)) / 1000
        if age > max_age_s:
            continue
        pk = e.get("depth_peak_bin") or {}
        out.append({"side": e["side"], "px": e["px"], "dist_pct": e.get("dist_pct"), "lo": e.get("lo"), "hi": e.get("hi"),
                    "usd": e["usd"], "n_positions": e.get("n_positions"), "liq_null_share": e.get("liq_null_share"),
                    "age_s": round(age, 0), "whale_depth_peak_bin": {k: pk.get(k) for k in ("k", "q", "liq_usd", "depth_lo", "depth_hi", "liq_to_depth", "liq_to_depth_min", "liq_to_depth_max")} if pk else None,
                    "depth_status": e.get("depth_status")})
    return {"available": True, "source": "shared/whale/events.jsonl liq_cluster（Whale 样本，非全市场）", "max_age_s": max_age_s, "clusters": out}


def bin_liq(positions, mid, side):
    """side='long'：清算价在 mid 下方 -> 砸盘，对应 bid 档；'short'：上方 -> 买盘，对应 ask 档。
    返回 bins, beyond, unknown, wrong, old_share, detail。
    分类（按 Whale 约定）：
      - liq_status=far_gt60pct → beyond（计入 >5% 桶，是“远端”不是缺失）
      - liq_status=missing / liq 为空(含 hl.db 回退里的空值) → unknown（缺失，单独报告，绝不进 >5% 桶）
      - liq_status=wrong_side，或自算清算价在 HL mid 另一侧 → wrong（单独报告，同样视为不可用，绝不进 >5% 桶）
      - 其余有清算价：按距 mid 的 0.5% 分档，>5% 进 beyond"""
    bins = [{"usd": 0.0, "n": 0} for _ in range(N_BINS)]
    beyond = {"usd": 0.0, "n": 0}
    unknown = {"usd": 0.0, "n": 0}
    wrong = {"usd": 0.0, "n": 0}
    det = {"far_gt60pct": {"usd": 0.0, "n": 0}, "beyond_5_to_60": {"usd": 0.0, "n": 0},
           "missing": {"usd": 0.0, "n": 0}, "wrong_side_whale": {"usd": 0.0, "n": 0},
           "wrong_side_vs_mid": {"usd": 0.0, "n": 0}, "total": {"usd": 0.0, "n": 0}}
    old_usd = tot_usd = 0.0
    for p in positions:
        if p["side"] != side:
            continue
        det["total"]["usd"] += p["pv"]; det["total"]["n"] += 1
        st = p.get("status")
        if st == "wrong_side":
            wrong["usd"] += p["pv"]; wrong["n"] += 1
            det["wrong_side_whale"]["usd"] += p["pv"]; det["wrong_side_whale"]["n"] += 1
            continue
        if st == "far_gt60pct":
            beyond["usd"] += p["pv"]; beyond["n"] += 1
            det["far_gt60pct"]["usd"] += p["pv"]; det["far_gt60pct"]["n"] += 1
            continue
        if p["liq"] is None:       # missing，或未知状态下 liq 为空：一律 unknown
            unknown["usd"] += p["pv"]; unknown["n"] += 1
            det["missing"]["usd"] += p["pv"]; det["missing"]["n"] += 1
            continue
        d = (mid - p["liq"]) / mid * 100 if side == "long" else (p["liq"] - mid) / mid * 100
        if d <= 0:       # 清算价已在现价另一侧：数据异常/过期，不使用
            wrong["usd"] += p["pv"]; wrong["n"] += 1
            det["wrong_side_vs_mid"]["usd"] += p["pv"]; det["wrong_side_vs_mid"]["n"] += 1
            continue
        k = int(d // BIN_PCT)
        if k >= N_BINS:
            beyond["usd"] += p["pv"]; beyond["n"] += 1
            det["beyond_5_to_60"]["usd"] += p["pv"]; det["beyond_5_to_60"]["n"] += 1
            continue
        bins[k]["usd"] += p["pv"]; bins[k]["n"] += 1
        tot_usd += p["pv"]
        if p.get("age_s") is not None and p["age_s"] > OLD_POS_S:
            old_usd += p["pv"]
    return bins, beyond, unknown, wrong, (old_usd / tot_usd if tot_usd else None), det


def _ratio(num, den):
    return None if (den is None or den <= 0) else round(num / den, 4)


def join_side(liq_bins, depth_bins, mid):
    out, cum_liq, cum_lo, cum_hi, cum_known = [], 0.0, 0.0, 0.0, True
    for k in range(N_BINS):
        lq = liq_bins[k]
        db = depth_bins[k] if depth_bins else None
        cum_liq += lq["usd"]
        if db is None or db["q"] == "null":
            cum_known = False
        else:
            cum_lo += db["lo"]; cum_hi += db["hi"]
        row = {"k": k + 1, "dist_pct": [round(k * BIN_PCT, 2), round((k + 1) * BIN_PCT, 2)],
               "liq_usd": round(lq["usd"], 2), "liq_n": lq["n"],
               "depth_q": db["q"] if db else "null",
               "depth_usd": db["usd"] if db else None, "depth_lo": db["lo"] if db else None,
               "depth_hi": db["hi"] if db else None}
        ok = db is not None and db["q"] != "null"
        row["ratio_min"] = _ratio(lq["usd"], db["hi"]) if ok else None   # 乐观：按最大深度
        row["ratio_max"] = _ratio(lq["usd"], db["lo"]) if ok else None   # 悲观：按最小深度
        row["cum_liq_usd"] = round(cum_liq, 2)
        row["cum_depth_lo"] = round(cum_lo, 2) if cum_known else None
        row["cum_depth_hi"] = round(cum_hi, 2) if cum_known else None
        row["cum_ratio_min"] = _ratio(cum_liq, cum_hi) if cum_known else None
        row["cum_ratio_max"] = _ratio(cum_liq, cum_lo) if cum_known else None
        flag, why = "unknown", "该档或更近的档缺少深度数据"
        if cum_known:
            near = (k + 1) * BIN_PCT <= RULES["near_pct"]
            if cum_liq == 0:
                flag, why = "none", "累计清算额为 0"
            elif cum_hi > 0 and cum_liq / cum_hi >= 1.0:
                flag, why = "high", "累计清算额 >= 累计深度上界"
            elif (cum_lo <= 0) or cum_liq / cum_lo >= 1.0 or (cum_hi > 0 and cum_liq / cum_hi >= 0.5):
                flag, why = "possible", "累计清算额 >= 累计深度下界，或 >= 0.5x 上界"
            else:
                flag, why = "low", "累计清算额明显小于累计深度"
            row["near"] = near
        else:
            row["near"] = (k + 1) * BIN_PCT <= RULES["near_pct"]
        row["flag"], row["flag_why"] = flag, why
        # 档内局部：该档清算额即使按最大深度也超过本档深度 -> 价格会穿过该档（不等于连环爆仓，累计口径见 flag）
        row["local_exceeds"] = bool(ok and lq["usd"] > 0 and (db["hi"] == 0 or lq["usd"] >= db["hi"]))
        out.append(row)
    return out


def analyze(coin, db_path=DB, depth_dir=DEPTH_DIR, now_ms=None, snap_dir=None):
    now_ms = now_ms or int(time.time() * 1000)
    res = {"coin": coin, "generated_ts": now_ms, "rules": RULES, "ok": False, "reasons": []}
    try:   # r4: 日波幅（14 日中位 HL 日内高低幅，自研口径，非行业标准）；不可用 → None，告警候选为空
        res["daily_range"] = _DR.get(coin)
    except Exception:
        res["daily_range"] = None
    try:
        depth = json.load(open(os.path.join(depth_dir, "latest", fname(coin) + ".json")))
    except (OSError, ValueError) as e:
        res["reasons"].append("深度文件不可读: %s" % type(e).__name__)
        return res
    hl = depth.get("hyperliquid")
    if not hl or not hl.get("ok"):
        res["reasons"].append("缺少 hyperliquid 深度记录（清算发生在 HL，挡板必须用 HL 自己的盘口）")
        return res
    age = (now_ms - hl["ts"]) / 1000
    res["depth"] = {"venue": "hyperliquid", "endpoint": hl["endpoint"], "fetch_ts": hl["ts"], "exch_ts": hl["exch_ts"],
                    "age_s": round(age, 1), "stale": bool(hl["stale"] or age > STALE_DEPTH_S),
                    "mid": hl["mid"], "coverage_pct": hl["coverage_pct"], "warnings": hl["warnings"]}
    if res["depth"]["stale"]:
        res["reasons"].append("HL 深度已陈旧(%.0fs)，结果仅供参考" % age)
    mid = hl["mid"]
    # 持仓来源：优先 Whale 持仓快照（过闸门）；快照陈旧/不可读才回退 hl.db（只读，明确标注）
    snap_info, pos, why = load_snapshot(coin, now_ms, snap_dir)
    fallback_reason = None
    con = None
    if snap_info is not None:
        tbl = "whale positions/%s.json" % fname(coin)
        same_sample = True
    else:
        fallback_reason = why
        res["reasons"].append("Whale 持仓快照不可用(%s)，已回退 hl.db 只读数据（样本更小、无 liq_status，远端/缺失无法区分）" % why)
        try:
            con = ro_db(db_path)
            tbl, pos = load_positions(con, coin, now_ms)
        except sqlite3.Error as e:
            res["reasons"].append("hl.db 读取失败: %s" % e)
            return res
        snap_info = {"source_kind": "hl.db_fallback", "fallback_reason": fallback_reason}
        same_sample = None
    try:
        cov = coverage_info(con, coin, pos, now_ms, same_sample=same_sample)
    finally:
        if con is not None:
            con.close()
    for p in pos:
        p["age_s"] = (now_ms - p["ts"]) / 1000 if p.get("ts") else None
    ages = [p["age_s"] for p in pos if p["age_s"] is not None]
    n_ok = sum(1 for p in pos if p["liq"] and p.get("status") in (None, "ok"))
    res["positions"] = {"source_table": tbl, "source": snap_info, "n_total": len(pos), "n_with_liq": n_ok,
                        "pv_total_usd": round(sum(p["pv"] for p in pos), 2),
                        "max_row_age_s": round(max(ages, default=0), 0),
                        "coverage": cov,
                        "caveat": "cross 保证金仓位的清算价依赖账户内其它仓位，仅为快照估计；小户刷新慢，清算价可能过期；样本偏大户、非全市场"}
    for side, key in (("long", "bid"), ("short", "ask")):
        lb, beyond, unknown, wrong, old_share, det = bin_liq(pos, mid, side)
        tot = det["total"]["usd"]
        res[side] = {
            "maps_to_depth_side": key,
            "n_side": det["total"]["n"], "usd_side": round(tot, 2),
            "liq_unknown": {"n": unknown["n"], "usd": round(unknown["usd"], 2),
                            "share_usd": round(unknown["usd"] / tot, 4) if tot else None,
                            "note": "liq_status=missing（或回退路径下 liq 为空）：真缺失，未计入比值；该方向清算额因此是下限"},
            "liq_wrong_side": {"n": wrong["n"], "usd": round(wrong["usd"], 2),
                               "share_usd": round(wrong["usd"] / tot, 4) if tot else None,
                               "n_whale_flagged": det["wrong_side_whale"]["n"], "n_vs_hl_mid": det["wrong_side_vs_mid"]["n"],
                               "note": "清算价方向矛盾(Whale wrong_side 或相对 HL mid 反向)：视为不可用，已剔除；不计入 >5% 桶"},
            "liq_beyond_5pct": {"n": beyond["n"], "usd": round(beyond["usd"], 2),
                                "far_gt60pct": {"n": det["far_gt60pct"]["n"], "usd": round(det["far_gt60pct"]["usd"], 2)},
                                "from_5_to_60pct": {"n": det["beyond_5_to_60"]["n"], "usd": round(det["beyond_5_to_60"]["usd"], 2)},
                                "note": "far_gt60pct(清算价距现价>60%，原始值在 liq_raw)与 5%~60% 的有效清算价；都是“±5% 以外”，不是缺失"},
            "usd_share_rows_older_than_%ds" % OLD_POS_S: None if old_share is None else round(old_share, 4),
            "bins": join_side(lb, hl.get(key), mid),
        }
    # 跨所参考（不参与比值）
    ref = {}
    for v, r in depth.items():
        if v == "hyperliquid" or not r.get("ok"):
            continue
        ref[v] = {"symbol": r["symbol"], "mid": r["mid"], "mid_vs_hl_pct": round((r["mid"] / mid - 1) * 100, 4),
                  "age_s": round((now_ms - r["ts"]) / 1000, 1), "stale": r["stale"], "coverage_pct": r["coverage_pct"],
                  "bid_usd": [b["usd"] for b in r["bid"]], "ask_usd": [b["usd"] for b in r["ask"]],
                  "note": "仅作跨所参考：HL 清算冲击由 HL 自己的盘口承接；mid_vs_hl_pct 是基差，档位已按各自 mid 百分比对齐"}
    res["cross_venue_reference"] = ref
    try:
        bp = binance_perp_ref(coin, now_ms)
    except Exception as e:  # 参考字段失败绝不影响主分析
        bp = {"ok": False, "reason": "binance_perp_ref 异常: %s" % type(e).__name__}
    if bp is not None:
        res["binance_perp"] = bp
    res["whale_clusters"] = whale_clusters(coin, now_ms)
    res["ok"] = True
    return res


FLAG_CN = {"high": "高", "possible": "可能", "low": "低", "none": "无清算", "unknown": "未知(深度缺失)"}


def to_markdown(r):
    L = ["# %s 清算密集区 × 挡板深度（初步，仅数据分析，非交易建议）" % r["coin"], ""]
    if not r["ok"]:
        return "\n".join(L + ["**本次未能生成**：" + "；".join(r["reasons"])])
    d, p = r["depth"], r["positions"]
    L.append("- 时间(UTC ms)：%d；HL mid=%s；深度年龄 %ss%s" % (r["generated_ts"], d["mid"], d["age_s"], "（**陈旧**）" if d["stale"] else ""))
    src = p["source"]
    if src["source_kind"] == "whale_snapshot":
        L.append("- 持仓来源：Whale 快照（年龄 %ss，标记价年龄 %ss）" % (src["snapshot_age_s"], src["mark_age_s"]))
    else:
        L.append("- ⚠️ 持仓来源：**hl.db 只读回退**（%s）；样本更小，无 liq_status" % src.get("fallback_reason"))
    L.append("- 样本：%s 共 %d 个仓位，其中 %d 个有可用清算价(ok)；名义额合计 %.1fM USD" % (p["source_table"], p["n_total"], p["n_with_liq"], p["pv_total_usd"] / 1e6))
    c = p["coverage"]
    if c.get("available"):
        L.append("- 覆盖率（口径：样本名义/(OI/2)，每侧；来源 %s）：本分析样本 多头=%s，空头=%s（未覆盖部分不在本分析内）" % (c["source"], c["long_cov"], c["short_cov"]))
        if c.get("whale_published"):
            w = c["whale_published"]
            L.append("- Whale 完整样本覆盖率：多头 %s（%d 地址）/ 空头 %s（%d 地址），记录年龄 %ss%s。%s" % (w["long_cov"], w["n_long"], w["short_cov"], w["n_short"], w["age_s"], "（陈旧）" if w["stale"] else "", c["note"]))
        if c.get("warning"):
            L.append("- ⚠️ " + c["warning"])
    else:
        L.append("- 覆盖率：%s" % c["note"])
    L.append("- 深度覆盖(距mid%%)：bid %s%%，ask %s%%；档内为区间(bounds)时只给上下界" % (d["coverage_pct"]["bid"], d["coverage_pct"]["ask"]))
    for r_ in r["reasons"]:
        L.append("- ⚠️ " + r_)
    for side, title in (("long", "多头清算（价格下跌→砸 bid）"), ("short", "空头清算（价格上涨→吃 ask）")):
        s = r[side]
        L += ["", "## " + title,
              "该方向样本 %d 个/%.1fM；缺失(missing) %d 个/%.1fM（%s，未计入，清算额为下限）；方向矛盾(wrong_side) %d 个/%.1fM（不可用）；±5%%以外 %d 个/%.1fM（其中 far_gt60pct %d 个/%.1fM）" % (
                  s["n_side"], s["usd_side"] / 1e6, s["liq_unknown"]["n"], s["liq_unknown"]["usd"] / 1e6,
                  "—" if s["liq_unknown"]["share_usd"] is None else "%.0f%%名义" % (s["liq_unknown"]["share_usd"] * 100),
                  s["liq_wrong_side"]["n"], s["liq_wrong_side"]["usd"] / 1e6,
                  s["liq_beyond_5pct"]["n"], s["liq_beyond_5pct"]["usd"] / 1e6,
                  s["liq_beyond_5pct"]["far_gt60pct"]["n"], s["liq_beyond_5pct"]["far_gt60pct"]["usd"] / 1e6),
              "", "| 距mid% | 清算额M | 清算数 | 深度M(下界~上界) | 档内比值(乐观~悲观) | 累计比值(乐观~悲观) | 标记 |", "|---|---|---|---|---|---|---|"]
        for b in s["bins"]:
            if b["liq_n"] == 0 and b["flag"] in ("none", "low") and not b["local_exceeds"]:
                continue
            dep = "无数据" if b["depth_lo"] is None else ("%.2f" % (b["depth_lo"] / 1e6) if b["depth_q"] == "exact" else "%.2f~%.2f" % (b["depth_lo"] / 1e6, b["depth_hi"] / 1e6))
            f = lambda x: "—" if x is None else "%.2f" % x
            L.append("| %s-%s | %.2f | %d | %s | %s~%s | %s~%s | %s%s |" % (
                b["dist_pct"][0], b["dist_pct"][1], b["liq_usd"] / 1e6, b["liq_n"], dep,
                f(b["ratio_min"]), f(b["ratio_max"]), f(b["cum_ratio_min"]), f(b["cum_ratio_max"]),
                FLAG_CN[b["flag"]], ("（近）" if b["near"] and b["flag"] in ("high", "possible") else "") + ("（局部超档）" if b["local_exceeds"] else "")))
    wcl = r.get("whale_clusters") or {}
    if wcl.get("available") and wcl["clusters"]:
        L += ["", "## 交叉参考：Whale liq_cluster（其完整样本，非本模块比值）", "", "| 方向 | 簇价 | 距离% | 名义M | 仓位数 | 无清算价占比 | Whale 自算(峰值档 liq/深度) | 年龄s |", "|---|---|---|---|---|---|---|---|"]
        for c_ in wcl["clusters"]:
            pk = c_["whale_depth_peak_bin"] or {}
            rr = pk.get("liq_to_depth") if pk.get("liq_to_depth") is not None else ("%s~%s" % (pk.get("liq_to_depth_min"), pk.get("liq_to_depth_max")) if pk else "—")
            L.append("| %s | %s | %s | %.2f | %s | %s | %s | %.0f |" % (c_["side"], c_["px"], c_["dist_pct"], c_["usd"] / 1e6, c_["n_positions"], c_["liq_null_share"], rr, c_["age_s"]))
    elif wcl and not wcl.get("available"):
        L += ["", "## 交叉参考：Whale liq_cluster", "不可用：" + str(wcl.get("reason"))]
    L += ["", "## 说明", "- 局部超档=该档清算额 ≥ 该档深度上界（价格会穿过该档，但不等于连环爆仓）。", "- 标记规则：高=" + RULES["high"] + "；可能=" + RULES["possible"] + "；近=外沿≤%s%%。阈值为经验设定，未经回测。" % RULES["near_pct"],
          "- 清算价为 Whale Bot 采集的快照估计（cross 仓位为估计值），深度为单次快照，二者时间不同步；挂单会撤会补，比值只表示'此刻'的相对规模，不预示价格一定如何运动。",
          "- 数据来源：Whale positions 快照（过期才回退 hl.db 只读）、%s" % d["endpoint"]]
    return "\n".join(L) + "\n"


def write_outputs(r, out_dir=OUT_DIR):
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, fname(r["coin"]) + "_latest")
    for ext, content in (("json", json.dumps(r, ensure_ascii=False, indent=1, allow_nan=False)), ("md", to_markdown(r))):
        tmp = "%s.%s.tmp.%d" % (base, ext, os.getpid())
        open(tmp, "w").write(content)
        os.replace(tmp, "%s.%s" % (base, ext))
    # Telegram 出口归 Whale：此处只写候选到 shared/fusion/alerts.jsonl（满足文档阈值才写）
    try:
        written = A.emit_from_cascade(r)
        if written:
            print("alerts written", r["coin"], [w["id"] for w in written], flush=True)
    except Exception as e:
        print("alerts emit failed", r.get("coin"), repr(e), file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coins", default="xyz:GOLD,BTC,ETH,SOL,HYPE")
    ap.add_argument("--loop", type=float, default=0, help="每 N 秒刷新一次；0=只跑一次")
    ap.add_argument("--pidfile")
    a = ap.parse_args()
    if a.pidfile:
        open(a.pidfile, "w").write(str(os.getpid()))
    while True:
        logcap.rotate_own_stdout()
        for c in a.coins.split(","):
            try:
                write_outputs(analyze(c))
            except Exception as e:
                print("analyze failed", c, repr(e), file=sys.stderr)
        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
