s = open("alerts.py").read()
def rep(old, new, cnt=1):
    global s
    assert s.count(old) == cnt, (s.count(old), old[:80])
    s = s.replace(old, new)

rep("import compute, db, cryptoview, pushquota\n", "import compute, db, cryptoview, pushquota, reach\nimport dailyrange   # /workspace/whale-bot/lib (reach.py 已加入 sys.path)\n")
rep('''  python alerts.py --digest-now [--dry-run]   立即生成并(推送)关键价位快报
"""''', '''  python alerts.py --digest-now [--dry-run]   立即生成并(推送)关键价位快报
r4 (2026-10-29): 关键位按"日波幅"(14 日中位 HL 日内高低幅)缩放，只列 1x 内可达价位(日内≤0.5x/当日≤1x)，>1x 只给合计金额；
  去掉"平均爆仓"；清算逼近触发带 = 0.5x/1x 日波幅；挂单墙为实际 L2(可撤)。按日波幅缩放为自研设计，非行业标准。见 reach.py。
"""''')

# footer: data type label
rep('''    s = (f"数据口径：仅统计本机采样到的大户地址，不是全市场。''', '''    s = (f"数据类型：实际持仓（HL 公开账户·账户级清算价，本机采样）。仅统计本机采样到的大户地址，不是全市场。''')

# level_rows: drop 平均爆仓
rep('''    add("空头平均爆仓", RED, RED_BG, Sd.get("avg_liq"), f"{Sd.get('n',0)-Sd.get('liq_unknown_n',0)} 名可知清算价")\n''', "")
rep('''    add("多头平均爆仓", GREEN, GREEN_BG, L.get("avg_liq"), f"{L.get('n',0)-L.get('liq_unknown_n',0)} 名可知清算价")\n''', "")

