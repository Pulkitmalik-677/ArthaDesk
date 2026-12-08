from __future__ import annotations

import json
from collections import OrderedDict
import hashlib
import sqlite3
import copy
from pathlib import Path
from threading import RLock

import pandas as pd
import joblib

from .explanations import explain_signal
from .formations import track_formations
from .chart_evidence import evidence_span
from .window_analysis import window_analysis
from .support_resistance import build_levels
from .candlestick_review import annotate_candles
from .momentum import analyse_momentum
from .technical_context import technical_context
from .trend_filters import trend_indicators
from .sequences import transition_sequence
from .workspace_snapshot import build_workspace_snapshot
from .chart_chat import ChartChat
from .recognition_learning import ARTIFACT_NAME, predict_reviewed
from .features import add_technical_features, model_features, row_value
from .market_data import INTERVAL_SPECS, MarketDataResult, MarketDataRouter
from .feed_health import feed_health
from .assurance import data_assurance, RevisionTracker, ShadowJournal, readiness
from .ml_detector import load_pattern_verifier, verify_window
from .modeling import explain_event, load_outcome_ranker, score_event
from .patterns import PatternDetector
from .pattern_names import display_pattern_name
from .research import ResearchPolicy, reliability_for_signal
from .settings import ARTIFACTS_DIR, DEFAULT_BENCHMARK
from .vision import load_visual_verifier, verify_pattern_image, vision_artifact_path
from .analysis_work import AnalysisWork
from .recognition_policy import recognition_policy


# One 2-year daily scan holds about 23 MB. Eight lets a few instruments be viewed in turn without scanning again.
SCAN_CACHE_SIZE = 8


