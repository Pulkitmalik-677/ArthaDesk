from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, balanced_accuracy_score, brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.linear_model import LogisticRegression
import hashlib
from .research_controls import purged_partitions, probability_report

from .features import MODEL_FEATURE_COLUMNS


MODEL_INPUT_COLUMNS = MODEL_FEATURE_COLUMNS + ["pattern"]


def train_outcome_ranker(events: pd.DataFrame, model_path: str | Path) -> tuple[dict, Pipeline | None]:
    """Train an outcome ranker with a chronological holdout, never a random split."""
    eligible = events[(events["expected_direction"] != 0) & events["outcome_success"].notna()].copy()
    eligible["event_date"] = pd.to_datetime(eligible["event_date"])
    eligible = eligible.sort_values("event_date").reset_index(drop=True)
    if len(eligible) < 100 or eligible["outcome_success"].nunique() < 2:
        return ({"trained": False, "reason": "Need at least 100 directional events with both outcome classes."}, None)

    try:
        train, calibration, test = purged_partitions(eligible)
    except ValueError as error:
        return ({"trained": False, "reason": str(error), "promotion_allowed": False}, None)
    if any(len(part) < 20 or part["outcome_success"].nunique() < 2 for part in (train, calibration, test)):
        return ({"trained": False, "reason": "Need both target classes and 20 events in each purged partition.", "promotion_allowed": False}, None)

    preprocessor = ColumnTransformer(
        [
            ("numeric", SimpleImputer(strategy="median"), MODEL_FEATURE_COLUMNS),
            ("pattern", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["pattern"]),
        ]
    )
    pipeline = Pipeline(
        [
            ("features", preprocessor),
            ("model", HistGradientBoostingClassifier(max_iter=250, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0, random_state=42)),
        ]
    )
    pipeline.fit(train[MODEL_INPUT_COLUMNS], train["outcome_success"].astype(int))
    # Sigmoid calibration uses the calibration partition only; the test is never fitted.
    calibration_raw = pipeline.predict_proba(calibration[MODEL_INPUT_COLUMNS])[:, 1]
    calibrator = LogisticRegression(C=1., random_state=42).fit(
        np.log(np.clip(calibration_raw,1e-6,1-1e-6)/(1-np.clip(calibration_raw,1e-6,1-1e-6))).reshape(-1,1),
        calibration["outcome_success"].astype(int))
    raw = pipeline.predict_proba(test[MODEL_INPUT_COLUMNS])[:, 1]
    probability = calibrator.predict_proba(np.log(np.clip(raw,1e-6,1-1e-6)/(1-np.clip(raw,1e-6,1-1e-6))).reshape(-1,1))[:,1]
    prediction = (probability >= 0.50).astype(int)
    truth = test["outcome_success"].astype(int).to_numpy()
    metrics = {
        "trained": True,
        "training_events": int(len(train)),
        "calibration_events": int(len(calibration)),
        "purged_events": int(len(eligible)-len(train)-len(calibration)-len(test)),
        "protocol": "Global timestamp-grouped train/calibration/test; strict feature/outcome purge",
        "probability_evaluation": probability_report(test["outcome_success"], probability, train["outcome_success"].mean()),
        "promotion_allowed": False,
        "positive_predictions": int(prediction.sum()),
        "single_class_predictions": bool(len(np.unique(prediction)) == 1),
        "decision_threshold": 0.5,
        "decision_readiness": "blocked_single_class" if len(np.unique(prediction)) == 1 else "research_only",
        "target_note": "Legacy benchmark-relative close-to-close label; not executable net trade success.",
        "test_events": int(len(test)),
        "split_date": str(test["event_date"].min().date()),
        "accuracy": float(accuracy_score(truth, prediction)),
        "balanced_accuracy": float(balanced_accuracy_score(truth, prediction)),
        "precision": float(precision_score(truth, prediction, zero_division=0)),
        "recall": float(recall_score(truth, prediction, zero_division=0)),
        "f1": float(f1_score(truth, prediction, zero_division=0)),
        "roc_auc": float(roc_auc_score(truth, probability)),
        "brier_score": float(brier_score_loss(truth, probability)),
    }
    destination = Path(model_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    reference_values = {
        column: float(train[column].median()) if column in MODEL_FEATURE_COLUMNS else str(train[column].mode().iloc[0])
        for column in MODEL_INPUT_COLUMNS
    }
    joblib.dump(
        {
            "model": pipeline,
            "calibrator": calibrator,
            "protocol_version": 2,
            "dataset_sha256": hashlib.sha256(eligible.to_json(orient="split", date_format="iso").encode()).hexdigest(),
            "feature_columns": MODEL_INPUT_COLUMNS,
            "reference_values": reference_values,
            "metrics": metrics,
        },
        destination,
    )
    return metrics, pipeline


def load_outcome_ranker(path: str | Path) -> dict | None:
    destination = Path(path)
    return joblib.load(destination) if destination.exists() else None


def score_event(model_artifact: dict | None, event: dict) -> float | None:
    if not model_artifact or int(event.get("expected_direction", 0)) == 0:
        return None
    features = pd.DataFrame([{feature: event.get(feature, np.nan) for feature in model_artifact["feature_columns"]}])
    value = float(model_artifact["model"].predict_proba(features)[0, 1])
    calibrator = model_artifact.get("calibrator")
    return float(calibrator.predict_proba([[np.log(np.clip(value,1e-6,1-1e-6)/(1-np.clip(value,1e-6,1-1e-6)))]])[0,1]) if calibrator is not None else value


def explain_event(model_artifact: dict | None, event: dict) -> dict | None:
    """Return an honest local sensitivity explanation for a persisted outcome model.

    Each factor is measured by replacing that observed value with the training-set
    reference value and observing the probability change. It is an explanation of
    this model's local behaviour, not a causal market explanation.
    """
    probability = score_event(model_artifact, event)
    if probability is None or not model_artifact:
        return None
    reference_values = model_artifact.get("reference_values")
    if not reference_values:
        return {
            "method": "model probability only",
            "probability": round(probability, 4),
            "factors": [],
            "caveat": "This saved model predates local feature-sensitivity explanations.",
        }

    columns = model_artifact["feature_columns"]
    observed = {feature: event.get(feature, np.nan) for feature in columns}
    observed_frame = pd.DataFrame([observed])
    factors: list[dict] = []
    display_names = {
        "shape_score": "Candle shape",
        "context_score": "Technical context",
        "trend_alignment": "Prior-trend alignment",
        "level_score": "Support/resistance proximity",
        "volume_score": "Relative volume",
        "trend_5": "5-session trend",
        "trend_10": "10-session trend",
        "rsi_14": "RSI (14)",
        "atr_pct": "Volatility (ATR %)",
        "distance_sma_20": "Distance from SMA 20",
        "body_ratio": "Candle body proportion",
        "upper_wick_ratio": "Upper-wick proportion",
        "lower_wick_ratio": "Lower-wick proportion",
        "volume_zscore": "Volume surprise",
        "distance_vwap_20": "Distance from VWAP (20)",
        "obv_trend_10": "OBV 10-session trend",
        "volume_price_trend_10": "Volume-price trend",
    }
    for feature in display_names:
        current = observed.get(feature)
        baseline = reference_values.get(feature)
        if pd.isna(current) or baseline is None or pd.isna(baseline):
            continue
        counterfactual = observed.copy()
        counterfactual[feature] = baseline
        replaced_probability = score_event(model_artifact, counterfactual)
        impact = probability - replaced_probability
        factors.append(
            {
                "feature": feature,
                "label": display_names[feature],
                "observed": round(float(current), 4),
                "reference": round(float(baseline), 4),
                "probability_impact": round(float(impact), 4),
                "direction": "supports" if impact > 0 else "reduces" if impact < 0 else "neutral",
            }
        )
    factors.sort(key=lambda item: abs(item["probability_impact"]), reverse=True)
    return {
        "method": "one-factor replacement sensitivity",
        "probability": round(probability, 4),
        "factors": factors[:4],
        "caveat": "Factors describe the saved model's local sensitivity. They are not causal explanations or price forecasts.",
    }
