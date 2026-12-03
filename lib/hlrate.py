"""跨进程共享 Hyperliquid 限速器 (文件锁 + 60s 滑动窗口令牌桶). 只读公开数据用, 不涉及任何密钥.

权重按官方文档 (hyperliquid-docs: rate-limits-and-user-limits, 2026-10-29 核对):
  - REST info: l2Book/allMids/clearinghouseState/orderStatus/spotClearinghouseState/exchangeStatus = 2;
    userRole = 60; 其它 info = 20; userFills/userFillsByTime/recentTrades/fundingHistory 等每返回 20 条 +1;
    candleSnapshot 每返回 60 条 +1. 上限: 每 IP 1200 weight/min (REST 聚合).
  - WebSocket: 每 IP 每分钟最多 2000 条发送消息, 最多 100 个并发 in-flight post.
    文档未写明 WS post 是否计入 REST 的 1200 weight; 但 hlmain 实测 WS post 会收到限流错误, 因此这里单独记账(channel=ws),
    并且任一通道遇到 429/限流, 全部通道一起冷却 (同一出口 IP).
通道预算/每进程上限在 /workspace/whale-bot/run/hlrate_config.json, 每次调用热加载(缓存 10s)."""
import fcntl, json, os, time

DIR = "/workspace/whale-bot/run"
STATE = os.path.join(DIR, "hlrate_state.json")
LOCK = os.path.join(DIR, "hlrate.lock")
CONFIG = os.path.join(DIR, "hlrate_config.json")
DEFAULT_CFG = {"budget": {"rest": 900, "ws": 900}, "burst_10s_factor": 1.5, "proc_caps": {}, "cooldown_base_s": 5, "cooldown_max_s": 60}
W2 = {"l2Book", "allMids", "clearinghouseState", "orderStatus", "spotClearinghouseState", "exchangeStatus"}
PER20 = {"recentTrades", "historicalOrders", "userFills", "userFillsByTime", "fundingHistory", "userFunding", "nonUserFundingUpdates",
         "twapHistory", "userTwapSliceFills", "userTwapSliceFillsByTime", "delegatorHistory", "delegatorRewards", "validatorStats"}
_cfg = [None, 0.0]

def weight_of(body):
    t = body.get("type")
    if t in W2: return 2
    if t == "userRole": return 60
    return 20

def extra_weight(body, resp):
    """返回条数相关的附加权重 (调用后补记)."""
    t = body.get("type"); n = len(resp) if isinstance(resp, list) else 0
    if t in PER20: return n // 20
    if t == "candleSnapshot": return n // 60
    return 0

def cfg():
    if _cfg[0] is None or time.time() - _cfg[1] > 10:
        c = json.loads(json.dumps(DEFAULT_CFG))
        try:
            u = json.load(open(CONFIG))
            for k, v in u.items():
                if isinstance(v, dict) and isinstance(c.get(k), dict): c[k].update(v)
                else: c[k] = v
        except FileNotFoundError: pass
        except Exception: pass   # 配置损坏 -> 用默认值, 不中断采集
        _cfg[0] = c; _cfg[1] = time.time()
    return _cfg[0]

class _Locked:
    def __enter__(self):
        os.makedirs(DIR, exist_ok=True)
        self.fd = open(LOCK, "a+"); fcntl.flock(self.fd, fcntl.LOCK_EX)
        try: self.st = json.load(open(STATE))
        except Exception: self.st = {}
        self.st.setdefault("ev", []); self.st.setdefault("minutes", {}); self.st.setdefault("cooldown_until", 0); self.st.setdefault("streak", 0); self.st.setdefault("last429", 0)
        return self.st
    def __exit__(self, *a):
        try:
            tmp = STATE + ".tmp%d" % os.getpid()
            with open(tmp, "w") as f: json.dump(self.st, f, separators=(",", ":"))
            os.replace(tmp, STATE)
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN); self.fd.close()

def _prune(st, now):
    st["ev"] = [e for e in st["ev"] if now - e[0] < 60]
    if len(st["minutes"]) > 300:
        keep = sorted(st["minutes"], key=int)[-240:]
        st["minutes"] = {k: st["minutes"][k] for k in keep}

