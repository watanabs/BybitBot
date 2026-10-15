"""Offline replay, historical-data export, and experimental logistic entry filter.

No external packages. Synthetic data is never eligible for live model use.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import time

from bybit_bot import BotError, Bybit, D, ROOT, ProcessLock, entry_qty, load_config

FEATURES = ["return_1", "return_4", "return_12", "ema_gap", "volatility_12", "volume_ratio"]
SIGNATURE_FIELDS = ["symbol", "interval_minutes", "fast_ema", "slow_ema", "stop_loss_fraction",
                    "take_profit_fraction", "fee_reserve_fraction", "slippage_percent", "max_hold_candles",
                    "risk_fraction", "max_order_usdt", "max_exposure_fraction", "daily_loss_fraction",
                    "max_drawdown_fraction", "max_daily_entries", "cooldown_seconds", "budget_usdt"]


def signature(c):
    return hashlib.sha256(json.dumps({k: str(c[k]) for k in SIGNATURE_FIELDS}, sort_keys=True).encode()).hexdigest()


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2))
    temp.replace(path)


def demo_rows(count=6000, interval=15):
    rng = random.Random(314159)
    duration = interval * 60_000
    start, price, rows = 1_735_689_600_000, 94000.0, []
    for i in range(count):
        opening = price
        drift = 0.0014 * math.sin(i / 17) + 0.0005 * math.sin(i / 81)
        price = opening * math.exp(drift + rng.gauss(0, 0.0035))
        high = max(opening, price) * (1 + abs(rng.gauss(0, 0.002)))
        low = min(opening, price) * (1 - abs(rng.gauss(0, 0.002)))
        rows.append([str(start + i * duration), str(opening), str(high), str(low), str(price),
                     str(20 + rng.random() * 80), "0"])
    return rows


class DemoAPI:
    mode = "demo"
    offset = 0

    def __init__(self, c, last_bar=None):
        self.c, self.rows = c, demo_rows(interval=c["interval_minutes"])
        self.cursor = max(c["slow_ema"] * 8, 240)
        if last_bar is not None:
            self.cursor = max(self.cursor, (last_bar - int(self.rows[0][0])) // (c["interval_minutes"] * 60_000) + 1)
        self.cursor = min(self.cursor, len(self.rows) - 1)
        self.now_ms = int(self.rows[self.cursor][0]) + c["interval_minutes"] * 60_000 + 2000

    def sync_time(self):
        pass

    def instrument(self, symbol):
        return {"symbol": symbol, "status": "Trading", "baseCoin": symbol[:-4], "quoteCoin": "USDT",
                "lotSizeFilter": {"basePrecision": "0.000001", "minOrderAmt": "5", "maxMarketOrderQty": "100"}}

    def quote(self, symbol):
        self.cursor = min(self.cursor + 1, len(self.rows) - 1)
        self.now_ms = int(self.rows[self.cursor][0]) + self.c["interval_minutes"] * 60_000 + 2000
        price = D(self.rows[self.cursor][4])
        return price * D("0.9999"), price * D("1.0001")

    def candles(self, symbol, interval, limit):
        return list(reversed(self.rows[max(0, self.cursor - limit + 1):self.cursor + 1]))


def validate_rows(rows, interval):
    if len(rows) < 200:
        raise BotError("Need at least 200 candles")
    duration = interval * 60_000
    previous = None
    for r in rows:
        stamp = int(r[0])
        o, h, low, close, volume = map(float, r[1:6])
        if not all(math.isfinite(v) for v in (o, h, low, close, volume)) or min(o, h, low, close) <= 0 or volume < 0:
            raise BotError("Invalid candle values")
        if low > min(o, close) or h < max(o, close) or low > h:
            raise BotError("Inconsistent OHLC candle")
        if previous is not None and stamp - previous != duration:
            raise BotError("CSV contains duplicate, missing, or out-of-order candles")
        previous = stamp


def read_csv(path, c):
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        required = {"timestamp", "open", "high", "low", "close", "volume"}
        if not required.issubset(reader.fieldnames or []):
            raise BotError("CSV requires timestamp (milliseconds), open, high, low, close, volume")
        rows = [[r[k] for k in ("timestamp", "open", "high", "low", "close", "volume")] + ["0"] for r in reader]
    validate_rows(rows, c["interval_minutes"])
    meta_path = path.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"source": "unverified CSV"}
    if (meta.get("source") != "SYNTHETIC DEMO" and meta.get("symbol") is not None
            and meta["symbol"] != c["symbol"]):
        raise BotError("Historical data belongs to another pair; fetch candles for the selected symbol first")
    return rows, meta


def write_csv(path, rows, metadata):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        writer.writerows([r[:6] for r in rows])
    metadata = {**metadata, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    write_json(path.with_suffix(".meta.json"), metadata)


def features_and_signals(rows, c):
    close, volume = [float(r[4]) for r in rows], [float(r[5]) for r in rows]
    af, ass = 2 / (c["fast_ema"] + 1), 2 / (c["slow_ema"] + 1)
    fast, slow = [close[0]], [close[0]]
    features, signals = {}, {}
    for i in range(1, len(rows)):
        fast.append(af * close[i] + (1 - af) * fast[-1])
        slow.append(ass * close[i] + (1 - ass) * slow[-1])
        if i < c["slow_ema"] * 5:
            continue
        returns = [math.log(close[j] / close[j - 1]) for j in range(i - 11, i + 1)]
        mean_vol = statistics.mean(volume[i - 11:i + 1])
        features[i] = [math.log(close[i] / close[i - k]) for k in (1, 4, 12)] + [
            (fast[i] - slow[i]) / close[i], statistics.pstdev(returns),
            volume[i] / mean_vol - 1 if mean_vol else 0]
        signals[i] = "BUY" if fast[i - 1] <= slow[i - 1] and fast[i] > slow[i] else (
            "SELL" if fast[i - 1] >= slow[i - 1] and fast[i] < slow[i] else "HOLD")
    return features, signals


def logistic(z):
    z = max(-40, min(40, z))
    return 1 / (1 + math.exp(-z))


def probability(model, x):
    z = model["bias"] + sum(w * (v - m) / s for w, v, m, s in zip(model["weights"], x, model["means"], model["scales"]))
    return logistic(z)


def fit(samples, iterations=400):
    x, y = [s["x"] for s in samples], [s["y"] for s in samples]
    means = [statistics.mean(v[j] for v in x) for j in range(len(FEATURES))]
    scales = [max(1e-8, statistics.pstdev(v[j] for v in x)) for j in range(len(FEATURES))]
    scaled = [[(v - m) / s for v, m, s in zip(row, means, scales)] for row in x]
    weights, bias = [0.0] * len(FEATURES), 0.0
    for _ in range(iterations):
        gw, gb = [0.0] * len(FEATURES), 0.0
        for row, target in zip(scaled, y):
            error = logistic(bias + sum(w * v for w, v in zip(weights, row))) - target
            gb += error
            for j, value in enumerate(row):
                gw[j] += error * value
        for j in range(len(weights)):
            weights[j] -= 0.08 * (gw[j] / len(y) + 0.02 * weights[j])
        bias -= 0.08 * gb / len(y)
    return {"weights": weights, "bias": bias, "means": means, "scales": scales}


def label_trade(rows, signals, i, c):
    slip, fee = float(c["slippage_percent"]) / 100, float(c["fee_reserve_fraction"])
    entry = float(rows[i + 1][1]) * (1 + slip)
    basis = entry * (1 + fee)
    stop, target = basis * (1 - float(c["stop_loss_fraction"])), basis * (1 + float(c["take_profit_fraction"]))
    end = i + c["max_hold_candles"]
    exit_price = float(rows[end][4])
    for j in range(i + 1, end + 1):
        o, high, low, _ = map(float, rows[j][1:5])
        if j > i + 1 and signals.get(j - 1) == "SELL":
            exit_price = o
            break
        # If both touched, use the stop first; candle data cannot establish event order.
        if low <= stop:
            exit_price = min(o, stop)
            break
        if high >= target:
            exit_price = target
            break
    result = exit_price * (1 - slip) * (1 - fee) / basis - 1
    return int(result > 0), result


def replay(rows, c, start=None, end=None, model=None):
    features, signals = features_and_signals(rows, c)
    begin, end = start if start is not None else c["slow_ema"] * 5 + 1, end or len(rows)
    if not 1 <= begin < end <= len(rows):
        raise BotError("Not enough candles for the selected replay period and warm-up")
    cash, qty, cost = float(c["budget_usdt"]), 0.0, 0.0
    slip, fee = float(c["slippage_percent"]) / 100, float(c["fee_reserve_fraction"])
    peak, max_dd, trades, curve = cash, 0.0, [], []
    daily_halt, dd_halt, day, baseline, day_entries, last_exit = False, False, None, cash, 0, -1e20
    entry_index, entry_price = None, 0.0
    rules = {"basePrecision": "0.000001", "minOrderAmt": "5", "maxMarketOrderQty": "100"}

    def sell(price, index, reason):
        nonlocal cash, qty, cost, last_exit
        proceeds = qty * price * (1 - slip) * (1 - fee)
        trades.append({"entry_time": int(rows[entry_index][0]), "exit_time": int(rows[index][0]),
                       "pnl": proceeds - cost, "reason": reason})
        cash += proceeds
        qty, cost, last_exit = 0.0, 0.0, int(rows[index][0]) / 1000

    for i in range(begin, end):
        stamp = int(rows[i][0])
        o, high, low, close = map(float, rows[i][1:5])
        new_day = stamp // 86_400_000
        eq_open = cash + qty * o
        if new_day != day:
            day, baseline, daily_halt, day_entries = new_day, eq_open, False, 0
        previous_signal = signals.get(i - 1, "HOLD")
        if qty and (previous_signal == "SELL" or daily_halt or dd_halt):
            sell(o, i, "bearish-cross" if previous_signal == "SELL" else "loss-limit")
        if not qty and previous_signal == "BUY" and not daily_halt and not dd_halt and day_entries < c["max_daily_entries"]:
            allowed = model is None or probability(model, features[i - 1]) >= model["threshold"]
            if allowed and stamp / 1000 - last_exit >= c["cooldown_seconds"]:
                size = entry_qty(c, rules, D(str(cash)), D(str(cash)), D(str(o)))
                if size:
                    qty, entry_index = float(size), i
                    entry_price = o * (1 + slip)
                    cost = qty * entry_price * (1 + fee)
                    cash -= cost
                    day_entries += 1
        if qty:
            basis = cost / qty
            stop, target = basis * (1 - float(c["stop_loss_fraction"])), basis * (1 + float(c["take_profit_fraction"]))
            if low <= stop:
                sell(min(o, stop), i, "stop-loss")
            elif high >= target:
                sell(target, i, "take-profit")
            elif i - entry_index + 1 >= c["max_hold_candles"]:
                sell(close, i, "holding-limit")
        equity = cash + qty * close
        peak = max(peak, equity)
        dd = 1 - equity / peak if peak else 0
        max_dd = max(max_dd, dd)
        if equity <= baseline * (1 - float(c["daily_loss_fraction"])):
            daily_halt = True
        if dd >= float(c["max_drawdown_fraction"]):
            dd_halt = True
        curve.append({"time": stamp, "equity": equity})
    if qty:
        sell(float(rows[end - 1][4]), end - 1, "end-of-test")
        peak = max(peak, cash)
        max_dd = max(max_dd, 1 - cash / peak if peak else 0)
        curve[-1]["equity"] = cash
    gain = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    loss = -sum(t["pnl"] for t in trades if t["pnl"] < 0)
    budget = float(c["budget_usdt"])
    hold_qty = budget / (float(rows[begin][1]) * (1 + slip) * (1 + fee))
    hold_final = hold_qty * float(rows[end - 1][4]) * (1 - slip) * (1 - fee)
    return {"net_pnl": cash - budget, "return_pct": (cash / budget - 1) * 100,
            "max_drawdown_pct": max_dd * 100, "trades": len(trades),
            "win_rate_pct": sum(t["pnl"] > 0 for t in trades) / len(trades) * 100 if trades else 0,
            "profit_factor": gain / loss if loss else None,
            "buy_hold_return_pct": (hold_final / budget - 1) * 100,
            "curve": curve, "trade_records": trades,
            "assumptions": "Next-bar entry; stop-first when both touched; modeled fees/slippage; ideal protective execution; no real fill guarantee; buy-and-hold uses full allocation."}


def train(rows, meta, c):
    if len(rows) < 2000:
        raise BotError("Training requires at least 2,000 contiguous candles")
    features, signals = features_and_signals(rows, c)
    horizon, n = c["max_hold_candles"], len(rows)
    cut1, cut2 = int(n * 0.6), int(n * 0.8)
    train_set = []
    for i, x in features.items():
        if i + horizon < cut1 and signals[i] == "BUY":
            y, ret = label_trade(rows, signals, i, c)
            train_set.append({"index": i, "x": x, "y": y, "return": ret})
    if len(train_set) < 25 or len({s["y"] for s in train_set}) < 2:
        raise BotError("Need at least 25 training entry signals with both winning and losing examples; fetch more history")
    model = fit(train_set)
    val_start, test_start = cut1 + horizon + 1, cut2 + horizon + 1
    if val_start >= cut2 - 50 or test_start >= n - 50:
        raise BotError("Fetch more history for this holding horizon and chronological split")
    candidates = []
    for threshold in (0.4, 0.5, 0.6, 0.7):
        m = {**model, "threshold": threshold}
        result = replay(rows, c, val_start, cut2, m)
        candidates.append((result["net_pnl"] if result["trades"] >= 5 else -1e12, threshold, result))
    _, threshold, validation = max(candidates, key=lambda v: v[0])
    model["threshold"] = threshold
    baseline = replay(rows, c, test_start, n)
    test = replay(rows, c, test_start, n, model)
    brier = []
    for i, x in features.items():
        if test_start <= i and i + horizon < n and signals[i] == "BUY":
            y, _ = label_trade(rows, signals, i, c)
            brier.append((probability(model, x) - y) ** 2)
    source_ok = meta.get("source") == "Bybit public API mainnet" and meta.get("symbol") == c["symbol"] and meta.get("interval_minutes") == c["interval_minutes"]
    eligible = source_ok and validation["net_pnl"] > 0 and validation["trades"] >= 5 and test["trades"] >= 20 and test["net_pnl"] > max(0, baseline["net_pnl"]) and test["max_drawdown_pct"] <= baseline["max_drawdown_pct"]
    model.update(version=1, features=FEATURES, config_signature=signature(c), trained_at=int(time.time()),
                 source=meta.get("source"), eligible_live=eligible, training_samples=len(train_set))
    report = {"source": meta, "config_signature": signature(c), "training_samples": len(train_set), "threshold": threshold,
              "split": {"train_end": cut1, "validation_start": val_start, "validation_end": cut2,
                        "test_start": test_start, "test_end": n, "embargo_candles": horizon + 1},
              "validation": validation, "baseline_test": baseline, "model_test": test,
              "brier_score": statistics.mean(brier) if brier else None,
              "eligible_live": eligible,
              "note": "Experimental statistical filter. Eligibility is a software screening rule, not proof of profitability. Models never update automatically during trading."}
    return model, report


def load_model(path, c, require_eligible=False):
    resolved = path.resolve()
    if not resolved.is_relative_to((ROOT / "research").resolve()) or resolved.suffix != ".json":
        raise BotError("Model must be a JSON file inside research/")
    model = json.loads(resolved.read_text())
    if model.get("version") != 1 or model.get("features") != FEATURES or model.get("config_signature") != signature(c):
        raise BotError("Model does not match strategy/configuration")
    for field in ("weights", "means", "scales"):
        if len(model[field]) != len(FEATURES) or not all(math.isfinite(float(v)) for v in model[field]):
            raise BotError("Invalid model coefficients")
    if any(v <= 0 for v in model["scales"]) or not math.isfinite(model["bias"]) or not 0 <= model["threshold"] <= 1:
        raise BotError("Invalid model scaling or threshold")
    if require_eligible and (not model.get("eligible_live") or model.get("source") != "Bybit public API mainnet"):
        raise BotError("Experimental/synthetic model cannot be used in live mode")
    return model


def predict_rows(model, rows, bar, c):
    closed = sorted((r for r in rows if int(r[0]) <= bar), key=lambda r: int(r[0]))
    features, _ = features_and_signals(closed, c)
    if len(closed) - 1 not in features:
        raise BotError("Model feature warm-up unavailable")
    return probability(model, features[len(closed) - 1])


def fetch(path, c, count):
    api, rows, end = Bybit("paper"), {}, int(time.time() * 1000)
    duration = c["interval_minutes"] * 60_000
    while len(rows) < count:
        batch = api.request("GET", "/v5/market/kline", {"category": "spot", "symbol": c["symbol"],
                            "interval": str(c["interval_minutes"]), "limit": min(1000, count - len(rows) + 1), "end": end})["list"]
        if not batch:
            break
        earliest = min(int(r[0]) for r in batch)
        if earliest > end:
            raise BotError("Historical pagination did not advance")
        for r in batch:
            if int(r[0]) + duration < int(time.time() * 1000):
                rows[int(r[0])] = r
        end = earliest - 1
        time.sleep(0.2)
    result = sorted(rows.values(), key=lambda r: int(r[0]))[-count:]
    validate_rows(result, c["interval_minutes"])
    write_csv(path, result, {"source": "Bybit public API mainnet", "symbol": c["symbol"],
                            "interval_minutes": c["interval_minutes"], "fetched_at": int(time.time())})
    return len(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["demo-data", "fetch", "backtest", "train"])
    p.add_argument("--csv", type=Path, default=ROOT / "research" / "demo.csv")
    p.add_argument("--config", type=Path, default=ROOT / "config.json")
    p.add_argument("--count", type=int, default=6000)
    args = p.parse_args()
    c = load_config(args.config)
    out = ROOT / "research"
    out.mkdir(exist_ok=True)
    if args.command == "demo-data":
        write_csv(args.csv, demo_rows(args.count, c["interval_minutes"]), {"source": "SYNTHETIC DEMO", "symbol": c["symbol"], "interval_minutes": c["interval_minutes"]})
        print(f"Synthetic demo candles written to {args.csv}")
    elif args.command == "fetch":
        if not 200 <= args.count <= 100000:
            raise BotError("count must be 200..100000")
        print(f"Fetched {fetch(args.csv, c, args.count)} candles")
    else:
        rows, meta = read_csv(args.csv, c)
        if meta.get("sha256") and meta["sha256"] != hashlib.sha256(args.csv.read_bytes()).hexdigest():
            raise BotError("CSV differs from its metadata checksum")
        if args.command == "backtest":
            report = {"source": meta, "config_signature": signature(c), "baseline": replay(rows, c)}
            write_json(out / "backtest.json", report)
            print(json.dumps({k: v for k, v in report["baseline"].items() if k not in ("curve", "trade_records")}, indent=2))
        else:
            (ROOT / "runtime").mkdir(exist_ok=True)
            with ProcessLock(ROOT / "runtime" / "bot.lock"):
                model, report = train(rows, meta, c)
                write_json(out / "model.json", model)
                write_json(out / "training.json", report)
            print(json.dumps({"training_samples": model["training_samples"], "threshold": model["threshold"], "eligible_live": model["eligible_live"], "source": model["source"]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (BotError, ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"Research failed: {exc}")
