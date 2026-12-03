"""price_move detector (analysis only: no orders, no keys, no network).

Input  : per-coin 1-minute close series (live: last HL mid of each minute from
         /workspace/shared/depth/<coin>.jsonl, 20s samples; backtest: OKX/HL 1m candles).
Output : alert dicts (kind='price_move', tier in {strong, watch}, escalation bool).

Design
  z_w(t)  = ln(P_t / P_{t-w}) / (sigma1m(t-w) * sqrt(w)),  w in {5,15,30} minutes
  sigma1m = std of 1-minute log returns over the trailing 24h that ENDS at t-w
            (the evaluated window itself is excluded, so a move cannot inflate its own vol).
  A move must also exceed a minimum absolute size (bps) -> avoids alerts in dead-quiet regimes.
  strong : max_w z >= z_strong[w] and |ret| >= min_bps[w], or
           sync: >=2 crypto coins same direction with z >= z_sync (and bps >= sync_min_bps[w]).
  watch  : z >= z_watch[w] and bps >= watch_min_bps[w]  (summary only, not pushed).
  Dedup (per coin+direction, strong and watch tracked separately):
           cooldown 30 min; ONE escalation may break it: price has moved further in the same
           direction by >= esc_z * sigma1m * sqrt(15) AND >= esc_min_bps beyond the price at the last alert.
           After an escalation the cooldown restarts and no second escalation until a normal alert.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field, replace
import numpy as np

WINDOWS = (5, 15, 30)
CRYPTO = ("BTC", "ETH", "HYPE", "ZEC")   # watchlist 2026-10-27 (SOL dropped)


@dataclass(frozen=True)
class Params:
    z_strong: dict = field(default_factory=lambda: {5: 4.0, 15: 4.0, 30: 4.0})
    z_watch: dict = field(default_factory=lambda: {5: 2.8, 15: 2.8, 30: 2.8})
    z_sync: float = 2.5
    sync_windows: tuple = (5, 15, 30)   # windows on which the sync path may fire
    sync_min_coins: int = 2      # how many crypto coins must move together (same dir, same window) for the sync path
    min_bps: dict = field(default_factory=lambda: {5: 25.0, 15: 35.0, 30: 45.0})
    watch_min_bps: dict = field(default_factory=lambda: {5: 15.0, 15: 20.0, 30: 25.0})
    sync_min_bps: dict = field(default_factory=lambda: {5: 15.0, 15: 25.0, 30: 30.0})
    # Optional per-coin absolute floors: floor_bps = floor_k * sigma_ref[coin] * sqrt(w) * 1e4, with sigma_ref = median
    # per-minute log-vol of that coin over the calibration sample. If a coin is missing from sigma_ref, the fixed
    # min_bps / watch_min_bps / sync_min_bps dicts above are used.
    sigma_ref: dict = field(default_factory=dict)
    floor_k: float = 2.0
    watch_floor_k: float = 1.2
    sync_floor_k: float = 1.3
    cooldown_min: int = 30
    esc_z: float = 3.0
    esc_min_bps: float = 15.0
    vol_lookback: int = 1440
    vol_min_periods: int = 720


def window_stats(close: np.ndarray, p: Params, windows=WINDOWS, bar_min: int = 1):
    """close: closes on a regular grid of `bar_min`-minute bars, NaN where missing.
    Returns {w: (sigma_per_min_at_window_start, ret, z)} aligned to close index (w in minutes).
    sigma_per_min = std(bar log-returns over trailing 24h ending at the window START) / sqrt(bar_min)."""
    import pandas as pd
    c = pd.Series(close, dtype=float)
    r1 = np.log(c).diff()
    roll = r1.rolling(p.vol_lookback // bar_min, min_periods=p.vol_min_periods // bar_min).std() / math.sqrt(bar_min)
    out = {}
    for w in windows:
        k = w // bar_min
        sig = roll.shift(k)
        ret = np.log(c / c.shift(k))
        z = ret / (sig * math.sqrt(w))
        out[w] = (sig.to_numpy(), ret.to_numpy(), z.to_numpy())
    return out


def median_sigma(close, p: Params, bar_min: int = 1):
    import pandas as pd
    r1 = np.log(pd.Series(close, dtype=float)).diff()
    roll = r1.rolling(p.vol_lookback // bar_min, min_periods=p.vol_min_periods // bar_min).std() / math.sqrt(bar_min)
    return float(np.nanmedian(roll.to_numpy()))


def _floor(p: Params, coin, w, kind):
    """kind in {'strong','watch','sync'} -> absolute min move in bps."""
    if coin in p.sigma_ref:
        k = {"strong": p.floor_k, "watch": p.watch_floor_k, "sync": p.sync_floor_k}[kind]
        return k * p.sigma_ref[coin] * math.sqrt(w) * 1e4
    return {"strong": p.min_bps, "watch": p.watch_min_bps, "sync": p.sync_min_bps}[kind][w]


def _dir(x):
    return 1 if x > 0 else -1


class Dedup:
    """Cooldown + single escalation per (coin, direction, tier-class)."""

    def __init__(self, p: Params):
        self.p = p
        self.state = {}  # key -> dict(t, px, escalated)

    def admit(self, key, t_min, px, sigma1m, ret_dir):
        """t_min: minute index/timestamp in minutes. Returns None | 'new' | 'escalation'."""
        st = self.state.get(key)
        if st is None or t_min - st["t"] >= self.p.cooldown_min:
            self.state[key] = dict(t=t_min, px=px, escalated=False)
            return "new"
        if st["escalated"]:
            return None
        ext_bps = ret_dir * math.log(px / st["px"]) * 1e4
        need = max(self.p.esc_min_bps, self.p.esc_z * sigma1m * math.sqrt(15) * 1e4)
        if ext_bps >= need:
            self.state[key] = dict(t=t_min, px=px, escalated=True)
            return "escalation"
        return None


def evaluate_minute(i, coins, stats, close, p: Params, windows=WINDOWS):
    """Raw (pre-dedup) candidates at grid index i. Returns list of dict(coin, dir, tier, w, z, bps, sync_n)."""
    cand = {}
    for c in coins:
        for w in windows:
            sig, ret, z = stats[c][w]
            zi, ri = z[i], ret[i]
            if not (np.isfinite(zi) and np.isfinite(ri)):
                continue
            cand.setdefault(c, []).append((w, float(zi), float(ri) * 1e4, float(sig[i])))
    out = []
    # sync counts (crypto only): per window & direction, coins with |z|>=z_sync and bps >= sync_min
    sync = {}
    for w in windows:
        for d in (1, -1):
            sync[(w, d)] = sum(
                1 for c in coins if c in CRYPTO and any(
                    ww == w and _dir(zz) == d and abs(zz) >= p.z_sync and abs(bb) >= _floor(p, c, w, 'sync')
                    for ww, zz, bb, _ in cand.get(c, [])))
    for c, lst in cand.items():
        best = {}
        for w, zz, bb, sg in lst:
            d = _dir(zz)
            strong = abs(zz) >= p.z_strong[w] and abs(bb) >= _floor(p, c, w, 'strong')
            sy = c in CRYPTO and w in p.sync_windows and sync[(w, d)] >= p.sync_min_coins and abs(zz) >= p.z_sync and abs(bb) >= _floor(p, c, w, 'sync')
            watch = abs(zz) >= p.z_watch[w] and abs(bb) >= _floor(p, c, w, 'watch')
            tier = "strong" if (strong or sy) else ("watch" if watch else None)
            if tier is None:
                continue
            key = d
            rank = (tier == "strong", abs(zz))
            if key not in best or rank > best[key][0]:
                best[key] = (rank, dict(coin=c, dir=d, tier=tier, w=w, z=zz, bps=bb, sigma1m=sg,
                                        sync_n=sync[(w, d)], via_sync=bool(sy and not strong)))
        out.extend(v[1] for v in best.values())
    return out


def step(i, coins, stats, close_by_coin, p: Params, dd: Dedup, t_min, bar_close_ms):
    """One grid index through evaluate_minute + Dedup. Shared by run() (backtest) and price_move_live (live).
    t_min: minute timestamp of bar i used for cooldowns; bar_close_ms: epoch ms stamped as alert ts."""
    out = []
    for cand in evaluate_minute(i, coins, stats, close_by_coin, p):
        c, d, tier = cand["coin"], cand["dir"], cand["tier"]
        px = float(close_by_coin[c][i])
        st = dd.state.get((c, d, "strong"))
        if tier == "watch" and st is not None and (t_min - st["t"]) < p.cooldown_min:
            continue  # a strong push already covers this direction
        res = dd.admit((c, d, tier), t_min, px, cand["sigma1m"], d)
        if res is None:
            continue
        out.append(dict(kind="price_move", tier=tier, escalation=(res == "escalation"),
                        coin=c, direction="up" if d > 0 else "down", window_min=cand["w"],
                        z=round(cand["z"], 2), move_bps=round(cand["bps"], 1),
                        sync_n=cand["sync_n"], via_sync=cand["via_sync"],
                        px_now=px, ts=int(bar_close_ms), idx=i))
    return out


def run(ts_min, close_by_coin: dict, p: Params | None = None, start_i=0, end_i=None, coins=None, stats=None, bar_min=1):
    """Replay minute by minute. ts_min: array of epoch-ms of the grid (1-min spacing).
    Returns list of alert dicts (post-dedup), each with ts (epoch ms of bar close time = bar open + 60s)."""
    p = p or Params()
    coins = coins or list(close_by_coin)
    stats = stats or {c: window_stats(close_by_coin[c], p, bar_min=bar_min) for c in coins}
    n = len(ts_min)
    end_i = n if end_i is None else end_i
    dd = Dedup(p)
    alerts = []
    for i in range(max(start_i, 0), end_i):
        alerts.extend(step(i, coins, stats, close_by_coin, p, dd, i * bar_min, int(ts_min[i]) + bar_min * 60_000))
    return alerts


def merge_pushes(alerts, merge_min=5):
    """Strong crypto alerts firing within merge_min of each other (any coin) -> ONE chart/push.
    Non-crypto (xyz: GOLD/SP500/XYZ100/CL) strong alerts are separate pushes. Returns list of dict(ts, coins, group)."""
    pushes = []
    cr = sorted([a for a in alerts if a["tier"] == "strong" and a["coin"] in CRYPTO], key=lambda a: a["ts"])
    cur = None
    for a in cr:
        if cur and a["ts"] - cur["ts_last"] <= merge_min * 60_000:
            cur["coins"].add(a["coin"]); cur["ts_last"] = a["ts"]
        else:
            cur = dict(ts=a["ts"], ts_last=a["ts"], coins={a["coin"]}, group="crypto", first=a); pushes.append(cur)
    for a in alerts:
        if a["tier"] == "strong" and a["coin"] not in CRYPTO:
            pushes.append(dict(ts=a["ts"], ts_last=a["ts"], coins={a["coin"]}, group="xyz", first=a))
    return sorted(pushes, key=lambda x: x["ts"])


def cap_binding(pushes, cap_per_hour=2):
    """Sliding-hour check: number of pushes that would be dropped by a rolling 'cap per 60 min' budget."""
    sent, dropped = [], 0
    for p in pushes:
        sent = [t for t in sent if p["ts"] - t < 3_600_000]
        if len(sent) >= cap_per_hour:
            dropped += 1
        else:
            sent.append(p["ts"])
    return dropped


LIVE_NAME = {"BTC": "BTC", "ETH": "ETH", "HYPE": "HYPE", "ZEC": "ZEC",
             "GOLD": "xyz:GOLD", "SP500": "xyz:SP500", "XYZ100": "xyz:XYZ100", "CL": "xyz:CL"}


def to_alert(a, close, ts_min, bar_min=1, source="quant-bot/fusion/price_move", lookback_bars=None, as_of_ms=None):
    """Convert an internal alert dict (from run()) to the agreed alerts.jsonl contract. PURE: writes nothing.
    direction 'up'/'down' is authoritative; move_pct signed (+up, -down) consistent with direction. No 'side' field."""
    coin, i, w = a["coin"], a["idx"], a["window_min"]
    k = w // bar_min
    start_px = float(close[coin][i - k])
    lb = lookback_bars or (1440 // bar_min)
    seg = np.asarray(close[coin][max(0, i - lb):i + 1], dtype=float)
    present = int(np.isfinite(seg).sum())
    move_pct = round(a["move_bps"] / 100.0, 3)
    assert (move_pct > 0) == (a["direction"] == "up")
    live = LIVE_NAME.get(coin, coin)
    esc = a["escalation"]
    ts = a["ts"]  # run() already stamps alerts with the bar CLOSE (= open label + bar_min = earliest fire time)
    arrow = "上涨" if a["direction"] == "up" else "下跌"
    summary = ("%s %d分钟%s %+.2f%%（%.1fσ，%s%s）；起点 %s → 现价 %s；波动基准=近24h 1分钟收益标准差（%d 根样本，覆盖 %.0f%%）；"
               "仅价格异动，不含大户/盘口确认，不构成方向建议"
               % (live, w, arrow, move_pct, abs(a["z"]), "强" if a["tier"] == "strong" else "观察",
                  "·升级(行情进一步扩大)" if esc else ("·多币同步" if a.get("via_sync") else ""),
                  start_px, a["px_now"], present, present / max(1, len(seg)) * 100))
    return {
        "id": "price_move:%s:%s:%s:%d%s" % (live, a["direction"], a["tier"], ts // 1000, ":esc" if esc else ""),
        "ts": ts, "coin": live, "kind": "price_move", "tier": a["tier"], "escalation": bool(esc),
        "direction": a["direction"], "move_pct": move_pct, "window_min": w, "z": a["z"],
        "px_now": a["px_now"], "levels": [start_px, a["px_now"]],
        "as_of": as_of_ms if as_of_ms is not None else ts, "source": source,
        "sample_n": present,
        "coverage": {"available": True, "bars_present_frac": round(present / max(1, len(seg)), 4),
                     "bar_min": bar_min, "sync_n": a.get("sync_n"), "via_sync": bool(a.get("via_sync"))},
        "summary": summary,
    }


# ---- frozen calibration profiles ----
# Option "A" (= calib_today3.py bundle "LATE"), chosen by Marty 2026-10-29, frozen 2026-10-29.
# Fit on OKX 1m 2026-09-26..10-27 (30.01 eval days). Backtest: 5.80 pushes/day total (crypto+GOLD, 2/h cap drops 14.9%).
# CAVEAT: thresholds were reverse-fitted to ONE event (10-27 18:15-18:47 CST); margins are thin (BTC/ETH ~0.23-0.27 sigma,
# GOLD ~0.78 sigma above threshold). SP500/XYZ100/CL reuse the GOLD thresholds and were never calibrated on their own.
# SIGMA_REF: median trailing-24h per-minute log-return sigma (pm.median_sigma, default Params) over the calibration
# sample. BTC/ETH/HYPE/ZEC/GOLD from OKX 1m (data/okx_*_1m.csv, 09-26..10-27); SP500/XYZ100/CL from HL 1m
# (data/hl_*_1m.csv, 10-24..10-27, same values run_crosscheck.py used: 0.918 / 1.502 / 3.414 bps).
SIGMA_REF = {
    "BTC": 0.00045269595480916004, "ETH": 0.000624209057515297, "HYPE": 0.0008422133168287985,
    "ZEC": 0.0015302423671781534, "GOLD": 0.00024212270719456132,
    "SP500": 9.184446403415333e-05, "XYZ100": 0.00015020415923968622, "CL": 0.0003414286357759262,
}
FROZEN_ON = "2026-10-29"
FROZEN_PROFILE = "A (calib_today3 LATE)"


def chosen_crypto_params(sigma_ref=None):
    """BTC/ETH/HYPE/ZEC, option A: single-coin strong z>=6 on 5/15/30m with floor 2.5*sigma_ref*sqrt(w);
    sync strong = >=2 crypto coins same direction on the 15m window with z>=3.0 and floor 2.5*sigma_ref*sqrt(15);
    watch z>=3.5 (floor 1.2); escalation >= max(15 bps, 5*sigma*sqrt(15)). Run all crypto coins in ONE call (sync path)."""
    sr = dict(SIGMA_REF) if sigma_ref is None else sigma_ref
    return Params(z_strong={5: 6.0, 15: 6.0, 30: 6.0}, z_watch={5: 3.5, 15: 3.5, 30: 3.5},
                  z_sync=3.0, sync_min_coins=2, sync_windows=(15,), floor_k=2.5, sync_floor_k=2.5,
                  watch_floor_k=1.2, esc_z=5.0, esc_min_bps=15.0, sigma_ref=sr)


def chosen_xyz_params(sigma_ref=None):
    """xyz GOLD (and, uncalibrated, SP500/XYZ100/CL), option A: strong only on the 5m window z>=5.5 with floor
    3.0*sigma_ref*sqrt(5); 15/30m strong disabled (z 99); no sync path; watch z>=3.0 all windows (floor 1.8);
    escalation >= max(10 bps, 5*sigma*sqrt(15))."""
    sr = dict(SIGMA_REF) if sigma_ref is None else sigma_ref
    return Params(z_strong={5: 5.5, 15: 99.0, 30: 99.0}, z_watch={5: 3.0, 15: 3.0, 30: 3.0},
                  z_sync=99.0, sync_min_coins=99, sync_windows=(), floor_k=3.0, sync_floor_k=3.0,
                  watch_floor_k=1.8, esc_z=5.0, esc_min_bps=10.0, sigma_ref=sr)


# ───────────── xyz 重开保护（Marty 2026-10-29 10:57 CST 批准）─────────────
# trade.xyz 规格（docs.trade.xyz Specification Index，SP500/XYZ100/GOLD/WTIOIL(CL)）：外部报价时段 周日 18:00 ET → 周五 17:00 ET，
# 周一至周四 17:00–18:00 ET 日维护（期间及周末为 HL 内部订单簿定价）；期货假日闭市跟随 CME，恢复时刻同样是 18:00 ET。
# HL xyz 本身 24/7 成交，1m/5m candle 无缺口（10-10..10-27 实测无 >15 分钟缺口），所以无法从 candle 缺失判断重开；
# 用上述时刻表，并已用 HL 5m 波动实测核对：周日 18 时 ET 5m 振幅中位数跳升（GOLD 1.6→4.0 bps，XYZ100 2.6→5.8，SP500 2.4→4.5，CL 5.0→13.1），
# 周一至周四 17 时 ET 低谷（GOLD 周三 0.2）、18 时回升。
# 规则：周日–周四 每个 18:00 ET 起 REOPEN_GUARD_MIN 分钟内（以 bar 收盘时间判断）的 xyz 告警仍检测、写出，但标 push_suppressed="reopen_guard"，不推 TG。
# 18:00 ET 换算：EDT 期间 = 06:00 CST，EST 期间（2026-11-01 起）= 07:00 CST。
from datetime import datetime as _dt, timedelta as _td
try:
    from zoneinfo import ZoneInfo as _ZI
    REOPEN_TZ = _ZI("America/New_York")
except Exception:  # pragma: no cover
    REOPEN_TZ = None
REOPEN_HOUR_ET = 18
REOPEN_GUARD_MIN = 120
REOPEN_GUARD_COINS = ("GOLD", "SP500", "XYZ100", "CL")   # 内部名；实盘名为 xyz:<name>


def reopen_guard(ts_ms, guard_min=REOPEN_GUARD_MIN):
    """ts_ms = bar 收盘 UTC ms。处于重开保护期返回 dict，否则 None。时区库缺失时抛错（不静默放行）。"""
    if REOPEN_TZ is None:
        raise RuntimeError("zoneinfo America/New_York unavailable")
    t = _dt.fromtimestamp(ts_ms / 1000, REOPEN_TZ)
    reopen = t.replace(hour=REOPEN_HOUR_ET, minute=0, second=0, microsecond=0)
    if t < reopen:
        reopen = (t - _td(days=1)).replace(hour=REOPEN_HOUR_ET, minute=0, second=0, microsecond=0)
    if reopen.weekday() not in (6, 0, 1, 2, 3):        # 周日=weekly，周一~周四=daily；周五/六 18:00 无重开
        return None
    el = (t - reopen).total_seconds() / 60
    if not (0 <= el < guard_min):
        return None
    ro = int(reopen.timestamp() * 1000)
    return {"reason": "reopen_guard", "reopen": "weekly" if reopen.weekday() == 6 else "daily",
            "reopen_ts": ro, "guard_until_ts": ro + guard_min * 60000, "minutes_since_reopen": round(el, 1),
            "rule": "18:00 America/New_York Sun-Thu + %d min" % guard_min}


def is_guarded(coin, ts_ms):
    base = coin.split(":", 1)[-1]
    return base in REOPEN_GUARD_COINS and reopen_guard(ts_ms) is not None
