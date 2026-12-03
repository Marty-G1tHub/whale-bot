"""推送预算/分类配额: alerts.py 与 fusion_alerts.py 共用 (只读两个状态文件, 不写).
总硬上限 push.max_per_hour (默认 6); push.quota = {"crypto": 3, "xyz": 3} 为每小时各类别配额.
规则: 总数>=上限 一律拒; 类别未达自己配额 可发; 类别已达配额时, 仅当 (总数+1+其他类别尚未用完的配额) <= 上限 才可借用(push.quota_borrow, 默认 true).
类别: 币种不含 ':' 为 crypto, 'xyz:' 开头为 xyz; 定时快报(digest) 计入总数但不占配额. 状态里没有类别记录的旧推送按 xyz 计 (加密推送出现前只有 xyz)."""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
STATES = [os.path.join(HERE, "alerts_state.json"), os.path.join(HERE, "fusion_alerts_state.json")]

def cat_of(coin): return "xyz" if ":" in coin else "crypto"

def _jl(p):
    try: return json.load(open(p))
    except Exception: return {}

def counts(now_s, window=3600, extra_state=None):
    """返回 (总数, {类别: 数}). extra_state: 调用方内存里的最新 state(优先于磁盘, 避免读到旧文件)"""
    total, cats = 0, {}
    for p in STATES:
        st = _jl(p)
        if extra_state is not None and os.path.basename(p) == extra_state[0]: st = extra_state[1]
        tss = [t for t in st.get("sent_ts", []) if now_s - t < window]
        sc = {round(t, 3): c for t, c in st.get("sent_cat", []) if now_s - t < window}
        for t in tss:
            c = sc.get(round(t, 3), "xyz"); total += 1
            if c != "digest": cats[c] = cats.get(c, 0) + 1
    return total, cats

def allowed(cat, cfg_push, now_s, extra_state=None):
    """返回 (ok, reason, total, cats)"""
    cap = cfg_push.get("max_per_hour", 6); q = cfg_push.get("quota") or {}
    total, cats = counts(now_s, extra_state=extra_state)
    if total >= cap: return False, "hourly_cap", total, cats
    if cat in q and cats.get(cat, 0) >= q[cat]:
        if not cfg_push.get("quota_borrow", True): return False, "category_quota", total, cats
        reserved = sum(max(0, v - cats.get(k, 0)) for k, v in q.items() if k != cat)
        if total + 1 + reserved > cap: return False, "category_quota", total, cats
    return True, None, total, cats
