exec(open("replay_r4.py").read().split("print(\"# r4 replay")[0])
import itertools
for reset, cd in ((15,60),(30,60),(60,60),(60,90),(120,60),(120,120)):
    lc["band_reset_after_min"]=reset; lc["cooldown_min"]=cd
    for name, fn in (("old", lambda c,m: trig_old(c,m)), ("new", None)):
        allp=[]
        for c in C8:
            dr=D.pct(c); f = fn or (lambda c,m,dr=dr: trig_new(c,m,dr))
            allp += sim(c, f)
        print(reset, cd, name, len(allp), hr([p['h4'] for p in allp]), hr([p['h24'] for p in allp]))
