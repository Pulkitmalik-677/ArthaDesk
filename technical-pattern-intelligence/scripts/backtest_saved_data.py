"""Backtest the currently displayed Supertrend/MACD event rules on saved bars."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np

from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.momentum import outcome
from pattern_intelligence.settings import ARTIFACTS_DIR, RAW_DATA_DIR
from pattern_intelligence.transition_research import wilson
from pattern_intelligence.trend_filters import trend_indicators


FILES = {
    "^NSEI": RAW_DATA_DIR / "INDEX_NSEI_10y_1d.csv",
    "RELIANCE.NS": RAW_DATA_DIR / "market_cache/RELIANCE_NS_1d.csv",
    "TCS.NS": RAW_DATA_DIR / "TCS_NS_10y_1d.csv",
    "INFY.NS": RAW_DATA_DIR / "INFY_NS_10y_1d.csv",
    "HDFCBANK.NS": RAW_DATA_DIR / "HDFCBANK_NS_10y_1d.csv",
    "ICICIBANK.NS": RAW_DATA_DIR / "ICICIBANK_NS_10y_1d.csv",
    "ITC.NS": RAW_DATA_DIR / "ITC_NS_10y_1d.csv",
    "SBIN.NS": RAW_DATA_DIR / "SBIN_NS_10y_1d.csv",
}
HORIZON = 5
WARMUP = 200


def score(events: list[dict]) -> dict:
    values = [event["directional_return"] for event in events]
    wins = sum(value > 0 for value in values)
    n = len(values)
    return {
        "cases": n,
        "wins": wins,
        "win_rate": wins / n if n else None,
        "wilson_95_descriptive": wilson(wins, n),
        "mean_gross_return": float(np.mean(values)) if n else None,
        "median_gross_return": float(np.median(values)) if n else None,
        "mean_return_after_10bps_roundtrip": float(np.mean(values) - .001) if n else None,
        "mean_return_after_20bps_roundtrip": float(np.mean(values) - .002) if n else None,
        "median_adverse_excursion": float(np.median([event["mae"] for event in events])) if n else None,
        "always_long_win_rate_same_dates": sum(event["long_return"] > 0 for event in events) / n if n else None,
        "always_long_mean_return_same_dates": float(np.mean([event["long_return"] for event in events])) if n else None,
    }


def evaluate(path: Path) -> dict:
    source_bytes = path.read_bytes()
    frame = trend_indicators(load_ohlcv_csv(path))
    events = []
    last_exit = -1
    # Final supplied candle is never a completed signal or outcome bar.
    for index in range(WARMUP, len(frame) - HORIZON - 1):
        direction = int(frame.st_direction.iloc[index])
        if direction == int(frame.st_direction.iloc[index - 1]) or index + 1 <= last_exit:
            continue
        result = outcome(frame, index, direction, HORIZON)
        if result is None:
            continue
        entry = float(frame.Open.iloc[index + 1])
        exit_close = float(frame.Close.iloc[index + HORIZON])
        histogram = float(frame.macd_histogram.iloc[index])
        events.append({
            "event_time_utc": str(frame.Date.iloc[index]),
            "entry_time_utc": str(frame.Date.iloc[index + 1]),
            "exit_time_utc": str(frame.Date.iloc[index + HORIZON]),
            "entry_open": entry,
            "exit_close": exit_close,
            "direction": direction,
            "macd_aligned": bool(np.isfinite(histogram) and direction * histogram > 0),
            "directional_return": result["directional_return"],
            "correct_direction": bool(result["win"]),
            "long_return": exit_close / entry - 1,
            "mae": result["mae"],
            "opposite_flip": result["opposite_flip"],
        })
        last_exit = result["exit_index"]
    cut = int(len(events) * .8)
    final = events[cut:]
    return {
        "source": str(path),
        "sha256": hashlib.sha256(source_bytes).hexdigest(),
        "bars": len(frame),
        "first_bar_utc": str(frame.Date.iloc[0]),
        "last_bar_utc": str(frame.Date.iloc[-1]),
        "full_history_events": len(events),
        "final_slice_events": len(final),
        "final_slice_starts_utc": final[0]["event_time_utc"] if final else None,
        "supertrend": score(final),
        "supertrend_macd_aligned": score([event for event in final if event["macd_aligned"]]),
        "final_slice_ledger": final,
    }


def main() -> None:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = ARTIFACTS_DIR / "backtests" / timestamp
    destination.mkdir(parents=True, exist_ok=False)
    rows = {}
    for symbol, path in FILES.items():
        try:
            rows[symbol] = evaluate(path)
            print(f"{symbol}: {rows[symbol]['bars']} bars, {rows[symbol]['final_slice_events']} final-slice flips", flush=True)
        except (OSError, ValueError) as error:
            rows[symbol] = {"error": str(error), "source": str(path)}
            print(f"{symbol}: unavailable ({error})", flush=True)
    ledgers = [event for row in rows.values() if "error" not in row for event in row["final_slice_ledger"]]
    pooled = {
        "supertrend": score(ledgers),
        "supertrend_macd_aligned": score([event for event in ledgers if event["macd_aligned"]]),
    }
    report = {
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": {
            "data": "Saved daily OHLCV only; source provenance and corporate-action adjustments not independently verified",
            "prediction": "Supertrend 20/2 flip direction at completed bar close; optional MACD 12/26/9 histogram alignment at that close",
            "entry": "Next bar open", "exit": "Fifth bar close", "overlap": "Skipped within each symbol",
            "warmup_bars": WARMUP, "evaluation": "Final 20 percent of eligible events per symbol in time order",
            "cost_sensitivity": "10 and 20 basis points round-trip, illustrative deductions only",
            "limitations": ["Retrospective archived data, not a new prospective holdout",
                            "No deployed calibrated ML forecast was evaluated",
                            "Pooled stocks and events are correlated; binomial intervals are descriptive",
                            "Short borrow, slippage and market impact are not modeled",
                            "These Indian-market files do not validate US-market transfer"],
        },
        "pooled": pooled,
        "symbols": rows,
    }
    (destination / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    lines = ["# Archived event backtest", "", report["protocol"]["prediction"],
             "Entry: next open. Exit: fifth close. Final 20% of eligible events per symbol; no overlap. All figures use saved daily bars.",
             "", "| Symbol | Rule | Cases | Win rate | Mean gross return | Mean after 20 bps |", "|---|---|---:|---:|---:|---:|"]
    for symbol, row in [*rows.items(), ("Pooled", pooled)]:
        if "error" in row:
            lines.append(f"| {symbol} | data unavailable | — | — | — | — |")
            continue
        for name in ("supertrend", "supertrend_macd_aligned"):
            value = row[name]
            fmt = lambda number: "N/A" if number is None else f"{number:.2%}"
            lines.append(f"| {symbol} | {name} | {value['cases']} | {fmt(value['win_rate'])} | {fmt(value['mean_gross_return'])} | {fmt(value['mean_return_after_20bps_roundtrip'])} |")
    lines += ["", "This scores directional event rules, not the image recogniser or a deployed ML probability model.",
              "Saved histories have been examined previously; these results are diagnostic, not fresh independent validation.",
              "The full source hashes, per-event ledger, adverse excursions and limitations are in report.json."]
    (destination / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Report: {destination / 'RESULTS.md'}")


if __name__ == "__main__":
    main()
