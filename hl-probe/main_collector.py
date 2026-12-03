#!/usr/bin/env python3
"""Hyperliquid 主市场(BTC/ETH/HYPE 等, 无 dex 参数)大户持仓采样: 对 addrs 表中排行榜账户价值前 N 的地址轮询 clearinghouseState。
独立低速进程(约 45 次/分钟 = 90 weight/min), 只读 addrs, 只写 pos_main/pm_state, 不影响 collector.py 的 1000 weight/min 预算。"""
import time, requests, db
INFO = "https://api.hyperliquid.xyz/info"; TOPN = 1000; PER_MIN = 45
S = requests.Session()
def log(*a): print(time.strftime("%m-%d %H:%M:%S"), *a, flush=True)
def main():
    c = db.init_opt(); gap = 60 / PER_MIN; cyc = 0
    while True:
        addrs = [r[0] for r in c.execute("SELECT a.addr FROM addrs a LEFT JOIN pm_state p ON p.addr=a.addr WHERE a.lb_av>0 ORDER BY a.lb_av DESC LIMIT ?", (TOPN,))]
        cyc += 1; ok = err = 0; t_start = time.time()
        for a in addrs:
            t0 = time.time()
            try:
                r = S.post(INFO, json={"type": "clearinghouseState", "user": a}, timeout=25)
                if r.status_code == 429: log("429 退避 30s"); time.sleep(30); continue
                r.raise_for_status(); d = r.json(); ts = db.now_ms(); rows = []
                for ap in d.get("assetPositions", []):
                    p = ap["position"]; szi = float(p["szi"])
                    if szi == 0: continue
                    lv = p.get("leverage", {}); liq = p.get("liquidationPx")
                    rows.append((a, p["coin"], ts, szi, float(p["entryPx"] or 0), float(p["positionValue"]), float(p["unrealizedPnl"]), float(liq) if liq else None, lv.get("type"), lv.get("value")))
                c.execute("DELETE FROM pos_main WHERE addr=?", (a,))
                c.executemany("INSERT OR REPLACE INTO pos_main VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
                c.execute("INSERT OR REPLACE INTO pm_state VALUES(?,?)", (a, ts)); c.commit(); ok += 1
            except Exception as e: err += 1; log("err", a[:10], repr(e)[:80])
            time.sleep(max(0, gap - (time.time() - t0)))
        n = c.execute("SELECT count(DISTINCT addr), count(*) FROM pos_main").fetchone()
        log(f"第{cyc}轮完成 ok={ok} err={err} 用时{int(time.time()-t_start)}s | pos_main 地址={n[0]} 持仓={n[1]}")
main()
