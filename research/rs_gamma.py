"""rs_gamma: Deribit BTC/ETH 期权 到期窗口 + taker 方向库存 gamma 状态 (每 10 分钟)。
库存 inv = Σ(taker sell − taker buy) (做市商视角), 只用 Deribit 全量成交带; 自算 Black-Scholes gamma (r=0)。
只读 hl.db; 追加写 data/gamma.jsonl。预注册 §3 §4。"""
import argparse, math, time
import numpy as np
from common import *

NAME = "rs_gamma"; OUT = os.path.join(DATA, "gamma.jsonl"); CCYS = ["BTC", "ETH"]; STEP = 10 * MIN
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
SQ2 = math.sqrt(2.0)

def exp_ms(e):
    d = int(e[:-5]); m = MON[e[-5:-2]]; y = 2000 + int(e[-2:])
    return int(dt.datetime(y, m, d, 8, 0, tzinfo=dt.UTC).timestamp() * 1000)

def ncdf(x): return 0.5 * (1 + np.vectorize(math.erf)(x / SQ2)) if isinstance(x, np.ndarray) else 0.5 * (1 + math.erf(x / SQ2))
def bs(P, K, T, sig, call):
    """P: (G,1) 或标量; K,T,sig,call: (N,) -> delta, gamma"""
    sT = sig * np.sqrt(T); d1 = (np.log(P / K) + 0.5 * sig * sig * T) / sT
    from math import pi
    pdf = np.exp(-0.5 * d1 * d1) / math.sqrt(2 * pi)
    cdf = 0.5 * (1 + erf_np(d1 / SQ2))
    delta = np.where(call, cdf, cdf - 1); gamma = pdf / (P * sT)
    return delta, gamma
def erf_np(x):
    # Abramowitz-Stegun 7.1.26 (|err|<1.5e-7), 向量化
    s = np.sign(x); x = np.abs(x); t = 1 / (1 + 0.3275911 * x)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-x * x)
    return s * y

def expiry_kind(e_ms):
    d = dt.datetime.fromtimestamp(e_ms / 1000, dt.UTC)
    if d.weekday() != 4: return "daily"
    last_fri = (d + dt.timedelta(days=7)).month != d.month
    if last_fri and d.month in (3, 6, 9, 12): return "quarterly"
    return "monthly" if last_fri else "weekly"

def snapshot(c, ccy, B):
    r = c.execute("SELECT max(ts) FROM opt_oi WHERE ccy=? AND exch='Deribit' AND ts<=? AND ts>?", (ccy, B, B - 15 * MIN)).fetchone()
    if not r or r[0] is None: return None, []
    ts = r[0]
    rows = c.execute("SELECT instrument, kind, strike, expiry, oi_und, oi_usd, und_px FROM opt_oi WHERE ccy=? AND exch='Deribit' AND ts=?", (ccy, ts)).fetchall()
    return ts, rows

