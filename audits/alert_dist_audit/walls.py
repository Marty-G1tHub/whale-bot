import json
R=json.load(open("ranges.json")); MB=json.load(open("meta_book.json"))
HC={"BTC":"BTC","ETH":"ETH","HYPE":"HYPE","ZEC":"ZEC","SP500":"xyz:SP500","XYZ100":"xyz:XYZ100","GOLD":"xyz:GOLD","CL":"xyz:CL"}
out={}
for k,c in HC.items():
    dr=R[k]["med_daily_pct"]; o={}
    b5=MB["book"][c]["5"]["levels"]; mid=(float(b5[0][0]["px"])+float(b5[1][0]["px"]))/2
    for si,side in ((0,"bid"),(1,"ask")):
        for m in (0.25,0.5,1,2):
            lim=dr*m; got=None
            for s in ("5","4","3"):
                L=MB["book"][c][s]["levels"][si]
                lv=[(abs(float(x["px"])-mid)/mid*100,float(x["px"])*float(x["sz"]),float(x["px"])) for x in L]
                if max(l[0] for l in lv)>=lim:
                    inn=[l for l in lv if l[0]<=lim]
                    tot=sum(l[1] for l in inn); mx=max(inn,key=lambda l:l[1])
                    med=sorted(l[1] for l in inn)[len(inn)//2]
                    got={"nsig":int(s),"n_lv":len(inn),"usd":round(tot),"wall_px":mx[2],"wall_usd":round(mx[1]),"wall_dist_pct":round(mx[0],3),"wall_x_median":round(mx[1]/med,1) if med else None}
                    break
            o[f"{side}_{m}x"]=got
    out[k]=o
    print(k,"dr%.2f"%dr)
    for kk,v in o.items(): print("  ",kk, v and (v["nsig"],v["n_lv"],"%.2fM"%(v["usd"]/1e6),"wall",v["wall_px"],"%.2fM"%(v["wall_usd"]/1e6),v["wall_dist_pct"],"x",v["wall_x_median"]))
json.dump(out,open("walls.json","w"),indent=1)
