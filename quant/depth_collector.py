#!/usr/bin/env python3
"""多交易所深度分档采集器（只读公开端点；不碰任何账户/密钥；不下单）。

输出（默认 /workspace/shared/depth/）：
  <coin>.jsonl            每行一条记录（按 venue 字段区分），coin 中 ':' 替换为 '_'
  latest/<coin>.json      各 venue 最新一条（原子替换）
  status.json             健康状态（每 coin/venue 的最近成功时间、连续失败数、原因、是否陈旧）
  archive/                日切/超限后的旧文件
"""
import argparse, json, os, signal, sys, time, logging, threading
import logcap
import depthbins as D
import venues as V

log = logging.getLogger("depth")
STALE_MS = 45_000        # 交易所时间戳比本地抓取时间旧超过该值 -> stale
SIZE_CAP = 200 * 1024 * 1024
KEEP_DAYS = 7
MAX_BACKOFF = 600


def now_ms():
    return int(time.time() * 1000)


def fname(coin):
    return coin.replace(":", "_")


def build_record(coin, venue, res, t0, t1, n=10, w=0.5):
    sides, warns, cov = {}, [], {}
    for side in ("bid", "ask"):
        segs, covered, wr = D.stitch(res["srcs"][side])
        warns += wr
        cov[side] = round(covered, 4)
        sides[side] = D.make_bins(segs, covered, res["mid"], side, n, w)
    exch = res.get("exch_ts")
    if exch is None and res.get("no_exch_ts"):
        # 交易所本身不给盘口时间戳（如 Binance 现货）：exch_ts 保持 null，按抓取耗时判断新鲜度
        stale = (t1 - t0) > STALE_MS
    else:
        stale = exch is None or (t1 - exch) > STALE_MS
    rec = {
        "schema": 1, "ts": t1, "fetch_ts_start": t0, "fetch_ts_end": t1,
        "exch_ts": exch, "stale": stale, "ok": True, "reason": None,
        "coin": coin, "venue": venue, "symbol": res["symbol"], "endpoint": res["endpoint"],
        "mid": res["mid"], "best_bid": res["best_bid"], "best_ask": res["best_ask"],
        "spread_bps": round((res["best_ask"] - res["best_bid"]) / res["mid"] * 1e4, 3),
        "bin_pct": w, "n_bins": n, "coverage_pct": cov, "warnings": sorted(set(warns)),
        "usd_basis": res["usd_basis"], "levels_note": res["levels_note"],
        "bid": sides["bid"], "ask": sides["ask"],
    }
    if res.get("extra"):   # 追加字段（不改已有字段）
        for k, v in res["extra"].items():
            rec.setdefault(k, v)
    return rec


def fail_record(coin, venue, symbol, reason, t0, t1):
    return {"schema": 1, "ts": t1, "fetch_ts_start": t0, "fetch_ts_end": t1, "exch_ts": None,
            "stale": True, "ok": False, "reason": reason, "coin": coin, "venue": venue,
            "symbol": symbol, "bid": None, "ask": None}


class Writer:
    def __init__(self, outdir):
        self.d = outdir
        for sub in ("", "latest", "archive"):
            os.makedirs(os.path.join(outdir, sub), exist_ok=True)

    def _rotate(self, path, coin):
        try:
            st = os.stat(path)
        except FileNotFoundError:
            return
        day_of_file = time.strftime("%Y%m%d", time.gmtime(st.st_mtime))
        today = time.strftime("%Y%m%d", time.gmtime())
        if day_of_file != today or st.st_size > SIZE_CAP:
            i, tgt = 0, None
            while True:
                tgt = os.path.join(self.d, "archive", "%s.%s%s.jsonl" % (fname(coin), day_of_file, "" if i == 0 else ".%d" % i))
                if not os.path.exists(tgt):
                    break
                i += 1
            os.rename(path, tgt)
            log.info("rotated %s -> %s", path, tgt)
            cutoff = time.time() - KEEP_DAYS * 86400
            for f in os.listdir(os.path.join(self.d, "archive")):
                p = os.path.join(self.d, "archive", f)
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)

    def append(self, rec):
        coin = rec["coin"]
        path = os.path.join(self.d, fname(coin) + ".jsonl")
        self._rotate(path, coin)
        line = (json.dumps(rec, separators=(",", ":"), allow_nan=False) + "\n").encode()
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line)   # 单次 write + O_APPEND，读者不会看到半行
        finally:
            os.close(fd)

    def atomic_json(self, relpath, obj):
        p = os.path.join(self.d, relpath)
        tmp = p + ".tmp.%d.%d" % (os.getpid(), threading.get_ident())
        with open(tmp, "w") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1, allow_nan=False)
        os.replace(tmp, p)


# 独立线程轮询的 venue：不与 HL/OKX 串行，避免拉长 HL 轮次，也不改变 HL 请求频率
SIDECAR_VENUES = ("binance_spot",)


