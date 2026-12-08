# Architecture

ArthaDesk is one local web application. A Python server (FastAPI) reads public price and news feeds, runs the analysis, and serves a plain JavaScript interface at `127.0.0.1`. It has three parts: charts (PatternLens), company news sentiment (EAF-HAT) and the Learning Centre.

```
Price feeds ──> market_data ──> service (indicators, patterns, levels) ──┐
                                                                        ├──> api ──> browser (web/)
News feeds ───> news/ (link, score with EAF-HAT, summarise) ────────────┘
```

Chart evidence and news sentiment are kept apart. The application does not combine them into a price forecast.

## Where the code is

| Area | Main files in `src/pattern_intelligence/` | Job |
| --- | --- | --- |
| Server | `api.py`, `cli.py`, `request_limits.py` | HTTP and WebSocket endpoints, local request limits |
| Prices | `market_data.py`, `bitcoin_feed.py`, `market_board.py` | Feed adapters, caches, the stock list |
| Chart analysis | `service.py`, `patterns.py`, `formations.py`, `support_resistance.py`, `technical_context.py` | Indicators, candle patterns, price structures, zones |
| Delivery | `chart_stream.py`, `analysis_work.py` | Periodic socket updates with fixed work limits |
| Assistant | `chart_chat.py`, `workspace_snapshot.py` | Answers built from a saved snapshot of the chart evidence |
| News | `news/` | Feed reading, company linking, sentiment, summaries, score breakdown |
| Research tools | `*_benchmark.py`, `*_backtest.py`, `forward_protocol.py` | Offline evaluation; the web application does not need them |

The browser code is in `web/`. The lessons are in `web/investor-learning-data.js`.

## Charts

1. The browser asks for a symbol, period and timeframe.
2. The server picks one data provider, normalises the candles and calculates the indicators and patterns.
3. The response names the provider, the time of the source candle and the cache state.
4. The browser then subscribes to a socket that repeats the check at the chosen interval.

* Indian symbols use Yahoo Finance by default, as a research fallback. Upstox (India) and Alpaca (US) work only with your own credentials. Bitcoin uses public Coinbase candles to test updates around the clock.
* Candles from different providers are never joined into one history.
* The last candle may still be forming. It is shown, but left out of historical interpretation.
* Supertrend 20/2 and MACD 12/26/9 are calculated once and shared by the chart and the briefing. They use only past candles.
* Socket updates are repeated REST reads, not exchange ticks.

The assistant answers from a frozen snapshot of what is on the screen and cites the candles it used. It declines to say where a price is going. An optional local Ollama model can only pick which of those facts to show first; it writes none of the answer.

## News

1. `news/feeds.py` reads a fixed list of publisher and regulator feeds. It does not scrape full articles. When the company on screen has fewer than 3 clear stories, `news/search.py` also asks Google News for that company's name, at most once in 30 minutes. It keeps headlines and links only, names the publisher, and skips publishers excluded for their terms. `ARTHADESK_NEWS_SEARCH=off` turns it off.
2. Each story version is stored with the time it was first seen, in a local SQLite file.
3. `news/entities.py` links stories to the supported companies.
4. EAF-HAT scores the tone of each story for each linked company. See [the training guide](EAF_HAT_TRAINING.md).
5. The overall reading is a recency-weighted sum of the story tones. The screen shows each story's share of it.
6. It uses the last 24 hours. With fewer than 3 clearly labelled stories there, it widens to 48, 72 and then 168 hours, and says so on screen.

A story with an unknown date or an uncertain score does not count. Missing evidence stays "unavailable"; it is never treated as neutral. If the model files are missing, no sentiment is shown.

## Watchlist

`web/watchlist.js` keeps up to 20 symbols in the browser's `localStorage` (`arthadesk.watchlist.v1`), with the tone band last seen for each; unreadable data is ignored. `GET /api/watchlist/summary` (`watchlist.py`) reads only saved daily bars and stored stories, and uses the News pane's rules for counted stories, confidence and snapshot IDs. It downloads nothing, and a missing value is returned as empty with a reason. Not included: accounts, portfolio import, e-mail or push alerts.

## Refresh timing

* The stock rail checks every **30 seconds** while visible; selected-stock news checks every 120 seconds.
* The chart socket checks every 60 seconds by default (30 to 300 seconds can be chosen).
* During the regular NSE hours, saved candles expire after at most 20 seconds. Outside them, each timeframe keeps its own longer cache time.
* The session hours are a clock rule, not a verified exchange calendar.

## Local files (never committed)

| Folder | Contents |
| --- | --- |
| `data/` | Cached candles |
| `models/` | EAF-HAT checkpoint and encoder files |
| `artifacts/` | News database, check reports, measurement results |
| `.env.local` | Optional keys for your own data providers |

## Boundaries

This is a local prototype. It has no user accounts, is meant to listen on `127.0.0.1` only, places no orders and is not investment advice. A public service would need licensed market data, an exchange calendar, publisher permissions, authentication and a security review.
