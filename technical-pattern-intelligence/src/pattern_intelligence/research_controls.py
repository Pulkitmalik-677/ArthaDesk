"""Shared research boundaries: timestamps, uncertainty and explicit abstention."""
import hashlib
import json

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, log_loss


def purged_partitions(events, train_fraction=.60, calibration_fraction=.20):
    """Use unique global timestamps, never split simultaneous stock events.

    Strictly remove label intervals overlapping the next partition's feature
    boundary. Unknown feature/label dates fail closed rather than guessing days.
    """
    if not {"event_date", "feature_start", "label_end"}.issubset(events.columns):
        raise ValueError("Regenerate events with feature_start and label_end timestamps before training.")
    rows = events.copy()
    for key in ("event_date", "feature_start", "label_end"):
        rows[key] = pd.to_datetime(rows[key], utc=True, errors="raise")
    if rows[["event_date", "feature_start", "label_end"]].isna().any().any():
        raise ValueError("Missing research interval timestamps")
    if ((rows.feature_start > rows.event_date) | (rows.label_end < rows.event_date)).any():
        raise ValueError("Invalid feature/outcome interval")
    dates = sorted(rows.event_date.unique())
    if len(dates) < 10:
        raise ValueError("Insufficient distinct timestamps for purged train/calibration/test")
    first, second = int(len(dates)*train_fraction), int(len(dates)*(train_fraction+calibration_fraction))
    if not 0 < first < second < len(dates):
        raise ValueError("Invalid partition fractions")
    train = rows[rows.event_date < dates[first]].copy()
    calibration = rows[(rows.event_date >= dates[first]) & (rows.event_date < dates[second])].copy()
    test = rows[rows.event_date >= dates[second]].copy()
    calibration = calibration[calibration.label_end < test.feature_start.min()]
    # Calibration purge may empty it; fail rather than bridge missing evidence.
    if calibration.empty:
        raise ValueError("Calibration partition empty after overlap purge")
    train = train[train.label_end < min(calibration.feature_start.min(), test.feature_start.min())]
    if train.empty:
        raise ValueError("Training partition empty after overlap purge")
    return train, calibration, test


def probability_report(truth, probability, reference):
    y, p = np.asarray(truth, dtype=int), np.asarray(probability, dtype=float)
    if len(y) != len(p) or not len(y) or not np.isfinite(p).all() or ((p < 0) | (p > 1)).any():
        raise ValueError("Invalid forecast probabilities")
    prior = np.full(len(y), float(reference))
    bins = []
    for lo, hi in zip(np.linspace(0, 1, 6)[:-1], np.linspace(0, 1, 6)[1:]):
        mask = (p >= lo) & ((p <= hi) if hi == 1 else (p < hi))
        if mask.any():
            bins.append({"range": [float(lo), float(hi)], "n": int(mask.sum()),
                         "mean_probability": float(p[mask].mean()), "observed_rate": float(y[mask].mean())})
    return {"n": len(y), "brier": float(brier_score_loss(y, p)),
            "baseline_brier": float(brier_score_loss(y, prior)),
            "log_loss": float(log_loss(y, p, labels=[0, 1])), "reliability_bins": bins,
            "calibrated_on_test": False, "prospective_validation": False}


