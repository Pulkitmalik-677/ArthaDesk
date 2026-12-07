"""Freeze a forward-outcome protocol and evaluate recorded signals under it.

    freeze   --protocol config/forward-outcome-protocol-v1.json     (writes a frozen copy to a new directory)
    evaluate --protocol <protocol.json> --manifest <manifest.json> --stage development|confirmatory

Manifest (JSON): {"signals": "<signals.json>", "closed_through": "<UTC time bars are known closed>",
                  "costs_bps": {"SYMBOL": <positive round-trip bps>},
                  "bars": {"SYMBOL|interval": "<csv with Date,Open,High,Low,Close>"}}

Run `confirmatory` once per frozen protocol, on untouched prospective signals only. This tool
refuses a second look. Do not point `development` at data that a later confirmatory run will use.
Exit code 2 means the harness refused.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from pattern_intelligence.forward_protocol import ProtocolRefusal, evaluate_signals, freeze_protocol
from pattern_intelligence.research_provenance import new_run_directory, sha256_file
from pattern_intelligence.settings import ARTIFACTS_DIR

ROOT = ARTIFACTS_DIR / "forward_outcome_evaluations"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--protocol", required=True)
    run = sub.add_parser("evaluate")
    run.add_argument("--protocol", required=True)
    run.add_argument("--manifest", required=True)
    run.add_argument("--stage", choices=("development", "confirmatory"), default="development")
    args = parser.parse_args(argv)
    try:
        protocol = json.loads(Path(args.protocol).read_text(encoding="utf-8"))
        if args.command == "freeze":
            frozen = freeze_protocol(protocol, pd.Timestamp.now(tz="UTC"))
            folder = new_run_directory(ROOT / "protocols")
            (folder / "protocol.json").write_text(json.dumps(frozen, indent=2), encoding="utf-8")
            print(json.dumps({"protocol": str(folder / "protocol.json"), "sha256": frozen["frozen_sha256"],
                              "frozen_at_utc": frozen["frozen_at_utc"]}, indent=2))
            return 0
        manifest_path = Path(args.manifest)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        base = manifest_path.parent
        signals = json.loads((base / manifest["signals"]).read_text(encoding="utf-8"))
        bars, hashes = {}, {"signals": sha256_file(base / manifest["signals"])}
        for key, location in manifest["bars"].items():
            symbol, interval = key.split("|", 1)
            bars[(symbol, interval)] = pd.read_csv(base / location)
            hashes[key] = sha256_file(base / location)
        report = evaluate_signals(signals, bars, manifest["closed_through"], manifest["costs_bps"], protocol,
                                  stage=args.stage, registry_dir=ROOT / "untouched_registry")
        report["provenance"]["inputs"].update({"input_sha256": hashes, "manifest_sha256": sha256_file(manifest_path)})
        folder = new_run_directory(ROOT / args.stage)
        (folder / "result.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps({"stage": report["stage"], "evidence_class": report["evidence_class"],
                          "verdict_primary_horizon": report["verdict_primary_horizon"],
                          "evidence_gates_met": report["promotion"]["evidence_gates_met"],
                          "report": str(folder / "result.json")}, indent=2))
    except ProtocolRefusal as refusal:
        print(f"REFUSED: {refusal}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
