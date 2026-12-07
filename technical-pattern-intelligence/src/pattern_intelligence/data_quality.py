"""Validate candle geometry before inference; never repair prices silently."""
import numpy as np
import pandas as pd


def validate_candles(frame):
    required={'Date','Open','High','Low','Close','Volume'}
    if not required.issubset(frame.columns):
        raise ValueError('Missing candle columns: '+', '.join(sorted(required-set(frame.columns))))
    if frame.empty:raise ValueError('Candle history is empty')
    dates=pd.to_datetime(frame.Date,errors='coerce',utc=True)
    if dates.isna().any() or dates.duplicated().any() or not dates.is_monotonic_increasing:
        raise ValueError('Candle timestamps must be valid, unique and increasing')
    numeric=frame[['Open','High','Low','Close','Volume']].to_numpy(dtype=float)
    if not np.isfinite(numeric).all():raise ValueError('Candle prices/volume must be finite')
    if (numeric[:,:4]<=0).any():raise ValueError('Equity/index prices must be positive')
    if (numeric[:,4]<0).any():raise ValueError('Volume cannot be negative')
    bad=(frame.High<frame[['Open','Close','Low']].max(axis=1)) | (frame.Low>frame[['Open','Close','High']].min(axis=1))
    if bad.any():raise ValueError(f'Invalid OHLC geometry at row positions {np.flatnonzero(bad)[:5].tolist()}')


def quality_report(frame):
    validate_candles(frame)
    gap=frame.Open/frame.Close.shift()-1
    positions=np.flatnonzero(gap.abs().to_numpy()>.20)
    return {'status':'review_required' if len(positions) or (frame.Volume==0).any() else 'basic_checks_passed',
            'zero_volume_bars':int((frame.Volume==0).sum()),
            'large_opening_gaps':[{'index':int(i),'time':str(frame.Date.iloc[i]),'fraction':float(gap.iloc[i])} for i in positions],
            'policy':'Absolute opening gap >20% is a review flag, not proof of a split or bad price. Do not auto-correct it.',
            'unverified':['Corporate-action adjustment consistency','Exchange-session coverage and missing bars','Final candle completion and feed freshness']}
