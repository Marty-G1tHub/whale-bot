#!/usr/bin/env python3
"""多交易所公开接口采集(无密钥, 只读): OKX / Gate / Bitget / MEXC / Deribit / dYdX(v4 indexer).
Binance(HTTP 451) / Bybit(HTTP 403) 在本机出口被地区封锁, 不绕过; 币安 forceOrder 由 Quant Bot 自行采集.
CEX 无法拿到逐地址持仓, 这里采: 强平流(cex_liq)、OI(cex_oi)、资金费率(cex_fund)、大户/全账户多空比(cex_ls)、大额成交(cex_big).
每个来源独立线程, 崩溃自动重启; 成功/失败写心跳(hb 表), 失败不会用旧值填充."""
import threading, time, json, asyncio, collections
import requests, websockets
import wcommon as W

S = requests.Session(); S.headers.update(W.UA)
COINS = W.CEX_COINS
BIG_CEX = {"BTC": 1_000_000, "ETH": 1_000_000}; BIG_CEX_DEFAULT = 300_000

def big_th(coin): return BIG_CEX.get(coin, BIG_CEX_DEFAULT)
def get(url, **kw):
    r = S.get(url, timeout=20, **kw)
    if r.status_code != 200: raise RuntimeError(f"HTTP {r.status_code}")
    return r.json()

class Src:
    def __init__(self, name, stale_after_s):
        self.name = name; self.stale_after = stale_after_s; self.c = W.winit(); self.last_ok = 0; self.consec = 0; self.errs = 0; self.n = 0; self.extra = {}
    def ok(self, **d):
        self.last_ok = time.time(); self.consec = 0; self.n += 1; self.extra.update(d); self._hb("ok")
    def fail(self, e):
        self.consec += 1; self.errs += 1; W.log(self.name, "err", repr(e)[:150])
        self._hb("down" if time.time() - self.last_ok > self.stale_after * 2 else "degraded", last_err=repr(e)[:150])
    def _hb(self, status, **d):
        if status == "ok" and time.time() - getattr(self, "_lh", 0) < 5: return
        self._lh = time.time()
        W.heartbeat(self.c, "cex:" + self.name, status, last_ok_ms=int(self.last_ok * 1000), stale_after_s=self.stale_after,
                    consecutive_errors=self.consec, total_errors=self.errs, cycles=self.n, **self.extra, **d)
    def ins(self, sql, rows):
        if rows: self.c.executemany(sql, rows); self.c.commit()

def loop(src, interval, fn):
    while True:
        t0 = time.time()
        try: fn(src)
        except Exception as e: src.fail(e)
        time.sleep(max(1, interval - (time.time() - t0)))

SQL_LIQ = "INSERT OR IGNORE INTO cex_liq(venue,k,ts,coin,inst,side,px,qty,usd,src,collected) VALUES(?,?,?,?,?,?,?,?,?,?,?)"
SQL_OI = "INSERT INTO cex_oi VALUES(?,?,?,?,?,?,?)"
SQL_FU = "INSERT INTO cex_fund VALUES(?,?,?,?,?,?)"
SQL_LS = "INSERT OR IGNORE INTO cex_ls VALUES(?,?,?,?,?,?,?,?)"
SQL_BIG = "INSERT OR IGNORE INTO cex_big(venue,k,ts,coin,px,qty,usd,side,src) VALUES(?,?,?,?,?,?,?,?,?)"
def share(r): return r / (1 + r) if r is not None and r >= 0 else None

# ===================== OKX =====================
OKX = "https://www.okx.com/api/v5/"
OKX_META = {}
def okx_load_meta(src):
    d = get(OKX + "public/instruments", params=dict(instType="SWAP"))["data"]
    for x in d: OKX_META[x["instId"]] = (float(x["ctVal"] or 0) * float(x.get("ctMult") or 1), x["ctType"])
    src.extra["instruments"] = len(OKX_META)
def okx_usd(inst, sz, px):
    m = OKX_META.get(inst)
    if not m: return None
    ct, typ = m
    return sz * ct if typ == "inverse" else sz * ct * px
def okx_liq_rows(inst, details, srcname):
    out = []; base = inst.split("-")[0]
    for d in details:
        sz = float(d["sz"]); px = float(d["bkPx"]); usd = okx_usd(inst, sz, px)
        if usd is None: continue
        ps = d.get("posSide")
        side = ps if ps in ("long", "short") else ("long" if d["side"] == "sell" else "short")
        ts = int(d["ts"]); k = f"{inst}:{ts}:{d['sz']}:{d['bkPx']}:{d['side']}"
        out.append(("OKX", k, ts, base, inst, side, px, sz, usd, srcname, W.now_ms()))
    return out