# new reach drawing helpers, inserted before card 1
rep('''# ───────────────────────── 卡片 1: 集中加减仓 ─────────────────────────''', r'''# ───────────── r4: 可达价位（按日波幅分层） ─────────────
TIER_COL = {"日内": (AMBER, AMBER_BG), "当日": (BLUE, BLUE_BG)}
SIDE_CN = {"long": "多头", "short": "空头"}

def attach_reach(c, coin, mv, pos=None):
    """在 mv 上挂 reach 视图（全部采样持仓，不限前 50）。返回 (L, S)。"""
    L, Sd = pos or _load_pos(c, coin, mv["mark"])
    mv["reach"] = reach.view(L, Sd, mv["mark"], coin)
    return L, Sd

def fetch_walls(coin, mv):
    r = mv.get("reach") or {}
    if not r.get("dr"): return None
    try: return reach.book_walls(coin, mv["mark"], r["dr"], proc="alerts")
    except Exception: log("挂单墙获取失败", coin, traceback.format_exc()[-200:]); return None

def data_label(mv):
    cov = mv.get("sample_cov") or {}
    def pc(x): return "—" if x is None else f"{x*100:.0f}%"
    dr = (mv.get("reach") or {}).get("dr")
    return f"实际持仓(本机采样) 覆盖 多{pc(cov.get('long'))}/空{pc(cov.get('short'))} · 日波幅 {'null' if dr is None else f'{dr:.2f}%'}"

def band_txt(b):
    return f"{b['lo_x']:g}–{b['hi_x']:g}x（{b['lo_pct']:.2f}–{b['hi_pct']:.2f}%）"

def draw_reach(c, y, mv, walls=None, title="可达价位"):
    r = mv.get("reach") or {}; mk = mv["mark"]; dr = r.get("dr")
    if not dr:
        c.text(PX0, y, title, 20, True, INK); y += 34
        c.text(PX0, y, "日波幅不可用（日 K 未取到/已过期）→ 不展示可达分层，也不触发清算逼近（null，不估算）", 16, False, MUTE)
        return y + 30
    di = r.get("dr_info") or {}
    c.text(PX0, y, title, 20, True, INK)
    c.text(PX0 + tw(title, 20, True) + 14, y, f"日波幅 {dr:.2f}%（近 {di.get('n_days', 14)} 日 HL 日内高低幅中位数）· 日内 ≤0.5x = ±{dr/2:.2f}% · 当日 ≤1x = ±{dr:.2f}% · >1x 不列价位", 14, False, SUB)
    y += 8
    for side in ("short", "long"):
        sv = r[side]; col, bgc = (RED, RED_BG) if side == "short" else (GREEN, GREEN_BG)
        y += 36
        c.chip(PX0, y, SIDE_CN[side] + ("爆仓（上方）" if side == "short" else "爆仓（下方）"), col, bgc, 15)
        unk = sv.get("unknown_share")
        c.text(PX1, y, f"清算价未知 {('—' if unk is None else f'{unk*100:.0f}%')} 名义（未计入）", 13, False, MUTE, "r")
        lv = sv.get("levels") or []
        if not lv:
            y += 32; c.text(PX0 + 20, y, "1x 内无显著清算峰（≥本侧 1x 内清算额 15%）", 16, False, MUTE)
        for l in sorted(lv, key=lambda l: -l["px"]):
            y += 34; fg, bg = TIER_COL[l["tier"]]
            c.chip(PX0 + 20, y, l["tier"], fg, bg, 14, padx=8, h=24)
            c.text(PX0 + 90, y, l["kind"], 15, False, SUB)
            c.text(PX0 + 180, y, fpx(l["px"]), 22, True, INK)
            c.text(PX0 + 380, y, f"{fpct(l['dist'])}（{l['x']:.2f}x）", 17, True, col)
            c.text(PX0 + 600, y, f"{fusd(l['pv'])} · {l['n']} 个持仓" + (f" · 价档 {l['bucket_pct'][0]:.2f}–{l['bucket_pct'][1]:.2f}%" if l.get("bucket_pct") else ""), 15, False, SUB)
        ne, nx = sv.get("nearest"), sv.get("nearest_ex_top")
        y += 30
        s1 = ("最近爆仓（全部采样）" + (f"{fpx(ne['px'])}（{fpct(ne['dist'])}，{ne['x']:.2f}x）{fusd(ne['pv'])}" if ne else "null")
              + " · 剔除前 20 大后最近 " + (f"{fpx(nx['px'])}（{fpct(nx['dist'])}）{fusd(nx['pv'])}" if nx else "null"))
        c.text(PX0 + 20, y, s1, 14, False, INK)
        y += 26; bx = PX0 + 20
        for b in sv["bands"]:
            t = f"{band_txt(b)} {fusd(b['pv'])}"
            c.rr(bx - 6, y - 19, bx + tw(t, 14) + 6, y + 7, 6, fill=GRAYBG); c.text(bx, y, t, 14, False, INK); bx += tw(t, 14) + 20
        c.text(bx, y, "累计 " + " / ".join(fusd(b["cum"]) for b in sv["bands"]), 14, True, INK)
        y += 24
        w1x, b1 = sv.get("within_1x_ex_top") or {}, sv.get("beyond_1x") or {}
        c.text(PX0 + 20, y, f">1x 合计 {fusd(b1.get('pv'))}（{b1.get('n', 0)} 个持仓，不列价位）· 1x 内剔除前 20 大后 {fusd(w1x.get('pv'))}", 14, False, SUB)
    y += 40
    c.text(PX0, y, "挂单墙（HL 实际 L2 盘口 · 挂单可撤，不代表成交）", 18, True, INK); y += 6
    if walls is None:
        y += 28; c.text(PX0 + 20, y, "盘口未取到（null）", 15, False, MUTE)
    else:
        for side, name, col in (("ask", "卖墙（上方）", RED), ("bid", "买墙（下方）", GREEN)):
            w = walls.get(side) or {}; y += 30
            c.text(PX0 + 20, y, name, 15, True, col)
            ws = w.get("walls")
            if ws is None: c.text(PX0 + 140, y, w.get("note") or "null", 14, False, MUTE); continue
            t = "；".join(f"{fpx(x['px'])}（{fpct(x['dist'])}，{x['x']:.2f}x）{fusd(x['usd'])} 占视窗 {x['share']*100:.0f}%" for x in ws) if ws else "视窗内无显著挂单墙（需 ≥本侧视窗总额 20% 且 ≥最大档 10%）"
            c.text(PX0 + 140, y, t, 14, False, INK)
            y += 22
            rp = w.get("res_pct")
            c.text(PX0 + 140, y, (w.get("note") or f"视窗 = 1x 日波幅内") + (f" · 价档聚合约 {rp:.2f}%（nSigFigs={w.get('nsig')}）" if rp else ""), 13, False, MUTE)
    return y + 30

LEVELS_LOG_DIR = os.path.join(HERE, "levels_log")
def log_levels(kind, coin, mv, path, walls=None):
    """前向日志：每张卡片实际展示的价位，供日后审计（不再靠 OCR）。"""
    try:
        os.makedirs(LEVELS_LOG_DIR, exist_ok=True)
        r = mv.get("reach") or {}
        def sv(x):
            if not x: return None
            return {k: x.get(k) for k in ("levels", "nearest", "nearest_ex_top", "bands", "within_1x", "within_1x_ex_top", "beyond_1x", "unknown_share")}
        rec = dict(ts=int(time.time() * 1000), kind=kind, coin=coin, mark=mv.get("mark"), dr=r.get("dr"), png=os.path.basename(path) if path else None,
                   short=sv(r.get("short")), long=sv(r.get("long")), walls=walls, cov=mv.get("sample_cov"))
        with open(os.path.join(LEVELS_LOG_DIR, "levels_%s.jsonl" % now_cst().strftime("%Y%m%d")), "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except Exception: log("levels_log 写入失败", traceback.format_exc()[-200:])

# ───────────────────────── 卡片 1: 集中加减仓 ─────────────────────────''')

