"""Compare independent reference observations without assuming feed equivalence."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .chart_export import report_frame
from .momentum import indicators

FIELDS=('supertrend','macd','macd_signal','macd_histogram')
SETTINGS={'supertrend':[20,2],'macd':[12,26,9]}


def reference_template(report):
    # Deliberately do not populate computed answers: that would be self-validation.
    return {'schema_version':1,'symbol':report['symbol'],'interval':report['interval'],
            'settings':SETTINGS,'reference_source':None,'initialization_notes':None,
            'instructions':'Supply independent indicator values and that source\'s OHLC, with UTC Unix seconds. Do not copy this engine\'s indicator outputs. Null values are unreviewed, not matches.',
            'rows':[dict(c,**{field:None for field in FIELDS}) for c in report['input_candles'][-150:-1]]}


def compare_reference(report, reference, tolerance=.0001):
    if not np.isfinite(tolerance) or tolerance<0:raise ValueError('Tolerance must be finite and nonnegative')
    if reference.get('schema_version')!=1:raise ValueError('Unsupported reference schema')
    for key in ('symbol','interval'):
        if reference.get(key)!=report.get(key):raise ValueError(f'Reference {key} does not match saved scan')
    if reference.get('settings')!=SETTINGS:raise ValueError('Reference settings must be Supertrend 20/2 and MACD 12/26/9')
    if not reference.get('reference_source') or not reference.get('initialization_notes'):
        raise ValueError('Describe the independent reference source and its initialization/history')
    rows=reference.get('rows',[])
    times=[r['time'] for r in rows]
    if any(isinstance(t,bool) or not isinstance(t,(int,float)) or not np.isfinite(t) for t in times):
        raise ValueError('Reference times must be finite UTC Unix seconds')
    if len(set(times))!=len(times):raise ValueError('Duplicate reference timestamps')
    computed=indicators(report_frame(report))
    by_time={c['time']:i for i,c in enumerate(report['input_candles'])}
    issues=[];comparisons=[]
    for r in rows:
        t=r['time'];i=by_time.get(t)
        if i is None:
            issues.append({'time':t,'reason':'timestamp_not_in_scan'});continue
        if i<100 or i==len(computed)-1:
            issues.append({'time':t,'reason':'warmup_or_unverified_final_bar'});continue
        values=[r.get(k) for k in ('open','high','low','close',*FIELDS)]
        if any(v is None for v in values):
            issues.append({'time':t,'reason':'incomplete_reference'});continue
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not np.isfinite(v) for v in values):
            raise ValueError('Reference prices and indicators must be finite numbers or null')
        source=report['input_candles'][i]
        if any(abs(source[k]-r[k])>tolerance for k in ('open','high','low','close')):
            issues.append({'time':t,'reason':'different_source_candles'});continue
        for field in FIELDS:
            actual=float(computed[field].iloc[i]);expected=float(r[field])
            if not np.isfinite(actual):
                issues.append({'time':t,'reason':'engine_indicator_unavailable','field':field});continue
            comparisons.append({'time':t,'field':field,'engine':actual,'reference':expected,
                                'absolute_error':abs(actual-expected),'match':abs(actual-expected)<=tolerance})
    summary={field:{'compared':sum(c['field']==field for c in comparisons),
                    'mismatches':sum(c['field']==field and not c['match'] for c in comparisons),
                    'max_absolute_error':max((c['absolute_error'] for c in comparisons if c['field']==field),default=None)} for field in FIELDS}
    complete=min(v['compared'] for v in summary.values())
    status='reference_comparison_passed'
    if issues or complete<30:status='insufficient_or_incompatible_reference'
    elif any(v['mismatches'] for v in summary.values()):status='indicator_mismatch'
    return {'status':status,'settings':SETTINGS,'absolute_tolerance':tolerance,
            'reference_source':reference['reference_source'],'initialization_notes':reference['initialization_notes'],
            'summary':summary,'excluded_rows':issues,'comparisons':comparisons,
            'limitations':['Source independence is declared by the reviewer, not verified by this tool',
                'Thirty matched candles is a minimum diagnostic policy, not comprehensive parity certification',
                'Different initialization or price adjustment may explain disagreement',
                'No forecasting or model deployment approval follows from this comparison']}


def run_reference(report_path, output_root, reference_path=None):
    raw=Path(report_path).read_bytes();report=json.loads(raw)
    reference_raw=Path(reference_path).read_bytes() if reference_path else None
    result=compare_reference(report,json.loads(reference_raw)) if reference_raw else reference_template(report)
    directory=Path(output_root)/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True,exist_ok=False)
    name='comparison.json' if reference_raw else 'reference_template.json'
    (directory/name).write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    (directory/'provenance.json').write_text(json.dumps({'scan_sha256':hashlib.sha256(raw).hexdigest(),
        'reference_sha256':hashlib.sha256(reference_raw).hexdigest() if reference_raw else None},indent=2),encoding='utf-8')
    return directory/name,result