class PatternIntelligenceService:
    """Live, cache-first market-pattern service with a focused default presentation."""

    def __init__(self, benchmark_symbol: str = DEFAULT_BENCHMARK, artifacts_dir: Path = ARTIFACTS_DIR):
        self.benchmark_symbol = benchmark_symbol
        self.artifacts_dir = artifacts_dir
        self.data_client = MarketDataRouter()
        self.detector = PatternDetector()
        self.policy = ResearchPolicy()
        self._ranker: dict | None = None
        self._verifier: dict | None = None
        self._ranker_mtime: float | None = None
        self._verifier_mtime: float | None = None
        self._vision: dict | None = None
        self._vision_mtime: float | None = None
        self._reviewed_model = None
        self._reviewed_mtime = None
        self._scan_cache: OrderedDict[tuple, dict] = OrderedDict()
        self._scan_cache_lock = RLock()
        self._prefix_cache = OrderedDict()
        self._prefix_generations = {}
        self._scan_generation = 0
        self.analysis_work = AnalysisWork()
        self.incremental_enabled = True
        self.chat = ChartChat()
        self.revisions = RevisionTracker()
        self.shadow = ShadowJournal(self.artifacts_dir / "shadow" / "observations.sqlite3")

    def _scan_key(self, symbol: str, history: pd.DataFrame, interval: str, scan_lookback: int | None) -> tuple:
        columns = ["Date", "Open", "High", "Low", "Close", "Volume"]
        candle_hash = hashlib.sha256(pd.util.hash_pandas_object(history[columns], index=False).values.tobytes()).hexdigest()
        model_paths = (self.artifacts_dir / ARTIFACT_NAME,
                       self.artifacts_dir / "pattern_verifier.joblib",
                       vision_artifact_path(self.artifacts_dir))
        model_versions = tuple(path.stat().st_mtime_ns if path.exists() else None for path in model_paths)
        policy=recognition_policy()
        model_versions += (policy['id'],policy['source_sha256'])
        return symbol, interval, scan_lookback, candle_hash, model_versions

    def _load_reviewed_model(self):
        path = self.artifacts_dir / ARTIFACT_NAME
        mtime = path.stat().st_mtime if path.exists() else None
        if mtime != self._reviewed_mtime:
            self._reviewed_model = joblib.load(path) if mtime is not None else None
            self._reviewed_mtime = mtime
        return self._reviewed_model

    def _load_catalog(self) -> pd.DataFrame | None:
        path = self.artifacts_dir / "pattern_reliability.csv"
        return pd.read_csv(path) if path.exists() else None

    def _load_saved_models(self) -> tuple[dict | None, dict | None]:
        """Load persisted models once; reload only after an intentional research refresh."""
        ranker_path = self.artifacts_dir / "outcome_ranker.joblib"
        verifier_path = self.artifacts_dir / "pattern_verifier.joblib"
        ranker_mtime = ranker_path.stat().st_mtime if ranker_path.exists() else None
        verifier_mtime = verifier_path.stat().st_mtime if verifier_path.exists() else None
        if ranker_mtime != self._ranker_mtime:
            self._ranker = load_outcome_ranker(ranker_path)
            self._ranker_mtime = ranker_mtime
        if verifier_mtime != self._verifier_mtime:
            self._verifier = load_pattern_verifier(verifier_path)
            self._verifier_mtime = verifier_mtime
        return self._ranker, self._verifier

    def _load_visual_verifier(self) -> dict | None:
        path = vision_artifact_path(self.artifacts_dir)
        mtime = path.stat().st_mtime if path.exists() else None
        if mtime != self._vision_mtime:
            self._vision = load_visual_verifier(path)
            self._vision_mtime = mtime
        return self._vision

    def _scan_history(self, symbol: str, history: pd.DataFrame, interval: str, scan_lookback: int | None = None) -> dict:
        if scan_lookback is not None and scan_lookback < 1:
            raise ValueError("Lookback must be positive.")
        cache_key = self._scan_key(symbol, history, interval, scan_lookback)
        with self._scan_cache_lock:
            cached_scan = self._scan_cache.get(cache_key)
            if cached_scan is not None:
                self._scan_cache.move_to_end(cache_key)
                return cached_scan
            self._scan_generation += 1
            generation = self._scan_generation
        return self.analysis_work.run(cache_key, lambda: self._compute_scan_history(
            symbol, history, interval, scan_lookback, cache_key, generation))

    def _compute_scan_history(self, symbol, history, interval, scan_lookback, cache_key, generation):
        # A prior flight can finish between the caller's cache lookup and its
        # admission here. Recheck without caching a provider receipt or response.
        with self._scan_cache_lock:
            if cache_key in self._scan_cache:
                self._scan_cache.move_to_end(cache_key)
                return self._scan_cache[cache_key]
        # TA-Lib outputs are cached per frame. Keep that cache request-local
        # so simultaneous API requests cannot exchange symbol outputs.
        detector = PatternDetector()
        catalog = None
        # Current learned outcome evidence was trained on daily events. It must
        # not silently be presented as calibrated for intraday or annual bars.
        ranker, verifier = None, None
        vision = self._load_visual_verifier()
        start = max(0, len(history) - scan_lookback) if scan_lookback is not None else 0
        raw_candidates: list[dict] = []
        # Reuse only a byte-equivalent source prefix and matching model versions.
        # A rolling-window shift or earlier correction safely triggers replay.
        base_columns = ["Date","Open","High","Low","Close","Volume"]
        source_hashes = pd.util.hash_pandas_object(history[base_columns],index=False).to_numpy()
        prefix_key = (symbol,interval,scan_lookback,cache_key[-1])
        evaluated_start = start
        if self.incremental_enabled and scan_lookback is None:
            with self._scan_cache_lock:
                previous = self._prefix_cache.get(prefix_key)
                if previous is not None:
                    old_hashes,old_candidates = previous
                    limit=min(len(old_hashes),len(source_hashes))
                    differences=(old_hashes[:limit]!=source_hashes[:limit]).nonzero()[0]
                    same_until=int(differences[0]) if len(differences) else limit
                    # Previous last bar changes lifecycle even if its OHLC did not.
                    evaluated_start=max(start,min(same_until,len(old_hashes)-1,len(history)-1))
                    raw_candidates=copy.deepcopy([e for e in old_candidates if e["bar_index"]<evaluated_start])
        verifier_start = evaluated_start

        for index in range(evaluated_start, len(history)):
            row = history.iloc[index]
            signals = detector.detect_at(history, index)
            if not signals:
                continue
            signals = sorted(signals, key=lambda signal: (signal.context_score, signal.shape_score), reverse=True)
            verifier_result = None
            if verifier is not None and index >= verifier_start:
                verifier_result = verify_window(verifier, history, index, include_explanation=index >= len(history) - 5)

            for position, signal in enumerate(signals):
                event = signal.to_dict()
                event.update({key: None if pd.isna(value) else value for key, value in model_features(event, row).items()})
                event["date"] = _format_as_of(row["Date"])
                event["chart_time"] = _chart_time(row["Date"])
                event["bar_index"] = index
                event["evidence_span"] = evidence_span(event, history)
                event["context_ready"] = _context_ready(row)
                event["context_note"] = "Full trend, level and volume context is available." if event["context_ready"] else "Provisional shape match: fewer than 20 completed bars are available for full context."
                event["signal_state"] = "developing" if signal.source == "price_structure" else "forming" if index == len(history) - 1 else "confirmed"
                event["canonical_pattern"] = _canonical_pattern(event["pattern"], event["expected_direction"])
                event["display_name"] = display_pattern_name(event["canonical_pattern"])
                event["rule_explanation"] = explain_signal(event, row)
                event["ml_verifier"] = verifier_result
                event["model_applicable"] = False
                if verifier_result is not None:
                    event["ml_rule_agreement"] = verifier_result["ml_pattern"] == event["pattern"]
                reliability = reliability_for_signal(catalog, symbol, event["pattern"], self.policy) if catalog is not None else None
                ml_probability = score_event(ranker, event)
                event["historical_evidence"] = _serialise_reliability(reliability)
                event["ml_success_probability"] = None if ml_probability is None else round(ml_probability, 4)
                event["xai"] = explain_event(ranker, event) if position == 0 and index >= len(history) - 15 else None
                event["ml_outcome_readiness"] = _outcome_model_readiness(ranker)
                event["candidate_score"] = _candidate_score(event)
                event["selection_state"] = _selection_state(event)
                if not event["context_ready"]:
                    event["selection_state"] = "provisional_context"
                event["research_status"] = _research_status(event, reliability)
                raw_candidates.append(event)

        observations = _merge_pattern_aliases(raw_candidates)
        levels = build_levels(history, observations)
        annotate_candles(history, observations, levels)
        visual_cache = {}
        for event in observations:
            event["vision_confirmation"] = verify_pattern_image(vision, history, int(event["bar_index"]), event, visual_cache)
        formations, rejected = track_formations(observations, history, detector)
        detected = [event for event in observations if event["source"] != "price_structure"] + formations
        for event in detected:
            event.setdefault("display_name", display_pattern_name(event.get("canonical_pattern", event["pattern"])))
        detected.sort(key=lambda event: (event["bar_index"], event["canonical_pattern"]))
        live = [event for event in detected if event["signal_state"] == "forming"]
        recent = [event for event in detected if event["signal_state"] == "confirmed"]
        momentum = analyse_momentum(history, symbol, interval)
        momentum['technical_context'] = technical_context(history)
        for transition in momentum['events']:
            transition['sequence_evidence'] = transition_sequence(history, transition, observations)
        if momentum['current']:
            anchor = momentum['current']['anchor_event']
            # Evaluate the reviewed classifier at the historical anchor, never
            # using today's later candles to explain a past transition.
            anchor['sequence_evidence']['reviewed_ml'] = predict_reviewed(
                self._load_reviewed_model(), history.iloc[:anchor['index']+1])
        result = {
            "detected_signals": detected,
            "chart_signals": detected,
            "live_formations": live,
            "recent_confirmations": recent,
            "formations": formations,
            "recognition_observations": observations,
            "geometry_rejections": rejected,
            "learned_recognition": predict_reviewed(self._load_reviewed_model(), history),
            "window_analysis": window_analysis(history, detected),
            "level_analysis": levels,
            "momentum_analysis": momentum,
            "raw_candidate_count": len(raw_candidates),
            "detected_candidate_count": len(detected),
            "bars_scanned": max(0, len(history) - start),
            "scan_start": _format_as_of(history.iloc[start]["Date"]) if start < len(history) else None,
            "processing": {"historical_bars_reused":max(0,evaluated_start-start),
                           "detector_bars_evaluated":len(history)-evaluated_start,
                           "policy":"Unchanged source prefix only; all context, zones and structure lifecycles recomputed."},
            "model_note": "Recognition evaluation: context and synthetic visual disagreement are annotations, not suppression gates. Calibrated ML outcome scoring is disabled; the ten-bar matrix includes separate exploratory historical frequencies. Detection accuracy requires independently reviewed labels.",
        }
        with self._scan_cache_lock:
            # Older requests may finish after a later source revision. Their
            # exact-source result is reusable, but cannot roll back the latest
            # incremental prefix (or evict newer prefixes for other symbols).
            existing_generation = self._prefix_generations.get(prefix_key, -1)
            oldest_generation = min(self._prefix_generations.values(), default=-1)
            if generation >= existing_generation and (prefix_key in self._prefix_cache
                    or len(self._prefix_cache) < 2 or generation > oldest_generation):
                self._prefix_cache[prefix_key]=(source_hashes.copy(),copy.deepcopy(raw_candidates))
                self._prefix_generations[prefix_key] = generation
                self._prefix_cache.move_to_end(prefix_key)
                while len(self._prefix_cache)>2:
                    oldest = min(self._prefix_generations, key=self._prefix_generations.get)
                    self._prefix_cache.pop(oldest)
                    self._prefix_generations.pop(oldest)
            self._scan_cache[cache_key] = result
            self._scan_cache.move_to_end(cache_key)
            while len(self._scan_cache) > SCAN_CACHE_SIZE:
                self._scan_cache.popitem(last=False)
        return result

    def scan_symbol(self, symbol: str, period: str = "2y", interval: str = "1d", scan_lookback: int | None = None) -> dict:
        market = self.data_client.fetch_with_metadata(symbol, period=period, interval=interval)
        history = _market_history(market.data, symbol)
        scan = self._scan_history(symbol, history, interval, scan_lookback)
        return self._scan_response(symbol, interval, history, scan, market)

    def chart_symbol(self, symbol: str, period: str = "2y", interval: str = "1d") -> dict:
        """Return the same recognition output used by the command line."""
        market = self.data_client.fetch_with_metadata(symbol, period=period, interval=interval)
        history = _market_history(market.data, symbol)
        scan = self._scan_history(symbol, history, interval)
        latest = history.iloc[-1]
        higher_context = self._higher_timeframe_context(symbol, period, interval)
        trends = trend_indicators(history)
        analysis = self._scan_response(symbol, interval, history, scan, market)
        self.chat.remember(analysis["workspace_snapshot"], analysis["feed_health"],
                           {"close": analysis["latest_close"], "time": analysis["as_of"]})
        return {
            "analysis": analysis,
            "chart": {
                "candles": _candle_points(history),
                "volume": _volume_points(history),
                "sma_10": _line_points(history, "sma_10"),
                "sma_20": _line_points(history, "sma_20"),
                "vwap_20": _line_points(history, "vwap_20"),
                "ema_50": _line_points(trends, "ema_50"),
                "ema_200": _line_points(trends, "ema_200"),
                "supertrend": _line_points(trends, "supertrend"),
                "macd": _line_points(trends, "macd"),
                "macd_signal": _line_points(trends, "macd_signal"),
                "macd_histogram": _macd_histogram_points(trends),
                "inspection": _inspection_points(history, trends),
                "markers": _markers(scan["chart_signals"]),
            },
            "market_context": {
                "rsi_14": _maybe_number(latest, "rsi_14"),
                "atr_pct": _maybe_number(latest, "atr_pct", multiplier=100),
                "volume_zscore": _maybe_number(latest, "volume_zscore"),
                "sma_20_distance_pct": _maybe_number(latest, "distance_sma_20", multiplier=100),
                "vwap_20": _maybe_number(latest, "vwap_20", digits=4),
                "vwap_20_distance_pct": _maybe_number(latest, "distance_vwap_20", multiplier=100),
                "obv_trend_10_pct": _maybe_number(latest, "obv_trend_10", multiplier=100),
                "volume_price_trend_10_pct": _maybe_number(latest, "volume_price_trend_10", multiplier=100),
                "support_20": _maybe_number(latest, "rolling_low_20", digits=4),
                "resistance_20": _maybe_number(latest, "rolling_high_20", digits=4),
                "trend_10_pct": _maybe_number(latest, "trend_10", multiplier=100),
            },
            "timeframe_context": higher_context,
            "available_patterns": self.detector.available_patterns(),
            "supported_intervals": [
                {"interval": name, "provider_interval": spec["provider_interval"], "derived": spec["resample"] is not None, "max_days": spec["max_days"]}
                for name, spec in INTERVAL_SPECS.items()
            ],
        }

    def _higher_timeframe_context(self, symbol: str, period: str, interval: str) -> dict | None:
        next_interval = {"3m": "1h", "5m": "1h", "15m": "1h", "1h": "1d", "1d": "1wk", "1wk": "1mo", "1mo": "1y"}.get(interval)
        if next_interval is None:
            return None
        try:
            market = self.data_client.fetch_with_metadata(symbol, period=period, interval=next_interval)
            # Keep the current higher-timeframe provider bar out of completed
            # context too; a forming hour must not masquerade as a closed hour.
            higher = add_technical_features(market.data.iloc[:-1].copy())
            latest = higher.iloc[-1]
            return {
                "interval": next_interval,
                "as_of": _format_as_of(latest["Date"]),
                "trend_10_pct": _maybe_number(latest, "trend_10", multiplier=100),
                "rsi_14": _maybe_number(latest, "rsi_14"),
                "sma_20_distance_pct": _maybe_number(latest, "distance_sma_20", multiplier=100),
                "cache_status": market.cache_status,
                "note": "Final higher-timeframe provider bar excluded conservatively; exchange-calendar closure still unverified. Regime context only.",
            }
        except (ValueError, RuntimeError):
            return None

    def model_status(self) -> dict:
        ranker, verifier = self._load_saved_models()
        vision = self._load_visual_verifier()
        metrics_path = self.artifacts_dir / "research_metrics.json"
        research_metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else None
        return {
            "release_readiness": readiness(),
            "deployed_outcome_forecast": False,
            "deployed_recognition": ["candlestick_rules", "price_structure_geometry"],
            "recognition_policy": recognition_policy(),
            "reviewed_recognition_available": self._load_reviewed_model() is not None,
            "assistant_method": "deterministic_evidence",
            "news_status": "separate_reader_available_no_forecast_fusion",
            "chart_chat": self.chat.status(),
            "outcome_ranker_loaded": ranker is not None,
            "pattern_verifier_loaded": verifier is not None,
            "outcome_model_metrics": ranker.get("metrics") if ranker else None,
            "outcome_model_readiness": _outcome_model_readiness(ranker),
            "pattern_verifier_metrics": verifier.get("metrics") if verifier else None,
            "visual_verifier_loaded": vision is not None,
            "visual_verifier_metrics": vision.get("metrics") if vision else None,
            "visual_verifier_note": "The visual verifier compares a rendered candle image with the supplied legacy synthetic pattern set. It is explanatory only until calibrated on independently reviewed real charts.",
            "last_research_summary": research_metrics,
            "persistence_note": "Cached OHLCV and saved models are reused. A stale live feed falls back to cached data rather than losing the last valid chart.",
            "recognition_work": self.analysis_work.status(),
        }

    def _scan_response(self, symbol: str, interval: str, history: pd.DataFrame, scan: dict, market: MarketDataResult) -> dict:
        response = {
            "symbol": symbol,
            "interval": interval,
            "provider": market.provider_name,
            "recognition_policy": recognition_policy(),
            "volume_policy": {"available": bool((history["Volume"] > 0).any()),
                              "mode": "unsupported_spot_index" if symbol.upper() in {"^NSEI", "^NSEBANK"} else "provider_volume",
                              "note": "Spot indices have no directly traded volume; no proxy VWAP is inferred." if symbol.upper() in {"^NSEI", "^NSEBANK"} else "Provider-reported volume; availability and quality are not independently verified."},
            "as_of": _format_as_of(history.iloc[-1]["Date"]),
            "latest_close": round(float(history.iloc[-1]["Close"]), 4),
            "input_candles": _candle_points(history),
            "input_volume": _volume_points(history),
            "detected_signals": scan["detected_signals"],
            "live_formations": scan["live_formations"],
            "recent_confirmations": scan["recent_confirmations"],
            "formations": scan["formations"],
            "recognition_observations": scan["recognition_observations"],
            "geometry_rejections": scan["geometry_rejections"],
            "learned_recognition": scan["learned_recognition"],
            "window_analysis": scan["window_analysis"],
            "level_analysis": scan["level_analysis"],
            "momentum_analysis": scan["momentum_analysis"],
            "candidate_summary": {
                "processing": scan.get("processing"),
                "raw_candidate_count": scan["raw_candidate_count"],
                "detected_candidate_count": scan["detected_candidate_count"],
                "bars_scanned": scan["bars_scanned"],
                "scan_start": scan["scan_start"],
                "formation_count": len(scan["formations"]),
                "geometry_rejected_observations": len(scan["geometry_rejections"]),
            },
            "market_cache": {
                "provider": market.provider_name,
                "status": market.cache_status,
                "age_seconds": market.cache_age_seconds,
                "provider_interval": market.provider_interval,
                "note": market.provider_note,
                "provenance": market.provenance,
                "provider_observed_at_utc": market.provider_observed_at_utc,
                "provider_attempted_at_utc": market.provider_attempted_at_utc,
                "refresh_policy": market.refresh_policy,
                "refresh_retry_in_seconds": market.refresh_retry_in_seconds,
            },
            "data_assurance": data_assurance(market.data, symbol, interval),
            "source_changes": self.revisions.observe(market.data, symbol, interval),
            "feed_health": feed_health(symbol, interval, history.iloc[-1]["Date"], market.cache_status),
            "model_note": scan["model_note"],
            "message": "All recognised patterns are retained; only equivalent labels on the same candle are merged. Confirmed means a historical candle shape, not a successful price forecast. Timestamps are UTC; the final available candle is conservatively unconfirmed.",
        }
        response["workspace_snapshot"] = build_workspace_snapshot(history, scan, response)
        try:
            response["shadow_observation"] = (self.shadow.record(response["workspace_snapshot"])
                if market.provider_name in {"Yahoo Finance","Upstox India REST","Coinbase BTC/USD REST"}
                and market.cache_status in {"first_fetch","refreshed","cache_hit"}
                else {"status":"not_recorded_archive_fixture_or_failed_refresh", "forecast":False})
        except (OSError, ValueError, sqlite3.Error):
            response["shadow_observation"] = {"status": "unavailable", "forecast": False}
        return response