# render_flow
rep('''    c.text(PX0, y, "净增减（前 50 大持仓地址，按持仓额）", 20, True, INK); y += 14''', '''    c.text(PX0, y, "净增减（前 50 大持仓地址，按持仓额）", 20, True, INK)
    c.text(PX0 + tw("净增减（前 50 大持仓地址，按持仓额）", 20, True) + 12, y, "仅大户，非全市场（下限口径）", 14, False, MUTE); y += 14''')
rep('''    y += 36
    y = draw_levels(c, y, mv)
    y = footer(c, y, mv, "参考价为事件发生时的标记价。")
    return c.finish(path, y)''', '''    y += 36
    walls = fetch_walls(coin, mv)
    y = draw_reach(c, y, mv, walls)
    y = footer(c, y, mv, "参考价为事件发生时的标记价。")
    log_levels("flow", coin, mv, path, walls)
    return c.finish(path, y)''')

# render_liq rewrite (chart + stats)
a = s.index("def render_liq(")
b = s.index("# ───────────────────────── 卡片 3: 期权")
s = s[:a] + r'''def render_liq(coin, mv, info, cfg, when, path):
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
            c.text(PX0 + 78, y, r, 16, False, INK)
    y += 44
    dr = (mv.get("reach") or {}).get("dr")
    if dr:   # 清算分布图：现价 ±2x 日波幅，每 0.1x 一档
        R = 2 * dr / 100; bw = R / 20
        c.text(PX0, y, f"清算价分布（现价 ±2x 日波幅 = ±{2*dr:.2f}%，每 0.1x 一档，全部采样地址）", 20, True, INK); y += 24
        cx0, cx1, cy0, cy1 = PX0 + 10, PX1 - 10, y, y + 230
        nb = 40
        bins = {"long": [0.0] * nb, "short": [0.0] * nb}
        for p in info["all_liqs"]:
            rr = (p["liq"] - mk) / mk
            if -R <= rr < R: bins[p["side"]][min(nb - 1, int((rr + R) / bw))] += p["pv"]
        mx = max(max(bins["long"]), max(bins["short"]), 1)
        c.rr(cx0 - 10, cy0 - 6, cx1 + 10, cy1 + 40, 10, fill=GRAYBG)
        def X(frac): return cx0 + (frac + R) / (2 * R) * (cx1 - cx0)
        c.rect(X(-dr / 200), cy0 - 6, X(dr / 200), cy1, "#F6EEDC")      # 日内 ±0.5x 底色
        bwpx = (cx1 - cx0) / nb
        for side, col in (("long", GREEN), ("short", RED)):
            for i, v in enumerate(bins[side]):
                if v <= 0: continue
                h = max(2, (v / mx) * (cy1 - cy0 - 30))
                c.rect(cx0 + i * bwpx + 1, cy1 - h, cx0 + (i + 1) * bwpx - 1, cy1, col)
        for m_ in (-1, 1):
            c.line(X(m_ * dr / 100), cy0 - 4, X(m_ * dr / 100), cy1 + 4, BLUE, 1, dash=5)
        xm = X(0)
        c.line(xm, cy0 - 4, xm, cy1 + 4, AMBER, 2, dash=6)
        c.chip(xm, cy0 + 8, "现价 " + fpx(mk), AMBER, AMBER_BG, 14, anchor="m", h=24)
        for m_ in (-2, -1, -0.5, 0.5, 1, 2):
            frac = m_ * dr / 100
            c.text(X(frac), cy1 + 28, f"{m_:+g}x {fpx(mk * (1 + frac))}", 12, False, SUB, "l" if m_ == -2 else ("r" if m_ == 2 else "m"))
        c.text(cx0, cy1 + 62, "绿 = 多头清算价（下方）  红 = 空头清算价（上方）  黄底 = 日内 ±0.5x  蓝虚线 = 当日 ±1x  柱高 = 该档持仓额", 13, False, MUTE)
        y = cy1 + 98
    else:
        y += 4; c.text(PX0, y, "日波幅不可用，清算分布图不展示（null）", 16, False, MUTE); y += 30
    walls = fetch_walls(coin, mv)
    y = draw_reach(c, y, mv, walls, title="可达价位（全部采样地址）")
    y = footer(c, y, mv, "清算分布与最近爆仓含采样到的全部地址（不限前 50，不设金额门槛）。HL 大仓位为部分清算，金额为上限口径；全仓清算价随保证金变动。")
    log_levels("liq", coin, mv, path, walls)
    return c.finish(path, y)

''' + s[b:]

