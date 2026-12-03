#!/usr/bin/env python3
"""Deribit 公开期权成交(无需密钥)入库。direction=主动方(taker)方向; 权利金USD: 币本位=price*index_price*amount, USDC 本位=price*amount"""
import time, requests, db
B = "https://www.deribit.com/api/v2/public/get_last_trades_by_currency_and_time"
CCYS = ["BTC", "ETH", "USDC"]
def log(*a): print(time.strftime("%m-%d %H:%M:%S"), *a, flush=True)
def parse(t):
    name = t["instrument_name"]; parts = name.split("-")
    usdc = "_USDC" in parts[0] or parts[0].endswith("_USDT")
    prem = t["price"] * t["amount"] * (1 if usdc else t["index_price"])
    return (t["timestamp"], parts[0].split("_")[0], name, parts[3], t["direction"], t["price"], t["amount"], prem,
            float(parts[2].replace('d','.')), parts[1], t.get("iv"), str(t["trade_id"]))
LAST = {}
def main():
    c = db.init()
    while True:
        for ccy in CCYS:
            try:
                start = LAST.get(ccy) or db.now_ms() - 24 * 3600_000
                end = db.now_ms(); got = 0
                while True:
                    r = requests.get(B, params=dict(currency=ccy, kind="option", start_timestamp=start, end_timestamp=end, count=1000, sorting="asc"), timeout=30).json()["result"]
                    tr = r["trades"]
                    if not tr: break
                    c.executemany("INSERT OR IGNORE INTO opt_trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [parse(t) for t in tr]); c.commit(); got += len(tr); LAST[ccy] = tr[-1]["timestamp"] + 1
                    if not r["has_more"]: break
                    start = tr[-1]["timestamp"] + 1; LAST[ccy] = start
                log(ccy, "新增", got)
            except Exception as e: log(ccy, "err", repr(e))
        time.sleep(60)
main()