def _market_history(data: pd.DataFrame, symbol: str) -> pd.DataFrame:
    # Keep raw provider files untouched. A cash index is not an instrument
    # with directly traded volume, even if a provider returns proxy values.
    frame = data.copy()
    if symbol.upper() in {"^NSEI", "^NSEBANK"}:
        frame["Volume"] = 0.0
    return add_technical_features(frame)


def _candidate_score(event: dict) -> float:
    score = 0.58 * float(event["shape_score"]) + 0.42 * float(event["context_score"])
    if event.get("ml_rule_agreement") is True:
        score += 0.035
    elif event.get("ml_rule_agreement") is False:
        score -= 0.025
    evidence = event.get("historical_evidence") or {}
    if evidence.get("sample_size", 0) >= 12 and evidence.get("wilson_lower") is not None:
        score += 0.06 * max(0.0, float(evidence["wilson_lower"]) - 0.5)
    return round(max(0.0, min(1.0, score)), 4)


def _context_ready(row: pd.Series) -> bool:
    """A focused signal needs its full 20-bar technical context, not defaults."""
    required = ("atr_14", "trend_10", "rolling_low_20", "rolling_high_20", "volume_zscore")
    return all(column in row and pd.notna(row[column]) for column in required)


def _selection_state(event: dict) -> str:
    if int(event["expected_direction"]) == 0:
        return "informational"
    score = float(event["candidate_score"])
    if float(event["context_score"]) < 0.50:
        return "rejected"
    if score >= 0.66 and event["quality"] != "weak":
        return "qualified"
    if score >= 0.53:
        return "watchlist"
    return "rejected"


