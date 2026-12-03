import sqlite3,time,json
W="file:/workspace/whale-bot/hl-probe/data/whale.db?mode=ro"; HDB="file:/workspace/whale-bot/hl-probe/data/hl.db?mode=ro"
C=["BTC","ETH","HYPE","ZEC"]; X=["xyz:SP500","xyz:XYZ100","xyz:GOLD","xyz:CL"]
end=time.time()+17*60
while time.time()<end:
    now=time.time()*1000
    try:
        c=sqlite3.connect(W,uri=True,timeout=10); h=sqlite3.connect(HDB,uri=True,timeout=10)
        mk=max((now-c.execute("SELECT MAX(ts) FROM m_marks WHERE coin=?",(k,)).fetchone()[0])/1000 for k in C)
        cv=max((now-c.execute("SELECT MAX(ts) FROM m_cov WHERE coin=?",(k,)).fetchone()[0])/1000 for k in C)
        xm=max((now-h.execute("SELECT MAX(ts) FROM marks WHERE coin=?",(k,)).fetchone()[0])/1000 for k in X)
        xc=max((now-h.execute("SELECT MAX(ts) FROM cov WHERE coin=?",(k,)).fetchone()[0])/1000 for k in X)
        hb=c.execute("SELECT status FROM hb WHERE comp='hlmain'").fetchone()[0]
        d=json.load(open('/workspace/shared/whale/coverage.json'))
        cj=max((now-d["coins"][k]["ts"])/1000 for k in C); cjx=max((now-d["coins"][k]["ts"])/1000 for k in X)
        st=[k for k in C+X if d["coins"][k].get("stale")]
        print(time.strftime("%H:%M:%S"),f"crypto mark_max={mk:.0f}s m_cov_max={cv:.0f}s covjson_max={cj:.0f}s | xyz mark_max={xm:.0f}s cov_max={xc:.0f}s covjson_max={cjx:.0f}s | hlmain={hb} stale={st}",flush=True)
        c.close(); h.close()
    except Exception as e: print(time.strftime("%H:%M:%S"),"err",repr(e),flush=True)
    time.sleep(30)
