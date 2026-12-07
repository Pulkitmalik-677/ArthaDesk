"""One causal implementation shared by chart overlays and filter experiments."""
import talib
from .momentum import indicators


def trend_indicators(data):
    frame=indicators(data)
    for length in (50,200):
        frame[f'ema_{length}']=frame.Close.ewm(span=length,adjust=False,min_periods=length).mean()
    frame['adx_14']=talib.ADX(frame.High.to_numpy(dtype=float),frame.Low.to_numpy(dtype=float),frame.Close.to_numpy(dtype=float),timeperiod=14)
    return frame


def filter_flags(row,direction):
    return {'supertrend_only':True,
            'macd_aligned':bool(direction*row.macd_histogram>0),
            'ema50_aligned':bool(direction*(row.Close-row.ema_50)>0),
            'ema200_aligned':bool(direction*(row.Close-row.ema_200)>0),
            'adx25':bool(row.adx_14>=25),
            'macd_ema50_adx25':bool(direction*row.macd_histogram>0 and direction*(row.Close-row.ema_50)>0 and row.adx_14>=25)}