def _merge_pattern_aliases(candidates: list[dict]) -> list[dict]:
    """Merge only equivalent labels at the same timestamp and direction.

    Distinct shapes, neutral candles, weak-context matches, and repeated
    occurrences remain available for recognition review.
    """
    groups: dict[tuple, list[dict]] = {}
    for event in candidates:
        scale = event.get("geometry_scale", 3) if event["source"] == "price_structure" else None
        key = (event["chart_time"], event["canonical_pattern"], event["expected_direction"], scale)
        groups.setdefault(key, []).append(event)
    result = []
    for events in groups.values():
        winner = dict(max(events, key=lambda event: event["candidate_score"]))
        winner["recognition_sources"] = sorted({event["source"] for event in events})
        winner["matched_labels"] = sorted({event["pattern"] for event in events})
        result.append(winner)
    return sorted(result, key=lambda event: (event["chart_time"], event["canonical_pattern"], event["expected_direction"]))


def _focused_candidates(raw_candidates: list[dict]) -> list[dict]:
    """Return a sparse, investor-facing view while keeping every raw hit available.

    A classical recogniser can remain true across several neighbouring bars.
    Reporting each occurrence as a new signal is misleading, so focused mode
    requires a qualified directional candidate and keeps the local best setup
    inside a short cooldown. All mode intentionally bypasses this presentation
    rule for detector diagnostics.
    """
    by_time: dict[int, list[dict]] = {}
    for event in raw_candidates:
        if event["selection_state"] != "qualified" or not event.get("context_ready", True) or int(event["expected_direction"]) == 0:
            continue
        threshold = 0.72 if event["source"] == "price_structure" else 0.68
        if float(event["candidate_score"]) < threshold:
            continue
        by_time.setdefault(int(event["chart_time"]), []).append(event)

    selected: list[dict] = []
    for _, events in sorted(by_time.items()):
        best_canonical: dict[str, dict] = {}
        for event in events:
            key = event["canonical_pattern"]
            if key not in best_canonical or event["candidate_score"] > best_canonical[key]["candidate_score"]:
                best_canonical[key] = event
        # One candle thesis per direction, plus one structural thesis per
        # direction. This keeps e.g. TA-Lib Hammer and rule Hammer from being
        # reported as two independent findings on the same bar.
        best_bucket: dict[tuple[str, int], dict] = {}
        for event in best_canonical.values():
            kind = "structure" if event["source"] == "price_structure" else "candle"
            bucket = (kind, int(event["expected_direction"]))
            if bucket not in best_bucket or event["candidate_score"] > best_bucket[bucket]["candidate_score"]:
                best_bucket[bucket] = event
        selected.extend(sorted(best_bucket.values(), key=lambda event: event["candidate_score"], reverse=True)[:3])
    return _suppress_repeated_candidates(selected)


