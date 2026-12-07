"""Bounded stock directory and actual available-bar quotes, without pattern scans."""
from concurrent.futures import ThreadPoolExecutor,wait
from datetime import datetime,timezone
import copy
import math
import hashlib
from pathlib import Path
from threading import Lock
import time

import pandas as pd

from .news.entities import ENTITIES,resolve_query
from .market_data import refresh_policy
from .feed_health import feed_health

DEFAULT_BOARD=('^NSEI','^NSEBANK','RELIANCE.NS','HDFCBANK.NS','ICICIBANK.NS','INFY.NS','TCS.NS','SBIN.NS')
BOARD_TTL_SECONDS=20


class MarketBoard:
    def __init__(self,client,wait_seconds=8):
        self.client=client;self._cache={};self._lock=Lock();self._pending={}
        self._executor=ThreadPoolExecutor(max_workers=3,thread_name_prefix='market-board')
        self.wait_seconds=min(15,max(0,wait_seconds))
        self.closed=False

    def catalog(self):
        order=list(DEFAULT_BOARD)+[s for s in ENTITIES if s not in DEFAULT_BOARD]
        return {'instruments':[{'symbol':s,'name':ENTITIES[s][0],'kind':'index' if s.startswith('^') else 'stock'} for s in order],
                'personal_watchlist':False,'note':'Market directory. Starred instruments are stored only in the browser, not on this server. Quotes use available provider bars, not exchange tick streaming.'}

    def quotes(self,query):
        symbols=list(dict.fromkeys(resolve_query(s) for s in query.split(',') if s.strip()))
        if not symbols or len(symbols)>8 or any(s not in ENTITIES for s in symbols):
            raise ValueError('Choose between one and eight instruments from the market directory.')
        with self._lock:
            if self.closed:raise RuntimeError('Market board is closed.')
            completed=self._settle()
            now=time.monotonic();due=[s for s in symbols if s not in self._cache or now-self._cache[s][0]>=BOARD_TTL_SECONDS]
            launched=[]
            for symbol in due:
                if symbol not in self._pending and len(self._pending)<8:
                    future=self._executor.submit(self._run_quote,symbol)
                    self._pending[symbol]=future;launched.append(future)
        # A slow provider cannot hold the HTTP lock or stack duplicate jobs.
        # Subsequent polls return the known snapshot/pending status immediately.
        if launched:wait(launched,timeout=self.wait_seconds)
        with self._lock:
            completed|=self._settle()
            rows=[]
            for symbol in symbols:
                result=copy.deepcopy(self._cache[symbol][1]) if symbol in self._cache else {
                    'symbol':symbol,'name':ENTITIES[symbol][0],'currency':'INR','price':None,
                    'change_percent':None,'checked_at_utc':None,'status':'refresh_pending',
                    'refresh_state':'refresh_pending','observation_state':'pending'}
                if result.get('price') is not None:
                    # Re-evaluate source age even when the board snapshot is
                    # reused. A successful HTTP check is not a fresh price.
                    result['feed_health']=feed_health(symbol,'1d',result.get('source_at_utc'),result['status'])
                rows.append({**result,'board_cache_hit':symbol in self._cache and symbol not in completed,
                             'refresh_pending':symbol in self._pending or symbol not in self._cache})
            return {'quotes':rows,
                    'as_of_utc':datetime.now(timezone.utc).isoformat(),'kind':'latest_available_daily_bars',
                    'quote_poll_seconds':30,'board_cache_seconds':BOARD_TTL_SECONDS,
                    'pending_symbols':[s for s in symbols if s in self._pending],
                    'note':'Prices may be cached or delayed. Daily source timestamps are not last-trade timestamps.'}

    def _run_quote(self,symbol):
        result=self._quote(symbol)
        return time.monotonic(),result

    def _settle(self):
        completed=set()
        for symbol,future in list(self._pending.items()):
            if not future.done():continue
            try:
                finished,result=future.result()
            except Exception as error:
                # Isolate a failed worker to this instrument, free its slot,
                # and preserve any earlier successful source observation.
                finished=time.monotonic()
                result={'symbol':symbol,'name':ENTITIES[symbol][0],'currency':'INR',
                        'price':None,'change_percent':None,'status':'unavailable',
                        'refresh_state':'unavailable','checked_at_utc':datetime.now(timezone.utc).isoformat(),
                        'error_kind':type(error).__name__}
            self._pending.pop(symbol);completed.add(symbol)
            previous=self._cache.get(symbol,(None,{}))[1]
            if result.get('price') is None and previous.get('price') is not None:
                result={**previous,'checked_at_utc':result['checked_at_utc'],'error_kind':result.get('error_kind'),
                        'status':'stale_cache_fallback','refresh_state':'stale_saved_data'}
            available=result.get('price') is not None
            changed=available and previous.get('source_fingerprint') is not None and result['source_fingerprint']!=previous['source_fingerprint']
            result['observation_state']=('unavailable' if not available else 'first_observation' if not previous.get('source_fingerprint') else 'changed' if changed else 'unchanged')
            result['last_changed_at_utc']=result['checked_at_utc'] if changed else previous.get('last_changed_at_utc')
            self._cache[symbol]=(finished,result)
        return completed

    def close(self):
        with self._lock:
            if self.closed:return
            self.closed=True
        self._executor.shutdown(wait=False,cancel_futures=True)

    def _quote(self,symbol):
        base={'symbol':symbol,'name':ENTITIES[symbol][0],'currency':'INR'}
        try:
            result=self.client().fetch_with_metadata(symbol,'1mo','1d',cache=True)
            data=result.data
            close=float(data.iloc[-1]['Close']);prior=float(data.iloc[-2]['Close'])
            if not all(math.isfinite(v) and v>0 for v in [close,prior]):raise ValueError('Invalid source price')
            observed=result.provider_observed_at_utc
            if observed is None and result.cache_status in {'first_fetch','refreshed'}:
                observed=datetime.now(timezone.utc).isoformat()
            elif observed is None and Path(result.cache_path).is_file():
                observed=datetime.fromtimestamp(Path(result.cache_path).stat().st_mtime,timezone.utc).isoformat()
            refresh_state={'first_fetch':'provider_refresh','refreshed':'provider_refresh','cache_hit':'saved_cache',
                           'stale_cache_fallback':'stale_saved_data','archived_preview':'offline_saved_data'}.get(result.cache_status,result.cache_status)
            return {**base,'price':close,'reference_close':prior,'change':close-prior,'change_percent':(close/prior-1)*100,
                    'source_at_utc':pd.to_datetime(data.iloc[-1]['Date'],utc=True).isoformat(),
                    'source_timestamp_kind':'bar_start','checked_at_utc':datetime.now(timezone.utc).isoformat(),
                    'provider_observed_at_utc':observed,'provider_attempted_at_utc':result.provider_attempted_at_utc,
                    'refresh_policy':result.refresh_policy or refresh_policy(symbol,'1d'),
                    'refresh_retry_in_seconds':result.refresh_retry_in_seconds,'refresh_state':refresh_state,
                    'source_fingerprint':hashlib.sha256(data.tail(2).to_json(date_format='iso',orient='split',index=False).encode()).hexdigest(),
                    'provider':result.provider_name,'status':result.cache_status,
                    'cache_age_seconds':result.cache_age_seconds,'close_verified':False}
        except Exception as error:
            return {**base,'price':None,'change_percent':None,'status':'unavailable','refresh_state':'unavailable',
                    'checked_at_utc':datetime.now(timezone.utc).isoformat(),'error_kind':type(error).__name__}
