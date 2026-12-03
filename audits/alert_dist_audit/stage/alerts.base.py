#!/usr/bin/env python3
"""Hyperliquid 大户看板 · Telegram 告警推送 (只读 compute.py / SQLite, 不改采集器与前端)

告警: 1) 大户集中加/减仓  2) 清算密集区逼近  3) 加密期权大单/净权利金异动  4) 定时关键价位快报
通道: /workspace/tg-push/push_photo_tg.py (只推图片 sendPhoto; 幂等键 = as-of分钟 + slot; 图片/as-of 须 10 分钟内)
配置: alerts_config.json (热加载)   状态: alerts_state.json   卡片: alerts_out/
用法:
  python alerts.py                      常驻
  python alerts.py --once [--dry-run]   跑一轮
  python alerts.py --preview            忽略阈值, 为每类告警渲染样图 (不推送)
  python alerts.py --digest-now [--dry-run]   立即生成并(推送)关键价位快报
"""
import argparse, collections, json, os, subprocess, sys, time, traceback
from datetime import datetime, timezone, timedelta
from PIL import Image, ImageDraw, ImageFont
import compute, db, cryptoview, pushquota

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "alerts_config.json")
STATE_PATH = os.path.join(HERE, "alerts_state.json")
OUT_DIR = os.path.join(HERE, "alerts_out")
PUSH = "/workspace/tg-push/push_photo_tg.py"
SECRETS = "/workspace/tg-push/secrets/telegram.json"
CST = timezone(timedelta(hours=8))
os.makedirs(OUT_DIR, exist_ok=True)

def log(*a):
    print(datetime.now(CST).strftime("%m-%d %H:%M:%S"), *a, flush=True)

# ───────────────────────── 配置 / 状态 ─────────────────────────
_cfg_cache = {"mtime": 0, "cfg": None}
def load_cfg():
    m = os.path.getmtime(CFG_PATH)
    if m != _cfg_cache["mtime"]:
        try:
            _cfg_cache["cfg"] = json.load(open(CFG_PATH)); _cfg_cache["mtime"] = m; log("配置已加载")
        except Exception as e:
            log("配置解析失败, 沿用旧配置:", e)
            if _cfg_cache["cfg"] is None: raise
    return _cfg_cache["cfg"]

def load_state():
    try: return json.load(open(STATE_PATH))
    except Exception: return {"last_sent": {}, "sent_ts": [], "opt_wm": 0, "digest_slot": None, "fail_until": {}}
def save_state(st):
    tmp = STATE_PATH + ".tmp"; json.dump(st, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, STATE_PATH)

# ───────────────────────── 格式化 ─────────────────────────
def fpx(x):
    if x is None: return "—"
    ax = abs(x)
    if ax < 1: return f"{x:,.4f}"
    if ax < 100: return f"{x:,.3f}"
    if ax < 1000: return f"{x:,.2f}"
    return f"{x:,.1f}"
def fusd(x, sign=False):
    if x is None: return "—"
    s = "-" if x < 0 else ("+" if sign else "")
    a = abs(x)
    if a >= 1e9: v = f"{a/1e9:.2f}B"
    elif a >= 1e6: v = f"{a/1e6:.2f}M"
    elif a >= 1e3: v = f"{a/1e3:.0f}K"
    else: v = f"{a:.0f}"
    return f"{s}${v}"
def fpct(x, sign=True, d=2):
    if x is None: return "—"
    return f"{x:+.{d}f}%" if sign else f"{x:.{d}f}%"
def short_coin(c): return c.split(":")[-1]
def short_addr(a): return a[:6] + "…" + a[-4:]
def now_cst(): return datetime.now(CST)
def asof_str(dt=None): return (dt or now_cst()).strftime("%Y-%m-%d %H:%M")

# ───────────────────────── 绘图基础 ─────────────────────────
S = 2     # 超采样倍数
W = 1280
BG, PANEL, INK, SUB, MUTE, LINE = "#E9ECF1", "#FFFFFF", "#161B26", "#5B6475", "#98A1B3", "#E7EAF0"
GREEN, GREEN_BG = "#0C9A6B", "#E3F6EE"
RED, RED_BG = "#D23B4B", "#FCE8EA"
AMBER, AMBER_BG = "#B7791F", "#FBF1DC"
BLUE, BLUE_BG = "#2F5BEA", "#E6ECFD"
GRAYBG = "#F3F5F8"
_CN = "/usr/share/fonts/opentype/noto/NotoSansCJK-%s.ttc"
_MONO = "/usr/share/fonts/truetype/sand-box/google/IBM Plex Mono/IBMPlexMono-%s.ttf"
_fc = {}
def font(kind, size, bold=False):
    k = (kind, size, bold)
    if k not in _fc:
        if kind == "cn": _fc[k] = ImageFont.truetype(_CN % ("Bold" if bold else "Regular"), size * S, index=2)
        else: _fc[k] = ImageFont.truetype(_MONO % ("SemiBold" if bold else "Medium"), size * S)
    return _fc[k]
def is_cn(ch): return ord(ch) >= 0x2E80 or ch in "·，：（）、％“”…"
def runs(s):
    out, cur, kind = [], "", None
    for ch in s:
        k = "cn" if is_cn(ch) else "mono"
        if k != kind and cur: out.append((kind, cur)); cur = ""
        kind = k; cur += ch
    if cur: out.append((kind, cur))
    return out
def tw(s, size, bold=False):
    return sum(font(k, size, bold).getlength(t) for k, t in runs(s)) / S

