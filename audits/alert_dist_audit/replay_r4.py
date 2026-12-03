import sys, json, time, collections
sys.path.insert(0, "/workspace/hl-probe"); sys.path.insert(0, "/workspace/whale-bot/lib")
import compute, cryptoview, dailyrange as D, reach
CD = json.load(open("candles5m_r4.json")); NOW = CD["fetched_ms"]; T0 = NOW - 48*3600_000
cfg = json.load(open("/workspace/hl-probe/alerts_config.json")); lc = cfg["liq"]
C8 = ["xyz:SP500", "xyz:XYZ100", "xyz:GOLD", "xyz:CL", "BTC", "ETH", "HYPE", "ZEC"]
def bars(c): return [b for b in CD["data"][c]]
def hit(c, t, px, hor_h):
    end = t + hor_h*3600_000
    if end > NOW: return None
    for b in bars(c):
        if t < b["t"] <= end and b["l"] <= px <= b["h"]: return True
    return False
def hr(xs):
    v = [x for x in xs if x is not None]; return f"{sum(v)}/{len(v)}" + (f" ({sum(v)/len(v):.0%})" if v else "")
# ---------- positions snapshot ----------
snap = {}
cx = compute.ro()
for c in C8:
    if c.startswith("xyz:"):
        mv = compute.main_view(c, 50); L, S = compute.load_positions(cx, c, mv["mark"])
    else:
        mv = cryptoview.main_view(c, 50); cw = cryptoview.ro(); L, S = cryptoview.load_positions(cw, c, mv["mark"]); cw.close()
    snap[c] = dict(mv=mv, L=L, S=S, ps=[p for p in L + S if p["liq_ok"]])
def trig_old(c, m):
    ps = snap[c]["ps"]; oi = snap[c]["mv"]["oi_usd"]; out = {}
    for side in ("long", "short"):
        q = [(abs(p["liq"]-m)/m*100, p) for p in ps if p["side"] == side]
        bands = []; ref = None
        big = [x for x in q if x[1]["pv"] >= lc["near_min_usd"]]
        nr = min(big, key=lambda x: x[0]) if big else None
        if nr and nr[0] <= lc["near_pct"]: bands.append((lc["near_pct"], nr[1]["liq"]))
        for bp, op, mn in ((lc["band2_pct"], lc["band2_oi_pct"], lc["band2_min_usd"]), (lc["band5_pct"], lc["band5_oi_pct"], lc["band5_min_usd"])):
            if sum(p["pv"] for d, p in q if d <= bp) >= max(op/100*oi, mn): bands.append((bp, m*(1-bp/100) if side == "long" else m*(1+bp/100)))
        if bands:
            b = min(bands); usd = sum(p["pv"] for d, p in q if d <= b[0]); out[side] = dict(band=b[0], usd=usd, ref=b[1], dx=b[0])
    return out
def trig_new(c, m, dr):
    ps = snap[c]["ps"]; oi = snap[c]["mv"]["oi_usd"]; out = {}
    for side in ("long", "short"):
        q = [(abs(p["liq"]-m)/m*100, p) for p in ps if p["side"] == side]
        bands = []
        big = [x for x in q if x[1]["pv"] >= lc["near_min_usd"]]
        nr = min(big, key=lambda x: x[0]) if big else None
        if nr and nr[0] <= 0.5*dr: bands.append((0.5, nr[1]["liq"]))
        if sum(p["pv"] for d, p in q if d <= dr) >= max(lc["band2_oi_pct"]/100*oi, lc["band2_min_usd"]):
            # 新卡片首个价位 = 1x 内最近的清算峰（reach），这里用 1x 内金额最大的 0.1x 桶中心做参考价
            bk = collections.Counter()
            for d, p in q:
                if d <= dr: bk[int(d/dr/0.1)] += p["pv"]
            k = bk.most_common(1)[0][0]; d0 = (k+0.5)*0.1*dr
            bands.append((1.0, m*(1-d0/100) if side == "long" else m*(1+d0/100)))
        if bands:
            b = min(bands); usd = sum(p["pv"] for d, p in q if d <= b[0]*dr); out[side] = dict(band=b[0], usd=usd, ref=b[1], dx=b[0]*dr)
    return out
