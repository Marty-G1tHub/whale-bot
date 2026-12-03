"""清算逼近 旧规则 vs 新规则(档位去重) 回放对比. 只读.
口径/限制(重要): 历史各时刻的持仓快照没有留存, 本回放用【当前】pos_now/m_pos_now(仓位大小/清算价冻结) + 历史标记价序列(每分钟取 <=t 的最近一个 marks/m_marks)
重算每分钟的 liq_info; 旧规则=任一触发即放行+60分钟冷却(不考虑每小时配额), 新规则=旧规则基础上再过 liq_gate(档位去重)+liq_tick(重置). 因此是【近似】, 不是真实历史重现.
用法: python liq_replay.py [起始ms] [结束ms] [coin,coin,...] [baseline: 任意第4参数=模拟启动基线]"""
import sys, json, sqlite3, copy, bisect
import alerts as A, cryptoview, db

def series(c, table, coin, t0):
    rows = c.execute(f"SELECT ts, mark, oi_coin FROM {table} WHERE coin=? AND ts>=? AND mark>0 ORDER BY ts", (coin, t0 - 600000)).fetchall()
    return [r[0] for r in rows], rows

def run(t0, t1, coins, baseline=False):
    cfg = copy.deepcopy(A.load_cfg()); cfg["liq"]["band_dedup"] = True
    hc = sqlite3.connect(f"file:{db.DB}?mode=ro", uri=True); hc.row_factory = sqlite3.Row
    wc = cryptoview.ro(); res = {}
    for coin in coins:
        crypto = cryptoview.is_crypto(coin); c = wc if crypto else hc
        ts, rows = series(c, "m_marks" if crypto else "marks", coin, t0)
        if not ts: res[coin] = None; continue
        st = {"liq_band": {}}; last_old = None; last_new = None; old = []; new = []; first = ts[0] + 1
        t = max(t0, ts[0] + 1000)
        while t <= t1:
            i = bisect.bisect_right(ts, t) - 1
            if i < 0: t += 60000; continue
            ms, mk, oic = rows[i]; mv = dict(mark=mk, oi_usd=oic * mk); now_s = t / 1000
            info = A.liq_info(c, coin, mv, cfg); A.liq_tick(st, cfg, coin, info, now_s)
            if baseline and last_old is None and info["sides"]:   # 模拟进程启动基线: 已触发的只登记冷却与档位, 不计推送
                last_old = last_new = now_s; A.liq_commit(st, cfg, coin, info, now_s); t += 60000; continue
            if info["sides"]:
                if last_old is None or now_s - last_old >= cfg["liq"]["cooldown_min"] * 60: last_old = now_s; old.append(t)
                if last_new is None or now_s - last_new >= cfg["liq"]["cooldown_min"] * 60:
                    go, det = A.liq_gate(st, cfg, coin, info, now_s)
                    if go: last_new = now_s; A.liq_commit(st, cfg, coin, info, now_s); new.append((t, [(d["side"], d["band"], d["why"]) for d in det]))
            t += 60000
        res[coin] = dict(first_mark_ms=ts[0], old=old, new=new)
    return res

if __name__ == "__main__":
    import datetime as dt
    t0 = int(sys.argv[1]); t1 = int(sys.argv[2]); coins = sys.argv[3].split(",")
    r = run(t0, t1, coins, baseline=(len(sys.argv) > 4)); hm = lambda ms: dt.datetime.fromtimestamp(ms / 1000).strftime("%H:%M")
    to = tn = 0
    for coin, v in r.items():
        if not v: print(coin, "无标记价数据"); continue
        print(f"{coin:14s} 旧规则 {len(v['old'])} 次: {[hm(x) for x in v['old']]}   新规则 {len(v['new'])} 次: {[(hm(x), d) for x, d in v['new']]}"); to += len(v["old"]); tn += len(v["new"])
    print("合计 旧", to, "新", tn)
