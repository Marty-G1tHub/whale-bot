"""融合告警消费者 (Whale Bot 为 Telegram 唯一出口).
读 /workspace/shared/fusion/alerts.jsonl (Quant Bot 写候选, 格式见该目录 ALERTS.md), 过滤后经 tg-push 契约出图推送.
规则:
  - 只有 kind=cascade_risk 可单独推送; local_over_bin 永不单独推送, 仅记录, 并在 4 小时关键价位快报里作为一行带出(须 as_of 仍在 10 分钟内).
  - 拒绝: as_of 超过 10 分钟 / 缺 px_now 或 levels / 缺必填字段 / id 在去重窗口内已处理 / 不在允许 kind.
  - 预算: 与 alerts.py 共用每小时 max_per_hour (读 alerts_state.json 的 sent_ts + 本消费者自己的 sent_ts, 合计).
  - 推送: 只走 /workspace/tg-push/push_photo_tg.py (sendPhoto, 一行 caption 含现价+关键价位), 不用 sendMessage/HTML, 永不打印 token.
  - 默认 dry-run: 只渲染 PNG 到 alerts_out/ 并调用 push_photo_tg.py --dry-run. 实推需同时: 命令行 --live 且 fusion_alerts_config.json 里 "live": true.
状态: fusion_alerts_state.json (独立文件, 避免与 alerts.py 整体读写 alerts_state.json 互相覆盖). 日志: fusion_alerts.log, alerts_out/fusion_log_YYYYMMDD.jsonl
只读分析, 不下单."""
import argparse, json, math, os, re, subprocess, sys, time, traceback
from datetime import datetime, timezone, timedelta
import pushquota, fusion_price as FP

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.environ.get("FUSION_SRC", "/workspace/shared/fusion/alerts.jsonl")
STATE = os.environ.get("FUSION_STATE", os.path.join(HERE, "fusion_alerts_state.json"))
CFG = os.path.join(HERE, "fusion_alerts_config.json")
MAIN_STATE = os.environ.get("FUSION_MAIN_STATE", os.path.join(HERE, "alerts_state.json"))
MAIN_CFG = os.path.join(HERE, "alerts_config.json")
OUT_DIR = os.environ.get("FUSION_OUT", os.path.join(HERE, "alerts_out"))
PUSH = "/workspace/tg-push/push_photo_tg.py"
SECRETS = "/workspace/tg-push/secrets/telegram.json"
CST = timezone(timedelta(hours=8))
PUSH_KINDS = {"cascade_risk"}
RECORD_ONLY_KINDS = {"local_over_bin"}
REQUIRED = ("id", "ts", "coin", "kind", "px_now", "levels", "as_of", "source", "summary")
DEFAULT_PRICE = {"cooldown_min": 30, "merge_hold_s": 30, "merge_window_s": 120, "retry_s": 180, "whale_window": "15m", "flow_max_age_s": 180,
                 "whale_default_floor_usd": 100000, "whale_floor_usd": {"BTC": 1000000, "ETH": 500000, "SOL": 200000, "HYPE": 200000, "xyz:GOLD": 100000},
                 "watch_keep_min": 240, "watch_digest_max": 3}
DEFAULT_CFG = {"live": False, "price_live": False, "max_age_s": 600, "id_cooldown_min": 60, "loop_seconds": 20, "digest_lob_max_age_s": 600, "lob_keep_h": 24, "price": DEFAULT_PRICE}
os.makedirs(OUT_DIR, exist_ok=True)

def log(*a): print(datetime.now(CST).strftime("%m-%d %H:%M:%S"), *a, flush=True)
def jload(p, d):
    try: return json.load(open(p))
    except Exception: return d
def jsave(p, o):
    tmp = p + ".tmp"; json.dump(o, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, p)
def cfg():
    c = dict(DEFAULT_CFG); c.update(jload(CFG, {}))
    c["price"] = dict(DEFAULT_PRICE, **(c.get("price") or {})); return c
def load_state():
    st = jload(STATE, {})
    for k, v in (("offset", 0), ("seen", {}), ("dry_seen", {}), ("sent_ts", []), ("lob", {}), ("counts", {}), ("rejects", {}), ("last_decisions", []), ("pm_pending", []), ("pm_watch", {}), ("pm_cd", {}), ("pm_cd_dry", {}), ("pm_seen", {})):
        st.setdefault(k, v)
    return st
