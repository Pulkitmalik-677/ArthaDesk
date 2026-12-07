"""Audit an existing saved qualification without refitting or selecting a model."""
import argparse
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd

from pattern_intelligence.modeling import MODEL_INPUT_COLUMNS
from pattern_intelligence.research_controls import purged_partitions, date_block_comparison


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--input-run",required=True)
    folder=Path(parser.parse_args().input_run)
    report=json.loads((folder/"result.json").read_text(encoding="utf-8"))
    data=pd.read_csv(folder/"events.csv")
    data=data[(data.expected_direction!=0)&data.outcome_success.notna()]
    train,calibration,test=purged_partitions(data)
    artifact=joblib.load(folder/"research_only.joblib")
    raw=artifact["model"].predict_proba(test[MODEL_INPUT_COLUMNS])[:,1]
    logits=np.log(np.clip(raw,1e-6,1-1e-6)/(1-np.clip(raw,1e-6,1-1e-6)))
    probability=artifact["calibrator"].predict_proba(logits.reshape(-1,1))[:,1]
    y=test.outcome_success.to_numpy(dtype=int)
    brier=float(np.mean((probability-y)**2))
    if abs(brier-report["fixed_gradient_model"]["brier_score"])>1e-8:
        raise ValueError("Saved predictions did not reproduce original Brier score; no audit written")
    audit={"source":"Existing frozen qualification; no refitting", "brier_reproduced":True,
        "positive_predictions_at_0_5":int((probability>=.5).sum()),
        "majority_accuracy":float(max(y.mean(),1-y.mean())),
        "decision_readiness":"blocked_single_class" if len(set(probability>=.5))==1 else "research_only",
        "paired_date_diagnostic":date_block_comparison(test.event_date.tolist(),y,probability,train.outcome_success.mean()),
        "promotion_allowed":False}
    destination=folder/"AUDIT.json"
    if destination.exists():raise ValueError("Audit already exists; preserve it rather than overwriting")
    destination.write_text(json.dumps(audit,indent=2),encoding="utf-8")
    print(json.dumps(audit,indent=2))


if __name__=="__main__":main()