def _suppress_repeated_candidates(candidates: list[dict]) -> list[dict]:
    """Keep the strongest nearby thesis rather than plotting it on every bar."""
    winners: list[dict] = []
    for candidate in sorted(candidates, key=lambda event: (int(event.get("bar_index", 0)), float(event["candidate_score"]))):
        kind = "structure" if candidate["source"] == "price_structure" else "candle"
        cooldown = 9 if kind == "structure" else 5
        key = (kind, int(candidate["expected_direction"]))
        nearby = [
            winner
            for winner in winners
            if ("structure" if winner["source"] == "price_structure" else "candle", int(winner["expected_direction"])) == key
            and int(candidate.get("bar_index", 0)) - int(winner.get("bar_index", 0)) <= cooldown
        ]
        if not nearby:
            winners.append(candidate)
            continue
        strongest = max(nearby, key=lambda event: float(event["candidate_score"]))
        # A current, unclosed candle is retained as a live formation even when
        # the prior completed bar was a stronger version of the same thesis.
        if candidate.get("signal_state") == "forming":
            winners.append(candidate)
        elif float(candidate["candidate_score"]) > float(strongest["candidate_score"]):
            winners.remove(strongest)
            winners.append(candidate)
    return sorted(winners, key=lambda event: int(event.get("bar_index", 0)))


