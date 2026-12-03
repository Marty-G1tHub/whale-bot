import json, statistics as st, time
from datetime import datetime, timezone
d=json.load(open("candles.json"))
now=time.time()*1000
res={}
for k,v in d.items():
    days=[c for c in v["1d"] if c["T"]<now and float(c["v"])>0]  # complete days only
    rng=[(float(c["h"])-float(c["l"])) for c in days][-14:]
    rngp=[(float(c["h"])-float(c["l"]))/float(c["o"])*100 for c in days][-14:]
    h=[c for c in v["1h"] if float(c["v"])>0]
    # 4h non-overlapping windows over last 7d aligned to UTC 4h
    cut=now-7*86400000; win={}
    for c in h:
        if c["t"]<cut: continue
        b=c["t"]//(4*3600000); w=win.setdefault(b,[1e18,-1e18,float(c["o"])])
        w[0]=min(w[0],float(c["l"])); w[1]=max(w[1],float(c["h"]))
    r4=[(w[1]-w[0])/w[2]*100 for w in win.values()]
    last=float(v["5m"][-1]["c"])
    res[k]=dict(n_days=len(rng), med_daily=st.median(rng), med_daily_pct=st.median(rngp), min_daily_pct=min(rngp), max_daily_pct=max(rngp),
                med_4h_pct=st.median(r4), n4h=len(r4), last=last,
                days=[(datetime.fromtimestamp(c["t"]/1000,timezone.utc).strftime("%m-%d"), round((float(c["h"])-float(c["l"]))/float(c["o"])*100,2)) for c in days][-14:])
    print(k, {x:(round(y,3) if isinstance(y,float) else y) for x,y in res[k].items() if x!="days"})
json.dump(res,open("ranges.json","w"),indent=1)
