"""公开行情端点抓取（只读、无密钥、不下单）。每个函数返回 dict：
 ok, reason, endpoint, mid, best_bid, best_ask, exch_ts, bid_sources/ask_sources 等
抓不到就 ok=False + reason，绝不编造。"""
import json, math, time, urllib.request, urllib.error
import depthbins as D
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "lib"))
try:
    import hlrate as _HLR      # 2026-10-29: 跨进程共享 HL 限速器 (l2Book weight=2, rest 通道, proc=depth)
except Exception:              # 限速器不可用时不阻断采集(退回原行为)
    _HLR = None

UA = "quant-bot-fusion-depth/1.0 (read-only)"
HL_URL = "https://api.hyperliquid.xyz/info"
OKX_URL = "https://www.okx.com"
BINANCE_URL = "https://fapi.binance.com"
# Binance 现货官方公开行情域名（只读 market data；不是合约，不是绕过地区限制的路径）
BINANCE_SPOT_URL = "https://data-api.binance.vision"
HL_NS = (5, 4, 3, 2)

COINS = {
    # coin: (HL coin, OKX instId, Binance USD-M symbol, Binance SPOT symbol)
    # Binance SPOT 符号均于 2026-10-29 经 data-api.binance.vision exchangeInfo 核实 status=TRADING
    "xyz:GOLD": ("xyz:GOLD", "XAU-USDT-SWAP", "XAUUSDT", None),   # 现货无黄金
    "BTC": ("BTC", "BTC-USDT-SWAP", "BTCUSDT", "BTCUSDT"),
    "ETH": ("ETH", "ETH-USDT-SWAP", "ETHUSDT", "ETHUSDT"),
    "SOL": ("SOL", "SOL-USDT-SWAP", "SOLUSDT", None),             # 不在监测名单，不抓
    "HYPE": ("HYPE", "HYPE-USDT-SWAP", "HYPEUSDT", "HYPEUSDT"),  # OKX HYPE 永续已核实存在(ctVal=0.1)；Binance 合约符号未核实(本机被封)
    "ZEC": ("ZEC", "ZEC-USDT-SWAP", None, "ZECUSDT"),  # OKX ZEC 永续已核实(linear, ctVal=0.01, live 2026-10-27)
    # xyz 指数/商品：OKX/Binance 无可核实的同标的 -> None（仅 HL 单一来源，不做交叉核对）
    "xyz:SP500": ("xyz:SP500", None, None, None),
    "xyz:XYZ100": ("xyz:XYZ100", None, None, None),
    "xyz:CL": ("xyz:CL", None, None, None),
}


