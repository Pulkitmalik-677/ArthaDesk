from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np
import pandas as pd

from .features import clip01, row_value
from .pattern_names import display_pattern_name
from .candlestick_review import prior_trend as review_prior_trend


# Explicit rules remain alongside TA-Lib so every high-level card can explain
# its exact shape test. Price-structure rules deliberately require confirmed
# pivots; a pivot is never declared using future candles.
PATTERN_META = {
    "Hammer": {"family": "bullish_reversal", "direction": 1},
    "HangingMan": {"family": "bearish_reversal", "direction": -1},
    "InvertedHammer": {"family": "bullish_reversal", "direction": 1},
    "ShootingStar": {"family": "bearish_reversal", "direction": -1},
    "LongLowerShadow": {"family": "indecision", "direction": 0},
    "LongUpperShadow": {"family": "indecision", "direction": 0},
    "Doji": {"family": "indecision", "direction": 0},
    "BullishEngulfing": {"family": "bullish_reversal", "direction": 1},
    "BearishEngulfing": {"family": "bearish_reversal", "direction": -1},
    "BullishHarami": {"family": "bullish_reversal", "direction": 1},
    "BearishHarami": {"family": "bearish_reversal", "direction": -1},
    "PiercingLine": {"family": "bullish_reversal", "direction": 1},
    "DarkCloudCover": {"family": "bearish_reversal", "direction": -1},
    "MorningStar": {"family": "bullish_reversal", "direction": 1},
    "EveningStar": {"family": "bearish_reversal", "direction": -1},
    "ThreeWhiteSoldiers": {"family": "bullish_momentum", "direction": 1},
    "ThreeBlackCrows": {"family": "bearish_momentum", "direction": -1},
    "TweezerBottom": {"family": "bullish_reversal", "direction": 1},
    "TweezerTop": {"family": "bearish_reversal", "direction": -1},
    "DoubleBottom": {"family": "bullish_price_structure", "direction": 1},
    "DoubleTop": {"family": "bearish_price_structure", "direction": -1},
    "TripleBottom": {"family": "bullish_price_structure", "direction": 1},
    "TripleTop": {"family": "bearish_price_structure", "direction": -1},
    "InverseHeadAndShoulders": {"family": "bullish_price_structure", "direction": 1},
    "HeadAndShoulders": {"family": "bearish_price_structure", "direction": -1},
    "AscendingTriangle": {"family": "bullish_price_structure", "direction": 1},
    "DescendingTriangle": {"family": "bearish_price_structure", "direction": -1},
    "SymmetricalTriangle": {"family": "neutral_price_structure", "direction": 0},
    "RisingWedge": {"family": "bearish_price_structure", "direction": -1},
    "FallingWedge": {"family": "bullish_price_structure", "direction": 1},
    "BullishFlag": {"family": "bullish_continuation", "direction": 1},
    "BearishFlag": {"family": "bearish_continuation", "direction": -1},
    "RisingChannel": {"family": "bullish_continuation", "direction": 1},
    "FallingChannel": {"family": "bearish_continuation", "direction": -1},
    "Rectangle": {"family": "neutral_price_structure", "direction": 0},
    "CupAndHandle": {"family": "bullish_price_structure", "direction": 1},
}

# TA-Lib exposes direction as a signed numerical code, but that alone does not
# say whether a shape is a reversal, continuation, a momentum bar, or
# indecision. Treating every bullish candle as a reversal near support hid
# genuine momentum bars near a breakout high.
TA_CONTINUATION_PATTERNS = {
    "CDLSEPARATINGLINES",
    "CDL3LINESTRIKE", "CDLRISEFALL3METHODS", "CDLXSIDEGAP3METHODS",
    "CDLTHRUSTING", "CDLTASUKIGAP", "CDLMATHOLD", "CDLGAPSIDESIDEWHITE",
}
TA_MOMENTUM_PATTERNS = {"CDLCLOSINGMARUBOZU", "CDLLONGLINE", "CDLMARUBOZU", "CDLSHORTLINE", "CDL3WHITESOLDIERS", "CDL3BLACKCROWS"}
TA_NEUTRAL_PATTERNS = {
    "CDLDOJI", "CDLDRAGONFLYDOJI", "CDLGRAVESTONEDOJI", "CDLLONGLEGGEDDOJI",
    "CDLRICKSHAWMAN", "CDLSPINNINGTOP", "CDLHIGHWAVE", "CDLSTALLEDPATTERN",
}
TA_GAP_PATTERNS = {
    "CDLGAPSIDESIDEWHITE", "CDLTASUKIGAP", "CDLUPSIDEGAP2CROWS", "CDLUPSIDEGAP3METHODS",
    "CDLXSIDEGAP3METHODS",
}


