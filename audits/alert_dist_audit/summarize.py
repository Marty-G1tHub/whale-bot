import json,collections,statistics as st
d=json.load(open("levels.json"));Rw=[r for r in d["rows"] if r["pct"] is not None]
def summ(rs):
    if not rs: return None
    a=[abs(r["pct"]) for r in rs]; x=[r["x_daily"] for r in rs]; x4=[r["x_4h"] for r in rs]
    h4=[r["hit4"] for r in rs if r["hit4"] is not None]; h24=[r["hit24"] for r in rs if r["hit24"] is not None]
    return dict(n=len(rs),med_pct=round(st.median(a),2),med_xd=round(st.median(x),2),med_x4h=round(st.median(x4),2),
        share_le1xd=round(sum(v<=1 for v in x)/len(x),2),
        hit4=f"{sum(h4)}/{len(h4)}" if h4 else None, hit24=f"{sum(h24)}/{len(h24)}" if h24 else None)
def T(title,groups):
    print("\n##",title); 
    for k,rs in groups: 
        s=summ(rs)
        if s: print(f"{str(k):28s} n={s['n']:4d} med|d|={s['med_pct']:6.2f}%  xD={s['med_xd']:5.2f}  x4h={s['med_x4h']:6.2f}  ≤1xD={s['share_le1xd']:.2f}  hit4h={s['hit4']}  hit24h={s['hit24']}")
types=["flow","liq","digest","cascade"]
T("by type (all cited levels)",[(t,[r for r in Rw if r["type"]==t]) for t in types])
# nearest level per card push (per coin within digest)
near=collections.defaultdict(list)
for r in Rw:
    key=(r["type"],r["file"],r["coin"])
    near[key].append(r)
NR=[min(v,key=lambda r:abs(r["pct"])) for v in near.values()]
NRx=[min([r for r in v if "筹码峰" not in (r["label"] or "") and "均价" not in (r["label"] or "")] or [None],key=lambda r:abs(r["pct"]) if r else 0) for v in near.values()]
NRx=[r for r in NRx if r]
T("nearest cited level per push/coin",[(t,[r for r in NR if r["type"]==t]) for t in types])
T("nearest LIQ-type level per push/coin (excl entry/chip)",[(t,[r for r in NRx if r["type"]==t]) for t in types])
labs=sorted({(r["type"],r["label"].replace("空头","").replace("多头","") if r["type"]!="cascade" else r["label"]) for r in Rw})
T("by type x label",[(f"{t}:{l}",[r for r in Rw if r["type"]==t and ((r["label"].replace("空头","").replace("多头","")==l) if t!="cascade" else r["label"]==l)]) for t,l in labs])
T("by coin (all types)",[(c,[r for r in Rw if r["coin"]==c]) for c in ["BTC","ETH","HYPE","ZEC","SP500","XYZ100","GOLD","CL"]])
T("by coin, nearest liq-type per push",[(c,[r for r in NRx if r["coin"]==c]) for c in ["BTC","ETH","HYPE","ZEC","SP500","XYZ100","GOLD","CL"]])
pushes=collections.Counter(r["type"] for r in NR)
print("\npush/coin units:",dict(pushes))
