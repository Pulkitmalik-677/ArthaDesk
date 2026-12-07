"""Supervised multi-label recognition from reviewed real candle windows.

Training never uses the rule engine's predictions as target labels. Adjacent
train/test windows are purged using their actual timestamps. Empty labels are
explicit reviewed negatives; null labels are unfinished reviews.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .vision import image_features, render_candle_window


WINDOW=40
ARTIFACT_NAME="reviewed_recognition.joblib"


def features(data, include_image=True):
    window=data.iloc[-WINDOW:]
    if len(window)!=WINDOW:
        raise ValueError("Recognition learning requires 40 candles per reviewed window")
    ohlc=window[["Open","High","Low","Close"]].to_numpy(dtype=float)
    if not np.isfinite(ohlc).all() or np.any(ohlc[:,1]<np.max(ohlc[:,[0,2,3]],axis=1)) or np.any(ohlc[:,2]>np.min(ohlc[:,[0,1,3]],axis=1)):
        raise ValueError("Invalid OHLC geometry in reviewed example")
    scale=max(float(ohlc[:,1].max()-ohlc[:,2].min()),1e-9)
    numerical=((ohlc-ohlc[-1,3])/scale).reshape(-1)
    volume=window["Volume"].to_numpy(dtype=float)
    if not np.isfinite(volume).all() or np.any(volume<0):
        raise ValueError("Invalid volume in reviewed example")
    volume=np.log1p(volume)/max(float(np.log1p(volume).max()),1.)
    if not include_image:
        return np.concatenate([numerical,volume])
    raster=image_features(render_candle_window(window,WINDOW-1))
    return np.concatenate([numerical,volume,raster])


def export_review_windows(data,symbol,interval,directory,stride=10):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/"reviews.json"
    if path.exists():
        raise ValueError("Review file already exists; choose a new output directory to preserve annotations")
    if stride < 1:
        raise ValueError("Review stride must be positive")
    records=[]
    for end in range(WINDOW-1,len(data)-1,stride):
        window=data.iloc[end-WINDOW+1:end+1].copy()
        candles=[]
        for row in window.to_dict("records"):
            candles.append({"Date":pd.Timestamp(row["Date"]).isoformat(),**{key:float(row[key]) for key in ("Open","High","Low","Close","Volume")}})
        digest=hashlib.sha256((symbol+interval+json.dumps(candles,sort_keys=True)).encode()).hexdigest()[:20]
        render_candle_window(window,WINDOW-1).save(directory/f"{digest}.png")
        records.append({"id":digest,"symbol":symbol,"interval":interval,"image":f"{digest}.png",
                        "reviewed":False,"labels":None,"reviewer":None,
                        "instruction":"Label all patterns ending at the final candle. [] means reviewed no-pattern. Never label unreviewed examples as negative.","candles":candles})
    path.write_text(json.dumps({"schema_version":1,"samples":records},indent=2),encoding="utf-8")
    return {"review_file":str(path),"windows":len(records)}


def train_reviewed_model(dataset,artifact,feature_mode="numerical"):
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import precision_recall_fscore_support, hamming_loss
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    if feature_mode not in {"numerical","hybrid"}:
        raise ValueError("Choose numerical or hybrid features; compare on a frozen reviewed benchmark, not synthetic accuracy")
    payload=json.loads(Path(dataset).read_text(encoding="utf-8"))
    samples=[s for s in payload["samples"] if s.get("reviewed") is True]
    if len(samples)<100:
        raise ValueError(f"Need at least 100 independently reviewed real windows; found {len(samples)}. No model was saved.")
    seen=set()
    prepared=[]
    for sample in samples:
        labels=sample.get("labels")
        if not isinstance(labels,list) or any(not isinstance(label,str) or not label.strip() for label in labels) or not sample.get("reviewer"):
            raise ValueError("Every reviewed sample needs a reviewer and a list of labels (empty for no-pattern)")
        data=pd.DataFrame(sample["candles"])
        data["Date"]=pd.to_datetime(data["Date"],utc=True)
        if len(data)!=WINDOW or not data["Date"].is_monotonic_increasing or data["Date"].duplicated().any():
            raise ValueError("Each sample must contain 40 strictly ordered unique timestamps")
        key=(sample["symbol"],sample["interval"],str(data.iloc[-1]["Date"]))
        if key in seen:
            raise ValueError("Duplicate symbol/interval/end timestamp in reviewed dataset")
        seen.add(key)
        prepared.append((sample,data))
    prepared.sort(key=lambda pair:pair[1].iloc[-1]["Date"])
    split=int(len(prepared)*.75)
    test=prepared[split:]
    cutoff=min(frame.iloc[0]["Date"] for _,frame in test)
    train=[pair for pair in prepared[:split] if pair[1].iloc[-1]["Date"]<cutoff]
    if len(train)<40 or len(test)<20:
        raise ValueError("Insufficient non-overlapping training/test windows after chronological purge; collect a longer reviewed history")
    classes=sorted({label for sample,_ in prepared for label in sample["labels"]})
    if not classes:
        raise ValueError("Reviewed dataset has no positive pattern labels")
    x_train=np.stack([features(frame,include_image=feature_mode=="hybrid") for _,frame in train])
    x_test=np.stack([features(frame,include_image=feature_mode=="hybrid") for _,frame in test])
    y_train=np.array([[int(label in sample["labels"]) for label in classes] for sample,_ in train])
    y_test=np.array([[int(label in sample["labels"]) for label in classes] for sample,_ in test])
    models=[]
    for column,label in enumerate(classes):
        if min(int(y_train[:,column].sum()),int((1-y_train[:,column]).sum()))<5:
            raise ValueError(f"{label}: need at least five positive and five negative training examples after purging")
        model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=2000,class_weight="balanced",random_state=42))
        model.fit(x_train,y_train[:,column])
        models.append(model)
    probabilities=np.column_stack([model.predict_proba(x_test)[:,1] for model in models])
    predictions=(probabilities>=.5).astype(int)
    precision,recall,f1,support=precision_recall_fscore_support(y_test,predictions,average=None,zero_division=0)
    metrics={"train_windows":len(train),"test_windows":len(test),"purged_windows":split-len(train),
             "test_start":str(min(frame.iloc[-1]["Date"] for _,frame in test)),
             "macro_f1":float(np.mean(f1)),"hamming_loss":float(hamming_loss(y_test,predictions)),
             "per_pattern":{label:{"precision":float(precision[i]),"recall":float(recall[i]),"f1":float(f1[i]),"support":int(support[i])} for i,label in enumerate(classes)},
             "note":"Chronological, window-purged holdout. Fixed 0.5 threshold. Classifier scores are uncalibrated; no claim of unseen-stock generalisation."}
    bundle={"schema_version":1,"classes":classes,"models":models,"metrics":metrics,"window":WINDOW,
            "feature_mode":feature_mode,"promotion_allowed":False,
            "dataset_sha256":hashlib.sha256(Path(dataset).read_bytes()).hexdigest()}
    artifact=Path(artifact)
    artifact.parent.mkdir(parents=True,exist_ok=True)
    joblib.dump(bundle,artifact)
    artifact.with_suffix(".metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
    return metrics


def predict_reviewed(model,data):
    if model is None or len(data)<WINDOW:
        return {"status":"not_available","labels":[],"note":"Requires a trained model from independently reviewed real windows and 40 input candles"}
    x=features(data,include_image=model.get("feature_mode","hybrid")=="hybrid").reshape(1,-1)
    scores={label:float(estimator.predict_proba(x)[0,1]) for label,estimator in zip(model["classes"],model["models"])}
    labels=[label for label,score in scores.items() if score>=.5]
    return {"status":"multi_label_match" if labels else "abstained","labels":labels,"class_scores":scores,
            "note":"Learned chart classes for the final candle; uncalibrated scores. No structure breakout or future success is implied."}
