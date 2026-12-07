"""Ten-bar morphology comparison and backward-only same-scrip event study.

Observed frequency is not calibrated forecast confidence. No trades executed.
"""
from math import sqrt
from .pattern_names import display_pattern_name
from .candlestick_review import outcome_summary


def window_analysis(history, events, window=10, horizon=5):
    start=max(0,len(history)-window)
    candles=[e for e in events if e.get('source')!='price_structure']
    groups={}
    for event in candles:
        if event['bar_index']>=start:
            key=(event.get('canonical_pattern',event['pattern']),event['expected_direction'])
            groups.setdefault(key,[]).append(event)
    rows=[]
    for (name,direction), matches in groups.items():
        best=max(matches,key=lambda e: .58*e['shape_score']+.42*e['context_score'])
        previous=[]
        adverse=[]
        comparable=[]
        comparable_adverse=[]
        review=best.get('candle_review') or {}
        signature=review.get('context_signature')
        last_exit=-1
        if direction:
            for event in sorted(candles,key=lambda e:e['bar_index']):
                i=event['bar_index']
                if event.get('canonical_pattern',event['pattern'])!=name or event['expected_direction']!=direction:
                    continue
                entry,exit_=i+1,i+horizon
                # All outcomes must precede the inspected window; the final
                # unverified candle is therefore never an outcome observation.
                if exit_>=start or entry<=last_exit: continue
                price=float(history.iloc[entry]['Open'])
                if price<=0: continue
                change=direction*(float(history.iloc[exit_]['Close'])/price-1)
                previous.append(change)
                mae=None
                if {'High','Low'}.issubset(history.columns):
                    holding=history.iloc[entry:exit_+1]
                    mae=max(0., 1-float(holding.Low.min())/price if direction>0 else float(holding.High.max())/price-1)
                    adverse.append(mae)
                if signature is not None and (event.get('candle_review') or {}).get('context_signature')==signature:
                    comparable.append(change)
                    if mae is not None: comparable_adverse.append(mae)
                last_exit=exit_
        n=len(previous)
        wins=sum(value>0 for value in previous)
        rate=wins/n if n else None
        bounds=None
        if n:
            z=1.96; denominator=1+z*z/n
            center=(rate+z*z/(2*n))/denominator
            margin=z*sqrt(rate*(1-rate)/n+z*z/(4*n*n))/denominator
            bounds=[round(center-margin,4),round(center+margin,4)]
        rows.append({'pattern':name,'display_name':display_pattern_name(name),'direction':direction,
                     'best_event_time':best['chart_time'],
                     'fit_score':round(100*(.58*best['shape_score']+.42*best['context_score']),2),
                     'shape_score':best['shape_score'],'context_score':best['context_score'],
                     'hits':[any(e['bar_index']==i for e in matches) for i in range(start,len(history))],
                     'sample_size':n,'wins':wins,'observed_success_rate':rate,'wilson_95':bounds,
                     'mean_directional_return':sum(previous)/n if n else None,
                     'non_positive_outcomes':n-wins,
                     'median_adverse_excursion':outcome_summary(previous,adverse)['median_adverse_excursion'],
                     'prior_context':review.get('prior_trend',{}).get('state','unavailable'),
                     'context_compatible':review.get('context_compatible'),
                     'location':review.get('location','unavailable'),
                     'same_context':outcome_summary(comparable,comparable_adverse) if signature and direction else None,
                     'evidence_status':'not_directional' if not direction else 'insufficient_sample' if n<20 else 'exploratory',
                     'latest_match_provisional':any(e['bar_index']==len(history)-1 for e in matches)})
    rows.sort(key=lambda row:row['fit_score'],reverse=True)
    return {'window_bars':len(history)-start,'start_index':start,'horizon_bars':horizon,
            'dates':[str(value) for value in history.iloc[start:]['Date']], 'rows':rows,
            'definition':'Success = signed return > 0 from next candle open to the fifth subsequent candle close, before costs. Zero return is not a win. Same symbol/timeframe and exact pattern/direction only. Non-overlapping outcomes per pattern; all exits precede the current 10-bar window.',
            'warning':'Fit is a heuristic, not probability. All-shape frequencies and same-prior-trend/level-location samples are separate; neither is out-of-sample performance. Samples use the same symbol/timeframe and exclude overlapping outcomes per pattern. Adverse excursion is the largest against-direction wick move in the five-bar holding window, not portfolio drawdown. Costs and multiple-testing adjustment are absent. Neutral patterns have no directional success rate. Thresholds are project research choices, not numerical rules from the book.'}
