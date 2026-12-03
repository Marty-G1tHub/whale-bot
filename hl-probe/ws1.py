import asyncio, json, websockets, collections
async def main():
    users=collections.Counter(); n=0
    async with websockets.connect("wss://api.hyperliquid.xyz/ws") as ws:
        for c in ["xyz:GOLD","xyz:XYZ100"]:
            await ws.send(json.dumps({"method":"subscribe","subscription":{"type":"trades","coin":c}}))
        t0=asyncio.get_event_loop().time()
        sample=None
        while asyncio.get_event_loop().time()-t0<40:
            try: m=json.loads(await asyncio.wait_for(ws.recv(),5))
            except asyncio.TimeoutError: continue
            if m.get("channel")=="trades":
                for t in m["data"]:
                    n+=1
                    if sample is None: sample=t
                    for u in t.get("users",[]): users[u]+=1
    print("trades",n,"unique users",len(users)); print(sample)
    json.dump(list(users),open("ws_users.json","w"))
asyncio.run(main())
