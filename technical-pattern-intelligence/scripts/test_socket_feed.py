"""Exercise the real local chart socket; no orders or simulated market updates.

The server must already be running. Unchanged after-hours prices are expected.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from pattern_intelligence.chart_stream import PROTOCOL
from pattern_intelligence.feed_health import feed_health, source_problem

INDIA = ["^NSEI", "^NSEBANK", "RELIANCE.NS", "HDFCBANK.NS", "ICICIBANK.NS"]


def update_change(previous, current):
    """Compare actual source OHLCV, not heartbeat time or snapshot IDs."""
    if previous is None:
        return "initial"
    if current["time"] > previous["time"]:
        return "new_bar"
    if current["time"] < previous["time"]:
        return "source_regressed"
    return "bar_revision" if current != previous else "unchanged"


async def check_symbol(args, symbol):
    subscription = {"symbol": symbol, "period": args.period,
                    "interval": args.interval, "seconds": args.seconds}
    url = f"{args.url.rstrip('/')}/ws/chart/{quote(symbol, safe='')}?{urlencode(subscription)}"
    row = {"symbol": symbol, "passed": False, "delivery_passed": False,
           "source_checks_passed": False, "source_change_observed": False,
           "updates": [], "heartbeats": 0}
    try:
        async with connect(url, open_timeout=10, close_timeout=3, max_size=64 * 1024 * 1024) as socket:
            previous_sequence = 0
            deadline = asyncio.get_running_loop().time() + args.timeout
            while len(row["updates"]) < args.cycles:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError("No complete chart update before the probe deadline.")
                message = json.loads(await asyncio.wait_for(socket.recv(), remaining))
                if message.get("protocol") != PROTOCOL:
                    raise ValueError("Unexpected chart protocol.")
                kind = message.get("type")
                if kind == "heartbeat":
                    row["heartbeats"] += 1
                    continue
                if kind == "hello":
                    if message.get("subscription") != subscription or message.get("broker_tick_stream") is not False:
                        raise ValueError("Subscription or upstream identity mismatch.")
                    continue
                if kind == "error":
                    raise RuntimeError(message.get("message", "Server refresh failed."))
                if kind != "chart" or message.get("subscription") != subscription:
                    raise ValueError("Unexpected message or subscription.")
                sequence = message["sequence"]
                if not isinstance(sequence, int) or sequence <= previous_sequence:
                    raise ValueError("Replayed or non-monotonic chart sequence.")
                previous_sequence = sequence
                payload = message["payload"]
                analysis, candles = payload["analysis"], payload["chart"]["candles"]
                if analysis["symbol"] != symbol or analysis["interval"] != args.interval or not candles:
                    raise ValueError("Chart stock/timeframe mismatch or empty candles.")
                for candle in candles:
                    if not (candle["low"] <= min(candle["open"], candle["close"])
                            <= max(candle["open"], candle["close"]) <= candle["high"]):
                        raise ValueError("Invalid candle geometry.")
                cache = analysis["market_cache"]
                if cache["status"] == "stale_cache_fallback":
                    raise RuntimeError("Only stale-cache fallback was delivered; not a successful feed refresh.")
                if message.get("upstream") != "periodic_rest_candles":
                    raise ValueError("Unexpected source transport.")
                latest = {**candles[-1], "volume": payload["chart"]["volume"][-1]["value"]}
                previous = row["updates"][-1]["latest_bar"] if row["updates"] else None
                change = update_change(previous, latest)
                if change == "source_regressed":
                    raise ValueError("Latest source bar regressed.")
                health = feed_health(symbol, args.interval,
                    datetime.fromtimestamp(latest["time"], timezone.utc), cache["status"])
                row["updates"].append({"sequence": sequence, "server_time_utc": message["server_time_utc"],
                    "source_as_of": analysis["as_of"], "bar_count": len(candles),
                    "last_close": candles[-1]["close"], "cache_status": cache["status"],
                    "latest_bar": latest, "source_change": change, "feed_health": health,
                    "provider": cache.get("provider"),
                    "snapshot_id": analysis.get("workspace_snapshot", {}).get("snapshot_id")})
                print(f"UPDATE {symbol} #{sequence}: {change}; {health['status']}; close {latest['close']}", flush=True)
            row["delivery_passed"] = True
            row["source_checks_passed"] = all(not source_problem(update["feed_health"]) for update in row["updates"])
            row["source_change_observed"] = any(update["source_change"] in {"new_bar", "bar_revision"} for update in row["updates"])
            row["new_bar_observed"] = any(update["source_change"] == "new_bar" for update in row["updates"])
            row["passed"] = (row["delivery_passed"] and row["source_checks_passed"]
                and (not getattr(args,"require_change",False) or row["source_change_observed"])
                and (not getattr(args,"require_new_bar",False) or row["new_bar_observed"]))
    except Exception as exc:
        # No provider credentials or raw chart contents are logged.
        row["error"] = f"{type(exc).__name__}: {exc}"[:240]
    # Preserve observed source facts even when delivery timed out part-way.
    row["source_change_observed"] = any(u["source_change"] in {"new_bar","bar_revision"} for u in row["updates"])
    row["new_bar_observed"] = any(u["source_change"] == "new_bar" for u in row["updates"])
    row["source_checks_passed"] = bool(row["updates"]) and all(not source_problem(u["feed_health"]) for u in row["updates"])
    print(f"{'PASS' if row['passed'] else 'FAIL'} {symbol}: {len(row['updates'])} chart updates; {row.get('error', 'REST candles, not ticks')}", flush=True)
    return row


async def check_origin(args):
    try:
        async with connect(f"{args.url.rstrip('/')}/ws/chart/RELIANCE.NS", origin="https://untrusted.invalid", open_timeout=10):
            return {"passed": False, "check": "foreign_browser_origin_rejected"}
    except InvalidStatus as exc:
        return {"passed": exc.response.status_code == 403, "check": "foreign_browser_origin_rejected",
                "http_status": exc.response.status_code}
    except Exception as exc:
        return {"passed": False, "check": "foreign_browser_origin_rejected", "error": type(exc).__name__}


async def main(args):
    symbols = [symbol.strip().upper() for symbol in args.symbols.split(",") if symbol.strip()]
    safety = await check_origin(args)
    rows = await asyncio.gather(*(check_symbol(args, symbol) for symbol in symbols))
    result = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "server": args.url,
        "protocol": PROTOCOL, "subscription": {"period": args.period, "interval": args.interval,
            "seconds": args.seconds, "cycles": args.cycles}, "symbols": rows, "origin_check": safety,
        "passed": bool(rows) and all(row["passed"] for row in rows) and safety["passed"],
        "source_changes_observed_for_all": bool(rows) and all(row["source_change_observed"] for row in rows),
        "limitations": ["Dashboard WebSocket delivery over periodically requested REST candles, not broker ticks.",
            "Cache hits are allowed; use test-india-feed separately for uncached provider retrieval.",
            "Observed source changes are reported separately; unchanged OHLCV is not automatically a failure.",
            "Source-clock checks do not verify holidays, halts, special sessions, last-trade latency or bar completion.",
            "Software delivery checks are not recognition accuracy or prediction validation."]}
    folder = Path(__file__).resolve().parents[1] / "artifacts" / "socket_checks" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Report: {folder / 'result.json'}", flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:8035")
    parser.add_argument("--symbols", default=",".join(INDIA))
    parser.add_argument("--period", default="5d")
    parser.add_argument("--interval", default="15m")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--require-change", action="store_true", help="Fail if actual OHLCV never changes")
    parser.add_argument("--require-new-bar", action="store_true", help="Fail if source never advances to a new bar")
    arguments = parser.parse_args()
    target = urlsplit(arguments.url)
    if target.scheme != "ws" or target.hostname not in {"127.0.0.1", "localhost", "::1"} or target.username or target.password:
        parser.error("Use a credential-free local ws:// server URL.")
    if not 30 <= arguments.seconds <= 300 or not 1 <= arguments.cycles <= 10:
        parser.error("Use 30–300 seconds and 1–10 cycles.")
    raise SystemExit(asyncio.run(main(arguments)))
