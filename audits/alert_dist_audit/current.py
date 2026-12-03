import json
R=json.load(open("ranges.json")); MB=json.load(open("meta_book.json"))
M={"BTC":"BTC","ETH":"ETH","HYPE":"HYPE","ZEC":"ZEC","SP500":"xyz_SP500","XYZ100":"xyz_XYZ100","GOLD":"xyz_GOLD","CL":"xyz_CL"}
HC={"BTC":"BTC","ETH":"ETH","HYPE":"HYPE","ZEC":"ZEC","SP500":"xyz:SP500","XYZ100":"xyz:XYZ100","GOLD":"xyz:GOLD","CL":"xyz:CL"}
out={}
for k,f in M.items():
    r=R[k]; dr=r.get("daily_pct_med") or r.get("med_daily_pct")
    d=json.load(open(f"/workspace/shared/whale/positions/{f}.json"))
    mark=d["mark"]; P=d["positions"]
    o={"mark":mark,"mark_age_s":round((d["ts"]-d["mark_ts"])/1000),"daily_pct":dr,"maxLev":MB["meta"][HC[k]]["maxLeverage"],"n":d["n"]}
    for side in ("long","short"):
        tot=sum(p["notional_usd"] for p in P if p["side"]==side)
        nul=sum(p["notional_usd"] for p in P if p["side"]==side and p["liq"] is None and p.get("liq_raw") is None)
        bands={}
        for m in (0.5,1,2):
            lim=dr*m; s=0;n=0
            for p in P:
                if p["side"]!=side or p["liq"] is None: continue
                dist=(mark-p["liq"])/mark*100 if side=="long" else (p["liq"]-mark)/mark*100
                if 0<dist<=lim: s+=p["notional_usd"]; n+=1
            bands[f"{m}x"]={"pct":round(lim,3),"usd":round(s),"n":n}
        s5=sum(p["notional_usd"] for p in P if p["side"]==side and p["liq"] is not None and 0<((mark-p["liq"]) if side=="long" else (p["liq"]-mark))/mark*100<=5)
        # nearest liq overall vs nearest among top50 by pv
        ds=[(((mark-p["liq"]) if side=="long" else (p["liq"]-mark))/mark*100,p["notional_usd"]) for p in P if p["side"]==side and p["liq"] is not None]
        ds=[x for x in ds if x[0]>0]
        top=sorted([p for p in P if p["side"]==side],key=lambda p:-p["notional_usd"])[:50]
        dt=[((mark-p["liq"]) if side=="long" else (p["liq"]-mark))/mark*100 for p in top if p["liq"] is not None]
        dt=[x for x in dt if x>0]
        ds300=[x for x,v in ds if v>=300000]
        o[side]={"tot_usd":round(tot),"liq_missing_usd_share":round(nul/tot,3) if tot else None,"bands":bands,"within5pct_usd":round(s5),
                 "nearest_all_pct":round(min(x for x,_ in ds),3) if ds else None,
                 "nearest_pv300k_pct":round(min(ds300),3) if ds300 else None,
                 "nearest_top50_pct":round(min(dt),3) if dt else None,
                 "top50_wavg_liq_dist_pct":None}
    # walls: HL book nSig5
    b=MB["book"][HC[k]]["5"]["levels"]; bids,asks=b[0],b[1]
    mid=(float(bids[0]["px"])+float(asks[0]["px"]))/2
    o["book_mid"]=mid
    for nm,L,sg in (("bid",bids,-1),("ask",asks,1)):
        lv=[(abs(float(x["px"])-mid)/mid*100,float(x["px"])*float(x["sz"]),float(x["px"])) for x in L]
        cov=max(l[0] for l in lv)
        w={}
        for m in (0.5,1,2):
            lim=dr*m; inn=[l for l in lv if l[0]<=lim]
            w[f"{m}x"]={"usd":round(sum(l[1] for l in inn)),"complete":cov>=lim,"max_level_usd":round(max([l[1] for l in inn] or [0])),"max_level_px":(max(inn,key=lambda l:l[1])[2] if inn else None)}
        o["book_"+nm]={"nsig5_cov_pct":round(cov,3),"windows":w}
    # also coarser books for 2x coverage
    for s in ("4","3"):
        b=MB["book"][HC[k]][s]["levels"]
        o[f"cov_nsig{s}"]=[round(abs(float(b[0][-1]["px"])-mid)/mid*100,2),round(abs(float(b[1][-1]["px"])-mid)/mid*100,2)]
    out[k]=o
json.dump(out,open("current.json","w"),indent=1)
for k,o in out.items():
    print(k,"mark",o["mark"],"age",o["mark_age_s"],"dr%",o["daily_pct"],"maxLev",o["maxLev"])
    for s in ("long","short"):
        x=o[s]; print("  ",s,"tot%.0fM"%(x["tot_usd"]/1e6),"miss",x["liq_missing_usd_share"],{m:(v["pct"],round(v["usd"]/1e6,2),v["n"]) for m,v in x["bands"].items()},"5%%:%.1fM"%(x["within5pct_usd"]/1e6),"near all/300k/top50",x["nearest_all_pct"],x["nearest_pv300k_pct"],x["nearest_top50_pct"])
    for s in ("bid","ask"):
        x=o["book_"+s]; print("  ",s,"cov",x["nsig5_cov_pct"],{m:(round(v["usd"]/1e6,2),v["complete"],round(v["max_level_usd"]/1e6,2),v["max_level_px"]) for m,v in x["windows"].items()})
