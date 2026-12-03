import sys, os, json
sys.path.insert(0, "/workspace/alert_dist_audit/stage"); sys.path.insert(1, "/workspace/hl-probe")
import alerts as A, compute, cryptoview
OUT = "/workspace/alert_dist_audit/samples"
cfg = A.load_cfg(); when = A.now_cst(); res = {}
c = compute.ro()
coins = [(x, "xyz") for x in cfg["watch"]["coins"]] + [(x, "crypto") for x in cfg["crypto"]["coins"]]
for coin, kind in coins:
    if kind == "xyz": conn = c; mv = compute.main_view(coin, 50)
    else:
        g = A.crypto_fresh(coin, cfg)
        if g: res[coin] = "stale:" + str(g); continue
        conn = cryptoview.ro(); mv = cryptoview.main_view(coin, 50)
    if "error" in mv: res[coin] = mv["error"]; continue
    pos = A.attach_reach(conn, coin, mv)
    info = A.liq_info(conn, coin, mv, cfg, pos)
    sc = A.short_coin(coin)
    if info["sides"]:
        p = A.render_liq(coin, mv, info, cfg["liq"], when, f"{OUT}/liq_{sc}.png"); res[coin] = ["liq", [s["reasons"] for s in info["sides"]], p]
    else:
        pk = A.digest_peaks(coin, 50) if kind == "xyz" else cryptoview.peaks(coin, 50)
        p = A.render_digest([(coin, mv, pk, A.fetch_walls(coin, mv))], when, f"{OUT}/digest_{sc}.png", 4); res[coin] = ["digest-block (no liq trigger)", p]
p = A.build_digest(cfg, when, f"{OUT}/digest_full.png"); res["_digest"] = p
print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
