import pandas as pd
import pytest
import requests

from pattern_intelligence.bitcoin_feed import BitcoinMarketData
from pattern_intelligence.market_data import MarketDataRouter
from pattern_intelligence.chart_stream import ChartSubscription


def test_bitcoin_router_and_socket_are_explicit_test_scope():
    router=MarketDataRouter("auto")
    assert router._client("BTC-USD") is router.bitcoin
    assert router._client("^NSEI") is not router.bitcoin
    assert ChartSubscription.parse("BTC-USD",{"interval":"3m","period":"1d"}).symbol=="BTC-USD"


@pytest.mark.parametrize("symbol,period,interval",[("ETH-USD","1d","3m"),("BTC-USD","10y","1d"),("BTC-USD","1d","1wk")])
def test_bitcoin_probe_is_bounded(tmp_path,symbol,period,interval):
    with pytest.raises(ValueError): BitcoinMarketData(tmp_path).fetch_with_metadata(symbol,period,interval)


def test_public_schema_pagination_no_credentials_and_raw_archive(tmp_path,monkeypatch):
    calls=[]
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return [[int(pd.Timestamp("2026-01-01T00:00:00Z").timestamp()),99,102,100,101,10],
                    [int(pd.Timestamp("2026-01-01T00:01:00Z").timestamp()),100,103,101,102,12]]
    class Session:
        trust_env=True
        def get(self,url,**kwargs):
            calls.append((url,kwargs)); return Response()
        def close(self):pass
    monkeypatch.setattr("pattern_intelligence.bitcoin_feed.requests.Session",Session)
    client=BitcoinMarketData(tmp_path)
    data=client._download(pd.Timestamp("2026-01-01"),pd.Timestamp("2026-01-01T05:00:00"),60,True)
    assert len(calls)==2 and len(data)==2 and data.Open.iloc[0]==100
    assert list((tmp_path/"responses").glob("*.json"))
    assert all(call[0]=="https://api.exchange.coinbase.com/products/BTC-USD/candles" for call in calls)
    assert "Authorization" not in calls[0][1]["headers"]


