"""Independent raster-image checks for candlestick candidates.

The visual verifier is deliberately separate from the OHLC rule engine. It
renders the exact recent candle window, then scores that raster with a compact
image classifier trained from the supplied legacy pattern-image dataset. Its
training images are synthetic, so it is evidence for visual similarity only;
it is never treated as a price-outcome model or a sole trading signal.
"""

from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .settings import ARTIFACTS_DIR, PROJECT_ROOT


VISION_ARTIFACT_NAME = "legacy_visual_pattern_verifier.joblib"
LEGACY_DATASET_DIR = PROJECT_ROOT.parent / "Candlestick pattern" / "datafinal" / "forecast_episodes_v2" / "images_input"
SUPPORTED_LABELS = {
    "BearishEngulfing", "BullishEngulfing", "DarkCloudCover", "Doji", "EveningStar",
    "Hammer", "MorningStar", "PiercingLine", "ShootingStar", "ThreeWhiteSoldiers",
}


def vision_artifact_path(artifacts_dir: Path = ARTIFACTS_DIR) -> Path:
    return artifacts_dir / VISION_ARTIFACT_NAME


def render_candle_window(data: pd.DataFrame, index: int, context_bars: int = 40, width: int = 576, height: int = 384):
    """Render a fixed, axis-free candle image compatible with the legacy set."""
    try:
        from PIL import Image, ImageDraw
    except ImportError as error:
        raise RuntimeError("Install Pillow to enable raster visual confirmation.") from error

    start = max(0, index - context_bars + 1)
    window = data.iloc[start : index + 1]
    if window.empty:
        raise ValueError("Cannot render an empty candle window.")
    high = float(window["High"].max())
    low = float(window["Low"].min())
    span = max(high - low, 1e-9)
    padding = span * 0.06
    high += padding
    low -= padding

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    x_step = width / (len(window) + 1)
    body_width = max(1, int(x_step * 0.56))

    def y(value: float) -> int:
        return int((high - value) / (high - low) * (height - 1))

    for offset, row in enumerate(window.itertuples(index=False), start=1):
        x = int(offset * x_step)
        open_, close = float(row.Open), float(row.Close)
        top, bottom = min(y(open_), y(close)), max(y(open_), y(close))
        color = "#18a92b" if close >= open_ else "#e52a2a"
        draw.line((x, y(float(row.High)), x, y(float(row.Low))), fill="#4b4b4b", width=1)
        if bottom == top:
            draw.line((x - body_width // 2, top, x + body_width // 2, top), fill=color, width=1)
        else:
            draw.rectangle((x - body_width // 2, top, x + body_width // 2, bottom), fill=color)
    return image


def image_features(image) -> np.ndarray:
    """Small normalized RGB raster suited to a fast CPU-only linear classifier."""
    try:
        from PIL import Image
    except ImportError as error:
        raise RuntimeError("Install Pillow to enable raster visual confirmation.") from error
    raster = image.convert("RGB").resize((36, 24), Image.Resampling.BILINEAR)
    return np.asarray(raster, dtype=np.float32).reshape(-1) / 255.0


def train_legacy_visual_verifier(dataset_dir: Path = LEGACY_DATASET_DIR, artifact_path: Path | None = None) -> dict:
    """Train a reproducible image-pattern precheck from the supplied legacy images."""
    try:
        from PIL import Image
        from sklearn.linear_model import SGDClassifier
        from sklearn.metrics import accuracy_score, f1_score
        from sklearn.model_selection import train_test_split
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
    except ImportError as error:
        raise RuntimeError("Install project requirements before training the visual verifier.") from error

    dataset_dir = Path(dataset_dir)
    paths = sorted(path for path in dataset_dir.glob("*/*.png") if path.parent.name in SUPPORTED_LABELS)
    if len(paths) < 100:
        raise ValueError(f"Expected legacy pattern images under {dataset_dir}; found {len(paths)}.")

    features: list[np.ndarray] = []
    labels: list[str] = []
    for path in paths:
        with Image.open(path) as image:
            features.append(image_features(image))
        labels.append(path.parent.name)
    x = np.stack(features)
    y = np.asarray(labels)
    x_train, x_test, y_train, y_test = train_test_split(x, y, test_size=0.20, random_state=42, stratify=y)
    pipeline = make_pipeline(
        StandardScaler(),
        SGDClassifier(loss="log_loss", alpha=2e-5, max_iter=2_000, tol=1e-4, early_stopping=True, validation_fraction=0.12, random_state=42, class_weight="balanced", average=True),
    )
    pipeline.fit(x_train, y_train)
    prediction = pipeline.predict(x_test)
    metrics = {
        "test_accuracy": round(float(accuracy_score(y_test, prediction)), 4),
        "test_macro_f1": round(float(f1_score(y_test, prediction, average="macro")), 4),
        "test_samples": int(len(y_test)),
        "training_samples": int(len(y_train)),
        "classes": sorted(set(labels)),
        "data_origin": "legacy synthetic pattern-image set; visual similarity only",
        "calibration": "not validated on manually-labelled live charts",
    }
    target = artifact_path or vision_artifact_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"pipeline": pipeline, "metrics": metrics}, target)
    return {"artifact_path": str(target), **metrics}


def load_visual_verifier(path: Path | None = None) -> dict | None:
    target = path or vision_artifact_path()
    if not target.exists():
        return None
    try:
        loaded = joblib.load(target)
        return loaded if isinstance(loaded, dict) and "pipeline" in loaded else None
    except Exception:
        return None


def verify_pattern_image(model: dict | None, data: pd.DataFrame, index: int, event: dict, prediction_cache: dict | None = None) -> dict:
    """Score visual similarity of the rendered window to its expected pattern label."""
    expected = expected_legacy_label(event)
    if model is None:
        return {
            "status": "model_not_trained",
            "expected_label": expected,
            "note": "Run vision-train to create the visual precheck artifact.",
        }
    if expected is None:
        return {
            "status": "not_covered_by_legacy_vision_set",
            "expected_label": None,
            "note": "The legacy visual dataset has no class for this pattern; rule/context evidence remains visible.",
        }
    cache = prediction_cache if prediction_cache is not None else {}
    if index not in cache:
        image = render_candle_window(data, index)
        probabilities = model["pipeline"].predict_proba(image_features(image).reshape(1, -1))[0]
        cache[index] = (probabilities, [str(name) for name in model["pipeline"].classes_])
    probabilities, classes = cache[index]
    top_index = int(np.argmax(probabilities))
    expected_index = classes.index(expected) if expected in classes else None
    expected_probability = float(probabilities[expected_index]) if expected_index is not None else 0.0
    top_label = classes[top_index]
    if expected_index is None:
        status = "visual_label_unavailable"
    elif top_label != expected:
        status = "visual_disagrees"
    elif expected_probability < 0.45:
        status = "visual_inconclusive"
    else:
        status = "visual_match"
    return {
        "status": status,
        "expected_label": expected,
        "visual_label": top_label,
        "expected_probability": round(expected_probability, 4),
        "top_probability": round(float(probabilities[top_index]), 4),
        "calibration": "synthetic visual similarity only; never used as price-outcome evidence",
        "note": "Legacy synthetic-label agreement is an annotation only, not real-chart confirmation or a trading recommendation.",
    }


def expected_legacy_label(event: dict) -> str | None:
    pattern = str(event.get("canonical_pattern") or event.get("pattern") or "")
    direction = int(event.get("expected_direction", 0))
    if pattern == "TA-Lib CDLENGULFING":
        return "BullishEngulfing" if direction > 0 else "BearishEngulfing"
    if pattern == "TA-Lib CDLDOJI":
        return "Doji"
    ta_map = {
        "TA-Lib CDLDARKCLOUDCOVER": "DarkCloudCover",
        "TA-Lib CDLMORNINGSTAR": "MorningStar",
        "TA-Lib CDLEVENINGSTAR": "EveningStar",
        "TA-Lib CDLPIERCING": "PiercingLine",
        "TA-Lib CDLHAMMER": "Hammer",
        "TA-Lib CDLSHOOTINGSTAR": "ShootingStar",
        "TA-Lib CDL3WHITESOLDIERS": "ThreeWhiteSoldiers",
    }
    return pattern if pattern in SUPPORTED_LABELS else ta_map.get(pattern)
