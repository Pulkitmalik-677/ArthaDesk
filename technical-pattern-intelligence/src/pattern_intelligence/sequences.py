"""Causal candle-combination evidence attached to a transition, not a forecast."""
import pandas as pd
from .chart_evidence import evidence_span


def transition_sequence(history, anchor, observations):
    end=int(anchor['index'])
    start=max(0,end-4)
    window=history.iloc[start:end+1]
    patterns=[]
    for event in observations:
        index=int(event['bar_index'])
        if event.get('source')=='price_structure' or not start<=index<=end:
            continue
        span=event.get('evidence_span') or evidence_span(event,history)
        first=int(span['start_index'])
        prior=history.iloc[max(0,first-5):first]
        trend=None
        if len(prior)>=2 and float(prior.Close.iloc[0])>0:
            trend=float(prior.Close.iloc[-1]/prior.Close.iloc[0]-1)
        direction=int(event['expected_direction'])
        aligned=None if trend is None or direction==0 else (direction*trend<0 if event.get('role','reversal')=='reversal' else direction*trend>0)
        review = event.get('candle_review') or {}
        if review:
            aligned = review['context_compatible']
        confirmation_index = review.get('confirmation_index')
        # A later confirmation annotation must not leak into a past flip briefing.
        close_review = (review.get('follow_through') if confirmation_index is not None and confirmation_index <= end
                        else 'not_known_by_flip')
        later=history.iloc[index+1:end+1]
        morphology=history.iloc[first:index+1]
        # This describes subsequent range breaks observable BY the anchor,
        # not prediction success after the anchor.
        development='unresolved'
        if direction and len(later):
            high,low=float(morphology.High.max()),float(morphology.Low.min())
            for close in later.Close:
                if close>high or close<low:
                    development='range_follow_through' if (close>high)==(direction>0) else 'range_rejected'
                    break
        patterns.append({'pattern':event.get('canonical_pattern',event['pattern']),
                         'display_name':event.get('display_name',event.get('canonical_pattern',event['pattern'])),
                         'source':event['source'],'direction':direction,
                         'pattern_start_index':first,'completion_index':index,
                         'completion_time':str(history.Date.iloc[index]),
                         'highlight_indices':list(range(first,index+1)),
                         'span_scope':span['scope'],
                         'context_indices':list(range(max(0,first-5),first)),
                         'prior_context_return':trend,'context_aligned':aligned,
                         'prior_context_state':review.get('prior_trend',{}).get('state','unavailable'),
                         'pre_existing_level_location':review.get('location','unavailable'),
                         'close_review_by_flip':close_review,
                         'relationship_to_flip':'directionally_aligned' if direction==anchor['direction'] else 'neutral' if direction==0 else 'directionally_opposed',
                         'development_by_flip':development,
                         'completes_on_flip':index==end,
                         'status':'provisional' if index==len(history)-1 else 'completed_shape',
                         'shape_score':event['shape_score'],
                         'qualification':'Rule morphology; context compatibility is descriptive, not causal or predictive evidence'})
    records=[]
    for index in range(start,end+1):
        row=history.iloc[index]
        spread=float(row.High-row.Low)
        records.append({'index':index,'time':str(row.Date),
                        'open':float(row.Open),'high':float(row.High),'low':float(row.Low),'close':float(row.Close),
                        'body_fraction':abs(float(row.Close-row.Open))/spread if spread>0 else None,
                        'close_position':float((row.Close-row.Low)/spread) if spread>0 else None})
    first,last=window.iloc[0],window.iloc[-1]
    preceding=history.iloc[start:end]
    groups={}
    for pattern in patterns:
        key=(pattern['pattern_start_index'],pattern['completion_index'])
        group=groups.setdefault(key,{'highlight_indices':pattern['highlight_indices'],'labels':[],
                                    'note':'Shared candle span, not independent votes'})
        group['labels'].append(pattern['pattern'])
    return {'anchor_index':end,'context_window_indices':list(range(start,end+1)),
            'morphology_groups':list(groups.values()),
            'candles':records,'patterns':patterns,
            'summary':{'close_to_close_return':float(last.Close/first.Close-1) if float(first.Close)>0 else None,
                       'lower_close_steps':int((window.Close.diff()<0).sum()),
                       'higher_close_steps':int((window.Close.diff()>0).sum()),
                       'flip_close_below_previous_four_lows':bool(last.Close<preceding.Low.min()) if len(preceding) else None,
                       'flip_close_above_previous_four_highs':bool(last.Close>preceding.High.max()) if len(preceding) else None},
            'note':'Five candles ending at the event. Individual morphology spans may begin earlier. Context, completion and future outcomes are separate. Supporting/conflicting patterns are retained; no best label is forced.'}