class Card:
    def __init__(self, h=3000):
        self.L = Image.new("RGBA", (W * S, h * S), (0, 0, 0, 0)); self.d = ImageDraw.Draw(self.L); self.maxy = 0
    def text(self, x, y, s, size=18, bold=False, fill=INK, anchor="l"):
        """y 为基线. anchor: l/r/m"""
        w = tw(s, size, bold)
        if anchor == "r": x -= w
        elif anchor == "m": x -= w / 2
        cx = x
        for k, t in runs(s):
            f = font(k, size, bold); self.d.text((cx * S, y * S), t, font=f, fill=fill, anchor="ls"); cx += f.getlength(t) / S
        self.maxy = max(self.maxy, y + size * 0.3); return w
    def rr(self, x0, y0, x1, y1, r=8, fill=None, outline=None, width=1):
        self.d.rounded_rectangle((x0 * S, y0 * S, x1 * S, y1 * S), r * S, fill=fill, outline=outline, width=width * S); self.maxy = max(self.maxy, y1)
    def rect(self, x0, y0, x1, y1, fill):
        self.d.rectangle((x0 * S, y0 * S, x1 * S, y1 * S), fill=fill); self.maxy = max(self.maxy, y1)
    def line(self, x0, y0, x1, y1, fill=LINE, width=1, dash=0):
        if not dash: self.d.line((x0 * S, y0 * S, x1 * S, y1 * S), fill=fill, width=int(width * S))
        else:
            n = int(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** .5 // dash)
            for i in range(0, n, 2):
                a, b = i / n, min(i + 1, n) / n
                self.d.line(((x0 + (x1 - x0) * a) * S, (y0 + (y1 - y0) * a) * S, (x0 + (x1 - x0) * b) * S, (y0 + (y1 - y0) * b) * S), fill=fill, width=int(width * S))
        self.maxy = max(self.maxy, y1, y0)
    def chip(self, x, y, s, fg, bg, size=15, bold=True, padx=10, h=26, anchor="l"):
        w = tw(s, size, bold) + padx * 2
        if anchor == "r": x -= w
        self.rr(x, y - h + 6, x + w, y + 6, 6, fill=bg); self.text(x + padx, y - 1 + (size - 15) * 0.0, s, size, bold, fg); return w
    def wrap(self, x, y, s, size, fill, maxw, lh):
        line = ""
        for ch in s:
            if tw(line + ch, size) > maxw: self.text(x, y, line, size, False, fill); y += lh; line = ch
            else: line += ch
        if line: self.text(x, y, line, size, False, fill); y += lh
        return y
    def finish(self, path, end_y):
        H = int(end_y + 34)
        img = Image.new("RGB", (W * S, H * S), BG); dd = ImageDraw.Draw(img)
        dd.rounded_rectangle((20 * S, 20 * S, (W - 20) * S, (H - 20) * S), 22 * S, fill=PANEL, outline="#DDE1E9", width=S)
        img.paste(self.L.crop((0, 0, W * S, H * S)), (0, 0), self.L.crop((0, 0, W * S, H * S)))
        img = img.resize((W, H), Image.LANCZOS); img.save(path, "PNG", optimize=True); return path

PX0, PX1 = 56, W - 56    # 内容左右边界

def header(c, title, tag_fg, tag_bg, coin, mark, when, tag_text, sub="xyz 永续 · Hyperliquid"):
    c.rect(20, 20, W - 20, 26, tag_fg)  # 顶部色条
    c.text(PX0, 84, title, 34, True, INK)
    c.chip(PX0 + tw(title, 34, True) + 16, 80, tag_text, tag_fg, tag_bg, 15)
    c.text(PX1, 80, "as-of " + when.strftime("%Y-%m-%d %H:%M") + " CST", 17, False, SUB, "r")
    c.text(PX0, 150, short_coin(coin) if coin else "", 44, True, INK)
    x = PX0 + (tw(short_coin(coin), 44, True) if coin else 0) + 22
    if coin: c.text(x, 148, sub, 15, False, MUTE)
    c.text(PX1 - 230, 148, "现价", 18, False, AMBER, "r")
    c.text(PX1, 150, fpx(mark), 44, True, INK, "r")
    c.line(PX0, 178, PX1, 178, LINE)
    return 210

def footer(c, y, mv, extra=""):
    c.line(PX0, y, PX1, y, LINE); y += 26
    cov = mv.get("sample_cov") or {}
    s = (f"数据口径：仅统计本机采样到的大户地址，不是全市场。地址池 {mv['n_pool']:,}，已轮询 {mv['n_polled']:,}；"
         f"覆盖该标的 OI：多 {cov.get('long', 0)*100:.0f}% / 空 {cov.get('short', 0)*100:.0f}%。清算价为账户级，"
         f"未知或距现价>60% 的未计入。{extra}")
    y = c.wrap(PX0, y, s, 14, MUTE, PX1 - PX0, 21)
    if mv.get("_crypto"):
        ln = mv.get("liq_null") or {}
        def pc(x): return "—" if x is None else f"{x*100:.0f}%"
        p50 = mv.get("pos_age_p50_s")
        s2 = (f"主市场样本（WS 轮询，非全市场）：多头样本 {pc(ln.get('long'))} 名义、空头样本 {pc(ln.get('short'))} 名义的清算价为 null"
              f"（缺失或距现价>60%，未计入清算统计，也未补值）；持仓更新时间中位约 {('—' if p50 is None else f'{p50/60:.0f} 分钟')}前，小仓位轮询较慢，清算价可能已过期。")
        y = c.wrap(PX0, y, s2, 14, MUTE, PX1 - PX0, 21)
    c.text(PX0, y + 2, "来源：Hyperliquid 公开接口 + 本机采集 · 仅供参考，不构成投资建议", 14, False, MUTE)
    return y + 14

# ───────────────────────── 关键价位表 ─────────────────────────
def level_rows(mv):
    mk = mv["mark"]; rows = []
    def add(label, fg, bg, px, note=""):
        if px is None: return
        rows.append((label, fg, bg, px, (px - mk) / mk * 100, note))
    L, Sd = mv["long"], mv["short"]
    add("空头均价", RED, RED_BG, Sd.get("avg_entry"), f"前{Sd['n']}大空头加权入场 · 浮盈亏 {fusd(Sd.get('upnl'), True)}" if Sd.get("n") else "")
    ne = Sd.get("nearest_liq")
    add("空头最近爆仓", RED, RED_BG, ne and ne["px"], f"{fusd(ne['pv'])} · {short_addr(ne['addr'])}" if ne else "")
    add("空头平均爆仓", RED, RED_BG, Sd.get("avg_liq"), f"{Sd.get('n',0)-Sd.get('liq_unknown_n',0)} 名可知清算价")
    rows.append(("现价", AMBER, AMBER_BG, mk, 0.0, f"OI {fusd(mv['oi_usd'])}（多空合计）"))
    add("多头均价", GREEN, GREEN_BG, L.get("avg_entry"), f"前{L['n']}大多头加权入场 · 浮盈亏 {fusd(L.get('upnl'), True)}" if L.get("n") else "")
    nl = L.get("nearest_liq")
    add("多头最近爆仓", GREEN, GREEN_BG, nl and nl["px"], f"{fusd(nl['pv'])} · {short_addr(nl['addr'])}" if nl else "")
    add("多头平均爆仓", GREEN, GREEN_BG, L.get("avg_liq"), f"{L.get('n',0)-L.get('liq_unknown_n',0)} 名可知清算价")
    rows.sort(key=lambda r: -r[3])
    return rows

def draw_levels(c, y, mv, title="关键价位（由高到低）"):
    c.text(PX0, y, title, 20, True, INK); y += 16
    c.text(PX0 + 410, y, "距现价", 14, False, MUTE)
    for label, fg, bg, px, dist, note in level_rows(mv):
        is_mk = label == "现价"
        if is_mk: c.rr(PX0 - 8, y + 4, PX1 + 8, y + 52, 10, fill=AMBER_BG)
        y += 38
        c.chip(PX0, y, label, fg, bg, 15)
        c.text(PX0 + 170, y, fpx(px), 24, True, INK)
        c.text(PX0 + 410, y, "" if is_mk else fpct(dist), 20, True, GREEN if dist > 0 else RED, "l") if not is_mk else None
        c.text(PX0 + 560, y, note, 15, False, SUB)
        y += 14
    return y + 18

# ───────────────────────── 卡片 1: 集中加减仓 ─────────────────────────
def render_flow(coin, mv, trig, movers, when, path):
    c = Card(); mk = mv["mark"]
    top = max(trig, key=lambda t: t["sev"])
    word = "加仓" if top["net"] > 0 else "减仓"
    side_cn = "多头" if top["side"] == "long" else "空头"
    fg, bg = (GREEN, GREEN_BG) if top["side"] == "long" else (RED, RED_BG)
    y = header(c, f"大户集中{word}", fg, bg, coin, mk, when, f"{side_cn}{word} · {top['win']}", sub=mv.get("_sub", "xyz 永续 · Hyperliquid"))
    c.text(PX0, y, "净增减（前 50 大持仓地址，按持仓额）", 20, True, INK); y += 14
    cols = [PX0, PX0 + 150, PX0 + 250, PX0 + 470, PX0 + 620, PX0 + 780, PX0 + 960]
    for x, h in zip(cols, ("方向", "窗口", "净增减", "占 OI", "涉及人数", "加仓 / 减仓")):
        c.text(x, y + 22, h, 14, False, MUTE)
    y += 30
    tmap = {(t["side"], t["win"]): t for t in trig}
    for side in ("long", "short"):
        sm = mv[side]
        for win in ("15m", "1h"):
            f = sm.get("flows", {}).get(win)
            if not f: continue
            hit = (side, win) in tmap
            y += 44
            if hit: c.rr(PX0 - 8, y - 29, PX1 + 8, y + 12, 8, fill=GREEN_BG if side == "long" else RED_BG)
            col = GREEN if side == "long" else RED
            c.text(cols[0], y, "多头" if side == "long" else "空头", 18, True, col)
            c.text(cols[1], y, win, 18, True, INK)
            if not f["span_ok"]:
                c.text(cols[2], y, "数据窗口不足", 16, False, MUTE); continue
            c.text(cols[2], y, fusd(f["net_usd"], True), 20, True, GREEN if f["net_usd"] > 0 else RED)
            c.text(cols[3], y, fpct(f["net_usd"] / mv["oi_usd"] * 100, True, 3), 18, False, INK)
            c.text(cols[4], y, f"{f['members']} 人", 18, False, INK)
            c.text(cols[5], y, f"{fusd(f['add_usd'])} / {fusd(f['reduce_usd'])}", 17, False, SUB)
    y += 54
    c.text(PX0, y, f"最大几笔（{side_cn} · {top['win']}，按地址合计）", 20, True, INK); y += 10
    if not movers: y += 36; c.text(PX0, y, "窗口内无单地址明细", 16, False, MUTE)
    for m in movers:
        y += 38
        col = GREEN if m["usd"] > 0 else RED
        c.chip(PX0, y, "加" if m["usd"] > 0 else "减", col, GREEN_BG if m["usd"] > 0 else RED_BG, 15, padx=8)
        c.text(PX0 + 56, y, short_addr(m["addr"]), 17, False, SUB)
        c.text(PX0 + 220, y, fusd(m["usd"], True), 20, True, col)
        c.text(PX0 + 380, y, f"持仓 {fusd(m['prev_pv'])} → {fusd(m['now_pv'])}", 16, False, INK)
        c.text(PX0 + 720, y, f"参考价 {fpx(m['px'])}", 16, False, SUB)
        c.text(PX0 + 900, y, f"{fpct((m['px']-mk)/mk*100)} 距现价", 16, False, SUB)
        y += 12
    y += 36
    y = draw_levels(c, y, mv)
    y = footer(c, y, mv, "参考价为事件发生时的标记价。")
    return c.finish(path, y)

# ───────────────────────── 卡片 2: 清算密集区 ─────────────────────────
def render_liq(coin, mv, info, cfg, when, path):
    c = Card(); mk = mv["mark"]
    side_cn = {"long": "多头", "short": "空头"}
    main = max(info["sides"], key=lambda s: s["sev"])
    fg, bg = (GREEN, GREEN_BG) if main["side"] == "long" else (RED, RED_BG)
    y = header(c, "清算密集区逼近", fg, bg, coin, mk, when, f"{side_cn[main['side']]}爆仓" + ("（价格下方）" if main["side"] == "long" else "（价格上方）"), sub=mv.get("_sub", "xyz 永续 · Hyperliquid"))
    c.text(PX0, y, "触发条件", 20, True, INK); y += 8
    for s in info["sides"]:
        col = GREEN if s["side"] == "long" else RED
        for r in s["reasons"]:
            y += 34; c.chip(PX0, y, side_cn[s["side"]], col, GREEN_BG if s["side"] == "long" else RED_BG, 14, padx=8, h=24)
            c.text(PX0 + 78, y, r, 17, False, INK)
    y += 44
    # 清算分布图
    R = cfg["chart_range_pct"] / 100; bw = 0.005
    c.text(PX0, y, f"清算价分布（现价 ±{cfg['chart_range_pct']:.0f}%，每 0.5% 一档，采样地址）", 20, True, INK); y += 24
    cx0, cx1, cy0, cy1 = PX0 + 10, PX1 - 10, y, y + 230
    nb = int(round(2 * R / bw))
    bins = {"long": [0.0] * nb, "short": [0.0] * nb}
    for s in info["sides"]: pass
    for p in info["all_liqs"]:
        r = (p["liq"] - mk) / mk
        if -R <= r < R: bins[p["side"]][int((r + R) / bw)] += p["pv"]
    mx = max(max(bins["long"]), max(bins["short"]), 1)
    c.rr(cx0 - 10, cy0 - 6, cx1 + 10, cy1 + 40, 10, fill=GRAYBG)
    bwpx = (cx1 - cx0) / nb
    for side, col in (("long", GREEN), ("short", RED)):
        for i, v in enumerate(bins[side]):
            if v <= 0: continue
            h = max(2, (v / mx) * (cy1 - cy0 - 30))
            c.rect(cx0 + i * bwpx + 1, cy1 - h, cx0 + (i + 1) * bwpx - 1, cy1, col)
    xm = cx0 + (cx1 - cx0) / 2
    c.line(xm, cy0 - 4, xm, cy1 + 4, AMBER, 2, dash=6)
    c.chip(xm, cy0 + 8, "现价 " + fpx(mk), AMBER, AMBER_BG, 14, anchor="m", h=24)
    for pct in (-10, -5, 0, 5, 10):
        if abs(pct) > cfg["chart_range_pct"]: continue
        x = cx0 + (pct / 100 + R) / (2 * R) * (cx1 - cx0)
        c.text(x, cy1 + 28, f"{fpx(mk * (1 + pct / 100))}", 13, False, SUB, "l" if pct == -10 else ("r" if pct == 10 else "m"))
    for s in info["sides"]:
        ne = s.get("nearest")
        if ne:
            x = cx0 + ((ne["liq"] - mk) / mk + R) / (2 * R) * (cx1 - cx0)
            if cx0 <= x <= cx1: c.chip(x, cy0 + 50 + (28 if s["side"] == "short" else 0), "最近爆仓 " + fpx(ne["liq"]), RED if s["side"] == "short" else GREEN, PANEL, 13, anchor="m", h=22)
    c.text(cx0, cy1 + 62, "绿 = 多头清算价（现价下方）   红 = 空头清算价（现价上方）   柱高 = 该档清算价对应的持仓额", 13, False, MUTE)
    y = cy1 + 98
    c.text(PX0, y, "清算价统计（全部采样地址）", 20, True, INK); y += 6
    for s in info["sides"]:
        col = GREEN if s["side"] == "long" else RED
        y += 38
        c.text(PX0, y, side_cn[s["side"]], 18, True, col)
        ne = s.get("nearest")
        c.text(PX0 + 90, y, f"最近爆仓 {fpx(ne['liq'])}（{fpct((ne['liq']-mk)/mk*100)}，{fusd(ne['pv'])}）" if ne else "最近爆仓 —", 16, False, INK)
        c.text(PX0 + 520, y, f"1% 内 {fusd(s['pv1'])}  2% 内 {fusd(s['pv2'])}  5% 内 {fusd(s['pv5'])}（{s['n5']} 名）", 16, False, INK)
        y += 10
    y += 34
    y = draw_levels(c, y, mv)
    y = footer(c, y, mv, "清算分布含采样到的全部地址（不限前 50）。")
    return c.finish(path, y)

# ───────────────────────── 卡片 3: 期权 ─────────────────────────
def render_opt(ccy, info, when, path):
    c = Card(); idx = info["idx"]
    y = header(c, "加密期权异动", BLUE, BLUE_BG, ccy, idx, when, "大单 / 净权利金", "期权标的指数价 · Deribit / OKX")
    c.text(PX0, y, "触发条件", 20, True, INK)
    for r in info["reasons"]:
        y += 34; c.text(PX0, y, "• " + r, 17, False, INK)
    y += 50
    if info["blocks"]:
        c.text(PX0, y, "大单明细（同交易所/合约/方向 60 秒内合并）", 20, True, INK); y += 8
        for b in info["blocks"][:4]:
            y += 40
            bull = (b["direction"] == "buy") == (b["kind"] == "C")
            col = GREEN if bull else RED
            c.chip(PX0, y, ("买入" if b["direction"] == "buy" else "卖出") + ("看涨" if b["kind"] == "C" else "看跌"), col, GREEN_BG if bull else RED_BG, 15)
            c.text(PX0 + 150, y, fusd(b["premium"]), 22, True, INK)
            c.text(PX0 + 300, y, f"{b['exch']} {b['instrument']}", 15, False, SUB)
            y += 30
            be = b["strike"] + (b["unit_px"] if b["kind"] == "C" else -b["unit_px"])
            c.text(PX0 + 150, y, f"行权价 {fpx(b['strike'])}（{fpct((b['strike']-idx)/idx*100)}）   盈亏平衡≈{fpx(be)}（{fpct((be-idx)/idx*100)}）   到期 {b['expiry']}   IV {b['iv']:.0f}%   数量 {b['amount']:.2f}", 15, False, INK)
            y += 8
        y += 40
    c.text(PX0, y, "净权利金（偏多 = 买看涨 + 卖看跌；偏空 = 买看跌 + 卖看涨）", 20, True, INK); y += 8
    for lab, d in (("近 15 分钟", info["w15"]), ("近 24 小时", info["w24"])):
        y += 40
        c.text(PX0, y, lab, 17, True, INK)
        c.text(PX0 + 170, y, "偏多 " + fusd(d["bull"]), 17, False, GREEN)
        c.text(PX0 + 380, y, "偏空 " + fusd(d["bear"]), 17, False, RED)
        c.text(PX0 + 590, y, "净 " + fusd(d["bull"] - d["bear"], True), 20, True, GREEN if d["bull"] >= d["bear"] else RED)
        c.text(PX0 + 800, y, f"{d['n']} 笔", 16, False, SUB)
        y += 8
    y += 50
    c.text(PX0, y, "关键价位（行权价）", 20, True, INK); y += 10
    rows = []
    for px, lab, fg, bg in info["levels"]: rows.append((px, lab, fg, bg))
    rows.append((idx, "现价", AMBER, AMBER_BG)); rows.sort(key=lambda r: -r[0])
    for px, lab, fg, bg in rows:
        y += 12
        if lab == "现价": c.rr(PX0 - 8, y - 4, PX1 + 8, y + 40, 10, fill=AMBER_BG)
        y += 28
        c.chip(PX0, y, lab if len(lab) < 12 else lab[:12], fg, bg, 14)
        c.text(PX0 + 330, y, fpx(px), 22, True, INK)
        if lab != "现价": c.text(PX0 + 520, y, fpct((px - idx) / idx * 100), 19, True, GREEN if px > idx else RED)
        y += 12
    y += 28
    c.line(PX0, y, PX1, y, LINE); y += 26
    y = c.wrap(PX0, y, "数据口径：Deribit / OKX 公开成交与持仓，方向为主动方（买/卖）；权利金按成交时指数价折 USD；净权利金为已采集成交的统计，不含场外。盈亏平衡 = 行权价 ± 单位权利金。", 14, MUTE, PX1 - PX0, 21)
    c.text(PX0, y + 2, "来源：Deribit / OKX 公开接口 + 本机采集 · 仅供参考，不构成投资建议", 14, False, MUTE)
    return c.finish(path, y + 14)

# ───────────────────────── 卡片 4: 关键价位快报 ─────────────────────────
def render_digest(items, when, path, interval_h):
    """items: [(coin, mv, peaks)]"""
    c = Card(4000)
    c.rect(20, 20, W - 20, 26, AMBER)
    c.text(PX0, 84, "关键价位快报", 34, True, INK)
    c.chip(PX0 + tw("关键价位快报", 34, True) + 16, 80, f"每 {interval_h} 小时", AMBER, AMBER_BG, 15)
    c.text(PX1, 80, "as-of " + when.strftime("%Y-%m-%d %H:%M") + " CST", 17, False, SUB, "r")
    c.text(PX0, 118, "前 50 大多 / 空持仓地址 · 价格为标记价 · 括号内为距现价百分比", 15, False, MUTE)
    cols = [PX0 + 270, PX0 + 465, PX0 + 660, PX0 + 855, PX0 + 1050]   # 加权均价/最近爆仓/平均爆仓/筹码峰/5%内会爆
    y = 160
    for x, h in zip(cols, ("加权均价", "最近爆仓", "平均爆仓", "筹码峰（占比）", "现价±5% 内会爆")):
        c.text(x, y, h, 14, False, MUTE)
    y += 12
    for coin, mv, peaks in items:
        mk = mv["mark"]
        y += 16
        c.rr(PX0 - 12, y, PX1 + 12, y + 190, 12, fill=GRAYBG)
        c.text(PX0, y + 40, short_coin(coin), 24, True, INK)
        c.text(PX0, y + 66, "现价", 13, False, AMBER)
        c.text(PX0, y + 92, fpx(mk), 22, True, INK)
        cov = mv["sample_cov"]
        c.text(PX0, y + 138, f"OI {fusd(mv['oi_usd'])}", 13, False, SUB)
        c.text(PX0, y + 160, f"覆盖 多{cov['long']*100:.0f}% 空{cov['short']*100:.0f}%", 13, False, MUTE)
        for i, (side, name, col) in enumerate((("short", "空", RED), ("long", "多", GREEN))):
            sm = mv[side]; ry = y + 70 + i * 74 - 24
            c.rr(PX0 + 60, ry - 0 + 0, PX0 + 108, ry + 30, 6, fill=RED_BG if side == "short" else GREEN_BG) if False else None
            by = y + 62 + i * 72
            c.chip(PX0 + 204, by - 2, name, col, RED_BG if side == "short" else GREEN_BG, 15, padx=10)
            def cell(ci, px, sub=None, bold=True):
                if px is None: c.text(cols[ci], by + 4, "—", 20, False, MUTE); return
                c.text(cols[ci], by - 2, fpx(px), 20, bold, INK)
                if sub is not None: c.text(cols[ci], by + 20, sub, 14, False, GREEN if "+" in sub[:1] else (RED if "-" in sub[:1] else SUB))
            if not sm.get("n"):
                c.text(cols[0], by + 4, "无采样持仓", 16, False, MUTE); continue
            cell(0, sm.get("avg_entry"), fpct(sm.get("avg_entry_dist")))
            ne = sm.get("nearest_liq"); cell(1, ne and ne["px"], ne and f"{fpct(ne['dist'])} · {fusd(ne['pv'])}")
            cell(2, sm.get("avg_liq"), fpct(sm.get("avg_liq_dist")))
            pk = peaks.get(side)
            cell(3, pk and pk["px"], pk and f"{fpct((pk['px']-mk)/mk*100)} · {pk['share']:.0f}%")
            b5 = sm["bands"]["5"]; c.text(cols[4], by - 2, fusd(b5["pv"]), 20, True, INK); c.text(cols[4], by + 20, f"{b5['n']} 名", 14, False, SUB)
        # 现价基线说明
        y += 190
    y += 22
    c.line(PX0, y, PX1, y, LINE); y += 26
    try:   # 融合分析(Quant Bot)局部超档提示: 仅当仍新鲜(as_of<=10min)才出现, 非单独推送
        import fusion_alerts
        fl = fusion_alerts.digest_lines()
        if fl:
            c.text(PX0, y, "融合分析提示 · Quant Bot · 局部超档(不等于连环爆仓, 非交易建议)", 15, True, INK); y += 8
            for t in fl: y = c.wrap(PX0, y + 20, t, 14, SUB, PX1 - PX0, 21)
            y += 14; c.line(PX0, y, PX1, y, LINE); y += 26
    except Exception: pass
    try:   # 价格异动 watch 档(Quant Bot): 从不单独推送, 快报里最多 3 行
        import fusion_alerts
        pl = fusion_alerts.price_watch_lines()
        if pl:
            c.text(PX0, y, "价格异动观察 · Quant Bot(watch 档, 未单独推送) · 大户标签来自 15m 持仓差分", 15, True, INK); y += 8
            for t in pl: y = c.wrap(PX0, y + 20, t, 14, SUB, PX1 - PX0, 21)
            y += 14; c.line(PX0, y, PX1, y, LINE); y += 26
    except Exception: pass
    pol = items[0][1]
    s = (f"数据口径：仅统计本机采样到的大户地址，不是全市场（地址池 {pol['n_pool']:,}，已轮询 {pol['n_polled']:,}；覆盖率见各标的左侧）。"
         "加权均价/平均爆仓按持仓额加权；清算价为账户级，未知或距现价>60% 的未计入；筹码峰 = 前 50 大持仓入场价最密集的 0.5% 价档。")
    y = c.wrap(PX0, y, s, 14, MUTE, PX1 - PX0, 21)
    cr = [(co, mv) for co, mv, _ in items if mv.get("_crypto")]
    if cr:
        def pc(x): return "—" if x is None else f"{x*100:.0f}%"
        txt = "；".join(f"{short_coin(co)} 清算价 null 占比 多{pc(mv['liq_null']['long'])}/空{pc(mv['liq_null']['short'])}" for co, mv in cr)
        s2 = ("加密主市场(BTC/ETH/SOL/HYPE)：来自本机 WS 轮询的样本地址，不是全市场，覆盖率为单边=样本÷(OI/2)；清算价缺失或距现价>60% 的持仓记为 null，未计入清算统计、未补值（" + txt +
              "）；持仓更新时间不一，小仓位轮询较慢，清算价可能已过期。")
        y = c.wrap(PX0, y, s2, 14, MUTE, PX1 - PX0, 21)
    c.text(PX0, y + 2, "来源：Hyperliquid 公开接口 + 本机采集 · 仅供参考，不构成投资建议", 14, False, MUTE)
    return c.finish(path, y + 14)

# ───────────────────────── 规则 ─────────────────────────
def pick_coins(cfg, c):
    w = cfg["watch"]
    if w["mode"] == "list": return list(w["coins"])
    ex = set(w.get("exclude", []))
    return [k for k, _ in compute.coins(c) if k not in ex][:w["top_n"]]

def movers(c, coin, side, win_ms, nth_pv, topset, mk, now, k=4):
    tbl = "m_pos_hist" if cryptoview.is_crypto(coin) else "pos_hist"
    rows = c.execute(f"SELECT addr,szi,prev_szi,mark FROM {tbl} WHERE coin=? AND ts>? AND prev_ts>0", (coin, now - win_ms)).fetchall()
    f = (lambda x: max(x, 0.0)) if side == "long" else (lambda x: max(-x, 0.0))
    per = {}
    for r in rows:
        d = f(r["szi"]) - f(r["prev_szi"]); m = r["mark"] or mk
        if abs(d) < 1e-12: continue
        if max(abs(r["szi"]), abs(r["prev_szi"])) * m < nth_pv and r["addr"] not in topset: continue
        e = per.setdefault(r["addr"], dict(addr=r["addr"], usd=0.0, wpx=0.0, w=0.0, first_prev=f(r["prev_szi"]), last=f(r["szi"])))
        e["usd"] += d * m; e["wpx"] += abs(d) * m * m; e["w"] += abs(d) * m; e["last"] = f(r["szi"])
    out = []
    for e in per.values():
        out.append(dict(addr=e["addr"], usd=e["usd"], px=(e["wpx"] / e["w"]) if e["w"] else mk, prev_pv=e["first_prev"] * mk, now_pv=e["last"] * mk))
    out.sort(key=lambda x: -abs(x["usd"])); return out[:k]

def eval_flow(c, coin, mv, cfg, now):
    out = []
    fc = cfg["flow"]
    for side in ("long", "short"):
        for win, th in fc["windows"].items():
            f = mv[side].get("flows", {}).get(win)
            if not f or not f["span_ok"]: continue
            thr = max(th["oi_pct"] / 100 * mv["oi_usd"], th["min_usd"])
            if abs(f["net_usd"]) >= thr:
                out.append(dict(side=side, win=win, net=f["net_usd"], thr=thr, sev=abs(f["net_usd"]) / thr, members=f["members"]))
    return out

def _load_pos(c, coin, mk):
    return cryptoview.load_positions(c, coin, mk) if cryptoview.is_crypto(coin) else compute.load_positions(c, coin, mk)

def liq_info(c, coin, mv, cfg):
    lc = cfg["liq"]; mk = mv["mark"]
    L, Sd = _load_pos(c, coin, mk)
    allp = [dict(side=p["side"], liq=p["liq"], pv=p["pv"], addr=p["addr"]) for p in L + Sd if p["liq_ok"]]
    sides = []
    for side in ("long", "short"):
        ps = [p for p in allp if p["side"] == side]
        for p in ps: p["d"] = abs(p["liq"] - mk) / mk * 100
        def within(pct): sel = [p for p in ps if p["d"] <= pct]; return sum(p["pv"] for p in sel), len(sel)
        pv1, _ = within(1.0); pv2, n2 = within(lc["band2_pct"]); pv5, n5 = within(lc["band5_pct"])
        near = [p for p in ps if p["pv"] >= lc["near_min_usd"]]
        nearest = min(near, key=lambda p: p["d"]) if near else None
        reasons, sev, bands = [], 0.0, []
        if nearest and nearest["d"] <= lc["near_pct"]:
            bands.append(lc["near_pct"])
            reasons.append(f"最近爆仓价 {fpx(nearest['liq'])} 距现价仅 {nearest['d']:.2f}%（{fusd(nearest['pv'])}，{short_addr(nearest['addr'])}）")
            sev = max(sev, lc["near_pct"] / max(nearest["d"], 0.05))
        t2 = max(lc["band2_oi_pct"] / 100 * mv["oi_usd"], lc["band2_min_usd"])
        if pv2 >= t2:
            bands.append(lc["band2_pct"])
            reasons.append(f"现价 ±{lc['band2_pct']:.0f}% 内将爆仓 {fusd(pv2)}（{n2} 名，阈值 {fusd(t2)}）"); sev = max(sev, pv2 / t2)
        t5 = max(lc["band5_oi_pct"] / 100 * mv["oi_usd"], lc["band5_min_usd"])
        if pv5 >= t5:
            bands.append(lc["band5_pct"])
            reasons.append(f"现价 ±{lc['band5_pct']:.0f}% 内累计会爆 {fusd(pv5)}（{n5} 名，阈值 {fusd(t5)}）"); sev = max(sev, pv5 / t5)
        nr = nearest or (min(ps, key=lambda p: p["d"]) if ps else None)   # 最近爆仓优先取持仓额>=near_min_usd 的, 避免小额噪声
        bnd = min(bands) if bands else None   # 本侧已触发的最近一档(%): 1/2/5; 用于"新进入更近档位"去重
        bnd_usd = None if bnd is None else (pv1 if bnd == lc["near_pct"] else pv2 if bnd == lc["band2_pct"] else pv5)
        sides.append(dict(side=side, reasons=reasons, sev=sev, pv1=pv1, pv2=pv2, pv5=pv5, n5=n5, band=bnd, band_usd=bnd_usd,
                          nearest=dict(liq=nr["liq"], pv=nr["pv"]) if nr else None))
    return dict(sides=[s for s in sides if s["reasons"]], all_sides=sides, all_liqs=allp)

# ───────────── 清算逼近 档位去重 (只在 "新进入更近档位" 或 "同档簇金额显著增长" 时才推, 不再每个冷却周期复推同一档) ─────────────
_LIQ_SUP_LOG = {}   # 内存节流: 抑制日志每 key 每 10 分钟一条

def liq_dedup_cfg(cfg):
    lc = cfg.get("liq", {})
    return dict(enabled=lc.get("band_dedup", True), grow_pct=lc.get("band_grow_pct", 50), reset_after_min=lc.get("band_reset_after_min", 15))

def liq_tick(st, cfg, coin, info, now_s):
    """每轮对每个评估到的币调用: 刷新已触发侧的 last_trig; 某侧连续 reset_after_min 分钟未触发任何档(=价格已离开外档) -> 清除该侧档位记忆"""
    mem = st.setdefault("liq_band", {}); d = liq_dedup_cfg(cfg); trig = {s["side"] for s in info["sides"]}
    for side in ("long", "short"):
        k = f"{coin}:{side}"; m = mem.get(k)
        if not m: continue
        if side in trig: m["last_trig"] = now_s
        elif now_s - m.get("last_trig", m.get("ts", now_s)) >= d["reset_after_min"] * 60:
            del mem[k]; log("清算逼近档位记忆已重置", k)

def liq_gate(st, cfg, coin, info, now_s):
    """返回 (是否放行, [每侧判定]). 放行条件(任一触发侧满足即可): 无记忆 / 新档位比上次推送更近 / 同档金额 >= 上次 *(1+grow)"""
    d = liq_dedup_cfg(cfg); mem = st.get("liq_band", {}); out = []; ok = False
    for s in info["sides"]:
        m = mem.get(f"{coin}:{s['side']}"); b, u = s.get("band"), s.get("band_usd")
        if not d["enabled"] or m is None: why, go = "new", True
        elif b is not None and b < m["band"]: why, go = "closer_band", True
        elif b is not None and b == m["band"] and u is not None and m.get("usd") and u >= m["usd"] * (1 + d["grow_pct"] / 100): why, go = "usd_grown", True
        else: why, go = "same_or_farther_band", False
        out.append(dict(side=s["side"], band=b, usd=u, mem_band=None if m is None else m["band"], mem_usd=None if m is None else m.get("usd"), why=why, go=go)); ok = ok or go
    return ok, out

def liq_commit(st, cfg, coin, info, now_s):
    """推送成功(或启动基线)后登记: 每个展示的触发侧记 最近档位(取更近者) 与 金额"""
    mem = st.setdefault("liq_band", {})
    for s in info["sides"]:
        if s.get("band") is None: continue
        k = f"{coin}:{s['side']}"; m = mem.get(k)
        if m is None or s["band"] < m["band"] or (s["band"] == m["band"]): mem[k] = dict(band=s["band"], usd=s.get("band_usd"), ts=now_s, last_trig=now_s)
        else: m["last_trig"] = now_s   # 更远档: 记忆不变(沿用更近档)
    # 日计数
    day = now_cst().strftime("%Y-%m-%d"); stt = st.setdefault("liq_stats", {}); stt.setdefault(day, {"pushed": 0, "suppressed_checks": 0})

def opt_idx(c, ccy):
    r = c.execute("SELECT idx_px FROM opt_trades WHERE ccy=? AND idx_px IS NOT NULL ORDER BY ts DESC LIMIT 1", (ccy,)).fetchone()
    if r and r[0]: return r[0]
    r = c.execute("SELECT und_px FROM opt_oi WHERE ccy=? ORDER BY ts DESC LIMIT 1", (ccy,)).fetchone()
    return r[0] if r else None

def opt_window(c, ccy, since):
    bull = bear = 0.0; n = 0
    for r in c.execute("SELECT kind,direction,premium_usd FROM opt_trades WHERE ccy=? AND ts>?", (ccy, since)):
        sgn = (1 if r["direction"] == "buy" else -1) * (1 if r["kind"] == "C" else -1)
        if sgn > 0: bull += r["premium_usd"]
        else: bear += r["premium_usd"]
        n += 1
    return dict(bull=bull, bear=bear, n=n)

def opt_levels(c, ccy, idx, now):
    lv = []
    last = {}
    for r in c.execute("SELECT exch, MAX(ts) t FROM opt_oi WHERE ccy=? GROUP BY exch", (ccy,)): last[r["exch"]] = r["t"]
    byk = {"C": collections.defaultdict(float), "P": collections.defaultdict(float)}
    for ex, t in last.items():
        for r in c.execute("SELECT kind,strike,oi_usd FROM opt_oi WHERE ccy=? AND exch=? AND ts=?", (ccy, ex, t)): byk[r["kind"]][r["strike"]] += r["oi_usd"] or 0
    for k, lab, fg, bg in (("C", "OI最大看涨行权价", GREEN, GREEN_BG), ("P", "OI最大看跌行权价", RED, RED_BG)):
        near = {s: v for s, v in byk[k].items() if idx and abs(s - idx) / idx <= 0.4}
        if near: lv.append((max(near, key=near.get), lab, fg, bg))
    try:
        o = compute.options(24)
        bull = [x for x in o["bull"] if x["instrument"].startswith(ccy + "-") or x["instrument"].startswith(ccy + "_")]
        bear = [x for x in o["bear"] if x["instrument"].startswith(ccy + "-") or x["instrument"].startswith(ccy + "_")]
        if bull: lv.append((bull[0]["strike"], "24h偏多最大行权价", GREEN, GREEN_BG))
        if bear: lv.append((bear[0]["strike"], "24h偏空最大行权价", RED, RED_BG))
    except Exception as e: log("opt levels 24h 失败", e)
    return lv

def eval_opt(c, cfg, st, now):
    oc = cfg["options"]; res = []
    wm = st.get("opt_wm") or 0
    if wm == 0: wm = now - 5 * 60_000
    rows = c.execute("SELECT ts,ccy,exch,instrument,kind,direction,premium_usd,price_usd,amount,strike,expiry,iv,idx_px FROM opt_trades WHERE ts>? ORDER BY ts", (wm,)).fetchall()
    new_wm = max([r["ts"] for r in rows], default=wm)
    ccys = set(r["ccy"] for r in rows) | set(x[0] for x in c.execute("SELECT DISTINCT ccy FROM opt_trades WHERE ts>?", (now - 15 * 60_000,)))
    for ccy in ccys:
        th = {**oc["default"], **oc.get("per_ccy", {}).get(ccy, {})}
        blocks = _all_groups([r for r in rows if r["ccy"] == ccy], oc["merge_window_s"] * 1000)
        big = [b for b in blocks if b["premium"] >= th["block_usd"]]
        w15 = opt_window(c, ccy, now - 15 * 60_000)
        net15 = w15["bull"] - w15["bear"]
        reasons, sev = [], 0.0
        for b in sorted(big, key=lambda b: -b["premium"])[:3]:
            reasons.append(f"单笔大单 {fusd(b['premium'])}（阈值 {fusd(th['block_usd'])}）：{b['exch']} {b['instrument']}")
            sev = max(sev, b["premium"] / th["block_usd"])
        if abs(net15) >= th["net15m_usd"]:
            reasons.append(f"近 15 分钟净权利金 {fusd(net15, True)}（{'偏多' if net15 > 0 else '偏空'}，阈值 {fusd(th['net15m_usd'])}）")
            sev = max(sev, abs(net15) / th["net15m_usd"])
        if not reasons: continue
        idx = opt_idx(c, ccy)
        if not idx: continue
        for b in big: b["unit_px"] = (b["premium"] / b["amount"]) if b["amount"] else 0
        res.append(dict(ccy=ccy, sev=sev, reasons=reasons, blocks=sorted(big, key=lambda b: -b["premium"]), idx=idx, w15=w15,
                        w24=opt_window(c, ccy, now - 24 * 3600_000), levels=opt_levels(c, ccy, idx, now)))
    return res, new_wm

def preview_opt(c, cfg, now):
    """预览用: 取近 24h BTC 最大的合并成交, 展示版式 (非告警)"""
    rows = c.execute("SELECT ts,ccy,exch,instrument,kind,direction,premium_usd,price_usd,amount,strike,expiry,iv FROM opt_trades WHERE ccy='BTC' AND ts>? ORDER BY ts", (now - 24 * 3600_000,)).fetchall()
    bl = sorted(_all_groups(rows, cfg["options"]["merge_window_s"] * 1000), key=lambda b: -b["premium"])[:2]
    for b in bl: b["unit_px"] = b["premium"] / b["amount"] if b["amount"] else 0
    idx = opt_idx(c, "BTC")
    return dict(ccy="BTC", sev=0, reasons=["（预览）版式示例：近 24h 最大合并成交"], blocks=bl, idx=idx, w15=opt_window(c, "BTC", now - 900_000),
                w24=opt_window(c, "BTC", now - 86400_000), levels=opt_levels(c, "BTC", idx, now))

def _all_groups(rows, win_ms):
    open_, done = {}, []
    for r in rows:
        k = (r["exch"], r["instrument"], r["direction"]); g = open_.get(k)
        if g and r["ts"] - g["t1"] <= win_ms:
            g["premium"] += r["premium_usd"]; g["amount"] += r["amount"]; g["t1"] = r["ts"]; g["unit_w"] += r["price_usd"] * r["amount"]
            g["iv"] = r["iv"] or g["iv"]
        else:
            if g: done.append(g)
            open_[k] = dict(exch=r["exch"], instrument=r["instrument"], direction=r["direction"], kind=r["kind"], strike=r["strike"], expiry=r["expiry"],
                            iv=r["iv"] or 0, premium=r["premium_usd"], amount=r["amount"], t1=r["ts"], unit_w=r["price_usd"] * r["amount"])
    return done + list(open_.values())

def digest_peaks(coin, n):
    ch = compute.chips(coin, n); out = {}
    for side in ("long", "short"):
        bins = ch[side]["bins"]; tot = ch[side]["total"]
        if bins: b = max(bins, key=lambda b: b["pv"]); out[side] = dict(px=b["px"], share=b["pv"] / tot * 100)
    return out

def crypto_fresh(coin, cfg, cw=None):
    """加密主市场新鲜度闸门: 标记价 / 覆盖率快照 / hlmain 心跳. 返回 None=通过, 否则返回跳过原因(不补值)"""
    own = cw is None
    if own: cw = cryptoview.ro()
    try:
        now = db.now_ms(); m = cryptoview.marks(cw).get(coin)
        lim = cfg["max_data_age_s"] * 1000
        if not m: return "无标记价"
        if now - m["ts"] > lim: return f"标记价过期 {round((now - m['ts'])/1000)}s"
        ca = cryptoview.cov_age_s(cw, coin); cl = cfg.get("crypto", {}).get("max_cov_age_s", 900)
        if ca is None or ca > cl: return f"覆盖率快照过期 {None if ca is None else round(ca)}s"
        hb = cw.execute("SELECT ts,status FROM hb WHERE comp='hlmain'").fetchone()
        if not hb or now - hb["ts"] > 180_000 or hb["status"] in ("down", "stale"): return f"hlmain 心跳异常 {hb and hb['status']}"
        r = cw.execute("SELECT MAX(ts) FROM m_pos_now WHERE coin=?", (coin,)).fetchone()[0]
        if not r or now - r > cfg.get("crypto", {}).get("max_poll_age_s", 600) * 1000: return "持仓轮询过期"
        return None
    finally:
        if own: cw.close()

def build_digest(cfg, when, path):
    dc = cfg["digest"]; items = []
    for coin in dc["coins"]:
        mv = compute.main_view(coin, dc["top_n"])
        if "error" in mv: log("快报跳过", coin, mv["error"]); continue
        items.append((coin, mv, digest_peaks(coin, dc["top_n"])))
    for coin in dc.get("crypto_coins", []):     # 加密主市场(whale.db): 新鲜度闸门同告警, 过期则整币跳过, 不补值
        try:
            gate = crypto_fresh(coin, cfg)
            if gate: log("快报跳过", coin, gate); continue
            mv = cryptoview.main_view(coin, dc["top_n"])
            if "error" in mv: log("快报跳过", coin, mv["error"]); continue
            items.append((coin, mv, cryptoview.peaks(coin, dc["top_n"])))
        except Exception: log("快报加密币失败", coin, traceback.format_exc()[-300:])
    if not items: return None
    return render_digest(items, when, path, dc["interval_hours"])

# ───────────────────────── 推送 ─────────────────────────
def push(path, slot, when, dry, caption=None):
    """走 tg-push 契约: 只 sendPhoto, 幂等键 (as-of分钟, slot), caption 由推送侧生成一行 as-of/槽位. 永不打印 token."""
    cmd = [sys.executable if False else "python3", PUSH, path, "--slot", slot, "--as-of", asof_str(when)]
    if caption: cmd += ["--caption", caption]
    if dry: cmd.append("--dry-run")
    env = dict(os.environ, TELEGRAM_SECRETS=SECRETS)
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=90)
    out = (r.stdout.strip() + " " + r.stderr.strip()).strip()
    return r.returncode == 0, out

