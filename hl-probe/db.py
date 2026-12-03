import sqlite3, threading, time
DB = "/workspace/hl-probe/data/hl.db"
_lock = threading.RLock()
SCHEMA = """
PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS addrs(
  addr TEXT PRIMARY KEY, src TEXT, first_seen INTEGER, lb_av REAL DEFAULT 0,
  last_xyz_trade INTEGER DEFAULT 0, last_poll INTEGER DEFAULT 0, next_poll INTEGER DEFAULT 0,
  has_xyz INTEGER DEFAULT 0, xyz_val REAL DEFAULT 0, prio INTEGER DEFAULT 1, fails INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_due ON addrs(prio DESC, next_poll);
CREATE TABLE IF NOT EXISTS pos_now(
  addr TEXT, coin TEXT, ts INTEGER, szi REAL, entry REAL, pv REAL, upnl REAL, liq REAL, margin REAL,
  lev_type TEXT, lev INTEGER, PRIMARY KEY(addr,coin));
CREATE INDEX IF NOT EXISTS ix_pn_coin ON pos_now(coin);
CREATE TABLE IF NOT EXISTS pos_hist(
  ts INTEGER, addr TEXT, coin TEXT, szi REAL, entry REAL, mark REAL, prev_szi REAL, prev_ts INTEGER);
CREATE INDEX IF NOT EXISTS ix_ph ON pos_hist(coin, ts);
CREATE TABLE IF NOT EXISTS fills(
  tid INTEGER, coin TEXT, ts INTEGER, px REAL, sz REAL, side TEXT, buyer TEXT, seller TEXT,
  PRIMARY KEY(coin,tid));
CREATE INDEX IF NOT EXISTS ix_f_ts ON fills(ts);
CREATE INDEX IF NOT EXISTS ix_f_b ON fills(buyer, ts);
CREATE INDEX IF NOT EXISTS ix_f_s ON fills(seller, ts);
CREATE TABLE IF NOT EXISTS marks(ts INTEGER, coin TEXT, mark REAL, oracle REAL, oi_coin REAL);
CREATE INDEX IF NOT EXISTS ix_m ON marks(coin, ts);
CREATE TABLE IF NOT EXISTS cov(
  ts INTEGER, coin TEXT, long_usd REAL, short_usd REAL, oi_usd REAL, n_long INTEGER, n_short INTEGER,
  n_polled INTEGER, n_pool INTEGER, n_holders INTEGER);
CREATE INDEX IF NOT EXISTS ix_cov ON cov(coin, ts);
CREATE TABLE IF NOT EXISTS opt_trades(
  ts INTEGER, ccy TEXT, instrument TEXT, kind TEXT, direction TEXT, price_usd REAL, amount REAL, premium_usd REAL,
  strike REAL, expiry TEXT, iv REAL, trade_id TEXT PRIMARY KEY);
CREATE INDEX IF NOT EXISTS ix_opt ON opt_trades(ccy, ts);
"""
def conn():
    c = sqlite3.connect(DB, timeout=60, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c
def init():
    c = conn(); c.executescript(SCHEMA); c.commit(); return c
def now_ms(): return int(time.time() * 1000)

OPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS opt_oi(
  ts INTEGER, exch TEXT, ccy TEXT, instrument TEXT, kind TEXT, strike REAL, expiry TEXT,
  oi_und REAL, oi_usd REAL, und_px REAL, PRIMARY KEY(exch, instrument, ts));
CREATE INDEX IF NOT EXISTS ix_oi ON opt_oi(ccy, ts);
CREATE TABLE IF NOT EXISTS pos_main(
  addr TEXT, coin TEXT, ts INTEGER, szi REAL, entry REAL, pv REAL, upnl REAL, liq REAL, lev_type TEXT, lev INTEGER,
  PRIMARY KEY(addr, coin));
CREATE INDEX IF NOT EXISTS ix_pm ON pos_main(coin);
CREATE TABLE IF NOT EXISTS pm_state(addr TEXT PRIMARY KEY, last_poll INTEGER DEFAULT 0);
"""
def init_opt():
    """期权多交易所迁移: opt_trades 增加 exch/idx_px/blk 列, 新增 opt_oi/pos_main. 幂等, 不动 collector.py 的表."""
    c = conn(); c.execute("PRAGMA journal_mode=WAL")
    cols = {r[1] for r in c.execute("PRAGMA table_info(opt_trades)")}
    for name, ddl in (("exch", "TEXT DEFAULT 'Deribit'"), ("idx_px", "REAL"), ("blk", "INTEGER DEFAULT 0")):
        if name not in cols: c.execute(f"ALTER TABLE opt_trades ADD COLUMN {name} {ddl}")
    c.executescript(OPT_SCHEMA); c.execute("CREATE INDEX IF NOT EXISTS ix_opt_ts ON opt_trades(ts)"); c.commit(); return c
