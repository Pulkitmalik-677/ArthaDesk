"""Tests for the Upstox qualification checks.

All candles, calendars, corporate actions and tokens here are SYNTHETIC TEST FIXTURES. No test
contacts Upstox: requests.get is replaced by a recorder, and the tokens are placeholders.
They are not evidence about any feed, account or instrument.
"""
import importlib.util
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pattern_intelligence import upstox_qualification as uq
from pattern_intelligence.upstox_qualification import NOT_RUN_NO_CREDENTIALS, QualificationRefusal

FAKE_TOKEN = "TEST-FIXTURE-TOKEN-NOT-REAL"
IST_OFFSET = pd.Timedelta(330, unit="m")


def session_days(first=date(2026, 11, 2), count=6, skip=()):
    days, cursor = [], first
    while len(days) < count:
        if cursor.weekday() < 5 and cursor not in skip:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def intraday(days, seed=0, minutes=15, drop=None):
    rng = np.random.default_rng(seed)
    rows, price = [], 1000.0
    for day in days:
        for k in range(25):
            ist = pd.Timestamp(day) + pd.Timedelta(555 + minutes * k, unit="m")  # 09:15 IST plus whole bars
            o = price
            c = o + rng.normal(0, 1.5)
            h, l = max(o, c) + abs(rng.normal(0, .4)), min(o, c) - abs(rng.normal(0, .4))
            rows.append({"Date": ist - IST_OFFSET, "Open": o, "High": h, "Low": l, "Close": c, "Volume": float(100 + k)})
            price = c
    frame = pd.DataFrame(rows)
    if drop is not None:
        frame = frame.drop(index=drop).reset_index(drop=True)
    return frame


def daily_from(frame):
    data = uq.with_ist(frame)
    out = []
    for session, part in data.groupby("session"):
        out.append({"Date": pd.Timestamp(session) - IST_OFFSET, "Open": part["Open"].iloc[0], "High": part["High"].max(),
                    "Low": part["Low"].min(), "Close": part["Close"].iloc[-1], "Volume": part["Volume"].sum()})
    return pd.DataFrame(out)


def long_daily(n=150, seed=1):
    rng = np.random.default_rng(seed)
    close = 1000 + np.cumsum(rng.normal(0, 8, n))
    open_ = np.concatenate([[1000.0], close[:-1]])
    high, low = np.maximum(open_, close) + rng.uniform(1, 6, n), np.minimum(open_, close) - rng.uniform(1, 6, n)
    dates = [pd.Timestamp("2026-01-01") + pd.Timedelta(i, unit="D") - IST_OFFSET for i in range(n)]
    return pd.DataFrame({"Date": dates, "Open": open_, "High": high, "Low": low, "Close": close, "Volume": 1e6})


# ---------------------------------------------------------------- credentials and guards

@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def refuse(*a, **k):
        calls.append((a, k))
        raise AssertionError("network must not be used")
    monkeypatch.setattr("pattern_intelligence.market_data.requests.get", refuse)
    for key in uq.CREDENTIAL_KEYS:
        monkeypatch.delenv(key, raising=False)
    return calls


def test_no_credentials_means_not_run_with_no_network_call(tmp_path, no_network):
    gate = uq.credential_gate(tmp_path, environ={})
    assert gate == {"run": False, "status": NOT_RUN_NO_CREDENTIALS, "reason": gate["reason"]}
    assert "No network call was made" in gate["reason"] and no_network == []
    report = uq.not_run_report(gate)
    assert report["status"] == "not run: no entitled credentials" and report["network_calls_made"] == 0
    assert report["paid_api_usage_enabled"] is False and report["orders_placed"] is False
    assert FAKE_TOKEN not in json.dumps(report)


def test_token_without_explicit_opt_in_still_does_not_run(tmp_path):
    gate = uq.credential_gate(tmp_path, environ={"UPSTOX_ACCESS_TOKEN": FAKE_TOKEN})
    assert gate["run"] is False and "opted in" in gate["status"]
    ready = uq.credential_gate(tmp_path, environ={"UPSTOX_ACCESS_TOKEN": FAKE_TOKEN, "UPSTOX_QUALIFICATION_OPT_IN": "1"})
    assert ready["run"] is True and ready["token_source"] == "process_env"


