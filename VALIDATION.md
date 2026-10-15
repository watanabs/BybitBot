# Validation record

Validated on macOS with Python 3.14.2. The application targets Python 3.11+.

- 98 automated tests passed: risk sizing, minimum order skips, daily/drawdown
  halts, pause behavior, partial fills, fee accounting, duplicate prevention,
  pending-order restart recovery, SQLite transaction rollback, an end-to-end
  synthetic buy/sell round trip, past-only features, model restrictions, HMAC
  query signing, localhost origin/session protection, sanitized connection
  diagnostics, public subscriptions, receive/exchange timestamp freshness,
  replayed quote rejection, candle deduplication, reconnect generation guards,
  candle bootstrap caching, heartbeat/shutdown behavior, entry blocking and
  REST fallback triggering a simulated stop exit.
- websocket-client 1.9.2 was installed in an isolated project environment.
- A public mainnet spot WebSocket connection, subscription acknowledgement and
  fresh bid/ask snapshot were verified against Bybit. TLS verification remained
  enabled; the diagnostic process used the existing system CA file. No API
  credentials were supplied and no orders were placed in this test.
- Python compilation and JavaScript syntax checks passed.
- The browser dashboard was checked at its available narrow viewport. Overview,
  starting/stopping the offline demo, pausing entries while the engine remained
  running, and the research comparison were verified through the visible UI.
- The demo model is labeled SYNTHETIC DEMO and ineligible for live use. It did
  not outperform the baseline in the included untouched synthetic test segment.
- Public REST time synchronization still timed out in the execution environment.
  The full REST bootstrap plus streaming engine path could not be verified live.
  Confirmed-candle handling and reconnect recovery were tested with fixtures,
  not a complete live candle lifecycle or an exchange outage.
  Testnet authentication, live authentication, real order acceptance, and real
  fill/fee reconciliation have not been verified against an account.
- No real-money orders were submitted. No API credentials are packaged.

These checks establish selected software behavior, not strategy profitability
or production readiness. Stops and targets remain local to the running engine.
Review README for the operational limits and research simulation assumptions.

## Pair selector validation (v1.2, 7 October 2026 Philippine time)

- Added tests for per-venue activity ranking, quote precision, malformed and
  nonfinite market data, inactive/stablecoin filtering, cache/refresh behavior,
  and clearly labeled offline candidate fallback.
- Pair changes were tested against running engines/research, holdings in another
  mode, dust, pending orders, invalid symbols, venue-validation failure, same-pair
  preservation, archive retention, and model-filter reset. A PEPE-symbol Demo
  completed synthetic buy/sell fills. Old real-history metadata is rejected for
  a newly selected pair.
- JavaScript syntax checks passed. In an isolated, credential-free UI test, the
  selector showed the candidate list, saved SOLUSDT, updated the chart label and
  button, and left the engine stopped. The preview explicitly shows offline
  test data, not a real-time ranking or market price.
- The public REST ticker request timed out here. Live ranking retrieval and
  non-demo venue validation could not be verified against Bybit in this run;
  fixture tests cover their success/error paths. No credentials or real orders
  were used. Check Refresh trending pairs from the user's working connection.
