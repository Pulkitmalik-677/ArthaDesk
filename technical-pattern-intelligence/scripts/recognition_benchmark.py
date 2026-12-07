"""Reviewer workflow and strict evaluation for the chart-recognition benchmark.

Subcommands: init, sheet, merge, status, disagreements, subset, evaluate.
Every command that writes creates a new timestamped directory and never edits its inputs.
`evaluate` exits 2 (and writes no result) when the benchmark refuses to run.
"""
import argparse
import json
import sys

from pattern_intelligence import ai_pilot
from pattern_intelligence.research_provenance import new_run_directory
from pattern_intelligence.review_benchmark import (BenchmarkRefusal, evaluate_file, extract_reviewed_subset,
                                                  init_labels, list_disagreements, make_sheet, merge_sheets,
                                                  status_report)
from pattern_intelligence.settings import ARTIFACTS_DIR
from pattern_intelligence.review_benchmark import PILOT_BANNER

ROOT = ARTIFACTS_DIR / "recognition_benchmark"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="copy a frozen pack into a new unlabelled schema 3 labels file")
    p.add_argument("--pack", required=True)
    p = sub.add_parser("sheet", help="issue a blind sheet for one human reviewer")
    p.add_argument("--labels", required=True)
    p.add_argument("--reviewer", required=True)
    p = sub.add_parser("merge", help="merge completed, attested reviewer sheets into a new labels file")
    p.add_argument("--labels", required=True)
    p.add_argument("--sheet", action="append", required=True)
    p = sub.add_parser("status")
    p.add_argument("--labels", required=True)
    p = sub.add_parser("disagreements")
    p.add_argument("--labels", required=True)
    p = sub.add_parser("subset", help="copy only fully reviewed windows to a new labels file")
    p.add_argument("--labels", required=True)
    p = sub.add_parser("evaluate", help="score the rule engine against reviewed labels")
    p.add_argument("--labels", required=True)
    p.add_argument("--exclude-disputed", action="store_true")
    p.add_argument("--min-reviewers", type=int, default=2)
    p = sub.add_parser("pilot-sheet", help="export a BLIND sheet for an AI reviewer (ai:model-<date>); pilot tier only")
    p.add_argument("--labels", required=True)
    p.add_argument("--reviewer", required=True, help="ai:model-<date>, e.g. ai:model-20261117")
    p = sub.add_parser("pilot-merge", help="merge returned AI pilot sheets into a separate pilot labels file")
    p.add_argument("--labels", required=True)
    p.add_argument("--sheet", action="append", required=True)
    p = sub.add_parser("pilot-evaluate", help="evaluate a pilot labels file. Stamped: " + PILOT_BANNER)
    p.add_argument("--labels", required=True)
    p.add_argument("--exclude-disputed", action="store_true")
    p.add_argument("--min-reviewers", type=int, default=1)
    args = parser.parse_args(argv)
    try:
        if args.command == "pilot-sheet":
            print(ai_pilot.export_chart_sheet(args.labels, args.reviewer, ARTIFACTS_DIR / "pilot_benchmark" / "sheets"))
            print(PILOT_BANNER)
            return 0
        if args.command == "pilot-merge":
            print(ai_pilot.merge_chart_sheets(args.labels, args.sheet, ARTIFACTS_DIR / "pilot_benchmark" / "labels"))
            print(PILOT_BANNER)
            return 0
        if args.command == "pilot-evaluate":
            report = evaluate_file(args.labels, pilot=True, exclude_disputed=args.exclude_disputed, min_reviewers=args.min_reviewers)
            folder = new_run_directory(ARTIFACTS_DIR / "pilot_evaluations")
            (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (folder / "vocabulary_split.json").write_text(json.dumps(ai_pilot.vocabulary_split(report), indent=2), encoding="utf-8")
            print(json.dumps({"banner": report["banner"], "status": report["status"], "report": str(folder / "result.json")}, indent=2))
            return 0
        if args.command == "init":
            print(init_labels(args.pack, ROOT / "labels"))
        elif args.command == "sheet":
            print(make_sheet(args.labels, args.reviewer, ROOT / "sheets"))
        elif args.command == "merge":
            print(merge_sheets(args.labels, args.sheet, ROOT / "labels"))
        elif args.command == "status":
            print(json.dumps(status_report(args.labels), indent=2))
        elif args.command == "disagreements":
            print(json.dumps(list_disagreements(args.labels), indent=2))
        elif args.command == "subset":
            print(extract_reviewed_subset(args.labels, ROOT / "labels"))
        else:
            report = evaluate_file(args.labels, exclude_disputed=args.exclude_disputed, min_reviewers=args.min_reviewers)
            folder = new_run_directory(ARTIFACTS_DIR / "recognition_evaluations")
            (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps({"status": report["status"], "windows_scored": report["windows_scored"],
                              "report": str(folder / "result.json")}, indent=2))
    except BenchmarkRefusal as refusal:
        print(f"REFUSED: {refusal}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
