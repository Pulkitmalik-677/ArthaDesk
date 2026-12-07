"""Reproducible saved-price audit; no network and no model promotion."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import talib

from .chart_export import report_frame
from .data_quality import quality_report
from .features import _rsi
from .momentum import indicators


def audit_report(source, output_root):
    raw=Path(source).read_bytes();report=json.loads(raw)
    frame=report_frame(report);computed=indicators(frame)
    columns=['event_atr','supertrend','st_direction','macd','macd_signal','macd_histogram']
    checks=[]
    for count in sorted(set(np.linspace(min(40,len(frame)),len(frame),8,dtype=int))):
        prefix=indicators(frame.iloc[:count])
        equal=np.allclose(prefix[columns].to_numpy(),computed[columns].iloc[:count].to_numpy(),equal_nan=True,rtol=0,atol=0)
        checks.append({'bars':int(count),'unchanged_by_future_bars':bool(equal)})
    expected=talib.RSI(frame.Close.to_numpy(dtype=float),timeperiod=14)
    actual=_rsi(frame.Close).to_numpy()
    finite=np.isfinite(expected)&np.isfinite(actual)
    # Flat windows intentionally map to neutral 50 in this engine, unlike TA-Lib.
    delta=np.abs(actual[finite]-expected[finite])
    rsi={'compared_bars':int(finite.sum()),'maximum_absolute_difference':float(delta.max()) if len(delta) else None,
         'different_bars':int((delta>1e-8).sum()),'flat_series_policy':'Neutral 50; TA-Lib may return zero'}
    seed=[]
    for retained in (100,250,500):
        if len(frame)<=retained:continue
        start=len(frame)-retained;short=indicators(frame.iloc[start:])
        offset=min(60,retained-1)
        a=short.iloc[offset:];b=computed.iloc[start+offset:]
        seed.append({'retained_bars':retained,'discarded_warmup':offset,
                     'direction_disagreements':int((a.st_direction.to_numpy()!=b.st_direction.to_numpy()).sum()),
                     'max_supertrend_difference':float(np.max(np.abs(a.supertrend.to_numpy()-b.supertrend.to_numpy()))),
                     'max_macd_histogram_difference':float(np.nanmax(np.abs(a.macd_histogram.to_numpy()-b.macd_histogram.to_numpy())))})
    result={'source_sha256':hashlib.sha256(raw).hexdigest(),'symbol':report['symbol'],'interval':report['interval'],
            'bars':len(frame),'data_quality':quality_report(frame),'causality_checks':checks,
            'rsi_independent_library_comparison':rsi,'history_seed_sensitivity':seed,
            'status':'checks_passed' if all(c['unchanged_by_future_bars'] for c in checks) and rsi['different_bars']==0 else 'review_required',
            'limitations':['Not numerical TradingView parity for Supertrend or MACD',
                'No recognition accuracy without independent pattern annotations',
                'No predictive accuracy or profitability inferred from indicator correctness',
                'Corporate-action adjustment, session gaps and final candle completion remain unverified']}
    directory=Path(output_root)/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True,exist_ok=False)
    (directory/'audit.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    lines=['# Engine audit', '',f"{result['symbol']} / {result['interval']}: {len(frame)} saved candles.",
           f"Computational checks: {result['status']}. Data quality: {result['data_quality']['status']}.",'',
           f"Future-bar invariance: {sum(c['unchanged_by_future_bars'] for c in checks)}/{len(checks)} prefixes passed.",
           f"RSI vs TA-Lib: {rsi['different_bars']} differences across {rsi['compared_bars']} comparable bars.",'',
           '## History-length sensitivity','',
           '| Retained bars | Ignored warmup | Direction differences | Maximum ST difference | Maximum histogram difference |',
           '|---:|---:|---:|---:|---:|']
    for row in seed:lines.append(f"| {row['retained_bars']} | {row['discarded_warmup']} | {row['direction_disagreements']} | {row['max_supertrend_difference']:.6f} | {row['max_macd_histogram_difference']:.6f} |")
    lines.extend(['','Short history can change indicator initialization. Reuse consistent history; a different date range is not automatically an equivalent experiment.','',*['- '+x for x in result['limitations']]])
    (directory/'AUDIT.md').write_text('\n'.join(lines),encoding='utf-8')
    return directory,result
