"""Descriptive, causal context. No extra votes or fabricated probabilities."""
import numpy as np
from .momentum import indicators


def technical_context(data):
    frame=indicators(data)
    if len(frame)<42:return {'status':'insufficient_history','required_bars':42}
    i=len(frame)-2;row=frame.iloc[i];prior=frame.iloc[i-20:i]
    window=frame.Close.iloc[i-20:i+1]
    travel=float(window.diff().abs().sum())
    efficiency=abs(float(window.iloc[-1]-window.iloc[0]))/travel if travel else 0.
    atr=float(row.event_atr)
    support=float(prior.Low.min());resistance=float(prior.High.max())
    direction=int(row.st_direction)
    mean_volume=float(prior.Volume.mean())
    ratio=float(row.Volume/mean_volume) if mean_volume>0 and row.Volume>0 else None
    histogram_change=float(row.macd_histogram-frame.macd_histogram.iloc[i-1])
    return {'status':'descriptive_only','as_of':str(row.Date),'excluded_final_bar':True,
        'trend_direction':direction,'efficiency_20':efficiency,
        'prior_20_bar_support':support,'prior_20_bar_resistance':resistance,
        'close_beyond_prior_range':'above' if row.Close>resistance else 'below' if row.Close<support else 'inside',
        'distance_to_supertrend_atr':float(abs(row.Close-row.supertrend)/atr) if atr>0 else None,
        'atr_fraction':float(atr/row.Close),
        'relative_volume_prior_20':ratio,
        'macd_histogram_change':histogram_change,
        'histogram_strengthening_in_trend_direction':bool(direction*histogram_change>0),
        'notes':['Range levels exclude the analysed candle; they are not guaranteed support/resistance.',
                 'Efficiency near zero describes a choppy path; near one a directional path. No learned threshold.',
                 'Relative volume is not adjusted for intraday time-of-day seasonality.',
                 'Final supplied candle excluded conservatively; no exchange-calendar completion verification.',
                 'These contextual features have not demonstrated incremental predictive accuracy.']}
