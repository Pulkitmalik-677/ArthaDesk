"""Measure rules on human-labelled blind windows; never score unreviewed rows."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import pandas as pd

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.pattern_names import display_pattern_name
from pattern_intelligence.research_controls import recognition_metrics, localization_report
from pattern_intelligence.chart_evidence import evidence_span
from pattern_intelligence.settings import ARTIFACTS_DIR
from pattern_intelligence.service import _canonical_pattern


def evaluate(path):
    source=Path(path);payload=json.loads(source.read_text(encoding="utf-8"))
    truth,predictions,rows,agreements=[],[],[],[]
    for sample in payload["samples"]:
        if sample.get("reviewed") is not True:continue
        if not sample.get("reviewer") or not isinstance(sample.get("labels"),list):
            raise ValueError("Each reviewed window needs a reviewer and explicit labels (or []).")
        frame=add_technical_features(pd.DataFrame(sample["candles"]))
        detector=PatternDetector()
        # Morphology labels only: structure localization is a separate benchmark.
        signals=[s for s in detector.detect_at(frame,len(frame)-1) if s.source!="price_structure"]
        found=sorted({display_pattern_name(_canonical_pattern(s.pattern,s.expected_direction)) for s in signals})
        expected=sorted({display_pattern_name(label) for label in sample["labels"]})
        truth.append(expected);predictions.append(found)
        row={"id":sample["id"],"truth":expected,"predicted":found,"reviewer":sample["reviewer"]}
        if sample.get("annotations") is not None:
            detected=[]
            for signal in signals:
                event=signal.to_dict();event["bar_index"]=len(frame)-1
                span=evidence_span(event,frame)
                detected.append({"label":display_pattern_name(_canonical_pattern(signal.pattern,signal.expected_direction)),
                    "start_index":span["start_index"],"end_index":span["end_index"]})
            # Equivalent alias detections are not extra localization false positives.
            detected=list({(d['label'],d['start_index'],d['end_index']):d for d in detected}.values())
            annotations=[{**a,"label":display_pattern_name(a['label'])} for a in sample['annotations']]
            row['localization']=localization_report(annotations,detected)
        second=sample.get("second_reviewer")
        if isinstance(second,dict) and second.get('reviewer') and isinstance(second.get('labels'),list):
            if second['reviewer']==sample['reviewer']:raise ValueError('Independent second reviewer must have a different identifier')
            other={display_pattern_name(label) for label in second['labels']};first=set(expected)
            agreements.append({'id':sample['id'],'exact_agreement':first==other,
                               'jaccard':len(first&other)/len(first|other) if first|other else 1.})
        rows.append(row)
    if not truth:
        return {"status":"blocked_no_independent_labels","reviewed_windows":0,"promotion_allowed":False,
                "note":"Unreviewed windows were not treated as negatives; no accuracy percentage was computed."}
    return {"status":"reviewed_benchmark","metrics":recognition_metrics(truth,predictions),"rows":rows,
            "reviewer_agreement":{"paired_windows":len(agreements),"rows":agreements},
            "source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"promotion_allowed":False,
            "limitations":["Human review provenance is recorded, not independently certified by software.",
                           "Span localization and inter-reviewer agreement need completed annotations.",
                           "Classification labels do not measure price outcomes."]}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--reviews",required=True)
    args=parser.parse_args();report=evaluate(args.reviews)
    folder=ARTIFACTS_DIR/"recognition_evaluations"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    (folder/"result.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({"status":report["status"],"report":str(folder/"result.json")},indent=2))
    return 0 if report["status"]=="reviewed_benchmark" else 2


if __name__=="__main__":raise SystemExit(main())
