"""Fixed filter ablation; missing feeds are reported, never invented."""
import argparse
import json
from datetime import datetime,timezone
import numpy as np
from pattern_intelligence.market_data import YahooMarketData
from pattern_intelligence.trend_filters import trend_indicators,filter_flags
from pattern_intelligence.momentum import outcome
from pattern_intelligence.transition_research import wilson
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser()
parser.add_argument('--symbols',default='^NSEI,^NSEBANK,RELIANCE.NS,TCS.NS,HDFCBANK.NS')
parser.add_argument('--period',default='10y')
args=parser.parse_args()
directory=ARTIFACTS_DIR/'universe_tests'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
directory.mkdir(parents=True,exist_ok=False)
protocol={'symbols':args.symbols.split(','),'period':args.period,'interval':'1d','horizon':5,
    'filters':['supertrend_only','macd_aligned','ema50_aligned','ema200_aligned','adx25','macd_ema50_adx25'],
    'policy':'Fixed settings; no winner selected. Events after 200 bars; next-open entry, five-bar close exit; nonoverlapping outcomes. Final 20% chronological events evaluated; earlier events excluded from scores. Gross returns, no costs. Existing data may have been inspected; not pristine independent validation.'}
(directory/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
results={};client=YahooMarketData()
for symbol in protocol['symbols']:
    symbol=symbol.strip().upper()
    try:
        market=client.fetch_with_metadata(symbol,period=args.period,interval='1d')
        frame=trend_indicators(market.data);events=[];last_end=-1
        for i in range(200,len(frame)-6):
            d=int(frame.st_direction.iloc[i])
            if d==int(frame.st_direction.iloc[i-1]) or i+1<=last_end:continue
            result=outcome(frame,i,d,5)
            if result is None:continue
            events.append({'time':str(frame.Date.iloc[i]),'direction':d,'filters':filter_flags(frame.iloc[i],d),'outcome':result})
            last_end=result['exit_index']
        holdout=events[int(len(events)*.8):];scores={}
        for name in protocol['filters']:
            selected=[e['outcome'] for e in holdout if e['filters'][name]]
            n=len(selected);wins=sum(r['win'] for r in selected)
            scores[name]={'cases':n,'coverage':n/len(holdout) if holdout else None,
                'wins':wins,'win_rate':wins/n if n else None,'wilson_95':wilson(wins,n),
                'mean_return':float(np.mean([r['directional_return'] for r in selected])) if n else None,
                'median_mae':float(np.median([r['mae'] for r in selected])) if n else None,
                'status':'insufficient_sample' if n<30 else 'exploratory'}
        results[symbol]={'status':'evaluated','cache_status':market.cache_status,'bars':len(frame),
            'from':str(frame.Date.iloc[0]),'to':str(frame.Date.iloc[-1]),'mature_events':len(events),
            'holdout_events':len(holdout),'scores':scores,'holdout_ledger':holdout}
        frame.to_json(directory/(symbol.replace('^','').replace('.','_')+'_inputs.json'),orient='records',date_format='iso')
        print(symbol,market.cache_status,len(frame),'bars;',len(holdout),'test events',flush=True)
    except (ValueError,RuntimeError,OSError) as error:
        results[symbol]={'status':'unavailable','reason':str(error)}
        print(symbol,'unavailable:',error,flush=True)
(directory/'results.json').write_text(json.dumps(results,indent=2,allow_nan=False),encoding='utf-8')
lines=['# Five-symbol filter test','',protocol['policy'],'','| Symbol | Filter | Cases | Coverage | Win rate | Evidence |','|---|---|---:|---:|---:|---|']
for symbol,r in results.items():
    if r['status']!='evaluated':lines.append(f"| {symbol} | Feed unavailable | — | — | — | No result | ");continue
    for name,s in r['scores'].items():
        rate='N/A' if s['win_rate'] is None else f"{s['win_rate']:.1%}"
        coverage='N/A' if s['coverage'] is None else f"{s['coverage']:.1%}"
        lines.append(f"| {symbol} | {name} | {s['cases']} | {coverage} | {rate} | {s['status']} |")
lines.extend(['','Do not rank filters by win rate alone: they select different subsets. No improvement established without independent samples. Index volume can be absent; no volume condition imposed. Actual coverage/cache status are in results.json.'])
(directory/'RESULTS.md').write_text('\n'.join(lines),encoding='utf-8')
print('Report:',directory/'RESULTS.md')
