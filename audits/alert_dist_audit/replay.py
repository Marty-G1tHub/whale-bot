import json,re,datetime as dt,collections,statistics as st
R=json.load(open("ranges.json")); L=json.load(open("levels.json"))
TZ=dt.timezone(dt.timedelta(hours=8))
def dr(c): return R[c]["med_daily_pct"]
rows=[r for r in L["rows"] if r["pct"] is not None]
# 1) level filter replay
def hr(rs,k): 
    h=[r[k] for r in rs if r[k] is not None]; return f"{sum(h)}/{len(h)}"+(f" ({sum(h)/len(h):.0%})" if h else "")
print("## level filter (flow/liq/digest cards, liq+entry+chip labels)")
base=[r for r in rows if r["type"] in("flow","liq","digest") and r["label"]!="LOB档位"]
for nm,f in (("all",lambda r:True),("<=2xD",lambda r:r["x_daily"]<=2),("<=1xD",lambda r:r["x_daily"]<=1),("<=0.5xD",lambda r:r["x_daily"]<=0.5),(">1xD",lambda r:r["x_daily"]>1)):
    s=[r for r in base if f(r)]; print(f"{nm:8s} n={len(s):4d} share={len(s)/len(base):.2f} hit4h={hr(s,'hit4')} hit24h={hr(s,'hit24')}")
# cards with zero levels left under <=1xD
cards=collections.defaultdict(list)
for r in base: cards[(r["file"],r["coin"])].append(r)
print("cards/coin-blocks:",len(cards),"with >=1 level <=1xD:",sum(any(r["x_daily"]<=1 for r in v) for v in cards.values()),"with >=1 nearest-liq <=1xD:",sum(any(r["x_daily"]<=1 and "最近爆仓" in r["label"] for r in v) for v in cards.values()))
# 2) liq-approach trigger band replay
log=open("/workspace/hl-probe/alerts.log").read().splitlines()
def tms(s): return int(dt.datetime.strptime("2026-"+s,"%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()*1000)
go=[]
for l in log:
    m=re.match(r"(\d\d-\d\d \d\d:\d\d:\d\d) 清算逼近放行 liq:(?:xyz:)?(\w+) (\[.*\])",l)
    if m: go.append((tms(m.group(1)),m.group(2),json.loads(m.group(3))))
pushed=[(tms(m.group(1)),m.group(2)) for l in log for m in [re.match(r"(\d\d-\d\d \d\d:\d\d:\d\d) PUSHED HL大户看板-清算逼近-(\w+)",l)] if m]
C8={"BTC","ETH","HYPE","ZEC","SP500","XYZ100","GOLD","CL"}
keep=0;tot=0;bx=[];det=[]
for t,c in pushed:
    if c not in C8: continue
    g=[x for x in go if x[1]==c and 0<=t-x[0]<900000]
    if not g: det.append((c,None)); continue
    sides=[s for s in g[-1][2] if s.get("go")]
    tot+=1; xs=[s["band"]/dr(c) for s in sides]; bx+= [min(xs)] if xs else []
    k=any(s["band"]<=dr(c) for s in sides); keep+=k; det.append((c,[(s["side"],s["band"],round(s["band"]/dr(c),2)) for s in sides],k))
print("\n## liq-approach pushes (8 coins):",tot,"trigger band med xD",round(st.median(bx),2),"; survive if band<=1xD:",keep)
for x in det: print("  ",x)
# 3) cascade replay over all candidates
cand=[]
for l in open("/workspace/shared/fusion/alerts.jsonl"):
    if '"cascade_risk"' not in l: continue
    d=json.loads(l)
    if d.get("kind")!="cascade_risk": continue
    cand.append(d)
cand.sort(key=lambda d:d["as_of"])
t0=min(json.loads(l)["t"] for l in open(sorted(__import__('glob').glob('/workspace/hl-probe/alerts_out/fusion_log_*.jsonl'))[0]))
cand=[d for d in cand if d["as_of"]>=t0]
def sim(rule,cool=3600000):
    last={};n=0;ks=collections.Counter()
    for d in cand:
        c=d["coin"].split(":")[-1]
        if c not in C8: continue
        bins=[b for b in d["evidence"]["bins"] if rule(c,b)]
        if not bins: continue
        key=(c,d["side"])
        if key in last and d["as_of"]-last[key]<cool: continue
        last[key]=d["as_of"]; n+=1; ks[c]+=1
    return n,dict(ks)
print("\n## cascade replay since",dt.datetime.fromtimestamp(t0/1000,TZ).strftime("%m-%d %H:%M"),"candidates",len(cand))
print(" current-like (any bin, 60m cooldown per coin/side):",sim(lambda c,b:True))
print(" bins with outer edge <=2xD:",sim(lambda c,b:b["dist_pct"][1]<=2*dr(c)))
print(" bins with outer edge <=1xD:",sim(lambda c,b:b["dist_pct"][1]<=dr(c)))
print(" bins with outer edge <=1xD and depth q exact:",sim(lambda c,b:b["dist_pct"][1]<=dr(c) and b["depth_q"]=="exact"))
qc=collections.Counter(b["depth_q"] for d in cand for b in d["evidence"]["bins"]); print(" depth_q of risk bins:",qc)
kc=collections.Counter(b["k"] for d in cand for b in d["evidence"]["bins"]); print(" k of risk bins:",sorted(kc.items()))
C=json.load(open("candles.json")); END=C["BTC"]["5m"][-1]["t"]+300000
def hit(c,t,lvl,up,h):
    if t+h*3600000>END: return None
    bs=[b for b in C[c]["5m"] if t<=b["t"]+300000 and b["t"]<t+h*3600000]
    return any(float(b["h"])>=lvl for b in bs) if up else any(float(b["l"])<=lvl for b in bs)
last={};out=[]
for d in cand:
    c=d["coin"].split(":")[-1]
    if c not in C8: continue
    bins=[b for b in d["evidence"]["bins"] if b["dist_pct"][1]<=dr(c)]
    if not bins: continue
    key=(c,d["side"])
    if key in last and d["as_of"]-last[key]<3600000: continue
    last[key]=d["as_of"]
    b=bins[0]; up=d["side"]=="short"; p=d["px_now"]*(1+(b["dist_pct"][1]/100)*(1 if up else -1))
    out.append((c,d["side"],dt.datetime.fromtimestamp(d["as_of"]/1000,TZ).strftime("%m-%d %H:%M"),b["k"],b["flag"],round(b["dist_pct"][1]/dr(c),2),hit(c,d["as_of"],p,up,4),hit(c,d["as_of"],p,up,24)))
for o in out: print(o)
