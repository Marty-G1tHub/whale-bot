"""Whale Bot 只读 API (端口 8766). 全部 GET, 只读 hl.db/whale.db/shared 文件, 不含任何交易/下单接口."""
import json, os
from fastapi import FastAPI, HTTPException, Query
import wcommon as W, wmetrics as M, wevents as E

app = FastAPI(title="Whale Bot read-only API", version="1")

def _jf(path):
    try: return json.load(open(path))
    except Exception as e: raise HTTPException(503, f"{os.path.basename(path)} 不可用: {repr(e)[:80]}")

@app.get("/health")
def health(): return _jf(E.HEALTH_FILE)

@app.get("/coverage")
def coverage(): return _jf(E.COV_FILE)

@app.get("/events")
def events(kind: str | None = None, coin: str | None = None, since_collected_ts: int = 0, limit: int = Query(200, le=2000)):
    """按导出顺序返回最近事件(以 collected_ts 作游标)."""
    out = []
    with open(E.EV_FILE, "rb") as f:
        f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 8_000_000)); lines = f.read().splitlines()
    for l in reversed(lines):
        try: e = json.loads(l)
        except Exception: continue
        if e["collected_ts"] <= since_collected_ts: break
        if (kind and e["kind"] != kind) or (coin and e["coin"] != coin and e["base"] != coin): continue
        out.append(e)
        if len(out) >= limit: break
    return dict(count=len(out), events=list(reversed(out)))

@app.get("/clusters/{coin:path}")
def clusters(coin: str, max_dist_pct: float = 10.0):
    r = M.liq_clusters(coin, max_dist_pct)
    if not r["ok"]: raise HTTPException(503, r.get("reason"))
    return r

@app.get("/venues/{base}")
def venues(base: str): return dict(base=base, ts=W.now_ms(), venues=M.venue_compare(base), blocked=E.BLOCKED)

@app.get("/liqheat/{base}")
def liqheat(base: str, hours: int = 24, price_bin_pct: float = 0.5, time_bin_min: int = 15):
    return M.cex_liq_heat(base, hours, price_bin_pct, time_bin_min)

@app.get("/compare/{base}")
def compare(base: str, hours: int = 24):
    """HL 大户清算簇 + CEX 强平热力 + 跨所 OI/资金费率 同屏对照. base: XAU/BTC/ETH/SOL/HYPE"""
    hl = {v: k for k, v in W.XYZ_ALIAS.items()}.get(base, base)
    c = M.liq_clusters(hl)
    return dict(base=base, hl_coin=hl, hl_clusters=c, cex_liq_heat=M.cex_liq_heat(base, hours), venues=M.venue_compare(base), blocked=E.BLOCKED)

@app.get("/depth_ratio/{coin:path}")
def depth_ratio(coin: str, venue: str = "hyperliquid"):
    """逐 0.5% 档: HL 大户清算名义 / 同档挂单深度(Quant Bot 的 shared/depth/latest). venue=hyperliquid|okx. 无/过期则 ok=false 并写原因."""
    return M.liq_depth_bins(coin, venue)
