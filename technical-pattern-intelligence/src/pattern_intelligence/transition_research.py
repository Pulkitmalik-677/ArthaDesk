"""Frozen event experiment: baseline vs sequence features, chronological tests.

Offline artifacts only; does not promote research models into live inference.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .chart_export import report_frame
from .momentum import analyse_momentum, indicators, outcome, weighted_price
from .sequences import transition_sequence

BASE=['direction','atr_fraction','macd_signed','histogram_signed','st_distance']
SEQUENCE=['five_bar_move','mean_body','close_location','gap','range_break','volume_ratio',
          'histogram_change','prior_vwap_distance','favorable_steps']
TARGETS=['positive_return','persistence','target_before_stop']
HORIZON=5


def purged_training(candidates, validation):
    """Strict event-time split; equality also leaks into the context boundary."""
    if not validation:
        raise ValueError('Validation events cannot be empty')
    boundary=min(r['feature_start'] for r in validation)
    validation_ids={r['id'] for r in validation}
    return [r for r in candidates if r['label_end']<boundary and r['id'] not in validation_ids]


def deployment_review(result):
    """Diagnostic research gates, never an automatic production approval.

    Sample thresholds are conservative engineering policy, not statistical proof.
    External evidence cannot be inferred from classification metrics.
    """
    review={'status':'research_only','promotion_allowed':False,
            'policy':{'minimum_test_cases':100,'minimum_cases_per_class':20},
            'required_external_evidence':[
                'Independent indicator parity and completed-candle validation',
                'Untouched prospective validation; this retrospective holdout is now revealed',
                'Independent probability calibration and execution-cost validation'],
            'targets':{}}
    for target,summary in result['holdout_results'].items():
        reasons=[];metrics=summary.get('metrics',{})
        model=metrics.get('sequence_logistic');baseline=metrics.get('historical_frequency')
        if not model or not baseline:
            reasons.append('Insufficient evaluated predictions')
        else:
            if model['n']<100:reasons.append('Fewer than 100 holdout cases')
            if min(model['class_counts'].values())<20:reasons.append('Fewer than 20 holdout cases in a class')
            if model['brier']>=baseline['brier']:reasons.append('Probability error does not beat historical frequency')
            if model['balanced_accuracy'] is None or model['balanced_accuracy']<=.5:
                reasons.append('Balanced accuracy does not exceed chance')
            earlier=result['walk_forward'].get(target,{}).get('pooled_metrics',{})
            if not earlier or earlier['sequence_logistic']['brier']>=earlier['historical_frequency']['brier']:
                reasons.append('Earlier walk-forward probability advantage not demonstrated')
        review['targets'][target]={'status':'blocked' if reasons else 'external_validation_required',
                                   'reasons':reasons}
    return review


def features(frame,i,d):
    row=frame.iloc[i]; window=frame.iloc[i-4:i+1]; prior=frame.iloc[i-20:i]
    atr=float(row.event_atr)
    spread=(window.High-window.Low).replace(0,np.nan)
    vwap=weighted_price(prior)
    values={'direction':d,'atr_fraction':atr/row.Close,
            'macd_signed':d*row.macd/atr,'histogram_signed':d*row.macd_histogram/atr,
            'st_distance':d*(row.Close-row.supertrend)/atr,
            'five_bar_move':d*(row.Close-window.Close.iloc[0])/atr,
            'mean_body':float(((window.Close-window.Open).abs()/spread).mean()),
            'close_location':float((row.Close-row.Low)/(row.High-row.Low)) if row.High>row.Low else .5,
            'gap':d*(row.Open-frame.Close.iloc[i-1])/atr,
            'range_break':float(row.Close>window.High.iloc[:-1].max() if d>0 else row.Close<window.Low.iloc[:-1].min()),
            'volume_ratio':float(row.Volume/prior.Volume.mean()) if prior.Volume.mean()>0 else 0.,
            'histogram_change':d*(row.macd_histogram-frame.macd_histogram.iloc[i-4])/atr,
            'prior_vwap_distance':d*(row.Close-vwap)/atr if vwap is not None else 0.,
            'favorable_steps':float((d*window.Close.diff().dropna()>0).mean())}
    return {k:float(v) for k,v in values.items()}


def barrier_outcome(frame,i,d,horizon=HORIZON):
    """Fixed 1 ATR target/stop; ambiguous same-bar touches never guessed."""
    if i+horizon>=len(frame)-1:return None
    entry=float(frame.Open.iloc[i+1]);atr=float(frame.event_atr.iloc[i])
    target=entry+d*atr;stop=entry-d*atr
    for j in range(i+1,i+horizon+1):
        r=frame.iloc[j]
        # Opening gap establishes order before this bar's high and low.
        if d*(r.Open-target)>=0:return 'target'
        if d*(r.Open-stop)<=0:return 'stop'
        hit_target=(r.High>=target) if d>0 else (r.Low<=target)
        hit_stop=(r.Low<=stop) if d>0 else (r.High>=stop)
        if hit_target and hit_stop:return 'ambiguous'
        if hit_target:return 'target'
        if hit_stop:return 'stop'
    return 'timeout'


def make_dataset(report):
    data=report_frame(report); frame=indicators(data)
    events=analyse_momentum(data,report['symbol'],report['interval'])['events']
    observations=report.get('recognition_observations',report.get('detected_signals',[]))
    records=[]
    for event in events:
        i=event['index'];d=event['direction']
        if i<40 or event['state']=='provisional':continue
        x=features(frame,i,d)
        if not all(np.isfinite(v) for v in x.values()):continue
        outcomes={str(h):outcome(frame,i,d,h) for h in (1,3,5,10)}
        five=outcomes[str(HORIZON)]
        barrier=barrier_outcome(frame,i,d)
        targets=None if five is None else {
            'positive_return':int(five['win']), 'persistence':int(not five['opposite_flip']),
            'target_before_stop':None if barrier=='ambiguous' else int(barrier=='target')}
        records.append({'id':event['id'],'index':i,'time':event['time'],'features':x,
                        'feature_start':i-40,'label_end':i+HORIZON,'targets':targets,
                        'barrier_status':barrier,'outcomes':outcomes,
                        'sequence':transition_sequence(data,event,observations)})
    return frame,records


def wilson(wins,n):
    if not n:return None
    p=wins/n;z=1.96;den=1+z*z/n
    center=(p+z*z/(2*n))/den;half=z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [0. if wins==0 else float(max(0,center-half)),
            1. if wins==n else float(min(1,center+half))]


def metric(y,p):
    y=np.asarray(y);p=np.asarray(p);pred=p>=.5
    correct=int((pred==y).sum());n=len(y)
    return {'n':n,'accuracy':float((pred==y).mean()),'accuracy_wilson_95':wilson(correct,n),
            'class_counts':{'negative':int((y==0).sum()),'positive':int((y==1).sum())},
            'balanced_accuracy':float(balanced_accuracy_score(y,pred)) if len(set(y))>1 else None,
            'brier':float(brier_score_loss(y,p)),
            'auc':float(roc_auc_score(y,p)) if len(set(y))>1 else None,
            'observed_positive_rate':float(y.mean()),'mean_score':float(p.mean()),
            'calibration_bins':[{'range':[a,b],'n':int(((p>=a)&(p<=b if b==1 else p<b)).sum()),
                                'mean_score':float(p[(p>=a)&(p<=b if b==1 else p<b)].mean()),
                                'observed_rate':float(y[(p>=a)&(p<=b if b==1 else p<b)].mean())}
                               for a,b in [(0,.33),(.33,.67),(.67,1.)] if ((p>=a)&(p<=b if b==1 else p<b)).any()]}


def fixed_rule(x):
    # Declared before test inspection. Not a claim of blind human expertise.
    return int(x['five_bar_move']>0 and x['range_break']==1 and x['histogram_signed']>0)


def paired_comparison(predictions, block_length=5, repeats=2000):
    """Paired moving-block bootstrap, preserving short local event dependence.

    A diagnostic on the revealed holdout, not a new independent test.
    Positive differences favor sequence ML for both reported quantities.
    """
    n=len(predictions)
    if n<5:return {'status':'insufficient_sample','n':n}
    y=np.array([p['actual'] for p in predictions])
    ml=np.array([p['scores']['sequence_logistic'] for p in predictions])
    base=np.array([p['scores']['historical_frequency'] for p in predictions])
    gains=np.column_stack([((ml>=.5)==y).astype(float)-((base>=.5)==y).astype(float),
                           (base-y)**2-(ml-y)**2])
    length=min(block_length,n);rng=np.random.default_rng(42)
    starts=rng.integers(0,n-length+1,size=(repeats,int(np.ceil(n/length))))
    indices=(starts[:,:,None]+np.arange(length)).reshape(repeats,-1)[:,:n]
    means=gains[indices].mean(axis=1)
    result={'status':'diagnostic_only','n':n,'block_length':length,'bootstrap_repeats':repeats,
            'note':'Positive favors sequence ML; intervals are exploratory and unstable on small samples. No multiple-testing correction or promotion claim.'}
    for i,name in enumerate(('accuracy_gain','brier_improvement')):
        result[name]={'estimate':float(gains[:,i].mean()),'bootstrap_95':np.quantile(means[:,i],[.025,.975]).tolist()}
    return result


def evaluate_split(train,test,target):
    train=[r for r in train if r['targets'][target] is not None]
    test=[r for r in test if r['targets'][target] is not None]
    if len(train)<30 or len(test)<5 or len({r['targets'][target] for r in train})<2:
        return {'status':'insufficient_sample','train':len(train),'test':len(test)}, {}, []
    y=[r['targets'][target] for r in train]
    models={};probabilities={'historical_frequency':[],'fixed_sequence_rule':[]}
    for r in test:
        same=[t for t in train if t['features']['direction']==r['features']['direction']]
        probabilities['historical_frequency'].append((sum(t['targets'][target] for t in same)+1)/(len(same)+2))
        probabilities['fixed_sequence_rule'].append(float(fixed_rule(r['features'])))
    for name,columns in [('indicator_logistic',BASE),('sequence_logistic',BASE+SEQUENCE)]:
        model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=2000,random_state=42))
        model.fit([[r['features'][c] for c in columns] for r in train],y)
        probabilities[name]=model.predict_proba([[r['features'][c] for c in columns] for r in test])[:,1].tolist()
        models[name]={'model':model,'columns':columns}
    predictions=[{'event_id':r['id'],'time':r['time'],'target':target,'actual':r['targets'][target],
                  'scores':{name:float(p[j]) for name,p in probabilities.items()}} for j,r in enumerate(test)]
    return {'status':'evaluated','train':len(train),'test':len(test),
            'metrics':{name:metric([r['targets'][target] for r in test],p) for name,p in probabilities.items()}},models,predictions


def aged_trend_comparison(frame,records):
    if not records:return None
    anchor=records[-1];asof=len(frame)-2;age=asof-anchor['index'];direction=int(anchor['features']['direction'])
    rows=[]
    for horizon in (1,3,5,10):
        samples=[];last_exit=-1
        for event in records[:-1]:
            i=event['index'];landmark=i+age
            if int(event['features']['direction'])!=direction or landmark+horizon>=asof or landmark+1<=last_exit:continue
            if not (frame.st_direction.iloc[i+1:landmark+1]==direction).all():continue
            result=outcome(frame,landmark,direction,horizon)
            if result is not None:samples.append(result);last_exit=result['exit_index']
        n=len(samples);wins=sum(s['win'] for s in samples)
        rows.append({'horizon':horizon,'surviving_comparable_events':n,'wins':wins,'rate':wins/n if n else None,
                     'wilson_95':wilson(wins,n),'median_mae':float(np.median([s['mae'] for s in samples])) if n else None,
                     'flip_failures':sum(s['opposite_flip'] for s in samples)})
    return {'anchor_time':anchor['time'],'as_of':str(frame.Date.iloc[asof]),'trend_age_bars':age,'outcomes':rows,
            'note':'Separate descriptive landmark cohort: earlier same-direction trends surviving to the same age; next-open entry AFTER that age. This is conditional sampling, not calibrated ML. Final supplied candle excluded.'}


def research(report_path,output_root):
    source=Path(report_path);raw=source.read_bytes();report=json.loads(raw)
    frame,records=make_dataset(report)
    # Global non-overlap for evaluation; keep excluded events in the ledger.
    eligible=[];last_end=-1
    for record in records:
        if record['targets'] is None or record['index']+1<=last_end:continue
        eligible.append(record);last_end=record['label_end']
    if len(eligible)<50:raise ValueError(f'Only {len(eligible)} mature non-overlapping events; need at least 50 for this experiment')
    split=int(len(eligible)*.8);development=eligible[:split];test=eligible[split:]
    train=purged_training(development,test)
    directory=Path(output_root)/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True,exist_ok=False)
    protocol={'source_sha256':hashlib.sha256(raw).hexdigest(),'source_report':str(source.resolve()),
              'symbol':report['symbol'],'interval':report['interval'],'settings':{'supertrend':[20,2],'macd':[12,26,9]},
              'holdout_fraction':.2,'horizon':5,'target_atr':1,'stop_atr':1,
              'fixed_rule':'five_bar_move>0 AND range_break==1 AND histogram_signed>0',
              'models':'logistic C=0.1, no class weighting, fixed threshold 0.5; no parameter search',
              'purge':'train label end < first test feature start (40 bars before event)',
              'caveat':'Terminal outcomes were already seen in earlier development; this is a retrospective held-out benchmark, not a pristine preregistered or blind human trial. Indicators retain causal expanding memory beyond 40 bars.',
              'frozen_before_scoring':True}
    (directory/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    from .data_quality import quality_report
    result={'protocol':protocol,'data_quality':quality_report(frame),'events':len(records),'eligible_nonoverlapping':len(eligible),
            'train_after_purge':len(train),'purged':len(development)-len(train),'holdout':len(test),
            'holdout_start':test[0]['time'],'holdout_end':test[-1]['time'],
            'walk_forward':{},'holdout_results':{},'limitations':[
                'Small single-stock sample; no deployment promotion or tuned parameters',
                'Gross returns; no brokerage/slippage/borrow model; no portfolio equity drawdown',
                'Barrier outcomes using OHLC: ambiguous simultaneous touches excluded from barrier classification',
                'Timeout is failure to reach target within horizon, not necessarily a losing trade',
                'ML scores uncalibrated; reliability bins diagnostic only',
                'Rule baseline is an explicit algorithm, not independent human predictions',
                'Indicators not independently verified for TradingView parity',
                'Historical flip classifier does not forecast an already aged trend']}
    all_predictions=[];bundles={}
    for target in TARGETS:
        fold_predictions=[];folds=[]
        for start in range(40,len(development),15):
            valid=development[start:start+15]
            if len(valid)<5:continue
            fit=purged_training(development[:start],valid)
            summary,_,pred=evaluate_split(fit,valid,target)
            folds.append(summary);fold_predictions.extend(pred)
        result['walk_forward'][target]={'folds':folds,'pooled_metrics':{
            name:metric([p['actual'] for p in fold_predictions],[p['scores'][name] for p in fold_predictions])
            for name in (fold_predictions[0]['scores'] if fold_predictions else [])}}
        summary,models,pred=evaluate_split(train,test,target)
        result['holdout_results'][target]=summary;bundles[target]=models;all_predictions.extend(pred)
    result['paired_holdout_comparisons']={target:paired_comparison([p for p in all_predictions if p['target']==target]) for target in TARGETS}
    result['aged_trend_comparison']=aged_trend_comparison(frame,records)
    by_id={r['id']:r for r in records}
    directional=[p for p in all_predictions if p['target']=='positive_return']
    result['cost_sensitivity']={}
    for name in (directional[0]['scores'] if directional else []):
        selected=[by_id[p['event_id']]['outcomes']['5'] for p in directional if p['scores'][name]>=.5]
        result['cost_sensitivity'][name]=[{'round_trip_bps':bps,'selected_cases':len(selected),
            'mean_net_return':float(np.mean([s['directional_return']-bps/10000 for s in selected])) if selected else None,
            'net_positive_rate':sum(s['directional_return']>bps/10000 for s in selected)/len(selected) if selected else None}
            for bps in (0,10,25)]
    result['cost_sensitivity_note']='Illustrative fixed round-trip deductions on positive-score selected five-bar events, not account equity or a full execution simulation.'
    disagreements=[dict(p,sequence=by_id[p['event_id']]['sequence'],outcome=by_id[p['event_id']]['outcomes']['5'])
                   for p in all_predictions if (p['scores']['fixed_sequence_rule']>=.5)!=(p['scores']['sequence_logistic']>=.5)]
    # Historical analogue display for the latest confirmed event, not a live
    # remaining-trend forecast. Distances scale on prior events only.
    if records:
        latest=records[-1]
        prior=[r for r in eligible if r['label_end']<latest['feature_start'] and r['features']['direction']==latest['features']['direction']]
        if len(prior)>=5:
            columns=SEQUENCE
            x=np.array([[r['features'][c] for c in columns] for r in prior])
            scale=np.std(x,axis=0);scale[scale<1e-9]=1
            dist=np.sqrt(np.mean(((x-np.array([latest['features'][c] for c in columns]))/scale)**2,axis=1))
            closest=np.argsort(dist)[:min(20,len(prior))]
            similar=[prior[j] for j in closest]
            def cohort(rows):
                n=len(rows);wins=sum(r['targets']['positive_return'] for r in rows)
                return {'cases':n,'wins':wins,'rate':wins/n if n else None,'wilson_95':wilson(wins,n),
                        'median_mae':float(np.median([r['outcomes']['5']['mae'] for r in rows])) if n else None}
            result['latest_anchor_comparison']={'anchor_time':latest['time'],'broad':cohort(prior),'similar':cohort(similar),
                'neighbors':[{'time':prior[j]['time'],'distance':float(dist[j])} for j in closest],
                'note':'Same direction, nearest sequence features; descriptive retrospective comparison, not a calibrated forecast or independent validation'}
    result['deployment_review']=deployment_review(result)
    joblib.dump({'protocol':protocol,'deployment_review':result['deployment_review'],'models':bundles},directory/'research_models.joblib')
    for name,value in [('results.json',result),('event_ledger.json',records),('holdout_predictions.json',all_predictions),('disagreements.json',disagreements)]:
        (directory/name).write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8')
    lines=['# Transition experiment results','',f"Events: {len(records)}; non-overlapping eligible: {len(eligible)}; training after purge: {len(train)}; holdout: {len(test)}.",'',
           '| Target | Approach | Test cases | Accuracy | Balanced accuracy | Brier (lower better) |','|---|---|---:|---:|---:|---:|']
    for target,summary in result['holdout_results'].items():
        for name,m in summary.get('metrics',{}).items():
            balanced='N/A' if m['balanced_accuracy'] is None else f"{m['balanced_accuracy']:.3f}"
            lines.append(f"| {target} | {name} | {m['n']} | {m['accuracy']:.3f} | {balanced} | {m['brier']:.3f} |")
    lines.extend(['','## Paired uncertainty: sequence ML versus historical frequency','',
                  'Positive favors ML. Moving-block bootstrap intervals are exploratory; this is the same revealed holdout, not new evidence.'])
    for target,comparison in result['paired_holdout_comparisons'].items():
        if comparison['status']=='diagnostic_only':
            acc=comparison['accuracy_gain'];brier=comparison['brier_improvement']
            lines.append(f"- {target}: accuracy gain {100*acc['estimate']:+.1f} percentage points (95% interval {100*acc['bootstrap_95'][0]:+.1f} to {100*acc['bootstrap_95'][1]:+.1f}); Brier improvement {brier['estimate']:+.4f} (interval {brier['bootstrap_95'][0]:+.4f} to {brier['bootstrap_95'][1]:+.4f}).")
    lines.extend(['',f"Data quality: {result['data_quality']['status']}; zero-volume bars: {result['data_quality']['zero_volume_bars']}; flagged opening gaps: {len(result['data_quality']['large_opening_gaps'])}."])
    lines.extend(['','## Deployment review: RESEARCH ONLY','',
                  'No automatic promotion. Sample thresholds are engineering safeguards, not proof of trading reliability.'])
    for target,review in result['deployment_review']['targets'].items():
        lines.append(f"- {target}: {review['status']}; "+'; '.join(review['reasons']))
    lines.extend(['',*['- Required: '+v for v in result['deployment_review']['required_external_evidence']]])
    lines.extend(['','## Interpretation','',
                  'Compare each target separately. Persistence accuracy can be high merely because most trends persist; inspect balanced accuracy. Fixed-rule outputs are hard 0/1 decisions, not estimated probabilities, so their Brier values should not be described as calibrated-confidence quality.',
                  'No winner is automatically promoted. Similarity cohorts and same-age trend cohorts are descriptive and separate from the frozen holdout model comparison.',
                  'Full outputs include walk-forward fold results, uncertainty, reliability bins, illustrative cost sensitivity and disagreements with exact candle evidence.',
                  '', 'Not a live forecasting claim. All limitations and per-event predictions are saved alongside this report.','',*['- '+v for v in result['limitations']]])
    (directory/'RESULTS.md').write_text('\n'.join(lines),encoding='utf-8')
    return directory,result
