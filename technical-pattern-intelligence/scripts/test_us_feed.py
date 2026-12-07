"""Make a direct, uncached market-data check for a small US symbol set."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from pattern_intelligence.market_data import MarketDataRouter
from pattern_intelligence.settings import PROJECT_ROOT


DEFAULT_SYMBOLS = "AAPL,MSFT,NVDA,SPY,QQQ"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default=DEFAULT_SYMBOLS, help="Comma-separated Yahoo Finance symbols")
    parser.add_argument("--period", default="5d")
    parser.add_argument("--interval", default="15m")
    args = parser.parse_args()
    symbols = [symbol.strip().upper() for symbol in args.symbols.split(",") if symbol.strip()]
    checked_at = datetime.now(timezone.utc)
    results = []
    provider = MarketDataRouter()

    for symbol in symbols:
        try:
            result = provider.fetch_with_metadata(symbol, args.period, args.interval, cache=False)
            bars = result.data
            latest = bars.iloc[-1]
            timestamp = latest["Date"].to_pydatetime().replace(tzinfo=timezone.utc)
            results.append({
                "symbol": symbol,
                "status": "provider_data_received",
                "provider": result.provider_name,
                "bars": len(bars),
                "latest_bar_utc": timestamp.isoformat(),
                "latest_bar_age_minutes": round((checked_at - timestamp).total_seconds() / 60, 1),
                "last_close": float(latest["Close"]),
                "volume_available": bool((bars["Volume"] > 0).any()),
            })
        except Exception as exc:  # Keep checking other symbols after a provider failure.
            results.append({"symbol": symbol, "status": "unavailable", "error": str(exc)[:500]})

    stamp = checked_at.strftime("%Y%m%dT%H%M%SZ")
    output_dir = PROJECT_ROOT / "artifacts" / "us_feed_checks" / stamp
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "checked_at_utc": checked_at.isoformat(),
        "provider_selection": provider.provider,
        "cache_bypassed": True,
        "period": args.period,
        "interval": args.interval,
        "results": results,
    }
    path = output_dir / "result.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"US market-data check · {args.interval} bars · {args.period} · {checked_at:%Y-%m-%d %H:%M:%S} UTC")
    print("Direct selected-provider request; local cache bypassed.")
    for result in results:
        if result["status"] == "provider_data_received":
            volume = "volume present" if result["volume_available"] else "volume unavailable/zero"
            print(f"PASS  {result['symbol']} ({result['provider']}): {result['bars']} bars; last bar {result['latest_bar_utc']}; {volume}")
        else:
            print(f"FAIL  {result['symbol']}: {result['error']}")
    print(f"Report: {path}")
    return 0 if results and all(row["status"] == "provider_data_received" for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
