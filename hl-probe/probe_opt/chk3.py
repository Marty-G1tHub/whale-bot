import json,urllib.request,urllib.error
def g(u):
    try: return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=30))
    except urllib.error.HTTPError as e: return {'err':e.code,'body':e.read()[:200].decode()}
O="https://www.okx.com/api/v5/public/"
for fam in ["SOL-USD","XAU-USD","HYPE-USD","BTC-USD_UM","ETH-USD_UM","SOL-USD_UM","XAU-USD_UM","HYPE-USD_UM"]:
    ins=g(O+"instruments?instType=OPTION&instFamily="+fam)
    if 'err' in ins: print(fam,"ERR",ins); 
    ins=ins.get('data') or []
    oi=g(O+"open-interest?instType=OPTION&instFamily="+fam).get('data') or []
    tr=g(O+"option-trades?instFamily="+fam).get('data') or []
    nz=[o for o in oi if float(o['oi'] or 0)>0]
    i0=ins[0] if ins else {}
    print(fam,"ins",len(ins),{k:i0.get(k) for k in('ctVal','ctMult','ctValCcy','ctType','settleCcy')},"oi",len(oi),"nz",len(nz),"trades",len(tr),(tr[0]['instId'],tr[0]['px'],tr[0]['sz'],tr[0].get('idxPx')) if tr else None)
print([o for o in g(O+"open-interest?instType=OPTION&instFamily=BTC-USD")['data'] if float(o['oi'])>0][:2])
D="https://www.deribit.com/api/v2/public/"
for c in ["BTC","ETH","SOL","XRP","USDC"]:
    r=g(D+"get_book_summary_by_currency?currency=%s&kind=option"%c).get('result') or []
    print("Deribit",c,len(r),sum(x.get('open_interest',0) for x in r), r[0] if r else '')
