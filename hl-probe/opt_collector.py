#!/usr/bin/env python3
"""加密期权多交易所采集(公开接口, 无需密钥): Deribit + OKX。
成交: direction = 主动方(taker)方向; 权利金USD: Deribit 币本位=price*index*amount, USDC本位=price*amount; OKX 反向(币本位)=px*idxPx*标的数量, 线性(USD结算)=px*标的数量。
持仓量(OI)快照: 每 5 分钟。Bybit / Binance 对本机出口地区封锁(HTTP 403/451), 未接入。"""
import time, threading, requests, db
D = "https://www.deribit.com/api/v2/public/"
O = "https://www.okx.com/api/v5/public/"
S = requests.Session(); S.headers["User-Agent"] = "hl-probe/1.0"
D_CCYS = ["BTC", "ETH", "USDC"]
OPT_KEEP = {"BTC", "ETH", "HYPE", "XAU", "PAXG"}   # 2026-10-29: 只保留 BTC/ETH/HYPE/黄金, Deribit USDC 本位里的 SOL/XRP 等行丢弃
OKX_FAMS = ["BTC-USD", "ETH-USD", "BTC-USD_UM", "ETH-USD_UM", "XAU-USD_UM", "HYPE-USD_UM"]
MONTH = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"]
def log(*a): print(time.strftime("%m-%d %H:%M:%S"), *a, flush=True)
def strike_of(s): return float(s.replace("d", "."))
INS = "INSERT OR IGNORE INTO opt_trades(ts,ccy,instrument,kind,direction,price_usd,amount,premium_usd,strike,expiry,iv,trade_id,exch,idx_px,blk) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"

# ---------------- Deribit ----------------
def d_parse(t):
    name = t["instrument_name"]; parts = name.split("-")
    usdc = "_USDC" in parts[0] or parts[0].endswith("_USDT")
    prem = t["price"] * t["amount"] * (1 if usdc else t["index_price"])
    blk = (1 if t.get("block_trade_id") else 0) | (2 if t.get("combo_trade_id") else 0)
    return (t["timestamp"], parts[0].split("_")[0], name, parts[3], t["direction"], t["price"], t["amount"], prem,
            strike_of(parts[2]), parts[1], t.get("iv"), str(t["trade_id"]), "Deribit", t.get("index_price"), blk)
D_LAST = {}
def deribit_trades(c):
    for ccy in D_CCYS:
        try:
            start = D_LAST.get(ccy) or db.now_ms() - 24 * 3600_000; end = db.now_ms(); got = 0
            while True:
                r = S.get(D + "get_last_trades_by_currency_and_time", params=dict(currency=ccy, kind="option", start_timestamp=start, end_timestamp=end, count=1000, sorting="asc"), timeout=30).json()["result"]
                tr = r["trades"]
                if not tr: break
                c.executemany(INS, [x for x in (d_parse(t) for t in tr) if x[1] in OPT_KEEP]); c.commit(); got += len(tr); D_LAST[ccy] = tr[-1]["timestamp"] + 1
                if not r["has_more"]: break
                start = tr[-1]["timestamp"] + 1
            if got: log("Deribit", ccy, "新增", got)
        except Exception as e: log("Deribit", ccy, "err", repr(e))
def deribit_oi(c):
    ts = db.now_ms(); n = 0
    for ccy in D_CCYS:
        try:
            r = S.get(D + "get_book_summary_by_currency", params=dict(currency=ccy, kind="option"), timeout=30).json()["result"]
            rows = []
            for x in r:
                oi = x.get("open_interest") or 0
                if oi <= 0: continue
                p = x["instrument_name"].split("-"); up = x.get("underlying_price") or 0
                if p[0].split("_")[0] not in OPT_KEEP: continue
                rows.append((ts, "Deribit", p[0].split("_")[0], x["instrument_name"], p[3], strike_of(p[2]), p[1], oi, oi * up, up))
            c.executemany("INSERT OR IGNORE INTO opt_oi VALUES(?,?,?,?,?,?,?,?,?,?)", rows); c.commit(); n += len(rows)
        except Exception as e: log("Deribit OI", ccy, "err", repr(e))
    log("Deribit OI 快照", n, "行")

