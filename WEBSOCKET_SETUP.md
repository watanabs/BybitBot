# Basis v1.1 WebSocket update

This archive updates an existing Basis installation. Copy its matching files into
your existing BybitBot folder while the dashboard is stopped. Keep your `.env`,
`config.json`, and entire `runtime/` directory. The update deliberately excludes
these files. Never delete pending-order state or run a second copy against the
same account. Stopping the engine disables local exits and leaves holdings intact.

## Enable streaming on macOS

Open Terminal in your actual BybitBot folder:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.txt
```

Add this single line to the existing `.env`:

```dotenv
BYBIT_USE_WEBSOCKET=YES
```

Leave all other credentials and gates intact. Then, with the engine stopped:

```sh
.venv/bin/python bybit_bot.py check --mode paper
.venv/bin/python dashboard.py
```

The check requires both REST connectivity and a fresh public WebSocket quote plus
usable historical candles. It submits no orders. Select Paper first and check the
feed status before considering an exchange-order mode. Testnet and mainnet use
separate credentials. `check --mode testnet` or `check --mode live` also verifies
account authentication without submitting orders. CLI checks need the shared
engine lock, so stop the engine first.

On Windows create `.venv` with `py -3 -m venv .venv`, then replace
`.venv/bin/python` with `.venv\Scripts\python.exe`. The included launchers use
`.venv` automatically. If you start Terminal manually with `python3 dashboard.py`,
that Python may lack the dependency: use the environment's Python instead.

## Data and recovery

| Function | Transport |
|---|---|
| Best spot bid and ask | Public WebSocket `orderbook.1.BTCUSDT` |
| Confirmed 15-minute candles | Public WebSocket `kline.15.BTCUSDT` |
| Historical candles / reconnect recovery | REST |
| Exchange clock and account/instrument checks | REST |
| Place orders and reconcile pending orders/fills | REST |

The symbol and interval follow your existing config. Paper/live use
`wss://stream.bybit.com/v5/public/spot`; testnet uses
`wss://stream-testnet.bybit.com/v5/public/spot`. The public stream sends no API
credentials. Private WebSocket order/execution topics are not implemented.

The receiver runs separately from the trading loop and never writes SQLite or
places orders. Level-one snapshots are checked for valid prices, timestamps and
sequence progression. Old/replayed quotes cannot refresh freshness. Only
`confirm=true` candles are accepted, and repeated completed bars are deduplicated.
REST provides the EMA warm-up history, then repairs missing candles/reconnects.
Existing gap/staleness checks and startup signal suppression are retained.

Receive age and exchange timestamp must both remain within five seconds. On a
stale/disconnected stream, entries pause. The engine attempts fresh REST quotes
to monitor local price-based, holding-time, risk-limit and manual exits. A REST
failure prevents those exits; fallback cannot guarantee execution. Bearish candle
exits resume after candle recovery. Heartbeats run every 20 seconds; failed or
stalled connections reconnect with backoff, resubscribe and reseed historical data.

Normal streaming operation checks quotes/exits at most twice per second. This is
not 10ms order execution: REST processing, history recovery, pending orders and
errors can delay the loop. Pending orders keep the original polling cadence and
reconciliation safeguards. Strategy entries still require completed candles.
The dashboard polls the engine every 2.5 seconds and reports feed age and fallback.

Set `BYBIT_USE_WEBSOCKET=NO` and restart to use the original REST transport.
This environment switch does not change the strategy/configuration signature or
erase inventory, allocation, trade history or pending-order state. The demo mode
ignores it. Stops remain local and need an online engine; no exchange-held stops
were added and no profit claim is made.

## Troubleshooting

- Missing dependency: install requirements using the same Python as the dashboard.
- macOS TLS certificate failure: run `Install Certificates.command` inside
  Applications/Python for your Python version. Keep TLS verification enabled.
- No fresh quote within 15 seconds: inspect network, subscription and endpoint
  access; the check fails rather than claiming streaming works from REST alone.
- Gap/reconnect during history recovery: entries defer until REST reseeding works.
- HTTP 403/429 or other status: the bot now reports the status without exposing
  headers, response bodies or secrets. Verify account/endpoint access and limits.
- Unknown order acceptance: retain runtime state; never blindly resubmit an order.

The update was tested with websocket-client 1.9.2. Public exchange connectivity,
authenticated trading and profitability remain subject to verification in your
own environment; read VALIDATION.md for the actual test record.

Official references:
- https://bybit-exchange.github.io/docs/v5/websocket/public/orderbook
- https://bybit-exchange.github.io/docs/v5/websocket/public/kline
- https://bybit-exchange.github.io/docs/v5/ws/connect
- https://websocket-client.readthedocs.io/en/latest/app.html
- https://docs.python.org/3/using/mac.html
