import sqlite3,time,json,sys,collections
sys.path.insert(0,'/workspace/hl-probe')
c=sqlite3.connect("file:/workspace/hl-probe/data/hl.db?mode=ro",uri=True); c.row_factory=sqlite3.Row
now=int(time.time()*1000)
m=c.execute("SELECT * FROM marks WHERE coin='xyz:GOLD' ORDER BY ts DESC LIMIT 1").fetchone(); mk=m['mark']; oi=m['oi_coin']*mk
print("mark",mk,"ts",time.strftime('%F %T',time.localtime(m['ts']/1000)),"OI$",round(oi))
rows=[dict(r) for r in c.execute("SELECT * FROM pos_now WHERE coin='xyz:GOLD'")]
print("snapshot ts range", time.strftime('%T',time.localtime(min(r['ts'] for r in rows)/1000)), time.strftime('%T',time.localtime(max(r['ts'] for r in rows)/1000)))
for r in rows:
    r['side']='long' if r['szi']>0 else 'short'; r['pv']=abs(r['szi'])*mk
    r['age_min']=(now-r['ts'])/60000
    L=r['liq']
    if L is None: r['cls']='null'
    elif L<=0: r['cls']='nonpos'
    elif (r['side']=='long' and L>=mk) or (r['side']=='short' and L<=mk): r['cls']='wrongside'
    elif abs(L-mk)/mk>0.6: r['cls']='far>60%'
    else: r['cls']='ok'
    r['dpts']=(L-mk) if L else None
J=lambda x:f"{x/1e6:.2f}M"
print("\n== classes by side (count, $) ==")
for s in ('long','short'):
    tot=[r for r in rows if r['side']==s]
    print(s,len(tot),J(sum(r['pv'] for r in tot)), {k:(len(v),J(sum(x['pv'] for x in v))) for k,v in collections.groupby(sorted(tot,key=lambda r:r['cls']),key=lambda r:r['cls']).__iter__() for v in [list(v)]} if False else "")
    d=collections.defaultdict(lambda:[0,0.0])
    for r in tot: d[r['cls']][0]+=1; d[r['cls']][1]+=r['pv']
    for k,v in d.items(): print("   ",k,v[0],J(v[1]))
print("\n== lev_type x side ==")
d=collections.defaultdict(lambda:[0,0.0])
for r in rows: d[(r['side'],r['lev_type'],r['cls'])][0]+=1; d[(r['side'],r['lev_type'],r['cls'])][1]+=r['pv']
for k in sorted(d): print("  ",k,d[k][0],J(d[k][1]))
ok=[r for r in rows if r['cls']=='ok']
print("\n== 10pt bins, ok rows (dist = liq-mark, pts) ==")
for s in ('long','short'):
    print(s)
    b=collections.defaultdict(lambda:[0,0.0])
    for r in ok:
        if r['side']!=s: continue
        d=abs(r['dpts']);
        if d<300: b[int(d//10)][0]+=1; b[int(d//10)][1]+=r['pv']
    for i in range(30):
        n,v=b.get(i,[0,0.0]); 
        print(f"   {i*10:>3}-{i*10+10:<3} n={n:<4} ${v:>12,.0f}")
print("\n== cumulative within ±X pts (ok rows) ==")
for X in (25,50,75,100,150,200,300):
    for s in ('long','short'):
        sel=[r for r in ok if r['side']==s and abs(r['dpts'])<=X]
        print(f"  ±{X} {s}: n={len(sel)} ${sum(r['pv'] for r in sel):,.0f}", end=' |')
    print()
print("\n== nearest 15 per side (ok rows) ==")
for s in ('long','short'):
    for r in sorted([r for r in ok if r['side']==s],key=lambda r:abs(r['dpts']))[:15]:
        print(f"  {s} liq={r['liq']:.1f} d={r['dpts']:+.1f}pts ({r['dpts']/mk*100:+.2f}%) pv=${r['pv']:,.0f} lev={r['lev']} {r['lev_type']} margin=${r['margin']:,.0f} age={r['age_min']:.0f}m")
json.dump(dict(mk=mk,mts=m['ts'],rows=rows),open('/workspace/gold_liq_diag/rows.json','w'))
