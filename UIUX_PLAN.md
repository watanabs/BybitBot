# Basis UI/UX enhancement plan and Codex handoff

Prepared 13 October 2026, Asia/Manila. This document plans the work; it does not
implement the redesign or authorize real-money transactions during testing.

## Outcome

Make Basis easy for a beginner to navigate on an iPhone, while retaining a useful
desktop dashboard. Within a few seconds, the user should understand which bot is
running, whether the displayed data is current, whether money is simulated or
real, and how to pause new entries. Keep the existing dark green identity, with
less decorative copy, more readable text, and clear interaction feedback.

## Current project and review evidence

- Workspace: `C:\Users\thean\Downloads\BybitBot`.
- Frontend: `web/index.html`, `web/style.css`, and `web/app.js`; vanilla HTML/CSS/JS.
- Backend: `dashboard.py`; market charts: `chart_data.py`; trading:
  `bybit_bot.py` and `bybit_stream.py`.
- Local address: `http://127.0.0.1:8765/`.
- Private address: `https://nyarks.tail256154.ts.net/`, through Tailscale Serve.
- Review covered source, rendered navigation, settings, and journal at an
  emulated 390 × 844 browser viewport. It was not a physical iPhone Safari test.
- A Paper engine was running during this review. A fresh browser tab initially
  displayed Demo data while its header reported Paper running. Recheck current
  runtime state before implementation; it can change independently of this plan.
- Baseline phone screenshot: `runtime/uiux-before-390.png`.

### Problems to address

| Current behavior | Effect | Priority |
|---|---|---|
| Phone layout keeps a 60 px sidebar and hides navigation text | Less usable width; unfamiliar icons are hard to identify | P0 |
| New tab defaults to Demo even when another mode is running | Demo balances and running Paper/Live status can appear together | P0 |
| Pause/Stop remain enabled while viewing a different mode | The action can affect a bot different from the displayed portfolio | P0 |
| Settings button is 34 × 34 px; chart selector 30 px high; engine buttons about 36 px high | Small touch targets | P0 |
| Much supporting text is 8–11 px; settings inputs are 11 px | Poor readability and potential Safari focus zoom | P0 |
| Controls follow the chart and risk panel far down the page | Important actions are hard to reach quickly | P0 |
| Connection errors leave previous state and controls visible | Old values may be mistaken for current information | P0 |
| Five-column journal requires horizontal scrolling | Decisions are hard to scan on a phone | P1 |
| Chart is a display-only canvas | No touch inspection of a historical price/time | P1 |
| Large introduction repeats on Journal and Strategy | Key content is pushed down on every screen | P1 |
| Settings submission has no explicit in-flight lock | Repeated taps can submit repeated requests | P0 |

## Navigation and screen design

Use four consistent destinations: **Overview, Trades, Strategy, Settings**.
Keep a labeled sidebar on wide desktop screens. On phones, replace it with a
bottom navigation bar that includes both icons and readable labels. Use a
compact top header with the screen name, running mode, and connection status.
Avoid an icon-only tablet rail as the only navigation explanation.

Use hash routes, such as `#overview` and `#trades`, so refresh and the browser Back
button restore the destination without requiring new backend routes. Preserve
per-screen scroll position where practical. Selecting a destination must not
start or stop trading. Settings should be a proper destination, not a hidden
gear-only feature; keep destructive confirmations in dialogs.

### Overview

Phone content order:

1. Compact engine and mode status, including **Paper / simulated orders** or
   **Live / real money**. Keep this distinction visible during navigation.
2. Pair and viewing-mode controls, with a clear explanation when locked.
3. Two compact primary metrics: **Bot equity** and **Total P&L**, labeled in USDT.
   Exposure and drawdown remain available immediately below or in a details row.
4. Full-width price chart and touch-friendly interval controls.
5. Current position and risk summary, with additional detail expandable.
6. Latest meaningful decisions and a shortcut to Trades.

Remove the large marketing-style hero from working screens. At 390 × 844, the
chart should begin within the first screen. Keep the primary engine action
reachable in a compact action bar above bottom navigation, with enough content
padding that neither bar covers information. The action bar may collapse while
a sheet or keyboard is open; it must never compete with confirmation controls.

Use **Start Paper bot**, **Pause new buys**, or **Resume new buys** as the main
button, according to confirmed server state. Show **Stop bot** under an explicit
More actions menu, reachable within two taps. Keep **Sell bot holdings** in the
position/Trades controls, visually separated from routine navigation. All modes
must remain available, including Offline demo and Testnet.

### Trades

Use event cards on phones and a table on desktop. Each card shows time, mode,
event type, pair, reason, and relevant quantity/value. Expand a card for details.
Provide All / Trades / Signals / Errors filters and a clear empty state.
Filtering is over the latest returned events; do not imply complete history.

Retain CSV export with the truthful label **Export latest 100 events** (or the
actual returned limit). Put raw engine logs in an expandable Advanced section.
Confirmed fills must remain distinct from submitted orders and pending requests.

### Strategy

