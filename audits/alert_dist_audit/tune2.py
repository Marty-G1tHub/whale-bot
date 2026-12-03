exec(open("replay_r4.py").read().split("print(\"# r4 replay")[0])
def trig_new2(c, m, dr, thr_mul=1.0, nx=0.5):
    ps = snap[c]["ps"]; oi = snap[c]["mv"]["oi_usd"]; out = {}
    for side in ("long", "short"):
        q = [(abs(p["liq"]-m)/m*100, p) for p in ps if p["side"] == side]
        big = [x for x in q if x[1]["pv"] >= lc["near_min_usd"]]
        nr = min(big, key=lambda x: x[0]) if big else None
        if (nr and nr[0] <= nx*dr) or sum(p["pv"] for d, p in q if d <= dr) >= thr_mul*max(lc["band2_oi_pct"]/100*oi, lc["band2_min_usd"]): out[side] = 1
    return out
def sim2(c, dr, reset_min, cd_min, hyst):
    mem = {}; last_push = None; pushes = []
    for b in bars(c):
        if b["t"] < T0 - 3600_000: continue
        t = b["t"]; m = b["c"]; tr = trig_new(c, m, dr)
        loose = trig_new2(c, m, dr, 0.5, 0.75) if hyst else tr
        for side in ("long", "short"):
            if side in mem:
                if side in loose: mem[side]["last"] = t
                elif t - mem[side]["last"] >= reset_min*60_000: del mem[side]
        if not tr: continue
        go = any(side not in mem or s["band"] < mem[side]["band"] or (GROW and s["band"] == mem[side]["band"] and s["usd"] >= mem[side]["usd"]*GROW) for side, s in tr.items())
        if t < T0: go = False
        elif last_push and t - last_push < cd_min*60_000: go = False
        if go or t < T0:
            for side, s in tr.items():
                mm = mem.get(side)
                if mm is None or s["band"] <= mm["band"]: mem[side] = dict(band=s["band"], usd=s["usd"], last=t)
                else: mm["last"] = t
        if go:
            last_push = t; s = min(tr.values(), key=lambda s: s["dx"])
            pushes.append(dict(c=c, t=t, ref=s["ref"], x=abs(s["ref"]-m)/m*100/dr, h4=hit(c, t, s["ref"], 4), h24=hit(c, t, s["ref"], 24)))
    return pushes
for reset, cd, hy in ((15,60,True),(30,60,True),(60,60,True),(30,60,False)):
    allp=[]; per={}
    for c in C8:
        p=sim2(c, D.pct(c), reset, cd, hy); allp+=p; per[c.split(':')[-1]]=len(p)
    print(reset, cd, hy, len(allp), hr([p['h4'] for p in allp]), hr([p['h24'] for p in allp]), per)
