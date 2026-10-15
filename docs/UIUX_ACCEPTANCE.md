# Basis UI/UX acceptance record

13 October 2026 · Asia/Manila

P0 and P1 are implemented in the existing vanilla frontend. The dark Basis palette,
trading rules, risk constraints, authentication, private HTTPS access, and persistent
accounting remain in place. Verification used a dedicated fixture at
`http://127.0.0.1:8877`, fake processes, synthetic responses, and temporary files.
No real orders were placed. During initial implementation and fixture verification,
no production engine was stopped or restarted. No
production configuration, environment file, journal, holdings, or research result
was rewritten.

The production dashboard reported **Paper running, entries enabled** during the
initial read-only check. At that stage its Python process had the previous backend
loaded, and the updated frontend disabled consequential controls with a
backend-update message. **Backend activation is now complete** following the
user's request for help after losing the terminal; recovery is recorded below.
The installation does not start trading automatically after a restart.

## Selected mobile revision: Chart first

The user selected option 2, **Chart first**. Mobile Overview now places the chart
before equity/P&L, uses open sections instead of boxed metric panels, and moves
account, exposure, drawdown and configured guardrails into an expandable
**Account & risk** section. Pending orders, halted entries and stopped holdings
reveal that section on a new warning; entering the mobile layout also reveals an
existing warning. Allocation and realized-P&L notes remain available there.
Chart metadata stays in its own expandable section. New chart errors reveal the
metadata. All ten intervals remain in the native selector; the phone shows four
common shortcut buttons below the plot.

Trades, Strategy and Settings use flat sections and dividers on phones. Bottom
navigation remains labeled. The engine dock is one row with a labeled Pause or
Start button and an accessible More bot actions menu. Mode selection, the running
mode and connection/freshness status remain visible. Live and mismatched-mode
warnings remain explicit. Desktop retains its four metrics and chart/risk grid.
The layout reuses the original elements and IDs, preserving state and controls.

Final fixture geometry at **390 × 844**: the plot begins at **245.5 px** and ends
at **470.5 px**; the balance strip ends at **668 px**, Account & risk ends at
**714 px**, and the **65 px** dock begins at **715 px** above the 64 px navigation.
The complete plot, both balances and the account summary fit above the dock.
Additional checks confirmed that desktop/phone transitions retain the same
canvas and selected 4-hour interval, and pending-order details open when entering
the phone layout. There was no page overflow at any tested size.

The refreshed browser record contains **26 passing checks**, and the accessibility
record contains **9 passing checks**. JavaScript syntax passes. The retained
115-test Python result is from the preceding safety implementation; this mobile revision
changes no backend or trading code. All new control tests used the isolated
fixture. A final read-only production check again reported **Paper running,
entries enabled, no research running**. This was before the later recovery below.
Physical iPhone Safari checks remain pending.

## Dashboard recovery and backend activation

After the user reported losing the dashboard terminal, a read-only check found
the existing dashboard and its Paper process tree still running. The active mode
was confirmed as Paper with **zero holdings, zero dust, no pending order and no
research running**. New buys were paused with `runtime/STOP`, and that flat,
paused state was rechecked before stopping anything.

Only the verified Paper process tree belonging to this installation and the
verified dashboard listener were stopped. The existing private remote launcher
then relaunched the dashboard without starting an engine or opening a browser.
Configuration, credentials, journals and the existing remote-access identity were
retained. No real-money process or exchange order was involved in recovery.

Post-restart verification through the private HTTPS address returned **HTTP 200**,
the Chart first UI, and **`control_context_required: true`**. The new backend is
active. Status confirmed **trading stopped, new buys paused, no pending order**;
process inspection found **zero trading processes for this installation**. The
user must reload the dashboard to obtain its new session. Starting Paper and
resuming new buys remain deliberate user actions.

## Acceptance checklist

