"""Watchlist overview built only from what is already saved: daily bars on disk and stored stories.

Nothing here downloads a price or a feed. A value that cannot be shown is None, with the reason in words.
"""
from collections import OrderedDict
from datetime import datetime, timezone
import math
import os
from threading import Lock

from .news.entities import ENTITIES
from .news.stock import MINIMUM_PAIRS
from .pattern_names import display_pattern_name
from .patterns import PatternDetector
from .service import _candidate_score, _canonical_pattern, _market_history

MAX_SYMBOLS = 20
PATTERN_BARS = 60  # how far back the latest candle pattern is looked for
BANDS = {"bullish", "neutral", "bearish"}
_patterns = OrderedDict()
_patterns_lock = Lock()


def parse_symbols(query):
    parts = query.split(",") if query and len(query) <= 700 else []
    if not parts or not all(parts):
        raise ValueError("List one to twenty symbols, separated by commas.")
    if len(parts) > MAX_SYMBOLS:
        raise ValueError(f"A watchlist holds at most {MAX_SYMBOLS} instruments.")
    if any(part not in ENTITIES for part in parts):
        raise ValueError("Every symbol must be in the market directory.")
    if len(set(parts)) != len(parts):
        raise ValueError("List each symbol once.")
    return parts


def _price(saved):
    empty = {"price": None, "change_percent": None, "price_date": None}
    if saved is None or len(saved[0]) < 2:
        return empty, "No saved price yet. Open the stock to load it."
    data = saved[0]
    close, prior = float(data.iloc[-1]["Close"]), float(data.iloc[-2]["Close"])
    if not all(math.isfinite(value) and value > 0 for value in (close, prior)):
        return empty, "The saved price bars are not usable."
    return {"price": close, "change_percent": (close / prior - 1) * 100,
            "price_date": data.iloc[-1]["Date"].date().isoformat()}, None


def _scan(symbol, data):
    """The newest candle pattern on the saved daily bars, named as the desk names it."""
    history = _market_history(data, symbol)
    detector = PatternDetector()
    for index in range(len(history) - 1, max(-1, len(history) - 1 - PATTERN_BARS), -1):
        events = [signal.to_dict() for signal in detector.detect_at(history, index)]
        events = [event for event in events if event["source"] != "price_structure"]
        if events:
            best = max(events, key=_candidate_score)
            name = display_pattern_name(_canonical_pattern(best["pattern"], best["expected_direction"]))
            return {"name": name, "date": history.iloc[index]["Date"].date().isoformat(),
                    "on_latest_bar": index == len(history) - 1}
    return None


def _latest_pattern(symbol, saved):
    if saved is None:
        return None, "No saved daily bars to read patterns from."
    data, path = saved
    stat = os.stat(path)
    key = (symbol, str(path), stat.st_mtime_ns, stat.st_size)
    with _patterns_lock:
        if key in _patterns:
            found = _patterns[key]
            return found, None if found else "No candle pattern in the recent saved bars."
    found = _scan(symbol, data)
    with _patterns_lock:
        _patterns[key] = found
        while len(_patterns) > 128:
            _patterns.popitem(last=False)
    return found, None if found else "No candle pattern in the recent saved bars."


def _reading(symbol, news):
    """Band, score and confidence by the same rules as the News pane."""
    brief = news.stock_brief(symbol, refresh=False, remember=False, score_wait=0)
    overall, state = brief["overall"], brief["model"].get("state")
    reading = {"band": None, "score": None, "confidence": None, "counted_stories": None,
               "snapshot_id": brief["brief_id"], "scoring": False}
    if state in {"not_available", "error"}:
        return reading, "Model not available", None
    if state == "loading":
        return {**reading, "scoring": True}, "EAF-HAT is loading", None
    scoring = any(story["stock_sentiment"].get("scoring_state") == "scoring" for story in brief["stories"])
    counted = overall["scored_stories"]
    reading.update(scoring=scoring, counted_stories=counted)
    reason = None
    if overall["score"] is not None and overall["label"] in BANDS:
        reading.update(band=overall["label"], score=overall["score"])
    else:
        reason = "Still being scored" if scoring else "No story has a clear label" if overall["stories"] else "No recent stories"
    if scoring:
        return reading, reason, "Still being scored"
    if counted < MINIMUM_PAIRS:
        return reading, reason, f"Too few stories ({counted} counted, {MINIMUM_PAIRS} needed)"
    reading["confidence"] = overall["confidence"]["value"]
    return reading, reason, None


def summary(symbols, news, market):
    rows = []
    for symbol in symbols:
        saved = market.saved_bars(symbol, "2y", "1d")
        price, price_reason = _price(saved)
        try:
            pattern, pattern_reason = _latest_pattern(symbol, saved)
        except (OSError, ValueError, KeyError):
            pattern, pattern_reason = None, "Patterns could not be read from the saved bars."
        try:
            reading, news_reason, confidence_reason = _reading(symbol, news)
        except Exception:  # one unreadable story set must not hide the other rows
            reading = {"band": None, "score": None, "confidence": None, "counted_stories": None,
                       "snapshot_id": None, "scoring": False}
            news_reason, confidence_reason = "Stored news could not be read", None
        reasons = {key: value for key, value in (("price", price_reason), ("news", news_reason),
                   ("confidence", confidence_reason), ("pattern", pattern_reason)) if value}
        rows.append({"symbol": symbol, "name": ENTITIES[symbol][0], **price, **reading, "latest_pattern": pattern,
                     "reasons": reasons, "reason": ". ".join(reasons.values()) or None})
    model = news.sentiment.status()
    return {"as_of_utc": datetime.now(timezone.utc).isoformat(),
            "model": {key: model.get(key) for key in ("state", "model_version", "scoring")},
            "rows": rows, "note": "Saved daily bars and stored stories only. This call fetches nothing."}
