"""Causal event research baseline. No calibrated forecasts or parameter search."""
import hashlib
import numpy as np
import pandas as pd
from .data_quality import validate_candles, quality_report


def wilder_atr(frame, length):
    """Wilder true-range average, seeded from the first complete window."""
    previous = frame.Close.shift()
    tr = pd.concat([frame.High-frame.Low, (frame.High-previous).abs(),
                    (frame.Low-previous).abs()], axis=1).max(axis=1)
    atr = np.full(len(frame), np.nan)
    if len(frame) >= length:
        atr[length-1] = tr.iloc[:length].mean()
        for index in range(length, len(frame)):
            atr[index] = (atr[index-1]*(length-1) + tr.iloc[index])/length
    return pd.Series(atr, index=frame.index)


def indicators(data, atr_length=20, multiplier=2., fast=12, slow=26, signal=9):
    validate_candles(data)
    if atr_length<2 or multiplier<=0 or not 0<fast<slow or signal<1:
        raise ValueError('Invalid indicator parameters')
    frame=data.reset_index(drop=True).copy()
    atr=wilder_atr(frame,atr_length).to_numpy()
    upper=((frame.High+frame.Low)/2+multiplier*atr).to_numpy()
    lower=((frame.High+frame.Low)/2-multiplier*atr).to_numpy()
    direction=np.zeros(len(frame),dtype=int)
    line=np.full(len(frame),np.nan)
    for i in range(atr_length-1,len(frame)):
        if i==atr_length-1: direction[i]=-1
        else:
            if not (upper[i]<upper[i-1] or frame.Close.iloc[i-1]>upper[i-1]):upper[i]=upper[i-1]
            if not (lower[i]>lower[i-1] or frame.Close.iloc[i-1]<lower[i-1]):lower[i]=lower[i-1]
            direction[i]=(1 if frame.Close.iloc[i]>upper[i] else -1) if direction[i-1]<0 else (-1 if frame.Close.iloc[i]<lower[i] else 1)
        line[i]=lower[i] if direction[i]>0 else upper[i]
    frame['event_atr']=atr
    frame['supertrend']=line
    frame['st_direction']=direction
    frame['macd']=frame.Close.ewm(span=fast,adjust=False,min_periods=slow).mean()-frame.Close.ewm(span=slow,adjust=False,min_periods=slow).mean()
    frame['macd_signal']=frame.macd.ewm(span=signal,adjust=False,min_periods=signal).mean()
    frame['macd_histogram']=frame.macd-frame.macd_signal
    return frame


def weighted_price(frame):
    volume=frame.Volume.clip(lower=0)
    if volume.sum()<=0:return None
    return float((((frame.High+frame.Low+frame.Close)/3)*volume).sum()/volume.sum())


def outcome(frame,index,direction,horizon):
    end=index+horizon
    if end>=len(frame)-1:return None
    entry=float(frame.Open.iloc[index+1])
    if entry<=0:return None
    path=frame.iloc[index+1:end+1]
    favorable=(path.High.max()/entry-1) if direction>0 else (1-path.Low.min()/entry)
    adverse=(1-path.Low.min()/entry) if direction>0 else (path.High.max()/entry-1)
    ret=direction*(float(path.Close.iloc[-1])/entry-1)
    return {'exit_index':end,'directional_return':float(ret),'win':bool(ret>0),
            'mae':float(max(0,adverse)),'mfe':float(max(0,favorable)),
            'opposite_flip':bool((path.st_direction==-direction).any())}


def age_matched_outcomes(frame, confirmed, anchor, age, horizons=(1, 3, 5, 10)):
    """Compare today's trend age with earlier, still-active same-direction flips.

    Every sampled outcome must mature before the current anchor. This is a
    descriptive survivor cohort, never a fitted probability forecast.
    """
    if anchor is None or age < 0:
        return []
    rows = []
    for horizon in horizons:
        samples = []
        last_exit = -1
        for event in confirmed:
            if event['index'] >= anchor['index'] or event['direction'] != anchor['direction']:
                continue
            if event['macd_aligned'] != anchor['macd_aligned']:
                continue
            at_age = event['index'] + age
            if at_age + horizon >= anchor['index'] or at_age + 1 <= last_exit:
                continue
            if not (frame.st_direction.iloc[event['index']:at_age+1] == event['direction']).all():
                continue
            result = outcome(frame, at_age, event['direction'], horizon)
            if result is not None:
                samples.append(result)
                last_exit = result['exit_index']
        n = len(samples)
        wins = sum(item['win'] for item in samples)
        rows.append({
            'horizon_bars': horizon,
            'trend_age_bars': age,
            'cases': n,
            'wins': wins,
            'success_rate': wins / n if n else None,
            'median_return': float(np.median([item['directional_return'] for item in samples])) if n else None,
            'median_mae': float(np.median([item['mae'] for item in samples])) if n else None,
            'p90_mae': float(np.quantile([item['mae'] for item in samples], .9)) if n else None,
            'opposite_flip_failures': sum(item['opposite_flip'] for item in samples),
            'evidence': 'insufficient_sample' if n < 20 else 'exploratory',
        })
    return rows


