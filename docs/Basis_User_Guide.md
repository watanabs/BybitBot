# Your trading bot, step by step

**Basis beginner tutorial | Bot version 1.2 | Updated 7 October 2026**

This guide explains what to click, what you should see, and what to do next. You can learn the controls without placing real orders.

### Three things to understand first

1. **The dashboard is the control panel.** Opening it lets you see and control the bot.
2. **The engine is the worker.** Press Start engine to begin checking prices and making decisions.
3. **The mode decides whether orders use real money.** Demo and Paper simulate trades. Live places real orders.

Opening the dashboard does not start the engine. Starting the engine does not mean it will buy immediately.

### Follow this path

| Start here | What you will learn |
|---|---|
| Sections 1-2 | Open the bot and complete a practice session |
| Sections 3-4 | Understand the buttons and dashboard numbers |
| Sections 5-6 | Understand buying, selling, and limits |
| Sections 7-8 | Restart, check the connection, and fix common errors |
| Sections 9-10 | Try the learning tools and understand account setup |
| Section 11 | Install the coin update and choose another pair |

**One rule to remember:** the bot's stop loss runs on your computer. If you stop the engine, put the Mac to sleep, or lose exchange access, it may be unable to sell. This version does not place protective stop orders that stay active at Bybit.

The tutorial explains how the software works. It does not establish that the strategy will make a profit.
### About this tutorial

This tutorial follows the current code and packaged configuration. Current dashboard values take priority if you edit them. No real-money trades were placed to write this tutorial.

Official details: Bybit https://bybit-exchange.github.io/docs/v5/ws/connect and Python https://docs.python.org/3/using/mac.html


<!-- page -->

## 1. Open your bot

### Step 1: Open Terminal

Press **Command+Space**, type **Terminal**, and press Enter.

### Step 2: Open the correct project folder

Your previous installation used the folder below. Copy the command, paste it into Terminal, and press Enter:

```bash
cd "/Users/juancarloscastillo/Downloads/BybitBot 3"
```

If you renamed or moved the folder, change the path. Another way: type `cd ` with a space, drag your BybitBot folder into Terminal, then press Enter.

Use the same folder each time. It contains the bot's settings, credentials, and saved trading records.

### Step 3: Start the dashboard server

```bash
.venv/bin/python dashboard.py
```

**What this does:** starts the program that serves your dashboard. Keep this Terminal window open.

### Step 4: Open the dashboard

Open your browser and visit:

```text
http://127.0.0.1:8765
```

**What you should see:** the Basis dashboard, a mode selector, and a Start engine button. You have opened the control panel; the engine still needs to be started.

You can also double-click the updated **Start_Basis.command** launcher. It uses `.venv` when that environment exists.

**If a command fails:** see section 8. Since your installation already works, you do not need to reinstall it every time.

<!-- page -->

## 2. Your first practice session

**Use Offline demo for the steps below.** Its trades are simulated, so this exercise does not spend your Bybit funds.

### Step 1: Choose Offline demo

Use the **Workspace mode** selector. If an engine is already running, review its holdings before stopping it. Changing the selector does not change the mode of an engine that is already running.

### Step 2: Press Start engine

Look for the running status. Demo generates made-up prices and advances candles quickly. It is useful for learning the buttons, not judging the real market.

### Step 3: Open Trade journal

Watch for **BUY**, **SELL**, or **HOLD** decisions. You do not need to force a trade. A BUY decision may still be blocked by the bot's limits.

### Step 4: Try Pause entries

This means: **do not make new purchases**. The engine keeps running and can still attempt to sell an existing holding when an exit condition occurs.

The button becomes **Resume entries**. Press it to allow eligible buys again.

### Step 5: If Demo has a holding, try Flatten

In Trade journal, press **Flatten bot holdings**. Watch for a confirmed sell and check the remaining quantity. Flatten also pauses new buys. If there is no holding, skip this step.

### Step 6: Press Stop engine

Confirm the stop. The engine stops working. Stopping is different from selling.

### Next: try Paper with real prices

Choose **Paper · market data**, then Start engine. Paper uses real market prices but simulated orders. It needs no API key. With streaming enabled, look for **WebSocket connected** and market data ready. Paper trades can take much longer than Demo trades. If the button says Resume entries after your Flatten exercise, the manual buy pause is still set; resume only when you want Paper buys enabled.

<!-- page -->

## 3. What each button means

| Button | In everyday language |
|---|---|
| Start engine | Start watching the market and checking the strategy. It does not force a buy. |
| Pause entries | Stop new buys. Keep the engine working so it can attempt exits. |
| Resume entries | Allow new buys again, if every other condition passes. |
| Stop engine | Stop the worker. Remaining holdings stay held, and local exit monitoring stops. |
| Flatten bot holdings | Ask the running engine to sell its tracked holdings and pause new buys. |
| Export CSV | Download the journal events shown to the browser, up to the latest 100. |
| Settings gear | Open the trading limits and model switch. |

