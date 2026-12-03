#!/usr/bin/env python3
"""Coinalyze 币安 USDT 永续采集器（只读分析；不下单）。

这是 Coinalyze key 的唯一轮询方（Whale Bot 只读本目录输出）。
文档 https://api.coinalyze.net/v1/doc/ ：40 calls/min/key；每个 symbol 计 1 次调用；429 带 Retry-After(秒)。
本采集器自限 <= BUDGET_PER_MIN（滑动 60s 窗口，默认 28），实际约 20.8/min（峰值 24）。

原则：缺失即 null，绝不补数；交易所/Coinalyze 时间戳原样保存，另附 fetch_ts。
密钥从 secrets/coinalyze.env 读取，绝不打印/写日志（URL 不带 key，走 header）。
"""
import argparse, collections, json, os, sys, time, urllib.error, urllib.parse, urllib.request
import logcap

BASE = "https://api.coinalyze.net/v1/"
KEY_FILE = "/workspace/shared/secrets/coinalyze.env"
OUT = "/workspace/shared/coinalyze"
SYMBOLS = ["BTCUSDT_PERP.A", "ETHUSDT_PERP.A", "HYPEUSDT_PERP.A", "ZECUSDT_PERP.A"]
COIN_OF = {"BTCUSDT_PERP.A": "BTC", "ETHUSDT_PERP.A": "ETH", "HYPEUSDT_PERP.A": "HYPE", "ZECUSDT_PERP.A": "ZEC"}
BUDGET_PER_MIN = 28          # 硬上限（文档 40，留余量）
CYCLE_S = 60
LSR_EVERY = 5                # 1min 多空比对币安返回空（实测），用 5min，每 5 个周期拉一次
HIST_WINDOW_S = 900          # 每次历史请求回看 15 分钟（覆盖短暂中断；去重后写入）
BACKFILL_S = 6 * 3600        # 启动时回填 6h（Coinalyze 日内只保留 1500-2000 点）


def load_key(path=KEY_FILE):
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("COINALYZE_API_KEY="):
                v = line.split("=", 1)[1].strip().strip("'\"")
                if v:
                    return v
    raise RuntimeError("COINALYZE_API_KEY not found in key file")


class Budget:
    """滑动 60s 窗口的调用计数（单位=symbol 数）。"""
    def __init__(self, per_min, clock=time.time, sleep=time.sleep):
        self.per_min, self.clock, self.sleep = per_min, clock, sleep
        self.events = collections.deque()  # (ts, units)

    def used(self, now=None):
        now = self.clock() if now is None else now
        while self.events and now - self.events[0][0] >= 60:
            self.events.popleft()
        return sum(u for _, u in self.events)

    def wait_for(self, units):
        if units > self.per_min:
            raise ValueError("request larger than budget")
        while self.used() + units > self.per_min:
            self.sleep(max(0.5, 60 - (self.clock() - self.events[0][0]) + 0.1))
        self.events.append((self.clock(), units))


