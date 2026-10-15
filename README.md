# Basis — Bybit spot trading workspace

Basis is a local Python project with a browser dashboard, an EMA trading engine,
persistent SQLite accounting, and an experimental offline learning pipeline.
Python 3.11 or newer is required. Offline demo and REST operation use the standard
library. Optional WebSocket market data requires installing requirements.txt.

This release is software for testing and supervised operation. Its strategy
has not demonstrated profitability on real Bybit data. Included prices and
research reports are clearly labeled **SYNTHETIC DEMO**.

## Start here

Extract this folder. On your Mac, open Terminal in the folder and run:

```sh
python3 dashboard.py
```

The dashboard opens at **http://127.0.0.1:8765**. If a browser does not open, visit
that address yourself. `Start_Basis.command` is also provided for macOS;
`Start_Basis.bat` is provided for Windows with Python installed.

Select **Offline demo**, then press **Start Demo bot**. Synthetic candles advance
one bar per engine tick. It does not contact Bybit or spend money. The bot waits
for a new completed-candle crossover, so it will not immediately buy on startup.
The preview chart shown before starting also contains synthetic prices.

Use **Pause new buys** to stop new buys while retaining exit monitoring. Use
**More actions → Stop bot** to end the process; this leaves holdings unchanged and disables
local exits. **Sell bot holdings** in Trades requests sells of tracked
holdings and pauses future entries. Exchange minimums can leave residual dust.

Overview, Trades, Strategy, and Settings are hash-routed destinations with labeled
phone navigation. Viewing another mode never controls the running bot; use
**View running bot** to restore its controls. Connection loss labels cached data
**Last known** and locks actions until a successful update. Settings explains
edit blockers and requires reviewing the journal/archive consequence before Save.
The [UI/UX acceptance record](docs/UIUX_ACCEPTANCE.md) contains fixture test results,
desktop/mobile screenshots, and physical iPhone Safari checks still pending.

If port 8765 is already in use:

```sh
python3 dashboard.py --port 8766
```

Keep this server bound to loopback. For private access from your other devices,
use `Start_Basis_Remote.bat` and follow [the Tailscale setup](TAILSCALE_SETUP.md).
It uses private HTTPS Serve with a specific hostname and account check. The
server blocks unexpected Host headers and cross-origin control requests, uses
a session token, and never serves `.env` or credentials.

## Modes

| Mode | Prices | Fills | Credentials |
|---|---|---|---|
| demo | Generated offline | Simulated | None |
| paper | Bybit mainnet public market data | Simulated | None |
| testnet | Bybit testnet | Testnet exchange orders | Testnet HMAC key |
| live | Bybit mainnet | Real exchange orders | Mainnet HMAC key and local gates |

Paper prices require an accessible Bybit API connection. Paper fills apply an
adverse slippage assumption and the configured fee reserve; they do not simulate
an entire order book. Testnet liquidity and results differ from mainnet.

No live orders were submitted during project creation. API credentials are not
included. Private account authentication and real fills need account-level
verification with your own credentials.

## Strategy and controls

The Market overview chart has its own viewing interval selector: 1 second,
30 seconds, 1/3/5/15/30 minutes, 1/4 hours, and 1 day. Changing the view does
not change the trading candle interval or send orders. In Paper/Live/Testnet,
minute-and-longer views load public spot candle history even while the engine
is stopped. The current candle can still change. Short views sample public
prices about once per second and build up history while you watch, with no
invented history across gaps. They are price samples, not exchange candles.
Demo remains synthetic; short demo views collect prices at engine ticks.
Viewing history is kept in memory and starts fresh after a dashboard restart.

The baseline uses 12- and 26-period EMAs on completed 15-minute candles. A bullish
crossover proposes a buy. A bearish crossover proposes a sell. Existing holdings
are also checked for stop loss, take profit, loss thresholds, and maximum holding
time. It is spot only: long or flat, no borrowing and no short selling.

The initial configuration is an example for testing, not an optimized strategy:

| Setting | Initial value |
|---|---|
| Pair | BTCUSDT |
| Allocated budget | 100 USDT |
| Maximum buy order | 20 USDT |
| Planned risk allowance per entry | 0.5% of allocated equity |
| Maximum entry exposure | 25% of allocated equity, including retained dust |
| Stop / take profit | 2% / 4% relative to cost basis |
| Daily loss threshold | 2%, resets at UTC midnight |
| Drawdown threshold | 5% from the recorded equity peak; remains latched |
| Maximum daily entries | 10 |
| Cooldown after selling | 180 seconds |
| Maximum holding period | 24 candles |
| Fee reserve | 0.2% per side |
| Slippage tolerance/model | 0.20% per side |

