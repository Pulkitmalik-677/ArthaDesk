"""Read-only live chart/pattern integrity checks, not recognition accuracy."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import re

import requests
import pandas as pd
from pattern_intelligence.zone_validation import evaluate_zone_reactions
from pattern_intelligence.feed_health import source_problem

from pattern_intelligence.settings import ARTIFACTS_DIR

SYMBOLS = '^NSEI,^NSEBANK,RELIANCE.NS,HDFCBANK.NS,ICICIBANK.NS'


def inspect_payload(payload, symbol, interval):
    analysis, chart = payload['analysis'], payload['chart']
    bars, events = chart['candles'], analysis['detected_signals']
    last = len(bars)-1
    failures = []
    def check(ok, message):
        if not ok: failures.append(message)
    check(analysis['symbol']==symbol and analysis['interval']==interval, 'Wrong instrument/timeframe')
    check(len(bars)>=2, 'Insufficient source candles')
    times=[b['time'] for b in bars]
    check(times==sorted(set(times)), 'Duplicated or out-of-order timestamps')
    for i,b in enumerate(bars):
        check(all(math.isfinite(b[k]) for k in ['open','high','low','close']) and
              b['low']<=min(b['open'],b['close'])<=max(b['open'],b['close'])<=b['high'], f'Invalid OHLC at {i}')
    check(len(chart['inspection'])==len(bars), 'Indicator/candle alignment differs')
    check(len(chart['volume'])==len(bars), 'Volume/candle alignment differs')
    snapshot=analysis['workspace_snapshot']
    check(snapshot['analysis_index']==last-1 and snapshot['forming_index']==last, 'Wrong unverified-bar exclusion')
    for ref in snapshot['references']:
        check(0<=ref['start_index']<=ref['end_index']<=last-1, f'Future/invalid snapshot reference {ref["id"]}')
    if symbol in {'^NSEI','^NSEBANK'}:
        check(all(v['value']==0 for v in chart['volume']) and not chart['vwap_20'], 'Spot-index proxy volume used analytically')
    localized, containment, hikkake_geometry = 0, 0, 0
    for e in events:
        i=e['bar_index']
        if not 0<=i<=last:
            check(False, 'Detection outside supplied candles');continue
        check(e['chart_time']==bars[i]['time'], f'Wrong detection timestamp at {i}')
        if e['source']=='price_structure':
            geometry=e.get('geometry') or {}
            check(0<=geometry.get('start_index',-1)<=geometry.get('end_index',-1)<=i, f'Invalid structure geometry at {i}')
            for transition in e.get('transitions',[]):
                if transition['state']!='developing':
                    check(transition['bar_index']<=last-1, f'Unverified structure transition at {i}')
            continue
        span=e.get('evidence_span') or {}
        first=span.get('start_index',-1)
        if not 0<=first<=span.get('end_index',-1)==i:
            check(False,f'Invalid candle span at {i}');continue
        check((e['signal_state']=='forming')==(i==last),f'Wrong forming status at {i}')
        review=e.get('candle_review') or {}
        confirmation=review.get('confirmation_index')
        if confirmation is not None:
            check(i<confirmation<=last-1, f'Future/unverified follow-through at {i}')
        name=e.get('canonical_pattern',e['pattern'])
        if i and name in {'BullishEngulfing','BearishEngulfing','BullishHarami','BearishHarami'}:
            previous,current=bars[i-1],bars[i]
            p=sorted([previous['open'],previous['close']]);c=sorted([current['open'],current['close']])
            inside=c[0]>=p[0]-1e-4 and c[1]<=p[1]+1e-4
            outside=c[0]<=p[0]+1e-4 and c[1]>=p[1]-1e-4
            check(inside if 'Harami' in name else outside, f'Body-containment contradiction for {name} at {i}')
            containment+=1
        if 'HIKKAKE' in e['pattern'] and span.get('scope')=='pattern_candles':
            setup=e.get('ta_setup_index');code=abs(e.get('ta_value') or 0)
            count=4 if 'HIKKAKEMOD' in e['pattern'] else 3
            check(isinstance(setup,int) and first==setup-count+1 and
                  ((code==100 and setup==i) or (code==200 and 1<=i-setup<=3)), f'Wrong Hikkake setup/confirmation provenance at {i}')
            localized+=1
            if isinstance(setup,int) and 0<=first<=setup<=i and setup-first==count-1:
                # Independently inspect visible inside-bar/displacement prices,
                # rather than trusting the detector's label and span alone.
                nested=all(bars[j]['high']<=bars[j-1]['high']+1e-4 and
                           bars[j]['low']>=bars[j-1]['low']-1e-4 for j in range(first+1,setup))
                inner,displacement=bars[setup-1],bars[setup]
                bullish=e.get('expected_direction',0)>0
                displaced=(displacement['high']<=inner['high']+1e-4 and displacement['low']<=inner['low']+1e-4) if bullish else (
                    displacement['high']>=inner['high']-1e-4 and displacement['low']>=inner['low']-1e-4)
                confirmed=(bars[i]['close']>=inner['high']-1e-4 if bullish else bars[i]['close']<=inner['low']+1e-4) if code==200 else True
                check(nested and displaced and confirmed,f'Hikkake geometry contradiction at {i}')
                hikkake_geometry+=1
    recent=[e for e in events if e['source']!='price_structure' and e['bar_index']>=max(0,last-20)]
    selected=sorted([e for e in recent if e['bar_index']<last and e['evidence_span']['bar_count']>1],
                    key=lambda e:e['bar_index'],reverse=True)[:3]
    samples=[]
    for e in selected:
        span=e['evidence_span'];start=span['start_index'];end=span['end_index']
        samples.append({'pattern':e['display_name'],'index':end,'span':[start,end],
            'source_candles':bars[start:end+1],'context':e.get('candle_review'),
            'scope':span['scope'],'heuristic_shape_score':e['shape_score']})
    health=analysis.get('feed_health') or {}
    check(not source_problem(health), 'Feed is stale, failed or not live')
    return {'symbol':symbol,'interval':interval,'passed':not failures,'failures':failures[:20],
        'bars':len(bars),'source_as_of':analysis['as_of'],'feed_health':health,
        'recent_historical_matches':sum(e['bar_index']<last for e in recent),
        'unverified_matches':sum(e['bar_index']==last for e in recent),
        'recent_pattern_names':dict(Counter(e['display_name'] for e in recent)),
        'body_containment_checks':containment,'localized_hikkake_checks':localized,
        'hikkake_geometry_checks':hikkake_geometry,'review_samples':samples}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8035)
    parser.add_argument('--symbols',default=SYMBOLS)
    parser.add_argument('--period',default='5d')
    parser.add_argument('--interval',default='3m')
    args=parser.parse_args()
    if not 1<=args.port<=65535:parser.error('Use a valid localhost port.')
    folder=ARTIFACTS_DIR/'live_pattern_checks'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder.mkdir(parents=True)
    rows=[]
    with requests.Session() as session:
        session.trust_env=False
        for symbol in args.symbols.split(','):
            symbol=symbol.strip().upper()
            if not symbol:continue
            try:
                response=session.get(f'http://127.0.0.1:{args.port}/api/chart/{symbol}',
                    params={'period':args.period,'interval':args.interval},timeout=120)
                response.raise_for_status();payload=response.json()
                row=inspect_payload(payload,symbol,args.interval)
                source=pd.DataFrame(payload['chart']['candles']).rename(columns={
                    'time':'Date','open':'Open','high':'High','low':'Low','close':'Close'})
                source['Date']=pd.to_datetime(source['Date'],unit='s')
                source['Volume']=[v['value'] for v in payload['chart']['volume']]
                row['zone_reaction_study']=evaluate_zone_reactions(source,payload['analysis'].get('level_analysis',{}))
                row['data_assurance']=payload['analysis'].get('data_assurance')
                path=folder/(re.sub(r'[^A-Z0-9_-]','_',symbol)+'_evidence.json')
                # Keep source prices and recent inspection evidence, not credentials.
                path.write_text(json.dumps(row,indent=2,allow_nan=False),encoding='utf-8')
                row['evidence_file']=path.name
            except (requests.RequestException,KeyError,TypeError,ValueError) as exc:
                row={'symbol':symbol,'passed':False,'failures':[type(exc).__name__]}
            rows.append(row)
            print(f"{'PASS' if row['passed'] else 'FAIL'} {symbol}: {row.get('bars',0)} bars; {row.get('recent_historical_matches',0)} recent historical matches; {row.get('unverified_matches',0)} unverified",flush=True)
    report={'checked_at_utc':datetime.now(timezone.utc).isoformat(),'interval':args.interval,'period':args.period,
        'passed':bool(rows) and all(r['passed'] for r in rows),'results':rows,
        'limits':['Integrity and selected body-geometry checks, not independent recognition accuracy or recall.',
                  'Historical shape/follow-through is not profitable trading performance.',
                  'REST candle polling; source age is not last-trade latency or verified candle completion.']}
    path=folder/'result.json';path.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(f'Report: {path}')
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