# render_digest rewrite
a = s.index("def render_digest(")
b = s.index("# ───────────────────────── 规则 ─────────────────────────")
s = s[:a] + r'''def render_digest(items, when, path, interval_h):
    """items: [(coin, mv, peaks, walls)]  r4: 只列 1x 日波幅内可达价位；平均爆仓已删除；>1x 只给合计。"""
    c = Card(6000)
    c.rect(20, 20, W - 20, 26, AMBER)
    c.text(PX0, 84, "关键价位快报", 34, True, INK)
    c.chip(PX0 + tw("关键价位快报", 34, True) + 16, 80, f"每 {interval_h} 小时", AMBER, AMBER_BG, 15)
    c.text(PX1, 80, "as-of " + when.strftime("%Y-%m-%d %H:%M") + " CST", 17, False, SUB, "r")
    c.text(PX0, 118, "只列当天可达价位：日内 = 距现价 ≤0.5x 日波幅，当日 = ≤1x；>1x 只给合计金额 · 清算价来自全部采样持仓（实际持仓）", 15, False, MUTE)
    y = 140
    for coin, mv, peaks, walls in items:
        mk = mv["mark"]; r = mv.get("reach") or {}; dr = r.get("dr")
        y0 = y + 14; y = y0 + 36
        c.text(PX0, y, short_coin(coin), 24, True, INK)
        x = PX0 + tw(short_coin(coin), 24, True) + 16
        c.text(x, y, fpx(mk), 22, True, INK); x += tw(fpx(mk), 22, True) + 16
        cov = mv["sample_cov"]
        c.text(x, y - 2, (f"日波幅 {dr:.2f}%（日内 ±{dr/2:.2f}% / 当日 ±{dr:.2f}%）" if dr else "日波幅 null（不分层）")
               + f" · OI {fusd(mv['oi_usd'])} · 覆盖 多{cov['long']*100:.0f}% 空{cov['short']*100:.0f}% · 实际持仓", 14, False, SUB)
        if not dr:
            y += 30; c.text(PX0 + 20, y, "日波幅不可用 → 本标的不展示价位（null）", 15, False, MUTE)
        else:
            for side in ("short", "long"):
                sv = r[side]; col, bgc = (RED, RED_BG) if side == "short" else (GREEN, GREEN_BG)
                y += 34
                c.chip(PX0 + 6, y, "空 ↑" if side == "short" else "多 ↓", col, bgc, 14, padx=8, h=24)
                x = PX0 + 70
                lv = sorted(sv.get("levels") or [], key=lambda l: l["x"])
                if not lv: c.text(x, y, "1x 内无显著清算峰", 15, False, MUTE); x += tw("1x 内无显著清算峰", 15) + 18
                for l in lv:
                    fg, bg = TIER_COL[l["tier"]]
                    x += c.chip(x, y, l["tier"], fg, bg, 13, padx=6, h=22) + 6
                    t = f"{fpx(l['px'])}（{fpct(l['dist'])}）{fusd(l['pv'])}"
                    c.text(x, y, t, 16, True, INK); x += tw(t, 16, True) + 18
                ne = sv.get("nearest")
                c.text(PX1, y, "最近爆仓 " + (f"{fpx(ne['px'])}（{fpct(ne['dist'])}）{fusd(ne['pv'])}" if ne else "null"), 13, False, SUB, "r")
                y += 24
                bs = sv["bands"]; b1 = sv.get("beyond_1x") or {}; ex = sv.get("within_1x_ex_top") or {}
                unk = sv.get("unknown_share")
                t = ("  ".join(f"{b['lo_x']:g}–{b['hi_x']:g}x（±{b['lo_pct']:.2f}–{b['hi_pct']:.2f}%）{fusd(b['pv'])}" for b in bs)
                     + f"  累计 {' / '.join(fusd(b['cum']) for b in bs)}  ·  >1x 合计 {fusd(b1.get('pv'))}（不列价位）")
                c.text(PX0 + 70, y, t, 13, False, INK)
                y += 20
                c.text(PX0 + 70, y, f"1x 内剔除前 20 大后 {fusd(ex.get('pv'))} · 清算价未知 {('—' if unk is None else f'{unk*100:.0f}%')} 名义（未计入）", 13, False, MUTE)
            pk = peaks or {}
            pks = []
            for side, name in (("long", "多"), ("short", "空")):
                p = pk.get(side)
                if not p: continue
                d = (p["px"] - mk) / mk * 100
                pks.append(f"{name} {fpx(p['px'])}（{fpct(d)}，前50大 {p['share']:.0f}%）" if abs(d) <= dr else f"{name} 超出 1x（不列）")
            y += 26
            wl = []
            if walls is None: wl.append("盘口 null")
            else:
                for side, name in (("ask", "卖墙"), ("bid", "买墙")):
                    w = walls.get(side) or {}; ws = w.get("walls")
                    if ws is None: wl.append(f"{name} null"); continue
                    wl.append(f"{name} " + ("、".join(f"{fpx(q['px'])}（{fpct(q['dist'])}）{fusd(q['usd'])}" for q in ws) if ws else "无显著") + ("" if w.get("full") else f"〔盘口只到 ±{w['covered_pct']:.2f}%，更远 null〕"))
            c.text(PX0 + 6, y, "挂单墙(可撤)：" + "；".join(wl), 13, False, SUB)
            if pks:
                y += 20; c.text(PX0 + 6, y, "入场密集区（筹码峰，仅大户）：" + "；".join(pks), 13, False, MUTE)
        y += 16
        c.d.rounded_rectangle(((PX0 - 12) * S, y0 * S, (PX1 + 12) * S, y * S), 12 * S, outline="#DDE1E9", width=S)
    y += 22
    c.line(PX0, y, PX1, y, LINE); y += 26
    try:   # 融合分析(Quant Bot)局部超档提示: 仅当仍新鲜(as_of<=10min)才出现, 非单独推送
        import fusion_alerts
        fl = fusion_alerts.digest_lines()
        if fl:
            c.text(PX0, y, "融合分析提示 · Quant Bot · 局部超档(模型估算, 1x 日波幅内; 不等于连环爆仓, 非交易建议)", 15, True, INK); y += 8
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
    s = (f"数据类型：实际持仓（HL 公开账户·账户级清算价，本机采样，不是全市场；地址池 {pol['n_pool']:,}，已轮询 {pol['n_polled']:,}；覆盖率见各标的）。"
         "日波幅 = 近 14 个完整 UTC 日 HL 日内(高-低)/开 中位数，每日重算；按日波幅分层是本看板自研设计，不是行业标准。"
         "清算峰 = 1x 内 0.1x 宽价档中金额最大者（≥本侧 1x 内清算额 15%，相邻间距 ≥0.2x）；HL 大仓位部分清算、全仓清算价随保证金漂移，金额为上限口径。"
         "清算价未知或距现价>60% 的未计入。挂单墙为 HL 实际 L2 盘口（≥视窗总额 20% 且 ≥最大档 10%），挂单可撤。")
    y = c.wrap(PX0, y, s, 14, MUTE, PX1 - PX0, 21)
    cr = [(it[0], it[1]) for it in items if it[1].get("_crypto")]
    if cr:
        def pc(x): return "—" if x is None else f"{x*100:.0f}%"
        txt = "；".join(f"{short_coin(co)} 清算价 null 占比 多{pc(mv['liq_null']['long'])}/空{pc(mv['liq_null']['short'])}" for co, mv in cr)
        s2 = ("加密主市场：来自本机 WS 轮询的样本地址，不是全市场，覆盖率为单边=样本÷(OI/2)；清算价缺失或距现价>60% 的持仓记为 null，未计入清算统计、未补值（" + txt +
              "）；持仓更新时间不一，小仓位轮询较慢，清算价可能已过期。")
        y = c.wrap(PX0, y, s2, 14, MUTE, PX1 - PX0, 21)
    c.text(PX0, y + 2, "来源：Hyperliquid 公开接口 + 本机采集 · 仅供参考，不构成投资建议", 14, False, MUTE)
    for it in items: log_levels("digest", it[0], it[1], path, it[3])
    return c.finish(path, y + 14)

''' + s[b:]

