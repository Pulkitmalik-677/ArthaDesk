import pandas as pd
import pytest
from pattern_intelligence.strategy_replay import evaluate_strategy, replay_bracket, replay_filters, summarize


def bars():
    return pd.DataFrame({'Date':pd.date_range('2024-01-01',periods=8),
                         'Open':100.,'High':100.5,'Low':99.5,'Close':100.,'event_atr':1.})


def test_collision_is_stop_first_and_cost_is_applied():
    frame=bars()
    frame.loc[1,['High','Low']]=[103.,98.]
    trade=replay_bracket(frame,0,1,horizon=3)
    assert trade['exit']==99 and trade['exit_reason']=='stop'
    assert trade['ambiguous_bar_stop_first']
    assert trade['net_return']==pytest.approx(-.012)


def test_stop_gap_can_exceed_one_atr_and_short_target_gap():
    frame=bars()
    frame.loc[2,['Open','High','Low','Close']]=[95.,96.,94.,95.]
    long=replay_bracket(frame,0,1,horizon=3)
    short=replay_bracket(frame,0,-1,horizon=3)
    assert long['exit']==95 and long['exit_reason']=='stop_gap'
    assert short['exit']==95 and short['exit_reason']=='target_gap'


def test_excludes_final_unverified_bar_and_future_values_do_not_change_exit():
    frame=bars()
    frame.loc[1,'High']=103.
    first=replay_bracket(frame,0,1,horizon=3)
    frame.loc[4:,['Open','High','Low','Close']]=1000.
    assert replay_bracket(frame,0,1,horizon=3)==first
    assert replay_bracket(frame,0,1,horizon=7) is None
    with pytest.raises(ValueError):replay_bracket(frame,0,0)


def test_trade_drawdown_includes_initial_capital_and_pooled_has_none():
    trades=[{'net_return':value,'exit_reason':'time_exit','ambiguous_bar_stop_first':False}
            for value in [-.1,.1,-.2]]
    score=summarize(trades)
    assert score['max_trade_sequence_drawdown']==pytest.approx(.208)
    assert summarize(trades,include_equity=False)['max_trade_sequence_drawdown'] is None
    assert summarize([])['cases']==0


def test_loss_beyond_capital_ends_equity_at_zero():
    trades=[{'net_return':value,'exit_reason':'stop_gap','ambiguous_bar_stop_first':False}
            for value in [-1.2, 2., -2.]]
    assert summarize(trades)['max_trade_sequence_drawdown']==1.


def test_filters_share_reserved_event_universe_even_after_early_exits(monkeypatch):
    frame=pd.DataFrame({'Date':pd.date_range('2024-01-01',periods=252),
                        'Open':100.,'High':104.,'Low':96.,'Close':100.,
                        'event_atr':1.,'st_direction':1,'macd_histogram':1.,
                        'ema_50':99.,'ema_200':99.,'adx_14':30.})
    for index,direction in [(201,-1),(205,1),(212,-1),(230,1),(239,-1)]:
        frame.loc[index:,'st_direction']=direction
    monkeypatch.setattr('pattern_intelligence.strategy_replay.trend_indicators',lambda data:frame)
    result=evaluate_strategy(frame)
    assert [trade['signal_index'] for trade in result['ledger']]==[201,212,230]
    assert all(trade['holding_bars']==1 for trade in result['ledger'])
    assert result['full']['supertrend_only']['cases']==3
    assert result['full']['macd_aligned']['cases']==1
    assert result['final_slice']['supertrend_only']['cases']==1
    assert result['final_slice']['macd_aligned']['cases']==1
    assert result['full']['vwap20_aligned']['cases']==0
    assert all(trade['rolling_vwap20_at_signal'] is None for trade in result['ledger'])
    frame['Volume']=1000.
    frame.loc[230,'Close']=101.
    assert evaluate_strategy(frame)['full']['vwap20_aligned']['cases']==1
    assert evaluate_strategy(frame,allow_vwap=False)['full']['vwap20_aligned']['cases']==0


def test_vwap_confirmation_requires_real_finite_volume_weighted_reference():
    row=pd.Series({'Close':100.,'macd_histogram':1.,'ema_50':99.,'ema_200':99.,
                   'adx_14':30.,'replay_vwap20':99.})
    assert replay_filters(row,1)['macd_vwap20_aligned']
    assert not replay_filters(row,-1)['vwap20_aligned']
    row['replay_vwap20']=float('nan')
    assert not replay_filters(row,1)['vwap20_aligned']
    assert not replay_filters(row,1)['macd_vwap20_aligned']