def fpx(x): return f"{x:,.2f}" if abs(x) >= 100 else f"{x:,.4f}".rstrip("0").rstrip(".")
def asof_cst(ms): return datetime.fromtimestamp(ms / 1000, CST).strftime("%Y-%m-%d %H:%M")
def short_coin(c): return c.split(":")[-1]

def validate(r, now_ms, max_age_s):
    """返回 (ok, reason). 不修正、不补值."""
    if not isinstance(r, dict): return False, "not_object"
    for k in REQUIRED:
        if r.get(k) in (None, "", []): return False, "missing_" + k
    if r["kind"] not in PUSH_KINDS | RECORD_ONLY_KINDS | FP.PRICE_KINDS: return False, "kind_not_allowed"
    if r["kind"] in FP.PRICE_KINDS:
        if FP.tier_of(r) is None: return False, "bad_tier"
        if FP.direction_of(r) is None: return False, "missing_direction"
        if r.get("move_pct") is not None and not (isinstance(r["move_pct"], (int, float)) and not isinstance(r["move_pct"], bool) and math.isfinite(r["move_pct"])): return False, "bad_move_pct"
    if not isinstance(r["id"], str) or not isinstance(r["coin"], str) or not isinstance(r["summary"], str): return False, "bad_type"
    def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    if not num(r["px_now"]) or r["px_now"] <= 0: return False, "bad_px_now"
    if not isinstance(r["levels"], list) or not r["levels"] or not all(num(x) and x > 0 for x in r["levels"]): return False, "bad_levels"
    if not num(r["as_of"]) or r["as_of"] < 1e12: return False, "bad_as_of"      # 须为 UTC 毫秒
    age = (now_ms - r["as_of"]) / 1000
    if age > max_age_s: return False, "stale_as_of"
    if age < -60: return False, "as_of_in_future"
    return True, None

def shared_sent(st, now_s, window=3600):
    """合计 alerts.py (只读其 sent_ts) + 本消费者 sent_ts 在窗口内的推送数"""
    a = [t for t in jload(MAIN_STATE, {}).get("sent_ts", []) if now_s - t < window]
    b = [t for t in st["sent_ts"] if now_s - t < window]
    return len(a), len(b)

