"""加密主市场(BTC/ETH/SOL/HYPE) 的 compute.py 对应实现: 只读 whale.db (m_pos_now / m_pos_hist / m_marks / m_cov / m_state).
输出结构与 compute.main_view / load_positions / chips 完全一致, 供 alerts.py 复用同一套告警与卡片.
规则: 不补值; 清算价缺失/无效(方向矛盾或距现价>60%) 一律 liq_ok=False(不计入清算统计, 不用 0); 持仓 3h 未刷新不计入; 覆盖率/标记价过期由调用方按 age 判断."""
import sqlite3, time
import compute

WDB = "/workspace/hl-probe/data/whale.db"
WINDOWS = compute.WINDOWS
MAX_POS_AGE_MS = 3 * 3600_000
CRYPTO_DEFAULT = ["BTC", "ETH", "HYPE", "ZEC"]

def now_ms(): return int(time.time() * 1000)
def ro():
    c = sqlite3.connect(f"file:{WDB}?mode=ro", uri=True, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row; return c

def is_crypto(coin): return ":" not in coin

def marks(c, coins=CRYPTO_DEFAULT):
    out = {}
    for coin in coins:
        r = c.execute("SELECT mark, oracle, oi_coin, ts FROM m_marks WHERE coin=? ORDER BY ts DESC LIMIT 1", (coin,)).fetchone()
        if r and r["mark"]: out[coin] = dict(mark=r["mark"], oracle=r["oracle"], oi_coin=r["oi_coin"], oi_usd=r["oi_coin"] * r["mark"], ts=r["ts"])
    return out

def cov_age_s(c, coin):
    r = c.execute("SELECT MAX(ts) FROM m_cov WHERE coin=?", (coin,)).fetchone()
    return (now_ms() - r[0]) / 1000 if r and r[0] else None

def load_positions(c, coin, mk):
    now = now_ms()
    rows = c.execute("SELECT addr,szi,entry,liq,lev_type,lev,ts FROM m_pos_now WHERE coin=? AND szi!=0", (coin,)).fetchall()
    L, S = [], []
    for r in rows:
        if now - r["ts"] > MAX_POS_AGE_MS: continue
        side = "long" if r["szi"] > 0 else "short"
        d = dict(addr=r["addr"], side=side, szi=r["szi"], pv=abs(r["szi"]) * mk, entry=r["entry"], liq=r["liq"], lev_type=r["lev_type"], lev=r["lev"],
                 upnl=r["szi"] * (mk - r["entry"]), age=r["ts"])
        d["liq_ok"] = compute.valid_liq(side, r["liq"], mk)
        (L if side == "long" else S).append(d)
    L.sort(key=lambda x: -x["pv"]); S.sort(key=lambda x: -x["pv"])
    return L, S

def flows(c, coin, side, nth_pv, now, topset):
    out = {}
    obs = c.execute("SELECT MIN(last_poll) FROM m_state WHERE last_poll>0").fetchone()[0]
    f = (lambda x: max(x, 0.0)) if side == "long" else (lambda x: max(-x, 0.0))
    for name, w in WINDOWS.items():
        rows = c.execute("SELECT addr,szi,prev_szi,mark FROM m_pos_hist WHERE coin=? AND ts>? AND prev_ts>0", (coin, now - w)).fetchall()
        net, members, adds, reds = 0.0, set(), 0.0, 0.0
        for r in rows:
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
    s["upnl"] = sum(p["upnl"] for p in top); s["upnl_pct"] = s["upnl"] / pv * 100 if pv else 0
    s["avg_entry"] = sum(p["pv"] * p["entry"] for p in top) / pv; s["avg_entry_dist"] = (s["avg_entry"] - mk) / mk * 100
    ok = [p for p in top if p["liq_ok"]]; bad = [p for p in top if not p["liq_ok"]]
    s["liq_unknown_n"] = len(bad); s["liq_unknown_pv"] = sum(p["pv"] for p in bad)
    if ok:
        pvo = sum(p["pv"] for p in ok)
        s["avg_liq"] = sum(p["pv"] * p["liq"] for p in ok) / pvo; s["avg_liq_dist"] = (s["avg_liq"] - mk) / mk * 100
        nr = min(ok, key=lambda p: abs(p["liq"] - mk))
        s["nearest_liq"] = dict(px=nr["liq"], dist=(nr["liq"] - mk) / mk * 100, pv=nr["pv"], addr=nr["addr"])
    sd = top[0]["side"]; s["bands"] = {}
    for b in compute.BANDS:
        sel = [p for p in ok if abs(p["liq"] - mk) / mk * 100 <= b]
        s["bands"][str(b)] = dict(n=len(sel), pv=sum(p["pv"] for p in sel))
    nth = top[-1]["pv"] if len(top) >= n else 0
    s["flows"] = flows(c, coin, sd, nth, now, {p["addr"] for p in top})
    return s, top

def main_view(coin, n=50):
    c = ro(); now = now_ms(); m = marks(c)
    if coin not in m: return {"error": "coin not found"}
    mk = m[coin]["mark"]; oi = m[coin]["oi_usd"]
    L, S = load_positions(c, coin, mk)
    ls, _ = side_summary(L, mk, n, oi, c, coin, now); ss, _ = side_summary(S, mk, n, oi, c, coin, now)
    lpv = sum(p["pv"] for p in L); spv = sum(p["pv"] for p in S)
    cov = dict(long=lpv / (oi / 2) if oi else None, short=spv / (oi / 2) if oi else None, total=(lpv + spv) / oi if oi else None)
    n_pool = c.execute("SELECT COUNT(*) FROM m_state").fetchone()[0]; n_pol = c.execute("SELECT COUNT(*) FROM m_state WHERE last_poll>0").fetchone()[0]
    def nullshare(P): 
        t = sum(p["pv"] for p in P); return (sum(p["pv"] for p in P if not p["liq_ok"]) / t) if t else None
    ages = sorted(now - p["age"] for p in L + S)
    return dict(coin=coin, mark=mk, oracle=m[coin]["oracle"], oi_usd=oi, n=n, ts=now, mark_ts=m[coin]["ts"], long=ls, short=ss,
                all_long_pv=lpv, all_short_pv=spv, n_long_all=len(L), n_short_all=len(S), sample_cov=cov, n_pool=n_pool, n_polled=n_pol,
                liq_null=dict(long=nullshare(L), short=nullshare(S)), pos_age_p50_s=(ages[len(ages) // 2] / 1000 if ages else None),
                cov_age_s=cov_age_s(c, coin), _sub="主市场永续 · Hyperliquid", _crypto=True)

def peaks(coin, n):
    """筹码峰: 前 n 大持仓入场价最密集的 0.5% 价档 (同 compute.chips 的 bins, 取 pv 最大档)"""
    c = ro(); m = marks(c)
    if coin not in m: return {}
    mk = m[coin]["mark"]; w = mk * 0.005; L, S = load_positions(c, coin, mk); out = {}
    for name, pos in (("long", L), ("short", S)):
        top = pos[:n]; tot = sum(p["pv"] for p in top) or 1; bins = {}
        for p in top:
            k = round(p["entry"] / w); b = bins.setdefault(k, dict(px=k * w, pv=0.0)); b["pv"] += p["pv"]
        if bins: b = max(bins.values(), key=lambda b: b["pv"]); out[name] = dict(px=b["px"], share=b["pv"] / tot * 100)
    return out
