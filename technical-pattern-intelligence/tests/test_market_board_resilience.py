"""A single source worker must not take down unrelated market rows."""
from datetime import datetime, timezone
import time
from unittest.mock import Mock

import pandas as pd

from pattern_intelligence.market_board import MarketBoard
from pattern_intelligence.market_data import MarketDataResult
from pattern_intelligence.feed_health import feed_health


def source_result():
    bars=pd.DataFrame({'Date':pd.to_datetime(['2026-10-29','2026-10-30']),
        'Open':[99.,100.], 'High':[103.,112.], 'Low':[98.,99.],
        'Close':[100.,110.], 'Volume':[1000.,1200.]})
    return MarketDataResult(bars,'1d','1d','refreshed','fixture',0,provider_name='Fixture',
        provider_observed_at_utc='2026-11-02T08:30:00+00:00')


def test_one_failed_worker_does_not_break_other_market_rows(monkeypatch):
    board=MarketBoard(lambda:Mock())
    original=board._run_quote
    monkeypatch.setattr(board,'_quote',lambda symbol:{'symbol':symbol,'price':110.,
        'status':'refreshed','source_at_utc':'2026-10-30','source_fingerprint':'valid'})
    def run(symbol):
        if symbol=='INFY.NS':raise RuntimeError('private worker message')
        return original(symbol)
    monkeypatch.setattr(board,'_run_quote',run)
    try:
        quotes={r['symbol']:r for r in board.quotes('INFY.NS,TCS.NS')['quotes']}
        assert quotes['INFY.NS']['status']=='unavailable'
        assert quotes['TCS.NS']['price']==110.
        assert not board._pending
        assert 'private worker message' not in str(quotes)
    finally:board.close()


def test_worker_failure_preserves_successful_price_and_receipt(monkeypatch):
    client=Mock();client.fetch_with_metadata.return_value=source_result()
    board=MarketBoard(lambda:client)
    try:
        saved=board.quotes('INFY.NS')['quotes'][0]
        board._cache['INFY.NS']=(time.monotonic()-21,board._cache['INFY.NS'][1])
        def fail(symbol):raise OSError('sensitive fixture detail')
        monkeypatch.setattr(board,'_run_quote',fail)
        latest=board.quotes('INFY.NS')['quotes'][0]
        assert latest['price']==saved['price']==110.
        assert latest['status']=='stale_cache_fallback'
        assert latest['provider_observed_at_utc']==saved['provider_observed_at_utc']
        assert latest['feed_health']['status']=='refresh_failed'
        assert not board._pending
    finally:board.close()


def test_cached_board_rechecks_source_date_without_changing_provider_receipt(monkeypatch):
    now=[datetime(2026,11,2,3,46,tzinfo=timezone.utc)]
    monkeypatch.setattr('pattern_intelligence.market_board.feed_health',
        lambda symbol,interval,stamp,status:feed_health(symbol,interval,stamp,status,now[0]))
    client=Mock();client.fetch_with_metadata.return_value=source_result()
    board=MarketBoard(lambda:client)
    try:
        grace=board.quotes('INFY.NS')['quotes'][0]
        now[0]=datetime(2026,11,2,3,48,tzinfo=timezone.utc)
        stale=board.quotes('INFY.NS')['quotes'][0]
        assert grace['feed_health']['status']=='awaiting_session_bar'
        assert stale['feed_health']['status']=='behind_session_clock'
        assert stale['board_cache_hit'] and client.fetch_with_metadata.call_count==1
        assert stale['provider_observed_at_utc']==grace['provider_observed_at_utc']
    finally:board.close()