def compute(c, ccy, B, tape0):
    snap_ts, rows = snapshot(c, ccy, B)
    base = {"schema": 1, "rec": "gamma", "ccy": ccy, "ts": B, "ts_iso": iso(B), "written_ms": now_ms(), "late_s": round((now_ms() - B) / 1000),
            "backfill": now_ms() - B > 15 * MIN, "oi_snapshot_ts": snap_ts, "tape_start_ts": tape0,
            "src": {"oi": "hl.db opt_oi (Deribit get_book_summary_by_currency, 5min)", "inventory": "hl.db opt_trades Deribit (direction=taker), dealer=-taker",
                    "iv": "opt_trades.iv 最后成交(24h内), 否则同到期中位数", "spot": "opt_oi.und_px (按到期)", "model": "BS r=0 自算"}}
    if not rows: return clean({**base, "status": "no_oi_snapshot"})
    inv = dict(c.execute("SELECT instrument, SUM(CASE WHEN direction='sell' THEN amount ELSE -amount END) FROM opt_trades WHERE exch='Deribit' AND ccy=? AND ts<=? GROUP BY instrument", (ccy, B)).fetchall())
    ivs = {}; exp_iv = {}
    for ins, iv, ex in c.execute("SELECT instrument, iv, expiry FROM opt_trades WHERE exch='Deribit' AND ccy=? AND ts<=? AND ts>? AND iv>0 ORDER BY ts", (ccy, B, B - DAY)):
        ivs[ins] = iv; exp_iv.setdefault(ex, []).append(iv)
    exp_med = {e: median(v) for e, v in exp_iv.items()}
    # 现货: 用快照里最常见到期的 und_px 不合适(期货基差) -> 每个合约用各自 und_px(到期远期价), 汇总时用 index 近似: 最近到期 und_px
    K = []; T = []; SIG = []; CALL = []; INV = []; FWD = []; EXPS = []; OIU = []; OIUSD = []; miss_oi = 0.0; tot_oi = 0.0
    for ins, kind, strike, ex, oiu, oiusd, up in rows:
        em = exp_ms(ex); t = (em - B) / (365 * DAY)
        if t <= 0: continue
        tot_oi += oiusd or 0
        sig = ivs.get(ins) or exp_med.get(ex)
        if not sig or not up: miss_oi += oiusd or 0; continue
        K.append(strike); T.append(max(t, 60_000 / (365 * DAY))); SIG.append(sig / 100); CALL.append(kind == "C"); INV.append(inv.get(ins, 0.0) or 0.0)
        FWD.append(up); EXPS.append(ex); OIU.append(oiu or 0); OIUSD.append(oiusd or 0)
    if not K: return clean({**base, "status": "no_priced_instruments", "oi_usd_total": tot_oi})
    K, T, SIG, CALL, INV, FWD, OIU, OIUSD = map(np.array, (K, T, SIG, CALL, INV, FWD, OIU, OIUSD)); EXPS = np.array(EXPS)
    ems = np.array([exp_ms(e) for e in EXPS])
    i_near = int(np.argmin(ems)); S = float(FWD[i_near])   # 最近到期的远期价 ≈ 现货
    grid = S * (1 + np.arange(-100, 101) * 0.005)          # 0.5S..1.5S, 0.5% 步长
    out = dict(base, status="ok", spot=S, n_instruments=int(len(K)), oi_usd_total=tot_oi, oi_usd_unpriced_share=(miss_oi / tot_oi if tot_oi else None))
    for lab, mask in (("30d", (ems - B) <= 30 * DAY), ("all", np.ones(len(K), bool))):
        if not mask.any(): out[f"gex_1pct_{lab}"] = None; continue
        k, t, s, cl, iv_, fw = K[mask], T[mask], SIG[mask], CALL[mask], INV[mask], FWD[mask]
        scale = fw / S   # sticky-strike: 每个到期的远期价随现货按比例移动
        dS, gS = bs(S * scale, k, t, s, cl)
        gex = float(np.sum(iv_ * gS * (S * scale) ** 2 / 100))
        dG, gG = bs(grid[:, None] * scale[None, :], k[None, :], t[None, :], s[None, :], cl[None, :])
        gex_grid = np.sum(iv_[None, :] * gG * (grid[:, None] * scale[None, :]) ** 2 / 100, axis=1)
        sgn = np.sign(gex_grid); zs = [i for i in range(len(grid) - 1) if sgn[i] != sgn[i + 1] and sgn[i] != 0]
        zg = None
        if zs:
            i = min(zs, key=lambda i: abs(grid[i] - S)); a, b = gex_grid[i], gex_grid[i + 1]; zg = float(grid[i] + (grid[i + 1] - grid[i]) * (a / (a - b)))
        D_S = np.sum(iv_ * dS)
        flows = {}
        for pct in (-10, -5, 5, 10):
            P = S * (1 + pct / 100); dP, _ = bs(P * scale, k, t, s, cl)
            f = float(-(np.sum(iv_ * dP) - D_S) * P); flows[f"hedge_flow_usd_{'m' if pct < 0 else 'p'}{abs(pct)}"] = f
            flows[f"amplifying_{'m' if pct < 0 else 'p'}{abs(pct)}"] = bool(f * np.sign(pct) > 0)
        out.update({f"gex_1pct_{lab}": gex, f"zero_gamma_{lab}": zg, f"dealer_delta_coin_{lab}": float(D_S),
                    f"inv_coverage_{lab}": float(np.sum(np.abs(iv_)) / np.sum(OIU[mask])) if np.sum(OIU[mask]) else None,
                    **{f"{kk}_{lab}": vv for kk, vv in flows.items()}})
    # 按到期分解 + 下一个到期
    per = []
    for e in sorted(set(EXPS.tolist()), key=exp_ms):
        m = EXPS == e; em = exp_ms(e); sc = FWD[m] / S
        _, g = bs(S * sc, K[m], T[m], SIG[m], CALL[m])
        per.append({"expiry": e, "expiry_ts": em, "kind": expiry_kind(em), "oi_usd": float(OIUSD[m].sum()),
                    "gex_1pct": float(np.sum(INV[m] * g * (S * sc) ** 2 / 100)), "inv_coverage": float(np.sum(np.abs(INV[m])) / OIU[m].sum()) if OIU[m].sum() else None})
    out["per_expiry"] = per[:12]
    nx = per[0]; m = EXPS == nx["expiry"]
    atm = m & (np.abs(K / S - 1) <= 0.05)
    strikes = np.unique(K[m])
    pain = [float(np.sum(OIU[m] * np.where(CALL[m], np.maximum(x - K[m], 0), np.maximum(K[m] - x, 0)))) for x in strikes]
    out.update({"next_expiry": nx["expiry"], "next_expiry_ts": nx["expiry_ts"], "next_expiry_kind": nx["kind"], "hours_to_next_expiry": round((nx["expiry_ts"] - B) / HOUR, 3),
                "next_expiry_oi_usd": nx["oi_usd"], "next_expiry_atm5_oi_usd": float(OIUSD[atm].sum()), "next_expiry_max_pain": float(strikes[int(np.argmin(pain))]) if len(strikes) else None,
                "expiry_window": bool(0 <= (nx["expiry_ts"] - B) <= 4 * HOUR)})
    return clean(out)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--loop", type=int, default=30); ap.add_argument("--once", action="store_true"); ap.add_argument("--backfill-h", type=int, default=48); a = ap.parse_args()
    pidfile(NAME); st = load_state(NAME, {}); log(NAME, "start pid", os.getpid())
    while True:
        try:
            c = ro(HLDB)
            try:
                tape0 = {ccy: c.execute("SELECT min(ts) FROM opt_trades WHERE exch='Deribit' AND ccy=?", (ccy,)).fetchone()[0] for ccy in CCYS}
                target = (now_ms() - 60_000) // STEP * STEP
                B = st.get("last_B"); B = target - a.backfill_h * HOUR if B is None else max(B + STEP, target - 7 * DAY)
                n = 0
                while B <= target and n < 50:
                    rows = [compute(c, ccy, B, tape0[ccy]) for ccy in CCYS]
                    append(OUT, rows); st["last_B"] = B; save_state(NAME, st); n += 1
                    log(NAME, iso(B), " ".join(f"{r['ccy']}:{r.get('status')} gex30d={r.get('gex_1pct_30d')}" for r in rows))
                    B += STEP
            finally: c.close()
        except Exception as e:
            import traceback; log(NAME, "ERR", repr(e)); traceback.print_exc()
        if a.once: break
        time.sleep(a.loop)
main()
