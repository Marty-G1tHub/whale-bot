"""指标计算: 主视图 / 价位筹码 / 调仓足迹 / 覆盖率 / 期权净权利金。全部基于 SQLite 中的真实采集数据。"""
import sqlite3, time, collections
import db

BANDS = (5, 10, 15, 20)
WINDOWS = {"15m": 15 * 60_000, "1h": 3600_000, "4h": 4 * 3600_000, "1d": 24 * 3600_000}
MAX_LIQ_DIST = 0.60   # 清算价距现价 >60% 视为远端/无意义(全仓对冲时 API 会给出离谱值), 计入"清算价未知/远端"

def ro():
    c = sqlite3.connect(f"file:{db.DB}?mode=ro", uri=True, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row; return c

def marks(c):
    out = {}
    for r in c.execute("SELECT coin, mark, oracle, oi_coin, MAX(ts) ts FROM marks WHERE ts>? GROUP BY coin", (db.now_ms() - 3600_000,)):
        out[r["coin"]] = dict(mark=r["mark"], oracle=r["oracle"], oi_coin=r["oi_coin"], oi_usd=r["oi_coin"] * r["mark"], ts=r["ts"])
    return out

def coins(c):
    m = marks(c)
    return sorted(m.items(), key=lambda kv: -kv[1]["oi_usd"])

def valid_liq(side, liq, mark):
    if liq is None or liq <= 0: return False
    if side == "long": return liq < mark and (mark - liq) / mark <= MAX_LIQ_DIST
    return liq > mark and (liq - mark) / mark <= MAX_LIQ_DIST

def load_positions(c, coin, mk):
    rows = c.execute("SELECT addr,szi,entry,liq,lev_type,lev,ts FROM pos_now WHERE coin=?", (coin,)).fetchall()
    L, S = [], []
    for r in rows:
        side = "long" if r["szi"] > 0 else "short"
        pv = abs(r["szi"]) * mk
        d = dict(addr=r["addr"], side=side, szi=r["szi"], pv=pv, entry=r["entry"], liq=r["liq"], lev_type=r["lev_type"], lev=r["lev"],
                 upnl=r["szi"] * (mk - r["entry"]), age=r["ts"])
        d["liq_ok"] = valid_liq(side, r["liq"], mk)
        (L if side == "long" else S).append(d)
    L.sort(key=lambda x: -x["pv"]); S.sort(key=lambda x: -x["pv"])
    return L, S

def flows(c, coin, side, nth_pv, now, topset):
    """净加减仓: 事件=相邻两次快照间某地址该方向持仓变化, 计入 max(|新|,|旧|)*标记价 >= 第N名持仓额 的地址"""
    out = {}
    first = c.execute("SELECT MIN(ts) FROM pos_hist WHERE coin=?", (coin,)).fetchone()[0]
    obs = c.execute("SELECT MIN(last_poll) FROM addrs WHERE last_poll>0").fetchone()[0]
    for name, w in WINDOWS.items():
        rows = c.execute("SELECT addr,szi,prev_szi,mark FROM pos_hist WHERE coin=? AND ts>? AND prev_ts>0", (coin, now - w)).fetchall()
        net, members, adds, reds = 0.0, set(), 0.0, 0.0
        for r in rows:
            f = (lambda x: max(x, 0.0)) if side == "long" else (lambda x: max(-x, 0.0))
            d = f(r["szi"]) - f(r["prev_szi"])
            if abs(d) < 1e-12: continue
            m = r["mark"] or 0
            if max(abs(r["szi"]), abs(r["prev_szi"])) * m < nth_pv and r["addr"] not in topset: continue
            usd = d * m; net += usd; members.add(r["addr"])
            if usd > 0: adds += usd
            else: reds += -usd
        out[name] = dict(net_usd=net, add_usd=adds, reduce_usd=reds, members=len(members), span_ok=bool(obs and now - obs >= w))
    return out

def side_summary(pos, mk, n, oi_usd, c, coin, now):
    top = pos[:n]
    pv = sum(p["pv"] for p in top)
    s = dict(n=len(top), total_in_sample=len(pos), pv=pv, share_oi=(pv / (oi_usd / 2) if oi_usd else None))
    if not top: return s, top
    s["upnl"] = sum(p["upnl"] for p in top)
    s["upnl_pct"] = s["upnl"] / pv * 100 if pv else 0
    s["avg_entry"] = sum(p["pv"] * p["entry"] for p in top) / pv
    s["avg_entry_dist"] = (s["avg_entry"] - mk) / mk * 100
    ok = [p for p in top if p["liq_ok"]]
    bad = [p for p in top if not p["liq_ok"]]
    s["liq_unknown_n"] = len(bad); s["liq_unknown_pv"] = sum(p["pv"] for p in bad)
    if ok:
        pvo = sum(p["pv"] for p in ok)
        s["avg_liq"] = sum(p["pv"] * p["liq"] for p in ok) / pvo
        s["avg_liq_dist"] = (s["avg_liq"] - mk) / mk * 100
        nr = min(ok, key=lambda p: abs(p["liq"] - mk))
        s["nearest_liq"] = dict(px=nr["liq"], dist=(nr["liq"] - mk) / mk * 100, pv=nr["pv"], addr=nr["addr"])
    sd = top[0]["side"]
    s["bands"] = {}
    for b in BANDS:
        sel = [p for p in ok if abs(p["liq"] - mk) / mk * 100 <= b]
        s["bands"][str(b)] = dict(n=len(sel), pv=sum(p["pv"] for p in sel))
    nth = top[-1]["pv"] if len(top) >= n else 0
    s["flows"] = flows(c, coin, sd, nth, now, {p["addr"] for p in top})
    return s, top

def main_view(coin, n=50):
    c = ro(); now = db.now_ms(); m = marks(c)
    if coin not in m: return {"error": "coin not found"}
    mk = m[coin]["mark"]; oi = m[coin]["oi_usd"]
    L, S = load_positions(c, coin, mk)
    ls, lt = side_summary(L, mk, n, oi, c, coin, now); ss, st = side_summary(S, mk, n, oi, c, coin, now)
    def rows(top):
        return [dict(addr=p["addr"], pv=p["pv"], entry=p["entry"], dist=(p["entry"] - mk) / mk * 100, upnl=p["upnl"],
                     pnl_pct=p["upnl"] / p["pv"] * 100 if p["pv"] else 0, liq=p["liq"] if p["liq_ok"] else None,
                     liq_dist=((p["liq"] - mk) / mk * 100) if p["liq_ok"] else None, lev=p["lev"], lev_type=p["lev_type"]) for p in top[:200]]
    tot_pv = sum(p["pv"] for p in L) + sum(p["pv"] for p in S)
    cov = dict(long=sum(p["pv"] for p in L) / (oi / 2) if oi else None, short=sum(p["pv"] for p in S) / (oi / 2) if oi else None,
               total=(sum(p["pv"] for p in L) + sum(p["pv"] for p in S)) / oi if oi else None)
    n_pool = c.execute("SELECT COUNT(*) FROM addrs").fetchone()[0]; n_pol = c.execute("SELECT COUNT(*) FROM addrs WHERE last_poll>0").fetchone()[0]
    first_poll = c.execute("SELECT MIN(last_poll) FROM addrs WHERE last_poll>0").fetchone()[0]
    return dict(coin=coin, mark=mk, oracle=m[coin]["oracle"], oi_usd=oi, n=n, ts=now, long=ls, short=ss,
                all_long_pv=sum(p["pv"] for p in L), all_short_pv=sum(p["pv"] for p in S), n_long_all=len(L), n_short_all=len(S),
                long_rows=rows(lt), short_rows=rows(st), sample_cov=cov, n_pool=n_pool, n_polled=n_pol,
                observed_for_s=(now - first_poll) / 1000 if first_poll else 0)

def cluster(bins, width, gap_bins=2):
    """相邻筹码桶(间隔<=gap_bins 个桶宽)合并为簇"""
    ks = sorted(bins)
    out, cur = [], None
    for k in ks:
        b = bins[k]
        if cur and k - cur["last"] <= gap_bins:
            cur["bins"].append((k, b)); cur["last"] = k
        else:
            if cur: out.append(cur)
            cur = dict(bins=[(k, b)], last=k)
    if cur: out.append(cur)
    res = []
    for cl in out:
        pv = sum(b["pv"] for _, b in cl["bins"])
        px = sum(b["pv"] * b["px"] for _, b in cl["bins"]) / pv
        res.append(dict(px=px, lo=min(b["px"] for _, b in cl["bins"]), hi=max(b["px"] for _, b in cl["bins"]), pv=pv,
                        n=sum(b["n"] for _, b in cl["bins"]), upnl=sum(b["upnl"] for _, b in cl["bins"]),
                        near=min([b["near"] for _, b in cl["bins"] if b.get("near") is not None], default=None)))
    res.sort(key=lambda r: -r["pv"]); return res

def chips(coin, n=200):
    c = ro(); m = marks(c)
    if coin not in m: return {"error": "coin not found"}
    mk = m[coin]["mark"]; w = mk * 0.005
    L, S = load_positions(c, coin, mk)
    out = dict(coin=coin, mark=mk, width=w, ts=db.now_ms())
    for name, pos in (("long", L), ("short", S)):
        top = pos[:n]; bins = {}; liq = {}
        tot = sum(p["pv"] for p in top) or 1
        for p in top:
            k = round(p["entry"] / w)
            b = bins.setdefault(k, dict(px=k * w, pv=0.0, n=0, upnl=0.0, near=None)); b["pv"] += p["pv"]; b["n"] += 1; b["upnl"] += p["upnl"]
            if p["liq_ok"]:
                dd = abs(p["liq"] - mk) / mk * 100; b["near"] = dd if b["near"] is None else min(b["near"], dd)
            if p["liq_ok"]:
                k2 = round(p["liq"] / w); lb = liq.setdefault(k2, dict(px=k2 * w, pv=0.0, n=0)); lb["pv"] += p["pv"]; lb["n"] += 1
        cl = cluster(bins, w)
        for r in cl: r["share"] = r["pv"] / tot * 100; r["dist"] = (r["px"] - mk) / mk * 100
        out[name] = dict(bins=sorted(bins.values(), key=lambda b: b["px"]), liq_bins=sorted(liq.values(), key=lambda b: b["px"]),
                         clusters=cl[:8], total=tot, n=len(top))
    return out

def footprint(coin, hours=24):
    c = ro(); m = marks(c)
    if coin not in m: return {"error": "coin not found"}
    mk = m[coin]["mark"]; w = mk * 0.001; now = db.now_ms()
    ev = c.execute("SELECT ts,addr,szi,prev_szi,mark,prev_ts FROM pos_hist WHERE coin=? AND ts>? AND prev_ts>0", (coin, now - hours * 3600_000)).fetchall()
    bins = {}; n_fill_px = 0
    for e in ev:
        # 价格: 该地址在两次快照之间的成交均价, 无成交记录则回退到事件时标记价
        f = c.execute("SELECT SUM(px*sz)/SUM(sz) FROM fills WHERE coin=? AND ts>? AND ts<=? AND (buyer=? OR seller=?)",
                      (coin, e["prev_ts"], e["ts"], e["addr"], e["addr"])).fetchone()[0]
        px = f if f else e["mark"]; n_fill_px += 1 if f else 0
        if not px: continue
        k = round(px / w); b = bins.setdefault(k, dict(px=k * w, long_add=0.0, long_red=0.0, short_add=0.0, short_red=0.0, n=0))
        for side, fn in (("long", lambda x: max(x, 0.0)), ("short", lambda x: max(-x, 0.0))):
            d = fn(e["szi"]) - fn(e["prev_szi"])
            if abs(d) < 1e-12: continue
            usd = abs(d) * px
            b[f"{side}_{'add' if d > 0 else 'red'}"] += usd; b["n"] += 1
    tot = {k: sum(b[k] for b in bins.values()) for k in ("long_add", "long_red", "short_add", "short_red")}
    first = c.execute("SELECT MIN(last_poll) FROM addrs WHERE last_poll>0").fetchone()[0]
    return dict(coin=coin, mark=mk, width=w, hours=hours, events=len(ev), events_with_fill_px=n_fill_px, totals=tot,
                bins=sorted(bins.values(), key=lambda b: b["px"]), observed_for_s=(now - first) / 1000 if first else 0)

def coverage(coin_list=("xyz:GOLD", "xyz:XYZ100")):
    c = ro(); out = {}
    for coin in coin_list:
        rows = c.execute("SELECT ts,long_usd,short_usd,oi_usd,n_long,n_short,n_polled,n_pool,n_holders FROM cov WHERE coin=? ORDER BY ts", (coin,)).fetchall()
        out[coin] = [dict(ts=r["ts"], long=r["long_usd"] / (r["oi_usd"] / 2), short=r["short_usd"] / (r["oi_usd"] / 2), total=(r["long_usd"] + r["short_usd"]) / r["oi_usd"], n_long=r["n_long"], n_short=r["n_short"],
                          n_polled=r["n_polled"], n_pool=r["n_pool"], n_holders=r["n_holders"]) for r in rows if r["oi_usd"]]
    return out

def options(window_h=24, ccy_filter=None):
    c = ro(); now = db.now_ms()
    rows = c.execute("SELECT ts,ccy,instrument,kind,direction,premium_usd,strike,expiry,amount FROM opt_trades WHERE ts>?", (now - window_h * 3600_000,)).fetchall()
    und = collections.defaultdict(lambda: dict(call_buy=0.0, call_sell=0.0, put_buy=0.0, put_sell=0.0, n=0))
    inst = collections.defaultdict(lambda: dict(net=0.0, gross=0.0, n=0, kind=None, strike=None, expiry=None))
    for r in rows:
        u = r["instrument"].split("-")[0].split("_")[0]
        k = ("call" if r["kind"] == "C" else "put") + "_" + r["direction"]
        und[u][k] += r["premium_usd"]; und[u]["n"] += 1
        sgn = (1 if r["direction"] == "buy" else -1) * (1 if r["kind"] == "C" else -1)   # 看涨买/看跌卖=偏多
        i = inst[r["instrument"]]; i["net"] += sgn * r["premium_usd"]; i["gross"] += r["premium_usd"]; i["n"] += 1
        i["kind"] = r["kind"]; i["strike"] = r["strike"]; i["expiry"] = r["expiry"]
    ul = []
    for u, v in und.items():
        bull = v["call_buy"] + v["put_sell"]; bear = v["put_buy"] + v["call_sell"]
        ul.append(dict(und=u, bull=bull, bear=bear, net=bull - bear, **v))
    ul.sort(key=lambda x: -abs(x["net"]))
    il = [dict(instrument=k, **v) for k, v in inst.items()]
    bull = sorted([x for x in il if x["net"] > 0], key=lambda x: -x["net"])[:12]
    bear = sorted([x for x in il if x["net"] < 0], key=lambda x: x["net"])[:12]
    first = c.execute("SELECT MIN(ts), MAX(ts), COUNT(*) FROM opt_trades").fetchone()
    return dict(window_h=window_h, n_trades=len(rows), underlyings=ul, bull=bull, bear=bear,
                data_from=first[0], data_to=first[1], total_rows=first[2])