Rename user-facing Strategy lab to Strategy while retaining its functionality.
Explain the current EMA rule and distinguish the **15-minute trading interval**
from the independently selected chart view. Summarize the latest decision and
its reason using available server data. Do not invent a next-buy countdown or
present a completed candle as an instruction to trade immediately.

Make replay and model training secondary tools, with clearer data-source labels,
progress, result explanations, and expandable advanced statistics. Preserve
synthetic-data labels, chronological validation, and existing model eligibility.
Never label an experimental model as profitable or automatically qualified.

### Settings

Group fields into Allocation, Order limits, Risk limits, and Advanced model
options. Use one column on phones, explicit units, short field explanations,
inline errors, and a visible Save button with a submitting state. Keep entered
values on failure and confirm before discarding unsaved edits.

When editing is blocked, show values read-only and explain the actual known
reason: running engine/research, holdings, dust, or pending orders. Backend checks
remain authoritative. Do not claim all modes are flat from the selected mode's
state alone. If precise read-only edit eligibility needs additional metadata,
add a minimal server response that checks the existing rules without side effects.

Saving can archive flat journals and reset allocation accounting; explain this
consequence before submission. Preserve existing strategy values and constraints.
Do not add a stop-and-save shortcut that quietly stops an active engine.

## Interaction and state requirements

### Mode and action context — P0

- On first load, discover server state before rendering actionable controls.
  Prefer displaying the running mode when one exists, unless the user explicitly
  requested another viewing mode. With no running engine, use a saved viewing
  preference or default to Paper. A preference never authorizes starting a bot.
- Always distinguish **Viewing: Demo** from **Running: Paper** when they differ.
  Provide **View running bot**. Disable engine-changing controls in that mismatched
  view; do not silently send a global Pause/Stop against the other mode.
- Guard against another device changing the active bot during an operation.
  Use a narrowly scoped expected-mode check in `dashboard.py` for Pause, Resume,
  and Stop if needed: reject a stale action context before any mutation, and
  refresh the UI. Preserve Flatten's existing mode check. This is control-context
  validation, not a change to the strategy or order execution.
- Keep exact **LIVE** acknowledgement for starting real trading and **SELL** for
  live liquidation. Show selected mode and pair inside the confirmation itself.
  Stop confirmation must explain that holdings remain and local exits stop.
- An action initially shows **Requested**. Show completion only after server
  state confirms it. Disable duplicate submissions; never automatically retry a
  trading/control POST or queue one for later delivery after a network failure.

### Connection and freshness — P0

Distinguish dashboard reachability, engine state/heartbeat, and market freshness.
A public Bybit chart does not establish authenticated account connectivity.
Show the latest successful update and label cached values **Last known** when
requests fail. Replace a stale green connection indicator immediately on failure;
derive engine/quote freshness from existing timestamps and transport rules.

On lost dashboard connection, disable consequential actions and offer Retry.
On 403/session failure, explain that Tailscale must be connected with the allowed
account and offer Reload session. Do not expose tokens or credentials. Reconcile
state after Safari returns from screen lock or backgrounding, using visibility
and page lifecycle events. Recover display polling with bounded backoff and
avoid overlapping status requests or out-of-order responses. Stop unnecessary
chart work in hidden views; never change server-side engine monitoring because
the browser is hidden. Avoid screen-reader announcements on every price tick.

### Interactive charts — P1

Provide interval chips for common views (1s, 30s, 1m, 5m, 15m, 1h) and a More
selector retaining every currently supported interval. Touch or drag to inspect
time and price with a crosshair/readout; support mouse and keyboard equivalents.
Vertical gestures must still scroll the page. Include a reset/latest action and
a text-accessible latest value and timestamp.

Keep the truthful distinction between sampled sub-minute prices and exchange
candle closes. Render only available points, preserve gaps, and show loading,
unavailable, and collecting-samples states. Current chart data supplies time and
close, not full OHLC: do not fabricate candlesticks, historic EMA overlays, or
fills. Display stop/target guides only if exact, applicable levels are available
from authoritative engine data; otherwise omit them from this release.

## iPhone and accessibility requirements

- Full usable screen width on phones; no horizontal page overflow from 320 to
  430 CSS px. A deliberate scrollable chart-interval row is acceptable.
- Design touch controls around a minimum 44 × 44 CSS px hit area; use readable
  16 px input text and approximately 15–16 px body copy. Labels and critical
  status must not shrink into 8 px text to fit.
- Support notch/home-indicator safe areas using `env(safe-area-inset-*)`, dynamic
  viewport height, and adequate scroll padding for fixed navigation.
- Dialogs/sheets remain scrollable with visible Close/Cancel controls and an
  accessible Save/Confirm button when Safari's keyboard is open.
- Support portrait and landscape; preserve browser zoom. Respect reduced motion.
  Use restrained feedback transitions without flashing market ticks.
- Use semantic navigation, active-page announcements, useful button names,
  keyboard focus, focus restoration, and labeled form errors. Native `<dialog>`
  behavior can be retained where suitable. Essential information must not require
  hover or depend on color alone.