# liq_info rewrite
a = s.index("def liq_info(")
b = s.index("# ───────────── 清算逼近 档位去重")
s = s[:a] + r'''def liq_info(c, coin, mv, cfg, pos=None):
    """r4: 触发带按日波幅缩放。near = 单笔 ≥near_min_usd 的清算价在 near_x(0.5)x 日波幅内；band = band_x(1)x 内累计 ≥ max(OI×band2_oi_pct, band2_min_usd)。
    >1x 永不触发；日波幅不可用 → 不触发（不猜）。band 字段为日波幅倍数（越小越近），供档位去重比较。"""
    lc = cfg["liq"]; mk = mv["mark"]
    L, Sd = pos or _load_pos(c, coin, mk)
    if mv.get("reach") is None: mv["reach"] = reach.view(L, Sd, mk, coin)
    dr = mv["reach"].get("dr")
    nx, bxx = lc.get("near_x", 0.5), lc.get("band_x", 1.0)
    allp = [dict(side=p["side"], liq=p["liq"], pv=p["pv"], addr=p["addr"]) for p in L + Sd if p["liq_ok"]]
    sides = []
    for side in ("long", "short"):
        ps = [p for p in allp if p["side"] == side]
        for p in ps: p["d"] = abs(p["liq"] - mk) / mk * 100
        nr_any = min(ps, key=lambda p: p["d"]) if ps else None
        if not dr:
            sides.append(dict(side=side, reasons=[], sev=0.0, band=None, band_usd=None, pv_near=None, pv_band=None, dr=None,
                              nearest=dict(liq=nr_any["liq"], pv=nr_any["pv"]) if nr_any else None)); continue
        def within(pct): sel = [p for p in ps if p["d"] <= pct]; return sum(p["pv"] for p in sel), len(sel)
        pvn, _ = within(nx * dr); pvb, nb = within(bxx * dr)
        big = [p for p in ps if p["pv"] >= lc["near_min_usd"]]
        nearest = min(big, key=lambda p: p["d"]) if big else None
        reasons, sev, bands = [], 0.0, []
        if nearest and nearest["d"] <= nx * dr:
            bands.append(nx)
            reasons.append(f"大额爆仓价 {fpx(nearest['liq'])} 距现价 {nearest['d']:.2f}%（{nearest['d']/dr:.2f}x 日波幅，日内可达；{fusd(nearest['pv'])}，{short_addr(nearest['addr'])}）")
            sev = max(sev, nx * dr / max(nearest["d"], 0.05))
        t2 = max(lc["band2_oi_pct"] / 100 * mv["oi_usd"], lc["band2_min_usd"])
        if pvb >= t2:
            bands.append(bxx)
            reasons.append(f"当日可达 ±{bxx*dr:.2f}%（{bxx:g}x 日波幅）内累计将爆仓 {fusd(pvb)}（{nb} 名，阈值 {fusd(t2)}）"); sev = max(sev, pvb / t2)
        bnd = min(bands) if bands else None
        bnd_usd = None if bnd is None else (pvn if bnd == nx else pvb)
        sides.append(dict(side=side, reasons=reasons, sev=sev, band=bnd, band_usd=bnd_usd, pv_near=pvn, pv_band=pvb, dr=dr,
                          nearest=dict(liq=nr_any["liq"], pv=nr_any["pv"]) if nr_any else None))
    return dict(sides=[s for s in sides if s["reasons"]], all_sides=sides, all_liqs=allp, dr=dr)

''' + s[b:]

