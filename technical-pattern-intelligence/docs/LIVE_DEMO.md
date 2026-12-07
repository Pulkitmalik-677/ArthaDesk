# Live demonstration

The application runs at <http://127.0.0.1:8037/#workspace>. It is a research aid, not investment advice. All commands below are run from `technical-pattern-intelligence\`.

## Before the day

* Run setup once. It runs `pip install` with the exact versions in `constraints.txt` (tested on Python 3.13) and takes a few minutes.

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

```powershell
.\run.ps1 -Action setup
```

* pip may end with a `[notice]` about a newer pip. PowerShell can show that notice in red. It is harmless if `Setup complete.` appears.
* The first test run in a new folder can be slow. Keep the PC awake while it runs.
* To show sentiment, [restore the model](EAF_HAT_TRAINING.md#restore-the-checkpoint).
* Laptop: charge to 100%, bring the charger and keep the lid open.

## Start

**In VS Code:** open `ArthaDesk.code-workspace`, choose **ArthaDesk: Investor platform (news + charts)** in Run and Debug, and press F5. Wait for the **READY** window.

F5 stops an older ArthaDesk server on port 8037, keeps the PC and screen awake while the server runs, loads the usual charts in advance and runs the checks. The one-line result is written to `PREDEMO_STATUS.txt` under `artifacts\release_validation\<date>_predemo\`. Without the model files it reports NOT READY for the news model, and the rest of the application still works.

If the helpers cause trouble, choose **ArthaDesk: Investor platform - plain (fallback, no helpers)** and press F5.

**In a terminal:**

```powershell
.\run.ps1 -Action serve -Port 8037
```

## Five-minute script

1. **Stocks (1 minute).** In **Markets**, pick **NIFTY 50**, then **Reliance**. Choose the 15-minute timeframe with 5 days of history and analyse. Show the feed line and the two price labels.
2. **Patterns (1 minute).** Click **Latest 5**, open one detected pattern and show its original candles. Show the trend change, the support and resistance zones, and switch **Supertrend 20/2** and **MACD** off and on.
3. **News sentiment (1 minute).** Open **News sentiment** for a stock that has stories today. Open **Explain the overall sentiment** to show how each story adds up. Then show the **Morning brief** pane. A stock with no recent news shows an empty state; this is not a fault.
4. **Chart assistant (1 minute).** In **Technical**, open **Chat**. Ask "What happened in past trends?" and then "Will it go up tomorrow?". It declines to forecast and explains the evidence instead.
5. **Learn (1 minute).** Open the first lesson, answer the quiz, and switch to Hindi.
6. **Watchlist (30 seconds).** Back in **Stocks**, star two or three stocks with ☆ and open **Watchlist** in **Markets**. Show the tone bar, the confidence and the latest pattern, then click a row to open that stock. The list is kept in this browser; there are no accounts, portfolio import or alerts outside the app.

## What the screen means

* **Headline price: latest daily bar close.** The newest daily candle, which can still change during the session.
* **Chart: last 15-minute bar close.** The last candle of the chosen timeframe. A small gap between the two is normal.
* The board checks every 30 seconds while visible, and market reference quotes are checked every 30 seconds.
* Stock-news checks run every two minutes while the workspace is visible.
* In **Tools & feed**, Select 30/60/120/300 seconds for the chart socket.
* Outside 09:15 to 15:30 IST on weekdays, the charts show the last session's candles.

## Check commands

Keep the server running and use a second terminal.

```powershell
.\run.ps1 -Action news-status
```

```powershell
.\run.ps1 -Action test-market-session -Port 8037 -Cycles 3
```

```powershell
.\run.ps1 -Action test-live-patterns -Port 8037
```

```powershell
.\run.ps1 -Action test-stock-desk -Port 8037
```

```powershell
.\run.ps1 -Action test-news -Port 8037
```

```powershell
.\run.ps1 -Action test-chat -Port 8037
```

```powershell
.\run.ps1 -Action test-bitcoin -Port 8037
```

Run `test-market-session` only during market hours. `test-bitcoin` works at any time and takes a few minutes; it tests updates, not Indian market data. `news-status` does not need the server. Reports are saved under `artifacts\`.

## What to say about limits

* Prices are provider research data, not exchange ticks.
* No dependable trading edge was found in our replays. Nothing on screen is a forecast.
* Pattern recognition and live news sentiment have not been reviewed by independent human labellers.
* The application serves a checkpoint from a short CPU run. The paper (NetCrypt 2026) is the source for the model's accuracy, not this checkpoint.

## If something fails

Stop the server with Ctrl+C, start it again and reload the page. If port 8037 is used by another program, choose another port such as 8038 in both the serve and check commands. Without a network the application still opens, but prices and news need the provider feeds.
