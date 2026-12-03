import json,urllib.request,statistics as st,time
def g(u):
    return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=30))
# OKX: side vs px-mark
d=g("https://www.okx.com/api/v5/public/option-trades?instFamily=BTC-USD")['data']
print("OKX option-trades n=",len(d), "span s=",(int(d[0]['ts'])-int(d[-1]['ts']))/1000)
for s in('buy','sell'):
    x=[(float(t['px'])-float(t['markPx']))/float(t['markPx']) for t in d if t['side']==s and float(t['markPx'])>0]
    print(' OKX',s,len(x),round(st.mean(x),3) if x else None)
# gate
cs={c['name']:float(c['mark_price']) for c in g("https://api.gateio.ws/api/v4/options/contracts?underlying=BTC_USDT")}
tr=g("https://api.gateio.ws/api/v4/options/trades?underlying=BTC_USDT&limit=1000")
for sg,nm in((1,'size>0'),(-1,'size<0')):
    x=[(float(t['price'])-cs[t['contract']])/cs[t['contract']] for t in tr if t['contract'] in cs and cs[t['contract']]>0 and t['size']*sg>0]
    print(' Gate',nm,len(x),round(st.mean(x),3) if x else None)
# aevo
a=g("https://api.aevo.xyz/options-history?asset=ETH&limit=500")
print("Aevo n=",len(a), (int(a[0]['created_timestamp'])-int(a[-1]['created_timestamp']))/1e9/3600,"h", a[0])
mk={m['instrument_name']:float(m['mark_price']) for m in g("https://api.aevo.xyz/markets?asset=ETH&instrument_type=OPTION")}
for s in('buy','sell'):
  for ot in('market','limit'):
    x=[(float(t['avg_price'])-mk[t['instrument_name']])/mk[t['instrument_name']] for t in a if t['side']==s and t['order_type']==ot and mk.get(t['instrument_name'],0)>0]
    print(' Aevo',s,ot,len(x),round(st.mean(x),3) if x else None)
