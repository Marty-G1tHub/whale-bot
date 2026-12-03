"""可达价位（r4, 2026-10-29）：按"日波幅"缩放关键位，只展示当天大概率能走到的价位。
- 日波幅 = 最近 14 个完整 UTC 日 HL 1d K 线 (高-低)/开 的中位数（/workspace/whale-bot/lib/dailyrange.py，每日刷新）。
  按日波幅缩放是本项目自研设计，不是行业标准（CoinGlass 默认 ±2% 窗口/±10% 磁吸区；Blocklens 0.25% 桶 + 峰间距≥3%；
  Hyperdash 按品种分档阈值；均不按 ATR/日波幅缩放）。
- 分层：日内 = 距现价 ≤0.5x 日波幅；当日 = ≤1x。>1x 不列价位，只给合计金额。
- 清算价来自全部采样持仓（不限前 50，不设 30 万门槛）；数据类型=实际持仓（账户级清算价），非模型估算。
  HL 大仓位为部分清算、全仓模式清算价会随保证金漂移，金额是上限口径。
- 挂单墙：HL 公开 L2 盘口，Bookmap 式过滤（≥本侧视窗总额 20% 且 ≥最大档 10%），挂单可撤；盘口没覆盖到的距离给 null，不推算。
不补值、不编造：日波幅取不到 → 返回 None，调用方不得展示可达分层/不得触发。"""
import json, os, sys, time, urllib.request
sys.path.insert(0, "/workspace/whale-bot/lib")
import dailyrange
try:
    import hlrate as H
except Exception:
    H = None

BANDS_X = ((0.0, 0.5), (0.5, 1.0), (1.0, 2.0))
TIER = ((0.5, "日内"), (1.0, "当日"))
PEAK_BUCKET_X = 0.1     # 清算峰分桶宽 = 0.1x 日波幅
MIN_GAP_X = 0.2         # 相邻展示价位最小间距 = 0.2x 日波幅（不重复、不挤在一起）
PEAK_MIN_SHARE = 0.15   # 峰 ≥ 本侧 1x 内清算额的 15% 才列
TOP_EXCL = 20


def dr_pct(coin):
    return dailyrange.pct(coin)


def tier_of(x):
    for lim, name in TIER:
        if x <= lim + 1e-9: return name
    return None


def side_view(pos, mk, dr, side, max_levels=3):
    """pos: load_positions 的单侧列表（按 pv 降序）。返回 dict；dr=None 时只给不依赖日波幅的字段。"""
    tot = sum(p["pv"] for p in pos)
    ok = [p for p in pos if p.get("liq_ok")]
    unk = tot - sum(p["pv"] for p in ok)
    out = dict(side=side, n=len(pos), pv=tot, n_liq=len(ok), unknown_share=(unk / tot) if tot else None, dr=dr)
    for p in ok: p["_d"] = abs(p["liq"] - mk) / mk * 100
    if ok:
        nr = min(ok, key=lambda p: p["_d"])
        out["nearest"] = dict(px=nr["liq"], dist=(nr["liq"] - mk) / mk * 100, pv=nr["pv"], addr=nr["addr"], x=(nr["_d"] / dr) if dr else None)
    else:
        out["nearest"] = None
    top_addrs = {p["addr"] for p in pos[:TOP_EXCL]}
    rest = [p for p in ok if p["addr"] not in top_addrs]
    if rest:
        nr2 = min(rest, key=lambda p: p["_d"])
        out["nearest_ex_top"] = dict(px=nr2["liq"], dist=(nr2["liq"] - mk) / mk * 100, pv=nr2["pv"], x=(nr2["_d"] / dr) if dr else None)
    else:
        out["nearest_ex_top"] = None
    if not dr:
        out.update(bands=None, levels=None, beyond_1x=None, within_1x=None, within_1x_ex_top=None)
        return out
    bands, cum = [], 0.0
    for lo, hi in BANDS_X:
        sel = [p for p in ok if lo * dr < p["_d"] <= hi * dr] if lo > 0 else [p for p in ok if p["_d"] <= hi * dr]
        v = sum(p["pv"] for p in sel); cum += v
        bands.append(dict(lo_x=lo, hi_x=hi, lo_pct=lo * dr, hi_pct=hi * dr, pv=v, n=len(sel), cum=cum))
    out["bands"] = bands
    w1 = [p for p in ok if p["_d"] <= dr]
    out["within_1x"] = dict(pv=sum(p["pv"] for p in w1), n=len(w1))
    w1r = [p for p in w1 if p["addr"] not in top_addrs]
    out["within_1x_ex_top"] = dict(pv=sum(p["pv"] for p in w1r), n=len(w1r))
    b1 = [p for p in ok if p["_d"] > dr]
    out["beyond_1x"] = dict(pv=sum(p["pv"] for p in b1), n=len(b1))
    # 价位：1x 内清算峰（按金额取，间距 ≥ MIN_GAP_X，同侧 ≤ max_levels 个）；最近爆仓单独一行（全部采样，带金额），
    # 只有金额 ≥ 本侧 1x 内清算额 PEAK_MIN_SHARE 时才作为价位列出（避免 $几十 的小仓当关键位）。
    lv = []
    w1tot = out["within_1x"]["pv"]
    buckets = {}
    for p in w1:
        k = int(min(p["_d"] / dr, 0.9999) / PEAK_BUCKET_X)
        b = buckets.setdefault(k, dict(pv=0.0, wpx=0.0, n=0)); b["pv"] += p["pv"]; b["wpx"] += p["pv"] * p["liq"]; b["n"] += 1
    for k, b in sorted(buckets.items(), key=lambda kv: -kv[1]["pv"]):
        if len(lv) >= max_levels: break
        if w1tot <= 0 or b["pv"] < PEAK_MIN_SHARE * w1tot: break
        px = b["wpx"] / b["pv"]; d = (px - mk) / mk * 100; x = abs(d) / dr
        if any(abs(x - l["x"]) < MIN_GAP_X for l in lv): continue
        lv.append(dict(kind="清算峰", px=px, dist=d, x=x, pv=b["pv"], n=b["n"], tier=tier_of(x),
                       bucket_pct=(k * PEAK_BUCKET_X * dr, (k + 1) * PEAK_BUCKET_X * dr)))
    ne = out["nearest"]
    if ne and ne["x"] <= 1.0 and w1tot > 0 and ne["pv"] >= PEAK_MIN_SHARE * w1tot and len(lv) < max_levels \
            and not any(abs(ne["x"] - l["x"]) < MIN_GAP_X / 2 for l in lv):
        lv.append(dict(kind="最近爆仓", px=ne["px"], dist=ne["dist"], x=ne["x"], pv=ne["pv"], n=1, tier=tier_of(ne["x"])))
    lv.sort(key=lambda l: l["x"])
    out["levels"] = lv
    return out


