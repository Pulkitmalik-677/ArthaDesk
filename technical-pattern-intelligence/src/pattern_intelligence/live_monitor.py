"""Foreground polling monitor with durable change history; no trade execution."""
import hashlib
import json
import sqlite3
from datetime import datetime,timezone
from pathlib import Path

import pandas as pd
from .momentum import analyse_momentum
from .technical_context import technical_context


class LiveMonitor:
    def __init__(self,client,database):
        self.client=client
        if str(database)!=':memory:':Path(database).parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(str(database))
        self.db.execute('CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, stream TEXT, fingerprint TEXT, observed TEXT, payload TEXT)')
        self.db.execute('CREATE INDEX IF NOT EXISTS snapshot_stream ON snapshots(stream,id)')
        self.db.commit()

    def close(self):self.db.close()

    def poll(self,symbol,period,interval,now=None):
        now=now or datetime.now(timezone.utc)
        market=self.client.fetch_with_metadata(symbol,period=period,interval=interval)
        data=market.data
        # Includes full loaded price history, so provider corrections trigger recomputation.
        fingerprint=hashlib.sha256(pd.util.hash_pandas_object(data,index=False).values.tobytes()).hexdigest()
        stream=f'{symbol.upper()}|{interval}|{period}'
        previous=self.db.execute('SELECT fingerprint,payload FROM snapshots WHERE stream=? ORDER BY id DESC LIMIT 1',(stream,)).fetchone()
        last_time=pd.Timestamp(data.Date.iloc[-1])
        last_time=last_time.tz_localize('UTC') if last_time.tzinfo is None else last_time.tz_convert('UTC')
        status={'observed_at':now.isoformat(),'provider_cache_status':market.cache_status,
                'latest_bar_timestamp':last_time.isoformat(),
                'seconds_since_bar_timestamp':max(0.,(pd.Timestamp(now)-last_time).total_seconds()),
                'freshness':'unverified','note':'Bar timestamp age is not feed latency; market closures and interval length matter.'}
        if previous and previous[0]==fingerprint:
            return {'status':'unchanged','feed':status,'events':[]}
        momentum=analyse_momentum(data,symbol,interval)
        current=momentum['current'];anchor=current['anchor_event'] if current else None
        old=json.loads(previous[1]) if previous else None
        events=[]
        if old:
            prior_anchor=old.get('anchor')
            if anchor and (not prior_anchor or anchor['id']!=prior_anchor['id']):
                events.append({'type':'confirmed_anchor_changed','time':anchor['time'],'direction':anchor['direction'],
                               'note':'May reflect new candles or historical price revisions; not a trade instruction.'})
            old_provisional=old.get('provisional')
            new_provisional=momentum['provisional_transition']
            if old_provisional and (not new_provisional or old_provisional['id']!=new_provisional['id']):
                events.append({'type':'provisional_transition_resolved_or_revised','time':old_provisional['time']})
        if momentum['provisional_transition']:
            events.append({'type':'provisional_transition','time':momentum['provisional_transition']['time'],
                           'direction':momentum['provisional_transition']['direction']})
        payload={'status':'initial_snapshot' if not previous else 'changed','feed':status,'events':events,
                 'anchor':anchor,'provisional':momentum['provisional_transition'],
                 'current':current,'context':technical_context(data),'data_quality':momentum['data_quality'],
                 'forecast_probability':None}
        with self.db:
            self.db.execute('INSERT INTO snapshots(stream,fingerprint,observed,payload) VALUES(?,?,?,?)',
                            (stream,fingerprint,now.isoformat(),json.dumps(payload,allow_nan=False)))
        return payload