def sim(c, fn):
    mem = {}; last_push = None; pushes = []; first = True
    for b in bars(c):
        if b["t"] < T0 - 3600_000: continue
        t = b["t"]; m = b["c"]; tr = fn(c, m)
        for side in ("long", "short"):   # reset after 15 min no trigger
            if side in mem:
                if side in tr: mem[side]["last"] = t
                elif t - mem[side]["last"] >= lc["band_reset_after_min"]*60_000: del mem[side]
        if not tr: continue
        go = False
        for side, s in tr.items():
            mm = mem.get(side)
            if mm is None or s["band"] < mm["band"] or (s["band"] == mm["band"] and mm["usd"] and s["usd"] >= mm["usd"]*1.5): go = True
        if t < T0: go = False            # 启动基线(窗口前 1h): 只登记不推
        elif last_push and t - last_push < lc["cooldown_min"]*60_000: go = False
        if go or t < T0:
            for side, s in tr.items():
                mm = mem.get(side)
                if mm is None or s["band"] <= mm["band"]: mem[side] = dict(band=s["band"], usd=s["usd"], last=t)
                else: mm["last"] = t
        if go:
            last_push = t
            s = min(tr.values(), key=lambda s: s["dx"])
            pushes.append(dict(t=t, m=m, ref=s["ref"], dist=abs(s["ref"]-m)/m*100, h4=hit(c, t, s["ref"], 4), h24=hit(c, t, s["ref"], 24)))
    return pushes
print("# r4 replay — 最近 48h（%s → %s CST）" % (time.strftime("%m-%d %H:%M", time.localtime(T0/1000)), time.strftime("%m-%d %H:%M", time.localtime(NOW/1000))))
print("\n## (b) 清算逼近触发 — 当前持仓快照静态回放(持仓固定，5m 收盘价逐根)")
tot = {"old": [], "new": []}
for c in C8:
    dr = D.pct(c)
    po = sim(c, trig_old); pn = sim(c, lambda c, m: trig_new(c, m, dr))
    tot["old"] += [dict(p, c=c, x=p["dist"]/dr) for p in po]; tot["new"] += [dict(p, c=c, x=p["dist"]/dr) for p in pn]
    print(f"{c:12s} dr={dr:.2f}%  old pushes={len(po):3d} hit4h={hr([p['h4'] for p in po])} hit24h={hr([p['h24'] for p in po])} | new pushes={len(pn):3d} hit4h={hr([p['h4'] for p in pn])} hit24h={hr([p['h24'] for p in pn])}")
for k in ("old", "new"):
    v = tot[k]; x1 = sum(p["x"] <= 1 for p in v)
    print(f"TOTAL {k}: pushes={len(v)}  ref level ≤1x share={x1}/{len(v)}  hit4h={hr([p['h4'] for p in v])}  hit24h={hr([p['h24'] for p in v])}")
# ---------- (c) cascade ----------
print("\n## (c) 连环清算压力(cascade_risk) — alerts.jsonl 实际候选按新规则重放")
rows = []
for l in open("/workspace/shared/fusion/alerts.jsonl"):
    if '"cascade_risk"' not in l: continue
    d = json.loads(l)
    if d.get("ts", 0) >= T0: rows.append(d)
def mid_px(d, side, pct): return d["px_now"]*(1-pct/100) if side == "long" else d["px_now"]*(1+pct/100)
old_push = []; seen = {}
for d in rows:                                     # 旧: id 冷却 60min（实际 fusion 规则）
    if d["id"] in seen and d["ts"] - seen[d["id"]] < 3600_000: continue
    seen[d["id"]] = d["ts"]; lv = d["levels"][-1]   # 旧卡片"关键位"=最远档外沿
    old_push.append(dict(c=d["coin"], t=d["ts"], x=abs(lv-d["px_now"])/d["px_now"]*100/ (D.pct(d["coin"]) or 1), h4=hit(d["coin"], d["ts"], lv, 4) if d["coin"] in CD["data"] else None, h24=hit(d["coin"], d["ts"], lv, 24) if d["coin"] in CD["data"] else None))