def test_partial_resampled_historical_buckets_not_manufactured(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz="UTC").tz_localize(None).floor("3min")
    dates=pd.date_range(now-pd.Timedelta(15,unit="m"),periods=16,freq="min").delete(4)
    frame=pd.DataFrame({"Date":dates,"Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    monkeypatch.setattr(BitcoinMarketData,"_download",lambda *args:frame)
    result=BitcoinMarketData(tmp_path).fetch_with_metadata("BTC-USD","1d","3m",cache=False)
    assert now-pd.Timedelta(12,unit="m") not in set(result.data.Date)
    assert result.provenance["india_validation"] is False


def test_cached_bitcoin_observation_does_not_claim_a_new_provider_receipt(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz="UTC").tz_localize(None).floor("5min")
    frame=pd.DataFrame({"Date":pd.date_range(now-pd.Timedelta(1,unit="d"),now,freq="5min"),
                        "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    calls=[]
    def download(*args):
        calls.append(args)
        return frame.copy()
    monkeypatch.setattr(BitcoinMarketData,"_download",download)
    client=BitcoinMarketData(tmp_path)
    first=client.fetch_with_metadata("BTC-USD","1d","5m")
    second=client.fetch_with_metadata("BTC-USD","1d","5m")
    assert len(calls)==1 and second.cache_status=="cache_hit"
    assert first.provider_attempted_at_utc and second.provider_attempted_at_utc is None
    assert second.provider_observed_at_utc==first.provider_observed_at_utc
    assert second.provenance["receipt_time_utc"]==first.provenance["receipt_time_utc"]
    assert second.provenance["receipt_time_basis"]=="saved_cache_write_time"
    assert second.refresh_policy["effective_ttl_seconds"]==20
    assert second.refresh_policy["market_calendar"]=="24x7_UTC"

    # A failed refresh is a new attempt, never a new successful observation.
    monkeypatch.setattr("pattern_intelligence.bitcoin_feed._cache_age_seconds",lambda path:21)
    def fail(*args):raise requests.RequestException("fixture unavailable")
    monkeypatch.setattr(BitcoinMarketData,"_download",fail)
    failed=client.fetch_with_metadata("BTC-USD","1d","5m")
    assert failed.cache_status=="stale_cache_fallback"
    assert failed.provider_attempted_at_utc
    assert failed.provider_observed_at_utc==first.provider_observed_at_utc
    assert failed.provenance["receipt_time_utc"]==first.provenance["receipt_time_utc"]
    pd.testing.assert_frame_equal(second.data,failed.data)


def test_uncached_bitcoin_response_has_explicit_receipt_not_cache_write(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz="UTC").tz_localize(None).floor("5min")
    frame=pd.DataFrame({"Date":pd.date_range(now-pd.Timedelta(10,unit="m"),now,freq="5min"),
                        "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    monkeypatch.setattr(BitcoinMarketData,"_download",lambda *args:frame)
    result=BitcoinMarketData(tmp_path).fetch_with_metadata("BTC-USD","1d","5m",cache=False)
    assert result.provider_attempted_at_utc and result.provider_observed_at_utc
    assert result.provenance["receipt_time_basis"]=="provider_response_received"
    assert not (tmp_path/"BTC_USD_300s.csv").exists()


def test_shorter_request_preserves_previously_saved_long_history(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz='UTC').tz_localize(None).floor('5min')
    frame=pd.DataFrame({'Date':pd.date_range(now-pd.Timedelta(5,unit='d'),now,freq='5min'),
                        'Open':100.,'High':102.,'Low':99.,'Close':101.,'Volume':10.})
    calls=[]
    def download(self,start,*args):
        calls.append(start);return frame[frame.Date>=start.floor('5min')].copy()
    monkeypatch.setattr(BitcoinMarketData,'_download',download)
    client=BitcoinMarketData(tmp_path)
    long=client.fetch_with_metadata('BTC-USD','5d','5m')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._cache_age_seconds',lambda path:21)
    short=client.fetch_with_metadata('BTC-USD','1d','5m')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._cache_age_seconds',lambda path:0)
    again=client.fetch_with_metadata('BTC-USD','5d','5m')
    assert len(calls)==2 and again.cache_status=='cache_hit'
    assert len(short.data)<len(again.data) and again.data.Date.min()==long.data.Date.min()
    assert calls[1]>frame.Date.min()+pd.Timedelta(4,unit='d'),'only the recent tail is refreshed'


def test_failure_cooldown_shared_across_clients_and_success_clears_it(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz='UTC').tz_localize(None).floor('5min')
    frame=pd.DataFrame({'Date':pd.date_range(now-pd.Timedelta(1,unit='d'),now,freq='5min'),
                       'Open':100.,'High':102.,'Low':99.,'Close':101.,'Volume':10.})
    clock=[100.];calls=[]
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed.time.monotonic',lambda:clock[0])
    monkeypatch.setattr(BitcoinMarketData,'_download',lambda *args:frame.copy())
    first=BitcoinMarketData(tmp_path).fetch_with_metadata('BTC-USD','1d','5m')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._cache_age_seconds',lambda path:21)
    def fail(*args):calls.append(1);raise requests.RequestException('fixture')
    monkeypatch.setattr(BitcoinMarketData,'_download',fail)
    failed=BitcoinMarketData(tmp_path).fetch_with_metadata('BTC-USD','1d','5m')
    repeated=BitcoinMarketData(tmp_path).fetch_with_metadata('BTC-USD','1d','5m')
    assert len(calls)==1 and failed.refresh_retry_in_seconds==repeated.refresh_retry_in_seconds==30
    assert repeated.cache_status=='stale_cache_fallback'
    assert repeated.provider_observed_at_utc==first.provider_observed_at_utc
    clock[0]+=31
    monkeypatch.setattr(BitcoinMarketData,'_download',lambda *args:frame.copy())
    recovered=BitcoinMarketData(tmp_path).fetch_with_metadata('BTC-USD','1d','5m')
    assert recovered.cache_status=='refreshed' and recovered.refresh_retry_in_seconds is None


def test_older_provider_tail_cannot_be_reported_as_fresh(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz='UTC').tz_localize(None).floor('5min')
    frame=pd.DataFrame({'Date':pd.date_range(now-pd.Timedelta(1,unit='d'),now,freq='5min'),
                       'Open':100.,'High':102.,'Low':99.,'Close':101.,'Volume':10.})
    monkeypatch.setattr(BitcoinMarketData,'_download',lambda *args:frame.copy())
    client=BitcoinMarketData(tmp_path);first=client.fetch_with_metadata('BTC-USD','1d','5m')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._cache_age_seconds',lambda path:21)
    monkeypatch.setattr(BitcoinMarketData,'_download',lambda *args:frame.iloc[:-1].copy())
    stale=client.fetch_with_metadata('BTC-USD','1d','5m')
    assert stale.cache_status=='stale_cache_fallback' and stale.refresh_retry_in_seconds==30
    assert stale.provider_observed_at_utc==first.provider_observed_at_utc
    assert stale.data.Date.max()==first.data.Date.max()


@pytest.mark.parametrize('bad',[float('inf'),float('nan')])
def test_nonfinite_provider_values_rejected_before_timestamp_conversion(tmp_path,monkeypatch,bad):
    class Response:
        status_code=200
        def raise_for_status(self):pass
        def json(self):return [[bad,99,102,100,101,10]]
    class Session:
        def get(self,*args,**kwargs):return Response()
        def close(self):pass
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed.requests.Session',Session)
    with pytest.raises(ValueError,match='non-finite'):
        BitcoinMarketData(tmp_path)._download(pd.Timestamp('2026-01-01'),pd.Timestamp('2026-01-01T00:05'),60,False)


def test_cache_write_failure_preserves_last_successful_observation(tmp_path,monkeypatch):
    now=pd.Timestamp.now(tz='UTC').tz_localize(None).floor('5min')
    frame=pd.DataFrame({'Date':pd.date_range(now-pd.Timedelta(1,unit='d'),now,freq='5min'),
                       'Open':100.,'High':102.,'Low':99.,'Close':101.,'Volume':10.})
    monkeypatch.setattr(BitcoinMarketData,'_download',lambda *args:frame.copy())
    client=BitcoinMarketData(tmp_path);first=client.fetch_with_metadata('BTC-USD','1d','5m')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._cache_age_seconds',lambda path:21)
    def failed_write(*args):raise OSError('fixture disk full')
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed._save_cache',failed_write)
    result=client.fetch_with_metadata('BTC-USD','1d','5m')
    assert result.cache_status=='stale_cache_fallback'
    assert result.provider_observed_at_utc==first.provider_observed_at_utc
    pd.testing.assert_frame_equal(result.data,first.data)


def test_late_final_page_not_accepted_as_success(tmp_path,monkeypatch):
    clock=iter([0.,0.,61.]);closed=[]
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed.time.monotonic',lambda:next(clock))
    class Response:
        status_code=200
        def raise_for_status(self):pass
        def json(self):return [[1767225600,99,102,100,101,10]]
    class Session:
        def get(self,*args,**kwargs):return Response()
        def close(self):closed.append(True)
    monkeypatch.setattr('pattern_intelligence.bitcoin_feed.requests.Session',Session)
    with pytest.raises(RuntimeError,match='exceeded'):
        BitcoinMarketData(tmp_path)._download(pd.Timestamp('2026-01-01'),pd.Timestamp('2026-01-01T00:05'),60,False)
    assert closed==[True]
