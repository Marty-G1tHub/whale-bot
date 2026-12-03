"""rs_delever: 事后去杠杆事件日志 (每分钟, 处理延迟 10 分钟等数据到齐; 不是实时信号)。
liq15 = CEX(cex_liq: OKX/Gate/Deribit/dYdX) + Coinalyze Binance 强平 USD; HL 强平只记录不触发(确认延迟)。
写 data/delever_state.jsonl (每分钟每币一行) 与 data/delever_events.jsonl (事件开始/结束)。预注册 §2。"""
import argparse, time
import numpy as np
from common import *

NAME = "rs_delever"; F_STATE = os.path.join(DATA, "delever_state.jsonl"); F_EV = os.path.join(DATA, "delever_events.jsonl")
LAG = 10 * MIN; WIN = 15; TRAIL = 7 * DAY; MIN_TRAIL_MIN = 3 * 1440; COOLDOWN = 60 * MIN; END_RUN = 30

def cz_liq(coin):
    out = {}
    for j in read_jsonl(os.path.join(CZ, f"{coin}USDT_PERP.A.liq_1m.jsonl")):
        try: out[int(j["t"]) * 1000] = (float(j.get("long_usd") or 0), float(j.get("short_usd") or 0))
        except Exception: pass
    return out
def cz_snap_times(coin):
    return sorted(int(j["fetch_ts"]) for j in read_jsonl(os.path.join(CZ, f"{coin}USDT_PERP.A.snapshot.jsonl")) if j.get("fetch_ts"))
def cz_oi(coin):
    return {int(j["t"]) * 1000: j.get("c") for j in read_jsonl(os.path.join(CZ, f"{coin}USDT_PERP.A.oi_1m.jsonl")) if "t" in j}

def depth_at(coin, B):
    """B 时刻(≤B 且 ≤60s 旧)的 ±0.5%/±1% 深度; 只读 shared/depth/<coin>.jsonl 尾部。"""
    p = os.path.join("/workspace/shared/depth", coin.replace(":", "_") + ".jsonl"); best = {}
    try:
        with open(p, "rb") as f:
            f.seek(0, 2); sz = f.tell(); f.seek(max(0, sz - 3_000_000)); buf = f.read().decode("utf-8", "ignore").split("\n")[1:]
    except FileNotFoundError: return None
    for ln in buf:
        try: j = json.loads(ln)
        except Exception: continue
        ts = j.get("ts") or 0
        if B - 60_000 < ts <= B and j.get("ok"): best[j["venue"]] = j
    out = {}
    for v, j in best.items():
        d = {"ts": j["ts"], "mid": j.get("mid"), "spread_bps": j.get("spread_bps")}
        for side in ("bid", "ask"):
            bins = {b["k"]: b for b in (j.get(side) or [])}
            for lab, ks in (("0p5", [1]), ("1p", [1, 2])):
                bs = [bins.get(k) for k in ks]
                if any(b is None or b.get("q") == "null" or b.get("lo") is None for b in bs): d[f"{side}_{lab}_lo"] = d[f"{side}_{lab}_hi"] = None
                else: d[f"{side}_{lab}_lo"] = sum(b["lo"] for b in bs); d[f"{side}_{lab}_hi"] = sum(b["hi"] for b in bs)
        out[v] = d
    return out or None

