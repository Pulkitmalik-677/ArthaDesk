"""Optional, off-by-default comparison of Yahoo daily closes and the latest price with NSE's official MCP service.

Off unless you pass --enable or set ARTHADESK_NSE_CROSSCHECK=1 in the process environment. Read only: it reports differences
and never changes any displayed or cached data. If the NSE endpoint is unreachable the result is `unavailable`, exit code 0.
"""
import argparse
import json

from pattern_intelligence.nse_crosscheck import DEFAULT_SYMBOLS, NOT_RUN, NseMcpClient, enabled, run_crosscheck
from pattern_intelligence.research_provenance import new_run_directory
from pattern_intelligence.settings import ARTIFACTS_DIR


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", action="store_true", help="run the check (otherwise off)")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--months", type=int, default=1, choices=(1, 2, 3))
    parser.add_argument("--max-requests", type=int, default=30)
    args = parser.parse_args(argv)
    is_enabled = enabled(flag=args.enable)
    folder = new_run_directory(ARTIFACTS_DIR / "nse_crosscheck")
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    report = run_crosscheck(symbols, is_enabled=is_enabled, client=NseMcpClient(max_requests=args.max_requests) if is_enabled else None,
                            months=args.months)
    (folder / "result.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    if report["status"] == NOT_RUN:
        print(NOT_RUN)
        print("Pass --enable or set ARTHADESK_NSE_CROSSCHECK=1. No network call was made.")
    else:
        print(report["banner"])
        for symbol, entry in report.get("symbols", {}).items():
            quote, closes = entry.get("latest_quote", {}), entry.get("daily_closes", {})
            q = ("unavailable" if quote.get("status") == "unavailable" else
                 f"yahoo {quote['yahoo_price']:.2f} vs NSE {quote['nse_price']:.2f} ({quote['difference_pct']:+.3f}%)") if quote else entry.get("reason", "")
            c = ("unavailable" if closes.get("status") == "unavailable" else
                 f"{closes['within_tolerance']}/{closes['compared']} closes within {closes['tolerance_pct']}%") if closes else ""
            print(f"{symbol}: {entry.get('status')} | latest: {q} | daily: {c}")
        print(f"Overall: {report['status']}")
    print(f"Record: {folder / 'result.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
