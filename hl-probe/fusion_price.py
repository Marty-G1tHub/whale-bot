"""价格异动候选(price_move, Quant Bot 写入 alerts.jsonl) 的 Whale 侧处理: 规范化 / 大户确认标签 / 合并卡片渲染 / 4h 快报行.
只读分析, 不下单. 大户确认只是标签, 不阻断推送. 数据缺失 -> 标"大户数据不可用", 不补 0.
kind: `price_move` + `tier`=strong|watch (兼容旧 kind price_move_strong / price_move_watch); 可带 `escalation: true`.
方向: 取 `direction`/`side` (up|down|long|short|bull|bear), 否则 `move_pct` 的符号, 否则 id 中的 :up:/:down:/:long:/:short: 片段; 都没有 -> 拒收(missing_direction).
可选字段: move_pct(带符号 %), window_min, escalation. 其它(moves 列表等)当前忽略."""
import json, math, os, re, time

FLOW = "/workspace/shared/whale/flow_windows.json"
LEGACY = {"price_move_strong": "strong", "price_move_watch": "watch"}
PRICE_KINDS = {"price_move", "price_move_strong", "price_move_watch"}
UP = {"up", "long", "bull", "bullish", "rise", "pump"}; DOWN = {"down", "short", "bear", "bearish", "fall", "dump"}

def tier_of(r):
    if r.get("kind") in LEGACY: return LEGACY[r["kind"]]
    t = r.get("tier"); return t if t in ("strong", "watch") else None

def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def direction_of(r):
    for k in ("direction", "side", "dir"):
        v = r.get(k)
        if isinstance(v, str):
            v = v.lower()
            if v in UP: return "up"
            if v in DOWN: return "down"
    mp = r.get("move_pct")
    if num(mp) and mp != 0: return "up" if mp > 0 else "down"
    m = re.search(r":(up|down|long|short|bull|bear)(:|$)", str(r.get("id", "")).lower())
    if m: return "up" if m.group(1) in UP else "down"
    return None

def load_flow(now_s, max_age_s):
    try: d = json.load(open(FLOW))
    except Exception: return None
    if not isinstance(d, dict) or not num(d.get("ts")) or now_s - d["ts"] / 1000 > max_age_s: return None
    return d

def whale_label(coin, direction, flow, win, floors, default_floor):
    """返回 dict(label, tag, net_usd, n_changes, window, long_cov, short_cov, floor_usd, reason)"""
    out = dict(label="大户数据不可用", tag="na", net_usd=None, n_changes=None, window=win, long_cov=None, short_cov=None, floor_usd=None, reason=None)
    if flow is None: out["reason"] = "flow_windows 缺失或过期"; return out
    c = (flow.get("coins") or {}).get(coin)
    if not c: out["reason"] = "该币不在 flow_windows"; return out
    cov = c.get("coverage") or {}; out["long_cov"], out["short_cov"] = cov.get("long_cov"), cov.get("short_cov")
    if c.get("stale"): out["reason"] = "该币数据 stale: " + str(c.get("stale_reason")); return out
    w = (c.get("windows") or {}).get(win) or {}
    net = w.get("net_long_usd")
    if net is None: out["reason"] = "窗口无数据(span 不足或 stale)"; return out
    fl = floors.get(coin, default_floor); out.update(net_usd=net, n_changes=w.get("n_changes"), floor_usd=fl)
    if direction is None: out["reason"] = "无方向"; return out
    if abs(net) < fl: out.update(label="大户无明显动作", tag="none")
    elif (net > 0) == (direction == "up"): out.update(label="大户确认", tag="confirm")
    else: out.update(label="大户背离", tag="diverge")
    return out

def _fusd(x):
    a = abs(x); s = "-" if x < 0 else "+"
    return f"{s}${a/1e6:.2f}M" if a >= 1e6 else f"{s}${a/1e3:.0f}K" if a >= 1e3 else f"{s}${a:.0f}"

def whale_line(w):
    if w["net_usd"] is None: return f"{w['label']}（{w['reason']}）"
    cv = (f" · 覆盖 多{w['long_cov']*100:.0f}% 空{w['short_cov']*100:.0f}%" if w["long_cov"] is not None and w["short_cov"] is not None else " · 覆盖率不可用")
    return f"大户 {w['window']} 净多 {_fusd(w['net_usd'])}（{w['n_changes']} 次变化{cv}）"