@dataclass(frozen=True)
class PatternSignal:
    pattern: str
    family: str
    expected_direction: int
    shape_score: float
    context_score: float
    trend_alignment: float
    level_score: float
    volume_score: float
    quality: str
    date: str
    source: str = "transparent_rule"
    role: str = "reversal"
    geometry_scale: int = 3
    ta_value: int | None = None
    ta_setup_index: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _bullish(row: pd.Series) -> bool:
    return row_value(row, "Close") > row_value(row, "Open")


def _bearish(row: pd.Series) -> bool:
    return row_value(row, "Close") < row_value(row, "Open")


def _body(row: pd.Series) -> float:
    return max(row_value(row, "body"), 1e-9)


def _trend_before(data: pd.DataFrame, index: int) -> float:
    return row_value(data.iloc[index - 1], "trend_10") if index >= 11 else 0.0


def _available_value(row: pd.Series, name: str) -> float | None:
    """Return a feature only when its rolling lookback actually exists."""
    value = row.get(name)
    return None if value is None or pd.isna(value) else float(value)


def _shadow_context_before(data: pd.DataFrame, index: int) -> str:
    """Use the same pre-shape five-close/ATR20 policy as candle review.

    A lower-shadow candle is not inherently a bullish hammer, nor is an upper
    shadow inherently bearish. Sideways/short history keeps a neutral shape
    name instead of borrowing the sign of an older ten-bar move.
    """
    atr = _available_value(data.iloc[index - 1], "atr_20") if index > 0 else None
    return review_prior_trend(data, index, atr)["state"]


