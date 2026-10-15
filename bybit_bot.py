#!/usr/bin/env python3
"""Bybit V5 spot-only EMA bot. Optional public WebSocket market data."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import socket
import ssl
import sqlite3
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import uuid

ROOT = Path(__file__).resolve().parent
D = Decimal
LOG = logging.getLogger("bybitbot")
TERMINAL = {"Filled", "Cancelled", "Rejected", "PartiallyFilledCanceled", "Deactivated"}


class BotError(Exception):
    pass


def dec(value):
    try:
        result = D(str(value))
    except InvalidOperation:
        raise BotError("Invalid decimal value") from None
    if not result.is_finite():
        raise BotError("Non-finite number")
    return result


def floor_step(value, step):
    return (dec(value) / dec(step)).to_integral_value(rounding=ROUND_DOWN) * dec(step)


def number(value):
    return format(dec(value), "f")


def load_env(path):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key):
            raise BotError("Invalid .env line")
        os.environ.setdefault(key, value.strip().strip("\"'"))


def load_config(path):
    c = json.loads(path.read_text())
    if not isinstance(c["symbol"], str) or not re.fullmatch(r"[A-Z0-9]+USDT", c["symbol"]):
        raise BotError("This version supports USDT spot pairs only")
    for key in ("interval_minutes", "fast_ema", "slow_ema", "poll_seconds", "max_daily_entries", "cooldown_seconds", "max_hold_candles"):
        if type(c[key]) is not int:
            raise BotError(f"{key} must be an integer")
    if c["interval_minutes"] not in (1, 3, 5, 15, 30, 60, 120, 240, 360, 720):
        raise BotError("Unsupported candle interval")
    if not 2 <= c["fast_ema"] < c["slow_ema"] <= 100:
        raise BotError("EMA periods must satisfy 2 <= fast < slow <= 100")
    if not 2 <= c["poll_seconds"] <= 60:
        raise BotError("poll_seconds must be 2..60")
    for key in ("budget_usdt", "max_order_usdt"):
        c[key] = dec(c[key])
        if c[key] <= 0:
            raise BotError(f"{key} must be positive")
    for key in ("max_exposure_fraction", "risk_fraction", "stop_loss_fraction",
                "take_profit_fraction", "daily_loss_fraction", "fee_reserve_fraction",
                "max_spread_fraction", "max_drawdown_fraction"):
        c[key] = dec(c[key])
        if not 0 < c[key] < 1:
            raise BotError(f"{key} must be between 0 and 1")
    c["slippage_percent"] = dec(c["slippage_percent"])
    if not D("0.01") <= c["slippage_percent"] <= D("1"):
        raise BotError("slippage_percent must be 0.01..1")
    if c["slippage_percent"] != c["slippage_percent"].quantize(D("0.01")):
        raise BotError("slippage_percent requires at most two decimals")
    if not 1 <= c["max_daily_entries"] <= 100 or not 0 <= c["cooldown_seconds"] <= 86400:
        raise BotError("Invalid daily entries or cooldown")
    if not 1 <= c["max_hold_candles"] <= 500:
        raise BotError("max_hold_candles must be 1..500")
    if type(c["model_filter"]) is not bool or not isinstance(c["model_path"], str):
        raise BotError("Invalid model settings")
    return c


def ema(values, period):
    alpha = D(2) / D(period + 1)
    out = [dec(values[0])]
    for value in values[1:]:
        out.append(alpha * dec(value) + (1 - alpha) * out[-1])
    return out


def closed_signal(rows, now_ms, interval, fast, slow):
    if any(len(r) < 6 or any(dec(v) <= 0 for v in r[1:5]) for r in rows):
        raise BotError("Invalid candle prices")
    duration = interval * 60_000
    bars = sorted((r for r in rows if int(r[0]) + duration <= now_ms - 1000),
                  key=lambda r: int(r[0]))
    if len(bars) < slow * 5:
        raise BotError("Insufficient closed candles for EMA warm-up")
    recent = bars[-slow * 5:]
    if any(int(b[0]) - int(a[0]) != duration for a, b in zip(recent, recent[1:])):
        raise BotError("Candle history contains gaps")
    if now_ms - (int(bars[-1][0]) + duration) > duration + 5000:
        raise BotError("Candle history is stale")
    closes = [dec(r[4]) for r in bars]
    f, s = ema(closes, fast), ema(closes, slow)
    signal = "BUY" if f[-2] <= s[-2] and f[-1] > s[-1] else (
        "SELL" if f[-2] >= s[-2] and f[-1] < s[-1] else "HOLD")
    return int(bars[-1][0]), signal, f[-1], s[-1]


class Bybit:
    def __init__(self, mode, key="", secret=""):
        self.mode, self.key, self.secret = mode, key, secret
        self.base = "https://api-testnet.bybit.com" if mode == "testnet" else "https://api.bybit.com"
        self.offset = 0
        self.stream = None
        self.quote_source = "rest"
        self._quoted_at = 0
        self._quote_generation = 0
        self._history_fetch = 0.0

    @contextmanager
    def stream_session(self, c):
        if os.getenv("BYBIT_USE_WEBSOCKET", "NO") != "YES":
            yield
            return
        from bybit_stream import SpotStream
        self.stream = SpotStream(self.mode, c["symbol"], c["interval_minutes"], c["slow_ema"] * 8,
                                 exchange_now=lambda: int(time.time() * 1000) + self.offset)
        try:
            try:
                self.stream.start()
            except ValueError as exc:
                raise BotError(str(exc)) from None
            yield
        finally:
            self.stream.close()
            self.stream = None

    def market_status(self):
        if not self.stream:
            return {"transport": "rest", "source": "rest", "entries_ready": True}
        status = self.stream.snapshot()
        status.pop("quote")
        status.update(transport="websocket", source=self.quote_source,
                      entries_ready=status["fresh"] and status["history_ready"])
        return status

    def allow_entry(self):
        if not self.stream:
            return True
        status = self.stream.snapshot()
        return status["fresh"] and status["history_ready"] and self.quote_source == "websocket"

    def assert_quote_fresh(self, bid, ask):
        if self.stream and self.quote_source == "websocket":
            status = self.stream.snapshot()
            if (not status["fresh"] or status["generation"] != self._quote_generation or
                    int(time.time() * 1000) + self.offset - self._quoted_at > self.stream.MAX_AGE * 1000):
                raise BotError("WebSocket price became stale during processing; order deferred")

    def check_stream(self, c):
        if not self.stream:
            return
        deadline = time.monotonic() + 15
        while not self.stream.snapshot()["fresh"]:
            if time.monotonic() >= deadline:
                raise BotError(self.stream.snapshot()["error"] or "No fresh WebSocket quote within 15 seconds; check network and stream access")
            time.sleep(0.1)
        self.quote(c["symbol"])
        self.candles(c["symbol"], c["interval_minutes"], c["slow_ema"] * 8)
        if not self.allow_entry():
            raise BotError("WebSocket history or quote is not ready")
        LOG.info("WebSocket connected; fresh bid/ask and REST-seeded candle history ready")

    def request(self, method, path, params=None, private=False):
        params = params or {}
        text = urlencode(sorted(params.items())) if method == "GET" else json.dumps(params, separators=(",", ":"))
        url = self.base + path + (("?" + text) if method == "GET" and text else "")
        data = text.encode() if method == "POST" else None
        headers = {"Content-Type": "application/json", "User-Agent": "BybitBot/1.0"}
        if private:
            if not self.key or not self.secret:
                raise BotError("Missing API credentials in local .env")
            stamp = str(int(time.time() * 1000) + self.offset)
            signature = hmac.new(self.secret.encode(), (stamp + self.key + "5000" + text).encode(), hashlib.sha256).hexdigest()
            headers.update({"X-BAPI-API-KEY": self.key, "X-BAPI-TIMESTAMP": stamp,
                            "X-BAPI-RECV-WINDOW": "5000", "X-BAPI-SIGN": signature})
        if method != "GET" and (self.mode in ("paper", "demo") or
                (self.mode == "live" and (os.getenv("BYBIT_ENABLE_LIVE") != "YES" or
                                         os.getenv("BYBIT_ACK_LOCAL_EXITS") != "YES"))):
            raise BotError("Order submission is disabled")
        # Never automatically retry POST: acceptance can be unknown after a timeout.
        uncertain = "; order acceptance may be unknown; reconcile pending orders before retrying" if method == "POST" else ""
        try:
            with urlopen(Request(url, data=data, headers=headers, method=method), timeout=10) as response:
                payload = json.load(response)
        except HTTPError as exc:
            # Never include response bodies, request headers, or credential values.
            status = exc.code
            exc.close()
            raise BotError(f"{method} {path}: HTTP {status}; check Bybit service, endpoint and access restrictions{uncertain}") from None
        except (URLError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                detail = "TLS certificate verification failed; check trusted certificates and network/ISP HTTPS filtering. Keep certificate verification enabled"
                if sys.platform == "darwin":
                    detail += "; on python.org macOS installs run Install Certificates.command in Applications/Python for your Python version"
            elif isinstance(reason, socket.gaierror):
                detail = "DNS lookup failed; check your network and DNS configuration"
            elif isinstance(reason, TimeoutError):
                detail = "connection timed out; check network and Bybit availability"
            else:
                detail = "connection failed; check network, TLS certificate setup and Bybit availability"
            raise BotError(f"{method} {path}: {detail}{uncertain}") from None
        except ValueError:
            raise BotError(f"{method} {path}: response is not valid JSON; check endpoint or network filtering{uncertain}") from None
        if not isinstance(payload, dict) or "retCode" not in payload or (payload["retCode"] == 0 and "result" not in payload):
            raise BotError(f"{method} {path}: unexpected Bybit response format{uncertain}")
        if payload.get("retCode") != 0:
            # Avoid printing broker messages which could contain request data.
            raise BotError(f"Bybit {path} returned code {payload.get('retCode')}; check official error-code documentation")
        return payload["result"]

    def sync_time(self):
        before = int(time.time() * 1000)
        result = self.request("GET", "/v5/market/time")
        after = int(time.time() * 1000)
        self.offset = int(result["timeNano"]) // 1_000_000 - (before + after) // 2

    def instrument(self, symbol):
        rows = self.request("GET", "/v5/market/instruments-info", {"category": "spot", "symbol": symbol})["list"]
        if (len(rows) != 1 or rows[0].get("symbol") != symbol or rows[0].get("status") != "Trading"
                or rows[0].get("quoteCoin") != "USDT" or rows[0].get("baseCoin") != symbol[:-4]):
            raise BotError("Symbol is not an active USDT spot market")
        return rows[0]

    def quote(self, symbol):
        if self.stream:
            if symbol != self.stream.symbol:
                raise BotError("WebSocket symbol mismatch")
            status = self.stream.snapshot()
            if status["fresh"]:
                self.quote_source = "websocket"
                self._quoted_at = status["quote_timestamp"]
                self._quote_generation = status["generation"]
                return status["quote"]
            self.quote_source = "rest-fallback"
        else:
            self.quote_source = "rest"
        r = self.request("GET", "/v5/market/tickers", {"category": "spot", "symbol": symbol})["list"][0]
        bid, ask = dec(r["bid1Price"]), dec(r["ask1Price"])
        if not 0 < bid <= ask:
            raise BotError("Invalid or empty bid/ask")
        return bid, ask

    def candles(self, symbol, interval, limit):
        if self.stream:
            if symbol != self.stream.symbol or interval != self.stream.interval:
                raise BotError("WebSocket candle configuration mismatch")
            now = int(time.time() * 1000) + self.offset
            rows = self.stream.history(now, max(5, limit // 8 * 5))
            if rows is not None:
                return rows[-limit:]
            if time.monotonic() - self._history_fetch < 10:
                raise BotError("WebSocket candle history recovering; entries deferred")
            self._history_fetch = time.monotonic()
            generation = self.stream.snapshot()["generation"]
            rows = self.request("GET", "/v5/market/kline", {"category": "spot", "symbol": symbol,
                                "interval": str(interval), "limit": limit})["list"]
            if not self.stream.seed_history(rows, generation, now):
                raise BotError("WebSocket reconnected during candle recovery; entries deferred")
            rows = self.stream.history(now, max(5, limit // 8 * 5))
            if rows is None:
                raise BotError("WebSocket candle history contains gaps or is stale; entries deferred")
            return rows[-limit:]
        return self.request("GET", "/v5/market/kline", {"category": "spot", "symbol": symbol,
                            "interval": str(interval), "limit": limit})["list"]

    def check_fees(self, symbol, reserve):
        rows = self.request("GET", "/v5/account/fee-rate", {"category": "spot", "symbol": symbol}, True)["list"]
        if len(rows) != 1 or dec(rows[0]["takerFeeRate"]) > reserve:
            raise BotError("Actual taker fees exceed fee_reserve_fraction")

    def wallet(self, coins):
        rows = self.request("GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": ",".join(coins)}, True)["list"]
        if not rows:
            raise BotError("No Unified Trading Account balance")
        result = {coin: D(0) for coin in coins}
        for row in rows[0]["coin"]:
            if dec(row.get("spotBorrow") or 0) > 0 or dec(row.get("borrowAmount") or 0) > 0:
                raise BotError("Borrowed balances are unsupported; use a dedicated spot account")
            result[row["coin"]] = max(D(0), dec(row["walletBalance"]) - dec(row.get("locked") or 0)
                                      - dec(row.get("bonus") or 0))
        return result

    def order(self, symbol, link, created_ms=None):
        p = {"category": "spot", "symbol": symbol, "orderLinkId": link, "limit": 1}
        for path in ("/v5/order/realtime", "/v5/order/history"):
            query = dict(p)
            if path.endswith("history") and created_ms is not None:
                query["startTime"] = max(0, created_ms - 60_000)
                query["endTime"] = min(int(time.time() * 1000) + self.offset,
                                       query["startTime"] + 7 * 86_400_000)
            rows = self.request("GET", path, query, True)["list"]
            if rows:
                return rows[0]
        return None


class ProcessLock:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.file = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                if not self.file.read(1):
                    self.file.write(b"0")
                    self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise BotError("Another process is using this bot state") from None
        return self

    def __exit__(self, *args):
        self.file.close()


class Store:
    def __init__(self, path, context, budget):
        self.path = path
        self.db = sqlite3.connect(path, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL)")
        row = self.db.execute("SELECT payload FROM state WHERE id=1").fetchone()
        if row:
            self.s = json.loads(row[0])
            if self.s.get("context") != context:
                self.db.close()
                raise BotError("State belongs to another account, market, or configuration")
        else:
            self.s = {"context": context, "cash": number(budget), "qty": "0", "cost": "0",
                      "realized_pnl": "0", "last_bar": None, "pending": None,
                      "day": "", "day_equity": number(budget), "daily_halted": False,
                      "orders": 0, "dust_qty": "0", "dust_cost": "0", "day_entries": 0,
                      "last_exit": 0, "peak_equity": number(budget), "drawdown_halted": False,
                      "latest": None, "heartbeat": 0, "last_error": None}
            self.s["entry_bar"] = None
            self.save()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def save(self, kind=None, payload=None):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO state(id,payload) VALUES(1,?)", (json.dumps(self.s),))
            if kind:
                self.db.execute("INSERT INTO events(timestamp,kind,payload) VALUES(?,?,?)",
                                (datetime.now(timezone.utc).isoformat(), kind, json.dumps(payload or {})))

    def events(self, limit=100):
        return [{"id": r[0], "timestamp": r[1], "kind": r[2], **json.loads(r[3])}
                for r in self.db.execute("SELECT id,timestamp,kind,payload FROM events ORDER BY id DESC LIMIT ?", (limit,))]

    def equity(self, bid):
        return dec(self.s["cash"]) + (dec(self.s["qty"]) + dec(self.s["dust_qty"])) * bid

    def risk_day(self, bid, loss_fraction, now=None, drawdown_fraction=D("0.05")):
        day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        equity = self.equity(bid)
        if self.s["day"] != day:
            self.s.update(day=day, day_equity=number(equity), daily_halted=False, day_entries=0)
        if equity <= dec(self.s["day_equity"]) * (1 - loss_fraction):
            self.s["daily_halted"] = True
        peak = max(equity, dec(self.s["peak_equity"]))
        self.s["peak_equity"] = number(peak)
        if equity <= peak * (1 - drawdown_fraction):
            self.s["drawdown_halted"] = True
        self.save()
        return self.s["daily_halted"] or self.s["drawdown_halted"]

    def apply_fill(self, order, base, quote):
        pending = self.s["pending"]
        if not pending:
            return
        if order["orderLinkId"] != pending["link"] or order["symbol"] != pending["symbol"] or order["side"] != pending["side"]:
            raise BotError("Order reconciliation mismatch")
        qty, value = dec(order.get("cumExecQty") or 0), dec(order.get("cumExecValue") or 0)
        if qty < 0 or value < 0 or qty > dec(pending["qty"]) or (qty > 0 and value <= 0):
            raise BotError("Invalid cumulative fill values")
        if not qty:
            self.s["pending"] = None
            self.save("order_closed", {"link": pending["link"], "side": pending["side"], "filled_qty": "0"})
            return
        fees = order.get("cumFeeDetail")
        if not isinstance(fees, dict):
            raise BotError("Fill fee details unavailable; pending order remains locked")
        if any(k not in (base, quote) and dec(v) != 0 for k, v in fees.items()):
            raise BotError("Third-coin fees unsupported; disable third-coin fee discounts before trading")
        bf, qf = dec(fees.get(base) or 0), dec(fees.get(quote) or 0)
        cash, old_qty, old_cost = dec(self.s["cash"]), dec(self.s["qty"]), dec(self.s["cost"])
        if pending["side"] == "Buy":
            acquired, cost = qty - bf, value + qf
            if acquired <= 0 or cost <= 0 or old_qty != 0:
                raise BotError("Unexpected buy fill inventory")
            self.s.update(qty=number(acquired + dec(self.s["dust_qty"])),
                          cost=number(cost + dec(self.s["dust_cost"])), cash=number(cash - cost),
                          dust_qty="0", dust_cost="0")
            self.s["day_entries"] += 1
            self.s["entry_bar"] = pending.get("bar")
        else:
            removed = qty + bf
            if removed <= 0 or removed > old_qty:
                raise BotError("Sell fill exceeds bot inventory")
            allocated = old_cost * removed / old_qty
            proceeds = value - qf
            self.s.update(qty=number(old_qty - removed), cost=number(old_cost - allocated),
                          cash=number(cash + proceeds),
                          realized_pnl=number(dec(self.s["realized_pnl"]) + proceeds - allocated))
            self.s["last_exit"] = int(time.time())
            if dec(self.s["qty"]) == 0:
                self.s["entry_bar"] = None
        self.s["orders"] += 1
        self.s["pending"] = None
        self.save("fill", {"link": pending["link"], "side": pending["side"], "qty": number(qty),
                           "value": number(value), "fees": fees, "reason": pending["reason"],
                           "realized_pnl": self.s["realized_pnl"]})


def entry_qty(c, rules, cash, equity, ask, held_value=D(0)):
    slip = c["slippage_percent"] / 100
    worst = ask * (1 + slip)
    risk_cost = c["stop_loss_fraction"] + 2 * c["fee_reserve_fraction"] + 2 * slip
    spend = min(c["max_order_usdt"], equity * c["max_exposure_fraction"] - held_value,
                equity * c["risk_fraction"] / risk_cost,
                cash / (1 + c["fee_reserve_fraction"]))
    qty = floor_step(max(D(0), spend) / worst, rules["basePrecision"])
    if qty * ask < dec(rules["minOrderAmt"]):
        return D(0)
    max_qty = dec(rules.get("maxMarketOrderQty") or rules.get("maxOrderQty") or 0)
    if max_qty <= 0:
        raise BotError("Exchange market order maximum missing")
    qty = floor_step(min(qty, max_qty), rules["basePrecision"])
    return qty if qty * ask >= dec(rules["minOrderAmt"]) else D(0)


class Engine:
    def __init__(self, c, api, store, instrument, runtime):
        self.c, self.api, self.store, self.i, self.runtime = c, api, store, instrument, runtime
        self.rules = instrument["lotSizeFilter"]
        self.model = None
        if c["model_filter"]:
            from research import load_model
            self.model = load_model(ROOT / c["model_path"], c, require_eligible=api.mode == "live")

    def reconcile(self):
        p = self.store.s["pending"]
        if not p:
            return True
        order = p.get("paper_fill") if self.api.mode in ("paper", "demo") else self.api.order(self.c["symbol"], p["link"], p["time"] * 1000)
        if order is None:
            LOG.error("Pending order %s not found. No resubmission; check Bybit and runtime state.", p["link"])
            return False
        if order["orderStatus"] not in TERMINAL:
            LOG.info("Pending %s status=%s; waiting", p["link"], order["orderStatus"])
            return False
        self.store.apply_fill(order, self.i["baseCoin"], self.i["quoteCoin"])
        LOG.info("Reconciled %s status=%s qty=%s", p["link"], order["orderStatus"], order.get("cumExecQty"))
        return True

    def submit(self, side, qty, bid, ask, reason):
        if qty <= 0 or self.store.s["pending"]:
            raise BotError("Invalid order intent")
        if side == "Buy" and (self.runtime / "STOP").exists():
            LOG.info("Entry paused by STOP file")
            return
        if side == "Buy" and not getattr(self.api, "allow_entry", lambda: True)():
            LOG.warning("Entry skipped: WebSocket market data is not ready")
            return
        getattr(self.api, "assert_quote_fresh", lambda *args: None)(bid, ask)
        link = "bb-" + uuid.uuid4().hex
        # Persist before any POST. An ambiguous response always leaves this lock in place.
        self.store.s["pending"] = {"link": link, "side": side, "symbol": self.c["symbol"],
                                   "qty": number(qty), "reason": reason, "time": int(time.time()),
                                   "bar": self.store.s["last_bar"]}
        if self.api.mode in ("paper", "demo"):
            # Adverse slippage + fees model, not a claim about achievable fills.
            slip = self.c["slippage_percent"] / 100
            price = ask * (1 + slip) if side == "Buy" else bid * (1 - slip)
            value = qty * price
            order = {"orderLinkId": link, "symbol": self.c["symbol"], "side": side,
                     "orderStatus": "Filled",
                     "cumExecQty": number(qty), "cumExecValue": number(value),
                     "cumFeeDetail": {self.i["quoteCoin"]: number(value * self.c["fee_reserve_fraction"])}}
            self.store.s["pending"]["paper_fill"] = order
        self.store.save("intent", {"link": link, "side": side, "qty": number(qty), "reason": reason})
        if self.api.mode in ("paper", "demo"):
            self.store.apply_fill(order, self.i["baseCoin"], self.i["quoteCoin"])
        else:
            self.api.request("POST", "/v5/order/create", {
                "category": "spot", "symbol": self.c["symbol"], "side": side,
                "orderType": "Market", "marketUnit": "baseCoin", "qty": number(qty),
                "isLeverage": 0, "orderFilter": "Order", "orderLinkId": link,
                "slippageToleranceType": "Percent", "slippageTolerance": number(self.c["slippage_percent"])
            }, True)
        LOG.info("Order intent %s %s qty=%s reason=%s", link, side, qty, reason)

    def sell(self, bid, ask, reason):
        qty = floor_step(self.store.s["qty"], self.rules["basePrecision"])
        if qty * bid * (1 - self.c["slippage_percent"] / 100) < dec(self.rules["minOrderAmt"]):
            if dec(self.store.s["qty"]) > 0:
                # Preserve tiny residual holdings and cost basis. A later entry can combine them.
                self.store.s["dust_qty"] = number(dec(self.store.s["dust_qty"]) + dec(self.store.s["qty"]))
                self.store.s["dust_cost"] = number(dec(self.store.s["dust_cost"]) + dec(self.store.s["cost"]))
                self.store.s.update(qty="0", cost="0")
                self.store.save()
                LOG.warning("Residual inventory is below exchange sell minimum; retained as dust in status")
            return
        maximum = dec(self.rules.get("maxMarketOrderQty") or self.rules["maxOrderQty"])
        qty = floor_step(min(qty, maximum), self.rules["basePrecision"])
        if self.api.mode not in ("paper", "demo"):
            funds = self.api.wallet([self.i["baseCoin"], "USDT"])
            if funds[self.i["baseCoin"]] < qty:
                raise BotError("Wallet inventory differs from bot state; exit blocked for manual review")
        self.submit("Sell", qty, bid, ask, reason)

    def tick(self, flatten=False):
        if not self.reconcile():
            return
        bid, ask = self.api.quote(self.c["symbol"])
        halted = self.store.risk_day(bid, self.c["daily_loss_fraction"], drawdown_fraction=self.c["max_drawdown_fraction"])
        self.store.s.update(heartbeat=int(time.time()), last_error=None)
        self.store.s["latest"] = {"bid": number(bid), "ask": number(ask), "equity": number(self.store.equity(bid))}
        self.store.s["market_data"] = getattr(self.api, "market_status", lambda: {"transport": "demo", "source": "demo"})()
        self.store.s["market_data"]["observed_at"] = time.time()
        self.store.save()
        qty, cost = dec(self.store.s["qty"]), dec(self.store.s["cost"])
        if qty:
            avg = cost / qty
            now_ms = getattr(self.api, "now_ms", int(time.time() * 1000) + self.api.offset)
            entry_bar = self.store.s.get("entry_bar")
            expired = entry_bar is not None and now_ms >= entry_bar + (self.c["max_hold_candles"] + 1) * self.c["interval_minutes"] * 60_000
            reason = ("manual-flatten" if flatten else "daily-loss" if halted else
                      "stop-loss" if bid <= avg * (1 - self.c["stop_loss_fraction"]) else
                      "take-profit" if bid >= avg * (1 + self.c["take_profit_fraction"]) else
                      "holding-limit" if expired else None)
            if reason:
                self.sell(bid, ask, reason)
                return
        if flatten:
            return
        if getattr(self.api, "stream", None) and self.api.quote_source != "websocket":
            # Local price/time/risk exits above can use REST; fresh streaming data is required for entries.
            return
        # Exits above do not depend on candles or spread gating.
        rows = self.api.candles(self.c["symbol"], self.c["interval_minutes"], self.c["slow_ema"] * 8)
        now = getattr(self.api, "now_ms", int(time.time() * 1000) + self.api.offset)
        bar, signal, fast, slow = closed_signal(rows, now, self.c["interval_minutes"], self.c["fast_ema"], self.c["slow_ema"])
        if self.store.s["last_bar"] == bar:
            return
        first = self.store.s["last_bar"] is None
        if self.store.s["last_bar"] is not None and bar < self.store.s["last_bar"]:
            raise BotError("Candle time moved backwards")
        self.store.s["last_bar"] = bar
        probability = None
        if self.model:
            from research import predict_rows
            probability = predict_rows(self.model, rows, bar, self.c)
        self.store.s["latest"].update(bar=bar, signal=signal, fast=number(fast), slow=number(slow), probability=probability)
        closed_rows = sorted((r for r in rows if int(r[0]) <= bar), key=lambda r: int(r[0]))
        self.store.s["chart"] = [{"time": int(r[0]), "close": float(r[4])} for r in closed_rows[-120:]]
        self.store.save("signal", {"bar": bar, "signal": signal, "equity": number(self.store.equity(bid)),
                                   "bid": number(bid), "probability": probability})
        LOG.info("Closed candle %s signal=%s EMA=%s/%s equity=%s qty=%s%s", bar, signal,
                 number(fast), number(slow), number(self.store.equity(bid)), number(qty),
                 " (startup: skip historical signal)" if first else "")
        if first:
            return
        if qty:
            if signal == "SELL":
                self.sell(bid, ask, "bearish-cross")
            return
        if halted or (self.runtime / "STOP").exists() or signal != "BUY":
            return
        if self.store.s["day_entries"] >= self.c["max_daily_entries"] or int(time.time()) - self.store.s["last_exit"] < self.c["cooldown_seconds"]:
            LOG.info("Entry skipped: daily entry limit or cooldown")
            return
        if self.model and probability < self.model["threshold"]:
            LOG.info("Entry skipped by model filter (probability %.3f)", probability)
            return
        if (ask - bid) / ask > self.c["max_spread_fraction"]:
            LOG.info("Entry skipped: spread exceeds configured limit")
            return
        cash = dec(self.store.s["cash"])
        if self.api.mode not in ("paper", "demo"):
            cash = min(cash, self.api.wallet([self.i["baseCoin"], "USDT"])["USDT"])
        size = entry_qty(self.c, self.rules, cash, self.store.equity(bid), ask,
                         dec(self.store.s["dust_qty"]) * ask)
        if size:
            self.submit("Buy", size, bid, ask, "bullish-cross")
        else:
            LOG.info("Entry skipped: allocated budget is below exchange minimum")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "status", "flatten", "check"], nargs="?", default="status")
    parser.add_argument("--mode", choices=["demo", "paper", "testnet", "live"], default="paper")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--once", action="store_true", help="Run one tick only")
    args = parser.parse_args()
    load_env(ROOT / ".env")
    c = load_config(args.config)
    key, secret = os.getenv("BYBIT_API_KEY", ""), os.getenv("BYBIT_API_SECRET", "")
    if args.mode not in ("paper", "demo") and (not key or not secret):
        raise BotError("Set your credentials locally in .env")
    if args.command in ("run", "flatten") and args.mode == "live" and (os.getenv("BYBIT_ENABLE_LIVE") != "YES" or os.getenv("BYBIT_ACK_LOCAL_EXITS") != "YES"):
        raise BotError("Live mode requires BYBIT_ENABLE_LIVE=YES and BYBIT_ACK_LOCAL_EXITS=YES in local .env")
    runtime = ROOT / "runtime"
    runtime.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(runtime / "bot.log")])
    config_text = json.dumps(c, sort_keys=True, default=str)
    context = hashlib.sha256((args.mode + ":" + (key if args.mode not in ("paper", "demo") else "") + ":" + config_text).encode()).hexdigest()
    # One lock for the entire project prevents concurrent processes on this installation.
    with ProcessLock(runtime / "bot.lock"), Store(runtime / f"{args.mode}-{c['symbol']}.sqlite3", context, c["budget_usdt"]) as store, ExitStack() as stack:
        if args.command == "status":
            print(json.dumps({k: v for k, v in store.s.items() if k != "context"}, indent=2))
            return
        if args.mode == "demo":
            from research import DemoAPI
            api = DemoAPI(c, store.s["last_bar"])
        else:
            api = Bybit(args.mode, key, secret)
        api.sync_time()
        instrument = api.instrument(c["symbol"])
        if args.mode != "demo":
            stack.enter_context(api.stream_session(c))
        engine = Engine(c, api, store, instrument, runtime)
        if args.command == "check":
            if args.mode != "demo":
                api.check_stream(c)
            bid, ask = api.quote(c["symbol"])
            if args.mode not in ("paper", "demo"):
                funds = api.wallet([instrument["baseCoin"], "USDT"])
                LOG.info("Authenticated; free quote balance=%s", number(funds["USDT"]))
            LOG.info("Connection OK mode=%s symbol=%s bid=%s ask=%s; no orders submitted", args.mode, c["symbol"], bid, ask)
            return
        if args.mode not in ("paper", "demo"):
            api.check_fees(c["symbol"], c["fee_reserve_fraction"])
        LOG.info("Starting %s mode; local exits need this process online. STOP blocks entries only.", args.mode)
        failures, next_sync = 0, time.monotonic() + 300
        while True:
            try:
                if time.monotonic() >= next_sync:
                    api.sync_time()
                    next_sync = time.monotonic() + 300
                flatten_path = runtime / "FLATTEN"
                flatten = args.command == "flatten" or flatten_path.exists()
                engine.tick(flatten=flatten)
                if flatten_path.exists() and not store.s["pending"] and dec(store.s["qty"]) == 0:
                    flatten_path.unlink(missing_ok=True)
                failures = 0
                if args.command == "flatten" and not store.s["pending"]:
                    if dec(store.s["qty"]) > 0 or dec(store.s["dust_qty"]) > 0:
                        LOG.error("Residual inventory remains; inspect status and Bybit")
                        return 2
                    return
            except BotError as exc:
                failures += 1
                LOG.error("%s", exc)
                store.s.update(last_error=str(exc), heartbeat=int(time.time()))
                if args.mode != "demo":
                    store.s["market_data"] = {**api.market_status(), "observed_at": time.time()}
                store.save("error", {"message": str(exc)})
                if args.once:
                    return 2
            if args.once:
                return
            interval = 0.5 if getattr(api, "stream", None) and api.quote_source == "websocket" and not store.s["pending"] else c["poll_seconds"]
            time.sleep(min(60, interval * max(1, min(failures, 6))))


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        print("\nBot stopped. Any holdings remain in Bybit; local exits are inactive.")
    except (BotError, ValueError, KeyError, OSError) as exc:
        print(f"Startup failed: {exc}", file=sys.stderr)
        sys.exit(2)