def test_env_local_is_read_for_two_keys_only_and_never_exported(tmp_path, monkeypatch):
    for key in uq.CREDENTIAL_KEYS + ("X_BEARER_TOKEN",):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env.local").write_text(f'# comment\nUPSTOX_ACCESS_TOKEN="{FAKE_TOKEN}"\nUPSTOX_QUALIFICATION_OPT_IN=1\n'
                                         "X_BEARER_TOKEN=should-be-ignored\n", encoding="utf-8")
    import os
    gate = uq.credential_gate(tmp_path)
    assert gate["run"] and gate["token"] == FAKE_TOKEN and gate["token_source"] == ".env.local"
    assert "UPSTOX_ACCESS_TOKEN" not in os.environ and "X_BEARER_TOKEN" not in os.environ  # nothing exported into the live app
    assert uq.read_local_credentials(tmp_path, environ={"UPSTOX_ACCESS_TOKEN": "process-wins"})["token"] == "process-wins"


def test_app_local_config_loader_does_not_gain_upstox_keys():
    from pattern_intelligence.local_config import LOCAL_KEYS
    assert not {k for k in LOCAL_KEYS if "UPSTOX" in k}, "the live-app loader must not pick up the broker token"


class FakeResponse:
    status_code = 200

    def json(self):
        return {"status": "success", "data": []}


def test_guard_allows_only_read_only_allowlisted_endpoints_and_stops_at_the_budget(monkeypatch):
    seen = []
    monkeypatch.setattr("pattern_intelligence.market_data.requests.get",
                        lambda url, **k: seen.append(url) or FakeResponse())
    client = uq.GuardedClient(FAKE_TOKEN, max_requests=2)
    adapter = client._adapter
    for path in ("/v2/order/place", "/v2/portfolio/long-term-positions", "/v3/feed/market-data-feed/authorize", "/v2/user/profile"):
        with pytest.raises(QualificationRefusal, match="allowlist"):
            adapter._get(path)
    assert seen == [] and client.requests_made == 0
    adapter._get("/v2/instruments/search", {"query": "X"})
    adapter._get("/v3/historical-candle/KEY/days/1/2026-11-01/2026-10-01")
    assert client.requests_made == 2 and all(u.startswith("https://api.upstox.com/") for u in seen)
    with pytest.raises(QualificationRefusal, match="budget"):
        adapter._get("/v3/historical-candle/KEY/days/1/2026-11-01/2026-10-01")
    assert len(seen) == 2


# ---------------------------------------------------------------- calendar

CAL = {"reviewed_by": "Owner", "holidays": ["2026-11-04"]}  # fixture holiday, not a real exchange date


def test_calendar_passes_when_sessions_match_the_reviewed_calendar():
    days = session_days(skip={date(2026, 11, 4)})
    frame = intraday(days)
    result = uq.check_calendar(daily_from(frame), frame, 15, CAL)
    assert result["status"] == "pass" and result["missing_sessions"] == [] and result["short_sessions"] == []


def test_calendar_flags_missing_unexpected_short_sessions_and_duplicates():
    days = session_days(skip={date(2026, 11, 4), date(2026, 11, 5)})  # source lacks Nov 5, which the calendar says was open
    frame = intraday(days)
    result = uq.check_calendar(daily_from(frame), frame, 15, CAL)
    assert result["status"] == "fail" and result["missing_sessions"] == ["2026-11-05"]
    trade_on_holiday = intraday(session_days(count=6))  # includes the listed holiday Nov 4
    assert uq.check_calendar(daily_from(trade_on_holiday), trade_on_holiday, 15, CAL)["unexpected_sessions"] == ["2026-11-04"]
    days = session_days(skip={date(2026, 11, 4)})
    cut = intraday(days, drop=[30, 31, 32])  # three 15m bars missing inside the second session
    short = uq.check_calendar(daily_from(intraday(days)), cut, 15, CAL)
    assert short["status"] == "fail" and short["short_sessions"] == [{"session": days[1].isoformat(), "bars": 22, "expected": 25}]
    duplicated = pd.concat([intraday(days), intraday(days).iloc[[3]]], ignore_index=True)
    assert uq.check_calendar(daily_from(intraday(days)), duplicated, 15, CAL)["duplicate_timestamps"] == 1


