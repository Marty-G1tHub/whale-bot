"""深度分档（纯函数，无网络）。

核心约定（数据真实性优先，不补造数据）：
- 价位一律按"距本交易所自身 mid 的百分比"表示（黄金两所有基差，不比绝对价）。
- 每档(bin) 0.5% 宽，1..N 为离 mid 由近到远。
- 档的 USD 只有在"能被真实数据精确确定"时才给 `usd`；
  若 HL 聚合桶(nSigFigs) 的边界与档边界对不齐，则 `usd=None`，
  只给上下界 `lo`(完全落入该档的桶) / `hi`(与该档有重叠的桶)。不做均匀插值。
- 超出实际覆盖范围的档：`usd=None, lo=None, hi=None, q='null'`，覆盖范围见记录的 coverage_pct。
- 每档 q: exact(usd 精确) / bounds(只有 lo..hi 区间；真实值必在区间内) / null(无数据)。
"""
import math
from dataclasses import dataclass

EPS = 1e-6  # 单位：百分点


@dataclass
class Seg:
    near: float  # 距 mid 近端 (pct)
    far: float   # 远端 (pct)
    sz: float    # 数量(基础币)
    usd: float   # 名义美元
    @property
    def point(self):
        return self.far - self.near <= 1e-12


def hl_width(mid, ns):
    """nSigFigs=ns 时的价格桶宽。"""
    return 10 ** (math.floor(math.log10(mid)) - ns + 1)


def hl_segments(levels, side, mid, ns):
    """HL l2Book(带 nSigFigs) 的桶 -> Seg。bid 桶=[px,px+w)，ask 桶=(px-w,px]。
    返回 (segs, covered_pct)。levels: [(px, sz)] 由近到远。"""
    w = hl_width(mid, ns)
    segs = []
    for px, sz in levels:
        if side == 'bid':
            lo_px, hi_px = px, px + w
            near = (mid - hi_px) / mid * 100
            far = (mid - lo_px) / mid * 100
            center = px + w / 2
        else:
            lo_px, hi_px = px - w, px
            near = (lo_px - mid) / mid * 100
            far = (hi_px - mid) / mid * 100
            center = px - w / 2
        near = max(near, 0.0)
        if far <= near:   # 桶完全在 mid 另一侧(异常)，丢弃而不是硬塞
            continue
        segs.append(Seg(near, far, sz, sz * center))
    covered = max((s.far for s in segs), default=0.0)
    return segs, covered


def book_segments(levels, side, mid, mult=1.0):
    """逐笔档位(OKX/Binance)。levels: [(px, qty)]；mult=合约乘数(OKX ctVal)。点质量。"""
    segs = []
    for px, q in levels:
        d = (mid - px) / mid * 100 if side == 'bid' else (px - mid) / mid * 100
        if d < 0:
            continue
        segs.append(Seg(d, d, q * mult, q * mult * px))
    covered = max((s.near for s in segs), default=0.0)
    return segs, covered


def stitch(sources):
    """sources: [(segs, covered)] 由细到粗。把更粗数据"超出已覆盖范围的部分"接在后面。
    跨桶时：粗桶总量 - 细数据在该桶内已有的量 = 余量（仅用于远端部分）。
    返回 (segs, covered, warnings)。"""
    out, covered, warns = [], 0.0, []
    for segs, cov in sources:
        for s in sorted(segs, key=lambda x: x.near):
            if s.far <= covered + EPS:
                continue
            if s.near >= covered - EPS:
                out.append(s)
            else:  # 跨边界：扣掉已知的细数据
                have = sum(o.sz for o in out if o.near >= s.near - EPS)
                rem = s.sz - have
                if rem < -1e-9 * max(s.sz, 1):
                    warns.append('stitch_negative_remainder')
                    rem = 0.0
                rem = max(rem, 0.0)
                px_c = s.usd / s.sz if s.sz else 0.0
                out.append(Seg(covered, s.far, rem, rem * px_c))
        covered = max(covered, cov)
    return out, covered, sorted(set(warns))


def make_bins(segs, covered, mid, side, n=10, w=0.5):
    bins = []
    for i in range(1, n + 1):
        lo, hi = (i - 1) * w, i * w
        sgn = -1 if side == 'bid' else 1
        center = mid * (1 + sgn * (lo + hi) / 2 / 100)
        b = {"k": i, "c": round(center, 6), "usd": None, "lo": None, "hi": None, "res": None, "q": "null"}
        if hi > covered + EPS:
            bins.append(b)
            continue
        inside = overlap = 0.0
        res = 0.0
        for s in segs:
            if s.point:
                d = s.near
                if (lo < d <= hi + 1e-12) or (i == 1 and d <= hi and d >= lo):
                    inside += s.usd; overlap += s.usd
            elif s.near >= lo - EPS and s.far <= hi + EPS:
                inside += s.usd; overlap += s.usd; res = max(res, s.far - s.near)
            elif s.far > lo + EPS and s.near < hi - EPS:
                overlap += s.usd; res = max(res, s.far - s.near)
        b["lo"] = round(inside, 2)
        b["hi"] = round(overlap, 2)
        b["res"] = round(res, 4)
        if abs(overlap - inside) <= 1e-6 * max(1.0, overlap):
            b["usd"] = round(inside, 2)
            b["q"] = "exact"
        else:
            b["q"] = "bounds"   # 只有上下界：lo=完全落入本档的桶之和(不是'实际深度为lo')，hi=与本档有重叠的桶之和
        bins.append(b)
    return bins