def okx_rest_liq(src):
    n = 0
    for c in COINS:
        for fam in (f"{c}-USDT", f"{c}-USD"):
            if c == "XAU" and fam.endswith("-USD"): continue
            try: d = get(OKX + "public/liquidation-orders", params=dict(instType="SWAP", uly=fam, state="filled"))["data"]
            except Exception as e:
                if "HTTP 4" in str(e) or "HTTP 5" in str(e): raise
                continue
            for x in d:
                rows = okx_liq_rows(x["instId"], x.get("details", []), "OKX REST /public/liquidation-orders")
                before = src.c.total_changes; src.ins(SQL_LIQ, rows); n += src.c.total_changes - before
            time.sleep(0.15)
    src.ok(new_liq_rows=n)

def okx_rest_market(src):
    oi = get(OKX + "public/open-interest", params=dict(instType="SWAP"))["data"]; ts = W.now_ms()
    agg = collections.defaultdict(lambda: [0.0, 0.0])
    for x in oi:
        base = x["instId"].split("-")[0]
        if base in COINS: agg[base][0] += float(x["oiUsd"]); agg[base][1] += float(x["oiCcy"])
    src.ins(SQL_OI, [(ts, "OKX", b, v[0], v[1], None, "OKX /public/open-interest(全部 SWAP 合约合计)") for b, v in agg.items()])
    rows = []
    for c in COINS:
        try:
            d = get(OKX + "public/funding-rate", params=dict(instId=f"{c}-USDT-SWAP"))["data"][0]
            ivh = (int(d["nextFundingTime"]) - int(d["fundingTime"])) / 3600_000
            rows.append((W.now_ms(), "OKX", c, float(d["fundingRate"]), ivh, "OKX /public/funding-rate(USDT-SWAP)"))
        except Exception as e: src.extra[f"fund_{c}_err"] = repr(e)[:60]
        time.sleep(0.1)
    src.ins(SQL_FU, rows); src.ok(oi_coins=len(agg), funding=len(rows))

def okx_rest_ls(src):
    n = 0
    spec = [("account", "long-short-account-ratio", "ccy"), ("top_position", "long-short-position-ratio-contract-top-trader", "inst"),
            ("top_account", "long-short-account-ratio-contract-top-trader", "inst")]
    for c in COINS:
        for kind, ep, key in spec:
            try:
                p = dict(period="5m"); p["ccy" if key == "ccy" else "instId"] = c if key == "ccy" else f"{c}-USDT-SWAP"
                d = get(OKX + "rubik/stat/contracts/" + ep, params=p)["data"]
                if not d: continue
                t, r = d[0][0], float(d[0][1])
                src.ins(SQL_LS, [(int(t), "OKX", c, kind, "5m", share(r), r, f"OKX /rubik/stat/contracts/{ep}")]); n += 1
            except Exception as e: src.extra[f"ls_{c}_{kind}"] = repr(e)[:50]
            time.sleep(0.45)
    src.ok(ls_rows=n)

def okx_ws_thread(src):
    """WS wss://ws.okx.com/ws/v5/public (443): liquidation-orders(SWAP 全量) + 追踪币种 USDT-SWAP trades(大额)"""
    async def run():
        while True:
            try:
                insts = [f"{c}-USDT-SWAP" for c in COINS if f"{c}-USDT-SWAP" in OKX_META]
                async with websockets.connect("wss://ws.okx.com/ws/v5/public", ping_interval=20, max_size=2**24, open_timeout=15) as ws:
                    await ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "liquidation-orders", "instType": "SWAP"}] + [{"channel": "trades", "instId": i} for i in insts]}))
                    W.log("okx_ws", "已连接", len(insts), "trades +liq")
                    async for m in ws:
                        d = json.loads(m)
                        arg = d.get("arg", {}); ch = arg.get("channel")
                        if ch == "liquidation-orders" and "data" in d:
                            rows = []
                            for x in d["data"]: rows += okx_liq_rows(x["instId"], x.get("details", []), "OKX WS liquidation-orders")
                            src.ins(SQL_LIQ, rows)
                            src.extra["ws_liq_rows"] = src.extra.get("ws_liq_rows", 0) + len(rows)
                        elif ch == "trades" and "data" in d:
                            rows = []
                            for t in d["data"]:
                                inst = t["instId"]; usd = okx_usd(inst, float(t["sz"]), float(t["px"])); base = inst.split("-")[0]
                                if usd and usd >= big_th(base): rows.append(("OKX", f"{inst}:{t['tradeId']}", int(t["ts"]), base, float(t["px"]), float(t["sz"]), usd, t["side"], "OKX WS trades(单笔)"))
                            src.ins(SQL_BIG, rows)
                            src.ok()   # trades 流持续有数据, 作为连接存活信号
            except Exception as e: src.fail(e)
            await asyncio.sleep(3)
    asyncio.run(run())

