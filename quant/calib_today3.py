from calib_today import *
Z6={5:6,15:6,30:6}; ZO={5:99.,15:99.,30:99.}
bundles={
 "LATE":(mk(Z6,3.0,2,(15,),2.5,2.5,3.5), mk({5:5.5,15:99,30:99},99,99,(),3.0,3.0,3.0,wf=1.8,escz=5.0,escb=10.0)),
 "LATE-cheap":(mk(ZO,3.0,2,(15,),2.0,2.0,3.0), mk({5:6.0,15:99,30:99},99,99,(),3.5,3.5,3.0,wf=1.8,escz=5.0,escb=10.0)),
 "EARLY":(mk({5:6,15:6,30:6},2.0,3,(5,),2.0,2.0,2.0), mk({5:2.5,15:99,30:99},99,99,(),2.0,2.0,2.0,wf=1.8,escz=5.0,escb=10.0)),
}
Td0=int(dt.datetime(2026,10,27,0,0,tzinfo=B.CST).timestamp()*1000)
for k,(pc,pg) in bundles.items():
    ac=pm.run(ts,cc,pc,start_i=start_i,stats=sc); ag=pm.run(ts,gc,pg,start_i=start_i,stats=sg)
    pu=sorted([x for x in pm.merge_pushes(ac)+pm.merge_pushes(ag)],key=lambda x:x["ts"])
    d=pm.cap_binding(pu,2)
    hrs={}
    for x in pu: hrs[x["ts"]//3600000]=hrs.get(x["ts"]//3600000,0)+1
    nh=len(ts[start_i:])/60
    tp=[(B.fmt(x["ts"])[6:],sorted(x["coins"]),x["group"]) for x in pu if x["ts"]>=Td0]
    pc_=[x for x in pu if x["group"]=="crypto"]
    print(k,"total pushes/day",round(len(pu)/days,2),"cap drop/day",round(d/days,2),"cap%",round(100*d/len(pu),1),
          "hours with >2 pushes (% of 24h-slots)",round(100*sum(1 for v in hrs.values() if v>2)/nh,1), "(hours w/ any push %)",round(100*len(hrs)/nh,1))
    print("  today (10-27 00:00→) pushes:",len(tp),tp)
# how much of the move had happened by fire times
def idx(h,m): return int(np.searchsorted(ts,int(dt.datetime(2026,10,27,h,m,tzinfo=B.CST).timestamp()*1000)))
i0=idx(18,15)-1  # close of 18:14 bar = price at 18:15
print("move since 18:15 (close of 18:14 bar) to close of bar labelled:")
for c in ["BTC","ETH","GOLD","HYPE","ZEC"]:
    p0=close[c][i0]; out=[]
    for (h,m) in [(18,25),(18,39),(18,40),(18,41),(18,45),(18,46),(18,47),(18,54)]:
        j=idx(h,m); out.append("%02d:%02d→%+.0fbps"%(h,m+1,1e4*np.log(close[c][j]/p0)))
    print(c,round(p0,2)," ".join(out))
print("w30 z at labels 18:20,18:25,18:30 (BTC,ETH,GOLD):",{c:[round(float(sc[c][30][2][idx(18,m)]) if c in sc else float(sg[c][30][2][idx(18,m)]),2) for m in (20,25,30,35)] for c in ["BTC","ETH"]},{ "GOLD":[round(float(sg["GOLD"][30][2][idx(18,m)]),2) for m in (20,25,30,35)]})