def render_card(items, path, when, fpx, asof_cst, short_coin):
    """items: [dict(r, direction, whale, escalation)]"""
    import alerts as A
    c = A.Card(3000); n = len(items)
    c.rect(20, 20, A.W - 20, 26, A.AMBER)
    title = "价格异动" + (f" · {n} 个品种同步" if n > 1 else "")
    c.text(A.PX0, 84, title, 34, True, A.INK)
    c.chip(A.PX0 + A.tw(title, 34, True) + 16, 80, "融合分析 · 非交易建议", A.AMBER, A.AMBER_BG, 15)
    c.text(A.PX1, 80, "as-of " + asof_cst(max(i["r"]["as_of"] for i in items)) + " CST", 17, False, A.SUB, "r")
    y = 112
    for it in items:
        r = it["r"]; up = it["direction"] == "up"; col, bg = (A.GREEN, A.GREEN_BG) if up else (A.RED, A.RED_BG); w = it["whale"]
        y += 18; top = y
        mp = r.get("move_pct"); mptxt = f"{mp:+.2f}%" if num(mp) else "—"
        y += 40
        c.text(A.PX0, y, short_coin(r["coin"]), 36, True, A.INK)
        c.chip(A.PX0 + 170, y - 4, ("上行 " if up else "下行 ") + mptxt, col, bg, 20, padx=12, h=32)
        if it.get("escalation"): c.chip(A.PX0 + 400, y - 4, "升级：幅度明显扩大", A.AMBER, A.AMBER_BG, 16)
        pxs = fpx(r["px_now"]); c.text(A.PX1 - A.tw(pxs, 36, True) - 14, y - 2, "现价", 16, False, A.AMBER, "r"); c.text(A.PX1, y, pxs, 36, True, A.INK, "r")
        y += 26
        lv = r["levels"][:4]
        c.text(A.PX0, y, "关键价位 " + " / ".join(f"{fpx(x)}({(x - r['px_now']) / r['px_now'] * 100:+.2f}%)" for x in lv), 17, False, A.SUB); y += 12
        tagcol = {"confirm": (A.GREEN, A.GREEN_BG), "diverge": (A.RED, A.RED_BG), "none": (A.SUB, A.GRAYBG), "na": (A.MUTE, A.GRAYBG)}[w["tag"]]
        y += 30; cw = c.chip(A.PX0, y, w["label"], tagcol[0], tagcol[1], 17)
        c.text(A.PX0 + cw + 14, y, whale_line(w) if w["net_usd"] is not None else (w["reason"] or ""), 16, False, A.INK); y += 14
        y = c.wrap(A.PX0, y + 22, r["summary"], 15, A.INK, A.PX1 - A.PX0, 23)
        y += 10; c.line(A.PX0, y, A.PX1, y, A.LINE)
    y += 28
    s = ("数据口径：价格与异动判断来自 Quant Bot（Hyperliquid 20 秒采样 + 盘口）；大户标签来自 Whale Bot 对采样地址持仓的轮询差分（地址约每几分钟轮询一次，非逐笔、非全市场、偏向大户），"
         "窗口按观测时刻归属，覆盖率为单边=样本÷(OI/2)。大户标签只是参考，不影响告警本身；阈值为经验设定、未经回测；不构成投资建议。")
    y = c.wrap(A.PX0, y, s, 14, A.MUTE, A.PX1 - A.PX0, 21)
    c.text(A.PX0, y + 2, "来源：quant-bot/fusion + whale/flow_windows · Hyperliquid 公开接口", 14, False, A.MUTE)
    return c.finish(path, y + 14)

def caption_of(items, asof_cst, fpx, short_coin):
    parts = []
    for it in items:
        r = it["r"]; mp = r.get("move_pct")
        parts.append(f"{short_coin(r['coin'])}{'↑' if it['direction'] == 'up' else '↓'}{(f'{mp:+.2f}%' if num(mp) else '')} {fpx(r['px_now'])} {it['whale']['label']}")
    return ("价格异动 · " + " / ".join(parts) + f" · as-of {asof_cst(max(i['r']['as_of'] for i in items))} CST · 非交易建议")[:300]

def watch_lines(st, cfg_price, now_ms, fpx, short_coin, max_n=3):
    """4h 快报: 仍在保留期内的 watch 候选(每 coin+方向取最新), 最多 max_n 行; 同方向在其后已推送过 strong 的不再列"""
    keep = cfg_price.get("watch_keep_min", 240) * 60_000; pm_cd = st.get("pm_cd", {})
    flow = load_flow(now_ms / 1000, cfg_price.get("flow_max_age_s", 180)); win = cfg_price.get("whale_window", "15m")
    rows = []
    for k, v in st.get("pm_watch", {}).items():
        if now_ms - v["as_of"] > keep: continue
        m = pm_cd.get(k)
        if m and m.get("t", 0) * 1000 >= v["as_of"]: continue
        rows.append(v)
    rows.sort(key=lambda v: -v["as_of"]); out = []
    for v in rows[:max_n]:
        w = whale_label(v["coin"], v["direction"], flow, win, cfg_price.get("whale_floor_usd", {}), cfg_price.get("whale_default_floor_usd", 100000))
        mp = v.get("move_pct")
        out.append(f"{short_coin(v['coin'])} {'上行' if v['direction'] == 'up' else '下行'} {(f'{mp:+.2f}% ' if num(mp) else '')}· 现价 {fpx(v['px_now'])} · {w['label']}"
                   + (f"({_fusd(w['net_usd'])})" if w["net_usd"] is not None else ""))
    return out
