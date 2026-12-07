from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import json

import pytest

from pattern_intelligence.feed_health import feed_health, source_problem

NOW = datetime(2026, 10, 6, 6, 25, tzinfo=timezone.utc)  # 11:55 IST


def test_recent_forming_bar_is_not_a_completed_candle_or_tick_claim():
    row = feed_health("RELIANCE.NS", "15m", "2026-10-06 06:15", "refreshed", NOW)
    assert row["status"] == "recent_bar" and row["source_bar_age_seconds"] == 600
    assert row["regular_session_clock_window"]
    assert not any(row[key] for key in ["quote_latency_verified", "bar_completion_verified", "exchange_calendar_verified"])
    assert not source_problem(row)


@pytest.mark.parametrize("symbol", ["^NSEI", "^NSEBANK", "HDFCBANK.NS", "ICICIBANK.NS"])
def test_old_source_is_not_live_just_because_it_was_refetched(symbol):
    row = feed_health(symbol, "15m", "2026-10-05T09:45:00Z", "refreshed", NOW)
    assert row["status"] == "behind_session_clock" and source_problem(row)
    assert "holidays" in row["note"]  # Clock heuristic, not proof of an outage.


@pytest.mark.parametrize("when", ["2026-10-06T02:00:00Z", "2026-10-06T10:01:00Z", "2026-10-10T06:25:00Z"])
def test_outside_regular_clock_does_not_make_false_staleness_failure(when):
    row = feed_health("^NSEI", "15m", "2026-10-05T09:45:00Z", "cache_hit", datetime.fromisoformat(when))
    assert row["status"] == "outside_regular_clock" and not source_problem(row)


@pytest.mark.parametrize("interval", ["1wk", "1mo", "1y"])
def test_weekly_and_longer_bars_do_not_get_intraday_staleness_verdicts(interval):
    row = feed_health("RELIANCE.NS", interval, "2026-10-01", "cache_hit", NOW)
    assert row["status"] == "not_assessed" and not source_problem(row)


def test_daily_old_date_does_not_represent_todays_market_movement():
    now = datetime(2026, 11, 2, 8, 42, tzinfo=timezone.utc)  # Monday 14:12 IST
    row = feed_health("RELIANCE.NS", "1d", "2026-10-30T00:00:00Z", "refreshed", now)
    assert row["status"] == "behind_session_clock" and source_problem(row)
    assert row["regular_clock_local_date"] == "2026-11-02"
    assert row["source_bar_local_date"] == "2026-10-30"
    assert "holidays" in row["note"]
    assert not row["exchange_calendar_verified"]


@pytest.mark.parametrize("stamp", ["2026-11-02", "2026-11-01T18:30:00Z", "2026-11-02T00:00:00+05:30"])
def test_daily_date_is_source_timezone_aware_without_claiming_quote_freshness(stamp):
    row = feed_health("^NSEI", "1d", stamp, "refreshed", datetime(2026, 11, 2, 8, 42, tzinfo=timezone.utc))
    assert row["status"] == "current_session_bar" and not source_problem(row)
    assert row["source_bar_local_date"] == "2026-11-02"
    assert not row["quote_latency_verified"] and not row["bar_completion_verified"]


@pytest.mark.parametrize("interval", ["3m", "15m", "1d"])
def test_opening_grace_does_not_call_previous_session_data_live_or_failed(interval):
    stamp = "2026-10-30T09:45:00Z"
    grace = feed_health("^NSEBANK", interval, stamp, "refreshed", datetime(2026, 11, 2, 3, 46, tzinfo=timezone.utc))
    stale = feed_health("^NSEBANK", interval, stamp, "refreshed", datetime(2026, 11, 2, 3, 47, tzinfo=timezone.utc))
    assert grace["status"] == "awaiting_session_bar" and not source_problem(grace)
    assert stale["status"] == "behind_session_clock" and source_problem(stale)


@pytest.mark.parametrize("stamp", [None, "", "NaT", "not-a-timestamp", float("nan")])
def test_missing_source_timestamp_is_safe_json_and_not_recent(stamp):
    row = feed_health("RELIANCE.NS", "15m", stamp, "refreshed", NOW)
    assert row["status"] == "invalid_source_timestamp" and source_problem(row)
    assert row["latest_bar_utc"] is None and row["source_bar_age_seconds"] is None
    assert row["source_bar_local_date"] is None
    json.dumps(row, allow_nan=False)


def test_failed_refresh_takes_priority_even_when_source_timestamp_is_invalid():
    row = feed_health("RELIANCE.NS", "1d", None, "stale_cache_fallback", NOW)
    assert row["status"] == "refresh_failed" and source_problem(row)


def test_daily_weekend_is_not_called_a_provider_outage():
    row = feed_health("RELIANCE.NS", "1d", "2026-10-30", "cache_hit", datetime(2026, 11, 1, 8, 42, tzinfo=timezone.utc))
    assert row["status"] == "outside_regular_clock" and not source_problem(row)


def test_future_source_and_failed_refresh_are_not_recent_data():
    assert source_problem(feed_health("^NSEI", "15m", "2026-10-06T07:00:00Z", "refreshed", NOW))
    assert feed_health("^NSEI", "15m", "2026-10-06T06:15:00Z", "stale_cache_fallback", NOW)["status"] == "refresh_failed"
    assert feed_health("^NSEI", "15m", "2026-10-06T06:15:00Z", "archived_preview", NOW)["status"] == "offline_archive"


def test_timezone_aware_and_naive_utc_inputs_have_same_age():
    a = feed_health("^NSEI", "15m", "2026-10-06T11:45:00+05:30", "refreshed", NOW)
    b = feed_health("^NSEI", "15m", "2026-10-06 06:15", "refreshed", NOW)
    assert a == b


def test_first_two_minutes_and_closed_bar_grace_are_allowed():
    assert feed_health("^NSEI", "15m", "2026-10-06T06:15:00Z", "refreshed", datetime(2026, 10, 6, 6, 31, tzinfo=timezone.utc))["status"] == "recent_bar"
    assert feed_health("^NSEI", "15m", "2026-10-06T06:15:00Z", "refreshed", datetime(2026, 10, 6, 6, 33, tzinfo=timezone.utc))["status"] == "behind_session_clock"


def test_non_nse_symbols_do_not_inherit_nse_session_clock():
    assert feed_health("AAPL", "15m", "2026-10-05T20:00:00Z", "refreshed", NOW)["status"] == "not_assessed"
    assert feed_health("RELIANCE.BO", "15m", "2026-10-05T09:45:00Z", "refreshed", NOW)["status"] == "not_assessed"


def test_probe_compares_real_ohlcv_not_snapshot_or_heartbeat_time():
    script = Path(__file__).resolve().parents[1] / "scripts" / "test_socket_feed.py"
    spec = importlib.util.spec_from_file_location("socket_probe", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candle = {"time": 100, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}
    assert module.update_change(None, candle) == "initial"
    assert module.update_change(candle, dict(candle)) == "unchanged"
    assert module.update_change(candle, {**candle, "volume": 101}) == "bar_revision"
    assert module.update_change(candle, {**candle, "close": 11.5}) == "bar_revision"
    assert module.update_change(candle, {**candle, "time": 101}) == "new_bar"
    assert module.update_change(candle, {**candle, "time": 99}) == "source_regressed"
