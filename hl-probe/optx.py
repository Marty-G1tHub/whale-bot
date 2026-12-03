"""加密期权分析(Deribit + OKX): 净权利金榜 / 大宗流 / OI 分布 + Max Pain + P/C / 与 HL 大户成本-清算价叠加。只读 SQLite。"""
import datetime as dt
import compute, db
import wcommon as WC
MAIN_POS_MAX_AGE_MS = 3 * 3600_000   # 与 wmetrics.MAX_POS_AGE_MS 一致; 2026-10-29 起主市场持仓改读 whale.db m_pos_now(hlmain), 不再用 main_collector 的 pos_main

def _main_pos(coin=None):
    w = WC.wconn(ro=True)
    try:
        lim = db.now_ms() - MAIN_POS_MAX_AGE_MS
        if coin is None: return [r[0] for r in w.execute("SELECT DISTINCT coin FROM m_pos_now WHERE ts>?", (lim,))], w.execute("SELECT COUNT(DISTINCT addr), COUNT(*) FROM m_pos_now WHERE ts>?", (lim,)).fetchone()
        return w.execute("SELECT szi,entry,pv,liq FROM m_pos_now WHERE coin=? AND ts>?", (coin, lim)).fetchall()
    finally: w.close()

W = compute.WINDOWS
EX = ("Deribit", "OKX")
HL_ALIAS = {"XAU": "xyz:GOLD"}          # OKX XAU 期权 <-> HL HIP-3 xyz:GOLD (价格同为金价)

def _ex(exch):
    if exch in EX: return " AND exch=?", [exch]
    return "", []

def _expiry_ts(code):
    try: return int(dt.datetime.strptime(code, "%d%b%y").replace(hour=8, tzinfo=dt.timezone.utc).timestamp() * 1000)
    except Exception: return 0

def _spot(c, ccy, exch="all"):
    ex, a = _ex(exch)
    r = c.execute("SELECT idx_px FROM opt_trades WHERE ccy=? AND idx_px>0" + ex + " ORDER BY ts DESC LIMIT 1", [ccy] + a).fetchone()
    if r: return r[0]
    r = c.execute("SELECT und_px FROM opt_oi WHERE ccy=? AND und_px>0" + ex + " ORDER BY ts DESC LIMIT 1", [ccy] + a).fetchone()
    return r[0] if r else None

def meta():
    c = compute.ro(); now = db.now_ms()
    last = {r[0]: r[1] for r in c.execute("SELECT exch, MAX(ts) FROM opt_oi GROUP BY exch")}
    oi = c.execute("SELECT ccy, exch, SUM(oi_usd) u FROM opt_oi o WHERE ts=(SELECT MAX(ts) FROM opt_oi WHERE exch=o.exch AND ccy=o.ccy) GROUP BY ccy, exch").fetchall()
    und = {}
    for r in oi:
        d = und.setdefault(r["ccy"], dict(ccy=r["ccy"], oi_usd=0, exch=[])); d["oi_usd"] += r["u"] or 0; d["exch"].append(r["exch"])
    mcoins, pm = _main_pos()
    hl = set(mcoins) | {r[0] for r in c.execute("SELECT DISTINCT coin FROM pos_now")}
    for k, d in und.items():
        d["hl"] = (k in hl) or (HL_ALIAS.get(k) in hl); d["spot"] = _spot(c, k)
    cov = []
    for r in c.execute("SELECT exch, MIN(ts), MAX(ts), COUNT(*) FROM opt_trades GROUP BY exch"):
        cov.append(dict(exch=r[0], first=r[1], last=r[2], n=r[3], oi_ts=last.get(r[0])))
    return dict(now=now, underlyings=sorted(und.values(), key=lambda x: -x["oi_usd"]), sources=cov, pos_main_addrs=pm[0], pos_main_n=pm[1])

AGG = """SUM(CASE WHEN kind='C' AND direction='buy' THEN premium_usd ELSE 0 END) cb, SUM(CASE WHEN kind='C' AND direction='sell' THEN premium_usd ELSE 0 END) cs,
 SUM(CASE WHEN kind='P' AND direction='buy' THEN premium_usd ELSE 0 END) pb, SUM(CASE WHEN kind='P' AND direction='sell' THEN premium_usd ELSE 0 END) ps,
 SUM(premium_usd) gross, SUM(amount) vol, SUM(CASE WHEN kind='C' THEN amount ELSE 0 END) cvol, SUM(CASE WHEN kind='P' THEN amount ELSE 0 END) pvol, COUNT(*) n"""

