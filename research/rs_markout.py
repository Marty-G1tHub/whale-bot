"""rs_markout: 钱包 post-fill markout 记录器 (HL WebSocket trades, BTC/ETH/HYPE/ZEC)。
只用 WS 订阅 (无 REST, 无 WS post); 每条发送消息 (subscribe / ping) 经 lib/hlrate.py ws 通道记账, 进程上限见 hlrate_config proc_caps.rs_markout。
taker: side 'B' -> users[0](买方) 为 taker, 'A' -> users[1](卖方) 为 taker 【需核实, 每小时 tick test 自检】。
markout_h(bp) = ±(P(t+h)/P(t)-1)*1e4, P(t+h)=同币 ≤t+h 最后成交价; [t,t+h] 内断线 -> null。
每 UTC 小时、每 (coin, addr) 追加写 data/markout/YYYYMMDD.jsonl。预注册 §5。"""
import asyncio, bisect, collections, json, sys, time
sys.path.insert(0, "/workspace/whale-bot/lib")
import hlrate, websockets
from common import *

NAME = "rs_markout"; PROC = "rs_markout"; URL = "wss://api.hyperliquid.xyz/ws"; COINS = CRYPTO
HS = (10, 60, 300); MAXH = 300_000; PING_S = 50

class S:
    seg = []            # [(start_ms, end_ms or None)] 连续连接区间
    px = {c: (collections.deque(), collections.deque()) for c in COINS}   # (times, prices) 近 6 分钟
    pend = collections.deque()   # (t, coin, px, notional, taker, maker, sign, hour)
    agg = {}            # hour -> {(coin, addr): [n_t, notional_t, s10, w10, s60, w60, s300, w300, n_m, notional_m]}
    meta = {}           # hour -> 统计
    last_px = {}; seen_tid = collections.OrderedDict()

def hour_of(t): return t // HOUR * HOUR
def connected_through(t0, t1):
    for a, b in S.seg:
        if a <= t0 and (b is None or b >= t1): return True
    return False

def on_trade(tr):
    coin = tr["coin"]; t = int(tr["time"]); p = float(tr["px"]); sz = float(tr["sz"]); side = tr["side"]; u = tr.get("users") or [None, None]
    tid = tr.get("tid")
    if tid is not None:
        k = (coin, tid)
        if k in S.seen_tid: return
        S.seen_tid[k] = 1
        if len(S.seen_tid) > 200000: S.seen_tid.popitem(last=False)
    h = hour_of(t); m = S.meta.setdefault(h, {"trades": 0, "B_up": 0, "B_dn": 0, "A_up": 0, "A_dn": 0, "by_coin": {}})
    m["trades"] += 1; m["by_coin"][coin] = m["by_coin"].get(coin, 0) + 1
    lp = S.last_px.get(coin)
    if lp is not None and p != lp:
        m[("B" if side == "B" else "A") + ("_up" if p > lp else "_dn")] += 1
    S.last_px[coin] = p
    ts, ps = S.px[coin]
    if ts and t < ts[-1]:   # 订阅快照可能乱序 -> 保持有序
        i = bisect.bisect_right(ts, t); ts.insert(i, t); ps.insert(i, p)
    else: ts.append(t); ps.append(p)
    if side == "B": taker, maker, sign = u[0], u[1], 1
    else: taker, maker, sign = u[1], u[0], -1
    S.pend.append((t, coin, p, p * sz, taker, maker, sign, h))

def price_at(coin, t):
    ts, ps = S.px[coin]
    i = bisect.bisect_right(ts, t) - 1
    return ps[i] if i >= 0 else None

def resolve(now):
    while S.pend and S.pend[0][0] + MAXH + 2000 <= now:
        t, coin, p, notl, taker, maker, sign, h = S.pend.popleft()
        a = S.agg.setdefault(h, {})
        if taker:
            r = a.setdefault((coin, taker), [0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0.0])
            r[0] += 1; r[1] += notl
            for j, hs in enumerate(HS):
                if not connected_through(t, t + hs * 1000): continue
                q = price_at(coin, t + hs * 1000)
                if q is None: continue
                r[2 + 2 * j] += notl * sign * (q / p - 1) * 1e4; r[3 + 2 * j] += notl
        if maker:
            r = a.setdefault((coin, maker), [0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0.0])
            r[8] += 1; r[9] += notl
    cut = now - MAXH - 60_000
    for coin in COINS:
        ts, ps = S.px[coin]
        while ts and ts[0] < cut: ts.popleft(); ps.popleft()

