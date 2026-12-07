import json
from uuid import uuid4

import pandas as pd
import pytest

from pattern_intelligence import market_data as market
from pattern_intelligence.settings import ARTIFACTS_DIR


@pytest.fixture
def cache_dir():
    # Native Windows tempfile mode=0700 is inaccessible in the managed
    # sandbox. Use a unique normal workspace directory like other tests.
    folder = ARTIFACTS_DIR / "backfill_tests" / uuid4().hex
    folder.mkdir(parents=True)
    return folder


def bars(dates):
    return pd.DataFrame({"Date": pd.to_datetime(dates), "Open": 100., "High": 102.,
                         "Low": 99., "Close": 101., "Volume": 1000.})


def test_old_cache_span_cannot_hide_missing_days_after_restart(monkeypatch, cache_dir):
    path = cache_dir / "RELIANCE_1m.csv"
    old = bars(["2026-09-24 03:45", "2026-10-06 03:45"])
    old.to_csv(path, index=False)
    client = market.YahooMarketData()
    monkeypatch.setattr(client, "_cache_path", lambda *args: path)
    monkeypatch.setattr(market, "ensure_project_dirs", lambda: None)
    calls = []
    def download(symbol, period, interval):
        calls.append(period)
        return bars(["2026-10-05 03:45", "2026-10-05 03:48", "2026-10-06 03:45"])
    monkeypatch.setattr(client, "_download", download)
    result = client.fetch_with_metadata("RELIANCE.NS", "5d", "3m")
    assert calls == ["5d"]  # Not the one-day tail that misses 5 October.
    assert pd.Timestamp("2026-10-05 03:45") in set(result.data.Date)
    assert market._backfill_ready(path, "5d", market.INTERVAL_SPECS["3m"])
    assert not market._backfill_ready(path, "7d", market.INTERVAL_SPECS["3m"])
    metadata = json.loads(path.with_suffix(".coverage.json").read_text())
    assert metadata["exchange_coverage_verified"] is False
    # Short returned session coverage does not cause repeated full downloads.
    assert client.fetch_with_metadata("RELIANCE.NS", "5d", "3m").cache_status == "cache_hit"
    assert calls == ["5d"]
    # A complete-window request allows lightweight incremental refresh.
    monkeypatch.setattr(market, "_cache_age_seconds", lambda path: 31)
    client.fetch_with_metadata("RELIANCE.NS", "5d", "3m")
    assert calls == ["5d", "1d"]
    monkeypatch.setattr(market.time, "time", lambda: metadata["full_request_at_unix"] + 86401)
    client.fetch_with_metadata("RELIANCE.NS", "5d", "3m")
    assert calls[-1] == "5d"  # Re-backfill after the overlap expires.


def test_bad_metadata_and_wrong_timeframe_do_not_certify_backfill(cache_dir):
    path = cache_dir / "TEST_1m.csv"
    metadata_path = path.with_suffix(".coverage.json")
    metadata_path.write_text("not JSON")
    assert not market._backfill_ready(path, "5d", market.INTERVAL_SPECS["3m"])
    market._save_backfill_metadata(path, "max", market.INTERVAL_SPECS["1d"])
    assert market._backfill_ready(path, "10y", market.INTERVAL_SPECS["1d"])
    assert not market._backfill_ready(path, "5d", market.INTERVAL_SPECS["3m"])


def test_atomic_cache_save_does_not_publish_partial_file(monkeypatch, cache_dir):
    path = cache_dir / "TEST.csv"
    before = bars(["2026-10-05", "2026-10-06"])
    before.to_csv(path, index=False)
    prior_text = path.read_text()
    after = bars(["2026-10-06", "2026-10-07"])
    original = pd.DataFrame.to_csv
    def inspect_write(data, destination, *args, **kwargs):
        assert path.read_text() == prior_text
        return original(data, destination, *args, **kwargs)
    monkeypatch.setattr(pd.DataFrame, "to_csv", inspect_write)
    market._save_cache(after, path)
    assert pd.read_csv(path).Date.tolist() == ["2026-10-06", "2026-10-07"]
    assert not list(cache_dir.glob("*.tmp"))