### Which button should I use?

- **I want a break from buying:** Pause entries; leave the engine running.
- **I want to sell the bot's position:** Flatten bot holdings; verify the sell before stopping.
- **I want to shut down the engine:** Stop engine; first understand what will happen to any holdings.

Flatten needs the engine running in the selected mode. In Live, it asks you to type **SELL**. Only confirm when you intend to sell real holdings.

### A sell request is not a completed sell

Check the journal for confirmed fills and the remaining quantity. Small amounts can remain because they are below Bybit's minimum sell size. These are called **dust**.

Pause entries stays set after a restart. Flatten also sets this pause. Before resuming, check that the sale request finished and no order is unresolved.

**Closing the browser tab does not stop the server.** To close the dashboard server, press **Ctrl+C** in its Terminal window. That also stops the engine it started; it does not sell holdings.

<!-- page -->

## 4. Read your dashboard numbers

### Where to look

- **Overview:** running status, prices, capital, and limits.
- **Trade journal:** decisions, orders, completed trades, and errors.
- **Strategy lab:** historical experiments; explained in section 9.

| Dashboard item | Simple meaning |
|---|---|
| Allocated equity | The bot's tracked cash plus the current value of its coin holdings. It is not your whole Bybit wallet. |
| Total P&L | How far that value is above or below the configured starting allocation. P&L means profit and loss. |
| Realized P&L | The recorded result from completed sells, including supported fees. |
| Market exposure | How much of the tracked allocation is currently held in the coin. |
| Peak drawdown | How far the tracked value has fallen from its highest recorded value. |
| Market feed status | Whether the bot has recent prices and usable candle history. |

### Example: why +1 USDT may not be cash profit

Suppose the allocation is **100 USDT**. The bot has **80 USDT cash**, and its coin is currently valued at **21 USDT**.

**80 + 21 = 101 USDT allocated equity.** The dashboard shows **+1 USDT Total P&L**.

Part of that result is still in the coin. It can change before the bot sells. Fees and the actual selling price also affect the final result. USDT amounts may appear with a dollar-style symbol in the dashboard.

### Always check the mode

A positive number in Demo or Paper is a **simulated result**, not money earned in your real Bybit account.

A running status tells you the program is active. Also check the feed status and errors to know whether it is receiving usable data.

<!-- page -->

## 5. When will the bot buy or sell?

### It waits for a signal

The packaged default is **BTCUSDT**: buying Bitcoin with USDT, then selling back to USDT. Choose pair can select another USDT spot pair; the bot trades only the selected pair. It holds the coin or stays in cash. It does not short sell or trade futures.

It uses **15-minute candles**. A candle summarizes prices over a time period. The strategy waits for a candle to finish before using its signal.

It compares two **EMAs**, which are smoothed price averages:

- **Fast EMA:** reacts more quickly, with a 12-candle period setting.
- **Slow EMA:** reacts more slowly, with a 26-candle period setting.

| Decision | What it means |
|---|---|
| BUY | The fast average has just crossed above the slow average. The bot may buy if it has no position and its checks allow it. |
| SELL | The fast average has just crossed below the slow average. The bot may sell an existing position. |
| HOLD | There is no new crossing signal. Other exit conditions can still cause a sale. |

### Why running does not mean buying

The fast average being above the slow average is not enough; the bot needs a **new crossing**. It also checks pauses, funds, order size, spread, price freshness, loss limits, and any enabled model.

On a fresh trading state, it records the first historical signal without buying from it. It also avoids repeating the same saved candle after a restart.

**BUY signal = a possible purchase. Order intent = a request to trade. Confirmed fill = a recorded execution.** Check the journal to see which stage actually occurred.

### Sales can happen before the next candle finishes

The bot also checks stop loss, take profit, a holding-time limit, loss halts, and your Flatten request. These can cause a sale between candle closes. An unresolved order can block further processing until its outcome is checked.

<!-- page -->

## 6. Understand the limits

These are the **packaged defaults**. Your dashboard may show different values if you changed them.

| Setting | Default | Plain meaning |
|---|---|---|
| Allocation | 100 USDT | Starting budget for the bot's records; it does not move money into a separate wallet. |
| Maximum order | 20 USDT | Upper limit for one buy. The actual buy can be smaller. |
| Risk per trade | 0.5% | Planned allowance used to calculate size; it is not a guaranteed maximum loss. |
| Stop loss | 2% | Try to sell when the bid falls 2% below the fee-adjusted tracked cost basis. |
| Take profit | 4% | Try to sell when the bid rises 4% above that cost basis. |
| Daily loss | 2% | Halt buys and attempt an exit after the allocation falls this far from its day's starting value. |
| Peak drawdown | 5% | Halt after this decline from the recorded peak; the halt stays set. |

