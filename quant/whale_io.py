"""只读读取 Whale Bot 的共享输出（/workspace/shared/whale/）。不写、不改对方文件。
约定（Whale README）：ts/fill_ts/observed_ts/collected_ts 均为 UTC 毫秒；side=持仓方向(long|short)；
whale_flow.action=add|cut；events.jsonl 仅追加，ts 不保证单调；缺失清算价=null。"""
import json, os, time

WHALE_DIR = "/workspace/shared/whale"
HEALTH_MAX_AGE_S = 120      # health.json 约每 10s 刷新；超过 120s 视为 Whale 导出器已停
COVERAGE_MAX_AGE_S = 600    # 单币覆盖率约 300s 刷新一次；年龄 >600s 视为陈旧（仍展示，但标注）


def _load(path):
    try:
        with open(path) as f:
            return json.load(f), None
    except (OSError, ValueError) as e:
        return None, "%s: %s" % (os.path.basename(path), type(e).__name__)


def read_health(d=WHALE_DIR, now_ms=None):
    h, err = _load(os.path.join(d, "health.json"))
    now_ms = now_ms or int(time.time() * 1000)
    if h is None:
        return None, err
    h["_age_s"] = round((now_ms - h.get("ts", 0)) / 1000, 1)
    return h, None


def gate(coin, d=WHALE_DIR, now_ms=None):
    """返回 (ok, reason, health)。以下任一情况视为不可用，调用方应跳过而不是用旧数据：
    health.json 缺失/不可解析、年龄>120s、wevents 非 ok、该币对应采集器（xyz→hl_xyz_collector，主市场→hlmain）非 ok。"""
    h, err = read_health(d, now_ms)
    if h is None:
        return False, "health.json 不可用(%s)" % err, None
    if h["_age_s"] > HEALTH_MAX_AGE_S:
        return False, "health.json 已陈旧 %.0fs(>%ds)，Whale 导出器可能已停" % (h["_age_s"], HEALTH_MAX_AGE_S), h
    comps = h.get("components", {})
    need = ["wevents", "hl_xyz_collector" if coin.startswith("xyz:") else "hlmain"]
    for c in need:
        st = (comps.get(c) or {}).get("status")
        if st != "ok":
            return False, "Whale 组件 %s 状态=%s" % (c, st), h
    return True, None, h


def read_coverage(coin, d=WHALE_DIR, now_ms=None):
    cv, err = _load(os.path.join(d, "coverage.json"))
    now_ms = now_ms or int(time.time() * 1000)
    if cv is None:
        return None, err
    c = (cv.get("coins") or {}).get(coin)
    if not c:
        return None, "coverage.json 无 %s" % coin
    c = dict(c)
    c["age_s_now"] = round((now_ms - c["ts"]) / 1000, 1) if c.get("ts") else None
    c["file_ts"] = cv.get("ts")
    c["definition"] = cv.get("definition")
    c["stale_flag_local"] = bool(c.get("stale")) or c["age_s_now"] is None or c["age_s_now"] > COVERAGE_MAX_AGE_S
    return c, None


def iter_events(d=WHALE_DIR):
    """逐行解析 events.jsonl。返回 (events, stats)。坏行（含写到一半的末行）只计数，不抛错。"""
    p = os.path.join(d, "events.jsonl")
    ev, bad, total = [], 0, 0
    try:
        with open(p) as f:
            for line in f:
                if not line.strip():
                    continue
                total += 1
                try:
                    e = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if isinstance(e, dict):
                    ev.append(e)
                else:
                    bad += 1
    except OSError as e:
        return None, {"error": "events.jsonl 不可读: %s" % type(e).__name__}
    return ev, {"lines": total, "bad_lines": bad, "mtime": os.path.getmtime(p)}


def flow_trade_sign(e):
    """whale_flow: side=持仓方向，action=add/cut -> 成交方向(+1 买 / -1 卖)。
    long add=买, long cut=卖, short add=卖, short cut=买。无法判定返回 0（调用方丢弃并计数，不猜）。"""
    s, a = e.get("side"), e.get("action")
    if s not in ("long", "short") or a not in ("add", "cut"):
        return 0
    return (1 if s == "long" else -1) * (1 if a == "add" else -1)
