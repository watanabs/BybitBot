"""Public spot-market discovery. Ranking is activity, never an entry signal."""
import re
import time

from bybit_bot import BotError, dec, number

# Candidate symbols only: no cached prices, rankings, or claim of current listing.
CANDIDATES = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT",
              "ADAUSDT", "LINKUSDT", "AVAXUSDT", "SUIUSDT", "PEPEUSDT", "BONKUSDT")
STABLE_BASES = {"USDT", "USDC", "USDE", "DAI", "TUSD", "FDUSD", "USD1",
                "PYUSD", "USDP", "USDD", "RLUSD", "EUR", "EURC", "EURI"}


def discover(api, limit=25):
    instruments = api.request("GET", "/v5/market/instruments-info", {"category": "spot"})
    tickers = api.request("GET", "/v5/market/tickers", {"category": "spot"})
    if (not isinstance(instruments, dict) or not isinstance(tickers, dict)
            or not isinstance(instruments.get("list"), list) or not isinstance(tickers.get("list"), list)):
        raise BotError("Unexpected spot-market list; try refreshing again")
    eligible = {}
    for row in instruments["list"]:
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol", "")
        if (isinstance(symbol, str) and re.fullmatch(r"[A-Z0-9]+USDT", symbol)
                and row.get("status") == "Trading" and row.get("quoteCoin") == "USDT"
                and row.get("baseCoin") == symbol[:-4] and row["baseCoin"] not in STABLE_BASES):
            eligible[symbol] = row
    markets = {}
    for row in tickers["list"]:
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol")
        if not isinstance(symbol, str):
            continue
        if symbol not in eligible:
            continue
        try:
            bid, ask = dec(row["bid1Price"]), dec(row["ask1Price"])
            turnover, change = dec(row["turnover24h"]), dec(row["price24hPcnt"])
            if not 0 < bid <= ask or turnover <= 0:
                continue
        except (BotError, KeyError, TypeError):
            continue
        markets[symbol] = {"symbol": symbol, "base": eligible[symbol]["baseCoin"],
                           "turnover_usdt": number(turnover), "change_percent": number(change * 100),
                           "spread_percent": number((ask - bid) / ask * 100)}
    ranked = sorted(markets.values(), key=lambda r: (-dec(r["turnover_usdt"]), r["symbol"]))[:limit]
    if not ranked:
        raise BotError("No active USDT spot pairs with usable quotes were returned")
    return {"pairs": ranked, "verified": True, "fetched_at": int(time.time()),
            "venue": "testnet" if api.mode == "testnet" else "mainnet",
            "ranking": "24-hour USDT turnover"}
