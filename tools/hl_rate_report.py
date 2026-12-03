#!/usr/bin/env python3
"""HL 限速/新鲜度体检(只读): 日志 429 计数、限速器账本 weight/min、持仓快照新鲜度、coverage.json、events.jsonl 新币、depth/coinalyze 新鲜度。
用法: hl_rate_report.py [--since 'MM-DD HH:MM'] [--until 'MM-DD HH:MM']   (北京时间, 日志时间戳本身即北京时间)
所有数字均为现场读取; 读不到的输出 null, 不估算。"""
import json, os, re, sys, time, glob, argparse
ap = argparse.ArgumentParser(); ap.add_argument("--since"); ap.add_argument("--until"); a = ap.parse_args()
now = time.time()
def win(ts):  # ts 'MM-DD HH:MM:SS'
    return (not a.since or ts[:len(a.since)] >= a.since) and (not a.until or ts[:len(a.until)] < a.until)
out = {"generated": time.strftime("%Y-%m-%d %H:%M:%S (UTC+8)"), "window": [a.since, a.until]}
P = "/workspace/whale-bot/hl-probe/"; Q = "/workspace/whale-bot/quant/run/"
c429 = {}
def cnt(name, path, pat, tsre=r"^(\d\d-\d\d \d\d:\d\d:\d\d)"):
    n = 0
    try:
        for l in open(path, errors="replace"):
            if re.search(pat, l):
                m = re.match(tsre, l)
                if m and win(m.group(1)): n += 1
    except FileNotFoundError: n = None
    c429[name] = n
cnt("collector.py(REST xyz)", P + "collector.log", r"429")
cnt("main_collector.py(REST)", P + "main_collector.log", r"429")
# depth 日志时间格式 2026-10-29 10:44:44,050
def cnt2(name, path):
    n = 0
    try:
        for l in open(path, errors="replace"):
            if "429" in l and len(l) > 19 and win(l[5:19]): n += 1
    except FileNotFoundError: n = None
    c429[name] = n
cnt2("depth_collector(REST l2Book)", Q + "depth.log")
# hlmain: 每 5 分钟一行累计 rl=; 取窗口内首末差 (跨重启时累计会归零 -> 分段求和)
try:
    rl = []
    for l in open(P + "hlmain.log", errors="replace"):
        m = re.match(r"^(\d\d-\d\d \d\d:\d\d:\d\d).*polls\(5m\)=(\d+) err=(\d+) rl=(\d+)", l)
        if m and win(m.group(1)): rl.append((m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))))
    d = 0; polls = 0
    for i in range(1, len(rl)):
        x = rl[i][3] - rl[i-1][3]; d += x if x >= 0 else rl[i][3]; polls += rl[i][1]
    c429["hlmain(WS post rate-limited)"] = d if len(rl) > 1 else None
    out["hlmain_polls_per_min"] = round(polls / (5 * (len(rl) - 1)), 1) if len(rl) > 1 else None
except FileNotFoundError: pass
# 限速器自带计数(新)
L = "/workspace/whale-bot/run/hlrate_state.json"
try:
    st = json.load(open(L)); mins = st.get("minutes", {})
    sel = {k: v for k, v in mins.items() if (not a.since or time.strftime("%m-%d %H:%M", time.localtime(int(k) * 60)) >= a.since) and (not a.until or time.strftime("%m-%d %H:%M", time.localtime(int(k) * 60)) < a.until) and int(k) < int(now // 60)}
    agg = {}
    for k, v in sel.items():
        for proc, d in v.items():
            g = agg.setdefault(proc, {"weight": 0, "calls": 0, "429": 0})
            for f in g: g[f] += d.get(f, 0)
    n = len(sel)
    out["limiter_minutes"] = n
    out["limiter_weight_per_min"] = {p: round(g["weight"] / n, 1) for p, g in agg.items()} if n else None
    out["limiter_429_total"] = {p: g["429"] for p, g in agg.items()} if n else None
    tot = {}
    for k, v in sel.items():
        for proc, d in v.items():
            ch = proc.split("/")[0]; tot.setdefault(k, {}).setdefault(ch, 0); tot[k][ch] += d.get("weight", 0)
    for ch in ("rest", "ws"):
        vals = [t.get(ch, 0) for t in tot.values()]
        out[f"limiter_{ch}_weight_per_min"] = dict(mean=round(sum(vals) / len(vals), 1), max=max(vals), min=min(vals)) if vals else None
except FileNotFoundError: out["limiter"] = None
out["429_in_window"] = c429
# 持仓快照
pos = {}
for f in sorted(glob.glob("/workspace/shared/whale/positions/*.json")):
    if f.endswith("latest_index.json"): continue
    try: d = json.load(open(f))
    except Exception: continue
    ts = d.get("ts"); ps = d.get("positions", [])
    totu = sum(p["notional_usd"] for p in ps)
    f5 = sum(p["notional_usd"] for p in ps if ts - p["updated_ts"] <= 300_000)
    f15 = sum(p["notional_usd"] for p in ps if ts - p["updated_ts"] <= 900_000)
    pos[d.get("coin")] = dict(file_age_s=round(now - ts / 1000), n=d.get("n"), pos_age_p50_s=d.get("pos_age_p50_s"),
                              usd_share_updated_5m=round(f5 / totu, 3) if totu else None, usd_share_updated_15m=round(f15 / totu, 3) if totu else None)
out["positions"] = pos
try:
    cv = json.load(open("/workspace/shared/whale/coverage.json"))
    out["coverage"] = {"file_age_s": round(now - cv["ts"] / 1000), "coins": {k: (None if not v else dict(age_s=v["age_s"], long_cov=round(v["long_cov"], 3), short_cov=round(v["short_cov"], 3))) for k, v in cv["coins"].items()}}
except Exception as e: out["coverage"] = repr(e)
ev = {}
try:
    with open("/workspace/shared/whale/events.jsonl", "rb") as fh:
        fh.seek(0, 2); sz = fh.tell(); fh.seek(max(0, sz - 30_000_000)); fh.readline()
        for l in fh:
            try: e = json.loads(l)
            except Exception: continue
            t = time.strftime("%m-%d %H:%M", time.localtime(e.get("collected_ts", 0) / 1000))
            if (a.since and t < a.since) or (a.until and t >= a.until): continue
            k = e.get("coin"); ev.setdefault(k, {}); ev[k][e.get("kind")] = ev[k].get(e.get("kind"), 0) + 1
except FileNotFoundError: pass
out["events_in_window"] = ev
dep = {}
for f in glob.glob("/workspace/shared/depth/latest/*.json"):
    dep[os.path.basename(f)] = round(now - os.path.getmtime(f))
out["depth_latest_file_age_s"] = dep
ca = {}
for f in glob.glob("/workspace/shared/coinalyze/*"):
    if os.path.isfile(f): ca[os.path.basename(f)] = round(now - os.path.getmtime(f))
out["coinalyze_file_age_s"] = ca
print(json.dumps(out, ensure_ascii=False, indent=1))
