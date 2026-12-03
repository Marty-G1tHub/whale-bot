#!/usr/bin/env python3
"""Binance USD-M 合约历史归档下载器（只用官方历史数据站 https://data.binance.vision；只读、无密钥）。

数据集：
  klines 1m   data/futures/um/daily/klines/<SYM>/1m/<SYM>-1m-<YYYY-MM-DD>.zip
  metrics     data/futures/um/daily/metrics/<SYM>/<SYM>-metrics-<YYYY-MM-DD>.zip   (OI / 多空比，5 分钟)
  fundingRate data/futures/um/monthly/fundingRate/<SYM>/<SYM>-fundingRate-<YYYY-MM>.zip （只有月度归档）
每个 zip 都校验同名 .CHECKSUM（sha256）；校验失败的文件删除、不保留。404 = 该日/月尚未发布或不存在，如实记入 manifest。
输出：/workspace/whale-bot/quant/data/binance_hist/<dataset>/<SYM>/... 解压后的 CSV + manifest.json
"""
import argparse, datetime as dt, hashlib, io, json, os, sys, time, urllib.request, urllib.error, zipfile

BASE = "https://data.binance.vision/data/futures/um"
UA = "quant-bot-fusion-hist/1.0 (read-only)"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "binance_hist")
SYMBOLS = ["BTCUSDT", "ETHUSDT", "ZECUSDT", "HYPEUSDT"]


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200, r.read()
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return "net_error:%s" % type(e).__name__, None


def fetch_one(rel, dest_dir):
    """rel: 相对 BASE 的路径（.zip）。返回 dict(status, ...)。已存在且校验过的直接跳过。"""
    name = os.path.basename(rel)
    csv_name = name[:-4] + ".csv"
    csv_path = os.path.join(dest_dir, csv_name)
    ok_marker = csv_path + ".sha256ok"
    if os.path.exists(csv_path) and os.path.exists(ok_marker):
        return {"file": name, "status": "cached", "csv": csv_path}
    code, data = get("%s/%s" % (BASE, rel))
    if code != 200:
        return {"file": name, "status": "missing" if code == 404 else "error", "http": code}
    c2, chk = None, None
    for _ in range(3):
        c2, chk = get("%s/%s.CHECKSUM" % (BASE, rel))
        if c2 == 200:
            break
        time.sleep(1)
    if c2 != 200:
        return {"file": name, "status": "checksum_unavailable", "http": c2}
    want = chk.decode().split()[0].strip().lower()
    got = hashlib.sha256(data).hexdigest()
    if want != got:
        return {"file": name, "status": "checksum_mismatch", "want": want, "got": got}
    os.makedirs(dest_dir, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = z.namelist()
        if len(members) != 1:
            return {"file": name, "status": "unexpected_zip", "members": members}
        body = z.read(members[0])
    tmp = csv_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, csv_path)
    with open(ok_marker, "w") as f:
        f.write(got + "\n")
    return {"file": name, "status": "ok", "csv": csv_path, "sha256": got, "bytes": len(body)}


def months_between(d0, d1):
    out, y, m = [], d0.year, d0.month
    while (y, m) <= (d1.year, d1.month):
        out.append("%04d-%02d" % (y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    today = dt.datetime.now(dt.timezone.utc).date()     # 归档按 UTC 日
    days = [today - dt.timedelta(days=i) for i in range(a.days, 0, -1)]   # 不含今天（UTC 当天尚未归档）
    manifest = {"generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "source": BASE, "window_utc": [str(days[0]), str(days[-1])], "symbols": {}}
    for sym in a.symbols.split(","):
        ms = {}
        for ds, sub in (("klines_1m", "daily/klines/{s}/1m/{s}-1m-{d}.zip"), ("metrics", "daily/metrics/{s}/{s}-metrics-{d}.zip")):
            res = [dict(fetch_one(sub.format(s=sym, d=d), os.path.join(a.out, ds, sym)), date=str(d)) for d in days]
            ms[ds] = res
        ms["fundingRate_monthly"] = [dict(fetch_one("monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip".format(s=sym, m=m),
                                                    os.path.join(a.out, "fundingRate", sym)), month=m)
                                     for m in months_between(days[0], days[-1])]
        summ = {}
        for ds, res in ms.items():
            good = [r for r in res if r["status"] in ("ok", "cached")]
            key = "month" if ds.startswith("funding") else "date"
            summ[ds] = {"n_ok": len(good), "n_requested": len(res),
                        "first": good[0][key] if good else None, "latest": good[-1][key] if good else None,
                        "not_available": [r[key] for r in res if r["status"] == "missing"],
                        "errors": [{key: r[key], "status": r["status"], "http": r.get("http")} for r in res
                                   if r["status"] not in ("ok", "cached", "missing")]}
        manifest["symbols"][sym] = {"summary": summ, "files": ms}
        print(sym, json.dumps(summ, ensure_ascii=False))
    os.makedirs(a.out, exist_ok=True)
    tmp = os.path.join(a.out, "manifest.json.tmp")
    with open(tmp, "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(a.out, "manifest.json"))


if __name__ == "__main__":
    main()
