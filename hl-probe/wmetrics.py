"""Whale Bot 扩展指标(只读): HL 主市场/xyz 统一接口 + 跨所聚合. 供 wevents.py(事件导出) 与 wapi.py(8766 只读 API) 调用,
也可直接 import 并入看板. 所有函数只读 hl.db / whale.db, 不写库."""
import math, json, os, time, collections
import wcommon as W

STALE_MARK_MS = 120_000       # 标记价超过该时长视为过期
MAX_POS_AGE_MS = 3 * 3600_000 # 持仓快照超过 3h 未刷新则不计入
MAX_LIQ_DIST = 0.60

def is_xyz(coin): return coin.startswith("xyz:")
def base_of(coin): return W.XYZ_ALIAS.get(coin, coin)

def _conns():
    return W.hlro(), W.wconn(ro=True)

def mark_of(coin, ch=None, cw=None):
    """返回 (mark, ts_ms, oi_coin, funding_hourly); 无数据返回 None. 不做任何填充, 调用方自行判断 ts 是否过期."""
    own = ch is None
    if own: ch, cw = _conns()
    try:
        if is_xyz(coin):
            r = ch.execute("SELECT mark, ts, oi_coin FROM marks WHERE coin=? ORDER BY ts DESC LIMIT 1", (coin,)).fetchone()
            return (r[0], r[1], r[2], None) if r else None
        r = cw.execute("SELECT mark, ts, oi_coin, funding FROM m_marks WHERE coin=? ORDER BY ts DESC LIMIT 1", (coin,)).fetchone()
        return (r[0], r[1], r[2], r[3]) if r else None
    finally:
        if own: ch.close(); cw.close()

def valid_liq(side, liq, mark):
    if liq is None or liq <= 0: return False
    if side == "long": return liq < mark and (mark - liq) / mark <= MAX_LIQ_DIST
    return liq > mark and (liq - mark) / mark <= MAX_LIQ_DIST

def positions(coin, mark, ch, cw, now=None):
    now = now or W.now_ms()
    if is_xyz(coin): rows = ch.execute("SELECT addr,szi,entry,liq,ts,lev FROM pos_now WHERE coin=?", (coin,)).fetchall()
    else: rows = cw.execute("SELECT addr,szi,entry,liq,ts,lev FROM m_pos_now WHERE coin=?", (coin,)).fetchall()
    out = []
    for r in rows:
        if now - r["ts"] > MAX_POS_AGE_MS: continue
        side = "long" if r["szi"] > 0 else "short"
        liq = r["liq"] if valid_liq(side, r["liq"], mark) else None   # 缺失/无效清算价一律 None, 不用 0
        out.append(dict(addr=r["addr"], side=side, pv=abs(r["szi"]) * mark, entry=r["entry"], liq=liq, age=now - r["ts"], lev=r["lev"]))
    return out

def coverage_row(coin, ch=None, cw=None):
    """最新一次覆盖率快照: 单边覆盖率 = 样本该方向名义价值 / (OI/2)"""
    own = ch is None
    if own: ch, cw = _conns()
    try:
        if is_xyz(coin): r = ch.execute("SELECT * FROM cov WHERE coin=? ORDER BY ts DESC LIMIT 1", (coin,)).fetchone()
        else: r = cw.execute("SELECT * FROM m_cov WHERE coin=? ORDER BY ts DESC LIMIT 1", (coin,)).fetchone()
        if not r or not r["oi_usd"]: return None
        half = r["oi_usd"] / 2
        return dict(coin=coin, ts=r["ts"], age_s=round((W.now_ms() - r["ts"]) / 1000), oi_usd=r["oi_usd"], oi_basis="oi_usd 为交易所 openInterest*mark, 沿用 xyz 口径按双边合计, 每侧=oi/2",
                    sample_long_usd=r["long_usd"], sample_short_usd=r["short_usd"], n_long=r["n_long"], n_short=r["n_short"],
                    long_cov=r["long_usd"] / half, short_cov=r["short_usd"] / half, total_cov=(r["long_usd"] + r["short_usd"]) / r["oi_usd"],
                    n_polled=r["n_polled"], n_pool=r["n_pool"], n_holders=r["n_holders"])
    finally:
        if own: ch.close(); cw.close()