def _row(r, **kw):
    cb, cs, pb, ps = r["cb"] or 0, r["cs"] or 0, r["pb"] or 0, r["ps"] or 0
    return dict(**kw, call_net=cb - cs, put_net=pb - ps, net=(cb - cs) + (pb - ps), call_buy=cb, call_sell=cs, put_buy=pb, put_sell=ps,
                call_prem=cb + cs, put_prem=pb + ps, gross=r["gross"] or 0, vol=r["vol"] or 0, cvol=r["cvol"] or 0, pvol=r["pvol"] or 0, n=r["n"], bias=(cb + ps) - (pb + cs))

def rank(window="1h", exch="all", top=12):
    """净权利金 = 主动买入权利金 − 主动卖出权利金(taker 视角). 按标的 / 按合约 双端榜(净流入在前、净流出在后)."""
    c = compute.ro(); since = db.now_ms() - W.get(window, W["1h"]); ex, a = _ex(exch)
    by_und = [_row(r, ccy=r["ccy"]) for r in c.execute(f"SELECT ccy, {AGG} FROM opt_trades WHERE ts>?{ex} GROUP BY ccy", [since] + a)]
    by_ct = []
    for r in c.execute(f"SELECT instrument, exch, ccy, MAX(kind) kind, MAX(strike) strike, MAX(expiry) expiry, {AGG} FROM opt_trades WHERE ts>?{ex} GROUP BY instrument, exch", [since] + a):
        by_ct.append(_row(r, instrument=r["instrument"], exch=r["exch"], ccy=r["ccy"], kind=r["kind"], strike=r["strike"], expiry=r["expiry"]))
    def split(rows):
        pos = sorted([x for x in rows if x["net"] > 0], key=lambda x: -x["net"])[:top]
        neg = sorted([x for x in rows if x["net"] < 0], key=lambda x: x["net"])[:top]
        return dict(inflow=pos, outflow=neg)
    tot = _row(c.execute(f"SELECT {AGG} FROM opt_trades WHERE ts>?{ex}", [since] + a).fetchone(), x=1)
    return dict(window=window, exch=exch, since=since, total=tot, und=split(by_und), contract=split(by_ct), und_all=sorted(by_und, key=lambda x: -x["gross"]))

def blocks(window="1d", min_usd=50000, exch="all", limit=60, ccy=None):
    """大额/大宗流: 单笔权利金 >= 阈值, 或 Deribit 官方标记的 block trade(blk&1). direction 为主动方."""
    c = compute.ro(); since = db.now_ms() - W.get(window, W["1d"]); ex, a = _ex(exch)
    cc, ca = (" AND ccy=?", [ccy]) if ccy and ccy != "all" else ("", [])
    rows = c.execute(f"SELECT ts,exch,ccy,instrument,kind,direction,price_usd,amount,premium_usd,strike,expiry,iv,idx_px,blk FROM opt_trades WHERE ts>?{ex}{cc} AND (premium_usd>=? OR blk&1) ORDER BY ts DESC LIMIT ?",
                     [since] + a + ca + [min_usd, limit]).fetchall()
    return dict(window=window, min_usd=min_usd, rows=[dict(r) for r in rows])

def _pain(oi_rows):
    ks = sorted({r["strike"] for r in oi_rows})
    if not ks: return None
    best = None
    for s in ks:
        p = sum(r["oi_und"] * (max(s - r["strike"], 0) if r["kind"] == "C" else max(r["strike"] - s, 0)) for r in oi_rows)
        if best is None or p < best[1]: best = (s, p)
    return best[0]

def _latest_oi(c, ccy, exch):
    ex, a = _ex(exch); out = []
    for e in (EX if exch not in EX else (exch,)):
        t = c.execute("SELECT MAX(ts) FROM opt_oi WHERE exch=? AND ccy=?", (e, ccy)).fetchone()[0]
        if t: out += c.execute("SELECT * FROM opt_oi WHERE exch=? AND ccy=? AND ts=?", (e, ccy, t)).fetchall()
    return out

