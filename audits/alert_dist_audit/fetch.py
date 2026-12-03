import json, sys, os, time, urllib.request
sys.path.insert(0, "/workspace/whale-bot/lib")
try:
    import hlrate as H
except Exception as e:
    print("no hlrate", e); H=None
COINS={"BTC":"BTC","ETH":"ETH","HYPE":"HYPE","ZEC":"ZEC","SP500":"xyz:SP500","XYZ100":"xyz:XYZ100","GOLD":"xyz:GOLD","CL":"xyz:CL"}
now=int(time.time()*1000)
def get(coin, iv, start):
    if H: H.acquire(20,"audit","rest",max_wait=120)
    body=json.dumps({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,"startTime":start,"endTime":now}}).encode()
    r=urllib.request.Request("https://api.hyperliquid.xyz/info",data=body,headers={"Content-Type":"application/json"})
    d=json.load(urllib.request.urlopen(r,timeout=30))
    if H: H.add_extra(len(d)//60,"audit","rest")
    return d
out={}
for k,c in COINS.items():
    out[k]={}
    for iv,days in (("1d",30),("1h",30),("5m",5)):
        out[k][iv]=get(c,iv,now-days*86400000); time.sleep(1)
    print(k,{iv:len(v) for iv,v in out[k].items()})
json.dump(out,open("candles.json","w"))
