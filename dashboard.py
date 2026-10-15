#!/usr/bin/env python3
"""Loopback-only dashboard; no credentials are returned to the browser."""
from __future__ import annotations
import argparse
from contextlib import closing
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, parse_qs
import webbrowser

from bybit_bot import ROOT, BotError, Bybit, D, ProcessLock, load_config, load_env
from markets import CANDIDATES, discover
from chart_data import ChartData, CHART_INTERVALS
from research import demo_rows, signature

MODES = {"demo", "paper", "testnet", "live"}


def read_state(path):
    if not path.exists():
        return None, []
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as db:
        row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
        events = [{"id": r[0], "timestamp": r[1], "kind": r[2], **json.loads(r[3])}
                  for r in db.execute("SELECT id,timestamp,kind,payload FROM events ORDER BY id DESC LIMIT 100")]
        state = json.loads(row[0]) if row else None
        if state:
            state.pop("context", None)
        return state, events


class Controller:
    def __init__(self):
        self.process, self.mode, self.lock = None, None, threading.Lock()
        self.research_process, self.research_kind = None, None
        self.runtime = ROOT / "runtime"
        self.runtime.mkdir(exist_ok=True)
        self.market_lock = threading.Lock()
        self.market_cache = {}
        self.chart_data = ChartData()

    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, mode, acknowledgement):
        with self.lock:
            if mode not in MODES:
                raise BotError("Unknown mode")
            if self.running():
                raise BotError("Stop the current engine before starting another mode")
            if self.research_process and self.research_process.poll() is None:
                raise BotError("Wait for the research job to finish before starting an engine")
            load_env(ROOT / ".env")
            if mode in ("testnet", "live") and not (os.getenv("BYBIT_API_KEY") and os.getenv("BYBIT_API_SECRET")):
                raise BotError("Add API credentials to local .env first")
            if mode == "live":
                if acknowledgement != "LIVE":
                    raise BotError("Type LIVE to intentionally start real-money trading")
                if os.getenv("BYBIT_ENABLE_LIVE") != "YES" or os.getenv("BYBIT_ACK_LOCAL_EXITS") != "YES":
                    raise BotError("Live gates are disabled in .env; read README before enabling them")
            # An existing CLI process will hold this same lock; don't start a competing engine.
            with ProcessLock(self.runtime / "bot.lock"):
                pass
            handle = (self.runtime / "engine-output.log").open("a")
            try:
                self.process = subprocess.Popen([sys.executable, str(ROOT / "bybit_bot.py"), "run", "--mode", mode],
                                                cwd=ROOT, stdout=handle, stderr=handle)
            finally:
                handle.close()
            self.mode = mode

    def check_context(self, expected_mode):
        if expected_mode not in MODES or not self.running() or self.mode != expected_mode:
            raise BotError("The running bot changed. Refresh and view the running mode before acting")

    def control(self, action, expected_mode, acknowledgement=""):
        """Validate and mutate under the same lock as start/config/research."""
        with self.lock:
            self.check_context(expected_mode)
            if action == "stop":
                self.process.send_signal(signal.SIGINT if os.name != "nt" else signal.SIGTERM)
            elif action == "resume":
                (self.runtime / "STOP").unlink(missing_ok=True)
            elif action in ("pause", "flatten"):
                if action == "flatten" and self.mode == "live" and acknowledgement != "SELL":
                    raise BotError("Type SELL to close real bot holdings")
                (self.runtime / "STOP").touch()
                if action == "flatten":
                    (self.runtime / "FLATTEN").touch()
            else:
                raise BotError("Unknown engine control")

    def stop(self):
        with self.lock:
            if self.running():
                self.process.send_signal(signal.SIGINT if os.name != "nt" else signal.SIGTERM)
            # Do not silently flatten real holdings. Local exits cease when process stops.

    def edit_eligibility(self):
        """Read-only advisory; update_config still checks the installation lock."""
        reasons = []
        if self.running():
            reasons.append(f"{self.mode.title()} engine is running")
        if self.research_process and self.research_process.poll() is None:
            reasons.append("Research is running")
        for path in self.runtime.glob("*.sqlite3"):
            saved, _ = read_state(path)
            if saved:
                blocked = [label for key, label in (("qty", "holdings"), ("dust_qty", "dust"))
                           if D(saved.get(key, "0")) > 0]
                if saved.get("pending"):
                    blocked.append("pending order")
                if blocked:
                    reasons.append(f"{path.stem}: {', '.join(blocked)}")
        return {"allowed": not reasons, "reasons": reasons,
                "note": "Save also checks for another engine process holding the installation lock."}

    def research(self, kind, source):
        if kind not in ("backtest", "train") or source not in ("demo", "market"):
            raise BotError("Unknown research task or data source")
        with self.lock:
            if self.research_process and self.research_process.poll() is None:
                raise BotError("Research is already running")
            if self.running():
                raise BotError("Stop the engine before replacing research artifacts")
            with ProcessLock(self.runtime / "bot.lock"):
                pass
            csv = ROOT / "research" / ("demo.csv" if source == "demo" else "market.csv")
            if not csv.exists():
                raise BotError("Market data is unavailable. Use the fetch command in README first")
            handle = (self.runtime / "research.log").open("w")
            try:
                self.research_process = subprocess.Popen([sys.executable, str(ROOT / "research.py"), kind, "--csv", str(csv)],
                                                         cwd=ROOT, stdout=handle, stderr=handle)
            finally:
                handle.close()
            self.research_kind = kind

    def status(self, mode):
        if mode not in MODES:
            raise BotError("Unknown mode")
        c = load_config(ROOT / "config.json")
        state, events = read_state(self.runtime / f"{mode}-{c['symbol']}.sqlite3")
        config = {k: str(v) if isinstance(v, D) else v for k, v in c.items()}
        if not state:
            state = {"cash": str(c["budget_usdt"]), "qty": "0", "cost": "0", "dust_qty": "0", "dust_cost": "0",
                     "realized_pnl": "0", "orders": 0, "daily_halted": False, "drawdown_halted": False,
                     "day_equity": str(c["budget_usdt"]), "peak_equity": str(c["budget_usdt"]), "day_entries": 0,
                     "latest": None, "last_error": None, "heartbeat": 0, "pending": None}
        market = state.get("market_data", {})
        if market.get("transport") == "websocket":
            elapsed = max(0, time.time() - market.get("observed_at", 0))
            if market.get("quote_age_seconds") is not None:
                market["quote_age_seconds"] = round(market["quote_age_seconds"] + elapsed, 2)
            if not self.running() or elapsed > 5 or (market.get("quote_age_seconds") or 0) > 5:
                market["fresh"] = market["entries_ready"] = False
        # No simulated price appears on a real-market tab.
        sample = [{"time": int(r[0]), "close": float(r[4])} for r in demo_rows(360, c["interval_minutes"])[-120:]] if mode == "demo" else []
        reports = {}
        for name in ("backtest", "training"):
            path = ROOT / "research" / f"{name}.json"
            if path.exists():
                reports[name] = json.loads(path.read_text())
                reports[name]["config_matches"] = reports[name].get("config_signature") == signature(c)
        research_running = self.research_process is not None and self.research_process.poll() is None
        research_log = self.runtime / "research.log"
        engine_log = self.runtime / "engine-output.log"
        def tail(path):
            if not path.exists():
                return ""
            with path.open("rb") as f:
                f.seek(max(0, path.stat().st_size - 6000))
                return f.read().decode(errors="replace")
        return {"mode": mode, "running": self.running(), "active_mode": self.mode,
                "exit_code": self.process.poll() if self.process else None,
                "entries_paused": (self.runtime / "STOP").exists(),
                "flatten_requested": (self.runtime / "FLATTEN").exists(),
                "config": config, "state": state, "events": events,
                "edit_eligibility": self.edit_eligibility(), "server_time": time.time(),
                "control_context_required": True,
                "chart": state.get("chart", sample), "chart_is_sample": not state.get("chart") and bool(sample),
                "reports": reports, "engine_log": tail(engine_log),
                "research_running": research_running, "research_kind": self.research_kind,
                "research_exit_code": self.research_process.poll() if self.research_process else None,
                "research_log": tail(research_log)}

    def chart(self, mode, seconds):
        if mode not in MODES or seconds not in CHART_INTERVALS:
            raise BotError("Unsupported chart view")
        c = load_config(ROOT / "config.json")
        if mode == "demo":
            state, _ = read_state(self.runtime / f"demo-{c['symbol']}.sqlite3")
            if seconds < 60:
                latest = (state or {}).get("latest") or {}
                observed = (state or {}).get("heartbeat", 0) * 1000
                points = [{"time": observed, "close": float(latest["bid"])}] if observed and latest.get("bid") else []
                result = {"points": points, "observed_at": observed, "kind": "demo-samples",
                          "quote": points[-1]["close"] if points else None}
            else:
                recorded = (state or {}).get("chart") if seconds == c["interval_minutes"] * 60 else None
                points = recorded or [{"time": int(r[0]), "close": float(r[4])}
                                      for r in demo_rows(360, seconds // 60)[-120:]]
                result = {"points": points, "observed_at": int(time.time() * 1000), "kind": "demo-candles",
                          "quote": points[-1]["close"], "preview": not bool(recorded)}
        else:
            result = self.chart_data.fetch(mode, c["symbol"], seconds)
        return {**result, "mode": mode, "symbol": c["symbol"], "interval_seconds": seconds}

    def markets(self, mode, force=False):
        if mode not in MODES:
            raise BotError("Unknown mode")
        venue = "testnet" if mode == "testnet" else "mainnet"
        with self.market_lock:
            cached = self.market_cache.get(venue)
            if not force and cached and time.time() - cached["fetched_at"] < 300:
                return cached
            try:
                result = discover(Bybit("testnet" if venue == "testnet" else "paper"))
            except BotError as exc:
                # Do not label stale snapshots or fixed candidates as live trends.
                return {"pairs": [{"symbol": s} for s in CANDIDATES], "verified": False,
                        "candidates": list(CANDIDATES),
                        "fetched_at": None, "venue": venue, "ranking": None,
                        "error": str(exc)}
            result["candidates"] = list(CANDIDATES)
            self.market_cache[venue] = result
            return result

    def update_config(self, changes, pair_mode=None):
        with self.lock:
            if self.running() or (self.research_process and self.research_process.poll() is None):
                raise BotError("Stop the engine and research job before editing settings")
            with ProcessLock(self.runtime / "bot.lock"):
                # Any real holdings or pending order prevent changing the configuration/context.
                files = list(self.runtime.glob("*.sqlite3"))
                for path in files:
                    state, _ = read_state(path)
                    if state and (state.get("pending") or D(state["qty"]) > 0 or D(state["dust_qty"]) > 0):
                        raise BotError("Existing holdings, dust, or pending orders prevent settings changes")
                original = json.loads((ROOT / "config.json").read_text())
                allowed = {"budget_usdt", "max_order_usdt", "risk_fraction", "stop_loss_fraction", "take_profit_fraction", "daily_loss_fraction", "model_filter"}
                if pair_mode is not None:
                    if pair_mode not in MODES or not isinstance(changes, dict) or set(changes) != {"symbol"}:
                        raise BotError("Invalid pair selection")
                    allowed = {"symbol"}
                if not isinstance(changes, dict) or not set(changes).issubset(allowed):
                    raise BotError("Unsupported setting")
                updated = {**original, **changes}
                pair_changed = updated["symbol"] != original["symbol"]
                if pair_mode is not None and not pair_changed:
                    return
                if pair_changed:
                    updated["model_filter"] = False
                temp = ROOT / "config.proposed.json"
                temp.write_text(json.dumps(updated, indent=2))
                try:
                    load_config(temp)
                    if pair_changed and pair_mode != "demo":
                        Bybit(pair_mode).instrument(updated["symbol"])
                    # Archive flat state together with its journal before resetting allocation.
                    archive = self.runtime / "archive" / str(time.time_ns())
                    archive.mkdir(parents=True)
                    for path in files:
                        with closing(sqlite3.connect(path)) as db:
                            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                        for suffix in ("", "-wal", "-shm"):
                            candidate = Path(str(path) + suffix)
                            if candidate.exists():
                                candidate.replace(archive / candidate.name)
                    temp.replace(ROOT / "config.json")
                finally:
                    temp.unlink(missing_ok=True)


def validate_remote_access(config):
    """Only an exact HTTPS Serve hostname and one authenticated owner are allowed."""
    if not isinstance(config, dict) or set(config) != {"origin", "owner_login"}:
        raise BotError("Invalid private-access configuration")
    origin, owner = config["origin"], config["owner_login"]
    if not isinstance(origin, str) or not re.fullmatch(
            r"https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.ts\.net", origin):
        raise BotError("Private access requires your exact HTTPS Tailscale hostname")
    if not isinstance(owner, str) or not owner.strip() or len(owner) > 320 or any(ord(c) < 32 for c in owner):
        raise BotError("Private access requires a Tailscale account login")
    return config


def make_handler(controller, token, port, remote_access=None):
    local_origin = f"http://127.0.0.1:{port}"
    if remote_access is not None:
        validate_remote_access(remote_access)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, content="application/json"):
            data = json.dumps(body).encode() if content == "application/json" else body
            self.send_response(code)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def request_origin(self):
            hosts = self.headers.get_all("Host", [])
            logins = self.headers.get_all("Tailscale-User-Login", [])
            if len(hosts) != 1:
                return None
            if hosts[0] == f"127.0.0.1:{port}" and not logins:
                return local_origin
            # Serve overwrites identity headers. Trust them only on our loopback
            # listener, for the configured hostname and the configured owner.
            if (remote_access and self.client_address[0] == "127.0.0.1"
                    and hosts[0] == urlsplit(remote_access["origin"]).netloc
                    and len(logins) == 1 and logins[0] == remote_access["owner_login"]):
                return remote_access["origin"]
            return None

        def do_GET(self):
            if not self.request_origin():
                return self.send(403, {"error": "Host or private account not allowed"})
            parts = urlsplit(self.path)
            try:
                if parts.path == "/api/session":
                    if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                        return self.send(403, {"error": "Cross-site request blocked"})
                    return self.send(200, {"token": token})
                if parts.path == "/api/status":
                    mode = parse_qs(parts.query).get("mode", ["demo"])[0]
                    return self.send(200, controller.status(mode))
                if parts.path == "/api/markets":
                    mode = parse_qs(parts.query).get("mode", ["paper"])[0]
                    return self.send(200, controller.markets(mode))
                if parts.path == "/api/chart":
                    query = parse_qs(parts.query)
                    return self.send(200, controller.chart(query.get("mode", ["demo"])[0],
                                                          int(query.get("seconds", ["900"])[0])))
                # Windows registry associations can label .js as text/plain.
                # Explicit types let browsers load assets with nosniff enabled.
                static = {"/": ("index.html", "text/html; charset=utf-8"),
                          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                          "/style.css": ("style.css", "text/css; charset=utf-8")}
                if parts.path in static:
                    filename, content_type = static[parts.path]
                    path = ROOT / "web" / filename
                    return self.send(200, path.read_bytes(), content_type)
                return self.send(404, {"error": "Not found"})
            except (BotError, OSError, ValueError, sqlite3.Error) as exc:
                return self.send(400, {"error": str(exc)})

        def do_POST(self):
            origin = self.request_origin()
            sessions = self.headers.get_all("X-Session-Token", [])
            if (not origin or self.headers.get_all("Origin", []) != [origin]
                    or len(sessions) != 1 or not hmac.compare_digest(sessions[0].encode(), token.encode())):
                return self.send(403, {"error": "Invalid origin or session"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096 or self.headers.get("Content-Type") != "application/json":
                    raise BotError("Invalid request body")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise BotError("Request must be an object")
                action = urlsplit(self.path).path
                if action == "/api/start":
                    controller.start(body.get("mode", "demo"), body.get("acknowledgement", ""))
                elif action in ("/api/stop", "/api/pause", "/api/resume", "/api/flatten"):
                    controller.control(action.removeprefix("/api/"), body.get("mode"), body.get("acknowledgement", ""))
                elif action == "/api/research":
                    controller.research(body.get("kind"), body.get("source", "demo"))
                elif action == "/api/config":
                    controller.update_config(body)
                elif action == "/api/pair":
                    if set(body) != {"symbol", "mode"} or not isinstance(body["symbol"], str):
                        raise BotError("Choose a USDT spot symbol and mode")
                    controller.update_config({"symbol": body["symbol"]}, pair_mode=body["mode"])
                elif action == "/api/markets":
                    return self.send(200, controller.markets(body.get("mode", "paper"), force=True))
                else:
                    return self.send(404, {"error": "Not found"})
                return self.send(200, {"ok": True})
            except (BotError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
                return self.send(400, {"error": str(exc)})
    return Handler


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    remote_path = ROOT / "runtime" / "remote-access.json"
    remote_access = validate_remote_access(json.loads(remote_path.read_text(encoding="utf-8-sig"))) if remote_path.exists() else None
    controller = Controller()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(controller, secrets.token_urlsafe(32), args.port, remote_access))
    url = f"http://127.0.0.1:{args.port}"
    print(f"Basis dashboard: {url}\nTrading starts only when you press Start. Ctrl+C stops the dashboard and its engine.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()
        if controller.process:
            try:
                controller.process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                controller.process.terminate()
        server.server_close()


if __name__ == "__main__":
    main()
