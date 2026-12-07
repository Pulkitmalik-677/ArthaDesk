from __future__ import annotations

import pandas as pd

from .features import row_value


def _available_value(row: pd.Series, name: str) -> float | None:
    value = row.get(name)
    return None if value is None or pd.isna(value) else float(value)


SHAPE_EXPLANATIONS = {
    "Hammer": "A compact real body sits above a long lower wick, a possible rejection of lower prices.",
    "HangingMan": "A compact real body sits above a long lower wick after an advance, a possible warning of selling pressure.",
    "InvertedHammer": "A compact real body sits below a long upper wick after weakness, showing an attempted upside rejection.",
    "ShootingStar": "A compact real body sits below a long upper wick after an advance, showing an attempted upside rejection.",
    "LongLowerShadow": "A compact real body sits above a long lower shadow. The preceding five-candle context is sideways or unavailable, so no directional Hammer or Hanging Man name is assigned.",
    "LongUpperShadow": "A compact real body sits below a long upper shadow. The preceding five-candle context is sideways or unavailable, so no directional Inverted Hammer or Shooting Star name is assigned.",
    "Doji": "The open and close are very close, signalling intraday indecision rather than a directional setup.",
    "BullishEngulfing": "A bullish body fully covers the previous bearish body.",
    "BearishEngulfing": "A bearish body fully covers the previous bullish body.",
    "BullishHarami": "A smaller bullish body sits inside the preceding bearish body.",
    "BearishHarami": "A smaller bearish body sits inside the preceding bullish body.",
    "PiercingLine": "A bullish candle closes beyond the midpoint of the prior bearish candle.",
    "DarkCloudCover": "A bearish candle closes below the midpoint of the prior bullish candle.",
    "MorningStar": "A small middle candle separates a bearish candle from a recovery candle closing past its midpoint.",
    "EveningStar": "A small middle candle separates a bullish candle from a decline candle closing below its midpoint.",
    "ThreeWhiteSoldiers": "Three successive broad bullish candles close progressively higher.",
    "ThreeBlackCrows": "Three successive broad bearish candles close progressively lower.",
    "TweezerBottom": "Two neighbouring candles form similar lows within a fraction of the current ATR.",
    "TweezerTop": "Two neighbouring candles form similar highs within a fraction of the current ATR.",
    "DoubleBottom": "Two confirmed swing lows are close together, separated by a material rebound.",
    "DoubleTop": "Two confirmed swing highs are close together, separated by a material pullback.",
    "TripleBottom": "Three confirmed swing lows sit within the detector's ATR-based tolerance.",
    "TripleTop": "Three confirmed swing highs sit within the detector's ATR-based tolerance.",
    "InverseHeadAndShoulders": "Three confirmed swing lows form a lower middle trough with comparable shoulders.",
    "HeadAndShoulders": "Three confirmed swing highs form a higher middle peak with comparable shoulders.",
    "AscendingTriangle": "Confirmed highs are broadly flat while confirmed lows rise and the range contracts.",
    "DescendingTriangle": "Confirmed lows are broadly flat while confirmed highs fall and the range contracts.",
    "SymmetricalTriangle": "Confirmed highs fall and lows rise while the trading range contracts.",
    "RisingWedge": "Highs and lows rise while their range contracts.",
    "FallingWedge": "Highs and lows fall while their range contracts.",
    "BullishFlag": "A strong prior advance is followed by a short pullback on non-expanding relative volume.",
    "BearishFlag": "A strong prior decline is followed by a short bounce on non-expanding relative volume.",
    "RisingChannel": "Recent confirmed highs and lows both slope upward without material contraction.",
    "FallingChannel": "Recent confirmed highs and lows both slope downward without material contraction.",
    "Rectangle": "Recent confirmed highs and lows stay near two horizontal bounds.",
    "CupAndHandle": "A rounded 45-session base is followed by a short pullback near the prior rim.",
}


def explain_signal(signal: dict, row: pd.Series) -> dict:
    """Create user-facing evidence from observable candle and context measurements."""
    direction = int(signal.get("expected_direction", 0))
    expected_move = "upward" if direction > 0 else "downward" if direction < 0 else "indecision / confirmation needed"
    trend = _available_value(row, "trend_10")
    volume_z = _available_value(row, "volume_zscore")
    rsi = _available_value(row, "rsi_14")
    role = str(signal.get("role", "reversal"))
    if role in {"continuation", "momentum"}:
        level = "near the 20-session high after upward continuation" if direction > 0 else "near the 20-session low after downward continuation"
    else:
        level = "near the 20-session low" if direction > 0 else "near the 20-session high" if direction < 0 else "away from a directional level"
    if volume_z is None:
        volume_text = "Relative-volume context is not available yet; it requires 20 completed bars."
    elif volume_z >= 1:
        volume_text = f"Volume was {volume_z:.1f} standard deviations above its 20-session average."
    elif volume_z <= -1:
        volume_text = f"Volume was {abs(volume_z):.1f} standard deviations below its 20-session average."
    else:
        volume_text = "Volume was close to its 20-session average."

    shape = SHAPE_EXPLANATIONS.get(signal["pattern"], "A standard TA-Lib candlestick recogniser matched this candle sequence.")
    if signal.get("source") == "ta_lib":
        shape = f"TA-Lib recognised {signal['pattern'].replace('TA-Lib ', '')} from its standard OHLC candle rules. The transparent context checks below remain separate."
    return {
        "expected_move": expected_move,
        "shape": shape,
        "shape_metrics": {
            "body_ratio": round(row_value(row, "body_ratio"), 3),
            "upper_wick_ratio": round(row_value(row, "upper_wick_ratio"), 3),
            "lower_wick_ratio": round(row_value(row, "lower_wick_ratio"), 3),
            "shape_score": signal["shape_score"],
        },
        "context": [
            f"The preceding 10-session return was {trend * 100:+.2f}%." if trend is not None else "Ten-session trend context is not available yet.",
            f"For this {role} setup, the engine checks whether price is {level}.",
            volume_text,
            f"RSI(14) was {rsi:.1f}; this is context only, not a standalone signal." if rsi is not None else "RSI(14) is not available yet; it requires 14 completed bars.",
        ],
        "scores": {
            "context_score": signal["context_score"],
            "trend_alignment": signal["trend_alignment"],
            "level_score": signal["level_score"],
            "volume_score": signal["volume_score"],
        },
        "caveat": "The pattern identifies a historical chart setup. It does not predict a guaranteed move or recommend a trade.",
    }
