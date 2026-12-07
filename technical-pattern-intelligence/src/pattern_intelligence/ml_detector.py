from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import Pipeline

from .features import add_technical_features, row_value
from .patterns import PatternDetector


WINDOW_SIZE = 21
BASE_FEATURES = ["Open", "High", "Low", "Close", "body_ratio", "upper_wick_ratio", "lower_wick_ratio"]
CONTEXT_FEATURES = [
    "trend_5",
    "trend_10",
    "rsi_14",
    "atr_pct",
    "distance_sma_20",
    "distance_vwap_20",
    "volume_zscore",
    "obv_trend_10",
    "volume_price_trend_10",
]
DETECTION_FEATURE_COLUMNS = [f"candle_{offset}_{feature}" for offset in range(WINDOW_SIZE) for feature in BASE_FEATURES] + CONTEXT_FEATURES


def window_signature(data: pd.DataFrame, index: int) -> dict[str, float]:
    """Numerical 21-candle + volume/indicator representation for the ML verifier."""
    current_close = max(row_value(data.iloc[index], "Close"), 1e-9)
    output: dict[str, float] = {}
    for offset in range(WINDOW_SIZE):
        candle = data.iloc[index - WINDOW_SIZE + 1 + offset]
        for feature in BASE_FEATURES:
            key = f"candle_{offset}_{feature}"
            value = row_value(candle, feature, np.nan)
            output[key] = value / current_close - 1 if feature in {"Open", "High", "Low", "Close"} else value
    current = data.iloc[index]
    output.update({feature: row_value(current, feature, np.nan) for feature in CONTEXT_FEATURES})
    return output


def build_detection_training_set(histories: dict[str, pd.DataFrame], minimum_shape_score: float = 0.60) -> pd.DataFrame:
    """Create a chronological real-chart set for the first ML detector.

    Initial labels are transparent rule-generated candidates. This model is a
    candidate verifier, not an independent accuracy claim; later versions must
    replace or supplement these labels with human-reviewed chart annotations.
    """
    detector = PatternDetector()
    rows: list[dict] = []
    for symbol, history in histories.items():
        data = add_technical_features(history)
        for index in range(21, len(data)):
            candidates = detector.detect_at(data, index)
            best = max(candidates, key=lambda signal: signal.shape_score, default=None)
            target = best.pattern if best and best.shape_score >= minimum_shape_score else "NoPattern"
            row = window_signature(data, index)
            row.update({"symbol": symbol, "event_date": pd.Timestamp(data.iloc[index]["Date"]).isoformat(), "target_pattern": target})
            rows.append(row)
    if not rows:
        raise ValueError("No real chart windows were available for ML detector training.")
    return pd.DataFrame(rows).sort_values("event_date").reset_index(drop=True)


