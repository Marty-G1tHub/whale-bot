"""Backtest of the FROZEN option-A profiles (pm.chosen_crypto_params / chosen_xyz_params). Prints only, no network.
OKX 1m 30d (crypto + GOLD, the calibration sample) and HL 1m (~3d, all 8 live coins incl. uncalibrated SP500/XYZ100/CL)."""
import datetime as dt
import price_move as pm, price_move_backtest as B
CR = ["BTC", "ETH", "HYPE", "ZEC"]; XYZ = ["GOLD", "SP500", "XYZ100", "CL"]
T0 = int(dt.datetime(2026, 10, 27, 0, 0, tzinfo=B.CST).timestamp() * 1000)

def bt(src, xyz, start_i=1470):
    ts, close = B.load(src, CR + xyz)
    days = (len(ts) - start_i) / 1440
    ac = pm.run(ts, {c: close[c] for c in CR}, pm.chosen_crypto_params(), start_i=start_i)
    ax = []
    for c in xyz:  # one instrument per call (no sync path for xyz)
        ax += pm.run(ts, {c: close[c]}, pm.chosen_xyz_params(), start_i=start_i)
    pu = sorted(pm.merge_pushes(ac) + pm.merge_pushes(ax), key=lambda x: x["ts"])
    d = pm.cap_binding(pu, 2)
    al = ac + ax
    per = {c: round(sum(1 for x in pu if c in x["coins"]) / days, 2) for c in CR + xyz}
    print(f"[{src}] {B.fmt(ts[start_i])} -> {B.fmt(ts[-1])} CST, eval days {days:.2f}")
    print(f"  pushes/day {len(pu)/days:.2f} (crypto {sum(1 for x in pu if x['group']=='crypto')/days:.2f}, "
          f"xyz {sum(1 for x in pu if x['group']=='xyz')/days:.2f}); cap(2/h) drops/day {d/days:.2f} ({100*d/max(1,len(pu)):.1f}%)")
    print(f"  strong/day {sum(a['tier']=='strong' for a in al)/days:.2f}, esc/day {sum(a['escalation'] for a in al)/days:.2f}, "
          f"watch/day {sum(a['tier']=='watch' for a in al)/days:.2f}")
    print("  pushes/day by coin (a merged crypto push counts for each coin in it):", per)
    # xyz 重开保护（18:00 ET 周日–周四 +120 分钟）：检测/冷却照常，被保护的 xyz 告警不推送
    axg = [a for a in ax if not pm.is_guarded(a["coin"], a["ts"])]
    pug = sorted(pm.merge_pushes(ac) + pm.merge_pushes(axg), key=lambda x: x["ts"])
    dg = pm.cap_binding(pug, 2)
    xb = [x for x in pu if x["group"] == "xyz"]; xa = [x for x in pug if x["group"] == "xyz"]
    print(f"  reopen guard: xyz pushes {len(xb)} -> {len(xa)} ({len(xb)/days:.2f} -> {len(xa)/days:.2f}/day); "
          f"total {len(pu)/days:.2f} -> {len(pug)/days:.2f}/day; cap drops/day {d/days:.2f} -> {dg/days:.2f}; "
          f"guarded xyz alerts: strong {sum(1 for a in ax if a['tier']=='strong' and pm.is_guarded(a['coin'], a['ts']))}, "
          f"watch {sum(1 for a in ax if a['tier']=='watch' and pm.is_guarded(a['coin'], a['ts']))}")
    for c in xyz:
        print(f"    {c}: {sum(1 for x in xb if c in x['coins'])} -> {sum(1 for x in xa if c in x['coins'])}")
    GS = int(dt.datetime(2026, 10, 26, 0, 0, tzinfo=B.CST).timestamp() * 1000); GE = GS + 86400000
    for x in xb:
        if GS <= x["ts"] < GE:
            print("    10-26 xyz push", B.fmt(x["ts"]), sorted(x["coins"]), "GUARDED" if pm.is_guarded(sorted(x["coins"])[0], x["ts"]) else "pushed")
    print("  pushes since 10-27 00:00 CST:", [(B.fmt(x['ts'])[6:], sorted(x['coins'])) for x in pu if x['ts'] >= T0])
    for a in al:
        if a["tier"] == "strong" and a["ts"] >= T0:
            print("    strong", B.fmt(a["ts"]), a["coin"], a["direction"], "w%d" % a["window_min"], "z", a["z"], "%+.1fbps" % a["move_bps"],
                  "esc" if a["escalation"] else "", "sync" if a["via_sync"] else "")

if __name__ == "__main__":
    print("profile", pm.FROZEN_PROFILE, "frozen", pm.FROZEN_ON)
    bt("okx", ["GOLD"])
    bt("hl", XYZ)
