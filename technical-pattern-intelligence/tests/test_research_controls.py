import json
import sqlite3
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from pattern_intelligence.assurance import data_assurance, RevisionTracker, ShadowJournal, readiness
from pattern_intelligence.feed_health import feed_health
from pattern_intelligence.research_controls import purged_partitions, probability_report, recognition_metrics, shrunk_frequency, localization_report, date_block_comparison
from pattern_intelligence.modeling import train_outcome_ranker, score_event
from pattern_intelligence.features import MODEL_FEATURE_COLUMNS


def bars():
    return pd.DataFrame({"Date":pd.date_range("2026-10-24",periods=4,freq="3min"),
                         "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})


def test_crypto_lifecycle_gaps_and_no_invented_completion():
    frame=bars().drop(index=1).reset_index(drop=True)
    report=data_assurance(frame,"BTC-USD","3m",now="2026-10-24T00:10:00Z")
    assert report["missing_slots"]==1 and report["status"]=="review_required"
    assert report["latest_lifecycle"]["state"]=="forming"
    assert report["latest_lifecycle"]["provider_reconciled"] is False
    assert report["latest_lifecycle"]["historical_interpretation_excludes_final_bar"]
    assert data_assurance(frame,"^NSEI","3m")["missing_slots"] is None


def test_bitcoin_freshness_does_not_stop_at_nse_weekend():
    assert feed_health("BTC-USD","3m","2026-10-24T00:09:00Z","refreshed",
        datetime(2026,10,24,0,10,tzinfo=timezone.utc))["status"]=="recent_bar"


def test_source_revisions_require_replay_and_do_not_cross_symbols():
    tracker=RevisionTracker(); original=bars()
    assert tracker.observe(original,"BTC-USD","3m")["state"]=="initial"
    assert tracker.observe(original,"BTC-USD","3m")["state"]=="unchanged"
    revised=original.copy(); revised.loc[0,"Close"]=100.5
    assert tracker.observe(revised,"BTC-USD","3m")["requires_historical_replay"]
    assert tracker.observe(revised,"RELIANCE.NS","3m")["state"]=="initial"


def test_shadow_is_deduplicated_immutable_interpretation_not_prediction(tmp_path):
    journal=ShadowJournal(tmp_path/"shadow.sqlite3")
    snapshot={"symbol":"BTC-USD","interval":"3m","snapshot_id":"abc","note":"original"}
    assert journal.record(snapshot)["forecast"] is False
    journal.record({**snapshot,"note":"different"})
    with sqlite3.connect(journal.path) as connection:
        rows=connection.execute("SELECT evidence FROM observations").fetchall()
    assert len(rows)==1 and json.loads(rows[0][0])["note"]=="original"
    assert readiness()["forecast_promoted"] is False


def events():
    dates=pd.date_range("2020-01-01",periods=200,tz="UTC")
    return pd.DataFrame([{"event_date":d,"feature_start":d-pd.Timedelta(3,unit="d"),
                          "label_end":d+pd.Timedelta(5,unit="d"),"symbol":s}
                         for d in dates for s in ("ONE.NS","TWO.NS")])


def test_purge_uses_global_dates_and_strict_label_boundaries():
    train,calibration,test=purged_partitions(events())
    assert train.label_end.max()<calibration.feature_start.min()
    assert calibration.label_end.max()<test.feature_start.min()
    assert not set(train.event_date)&set(calibration.event_date)
    assert train.groupby("event_date").size().eq(2).all()


def test_old_unversioned_events_cannot_train(tmp_path):
    frame=pd.DataFrame({"expected_direction":1,"outcome_success":[0,1]*70,
                        "event_date":pd.date_range("2020-01-01",periods=140)})
    metrics,model=train_outcome_ranker(frame,tmp_path/"not-saved.joblib")
    assert not metrics["trained"] and model is None and not (tmp_path/"not-saved.joblib").exists()


def test_real_training_path_purges_and_calibrates_without_promotion(tmp_path):
    frame=events(); rng=np.random.default_rng(4)
    for name in MODEL_FEATURE_COLUMNS: frame[name]=rng.normal(size=len(frame))
    frame["expected_direction"]=1
    frame["outcome_success"]=(np.arange(len(frame))%3==0).astype(int)
    frame["pattern"]="Hammer"
    metrics,bundle=train_outcome_ranker(frame,tmp_path/"research.joblib")
    assert metrics["trained"] and metrics["purged_events"]>0
    assert metrics["promotion_allowed"] is False
    assert metrics["probability_evaluation"]["calibrated_on_test"] is False
    import joblib
    artifact=joblib.load(tmp_path/"research.joblib")
    assert artifact["protocol_version"]==2
    assert 0<=score_event(artifact,frame.iloc[-1].to_dict())<=1


def test_no_pattern_negatives_and_missing_pattern_recall():
    report=recognition_metrics([["Hammer"],[],["Engulfing"]],[["Hammer"],["Doji"],[]])
    assert report["per_pattern"]["Engulfing"]["recall"]==0
    assert report["no_pattern_false_alarm_rate"]==1
    assert not report["outcome_accuracy"]


def test_probability_and_pooling_are_not_automatic_forecasts():
    report=probability_report([0,1,0,1],[.2,.8,.3,.7],.5)
    assert report["brier"]<report["baseline_brier"]
    estimate=shrunk_frequency(2,2,.5)
    assert .5<estimate["estimate"]<1 and not estimate["forecast_probability"]
    assert estimate["status"]=="insufficient_local_evidence"
    with pytest.raises(ValueError): probability_report([0],[2],.5)


def test_localization_has_one_to_one_matches_and_no_future_spans():
    annotation={"label":"Hammer","start_index":38,"end_index":39}
    result=localization_report([annotation,annotation],[annotation])
    assert result["matched"]==1 and result["missed"]==1
    with pytest.raises(ValueError):localization_report([{**annotation,"end_index":40}],[])


def test_date_bootstrap_clusters_simultaneous_label_events():
    dates=list(pd.date_range("2020-01-01",periods=80).repeat(3))
    y=np.tile([0,1,0],80);p=np.where(y==1,.8,.2)
    result=date_block_comparison(dates,y,p,.5,repeats=50)
    assert result["dates"]==80 and result["event_rows"]==240
    assert result["interval_95"][0]>0