def analyse_momentum(data,symbol,interval):
    frame=indicators(data)
    events=[]
    for i in range(20,len(frame)):
        direction=int(frame.st_direction.iloc[i])
        if direction==int(frame.st_direction.iloc[i-1]):continue
        hist=frame.macd_histogram.iloc[i]
        identity=f'{symbol}|{interval}|{frame.Date.iloc[i]}|{direction}|20|2|12|26|9'
        events.append({'id':hashlib.sha256(identity.encode()).hexdigest()[:20],
                       'index':i,'time':str(frame.Date.iloc[i]),'direction':direction,
                       'state':'provisional' if i==len(frame)-1 else 'confirmed_close',
                       'supertrend':float(frame.supertrend.iloc[i]),'atr':float(frame.event_atr.iloc[i]),
                       'macd_aligned':None if pd.isna(hist) else bool(direction*hist>0),
                       'macd_histogram':None if pd.isna(hist) else float(hist)})
    confirmed=[e for e in events if e['state']=='confirmed_close']
    anchor=confirmed[-1] if confirmed else None
    end=len(frame)-2
    last=frame.iloc[end] if end>=0 else None
    current=None
    if anchor and last is not None:
        hist=last.macd_histogram
        current={'anchor_event':anchor,'bars_since_transition':end-anchor['index'],
                 'as_of':str(last.Date),'direction':int(last.st_direction),
                 'supertrend':float(last.supertrend),'event_anchored_vwap':weighted_price(frame.iloc[anchor['index']:end+1]),
                 'macd_histogram':None if pd.isna(hist) else float(hist),
                 'macd_aligned':None if pd.isna(hist) else bool(last.st_direction*hist>0)}
    # Session VWAP requires an explicit market-session interpretation. Support
    # regular-session NSE/BSE date grouping only; do not guess for other venues.
    session_vwap=None
    if last is not None and interval in {'3m','5m','15m','1h'} and (symbol.endswith(('.NS','.BO')) or symbol=='^NSEI'):
        dates=pd.to_datetime(frame.Date,utc=True).dt.tz_convert('Asia/Kolkata').dt.date
        session_vwap=weighted_price(frame.iloc[:end+1].loc[dates.iloc[:end+1]==dates.iloc[end]])
    stats=[]
    if anchor:
        for horizon in (1,3,5,10):
            samples=[];last_exit=-1
            for event in confirmed:
                i=event['index']
                if i+horizon>=anchor['index'] or i+1<=last_exit or event['direction']!=anchor['direction']:continue
                # Freeze the comparison cohort at event time, not current hindsight.
                if event['macd_aligned']!=anchor['macd_aligned']:continue
                result=outcome(frame,i,event['direction'],horizon)
                if result is not None:samples.append(result);last_exit=result['exit_index']
            n=len(samples)
            wins=sum(s['win'] for s in samples)
            interval_95=None
            if n:
                p=wins/n;z=1.96;den=1+z*z/n
                center=(p+z*z/(2*n))/den
                half=z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
                interval_95=[0. if wins==0 else float(max(0,center-half)),
                             1. if wins==n else float(min(1,center+half))]
            stats.append({'horizon_bars':horizon,'cases':n,'wins':sum(s['win'] for s in samples),
                          'success_rate':sum(s['win'] for s in samples)/n if n else None,
                          'success_rate_wilson_95':interval_95,
                          'return_quantiles':{'p10':float(np.quantile([s['directional_return'] for s in samples],.1)),
                                              'p50':float(np.median([s['directional_return'] for s in samples])),
                                              'p90':float(np.quantile([s['directional_return'] for s in samples],.9))} if n else None,
                          'opposite_flip_failures':sum(s['opposite_flip'] for s in samples),
                          'median_return':float(np.median([s['directional_return'] for s in samples])) if n else None,
                          'median_mae':float(np.median([s['mae'] for s in samples])) if n else None,
                          'p90_mae':float(np.quantile([s['mae'] for s in samples],.9)) if n else None,
                          'median_mfe':float(np.median([s['mfe'] for s in samples])) if n else None,
                          'evidence':'insufficient_sample' if n<20 else 'exploratory'})
    age_matched = age_matched_outcomes(frame, confirmed, anchor, current['bars_since_transition']) if current else []
    return {'version':'event-baseline-v2','settings':{'supertrend':[20,2],'macd':[12,26,9]},
            'data_quality':quality_report(data),
            'current':current,'session_vwap':session_vwap,'events':events,'historical_outcomes':stats,
            'age_matched_outcomes':age_matched,
            'coverage':{'bars':len(frame),'from':str(frame.Date.iloc[0]),'to':str(frame.Date.iloc[-1])},
            'provisional_transition':events[-1] if events and events[-1]['state']=='provisional' else None,
            'forecast_probability':None,
            'policy':'Wilder ATR seeded with first 20 true ranges; EMA seeded from first close with warmup. Initial bearish state is not a flip. Last supplied candle excluded from confirmation and outcomes. Entry next open; fixed-horizon close exit; gross returns, no costs. Prior cohort: same stock/timeframe, flip direction and event-time MACD alignment; nonoverlapping per horizon, exits before current anchor. MAE is adverse excursion, not portfolio drawdown. Wilson intervals are descriptive binomial approximations; serial market dependence is not removed by non-overlapping horizons. Return quantiles are empirical, not forecast intervals.',
            'limitations':['No TradingView numerical parity claim yet','No calibrated prediction or optimisation yet',
                           'Age-matched survivor cohorts can be sparse and remain descriptive, not forecasts',
                           'Session VWAP only for supported Indian regular-session symbols; other venues return null',
                           'Loaded history only, not guaranteed ten years; adjusted-data/session quality not independently verified']}