- Target WCAG 2.2 AA contrast: 4.5:1 for normal text and 3:1 for large text and
  relevant non-text UI components. Check actual colors rather than assuming the
  existing green/dark palette passes.

The 44 px web hit-area goal is a product design choice inspired by Apple's
[44 × 44 pt button guidance](https://developer.apple.com/design/human-interface-guidelines/buttons).
It exceeds WCAG 2.2's [24 CSS px minimum with exceptions](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum);
do not describe 44 px as the WCAG AA minimum. Use the
[WCAG 2.2 standard](https://www.w3.org/TR/WCAG22/) for accessibility validation.

## Implementation sequence and boundaries

1. **P0: Clear, usable foundation.** Refactor styles into readable sections and
   shared tokens. Implement navigation, compact layout, readable forms, mode
   context, freshness, action locking, confirmations, and connection recovery.
2. **P1: Useful interaction.** Add chart inspection, phone trade cards/filters,
   simplified Strategy, explanatory risk details, and result feedback.
3. **Release verification.** Check desktop, phone layouts, accessibility, async
   state transitions, existing backend checks, and private HTTPS access. Collect
   before/after screenshots and document any physical-device checks still needed.

Prefer the current vanilla frontend and same-origin API. Extract small JS modules
only when they improve maintainability, and serve any new assets explicitly in
`dashboard.py` under the existing Content Security Policy. Avoid a framework/build
pipeline migration, external CDN scripts, or inline scripts/styles that require
weakening CSP. Use local SVG icons rather than emoji as navigation controls.

Preserve Tailscale HTTPS, owner identity checks, loopback binding, Host/Origin
validation, session tokens, credential handling, risk gates, state journals,
chart intervals, and existing order behavior. Never edit `.env`, allocation or
strategy configuration, saved holdings, or research results as part of UI work.
Use an isolated demo/test dashboard for verification. Do not stop or restart an
active real-money engine, submit real orders, or rewrite a production journal.
Do not rely on inspecting private credentials to build interface fixtures.

Exclude manual Buy/Sell buttons, automatic live startup, profitability promises,
public hosting, service-worker caching of trading state, account transfers,
strategy optimization, and new notification subscriptions from this release.

## Acceptance checklist for Codex

- At 320, 375, 390, and 430 px widths, all four labeled destinations are usable;
  there is no page-wide sideways scroll. Check 390 × 844 and 844 × 390, plus
  desktop 1280 × 800 and 1440 × 900.
- In the 390 × 844 overview, mode, bot status, main action, and the beginning of
  the chart are visible without a long initial scroll. Fixed bars obscure no
  content, including the last trade card and form actions.
- Fresh-tab startup while Paper or Live is running shows a coherent context.
  Explicitly viewing Demo while another mode runs shows a mismatch and cannot
  pause/stop that other mode. Another-device mode changes reject stale actions.
- Changing chart interval never changes strategy settings or starts trading.
  All existing intervals remain available; touch inspection reads actual data.
- A repeated tap produces one request. Slow requests, rejected edits, missing
  session, lost connection, and uncertain acknowledgements show truthful states.
- Reload, browser Back, and foreground recovery preserve safe viewing state and
  resynchronize status. No preference or reconnect triggers a control POST.
- Settings and confirmation sheets work with the phone keyboard, keyboard-only
  navigation, and VoiceOver. Live confirmations retain the required words.
- Trades are readable without a wide table on a phone, filters/empty states work,
  CSV export remains accurate, and logs remain available on demand.
- Exercise offline demo, running Paper, entries paused, loss gate triggered,
  pending order, stopped with holdings/dust, unavailable chart, and connection
  failure using fixtures or isolated demo processes; do not create real trades.
- Run existing Python tests and JS syntax checks. Add targeted behavioral tests
  for mode mismatches, stale requests, duplicate submissions, and recovery;
  avoid tests that merely assert the stylesheet contains chosen values.
- Verify the private HTTPS dashboard in a browser. Test on an actual iPhone
  Safari over Tailscale, including lock/unlock, portrait/landscape, and keyboard
  behavior. If physical iPhone control is unavailable, explicitly leave those
  checks pending for the user; emulation alone is not proof of Safari support.

## Copyable Codex implementation prompt

Implement the UI/UX redesign in `UIUX_PLAN.md` in this BybitBot workspace. Begin
with P0 navigation, iPhone layout, clear viewing-versus-running mode, safe action
context, readable forms, and connection recovery; then complete P1 interactions.
Keep the dark Basis identity and existing vanilla frontend. Preserve Tailscale
HTTPS, authentication, trading strategy, risk limits, configuration, and journals.
Do not place real orders or interrupt an active real-money engine during testing.
Use isolated demo/fixtures for control verification. Complete the acceptance
checklist, provide desktop/mobile screenshots, and report any actual iPhone
Safari checks that still require the user. Inspect current runtime state and
repository instructions before changing anything; this document's runtime
observations are a snapshot, not permission to change trading state.
