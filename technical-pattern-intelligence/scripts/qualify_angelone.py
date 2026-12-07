"""Bounded, read-only Angel One SmartAPI qualification. Skips cleanly without credentials.

Needs ANGELONE_API_KEY, ANGELONE_CLIENT_CODE, ANGELONE_PIN, ANGELONE_TOTP_SECRET and ANGELONE_OPT_IN=1 in the process
environment or .env.local (read by this script only; the live app's loader does not know them). Otherwise it reports
`not run: no credentials` and makes no network call. It runs the same five checks as the Upstox qualification
(calendar, gap and reconnect recovery, closure and reconciliation, corporate actions, indicator parity) against the
Angel One candle feed. Yahoo remains the app's default source. No orders, no streams, no paid usage; request budget
default 60.

Exit codes: 0 = not run, or finished with every check passed or inputs missing; 1 = a check failed or a guard refused.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from pattern_intelligence.angelone_adapter import AngelOneRefusal, GuardedAngelOne, credential_gate, not_run_report
from pattern_intelligence.research_provenance import new_run_directory
from pattern_intelligence.settings import ARTIFACTS_DIR, PROJECT_ROOT
from pattern_intelligence.upstox_qualification import DEFAULT_SYMBOLS, run_qualification


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--interval", default="15m", choices=("5m", "15m", "60m"))
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--calendar", help="Reviewed trading calendar JSON (see config/nse-calendar.example.json)")
    parser.add_argument("--actions", help="Reviewed corporate-actions JSON (see config/corporate-actions.example.json)")
    parser.add_argument("--max-requests", type=int, default=60)
    parser.add_argument("--second-pull-after-seconds", type=int, default=0)
    args = parser.parse_args(argv)
    folder = new_run_directory(ARTIFACTS_DIR / "angelone_qualification")
    gate = credential_gate(PROJECT_ROOT)
    if not gate["run"]:
        (folder / "result.json").write_text(json.dumps(not_run_report(gate), indent=2), encoding="utf-8")
        print(gate["status"])
        print(gate["reason"])
        print(f"Record: {folder / 'result.json'}")
        return 0
    if not 1 <= args.max_requests <= 200 or not 1 <= args.days <= 60:
        print("REFUSED: --max-requests must be 1-200 and --days 1-60", file=sys.stderr)
        return 1
    client = GuardedAngelOne(gate["credentials"], max_requests=args.max_requests)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    try:
        report = run_qualification(client, symbols, args.interval, args.days, _load(args.calendar), _load(args.actions),
                                   sleep=time.sleep, second_pull_after_seconds=args.second_pull_after_seconds,
                                   requests_made=lambda: client.requests_made, provider="Angel One SmartAPI", refusals=AngelOneRefusal)
    except AngelOneRefusal as refusal:
        report = {"status": "refused", "reason": str(refusal), "provider": "Angel One SmartAPI", "requests_made": client.requests_made,
                  "paid_api_usage_enabled": False, "orders_placed": False}
    (folder / "result.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"status": report["status"], "requests_made": report.get("requests_made"), "report": str(folder / "result.json")}, indent=2))
    return 1 if report["status"] in ("complete_with_failures", "refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