# ───────────────────────── 渲染 (复用 alerts.py 的卡片风格) ─────────────────────────
def render_card(r, path, when):
    import alerts as A
    c = A.Card(1600); y0 = header_y = 210
    side = r.get("side")
    sidetxt = {"long": "多头清算 → 砸 bid", "short": "空头清算 → 扫 ask"}.get(side, "")
    col, bg = (A.GREEN, A.GREEN_BG) if side == "long" else (A.RED, A.RED_BG) if side == "short" else (A.AMBER, A.AMBER_BG)
    c.rect(20, 20, A.W - 20, 26, A.AMBER)
    title = "连环清算压力"
    c.text(A.PX0, 84, title, 34, True, A.INK)
    c.chip(A.PX0 + A.tw(title, 34, True) + 16, 80, "融合分析 · 非交易建议", A.AMBER, A.AMBER_BG, 15)
    c.text(A.PX1, 80, "as-of " + asof_cst(r["as_of"]) + " CST", 17, False, A.SUB, "r")
    c.text(A.PX0, 150, short_coin(r["coin"]), 44, True, A.INK)
    c.text(A.PX1 - 230, 148, "现价", 18, False, A.AMBER, "r"); c.text(A.PX1, 150, fpx(r["px_now"]), 44, True, A.INK, "r")
    c.line(A.PX0, 178, A.PX1, 178, A.LINE)
    y = 214
    if sidetxt: c.chip(A.PX0, y, sidetxt, col, bg, 17); 
    flag = r.get("flag")
    if flag: c.text(A.PX1, y, f"累计标记 {flag}", 17, True, A.SUB, "r")
    ev = r.get("evidence") or {}; dr = ev.get("dr_pct")
    y += 44; c.text(A.PX0, y, "若触及可能加速的价位（非目标价）", 20, True, A.INK)
    if dr: c.text(A.PX0 + A.tw("若触及可能加速的价位（非目标价）", 20, True) + 12, y, f"只看 1x 日波幅（±{dr:.2f}%）以内 · 最近一档在前", 14, False, A.SUB)
    y += 14
    for px in r["levels"][:3]:
        y += 38; d = (px - r["px_now"]) / r["px_now"] * 100
        c.rr(A.PX0 - 8, y - 28, A.PX1 + 8, y + 10, 8, fill=A.GRAYBG)
        c.text(A.PX0 + 8, y, fpx(px), 24, True, A.INK); c.text(A.PX0 + 260, y, f"距现价 {d:+.2f}%" + (f"（{abs(d)/dr:.2f}x 日波幅）" if dr else ""), 18, False, col)
    y += 40
    y = c.wrap(A.PX0, y + 8, r["summary"], 17, A.INK, A.PX1 - A.PX0, 26)
    y += 14; c.line(A.PX0, y, A.PX1, y, A.LINE); y += 26
    cov = r.get("coverage") or {}
    covtxt = (f"覆盖率 多{cov['long_cov']*100:.0f}% 空{cov['short_cov']*100:.0f}%" if cov.get("available") and cov.get("long_cov") is not None and cov.get("short_cov") is not None else "覆盖率不可用")
    s = (f"数据类型：模型估算（采样持仓清算价 × HL 盘口深度快照），{covtxt}。仅统计采样到的大户地址，不是全市场。样本(有清算价的仓位) {r.get('sample_n')} 个。"
         "阈值为经验设定、未经回测；比值只表示相对深度的压力，价格触及该处可能加速，不是目标价、不是下单信号。按日波幅只看 1x 内为本看板自研设计，非行业标准。")
    y = c.wrap(A.PX0, y, s, 14, A.MUTE, A.PX1 - A.PX0, 21)
    c.text(A.PX0, y + 2, f"来源：{r['source']} · Hyperliquid 公开接口 · 仅供参考，不构成投资建议", 14, False, A.MUTE)
    return c.finish(path, y + 14)

def caption_of(r):
    lv = " / ".join(fpx(x) for x in r["levels"][:3])
    side = {"long": "多头", "short": "空头"}.get(r.get("side"), "")
    cov = r.get("coverage") or {}
    ct = (f"覆盖 多{cov['long_cov']*100:.0f}%/空{cov['short_cov']*100:.0f}%" if cov.get("available") and cov.get("long_cov") is not None and cov.get("short_cov") is not None else "覆盖率不可用")
    return f"{short_coin(r['coin'])} {side}连环清算压力 · 现价 {fpx(r['px_now'])} · 若触及 {lv} 可能加速（非目标价）· 数据类型：模型估算 · {ct} · as-of {asof_cst(r['as_of'])} CST · 非交易建议"[:400]

def push(path, slot, as_of_str, caption, dry):
    cmd = ["python3", PUSH, path, "--slot", slot, "--as-of", as_of_str, "--caption", caption]
    if dry: cmd.append("--dry-run")
    r = subprocess.run(cmd, env=dict(os.environ, TELEGRAM_SECRETS=SECRETS), capture_output=True, text=True, timeout=90)
    return r.returncode == 0, (r.stdout.strip() + " " + r.stderr.strip()).strip()

# ───────────────────────── 主处理 ─────────────────────────
def dlog(rec):
    p = os.path.join(OUT_DIR, f"fusion_log_{datetime.now(CST).strftime('%Y%m%d')}.jsonl")
    with open(p, "a") as f: f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

def bump(d, k): d[k] = d.get(k, 0) + 1