new_push = []; arm = {}; seen = {}; downg = 0; n_cand = 0
for d in rows:
    dr = D.pct(d["coin"])
    if not dr: continue
    bins = sorted([b for b in d["evidence"]["bins"] if b["dist_pct"][1] <= dr*1.05], key=lambda b: b["dist_pct"][1])
    if not bins: continue
    n_cand += 1; pick = bins[0]; x = pick["dist_pct"][1]/dr
    flag = pick["flag"]
    if flag == "high" and pick.get("depth_q") != "exact": flag = "possible"; downg += 1
    k = f"{d['coin']}:{d['side']}"; t = d["ts"]; a = arm.get(k)
    ok = True
    if a:
        quiet = t - a["last"] >= 35*60_000; closer = a["x"] - x >= 0.25; a["last"] = t
        if t - a["t"] < 3600_000 or not (quiet or closer): ok = False
    if ok:
        arm[k] = dict(t=t, x=x, last=t); lv = mid_px(d, d["side"], pick["dist_pct"][1])
        new_push.append(dict(c=d["coin"], t=t, x=x, flag=flag, h4=hit(d["coin"], t, lv, 4) if d["coin"] in CD["data"] else None, h24=hit(d["coin"], t, lv, 24) if d["coin"] in CD["data"] else None))
print(f"候选行 {len(rows)}；旧规则(按 id 60min 冷却，未计配额)推送 {len(old_push)}，关键位 ≤1x 占比 {sum(p['x']<=1 for p in old_push)}/{len(old_push)}，hit4h={hr([p['h4'] for p in old_push])} hit24h={hr([p['h4'] for p in old_push]) and hr([p['h24'] for p in old_push])}")
print(f"新规则：1x 内候选行 {n_cand}；推送 {len(new_push)}（high 因深度非 exact 降级 {downg} 次）；hit4h={hr([p['h4'] for p in new_push])} hit24h={hr([p['h24'] for p in new_push])}")
for p in new_push: print("   ", p["c"], time.strftime("%m-%d %H:%M", time.localtime(p["t"]/1000)), f"x={p['x']:.2f}", p["flag"], p["h4"], p["h24"])
print("按币:", dict(collections.Counter(p["c"] for p in old_push)), "→", dict(collections.Counter(p["c"] for p in new_push)))
# ---------- (d) snapshot ----------
print("\n## (d) 当前快照：卡片上价位 ≤1x 日波幅 的占比（旧渲染 vs 新渲染）")
oldn = old1 = newn = 0
for c in C8:
    mv = snap[c]["mv"]; m = mv["mark"]; dr = D.pct(c)
    pk = cryptoview.peaks(c, 50) if not c.startswith("xyz:") else None
    lv = []
    for sd in ("long", "short"):
        s = mv[sd]
        for k in ("avg_entry", "avg_liq"):
            if s.get(k): lv.append(s[k])
        if s.get("nearest_liq"): lv.append(s["nearest_liq"]["px"])
    xs = [abs(v-m)/m*100/dr for v in lv]
    rv = reach.view(snap[c]["L"], snap[c]["S"], m, c)
    nl = [l for sd in ("long", "short") for l in (rv[sd]["levels"] or [])]
    oldn += len(xs); old1 += sum(x <= 1 for x in xs); newn += len(nl)
    print(f"{c:12s} old: {sum(x<=1 for x in xs)}/{len(xs)} ≤1x (x={', '.join(f'{x:.1f}' for x in sorted(xs))}) | new: {len(nl)} levels, max x={max([l['x'] for l in nl], default=0):.2f}")
print(f"TOTAL old {old1}/{oldn} ≤1x ({old1/oldn:.0%}); new {newn}/{newn} ≤1x (100%，>1x 只给合计)")
