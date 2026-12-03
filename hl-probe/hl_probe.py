#!/usr/bin/env python3
"""
hl_probe.py — Hyperliquid HIP-3 持仓"主视图"原型 (Mega Probe 风格)
流程: perpDexs/meta -> 地址发现(WS trades.users + leaderboard 种子 + 本地地址池)
      -> 限速批量 clearinghouseState(dex=xyz) -> 计算主视图 / 价位筹码 / 覆盖率
用法: .venv/bin/python hl_probe.py --dex xyz --coins xyz:GOLD xyz:XYZ100 --ws-seconds 60 --lb-top 300 --n 50
"""
import argparse, asyncio, json, os, time, collections, threading
import requests, websockets

INFO = "https://api.hyperliquid.xyz/info"
WS = "wss://api.hyperliquid.xyz/ws"
POOL_FILE = "addr_pool.json"
WEIGHT_PER_MIN = 1200          # 官方: 每 IP 每分钟 1200 weight
CHS_WEIGHT = 2                 # clearinghouseState weight = 2
S = requests.Session()

def post(body, timeout=25):
    r = S.post(INFO, json=body, timeout=timeout); r.raise_for_status(); return r.json()

# ---------- 1. 资产/上下文 ----------
def load_ctx(dex):
    meta, ctxs = post({"type": "metaAndAssetCtxs", "dex": dex})
    out = {}
    for a, c in zip(meta["universe"], ctxs):
        out[a["name"]] = dict(mark=float(c["markPx"]), oracle=float(c["oraclePx"]),
                              oi_coin=float(c["openInterest"]), maxLev=a["maxLeverage"],
                              oi_usd=float(c["openInterest"]) * float(c["markPx"]),
                              dayVlm=float(c["dayNtlVlm"]))
    return out

# ---------- 2. 地址发现 ----------
def load_pool():
    return set(json.load(open(POOL_FILE))) if os.path.exists(POOL_FILE) else set()

def save_pool(p): json.dump(sorted(p), open(POOL_FILE, "w"))

async def ws_discover(coins, seconds):
    users, n = collections.Counter(), 0
    async with websockets.connect(WS, ping_interval=20) as ws:
        for c in coins:
            await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))
        t0 = time.time()
        while time.time() - t0 < seconds:
            try: m = json.loads(await asyncio.wait_for(ws.recv(), 5))
            except asyncio.TimeoutError: continue
            if m.get("channel") == "trades":
                for t in m["data"]:
                    n += 1
                    for u in t.get("users", []): users[u] += 1   # [buyer, seller]
    return users, n

def leaderboard_top(k):
    r = requests.get("https://stats-data.hyperliquid.xyz/Mainnet/leaderboard", timeout=120).json()["leaderboardRows"]
    r.sort(key=lambda x: -float(x["accountValue"]))
    return [x["ethAddress"] for x in r[:k]]

# ---------- 3. 限速批量快照 ----------
class Limiter:
    def __init__(self, weight_per_min): self.min_gap = 60.0 / (weight_per_min / CHS_WEIGHT); self.t = 0; self.lock = threading.Lock()
    def wait(self):
        with self.lock:
            d = self.t + self.min_gap - time.time()
            if d > 0: time.sleep(d)
            self.t = time.time()

def snapshot(addrs, dex, safety=0.8):
    lim = Limiter(WEIGHT_PER_MIN * safety); snaps = {}
    from concurrent.futures import ThreadPoolExecutor
    def one(u):
        for attempt in range(3):
            lim.wait()
            try: return u, post({"type": "clearinghouseState", "user": u, "dex": dex})
            except Exception as e: time.sleep(2 * (attempt + 1))
        return u, None
    with ThreadPoolExecutor(8) as ex:
        for u, r in ex.map(one, addrs):
            if r: snaps[u] = r
    return snaps

# ---------- 4. 指标 ----------
def positions_of(snaps, coin):
    rows = []
    for u, st in snaps.items():
        for ap in st["assetPositions"]:
            p = ap["position"]
            if p["coin"] != coin: continue
            szi = float(p["szi"]);  pv = float(p["positionValue"])
            if szi == 0: continue
            liq = p["liquidationPx"]; liq = float(liq) if liq else None
            rows.append(dict(user=u, side="L" if szi > 0 else "S", sz=abs(szi), pv=pv,
                             entry=float(p["entryPx"]), upnl=float(p["unrealizedPnl"]),
                             liq=liq, lev=p["leverage"]["type"], acct=float(st["marginSummary"]["accountValue"])))
    return rows

