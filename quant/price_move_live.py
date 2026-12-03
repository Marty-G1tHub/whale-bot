"""price_move 实时检测器（只读分析：不下单、无密钥；Telegram 出口归 fusion_alerts）。

数据：
  - 实时价：/workspace/shared/depth/<coin>.jsonl 里 venue=hyperliquid 的 20s mid（ok=true、stale=false、mid 非空），
    每分钟取最后一个 mid 作为该分钟 1m bar 的 close（bar 以分钟起点标记，close 时刻 = 起点+60s）。
  - σ 历史预热：depth 历史不足时，用 HL 公开 candleSnapshot 1m 收盘价补缺（每币一次请求，权重≈20+N/60；429 指数退避，
    失败则放弃——σ 不足 720 根时 z=NaN，不会告警）。同一分钟 mid 优先，candle 只补缺。
检测：price_move.step()（与回测 run() 同一代码路径），参数 = 冻结的方案 A（chosen_crypto_params / chosen_xyz_params）。
  - crypto（BTC/ETH/HYPE/ZEC）同一次调用（多币同步路径）；xyz（GOLD/SP500/XYZ100/CL）无同步路径。
  - 去重：每 (coin, 方向, tier) 30 分钟冷却 + 一次升级；状态持久化到 run/price_move_state.json，重启不重报。
  - 只有“刚收盘、且该 bar 本身来自实时 mid”的 bar 能出告警；更早的 bar（重启/追赶）只静默推进去重状态。
  - crypto strong 5 分钟链式合并：行内写 push_group / push_role（lead|follow），fusion_alerts 对已推送组的 follow 只记录不推。
输出：flock 追加到 /workspace/shared/fusion/alerts.jsonl（price_move.to_alert 契约 + 覆盖率字段）。数据缺失 → 不告警。
"""
import argparse, fcntl, glob, json, math, os, signal, sys, time, traceback, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
import numpy as np
import price_move as pm
import logcap
try:   # 共享 HL 限速器（10-29）：与 collector/hlmain/depth 共用 REST 预算 + 全局 429 冷却；不可用时退回原逻辑
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
    import hlrate as _HLR
except Exception:  # noqa: BLE001
    _HLR = None

HERE = os.path.dirname(os.path.abspath(__file__))
DEPTH = os.environ.get("PM_DEPTH_DIR", "/workspace/shared/depth")
OUT = os.environ.get("PM_OUT", "/workspace/shared/fusion/alerts.jsonl")
STATE = os.path.join(HERE, "run", "price_move_state.json")
STATUS = os.path.join(HERE, "run", "price_move_status.json")
CANDLE_CACHE = os.path.join(HERE, "run", "price_move_candles.json")   # 重启时复用，避免重复请求 HL
SOURCE = "quant-bot/fusion/price_move"   # 与 price_move.py 一致的数据标识（见 docs/OPS §7），不是路径
HL_INFO = "https://api.hyperliquid.xyz/info"
CST = timezone(timedelta(hours=8))
CRYPTO = ["BTC", "ETH", "HYPE", "ZEC"]
XYZ = ["GOLD", "SP500", "XYZ100", "CL"]
ALL = CRYPTO + XYZ
HIST_MIN = 26 * 60            # 网格长度：24h σ 窗口 + 30m 最长窗口 + 余量
GRACE_S = 8                   # 分钟结束后等 8s 再收 bar（深度行写在抓取完成时刻）
EMIT_MAX_AGE_MIN = 3          # 只对 3 分钟内收盘的 bar 出告警
MERGE_MIN = 5                 # crypto strong 链式合并窗口（与回测 merge_pushes 一致）
REFILL_EVERY_S = 3600         # candle 补缺最多每小时一次/币，且仅在覆盖不足时
REFILL_COVER_MIN = 0.95


def log(*a):
    print(datetime.now(CST).strftime("%m-%d %H:%M:%S"), *a, flush=True)


def fname(coin):
    return pm.LIVE_NAME[coin].replace(":", "_")


