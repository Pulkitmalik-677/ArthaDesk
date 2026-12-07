from datetime import datetime,timezone
from types import SimpleNamespace
import numpy as np
import pandas as pd
from pattern_intelligence.live_monitor import LiveMonitor
from pattern_intelligence.technical_context import technical_context


def frame():
    close=100+np.sin(np.arange(120)/5)*10
    return pd.DataFrame({'Date':pd.date_range('2024-01-01',periods=120),
        'Open':close,'High':close+1,'Low':close-1,'Close':close,'Volume':100.})


class Client:
    def __init__(self):self.data=frame();self.status='refreshed'
    def fetch_with_metadata(self,*args,**kwargs):return SimpleNamespace(data=self.data,cache_status=self.status)


def test_context_ignores_final_candle_and_excludes_current_from_levels():
    data=frame();before=technical_context(data)
    expected=data.Low.iloc[-22:-2].min()
    assert before['prior_20_bar_support']==expected
    data.loc[len(data)-1,['Open','High','Low','Close']]=[1000,1001,999,1000]
    assert technical_context(data)==before


def test_poll_deduplicates_and_discloses_stale_fallback():
    client=Client();monitor=LiveMonitor(client,':memory:')
    try:
        first=monitor.poll('TEST','2y','1d')
        assert first['status']=='initial_snapshot'
        client.status='stale_cache_fallback'
        second=monitor.poll('TEST','2y','1d')
        assert second['status']=='unchanged' and second['feed']['provider_cache_status']=='stale_cache_fallback'
        assert monitor.db.execute('SELECT count(*) FROM snapshots').fetchone()[0]==1
        client.data.loc[119,'Volume']=200
        assert monitor.poll('TEST','2y','1d')['status']=='changed'
        assert monitor.db.execute('SELECT count(*) FROM snapshots').fetchone()[0]==2
    finally:monitor.close()


def test_provider_correction_changes_fingerprint_even_if_last_bar_same():
    client=Client();monitor=LiveMonitor(client,':memory:')
    try:
        monitor.poll('TEST','2y','1d')
        client.data.loc[10,'Volume']=222
        assert monitor.poll('TEST','2y','1d')['status']=='changed'
    finally:monitor.close()


def test_new_candle_moves_old_provisional_to_confirmed_history():
    client=Client();client.data=frame().iloc[:40].copy()
    client.data.loc[:,['Open','High','Low','Close']]=[100.,101.,99.,100.]
    last={'Date':pd.Timestamp('2024-02-10'),'Open':110.,'High':111.,'Low':109.,'Close':110.,'Volume':100.}
    client.data=pd.concat([client.data,pd.DataFrame([last])],ignore_index=True)
    monitor=LiveMonitor(client,':memory:')
    try:
        first=monitor.poll('TEST','2y','1d')
        assert first['provisional']['direction']==1 and first['anchor'] is None
        last['Date']=pd.Timestamp('2024-02-11')
        client.data=pd.concat([client.data,pd.DataFrame([last])],ignore_index=True)
        second=monitor.poll('TEST','2y','1d')
        assert second['anchor']['direction']==1 and second['provisional'] is None
        assert 'confirmed_anchor_changed' in [e['type'] for e in second['events']]
    finally:monitor.close()
