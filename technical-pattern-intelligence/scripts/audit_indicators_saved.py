"""Check chart/event consistency and standard indicator references on saved bars."""

from datetime import datetime, timezone
import json

import numpy as np
import talib

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.market_data import load_ohlcv_csv
from pattern_intelligence.momentum import indicators, wilder_atr
from pattern_intelligence.settings import ARTIFACTS_DIR, RAW_DATA_DIR
from pattern_intelligence.trend_filters import trend_indicators


def main() -> None:
    path = RAW_DATA_DIR / "market_cache/RELIANCE_NS_1d.csv"
    data = load_ohlcv_csv(path)
    event = indicators(data)
    chart = trend_indicators(data)
    context = add_technical_features(data)
    high = data.High.to_numpy(dtype=float)
    low = data.Low.to_numpy(dtype=float)
    close = data.Close.to_numpy(dtype=float)
    reference_macd, reference_signal, reference_hist = talib.MACD(close, fastperiod=12, slowperiod=26, signalperiod=9)
    reference_atr20 = talib.ATR(high, low, close, timeperiod=20)
    after = 200  # Seed conventions differ early; compare mature values.

    def differences(ours, reference):
        diff = np.abs(np.asarray(ours[after:], dtype=float) - np.asarray(reference[after:], dtype=float))
        return {"maximum_absolute": float(np.nanmax(diff)), "mean_absolute": float(np.nanmean(diff)),
                "compared_bars": int(np.isfinite(diff).sum())}

    price = (data.High + data.Low + data.Close) / 3
    last20 = data.iloc[-21:-1]  # Exclude the final unverified candle.
    manual_vwap = float((((last20.High + last20.Low + last20.Close) / 3) * last20.Volume).sum() / last20.Volume.sum())
    prefix = indicators(data.iloc[:1000])
    prefix_equal = bool(np.allclose(prefix.supertrend.to_numpy(), event.supertrend.iloc[:1000].to_numpy(), equal_nan=True))
    chart_equal = bool(np.allclose(chart.supertrend.to_numpy(), event.supertrend.to_numpy(), equal_nan=True))
    atr14_equal = bool(np.allclose(context.atr_14.to_numpy(), wilder_atr(data, 14).to_numpy(), equal_nan=True))
    record = {
        "source": str(path), "bars": len(data), "reference": "TA-Lib for ATR and MACD; direct rolling sum for VWAP",
        "macd_12_26_9": {
            "line": differences(event.macd, reference_macd),
            "signal": differences(event.macd_signal, reference_signal),
            "histogram": differences(event.macd_histogram, reference_hist),
        },
        "atr20_vs_talib_mature": differences(event.event_atr, reference_atr20),
        "atr14_context_matches_wilder": atr14_equal,
        "supertrend_chart_matches_event_engine": chart_equal,
        "supertrend_prefix_invariant_first_1000_bars": prefix_equal,
        "rolling_vwap20_manual_last_completed": manual_vwap,
        "rolling_vwap20_engine_last_completed": float(context.vwap_20.iloc[-2]),
        "tradingview_supertrend_parity": "not independently checked; initialization and bar-source differences require an external reference",
    }
    destination = ARTIFACTS_DIR / "indicator_audits" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(parents=True, exist_ok=False)
    output = destination / "report.json"
    output.write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(record, indent=2, allow_nan=False))
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
