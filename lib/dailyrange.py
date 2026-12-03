"""日波幅基准（自研设计，非行业标准）：每个品种 = 最近 14 个完整 UTC 日 HL 1d K 线 (高-低)/开 的中位数（%）。
用途：把"关键位/清算逼近/连环清算"的距离按"当天可能走到的幅度"缩放（0.5x=日内，1x=当日）。
行业产品（CoinGlass/Blocklens/Hyperdash/Bookmap）用固定百分比窗口或绝对阈值，没有按 ATR/日波幅缩放；这是本项目的自定义。
数据：HL 公开 candleSnapshot（经 hlrate 限速）；缓存在 /workspace/shared/ranges/daily_range.json，每个 UTC 日刷新一次。
取不到/过期（>36h）→ 返回 None（调用方必须按"不可用"处理，不得猜值）。"""
import json, os, statistics as st, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlrate as H

PATH = "/workspace/shared/ranges/daily_range.json"
COINS = ["BTC", "ETH", "HYPE", "ZEC", "SOL", "xyz:SP500", "xyz:XYZ100", "xyz:GOLD", "xyz:CL"]
N_DAYS = 14
MAX_AGE_S = 36 * 3600
RETRY_S = 600
URL = "https://api.hyperliquid.xyz/info"
_cache = [None, 0.0]


def _post(body, proc):
    H.acquire(H.weight_of(body), proc, "rest", max_wait=20)
    r = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(r, timeout=20))
    H.add_extra(H.extra_weight(body, d), proc, "rest")
    return d


def compute(coin, proc="dailyrange", now_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    cs = _post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d", "startTime": now_ms - 21 * 86400000, "endTime": now_ms}}, proc)
    days = [c for c in cs if int(c["T"]) < now_ms and float(c["v"]) > 0 and float(c["o"]) > 0][-N_DAYS:]
    if len(days) < 10:
        return None
    rp = [(float(c["h"]) - float(c["l"])) / float(c["o"]) * 100 for c in days]
    return {"pct": round(st.median(rp), 4), "n_days": len(rp), "min": round(min(rp), 3), "max": round(max(rp), 3),
            "first_day_ms": int(days[0]["t"]), "last_day_ms": int(days[-1]["t"])}


def load():
    try:
        m = os.path.getmtime(PATH)
        if _cache[0] is None or m != _cache[1]:
            _cache[0] = json.load(open(PATH)); _cache[1] = m
        return _cache[0]
    except (OSError, ValueError):
        return None


def get(coin, now=None):
    """返回 {pct, n_days, ...} 或 None。"""
    d = load(); now = time.time() if now is None else now
    if not d: return None
    r = (d.get("coins") or {}).get(coin)
    if not r or not r.get("pct") or now - r.get("computed_ts", 0) > MAX_AGE_S: return None
    return r


def pct(coin, now=None):
    r = get(coin, now); return r["pct"] if r else None


def refresh(force=False, proc="dailyrange", coins=None, log=print):
    """每个 UTC 日刷新一次；单个品种失败保留旧值（旧值过期后 get() 自然返回 None）。"""
    now = time.time(); day = time.strftime("%Y-%m-%d", time.gmtime(now))
    d = load() or {}
    if not force and d.get("utc_day") == day and all(c in (d.get("coins") or {}) for c in (coins or COINS)):
        return d
    if not force and d.get("utc_day") == day and now - d.get("last_attempt_ts", 0) < RETRY_S:
        return d                                    # 今天已试过、部分品种失败：10 分钟内不重试（不拖慢调用方循环）
    out = {"utc_day": day, "last_attempt_ts": int(now), "method": "median of last %d complete UTC-day HL 1d candles (high-low)/open %%; own design, not industry standard" % N_DAYS,
           "coins": dict(d.get("coins") or {})}
    for c in (coins or COINS):
        try:
            r = compute(c, proc)
            if r: r["computed_ts"] = int(now); out["coins"][c] = r
            else: log("dailyrange: %s 完整日 K 不足，不更新" % c)
        except Exception as e:
            log("dailyrange: %s 获取失败 %s" % (c, str(e)[:120]))
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp%d" % os.getpid()
    json.dump(out, open(tmp, "w"), indent=1); os.replace(tmp, PATH)
    _cache[0] = None
    return out


if __name__ == "__main__":
    r = refresh(force="--force" in sys.argv)
    for c, v in r["coins"].items(): print(c, v["pct"], v["n_days"])
