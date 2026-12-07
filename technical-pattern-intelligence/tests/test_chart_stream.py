import asyncio

import pytest

from pattern_intelligence.chart_stream import ChartSubscription, ChartHub, Channel, allowed_origin


def test_subscription_normalises_and_bounds():
    sub=ChartSubscription.parse('reliance.ns',{'interval':'15m','period':'5d','seconds':'30'})
    assert sub.symbol=='RELIANCE.NS' and sub.seconds==30
    assert ChartSubscription.parse('^NSEBANK',{}).interval=='1d'


@pytest.mark.parametrize('symbol,query',[
    ('AAPL',{}),('^^NSEI',{}),('../RELIANCE.NS',{}),('RELIANCE.NS',{'period':'0d'}),
    ('RELIANCE.NS',{'seconds':'1'}),('RELIANCE.NS',{'seconds':'301'}),
    ('RELIANCE.NS',{'seconds':'bad'}),('RELIANCE.NS',{'interval':'3m','period':'2y'}),
    ('RELIANCE.NS',{'period':'40y'}),('RELIANCE.NS',{'interval':'unknown'}),
])
def test_bad_subscription_rejected(symbol,query):
    with pytest.raises(ValueError):ChartSubscription.parse(symbol,query)


def test_browser_origin_is_exact_and_cli_may_omit_it():
    assert allowed_origin(None,'127.0.0.1:8030')
    assert allowed_origin('http://127.0.0.1:8030','127.0.0.1:8030')
    for origin in ['http://evil.test','http://127.0.0.1:8000','null','http://[bad','http://user@127.0.0.1:8030','http://127.0.0.1:8030/path']:
        assert not allowed_origin(origin,'127.0.0.1:8030')


def test_slow_client_queue_coalesces_and_keeps_latest():
    channel=Channel();queue=asyncio.Queue(maxsize=1);channel.subscribers.add(queue)
    ChartHub.broadcast(channel,{'sequence':1});ChartHub.broadcast(channel,{'sequence':2})
    assert queue.qsize()==1 and queue.get_nowait()['sequence']==2


def test_identical_subscriptions_share_one_job_and_disconnect_releases_it():
    async def run():
        calls=[]
        def fetch(sub):calls.append(sub);return {'analysis':{'market_cache':{'status':'cache_hit'}}}
        hub=ChartHub(fetch)
        sub=ChartSubscription.parse('RELIANCE.NS',{})
        q1=await hub.subscribe(sub);q2=await hub.subscribe(sub)
        first=await asyncio.wait_for(q1.get(),3);second=await asyncio.wait_for(q2.get(),3)
        assert first==second and first['sequence']==1 and len(calls)==1
        assert first['upstream']=='periodic_rest_candles'
        await hub.unsubscribe(sub,q1);assert hub.status()['connected_clients']==1
        await hub.unsubscribe(sub,q2);assert not hub.channels
        await hub.close()
    asyncio.run(run())


def test_error_is_sanitised_and_capacity_is_bounded():
    async def run():
        def fail(sub):raise RuntimeError('SECRET sensitive provider internals')
        hub=ChartHub(fail,max_channels=1,max_clients=1)
        sub=ChartSubscription.parse('RELIANCE.NS',{})
        queue=await hub.subscribe(sub)
        with pytest.raises(RuntimeError):await hub.subscribe(sub)
        event=await asyncio.wait_for(queue.get(),3)
        assert event['type']=='error' and 'SECRET' not in str(event)
        assert event['retry_in_seconds']==120
        await hub.unsubscribe(sub,queue);await hub.close()
    asyncio.run(run())


def test_late_subscriber_gets_current_message_without_refetch():
    async def run():
        hub=ChartHub(lambda sub:{'analysis':{'market_cache':{'status':'archived_preview'}}})
        sub=ChartSubscription.parse('RELIANCE.NS',{})
        q1=await hub.subscribe(sub);first=await asyncio.wait_for(q1.get(),3)
        q2=await hub.subscribe(sub);assert q2.get_nowait()==first
        await hub.close();assert hub.status()['websocket_enabled'] is False
    asyncio.run(run())


def test_distinct_channel_capacity_and_closed_hub_reject_subscriptions():
    async def run():
        hub=ChartHub(lambda sub:{'analysis':{'market_cache':{'status':'cache_hit'}}},max_channels=1,max_clients=2)
        await hub.subscribe(ChartSubscription.parse('RELIANCE.NS',{}))
        with pytest.raises(RuntimeError):await hub.subscribe(ChartSubscription.parse('HDFCBANK.NS',{}))
        await hub.close()
        with pytest.raises(RuntimeError):await hub.subscribe(ChartSubscription.parse('RELIANCE.NS',{}))
    asyncio.run(run())
