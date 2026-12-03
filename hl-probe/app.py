"""本地看板: FastAPI + 静态前端。只读访问 SQLite, 不影响采集器。  启动: ./run_app.sh"""
import time, collections
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import compute, db

app = FastAPI(title="HL Probe")
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
def index(): return FileResponse("static/index.html")

def _sample():
    c = compute.ro()
    rows = c.execute("""SELECT coin,
        SUM(CASE WHEN szi>0 THEN pv ELSE 0 END) l, SUM(CASE WHEN szi<0 THEN pv ELSE 0 END) s, COUNT(*) n FROM pos_now GROUP BY coin""").fetchall()
    return c, {r["coin"]: r for r in rows}

@app.get("/api/coins")
def coins():
    c, smp = _sample()
    out = []
    for coin, m in compute.coins(c):
        r = smp.get(coin)
        out.append(dict(coin=coin, mark=m["mark"], oi_usd=m["oi_usd"], n=r["n"] if r else 0,
                        long_cov=(r["l"] / m["oi_usd"]) if r and m["oi_usd"] else 0, short_cov=(r["s"] / m["oi_usd"]) if r and m["oi_usd"] else 0))
    return out

@app.get("/api/main")
def main(coin: str, n: int = Query(50, ge=1, le=500)): return compute.main_view(coin, n)

@app.get("/api/chips")
def chips(coin: str, n: int = Query(200, ge=1, le=1000)): return compute.chips(coin, n)

@app.get("/api/footprint")
def footprint(coin: str, hours: int = Query(24, ge=1, le=168)): return compute.footprint(coin, hours)

@app.get("/api/options")
def options(hours: int = Query(24, ge=1, le=168)): return compute.options(hours)

@app.get("/api/coverage")
def coverage():
    c, smp = _sample()
    a = c.execute("SELECT COUNT(*) n, SUM(last_poll>0) polled, SUM(has_xyz=1) holders FROM addrs").fetchone()
    srcs = [dict(src=r[0], n=r[1], polled=r[2] or 0, holders=r[3] or 0) for r in c.execute("SELECT src,COUNT(*),SUM(last_poll>0),SUM(has_xyz=1) FROM addrs GROUP BY src")]
    first = c.execute("SELECT MIN(ts) FROM cov").fetchone()[0]
    hist = compute.coverage(("xyz:GOLD", "xyz:XYZ100"))
    per = []
    for coin, m in compute.coins(c):
        r = smp.get(coin)
        if not r or not m["oi_usd"]: continue
        per.append(dict(coin=coin, oi_usd=m["oi_usd"], long=r["l"] / m["oi_usd"], short=r["s"] / m["oi_usd"]))
    big = [p for p in per if p["oi_usd"] >= 200_000]
    mx_side = max((max(p["long"], p["short"]) for p in big), default=0); mx_sum = max((p["long"] + p["short"] for p in big), default=0)
    return dict(now=db.now_ms(), addrs=a["n"], polled=a["polled"], holders=a["holders"], sources=srcs, history=hist, per_coin=per,
                oi_test=dict(n_coins=len(big), max_side_over_oi=mx_side, max_sum_over_oi=mx_sum,
                             n_side_gt_half=sum(1 for p in big if max(p["long"], p["short"]) > 0.5), n_sum_gt_one=sum(1 for p in big if p["long"] + p["short"] > 1)),
                first_cov_ts=first)

import optx
@app.get("/api/opt/meta")
def opt_meta(): return optx.meta()
@app.get("/api/opt/rank")
def opt_rank(window: str = "1h", exch: str = "all"): return optx.rank(window, exch)
@app.get("/api/opt/blocks")
def opt_blocks(window: str = "1d", min_usd: float = 50000, exch: str = "all", ccy: str = "all"): return optx.blocks(window, min_usd, exch, 60, ccy)
@app.get("/api/opt/oi")
def opt_oi(ccy: str = "BTC", exch: str = "all", expiry: str = "default", window: str = "1d"): return optx.oi_view(ccy, exch, expiry, window)
@app.get("/api/opt/overlay")
def opt_overlay(ccy: str = "BTC", exch: str = "all", expiry: str = "default"): return optx.overlay(ccy, exch, expiry)

import viz
@app.get("/api/chips2")
def chips2(coin: str, n: int = Query(200, ge=1, le=1000)): return viz.chips2(coin, n)
@app.get("/api/footprint2")
def footprint2(coin: str, hours: float = Query(24, ge=0.1, le=168), members_n: int = Query(0, ge=0, le=500)): return viz.footprint2(coin, hours, 56, members_n)