# ===================== Gate =====================
GATE = "https://api.gateio.ws/api/v4/futures/usdt/"
GATE_MULT = {}
def gate_cycle(src):
    gate_load()
    tk = {x["contract"]: x for x in get(GATE + "tickers")}; ts = W.now_ms(); oi = []; fu = []
    for c in COINS:
        t = tk.get(f"{c}_USDT")
        if not t: continue
        mk = float(t["mark_price"]); coin_oi = float(t["total_size"]) * GATE_MULT[f"{c}_USDT"]
        oi.append((ts, "Gate", c, coin_oi * mk, coin_oi, mk, "Gate /futures/usdt/tickers(total_size*quanto_multiplier*mark)"))
        fu.append((ts, "Gate", c, float(t["funding_rate"]), 8.0, "Gate /futures/usdt/tickers(funding_rate; 周期以合约 funding_interval 为准, 默认 8h)"))
    src.ins(SQL_OI, oi); src.ins(SQL_FU, fu); n = 0
    for c in COINS:
        con = f"{c}_USDT"
        if con not in GATE_MULT: continue
        d = get(GATE + "liq_orders", params=dict(contract=con, limit=100)); rows = []
        for x in d:
            sz = float(x["size"]); px = float(x["fill_price"]); qty = abs(sz) * GATE_MULT[con]
            rows.append(("Gate", f"{con}:{x['time']}:{x['size']}:{x['fill_price']}", int(x["time"]) * 1000, c, con, "short" if sz < 0 else "long", px, qty, qty * px, "Gate /futures/usdt/liq_orders(size<0=空头被强平)", W.now_ms()))
        b = src.c.total_changes; src.ins(SQL_LIQ, rows); n += src.c.total_changes - b
        time.sleep(0.12)
    src.ok(oi_coins=len(oi), new_liq_rows=n)

def gate_load():
    if not GATE_MULT:
        for x in get(GATE + "contracts"): GATE_MULT[x["name"]] = float(x["quanto_multiplier"])
def gate_ls(src):
    gate_load(); n = 0
    for c in COINS:
        if f"{c}_USDT" not in GATE_MULT: continue
        d = get(GATE + "contract_stats", params=dict(contract=f"{c}_USDT", interval="5m", limit=2))
        if not d: continue
        x = max(d, key=lambda z: z["time"]); t = int(x["time"]) * 1000
        rows = []
        for kind, key in (("account", "lsr_account"), ("top_position", "top_lsr_size"), ("top_account", "top_lsr_account"), ("taker", "lsr_taker")):
            r = x.get(key)
            if r: rows.append((t, "Gate", c, kind, "5m", share(float(r)), float(r), f"Gate /futures/usdt/contract_stats({key})"))
        src.ins(SQL_LS, rows); n += len(rows); time.sleep(0.15)
    src.ok(ls_rows=n)

# ===================== Bitget =====================
BG = "https://api.bitget.com/api/v2/mix/market/"
def bitget_cycle(src):
    oi = []; fu = []; ts = W.now_ms()
    for c in COINS:
        sym = f"{c}USDT"
        try:
            t = get(BG + "ticker", params=dict(symbol=sym, productType="USDT-FUTURES"))["data"][0]
            f = get(BG + "current-fund-rate", params=dict(symbol=sym, productType="USDT-FUTURES"))["data"][0]
        except Exception as e: src.extra[f"{c}_err"] = repr(e)[:60]; continue
        mk = float(t["markPrice"]); hold = float(t["holdingAmount"])
        oi.append((ts, "Bitget", c, hold * mk, hold, mk, "Bitget /mix/market/ticker(holdingAmount*markPrice)"))
        fu.append((ts, "Bitget", c, float(f["fundingRate"]), float(f["fundingRateInterval"]), "Bitget /mix/market/current-fund-rate"))
        time.sleep(0.1)
    src.ins(SQL_OI, oi); src.ins(SQL_FU, fu); src.ok(oi_coins=len(oi))
