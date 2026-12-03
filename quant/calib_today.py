"""Today-episode reverse calibration sweep (OKX 30d 1m, existing data). Prints only."""
import datetime as dt, numpy as np, sys
import price_move as pm, price_move_backtest as B
CRYPTO=["BTC","ETH","HYPE","ZEC"]
ts, close = B.load("okx", CRYPTO+["GOLD"])
base=pm.Params(); sig={c:pm.median_sigma(close[c],base) for c in close}
start_i=1470; days=(len(ts)-start_i)/1440
cc={c:close[c] for c in CRYPTO}; gc={"GOLD":close["GOLD"]}
sc={c:pm.window_stats(cc[c],base) for c in CRYPTO}; sg={"GOLD":pm.window_stats(gc["GOLD"],base)}
T0=int(dt.datetime(2026,10,27,17,45,tzinfo=B.CST).timestamp()*1000); T1=int(dt.datetime(2026,10,27,18,58,tzinfo=B.CST).timestamp()*1000)
def today(al):
    o={}
    for a in al:
        if a["tier"]!="strong" or not (T0<=a["ts"]<=T1): continue
        if a["coin"] not in o: o[a["coin"]]=(B.fmt(a["ts"])[6:],a["window_min"],round(a["z"],2),round(a["move_bps"],1),"S" if a["via_sync"] else "1")
    return o
def mk(zs, zsync, n, sw, fk, sfk, zw, wf=1.2, escz=5.0, escb=15.0):
    return pm.Params(z_strong=dict(zs), z_watch={5:zw,15:zw,30:zw}, z_sync=zsync, sync_min_coins=n, sync_windows=sw,
                     floor_k=fk, sync_floor_k=sfk, watch_floor_k=wf, esc_z=escz, esc_min_bps=escb, sigma_ref=sig)
def rep(name,p,coins,close_d,stats,grp):
    al=pm.run(ts,close_d,p,start_i=start_i,stats=stats)
    st=[a for a in al if a["tier"]=="strong"]
    pu=[x for x in pm.merge_pushes(al) if x["group"]==grp]
    d=pm.cap_binding(pu,2)
    r=dict(name=name,push_pd=round(len(pu)/days,2),strong_pd=round(len(st)/days,2),esc_pd=round(sum(a["escalation"] for a in st)/days,2),
           watch_pd=round(sum(1 for a in al if a["tier"]=="watch")/days,2),cap_drop_pd=round(d/days,2),cap_pct=round(100*d/max(1,len(pu)),1),today=today(al))
    print(r); return al,pu
