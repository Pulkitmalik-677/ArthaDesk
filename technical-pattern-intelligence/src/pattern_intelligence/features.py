from __future__ import annotations

import numpy as np
import pandas as pd
from .data_quality import validate_candles
from .momentum import wilder_atr


EPSILON = 1e-9


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    def wilder(values):
        result=pd.Series(np.nan,index=values.index,dtype=float)
        if len(values)>period:
            result.iloc[period]=values.iloc[1:period+1].mean()
            for i in range(period+1,len(values)):
                result.iloc[i]=(result.iloc[i-1]*(period-1)+values.iloc[i])/period
        return result
    gain = wilder(delta.clip(lower=0))
    loss = wilder(-delta.clip(upper=0))
    relative_strength = gain / loss.replace(0, np.nan)
    result = 100 - (100 / (1 + relative_strength))
    result = result.mask((loss == 0) & (gain > 0), 100.)
    return result.mask((loss == 0) & (gain == 0), 50.)


def add_technical_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Add only features observable at each candle close; never use future prices."""
    validate_candles(frame)
    data = frame.copy()
    data["atr_14"] = wilder_atr(data, 14)
    data["atr_20"] = wilder_atr(data, 20)
    data["atr_pct"] = data["atr_14"] / data["Close"].replace(0, np.nan)
    data["sma_10"] = data["Close"].rolling(10, min_periods=10).mean()
    data["sma_20"] = data["Close"].rolling(20, min_periods=20).mean()
    data["rsi_14"] = _rsi(data["Close"])
    data["trend_5"] = data["Close"].pct_change(5)
    data["trend_10"] = data["Close"].pct_change(10)
    data["distance_sma_20"] = (data["Close"] - data["sma_20"]) / data["sma_20"]
    data["rolling_low_20"] = data["Low"].rolling(20, min_periods=20).min()
    data["rolling_high_20"] = data["High"].rolling(20, min_periods=20).max()

    data["range"] = (data["High"] - data["Low"]).clip(lower=EPSILON)
    data["body"] = (data["Close"] - data["Open"]).abs()
    data["body_ratio"] = data["body"] / data["range"]
    data["upper_wick"] = data["High"] - data[["Open", "Close"]].max(axis=1)
    data["lower_wick"] = data[["Open", "Close"]].min(axis=1) - data["Low"]
    data["upper_wick_ratio"] = data["upper_wick"] / data["range"]
    data["lower_wick_ratio"] = data["lower_wick"] / data["range"]
    data["direction"] = np.sign(data["Close"] - data["Open"])
    data["volume_mean_20"] = data["Volume"].rolling(20, min_periods=20).mean()
    data["volume_std_20"] = data["Volume"].rolling(20, min_periods=20).std()
    data["volume_zscore"] = (data["Volume"] - data["volume_mean_20"]) / data["volume_std_20"].replace(0, np.nan)
    typical_price = (data["High"] + data["Low"] + data["Close"]) / 3
    rolling_volume = data["Volume"].rolling(20, min_periods=20).sum()
    data["vwap_20"] = (typical_price * data["Volume"]).rolling(20, min_periods=20).sum() / rolling_volume.replace(0, np.nan)
    data["distance_vwap_20"] = (data["Close"] - data["vwap_20"]) / data["vwap_20"]
    signed_volume = np.sign(data["Close"].diff()).fillna(0) * data["Volume"]
    data["obv"] = signed_volume.cumsum()
    data["obv_trend_10"] = data["obv"].pct_change(10).replace([np.inf, -np.inf], np.nan)
    data["volume_price_trend_10"] = (data["Close"].pct_change() * data["Volume"]).rolling(10, min_periods=10).sum() / data["Volume"].rolling(10, min_periods=10).sum().replace(0, np.nan)
    return data.replace([np.inf, -np.inf], np.nan)


def row_value(row: pd.Series, name: str, default: float = 0.0) -> float:
    value = row.get(name, default)
    return default if pd.isna(value) else float(value)


def clip01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


MODEL_FEATURE_COLUMNS = [
    "shape_score",
    "context_score",
    "trend_alignment",
    "level_score",
    "volume_score",
    "trend_5",
    "trend_10",
    "rsi_14",
    "atr_pct",
    "distance_sma_20",
    "body_ratio",
    "upper_wick_ratio",
    "lower_wick_ratio",
    "volume_zscore",
    "distance_vwap_20",
    "obv_trend_10",
    "volume_price_trend_10",
    "expected_direction",
]


def model_features(event: dict, row: pd.Series) -> dict[str, float]:
    """Feature row used by the outcome ranker. All values are known at event time."""
    output = {
        "shape_score": float(event["shape_score"]),
        "context_score": float(event["context_score"]),
        "trend_alignment": float(event["trend_alignment"]),
        "level_score": float(event["level_score"]),
        "volume_score": float(event["volume_score"]),
        "expected_direction": int(event["expected_direction"]),
    }
    output.update({column: row_value(row, column, np.nan) for column in MODEL_FEATURE_COLUMNS if column not in output})
    return output