class FetchError(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _http(url, data=None, timeout=10):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise FetchError("http_%d" % e.code)
    except urllib.error.URLError as e:
        raise FetchError("net_error:%s" % type(e.reason).__name__)
    except (TimeoutError, OSError) as e:
        raise FetchError("net_error:%s" % type(e).__name__)
    except ValueError:
        raise FetchError("bad_json")


def _floats(lv, key_px="px", key_sz="sz"):
    return [(float(x[key_px]), float(x[key_sz])) for x in lv]


def check_book(bids, asks):
    if not bids or not asks:
        raise FetchError("empty_book_side")
    if bids[0][0] >= asks[0][0]:
        raise FetchError("crossed_book")


def fetch_hl(coin, http=_http):
    ep = "POST %s type=l2Book nSigFigs=%s" % (HL_URL, ",".join(map(str, HL_NS)))
    res = {"endpoint": ep, "symbol": coin}
    raw = {}
    for ns in HL_NS:
        body = {"type": "l2Book", "coin": coin, "nSigFigs": ns}
        if _HLR is not None and http is _http:
            try: _HLR.acquire(_HLR.weight_of(body), "depth", "rest", max_wait=15)
            except TimeoutError: raise FetchError("hl_rate_limiter_wait")
        try:
            j = http(HL_URL, json.dumps(body).encode())
        except FetchError as e:
            if e.reason == "http_429" and _HLR is not None and http is _http: _HLR.report_429("depth", "rest")
            raise
        if not j or "levels" not in j or len(j["levels"]) != 2:
            raise FetchError("unexpected_response")
        raw[ns] = j
        time.sleep(0.15)
    top = raw[HL_NS[0]]
    b0 = _floats(top["levels"][0]); a0 = _floats(top["levels"][1])
    check_book(b0, a0)
    mid = (b0[0][0] + a0[0][0]) / 2
    srcs = {"bid": [], "ask": []}
    for ns in HL_NS:
        for si, side in enumerate(("bid", "ask")):
            lv = _floats(raw[ns]["levels"][si])
            srcs[side].append(D.hl_segments(lv, side, mid, ns))
    res.update(mid=mid, best_bid=b0[0][0], best_ask=a0[0][0], exch_ts=int(top["time"]),
               srcs=srcs, usd_basis="size x bucket-center price (HL aggregated buckets, nSigFigs 5/4/3/2 stitched)",
               levels_note="HL l2Book returns 20 levels/side per nSigFigs")
    return res


_OKX_CT = {}


def okx_ctval(inst, http=_http):
    if inst in _OKX_CT:
        return _OKX_CT[inst]
    j = http("%s/api/v5/public/instruments?instType=SWAP&instId=%s" % (OKX_URL, inst))
    try:
        d = j["data"][0]
        if d["ctType"] != "linear":
            raise FetchError("okx_not_linear")
        v = float(d["ctVal"]) * float(d.get("ctMult") or 1)
    except (KeyError, IndexError, ValueError, TypeError):
        raise FetchError("okx_instrument_unavailable")
    _OKX_CT[inst] = v
    return v


def fetch_okx(inst, http=_http):
    ep = "GET %s/api/v5/market/books-full?instId=%s&sz=5000" % (OKX_URL, inst)
    ct = okx_ctval(inst, http)
    j = http("%s/api/v5/market/books-full?instId=%s&sz=5000" % (OKX_URL, inst), timeout=15)
    if j.get("code") != "0" or not j.get("data"):
        raise FetchError("okx_code_%s" % j.get("code"))
    d = j["data"][0]
    bids = [(float(x[0]), float(x[1])) for x in d["bids"]]
    asks = [(float(x[0]), float(x[1])) for x in d["asks"]]
    check_book(bids, asks)
    mid = (bids[0][0] + asks[0][0]) / 2
    srcs = {"bid": [D.book_segments(bids, "bid", mid, ct)], "ask": [D.book_segments(asks, "ask", mid, ct)]}
    return {"endpoint": ep, "symbol": inst, "mid": mid, "best_bid": bids[0][0], "best_ask": asks[0][0],
            "exch_ts": int(d["ts"]), "srcs": srcs,
            "usd_basis": "contracts x ctVal(%s) x price" % ct,
            "levels_note": "OKX books-full %d bid / %d ask levels" % (len(bids), len(asks))}


def fetch_binance(sym, http=_http):
    ep = "GET %s/fapi/v1/depth?symbol=%s&limit=1000" % (BINANCE_URL, sym)
    j = http("%s/fapi/v1/depth?symbol=%s&limit=1000" % (BINANCE_URL, sym))
    if "bids" not in j:
        raise FetchError("binance_unexpected")
    bids = [(float(p), float(q)) for p, q in j["bids"]]
    asks = [(float(p), float(q)) for p, q in j["asks"]]
    check_book(bids, asks)
    mid = (bids[0][0] + asks[0][0]) / 2
    srcs = {"bid": [D.book_segments(bids, "bid", mid)], "ask": [D.book_segments(asks, "ask", mid)]}
    return {"endpoint": ep, "symbol": sym, "mid": mid, "best_bid": bids[0][0], "best_ask": asks[0][0],
            "exch_ts": int(j.get("T") or j.get("E") or 0) or None, "srcs": srcs,
            "usd_basis": "qty(base) x price", "levels_note": "Binance depth limit=1000"}


# ---- Binance SPOT（data-api.binance.vision，官方公开现货行情）----
# depth 权重: limit<=100:5, <=500:25, <=1000:50, <=5000:250；IP 限额 REQUEST_WEIGHT 6000/分钟。
# 每 20s 一轮：BTC/ETH/ZEC 用 5000(250)，HYPE 1000 已覆盖 ±17%(50) -> 每轮 800，约 2400/分钟(40%)。
BINANCE_SPOT_LIMIT = {"BTCUSDT": 5000, "ETHUSDT": 5000, "ZECUSDT": 5000, "HYPEUSDT": 1000}
BINANCE_SPOT_DEFAULT_LIMIT = 1000
BINANCE_SPOT_WEIGHT_GUARD = 3600   # 响应头 x-mbx-used-weight-1m 超过 60% 限额就暂停本 venue，避免被封 IP
_SPOT_LAST_WEIGHT = {"w": None, "ts": 0.0}


def depth_weight(limit):
    return 5 if limit <= 100 else 25 if limit <= 500 else 50 if limit <= 1000 else 250


def _http_hdr(url, timeout=10):
    """GET，返回 (json, headers dict 小写键)。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raise FetchError("http_%d" % e.code)
    except urllib.error.URLError as e:
        raise FetchError("net_error:%s" % type(e.reason).__name__)
    except (TimeoutError, OSError) as e:
        raise FetchError("net_error:%s" % type(e).__name__)
    except ValueError:
        raise FetchError("bad_json")


def fetch_binance_spot(sym, http=_http_hdr):
    lim = BINANCE_SPOT_LIMIT.get(sym, BINANCE_SPOT_DEFAULT_LIMIT)
    w = _SPOT_LAST_WEIGHT
    if w["w"] is not None and w["w"] > BINANCE_SPOT_WEIGHT_GUARD and time.time() - w["ts"] < 60:
        raise FetchError("weight_guard_%d" % w["w"])
    url = "%s/api/v3/depth?symbol=%s&limit=%d" % (BINANCE_SPOT_URL, sym, lim)
    j, hdr = http(url, timeout=15)
    try:
        used = int(hdr.get("x-mbx-used-weight-1m")) if hdr.get("x-mbx-used-weight-1m") is not None else None
    except ValueError:
        used = None
    w["w"], w["ts"] = used, time.time()
    if not isinstance(j, dict) or "bids" not in j or "asks" not in j:
        raise FetchError("binance_spot_unexpected")
    bids = [(float(p), float(q)) for p, q in j["bids"]]
    asks = [(float(p), float(q)) for p, q in j["asks"]]
    check_book(bids, asks)
    mid = (bids[0][0] + asks[0][0]) / 2
    srcs = {"bid": [D.book_segments(bids, "bid", mid)], "ask": [D.book_segments(asks, "ask", mid)]}
    return {"endpoint": "GET " + url, "symbol": sym, "mid": mid, "best_bid": bids[0][0], "best_ask": asks[0][0],
            # 现货 /api/v3/depth 不返回盘口时间戳：exch_ts 如实留空，新鲜度按本地抓取耗时判断（见 ts_basis）
            "exch_ts": None, "no_exch_ts": True, "srcs": srcs,
            "usd_basis": "qty(base) x price (USDT quote, SPOT order book)",
            "levels_note": "Binance SPOT depth limit=%d: %d bid / %d ask levels" % (lim, len(bids), len(asks)),
            "extra": {"market_type": "spot", "last_update_id": j.get("lastUpdateId"),
                      "request_weight": depth_weight(lim), "used_weight_1m": used,
                      "ts_basis": "fetch_ts (Binance spot depth has no book timestamp; stale = fetch took >45s)"}}


VENUES = {"hyperliquid": (fetch_hl, 0), "okx": (fetch_okx, 1), "binance": (fetch_binance, 2),
          "binance_spot": (fetch_binance_spot, 3)}
