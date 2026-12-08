# ArthaDesk

**An evidence-first investor research workspace for Indian stocks.**
One local web application that puts the price chart (PatternLens), entity-aware company news sentiment (EAF-HAT) and a short Investor Learning Centre in one place. It shows its evidence and does not give investment advice.

CSET400C Capstone Project · School of Computer Science Engineering and Technology, Bennett University, Greater Noida · Group ID 105 · Semester VII, 2026

## Research basis

EAF-HAT (Entity-aware Financial Hybrid Attention Transformer) is our own model, published at NetCrypt 2026 (IEEE, Paper ID 1834, A. Bhardwaj, P. Malik, S. Sengar). In the paper it reached 93.99% accuracy, 93.98% weighted F1 and 98.62% AUC on SEntFiN, trained on a GPU for 30 epochs with an 85/15 stratified split. These figures describe that research setting, not live news; the [training guide](technical-pattern-intelligence/docs/EAF_HAT_TRAINING.md) says why.

> A. Bhardwaj, P. Malik and S. Sengar, "Entity-aware financial hybrid attention transformer (EAF-HAT) for fine-grained financial sentiment analysis," in *Proc. NetCrypt 2026*, IEEE, 2026, Paper ID 1834.

ArthaDesk is the application built around that research. It serves a checkpoint from a short CPU run; the paper is the source for the model's accuracy, and this repository does not claim a separate accuracy for the served checkpoint or for live Indian news.

## Team and mentor

| Name | Enrolment no. |
| --- | --- |
| Pulkit Malik | E23CSEU0677 |
| Sanskar Sengar | E23CSEU0667 |
| Ansh Sindhu | E23CSEU0682 |

**Mentor:** Dr. Richa Sharma, School of CSET, Bennett University

## What it does

* **PatternLens (charts).** Candlestick charts for 54 Indian instruments with clear pattern rules, Supertrend, MACD, support and resistance zones, and an assistant that answers only from saved evidence.
* **News sentiment (EAF-HAT).** Links stories to listed companies, scores the tone for each company, and explains the overall reading with exact arithmetic. It leaves a story without a label when the model is not sure.
* **Investor Learning Centre.** 24 lessons in English and Hindi with quizzes.
* **Watchlist.** Star up to 20 instruments and see price, day change, news tone, EAF-HAT confidence, the latest candle pattern and whether the tone has changed since you last looked. The list stays in your browser. It has no accounts, no portfolio import and no e-mail or push alerts.

It shows no price targets and no chance of success, because our replays found no dependable trading edge.

## Run it live

Requirements: Windows 10 or 11 with PowerShell, Python 3.13 and Node.js (for the browser-side tests).

```powershell
git clone https://github.com/Pulkitmalik-677/ArthaDesk.git
cd ArthaDesk\technical-pattern-intelligence
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\run.ps1 -Action setup                 # once: installs the pinned packages
.\run.ps1 -Action serve -Port 8037      # starts the server
```

Open <http://127.0.0.1:8037/#workspace>. Keep the terminal running. In VS Code you can open `ArthaDesk.code-workspace` and press F5 on **ArthaDesk: Investor platform (news + charts)**.

The News pane needs the EAF-HAT checkpoint (773 MB) and its tokenizer files, which are not in this repository. Without them, the charts, patterns, chat and Learning Centre work, and the News pane says "Model not available". See the [training guide](technical-pattern-intelligence/docs/EAF_HAT_TRAINING.md) to train or restore the model.

## Show it in five minutes

See the [live demonstration guide](technical-pattern-intelligence/docs/LIVE_DEMO.md). In short: pick a stock in **Markets**, open the 15-minute, 5-day chart and highlight the latest patterns, read the **Technical**, **News sentiment** and **Morning brief** panes, ask the chart assistant a question, then switch **Learn** to Hindi and take a quiz.

## Research training code

`scripts/retrain_eafhat.py` trains the model on SEntFiN with a split by headline and without hints that a live application cannot supply. `scripts/eafhat_measure.py` measures speed and checks the stored news. Both run on the CPU. The prepared training file is not in this repository.

```powershell
.\.venv\Scripts\python.exe scripts\retrain_eafhat.py --mode train --epochs 10 --no-contrast --strip-boundary-prefix --data <entity_dataset.csv> --out-dir artifacts\eafhat\work\run1
```

The paper's GPU run is the source of the reported results. Steps, file format and settings are in the [training guide](technical-pattern-intelligence/docs/EAF_HAT_TRAINING.md).

## Tests and live checks

```powershell
.\run.ps1 -Action check                 # confirms the packages load
.\run.ps1 -Action test                  # all Python tests and the JavaScript test groups
```

With the server running: `test-market-session` (during NSE hours), `test-live-patterns`, `test-stock-desk`, `test-news`, `test-chat` and `test-bitcoin` (use `.\run.ps1 -Action <name> -Port 8037`).

## Project layout

| Path (inside `technical-pattern-intelligence/`) | Contents |
| --- | --- |
| `src/pattern_intelligence/` | Python package: chart engine, news engine, EAF-HAT serving, API |
| `web/` | Browser interface and the Learning Centre lessons |
| `tests/` | Python and JavaScript tests |
| `scripts/` | Checks, measurements, research tools and the EAF-HAT training script |
| `docs/` | [Architecture](technical-pattern-intelligence/docs/ARCHITECTURE.md), [live demonstration](technical-pattern-intelligence/docs/LIVE_DEMO.md) and [EAF-HAT training](technical-pattern-intelligence/docs/EAF_HAT_TRAINING.md) guides |
| `run.ps1` | One entry point for setup, serving, tests and checks |

## Data and limits

* Price data come from public feeds, with Yahoo Finance as a research fallback. An optional script, off by default, compares daily candles with NSE's public data. News comes from ten public feeds. When they hold fewer than three clear stories for the company you are viewing, the app also searches Google News by that company's name: the name is sent to Google, and Google offers the feed for personal, non-commercial reading only. Set `ARTHADESK_NEWS_SEARCH=off` to turn it off. SEntFiN is a public benchmark and is not included here.
* This is a student project and a prototype. It is not investment advice and is not connected to any broker.
* The model has not been tested on live Indian news with human labels.

## Project documents

The final report, the final presentation, the research paper and the dataset note are in [`project-documents/`](project-documents/). The code for the evaluation is tag `arthadesk-submission` (commit `d15147786d8723605a0e1967ae0955fb656deac4`).

## Licence

This is an academic capstone project. A licence has not been chosen yet. Third-party components keep their own licences (for example Lightweight Charts, Apache-2.0).
