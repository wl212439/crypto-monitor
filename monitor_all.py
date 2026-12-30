#!/usr/bin/env python3
import asyncio, json, os, time, urllib.request
from collections import defaultdict, deque
from datetime import datetime

CONFIG = {
    "POLL_INTERVAL": 45,
    "MIN_VOLUME_USD": 3_000_000,
    "TOP_N": 20,
    "OBI_THRESHOLD": 0.12,
    "OBI_HISTORY": 8,
    "LOW_TURNOVER_PCTL": 0.40,
    "LOW_TURNOVER_ABS": 1.5,
    "SMALL_PRICE_MOVE_24H": 10.0,
    "ONCHAIN_MIN_USD": 100_000,
    "DEPTH_SHORTLIST": 15,
}
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "").strip()

WALLET_WATCHLIST = [
    {"chain": "ethereum", "chain_id": 1, "role": "cex_hot", "label": "Binance Hot 14", "address": "0x28C6c06298d514Db089934071355E5743bf21d60"},
    {"chain": "ethereum", "chain_id": 1, "role": "cex_hot", "label": "OKX Hot", "address": "0x6cC5F688a315f3dC28A7781717a9A798a59fDA7b"},
    {"chain": "ethereum", "chain_id": 1, "role": "cex_hot", "label": "Bybit Hot", "address": "0xf89d7b9c864f589bbF53a82105107622B35EaA40"},
    {"chain": "bsc", "chain_id": 56, "role": "cex_hot", "label": "Binance BSC Hot", "address": "0x8894E0a0c962CB723c1976a4421c95949bE2D4E3"},
]
CEX_ADDRESSES = {w["address"].lower() for w in WALLET_WATCHLIST if w.get("role") == "cex_hot"}
STATE = {"obi": defaultdict(lambda: deque(maxlen=CONFIG["OBI_HISTORY"])), "seen_tx": set()}
SIGNAL_LOG = os.path.expanduser("~/crypto_monitor/signals.jsonl")

def f(x, default=0.0):
    try:
        return default if x is None or x == "" else float(x)
    except Exception:
        return default

def base_of(s):
    s = s.upper()
    for sep in ("-USDT-SWAP", "-USDT", "USDT"):
        if sep in s:
            return s.replace(sep, "").strip("-_")
    return s

async def fetch_json(url, retries=2, timeout=12):
    def req():
        r = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    last = None
    for i in range(retries + 1):
        try:
            return await asyncio.to_thread(req)
        except Exception as e:
            last = e
            await asyncio.sleep(1.5 * (i + 1))
    raise last

async def fetch_binance():
    data = await fetch_json("https://fapi.binance.com/fapi/v1/ticker/24hr")
    rows = [t for t in data if t.get("symbol", "").endswith("USDT") and f(t.get("quoteVolume")) >= CONFIG["MIN_VOLUME_USD"]]
    rows.sort(key=lambda x: f(x.get("quoteVolume")), reverse=True)
    out = []
    for t in rows[:CONFIG["TOP_N"]]:
        vol = f(t.get("quoteVolume"))
        last = f(t.get("lastPrice"))
        try:
            oi = await fetch_json(f"https://fapi.binance.com/fapi/v1/openInterest?symbol={t['symbol']}")
            oi_usd = f(oi.get("openInterest")) * last
        except Exception:
            oi_usd = 0.0
        out.append({"exchange":"binance","raw_symbol":t["symbol"],"base":base_of(t["symbol"]),"price":last,"change_24h":f(t.get("priceChangePercent")),"vol_usd":vol,"oi_usd":oi_usd,"turnover_ratio":(vol/oi_usd if oi_usd>0 else 999)})
    return out

async def fetch_okx():
    data = await fetch_json("https://www.okx.com/api/v5/market/tickers?instType=SWAP")
    rows = []
    for t in data.get("data", []):
        if not t.get("instId", "").endswith("-USDT-SWAP"):
            continue
        last = f(t.get("last"))
        vol = f(t.get("volCcy24h")) * last
        if vol >= CONFIG["MIN_VOLUME_USD"]:
            rows.append((t, vol, last))
    rows.sort(key=lambda x: x[1], reverse=True)
    out = []
    for t, vol, last in rows[:CONFIG["TOP_N"]]:
        try:
            oi_data = await fetch_json(f"https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId={t['instId']}")
            arr = oi_data.get("data") or []
            oi_usd = f(arr[0].get("oiUsd")) if arr else 0.0
        except Exception:
            oi_usd = 0.0
        op = f(t.get("open24h"))
        chg = ((last - op) / op * 100) if op > 0 else 0.0
        out.append({"exchange":"okx","raw_symbol":t["instId"],"base":base_of(t["instId"]),"price":last,"change_24h":chg,"vol_usd":vol,"oi_usd":oi_usd,"turnover_ratio":(vol/oi_usd if oi_usd>0 else 999)})
    return out

async def fetch_bybit():
    data = await fetch_json("https://api.bybit.com/v5/market/tickers?category=linear")
    rows = []
    for t in (data.get("result") or {}).get("list", []):
        if not t.get("symbol", "").endswith("USDT"):
            continue
        vol = f(t.get("turnover24h"))
        if vol >= CONFIG["MIN_VOLUME_USD"]:
            oi = f(t.get("openInterestValue"))
            rows.append({"exchange":"bybit","raw_symbol":t["symbol"],"base":base_of(t["symbol"]),"price":f(t.get("lastPrice")),"change_24h":f(t.get("price24hPcnt"))*100,"vol_usd":vol,"oi_usd":oi,"turnover_ratio":(vol/oi if oi>0 else 999)})
    rows.sort(key=lambda x: x["vol_usd"], reverse=True)
    return rows[:CONFIG["TOP_N"]]