# ---------------- OKX ----------------
CT = {}   # family -> 每张合约对应的标的数量 (ctVal*ctMult)
def okx_meta():
    for fam in OKX_FAMS:
        try:
            d = S.get(O + "instruments", params=dict(instType="OPTION", instFamily=fam), timeout=20).json()["data"]
            if d: CT[fam] = float(d[0]["ctVal"]) * float(d[0]["ctMult"])
        except Exception as e: log("OKX meta", fam, "err", repr(e))
def okx_exp(yymmdd): return f"{int(yymmdd[4:6])}{MONTH[int(yymmdd[2:4]) - 1]}{yymmdd[:2]}"
def okx_parse_name(inst):
    p = inst.split("-"); fam = p[0] + "-" + p[1]   # BTC-USD / BTC-USD_UM
    return fam, p[0], okx_exp(p[2]), float(p[3]), p[4]
def okx_trades(c, fam):
    try:
        d = S.get(O + "option-trades", params=dict(instFamily=fam), timeout=20).json()["data"]
        ct = CT.get(fam)
        if not d or not ct: return
        lin = fam.endswith("_UM"); rows = []
        for t in d:
            _, und, exp, k, kind = okx_parse_name(t["instId"]); amt = float(t["sz"]) * ct; px = float(t["px"]); idx = float(t.get("idxPx") or 0)
            prem = px * amt * (1 if lin else idx)
            iv = float(t["fillVol"]) * 100 if t.get("fillVol") else None
            rows.append((int(t["ts"]), und, t["instId"], kind, t["side"], px, amt, prem, k, exp, iv, f"okx:{t['instId']}:{t['tradeId']}", "OKX", idx or None, 0))
        before = c.total_changes; c.executemany(INS, rows); c.commit()
        if c.total_changes - before: log("OKX", fam, "新增", c.total_changes - before)
    except Exception as e: log("OKX", fam, "err", repr(e))
def okx_oi(c):
    ts = db.now_ms(); n = 0
    for fam in OKX_FAMS:
        try:
            d = S.get(O + "open-interest", params=dict(instType="OPTION", instFamily=fam), timeout=30).json()["data"]
            rows = []
            for x in d:
                if float(x["oi"] or 0) <= 0: continue
                _, und, exp, k, kind = okx_parse_name(x["instId"]); oiu = float(x["oiCcy"]); usd = float(x["oiUsd"])
                rows.append((ts, "OKX", und, x["instId"], kind, k, exp, oiu, usd, usd / oiu if oiu else None))
            c.executemany("INSERT OR IGNORE INTO opt_oi VALUES(?,?,?,?,?,?,?,?,?,?)", rows); c.commit(); n += len(rows)
        except Exception as e: log("OKX OI", fam, "err", repr(e))
    log("OKX OI 快照", n, "行")

def main():
    c = db.init_opt(); okx_meta(); log("OKX 合约乘数", CT)
    t_oi = 0; t_meta = time.time(); tick = 0
    while True:
        t0 = time.time()
        if t0 - t_meta > 3600: okx_meta(); t_meta = t0
        for fam in OKX_FAMS[:2] + OKX_FAMS[2:3]: okx_trades(c, fam)           # BTC/ETH 反向 + BTC 线性: 每轮
        if tick % 3 == 0:
            for fam in OKX_FAMS[3:]: okx_trades(c, fam)
        if tick % 2 == 0: deribit_trades(c)
        if t0 - t_oi > 300: deribit_oi(c); okx_oi(c); t_oi = t0
        tick += 1; time.sleep(max(1, 20 - (time.time() - t0)))
main()
