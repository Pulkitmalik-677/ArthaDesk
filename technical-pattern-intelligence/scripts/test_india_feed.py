"""Make uncached Indian-market feed checks without changing saved bar histories."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json

from pattern_intelligence.market_data import MarketDataRouter
from pattern_intelligence.feed_health import feed_health, source_problem
from pattern_intelligence.settings import PROJECT_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default="^NSEI,^NSEBANK,RELIANCE.NS,HDFCBANK.NS,ICICIBANK.NS")
    parser.add_argument("--period", default="5d")
    parser.add_argument("--interval", default="15m")
    args = parser.parse_args()
    symbols = [item.strip().upper() for item in args.symbols.split(",") if item.strip()]
    checked_at = datetime.now(timezone.utc)
    provider = MarketDataRouter()
    results = []
    for symbol in symbols:
        try:
            result = provider.fetch_with_metadata(symbol, args.period, args.interval, cache=False)
            bars = result.data
            latest = bars.iloc[-1]
            received_at = datetime.now(timezone.utc)
            health = feed_health(symbol, args.interval, latest["Date"], result.cache_status, received_at)
            results.append({
                "symbol": symbol, "status": "provider_data_received", "provider": result.provider_name,
                "bars": len(bars), "latest_bar_utc": health["latest_bar_utc"],
                "received_at_utc": received_at.isoformat(), "feed_health": health,
                "latest_bar_age_minutes": round(health["source_bar_age_seconds"]/60, 1),
                "last_close": float(latest["Close"]),
                "volume_available": bool((bars["Volume"]>0).any()),
                "latest_bar_completion_verified": False,
            })
        except (RuntimeError, ValueError, OSError) as error:
            results.append({"symbol": symbol, "status": "unavailable", "error": str(error)[:500]})
    destination = PROJECT_ROOT / "artifacts" / "india_feed_checks" / checked_at.strftime("%Y%m%dT%H%M%SZ")
    destination.mkdir(parents=True, exist_ok=True)
    report = {"checked_at_utc": checked_at.isoformat(), "provider_selection": provider.provider,
              "cache_bypassed": True, "period": args.period, "interval": args.interval, "results": results,
              "retrieval_passed": bool(results) and all(row["status"] == "provider_data_received" for row in results),
              "source_checks_passed": bool(results) and all(row["status"] == "provider_data_received" and not source_problem(row["feed_health"]) for row in results),
              "limitations": ["Source age is bar-start age, not last-trade latency or candle-close verification.",
                              "Regular-session clock checks do not verify holidays, halts or special sessions.",
                              "Outside the clock window and on daily+ bars, live freshness is not assessed."]}
    path = destination / "result.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Indian market-data check · {args.interval} · {args.period} · direct provider request")
    for row in results:
        if row["status"] == "provider_data_received":
            verdict = "WARN" if source_problem(row["feed_health"]) else "PASS"
            print(f"{verdict} {row['symbol']} ({row['provider']}): {row['bars']} bars; last {row['latest_bar_utc']}; {row['feed_health']['status']}")
        else:
            print(f"FAIL {row['symbol']}: {row['error']}")
    print(f"Report: {path}")
    return 0 if report["retrieval_passed"] and report["source_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