The **bid** is the best currently quoted price from buyers. **Cost basis** is the bot's recorded acquisition cost, adjusted for supported fees.

**Example:** with 100 USDT equity, 0.5% is a planned allowance of 0.50 USDT. The bot considers its stop distance and modeled trading costs when sizing a buy. A 20 USDT maximum does not mean every purchase will be 20 USDT.

The package also caps entry exposure at 25%, allows up to 10 entries per UTC day, waits 180 seconds after a sell, and uses a 24-candle holding limit (about 6 hours from the entry signal's candle). Fees and price checks also affect decisions. The **spread** is the gap between quoted buying and selling prices; **slippage** is the difference between the expected price and the actual fill price.

### Before changing settings

All engines and research jobs must be stopped. **Every mode**, including Demo and Paper, must have no holdings, dust, or unresolved orders. Saving archives flat journals and restarts allocation accounting.

The daily baseline changes on the next active tick after **8:00 AM Philippine time**. A drawdown halt does not clear just because you restart or press Resume entries. Review the cause; do not delete trading records to bypass a halt.

Stop and profit levels are local triggers. Network failures, price gaps, and execution costs can make actual results differ.

<!-- page -->

## 7. Connections, restarts, and daily use

### What WebSocket means

It is a connection that receives price updates as Bybit sends them. It improves how prices reach the bot; it does not change the trading strategy.

| Feed status | Your next action |
|---|---|
| WebSocket connected / market data ready | Check the running mode and journal for errors. |
| Recovering candle history | Let recovery finish. Entries wait for usable data. |
| WebSocket unavailable or stale | Check the network and log. New entries pause. |
| REST market data polling | Streaming is disabled or unused in that mode. |

**REST** is the bot's request-and-response connection to Bybit. It still handles account checks, orders, and order results. During a streaming problem, the bot attempts REST prices for local exits. If those requests also fail, it cannot keep protecting holdings.

### Restart after changing .env

1. Save `.env` in your existing project folder.
2. Press **Ctrl+C** in the dashboard Terminal.
3. Run `.venv/bin/python dashboard.py` again.
4. Refresh the browser, choose the intended mode, and press Start engine.
5. Check the feed, journal, holdings, and whether entries are paused.

A restart keeps saved holdings and order records. It does not sell them, and local exit monitoring stops during the restart.

### A simple daily routine

- **Before starting:** check folder, mode, limits, holdings, and pending orders.
- **While running:** keep the Mac awake and connected; read errors and confirm fills.
- **Before stopping:** decide whether to retain holdings or request a sale; verify the result.

Use one installation for the same account and allocation. Avoid another bot or manual trading that changes the inventory this bot tracks. Keep private backups of `.env`, `config.json`, and `runtime/`; stop the engine before copying the runtime folder.

<!-- page -->

## 8. If something goes wrong

| What you see | What to do first |
|---|---|
| Add API credentials to local .env first | Check the key/secret in the running project's .env, then restart the dashboard. See section 10. |
| No such file: .venv/bin/python | Check the project folder. If .venv is missing, use the setup commands below. |
| WebSocket dependency missing | Install and start through .venv/bin/python; restart afterward. |
| No module named research | Restore research.py and the research folder from the complete project archive. Preserve existing config and state. |
| TLS certificate verification failed | For a python.org Mac install, run Install Certificates.command in Applications/Python for your version. Keep verification enabled. |
| GET /v5/market/time fails | Check network, certificates, and the reported error. This public check fails before API authentication. |
| Running, but no buys | Read section 5. Check pauses, signals, order size, stale prices, and loss halts. |
| Pending order / unknown fees / inventory mismatch | Compare the journal with Bybit records. Do not resubmit blindly or delete saved state. |
| Settings will not save | Check all modes for holdings, dust, and pending orders; stop engines and research jobs. |

### Only if the Python environment needs setup

Run from your project folder. You do not need these commands for every launch:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.txt
```

### If the dashboard address is busy

Check whether it is already open. Do not start competing engines. If you deliberately use another port, run:

```bash
.venv/bin/python dashboard.py --port 8766
```

Then visit `http://127.0.0.1:8766`.

For help, share the error text and mode. Keep API keys and `.env` private. An update archive belongs inside the existing complete project; it may not contain all files for a fresh installation.

<!-- page -->

## 9. Try the learning tools later

You can skip this section during your first session. The normal EMA strategy works with the **model filter off**.

### What the learning tool actually does

It studies historical data to estimate whether a proposed EMA buy could have a positive modeled outcome. Its job is to **filter possible buys**. It does not teach itself continuously while trading, and it does not remove the risk limits.

### A practice experiment

1. Stop the engine. Local exit monitoring stops too; account for any holdings first.
2. Open **Strategy lab**.
3. Select **Synthetic demo candles**.
4. Press **Replay baseline** to simulate the normal strategy.
5. Press **Train & evaluate** to compare it with the learned filter.
6. Read **Research output** for completion or an error.

| Result | What to ask |
|---|---|
| Net P&L | Did the simulation finish above or below its starting allocation? |
| Completed trades | Were there enough trades to make the result informative? |
| Drawdown | How far did simulated equity fall from a peak? |

Demo data is made up. A good Demo result does not show that the model can trade real markets profitably. The included synthetic model is not eligible for Live.

### Optional: use real historical candles

With the engine stopped, run from your project folder:

```bash
.venv/bin/python research.py fetch --csv research/market.csv --count 20000
```

Then choose **Downloaded Bybit candles** in Strategy lab and repeat the experiment. Training needs enough valid history and both winning and losing examples; the requested candle count does not guarantee that.

**Use trained entry filter** in Settings requires a matching model and the same stopped/flat conditions as other edits. Passing the software's screening still does not prove future profit.

<!-- page -->

## 10. API keys and real-order modes

### Know which mode you are using

| Mode | What it uses | Does it spend real funds? |
|---|---|---|
| Offline demo | Made-up prices; simulated trades | No |
| Paper | Real public prices; simulated trades | No |
| Bybit testnet | Testnet key and test funds | No mainnet funds |
| Live | Mainnet key and real spot orders | Yes |

Testnet and mainnet keys are separate. Use account-read and spot-trading permissions appropriate to the bot; do not grant withdrawal access.

### Where credentials go

The file is named exactly **.env**, beside `dashboard.py`. Finder can show it with **Command+Shift+period**. Edit as plain text. These are placeholders:

```dotenv
BYBIT_API_KEY=YOUR_KEY_HERE
BYBIT_API_SECRET=YOUR_SECRET_HERE
BYBIT_USE_WEBSOCKET=YES
BYBIT_ENABLE_LIVE=NO
BYBIT_ACK_LOCAL_EXITS=NO
```

Demo and Paper do not need keys. `BYBIT_USE_WEBSOCKET=YES` enables streaming; it does not enable real orders.

Live requires mainnet credentials, both live switches set to **YES**, a dashboard restart, and typing **LIVE** in the Start confirmation. The local-exit switch acknowledges that protection depends on the running computer.

### Check the connection before starting

With the engine stopped, choose the command for your intended mode:

```bash
.venv/bin/python bybit_bot.py check --mode paper
.venv/bin/python bybit_bot.py check --mode testnet
.venv/bin/python bybit_bot.py check --mode live
```

These checks do not submit orders. Testnet/Live also read account information. A successful connection does not prove successful real fills or profitable trading.

<!-- page -->

## 11. Choose another coin pair

### Install this update in your working folder

1. Review existing holdings before stopping. Close the dashboard server with Ctrl+C.
2. Unzip **Basis_Coin_Pairs_Update.zip**.
3. Copy the contents of its **BybitBot** folder into your existing project folder, replacing matching files. Do not run the extracted update folder by itself.
4. Keep your `.env`, `config.json`, `runtime/`, and `.venv`. The update does not include replacements for them.
5. Run `.venv/bin/python dashboard.py` and refresh your browser. The sidebar should say **VERSION 1.2**.

### Select a pair

1. Stop the engine and any research job. Every mode must have no holdings, dust, or unresolved orders before a change.
2. Choose your intended mode, then click **Choose pair** under Workspace mode.
3. Click **Refresh trending pairs** to fetch a new activity list.
4. Select a pair and press **Use selected pair**.
5. Check the new pair on the dashboard. Start the engine separately; choosing a pair does not start trading.

**Trending** here means the top 25 eligible pairs by the amount traded in USDT over 24 hours. It does not mean the bot expects them to rise. The list uses mainnet for Demo/Paper/Live and testnet for Testnet.

Candidates include **ETHUSDT, SOLUSDT, XRPUSDT, DOGEUSDT, SUIUSDT, PEPEUSDT, and BONKUSDT**, alongside other common candidates. Before saving a non-demo change, the bot checks whether the symbol is an active market at the selected venue.

**If live ranking is unavailable:** the candidate list is not a current trending list. Check your connection and refresh. A failed non-demo market check leaves the existing pair and records intact.

### What changes with the pair?

Only one pair runs at a time. A changed pair archives flat journals and starts allocation accounting again with the existing budget. It turns the model filter off. Fetch new historical candles for the selected pair before training again (section 9).

The bot blocks changes that could leave an old tracked position unattended. Do not delete records to bypass that block. Demo prices remain made up for every selected coin.
