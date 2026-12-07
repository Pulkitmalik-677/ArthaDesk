"""Freeze a blind Indian recognition benchmark from existing caches only.

No detector predictions, future returns or Bitcoin examples become labels.
Reviewers must label all patterns ending at the final visible source candle.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.recognition_learning import export_review_windows
from pattern_intelligence.assurance import readiness
from pattern_intelligence.settings import PROJECT_ROOT, ARTIFACTS_DIR, INDIA_BENCHMARK_SOURCES

SOURCES = INDIA_BENCHMARK_SOURCES


def main():
    folder=ARTIFACTS_DIR/"qualification"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    samples,inputs,missing=[],[],[]
    for symbol,filename in SOURCES:
        path=PROJECT_ROOT/"data"/"raw"/"market_cache"/filename
        if not path.exists():
            missing.append(filename);continue
        data=load_ohlcv_csv(path)
        group=folder/path.stem
        result=export_review_windows(data,symbol,"1d",group,stride=max(40,len(data)//20))
        payload=json.loads(Path(result["review_file"]).read_text(encoding="utf-8"))
        for sample in payload["samples"]:
            sample["image"]=path.stem+"/"+sample["image"]
            sample["annotations"]=None
            sample["second_reviewer"]=None
            sample["adjudication"]=None
            samples.append(sample)
        # Copy the exact normalized source for reproducible proposals/evaluation.
        data.to_csv(group/"source.csv",index=False)
        inputs.append({"symbol":symbol,"file":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                       "start":str(data.Date.min()),"end":str(data.Date.max()),"bars":len(data)})
    review={"schema_version":2,"blind":True,"source":"archived Indian candles, not live", "samples":samples,
        "annotation_policy":"Labels may overlap. [] is an explicit reviewed no-pattern example; null is unreviewed. Annotate spans as {label,start_index,end_index}, relative to the 40 displayed candles. Do not consult future candles or detector proposals. Record disagreement and adjudication separately."}
    (folder/"reviews.json").write_text(json.dumps(review,indent=2),encoding="utf-8")
    protocol={"version":1,"created_at_utc":datetime.now(timezone.utc).isoformat(),"inputs":inputs,
        "missing_sources":missing,"windows":len(samples),"reviewed_windows":0,"promotion_allowed":False,
        "recognition_metrics":["per-label precision/recall/F1","no-pattern false alarms","span localization","reviewer agreement"],
        "outcome_policy":{"baseline":"Supertrend20/2", "macd":"12/26/9","horizons":[1,3,5,10],
            "entry":"next observed open", "ambiguity":"reported separately; no inferred OHLC path",
            "cost_policy":"instrument-specific execution assumptions required before trading claims"},
        "ablation_order":["Supertrend","+sequence","+causal levels","+MACD","+valid volume/VWAP","+completed higher timeframe"],
        "split":"Global timestamp-grouped, outcome-purged train/calibration/test; untouched future shadow period required",
        "release":readiness()}
    (folder/"protocol.json").write_text(json.dumps(protocol,indent=2),encoding="utf-8")
    print(json.dumps({"folder":str(folder),"windows":len(samples),"reviewed":0,"missing":missing},indent=2))


if __name__=="__main__":main()