class Coin:
    def __init__(s, coin, st):
        s.coin = coin; s.st = st.setdefault(coin, {"active": None, "last_end": None, "below": 0})
        s.long = {}; s.short = {}; s.cov = {}; s.hl_long = {}; s.hl_short = {}; s.loaded_to = None
    def load(s, t0, t1):
        """把 [t0, t1) 的分钟级强平与覆盖装入内存"""
        c = ro(WHALE)
        try:
            for ts, side, usd in c.execute("SELECT ts, side, usd FROM cex_liq WHERE coin=? AND ts>=? AND ts<?", (s.coin, t0, t1)):
                m = ts // MIN * MIN; d = s.long if side == "long" else s.short; d[m] = d.get(m, 0) + (usd or 0)
            for ts, side, usd in c.execute("SELECT ts, side, usd FROM hl_liq WHERE coin=? AND ts>=? AND ts<?", (s.coin, t0, t1)):
                m = ts // MIN * MIN; d = s.hl_long if side == "long" else s.hl_short; d[m] = d.get(m, 0) + (usd or 0)
            okx = [r[0] for r in c.execute("SELECT ts FROM cex_oi WHERE coin=? AND venue='OKX' AND ts>=? AND ts<?", (s.coin, t0 - 3 * MIN, t1 + MIN))]
        finally: c.close()
        cz = cz_liq(s.coin)
        for m, (l, sh) in cz.items():
            if t0 <= m < t1: s.long[m] = s.long.get(m, 0) + l; s.short[m] = s.short.get(m, 0) + sh
        snaps = np.array(cz_snap_times(s.coin), dtype=np.int64); okx = np.array(sorted(okx), dtype=np.int64)
        def near(arr, a, b):
            if not len(arr): return False
            i = np.searchsorted(arr, a); return i < len(arr) and arr[i] <= b
        for m in range(t0, t1, MIN):
            s.cov[m] = near(okx, m - 3 * MIN, m + MIN) and near(snaps, m - 3 * MIN, m + 3 * MIN)
        s.loaded_to = t1
    def liq15(s, B):
        ms = [B - (i + 1) * MIN for i in range(WIN)]
        cov = sum(1 for m in ms if s.cov.get(m))
        if cov < 12: return None, None, None, cov
        l = sum(s.long.get(m, 0) for m in ms); sh = sum(s.short.get(m, 0) for m in ms)
        return l + sh, l, sh, cov
    def prune(s, keep_from):
        for d in (s.long, s.short, s.cov, s.hl_long, s.hl_short):
            for k in [k for k in d if k < keep_from]: del d[k]

