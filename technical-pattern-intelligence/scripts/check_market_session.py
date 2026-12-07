"""Audit the local Indian-stock workspace against its actual source candles.

This records a session's observed movement and source revisions. It does not
measure pattern accuracy, forecast calibration, exchange ticks or net returns.
The local server must already be running; no direct provider requests are made.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as clock_time, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from pattern_intelligence.feed_health import feed_health, source_problem
from pattern_intelligence.settings import ARTIFACTS_DIR

INDIA_TZ = ZoneInfo("Asia/Kolkata")
DEFAULT_SYMBOLS = "^NSEI,^NSEBANK,RELIANCE.NS,TCS.NS,HDFCBANK.NS"
SCHEMA = "arthadesk.indian-session-check.v1"


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _same_number(left, right, tolerance):
    return left is None and right is None or (
        _finite(left) and _finite(right) and abs(left - right) <= tolerance)


def session_movement(candles, session_date):
    """Observed source prices only, including a clearly marked unverified tail."""
    selected = []
    prior = []
    for candle in candles:
        local_date = datetime.fromtimestamp(candle["time"], timezone.utc).astimezone(INDIA_TZ).date()
        if local_date == session_date:
            selected.append(candle)
        elif local_date < session_date:
            prior.append(candle)
    if not selected:
        return {"session_date_ist": session_date.isoformat(), "observed_bars": 0,
                "status": "no_source_candles_for_requested_session"}
    first, latest = selected[0], selected[-1]
    previous = prior[-1]["close"] if prior else None
    return {"session_date_ist": session_date.isoformat(), "observed_bars": len(selected),
            "status": "source_candles_observed", "first_source_bar_time": first["time"],
            "last_source_bar_time": latest["time"], "observed_open": first["open"],
            "observed_high": max(c["high"] for c in selected),
            "observed_low": min(c["low"] for c in selected), "latest_source_close": latest["close"],
            "previous_source_session_close": previous,
            "open_to_latest_pct": round((latest["close"] / first["open"] - 1) * 100, 5) if first["open"] else None,
            "previous_close_to_latest_pct": round((latest["close"] / previous - 1) * 100, 5) if previous else None,
            "latest_source_bar_completion_verified": False,
            "note": "Observed requested-window prices, not official session OHLC or a prediction."}


def inspect_market_payload(payload, symbol, interval, session_date, checked_at=None):
    """Keep source-health verdicts separate from technical contract integrity."""
    checked_at = checked_at or datetime.now(timezone.utc)
    analysis, chart = payload["analysis"], payload["chart"]
    candles, volumes, inspections = chart["candles"], chart["volume"], chart["inspection"]
    snapshot = analysis["workspace_snapshot"]
    failures = []

    def check(condition, message):
        if not condition:
            failures.append(message)

    check(analysis["symbol"] == symbol and analysis["interval"] == interval, "Wrong instrument or timeframe")
    check(snapshot.get("symbol") == symbol and snapshot.get("interval") == interval,
          "Workspace snapshot scope differs from chart")
    check(len(candles) >= 2, "Fewer than two source candles")
    check(len(candles) == len(volumes) == len(inspections), "Source, volume and indicator alignment differs")
    if not candles:
        raise ValueError("No source candles")
    times = [c["time"] for c in candles]
    check(all(_finite(t) for t in times) and times == sorted(set(times)),
          "Source timestamps are invalid, duplicated or out of order")
    for index, candle in enumerate(candles):
        valid = all(_finite(candle.get(key)) for key in ("open", "high", "low", "close"))
        valid = valid and candle["low"] <= min(candle["open"], candle["close"]) <= max(candle["open"], candle["close"]) <= candle["high"]
        check(valid, f"Invalid source OHLC at index {index}")
    for index, (candle, volume, inspection) in enumerate(zip(candles, volumes, inspections)):
        check(candle["time"] == volume.get("time") == inspection.get("time"),
              f"Source/indicator timestamp mismatch at index {index}")
        check(_finite(volume.get("value")) and volume["value"] >= 0, f"Invalid volume at index {index}")
    last = len(candles) - 1
    end = last - 1
    check(snapshot.get("analysis_index") == end and snapshot.get("forming_index") == last,
          "Final supplied source candle was not excluded from historical interpretation")
    for ref in snapshot.get("references", []):
        start, stop = ref.get("start_index"), ref.get("end_index")
        check(isinstance(start, int) and isinstance(stop, int) and 0 <= start <= stop <= end,
              "A historical reference includes unavailable or unverified candles")
    for zone in snapshot.get("levels", []):
        check(zone.get("role") in {"support", "resistance"} and
              _finite(zone.get("lower")) and _finite(zone.get("upper")) and zone["lower"] <= zone["upper"],
              "Invalid support/resistance zone")
        check(isinstance(zone.get("available_from_index"), int) and zone["available_from_index"] <= end and
              zone.get("role_since_index", zone.get("available_from_index", last)) <= end,
              "A support/resistance zone uses future evidence")
    regime = snapshot.get("regime") or {}
    if end >= 0 and len(inspections) > end:
        inspection = inspections[end]
        # The cursor contract rounds Supertrend to 2 decimals and MACD to 4;
        # frozen snapshot evidence intentionally retains full precision.
        check(_same_number(regime.get("supertrend"), inspection.get("supertrend"), 0.0051),
              "Historical Supertrend disagrees with its source candle inspector")
        check(_same_number(regime.get("macd_histogram"), inspection.get("macd_histogram"), 0.000051),
              "Historical MACD histogram disagrees with its source candle inspector")
        check(regime.get("direction") == inspection.get("st_direction"),
              "Historical Supertrend direction disagrees with its source candle inspector")
        check(_same_number(regime.get("close"), candles[end]["close"], 0.000051),
              "Historical interpretation close differs from its source candle")
        anchor = regime.get("anchor_index")
        check(anchor is None or isinstance(anchor, int) and 0 <= anchor <= end,
              "Trend anchor includes unavailable or unverified evidence")
    if symbol in {"^NSEI", "^NSEBANK"}:
        check(all(v.get("value") == 0 for v in volumes) and not chart.get("vwap_20") and
              analysis.get("volume_policy", {}).get("mode") == "unsupported_spot_index",
              "Spot-index proxy volume or VWAP is being used analytically")
        check(all(regime.get(key) is None for key in ("rolling_vwap_20", "event_anchored_vwap", "session_vwap")),
              "Historical spot-index interpretation includes a volume-weighted price")
    cache = analysis.get("market_cache") or {}
    health = feed_health(symbol, interval, datetime.fromtimestamp(candles[-1]["time"], timezone.utc),
                         cache.get("status", "unknown"), checked_at)
    movement = session_movement(candles, session_date)
    current_local = checked_at.astimezone(INDIA_TZ)
    regular_clock = current_local.weekday() < 5 and clock_time(9, 15) <= current_local.time() < clock_time(15, 30)
    source_failures = []
    if source_problem(health):
        source_failures.append(f"Source clock/cache status: {health['status']}")
    if regular_clock and session_date == current_local.date() and not movement["observed_bars"]:
        source_failures.append("No source candles for today's requested regular-clock session")
    assurance = analysis.get("data_assurance") or {}
    source_rows = [{**candle, "volume": volume.get("value")} for candle, volume in zip(candles, volumes)]
    digest = hashlib.sha256(json.dumps(source_rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    last_five = [{"index": index, "candle": candles[index], "indicators": inspections[index],
                  "volume": volumes[index]["value"]} for index in range(max(0, end - 4), end + 1)
                 if index < len(inspections) and index < len(volumes)]
    return {"symbol": symbol, "interval": interval, "checked_at_utc": checked_at.isoformat(),
            "delivery_passed": True, "technical_integrity_passed": not failures,
            "source_checks_passed": not source_failures, "passed": not failures and not source_failures,
            "failures": failures[:30], "source_failures": source_failures, "bars": len(candles),
            "provider": cache.get("provider", analysis.get("provider")),
            "cache_status": cache.get("status"), "provider_observed_at_utc": cache.get("provider_observed_at_utc"),
            "provider_attempted_at_utc": cache.get("provider_attempted_at_utc"),
            "source_sha256": digest, "reported_source_sha256": assurance.get("source_sha256"),
            "feed_health": health, "server_feed_health": analysis.get("feed_health"),
            "latest_source_bar": source_rows[-1], "session_movement": movement,
            "historical_interpretation": {"analysis_index": snapshot.get("analysis_index"),
                "analysis_as_of": snapshot.get("analysis_as_of"), "completion_policy": snapshot.get("completion_policy"),
                "last_five": last_five, "regime": regime, "sequence": snapshot.get("sequence"),
                "levels": snapshot.get("levels"), "history": snapshot.get("history"),
                "snapshot_id": snapshot.get("snapshot_id")},
            "model_boundary": {"forecast_status": assurance.get("forecast_status"),
                               "recognition_accuracy_status": assurance.get("recognition_accuracy_status"),
                               "recognition_policy": analysis.get("recognition_policy")},
            "source_change": "initial"}


def compare_observations(previous, current):
    """A delivery timestamp alone never counts as observed market movement."""
    if previous is None or not previous.get("delivery_passed") or not current.get("delivery_passed"):
        return "initial" if current.get("delivery_passed") else "unavailable"
    if previous["symbol"] != current["symbol"] or previous["interval"] != current["interval"]:
        return "scope_changed"
    old, new = previous["latest_source_bar"], current["latest_source_bar"]
    if new["time"] < old["time"]:
        return "source_regressed"
    if new["time"] > old["time"]:
        return "new_bar"
    if new != old:
        return "bar_revision"
    if current["source_sha256"] != previous["source_sha256"]:
        return "history_changed"
    return "unchanged"


def fetch_observation(port, symbol, period, interval, session_date):
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(f"http://127.0.0.1:{port}/api/chart/{quote(symbol, safe='')}",
                                   params={"period": period, "interval": interval}, timeout=(5, 120),
                                   allow_redirects=False)
            if response.status_code != 200:
                return {"symbol": symbol, "interval": interval, "delivery_passed": False,
                        "technical_integrity_passed": False, "source_checks_passed": False,
                        "passed": False, "http_status": response.status_code,
                        "failures": ["Local chart endpoint did not return HTTP 200"], "source_change": "unavailable"}
            return inspect_market_payload(response.json(), symbol, interval, session_date)
    except (requests.RequestException, KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
        return {"symbol": symbol, "interval": interval, "delivery_passed": False,
                "technical_integrity_passed": False, "source_checks_passed": False, "passed": False,
                "failures": [f"Local chart evidence could not be validated ({type(exc).__name__})"],
                "source_change": "unavailable"}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8037)
    parser.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    parser.add_argument("--period", default="5d")
    parser.add_argument("--interval", default="15m", choices=("3m", "5m", "15m", "1h", "1d"))
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--session-date", type=date.fromisoformat,
                        default=datetime.now(timezone.utc).astimezone(INDIA_TZ).date())
    args = parser.parse_args(argv)
    args.symbols = list(dict.fromkeys(s.strip().upper() for s in args.symbols.split(",") if s.strip()))
    if not 1 <= args.port <= 65535 or not 1 <= args.cycles <= 10 or not 30 <= args.seconds <= 300 or not 1 <= args.workers <= 2:
        parser.error("Use a valid localhost port, 1–10 cycles, 30–300 seconds and 1–2 workers.")
    if not 1 <= len(args.symbols) <= 10 or any(not (s in {"^NSEI", "^NSEBANK"} or re.fullmatch(r"[A-Z0-9&_-]{1,25}\.NS", s)) for s in args.symbols):
        parser.error("Use 1–10 Indian NSE stock symbols or ^NSEI/^NSEBANK.")
    if args.period not in {"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"}:
        parser.error("Use a supported bounded history period.")
    return args


def run(args):
    started = datetime.now(timezone.utc)
    folder = ARTIFACTS_DIR / "market_session_checks" / started.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    observations = {symbol: [] for symbol in args.symbols}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for cycle in range(args.cycles):
            rows = list(pool.map(lambda symbol: fetch_observation(args.port, symbol, args.period, args.interval, args.session_date), args.symbols))
            for row in rows:
                previous = next((r for r in reversed(observations[row["symbol"]]) if r.get("delivery_passed")), None)
                row["source_change"] = compare_observations(previous, row)
                if row["source_change"] == "source_regressed":
                    row["source_checks_passed"] = row["passed"] = False
                    row.setdefault("source_failures", []).append("Latest source candle regressed between observations")
                observations[row["symbol"]].append(row)
                print(f"{'PASS' if row['passed'] else 'FAIL'} {row['symbol']} cycle {cycle + 1}: "
                      f"{row['source_change']}; {row.get('feed_health', {}).get('status', 'unavailable')}", flush=True)
            # Save partial observations too, so an interrupted run retains evidence.
            report = {"schema_version": SCHEMA, "started_at_utc": started.isoformat(),
                      "checked_at_utc": datetime.now(timezone.utc).isoformat(), "port": args.port,
                      "subscription": {"symbols": args.symbols, "period": args.period, "interval": args.interval,
                                       "requested_cycles": args.cycles, "seconds_between_cycles": args.seconds},
                      "completed_cycles": cycle + 1, "observations": observations,
                      "delivery_passed": all(r.get("delivery_passed") for rows in observations.values() for r in rows),
                      "passed": cycle + 1 == args.cycles and all(r["passed"] for rows in observations.values() for r in rows),
                      "source_change_observed_for_all": all(any(r["source_change"] in {"bar_revision", "new_bar", "history_changed"} for r in rows) for rows in observations.values()),
                      "limitations": ["Source OHLCV changes are distinct from successful HTTP delivery and receipt timestamps.",
                          "An unchanged sample is not automatically a feed failure; source checks are separately reported.",
                          "Regular NSE clock checks do not verify holidays, halts or special sessions.",
                          "Final supplied candle is completion-unverified and excluded from historical interpretation.",
                          "No independent pattern-recognition accuracy, calibrated price forecast, net backtest or official exchange-session OHLC is measured."]}
            (folder / "result.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
            if cycle + 1 < args.cycles:
                time.sleep(args.seconds)
    print(f"Report: {folder / 'result.json'}", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
