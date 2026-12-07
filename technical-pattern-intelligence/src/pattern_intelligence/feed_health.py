"""Source-clock checks, deliberately separate from socket/cache health.

Bar timestamps identify the start of an interval, not the time of its last
trade. Regular NSE hours are a clock heuristic only: holidays, special sessions,
halts and broker quote latency are not verified by this module.
"""
from __future__ import annotations

from datetime import datetime, time, timezone
import math
from zoneinfo import ZoneInfo

import pandas as pd

INTRADAY_SECONDS = {"3m": 180, "5m": 300, "15m": 900, "1h": 3600}
INDIA_TZ = ZoneInfo("Asia/Kolkata")


def feed_health(symbol: str, interval: str, latest_bar, cache_status: str,
                now: datetime | None = None) -> dict:
    current = pd.Timestamp(now or datetime.now(timezone.utc))
    current = current.tz_localize("UTC") if current.tzinfo is None else current.tz_convert("UTC")
    local = current.to_pydatetime().astimezone(INDIA_TZ)
    try:
        # Missing/invalid source time must not become a recent bar, a NaN JSON
        # number, or an exception that hides an otherwise usable saved chart.
        latest = pd.Timestamp(latest_bar)
        if pd.isna(latest):
            raise ValueError("Missing source timestamp")
        latest = latest.tz_localize("UTC") if latest.tzinfo is None else latest.tz_convert("UTC")
        age = (current - latest).total_seconds()
        if not math.isfinite(age):
            raise ValueError("Non-finite source age")
    except (TypeError, ValueError, OverflowError):
        latest, age = None, None
    duration = INTRADAY_SECONDS.get(interval)
    # Scope the NSE clock check to supported NSE equities and indices only.
    is_nse = symbol.upper().endswith(".NS") or symbol.upper() in {"^NSEI", "^NSEBANK"}
    is_bitcoin = symbol.upper() == "BTC-USD"
    clock_window = bool(is_nse and local.weekday() < 5 and time(9, 15) <= local.time() < time(15, 30))
    # These dates describe the supplied bar and a regular weekday clock. They
    # do not count verified exchange sessions or infer holidays from missing data.
    source_local_date = latest.tz_convert(INDIA_TZ).date().isoformat() if latest is not None and is_nse else None
    session_date = local.date().isoformat() if is_nse else None
    previous_date = source_local_date is not None and source_local_date < session_date
    opening_grace = bool(clock_window and previous_date and time(9, 15) <= local.time() < time(9, 17))
    status, note = "not_assessed", "Source age is measured from bar start, not the last trade."
    if cache_status == "archived_preview":
        status, note = "offline_archive", "Saved archive; not a live market feed."
    elif cache_status == "stale_cache_fallback":
        status, note = "refresh_failed", "Provider refresh failed; only saved history is available."
    elif latest is None:
        status, note = "invalid_source_timestamp", "The source bar timestamp is missing or invalid; live freshness cannot be assessed."
    elif age < -120:
        status, note = "future_timestamp", "Source bar starts ahead of the server clock; verify the source and clock."
    elif is_nse and interval == "1d":
        if not clock_window:
            status, note = "outside_regular_clock", "Outside the regular NSE weekday clock window; no live freshness verdict."
        elif opening_grace:
            status, note = "awaiting_session_bar", "The regular NSE clock has just opened; a current-date source bar has not arrived. This is not a live quote."
        elif previous_date:
            status, note = "behind_session_clock", "The latest daily source bar is from an earlier local date. Check holidays, halts or provider delay; today's market movement is not represented."
        else:
            status, note = "current_session_bar", "A daily source bar is dated today in India; its last trade time, quote latency and candle completion remain unverified."
    elif (is_nse or is_bitcoin) and duration:
        if not clock_window and not is_bitcoin:
            status, note = "outside_regular_clock", "Outside the regular NSE weekday clock window; no live freshness verdict."
        elif opening_grace:
            status, note = "awaiting_session_bar", "The regular NSE clock has just opened; a current-date source bar has not arrived. This is not a live quote."
        elif age <= duration + 120:
            status, note = "recent_bar", "Recent intraday bar start; this does not verify quote latency or candle completion."
        else:
            status, note = "behind_session_clock", "Source bar is behind the regular session clock. Check holidays, halts or provider delay; live freshness is not established."
    return {"status": status, "checked_at_utc": current.isoformat(),
            "latest_bar_utc": latest.isoformat() if latest is not None else None,
            "source_bar_age_seconds": round(age, 1) if age is not None else None,
            "interval_seconds": duration, "regular_session_clock_window": clock_window,
            "clock_timezone": "Asia/Kolkata" if is_nse else "UTC" if is_bitcoin else None,
            "regular_clock_local_date": session_date, "source_bar_local_date": source_local_date,
            "exchange_calendar_verified": False, "quote_latency_verified": False,
            "bar_completion_verified": False, "note": note}


def source_problem(health: dict) -> bool:
    """Problems are warnings about delivered data, not proof the exchange is open."""
    return health.get("status") in {"refresh_failed", "future_timestamp", "behind_session_clock", "offline_archive", "invalid_source_timestamp"}
