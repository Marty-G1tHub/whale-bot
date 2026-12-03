"""Whale Bot 持仓快照导出器 (只读 DB, 不调 API): whale.db m_pos_now(主市场) / hl.db pos_now(xyz) -> /workspace/shared/whale/positions/
每币一个 JSON + latest_index.json. 供 Quant Bot 做清算分档. 只读分析, 不下单, 无交易密钥.
规则: 仅 szi!=0; side=sign(szi); notional=|szi|*当前标记价; 清算价缺失/无效 -> null (绝不写 0); 标记价过期(>120s) -> 该币不更新文件(保留上次文件, 索引里标 stale)."""
import json, os, time, hashlib, traceback
import wcommon as W, wmetrics as M

COMP = "wsnap"
OUT = os.path.join(W.SHARED, "positions")
INTERVAL_S = 60
# 优先币: Quant 关心的 5 个; 其后为便宜可读的其它 xyz
COINS = ["BTC", "ETH", "HYPE", "ZEC", "xyz:SP500", "xyz:XYZ100", "xyz:GOLD", "xyz:CL"]
SALT = "whale-bot-v1:"

def fname(coin): return coin.replace(":", "_") + ".json"
def addr_hash(a): return hashlib.sha256((SALT + a.lower()).encode()).hexdigest()[:10]
def atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, path)