| Plan requirement | Result and evidence |
|---|---|
| All four labeled destinations at 320, 375, 390, 430 px; 390 × 844 and 844 × 390; desktop 1280 × 800 and 1440 × 900 | PASS in Chromium emulation. Every destination rendered at each size with no page-wide horizontal overflow. Desktop retains a labeled sidebar; phone/tablet uses labeled bottom navigation. |
| Mode, bot status, main action, and chart beginning visible at 390 × 844 | PASS. In the selected Chart first revision, the entire plot, balance strip and account summary fit above the fixed action dock. Full-width layout, footer padding, dynamic/visual viewport sizing, and safe-area rules are present. |
| Fresh tab while Paper or Live runs; explicit Demo mismatch | PASS with fixtures. Fresh tabs follow the running mode; explicit views survive reload. Mismatched Pause/Stop and Start are disabled; View running bot restores coherent context. |
| Another-device mode changes reject stale controls | PASS through the HTTP fixture and Python tests. Pause/Resume/Stop/Flatten validate expected mode under the same controller lock as Start/config/research, before mutation. Missing mode is rejected. |
| Chart intervals do not alter trading; all existing intervals retained | PASS. All ten supported intervals exercised with unchanged control-request counts. Time/close data only; real time spacing and gaps retained. No invented candles, EMA history, stops, or fills. |
| Touch/mouse/keyboard inspection; latest/reset and accessible text | PASS for emulated touch tap, mouse click, arrow/Home/End/Escape keys, and reset. Horizontal pointer inspection and vertical-scroll gesture handling are implemented. Physical Safari drag/scroll remains pending below. |
| Repeated tap sends one request; slow requests and rejected edits | PASS. Delayed Pause and Save tests each recorded one POST. Settings errors preserve entered values and appear inline; submitting locks controls. Slow status requests do not overlap. |
| Missing session, connection loss, uncertain acknowledgements | PASS. 403 locks controls and offers Reload session with Tailscale account guidance. Failures label Last known and offer Retry. Ambiguous POST outcomes never cause automatic POST retry. Accepted requests wait for observed server state; unconfirmed outcomes remain explicitly uncertain. |
| Reload, Back, foreground recovery, safe preferences | PASS. Hash routes and browser Back tested. Explicit viewing mode survives reload. Simulated visibility/pageshow recovery uses GET only, and hidden controls lock. Display polling uses bounded backoff and charts stop in hidden views. Actual lock/unlock remains pending. |
| Settings and confirmation sheets with keyboard-only navigation | PASS in Chromium. Modal Tab containment, Escape, opener focus restoration, exact LIVE/SELL words, and mode/pair context tested. Reduced-height 390 × 500 dialog check keeps confirmation controls reachable and hides the engine bar. Native iPhone keyboard and VoiceOver remain pending. |
| Read-only settings eligibility accurately spans modes | PASS. Read-only backend metadata examines every journal for holdings/dust/pending orders and identifies engine/research blockers. Another-process installation locking is explicitly checked on Save; advisory metadata does not claim that lock has been acquired. Backend save checks remain authoritative. |
| Trades readable on phone; filters, empty states, CSV, advanced logs | PASS. Event cards replace the phone table; filters cover only returned events. Fill confirmations differ from recorded order requests. Empty-state and zero-event export labels tested; exported five-event fixture CSV contained exactly five records. Raw logs and event details remain expandable. |
| Strategy clarity, research labels/progress/results | PASS. EMA rule and trading interval separated from chart view. Latest decisions use recorded signals/reasons. Research progress and synthetic report presentation tested; chronological validation and advanced statistics retained. Synthetic models remain labeled ineligible for live use. |
| Offline Demo, running Paper, paused entries, loss gate, pending order, stopped holdings/dust, unavailable chart, connection failure | PASS using fixtures; fake Demo Start/Pause/Resume/Stop also exercised. Testnet remains available in the mode selector. No exchange orders were created. |
| Existing Python tests, targeted behavior tests, syntax checks | PASS: 115 Python tests, including four new control-context/eligibility tests; JS syntax and Python compilation passed. Browser and accessibility result files linked below. |
| Read private HTTPS dashboard in browser | PASS at the existing Tailscale HTTPS address. Updated frontend rendered, Paper remained running, and old-backend controls were locked. Owner identity, Host/Origin/session checks, CSP and loopback binding are unchanged. |
| Activate new backend safety checks on production process | PASS after user-requested recovery. The flat Paper process tree was paused and stopped, then the existing private launcher restarted the dashboard. HTTPS status confirms context checks active, trading stopped and buys paused. No real orders or real-money trading were involved. |
| Actual iPhone Safari over Tailscale | PENDING user verification. Chromium emulation is not proof of Safari/VoiceOver/device behavior. |

