from __future__ import annotations

from dataclasses import asdict, dataclass
from math import sqrt

import numpy as np
import pandas as pd

from .features import add_technical_features, model_features, row_value
from .patterns import PatternDetector
from .settings import DEFAULT_BENCHMARK


@dataclass(frozen=True)
class ResearchPolicy:
    horizon_sessions: int = 5
    outcome_atr_multiplier: float = 0.75
    min_universe_events: int = 30
    min_symbol_events: int = 12
    minimum_wilson_lower: float = 0.52


def wilson_interval(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    """Conservative binomial confidence interval for a historical hit rate."""
    if trials == 0:
        return (np.nan, np.nan)
    proportion = successes / trials
    denominator = 1 + z**2 / trials
    centre = (proportion + z**2 / (2 * trials)) / denominator
    radius = z * sqrt((proportion * (1 - proportion) + z**2 / (4 * trials)) / trials) / denominator
    return (max(0.0, centre - radius), min(1.0, centre + radius))


def build_event_ledger(
    histories: dict[str, pd.DataFrame],
    benchmark: pd.DataFrame,
    policy: ResearchPolicy = ResearchPolicy(),
    *, benchmark_symbol: str = DEFAULT_BENCHMARK,
) -> pd.DataFrame:
    """Create a no-look-ahead event ledger from real historical OHLCV data."""
    detector = PatternDetector()
    benchmark_close = benchmark[["Date", "Close"]].rename(columns={"Close": "BenchmarkClose"}).copy()
    benchmark_close["Date"] = pd.to_datetime(benchmark_close["Date"])
    rows: list[dict] = []

    for symbol, history in histories.items():
        if symbol.upper() == benchmark_symbol.upper():
            # Benchmark excess return against itself is identically zero;
            # including it manufactures a negative-only training population.
            continue
        data = add_technical_features(history)
        data["Date"] = pd.to_datetime(data["Date"])
        data = data.merge(benchmark_close, on="Date", how="left")
        # As in live interpretation, never use the final supplied, unverified
        # candle to complete a research outcome.
        final_index = len(data) - policy.horizon_sessions - 1
        for index in range(21, max(21, final_index)):
            current = data.iloc[index]
            future = data.iloc[index + policy.horizon_sessions]
            benchmark_now = row_value(current, "BenchmarkClose", np.nan)
            benchmark_future = row_value(future, "BenchmarkClose", np.nan)
            if np.isnan(benchmark_now) or np.isnan(benchmark_future) or benchmark_now <= 0:
                continue

            stock_return = row_value(future, "Close") / row_value(current, "Close") - 1
            benchmark_return = benchmark_future / benchmark_now - 1
            abnormal_return = stock_return - benchmark_return
            threshold = policy.outcome_atr_multiplier * max(row_value(current, "atr_pct"), 0.001)

            for signal in detector.detect_at(data, index):
                event = signal.to_dict()
                event.update(model_features(event, current))
                event.update(
                    {
                        "symbol": symbol,
                        "event_date": pd.Timestamp(current["Date"]).isoformat(),
                        "feature_start": pd.Timestamp(data.iloc[max(0, index - 200)]["Date"]).isoformat(),
                        "label_end": pd.Timestamp(future["Date"]).isoformat(),
                        "horizon_sessions": policy.horizon_sessions,
                        "stock_return": stock_return,
                        "benchmark_return": benchmark_return,
                        "abnormal_return": abnormal_return,
                        "outcome_threshold": threshold,
                    }
                )
                if signal.expected_direction == 0:
                    event.update(
                        {
                            "directional_abnormal_return": np.nan,
                            "outcome": "indecision",
                            "outcome_success": np.nan,
                        }
                    )
                else:
                    directional_return = abnormal_return * signal.expected_direction
                    outcome = "success" if directional_return > threshold else "failure" if directional_return < -threshold else "neutral"
                    event.update(
                        {
                            "directional_abnormal_return": directional_return,
                            "outcome": outcome,
                            "outcome_success": int(outcome == "success"),
                        }
                    )
                rows.append(event)

    if not rows:
        raise ValueError("No pattern events were found. Expand the symbol universe or historical period.")
    return pd.DataFrame(rows).sort_values(["event_date", "symbol", "pattern"]).reset_index(drop=True)


def _summarise_group(group: pd.DataFrame, scope: str, symbol: str | None, policy: ResearchPolicy) -> dict:
    directional = group[group["expected_direction"] != 0].copy()
    trials = len(directional)
    successes = int(directional["outcome_success"].sum()) if trials else 0
    lower, upper = wilson_interval(successes, trials)
    success_rate = successes / trials if trials else np.nan
    mean_directional_return = directional["directional_abnormal_return"].mean() if trials else np.nan
    median_directional_return = directional["directional_abnormal_return"].median() if trials else np.nan
    required_count = policy.min_symbol_events if scope == "symbol" else policy.min_universe_events
    reliable = bool(
        trials >= required_count
        and lower >= policy.minimum_wilson_lower
        and mean_directional_return > 0
    )
    return {
        "scope": scope,
        "symbol": symbol or "ALL",
        "pattern": group["pattern"].iloc[0],
        "family": group["family"].iloc[0],
        "expected_direction": int(group["expected_direction"].iloc[0]),
        "sample_size": trials,
        "successes": successes,
        "success_rate": success_rate,
        "wilson_lower": lower,
        "wilson_upper": upper,
        "mean_directional_abnormal_return": mean_directional_return,
        "median_directional_abnormal_return": median_directional_return,
        "reliable": reliable,
        "selection_reason": "meets conservative count, confidence and return thresholds" if reliable else "insufficient conservative historical evidence",
    }


def build_reliability_catalog(events: pd.DataFrame, policy: ResearchPolicy = ResearchPolicy()) -> pd.DataFrame:
    """Summarise pattern evidence first across the universe, then per stock."""
    rows: list[dict] = []
    for _, group in events.groupby("pattern", sort=True):
        rows.append(_summarise_group(group, "universe", None, policy))
    for (symbol, _), group in events.groupby(["symbol", "pattern"], sort=True):
        rows.append(_summarise_group(group, "symbol", symbol, policy))
    return pd.DataFrame(rows).sort_values(["scope", "symbol", "reliable", "wilson_lower"], ascending=[True, True, False, False]).reset_index(drop=True)


def reliability_for_signal(catalog: pd.DataFrame, symbol: str, pattern: str, policy: ResearchPolicy = ResearchPolicy()) -> dict | None:
    """Prefer sufficiently large same-stock evidence, otherwise return the universe evidence."""
    local = catalog[(catalog["scope"] == "symbol") & (catalog["symbol"] == symbol) & (catalog["pattern"] == pattern)]
    if not local.empty and int(local.iloc[0]["sample_size"]) >= policy.min_symbol_events:
        return local.iloc[0].to_dict()
    universe = catalog[(catalog["scope"] == "universe") & (catalog["pattern"] == pattern)]
    return None if universe.empty else universe.iloc[0].to_dict()


def research_summary(events: pd.DataFrame, catalog: pd.DataFrame, policy: ResearchPolicy) -> dict:
    directional = events[events["expected_direction"] != 0]
    return {
        "policy": asdict(policy),
        "event_count": int(len(events)),
        "directional_event_count": int(len(directional)),
        "symbols": int(events["symbol"].nunique()),
        "patterns_found": int(events["pattern"].nunique()),
        "reliable_universe_patterns": catalog[(catalog["scope"] == "universe") & (catalog["reliable"])]["pattern"].tolist(),
    }