def bitget_ls(src):
    n = 0
    for c in COINS:
        try: d = get(BG + "account-long-short", params=dict(symbol=f"{c}USDT", period="5m"))["data"]
        except Exception as e: src.extra[f"ls_{c}"] = repr(e)[:50]; continue
        if not d: continue
        x = max(d, key=lambda z: int(z["ts"]))
        src.ins(SQL_LS, [(int(x["ts"]), "Bitget", c, "account", "5m", float(x["longAccountRatio"]), float(x["longShortAccountRatio"]), "Bitget /mix/market/account-long-short")]); n += 1
        time.sleep(0.4)
    src.ok(ls_rows=n)

# ===================== MEXC =====================
MX = "https://contract.mexc.com/api/v1/contract/"
MX_META = {}
def mexc_cycle(src):
    if not MX_META:
        for x in get(MX + "detail")["data"]:
            if x["quoteCoin"] == "USDT": MX_META[x["symbol"]] = (float(x["contractSize"]), x.get("collectCycle"))
    d = {x["symbol"]: x for x in get(MX + "ticker")["data"]}; ts = W.now_ms(); oi = []; fu = []
    for c in COINS:
        s = f"{c}_USDT"; x = d.get(s)
        if not x or s not in MX_META: continue
        cs, cyc = MX_META[s]; px = float(x["fairPrice"]); coin_oi = float(x["holdVol"]) * cs
        oi.append((ts, "MEXC", c, coin_oi * px, coin_oi, px, "MEXC /contract/ticker(holdVol*contractSize*fairPrice)"))
        try:
            f = get(MX + f"funding_rate/{s}")["data"]
            fu.append((ts, "MEXC", c, float(f["fundingRate"]), float(f["collectCycle"]), "MEXC /contract/funding_rate(fundingRate, collectCycle)"))
        except Exception as e: src.extra[f"fund_{c}_err"] = repr(e)[:50]
        time.sleep(0.1)
    src.ins(SQL_OI, oi); src.ins(SQL_FU, fu); src.ok(oi_coins=len(oi), funding=len(fu))

# ===================== Deribit =====================
DB = "https://www.deribit.com/api/v2/public/"
D_LAST = {}
def deribit_trades(src):
    liq_n = big_n = 0
    for cur in ("BTC", "ETH", "USDC"):
        start = D_LAST.get(cur) or W.now_ms() - 10 * 60_000
        while True:
            r = get(DB + "get_last_trades_by_currency_and_time", params=dict(currency=cur, kind="future", start_timestamp=start, end_timestamp=W.now_ms(), count=1000, sorting="asc"))["result"]
            tr = r["trades"]
            if not tr: break
            liq_rows = []; big_rows = []
            for t in tr:
                name = t["instrument_name"]; base = name.split("-")[0].split("_")[0]; lin = "_USDC" in name or "_USDT" in name
                usd = t["amount"] * t["price"] if lin else t["amount"]
                if t.get("liquidation"):
                    lq = t["liquidation"]; d = t["direction"]
                    sides = set()
                    if "T" in lq: sides.add("long" if d == "sell" else "short")       # taker 被强平: 其方向 sell -> 平多
                    if "M" in lq: sides.add("short" if d == "sell" else "long")       # maker 被强平: 与 taker 方向相反
                    for sd in sides:
                        liq_rows.append(("Deribit", f"{t['trade_id']}:{sd}", t["timestamp"], base, name, sd, t["price"], t["amount"] if lin else t["amount"] / t["price"], usd, "Deribit /get_last_trades_by_currency_and_time(liquidation 字段 M/T)", W.now_ms()))
                if base in COINS and usd >= big_th(base):
                    big_rows.append(("Deribit", t["trade_id"], t["timestamp"], base, t["price"], t["amount"] if lin else t["amount"] / t["price"], usd, t["direction"], "Deribit trades(taker 方向)"))
            src.ins(SQL_LIQ, liq_rows); src.ins(SQL_BIG, big_rows); liq_n += len(liq_rows); big_n += len(big_rows)
            D_LAST[cur] = tr[-1]["timestamp"] + 1; start = D_LAST[cur]
            if not r.get("has_more"): break
        D_LAST.setdefault(cur, W.now_ms())
    src.ok(liq_rows_seen=liq_n, big_rows_seen=big_n)