# digest builder
a = s.index("def build_digest(")
b = s.index("# ───────────────────────── 推送 ─────────────────────────")
s = s[:a] + r'''def build_digest(cfg, when, path):
    dc = cfg["digest"]; items = []
    c = compute.ro()
    for coin in dc["coins"]:
        mv = compute.main_view(coin, dc["top_n"])
        if "error" in mv: log("快报跳过", coin, mv["error"]); continue
        attach_reach(c, coin, mv)
        items.append((coin, mv, digest_peaks(coin, dc["top_n"]), fetch_walls(coin, mv)))
    for coin in dc.get("crypto_coins", []):     # 加密主市场(whale.db): 新鲜度闸门同告警, 过期则整币跳过, 不补值
        try:
            gate = crypto_fresh(coin, cfg)
            if gate: log("快报跳过", coin, gate); continue
            mv = cryptoview.main_view(coin, dc["top_n"])
            if "error" in mv: log("快报跳过", coin, mv["error"]); continue
            cw = cryptoview.ro()
            try: attach_reach(cw, coin, mv)
            finally: cw.close()
            items.append((coin, mv, cryptoview.peaks(coin, dc["top_n"]), fetch_walls(coin, mv)))
        except Exception: log("快报加密币失败", coin, traceback.format_exc()[-300:])
    if not items: return None
    return render_digest(items, when, path, dc["interval_hours"])

''' + s[b:]