def recent_sent(st, now_s, window=3600):
    return pushquota.counts(now_s, window, ("alerts_state.json", st))[0]

def try_send(st, cfg, key, slot, render, dry, force_nocap=False, cat=None, caption=None):
    now_s = time.time(); pc = cfg["push"]
    cat = cat or ("digest" if key == "digest" else pushquota.cat_of(key.split(":", 1)[-1]))
    if not force_nocap:
        ok_, why, tot, cats = pushquota.allowed(cat, pc, now_s, ("alerts_state.json", st))
        if not ok_:
            log("每小时上限, 丢弃" if why == "hourly_cap" else "分类配额已满, 丢弃", slot, f"[{cat}] 总{tot}/{pc['max_per_hour']} 各类{cats} 配额{pc.get('quota')}"); return False
    if st["fail_until"].get(key, 0) > now_s: return False
    when = now_cst(); safe = slot.replace(":", "_").replace("/", "_")
    path = os.path.join(OUT_DIR, f"{safe}_{when.strftime('%Y%m%d_%H%M%S')}.png")
    render(when, path)
    if dry or not pc["enabled"]:
        log("DRY", slot, path); return True
    ok, out = push(path, slot, when, False, caption)
    log(("PUSHED" if ok else "FAIL"), slot, f"[{cat}]", out[:200])
    if ok:
        st["last_sent"][key] = now_s; st["sent_ts"] = [t for t in st["sent_ts"] if now_s - t < 86400]; st["sent_ts"].append(now_s)
        st["sent_cat"] = [x for x in st.get("sent_cat", []) if now_s - x[0] < 86400] + [[now_s, cat]]
    else:
        st["fail_until"][key] = now_s + pc["retry_backoff_min"] * 60
    save_state(st); return ok