def handle(r, st, c, live, main_cfg, now_ms):
    now_s = now_ms / 1000
    ok, why = validate(r, now_ms, c["max_age_s"])
    rid = r.get("id") if isinstance(r, dict) else None; kind = r.get("kind") if isinstance(r, dict) else None
    bump(st["counts"], f"seen_{kind}")
    def rec(decision, reason=None, extra=None):
        d = dict(t=now_ms, id=rid, kind=kind, coin=(r or {}).get("coin"), as_of=(r or {}).get("as_of"), decision=decision, reason=reason, mode="live" if live else "dry")
        if extra: d.update(extra)
        dlog(d); st["last_decisions"] = (st["last_decisions"] + [d])[-20:]
        bump(st["counts"], f"{decision}_{kind}")
        if decision in ("rejected", "push_failed") and reason: bump(st["rejects"], f"{kind}:{reason}")
    if not ok: return rec("rejected", why)
    if kind in RECORD_ONLY_KINDS:                      # 永不单独推送: 仅记录最新一条供快报使用
        st["lob"][rid] = dict(rec=dict(id=rid, coin=r["coin"], side=r.get("side"), px_now=r["px_now"], levels=r["levels"], as_of=r["as_of"], summary=r["summary"],
                                      sample_n=r.get("sample_n"), coverage=r.get("coverage")), recorded=now_ms)
        return rec("recorded", "never_push_individually")
    if kind in FP.PRICE_KINDS: return handle_price(r, st, c, rec, now_ms)
    seen = st["seen"] if live else st["dry_seen"]
    # r4 重置条件（cascade_risk，按 coin:side）：推过之后，需"连续 reset_quiet_min 分钟没有候选"（条件解除）或"最近档前移 ≥ reset_closer_x 倍日波幅"才重新武装
    arm = st.setdefault("cas_arm" if live else "cas_arm_dry", {}); ak = f"{r.get('coin')}:{r.get('side')}"; a = arm.get(ak)
    px_x = (r.get("evidence") or {}).get("pick_x")
    rearmed = True
    if kind == "cascade_risk" and a:
        quiet = now_s - a.get("last_seen", a["t"]) >= c.get("reset_quiet_min", 35) * 60
        closer = px_x is not None and a.get("x") is not None and a["x"] - px_x >= c.get("reset_closer_x", 0.25)
        rearmed = quiet or closer; a["last_seen"] = now_s
    last = seen.get(rid)
    if last and now_s - last < c["id_cooldown_min"] * 60: return rec("rejected", "duplicate_id")
    if not rearmed: return rec("rejected", "not_rearmed", dict(arm=dict(a), pick_x=px_x))
    pc = main_cfg.get("push", {}); cap = pc.get("max_per_hour", 6)
    na, nb = shared_sent(st, now_s)
    cat = pushquota.cat_of(r["coin"])                  # crypto(无 ':') 与 xyz 分别计配额, 总上限仍共用
    okq, whyq, tot, cats = pushquota.allowed(cat, pc, now_s, ("fusion_alerts_state.json", st))
    if not okq: return rec("rejected", whyq, dict(sent_alerts_py=na, sent_fusion=nb, cap=cap, category=cat, cats=cats, quota=pc.get("quota")))
    slot = f"融合告警-连环清算压力-{short_coin(r['coin'])}"; when = datetime.fromtimestamp(now_s, CST)
    path = os.path.join(OUT_DIR, f"{slot.replace(':','_')}_{when.strftime('%Y%m%d_%H%M%S')}.png")
    render_card(r, path, when)
    asof = asof_cst(r["as_of"]); cap_txt = caption_of(r)
    okp, out = push(path, slot, asof, cap_txt, dry=not live)
    out = re.sub(r"chat_id=\S+", "chat_id=***", out)[:200]
    if live and okp and out.startswith(("PUSHED", "RETRY")):
        st["sent_ts"] = [t for t in st["sent_ts"] if now_s - t < 86400] + [now_s]; seen[rid] = now_s
        st["sent_cat"] = [x for x in st.get("sent_cat", []) if now_s - x[0] < 86400] + [[now_s, cat]]
        if kind == "cascade_risk": arm[ak] = dict(t=now_s, x=px_x, last_seen=now_s)
        return rec("pushed", None, dict(png=path, push_out=out, caption=cap_txt))
    if live and okp and out.startswith("SKIP"):
        seen[rid] = now_s
        if kind == "cascade_risk": arm[ak] = dict(t=now_s, x=px_x, last_seen=now_s)
        return rec("rejected", "push_idempotent_skip", dict(push_out=out))
    if not live and okp:
        seen[rid] = now_s
        if kind == "cascade_risk": arm[ak] = dict(t=now_s, x=px_x, last_seen=now_s)
        return rec("would_push", None, dict(png=path, push_out=out, caption=cap_txt))
    return rec("push_failed", "push_script_fail", dict(push_out=out, png=path))

