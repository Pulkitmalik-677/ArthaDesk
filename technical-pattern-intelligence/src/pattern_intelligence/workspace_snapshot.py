"""Compact, past-only workspace evidence. No model probability or LLM inference."""
from __future__ import annotations

import copy
import hashlib
import json
import math

import pandas as pd

from .momentum import indicators, weighted_price
from .sequences import transition_sequence


VERSION = "workspace-evidence-v1"


def finite(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def build_workspace_snapshot(history, scan, analysis):
    """Freeze evidence before the final supplied bar, not a calendar-close claim."""
    end = len(history) - 2
    snapshot = {
        "schema_version": VERSION,
        "recognition_policy": analysis.get("recognition_policy"),
        "symbol": analysis["symbol"], "interval": analysis["interval"],
        "provider": analysis.get("provider", "Unknown"),
        "source_bar_time": analysis.get("as_of"),
        "feed_state": analysis.get("market_cache", {}).get("status", "unknown"),
        "completion_policy": "Final supplied bar excluded; exchange-calendar completion unverified",
        "analysis_index": end if end >= 0 else None,
        "analysis_as_of": str(history.Date.iloc[end]) if end >= 0 else None,
        "forming_index": len(history) - 1 if len(history) else None,
        "sequence": None, "regime": None, "levels": [], "references": [],
        "history": {"event": [], "age_matched": [], "forecast_probability": None,
                    "note": "Same symbol/timeframe, gross descriptive outcomes; no costs or calibrated forecast"},
        "news": {"status": "not_connected", "articles": []},
        "assistant": {"method": "deterministic_evidence", "llm_connected": False},
    }
    if end >= 0:
        known = history.iloc[:end + 1]
        computed = indicators(history)
        row = computed.iloc[end]
        direction = int(finite(row.st_direction) or 0) if finite(row.supertrend) is not None else 0
        momentum = scan.get("momentum_analysis") or {}
        current = momentum.get("current")
        anchor = current.get("anchor_event") if current else None
        histogram = finite(row.macd_histogram)
        previous = finite(computed.macd_histogram.iloc[end - 1]) if end > 0 else None
        snapshot["regime"] = {
            "direction": direction, "supertrend": finite(row.supertrend),
            "anchor_index": anchor.get("index") if anchor else None,
            "anchor_time": anchor.get("time") if anchor else None,
            "bars_since_flip": end - anchor["index"] if anchor else None,
            "macd_histogram": histogram,
            "histogram_change": histogram - previous if histogram is not None and previous is not None else None,
            "macd_aligned": bool(direction * histogram > 0) if direction and histogram is not None else None,
            "relative_volume": finite(momentum.get("technical_context", {}).get("relative_volume_prior_20")),
            "rolling_vwap_20": weighted_price(known.iloc[-20:]) if len(known) >= 20 else None,
            "event_anchored_vwap": finite(current.get("event_anchored_vwap")) if current else None,
            "session_vwap": finite(momentum.get("session_vwap")),
            "close": finite(row.Close),
        }
        sequence = transition_sequence(history, {"index": end, "direction": direction},
                                       scan.get("recognition_observations", []))
        snapshot["sequence"] = sequence
        refs = [{"id": "latest-five", "label": "Last five historical candles", "kind": "candles",
                 "start_index": max(0, end - 4), "end_index": end}]
        if anchor:
            refs.append({"id": "trend-change", "label": "Five candles at the trend change", "kind": "candles",
                         "start_index": max(0, anchor["index"] - 4), "end_index": anchor["index"]})
        for pattern in sequence["patterns"]:
            identity = f'{pattern["pattern"]}|{pattern["pattern_start_index"]}|{pattern["completion_index"]}'
            pattern["reference_id"] = "pattern-" + hashlib.sha256(identity.encode()).hexdigest()[:12]
            refs.append({"id": pattern["reference_id"], "label": pattern["display_name"], "kind": "pattern",
                         "start_index": pattern["pattern_start_index"], "end_index": pattern["completion_index"]})
        available = [s for s in scan.get("level_analysis", {}).get("snapshots", []) if s["index"] <= end]
        levels = copy.deepcopy(available[-1].get("zones", [])) if available else []
        for role, prefix in [("support", "S"), ("resistance", "R")]:
            eligible = [z for z in levels if z["role"] == role and z["available_from_index"] <= end
                        and z.get("role_since_index", z["available_from_index"]) <= end
                        and (z["lower"] <= row.Close if role == "support" else z["upper"] >= row.Close)]
            eligible.sort(key=lambda z: (max(z["lower"] - row.Close, row.Close - z["upper"], 0), abs(z["price"] - row.Close)))
            for rank, zone in enumerate(eligible[:2], 1):
                zone["label"] = f"{prefix}{rank}"
                zone["reference_id"] = f'level-{zone["id"]}-{role}'
                zone["being_tested"] = bool(zone["lower"] <= row.Close <= zone["upper"])
                snapshot["levels"].append(zone)
                refs.append({"id": zone["reference_id"], "label": f'{zone["label"]} · {role}', "kind": "level",
                             "start_index": zone["origin_index"], "end_index": end,
                             "available_from_index": zone["available_from_index"], "level_id": zone["id"]})
        snapshot["references"] = refs
        snapshot["history"]["event"] = copy.deepcopy(momentum.get("historical_outcomes", []))
        snapshot["history"]["age_matched"] = copy.deepcopy(momentum.get("age_matched_outcomes", []))
        # A revision to the unverified candle cannot rewrite the closed-history briefing.
        columns = ["Date", "Open", "High", "Low", "Close", "Volume"]
        snapshot["completed_input_sha256"] = hashlib.sha256(
            pd.util.hash_pandas_object(known[columns], index=False).values.tobytes()).hexdigest()
    # Transport/cache metadata may change while completed evidence does not.
    # Such changes must not invalidate an ongoing chat or its candle links.
    identity = {key: item for key, item in snapshot.items() if key not in {"feed_state", "source_bar_time"}}
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
    snapshot["snapshot_id"] = hashlib.sha256(encoded.encode()).hexdigest()[:24]
    return snapshot