def snap_coin(coin, ch, cw, now):
    m = M.mark_of(coin, ch, cw)
    if not m: return None, "无标记价"
    mark, mts = m[0], m[1]
    if now - mts > M.STALE_MARK_MS: return None, f"标记价过期 {round((now-mts)/1000)}s"
    xyz = M.is_xyz(coin)
    q = "SELECT addr,szi,entry,liq,ts,lev,lev_type FROM " + ("pos_now" if xyz else "m_pos_now") + " WHERE coin=? AND szi!=0"
    rows = (ch if xyz else cw).execute(q, (coin,)).fetchall()
    pos = []; old = 0; st = {"long": dict(n=0, usd=0.0, nu=0.0, nn=0, n_inv=0, n_miss=0, mu=0.0), "short": dict(n=0, usd=0.0, nu=0.0, nn=0, n_inv=0, n_miss=0, mu=0.0)}
    for r in rows:
        if now - r["ts"] > M.MAX_POS_AGE_MS: old += 1; continue
        side = "long" if r["szi"] > 0 else "short"; usd = abs(r["szi"]) * mark
        raw = r["liq"]
        if raw is None or raw <= 0: liq, ls = None, "missing"
        elif M.valid_liq(side, raw, mark): liq, ls = raw, "ok"
        else:                                      # 有原始值但被 compute.py 同规则判无效 -> liq=null, 原始值保留在 liq_raw, 原因写 liq_status
            liq = None
            wrong = (raw >= mark) if side == "long" else (raw <= mark)
            ls = "wrong_side" if wrong else "far_gt60pct"
        s = st[side]; s["n"] += 1; s["usd"] += usd
        if liq is None:
            s["nn"] += 1; s["nu"] += usd
            if ls != "missing": s["n_inv"] += 1
            else: s["n_miss"] += 1; s["mu"] += usd
        pos.append(dict(addr_hash=addr_hash(r["addr"]), side=side, notional_usd=round(usd, 2), liq=None if liq is None else round(liq, 6),
                        liq_raw=None if (raw is None or raw <= 0) else round(raw, 6), liq_status=ls, entry=r["entry"], updated_ts=r["ts"], lev=r["lev"], lev_type=r["lev_type"]))
    pos.sort(key=lambda p: -p["notional_usd"])
    def share(s): return None if s["usd"] <= 0 else round(s["nu"] / s["usd"], 4)
    def mshare(s): return None if s["usd"] <= 0 else round(s["mu"] / s["usd"], 4)
    cov = None
    try:
        c = M.coverage_row(coin, ch, cw)
        if c: cov = dict(ts=c["ts"], age_s=c["age_s"], long_cov=round(c["long_cov"], 4), short_cov=round(c["short_cov"], 4), oi_usd=c["oi_usd"],
                         pointer="/workspace/shared/whale/coverage.json#coins." + coin,
                         note="单边覆盖率=样本方向名义/(OI/2); 覆盖率快照约每 300s 更新一次, 与本快照时点不同步")
    except Exception: cov = None
    ages = [now - p["updated_ts"] for p in pos]
    doc = dict(schema="whale_positions/v1", coin=coin, ts=now, mark=mark, mark_ts=mts,
               mark_src="hl.db marks (xyz)" if xyz else "whale.db m_marks",
               source="hl.db pos_now (clearinghouseState 轮询)" if xyz else "whale.db m_pos_now (clearinghouseState WS post 轮询)",
               n=len(pos), n_long=st["long"]["n"], n_short=st["short"]["n"], long_usd=round(st["long"]["usd"], 2), short_usd=round(st["short"]["usd"], 2),
               liq_null_share=dict(long=share(st["long"]), short=share(st["short"]), basis="该方向样本中 liq=null(缺失 + 无效)的名义占比; 与 events.jsonl 的 liq_null_share 同口径",
                                   missing_only_long=mshare(st["long"]), missing_only_short=mshare(st["short"]), missing_basis="仅 API 未给清算价(liq_status=missing)的名义占比",
                                   count_long=st["long"]["nn"], count_short=st["short"]["nn"], count_missing_long=st["long"]["n_miss"], count_missing_short=st["short"]["n_miss"],
                                   count_invalid_long=st["long"]["n_inv"], count_invalid_short=st["short"]["n_inv"]),
               excluded_older_than_3h=old, pos_age_p50_s=round(sorted(ages)[len(ages)//2] / 1000) if ages else None, coverage=cov,
               note="仅样本内地址, 非全市场; updated_ts=该仓位最近一次被轮询到的时间(不是开仓时间); liq=null 表示缺失(liq_status=missing)或被 compute.py 同规则判无效(wrong_side=方向矛盾; far_gt60pct=距现价>60%, 原始值在 liq_raw, 属「远端清算价」, 不建议当近端清算分档); liq 与 liq_raw 在缺失时都为 null, 绝不为 0; addr_hash=sha256(salt+地址)[:10], 仅用于跨快照对齐",
               positions=pos)
    return doc, None

def run_once(conn=None):
    now = W.now_ms(); ch = W.hlro(); cw = W.wconn(ro=True); idx = {}
    os.makedirs(OUT, exist_ok=True)
    try:
        old_idx = {}
        try: old_idx = json.load(open(os.path.join(OUT, "latest_index.json"))).get("coins", {})
        except Exception: pass
        for coin in COINS:
            try: doc, why = snap_coin(coin, ch, cw, now)
            except Exception as e: doc, why = None, "异常 " + repr(e)[:120]
            path = os.path.join(OUT, fname(coin))
            if doc:
                atomic(path, doc)
                idx[coin] = dict(path=path, ts=doc["ts"], n=doc["n"], n_long=doc["n_long"], n_short=doc["n_short"], liq_null_share=doc["liq_null_share"],
                                 coverage_ts=(doc["coverage"] or {}).get("ts"), coverage_pointer=f"/workspace/shared/whale/coverage.json#coins.{coin}", stale=False, stale_reason=None)
            else:
                o = old_idx.get(coin)   # 保留上次文件的元信息, 标 stale; 不补值
                idx[coin] = dict(o or dict(path=path, ts=None, n=None), stale=True, stale_reason=why)
        atomic(os.path.join(OUT, "latest_index.json"), dict(schema="whale_positions_index/v1", ts=now, interval_s=INTERVAL_S, coins=idx,
               note="stale=true 表示该币本轮未更新(标记价过期等), 文件内容是旧的, 以 ts 为准; 不用旧值补新值"))
        return idx
    finally: ch.close(); cw.close()

def main():
    conn = W.winit(); W.log(COMP, "启动 interval", INTERVAL_S)
    while True:
        t = time.time()
        try:
            idx = run_once()
            bad = [k for k, v in idx.items() if v["stale"]]
            W.heartbeat(conn, COMP, "ok" if not bad else "degraded", coins=len(idx), stale_coins=bad)
        except Exception: W.log(COMP, "err", traceback.format_exc()[-500:])
        time.sleep(max(1, INTERVAL_S - (time.time() - t)))

if __name__ == "__main__":
    if "--once" in os.sys.argv: print(json.dumps({k: {x: y for x, y in v.items() if x != "path"} for k, v in run_once().items()}, ensure_ascii=False, indent=1))
    else:
        while True:
            try: main()
            except Exception as e: print("崩溃重启", repr(e), flush=True); time.sleep(5)