class Collector:
    def __init__(self, outdir, coins, venues, interval, fetchers=None):
        self.lock = threading.RLock()
        self.w = Writer(outdir)
        self.coins, self.venues, self.interval = coins, venues, interval
        self.fetchers = fetchers or {v: V.VENUES[v][0] for v in venues}
        self.state = {}      # (coin,venue) -> dict
        self.started = now_ms()
        self.latest = {}
        self.stop = False

    def _st(self, coin, venue):
        return self.state.setdefault((coin, venue), {"consecutive_errors": 0, "next_try_ms": 0,
                                                     "last_ok_ts": None, "last_exch_ts": None,
                                                     "last_error": None, "last_error_ts": None,
                                                     "coverage_pct": None, "n_ok": 0, "n_err": 0})

    def step(self, coin, venue):
        st = self._st(coin, venue)
        t0 = now_ms()
        if t0 < st["next_try_ms"]:
            return
        sym = V.COINS[coin][V.VENUES[venue][1]]
        if sym is None:  # 该交易所无对应合约：不抓、不写失败记录
            return
        try:
            res = self.fetchers[venue](sym)
            t1 = now_ms()
            rec = build_record(coin, venue, res, t0, t1)
            st.update(consecutive_errors=0, last_ok_ts=t1, last_exch_ts=rec["exch_ts"],
                      coverage_pct=rec["coverage_pct"], stale=rec["stale"], last_error=None)
            st["n_ok"] += 1
        except V.FetchError as e:
            t1 = now_ms()
            rec = fail_record(coin, venue, sym, e.reason, t0, t1)
            self._err(st, e.reason, t1, venue)
        except Exception as e:  # 任何未预期异常也只记录，不让采集器退出
            t1 = now_ms()
            rec = fail_record(coin, venue, sym, "exception:%s" % type(e).__name__, t0, t1)
            self._err(st, rec["reason"], t1, venue)
            log.exception("unexpected %s %s", coin, venue)
        try:
            with self.lock:
                self.w.append(rec)
                if rec["ok"]:
                    self.latest.setdefault(coin, {})[venue] = rec
                    self.w.atomic_json("latest/%s.json" % fname(coin), self.latest[coin])
        except Exception:
            log.exception("write failed")

    def _err(self, st, reason, t1, venue):
        st["consecutive_errors"] += 1
        st["n_err"] += 1
        st["last_error"], st["last_error_ts"] = reason, t1
        base = self.interval
        if reason in ("http_451", "http_403"):   # 地域封锁：不绕过，低频重试
            back = 1800
        elif reason == "http_418":              # Binance：IP 因超限被临时封禁，长退避
            back = 1800
        elif reason.startswith("weight_guard"):  # 自我限速：等权重窗口滚动
            back = 60
        elif reason in ("http_429",):
            back = min(MAX_BACKOFF, 60 * st["consecutive_errors"])
        else:
            back = min(MAX_BACKOFF, base * 2 ** min(st["consecutive_errors"], 5))
        st["next_try_ms"] = t1 + int(back * 1000)
        log.warning("%s %s error=%s consecutive=%d retry_in=%ss", venue, st.get("sym", ""), reason, st["consecutive_errors"], back)

    def write_status(self):
        with self.lock:
            self._write_status()

    def _write_status(self):
        t = now_ms()
        items = {}
        for (coin, venue), st in list(self.state.items()):
            age = None if st["last_ok_ts"] is None else round((t - st["last_ok_ts"]) / 1000, 1)
            healthy = age is not None and age < self.interval * 4 + 30 and not st.get("stale", False)
            items["%s|%s" % (coin, venue)] = dict(st, age_s=age, healthy=healthy)
        self.w.atomic_json("status.json", {"pid": os.getpid(), "started_ts": self.started, "updated_ts": t,
                                           "interval_s": self.interval, "venues": self.venues,
                                           "coins": self.coins, "items": items,
                                           "note": "healthy=最近成功抓取新鲜且非 stale；失败的抓取会在 jsonl 里留下 ok=false 记录"})

    def main_venues(self):
        return [v for v in self.venues if v not in SIDECAR_VENUES]

    def side_venues(self):
        return [v for v in self.venues if v in SIDECAR_VENUES]

    def cycle(self, venues=None):
        for coin in self.coins:
            for venue in (self.venues if venues is None else venues):
                self.step(coin, venue)
        self.write_status()

    def _loop(self, venues, name):
        while not self.stop:
            c0 = time.time()
            try:
                self.cycle(venues)
            except Exception:
                log.exception("cycle failed (%s)", name)
            if name == "main":
                logcap.rotate_own_stdout()
            dt = self.interval - (time.time() - c0)
            end = time.time() + max(dt, 1)
            while time.time() < end and not self.stop:
                time.sleep(0.5)

    def run(self):
        side = self.side_venues()
        threads = []
        for v in side:   # 每个 sidecar venue 单独线程，按 interval 轮询
            th = threading.Thread(target=self._loop, args=([v], v), name="venue-" + v, daemon=True)
            th.start(); threads.append(th)
        main = self.main_venues()
        if main:
            self._loop(main, "main")
        else:
            while not self.stop:
                time.sleep(0.5)
        for th in threads:
            th.join(timeout=60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/workspace/shared/depth")
    ap.add_argument("--coins", default="xyz:GOLD,BTC,ETH,SOL,HYPE")
    ap.add_argument("--venues", default="hyperliquid,okx", help="可加 binance_spot（data-api.binance.vision 官方现货公开行情）；binance=USD-M 合约，本机 451 地域封锁，不启用、不绕过")
    ap.add_argument("--interval", type=float, default=20)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--pidfile", default=None)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    coins = a.coins.split(","); venues = a.venues.split(",")
    for c in coins:
        assert c in V.COINS, c
    for v in venues:
        assert v in V.VENUES, v
    col = Collector(a.out, coins, venues, a.interval)
    if a.pidfile:
        open(a.pidfile, "w").write(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_: setattr(col, "stop", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(col, "stop", True))
    if a.once:
        col.cycle()
        return
    col.run()


if __name__ == "__main__":
    main()
