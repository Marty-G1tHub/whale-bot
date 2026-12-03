U=https://api.hyperliquid.xyz/info
p(){ curl -s -m 25 -X POST $U -H 'Content-Type: application/json' -d "$1"; }
echo "== meta xyz"; p '{"type":"meta","dex":"xyz"}' | python3 -c "
import sys,json;d=json.load(sys.stdin);u=d['universe'];print(len(u));print([x['name'] for x in u][:8]);print(u[0]);print([k for k in d])
for x in u:
  if x['name'] in('xyz:GOLD','xyz:XYZ100'):print(x)"
echo "== metaAndAssetCtxs xyz"; p '{"type":"metaAndAssetCtxs","dex":"xyz"}' | python3 -c "
import sys,json;m,c=json.load(sys.stdin)
for a,x in zip(m['universe'],c):
  if a['name'] in('xyz:GOLD','xyz:XYZ100'):print(a['name'],x)"
echo "== l2Book"; p '{"type":"l2Book","coin":"xyz:GOLD"}' | head -c 500; echo
echo "== candle"; p '{"type":"candleSnapshot","req":{"coin":"xyz:GOLD","interval":"1h","startTime":1792900000000,"endTime":1793000000000}}' | head -c 400; echo
echo "== leaderboard"; curl -s -m 60 https://stats-data.hyperliquid.xyz/Mainnet/leaderboard -o lb.json -w "%{http_code} %{size_download}\n"; python3 -c "
import json;d=json.load(open('lb.json'));r=d['leaderboardRows'];print(len(r));print(r[0])"