class PatternDetector:
    """Hybrid detector: transparent candle rules, all TA-Lib candles, and pivot structures.

    TA-Lib emits a standard recogniser result. The engine does not present that
    as an independent ML conclusion; it is combined with observable trend, level
    and relative-volume context. Classical structures use only pivots confirmed
    three sessions earlier, avoiding a future-data pivot leak.
    """

    def __init__(self) -> None:
        try:
            import talib  # type: ignore[import-not-found]
        except ImportError:
            talib = None
        self._talib = talib
        self._ta_outputs: dict[str, np.ndarray] = {}
        self._ta_cache_key: tuple[int, int, str] | None = None

    def available_patterns(self) -> list[dict]:
        patterns = [
            {"name": name, "display_name": display_pattern_name(name), "family": meta["family"], "expected_direction": meta["direction"], "source": "transparent_rule"}
            for name, meta in PATTERN_META.items()
        ]
        if self._talib is not None:
            patterns.extend(
                {
                    "name": f"TA-Lib {name}",
                    "display_name": display_pattern_name(f"TA-Lib {name}"),
                    "family": "ta_lib_candlestick",
                    "expected_direction": 0,
                    "source": "ta_lib",
                }
                for name in self._talib.get_function_groups().get("Pattern Recognition", [])
            )
        return patterns

    def detect_at(self, data: pd.DataFrame, index: int) -> list[PatternSignal]:
        # Two- and three-candle rules are meaningful on sparse timeframes too
        # (for example yearly charts). Longer rolling context is used whenever
        # it exists, but must not suppress every recogniser before bar 21.
        if index < 0 or index >= len(data):
            return []
        row = data.iloc[index]
        trend = _trend_before(data, index)
        candidates: list[tuple[str, float]] = []

        body_ratio = row_value(row, "body_ratio")
        lower = row_value(row, "lower_wick_ratio")
        upper = row_value(row, "upper_wick_ratio")
        if body_ratio <= 0.10:
            candidates.append(("Doji", clip01(0.55 + (0.10 - body_ratio) * 3)))

        hammer_shape = lower >= 0.55 and lower >= 2 * body_ratio and upper <= 0.25 and 0 < body_ratio <= 0.35
        if hammer_shape:
            shadow_context = _shadow_context_before(data, index)
            name = {"rising": "HangingMan", "falling": "Hammer"}.get(shadow_context, "LongLowerShadow")
            candidates.append((name, clip01(0.45 + lower * 0.45 + (0.25 - upper) * 0.4)))

        upper_shape = upper >= 0.55 and upper >= 2 * body_ratio and lower <= 0.25 and 0 < body_ratio <= 0.35
        if upper_shape:
            shadow_context = _shadow_context_before(data, index)
            name = {"rising": "ShootingStar", "falling": "InvertedHammer"}.get(shadow_context, "LongUpperShadow")
            candidates.append((name, clip01(0.45 + upper * 0.45 + (0.25 - lower) * 0.4)))

        if index == 0:
            return [self._with_context(pattern, score, row, trend) for pattern, score in candidates]
        previous = data.iloc[index - 1]
        previous_body = _body(previous)
        current_body = _body(row)
        previous_doji = row_value(previous, "body_ratio") <= 0.10
        if (_bearish(previous) or previous_doji) and _bullish(row) and current_body > previous_body and row_value(row, "Open") <= min(row_value(previous, "Open"), row_value(previous, "Close")) and row_value(row, "Close") >= max(row_value(previous, "Open"), row_value(previous, "Close")):
            candidates.append(("BullishEngulfing", clip01(0.55 + 0.25 * min(current_body / previous_body, 1.6))))
        if (_bullish(previous) or previous_doji) and _bearish(row) and current_body > previous_body and row_value(row, "Open") >= max(row_value(previous, "Open"), row_value(previous, "Close")) and row_value(row, "Close") <= min(row_value(previous, "Open"), row_value(previous, "Close")):
            candidates.append(("BearishEngulfing", clip01(0.55 + 0.25 * min(current_body / previous_body, 1.6))))

        previous_low_body = min(row_value(previous, "Open"), row_value(previous, "Close"))
        previous_high_body = max(row_value(previous, "Open"), row_value(previous, "Close"))
        current_low_body = min(row_value(row, "Open"), row_value(row, "Close"))
        current_high_body = max(row_value(row, "Open"), row_value(row, "Close"))
        inside_body = current_low_body >= previous_low_body and current_high_body <= previous_high_body
        if previous_body >= 1.7 * current_body and inside_body and _bearish(previous) and _bullish(row):
            candidates.append(("BullishHarami", clip01(0.55 + 0.2 * (1 - current_body / previous_body))))
        if previous_body >= 1.7 * current_body and inside_body and _bullish(previous) and _bearish(row):
            candidates.append(("BearishHarami", clip01(0.55 + 0.2 * (1 - current_body / previous_body))))

        midpoint = (row_value(previous, "Open") + row_value(previous, "Close")) / 2
        if _bearish(previous) and _bullish(row) and row_value(row, "Open") < row_value(previous, "Low") and row_value(row, "Close") > midpoint and row_value(row, "Close") < row_value(previous, "Open"):
            candidates.append(("PiercingLine", clip01(0.60 + 0.25 * (row_value(row, "Close") - midpoint) / previous_body)))
        if _bullish(previous) and _bearish(row) and row_value(row, "Open") > row_value(previous, "High") and row_value(row, "Close") < midpoint and row_value(row, "Close") > row_value(previous, "Open"):
            candidates.append(("DarkCloudCover", clip01(0.60 + 0.25 * (midpoint - row_value(row, "Close")) / previous_body)))

        if index == 1:
            return [self._with_context(pattern, score, row, trend) for pattern, score in candidates]
        earlier = data.iloc[index - 2]
        first_body = _body(earlier)
        middle_small = _body(previous) <= 0.50 * first_body
        first_midpoint = (row_value(earlier, "Open") + row_value(earlier, "Close")) / 2
        # Conservative star morphology: substantial first/final bodies and a
        # separated middle real body. An overlapping pause is not a star.
        star_bodies = row_value(earlier, "body_ratio") >= 0.60 and row_value(row, "body_ratio") >= 0.50
        middle_top = max(row_value(previous, "Open"), row_value(previous, "Close"))
        middle_bottom = min(row_value(previous, "Open"), row_value(previous, "Close"))
        if star_bodies and _bearish(earlier) and middle_small and middle_top < row_value(earlier, "Close") and _bullish(row) and row_value(row, "Close") > first_midpoint:
            candidates.append(("MorningStar", clip01(0.55 + 0.25 * (row_value(row, "Close") - first_midpoint) / first_body)))
        if star_bodies and _bullish(earlier) and middle_small and middle_bottom > row_value(earlier, "Close") and _bearish(row) and row_value(row, "Close") < first_midpoint:
            candidates.append(("EveningStar", clip01(0.55 + 0.25 * (first_midpoint - row_value(row, "Close")) / first_body)))

        three = data.iloc[index - 2 : index + 1]
        closes = three["Close"].to_list()
        bullish_bodies = all(_bullish(candle) and row_value(candle, "body_ratio") >= 0.35 and row_value(candle, "upper_wick_ratio") <= .25 for _, candle in three.iterrows())
        bearish_bodies = all(_bearish(candle) and row_value(candle, "body_ratio") >= 0.35 and row_value(candle, "lower_wick_ratio") <= .25 for _, candle in three.iterrows())
        orderly_opens = all(min(row_value(three.iloc[j-1], 'Open'), row_value(three.iloc[j-1], 'Close')) - .1 * _body(three.iloc[j-1]) <= row_value(three.iloc[j], 'Open') <= max(row_value(three.iloc[j-1], 'Open'), row_value(three.iloc[j-1], 'Close')) + .1 * _body(three.iloc[j-1]) for j in (1, 2))
        if bullish_bodies and orderly_opens and closes[0] < closes[1] < closes[2]:
            candidates.append(("ThreeWhiteSoldiers", 0.80))
        if bearish_bodies and orderly_opens and closes[0] > closes[1] > closes[2]:
            candidates.append(("ThreeBlackCrows", 0.80))

        atr = max(row_value(row, "atr_14"), 1e-9)
        if _bearish(previous) and _bullish(row) and abs(row_value(previous, "Low") - row_value(row, "Low")) <= 0.15 * atr:
            candidates.append(("TweezerBottom", 0.70))
        if _bullish(previous) and _bearish(row) and abs(row_value(previous, "High") - row_value(row, "High")) <= 0.15 * atr:
            candidates.append(("TweezerTop", 0.70))

        signals = [self._with_context(pattern, score, row, trend) for pattern, score in candidates]
        signals.extend(self._ta_lib_signals(data, index, row, trend))
        for pivot_width in (3, 5, 8):
            signals.extend(self._structural_signals(data, index, row, trend, pivot_width))
        return signals

    def detect_frame(self, data: pd.DataFrame, start_index: int = 0, end_index: int | None = None) -> list[PatternSignal]:
        end = len(data) if end_index is None else min(end_index, len(data))
        signals: list[PatternSignal] = []
        for index in range(start_index, end):
            signals.extend(self.detect_at(data, index))
        return signals

    def _ta_lib_signals(self, data: pd.DataFrame, index: int, row: pd.Series, trend: float) -> list[PatternSignal]:
        if self._talib is None:
            return []
        self._prepare_ta_outputs(data)
        signals: list[PatternSignal] = []
        for name, output in self._ta_outputs.items():
            value = float(output[index]) if index < len(output) and not np.isnan(output[index]) else 0.0
            if value == 0:
                continue
            if name in TA_GAP_PATTERNS and not self._has_meaningful_gap(data, index, row):
                continue
            direction = int(np.sign(value))
            # TA-Lib's numerical output carries only coarse strength. Give a
            # literal no-wick marubozu priority when the same bar also matches
            # broader long-line and closing-marubozu aliases.
            strength = {
                "CDLMARUBOZU": 0.98,
                "CDLCLOSINGMARUBOZU": 0.90,
                "CDLLONGLINE": 0.78,
            }.get(name, 0.92 if abs(value) >= 200 else 0.80)
            setup = None
            if name in {"CDLHIKKAKE", "CDLHIKKAKEMOD"}:
                if abs(value) == 100:
                    setup = index
                elif abs(value) == 200:
                    # The nearest emitted setup replaces any earlier pending
                    # setup. Confirmation can follow within three bars only.
                    for cursor in range(index - 1, max(-1, index - 4), -1):
                        if output[cursor] != 0:
                            if output[cursor] == direction * 100:
                                setup = cursor
                            break
            signals.append(replace(self._with_context(f"TA-Lib {name}", strength, row, trend,
                family="ta_lib_candlestick", direction=direction, source="ta_lib"),
                ta_value=int(value), ta_setup_index=setup))
        return signals

    @staticmethod
    def _has_meaningful_gap(data: pd.DataFrame, index: int, row: pd.Series) -> bool:
        """Ignore gap-named TA patterns when continuous intraday bars never gap."""
        atr = max(row_value(row, "atr_14"), 1e-9)
        for cursor in range(max(1, index - 2), index + 1):
            previous, current = data.iloc[cursor - 1], data.iloc[cursor]
            up_gap = row_value(current, "Low") - row_value(previous, "High")
            down_gap = row_value(previous, "Low") - row_value(current, "High")
            if max(up_gap, down_gap) >= 0.20 * atr:
                return True
        return False

    def _prepare_ta_outputs(self, data: pd.DataFrame) -> None:
        key = (id(data), len(data), str(pd.Timestamp(data.iloc[-1]["Date"]).date()))
        if key == self._ta_cache_key:
            return
        open_ = data["Open"].to_numpy(dtype=float)
        high = data["High"].to_numpy(dtype=float)
        low = data["Low"].to_numpy(dtype=float)
        close = data["Close"].to_numpy(dtype=float)
        outputs: dict[str, np.ndarray] = {}
        for name in self._talib.get_function_groups().get("Pattern Recognition", []):
            try:
                outputs[name] = np.asarray(getattr(self._talib, name)(open_, high, low, close), dtype=float)
            except Exception:
                # A provider's malformed bar must not disable every other pattern.
                continue
        self._ta_outputs = outputs
        self._ta_cache_key = key

    def _structural_signals(self, data: pd.DataFrame, index: int, row: pd.Series, trend: float, pivot_width: int = 3) -> list[PatternSignal]:
        highs, lows = self._confirmed_swings(data, index, pivot_width, pivot_width * 25)
        if len(highs) < 2 or len(lows) < 2:
            return []
        atr = max(row_value(row, "atr_14"), 1e-9)
        signals: list[PatternSignal] = []

        def add(name: str, score: float) -> None:
            signal = self._with_context(name, clip01(score), row, trend, source="price_structure")
            signals.append(replace(signal, geometry_scale=pivot_width))

        # Double/triple structures: comparable extrema plus a meaningful swing between them.
        h1, h2 = highs[-2:]
        l1, l2 = lows[-2:]
        top_intact = row_value(row, "High") <= max(h1[1], h2[1]) + 0.20 * atr
        bottom_intact = row_value(row, "Low") >= min(l1[1], l2[1]) - 0.20 * atr
        if top_intact and abs(h1[1] - h2[1]) <= 0.65 * atr and self._intervening_depth(data, h1[0], h2[0], "low") >= 1.0 * atr:
            add("DoubleTop", 0.64 + 0.24 * (1 - abs(h1[1] - h2[1]) / (0.65 * atr)))
        if bottom_intact and abs(l1[1] - l2[1]) <= 0.65 * atr and self._intervening_depth(data, l1[0], l2[0], "high") >= 1.0 * atr:
            add("DoubleBottom", 0.64 + 0.24 * (1 - abs(l1[1] - l2[1]) / (0.65 * atr)))
        if len(highs) >= 3 and row_value(row, "High") <= max(value for _, value in highs[-3:]) + 0.20 * atr and max(value for _, value in highs[-3:]) - min(value for _, value in highs[-3:]) <= 0.9 * atr:
            add("TripleTop", 0.72)
        if len(lows) >= 3 and row_value(row, "Low") >= min(value for _, value in lows[-3:]) - 0.20 * atr and max(value for _, value in lows[-3:]) - min(value for _, value in lows[-3:]) <= 0.9 * atr:
            add("TripleBottom", 0.72)

        # Head-and-shoulders patterns are assessed from three confirmed extrema.
        if len(highs) >= 3:
            left, head, right = highs[-3:]
            shoulders_close = abs(left[1] - right[1]) <= 0.85 * atr
            if head[1] >= max(left[1], right[1]) + 0.70 * atr and shoulders_close:
                add("HeadAndShoulders", 0.72 + 0.12 * (1 - abs(left[1] - right[1]) / (0.85 * atr)))
        if len(lows) >= 3:
            left, head, right = lows[-3:]
            shoulders_close = abs(left[1] - right[1]) <= 0.85 * atr
            if head[1] <= min(left[1], right[1]) - 0.70 * atr and shoulders_close:
                add("InverseHeadAndShoulders", 0.72 + 0.12 * (1 - abs(left[1] - right[1]) / (0.85 * atr)))

        if len(highs) >= 3 and len(lows) >= 3:
            h0, hn = highs[-3], highs[-1]
            l0, ln = lows[-3], lows[-1]
            initial_range = h0[1] - l0[1]
            final_range = hn[1] - ln[1]
            narrowing = initial_range > 0 and final_range > 0 and final_range <= 0.82 * initial_range
            high_delta, low_delta = hn[1] - h0[1], ln[1] - l0[1]
            flat = 0.55 * atr
            slope = 0.75 * atr
            if narrowing and abs(high_delta) <= flat and low_delta >= slope:
                add("AscendingTriangle", 0.74)
            elif narrowing and high_delta <= -slope and abs(low_delta) <= flat:
                add("DescendingTriangle", 0.74)
            elif narrowing and high_delta <= -slope and low_delta >= slope:
                add("SymmetricalTriangle", 0.72)
            elif narrowing and high_delta >= slope and low_delta >= slope:
                add("RisingWedge", 0.69)
            elif narrowing and high_delta <= -slope and low_delta <= -slope:
                add("FallingWedge", 0.69)
            elif abs(high_delta) <= flat and abs(low_delta) <= flat and initial_range >= 2.5 * atr:
                add("Rectangle", 0.68)
            elif high_delta >= slope and low_delta >= slope and not narrowing:
                add("RisingChannel", 0.62)
            elif high_delta <= -slope and low_delta <= -slope and not narrowing:
                add("FallingChannel", 0.62)

        # A flag is a sharp measured move followed by a short opposing pullback on softer volume.
        trend_10 = row_value(row, "trend_10")
        trend_5 = row_value(row, "trend_5")
        volume_z = row_value(row, "volume_zscore")
        if trend_10 >= 3.0 * row_value(row, "atr_pct") and trend_5 < 0 and volume_z <= 0.4:
            add("BullishFlag", 0.64 + 0.10 * min(abs(trend_10) / max(row_value(row, "atr_pct"), 1e-6), 4) / 4)
        if trend_10 <= -3.0 * row_value(row, "atr_pct") and trend_5 > 0 and volume_z <= 0.4:
            add("BearishFlag", 0.64 + 0.10 * min(abs(trend_10) / max(row_value(row, "atr_pct"), 1e-6), 4) / 4)

        cup = self._cup_and_handle_score(data, index, atr)
        if cup is not None:
            add("CupAndHandle", cup)
        return signals

    @staticmethod
    def _confirmed_swings(data: pd.DataFrame, index: int, pivot_width: int = 3, lookback: int = 75) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
        start = max(pivot_width, index - lookback)
        end = index - pivot_width
        if end < start:
            return [], []
        pivots = np.arange(start, end + 1)
        offsets = np.arange(-pivot_width, pivot_width + 1)
        high_values = data["High"].to_numpy(dtype=float)
        low_values = data["Low"].to_numpy(dtype=float)
        high_windows = high_values[pivots[:, None] + offsets]
        low_windows = low_values[pivots[:, None] + offsets]
        # Every window ends at or before index. Plateau ties count once.
        high_mask = (high_values[pivots] >= high_windows.max(axis=1)) & (high_values[pivots] > high_windows[:, :pivot_width].max(axis=1))
        low_mask = (low_values[pivots] <= low_windows.min(axis=1)) & (low_values[pivots] < low_windows[:, :pivot_width].min(axis=1))
        return ([(int(p), float(high_values[p])) for p in pivots[high_mask]],
                [(int(p), float(low_values[p])) for p in pivots[low_mask]])

    @staticmethod
    def _intervening_depth(data: pd.DataFrame, first: int, second: int, kind: str) -> float:
        if second - first < 2:
            return 0.0
        segment = data.iloc[first : second + 1]
        if kind == "low":
            reference = min(row_value(data.iloc[first], "High"), row_value(data.iloc[second], "High"))
            return reference - float(segment["Low"].min())
        reference = max(row_value(data.iloc[first], "Low"), row_value(data.iloc[second], "Low"))
        return float(segment["High"].max()) - reference

    @staticmethod
    def _cup_and_handle_score(data: pd.DataFrame, index: int, atr: float) -> float | None:
        if index < 52:
            return None
        close = data.iloc[index - 45 : index + 1]["Close"].to_numpy(dtype=float)
        trough_index = int(np.argmin(close))
        if trough_index < 10 or trough_index > 32:
            return None
        left, right = close[0], close[36]
        trough = close[trough_index]
        rounded_base = trough <= min(left, right) - 1.8 * atr
        rim_match = abs(left - right) <= 1.1 * atr
        handle_pullback = close[37:].min() < right - 0.25 * atr and close[-1] >= close[37:].min()
        if rounded_base and rim_match and handle_pullback:
            return 0.70 + 0.12 * (1 - abs(left - right) / (1.1 * atr))
        return None

    def _with_context(
        self,
        pattern: str,
        shape_score: float,
        row: pd.Series,
        prior_trend: float,
        family: str | None = None,
        direction: int | None = None,
        source: str = "transparent_rule",
    ) -> PatternSignal:
        meta = PATTERN_META.get(pattern, {"family": family or "external_pattern", "direction": direction or 0})
        family = family or str(meta["family"])
        direction = int(meta["direction"] if direction is None else direction)
        role = _pattern_role(pattern, family)
        if role == "neutral":
            direction = 0
        atr_pct = _available_value(row, "atr_pct")
        prior_trend_known = _available_value(row, "trend_10") is not None
        volume_zscore = _available_value(row, "volume_zscore")
        atr = _available_value(row, "atr_14")

        if direction == 1 and role in {"continuation", "momentum"}:
            trend_alignment = clip01(0.5 + prior_trend / (4 * max(atr_pct or 0.0, 1e-6))) if prior_trend_known and atr_pct is not None else 0.5
            rolling_level = _available_value(row, "rolling_high_20")
            level_distance = (rolling_level - row_value(row, "High")) / max(atr or 0.0, 1e-9) if rolling_level is not None and atr is not None else None
        elif direction == -1 and role in {"continuation", "momentum"}:
            trend_alignment = clip01(0.5 - prior_trend / (4 * max(atr_pct or 0.0, 1e-6))) if prior_trend_known and atr_pct is not None else 0.5
            rolling_level = _available_value(row, "rolling_low_20")
            level_distance = (row_value(row, "Low") - rolling_level) / max(atr or 0.0, 1e-9) if rolling_level is not None and atr is not None else None
        elif direction == 1:
            trend_alignment = clip01(0.5 - prior_trend / (4 * max(atr_pct or 0.0, 1e-6))) if prior_trend_known and atr_pct is not None else 0.5
            rolling_level = _available_value(row, "rolling_low_20")
            level_distance = (row_value(row, "Low") - rolling_level) / max(atr or 0.0, 1e-9) if rolling_level is not None and atr is not None else None
        elif direction == -1:
            trend_alignment = clip01(0.5 + prior_trend / (4 * max(atr_pct or 0.0, 1e-6))) if prior_trend_known and atr_pct is not None else 0.5
            rolling_level = _available_value(row, "rolling_high_20")
            level_distance = (rolling_level - row_value(row, "High")) / max(atr or 0.0, 1e-9) if rolling_level is not None and atr is not None else None
        else:
            trend_alignment = 0.5
            level_distance = None

        # Missing 20-bar context is neutral, never "perfect". It is later
        # excluded from focused live signals until the context is complete.
        level_score = clip01(1.0 - level_distance / 3.0) if level_distance is not None else 0.5
        volume_score = clip01((volume_zscore + 1.0) / 2.5) if volume_zscore is not None else 0.5
        context_score = clip01(0.55 * trend_alignment + 0.30 * level_score + 0.15 * volume_score)
        combined = 0.58 * shape_score + 0.42 * context_score
        quality = "high_quality" if combined >= 0.75 else "valid" if combined >= 0.58 else "weak"
        return PatternSignal(
            pattern=pattern,
            family=family,
            expected_direction=direction,
            shape_score=round(shape_score, 4),
            context_score=round(context_score, 4),
            trend_alignment=round(trend_alignment, 4),
            level_score=round(level_score, 4),
            volume_score=round(volume_score, 4),
            quality=quality,
            date=str(pd.Timestamp(row["Date"]).date()),
            source=source,
            role=role,
        )


def _pattern_role(pattern: str, family: str) -> str:
    if "continuation" in family:
        return "continuation"
    code = pattern.replace("TA-Lib ", "")
    if code in TA_NEUTRAL_PATTERNS or "indecision" in family or "neutral" in family:
        return "neutral"
    if code in TA_MOMENTUM_PATTERNS or 'momentum' in family:
        return "momentum"
    if code in TA_CONTINUATION_PATTERNS:
        return "continuation"
    return "reversal"