async def fetch_obi(a):
    ex, raw = a["exchange"], a["raw_symbol"]
    try:
        if ex == "binance":
            d = await fetch_json(f"https://fapi.binance.com/fapi/v1/depth?symbol={raw}&limit=20")
            bids, asks = d.get("bids", []), d.get("asks", [])
        elif ex == "okx":
            d = await fetch_json(f"https://www.okx.com/api/v5/market/books?instId={raw}&sz=20")
            arr = d.get("data") or []
            bids, asks = (arr[0].get("bids", []), arr[0].get("asks", [])) if arr else ([], [])
        else:
            d = await fetch_json(f"https://api.bybit.com/v5/market/orderbook?category=linear&symbol={raw}&limit=20")
            r = d.get("result") or {}
            bids, asks = r.get("b", []), r.get("a", [])
        bv = sum(f(x[1]) for x in bids[:10])
        av = sum(f(x[1]) for x in asks[:10])
        return (bv - av) / (bv + av) if (bv + av) > 0 else None
    except Exception:
        return None

async def poll_etherscan(price_map):
    if not ETHERSCAN_API_KEY:
        return []
    events = []
    for w in WALLET_WATCHLIST:
        url = f"https://api.etherscan.io/v2/api?chainid={w['chain_id']}&module=account&action=tokentx&address={w['address']}&page=1&offset=5&sort=desc&apikey={ETHERSCAN_API_KEY}"
        try:
            d = await fetch_json(url, retries=1)
        except Exception:
            continue
        if str(d.get("status")) != "1":
            continue
        for tx in d.get("result") or []:
            h = tx.get("hash")
            if not h or h in STATE["seen_tx"]:
                continue
            STATE["seen_tx"].add(h)
            sym = (tx.get("tokenSymbol") or "").upper()
            dec = int(f(tx.get("tokenDecimal"), 18))
            amt = f(tx.get("value")) / (10 ** dec)
            if sym in ("USDT", "USDC", "DAI", "BUSD"):
                usd = amt
            elif sym in price_map:
                usd = amt * price_map[sym]
            else:
                continue
            if usd < CONFIG["ONCHAIN_MIN_USD"]:
                continue
            events.append({"time": datetime.now().strftime("%H:%M:%S"), "chain": w["chain"], "wallet_label": w["label"], "symbol": sym, "amount": round(amt, 4), "usd_est": round(usd, 2), "tx": h[:10]})
    return events

def save(obj):
    with open(SIGNAL_LOG, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(obj, ensure_ascii=False) + "\n")

async def run_cycle():
    res = await asyncio.gather(fetch_binance(), fetch_okx(), fetch_bybit(), return_exceptions=True)
    assets = [a for r in res if isinstance(r, list) for a in r]
    if not assets:
        print("[警告] 未获取到交易所数据，请检查网络/代理")
        return
    price_map = {a["base"].upper(): a["price"] for a in assets if a["price"] > 0}
    price_map.update({"USDT": 1.0, "USDC": 1.0})

    onchain = await poll_etherscan(price_map)
    hits = defaultdict(int)
    for ev in onchain:
        hits[ev["symbol"]] += 1
        print(f"[链上] {ev['time']} {ev['wallet_label']} {ev['amount']} {ev['symbol']} (≈${ev['usd_est']:,.0f})")
        save({"type": "onchain", **ev})

    ratios = sorted(a["turnover_ratio"] for a in assets if 0 < a["turnover_ratio"] < 999)
    if not ratios:
        return
    cutoff = ratios[int(len(ratios) * CONFIG["LOW_TURNOVER_PCTL"])]
    limit = min(CONFIG["LOW_TURNOVER_ABS"], max(cutoff, ratios[0]))

    cands = [a for a in assets if a["oi_usd"] > 0 and a["turnover_ratio"] <= limit and abs(a["change_24h"]) <= CONFIG["SMALL_PRICE_MOVE_24H"]]
    cands.sort(key=lambda x: (x["turnover_ratio"], -x["oi_usd"]))

    for a in cands[:CONFIG["DEPTH_SHORTLIST"]]:
        obi = await fetch_obi(a)
        if obi is None:
            continue
        k = f"{a['exchange']}:{a['raw_symbol']}"
        STATE["obi"][k].append(obi)
        hist = list(STATE["obi"][k])
        cross = 0
        prev = 0
        for v in hist:
            s = 1 if v >= CONFIG["OBI_THRESHOLD"] else (-1 if v <= -CONFIG["OBI_THRESHOLD"] else 0)
            if s != 0 and prev != 0 and s != prev:
                cross += 1
            if s != 0:
                prev = s
        persist = sum(1 for v in hist[-3:] if v >= CONFIG["OBI_THRESHOLD"]) >= 2
        if cross >= 1 or persist:
            msg = f"[异动] {a['base']} ({a['exchange']}) 换手={a['turnover_ratio']:.2f} OBI={obi:+.2f} 穿越={cross} 链上={hits.get(a['base'],0)} 涨跌={a['change_24h']:+.2f}%"
            print(msg)
            save({"type": "exchange", "time": datetime.now().strftime("%H:%M:%S"), "base": a["base"], "exchange": a["exchange"], "turnover_ratio": round(a["turnover_ratio"], 3), "obi": round(obi, 3), "crossings": cross, "onchain_hits": hits.get(a["base"], 0)})

async def main():
    print("监控启动，每轮间隔", CONFIG["POLL_INTERVAL"], "秒")
    while True:
        try:
            await run_cycle()
        except Exception as e:
            print("本轮异常:", e)
        await asyncio.sleep(CONFIG["POLL_INTERVAL"])

if __name__ == "__main__":
    asyncio.run(main())