def digest_slot_id(cfg, dt):
    h = cfg["digest"]["interval_hours"]
    return dt.strftime("%Y-%m-%d ") + f"{(dt.hour // h) * h:02d}"

_CW = [None]   # 加密候选渲染要用的 whale.db 只读连接(下一轮开始时关闭)

def run_cycle(dry=False, preview=False, baseline=False):
    cfg = load_cfg(); st = load_state(); c = compute.ro(); now = db.now_ms(); now_s = time.time()
    if not cfg["enabled"]: return
    cands = []
    marks = compute.marks(c)
    coins_ = pick_coins(cfg, c)
    for coin in coins_:
        m = marks.get(coin)
        if not m or now - m["ts"] > cfg["max_data_age_s"] * 1000: log("数据过期, 跳过", coin); continue
        try:
            mv = compute.main_view(coin, cfg["flow"]["top_n"])
            if "error" in mv: continue
            if cfg["flow"]["enabled"]:
                trig = eval_flow(c, coin, mv, cfg, now)
                if trig or preview:
                    if not trig:   # preview: 取最大净增减窗口
                        trig = [max((dict(side=s, win=w, net=mv[s]["flows"][w]["net_usd"], thr=1, sev=abs(mv[s]["flows"][w]["net_usd"]), members=mv[s]["flows"][w]["members"])
                                     for s in ("long", "short") for w in ("15m", "1h")), key=lambda t: t["sev"])]
                    cands.append(dict(kind="flow", coin=coin, sev=max(t["sev"] for t in trig), cd=cfg["flow"]["cooldown_min"], mv=mv, trig=trig))
            if cfg["liq"]["enabled"]:
                info = liq_info(c, coin, mv, cfg)
                if not preview: liq_tick(st, cfg, coin, info, now_s)
                if info["sides"] or preview:
                    if not info["sides"]:
                        sd = info["all_sides"][0] if info["all_sides"] else None
                        if sd: sd["reasons"] = ["（预览）阈值未触发，仅展示版式"]; sd["sev"] = 0; info["sides"] = [sd]
                    if info["sides"]: cands.append(dict(kind="liq", coin=coin, sev=max(s["sev"] for s in info["sides"]), cd=cfg["liq"]["cooldown_min"], mv=mv, info=info))
        except Exception: log("评估失败", coin, traceback.format_exc()[-600:])
    cc = cfg.get("crypto", {})
    if cc.get("enabled"):                       # 加密主市场(BTC/ETH/SOL/HYPE) 同样的集中加减仓 / 清算逼近评估, 数据读 whale.db
        if _CW[0] is not None:
            try: _CW[0].close()
            except Exception: pass
        cw = _CW[0] = cryptoview.ro()
        try:
            for coin in cc.get("coins", cryptoview.CRYPTO_DEFAULT):
                gate = crypto_fresh(coin, cfg, cw)
                if gate: log("数据过期, 跳过", coin, gate); continue
                try:
                    mv = cryptoview.main_view(coin, cfg["flow"]["top_n"])
                    if "error" in mv: continue
                    if cfg["flow"]["enabled"]:
                        trig = eval_flow(cw, coin, mv, cfg, now)
                        if trig or preview:
                            if not trig:
                                trig = [max((dict(side=s_, win=w, net=mv[s_]["flows"][w]["net_usd"], thr=1, sev=abs(mv[s_]["flows"][w]["net_usd"]), members=mv[s_]["flows"][w]["members"])
                                             for s_ in ("long", "short") for w in ("15m", "1h")), key=lambda t: t["sev"])]
                            cands.append(dict(kind="flow", coin=coin, sev=max(t["sev"] for t in trig), cd=cfg["flow"]["cooldown_min"], mv=mv, trig=trig, c=cw))
                    if cfg["liq"]["enabled"]:
                        info = liq_info(cw, coin, mv, cfg)
                        if not preview: liq_tick(st, cfg, coin, info, now_s)
                        if info["sides"] or preview:
                            if not info["sides"]:
                                sd = info["all_sides"][0] if info["all_sides"] else None
                                if sd: sd["reasons"] = ["（预览）阈值未触发，仅展示版式"]; sd["sev"] = 0; info["sides"] = [sd]
                            if info["sides"]: cands.append(dict(kind="liq", coin=coin, sev=max(s_["sev"] for s_ in info["sides"]), cd=cfg["liq"]["cooldown_min"], mv=mv, info=info, c=cw))
                except Exception: log("评估失败", coin, traceback.format_exc()[-600:])
        finally: pass     # cw 保留到本轮渲染结束(候选卡片要用), 轮末关闭
    new_wm = st.get("opt_wm", 0)
    if cfg["options"]["enabled"]:
        try:
            res, new_wm = eval_opt(c, cfg, st, now)
            for r in res: cands.append(dict(kind="opt", coin=r["ccy"], sev=r["sev"], cd=cfg["options"]["cooldown_min"], info=r))
            if preview and not res: cands.append(dict(kind="opt", coin="BTC", sev=0, cd=0, info=preview_opt(c, cfg, now)))
        except Exception: log("期权评估失败", traceback.format_exc()[-600:])
    if not dry: st["opt_wm"] = new_wm
    cands.sort(key=lambda x: -x["sev"])
    if preview:
        seen = set()
        for cd in cands:
            k = (cd["kind"], cd["coin"] if cryptoview.is_crypto(cd["coin"]) and cd["kind"] != "opt" else "*")   # xyz/期权每类一张; 加密每币每类一张
            if k in seen: continue
            seen.add(k); _render_cand(cd, cfg, c, now, dry=True)
        return
    for cd in cands:
        key = f"{cd['kind']}:{cd['coin']}"
        if now_s - st["last_sent"].get(key, 0) < cd["cd"] * 60: continue
        if baseline:   # 启动基线: 启动瞬间已处于触发状态的告警只登记冷却, 不推送, 避免重启刷屏
            st["last_sent"][key] = now_s; log("基线登记(不推送)", key)
            if cd["kind"] == "liq": liq_commit(st, cfg, cd["coin"], cd["info"], now_s)
            continue
        if cd["kind"] == "liq":
            go, det = liq_gate(st, cfg, cd["coin"], cd["info"], now_s)
            if not go:
                stt = st.setdefault("liq_stats", {}).setdefault(now_cst().strftime("%Y-%m-%d"), {"pushed": 0, "suppressed_checks": 0}); stt["suppressed_checks"] += 1
                if now_s - _LIQ_SUP_LOG.get(key, 0) > 600: _LIQ_SUP_LOG[key] = now_s; log("清算逼近档位去重, 不推送", key, json.dumps(det, ensure_ascii=False))
                continue
            if now_s - _LIQ_SUP_LOG.get(key + "#go", 0) > 300: _LIQ_SUP_LOG[key + "#go"] = now_s; log("清算逼近放行", key, json.dumps(det, ensure_ascii=False))
        label = {"flow": "集中加减仓", "liq": "清算逼近", "opt": "期权异动"}[cd["kind"]]
        slot = f"HL大户看板-{label}-{short_coin(cd['coin'])}"
        sent_ok = try_send(st, cfg, key, slot, lambda when, path, cd=cd: _render_cand(cd, cfg, c, now, when, path), dry)
        if sent_ok and not dry and cfg["push"]["enabled"] and cd["kind"] == "liq":
            liq_commit(st, cfg, cd["coin"], cd["info"], now_s); st["liq_stats"][now_cst().strftime("%Y-%m-%d")]["pushed"] += 1; save_state(st)
    # 定时快报
    if cfg["digest"]["enabled"]:
        sid = digest_slot_id(cfg, now_cst())
        if st.get("digest_slot") != sid:
            ok = try_send(st, cfg, "digest", "HL大户看板-关键价位快报", lambda when, path: build_digest(cfg, when, path), dry, force_nocap=True)
            if ok and not dry: st["digest_slot"] = sid; save_state(st)
    if not dry: save_state(st)