# ───────────────────────── price_move (strong 合并推送 / watch 仅快报) ─────────────────────────
def handle_price(r, st, c, rec, now_ms):
    now_s = now_ms / 1000; tier = FP.tier_of(r); d = FP.direction_of(r); pc = c["price"]
    key = f"{r['id']}@{r['ts']}"
    if key in st["pm_seen"]: return rec("rejected", "duplicate_id_ts", dict(tier=tier))
    st["pm_seen"][key] = now_s
    ex = dict(tier=tier, direction=d, escalation=bool(r.get("escalation")), move_pct=r.get("move_pct"))
    if r.get("push_suppressed"):                       # 生产端标记仅记录(如 xyz 重开保护 reopen_guard): 不推送, 也不进快报
        ex["push_suppressed"] = r["push_suppressed"]
        return rec("recorded", "push_suppressed:" + str(r["push_suppressed"]), ex)
    if tier == "watch":
        st["pm_watch"][f"{r['coin']}:{d}"] = dict(coin=r["coin"], direction=d, px_now=r["px_now"], levels=r["levels"], as_of=r["as_of"], move_pct=r.get("move_pct"), summary=r["summary"], recorded=now_ms)
        return rec("recorded", "watch_digest_only", ex)
    st["pm_pending"].append(dict(r=r, d=d, arrival=now_s))
    return rec("queued", "strong_merge_hold", ex)

