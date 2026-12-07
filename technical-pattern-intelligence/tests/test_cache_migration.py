from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from pattern_intelligence import market_data as market


@pytest.mark.parametrize('provider_fails', [False, True])
def test_migrating_old_cache_does_not_claim_a_fresh_provider_fetch(monkeypatch, provider_fails):
    legacy = Path('legacy.csv')
    cache = Path('new_cache.csv')
    data = pd.DataFrame({'Date': pd.date_range('2026-09-01', periods=10),
                         'Open': 100., 'High': 102., 'Low': 99., 'Close': 101., 'Volume': 1000.})
    now = 100000.
    cache_mtime = [now]  # A copy would otherwise appear fresh.
    calls = []
    monkeypatch.setattr(market, 'ensure_project_dirs', lambda: None)
    monkeypatch.setattr(market, '_read_cache', lambda path: data.copy())
    monkeypatch.setattr(Path, 'exists', lambda path: path == legacy)
    monkeypatch.setattr(Path, 'mkdir', lambda *args, **kwargs: None)
    monkeypatch.setattr(Path, 'stat', lambda path: SimpleNamespace(
        st_atime=80000., st_mtime=80000. if path == legacy else cache_mtime[0]))
    monkeypatch.setattr(pd.DataFrame, 'to_csv', lambda *args, **kwargs: None)
    monkeypatch.setattr(market, '_save_cache', lambda *args: None)
    monkeypatch.setattr(market, '_save_backfill_metadata', lambda *args: None)
    monkeypatch.setattr(market.time, 'time', lambda: now)

    def set_age(path, times):
        assert path == cache
        cache_mtime[0] = times[1]
        calls.append(('migration_age', times))

    def download(*args):
        calls.append(('download', args))
        if provider_fails:
            raise RuntimeError('Test provider unavailable')
        return data.copy()

    monkeypatch.setattr(market.os, 'utime', set_age)
    client = market.YahooMarketData()
    monkeypatch.setattr(client, '_cache_path', lambda *args: cache)
    monkeypatch.setattr(client, '_legacy_cache_path', lambda *args: legacy)
    monkeypatch.setattr(client, '_download', download)
    result = client.fetch_with_metadata('TEST.NS', '5d', '1d')
    assert calls[0] == ('migration_age', (80000., 80000.))
    assert calls[1][0] == 'download'
    assert result.cache_status == ('stale_cache_fallback' if provider_fails else 'refreshed')
    assert result.cache_age_seconds == (20000 if provider_fails else 0)
