"""只读健康快照：打印 4 个 Quant 进程的产物新鲜度（时间按 Asia/Shanghai UTC+8 显示）。"""
import json, os, time, datetime as dt, glob
TZ = dt.timezone(dt.timedelta(hours=8))
def t(ms):
    return None if ms is None else dt.datetime.fromtimestamp(ms / 1000, TZ).strftime("%m-%d %H:%M:%S")
def j(p):
    try: return json.load(open(p))
    except Exception as e: return {"_err": repr(e)}
now = time.time() * 1000
print("now", t(now), "(UTC+8)")
d = j("/workspace/shared/depth/status.json")
items = d.get("items", {})
unh = [k for k, v in items.items() if not v.get("healthy")]
print("depth status pid=%s started=%s updated=%s age=%.0fs items=%d unhealthy=%s coins=%s" % (d.get("pid"), t(d.get("started_ts")), t(d.get("updated_ts")), (now - (d.get("updated_ts") or 0)) / 1000, len(items), unh, d.get("coins")))
for c in ["BTC", "xyz_GOLD"]:
    L = j("/workspace/shared/depth/latest/%s.json" % c)
    print("  depth latest", c, {v: (r.get("ok"), r.get("mid"), t(r.get("ts"))) for v, r in L.items() if isinstance(r, dict)})
s = j("/workspace/shared/coinalyze/status.json")
print("coinalyze pid=%s started=%s last_cycle=%s ok=%s cycles=%s calls_60s=%s total=%s 429=%s errs=%s" % (s.get("pid"), t(s.get("started_ts")), t(s.get("last_cycle_ts")), s.get("last_cycle_ok"), s.get("cycles"), s.get("calls_last_60s"), s.get("calls_total"), s.get("http_429_total"), s.get("last_cycle_errors")))
for c in ["BTC", "ETH", "HYPE", "ZEC", "xyz_SP500", "xyz_XYZ100", "xyz_GOLD", "xyz_CL"]:
    L = j("/workspace/shared/fusion/%s_latest.json" % c)
    E = j("/workspace/shared/fusion/%s_event_study.json" % c)
    bp = L.get("binance_perp")
    bps = None if bp is None else (bp.get("ok"), bp.get("age_s"), bp.get("oi_usd"))
    print("  fusion %-10s latest gen=%s ok=%s mid=%s binance_perp=%s | event_study gen=%s skipped=%s" % (c, t(L.get("generated_ts")), L.get("ok"), (L.get("depth") or {}).get("mid"), bps, t(E.get("generated_ts")), E.get("skipped")))
p = "/workspace/shared/fusion/alerts.jsonl"
print("alerts.jsonl size", os.path.getsize(p), "mtime", t(os.path.getmtime(p) * 1000))