def test_calendar_is_blocked_without_a_reviewed_calendar_and_makes_no_verdict():
    frame = intraday(session_days())
    blocked = uq.check_calendar(daily_from(frame), frame, 15, None)
    assert blocked["status"] == "blocked" and len(blocked["observed_session_dates"]) == 6
    assert uq.check_calendar(daily_from(frame), frame, 15, {"reviewed_by": None, "holidays": []})["status"] == "blocked"


def test_special_session_hours_are_honoured():
    days = session_days(count=3)
    frame = intraday(days)
    special_day = days[1]
    shortened = frame[~((uq.with_ist(frame)["session"] == special_day) & (uq.with_ist(frame)["slot"] >= datetime(2026, 1, 1, 12, 0).time()))]
    cal = {"reviewed_by": "Owner", "holidays": ["2026-11-07"],
           "special_sessions": [{"date": special_day.isoformat(), "open": "09:15:00", "close": "12:00:00"}]}
    result = uq.check_calendar(daily_from(frame), shortened.reset_index(drop=True), 15, cal)
    assert result["short_sessions"] == [] and result["oversized_sessions"] == []


# ---------------------------------------------------------------- reconciliation

def test_reconciliation_passes_and_detects_mismatches_and_excludes_the_forming_session():
    frame = intraday(session_days())
    daily = daily_from(frame)
    ok = uq.check_reconciliation(frame, daily, 15)
    assert ok["status"] == "pass" and ok["sessions_compared"] == 5  # the newest of 6 sessions is excluded
    assert ok["latest_session_excluded"] == session_days()[-1].isoformat()
    bad = daily.copy()
    bad.loc[1, "Close"] *= 1.01
    bad.loc[2, "Volume"] *= 2
    result = uq.check_reconciliation(frame, bad, 15)
    assert result["status"] == "fail" and result["mismatched_sessions"] == 2
    assert uq.check_reconciliation(frame.iloc[:20], daily.iloc[:0], 15)["status"] == "blocked"


# ---------------------------------------------------------------- reconnect and closure

def test_recovery_reports_late_fills_revisions_and_vanished_bars():
    first = intraday(session_days(count=2))
    t1 = datetime(2026, 11, 3, 6, 0, tzinfo=timezone.utc)  # 11:30 IST, mid second session
    second = first.copy()
    second.loc[10, "Close"] += 0.5  # revision of an old bar
    gap = first.drop(index=[20]).reset_index(drop=True)
    refilled = uq.check_recovery(gap, first, 15, t1, t1 + timedelta(minutes=30))
    assert refilled["late_filled_gap_bars"] == 1 and refilled["status"] == "pass"
    revised = uq.check_recovery(first, second, 15, t1, t1 + timedelta(minutes=30))
    assert revised["revised_bars"] == 1 and revised["vanished_bars"] == 0
    vanished = uq.check_recovery(first, first.drop(index=[5]).reset_index(drop=True), 15, t1, t1 + timedelta(minutes=30))
    assert vanished["status"] == "fail" and vanished["vanished_bars"] == 1


