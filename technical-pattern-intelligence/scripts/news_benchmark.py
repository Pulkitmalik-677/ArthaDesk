"""Labelling workflow and strict evaluation for the Indian news benchmark.

Subcommands: template, sheet, merge, status, evaluate. Writing commands create new timestamped
directories and never edit inputs. `evaluate` exits 2 when it refuses.
"""
import argparse
import json
import sys

from pattern_intelligence import news_benchmark as nb
from pattern_intelligence import ai_pilot
from pattern_intelligence.research_provenance import new_run_directory
from pattern_intelligence.review_benchmark import BenchmarkRefusal
from pattern_intelligence.settings import ARTIFACTS_DIR
from pattern_intelligence.review_benchmark import PILOT_BANNER

ROOT = ARTIFACTS_DIR / "news_benchmark"
STORE = ARTIFACTS_DIR / "news" / "stock_news.sqlite3"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("template", help="sample stored articles into an unlabelled master file (read-only on the store)")
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--seed", type=int, default=20261116)
    p.add_argument("--store", default=str(STORE))
    p = sub.add_parser("sheet")
    p.add_argument("--labels", required=True)
    p.add_argument("--reviewer", required=True)
    p = sub.add_parser("merge")
    p.add_argument("--labels", required=True)
    p.add_argument("--sheet", action="append", required=True)
    p = sub.add_parser("status")
    p.add_argument("--labels", required=True)
    p = sub.add_parser("evaluate")
    p.add_argument("--labels", required=True)
    p.add_argument("--exclude-disputed", action="store_true")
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
            print(ai_pilot.export_news_sheet(args.labels, args.reviewer, ARTIFACTS_DIR / "pilot_benchmark" / "sheets"))
            print(PILOT_BANNER)
            return 0
        if args.command == "pilot-merge":
            print(ai_pilot.merge_news_sheets(args.labels, args.sheet, ARTIFACTS_DIR / "pilot_benchmark" / "labels"))
            print(PILOT_BANNER)
            return 0
        if args.command == "pilot-evaluate":
            report = nb.evaluate_file(args.labels, pilot=True, exclude_disputed=args.exclude_disputed, min_reviewers=args.min_reviewers)
            folder = new_run_directory(ARTIFACTS_DIR / "pilot_evaluations")
            (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (folder / "index_link_split.json").write_text(json.dumps(ai_pilot.index_link_split(report), indent=2), encoding="utf-8")
            print(json.dumps({"banner": report["banner"], "status": report["status"], "report": str(folder / "result.json")}, indent=2))
            return 0
        if args.command == "template":
            master = nb.build_master(nb.load_articles_readonly(args.store), count=args.count, seed=args.seed)
            print(nb.write_master(master, ROOT / "labels"))
        elif args.command == "sheet":
            print(nb.make_sheet(args.labels, args.reviewer, ROOT / "sheets"))
        elif args.command == "merge":
            print(nb.merge_sheets(args.labels, args.sheet, ROOT / "labels"))
        elif args.command == "status":
            print(json.dumps(nb.status_report(json.loads(open(args.labels, encoding="utf-8").read())), indent=2))
        else:
            report = nb.evaluate_file(args.labels, exclude_disputed=args.exclude_disputed)
            folder = new_run_directory(ARTIFACTS_DIR / "news_evaluations")
            (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps({"status": report["status"], "items_scored": report["items_scored"],
                              "report": str(folder / "result.json")}, indent=2))
    except BenchmarkRefusal as refusal:
        print(f"REFUSED: {refusal}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