def flush_price(st, c, live_global, main_cfg, now_ms):
    pend = st["pm_pending"]
    if not pend: return
    pc = c["price"]; now_s = now_ms / 1000; live = bool(live_global and c.get("price_live", False))
    first = min(p["arrival"] for p in pend)
    if now_s - first < pc["merge_hold_s"]: return
    mem = st["pm_cd"] if live else st["pm_cd_dry"]; mode = "live" if live else "dry"
    def prec(p, decision, reason=None, extra=None):
        r = p["r"]; d = dict(t=now_ms, id=r["id"], kind=r["kind"], coin=r["coin"], as_of=r["as_of"], decision=decision, reason=reason, mode=mode, tier="strong", direction=p["d"], escalation=bool(r.get("escalation")))
        if extra: d.update(extra)
        dlog(d); st["last_decisions"] = (st["last_decisions"] + [d])[-20:]; bump(st["counts"], f"{decision}_{r['kind']}")
        if decision in ("rejected", "push_failed") and reason: bump(st["rejects"], f"{r['kind']}:{reason}")
    st["pm_pending"] = []
    # 1) 新鲜度复核 + 每 coin+方向 取最新(升级优先) + 冷却
    best = {}
    for p in pend:
        ok, why = validate(p["r"], now_ms, c["max_age_s"])
        if not ok: prec(p, "rejected", why); continue
        k = f"{p['r']['coin']}:{p['d']}"; o = best.get(k)
        if o is None or (bool(p["r"].get("escalation")), p["r"]["as_of"]) > (bool(o["r"].get("escalation")), o["r"]["as_of"]):
            if o: prec(o, "rejected", "superseded_same_coin_dir")
            best[k] = p
        else: prec(p, "rejected", "superseded_same_coin_dir")
    items = []
    for k, p in best.items():
        m = mem.get(k); esc = bool(p["r"].get("escalation")); cd_s = pc["cooldown_min"] * 60
        if m and now_s - m["t"] < cd_s:
            if esc and not m.get("esc_used"): p["bypass"] = True
            else: prec(p, "rejected", "cooldown_" + ("escalation_already_used" if esc else "30min").replace("30min", f"{pc['cooldown_min']}min")); continue
        items.append(p)
    # 1b) price_move_live 的 crypto 5 分钟合并链: 同 push_group 已推过(<=600s)的后续行不再单独推送(与回测 merge_pushes 一致; 升级 bypass 除外)
    grp = st.setdefault("pm_groups" if live else "pm_groups_dry", {})
    for g in [g for g, t in grp.items() if now_s - t > 86400]: del grp[g]
    kept = []
    for p in items:
        g = p["r"].get("push_group")
        if isinstance(g, str) and g in grp and now_s - grp[g] <= 600 and not p.get("bypass"):
            prec(p, "rejected", "merged_into_group_push", dict(push_group=g, push_role=p["r"].get("push_role"), group_pushed_at=grp[g])); continue
        kept.append(p)
    items = kept
    if not items: return
    # 2) 配额(price 类, 合并卡只算 1 条)
    mc = jload(MAIN_CFG, {}).get("push", {}); na, nb = shared_sent(st, now_s)
    okq, whyq, tot, cats = pushquota.allowed("price", mc, now_s, ("fusion_alerts_state.json", st))
    if not okq:
        if now_s - first < pc["retry_s"]: st["pm_pending"] = items + st["pm_pending"]; return   # 稍后重试, 直至超 retry_s 或 as_of 过期
        for p in items: prec(p, "rejected", whyq, dict(sent_alerts_py=na, sent_fusion=nb, category="price", cats=cats, quota=mc.get("quota")))
        return
    # 3) 大户标签
    flow = FP.load_flow(now_s, pc["flow_max_age_s"]); cards = []
    for p in sorted(items, key=lambda p: p["r"]["coin"]):
        r = p["r"]; wm = r.get("window_min"); win = {5: "5m", 15: "15m", 30: "30m"}.get(wm if isinstance(wm, int) else None, pc["whale_window"])
        w = FP.whale_label(r["coin"], p["d"], flow, win, pc["whale_floor_usd"], pc["whale_default_floor_usd"])
        cards.append(dict(r=r, direction=p["d"], whale=w, escalation=bool(r.get("escalation")), p=p))
    coins = "+".join(short_coin(i["r"]["coin"]) for i in cards); slot = f"融合告警-价格异动-{coins}"[:80]; when = datetime.fromtimestamp(now_s, CST)
    path = os.path.join(OUT_DIR, f"{slot.replace(':','_')}_{when.strftime('%Y%m%d_%H%M%S')}.png")
    FP.render_card(cards, path, when, fpx, asof_cst, short_coin)
    asof = asof_cst(max(i["r"]["as_of"] for i in cards)); cap_txt = FP.caption_of(cards, asof_cst, fpx, short_coin)
    okp, out = push(path, slot, asof, cap_txt, dry=not live)
    out = re.sub(r"chat_id=\S+", "chat_id=***", out)[:200]
    summ = lambda i: dict(png=path, push_out=out, caption=cap_txt, whale=dict((k, i["whale"][k]) for k in ("label", "net_usd", "window", "n_changes", "long_cov", "short_cov")), merged_coins=coins, bypass=bool(i["p"].get("bypass")))
    def remember(i):
        k = f"{i['r']['coin']}:{i['direction']}"; m = mem.get(k)
        if i["p"].get("bypass"): m["esc_used"] = True
        else: mem[k] = dict(t=now_s, esc_used=False)
    if okp and ((live and out.startswith(("PUSHED", "RETRY"))) or (not live and not out.startswith("FAIL"))):
        if live:
            st["sent_ts"] = [t for t in st["sent_ts"] if now_s - t < 86400] + [now_s]
            st["sent_cat"] = [x for x in st.get("sent_cat", []) if now_s - x[0] < 86400] + [[now_s, "price"]]
        for i in cards:
            g = i["r"].get("push_group")
            if isinstance(g, str): grp[g] = now_s
        for i in cards: remember(i); prec(i["p"], "pushed" if live else "would_push", None, summ(i))
    elif live and okp and out.startswith("SKIP"):
        for i in cards: remember(i); prec(i["p"], "rejected", "push_idempotent_skip", dict(push_out=out))
    else:
        for i in cards: prec(i["p"], "push_failed", "push_script_fail", dict(push_out=out, png=path))

