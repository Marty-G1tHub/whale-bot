"""可视化专用聚合 (新增模块, 不改 compute.py 既有函数签名): 价位筹码峰簇 + 调仓足迹(固定行数/成员过滤/悬停明细)."""
import time
import compute, db

_cache = {}
def _memo(key, ttl, fn):
    t = time.time(); v = _cache.get(key)
    if v and t - v[0] < ttl: return v[1]
    r = fn(); _cache[key] = (t, r); return r

def _peaks(bins_by_idx, kmin, kmax):
    v = [bins_by_idx.get(k, 0.0) for k in range(kmin, kmax + 1)]
    ker = [1, 2, 3, 2, 1]; sm = []
    for i in range(len(v)):
        sm.append(sum(ker[j] * (v[i + j - 2] if 0 <= i + j - 2 < len(v) else 0) for j in range(5)) / 9)
    mx = max(sm) if sm else 0
    pk = [i for i in range(len(sm)) if sm[i] > 0 and sm[i] >= mx * 0.12 and (i == 0 or sm[i] >= sm[i - 1]) and (i == len(sm) - 1 or sm[i] > sm[i + 1])]
    cuts = [0]
    for a, b in zip(pk, pk[1:]): cuts.append(min(range(a, b + 1), key=lambda i: sm[i]))
    cuts.append(len(sm))
    return [(kmin + cuts[i], kmin + cuts[i + 1] - 1) for i in range(len(cuts) - 1)] if pk else []

def chips2(coin, n=200):
    def run():
        c = compute.ro(); m = compute.marks(c)
        if coin not in m: return {"error": "coin not found"}
        mk = m[coin]["mark"]; w = mk * 0.005; L, S = compute.load_positions(c, coin, mk)
        out = dict(coin=coin, mark=mk, width=w, ts=db.now_ms(), n=n)
        for name, pos in (("long", L), ("short", S)):
            top = pos[:n]; bins = {}; liq = {}; tot = sum(p["pv"] for p in top) or 1
            for p in top:
                k = round(p["entry"] / w); b = bins.setdefault(k, dict(px=k * w, pv=0.0, n=0, upnl=0.0, items=[])); b["pv"] += p["pv"]; b["n"] += 1; b["upnl"] += p["upnl"]; b["items"].append(p)
                if p["liq_ok"]:
                    k2 = round(p["liq"] / w); lb = liq.setdefault(k2, dict(px=k2 * w, pv=0.0, n=0)); lb["pv"] += p["pv"]; lb["n"] += 1
            cls = []
            if bins:
                for a, b in _peaks({k: v["pv"] for k, v in bins.items()}, min(bins), max(bins)):
                    its = [p for k in range(a, b + 1) if k in bins for p in bins[k]["items"]]
                    pv = sum(p["pv"] for p in its)
                    if not its or pv < tot * 0.04: continue
                    ok = [p for p in its if p["liq_ok"]]
                    near = min((abs(p["liq"] - mk) / mk * 100 for p in ok), default=None)
                    cls.append(dict(lo=a * w, hi=b * w, px=sum(p["pv"] * p["entry"] for p in its) / pv, pv=pv, n=len(its), upnl=sum(p["upnl"] for p in its),
                                    near=near, share=pv / tot * 100, dist=(sum(p["pv"] * p["entry"] for p in its) / pv - mk) / mk * 100))
            cls.sort(key=lambda r: -r["pv"])
            out[name] = dict(bins=[dict(px=b["px"], pv=b["pv"], n=b["n"], upnl=b["upnl"]) for b in sorted(bins.values(), key=lambda b: b["px"])],
                             liq_bins=sorted(liq.values(), key=lambda b: b["px"]), clusters=cls[:3], total=tot, n=len(top), n_all=len(pos),
                             liq_unknown=sum(1 for p in top if not p["liq_ok"]), liq_unknown_pv=sum(p["pv"] for p in top if not p["liq_ok"]))
        return out
    return _memo(("chips2", coin, n), 15, run)

