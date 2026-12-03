"""Descriptive only: bid/ask USD depth within +-0.5% (bin k=1) from LIVE HL depth jsonl, 5-min buckets (CST)."""
import json, sys, datetime as dt, numpy as np
def load(coin):
    rows = [json.loads(l) for l in open(f"/workspace/shared/depth/{coin}.jsonl")]
    return [r for r in rows if r.get("ok") and not r.get("stale")]
def val(b):  # bin dict: exact usd, else midpoint of [lo,hi] bounds
    if b.get("usd") is not None: return b["usd"], b["usd"], b["usd"]
    return (b["lo"] + b["hi"]) / 2, b["lo"], b["hi"]
def imb(r):
    b, a = val(r["bid"][0]), val(r["ask"][0])
    mid_i = (b[0] - a[0]) / (b[0] + a[0])
    lo_i = (b[1] - a[2]) / (b[1] + a[2]); hi_i = (b[2] - a[1]) / (b[2] + a[1])
    return mid_i, lo_i, hi_i, b[0], a[0]
f = lambda ms: dt.datetime.fromtimestamp(ms / 1000).strftime("%H:%M")
if __name__ == "__main__":
    h0 = int(sys.argv[1]) if len(sys.argv) > 1 else 17
    for coin in ("BTC", "ETH", "xyz_GOLD"):
        rows = load(coin); buckets = {}
        for r in rows:
            k = (r["ts"] // 1000 // 300) * 300
            buckets.setdefault(k, []).append((r["mid"],) + imb(r))
        print(coin, "rows", len(rows))
        print("bucket  n  mid  imb_median(bounds-mid)  [lo..hi]  bid$M ask$M")
        for k in sorted(buckets):
            if dt.datetime.fromtimestamp(k).hour < h0: continue
            a = np.array(buckets[k])
            print(f"{f(k*1000)} {len(a):3d} {np.median(a[:,0]):10.2f} {np.median(a[:,1]):+.3f} [{np.median(a[:,2]):+.3f}..{np.median(a[:,3]):+.3f}] {np.median(a[:,4])/1e6:.1f} {np.median(a[:,5])/1e6:.1f}")