class Client:
    def __init__(self, key, budget, stats):
        self.key, self.budget, self.stats = key, budget, stats

    def get(self, path, params, units):
        for attempt in range(3):
            self.budget.wait_for(units)
            url = BASE + path + "?" + urllib.parse.urlencode(params, safe=",")
            req = urllib.request.Request(url, headers={"api_key": self.key, "User-Agent": "quant-bot-fusion/1"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    self.stats["calls"] += units
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    ra = e.headers.get("Retry-After")
                    try:
                        wait = float(ra)
                    except (TypeError, ValueError):
                        wait = 60.0
                    self.stats["http_429"] += 1
                    self.stats["last_429"] = {"ts": int(time.time() * 1000), "endpoint": path, "retry_after": ra}
                    log("429 on %s, Retry-After=%s, sleeping %.0fs" % (path, ra, wait))
                    time.sleep(wait + 1)
                    continue
                raise RuntimeError("HTTP %d on %s" % (e.code, path))
        raise RuntimeError("429 x3 on %s" % path)


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def fnum(v):
    """Coinalyze 数值原样；非数值→None（不补数）。"""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def by_symbol(rows):
    return {r.get("symbol"): r for r in (rows or []) if isinstance(r, dict)}


def append_jsonl(path, recs):
    if not recs:
        return
    with open(path, "a") as f:
        for r in recs:
            f.write(json.dumps(r, allow_nan=False) + "\n")


def atomic_json(path, obj):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, allow_nan=False)
    os.replace(tmp, path)


GRACE_S = 20                 # bar 收盘后再等 20s 才落盘，避免 Coinalyze 入库延迟导致写入不完整的 bar


def closed_bars(history, interval_s, now_s, last_t, grace_s=GRACE_S):
    """只保留已收盘（t+interval+grace<=now）且 t>last_t 的 bar，按 t 升序。"""
    out = []
    for h in sorted(history or [], key=lambda x: x.get("t") or 0):
        t = h.get("t")
        if isinstance(t, int) and t > (last_t or 0) and t + interval_s + grace_s <= now_s:
            out.append(h)
    return out


def last_rec_in(path):
    """读 jsonl 最后一行（重启续写去重 / 恢复 latest 中的 last_closed）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 4096))
            lines = f.read().decode().strip().splitlines()
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError, IndexError):
        return None


def last_t_in(path):
    r = last_rec_in(path)
    return r.get("t") if isinstance(r, dict) else None


def liq_window(bars, now_s, minutes):
    """近 N 分钟（已收盘 bar）清算额求和。Coinalyze 对无清算的分钟不返回 bar（实测），
    因此只在窗口完全落在我们已有数据覆盖范围内时给值，否则 null。"""
    lo = (now_s // 60) * 60 - minutes * 60
    sel = [b for b in bars if b["t"] >= lo]
    return {"minutes": minutes, "long_usd": round(sum(b["long_usd"] or 0 for b in sel), 2),
            "short_usd": round(sum(b["short_usd"] or 0 for b in sel), 2), "n_bars": len(sel)}


class Collector:
    def __init__(self, client, out=OUT, symbols=SYMBOLS):
        self.c, self.out, self.symbols = client, out, symbols
        os.makedirs(os.path.join(out, "latest"), exist_ok=True)
        self.files = {s: {k: os.path.join(out, "%s.%s.jsonl" % (s, k)) for k in ("snapshot", "oi_1m", "liq_1m", "lsr_5m")}
                      for s in symbols}
        self.last_t = {s: {k: last_t_in(p) for k, p in fs.items() if k != "snapshot"} for s, fs in self.files.items()}
        self.liq_recent = {s: collections.deque(maxlen=120) for s in symbols}
        self.lsr_last = {s: last_rec_in(self.files[s]["lsr_5m"]) for s in symbols}
        self.oi_last = {s: last_rec_in(self.files[s]["oi_1m"]) for s in symbols}
        self.cover_start = None   # 本进程清算数据连续覆盖起点（秒）
        self.liq_ok_s = None
        self.lsr_polled = False
        self.cycle = 0
        self.errors = collections.deque(maxlen=20)

    def _try(self, name, fn):
        try:
            return fn(), None
        except Exception as e:
            msg = "%s: %s" % (name, e)
            self.errors.append({"ts": int(time.time() * 1000), "err": msg})
            log("ERR " + msg)
            return None, msg

    def run_cycle(self, first=False):
        syms = ",".join(self.symbols)
        n = len(self.symbols)
        fetch_ts = int(time.time() * 1000)
        now_s = fetch_ts // 1000
        win = BACKFILL_S if first else HIST_WINDOW_S
        oi, e1 = self._try("open-interest", lambda: by_symbol(self.c.get("open-interest", {"symbols": syms, "convert_to_usd": "true"}, n)))
        fr, e2 = self._try("funding-rate", lambda: by_symbol(self.c.get("funding-rate", {"symbols": syms}, n)))
        pfr, e3 = self._try("predicted-funding-rate", lambda: by_symbol(self.c.get("predicted-funding-rate", {"symbols": syms}, n)))
        hp = {"symbols": syms, "interval": "1min", "from": now_s - win, "to": now_s}
        oih, e4 = self._try("open-interest-history", lambda: by_symbol(self.c.get("open-interest-history", dict(hp, convert_to_usd="true"), n)))
        liqh, e5 = self._try("liquidation-history", lambda: by_symbol(self.c.get("liquidation-history", dict(hp, convert_to_usd="true"), n)))
        lsrh, e6 = None, None
        if first or self.cycle % LSR_EVERY == 0:
            lp = {"symbols": syms, "interval": "5min", "from": now_s - (BACKFILL_S if first else 3600), "to": now_s}
            lsrh, e6 = self._try("long-short-ratio-history", lambda: by_symbol(self.c.get("long-short-ratio-history", lp, n)))
        if liqh is not None:
            # 若上次成功拉取距今超过回看窗口，中间可能有缺口 → 覆盖起点重置
            if self.cover_start is None or self.liq_ok_s is None or now_s - self.liq_ok_s > win - 60:
                self.cover_start = now_s - win
            self.liq_ok_s = now_s
        self.lsr_polled = lsrh is not None or e6 is not None
        self.cycle += 1
        errs = [e for e in (e1, e2, e3, e4, e5, e6) if e]
        for s in self.symbols:
            self._write_symbol(s, fetch_ts, now_s, oi, fr, pfr, oih, liqh, lsrh)
        return errs

    def _write_symbol(self, s, fetch_ts, now_s, oi, fr, pfr, oih, liqh, lsrh):
        def cur(d):
            if d is None:
                return {"value": None, "update_ms": None, "ok": False}
            r = d.get(s)
            if not r:
                return {"value": None, "update_ms": None, "ok": False}
            return {"value": fnum(r.get("value")), "update_ms": r.get("update") if isinstance(r.get("update"), int) else None, "ok": True}
        snap = {"fetch_ts": fetch_ts, "symbol": s, "coin": COIN_OF.get(s),
                "oi_usd": cur(oi), "funding_rate_pct": cur(fr), "predicted_funding_rate_pct": cur(pfr)}
        append_jsonl(self.files[s]["snapshot"], [snap])
        lt = self.last_t[s]
        if oih is not None and s in oih:
            new = closed_bars(oih[s].get("history"), 60, now_s, lt.get("oi_1m"))
            recs = [{"t": b["t"], "fetch_ts": fetch_ts, "o": fnum(b.get("o")), "h": fnum(b.get("h")),
                     "l": fnum(b.get("l")), "c": fnum(b.get("c"))} for b in new]
            append_jsonl(self.files[s]["oi_1m"], recs)
            if recs:
                lt["oi_1m"] = recs[-1]["t"]
                self.oi_last[s] = recs[-1]
        if liqh is not None and s in liqh:
            new = closed_bars(liqh[s].get("history"), 60, now_s, lt.get("liq_1m"))
            recs = [{"t": b["t"], "fetch_ts": fetch_ts, "long_usd": fnum(b.get("l")), "short_usd": fnum(b.get("s"))} for b in new]
            append_jsonl(self.files[s]["liq_1m"], recs)
            if recs:
                lt["liq_1m"] = recs[-1]["t"]
            # 内存窗口：用本次返回的全部已收盘 bar（含之前已写过的），保证重启后也有窗口
            allb = closed_bars(liqh[s].get("history"), 60, now_s, None)
            known = {b["t"] for b in self.liq_recent[s]}
            for b in allb:
                if b["t"] not in known:
                    self.liq_recent[s].append({"t": b["t"], "long_usd": fnum(b.get("l")), "short_usd": fnum(b.get("s"))})
            self.liq_recent[s] = collections.deque(sorted(self.liq_recent[s], key=lambda x: x["t"])[-120:], maxlen=120)
        if lsrh is not None and s in lsrh:
            new = closed_bars(lsrh[s].get("history"), 300, now_s, lt.get("lsr_5m"))
            recs = [{"t": b["t"], "fetch_ts": fetch_ts, "ratio": fnum(b.get("r")), "long_pct": fnum(b.get("l")),
                     "short_pct": fnum(b.get("s"))} for b in new]
            append_jsonl(self.files[s]["lsr_5m"], recs)
            if recs:
                lt["lsr_5m"] = recs[-1]["t"]
                self.lsr_last[s] = recs[-1]
        latest = dict(snap)
        latest["oi_1m_last_closed"] = self.oi_last[s]
        latest["lsr_5m_last_closed"] = self.lsr_last[s]
        liq = {}
        bars = list(self.liq_recent[s])
        for m in (5, 15, 60):
            lo = (now_s // 60) * 60 - m * 60
            covered = liqh is not None and self.cover_start is not None and self.cover_start <= lo
            liq["%dm" % m] = liq_window(bars, now_s, m) if covered else None
        latest["liquidations_closed_window"] = liq
        latest["liq_1m_last_bar"] = bars[-1] if bars else None
        latest["history_fetch_ok"] = {"oi_1m": oih is not None, "liq_1m": liqh is not None,
                                      "lsr_5m": (lsrh is not None) if self.lsr_polled else None}
        atomic_json(os.path.join(self.out, "latest", "%s.json" % s), latest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=float, default=CYCLE_S)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--pidfile")
    a = ap.parse_args()
    if a.pidfile:
        open(a.pidfile, "w").write(str(os.getpid()))
    stats = {"calls": 0, "http_429": 0, "last_429": None}
    budget = Budget(BUDGET_PER_MIN)
    col = Collector(Client(load_key(), budget, stats))
    started = int(time.time() * 1000)
    first = True
    while True:
        logcap.rotate_own_stdout()
        t0 = time.time()
        errs = col.run_cycle(first=first)
        first = False
        atomic_json(os.path.join(OUT, "status.json"), {
            "pid": os.getpid(), "started_ts": started, "last_cycle_ts": int(t0 * 1000),
            "last_cycle_ok": not errs, "last_cycle_errors": errs, "recent_errors": list(col.errors),
            "cycle_s": a.loop, "cycles": col.cycle, "symbols": col.symbols,
            "calls_total": stats["calls"], "calls_last_60s": budget.used(),
            "budget_per_min": BUDGET_PER_MIN, "doc_limit_per_min": 40,
            "http_429_total": stats["http_429"], "last_429": stats["last_429"],
            "source": "Coinalyze API v1 (exchange code A = Binance)"})
        log("cycle %d ok=%s calls_60s=%d total=%d" % (col.cycle, not errs, budget.used(), stats["calls"]))
        if a.once:
            break
        time.sleep(max(1.0, a.loop - (time.time() - t0)))


if __name__ == "__main__":
    main()