def test_closure_reading_distinguishes_stable_revised_and_unobserved():
    first = intraday(session_days(count=1))
    pulled = (first["Date"].iloc[12] + pd.Timedelta(5, unit="m")).tz_localize("UTC")  # bar 12 is still forming
    later = pulled + timedelta(minutes=40)
    stable = uq.check_recovery(first, first.copy(), 15, pulled, later)
    assert stable["forming_at_first_pull"] >= 1 and stable["closed_by_second_pull"] >= 1 and stable["revised_after_close"] == 0
    assert "unchanged after closing" in stable["closure_reading"]
    changed = first.copy()
    changed.loc[12, "High"] += 1.0
    revised = uq.check_recovery(first, changed, 15, pulled, later)
    assert revised["revised_after_close"] == 1 and "unreconciled" in revised["closure_reading"]
    immediate = uq.check_recovery(first, first.copy(), 15, pulled, pulled)
    assert immediate["closed_by_second_pull"] == 0 and "longer delay" in immediate["closure_reading"]


# ---------------------------------------------------------------- corporate actions

def test_corporate_actions_detect_an_unadjusted_split_and_accept_an_adjusted_series():
    daily = long_daily()
    daily.loc[100:, ["Open", "High", "Low", "Close"]] *= 0.5  # synthetic unadjusted 1:2 split from row 100
    ex = uq.with_ist(daily)["session"].iloc[100].isoformat()
    action = [{"symbol": "TEST.NS", "ex_date": ex, "kind": "split", "ratio": 2}]
    bad = uq.check_corporate_actions("TEST.NS", daily, action)
    assert bad["status"] == "fail" and bad["results"][0]["classification"] == "series_unadjusted_gap_visible"
    adjusted = uq.check_corporate_actions("TEST.NS", long_daily(), action)
    assert adjusted["status"] == "pass" and adjusted["results"][0]["classification"] == "series_adjusted_or_no_visible_gap"


def test_corporate_actions_blocked_without_a_reviewed_file_and_dividends_not_classified():
    daily = long_daily()
    daily.loc[60:, ["Open", "High", "Low", "Close"]] *= 0.4
    blocked = uq.check_corporate_actions("TEST.NS", daily, None)
    assert blocked["status"] == "blocked" and len(blocked["unreviewed_jump_candidates"]) == 1
    ex = uq.with_ist(long_daily())["session"].iloc[50].isoformat()
    dividend = uq.check_corporate_actions("TEST.NS", long_daily(), [{"symbol": "TEST.NS", "ex_date": ex, "kind": "dividend"}])
    assert dividend["results"][0]["classification"] == "not_classifiable_from_daily_gap"
    missing = uq.check_corporate_actions("TEST.NS", long_daily(), [{"symbol": "TEST.NS", "ex_date": "2030-01-01", "kind": "split", "ratio": 2}])
    assert missing["status"] == "fail" and missing["results"][0]["classification"] == "ex_date_not_in_data"


# ---------------------------------------------------------------- indicator parity

def test_independent_indicator_implementation_agrees_on_identical_bars():
    result = uq.check_indicator_parity(long_daily())
    assert result["status"] == "pass" and result["supertrend_direction_mismatches"] == 0
    assert all(f["max_abs_difference"] < 1e-6 for f in result["fields"].values())
    assert result["settings"] == {"supertrend": [20, 2], "macd": [12, 26, 9]}
    assert "not parity with a vendor chart" in result["note"]


def test_parity_check_detects_a_divergent_implementation(monkeypatch):
    real = uq.app_indicators

    def skewed(frame, *a, **k):
        out = real(frame, *a, **k)
        out.loc[100, "macd"] += 0.5
        return out
    monkeypatch.setattr(uq, "app_indicators", skewed)
    assert uq.check_indicator_parity(long_daily())["status"] == "fail"
    monkeypatch.setattr(uq, "app_indicators", real)

    def flipped(frame, *a, **k):
        out = real(frame, *a, **k)
        out.loc[90, "st_direction"] = -out.loc[90, "st_direction"]
        return out
    monkeypatch.setattr(uq, "app_indicators", flipped)
    assert uq.check_indicator_parity(long_daily())["supertrend_direction_mismatches"] == 1
    assert uq.check_indicator_parity(long_daily(30))["status"] == "blocked"


# ---------------------------------------------------------------- runner

