import json,urllib.request
def g(u):
    return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=30))
O="https://www.okx.com/api/v5/public/"
for fam in ["BTC-USD","ETH-USD","SOL-USD","XAU-USD","HYPE-USD","BTC-USD_UM","ETH-USD_UM","SOL-USD_UM","XAU-USD_UM","HYPE-USD_UM"]:
    ins=g(O+"instruments?instType=OPTION&instFamily="+fam)['data']
    oi=g(O+"open-interest?instType=OPTION&instFamily="+fam)['data']
    tr=g(O+"option-trades?instFamily="+fam)['data'] if True else []
    nz=[o for o in oi if float(o['oi'] or 0)>0]
    i0=ins[0] if ins else {}
    print(fam,"ins",len(ins),{k:i0.get(k) for k in('ctVal','ctMult','ctValCcy','ctType','settleCcy','uly')},"oi rows",len(oi),"nonzero",len(nz),"trades",len(tr), (tr[0]['instId'],tr[0]['px'],tr[0]['sz'],tr[0].get('idxPx')) if tr else None)
print(g(O+"open-interest?instType=OPTION&instFamily=BTC-USD")['data'][-1])
nz=[o for o in g(O+"open-interest?instType=OPTION&instFamily=BTC-USD")['data'] if float(o['oi'])>0][:2]; print(nz)
# deribit OI
D="https://www.deribit.com/api/v2/public/"
for c in ["BTC","ETH","SOL","XRP","USDC"]:
    try:
        r=g(D+"get_book_summary_by_currency?currency=%s&kind=option"%c)['result']
        print("Deribit",c,len(r),sum(x.get('open_interest',0) for x in r), r[0])
    except Exception as e: print(c,e)