Sizing includes a fee and slippage allowance. If a permissible order is below the
exchange minimum, the entry is skipped. The bot checks actual private-account
taker fees before starting testnet/live and refuses to start if they exceed the
configured fee reserve. These are estimated risk limits, not guaranteed losses.

**Important operational limit: exits in this release are local. There are no
exchange-held protective stop orders.** Stops and targets require this Python
process, the computer, and its network connection to remain online. Gaps,
slippage, API outages, rejected orders, and partial fills can exceed planned loss
limits. Native exchange protection is a future improvement, not an implemented
feature. The live activation gates require acknowledging this limitation.

The engine manages only its tracked inventory and allocated capital. Its equity
is not your entire Bybit account equity. Use a dedicated spot subaccount and do
not manually trade, withdraw tracked coins, share the allocation with other bots,
or use derivatives/margin in that subaccount while it runs. The bot refuses
borrowed base/quote balances but does not comprehensively audit every account
product. Disable third-coin fee discounts: this release supports fill fees paid
in the pair's base or quote coin. Unrecognized fees keep reconciliation locked.

## Coin-pair selector (v1.2)

Use **Choose pair** under Workspace mode to select another USDT spot pair.
The bot still runs one pair and one position at a time; it does not rotate coins
or run a multi-coin portfolio automatically.

- **Refresh trending pairs** fetches public instrument listings and ticker
  snapshots from Bybit mainnet (Demo/Paper/Live) or testnet (Testnet).
- Up to 25 active USDT spot pairs are ranked by 24-hour quote turnover.
  Nontrading pairs, invalid/empty quotes, and common stablecoin bases are excluded.
  This is an activity ranking, not a profitable-trade recommendation.
- Candidate symbols include BTC, ETH, SOL, XRP, DOGE, ADA, LINK, AVAX, SUI,
  PEPE, and BONK against USDT. Their listing is checked before a non-demo pair
  change. Candidates never receive fabricated activity or price figures.
- Snapshots are cached per venue for up to five minutes. Refresh requests a new
  snapshot. A failed fetch explicitly shows **live ranking unavailable**.
- Stop the engine and research first. Every mode must have no holdings, dust,
  or pending orders. The backend enforces this, including another CLI process's
  installation lock; switching cannot abandon an old tracked position.
- A changed pair archives flat databases/journals and resets allocation
  accounting using the existing budget. It turns the model filter off. Selecting
  the same pair does not reset state. A failed venue validation preserves config
  and journals. The engine never starts automatically after selection.
- The selected pair drives REST calls, public WebSocket subscriptions, sizing,
  fee checks, reconciliation, chart labels, and research signatures. Small coin
  quotes and chart labels retain decimal precision rather than rounding to zero.
- Fetch new market history for the selected pair before training/replaying it:
  `.venv/bin/python research.py fetch --csv research/market.csv --count 20000`.
  Real-history metadata for another pair is rejected. Synthetic practice data
  remains synthetic and can never qualify a model for live use.

**Updating your working installation:** unzip `Basis_Coin_Pairs_Update.zip` and
copy the contents of its `BybitBot` folder into your existing project folder,
replacing matching code files. The update excludes `.env`, `config.json`, and
`runtime/`. Preserve those, `.venv`, and the existing research data. Restart the
dashboard with `.venv/bin/python dashboard.py`. Choose a pair and use Paper first.
Do not run the update folder as a separate incomplete project.

## WebSocket upgrade (v1.1)

This upgrade streams public spot bid/ask prices and completed candles. Orders,
account checks, time synchronization and fill reconciliation remain on REST.
Private order/execution WebSockets are not implemented in this release.

Stop the dashboard before copying the update's matching files into your existing
BybitBot folder. **Preserve `.env`, `config.json`, and all of `runtime/`.** Do not
start another project copy against the same account. Holdings stay in Bybit;
local exits are inactive while the engine is stopped.

