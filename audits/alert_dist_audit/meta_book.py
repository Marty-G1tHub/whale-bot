import json, sys, time, urllib.request
sys.path.insert(0, "/workspace/whale-bot/lib"); import hlrate as H
def post(b, w=20):
    H.acquire(w,"audit","rest",max_wait=120)
    r=urllib.request.Request("https://api.hyperliquid.xyz/info",data=json.dumps(b).encode(),headers={"Content-Type":"application/json"})
    return json.load(urllib.request.urlopen(r,timeout=30))
out={"ts":int(time.time()*1000),"meta":{},"book":{}}
for dex in ("", "xyz"):
    b={"type":"meta"}; 
    if dex: b["dex"]=dex
    m=post(b)
    for u in m["universe"]:
        out["meta"][u["name"]]={"maxLeverage":u.get("maxLeverage"),"onlyIsolated":u.get("onlyIsolated"),"marginTableId":u.get("marginTableId")}
    out["marginTables_"+(dex or "main")]=m.get("marginTables")
C=["BTC","ETH","HYPE","ZEC","xyz:SP500","xyz:XYZ100","xyz:GOLD","xyz:CL"]
for c in C:
    out["book"][c]={}
    for s in (5,4,3):
        out["book"][c][s]=post({"type":"l2Book","coin":c,"nSigFigs":s},2); time.sleep(0.3)
json.dump(out,open("meta_book.json","w"))
for c in C: print(c,out["meta"].get(c))