def read_new(st):
    """从游标处读完整行; 文件被截断(变小)则从头重读(id 去重保护)"""
    if not os.path.exists(SRC): return []
    size = os.path.getsize(SRC)
    if size < st["offset"]: log("alerts.jsonl 变小, 游标重置"); st["offset"] = 0
    out = []
    with open(SRC, "rb") as f:
        f.seek(st["offset"]); buf = f.read()
    if not buf: return out
    end = buf.rfind(b"\n")
    if end < 0: return out                         # 最后一行未写完, 下轮再读
    for line in buf[:end + 1].splitlines():
        line = line.strip()
        if not line: continue
        try: out.append(json.loads(line))
        except Exception: out.append({"_bad": True}); 
    st["offset"] += end + 1
    return out

def run_once(live):
    c = cfg(); st = load_state(); main_cfg = jload(MAIN_CFG, {}); now_ms = int(time.time() * 1000)
    live = bool(live and c.get("live") and main_cfg.get("push", {}).get("enabled", False))
    rows = read_new(st)
    for r in rows:
        try: handle(r, st, c, live, main_cfg, int(time.time() * 1000))
        except Exception: log("处理异常", traceback.format_exc()[-400:])
    try: flush_price(st, c, live, main_cfg, int(time.time() * 1000))
    except Exception: log("price flush 异常", traceback.format_exc()[-500:])
    now_s = time.time()
    st["pm_seen"] = {k: v for k, v in st["pm_seen"].items() if now_s - v < 86400}
    st["pm_watch"] = {k: v for k, v in st["pm_watch"].items() if now_ms - v["recorded"] < c["price"]["watch_keep_min"] * 60_000}
    for kk in ("pm_cd", "pm_cd_dry"): st[kk] = {k: v for k, v in st[kk].items() if now_s - v["t"] < 86400}
    for kk in ("cas_arm", "cas_arm_dry"): st[kk] = {k: v for k, v in st.get(kk, {}).items() if now_s - v.get("last_seen", v["t"]) < 86400}
    st["seen"] = {k: v for k, v in st["seen"].items() if now_s - v < 86400}; st["dry_seen"] = {k: v for k, v in st["dry_seen"].items() if now_s - v < 86400}
    st["lob"] = {k: v for k, v in st["lob"].items() if now_ms - v["recorded"] < c["lob_keep_h"] * 3600_000}
    st["mode"] = "live" if live else "dry-run"; st["price_mode"] = "live" if (live and c.get("price_live")) else "dry-run"; st["updated"] = now_ms
    jsave(STATE, st)
    return rows, st

def digest_lines(now_ms=None, max_n=3):
    """供 alerts.py 4 小时快报调用: 仍新鲜(as_of ≤ digest_lob_max_age_s)的 local_over_bin, 每个 id 取最新, 返回文字行列表. 无则 []"""
    c = cfg(); now_ms = now_ms or int(time.time() * 1000); st = jload(STATE, {})
    fresh = [v["rec"] for v in st.get("lob", {}).values() if (now_ms - v["rec"]["as_of"]) / 1000 <= c["digest_lob_max_age_s"]]
    fresh.sort(key=lambda r: -r["as_of"])
    return [f"{short_coin(r['coin'])} · 现价 {fpx(r['px_now'])} · 档位 {' / '.join(fpx(x) for x in r['levels'][:2])} · {r['summary']}" for r in fresh[:max_n]]

def price_watch_lines(now_ms=None):
    """供 alerts.py 4 小时快报: price_move watch 候选, 最多 price.watch_digest_max(默认3) 行. 无则 []"""
    c = cfg(); now_ms = now_ms or int(time.time() * 1000); st = jload(STATE, {})
    return FP.watch_lines(st, c["price"], now_ms, fpx, short_coin, c["price"].get("watch_digest_max", 3))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--live", action="store_true", help="实推(还需 fusion_alerts_config.json live=true)")
    ap.add_argument("--once", action="store_true"); a = ap.parse_args()
    if a.once:
        rows, st = run_once(a.live); print(json.dumps(dict(mode=st["mode"], new_lines=len(rows), counts=st["counts"], rejects=st["rejects"]), ensure_ascii=False, indent=1)); return
    log("fusion_alerts 常驻启动 pid", os.getpid(), "mode=", "live" if (a.live and cfg().get("live")) else "dry-run")
    while True:
        try: run_once(a.live)
        except Exception: log("循环异常", traceback.format_exc()[-600:])
        time.sleep(cfg()["loop_seconds"])

if __name__ == "__main__":
    main()