# run_cycle: attach reach, daily range refresh, liq_band migration, captions
rep('''    cfg = load_cfg(); st = load_state(); c = compute.ro(); now = db.now_ms(); now_s = time.time()
    if not cfg["enabled"]: return
    cands = []''', '''    cfg = load_cfg(); st = load_state(); c = compute.ro(); now = db.now_ms(); now_s = time.time()
    if not cfg["enabled"]: return
    try: dailyrange.refresh(proc="alerts", log=log)        # 每个 UTC 日只真正拉一次日 K
    except Exception: log("日波幅刷新失败(沿用缓存, 过期则为 null)", traceback.format_exc()[-200:])
    if st.get("liq_band_unit") != "dr_x":                 # r4: 档位记忆单位由 % 改为日波幅倍数, 旧记忆作废(由基线轮重新登记)
        st["liq_band"] = {}; st["liq_band_unit"] = "dr_x"
    cands = []''')
rep('''            mv = compute.main_view(coin, cfg["flow"]["top_n"])
            if "error" in mv: continue
            if cfg["flow"]["enabled"]:
                trig = eval_flow(c, coin, mv, cfg, now)''', '''            mv = compute.main_view(coin, cfg["flow"]["top_n"])
            if "error" in mv: continue
            pos = attach_reach(c, coin, mv)
            if cfg["flow"]["enabled"]:
                trig = eval_flow(c, coin, mv, cfg, now)''')