class FakeClient:
    """Synthetic client standing in for GuardedClient. Returns fixture candles."""

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail
        self.days = session_days(skip={date(2026, 11, 4)}, count=8)
        self.frame = intraday(self.days)

    def fetch(self, symbol, days, interval):
        self.calls.append((symbol, interval))
        if self.fail:
            raise ConnectionError("https://secret.example/?token=abc")
        return daily_from(self.frame) if interval == "1d" else self.frame.copy()


def test_runner_reports_incomplete_when_reviewed_inputs_are_missing():
    client = FakeClient()
    report = uq.run_qualification(client, ["TEST.NS"], "15m", 20, None, None)
    assert report["status"] == "incomplete_inputs_missing"
    entry = report["symbols"]["TEST.NS"]
    assert entry["calendar"]["status"] == "blocked" and entry["corporate_actions"]["status"] == "blocked"
    assert entry["reconciliation"]["status"] == "pass" and entry["recovery"]["status"] == "pass"
    assert report["paid_api_usage_enabled"] is False and report["orders_placed"] is False
    assert "forecasting skill" in report["verdict"]


def test_runner_all_pass_with_reviewed_inputs_and_enough_history(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(uq, "check_indicator_parity", lambda frame: {"status": "pass"})  # daily fixture here is only 8 bars
    report = uq.run_qualification(client, ["TEST.NS"], "15m", 20, CAL, [])
    assert report["status"] == "complete_all_pass"


def test_runner_failure_is_reported_as_failure_and_provider_errors_leak_no_text():
    client = FakeClient()
    client.frame = client.frame.drop(index=[40]).reset_index(drop=True)
    failing = uq.run_qualification(client, ["TEST.NS"], "15m", 20, CAL, [])
    assert failing["status"] == "complete_with_failures"
    broken = uq.run_qualification(FakeClient(fail=True), ["TEST.NS"], "15m", 20, CAL, [])
    assert broken["symbols"]["TEST.NS"] == {"status": "blocked", "reason": "data retrieval failed: ConnectionError"}
    assert "secret.example" not in json.dumps(broken)


def test_runner_propagates_guard_refusals():
    class Greedy(FakeClient):
        def fetch(self, *a):
            raise QualificationRefusal("Request budget of 1 exhausted")
    with pytest.raises(QualificationRefusal):
        uq.run_qualification(Greedy(), ["TEST.NS"], "15m", 20, None, None)


# ---------------------------------------------------------------- command line

def load_cli():
    script = Path(__file__).resolve().parents[1] / "scripts" / "qualify_upstox.py"
    spec = importlib.util.spec_from_file_location("qualify_upstox_cli", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_skips_cleanly_without_credentials_and_never_builds_a_client(tmp_path, monkeypatch, capsys, no_network):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)

    def forbidden(*a, **k):
        raise AssertionError("no client may be built without credentials")
    monkeypatch.setattr(cli, "GuardedClient", forbidden)
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "not run: no entitled credentials" in out
    record = json.loads(next((tmp_path / "artifacts" / "upstox_qualification").glob("*/result.json")).read_text())
    assert record["status"] == NOT_RUN_NO_CREDENTIALS and record["network_calls_made"] == 0
    assert no_network == []


def test_cli_with_credentials_uses_the_guarded_client_and_records_no_token(tmp_path, monkeypatch, capsys, no_network):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("UPSTOX_QUALIFICATION_OPT_IN", "1")
    built = {}

    class StubClient(FakeClient):
        requests_made = 7

        def __init__(self, token, max_requests):
            super().__init__()
            built.update(token=token, max_requests=max_requests)
    monkeypatch.setattr(cli, "GuardedClient", StubClient)
    assert cli.main(["--symbols", "TEST.NS", "--max-requests", "9"]) == 0  # inputs missing is reported, not a failure
    assert built == {"token": FAKE_TOKEN, "max_requests": 9}
    saved = next((tmp_path / "artifacts" / "upstox_qualification").glob("*/result.json")).read_text()
    assert FAKE_TOKEN not in saved and "incomplete_inputs_missing" in saved
    assert cli.main(["--max-requests", "999"]) == 1