def _render_cand(cd, cfg, c, now, when=None, path=None, dry=False):
    when = when or now_cst()
    path = path or os.path.join(OUT_DIR, f"preview_{cd['kind']}_{short_coin(cd['coin'])}.png")
    if cd["kind"] == "flow":
        mv = cd["mv"]; top = max(cd["trig"], key=lambda t: t["sev"])
        L, Sd = _load_pos(cd["c"] if cd.get("c") is not None else c, cd["coin"], mv["mark"])
        pos = L if top["side"] == "long" else Sd
        n = cfg["flow"]["top_n"]; topset = {p["addr"] for p in pos[:n]}; nth = pos[n - 1]["pv"] if len(pos) >= n else 0
        mvs = movers(cd["c"] if cd.get("c") is not None else c, cd["coin"], top["side"], compute.WINDOWS[top["win"]], nth, topset, mv["mark"], now)
        return render_flow(cd["coin"], mv, cd["trig"], mvs, when, path)
    if cd["kind"] == "liq": return render_liq(cd["coin"], cd["mv"], cd["info"], cfg["liq"], when, path)
    if cd["kind"] == "opt": return render_opt(cd["coin"], cd["info"], when, path)

def test_push(spec, dry):
    kind, coin = spec.split(":"); cfg = load_cfg(); st = load_state()
    gate = crypto_fresh(coin, cfg)
    if gate: log("测试推送中止(数据过期)", coin, gate); return
    cw = cryptoview.ro(); mv = cryptoview.main_view(coin, cfg["flow"]["top_n"]); now = db.now_ms()
    assert kind == "liq", "目前仅支持 liq"
    info = liq_info(cw, coin, mv, cfg)
    if not info["sides"]: log("测试推送中止: 当前无触发的清算逼近"); return
    cd = dict(kind="liq", coin=coin, mv=mv, info=info, c=cw)
    lo, sh = mv["long"].get("nearest_liq"), mv["short"].get("nearest_liq")
    f = lambda x: f"{x:,.1f}" if x >= 100 else f"{x:,.3f}"
    cap = (f"{coin} 清算密集区逼近 · 现价 {f(mv['mark'])} · 最近多头爆仓 {f(lo['px']) if lo else 'null'} / 最近空头爆仓 {f(sh['px']) if sh else 'null'}"
           f" · as-of {now_cst().strftime('%m-%d %H:%M')} CST · 本机采样非全市场 · 非交易建议")
    def render(when, path): _render_cand(cd, cfg, cw, now, when, path)
    ok = try_send(st, cfg, f"liq:{coin}", f"测试-加密清算逼近-{coin}", render, dry, force_nocap=True, cat="crypto", caption=cap)
    if ok and not dry: st["last_sent"][f"liq:{coin}"] = time.time(); save_state(st)