def footprint2(coin, hours=24.0, nrows=56, members_n=0):
    def run():
        c = compute.ro(); m = compute.marks(c)
        if coin not in m: return {"error": "coin not found"}
        mk = m[coin]["mark"]; now = db.now_ms()
        L, S = compute.load_positions(c, coin, mk)
        rank = {p["addr"]: i + 1 for i, p in enumerate(L)}; rank_s = {p["addr"]: i + 1 for i, p in enumerate(S)}
        keep = None
        if members_n: keep = {p["addr"] for p in L[:members_n]} | {p["addr"] for p in S[:members_n]}
        ev = c.execute("SELECT ts,addr,szi,prev_szi,mark,prev_ts FROM pos_hist WHERE coin=? AND ts>? AND prev_ts>0", (coin, now - int(hours * 3600_000))).fetchall()
        E = []
        for e in ev:
            if keep is not None and e["addr"] not in keep: continue
            f = c.execute("SELECT SUM(px*sz)/SUM(sz) FROM fills WHERE coin=? AND ts>? AND ts<=? AND (buyer=? OR seller=?)", (coin, e["prev_ts"], e["ts"], e["addr"], e["addr"])).fetchone()[0]
            px = f if f else e["mark"]
            if not px: continue
            for side, fn in (("long", lambda x: max(x, 0.0)), ("short", lambda x: max(-x, 0.0))):
                d = fn(e["szi"]) - fn(e["prev_szi"])
                if abs(d) < 1e-12: continue
                rk = (rank if side == "long" else rank_s).get(e["addr"])
                E.append(dict(px=px, side=side, kind="add" if d > 0 else "red", usd=abs(d) * px, addr=e["addr"], rank=rk, ts=e["ts"]))
        avg = {}
        for name, pos in (("long", L), ("short", S)):
            top = pos[:50]; pv = sum(p["pv"] for p in top)
            avg[name] = sum(p["pv"] * p["entry"] for p in top) / pv if pv else None
        out = dict(coin=coin, mark=mk, hours=hours, events=len(E), members_n=members_n, avg=avg, observed_for_s=0, bins=[], best={})
        first = c.execute("SELECT MIN(last_poll) FROM addrs WHERE last_poll>0").fetchone()[0]
        out["observed_for_s"] = (now - first) / 1000 if first else 0
        pts = sorted(E, key=lambda e: e["px"]); tot = sum(e["usd"] for e in pts)
        if tot > 0:
            acc = 0; q1 = pts[0]["px"]; q9 = pts[-1]["px"]
            for e in pts:
                acc += e["usd"]
                if acc >= tot * 0.01: q1 = e["px"]; break
            acc = 0
            for e in reversed(pts):
                acc += e["usd"]
                if acc >= tot * 0.01: q9 = e["px"]; break
            lo, hi = min(q1, mk) * 0.998, max(q9, mk) * 1.002
        else:
            lo, hi = mk * 0.97, mk * 1.03
        for a in avg.values():
            if a and abs(a - mk) / mk < 0.02: lo, hi = min(lo, a * 0.998), max(hi, a * 1.002)
        w = (hi - lo) / nrows; B = [dict(lo=lo + i * w, hi=lo + (i + 1) * w, px=lo + (i + .5) * w, cat={k: dict(usd=0.0, addrs=set()) for k in ("long_add", "long_red", "short_add", "short_red")}, ev=[]) for i in range(nrows)]
        for e in E:
            i = int((e["px"] - lo) / w)
            if 0 <= i < nrows:
                x = B[i]["cat"][f"{e['side']}_{e['kind']}"]; x["usd"] += e["usd"]; x["addrs"].add(e["addr"]); B[i]["ev"].append(e)
        for b in B:
            b["cat"] = {k: dict(usd=v["usd"], n=len(v["addrs"])) for k, v in b["cat"].items()}
            b["top"] = [dict(side=e["side"], kind=e["kind"], usd=e["usd"], px=e["px"], addr=e["addr"], rank=e["rank"]) for e in sorted(b.pop("ev"), key=lambda e: -e["usd"])[:4]]
        out["bins"] = B; out["lo"] = lo; out["hi"] = hi
        out["totals"] = {k: sum(b["cat"][k]["usd"] for b in B) for k in ("long_add", "long_red", "short_add", "short_red")}
        for k in out["totals"]:
            bb = max(B, key=lambda b: b["cat"][k]["usd"])
            if bb["cat"][k]["usd"] > 0: out["best"][k] = dict(lo=bb["lo"], hi=bb["hi"], usd=bb["cat"][k]["usd"], n=bb["cat"][k]["n"])
        return out
    return _memo(("fp2", coin, round(hours, 3), nrows, members_n), 20, run)