rep('''                info = liq_info(c, coin, mv, cfg)
                if not preview: liq_tick(st, cfg, coin, info, now_s)''', '''                info = liq_info(c, coin, mv, cfg, pos)
                if not preview: liq_tick(st, cfg, coin, info, now_s)''')
rep('''                    mv = cryptoview.main_view(coin, cfg["flow"]["top_n"])
                    if "error" in mv: continue
                    if cfg["flow"]["enabled"]:''', '''                    mv = cryptoview.main_view(coin, cfg["flow"]["top_n"])
                    if "error" in mv: continue
                    pos = attach_reach(cw, coin, mv)
                    if cfg["flow"]["enabled"]:''')
rep('''                        info = liq_info(cw, coin, mv, cfg)
                        if not preview: liq_tick(st, cfg, coin, info, now_s)''', '''                        info = liq_info(cw, coin, mv, cfg, pos)
                        if not preview: liq_tick(st, cfg, coin, info, now_s)''')
rep('''        sent_ok = try_send(st, cfg, key, slot, lambda when, path, cd=cd: _render_cand(cd, cfg, c, now, when, path), dry)''',
    '''        cap = None
        if cd["kind"] in ("flow", "liq"):
            cap = f"{slot} · {asof_str()} CST · 数据类型：{data_label(cd['mv'])} · 非交易建议"
        sent_ok = try_send(st, cfg, key, slot, lambda when, path, cd=cd: _render_cand(cd, cfg, c, now, when, path), dry, caption=cap)''')
rep('''            ok = try_send(st, cfg, "digest", "HL大户看板-关键价位快报", lambda when, path: build_digest(cfg, when, path), dry, force_nocap=True)
            if ok and not dry: st["digest_slot"] = sid; save_state(st)''', '''            ok = try_send(st, cfg, "digest", "HL大户看板-关键价位快报", lambda when, path: build_digest(cfg, when, path), dry, force_nocap=True,
                          caption=f"HL大户看板-关键价位快报 · {asof_str()} CST · 数据类型：实际持仓(本机采样，覆盖率见各标的) + 实际盘口(可撤) · 只列 1x 日波幅内价位 · 非交易建议")
            if ok and not dry: st["digest_slot"] = sid; save_state(st)''')
open("alerts.py", "w").write(s)
print("ok")
