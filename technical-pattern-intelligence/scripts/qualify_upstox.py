"""Bounded, read-only Upstox qualification. Skips cleanly without entitled credentials.

Credentials come from the process environment or `.env.local` (UPSTOX_ACCESS_TOKEN and
UPSTOX_QUALIFICATION_OPT_IN=1). Nothing is printed or saved about the token. No orders, no paid
streams, no endpoint outside the allowlist, and a request budget (default 60).

Exit codes: 0 = not run (no credentials/opt-in), or run finished with every check passed or inputs
missing; 1 = at least one check failed or a guard refused a request.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from pattern_intelligence.research_provenance import new_run_directory
from pattern_intelligence.settings import ARTIFACTS_DIR, PROJECT_ROOT
from pattern_intelligence.upstox_qualification import (DEFAULT_SYMBOLS, GuardedClient, QualificationRefusal, credential_gate,
                                                       not_run_report, run_qualification)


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
    folder = new_run_directory(ARTIFACTS_DIR / "upstox_qualification")
    gate = credential_gate(PROJECT_ROOT)
    if not gate["run"]:
        report = not_run_report(gate)
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(gate["status"])
        print(gate["reason"])
        print(f"Record: {folder / 'result.json'}")
        return 0
    if not 1 <= args.max_requests <= 200 or not 1 <= args.days <= 60:
        print("REFUSED: --max-requests must be 1-200 and --days 1-60", file=sys.stderr)
        return 1
    client = GuardedClient(gate["token"], max_requests=args.max_requests)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    try:
        report = run_qualification(client, symbols, args.interval, args.days, _load(args.calendar), _load(args.actions),
                                   sleep=time.sleep, second_pull_after_seconds=args.second_pull_after_seconds,
                                   requests_made=lambda: client.requests_made)
    except QualificationRefusal as refusal:
        report = {"status": "refused", "reason": str(refusal), "requests_made": client.requests_made,
                  "paid_api_usage_enabled": False, "orders_placed": False}
    (folder / "result.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"status": report["status"], "requests_made": report.get("requests_made"), "report": str(folder / "result.json")}, indent=2))
    return 1 if report["status"] in ("complete_with_failures", "refused") else 0


if __name__ == "__main__":
    raise SystemExit(main())
