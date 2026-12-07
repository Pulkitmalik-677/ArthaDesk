"""Data/lifecycle evidence and a prospective, append-only interpretation journal.

Clock closure is not provider reconciliation. No model readiness is inferred
from healthy transport, agreement between indicators or a passing unit test.
"""
from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import RLock

import pandas as pd

from .data_quality import quality_report

DURATIONS = {"3m": 180, "5m": 300, "15m": 900, "1h": 3600, "1d": 86400}


def data_assurance(frame, symbol, interval, now=None):
    result = quality_report(frame)
    current = pd.Timestamp(now or datetime.now(timezone.utc))
    current = current.tz_localize("UTC") if current.tzinfo is None else current.tz_convert("UTC")
    dates = pd.to_datetime(frame.Date, utc=True)
    crypto = symbol.upper() == "BTC-USD"
    seconds = DURATIONS.get(interval)
    result.update(market_scope="bitcoin_test_only" if crypto else "indian_research",
                  calendar_policy="24x7_UTC" if crypto else "exchange_calendar_not_verified",
                  source_sha256=hashlib.sha256(pd.util.hash_pandas_object(
                      frame[["Date", "Open", "High", "Low", "Close", "Volume"]], index=False).values.tobytes()).hexdigest(),
                  coverage_start=dates.iloc[0].isoformat(), coverage_end=dates.iloc[-1].isoformat(),
                  bars=len(frame), missing_slots=None, future_bars=int((dates > current).sum()))
    if crypto and seconds:
        differences = dates.diff().dt.total_seconds().fillna(seconds)
        result["missing_slots"] = int(sum(max(0, int(d / seconds) - 1) for d in differences))
        result["off_grid_bars"] = int(sum(int(t.timestamp()) % seconds != 0 for t in dates))
        result["gap_examples"] = [{"after": dates.iloc[i-1].isoformat(), "before": dates.iloc[i].isoformat()}
                                  for i in range(1, len(dates)) if differences.iloc[i] > seconds][:10]
    end = dates.iloc[-1] + pd.Timedelta(seconds, unit="s") if crypto and seconds else None
    result["latest_lifecycle"] = {
        "state": "forming" if crypto and end is not None and dates.iloc[-1] <= current < end else "closure_unverified",
        "scheduled_end_utc": end.isoformat() if crypto and end is not None else None,
        "elapsed_boundary": bool(current >= end) if crypto and end is not None else None,
        "provider_reconciled": False, "historical_interpretation_excludes_final_bar": True,
        "note": "Elapsed UTC bucket boundaries do not prove final provider prices; final supplied bar remains excluded."}
    if result["future_bars"] or result.get("missing_slots") or result.get("off_grid_bars"):
        result["status"] = "review_required"
    result["forecast_status"] = "not_deployed"
    result["recognition_accuracy_status"] = "independent_labels_required"
    return result


class RevisionTracker:
    """Bounded source-change diagnostics, not an incremental recognition claim."""
    def __init__(self):
        self._scopes = OrderedDict()
        self._lock = RLock()

    def observe(self, frame, symbol, interval):
        rows = {str(row.Date): tuple(float(getattr(row, k)) for k in ("Open", "High", "Low", "Close", "Volume"))
                for row in frame.tail(5000).itertuples()}
        key = (symbol, interval)
        with self._lock:
            previous = self._scopes.get(key)
            changed = [] if previous is None else [t for t in rows.keys() & previous.keys() if rows[t] != previous[t]]
            historical = [t for t in changed if t != max(previous)] if previous else []
            result = {"state": "initial" if previous is None else "new_bar" if max(rows) > max(previous) else
                       "source_regressed" if max(rows) < max(previous) else "bar_revision" if changed else "unchanged",
                      "revised_bars": len(changed), "historical_revisions": len(historical),
                      "requires_historical_replay": bool(historical), "incremental_recognition": False}
            self._scopes[key] = rows
            self._scopes.move_to_end(key)
            while len(self._scopes) > 8:
                self._scopes.popitem(last=False)
            return result


class ShadowJournal:
    """One immutable server-received interpretation per scope/evidence identity.

    These are prospective observations, NOT forecast probabilities or trades.
    Scoring must preserve this receipt time and use only later outcomes.
    """
    def __init__(self, path):
        self.path = Path(path)

    def record(self, snapshot):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        key = f"{snapshot['symbol']}:{snapshot['interval']}:{snapshot['snapshot_id']}"
        with sqlite3.connect(self.path, timeout=5) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, received_at TEXT NOT NULL, sha256 TEXT NOT NULL, evidence TEXT NOT NULL)")
            connection.execute("INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?)",
                               (key, datetime.now(timezone.utc).isoformat(), digest, payload))
        return {"id": key, "status": "recorded", "kind": "interpretation_only", "forecast": False}


def readiness():
    return {"schema_version": 1, "release": "local_research", "forecast_promoted": False,
            "gates": {"independent_recognition_labels": "required", "nse_calendar_and_corporate_actions": "required",
                      "calibrated_untouched_forecast": "required", "prospective_validation": "collecting_interpretations_only",
                      "realistic_execution_and_entitlement": "required", "public_auth_and_security_review": "required"},
            "bitcoin_policy": "24/7 infrastructure testing only; never evidence of NSE predictive accuracy",
            "news_contract": {"status": "separate_reader_contract_enabled_no_forecast_fusion", "required_fields": ["entity_id", "source_url", "published_at_utc",
                "first_seen_at_utc", "content_sha256", "entity_sentiment", "model_version"],
                "fusion_policy": "Separate technical/news baselines; fuse only with point-in-time availability and held-out evaluation."}}