def _canonical_pattern(pattern: str, direction: int) -> str:
    equivalences = {
        "TA-Lib CDLHAMMER": "Hammer",
        "TA-Lib CDLHANGINGMAN": "HangingMan",
        "TA-Lib CDLINVERTEDHAMMER": "InvertedHammer",
        "TA-Lib CDLSHOOTINGSTAR": "ShootingStar",
        "TA-Lib CDLDOJI": "Doji",
        "TA-Lib CDLDARKCLOUDCOVER": "DarkCloudCover",
        "TA-Lib CDLPIERCING": "PiercingLine",
        "TA-Lib CDLMORNINGSTAR": "MorningStar",
        "TA-Lib CDLEVENINGSTAR": "EveningStar",
        "TA-Lib CDL3WHITESOLDIERS": "ThreeWhiteSoldiers",
        "TA-Lib CDL3BLACKCROWS": "ThreeBlackCrows",
    }
    if pattern == "TA-Lib CDLENGULFING":
        return "BullishEngulfing" if direction > 0 else "BearishEngulfing"
    if pattern == "TA-Lib CDLHARAMI":
        return "BullishHarami" if direction > 0 else "BearishHarami"
    return equivalences.get(pattern, pattern)


def _candle_points(history: pd.DataFrame) -> list[dict]:
    return [
        {"time": _chart_time(row.Date), "open": _round_number(row.Open), "high": _round_number(row.High), "low": _round_number(row.Low), "close": _round_number(row.Close)}
        for row in history.itertuples(index=False)
    ]