def oi_change(coin, B, czoi):
    c = ro(WHALE)
    def hl(t):
        r = c.execute("SELECT ts, oi_coin, mark FROM m_marks WHERE coin=? AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (coin, t, t - 3 * MIN)).fetchone()
        return r[1] * r[2] if r and r[1] is not None and r[2] else None
    def okx(t):
        r = c.execute("SELECT oi_usd FROM cex_oi WHERE coin=? AND venue='OKX' AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (coin, t, t - 3 * MIN)).fetchone()
        return r[0] if r else None
    def mark(t):
        r = c.execute("SELECT mark FROM m_marks WHERE coin=? AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (coin, t, t - 3 * MIN)).fetchone()
        return r[0] if r else None
    try:
        a, b = hl(B), hl(B - 15 * MIN); o1, o0 = okx(B), okx(B - 15 * MIN); p1, p0 = mark(B), mark(B - 15 * MIN)
    finally: c.close()
    z1, z0 = czoi.get(B - MIN), czoi.get(B - 16 * MIN)
    rel = lambda x, y: (x / y - 1) if (x is not None and y) else None
    return {"oi_hl_usd": a, "doi15_hl": rel(a, b), "oi_okx_usd": o1, "doi15_okx": rel(o1, o0), "oi_bn_usd": z1, "doi15_bn": rel(z1, z0),
            "mark": p1, "ret15": (np.log(p1 / p0) if p1 and p0 else None)}

def step(coins, B, live):
    st_rows = []; ev_rows = []
    for k in coins.values():
        if k.loaded_to is None: k.load(B - TRAIL - 20 * MIN, B + MIN)
        elif k.loaded_to <= B: k.load(k.loaded_to, B + MIN)
        tot, l, sh, cov = k.liq15(B)
        hist = []
        m = B - MIN
        # 拖尾 7 天(不含 B)每个分钟边界的 liq15
        arrL = k.long; arrS = k.short
        ms = np.arange(B - TRAIL, B, MIN)
        vals = np.array([(arrL.get(int(x), 0) + arrS.get(int(x), 0)) for x in ms]); covs = np.array([bool(k.cov.get(int(x))) for x in ms])
        cs = np.concatenate([[0], np.cumsum(vals)]); cc = np.concatenate([[0], np.cumsum(covs)])
        idx = np.arange(WIN, len(ms) + 1)   # 边界 b = ms[i-1]+MIN, 窗口 ms[i-WIN:i]
        roll = cs[idx] - cs[idx - WIN]; rcov = cc[idx] - cc[idx - WIN]; ok = rcov >= 12
        n_ok = int(ok.sum()); p99 = p90 = None
        if n_ok >= MIN_TRAIL_MIN:
            p99 = float(np.percentile(roll[ok], 99)); p90 = float(np.percentile(roll[ok], 90))
        hl15 = sum(k.hl_long.get(B - (i + 1) * MIN, 0) + k.hl_short.get(B - (i + 1) * MIN, 0) for i in range(WIN))
        oi = oi_change(k.coin, B, k.czoi)
        share = (l / tot) if (tot and tot > 0) else None
        S = k.st; event = None
        if S["active"]:
            if tot is not None and p90 is not None and tot < p90: S["below"] += 1
            elif tot is not None: S["below"] = 0
            S["active"]["peak"] = max(S["active"]["peak"], tot or 0)
            if S["below"] >= END_RUN:
                a = S["active"]; ev_rows.append({"schema": 1, "rec": "delever_event_end", "id": a["id"], "coin": k.coin, "ts": B, "ts_iso": iso(B),
                    "start_ts": a["ts"], "duration_min": (B - a["ts"]) // MIN, "peak_liq15_usd": a["peak"], "written_ms": now_ms()})
                S["active"] = None; S["last_end"] = B; S["below"] = 0
        else:
            doi = oi["doi15_hl"] if oi["doi15_hl"] is not None else oi["doi15_bn"]
            cool = S["last_end"] is None or B - S["last_end"] >= COOLDOWN
            if tot is not None and p99 is not None and doi is not None and tot >= p99 and tot > 0 and doi < 0 and cool:
                side = "long" if share >= 0.6 else "short" if share <= 0.4 else "mixed"
                eid = f"{k.coin}-{B}"
                S["active"] = {"id": eid, "ts": B, "peak": tot}; S["below"] = 0
                event = {"schema": 1, "rec": "delever_event_start", "id": eid, "coin": k.coin, "ts": B, "ts_iso": iso(B), "written_ms": now_ms(),
                         "late_s": round((now_ms() - B) / 1000), "side": side, "long_share": share, "liq15_usd": tot, "liq15_long_usd": l, "liq15_short_usd": sh,
                         "p99": p99, "p90": p90, "trail_ok_min": n_ok, "hl_liq15_usd_so_far": hl15, **oi, "depth": depth_at(k.coin, B),
                         "src": {"liq": "whale.db cex_liq(OKX,Gate,Deribit,dYdX) + shared/coinalyze liq_1m(Binance)", "oi": "m_marks / cex_oi OKX / coinalyze oi_1m",
                                 "depth": "shared/depth/<coin>.jsonl (≤B, ≤60s)", "hl_liq": "whale.db hl_liq (确认延迟, 不触发)"}}
                ev_rows.append(clean(event))
        st_rows.append(clean({"schema": 1, "rec": "delever_state", "coin": k.coin, "ts": B, "liq15_usd": tot, "liq15_long_usd": l, "liq15_short_usd": sh,
                              "cov15": cov, "p99": p99, "p90": p90, "trail_ok_min": n_ok, "hl_liq15_usd": hl15, **oi,
                              "active": S["active"]["id"] if S["active"] else None}))
        k.prune(B - TRAIL - 30 * MIN)
    return st_rows, ev_rows

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--loop", type=int, default=20); ap.add_argument("--once", action="store_true"); a = ap.parse_args()
    pidfile(NAME); st = load_state(NAME, {}); log(NAME, "start pid", os.getpid())
    coins = {c: Coin(c, st.setdefault("coins", {})) for c in CRYPTO}
    while True:
        try:
            target = (now_ms() - LAG) // MIN * MIN
            B = st.get("last_B")
            B = (target - 60 * MIN) if B is None else max(B + MIN, target - 24 * 60 * MIN)
            n = 0
            while B <= target and n < 240:
                for k in coins.values(): k.czoi = cz_oi(k.coin) if n % 30 == 0 or not hasattr(k, "czoi") else k.czoi
                sr, er = step(coins, B, live=True)
                append(F_STATE, sr); append(F_EV, er)
                for e in er: log(NAME, "EVENT", e["rec"], e["coin"], e["ts_iso"])
                st["last_B"] = B; B += MIN; n += 1
            if n: save_state(NAME, st); log(NAME, "processed", n, "minutes up to", iso(st["last_B"]))
        except Exception as e:
            import traceback; log(NAME, "ERR", repr(e)); traceback.print_exc()
        if a.once: break
        time.sleep(a.loop)
main()