## Accessibility evidence

All visible controls checked in the four mobile destinations had hit areas at
least 44 × 44 CSS px, including interval chips and native selects. Form inputs use
16 px text. This 44 px target is the product's touch goal, not the WCAG AA minimum.

Measured text-token contrast against the panel background: primary text 15.42:1,
muted text 8.44:1, green 12.99:1, danger 8.32:1, yellow 10.99:1. Interactive control
borders measured 3.48:1. Active navigation borders use green. These are selected
rendered palette checks, not a complete WCAG certification. Price updates do not
use a continuously announcing live region.

## Screenshots and test evidence

Screenshots show **isolated fixture data**, not a real Bybit order or account result.
The existing [before screenshot](../runtime/uiux-before-390.png) is preserved.
The [boxed mobile layout before Chart first](uiux/mobile-overview-before-chart-first.png)
is also preserved for comparison. The table below shows the selected revision.

| Screen | Phone | Desktop |
|---|---|---|
| Overview, initial viewport | [390 × 844](uiux/mobile-overview-390-viewport.png) | [1440 × 900](uiux/desktop-overview-1440-viewport.png) |
| Overview, full page | [Phone](uiux/mobile-overview-390.png) | [Desktop](uiux/desktop-overview-1440.png) |
| Trades | [Phone](uiux/mobile-trades-390.png) | [Desktop](uiux/desktop-trades-1440.png) |
| Strategy | [Phone](uiux/mobile-strategy-390.png) | [Desktop](uiux/desktop-strategy-1440.png) |
| Settings, engine running | [Phone](uiux/mobile-settings-390.png) | [Desktop](uiux/desktop-settings-1440.png) |

Additional evidence: [landscape 844 × 390](uiux/mobile-landscape-844.png),
[editable settings](uiux/mobile-settings-editable-390.png),
[reduced-height confirmation](uiux/mobile-confirmation-390x500.png),
[synthetic research results at 320 px](uiux/mobile-strategy-results-320.png),
[Python output](uiux/python-results.txt), [browser checks](uiux/browser-results.json),
[accessibility checks and contrast](uiux/accessibility-results.json),
[browser console](uiux/browser-console.txt), [accessibility console](uiux/accessibility-console.txt), and
[fixture CSV export](uiux/latest-fixture-events.csv).

## Actual iPhone checks awaiting the user

Use the existing private HTTPS address with Tailscale connected to the allowed
account. The new backend is now active after recovery. Use
Offline Demo or an isolated test instance for control submissions.

- [ ] Safari: navigate all four destinations in portrait and landscape, including
  notch/home-indicator safe areas and the last event/form action.
- [ ] Safari: lock/unlock and background/foreground; ensure stale values and
  controls reconcile without submitting a control request.
- [ ] Native keyboard: edit Settings and LIVE/SELL confirmation text; verify
  Close/Cancel/Save/Confirm remain reachable with keyboard open and browser zoom.
- [ ] Touch: drag along the chart, then swipe vertically through it; inspect
  correct time/price while retaining normal page scrolling.
- [ ] VoiceOver: destination names/current page, form labels and errors, dialog
  entry/focus/exit, action names, and price/time text without tick announcements.
- [ ] Tailscale session loss/reconnection: verify account guidance, Reload session,
  Last known labels, and locked controls. Reconnect must not start a bot.

## Reproduce the isolated checks

From the project directory, start `tests/uiux_fixture.py --port 8877` using Python
3.11+. This server never launches a bot or creates a Bybit client. In a separate
terminal run the Python suite, syntax checks, and the browser scripts:

```text
python -m unittest discover -s tests -v
python -m py_compile dashboard.py tests/uiux_fixture.py tests/test_uiux.py
node --check web/app.js
node tests/uiux-browser.cjs
node tests/uiux-accessibility.cjs
```

Browser scripts require Playwright and Microsoft Edge. If Playwright is provided
by the bundled runtime, set NODE_PATH to its node_modules directory. Run the
browser scripts sequentially because they share mutable fixture scenarios.
The scripts hardcode the fixture port; do not redirect them to production.

