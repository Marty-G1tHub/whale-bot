"""research 公共工具: 只读 DB、追加写 JSONL、pidfile、1 分钟 bar。只记录, 不推送, 不调用任何 Telegram/交易接口。"""
import json, os, signal, sqlite3, sys, time, datetime as dt

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RS_DATA") or os.path.join(ROOT, "data"); RUN = os.environ.get("RS_RUN") or os.path.join(ROOT, "run")
WHALE = "/workspace/hl-probe/data/whale.db"; HLDB = "/workspace/hl-probe/data/hl.db"
CZ = "/workspace/shared/coinalyze"; DEPTH = "/workspace/shared/depth/latest"
CRYPTO = ["BTC", "ETH", "HYPE", "ZEC"]; XYZ = ["xyz:GOLD", "xyz:SP500", "xyz:XYZ100", "xyz:CL"]
MIN = 60_000; HOUR = 3_600_000; DAY = 86_400_000
os.makedirs(DATA, exist_ok=True); os.makedirs(RUN, exist_ok=True)

def now_ms(): return int(time.time() * 1000)
def iso(ms): return None if ms is None else dt.datetime.fromtimestamp(ms / 1000, dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
def log(name, *a):
    print(time.strftime("%F %T"), name, *a, flush=True)

def ro(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    c.execute("PRAGMA busy_timeout=30000"); return c

def append(path, rows):
    """append-only JSONL; 一次写入一批行。"""
    if not rows: return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")

def clean(x):
    """NaN/inf -> None (JSON null)"""
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))): return None
    if isinstance(x, dict): return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)): return [clean(v) for v in x]
    return x

def read_jsonl(path):
    out = []
    try:
        with open(path) as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try: out.append(json.loads(ln))
                    except Exception: pass   # 半行(进程被杀)忽略
    except FileNotFoundError: pass
    return out

def load_state(name, default):
    try: return json.load(open(os.path.join(RUN, name + "_state.json")))
    except Exception: return default
def save_state(name, st):
    p = os.path.join(RUN, name + "_state.json"); tmp = p + ".tmp"
    json.dump(st, open(tmp, "w")); os.replace(tmp, p)

def pidfile(name):
    p = os.path.join(RUN, name + ".pid"); open(p, "w").write(str(os.getpid()))
    def bye(*_): sys.exit(0)
    signal.signal(signal.SIGTERM, bye)

def marks_src(coin): return ("hl.db marks", HLDB, "marks") if coin.startswith("xyz:") else ("whale.db m_marks", WHALE, "m_marks")

def bars_1m(coin, t0, t1):
    """[t0, t1) 内每分钟最后一个 HL mark -> {minute_ms: px}; 无观测的分钟不出现 (null)。"""
    src, path, tbl = marks_src(coin)
    c = ro(path)
    try:
        rows = c.execute(f"SELECT ts, mark FROM {tbl} WHERE coin=? AND ts>=? AND ts<? AND mark>0 ORDER BY ts", (coin, t0, t1)).fetchall()
    finally: c.close()
    out = {}
    for ts, m in rows: out[ts // MIN * MIN] = m
    return out

def pctl(hist, v):
    if v is None or not hist: return None
    lo = sum(1 for x in hist if x < v); eq = sum(1 for x in hist if x == v)
    return (lo + 0.5 * eq) / len(hist)

def cst(ms): return dt.datetime.fromtimestamp(ms / 1000, dt.timezone(dt.timedelta(hours=8))).strftime("%m-%d %H:%M")

def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs: return None
    n = len(xs); return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
