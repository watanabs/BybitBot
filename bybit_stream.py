"""Public spot market stream. No API credentials, order calls or SQLite writes."""
from __future__ import annotations
from decimal import Decimal
import json
import ssl
import threading
import time


class SpotStream:
    MAX_AGE = 5.0

    def __init__(self, mode, symbol, interval, limit, exchange_now=None, factory=None):
        if mode not in ("paper", "live", "testnet"):
            raise ValueError("WebSocket is only available for Bybit market modes")
        self.url = ("wss://stream-testnet.bybit.com/v5/public/spot" if mode == "testnet"
                    else "wss://stream.bybit.com/v5/public/spot")
        self.symbol, self.interval, self.limit = symbol, interval, limit
        self.topics = [f"orderbook.1.{symbol}", f"kline.{interval}.{symbol}"]
        self.exchange_now = exchange_now or (lambda: int(time.time() * 1000))
        self.factory = factory
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.app = self.worker = self.heartbeat_worker = None
        self.connected = self.subscribed = False
        self.generation = 0
        self.quote = None
        self.quote_received = 0.0
        self.quote_ts = self.quote_seq = 0
        self.bars = {}
        self.seeded = False
        self.last_error = None
        self.connected_at = 0.0

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        if self.factory is None:
            try:
                from websocket import WebSocketApp
            except ImportError:
                raise ValueError("WebSocket dependency missing. Install requirements.txt using the Python that runs the dashboard") from None
            self.factory = WebSocketApp
        self.worker = threading.Thread(target=self._run, name="bybit-public-stream", daemon=True)
        self.heartbeat_worker = threading.Thread(target=self._heartbeat, name="bybit-heartbeat", daemon=True)
        self.worker.start()
        self.heartbeat_worker.start()

    def close(self):
        self.stop_event.set()
        app = self.app
        if app:
            app.close()
        for worker in (self.worker, self.heartbeat_worker):
            if worker and worker is not threading.current_thread():
                worker.join(timeout=2)
        self._disconnect()

    def _disconnect(self):
        with self.lock:
            self.connected = self.subscribed = self.seeded = False
            self.quote = None
            self.bars.clear()

    def _run(self):
        attempts = 0
        while not self.stop_event.is_set():
            previous_generation = self.generation
            try:
                self.app = self.factory(self.url, on_open=self._on_open,
                                        on_message=self._on_message,
                                        on_error=self._on_error, on_close=self._on_close)
                # TLS validation stays enabled. Native ping additionally detects dead sockets.
                self.app.run_forever(ping_interval=20, ping_timeout=10,
                                     sslopt={"cert_reqs": ssl.CERT_REQUIRED})
            except Exception:
                with self.lock:
                    self.last_error = "WebSocket connection failed; check network and TLS certificate setup"
            finally:
                self._disconnect()
            if self.stop_event.is_set():
                break
            if self.generation > previous_generation and time.monotonic() - self.connected_at > 60:
                attempts = 0
            attempts = min(attempts + 1, 6)
            self.stop_event.wait(min(30, 2 ** (attempts - 1)))

    def _heartbeat(self):
        while not self.stop_event.wait(20):
            with self.lock:
                app, connected = self.app, self.connected
            if connected and app:
                try:
                    app.send(json.dumps({"op": "ping"}))
                    with self.lock:
                        last_data = self.quote_received if self.quote_ts else self.connected_at
                    if time.monotonic() - last_data > 20:
                        with self.lock:
                            self.last_error = "WebSocket quotes stalled; reconnecting"
                        app.close()
                except Exception:
                    self._on_error(app, None)
                    app.close()

    def _on_open(self, app):
        self._disconnect()
        with self.lock:
            self.generation += 1
            self.connected = True
            self.connected_at = time.monotonic()
            self.quote_ts = self.quote_seq = 0
            self.last_error = None
        app.send(json.dumps({"op": "subscribe", "args": self.topics}))

    def _on_close(self, app, *args):
        if app is not self.app:
            return
        self._disconnect()

    def _on_error(self, app, error):
        if app is not self.app:
            return
        with self.lock:
            self.last_error = ("WebSocket TLS certificate verification failed; run the Python certificate installer"
                               if isinstance(error, ssl.SSLCertVerificationError)
                               else "WebSocket connection error; check network and certificate setup")
        self._disconnect()

    @staticmethod
    def _number(value, positive=True):
        value = Decimal(str(value))
        if not value.is_finite() or (value <= 0 if positive else value < 0):
            raise ValueError("Invalid market data")
        return value

    def _on_message(self, app, raw):
        if app is not self.app:
            return
        try:
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ValueError("Invalid message")
            if message.get("op") == "subscribe":
                with self.lock:
                    self.subscribed = message.get("success") is True
                    if not self.subscribed:
                        self.last_error = "WebSocket subscription rejected"
                if not self.subscribed:
                    app.close()
                return
            topic = message.get("topic")
            if topic not in self.topics:
                return
            now = self.exchange_now()
            ts = int(message["ts"])
            if not -2000 <= now - ts <= self.MAX_AGE * 1000:
                return
            with self.lock:
                if not self.connected or not self.subscribed:
                    return
                if topic == self.topics[0]:
                    data = message["data"]
                    if message.get("type") != "snapshot" or data["s"] != self.symbol:
                        raise ValueError("Wrong orderbook stream")
                    bid = self._number(data["b"][0][0])
                    ask = self._number(data["a"][0][0])
                    self._number(data["b"][0][1]); self._number(data["a"][0][1])
                    if bid > ask:
                        raise ValueError("Crossed book")
                    seq, update = int(data["seq"]), int(data["u"])
                    if ts <= self.quote_ts or (seq < self.quote_seq and update != 1):
                        return
                    self.quote = (bid, ask)
                    self.quote_ts, self.quote_seq = ts, seq
                    self.quote_received = time.monotonic()
                    self.last_error = None
                else:
                    for bar in message["data"]:
                        if bar.get("confirm") is not True:
                            continue
                        start = int(bar["start"])
                        if (str(bar["interval"]) != str(self.interval) or
                                start % (self.interval * 60_000) != 0 or
                                start + self.interval * 60_000 > now):
                            raise ValueError("Invalid closed candle")
                        values = [self._number(bar[k]) for k in ("open", "high", "low", "close")]
                        if not values[2] <= min(values[0], values[3]) <= max(values[0], values[3]) <= values[1]:
                            raise ValueError("Invalid candle range")
                        row = [str(start), *map(str, values),
                               str(self._number(bar["volume"], False)),
                               str(self._number(bar.get("turnover", 0), False))]
                        # A completed bar is immutable; repeated delivery cannot change a signal.
                        self.bars.setdefault(start, row)
                    self._trim()
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
            with self.lock:
                self.last_error = "Invalid WebSocket market message rejected"
                # Do not continue trading on a formerly valid quote after bad market data.
                self.quote = None

    def _trim(self):
        for start in sorted(self.bars)[:-self.limit]:
            del self.bars[start]

    def snapshot(self):
        with self.lock:
            now = self.exchange_now()
            age = time.monotonic() - self.quote_received if self.quote else None
            fresh = bool(self.connected and self.subscribed and self.quote and age <= self.MAX_AGE
                         and -2000 <= now - self.quote_ts <= self.MAX_AGE * 1000)
            return {"connected": self.connected, "subscribed": self.subscribed,
                    "fresh": fresh, "quote": self.quote if fresh else None,
                    "quote_age_seconds": round(age, 2) if age is not None else None,
                    "quote_timestamp": self.quote_ts or None, "generation": self.generation,
                    "history_ready": self.seeded, "error": self.last_error}

    def history(self, now, required):
        with self.lock:
            rows = [list(self.bars[s]) for s in sorted(self.bars)]
            recent = rows[-required:]
            duration = self.interval * 60_000
            valid = bool(self.seeded and len(recent) >= required and
                         now - (int(recent[-1][0]) + duration) <= duration + 5000 and
                         all(int(b[0]) - int(a[0]) == duration for a, b in zip(recent, recent[1:])))
            return rows if valid else None

    def seed_history(self, rows, generation, now):
        with self.lock:
            if generation != self.generation or not self.connected or not self.subscribed:
                return False
            duration = self.interval * 60_000
            for row in rows:
                start = int(row[0])
                if start + duration <= now - 1000:
                    self.bars.setdefault(start, list(row))
            self._trim()
            self.seeded = True
            return True