RESUME_GRACE_S = 150

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--once", action="store_true")
    ap.add_argument("--preview", action="store_true"); ap.add_argument("--digest-now", action="store_true")
    ap.add_argument("--test-push", metavar="KIND:COIN", help="一次性实推测试(如 liq:BTC), 绕过小时上限但仍记入 sent_ts/sent_cat; 新鲜度闸门不绕过")
    a = ap.parse_args()
    if a.test_push:
        return test_push(a.test_push, a.dry_run)
    if a.digest_now:
        cfg = load_cfg(); st = load_state()
        ok = try_send(st, cfg, "digest", "HL大户看板-关键价位快报", lambda when, path: build_digest(cfg, when, path), a.dry_run, force_nocap=True)
        if ok and not a.dry_run: st["digest_slot"] = digest_slot_id(cfg, now_cst()); save_state(st)
        return
    if a.preview or a.once or a.dry_run:
        run_cycle(dry=a.dry_run or a.preview, preview=a.preview); return
    log("alerts 常驻启动 pid", os.getpid())
    try: run_cycle(baseline=True)
    except Exception: log("基线轮异常", traceback.format_exc()[-600:])
    time.sleep(load_cfg()["loop_seconds"])
    w0, m0 = time.time(), time.monotonic()
    while True:
        # r3 (10-29): box 被宿主挂起恢复后, 采集端需要 1~2 分钟刷新标记价/覆盖率; 立刻评估会因数据过期跳过加密币(含定时快报).
        # 检测到墙钟比单调时钟多走 >60s 时先等 RESUME_GRACE_S 再评估. 不改阈值/推送规则, 过期闸门照旧.
        jump = (time.time() - w0) - (time.monotonic() - m0)
        if jump > 60:
            log(f"检测到挂起恢复(墙钟跳 {jump:.0f}s), 等 {RESUME_GRACE_S}s 让采集刷新后再评估")
            w0, m0 = time.time(), time.monotonic(); time.sleep(RESUME_GRACE_S); continue
        w0, m0 = time.time(), time.monotonic()
        try:
            run_cycle()
            cfg = load_cfg()
            for f in os.listdir(OUT_DIR):
                p = os.path.join(OUT_DIR, f)
                if not f.startswith("preview_") and time.time() - os.path.getmtime(p) > cfg.get("cleanup_days", 2) * 86400: os.remove(p)
        except Exception: log("循环异常", traceback.format_exc()[-800:])
        time.sleep(load_cfg()["loop_seconds"])

if __name__ == "__main__":
    main()