def train_pattern_verifier(samples: pd.DataFrame, model_path: str | Path, min_class_examples: int = 12) -> tuple[dict, Pipeline | None]:
    """Train a time-split ML verifier over numerical candlestick-window features."""
    counts = samples["target_pattern"].value_counts()
    retained = set(counts[counts >= min_class_examples].index)
    retained.add("NoPattern")
    data = samples[samples["target_pattern"].isin(retained)].copy().sort_values("event_date").reset_index(drop=True)
    if len(data) < 200 or data["target_pattern"].nunique() < 2:
        return ({"trained": False, "reason": "Need at least 200 labelled windows across two pattern classes."}, None)

    cut = int(len(data) * 0.70)
    train, test = data.iloc[:cut], data.iloc[cut:]
    known_test = test[test["target_pattern"].isin(set(train["target_pattern"]))].copy()
    if train["target_pattern"].nunique() < 2 or known_test.empty:
        return ({"trained": False, "reason": "Chronological detector holdout lacks shared pattern classes."}, None)

    pipeline = Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            # One process is intentionally used: Windows terminal/IDE sandboxes can
            # reject the worker-pool handles created by n_jobs=-1 during live scans.
            ("model", RandomForestClassifier(n_estimators=350, min_samples_leaf=2, class_weight="balanced_subsample", n_jobs=1, random_state=42)),
        ]
    )
    pipeline.fit(train[DETECTION_FEATURE_COLUMNS], train["target_pattern"])
    prediction = pipeline.predict(known_test[DETECTION_FEATURE_COLUMNS])
    metrics = {
        "trained": True,
        "label_origin": "rule_generated_candidates_pending_manual_review",
        "training_windows": int(len(train)),
        "test_windows": int(len(known_test)),
        "split_date": str(pd.to_datetime(known_test["event_date"]).min().date()),
        "classes": sorted(train["target_pattern"].unique().tolist()),
        "accuracy_against_rule_labels": float(accuracy_score(known_test["target_pattern"], prediction)),
        "macro_f1_against_rule_labels": float(f1_score(known_test["target_pattern"], prediction, average="macro", zero_division=0)),
    }
    destination = Path(model_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    forest = pipeline.named_steps["model"]
    importances = sorted(
        (
            {"feature": feature, "importance": round(float(importance), 6)}
            for feature, importance in zip(DETECTION_FEATURE_COLUMNS, forest.feature_importances_, strict=True)
        ),
        key=lambda item: item["importance"],
        reverse=True,
    )[:12]
    reference_values = {feature: float(train[feature].median()) for feature in DETECTION_FEATURE_COLUMNS}
    joblib.dump(
        {
            "model": pipeline,
            "feature_columns": DETECTION_FEATURE_COLUMNS,
            "reference_values": reference_values,
            "global_feature_importance": importances,
            "metrics": metrics,
        },
        destination,
    )
    return metrics, pipeline


def load_pattern_verifier(path: str | Path) -> dict | None:
    target = Path(path)
    return joblib.load(target) if target.exists() else None


def verify_window(model_artifact: dict | None, data: pd.DataFrame, index: int, include_explanation: bool = False) -> dict | None:
    if not model_artifact:
        return None
    values = {key: window_signature(data, index).get(key, np.nan) for key in model_artifact["feature_columns"]}
    sample = pd.DataFrame([values])
    probabilities = model_artifact["model"].predict_proba(sample)[0]
    classes = model_artifact["model"].classes_
    best = int(np.argmax(probabilities))
    predicted_probability = float(probabilities[best])
    return {
        "ml_pattern": str(classes[best]),
        "ml_confidence": round(predicted_probability, 4),
        "local_sensitivity": _local_sensitivity(model_artifact, values, best, predicted_probability) if include_explanation else [],
        "caveat": "The verifier is trained first on rule-generated candidates; its confidence is not independent ground truth.",
    }


def _local_sensitivity(model_artifact: dict, values: dict[str, float], class_index: int, probability: float) -> list[dict]:
    """Explain the detector's output through small, one-feature replacements."""
    references = model_artifact.get("reference_values")
    if not references:
        return []
    focus = [
        "trend_5",
        "trend_10",
        "rsi_14",
        "atr_pct",
        "distance_sma_20",
        "distance_vwap_20",
        "volume_zscore",
        "obv_trend_10",
        "volume_price_trend_10",
        f"candle_{WINDOW_SIZE - 1}_body_ratio",
        f"candle_{WINDOW_SIZE - 1}_upper_wick_ratio",
        f"candle_{WINDOW_SIZE - 1}_lower_wick_ratio",
    ]
    labels = {
        "trend_5": "5-session trend",
        "trend_10": "10-session trend",
        "rsi_14": "RSI (14)",
        "atr_pct": "ATR %",
        "distance_sma_20": "SMA 20 distance",
        "distance_vwap_20": "VWAP 20 distance",
        "volume_zscore": "Relative volume",
        "obv_trend_10": "OBV trend",
        "volume_price_trend_10": "Volume-price trend",
        f"candle_{WINDOW_SIZE - 1}_body_ratio": "Latest candle body",
        f"candle_{WINDOW_SIZE - 1}_upper_wick_ratio": "Latest upper wick",
        f"candle_{WINDOW_SIZE - 1}_lower_wick_ratio": "Latest lower wick",
    }
    output: list[dict] = []
    for feature in focus:
        reference = references.get(feature)
        if feature not in values or reference is None or np.isnan(values[feature]):
            continue
        replaced = values.copy()
        replaced[feature] = reference
        changed_probability = float(model_artifact["model"].predict_proba(pd.DataFrame([replaced]))[0, class_index])
        impact = probability - changed_probability
        output.append({"feature": feature, "label": labels[feature], "probability_impact": round(impact, 4)})
    return sorted(output, key=lambda item: abs(item["probability_impact"]), reverse=True)[:3]
