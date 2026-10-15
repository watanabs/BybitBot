"""Public, read-only chart data independent of the trading engine."""
from collections import deque
import math
import threading
import time

from bybit_bot import BotError, Bybit

CHART_INTERVALS = {1, 30, 60, 180, 300, 900, 1800, 3600, 14400, 86400}


class ChartData:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples = {}
        self.cache = {}

    def fetch(self, mode, symbol, seconds):
        if mode not in {"paper", "live", "testnet"} or seconds not in CHART_INTERVALS:
            raise BotError("Unsupported chart view")
        venue = "testnet" if mode == "testnet" else "paper"
        key = (venue, symbol)
        with self.lock:
            api = Bybit(venue)  # No keys, private requests, streams, or orders.
            if seconds < 60:
                history = self.samples.setdefault(key, deque(maxlen=3600))
                if not history or time.time() - history[-1]["time"] / 1000 >= 1:
                    result = api.request("GET", "/v5/market/tickers", {"category": "spot", "symbol": symbol})
                    rows = result.get("list", [])
                    if len(rows) != 1 or rows[0].get("symbol") != symbol:
                        raise BotError("Chart quote does not match the selected pair")
                    close = float(rows[0]["lastPrice"])
                    if not math.isfinite(close) or close <= 0:
                        raise BotError("Invalid chart price")
                    history.append({"time": int(time.time() * 1000), "close": close})
                buckets = {}
                for point in history:
                    bucket = point["time"] // (seconds * 1000) * seconds * 1000
                    buckets[bucket] = {"time": bucket, "close": point["close"]}
                return {"points": list(buckets.values())[-120:], "observed_at": history[-1]["time"],
                        "kind": "samples", "quote": history[-1]["close"]}
            cache_key = (*key, seconds)
            cached = self.cache.get(cache_key)
            if cached and time.time() * 1000 - cached["observed_at"] < 5000:
                return cached
            rows = api.candles(symbol, "D" if seconds == 86400 else seconds // 60, 120)
            points = sorted(({"time": int(r[0]), "close": float(r[4])} for r in rows), key=lambda p: p["time"])
            if not points or any(not math.isfinite(p["close"]) or p["close"] <= 0 for p in points):
                raise BotError("Invalid chart candles")
            result = {"points": points, "observed_at": int(time.time() * 1000),
                      "kind": "candles", "quote": points[-1]["close"]}
            self.cache[cache_key] = result
            return result