def date_block_comparison(dates, truth, candidate, reference, block_days=20, repeats=2000):
    """Paired calendar-date clusters with moving blocks across observed dates.

    Preserves same-date cross-symbol/label dependence and short serial dependence.
    Block length is declared policy, not a universal independence guarantee.
    """
    y,p=np.asarray(truth,dtype=float),np.asarray(candidate,dtype=float)
    if len(dates)!=len(y) or len(y)!=len(p) or not len(y):raise ValueError("Mismatched paired observations")
    frame=pd.DataFrame({"date":pd.to_datetime(dates,utc=True),"gain":(np.asarray(reference)-y)**2-(p-y)**2})
    groups=frame.groupby("date").gain.agg(["sum","count"])
    if len(groups)<2*block_days:
        return {"status":"insufficient_date_clusters","dates":len(groups)}
    values=groups.to_numpy();rng=np.random.default_rng(42);estimates=[]
    for _ in range(repeats):
        starts=rng.integers(0,len(values)-block_days+1,size=int(np.ceil(len(values)/block_days)))
        indices=np.concatenate([np.arange(i,i+block_days) for i in starts])[:len(values)]
        sampled=values[indices]
        estimates.append(float(sampled[:,0].sum()/sampled[:,1].sum()))
    return {"status":"retrospective_diagnostic","dates":len(groups),"event_rows":len(y),
            "mean_brier_gain":float(frame.gain.mean()),"interval_95":np.quantile(estimates,[.025,.975]).tolist(),
            "block_observed_dates":block_days,"repeats":repeats,"positive_favors":"candidate",
            "note":"Revealed history; date-cluster bootstrap does not establish independence, multiple-testing correction or prospective advantage."}


def shrunk_frequency(local_wins, local_cases, prior_rate, prior_strength=20):
    """Exploratory partial pooling; not calibrated and not a same-stock hit rate.

    Caller must use matured, non-overlapping earlier cases and a compatible
    broader cohort. A fixed strength is a research hypothesis, not discovered truth.
    """
    if not 0 <= local_wins <= local_cases or not 0 <= prior_rate <= 1 or prior_strength <= 0:
        raise ValueError("Invalid pooling counts/prior")
    return {"estimate": (local_wins+prior_strength*prior_rate)/(local_cases+prior_strength),
            "local_cases": local_cases, "local_wins": local_wins,
            "prior_rate": prior_rate, "prior_strength": prior_strength,
            "method": "exploratory_beta_binomial_shrinkage", "forecast_probability": False,
            "status": "insufficient_local_evidence" if local_cases < 20 else "descriptive_only"}


def recognition_metrics(truth, predictions):
    """Blind-window multi-label metrics; unknown reviews must not be supplied."""
    if len(truth) != len(predictions) or not truth:
        raise ValueError("Need paired independently reviewed windows")
    labels = sorted(set().union(*(set(row) for row in truth+predictions)))
    result = {}
    for name in labels:
        tp = sum(name in t and name in p for t,p in zip(truth,predictions))
        fp = sum(name not in t and name in p for t,p in zip(truth,predictions))
        fn = sum(name in t and name not in p for t,p in zip(truth,predictions))
        result[name] = {"tp":tp,"fp":fp,"fn":fn,"precision":tp/(tp+fp) if tp+fp else None,
                        "recall":tp/(tp+fn) if tp+fn else None,
                        "f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}
    negatives = sum(not t for t in truth)
    return {"windows":len(truth), "per_pattern":result, "reviewed_no_pattern_windows":negatives,
            "no_pattern_false_alarm_rate":sum(not t and bool(p) for t,p in zip(truth,predictions))/negatives if negatives else None,
            "localization_evaluated":False, "outcome_accuracy":False}


def localization_report(expected, detected, threshold=.5):
    """One-to-one same-label span matching, independent of price outcomes."""
    used=set();matches=[]
    for item in expected:
        if not 0 <= item["start_index"] <= item["end_index"] < 40:
            raise ValueError("Reviewed span must lie inside its 40 visible candles")
        options=[]
        for j,found in enumerate(detected):
            if j in used or found["label"] != item["label"]:continue
            intersection=max(0,min(item["end_index"],found["end_index"])-max(item["start_index"],found["start_index"])+1)
            union=max(item["end_index"],found["end_index"])-min(item["start_index"],found["start_index"])+1
            options.append((intersection/union,j))
        best=max(options,default=(0,None))
        if best[0]>=threshold:used.add(best[1]);matches.append(best[0])
    return {"expected":len(expected),"detected":len(detected),"matched":len(matches),
            "missed":len(expected)-len(matches),"unmatched_detections":len(detected)-len(used),
            "iou_threshold":threshold,"matched_mean_iou":float(np.mean(matches)) if matches else None}
