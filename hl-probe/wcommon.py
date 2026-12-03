"""Whale Bot 扩展模块公共部分: 独立 DB data/whale.db (避免与 hl.db 的 collector 抢锁), 心跳/健康, 常量.
安全约束: 全部为公开只读行情接口, 不使用任何交易密钥, 不下单."""
import sqlite3, time, json, os, threading, traceback

WDB = "/workspace/hl-probe/data/whale.db"
HLDB = "/workspace/hl-probe/data/hl.db"
SHARED = "/workspace/shared/whale"
DEPTH_DIR = "/workspace/shared/depth"
UA = {"User-Agent": "whale-bot/1.0 (read-only public data)"}

# 跟踪的币种(规范名). HL 主市场 coin 名即规范名; xyz:GOLD <-> 规范 XAU
COINS = ["BTC", "ETH", "HYPE", "ZEC", "XAU"]   # 2026-10-29 收缩到 8 个监控标的的 CEX 对应(XAU=xyz:GOLD; SP500/XYZ100/CL 无 CEX 永续)
CEX_COINS = COINS
XYZ_ALIAS = {"xyz:GOLD": "XAU"}

SCHEMA = """
PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS hb(comp TEXT PRIMARY KEY, ts INTEGER, status TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS m_state(addr TEXT PRIMARY KEY, src TEXT, lb_av REAL DEFAULT 0, prio INTEGER DEFAULT 1,
  last_poll INTEGER DEFAULT 0, next_poll INTEGER DEFAULT 0, has_main INTEGER DEFAULT 0, main_val REAL DEFAULT 0, fails INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_ms_due ON m_state(next_poll, prio);
CREATE INDEX IF NOT EXISTS ix_ms_lb ON m_state(last_poll, lb_av);
CREATE TABLE IF NOT EXISTS m_pos_now(addr TEXT, coin TEXT, ts INTEGER, szi REAL, entry REAL, pv REAL, upnl REAL, liq REAL, margin REAL,
  lev_type TEXT, lev INTEGER, PRIMARY KEY(addr, coin));
CREATE INDEX IF NOT EXISTS ix_mpn_coin ON m_pos_now(coin);
CREATE TABLE IF NOT EXISTS m_pos_hist(ts INTEGER, addr TEXT, coin TEXT, szi REAL, entry REAL, mark REAL, prev_szi REAL, prev_ts INTEGER);
CREATE INDEX IF NOT EXISTS ix_mph ON m_pos_hist(coin, ts);
CREATE TABLE IF NOT EXISTS m_marks(ts INTEGER, coin TEXT, mark REAL, oracle REAL, oi_coin REAL, funding REAL, vlm REAL);
CREATE INDEX IF NOT EXISTS ix_mm ON m_marks(coin, ts);
CREATE TABLE IF NOT EXISTS m_cov(ts INTEGER, coin TEXT, long_usd REAL, short_usd REAL, oi_usd REAL, n_long INTEGER, n_short INTEGER,
  n_polled INTEGER, n_pool INTEGER, n_holders INTEGER);
CREATE INDEX IF NOT EXISTS ix_mc ON m_cov(coin, ts);
CREATE TABLE IF NOT EXISTS m_big(ts INTEGER, coin TEXT, px REAL, sz REAL, usd REAL, side TEXT, buyer TEXT, seller TEXT, tid INTEGER, PRIMARY KEY(coin, tid));
CREATE INDEX IF NOT EXISTS ix_mb ON m_big(ts);
CREATE TABLE IF NOT EXISTS hl_liq(k TEXT PRIMARY KEY, ts INTEGER, addr TEXT, coin TEXT, side TEXT, sz REAL, px REAL, usd REAL, status TEXT, src TEXT, collected INTEGER);
CREATE INDEX IF NOT EXISTS ix_hl_liq ON hl_liq(coin, ts);
CREATE TABLE IF NOT EXISTS cex_liq(venue TEXT, k TEXT, ts INTEGER, coin TEXT, inst TEXT, side TEXT, px REAL, qty REAL, usd REAL, src TEXT, collected INTEGER, PRIMARY KEY(venue, k));
CREATE INDEX IF NOT EXISTS ix_cl ON cex_liq(coin, ts);
CREATE TABLE IF NOT EXISTS cex_oi(ts INTEGER, venue TEXT, coin TEXT, oi_usd REAL, oi_coin REAL, mark REAL, src TEXT);
CREATE INDEX IF NOT EXISTS ix_co ON cex_oi(coin, venue, ts);
CREATE TABLE IF NOT EXISTS cex_fund(ts INTEGER, venue TEXT, coin TEXT, rate REAL, interval_h REAL, src TEXT);
CREATE INDEX IF NOT EXISTS ix_cf ON cex_fund(coin, venue, ts);
CREATE TABLE IF NOT EXISTS cex_ls(ts INTEGER, venue TEXT, coin TEXT, kind TEXT, period TEXT, long_share REAL, ratio REAL, src TEXT, PRIMARY KEY(venue, coin, kind, period, ts));
CREATE TABLE IF NOT EXISTS cex_big(venue TEXT, k TEXT, ts INTEGER, coin TEXT, px REAL, qty REAL, usd REAL, side TEXT, src TEXT, PRIMARY KEY(venue, k));
CREATE INDEX IF NOT EXISTS ix_cb ON cex_big(coin, ts);
CREATE TABLE IF NOT EXISTS ev(key TEXT PRIMARY KEY, ts INTEGER, line TEXT);
CREATE INDEX IF NOT EXISTS ix_ev ON ev(ts);
"""

def now_ms(): return int(time.time() * 1000)
def log(comp, *a): print(time.strftime("%m-%d %H:%M:%S"), f"[{comp}]", *a, flush=True)

def wconn(ro=False):
    if ro:
        c = sqlite3.connect(f"file:{WDB}?mode=ro", uri=True, timeout=30, check_same_thread=False)
    else:
        c = sqlite3.connect(WDB, timeout=60, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def winit():
    c = wconn(); c.executescript(SCHEMA); c.commit(); return c

def hlro():
    c = sqlite3.connect(f"file:{HLDB}?mode=ro", uri=True, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row; return c

_hb_lock = threading.Lock()
def heartbeat(conn, comp, status="ok", **detail):
    """status: ok / degraded / stale / down. detail 为 JSON. 写入 hb 表, 由 wevents.py 汇总到 /workspace/shared/whale/health.json"""
    with _hb_lock:
        conn.execute("INSERT OR REPLACE INTO hb VALUES(?,?,?,?)", (comp, now_ms(), status, json.dumps(detail, ensure_ascii=False)))
        conn.commit()

def guard(comp, fn, *a, sleep=5, **k):
    """崩溃自动重启包装"""
    while True:
        try: fn(*a, **k)
        except Exception as e:
            log(comp, "崩溃, 重启中:", repr(e)[:200]); traceback.print_exc(); time.sleep(sleep)