def valid_liq(r, mark):
    """有效爆仓价: 多头需 0<liq<mark; 空头需 liq>mark; 其余=无清算价/对冲后不可靠 -> None"""
    l = r["liq"]
    if l is None or l <= 0: return None
    if r["side"] == "L" and l < mark: return l
    if r["side"] == "S" and l > mark: return l
    return None

def wavg(rows, key):
    w = sum(r["pv"] for r in rows)
    return sum(r[key] * r["pv"] for r in rows) / w if w else None

def side_view(rows, mark, N):
    top = sorted(rows, key=lambda r: -r["pv"])[:N]
    if not top: return None
    for r in top: r["vliq"] = valid_liq(r, mark)
    is_long = top[0]["side"] == "L"
    known = [r for r in top if r["vliq"]]
    v = dict(n=len(top), pv=sum(r["pv"] for r in top), upnl=sum(r["upnl"] for r in top),
             avg_entry=wavg(top, "entry"))
    v["avg_entry_dist_pct"] = (v["avg_entry"] / mark - 1) * 100
    v["avg_liq"] = (sum(r["vliq"] * r["pv"] for r in known) / sum(r["pv"] for r in known)) if known else None
    # 最近爆仓: 离现价最近的有效爆仓价
    if known:
        near = min(known, key=lambda r: abs(r["vliq"] / mark - 1))
        v["nearest_liq"] = near["vliq"]; v["nearest_liq_dist_pct"] = (near["vliq"] / mark - 1) * 100
        v["nearest_liq_pv"] = near["pv"]
    v["n_unknown_liq"] = len(top) - len(known)
    v["pv_unknown_liq"] = sum(r["pv"] for r in top if not r["vliq"])
    # 累计会爆: 多头跌 x% 内 / 空头涨 x% 内
    cum = {}
    for x in (5, 10, 15, 20):
        hit = [r for r in known if (r["vliq"] >= mark * (1 - x / 100) if is_long else r["vliq"] <= mark * (1 + x / 100))]
        cum[x] = (len(hit), sum(r["pv"] for r in hit))
    v["cum_liq"] = cum
    v["upnl_pct_of_pv"] = v["upnl"] / v["pv"] * 100
    return v

