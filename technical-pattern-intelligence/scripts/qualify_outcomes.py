"""Offline, versioned outcome-model qualification on saved Indian daily data.

Never overwrites the deployed artifacts or downloads prices. Existing historical
prices are revealed research data, not a new untouched holdout.
"""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path

import pandas as pd
from sklearn.base import clone
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.modeling import train_outcome_ranker, MODEL_INPUT_COLUMNS
from pattern_intelligence.research import build_event_ledger, ResearchPolicy
from pattern_intelligence.research_controls import purged_partitions, probability_report
from pattern_intelligence.settings import PROJECT_ROOT,ARTIFACTS_DIR,INDIA_BENCHMARK_SOURCES


def main():
    folder=ARTIFACTS_DIR/"outcome_qualification"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    histories={};inputs=[]
    for symbol,filename in INDIA_BENCHMARK_SOURCES:
        path=PROJECT_ROOT/"data/raw/market_cache"/filename
        if not path.exists():continue
        histories[symbol]=load_ohlcv_csv(path)
        histories[symbol].to_csv(folder/filename,index=False)
        inputs.append({"symbol":symbol,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
            "start":str(histories[symbol].Date.min()),"end":str(histories[symbol].Date.max())})
    if "^NSEI" not in histories:raise ValueError("Saved NIFTY daily benchmark is required")
    policy=ResearchPolicy()
    print("Building timestamped events from frozen saved data; no provider calls...",flush=True)
    # This is an equity excess-return experiment. Index direction must instead
    # use the separate absolute-return transition protocol, never self-excess.
    labelled={symbol:frame for symbol,frame in histories.items() if not symbol.startswith('^')}
    events=build_event_ledger(labelled,histories["^NSEI"],policy)
    events.to_csv(folder/"events.csv",index=False)
    metrics,model=train_outcome_ranker(events,folder/"research_only.joblib")
    baselines={}
    if model is not None:
        eligible=events[(events.expected_direction!=0)&events.outcome_success.notna()]
        train,calibration,test=purged_partitions(eligible)
        logistic=Pipeline([("features",clone(model.named_steps["features"])),
                           ("model",LogisticRegression(C=.1,max_iter=3000,random_state=42))])
        logistic.fit(train[MODEL_INPUT_COLUMNS],train.outcome_success.astype(int))
        p=logistic.predict_proba(test[MODEL_INPUT_COLUMNS])[:,1]
        baselines["fixed_logistic_uncalibrated"]=probability_report(test.outcome_success,p,train.outcome_success.mean())
        baselines["majority_accuracy"]=float(max(test.outcome_success.mean(),1-test.outcome_success.mean()))
    report={"created_at_utc":datetime.now(timezone.utc).isoformat(),"inputs":inputs,"events":len(events),
        "labelled_symbols":sorted(labelled),"reference_only_symbols":["^NSEI","^NSEBANK"],
        "target_scope":"Equity benchmark-relative outcomes only; no index direction claim",
        "fixed_gradient_model":metrics,"baselines":baselines,"promotion_allowed":False,
        "limitations":["Already examined historical data, not a fresh or prospective holdout.",
            "Legacy five-bar benchmark-relative close-to-close label; not net executable returns.",
            "Corporate actions and complete exchange-session coverage remain independently unverified.",
            "Event labels can overlap within partitions; counts are not independent trade counts.",
            "No recognition accuracy can be inferred from outcome labels; no model chosen by test-set performance."]}
    (folder/"result.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({"folder":str(folder),"events":len(events),"trained":metrics["trained"],
        "probability_evaluation":metrics.get("probability_evaluation"),"promotion_allowed":False},indent=2),flush=True)


if __name__=="__main__":main()