OFF={5:99.,15:99.,30:99.}
print("days",round(days,2))
print("--- CRYPTO late-catch variants")
cfgs=[
 ("L0 prev baseline z5 sync3.0 n2 (15,30) fk2/2",mk({5:5,15:5,30:5},3.0,2,(15,30),2.0,2.0,3.5)),
 ("L1 z4.5 sync3.0 n2 (15,30)",mk({5:4.5,15:4.5,30:4.5},3.0,2,(15,30),2.0,2.0,3.5)),
 ("L2 z5 sync3.2 n2 (5,15,30)",mk({5:5,15:5,30:5},3.2,2,(5,15,30),2.0,2.0,3.5)),
 ("L3 z5 sync3.2 n2 (5,15)",mk({5:5,15:5,30:5},3.2,2,(5,15),2.0,2.0,3.5)),
 ("L4 z5 sync3.2 n2 (15)",mk({5:5,15:5,30:5},3.2,2,(15,),2.0,2.0,3.5)),
 ("L5 z5 sync3.0 n2 (15)",mk({5:5,15:5,30:5},3.0,2,(15,),2.0,2.0,3.5)),
 ("L6 z6 sync3.2 n2 (5,15)",mk({5:6,15:6,30:6},3.2,2,(5,15),2.0,2.0,3.5)),
 ("L7 z5 sync3.2 n2 (5,15) fk2.5",mk({5:5,15:5,30:5},3.2,2,(5,15),2.5,2.5,3.5)),
 ("L8 single z3.2 (5,15) no sync",mk({5:3.2,15:3.2,30:99},99,99,(),2.0,2.0,3.0)),
 ("L9 single z3.2 (5) only no sync",mk({5:3.2,15:99,30:99},99,99,(),2.0,2.0,3.0)),
 ("L10 z5 sync3.3 n2 (5)",mk({5:5,15:5,30:5},3.3,2,(5,),2.0,2.0,3.5)),
 ("L11 z5 sync3.0 n2 (5,15)",mk({5:5,15:5,30:5},3.0,2,(5,15),2.0,2.0,3.5)),
 ("L12 z5 sync3.0 n2 (5,15,30)",mk({5:5,15:5,30:5},3.0,2,(5,15,30),2.0,2.0,3.5)),
]
for n,p in cfgs: rep(n,p,CRYPTO,cc,sc,"crypto")
print("--- CRYPTO early-catch variants (target ~18:40)")
cfgs=[
 ("E1 sync2.0 n2 (5,15,30) fk1.0",mk({5:5,15:5,30:5},2.0,2,(5,15,30),2.0,1.0,2.0)),
 ("E2 sync2.0 n2 (5) fk1.0",mk({5:5,15:5,30:5},2.0,2,(5,),2.0,1.0,2.0)),
 ("E3 sync2.0 n3 (5,15,30) fk1.0",mk({5:5,15:5,30:5},2.0,3,(5,15,30),2.0,1.0,2.0)),
 ("E4 sync2.0 n2 (5) fk1.5",mk({5:5,15:5,30:5},2.0,2,(5,),2.0,1.5,2.0)),
 ("E5 sync2.0 n2 (5) fk2.0",mk({5:5,15:5,30:5},2.0,2,(5,),2.0,2.0,2.0)),
 ("E6 sync2.2 n2 (5) fk1.5",mk({5:5,15:5,30:5},2.2,2,(5,),2.0,1.5,2.0)),
 ("E7 sync2.5 n2 (5,15,30) fk1.5",mk({5:5,15:5,30:5},2.5,2,(5,15,30),2.0,1.5,2.0)),
 ("E8 sync2.5 n2 (5,15,30) fk2.0",mk({5:5,15:5,30:5},2.5,2,(5,15,30),2.0,2.0,2.0)),
 ("E9 sync2.5 n3 (5,15,30) fk1.5",mk({5:5,15:5,30:5},2.5,3,(5,15,30),2.0,1.5,2.0)),
 ("E10 single z2.0 (5) fk1.0",mk({5:2.0,15:99,30:99},99,99,(),1.0,1.0,2.0)),
]
for n,p in cfgs: rep(n,p,CRYPTO,cc,sc,"crypto")
print("--- GOLD")
for n,zs,fk in [("G late z6.2 w5 only fk3.5",{5:6.2,15:99,30:99},3.5),("G late z6.0 w5 only fk3.5",{5:6.0,15:99,30:99},3.5),
                ("G late z6.0 all fk3.5",{5:6,15:6,30:6},3.5),("G late z5.0 all fk3.0 (prev)",{5:5,15:5,30:5},3.0),
                ("G z5.0 w5 only fk3.0",{5:5,15:99,30:99},3.0),("G z5.5 w5 only fk3.0",{5:5.5,15:99,30:99},3.0),
                ("G z4.0 w5 only fk3.0",{5:4.0,15:99,30:99},3.0),("G z3.5 w5 only fk2.0",{5:3.5,15:99,30:99},2.0),
                ("G z3.0 w5 only fk2.0",{5:3.0,15:99,30:99},2.0),("G z2.5 w5 only fk2.0",{5:2.5,15:99,30:99},2.0),
                ("G z3.0 (5,15) fk2.0",{5:3,15:3,30:99},2.0)]:
    p=mk(zs,99,99,(),fk,fk,max(2.0,min(zs.values())-0.5),wf=1.8,escz=5.0,escb=10.0)
    rep(n,p,["GOLD"],gc,sg,"xyz")