def flush(now):
    """小时 H 的所有成交都已过 300s 窗口 -> 写出"""
    for h in sorted({h for h in list(S.agg) + list(S.meta) if h + HOUR + MAXH + 5000 <= now}):
        a = S.agg.pop(h, {}); m = S.meta.pop(h, {})
        segs = [[x, y] for x, y in S.seg if (y is None or y >= h) and x <= h + HOUR + MAXH]
        rows = [{"schema": 1, "rec": "markout_hour_meta", "hour": h, "hour_iso": iso(h), "written_ms": now, "coins": COINS, "conn_segments": segs,
                 "tick_test": {k: m.get(k, 0) for k in ("B_up", "B_dn", "A_up", "A_dn")}, "trades": m.get("trades", 0), "trades_by_coin": m.get("by_coin", {}),
                 "n_addr_coin": len(a), "src": "HL WS trades (wss://api.hyperliquid.xyz/ws), users=[buyer,seller]"}]
        for (coin, addr), r in a.items():
            rows.append({"rec": "markout_hour", "hour": h, "coin": coin, "addr": addr, "t_n": r[0], "t_notional": round(r[1], 2),
                         "mo10_wsum": round(r[2], 4), "mo10_w": round(r[3], 2), "mo60_wsum": round(r[4], 4), "mo60_w": round(r[5], 2),
                         "mo300_wsum": round(r[6], 4), "mo300_w": round(r[7], 2), "m_n": r[8], "m_notional": round(r[9], 2)})
        p = os.path.join(DATA, "markout", dt.datetime.fromtimestamp(h / 1000, dt.UTC).strftime("%Y%m%d") + ".jsonl")
        append(p, rows); log(NAME, "flush hour", iso(h), "addr-coin rows", len(a), "trades", m.get("trades", 0), "tick", rows[0]["tick_test"])

def send_budget():
    w = hlrate.acquire(1, PROC, ch="ws", max_wait=120)
    return w

async def run():
    backoff = 5
    while True:
        seg = None
        try:
            async with websockets.connect(URL, ping_interval=None, max_size=2**23, open_timeout=20) as ws:
                for c in COINS:
                    await asyncio.to_thread(send_budget)
                    await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))
                seg = [now_ms(), None]; S.seg.append(seg); log(NAME, "connected; subscribed", COINS); backoff = 5
                last_ping = time.time(); last_tick = time.time()
                while True:
                    try: msg = await asyncio.wait_for(ws.recv(), timeout=5)
                    except asyncio.TimeoutError: msg = None
                    if msg:
                        j = json.loads(msg); ch = j.get("channel")
                        if ch == "trades":
                            for tr in j.get("data") or []: on_trade(tr)
                        elif ch == "error":
                            log(NAME, "WS error msg", str(j)[:300])
                            if "rate" in str(j).lower() or "429" in str(j): hlrate.report_429(PROC, "ws")
                    if time.time() - last_ping > PING_S:
                        await asyncio.to_thread(send_budget); await ws.send(json.dumps({"method": "ping"})); last_ping = time.time()
                    if time.time() - last_tick > 5:
                        n = now_ms(); resolve(n); flush(n); last_tick = time.time()
        except Exception as e:
            log(NAME, "ws disconnected:", repr(e)[:300])
            if "429" in repr(e): hlrate.report_429(PROC, "ws")
        finally:
            if seg is not None: seg[1] = now_ms()
            S.seg = [s for s in S.seg if s[1] is None or s[1] > now_ms() - 3 * HOUR]
        await asyncio.sleep(backoff); backoff = min(backoff * 2, 120)

def main():
    pidfile(NAME); log(NAME, "start pid", os.getpid())
    asyncio.run(run())
if __name__ == "__main__": main()
