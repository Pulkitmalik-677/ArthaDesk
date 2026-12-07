"""Fixed-protocol ATR bracket replay. Descriptive research, no order execution."""
from __future__ import annotations

import numpy as np

from .trend_filters import filter_flags, trend_indicators

RULE_NAMES = ('supertrend_only','macd_aligned','ema50_aligned','ema200_aligned',
              'adx25','macd_ema50_adx25','vwap20_aligned','macd_vwap20_aligned')


def replay_filters(row, direction):
    flags = filter_flags(row, direction)
    vwap = row.get('replay_vwap20', np.nan)
    flags['vwap20_aligned'] = bool(np.isfinite(vwap) and direction*(row.Close-vwap)>0)
    flags['macd_vwap20_aligned'] = flags['macd_aligned'] and flags['vwap20_aligned']
    return flags


def replay_bracket(frame, index, direction, horizon=10, stop_atr=1., target_atr=2., cost_bps=20.):
    """Freeze signal ATR; enter next open; reject an incomplete outcome window.

    Gap exits use the observed open. An intrabar stop/target collision uses the
    stop because OHLC cannot establish which level traded first.
    """
    if direction not in (-1, 1) or horizon < 1 or stop_atr <= 0 or target_atr <= 0 or cost_bps < 0:
        raise ValueError('Invalid replay settings')
    end = index + horizon
    if index < 0 or end >= len(frame)-1:
        return None
    atr = float(frame.event_atr.iloc[index])
    entry = float(frame.Open.iloc[index+1])
    if not np.isfinite(atr) or atr <= 0 or entry <= 0:
        return None
    stop = entry-direction*stop_atr*atr
    target = entry+direction*target_atr*atr
    if min(stop, target) <= 0:
        return None
    exit_index, exit_price, reason = end, float(frame.Close.iloc[end]), 'time_exit'
    ambiguous = False
    for i in range(index+1, end+1):
        row = frame.iloc[i]
        opening = float(row.Open)
        stop_gap = opening <= stop if direction > 0 else opening >= stop
        target_gap = opening >= target if direction > 0 else opening <= target
        if stop_gap or target_gap:
            exit_index, exit_price, reason = i, opening, 'stop_gap' if stop_gap else 'target_gap'
            break
        stop_hit = row.Low <= stop if direction > 0 else row.High >= stop
        target_hit = row.High >= target if direction > 0 else row.Low <= target
        if stop_hit or target_hit:
            ambiguous = bool(stop_hit and target_hit)
            exit_index, exit_price, reason = i, stop if stop_hit else target, 'stop' if stop_hit else 'target'
            break
    gross = direction*(exit_price/entry-1)
    path = frame.iloc[index+1:exit_index+1]
    # Exit-bar extremes may occur after an intrabar exit; keep them as bounds.
    mae = max(0., 1-float(path.Low.min())/entry) if direction > 0 else max(0., float(path.High.max())/entry-1)
    mfe = max(0., float(path.High.max())/entry-1) if direction > 0 else max(0., 1-float(path.Low.min())/entry)
    return {'signal_index': index, 'entry_index': index+1, 'exit_index': exit_index,
            'signal_time': str(frame.Date.iloc[index]), 'entry_time': str(frame.Date.iloc[index+1]),
            'exit_time': str(frame.Date.iloc[exit_index]), 'direction': direction,
            'entry': entry, 'exit': exit_price, 'signal_atr': atr, 'stop': stop, 'target': target,
            'exit_reason': reason, 'ambiguous_bar_stop_first': ambiguous,
            'gross_return': float(gross), 'net_return': float(gross-cost_bps/10000),
            'mae_upper_bound': float(mae), 'mfe_upper_bound': float(mfe),
            'holding_bars': exit_index-index}


def summarize(trades, include_equity=True):
    returns = np.asarray([t['net_return'] for t in trades], dtype=float)
    n = len(returns)
    if not n:
        return {'cases': 0, 'net_win_rate': None, 'mean_net_return': None,
                'profit_factor': None, 'max_trade_sequence_drawdown': None,
                'target_exits': 0, 'stop_exits': 0, 'time_exits': 0, 'ambiguous_bars': 0}
    gains, losses = float(returns[returns>0].sum()), float(-returns[returns<0].sum())
    drawdown = None
    if include_equity:
        # A catastrophic short gap may lose more than the assumed capital.
        # Equity cannot become negative and later recover through multiplication.
        equity = np.r_[1., np.cumprod(np.maximum(0., 1+returns))]
        drawdown = float((1-equity/np.maximum.accumulate(equity)).max())
    return {'cases': n, 'net_win_rate': float((returns>0).mean()),
            'mean_net_return': float(returns.mean()), 'median_net_return': float(np.median(returns)),
            'profit_factor': gains/losses if losses else None,
            'max_trade_sequence_drawdown': drawdown,
            'target_exits': sum(t['exit_reason'].startswith('target') for t in trades),
            'stop_exits': sum(t['exit_reason'].startswith('stop') for t in trades),
            'time_exits': sum(t['exit_reason']=='time_exit' for t in trades),
            'ambiguous_bars': sum(t['ambiguous_bar_stop_first'] for t in trades)}


def evaluate_strategy(data, allow_vwap=True):
    frame = trend_indicators(data)
    # Match the dashboard's rolling VWAP, not an invented index/session volume.
    frame['replay_vwap20'] = np.nan
    if allow_vwap and 'Volume' in frame:
        volume = frame.Volume.rolling(20, min_periods=20).sum().replace(0, np.nan)
        typical = (frame.High+frame.Low+frame.Close)/3
        frame['replay_vwap20'] = (typical*frame.Volume).rolling(20, min_periods=20).sum()/volume
    universe, reserved_until = [], -1
    # Reserve a full ten-bar window for every accepted baseline event. Filters
    # select from the same universe; early exits never add extra opportunities.
    for i in range(200, len(frame)-11):
        direction = int(frame.st_direction.iloc[i])
        if direction == int(frame.st_direction.iloc[i-1]) or i+1 <= reserved_until:
            continue
        trade = replay_bracket(frame, i, direction)
        if trade is None:
            continue
        trade['filters'] = replay_filters(frame.iloc[i], direction)
        vwap = frame.replay_vwap20.iloc[i]
        trade['rolling_vwap20_at_signal'] = float(vwap) if np.isfinite(vwap) else None
        universe.append(trade)
        reserved_until = i+10
    cut = int(len(universe)*.8)
    rules = RULE_NAMES
    folds = []
    for fold in range(5):
        start, end = len(universe)*fold//5, len(universe)*(fold+1)//5
        sample = universe[start:end]
        folds.append({'fold': fold+1, 'first_event': sample[0]['signal_time'] if sample else None,
                      'last_event': sample[-1]['signal_time'] if sample else None,
                      'rules': {rule: summarize([t for t in sample if t['filters'][rule]]) for rule in rules}})
    return {'bars': len(frame), 'first_bar': str(frame.Date.iloc[0]), 'last_bar': str(frame.Date.iloc[-1]),
            'eligible_events': len(universe), 'final_slice_events': len(universe[cut:]),
            'full': {rule: summarize([t for t in universe if t['filters'][rule]]) for rule in rules},
            'final_slice': {rule: summarize([t for t in universe[cut:] if t['filters'][rule]]) for rule in rules},
            'chronological_blocks': folds, 'ledger': universe}