def _volume_points(history: pd.DataFrame) -> list[dict]:
    return [
        {"time": _chart_time(row.Date), "value": _round_number(row.Volume), "color": "rgba(38, 166, 154, 0.52)" if row.Close >= row.Open else "rgba(239, 83, 80, 0.52)"}
        for row in history.itertuples(index=False)
    ]


def _line_points(history: pd.DataFrame, column: str) -> list[dict]:
    return [{"time": _chart_time(row[0]), "value": _round_number(row[1])} for row in history[["Date", column]].dropna().itertuples(index=False)]


def _inspection_points(history: pd.DataFrame, trends: pd.DataFrame) -> list[dict]:
    """Bar-aligned indicator values for the chart cursor; no future rows are read."""
    points = []
    for index in range(len(history)):
        bar = history.iloc[index]
        trend = trends.iloc[index]
        points.append({
            "time": _chart_time(bar["Date"]),
            "rsi_14": _maybe_number(bar, "rsi_14"),
            "vwap_20": _maybe_number(bar, "vwap_20"),
            "supertrend": _maybe_number(trend, "supertrend"),
            "st_direction": _maybe_number(trend, "st_direction", digits=0) if _maybe_number(trend, "supertrend") is not None else 0,
            "macd_histogram": _maybe_number(trend, "macd_histogram", digits=4),
        })
    return points


