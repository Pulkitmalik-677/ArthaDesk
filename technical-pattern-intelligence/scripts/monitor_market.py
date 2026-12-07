"""Run while this terminal remains open. Ctrl+C stops cleanly."""
import argparse
import json
import time
from pattern_intelligence.live_monitor import LiveMonitor
from pattern_intelligence.market_data import MarketDataRouter, INTERVAL_SPECS
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser()
parser.add_argument('--symbol',default='RELIANCE.NS')
parser.add_argument('--period',default='5d')
parser.add_argument('--interval',choices=INTERVAL_SPECS,default='5m')
parser.add_argument('--seconds',type=int,default=60)
parser.add_argument('--cycles',type=int,default=0,help='0 runs until Ctrl+C')
args=parser.parse_args()
if args.seconds<30 or args.cycles<0:parser.error('seconds must be >=30; cycles must be >=0')
monitor=LiveMonitor(MarketDataRouter(),ARTIFACTS_DIR/'monitor'/'history.sqlite3')
delay=max(args.seconds,INTERVAL_SPECS[args.interval]['ttl_seconds']+1)
print(f'Polling every >= {delay}s; not guaranteed tick-real-time. Ctrl+C stops. No orders are placed.',flush=True)
failures=0;cycle=0
try:
    while args.cycles==0 or cycle<args.cycles:
        cycle+=1
        try:
            result=monitor.poll(args.symbol.upper(),args.period,args.interval)
            print(json.dumps(result,allow_nan=False),flush=True)
            failures=failures+1 if result['feed']['provider_cache_status']=='stale_cache_fallback' else 0
        except (ValueError,RuntimeError,OSError) as error:
            failures+=1
            print(json.dumps({'status':'fetch_failed','error':str(error),'consecutive_failures':failures}),flush=True)
        if args.cycles and cycle>=args.cycles:break
        time.sleep(delay*min(2**min(failures,3),8))
except KeyboardInterrupt:
    print('Monitor stopped. Saved history retained.')
finally:
    monitor.close()