def _book(st, now, proc, ch, w, calls=1, n429=0):
    m = st["minutes"].setdefault(str(int(now // 60)), {}).setdefault(ch + "/" + proc, {"weight": 0, "calls": 0, "429": 0, "wait_s": 0.0})
    m["weight"] += w; m["calls"] += calls; m["429"] += n429

def try_acquire(weight, proc, ch="rest", bulk=False):
    """成功返回 0 (已记账); 否则返回建议等待秒数(未记账).
    bulk=True (批量轮询): 通道预算和进程上限各让出 bulk_reserve 权重, 留给 ctx/meta/强平确认等优先请求, 防止 2-weight 轮询把 20-weight 请求饿死."""
    c = cfg(); budget = c["budget"].get(ch, 900); cap = c["proc_caps"].get(proc)
    if bulk:
        r = c.get("bulk_reserve", 60); budget -= r
        if cap is not None: cap -= r
    with _Locked() as st:
        now = time.time(); _prune(st, now)
        if now < st["cooldown_until"]: return st["cooldown_until"] - now
        used = sum(e[1] for e in st["ev"] if e[2] == ch)
        used10 = sum(e[1] for e in st["ev"] if e[2] == ch and now - e[0] < 10)
        mine = sum(e[1] for e in st["ev"] if e[2] == ch and e[3] == proc)
        lim10 = budget / 6 * c.get("burst_10s_factor", 1.5)
        if bulk: lim10 -= c.get("bulk_reserve", 60) / 2      # r3: 10s 突发窗口也给 ctx/meta(20 权重)留余量, 防止批量轮询饿死 ctx
        total = c.get("total")   # r5: REST 与 WS post 合并总额度(实测两者叠加触发 IP 限流)
        used_all = sum(e[1] for e in st["ev"]) if total else 0
        if bulk and total: total -= c.get("bulk_reserve", 60)
        over_total = bool(total) and used_all + weight > total
        if over_total or used + weight > budget or used10 + weight > lim10 or (cap is not None and mine + weight > cap):
            olds = [e for e in st["ev"] if e[2] == ch]
            wait = 0.25
            if used10 + weight > lim10: wait = 0.5
            if used + weight > budget and olds: wait = max(wait, 60 - (now - olds[0][0]) + 0.05)
            if over_total and st["ev"]: wait = max(wait, min(5.0, 60 - (now - st["ev"][0][0]) + 0.05))
            return min(wait, 5.0)
        st["ev"].append([now, weight, ch, proc]); _book(st, now, proc, ch, weight)
        return 0

def acquire(weight, proc, ch="rest", max_wait=None, bulk=False):
    t0 = time.time(); waited = 0.0
    while True:
        w = try_acquire(weight, proc, ch, bulk)
        if w == 0:
            if waited > 0:
                with _Locked() as st:
                    m = st["minutes"].setdefault(str(int(time.time() // 60)), {}).setdefault(ch + "/" + proc, {"weight": 0, "calls": 0, "429": 0, "wait_s": 0.0})
                    m["wait_s"] = round(m.get("wait_s", 0) + waited, 2)
            return waited
        if max_wait is not None and time.time() - t0 + w > max_wait: raise TimeoutError("hlrate wait > %ss" % max_wait)
        time.sleep(w); waited += w

def add_extra(weight, proc, ch="rest"):
    if weight <= 0: return
    with _Locked() as st:
        now = time.time(); st["ev"].append([now, weight, ch, proc]); _book(st, now, proc, ch, weight, calls=0)

def report_429(proc, ch="rest"):
    """任一进程遇到 429/限流: 全局冷却 base*2^streak 秒 (上限 max), 120s 内无新 429 则 streak 归零. 返回冷却秒数."""
    c = cfg()
    with _Locked() as st:
        now = time.time()
        if now - st["last429"] > 120: st["streak"] = 0
        cd = min(c.get("cooldown_max_s", 60), c.get("cooldown_base_s", 5) * (2 ** st["streak"]))
        st["streak"] += 1; st["last429"] = now
        st["cooldown_until"] = max(st["cooldown_until"], now + cd)
        _book(st, now, proc, ch, 0, calls=0, n429=1)
        return cd

def status():
    with _Locked() as st:
        now = time.time(); _prune(st, now)
        out = {}
        for e in st["ev"]: out.setdefault(e[2], {}).setdefault(e[3], 0); out[e[2]][e[3]] += e[1]
        return dict(last60s=out, cooldown_left_s=max(0, round(st["cooldown_until"] - now, 1)), streak=st["streak"], budget=cfg()["budget"], proc_caps=cfg()["proc_caps"])
