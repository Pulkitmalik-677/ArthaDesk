"""Small development-only model selection experiment; never auto-deployed."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .transition_research import BASE, SEQUENCE, TARGETS, make_dataset, metric, purged_training

# Fixed small candidate set, not an open-ended search on the revealed holdout.
CANDIDATES=('historical_frequency','original_sequence','regularized_sequence',
            'direction_normalized','conservative_blend')


def vector(row, normalized=False):
    values=[row['features'][c] for c in BASE+SEQUENCE]
    if normalized and row['features']['direction']<0:
        values[(BASE+SEQUENCE).index('close_location')]=1-row['features']['close_location']
    return values


def fit_candidate(train,target,name):
    if name not in CANDIDATES:raise ValueError('Unknown candidate')
    rows=[r for r in train if r['targets'][target] is not None]
    y=[r['targets'][target] for r in rows]
    if len(rows)<30 or len(set(y))<2:raise ValueError('Insufficient training classes or examples')
    rates={d:(sum(r['targets'][target] for r in rows if r['features']['direction']==d)+1)/
             (sum(r['features']['direction']==d for r in rows)+2) for d in (-1,1)}
    normalized=name in ('direction_normalized','conservative_blend')
    model=None
    if name!='historical_frequency':
        model=make_pipeline(StandardScaler(),LogisticRegression(
            C=.1 if name=='original_sequence' else .01,max_iter=2000,random_state=42))
        model.fit([vector(r,normalized) for r in rows],y)
    return {'name':name,'model':model,'rates':rates,'normalized':normalized}


def predict_candidate(bundle,rows):
    # This function reads features only; test targets are never a model input.
    prior=np.array([bundle['rates'][r['features']['direction']] for r in rows])
    if bundle['model'] is None:return prior
    probability=bundle['model'].predict_proba([vector(r,bundle['normalized']) for r in rows])[:,1]
    return .5*probability+.5*prior if bundle['name']=='conservative_blend' else probability


def select_candidate(development,target):
    predictions={name:[] for name in CANDIDATES};folds=[]
    for start in range(40,len(development),15):
        valid=[r for r in development[start:start+15] if r['targets'][target] is not None]
        if len(valid)<5:continue
        train=purged_training(development[:start],valid)
        usable=[r for r in train if r['targets'][target] is not None]
        if len(usable)<30 or len({r['targets'][target] for r in usable})<2:continue
        folds.append({'train_ids':[r['id'] for r in usable],'validation_ids':[r['id'] for r in valid],
                      'maximum_training_label_end':max(r['label_end'] for r in usable),
                      'minimum_validation_feature_start':min(r['feature_start'] for r in valid)})
        for name in CANDIDATES:
            bundle=fit_candidate(usable,target,name)
            probabilities=predict_candidate(bundle,valid)
            predictions[name].extend({'id':r['id'],'actual':r['targets'][target],'score':float(p)} for r,p in zip(valid,probabilities))
    scores={name:metric([p['actual'] for p in rows],[p['score'] for p in rows]) for name,rows in predictions.items() if rows}
    if not scores:return {'status':'insufficient_development_data','selected':None,'folds':folds},predictions
    # Probability quality may not be traded away for a nicer hit rate.
    ceiling=min(scores['historical_frequency']['brier'],scores['original_sequence']['brier'])
    qualified=[name for name in CANDIDATES if scores[name]['brier']<=ceiling+1e-12]
    selected=max(qualified,key=lambda name:(scores[name]['accuracy'],
                 scores[name]['balanced_accuracy'] if scores[name]['balanced_accuracy'] is not None else 0,
                 -scores[name]['brier'],-CANDIDATES.index(name)))
    return {'status':'selected_on_development_only','selected':selected,'metrics':scores,
            'probability_error_ceiling':ceiling,'qualified_candidates':qualified,'folds':folds},predictions


def improve(report_path,output_root):
    raw=Path(report_path).read_bytes();report=json.loads(raw)
    directory=Path(output_root)/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True,exist_ok=False)
    protocol={'source_sha256':hashlib.sha256(raw).hexdigest(),'candidates':CANDIDATES,
        'selection':'Earlier expanding purged folds only. Maximize accuracy subject to Brier no worse than BOTH original sequence and historical frequency; tie-break balanced accuracy then lower Brier.',
        'threshold':.5,'holdout_fraction':.2,'parameter_search':'C=0.1 original; C=0.01 alternatives; fixed 50/50 blend; no indicator or threshold tuning',
        'caveat':'The final holdout has already been inspected in previous work. This is a retrospective comparison, not fresh independent evidence.',
        'promotion_allowed':False}
    (directory/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    _,records=make_dataset(report)
    eligible=[];last_end=-1
    for r in records:
        if r['targets'] is None or r['index']+1<=last_end:continue
        eligible.append(r);last_end=r['label_end']
    if len(eligible)<50:raise ValueError('At least 50 mature non-overlapping events are required')
    split=int(len(eligible)*.8);development=eligible[:split];holdout=eligible[split:]
    # Purge before model selection too: no development outcome overlaps holdout context.
    development=purged_training(development,holdout)
    result={'protocol':protocol,'development_events':len(development),'holdout_events':len(holdout),'targets':{}}
    models={};predictions={};development_predictions={}
    for target in TARGETS:
        selection,dev_predictions=select_candidate(development,target)
        development_predictions[target]=dev_predictions
        result['targets'][target]={'selection':selection}
        if selection['selected'] is None:continue
        # Freeze selection on disk BEFORE computing any final evaluation metrics.
        (directory/f'{target}_selection.json').write_text(json.dumps(selection,indent=2),encoding='utf-8')
        valid=[r for r in holdout if r['targets'][target] is not None]
        if not valid:continue
        names=list(dict.fromkeys(('historical_frequency','original_sequence',selection['selected'])))
        models[target]={name:fit_candidate(development,target,name) for name in names}
        p={name:predict_candidate(model,valid) for name,model in models[target].items()}
        result['targets'][target]['holdout_metrics']={name:metric([r['targets'][target] for r in valid],values) for name,values in p.items()}
        y=np.array([r['targets'][target] for r in valid])
        for name,values in p.items():
            predicted=values>=.5
            result['targets'][target]['holdout_metrics'][name]['confusion']={
                'true_positive':int(((y==1)&predicted).sum()),'true_negative':int(((y==0)&~predicted).sum()),
                'false_positive':int(((y==0)&predicted).sum()),'false_negative':int(((y==1)&~predicted).sum())}
            result['targets'][target]['holdout_metrics'][name]['single_class_predictions']=bool(predicted.all() or not predicted.any())
        predictions[target]=[{'id':r['id'],'time':r['time'],'actual':r['targets'][target],
            'scores':{name:float(values[j]) for name,values in p.items()}} for j,r in enumerate(valid)]
    for name,value in [('results.json',result),('predictions.json',predictions),('development_predictions.json',development_predictions)]:
        (directory/name).write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8')
    joblib.dump({'protocol':protocol,'models':models},directory/'research_candidates.joblib')
    lines=['# Development-selected model comparison','',protocol['caveat'],
           f"Development: {len(development)} events after purge; revealed holdout: {len(holdout)} events.",'',
           '| Target | Selected using development only | Approach | Holdout accuracy | Balanced accuracy | Brier |',
           '|---|---|---|---:|---:|---:|']
    for target,value in result['targets'].items():
        for name,m in value.get('holdout_metrics',{}).items():
            balanced='N/A' if m['balanced_accuracy'] is None else f"{m['balanced_accuracy']:.3f}"
            lines.append(f"| {target} | {value['selection']['selected']} | {name} | {m['accuracy']:.1%} | {balanced} | {m['brier']:.4f} |")
    lines.extend(['','No automatic promotion. All candidate development results and fold boundaries are saved, including losing candidates. A simpler historical baseline may legitimately win.',
        'No independently reviewed chart recognition accuracy is evaluated here: targets concern outcomes after a Supertrend transition.',
        'The selected model still needs untouched prospective validation. Improvements on this revealed holdout are retrospective only.'])
    lines.extend(['','## Class-by-class check',''])
    for target,value in result['targets'].items():
        selected=value['selection']['selected'];m=value.get('holdout_metrics',{}).get(selected)
        if m:
            c=m['confusion']
            lines.append(f"- {target}, {selected}: TP {c['true_positive']}, TN {c['true_negative']}, FP {c['false_positive']}, FN {c['false_negative']}. Single-class predictions: {m['single_class_predictions']}.")
    (directory/'RESULTS.md').write_text('\n'.join(lines),encoding='utf-8')
    return directory,result
