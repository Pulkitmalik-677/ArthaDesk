"""Refresh continuity, bounded work and truthful source clocks without live providers."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import os
from threading import Event,Lock
import time
from unittest.mock import Mock

import pandas as pd
import pytest

from pattern_intelligence import market_data as market
from pattern_intelligence.market_board import MarketBoard


def bars(close=101.):
    return pd.DataFrame({'Date':pd.to_datetime(['2026-10-23','2026-10-26']),
                         'Open':100.,'High':112.,'Low':99.,'Close':[100.,close],'Volume':1000.})


@pytest.mark.parametrize('interval',['3m','15m','1d','1wk','1mo','1y'])
def test_open_indian_candles_refresh_even_on_slow_chart_timeframes(interval):
    active=market.refresh_policy('RELIANCE.NS',interval,datetime(2026,10,26,5,tzinfo=timezone.utc))
    outside=market.refresh_policy('RELIANCE.NS',interval,datetime(2026,10,26,15,tzinfo=timezone.utc))
    assert active['effective_ttl_seconds']==20 and active['regular_session_clock_window']
    assert outside['effective_ttl_seconds']==market.INTERVAL_SPECS[interval]['ttl_seconds']
    assert active['exchange_calendar_verified'] is False


def cached_client(tmp_path,monkeypatch):
    path=tmp_path/'source.csv';bars().to_csv(path,index=False)
    old=time.time()-21;os.utime(path,(old,old))
    client=market.YahooMarketData()
    monkeypatch.setattr(client,'_cache_path',lambda *args:path)
    monkeypatch.setattr(client,'_legacy_cache_path',lambda *args:tmp_path/'absent.csv')
    monkeypatch.setattr(market,'ensure_project_dirs',lambda:None)
    monkeypatch.setattr(market,'_backfill_ready',lambda *args:True)
    monkeypatch.setattr(market,'_has_requested_coverage',lambda *args:True)
    monkeypatch.setattr(market,'refresh_policy',lambda *args:{'effective_ttl_seconds':20,
        'regular_session_clock_window':False,'exchange_calendar_verified':False})
    return client,path


def test_simultaneous_chart_and_quote_checks_share_one_upstream_refresh(tmp_path,monkeypatch):
    client,path=cached_client(tmp_path,monkeypatch)
    entered=Event();release=Event();calls=[]
    def download(*args):
        calls.append(args);entered.set()
        assert release.wait(3),'test must release the fake provider'
        return bars(110.)
    monkeypatch.setattr(client,'_download',download)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first=workers.submit(client.fetch_with_metadata,'INFY.NS','1mo','1d')
        try:
            assert entered.wait(2)
            second=workers.submit(client.fetch_with_metadata,'INFY.NS','1mo','1d')
        finally:release.set()
        result1=first.result(timeout=3);result2=second.result(timeout=3)
    assert len(calls)==1
    assert {result1.cache_status,result2.cache_status}=={'refreshed','cache_hit'}
    assert result1.data.Close.iloc[-1]==result2.data.Close.iloc[-1]==110.
    assert pd.read_csv(path).Close.iloc[-1]==110.


def test_cache_from_before_session_open_is_not_reused_as_current_session_data(tmp_path,monkeypatch):
    client,path=cached_client(tmp_path,monkeypatch)
    now=time.time();os.utime(path,(now-.5,now-.5))
    opening=datetime.fromtimestamp(now-.25,timezone.utc).isoformat()
    monkeypatch.setattr(market,'refresh_policy',lambda *args:{'effective_ttl_seconds':20,
        'regular_session_clock_window':True,'session_open_utc':opening,'exchange_calendar_verified':False})
    download=Mock(return_value=bars(110.));monkeypatch.setattr(client,'_download',download)
    assert client.fetch_with_metadata('INFY.NS','1mo','1d').cache_status=='refreshed'
    assert client.fetch_with_metadata('INFY.NS','1mo','1d').cache_status=='cache_hit'
    assert download.call_count==1


def test_provider_outage_backoff_keeps_original_observation_and_recovers(tmp_path,monkeypatch):
    client,path=cached_client(tmp_path,monkeypatch)
    clock=[1000.];calls=[];failing=[True]
    monkeypatch.setattr(market.time,'monotonic',lambda:clock[0])
    def download(*args):
        calls.append(args)
        if failing[0]:raise RuntimeError('fixture upstream unavailable')
        return bars(110.)
    monkeypatch.setattr(client,'_download',download)
    first=client.fetch_with_metadata('INFY.NS','1mo','1d')
    repeat=client.fetch_with_metadata('INFY.NS','1mo','1d')
    assert len(calls)==1 and repeat.refresh_retry_in_seconds==30
    assert repeat.provider_observed_at_utc==first.provider_observed_at_utc
    assert repeat.provider_attempted_at_utc==first.provider_attempted_at_utc
    clock[0]+=31
    second=client.fetch_with_metadata('INFY.NS','1mo','1d')
    assert len(calls)==2 and second.refresh_retry_in_seconds==60
    assert second.provider_observed_at_utc==first.provider_observed_at_utc
    clock[0]+=61;failing[0]=False
    recovered=client.fetch_with_metadata('INFY.NS','1mo','1d')
    assert len(calls)==3 and recovered.cache_status=='refreshed'
    assert recovered.refresh_retry_in_seconds is None and recovered.data.Close.iloc[-1]==110.
    assert os.path.abspath(path) not in market._REFRESH_FAILURES


def quote_result(close=101.):
    return market.MarketDataResult(bars(close),'1d','1d','refreshed','fixture',0,
        provider_name='Fixture',provider_observed_at_utc='2026-10-26T05:00:00+00:00')


def test_pending_board_quote_does_not_block_or_duplicate_provider_jobs(monkeypatch):
    entered=Event();release=Event();client=Mock()
    clock=[100.]
    monkeypatch.setattr('pattern_intelligence.market_board.time.monotonic',lambda:clock[0])
    def fetch(*args,**kwargs):
        entered.set();assert release.wait(3)
        return quote_result()
    client.fetch_with_metadata.side_effect=fetch
    board=MarketBoard(lambda:client,wait_seconds=0)
    try:
        pending=board.quotes('INFY.NS')['quotes'][0]
        assert entered.wait(2)
        again=board.quotes('INFY.NS')['quotes'][0]
        assert pending['price'] is None and pending['status']=='refresh_pending'
        assert again['refresh_pending'] and client.fetch_with_metadata.call_count==1
        # Even a slow initial fetch starts cache age at completion, not dispatch.
        clock[0]=160.;release.set();board._pending['INFY.NS'].result(timeout=3)
        resolved=board.quotes('INFY.NS')['quotes'][0]
        assert resolved['price']==101. and not resolved['refresh_pending']
        assert resolved['observation_state']=='first_observation'
        reused=board.quotes('INFY.NS')['quotes'][0]
        assert reused['board_cache_hit'] and reused['provider_observed_at_utc']==resolved['provider_observed_at_utc']
        assert client.fetch_with_metadata.call_count==1
    finally:release.set();board.close()


def test_board_churn_has_at_most_three_workers_and_eight_pending_jobs():
    release=Event();three_running=Event();lock=Lock();counts={'active':0,'max':0,'calls':0}
    client=Mock()
    def fetch(*args,**kwargs):
        with lock:
            counts['active']+=1;counts['calls']+=1
            counts['max']=max(counts['max'],counts['active'])
            if counts['active']==3:three_running.set()
        try:
            assert release.wait(3)
            return quote_result()
        finally:
            with lock:counts['active']-=1
    client.fetch_with_metadata.side_effect=fetch
    board=MarketBoard(lambda:client,wait_seconds=0)
    symbols=[s['symbol'] for s in board.catalog()['instruments'][:16]]
    try:
        board.quotes(','.join(symbols[:8]));assert three_running.wait(2)
        second=board.quotes(','.join(symbols[8:16]))
        board.quotes(','.join(symbols[:8]))
        assert len(board._pending)==8 and counts['calls']==3 and counts['max']==3
        assert all(row['status']=='refresh_pending' for row in second['quotes'])
        release.set()
        for future in list(board._pending.values()):future.result(timeout=3)
    finally:release.set();board.close()


def test_failed_board_refresh_retains_saved_price_and_source_clock():
    client=Mock();client.fetch_with_metadata.side_effect=[quote_result(110.),RuntimeError('private fixture error')]
    board=MarketBoard(lambda:client)
    try:
        original=board.quotes('INFY.NS')['quotes'][0]
        board._cache['INFY.NS']=(time.monotonic()-21,board._cache['INFY.NS'][1])
        stale=board.quotes('INFY.NS')['quotes'][0]
        assert stale['status']=='stale_cache_fallback' and stale['refresh_state']=='stale_saved_data'
        assert stale['price']==original['price']==110.
        assert stale['provider_observed_at_utc']==original['provider_observed_at_utc']
        assert stale['observation_state']=='unchanged' and stale['last_changed_at_utc'] is None
        assert 'private fixture error' not in str(stale)
    finally:board.close()


def test_application_lifespan_closes_board_and_can_restart(monkeypatch):
    from pattern_intelligence import api
    from pattern_intelligence.chart_stream import ChartHub
    board=MarketBoard(lambda:None)
    monkeypatch.setattr(api,'market_board',board)
    monkeypatch.setattr(api,'chart_hub',ChartHub(lambda sub:None))
    monkeypatch.setattr(api.news_service,'refresh',lambda:None)
    async def run():
        async with api.lifespan(api.app):assert api.market_board is board and not board.closed
        assert board.closed
        board.close()  # Shutdown remains idempotent.
        with pytest.raises(RuntimeError):board.quotes('INFY.NS')
        async with api.lifespan(api.app):
            restarted=api.market_board
            assert restarted is not board and not restarted.closed
        assert restarted.closed
    asyncio.run(run())