def jload(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def jsave(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(o, f, ensure_ascii=False, indent=1, allow_nan=False)
    os.replace(tmp, p)


# ───────────────────────── depth mid 读取（增量 tail） ─────────────────────────
class MidTail:
    """每币：minute -> (ts_ms, mid)，保留该分钟最后一个有效 HL mid。增量读取 <coin>.jsonl，处理日切归档（inode 变化/变小）。"""

    def __init__(self, coin):
        self.coin = coin
        self.path = os.path.join(DEPTH, fname(coin) + ".jsonl")
        self.ino = None
        self.off = 0
        self.bars = {}
        self.rows_ok = 0
        self.rows_bad = 0
        self.last_ts = None

    def _ingest(self, buf, min_ts):
        end = buf.rfind(b"\n")
        if end < 0:
            return 0
        for line in buf[:end + 1].splitlines():
            if b"hyperliquid" not in line[:800]:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                self.rows_bad += 1
                continue
            if r.get("venue") != "hyperliquid":
                continue
            mid, ts = r.get("mid"), r.get("ts")
            if not r.get("ok") or r.get("stale") or not isinstance(mid, (int, float)) or not isinstance(ts, int) \
                    or not math.isfinite(mid) or mid <= 0:
                self.rows_bad += 1
                continue
            if ts < min_ts:
                continue
            self.rows_ok += 1
            m = ts // 60000
            prev = self.bars.get(m)
            if prev is None or ts >= prev[0]:
                self.bars[m] = (ts, float(mid))
            if self.last_ts is None or ts > self.last_ts:
                self.last_ts = ts
        return end + 1

    def load_history(self, min_ts):
        for p in sorted(glob.glob(os.path.join(DEPTH, "archive", fname(self.coin) + ".*.jsonl"))):
            try:
                if os.path.getmtime(p) * 1000 < min_ts:
                    continue
                with open(p, "rb") as f:
                    self._ingest(f.read(), min_ts)
            except OSError:
                pass
        self.poll(min_ts)

    def poll(self, min_ts):
        try:
            st = os.stat(self.path)
        except OSError:
            return
        if self.ino != st.st_ino or st.st_size < self.off:
            if self.ino is not None:
                log(self.coin, "depth 文件轮转/截断，从头读", self.path)
            self.ino, self.off = st.st_ino, 0
        if st.st_size == self.off:
            return
        with open(self.path, "rb") as f:
            f.seek(self.off)
            buf = f.read()
        self.off += self._ingest(buf, min_ts)

    def prune(self, min_minute):
        for m in [m for m in self.bars if m < min_minute]:
            del self.bars[m]


# ───────────────────────── HL candleSnapshot 补缺 ─────────────────────────
class CandleFill:
    def __init__(self):
        self.bars = {c: {} for c in ALL}   # minute -> close
        self.last_try = {c: 0.0 for c in ALL}
        self.requests = 0
        self.http_429 = 0
        self.errors = 0
        self.last_error = None

    def fetch(self, coin, start_ms, end_ms):
        """一次 candleSnapshot 请求；429 指数退避（5/10/20/40s），最多 5 次。只收已收盘的分钟。"""
        body = json.dumps({"type": "candleSnapshot", "req": {"coin": pm.LIVE_NAME[coin], "interval": "1m",
                                                              "startTime": int(start_ms), "endTime": int(end_ms)}}).encode()
        delay = 5
        for attempt in range(5):
            if _HLR is not None:
                try:
                    _HLR.acquire(20, "price_move", "rest", max_wait=60)
                except TimeoutError:
                    self.errors += 1
                    self.last_error = "hl_rate_limiter_wait"
                    return 0
                except Exception:  # noqa: BLE001  限速器自身故障不阻断（仍有下面的 429 退避）
                    pass
            self.requests += 1
            try:
                req = urllib.request.Request(HL_INFO, data=body, headers={"Content-Type": "application/json", "User-Agent": "hl-unified-price-move/1"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    data = json.load(r)
                if _HLR is not None and isinstance(data, list):
                    try:
                        _HLR.add_extra(len(data) // 60, "price_move", "rest")   # 官方：candleSnapshot 每 60 根 +1
                    except Exception:  # noqa: BLE001
                        pass
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    self.http_429 += 1
                    self.last_error = "http_429"
                    if _HLR is not None:
                        try:
                            _HLR.report_429("price_move", "rest")
                        except Exception:  # noqa: BLE001
                            pass
                    log(coin, "candleSnapshot 429，退避", delay, "s")
                    time.sleep(delay)
                    delay *= 2
                    continue
                self.errors += 1
                self.last_error = "http_%d" % e.code
                return 0
            except Exception as e:  # 网络错误：短退避再试
                self.errors += 1
                self.last_error = "net_error:%s" % type(e).__name__
                time.sleep(delay)
                delay *= 2
        else:
            return 0
        now_min = int(time.time() // 60)
        n = 0
        for c in data if isinstance(data, list) else []:
            try:
                t, close = int(c["t"]), float(c["c"])
            except (KeyError, TypeError, ValueError):
                continue
            m = t // 60000
            if m + 1 > now_min or not math.isfinite(close) or close <= 0:   # 正在形成的 bar 不收
                continue
            self.bars[coin][m] = close
            n += 1
        return n

    def prune(self, min_minute):
        for c in ALL:
            for m in [m for m in self.bars[c] if m < min_minute]:
                del self.bars[c][m]


# ───────────────────────── 主体 ─────────────────────────
class Live:
    def __init__(self, write=True):
        self.write = write
        self.pc = pm.chosen_crypto_params()
        self.px = pm.chosen_xyz_params()
        self.mids = {c: MidTail(c) for c in ALL}
        self.cf = CandleFill()
        self.dd_c = pm.Dedup(self.pc)
        self.dd_x = pm.Dedup(self.px)
        self.last_bar = None     # 已处理的最后一个 bar（分钟起点，epoch 分钟）
        self.chain = None        # crypto strong 合并链 {group, ts_last}
        self.emitted = {}        # id -> 写出时刻(ms)
        self.n_written = 0
        self.n_dropped_candle_bar = 0
        self.started = int(time.time() * 1000)
        self.last_cov = {}

    # --- state ---
    def save_state(self):
        if not self.write:      # --dry 不覆盖实盘状态
            return
        enc = lambda dd: [[k[0], k[1], k[2], v["t"], v["px"], v["escalated"]] for k, v in dd.state.items()]
        jsave(STATE, {"last_bar": self.last_bar, "chain": self.chain, "emitted": self.emitted,
                      "dedup_crypto": enc(self.dd_c), "dedup_xyz": enc(self.dd_x), "profile": pm.FROZEN_PROFILE,
                      "saved": int(time.time() * 1000)})

    def load_state(self, now_min):
        s = jload(STATE, None)
        if not s or s.get("profile") != pm.FROZEN_PROFILE or s.get("last_bar") is None or now_min - s["last_bar"] > 60:
            return False
        for key, dd in (("dedup_crypto", self.dd_c), ("dedup_xyz", self.dd_x)):
            for c, d, tier, t, px, esc in s.get(key, []):
                dd.state[(c, int(d), tier)] = dict(t=t, px=px, escalated=bool(esc))
        self.last_bar, self.chain = s["last_bar"], s.get("chain")
        self.emitted = {k: v for k, v in (s.get("emitted") or {}).items() if time.time() * 1000 - v < 86_400_000}
        return True

    # --- data ---
    def grid(self, end_min):
        mins = np.arange(end_min - HIST_MIN + 1, end_min + 1, dtype=np.int64)
        close, src = {}, {}
        for c in ALL:
            mb, cb = self.mids[c].bars, self.cf.bars[c]
            arr = np.full(len(mins), np.nan)
            s = np.zeros(len(mins), dtype=np.int8)       # 0 缺, 1 mid, 2 candle
            for j, m in enumerate(mins.tolist()):
                v = mb.get(m)
                if v is not None:
                    arr[j] = v[1]; s[j] = 1
                else:
                    cv = cb.get(m)
                    if cv is not None:
                        arr[j] = cv; s[j] = 2
            close[c], src[c] = arr, s
        return mins, close, src

    def coverage(self, end_min):
        mins, close, src = self.grid(end_min)
        last = slice(len(mins) - 1440, len(mins))
        out = {}
        for c in ALL:
            s = src[c][last]
            out[c] = dict(mid=int((s == 1).sum()), candle=int((s == 2).sum()), missing=int((s == 0).sum()))
        return out

    def backfill(self, end_min, force=False):
        """覆盖不足的币用 candleSnapshot 补缺。每币 1 次请求，币间隔 3s；同币最多每小时一次。"""
        cov = self.coverage(end_min)
        fetched = False
        for c in ALL:
            have = cov[c]["mid"] + cov[c]["candle"]
            if have >= REFILL_COVER_MIN * 1440 and not force:
                continue
            if time.time() - self.cf.last_try[c] < REFILL_EVERY_S:
                continue
            self.cf.last_try[c] = time.time()
            n = self.cf.fetch(c, (end_min - HIST_MIN) * 60000, (end_min + 1) * 60000)
            log(c, "candleSnapshot 补缺：已有 %d/1440 根，收到 %d 根" % (have, n))
            fetched = True
            time.sleep(3)
        if fetched and self.write:
            jsave(CANDLE_CACHE, {c: {str(m): v for m, v in self.cf.bars[c].items()} for c in ALL})

    # --- detection ---
    def process_bar(self, M, mins, close, src, stats_c, stats_x, emit, as_of_by_coin):
        i = len(mins) - 1 - int(mins[-1] - M)
        t_min = int(M)
        close_ms = (int(M) + 1) * 60000
        als = pm.step(i, CRYPTO, stats_c, close, self.pc, self.dd_c, t_min, close_ms) + \
              pm.step(i, XYZ, stats_x, close, self.px, self.dd_x, t_min, close_ms)
        rows = []
        for a in sorted(als, key=lambda a: (a["coin"] not in CRYPTO, a["coin"])):
            c = a["coin"]
            # crypto strong 合并链（与回测 merge_pushes 一致：链内相邻告警间隔 ≤5 分钟）
            group = role = None
            if a["tier"] == "strong" and c in CRYPTO:
                if self.chain and a["ts"] - self.chain["ts_last"] <= MERGE_MIN * 60000:
                    group, role = self.chain["group"], ("lead" if self.chain["ts_first"] == a["ts"] else "follow")
                    self.chain["ts_last"] = a["ts"]
                else:
                    group, role = "price_move:crypto:%d" % (a["ts"] // 1000), "lead"
                    self.chain = {"group": group, "ts_first": a["ts"], "ts_last": a["ts"]}
            if not emit:
                continue
            if src[c][i] != 1:
                self.n_dropped_candle_bar += 1
                log(c, "bar %s 非实时 mid（candle/缺失），不出告警" % fmt_min(M))
                continue
            k = a["window_min"]
            row = pm.to_alert(a, close, mins * 60000, source=SOURCE, as_of_ms=as_of_by_coin[c])
            seg = src[c][max(0, i - 1439):i + 1]
            row["coverage"].update({
                "bar_source": "hl_mid_20s_last_of_minute", "start_bar_source": {1: "hl_mid", 2: "hl_candle_close"}.get(int(src[c][i - k]), "missing"),
                "mid_bars_24h": int((seg == 1).sum()), "candle_bars_24h": int((seg == 2).sum()), "missing_bars_24h": int((seg == 0).sum()),
                "sigma1m_bps": round(float((stats_c if c in CRYPTO else stats_x)[c][k][0][i]) * 1e4, 3),
                "sigma_ref_bps": round(pm.SIGMA_REF[c] * 1e4, 3), "profile": pm.FROZEN_PROFILE, "frozen_on": pm.FROZEN_ON,
            })
            if group:
                row["push_group"], row["push_role"], row["merge_min"] = group, role, MERGE_MIN
            if c in pm.REOPEN_GUARD_COINS:
                g = pm.reopen_guard(row["ts"])
                if g:
                    row["push_suppressed"] = "reopen_guard"
                    row["reopen_guard"] = g
                    row["summary"] += "（市场重开后 %d 分钟内：仅记录，不推送）" % pm.REOPEN_GUARD_MIN
            if row["id"] in self.emitted:
                continue
            rows.append(row)
        return rows

    def append(self, rows):
        if not rows:
            return
        if not self.write:
            for r in rows:
                log("DRY 不写:", json.dumps(r, ensure_ascii=False))
            return
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "a") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n")
                f.flush()
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        now = int(time.time() * 1000)
        for r in rows:
            self.emitted[r["id"]] = now
            self.n_written += 1
            log("写出", r["id"], r["direction"], "%+.3f%%" % r["move_pct"], "z", r["z"], "px", r["px_now"], r.get("push_group") or "", r.get("push_role") or "", ("SUPPRESSED:" + r["push_suppressed"]) if r.get("push_suppressed") else "")

    def tick(self, first=False):
        now = time.time()
        M = int((now - GRACE_S) // 60) - 1          # 最后一个已收盘的分钟
        min_ts = (M - HIST_MIN - 5) * 60000
        for c in ALL:
            self.mids[c].poll(min_ts)
            self.mids[c].prune(M - HIST_MIN - 5)
        self.cf.prune(M - HIST_MIN - 5)
        self.backfill(M)
        if self.last_bar is not None and M <= self.last_bar:
            return
        mins, close, src = self.grid(M)
        stats_c = {c: pm.window_stats(close[c], self.pc) for c in CRYPTO}
        stats_x = {c: pm.window_stats(close[c], self.px) for c in XYZ}
        as_of = {}
        for c in ALL:
            v = self.mids[c].bars.get(int(M))
            as_of[c] = v[0] if v else None
        start = M - 60 if self.last_bar is None else self.last_bar + 1
        start = max(start, M - 60)
        rows = []
        for m in range(int(start), int(M) + 1):
            emit = (M - m) < EMIT_MAX_AGE_MIN and not first
            if emit and m != M:
                as_m = {c: (self.mids[c].bars.get(m) or (None,))[0] for c in ALL}
            else:
                as_m = as_of
            rows += self.process_bar(m, mins, close, src, stats_c, stats_x, emit, as_m)
        self.append(rows)
        self.last_bar = int(M)
        self.emitted = {k: v for k, v in self.emitted.items() if now * 1000 - v < 86_400_000}
        if self.chain and now * 1000 - self.chain["ts_last"] > 86_400_000:
            self.chain = None
        self.save_state()
        self.write_status(M, src, stats_c, stats_x, len(mins) - 1)

    def write_status(self, M, src, stats_c, stats_x, i):
        if not self.write:
            return
        now = int(time.time() * 1000)
        coins = {}
        for c in ALL:
            seg = src[c][max(0, i - 1439):i + 1]
            st = (stats_c if c in CRYPTO else stats_x)[c]
            z = {w: (None if not np.isfinite(st[w][2][i]) else round(float(st[w][2][i]), 2)) for w in pm.WINDOWS}
            sig = st[5][0][i]
            lt = self.mids[c].last_ts
            coins[pm.LIVE_NAME[c]] = dict(
                last_mid_age_s=None if lt is None else round((now - lt) / 1000, 1),
                bar_src_last=int(src[c][i]), mid_bars_24h=int((seg == 1).sum()), candle_bars_24h=int((seg == 2).sum()),
                missing_bars_24h=int((seg == 0).sum()), sigma1m_bps=None if not np.isfinite(sig) else round(float(sig) * 1e4, 3),
                z_now=z, armed=bool(src[c][i] == 1 and all(v is not None for v in z.values())))
        jsave(STATUS, dict(pid=os.getpid(), started=self.started, updated=now, last_bar=fmt_min(M), profile=pm.FROZEN_PROFILE,
                           frozen_on=pm.FROZEN_ON, written_total=self.n_written, dropped_non_mid_bar=self.n_dropped_candle_bar,
                           candle_requests=self.cf.requests, candle_429=self.cf.http_429, candle_errors=self.cf.errors,
                           candle_last_error=self.cf.last_error, out=OUT, write=self.write, coins=coins))


def fmt_min(m):
    return datetime.fromtimestamp(int(m) * 60, CST).strftime("%m-%d %H:%M CST")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=float, default=20, help="轮询秒数")
    ap.add_argument("--pidfile")
    ap.add_argument("--dry", action="store_true", help="不写 alerts.jsonl，只打印（调试）")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    if a.pidfile:
        with open(a.pidfile, "w") as f:
            f.write(str(os.getpid()))
    stop = {"v": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__("v", True))
    L = Live(write=not a.dry)
    now_min = int((time.time() - GRACE_S) // 60) - 1
    restored = L.load_state(now_min) if not a.dry else False
    min_ts = (now_min - HIST_MIN - 5) * 60000
    for c in ALL:
        L.mids[c].load_history(min_ts)
    cache = jload(CANDLE_CACHE, {})
    for c in ALL:
        L.cf.bars[c] = {int(m): float(v) for m, v in (cache.get(c) or {}).items() if int(m) >= now_min - HIST_MIN - 5}
    log("price_move_live 启动 pid", os.getpid(), "profile", pm.FROZEN_PROFILE, "state restored" if restored else "fresh state",
        "write" if L.write else "DRY")
    first = not restored
    while not stop["v"]:
        try:
            L.tick(first=first)
            first = False
        except Exception:
            log("循环异常", traceback.format_exc()[-800:])
        if a.once:
            break
        logcap.rotate_own_stdout()
        for _ in range(int(a.loop * 10)):
            if stop["v"]:
                break
            time.sleep(0.1)
    log("price_move_live 退出")


if __name__ == "__main__":
    main()
