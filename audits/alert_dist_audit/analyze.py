import json, re, glob, datetime as dt, statistics as st, collections
O=json.load(open("ocr.json")); C=json.load(open("candles.json")); R=json.load(open("ranges.json"))
TZ=dt.timezone(dt.timedelta(hours=8))
COINS=["BTC","ETH","HYPE","ZEC","SP500","XYZ100","GOLD","CL"]
END=C["BTC"]["5m"][-1]["t"]+300000
def ts_cst(s): return int(dt.datetime.strptime(s,"%Y%m%d_%H%M%S").replace(tzinfo=TZ).timestamp()*1000)
# pushed list from alerts.log
pushed=[]
for l in open("/workspace/hl-probe/alerts.log"):
    m=re.match(r"(\d\d-\d\d \d\d:\d\d:\d\d) PUSHED (\S+)",l)
    if m: pushed.append((int(dt.datetime.strptime("2026-"+m.group(1),"%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()*1000),m.group(2)))
files=collections.defaultdict(list)
for f in O:
    m=re.match(r"(.+)_(\d{8}_\d{6})\.png",f)
    if m: files[m.group(1)].append((ts_cst(m.group(2)),f))
used=set(); events=[]
for t,slot in pushed:
    c=[(ft,f) for ft,f in files.get(slot,[]) if ft<=t+5000 and t-ft<600000 and f not in used]
    if not c: events.append(dict(slot=slot,t=t,file=None)); continue
    ft,f=max(c); used.add(f); events.append(dict(slot=slot,t=t,file=f))
PCT=re.compile(r"([+-]\s?\d+(?:\.\d+)?)\s?%")
LAB=["空头平均爆仓","空头均价","多头均价","空头最近爆仓","多头最近爆仓","多头平均爆仓"]
def card_levels(f):
    B=O[f]; out=[]
    for b in B:
        lab=b[4].strip()
        if b[0]<150 and lab in LAB:
            yc=(b[1]+b[3])/2
            for c in B:
                if 430<c[0]<520 and abs((c[1]+c[3])/2-yc)<18:
                    m=PCT.search(c[4])
                    if m: out.append((lab,float(m.group(1).replace(" ",""))))
    return out
DCOL=[(280,420,"均价"),(480,620,"最近爆仓"),(680,800,"平均爆仓"),(870,1000,"筹码峰")]
def guess_coin(px):
    best=None
    for c in COINS:
        last=R[c]["last"]
        if 0.8<px/last<1.25: best=c
    return best
def digest_levels(f):
    B=O[f]
    stop=min([b[1] for b in B if "融合分析提示" in b[4] or "数据口径" in b[4]]+[1e9])
    anchors=sorted([b for b in B if b[0]<120 and b[4].strip()=="现价"],key=lambda b:b[1])
    heads=[]
    for a in anchors:
        nm=[b[4].strip() for b in B if b[0]<120 and b[4].strip() in COINS and 0<a[1]-b[1]<50]
        pxs=[b for b in B if b[0]<120 and 0<b[1]-a[1]<40 and re.match(r"^[\d,\. ]+$",b[4].strip())]
        coin=nm[0] if nm else (guess_coin(float(pxs[0][4].replace(",","").replace(" ",""))) if pxs else None)
        heads.append((a[1]-31,coin))
    out=[]
    for i,(y,coin) in enumerate(heads):
        if coin is None: continue
        y2=heads[i+1][0] if i+1<len(heads) else stop
        toks=[]
        for c in B:
            if y-5<=c[1]<y2-5 and c[0]>250:
                m=PCT.search(c[4])
                if m:
                    col=[n for a,z,n in DCOL if a<=c[0]<=z]
                    if col: toks.append(((c[1]+c[3])/2,col[0],float(m.group(1).replace(" ",""))))
        if not toks: continue
        y0=min(t[0] for t in toks)
        for yy,col,p in toks:
            out.append((coin,("空头" if yy-y0<35 else "多头")+col,p))
    # fusion local_over_bin lines inside digest
    txt="".join(b[4] for b in sorted([b for b in B if b[1]>=stop-5],key=lambda b:b[1]))
    for m in re.finditer(r"(SP500|XYZ100|GOLD|CL|BTC|ETH|HYPE|ZEC)\W{0,3}现价([\d,\.]+)\W{0,3}档位([\d,\.]+)",txt):
        px=float(m.group(2).replace(",","")); lv=float(m.group(3).replace(",","").rstrip("."))
        out.append((m.group(1),"LOB档位",(lv/px-1)*100))
    return out
def hit(coin,t,pct,h):
    if t+h*3600000>END: return None
    bars=[b for b in C[coin]["5m"] if t<=b["t"]+300000 and b["t"]<t+h*3600000]
    p0=None
    for b in C[coin]["5m"]:
        if b["t"]<=t<b["t"]+300000: p0=float(b["c"])  # bar containing push (close approx)
    ref=pxref(coin,t)
    lvl=ref*(1+pct/100)
    if pct>0: return any(float(b["h"])>=lvl for b in bars)
    return any(float(b["l"])<=lvl for b in bars)
def pxref(coin,t):
    for b in C[coin]["5m"]:
        if b["t"]<=t<b["t"]+300000: return float(b["o"])
    return None
rows=[]
for e in events:
    if not e["file"]: continue
    s=e["slot"]
    if "关键价位快报" in s:
        for coin,lab,p in digest_levels(e["file"]):
            rows.append(dict(type="digest",coin=coin,label=lab,pct=p,t=e["t"],file=e["file"]))
    else:
        m=re.search(r"(集中加减仓|清算逼近|期权异动)-(\w+)$",s); typ,coin=m.group(1),m.group(2)
        if coin not in COINS: continue
        if typ=="期权异动": 
            rows.append(dict(type="opt",coin=coin,label=None,pct=None,t=e["t"],file=e["file"])); continue
        for lab,p in card_levels(e["file"]):
            rows.append(dict(type={"集中加减仓":"flow","清算逼近":"liq"}[typ],coin=coin,label=lab,pct=p,t=e["t"],file=e["file"]))
# cascade
for f in glob.glob("/workspace/hl-probe/alerts_out/fusion_log_*.jsonl"):
    for l in open(f):
        d=json.loads(l)
        if d.get("decision")!="pushed": continue
        coin=d["coin"].split(":")[-1]
        m=re.search(r"现价 ([\d,\.]+) · 关键位 ([^·]+)",d["caption"])
        px=float(m.group(1).replace(",","")); lv=[float(x.replace(",","")) for x in m.group(2).split("/")]
        for i,x in enumerate(lv):
            rows.append(dict(type="cascade",coin=coin,label="cascade_L%d"%(i+1),pct=(x/px-1)*100,t=d["t"],file=d["png"].split("/")[-1],px_caption=px))
for r in rows:
    if r["pct"] is None: continue
    dr=R[r["coin"]]["med_daily_pct"]; h4=R[r["coin"]]["med_4h_pct"]
    r["x_daily"]=abs(r["pct"])/dr; r["x_4h"]=abs(r["pct"])/h4
    r["hit4"]=hit(r["coin"],r["t"],r["pct"],4); r["hit24"]=hit(r["coin"],r["t"],r["pct"],24)
json.dump(dict(events=events,rows=rows),open("levels.json","w"),ensure_ascii=False,indent=0)
print("pushed log lines",len(pushed),"matched files",sum(1 for e in events if e["file"]),"unmatched",[ (e["slot"]) for e in events if not e["file"]])
print("rows",len(rows))
