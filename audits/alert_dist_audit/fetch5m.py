import sys, json, time
sys.path.insert(0, "/workspace/whale-bot/lib")
import dailyrange as D
now = int(time.time()*1000); out = {}
for c in D.COINS:
    cs = D._post({"type": "candleSnapshot", "req": {"coin": c, "interval": "5m", "startTime": now - 3*86400000 - 3600000, "endTime": now}}, "audit")
    out[c] = [dict(t=x["t"], h=float(x["h"]), l=float(x["l"]), c=float(x["c"])) for x in cs]
    print(c, len(out[c]))
json.dump(dict(fetched_ms=now, data=out), open("candles5m_r4.json", "w"))