def deribit_market(src):
    ts = W.now_ms(); oi = []; fu = []
    for c in ("BTC", "ETH"):
        d = get(DB + "get_book_summary_by_currency", params=dict(currency=c, kind="future"))["result"]
        tot = sum(x["open_interest"] for x in d)   # 反向合约, open_interest 单位为 USD
        px = next((x["estimated_delivery_price"] for x in d if "PERPETUAL" in x["instrument_name"]), None)
        oi.append((ts, "Deribit", c, float(tot), float(tot) / px if px else None, px, "Deribit get_book_summary_by_currency(kind=future, 反向合约 OI 单位 USD, 含所有到期)"))
        t = get(DB + "ticker", params=dict(instrument_name=f"{c}-PERPETUAL"))["result"]
        fu.append((ts, "Deribit", c, float(t["funding_8h"]), 8.0, "Deribit /ticker(funding_8h, PERPETUAL)"))
    src.ins(SQL_OI, oi); src.ins(SQL_FU, fu); src.ok()

# ===================== dYdX v4 (market-level only; 逐地址接口 GEOBLOCKED) =====================
DY = "https://indexer.dydx.trade/v4/"
def dydx_cycle(src):
    ts = W.now_ms(); oi = []; fu = []
    m = get(DY + "perpetualMarkets")["markets"]
    for c in COINS:
        x = m.get(f"{c}-USD")
        if not x or x.get("status") != "ACTIVE": continue
        px = float(x["oraclePrice"]); q = float(x["openInterest"])
        oi.append((ts, "dYdX", c, q * px, q, px, "dYdX indexer /perpetualMarkets(openInterest*oraclePrice)"))
        fu.append((ts, "dYdX", c, float(x["nextFundingRate"]), 1.0, "dYdX indexer /perpetualMarkets(nextFundingRate, 每小时)"))
    src.ins(SQL_OI, oi); src.ins(SQL_FU, fu); n = 0
    for c in COINS:
        t = f"{c}-USD"
        if t not in m: continue
        d = get(DY + f"trades/perpetualMarket/{t}", params=dict(limit=100))["trades"]; rows = []
        for x in d:
            if x.get("type") != "LIQUIDATED": continue
            px = float(x["price"]); sz = float(x["size"]); tsx = int(time.mktime(time.strptime(x["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))) * 1000 - time.timezone * 1000
            tsx += int(x["createdAt"][20:23] or 0)
            rows.append(("dYdX", x["id"], tsx, c, t, "long" if x["side"] == "SELL" else "short", px, sz, px * sz, "dYdX indexer trades(type=LIQUIDATED, 方向按 taker 推断)", W.now_ms()))
        b = src.c.total_changes; src.ins(SQL_LIQ, rows); n += src.c.total_changes - b
        time.sleep(0.2)
    src.ok(oi_coins=len(oi), new_liq_rows=n)

def main():
    W.winit()
    s_okx = Src("okx_rest", 180); okx_load_meta(s_okx)
    jobs = [
        ("okx_rest_liq", 30, okx_rest_liq, 120), ("okx_rest_market", 60, okx_rest_market, 240), ("okx_rest_ls", 300, okx_rest_ls, 900),
        ("gate", 30, gate_cycle, 120), ("gate_ls", 300, gate_ls, 900),
        ("bitget", 60, bitget_cycle, 240), ("bitget_ls", 300, bitget_ls, 900),
        ("mexc", 60, mexc_cycle, 240), ("deribit_trades", 10, deribit_trades, 60), ("deribit_market", 60, deribit_market, 240),
        ("dydx", 45, dydx_cycle, 240),
    ]
    ths = []
    for name, iv, fn, st in jobs:
        s = Src(name, st); t = threading.Thread(target=W.guard, args=(name, loop, s, iv, fn), daemon=True); t.start(); ths.append(t); time.sleep(0.3)
    sw = Src("okx_ws", 60); t = threading.Thread(target=W.guard, args=("okx_ws", okx_ws_thread, sw), daemon=True); t.start()
    def meta_refresh():
        while True:
            time.sleep(3600)
            try: okx_load_meta(s_okx)
            except Exception as e: W.log("okx_meta", repr(e)[:100])
    threading.Thread(target=meta_refresh, daemon=True).start()
    while True: time.sleep(3600)

if __name__ == "__main__": main()