def _macd_histogram_points(trends: pd.DataFrame) -> list[dict]:
    return [{"time": _chart_time(row[0]), "value": _round_number(row[1]),
             "color": "rgba(38, 166, 154, 0.72)" if row[1] >= 0 else "rgba(239, 83, 80, 0.72)"}
            for row in trends[["Date", "macd_histogram"]].dropna().itertuples(index=False)]


def _markers(signals: list[dict]) -> list[dict]:
    by_time: dict[int, list[dict]] = {}
    for signal in signals:
        by_time.setdefault(int(signal["chart_time"]), []).append(signal)
    markers: list[dict] = []
    for timestamp, daily_signals in by_time.items():
        signal = max(daily_signals, key=lambda item: item["candidate_score"])
        direction = int(signal["expected_direction"])
        names = [item["canonical_pattern"] for item in daily_signals]
        labels = ", ".join(names[:2]) + (f" +{len(names) - 2}" if len(names) > 2 else "")
        markers.append(
            {
                "time": timestamp,
                "position": "belowBar" if direction >= 0 else "aboveBar",
                "color": "#26a69a" if direction > 0 else "#ef5350" if direction < 0 else "#f4c542",
                "shape": "arrowUp" if direction > 0 else "arrowDown" if direction < 0 else "circle",
                "text": labels,
            }
        )
    return sorted(markers, key=lambda marker: marker["time"])


def _chart_time(value: object) -> int:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    return int(timestamp.timestamp())


def _format_as_of(value: object) -> str:
    timestamp = pd.Timestamp(value)
    return str(timestamp.date()) if timestamp.time() == pd.Timestamp(0).time() else timestamp.strftime("%Y-%m-%d %H:%M")


def _round_number(value: object) -> float:
    return round(float(value), 4)


def _maybe_number(row: pd.Series, column: str, multiplier: float = 1.0, digits: int = 2) -> float | None:
    value = row.get(column)
    return None if value is None or pd.isna(value) else round(float(value) * multiplier, digits)


def _outcome_model_readiness(ranker: dict | None) -> str:
    if not ranker:
        return "not_trained"
    roc_auc = ranker.get("metrics", {}).get("roc_auc")
    if roc_auc is None:
        return "unvalidated"
    if float(roc_auc) < 0.50:
        return "exploratory_below_baseline"
    if float(roc_auc) < 0.55:
        return "exploratory_near_baseline"
    return "research_baseline"


def _serialise_reliability(value: dict | None) -> dict | None:
    if value is None:
        return None
    keys = ["scope", "symbol", "pattern", "sample_size", "success_rate", "wilson_lower", "wilson_upper", "mean_directional_abnormal_return", "median_directional_abnormal_return", "reliable", "selection_reason"]
    output: dict = {}
    for key in keys:
        if key not in value:
            continue
        raw = value[key]
        if pd.isna(raw):
            output[key] = None
        elif isinstance(raw, bool):
            output[key] = raw
        elif isinstance(raw, (int, float)):
            output[key] = round(float(raw), 6)
        else:
            output[key] = str(raw)
    return output


def _research_status(signal: dict, reliability: dict | None) -> str:
    if not signal.get("context_ready", True):
        return "provisional_shape_needs_more_context"
    if signal["selection_state"] == "rejected":
        return "below_focus_threshold"
    if signal["quality"] == "weak":
        return "watchlist_needs_context"
    if signal.get("ml_rule_agreement") is False:
        return "detector_disagreement_review_needed"
    if reliability is None:
        return "no_historical_catalog_yet"
    if not bool(reliability.get("reliable", False)):
        return "insufficient_historical_evidence"
    return "high_quality_with_historical_support" if signal["quality"] == "high_quality" else "valid_with_historical_support"