def view(L, S, mk, coin):
    dr = dr_pct(coin)
    return dict(coin=coin, mark=mk, dr=dr, dr_info=dailyrange.get(coin), long=side_view(L, mk, dr, "long"), short=side_view(S, mk, dr, "short"),
                ts=int(time.time() * 1000))


# ───────────── 挂单墙（实际盘口，可撤） ─────────────
def _l2(coin, nsig, proc):
    body = {"type": "l2Book", "coin": coin, "nSigFigs": nsig}
    if H: H.acquire(2, proc, "rest", max_wait=8)   # 盘口墙非关键：限流/429 冷却时快速放弃 -> null，不拖慢推送循环
    r = urllib.request.Request("https://api.hyperliquid.xyz/info", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=15))


def walls_from_books(books, mk, dr, wall_share=0.20, max_share=0.10, k=2):
    """books: {nsig: l2Book 响应}. 每侧选能覆盖 1x 日波幅的最细盘口；都覆盖不到则用最粗的并报告覆盖距离。"""
    res = {}
    for si, side in ((0, "bid"), (1, "ask")):
        chosen = None
        for ns in sorted(books, reverse=True):          # 5 → 4 → 3（细 → 粗）
            lv = (books[ns].get("levels") or [[], []])[si]
            if not lv: continue
            rows = [(float(x["px"]), float(x["px"]) * float(x["sz"])) for x in lv]
            reach = max(abs(px - mk) / mk * 100 for px, _ in rows)
            chosen = (ns, rows, reach)
            if reach >= dr: break
        if not chosen:
            res[side] = dict(walls=None, covered_pct=None, nsig=None, note="盘口为空(null)"); continue
        ns, rows, reach = chosen
        lim = min(dr, reach)
        view_ = [(px, u) for px, u in rows if abs(px - mk) / mk * 100 <= lim]
        tot = sum(u for _, u in view_); mx = max((u for _, u in view_), default=0)
        ws = [dict(px=px, usd=u, dist=(px - mk) / mk * 100, x=abs(px - mk) / mk * 100 / dr, share=u / tot if tot else None)
              for px, u in view_ if tot and u >= wall_share * tot and u >= max_share * mx]
        ws.sort(key=lambda w: -w["usd"])
        pxs = sorted(px for px, _ in rows); gaps = sorted(b - a for a, b in zip(pxs, pxs[1:]) if b > a)
        res_pct = (gaps[len(gaps) // 2] / mk * 100) if gaps else None   # 价档聚合宽度（nSigFigs 决定）
        res[side] = dict(walls=ws[:k], covered_pct=reach, full=reach >= dr, nsig=ns, view_usd=tot, n_levels=len(view_), res_pct=res_pct,
                         note=None if reach >= dr else "盘口只覆盖到 ±%.2f%%（%.2fx），更远处为 null" % (reach, reach / dr))
    return res


def book_walls(coin, mk, dr, proc="alerts"):
    if not dr: return None
    books = {}
    for ns in (5, 4, 3):
        try:
            books[ns] = _l2(coin, ns, proc)
        except TimeoutError:
            break                                   # 全局限流冷却中：不再尝试更粗盘口，有啥用啥（可能为 null）
        except Exception:
            pass
        lv = books.get(ns, {}).get("levels")
        if lv and all(x and max(abs(float(y["px"]) - mk) / mk * 100 for y in x) >= dr for x in lv):
            break                                   # 已覆盖两侧 1x，不再拉更粗的
    if not books: return None
    r = walls_from_books(books, mk, dr)
    r["ts"] = int(time.time() * 1000)
    return r
