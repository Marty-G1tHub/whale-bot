"""eval.py — 按预注册 (research_advanced/preregistration.md) 评估 H1–H5。随时可跑, 只读 research/data。
用法: .venv/bin/python research/eval.py [--exploratory] [--json out.json]
  默认只用 OOS1/OOS2; --exploratory 另外在预热期数据上跑同样计算, 标为"探索性(不计入判定)"。
样本不足时明确打印 "样本不足/无结论"。随机种子固定 20261030。"""
import argparse, glob, json, math, os, sys, collections
import numpy as np
from common import *

SEED = 20261030; NPERM = 2000; NBOOT = 2000
U = lambda s: int(dt.datetime.fromisoformat(s).replace(tzinfo=dt.UTC).timestamp() * 1000)
WARM0 = 0; OOS1 = (U("2026-10-31"), U("2026-12-01")); OOS2 = (U("2026-12-01"), U("2027-01-01")); WARM = (WARM0, OOS1[0])
MIN_POOL, MIN_PER = 200, 100
TESTS = ["H1", "H2", "H2b", "H3", "H4", "H5a-10s", "H5a-60s", "H5a-300s", "H5b-10s", "H5b-60s"]

# ---------- 价格网格 ----------
class Grid:
    def __init__(s, pts):
        ms = np.array(sorted(pts)); s.t0 = int(ms[0]); n = int((ms[-1] - s.t0) // MIN) + 1
        s.px = np.full(n, np.nan); s.px[((ms - s.t0) // MIN).astype(int)] = [pts[m] for m in ms]
        lp = np.log(s.px); r = np.diff(lp, prepend=np.nan); r2 = np.where(np.isfinite(r), r * r, 0.0)
        s.cP = np.concatenate([[0], np.cumsum(np.isfinite(s.px))]); s.cR = np.concatenate([[0], np.cumsum(r2)]); s.n = n
    def idx(s, t): return ((np.asarray(t) - s.t0) // MIN).astype(int)
    def rv(s, t_end, W):
        """窗口 (t_end−W, t_end] = 分钟 bar [t_end−W, t_end); 覆盖<0.8 -> nan"""
        k = W // MIN; i1 = s.idx(t_end); i0 = i1 - k; ok = (i0 >= 0) & (i1 <= s.n)
        i0c = np.clip(i0, 0, s.n); i1c = np.clip(i1, 0, s.n)
        cov = (s.cP[i1c] - s.cP[i0c]) / k; v = np.sqrt(s.cR[i1c] - s.cR[np.clip(i0c + 1, 0, s.n)])
        return np.where(ok & (cov >= 0.8), v, np.nan)
    def P(s, t):
        i = s.idx(t) - 1; ok = (i >= 0) & (i < s.n); return np.where(ok, s.px[np.clip(i, 0, s.n - 1)], np.nan)
    def rng(s, t_end, W):
        k = W // MIN; i1 = int(s.idx(t_end)); i0 = i1 - k
        if i0 < 0 or i1 > s.n: return np.nan
        w = s.px[i0:i1]; f = np.isfinite(w)
        if f.sum() / k < 0.8: return np.nan
        return float(np.log(np.nanmax(w) / np.nanmin(w)))

def load_grids():
    pts = collections.defaultdict(dict)
    for p in sorted(glob.glob(os.path.join(DATA, "bars_1m", "*.jsonl"))):
        for r in read_jsonl(p):
            if r.get("px"): pts[r["coin"]][int(r["t"])] = float(r["px"])
    return {c: Grid(v) for c, v in pts.items() if len(v) > 10}

# ---------- 统计工具 ----------
rng_ = np.random.default_rng(SEED)
def p2(obs, null): null = np.asarray(null); null = null[np.isfinite(null)]; return float((1 + np.sum(np.abs(null) >= abs(obs))) / (1 + len(null))) if len(null) else None
def p1(obs, null): null = np.asarray(null); null = null[np.isfinite(null)]; return float((1 + np.sum(null >= obs)) / (1 + len(null))) if len(null) else None
def day_of(t): return int(t) // DAY
def boot_ci(items, statf, key=day_of):
    """按天聚类 block bootstrap; items: list of (t, ...)"""
    if len(items) < 5: return None
    groups = collections.defaultdict(list)
    for it in items: groups[key(it[0])].append(it)
    g = list(groups.values()); vals = []
    for _ in range(NBOOT):
        smp = [it for i in rng_.integers(0, len(g), len(g)) for it in g[i]]
        v = statf(smp)
        if v is not None and np.isfinite(v): vals.append(v)
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))] if len(vals) > 100 else None
def bh(ps):
    m = len(ps); order = np.argsort(ps); q = np.empty(m); prev = 1.0
    for rank, i in reversed(list(enumerate(order, 1))): prev = min(prev, ps[i] * m / rank); q[i] = prev
    return q.tolist()
def in_(t, per): return per[0] <= t < per[1]

# ---------- 两组差 + 循环整天平移 (H1, H4) ----------
def shift_test(samples, per_day, per):
    """samples: {coin: [(t, label(bool|None), y)]}; 返回 n_event, Δ, p, ci"""
    S = {c: [x for x in v if in_(x[0], per)] for c, v in samples.items()}
    items = [x + (c,) for c, v in S.items() for x in v if x[1] is not None and np.isfinite(x[2])]
    def delta(its):
        a = [y for _, l, y, _c in its if l]; b = [y for _, l, y, _c in its if not l]
        return (np.mean(a) - np.mean(b)) if a and b else None
    obs = delta(items); n_ev = sum(1 for x in items if x[1])
    if obs is None: return dict(n=n_ev, stat=None, p=None, ci=None, n_all=len(items))
    null = []
    for _ in range(NPERM):
        its = []
        for c, v in S.items():
            if not v: continue
            step = DAY // per_day; t0 = per[0]; slots = {(x[0] - t0) // step: x for x in v}
            nsl = int((max(slots) + 1)); D = max(2, nsl // per_day)
            k = int(rng_.integers(1, D)) * per_day
            lab = {i: x[1] for i, x in slots.items()}
            for i, x in slots.items():
                l2 = lab.get((i - k) % (D * per_day))
                if l2 is not None and np.isfinite(x[2]): its.append((x[0], l2, x[2], c))
        d = delta(its); null.append(np.nan if d is None else d)
    return dict(n=n_ev, stat=float(obs), p=p2(obs, null), ci=boot_ci(items, delta), n_all=len(items))

# ---------- H1 ----------
def h1(G, per):
    vc = [r for r in read_jsonl(os.path.join(DATA, "volcard.jsonl")) if r.get("coin") in CRYPTO and (r["ts"] // HOUR) % 6 == 0]
    seen = set(); S = collections.defaultdict(list)
    for r in vc:
        k = (r["coin"], r["ts"])
        if k in seen or r["coin"] not in G: continue
        seen.add(k); g = G[r["coin"]]
        if r["ts"] + DAY > now_ms() - 10 * MIN: continue
        rf, rp = g.rng(r["ts"] + DAY, DAY), g.rng(r["ts"], DAY)
        y = math.log(rf) - math.log(rp) if (np.isfinite(rf) and np.isfinite(rp) and rf > 0 and rp > 0) else np.nan
        S[r["coin"]].append((r["ts"], r.get("funding_extreme"), y))
    return shift_test(S, 4, per)

# ---------- H4 ----------
def h4(G, per):
    S = collections.defaultdict(list); seen = set()
    for r in read_jsonl(os.path.join(DATA, "gamma.jsonl")):
        if r.get("status") != "ok" or r["ts"] % (4 * HOUR) or r["ccy"] not in G or (r["ccy"], r["ts"]) in seen: continue
        seen.add((r["ccy"], r["ts"])); g = G[r["ccy"]]; gx = r.get("gex_1pct_30d")
        if r["ts"] + 4 * HOUR > now_ms() - 10 * MIN: continue
        a, b = g.rv(r["ts"] + 4 * HOUR, 4 * HOUR), g.rv(r["ts"], 4 * HOUR)
        y = float(np.log(a) - np.log(b)) if (np.isfinite(a) and np.isfinite(b) and a > 0 and b > 0) else np.nan
        S[r["ccy"]].append((r["ts"], None if gx is None or gx == 0 else gx < 0, y))
    return shift_test(S, 6, per)

# ---------- H2 / H2b ----------
def delever_events():
    st, en = {}, {}
    for r in read_jsonl(os.path.join(DATA, "delever_events.jsonl")):
        if r.get("rec") == "delever_event_start": st[r["id"]] = r
        elif r.get("rec") == "delever_event_end": en[r["id"]] = r["ts"]
    return [dict(r, ts_end=en.get(i)) for i, r in st.items()]

def h2(G, per):
    ev = delever_events(); now = now_ms(); outA = dict(n=0, stat=None, p=None, ci=None); outB = dict(n=0, stat=None, p=None, ci=None)
    zs, ss, nullZ, poolS = [], [], collections.defaultdict(list), collections.defaultdict(list)
    for coin in CRYPTO:
        if coin not in G: continue
        g = G[coin]; E = [e for e in ev if e["coin"] == coin]
        T = g.t0 + np.arange(g.n) * MIN
        excl = np.zeros(g.n, bool)
        for e in E:
            a = g.idx(e["ts"] - 4 * HOUR); b = g.idx((e["ts_end"] or now) + 4 * HOUR); excl[max(0, a):max(0, min(g.n, b + 1))] = True
        RVf = g.rv(T + 4 * HOUR, 4 * HOUR); RVf[T + 4 * HOUR > now - 10 * MIN] = np.nan
        ctrl = np.full((7, g.n), np.nan)
        for d in range(1, 8):
            j = np.arange(g.n) - d * 1440; ok = j >= 0; jj = np.clip(j, 0, g.n - 1)
            ctrl[d - 1] = np.where(ok & ~excl[jj], RVf[jj], np.nan)
        cnt = np.sum(np.isfinite(ctrl), 0)
        with np.errstate(all="ignore"):
            med = np.where(cnt >= 3, np.nanmedian(np.where(np.isfinite(ctrl), ctrl, np.nan), 0) if g.n else np.nan, np.nan)
            Z = np.log(RVf / med)
        P0 = g.P(T); P4 = g.P(T + 4 * HOUR); P4[T + 4 * HOUR > now - 10 * MIN] = np.nan
        P15 = g.P(T - 15 * MIN)
        with np.errstate(all="ignore"): F = np.log(P4 / P0); R15 = np.log(P0 / P15)
        inper = (T >= per[0]) & (T < per[1])
        cand = inper & ~excl
        nullZ[coin] = Z[cand & np.isfinite(Z)]
        poolS[coin] = (F[cand], R15[cand])
        for e in E:
            if not in_(e["ts"], per): continue
            i = int(g.idx(e["ts"]))
            if not (0 <= i < g.n): continue
            if np.isfinite(Z[i]): zs.append((e["ts"], float(Z[i]), coin))
            sgn = {"long": 1, "short": -1}.get(e.get("side"))
            if sgn and np.isfinite(F[i]) and np.isfinite(R15[i]): ss.append((e["ts"], sgn * float(F[i]), coin, float(R15[i]), sgn))
    mean = lambda its: float(np.mean([x[1] for x in its])) if its else None
    if zs:
        obs = mean(zs); cz = collections.Counter(x[2] for x in zs); null = []
        if all(len(nullZ[c]) for c in cz):
            for _ in range(NPERM): null.append(np.mean(np.concatenate([rng_.choice(nullZ[c], k) for c, k in cz.items()])))
        outA = dict(n=len(zs), stat=obs, p=p2(obs, null) if null else None, ci=boot_ci(zs, mean))
    if ss:
        obs = mean(ss); null = []
        # 基线1 "单纯下跌": 非事件分钟中 r15 同号、|r15| 同五分位
        matched = []
        for t, s, coin, r15, sgn in ss:
            F, R = poolS[coin]; ok = np.isfinite(F) & np.isfinite(R) & (np.sign(R) == np.sign(r15))
            if not ok.any(): matched = None; break
            a = np.abs(R[ok]); qs = np.quantile(a, [0.2, 0.4, 0.6, 0.8]); qi = np.searchsorted(qs, abs(r15))
            sel = ok.copy(); sel[ok] = np.searchsorted(qs, a) == qi
            if not sel.any(): matched = None; break
            matched.append(sgn * F[sel])
        if matched:
            for _ in range(NPERM): null.append(np.mean([rng_.choice(m) for m in matched]))
        outB = dict(n=len(ss), stat=obs, p=p2(obs - (np.mean(null) if null else 0), np.array(null) - np.mean(null)) if null else None,
                    ci=boot_ci(ss, mean), baseline_mean=float(np.mean(null)) if null else None)
    return outA, outB

# ---------- H3 ----------
def h3(G, per):
    rows = {}
    for r in read_jsonl(os.path.join(DATA, "gamma.jsonl")):
        if r.get("status") == "ok" and (r["ts"] + 10 * MIN) % DAY == 8 * HOUR: rows[(r["ccy"], r["ts"])] = r
    now = now_ms(); items = []; null = collections.defaultdict(list)
    for ccy in ("BTC", "ETH"):
        if ccy not in G: continue
        g = G[ccy]; hist = []
        for (c, t), r in sorted(rows.items(), key=lambda kv: kv[0][1]):
            if c != ccy: continue
            E = t + 10 * MIN
            if r.get("next_expiry_ts") != E: continue
            atm = r.get("next_expiry_atm5_oi_usd"); trail = hist[-30:]; hist.append(atm)
            if not in_(E, per) or E + 4 * HOUR > now - 10 * MIN or atm is None or len([x for x in trail if x is not None]) < 10: continue
            cond = atm >= median([x for x in trail if x is not None]) and (r.get("gex_1pct_30d") or 0) < 0
            if not cond: continue
            a, b, c2 = g.P(E - 4 * HOUR), g.P(E), g.P(E + 4 * HOUR)
            if np.isfinite(a) and np.isfinite(b) and np.isfinite(c2): items.append((E, float(-np.sign(np.log(b / a)) * np.log(c2 / b)), ccy))
        T = np.arange(per[0], min(per[1], now - 5 * HOUR), HOUR); T = T[(T % DAY) != 8 * HOUR]
        if len(T):
            a, b, c2 = g.P(T - 4 * HOUR), g.P(T), g.P(T + 4 * HOUR)
            with np.errstate(all="ignore"): R = -np.sign(np.log(b / a)) * np.log(c2 / b)
            null[ccy] = R[np.isfinite(R)]
    if not items: return dict(n=0, stat=None, p=None, ci=None)
    mean = lambda its: float(np.mean([x[1] for x in its])) if its else None
    obs = mean(items); cz = collections.Counter(x[2] for x in items); nl = []
    if all(len(null[c]) for c in cz):
        for _ in range(NPERM): nl.append(np.mean(np.concatenate([rng_.choice(null[c], k) for c, k in cz.items()])))
    return dict(n=len(items), stat=obs, p=p2(obs - np.mean(nl), np.array(nl) - np.mean(nl)) if nl else None, ci=boot_ci(items, mean), baseline_mean=float(np.mean(nl)) if nl else None)

# ---------- H5 ----------
def h5_windows(start, end):
    w = []; t = start
    while t + 10 * DAY <= end: w.append((t, t + 10 * DAY)); t += 10 * DAY
    return w
def load_markout(t0, t1):
    agg = collections.defaultdict(lambda: np.zeros(8)); tick = np.zeros(4)
    for p in sorted(glob.glob(os.path.join(DATA, "markout", "*.jsonl"))):
        for r in read_jsonl(p):
            if not (t0 <= r.get("hour", -1) < t1): continue
            if r["rec"] == "markout_hour_meta":
                tt = r["tick_test"]; tick += [tt["B_up"], tt["B_dn"], tt["A_up"], tt["A_dn"]]
            elif r["rec"] == "markout_hour":
                agg[r["addr"]] += [r["t_n"], r["t_notional"], r["mo10_wsum"], r["mo10_w"], r["mo60_wsum"], r["mo60_w"], r["mo300_wsum"], r["mo300_w"]]
    return agg, tick
def spearman(a, b):
    import pandas as pd
    ra, rb = pd.Series(a).rank().values, pd.Series(b).rank().values; return float(np.corrcoef(ra, rb)[0, 1]) if len(a) > 2 else np.nan
def h5(per, tick_all):
    W = h5_windows(OOS1[0], now_ms()); data = [load_markout(*w) for w in W]
    res = {}; pairs = []
    for k in range(len(W) - 1):
        mid = (W[k + 1][0] + W[k + 1][1]) // 2
        if in_(mid, per): pairs.append(k)
    for t in data: tick_all += t[1]
    for hi, hs in ((0, "10s"), (1, "60s"), (2, "300s")):
        rhos, nulls, npair, tops, topnull, XY, TOPS = [], [], 0, [], [], [], []
        for k in pairs:
            A, B = data[k][0], data[k + 1][0]
            def mo(v): return v[2 + 2 * hi] / v[3 + 2 * hi] if v[3 + 2 * hi] > 0 else np.nan
            q = lambda v: v[0] >= 20 and v[1] >= 50_000
            ws = [a for a in A if q(A[a]) and a in B and q(B[a]) and np.isfinite(mo(A[a])) and np.isfinite(mo(B[a]))]
            if len(ws) < 10: continue
            x = np.array([mo(A[a]) for a in ws]); y = np.array([mo(B[a]) for a in ws]); act = np.array([A[a][1] for a in ws])
            dec = np.minimum((np.argsort(np.argsort(act)) * 10) // len(ws), 9); npair += len(ws)
            rhos.append(spearman(x, y)); XY.append((x, y)); nl = []
            for _ in range(NPERM):
                yy = y.copy()
                for d in range(10):
                    i = np.where(dec == d)[0]; yy[i] = y[rng_.permutation(i)]
                nl.append(spearman(x, yy))
            nulls.append(nl)
            if hi < 2:
                wB = np.array([B[a][3 + 2 * hi] for a in ws]); top = np.argsort(-x)[:max(1, len(ws) // 10)]
                tops.append(float(np.sum(y[top] * wB[top]) / np.sum(wB[top]))); TOPS.append((y[top], wB[top]))
                pl = []
                for _ in range(200):
                    idx = [int(rng_.choice(np.where(dec == dec[i])[0])) for i in top]
                    pl.append(float(np.sum(y[idx] * wB[idx]) / np.sum(wB[idx])))
                topnull.append(pl)
        if rhos:
            obs = float(np.mean(rhos)); nl = np.mean(np.array(nulls), 0)
            bs = []   # 95% CI: 窗口对内按钱包重抽样 (钱包为聚类单元)
            for _ in range(NBOOT):
                v = [spearman(x[i], y[i]) for x, y in XY for i in [rng_.integers(0, len(x), len(x))]]; bs.append(np.nanmean(v))
            res[f"H5a-{hs}"] = dict(n=npair, stat=obs, p=p1(obs, nl), ci=[float(np.nanpercentile(bs, 2.5)), float(np.nanpercentile(bs, 97.5))], n_window_pairs=len(rhos))
        else: res[f"H5a-{hs}"] = dict(n=npair, stat=None, p=None, ci=None)
        if hi < 2:
            if tops:
                pn = np.mean(np.array(topnull), 0); obs = float(np.mean(tops))
                bs = []
                for _ in range(NBOOT):
                    v = [float(np.sum(yy[i] * ww[i]) / np.sum(ww[i])) for yy, ww in TOPS for i in [rng_.integers(0, len(yy), len(yy))]]; bs.append(np.mean(v) - np.mean(pn))
                res[f"H5b-{hs}"] = dict(n=npair, stat=float(obs - np.mean(pn)), p=p1(obs, pn), ci=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], top_mean_bp=obs, placebo_mean_bp=float(np.mean(pn)))
            else: res[f"H5b-{hs}"] = dict(n=npair, stat=None, p=None, ci=None)
    return res

# ---------- 运行 ----------
def run_period(G, per, tick):
    out = {"H1": h1(G, per), "H4": h4(G, per)}
    a, b = h2(G, per); out["H2"] = a; out["H2b"] = b; out["H3"] = h3(G, per)
    out.update(h5(per, tick)); return out

def fmt(v, d=4): return "null" if v is None else (f"{v:.{d}g}" if isinstance(v, float) else str(v))

def status():
    lines = []
    for f in ["volcard.jsonl", "delever_state.jsonl", "delever_events.jsonl", "gamma.jsonl"]:
        rs = read_jsonl(os.path.join(DATA, f)); lines.append(f"  {f}: {len(rs)} 行" + (f", 最新 {cst(max(r['ts'] for r in rs))} CST" if rs else ""))
    mk = sorted(glob.glob(os.path.join(DATA, "markout", "*.jsonl"))); lines.append(f"  markout/: {len(mk)} 个日文件")
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--exploratory", action="store_true"); ap.add_argument("--json"); a = ap.parse_args()
    now = now_ms(); G = load_grids()
    print(f"=== eval.py  运行于 {cst(now)} CST  (预注册 v1, 冻结 2026-10-30) ===")
    print("数据:\n" + status()); print("  价格档案:", ", ".join(f"{c}({int(np.isfinite(g.px).sum())}分钟)" for c, g in G.items()) or "无")
    res = {}; tick = np.zeros(4)
    if a.exploratory:
        e = run_period(G, WARM, np.zeros(4))
        print("\n--- 探索性 (预热期, 不计入任何判定) ---")
        for t in TESTS: r = e[t]; print(f"  {t:9s} n={r['n']:<5} stat={fmt(r['stat'])} p={fmt(r['p'])}")
        res["exploratory"] = e
    if now < OOS1[0]:
        print("\nOOS1 尚未开始 (2026-10-31 08:00 CST)。样本不足/无结论。"); return
    r1 = run_period(G, OOS1, tick); r2 = run_period(G, OOS2, tick) if now >= OOS2[0] else {t: dict(n=0, stat=None, p=None, ci=None) for t in TESTS}
    pooled = run_period(G, (OOS1[0], OOS2[1]), np.zeros(4))
    agree = (tick[0] + tick[3]) / tick.sum() if tick.sum() else None
    h5void = agree is not None and agree < 0.6
    ps = []
    for t in TESTS:
        r = pooled[t]; enough = r["n"] >= MIN_POOL and r1[t]["n"] >= MIN_PER and r2[t]["n"] >= MIN_PER and r["p"] is not None
        if t.startswith("H5") and h5void: enough = False
        ps.append(r["p"] if enough else 1.0)
    q = bh(ps)
    print(f"\nH5 tick test 一致率 (side=B→买方taker): {fmt(agree)}" + ("  → <0.6, H5 作废" if h5void else ""))
    print(f"\n{'检验':9s} {'n合并':>6} {'n1':>5} {'n2':>5} {'统计量(合并)':>14} {'OOS1':>10} {'OOS2':>10} {'p':>8} {'BH-q':>8}  95%CI(按天block)  结论")
    for i, t in enumerate(TESTS):
        r, a1, a2 = pooled[t], r1[t], r2[t]
        same = a1["stat"] is not None and a2["stat"] is not None and np.sign(a1["stat"]) == np.sign(a2["stat"])
        if ps[i] == 1.0 and not (r["n"] >= MIN_POOL and a1["n"] >= MIN_PER and a2["n"] >= MIN_PER): verdict = f"样本不足/无结论 (需合并≥{MIN_POOL}且每期≥{MIN_PER})"
        elif t.startswith("H5") and h5void: verdict = "作废 (tick test<0.6)"
        elif now < OOS2[1]: verdict = "中期 (OOS2 未结束, 不判定)"
        else: verdict = "通过 (仅可做只记录卡片候选)" if (q[i] < 0.05 and same) else "未通过"
        print(f"{t:9s} {r['n']:>6} {a1['n']:>5} {a2['n']:>5} {fmt(r['stat']):>14} {fmt(a1['stat']):>10} {fmt(a2['stat']):>10} {fmt(r['p'],3):>8} {q[i]:>8.3g}  {r.get('ci')}  {verdict}")
    res.update(OOS1=r1, OOS2=r2, pooled=pooled, bh_q=dict(zip(TESTS, q)), tick_agree=agree, run_ms=now)
    if a.json: json.dump(clean(res), open(a.json, "w"), ensure_ascii=False, indent=1, default=float)
if __name__ == "__main__": main()