In Terminal inside BybitBot:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.txt
```

Add `BYBIT_USE_WEBSOCKET=YES` to your existing `.env`, retaining credentials and
live gates. Then check public connectivity without placing orders:

```sh
.venv/bin/python bybit_bot.py check --mode paper
.venv/bin/python dashboard.py
```

The launchers automatically use `.venv` if it exists. On Windows create the
environment with `py -3 -m venv .venv` and replace `.venv/bin/python` with
`.venv\Scripts\python.exe`. Always run the dashboard and checks with the Python
environment that contains the dependency. Select **Paper** first and check that
the dashboard says **WebSocket connected**. An offline demo stays synthetic.

The engine checks fresh streamed quotes at most twice per second in normal
operation. Entry signals still use completed 15-minute candles by default. REST
calls, history recovery, pending orders and failures can delay exit checks; this
is not a subsecond execution guarantee. The dashboard refreshes every 2.5 seconds.

Quotes older than five seconds or an interrupted stream pause new entries. The
engine attempts fresh REST quotes for local price, holding-time, risk-limit and
manual exits. If REST also fails, those exits cannot run. Candle-based exits
resume after candle recovery. Reconnects resubscribe and reseed historical candles
through REST. Unknown order acceptance retains its existing reconciliation lock.
The transport change does not modify strategy settings or reset account state.

Set `BYBIT_USE_WEBSOCKET=NO` and restart to return to REST polling. The upgrade
does not install exchange-held stops or establish strategy profitability.
Detailed transport behavior and troubleshooting are in `WEBSOCKET_SETUP.md`.

## Bybit connection and live setup

Copy `.env.example` to `.env` and enter credentials **locally**. Never paste API
secrets into chat, browser fields, source code, a public repository, or an upload.
Use a system-generated HMAC API key with the necessary account-read and spot
trade permissions. Do not grant withdrawal permission. Configure an IP allowlist
where practical. Testnet and mainnet credentials are separate.

Read-only connectivity check:

```sh
python3 bybit_bot.py check --mode paper
python3 bybit_bot.py check --mode testnet
```

After testnet verification, mainnet requires these local environment settings:

```dotenv
BYBIT_API_KEY=your_mainnet_key
BYBIT_API_SECRET=your_mainnet_secret
BYBIT_ENABLE_LIVE=YES
BYBIT_ACK_LOCAL_EXITS=YES
```

Restart the dashboard after changing `.env`. Select Live and press Start; the
interface requires typing LIVE. You can also deliberately start from Terminal:

```sh
python3 bybit_bot.py check --mode live
python3 bybit_bot.py run --mode live
```

The software does not transfer funds, create accounts, or withdraw money. The
default API domains are Bybit global mainnet and testnet. Account-specific
regional endpoints are not implemented in this version. If your account or
region cannot access those endpoints, resolve product/endpoint compatibility
before using the bot.

## Persistence, recovery, and controls

Each mode/pair has a separate database in `runtime/`. State, confirmed-fill
accounting, and journal events are committed transactionally. One process lock
prevents competing engines in the same installation. Do not run another copy
of the project with the same account/allocation.

The engine records a unique order intent before submitting an exchange order.
After a timeout it queries the existing order instead of blindly submitting
another. It reconciles terminal orders using actual cumulative quantity, value,
and base/quote fees. A partially filled, canceled order retains only its actual
fill. Synthetic fills are also persisted so restart recovery is deterministic.

If an order cannot be found, fee details are unavailable, or wallet inventory
differs, the engine leaves the pending intent locked and requires manual review.
This can temporarily prevent exit management. Inspect the order ID in Bybit and
the journal; do not clear pending state or delete its database merely to restart.
The release deliberately has no automatic "forget unknown order" control.

Small unsellable residual balances remain in `dust_qty`/`dust_cost` and total
equity. They are combined with a later purchase when entry conditions permit.
They cannot be individually protected if below the exchange's sell minimum.

The settings panel only edits selected limits while all engines are stopped and
all mode databases have no holdings, dust, or pending orders. Flat databases and
journals are archived before the allocation is reset. Other settings can be
edited in `config.json` before first use. Changes to account keys or configuration
do not silently overwrite an existing database context.

CLI commands:

```sh
python3 bybit_bot.py run --mode demo
python3 bybit_bot.py run --mode paper
python3 bybit_bot.py run --mode testnet
python3 bybit_bot.py run --mode paper --once
python3 bybit_bot.py status --mode paper
python3 bybit_bot.py flatten --mode paper
```

The CLI `status` command currently requires the engine lock; use the dashboard
for status while an engine is running. A file named `runtime/STOP` pauses entries;
removing it resumes entry evaluation. `runtime/FLATTEN` requests a flatten from
the running engine. Ctrl+C or closing the dashboard stops its owned engine and
leaves exchange holdings in place. No service auto-start is installed.

## Learning and historical replay

The learner is a small regularized logistic model implemented in Python. It
estimates whether a baseline bullish entry would produce a positive net result
under the simulated stop, target, holding horizon, and bearish exit rules.
Inputs are past returns, EMA separation, recent volatility, and relative volume.
Its output filters proposed entries; it cannot modify risk limits or create
orders independently.

Training uses the earliest 60% of candles. Validation uses a later segment to
choose one of four thresholds. Testing uses the final untouched segment. A gap
of holding-horizon + 1 candles separates the periods; training labels cannot
extend into validation. Feature scaling uses training samples only. The model is
not automatically retrained or replaced while an engine runs.

Explore the included demo data from Strategy lab, or use:

```sh
python3 research.py demo-data
python3 research.py backtest --csv research/demo.csv
python3 research.py train --csv research/demo.csv
```

Download real public candles and evaluate them:

```sh
python3 research.py fetch --csv research/market.csv --count 20000
python3 research.py backtest --csv research/market.csv
python3 research.py train --csv research/market.csv
```

Input CSV columns are timestamp in milliseconds, open, high, low, close, volume.
The loader requires positive, consistent OHLC values and contiguous, increasing
timestamps. Exports include source metadata and a checksum. Backtest uses next-bar
entries, adverse slippage and fees, and stop-first execution when a candle touches
both stop and target. It assumes ideal protective execution with candle-close
loss-limit checks; online polling, bid/ask spreads, order-book depth, exchange lot
rules, dust, and network outages are not fully modeled. Replay and live results
therefore need not match. Buy-and-hold uses the full allocation and has different
exposure from the bot.

`research/model.json` and `research/training.json` record the coefficients and
evaluation. A model can be used in demo/paper/testnet by enabling `model_filter`
while flat. Its strategy/configuration signature must match. Live model use is
blocked unless the data is a verified local Bybit mainnet export and the training
screen passes: positive validation results with at least 5 trades; at least 20
test trades; positive test P&L above baseline; and no higher test drawdown. This
screen is an implementation rule, not statistical proof or a profit guarantee.
Synthetic models always fail live eligibility.

The initial model and reports were generated from synthetic prices. No real-data
performance, robust statistical significance, continuous adaptation, news model,
or production model monitoring is claimed. Changing costs or strategy settings
requires retraining a matching model.

## Files and validation

| File | Purpose |
|---|---|
| `bybit_bot.py` | Bybit adapter, strategy, risk gates, accounting, CLI |
| `bybit_stream.py` | Public spot quote/candle stream and recovery cache |
| `markets.py` | Public market discovery and activity ranking |
| `requirements.txt` | Optional WebSocket dependency |
| `WEBSOCKET_SETUP.md` | Upgrade instructions and transport limits |
| `dashboard.py` | Local server, process controls, protected HTTP API |
| `web/` | Responsive browser interface and charts |
| `research.py` | Historical export, replay, experimental model |
| `config.json` | Strategy and allocation settings |
| `.env.example` | Credential and live-gate template |
| `tests/test_bot.py` | Risk, reconciliation, learning, and HTTP security tests |
| `tests/test_stream.py` | Stream freshness, recovery, and order-gating tests |
| `research/demo.csv` | Reproducible, explicitly synthetic demonstration prices |
| `runtime/` | Private state, SQLite journals, pause flags, and logs |

Run the checks:

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile bybit_bot.py bybit_stream.py dashboard.py research.py
node --check web/app.js
```

Node is only needed for the optional JavaScript syntax check, not normal operation.
Tests use temporary databases, fake API responses, and synthetic data. They cover
order timeout recovery, duplicate-fill prevention, partial fills, fees, risk and
loss gates, an offline buy/sell round trip, chronological features, model
restrictions, and localhost control security. They do not establish profitability
or prove compatibility with an authenticated Bybit account.

## Official references

- [Bybit V5 authentication](https://bybit-exchange.github.io/docs/v5/guide)
- [Order creation and acknowledgement](https://bybit-exchange.github.io/docs/v5/order/create-order)
- [Order status and cumulative fee details](https://bybit-exchange.github.io/docs/v5/order/open-order)
- [Spot instrument limits](https://bybit-exchange.github.io/docs/v5/market/instrument)
- [Wallet balance](https://bybit-exchange.github.io/docs/v5/account/wallet-balance)
- [Time-series validation concepts](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)

The time-series reference explains the validation concept; this project does not
depend on scikit-learn. Review API changes before using a release with real money.