def chip_clusters(rows, mark, bin_pct=0.5):
    """价位筹码: 按开仓均价分桶 (桶宽=现价的 bin_pct%)，合并相邻非空桶为簇"""
    step = mark * bin_pct / 100
    bins = collections.defaultdict(lambda: dict(pv=0, n=0))
    for r in rows:
        b = int(r["entry"] // step); bins[b]["pv"] += r["pv"]; bins[b]["n"] += 1
    return {round(b * step, 2): v for b, v in sorted(bins.items())}

def main_view(snaps, coin, ctx, N):
    mark = ctx[coin]["mark"]
    rows = positions_of(snaps, coin)
    L = [r for r in rows if r["side"] == "L"]; Sh = [r for r in rows if r["side"] == "S"]
    cov_pv = sum(r["pv"] for r in rows)
    return dict(coin=coin, mark=mark, oi_usd=ctx[coin]["oi_usd"], n_long=len(L), n_short=len(Sh),
                pv_long=sum(r["pv"] for r in L), pv_short=sum(r["pv"] for r in Sh),
                # 覆盖率: 多空持仓额合计 / (OI×markPx×2)；OI 是单边, 所以全市场多空合计=2×OI_usd
                coverage_vs_oi_pct=cov_pv / ctx[coin]["oi_usd"] * 100,          # Mega Probe 截图口径: (多+空)/(OI×mark)
                coverage_vs_2oi_pct=cov_pv / (2 * ctx[coin]["oi_usd"]) * 100,   # 若 API 的 OI 为单边, 则全市场多空合计=2×OI
                long=side_view(L, mark, N), short=side_view(Sh, mark, N),
                chips_long=chip_clusters(L, mark), chips_short=chip_clusters(Sh, mark))

def fmt(v):
    if v is None: return "-"
    return f"{v/1e6:.2f}M" if abs(v) >= 1e6 else (f"{v/1e3:.1f}K" if abs(v) >= 1e3 else f"{v:.2f}")

def show(mv):
    print(f"\n===== {mv['coin']}  mark={mv['mark']}  OI(单边)=${fmt(mv['oi_usd'])} =====")
    print(f"样本内: 多 {mv['n_long']} 名 ${fmt(mv['pv_long'])} | 空 {mv['n_short']} 名 ${fmt(mv['pv_short'])} | 覆盖率 (多+空)/OI = {mv['coverage_vs_oi_pct']:.1f}% ; (多+空)/(2×OI) = {mv['coverage_vs_2oi_pct']:.1f}%")
    for name, v in (("前N大多头", mv["long"]), ("前N大空头", mv["short"])):
        if not v: print(name, "无"); continue
        print(f"-- {name}: {v['n']}名 持仓额${fmt(v['pv'])} 浮盈亏${fmt(v['upnl'])}({v['upnl_pct_of_pv']:+.2f}%)")
        print(f"   均价 {v['avg_entry']:.2f} (距现价 {v['avg_entry_dist_pct']:+.2f}%) | 平均爆仓价 {v['avg_liq'] and round(v['avg_liq'],2)}"
              f" | 最近爆仓 {v.get('nearest_liq') and round(v['nearest_liq'],2)} ({v.get('nearest_liq_dist_pct', float('nan')):+.2f}%, ${fmt(v.get('nearest_liq_pv'))})")
        print(f"   清算价未知/无清算价: {v['n_unknown_liq']}名 ${fmt(v['pv_unknown_liq'])}")
        print("   累计会爆: " + " | ".join(f"{x}%内 {n}名 ${fmt(a)}" for x, (n, a) in v["cum_liq"].items()))
    print("-- 筹码(按均价分桶, 桶宽=现价0.5%), 取多空各前6大桶:")
    for k in ("chips_long", "chips_short"):
        top = sorted(mv[k].items(), key=lambda kv: -kv[1]["pv"])[:6]
        print(f"   {k}: " + "; ".join(f"@{p} {b['n']}名 ${fmt(b['pv'])}" for p, b in sorted(top)))

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dex", default="xyz"); ap.add_argument("--coins", nargs="+", default=["xyz:GOLD", "xyz:XYZ100"])
    ap.add_argument("--ws-seconds", type=int, default=60); ap.add_argument("--lb-top", type=int, default=300)
    ap.add_argument("--n", type=int, default=50); ap.add_argument("--max-addrs", type=int, default=1200)
    ap.add_argument("--from-snaps", help="复用已保存的快照 json，跳过发现/拉取")
    a = ap.parse_args()
    t0 = time.time()
    if a.from_snaps:
        snaps = json.load(open(a.from_snaps)); ctx = load_ctx(a.dex); print(f"复用快照 {len(snaps)} 个地址")
        for c in a.coins: show(main_view(snaps, c, ctx, a.n))
        raise SystemExit
    dexs = post({"type": "perpDexs"}); print("perpDexs:", [d["name"] for d in dexs if d])
    ctx = load_ctx(a.dex); print(f"{a.dex} 资产数 {len(ctx)}")
    pool = load_pool(); n0 = len(pool)
    users, ntr = asyncio.run(ws_discover(a.coins, a.ws_seconds)); pool |= set(users)
    print(f"WS trades: {ntr} 笔, 新发现地址 {len(users)} (池: {n0} -> {len(pool)})")
    if a.lb_top:
        lb = leaderboard_top(a.lb_top); pool |= set(lb); print(f"leaderboard 种子 +{a.lb_top} -> 池 {len(pool)}")
    save_pool(pool)
    addrs = sorted(pool)[: a.max_addrs] if len(pool) > a.max_addrs else sorted(pool)
    print(f"开始快照 {len(addrs)} 个地址, 预计耗时 >= {len(addrs)*CHS_WEIGHT/(WEIGHT_PER_MIN*0.8)*60:.0f}s (限速 {WEIGHT_PER_MIN*0.8:.0f} weight/min)")
    ts = time.time(); snaps = snapshot(addrs, a.dex); json.dump(snaps, open("snaps.json","w")); print(f"快照成功 {len(snaps)}/{len(addrs)}, 实耗 {time.time()-ts:.0f}s")
    ctx = load_ctx(a.dex)  # 快照后刷新 mark
    out = {}
    for c in a.coins:
        mv = main_view(snaps, c, ctx, a.n); show(mv); out[c] = mv
    json.dump(dict(ts=time.strftime("%F %T"), views=out), open("last_run.json", "w"), indent=1, default=str)
    print(f"\n总耗时 {time.time()-t0:.0f}s  -> last_run.json")