def nice_width(mark, pct=0.5):
    raw = mark * pct / 100
    e = 10 ** math.floor(math.log10(raw)); m = raw / e
    return e * (1 if m < 1.5 else 2 if m < 3.5 else 5 if m < 7.5 else 10)

def liq_clusters(coin, max_dist_pct=10.0, ch=None, cw=None):
    """HL 大户清算价筹码簇(按各自现价 ±max_dist_pct%). 返回 dict(ok, mark, mark_ts, width, sides{long/short:[cluster]}, coverage, liq_null_share)"""
    own = ch is None
    if own: ch, cw = _conns()
    try:
        mk = mark_of(coin, ch, cw)
        if not mk: return dict(ok=False, reason="no_mark")
        mark, mts = mk[0], mk[1]
        if W.now_ms() - mts > STALE_MARK_MS: return dict(ok=False, reason="stale_mark", mark_age_s=(W.now_ms() - mts) / 1000)
        pos = positions(coin, mark, ch, cw); w = nice_width(mark)
        cov = coverage_row(coin, ch, cw); res = dict(ok=True, coin=coin, mark=mark, mark_ts=mts, width=w, coverage=cov, sides={})
        for side in ("long", "short"):
            ps = [p for p in pos if p["side"] == side]; tot = sum(p["pv"] for p in ps)
            null_pv = sum(p["pv"] for p in ps if p["liq"] is None)
            bins = {}
            for p in ps:
                if p["liq"] is None or abs(p["liq"] - mark) / mark * 100 > max_dist_pct: continue
                k = round(p["liq"] / w); b = bins.setdefault(k, dict(pv=0.0, pxw=0.0, n=0, ages=[], lo=p["liq"], hi=p["liq"]))
                b["pv"] += p["pv"]; b["pxw"] += p["pv"] * p["liq"]; b["n"] += 1; b["ages"].append(p["age"]); b["lo"] = min(b["lo"], p["liq"]); b["hi"] = max(b["hi"], p["liq"])
            # 相邻桶(间隔<=1)合并
            cl = []; cur = None
            for k in sorted(bins):
                if cur and k - cur["last"] <= 1:
                    b = bins[k]; cur["pv"] += b["pv"]; cur["pxw"] += b["pxw"]; cur["n"] += b["n"]; cur["ages"] += b["ages"]; cur["lo"] = min(cur["lo"], b["lo"]); cur["hi"] = max(cur["hi"], b["hi"]); cur["last"] = k
                else:
                    if cur: cl.append(cur)
                    b = bins[k]; cur = dict(pv=b["pv"], pxw=b["pxw"], n=b["n"], ages=list(b["ages"]), lo=b["lo"], hi=b["hi"], last=k, first=k)
            if cur: cl.append(cur)
            out = []
            for c in cl:
                px = c["pxw"] / c["pv"]; ages = sorted(c["ages"])
                out.append(dict(px=px, lo=c["lo"], hi=c["hi"], usd=c["pv"], n=c["n"], dist_pct=(px - mark) / mark * 100, bin=c["first"], age_p50_s=ages[len(ages) // 2] / 1000))
            res["sides"][side] = dict(clusters=sorted(out, key=lambda x: -x["usd"]), sample_usd=tot, sample_n=len(ps), liq_null_usd=null_pv, liq_null_share=(null_pv / tot if tot else None))
        return res
    finally:
        if own: ch.close(); cw.close()

# ---------------- 深度对接 (Quant Bot: /workspace/shared/depth/latest/<coin>.json = {venue: 最新记录}; xyz:GOLD -> xyz_GOLD) ----------------
DEPTH_MAX_AGE_S = 120
def depth_latest(coin, base=None, venue="hyperliquid"):
    """返回 (记录, 状态). 记录须 ok=true、stale=false、年龄<=120s; 否则 (None, 原因), 不使用旧值."""
    f = os.path.join(W.DEPTH_DIR, "latest", coin.replace(":", "_") + ".json")
    if not os.path.exists(f): return None, "no_file"
    try: d = json.load(open(f)).get(venue)
    except Exception as e: return None, f"unparsable:{repr(e)[:40]}"
    if not d: return None, f"no_venue:{venue}"
    if not d.get("ok"): return None, f"record_not_ok:{d.get('reason')}"
    if d.get("stale"): return None, "record_stale_flag"
    age = (W.now_ms() - int(d["ts"])) / 1000
    if age > DEPTH_MAX_AGE_S: return None, f"stale:{age:.0f}s"
    return d, "ok"

def depth_bin(d, side, px):
    """px 所在的 0.5% 档(相对深度记录自己的 mid). long(多头被强平=卖出)看 bid; short 看 ask. 超出 ±5% 返回 None.
    返回 dict(k,c,q,usd,lo,hi) ; q=null 时 usd 等均为 None(该档无覆盖, 不是 0)."""
    mid = d["mid"]; dist = (px - mid) / mid * 100
    if (side == "long" and dist >= 0) or (side == "short" and dist <= 0): return None
    k = int(math.ceil(abs(dist) / d["bin_pct"] - 1e-9))
    if k < 1 or k > d["n_bins"]: return None
    lv = (d["bid"] if side == "long" else d["ask"])[k - 1]
    return dict(k=lv["k"], c=lv["c"], q=lv["q"], usd=lv["usd"], lo=lv["lo"], hi=lv["hi"])

def liq_depth_bins(coin, venue="hyperliquid", ch=None, cw=None):
    """逐 0.5% 档: 档内清算名义(HL 大户样本) / 同档挂单深度. exact -> ratio; bounds -> ratio_min/max(lo 为 0 时 max=None); null -> 全 None."""
    own = ch is None
    if own: ch, cw = _conns()
    try:
        d, st = depth_latest(coin, venue=venue)
        if not d: return dict(ok=False, depth_status=st)
        mk = mark_of(coin, ch, cw)
        if not mk or W.now_ms() - mk[1] > STALE_MARK_MS: return dict(ok=False, depth_status="stale_mark")
        pos = positions(coin, mk[0], ch, cw); out = {}
        for side in ("long", "short"):
            bins = {}
            for p in pos:
                if p["side"] != side or p["liq"] is None: continue
                b = depth_bin(d, side, p["liq"])
                if not b: continue
                x = bins.setdefault(b["k"], dict(b, liq_usd=0.0, n=0)); x["liq_usd"] += p["pv"]; x["n"] += 1
            rows = []
            for k in sorted(bins):
                x = bins[k]; u = x["liq_usd"]
                x["ratio"] = u / x["usd"] if (x["q"] == "exact" and x["usd"]) else None
                x["ratio_min"] = u / x["hi"] if (x["q"] == "bounds" and x["hi"]) else None
                x["ratio_max"] = u / x["lo"] if (x["q"] == "bounds" and x["lo"]) else None
                rows.append(x)
            out[side] = rows
        return dict(ok=True, depth_status="ok", depth_ts=d["ts"], depth_mid=d["mid"], depth_venue=venue, depth_endpoint=d.get("endpoint"), bins=out,
                    note="档位相对深度记录自己的 mid; bounds=区间不插值; q=null 档无覆盖(非 0); 'liq_usd' 只含采样到的地址")
    finally:
        if own: ch.close(); cw.close()

# ---------------- 跨所聚合 ----------------
def _latest_by_venue(cw, table, coin, ts_col="ts", maxage_ms=15 * 60_000):
    rows = cw.execute(f"SELECT * FROM {table} WHERE coin=? AND ts>? ORDER BY ts DESC", (coin, W.now_ms() - maxage_ms)).fetchall()
    seen = {}
    for r in rows: seen.setdefault(r["venue"], r)
    return seen

def venue_compare(base, cw=None, ch=None):
    own = cw is None
    if own: ch, cw = _conns()
    try:
        oi = _latest_by_venue(cw, "cex_oi", base); fu = _latest_by_venue(cw, "cex_fund", base, maxage_ms=30 * 60_000)
        out = {}
        for v, r in oi.items(): out.setdefault(v, {}).update(oi_usd=r["oi_usd"], oi_ts=r["ts"], oi_src=r["src"])
        for v, r in fu.items():
            iv = r["interval_h"] or None
            out.setdefault(v, {}).update(funding_rate=r["rate"], funding_interval_h=iv, funding_apr_pct=(r["rate"] * (24 / iv) * 365 * 100 if iv else None), funding_ts=r["ts"], funding_src=r["src"])
        # HL
        hl_coin = {v: k for k, v in W.XYZ_ALIAS.items()}.get(base, base)
        mk = mark_of(hl_coin, ch, cw)
        if mk and W.now_ms() - mk[1] < STALE_MARK_MS:
            h = dict(oi_usd=mk[2] * mk[0], oi_ts=mk[1], oi_src="Hyperliquid metaAndAssetCtxs(openInterest*mark)")
            if mk[3] is not None: h.update(funding_rate=mk[3], funding_interval_h=1.0, funding_apr_pct=mk[3] * 24 * 365 * 100, funding_ts=mk[1], funding_src="Hyperliquid metaAndAssetCtxs(funding, 每小时)")
            out["Hyperliquid"] = h
        ls = cw.execute("SELECT venue,kind,period,long_share,ratio,ts,src FROM cex_ls WHERE coin=? AND ts>? ORDER BY ts DESC", (base, W.now_ms() - 3 * 3600_000)).fetchall()
        seen = set()
        for r in ls:
            key = (r["venue"], r["kind"])
            if key in seen: continue
            seen.add(key); out.setdefault(r["venue"], {}).setdefault("long_short", {})[r["kind"]] = dict(long_share=r["long_share"], ratio=r["ratio"], ts=r["ts"], src=r["src"])
        return out
    finally:
        if own: ch.close(); cw.close()

def cex_liq_heat(base, hours=24, price_bin_pct=0.5, time_bin_min=15, cw=None):
    """跨所强平热力: 按 价位(现价%分档) x 时间桶 聚合 USD, 分多头被强平/空头被强平"""
    own = cw is None
    if own: cw = W.wconn(ro=True)
    try:
        since = W.now_ms() - hours * 3600_000
        rows = cw.execute("SELECT venue,ts,side,px,usd FROM cex_liq WHERE coin=? AND ts>?", (base, since)).fetchall()
        if not rows: return dict(base=base, hours=hours, n=0, cells=[], by_venue={})
        ref = rows[-1]["px"]; w = nice_width(ref, price_bin_pct); tb = time_bin_min * 60_000
        cells = collections.defaultdict(float); byv = collections.defaultdict(lambda: dict(long=0.0, short=0.0, n=0))
        for r in rows:
            cells[(int(r["ts"] // tb) * tb, round(r["px"] / w) * w, r["side"])] += r["usd"]
            byv[r["venue"]][r["side"]] += r["usd"]; byv[r["venue"]]["n"] += 1
        return dict(base=base, hours=hours, n=len(rows), price_bin_width=w, time_bin_ms=tb,
                    cells=[dict(t=t, px=p, side=s, usd=u) for (t, p, s), u in sorted(cells.items())], by_venue=byv)
    finally:
        if own: cw.close()