def oi_view(ccy="BTC", exch="all", expiry=None, window="1d"):
    c = compute.ro(); rows = _latest_oi(c, ccy, exch); spot = _spot(c, ccy, exch); now = db.now_ms()
    by_exp = {}
    for r in rows: by_exp.setdefault(r["expiry"], []).append(r)
    exps = []
    for e, rr in by_exp.items():
        cu = sum(x["oi_und"] for x in rr if x["kind"] == "C"); pu = sum(x["oi_und"] for x in rr if x["kind"] == "P")
        exps.append(dict(expiry=e, ts=_expiry_ts(e), dte=(_expiry_ts(e) - now) / 86400_000, oi_usd=sum(x["oi_usd"] or 0 for x in rr),
                         call_usd=sum(x["oi_usd"] or 0 for x in rr if x["kind"] == "C"), put_usd=sum(x["oi_usd"] or 0 for x in rr if x["kind"] == "P"),
                         call_u=cu, put_u=pu, pc=(pu / cu if cu else None), max_pain=_pain(rr)))
    exps.sort(key=lambda x: x["ts"])
    live = [x for x in exps if x["dte"] > -0.5]
    if expiry in (None, "", "default"):
        cand = [x for x in live if x["dte"] <= 45] or live
        expiry = max(cand, key=lambda x: x["oi_usd"])["expiry"] if cand else "all"
    sel = rows if expiry == "all" else by_exp.get(expiry, [])
    st = {}
    for r in sel:
        d = st.setdefault(r["strike"], dict(strike=r["strike"], call_usd=0, put_usd=0, call_u=0, put_u=0))
        k = "call" if r["kind"] == "C" else "put"; d[k + "_usd"] += r["oi_usd"] or 0; d[k + "_u"] += r["oi_und"]
    cu = sum(x["oi_und"] for x in sel if x["kind"] == "C"); pu = sum(x["oi_und"] for x in sel if x["kind"] == "P")
    cusd = sum(x["oi_usd"] or 0 for x in sel if x["kind"] == "C"); pusd = sum(x["oi_usd"] or 0 for x in sel if x["kind"] == "P")
    # 成交 P/C (窗口内, taker 成交量 & 权利金)
    ex, a = _ex(exch); since = now - W.get(window, W["1d"])
    v = c.execute(f"SELECT {AGG} FROM opt_trades WHERE ccy=? AND ts>?{ex}" + ("" if expiry == "all" else " AND expiry=?"), [ccy, since] + a + ([] if expiry == "all" else [expiry])).fetchone()
    oi_ts = max((r["ts"] for r in rows), default=None)
    return dict(ccy=ccy, exch=exch, expiry=expiry, spot=spot, oi_ts=oi_ts, expiries=exps, strikes=sorted(st.values(), key=lambda x: x["strike"]),
                max_pain=None if expiry == "all" else _pain(sel), pc_oi=(pu / cu if cu else None), pc_oi_usd=(pusd / cusd if cusd else None),
                call_u=cu, put_u=pu, call_usd=cusd, put_usd=pusd,
                pc_vol=(v["pvol"] / v["cvol"] if v["cvol"] else None), pc_prem=((v["pb"] + v["ps"]) / (v["cb"] + v["cs"]) if (v["cb"] or 0) + (v["cs"] or 0) else None), vol_window=window)

def overlay(ccy="BTC", exch="all", expiry=None):
    """同一价格轴: 期权各行权价 OI + HL 大户(采样)持仓 开仓均价 / 清算价分布."""
    o = oi_view(ccy, exch, expiry); spot = o["spot"]; c = compute.ro()
    hl_coin = HL_ALIAS.get(ccy, ccy)
    rows = _main_pos(hl_coin) if not hl_coin.startswith("xyz:") else \
           c.execute("SELECT szi,entry,pv,liq FROM pos_now WHERE coin=?", (hl_coin,)).fetchall()
    out = dict(opt=o, hl_coin=hl_coin, n_pos=len(rows), available=bool(rows and spot), source=("whale.db m_pos_now(hlmain 主市场, 3h 内刷新)" if not hl_coin.startswith("xyz:") else "pos_now(xyz 采集器)"))
    if not (rows and spot): return out
    lo, hi = spot * 0.6, spot * 1.4; nb = 56; w = (hi - lo) / nb
    def bk(p): return int((p - lo) / w) if lo <= p < hi else None
    H = {k: [0.0] * nb for k in ("long_entry", "short_entry", "long_liq", "short_liq")}
    agg = {"long": [0.0, 0.0, 0.0, 0.0], "short": [0.0, 0.0, 0.0, 0.0]}   # pv, pv*entry, pv_liq, pv_liq*liq
    for r in rows:
        side = "long" if r["szi"] > 0 else "short"
        b = bk(r["entry"])
        if b is not None: H[side + "_entry"][b] += r["pv"]
        agg[side][0] += r["pv"]; agg[side][1] += r["pv"] * r["entry"]
        if r["liq"] and abs(r["liq"] - spot) / spot <= compute.MAX_LIQ_DIST:
            b = bk(r["liq"])
            if b is not None: H[side + "_liq"][b] += r["pv"]
            agg[side][2] += r["pv"]; agg[side][3] += r["pv"] * r["liq"]
    avg = {s: dict(pv=v[0], entry=(v[1] / v[0] if v[0] else None), liq=(v[3] / v[2] if v[2] else None)) for s, v in agg.items()}
    out.update(lo=lo, hi=hi, nb=nb, w=w, hist=H, avg=avg)
    return out
