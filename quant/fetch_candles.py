"""Fetch real 1m candles (OKX public, Hyperliquid public) -> data/*.csv. Read-only, no keys. One-shot script."""
import csv, json, sys, time, urllib.request, os
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DAYS = 31
OKX = {"BTC": "BTC-USDT-SWAP", "ETH": "ETH-USDT-SWAP", "SOL": "SOL-USDT-SWAP",
       "HYPE": "HYPE-USDT-SWAP", "GOLD": "XAU-USDT-SWAP", "ZEC": "ZEC-USDT-SWAP"}
HL = {"BTC": "BTC", "ETH": "ETH", "SOL": "SOL", "HYPE": "HYPE", "GOLD": "xyz:GOLD", "ZEC": "ZEC", "SP500": "xyz:SP500", "XYZ100": "xyz:XYZ100", "CL": "xyz:CL"}

def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "quant-fusion/1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def okx(coin, end_ms, start_ms):
    rows = {}; after = end_ms
    while after > start_ms:
        err = None
        for attempt in range(6):
            try:
                d = get(f"https://www.okx.com/api/v5/market/history-candles?instId={OKX[coin]}&bar=1m&limit=100&after={after}")
                if d.get("code") != "0": raise RuntimeError(d)
                break
            except Exception as e:
                time.sleep(1 + attempt); err = e
        else:
            raise err
        data = d["data"]
        if not data: break
        for r in data:
            if r[8] == "1":
                rows[int(r[0])] = (r[1], r[2], r[3], r[4], r[5])
        after = int(data[-1][0])
        time.sleep(0.12)
    return rows

def hl(coin, end_ms, start_ms, iv="1m", step=1):
    rows = {}; s = start_ms
    while s < end_ms:
        e = min(s + 4000 * 60000 * step, end_ms)
        d = get("https://api.hyperliquid.xyz/info", json.dumps({"type": "candleSnapshot", "req": {"coin": HL[coin], "interval": iv, "startTime": s, "endTime": e}}).encode())
        for c in d:
            rows[int(c["t"])] = (c["o"], c["h"], c["l"], c["c"], c["v"])
        s = e + 1; time.sleep(0.3)
    return rows

def save(name, rows):
    with open(os.path.join(DATA, name), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["ts_ms", "open", "high", "low", "close", "vol"])
        for t in sorted(rows): w.writerow((t,) + rows[t])

if __name__ == "__main__":
    src = sys.argv[1]; coins = sys.argv[2:] or list(OKX)
    iv = os.environ.get("IV", "1m"); step = int(iv[:-1])
    end = int(time.time() * 1000) // 60000 * 60000
    start = end - DAYS * 86400 * 1000
    for c in coins:
        rows = okx(c, end, start) if src == "okx" else hl(c, end, start, iv, step)
        save(f"{src}_{c}_{iv}.csv", rows)
        print(src, c, len(rows), min(rows), max(rows), flush=True)
