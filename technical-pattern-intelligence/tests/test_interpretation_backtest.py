from copy import deepcopy

import numpy as np
import pandas as pd
import pytest

from pattern_intelligence.interpretation_backtest import (
    chronological_blocks, decision_snapshot, evaluate_interpretation,
    evaluate_age_review, evaluate_patterns, frequency_probe, score_paths, RULES)


def frame(n=300):
    return pd.DataFrame({'Date': pd.date_range('2024-01-01', periods=n),
                         'Open': 100., 'High': 101., 'Low': 99., 'Close': 100., 'Volume': 1000.,
                         'event_atr': 1., 'supertrend': 98., 'st_direction': 1,
                         'macd_histogram': 1., 'ema_50': 99., 'ema_200': 99., 'adx_14': 30.,
                         'replay_vwap20': 99.})


def candle(i=200, name='BullishEngulfing', direction=1):
    return {'pattern': name, 'canonical_pattern': name, 'bar_index': i,
            'source': 'manual_candlestick', 'role': 'reversal', 'expected_direction': direction,
            'evidence_span': {'start_index': i-1, 'end_index': i, 'scope': 'morphology'}, 'shape_score': .9,
            'candle_review': {'context_compatible': True, 'prior_trend': {'state': 'falling'},
                             'location': 'near_support', 'confirmation_required': False,
                             'follow_through': 'range_follow_through', 'confirmation_index': i+2}}


def path(i=201, positive=True):
    return {'exit_index': i+5, 'directional_return': .01 if positive else -.01,
            'win': positive, 'mae': .02, 'mfe': .03, 'opposite_flip': False}


def event(i=201, positive=True, cohort='1|1|1|1'):
    return {'decision': {'index': i, 'time': str(i), 'direction': 1, 'cohort_key': cohort,
                         'filters': {name: True for name in RULES}},
            'outcomes': {str(h): {**path(i, positive), 'exit_index': i+h} for h in (1,3,5,10,20)},
            'bracket': None}


def test_book_required_confirmation_never_backdates_or_uses_invalidation_as_confirmation():
    data = frame()
    c = candle(name='InvertedHammer')
    c['candle_review'].update(confirmation_required=True, follow_through='close_confirmation')
    levels = {'snapshots': []}
    before = decision_snapshot(data, 200, [c], levels)
    assert not before['filters']['context_candle']
    assert before['patterns'][0]['close_review_by_flip'] == 'not_known_by_flip'
    after = decision_snapshot(data, 202, [c], levels)
    assert after['filters']['context_candle']
    c['candle_review']['follow_through'] = 'invalidated_on_close'
    assert not decision_snapshot(data, 202, [c], levels)['filters']['context_candle']


def test_future_suffix_and_later_annotation_do_not_change_frozen_decision():
    data, c = frame(), candle()
    levels = {'snapshots': [{'index':200, 'zones':[{'id':'known','available_from_index':190}]}]}
    before = decision_snapshot(data, 200, [c], levels)
    data.loc[201:, ['Open','High','Low','Close']] = [200., 250., 150., 240.]
    c['candle_review'].update(follow_through='invalidated_on_close', confirmation_index=201)
    assert decision_snapshot(data, 200, [c], levels) == before


def test_opposing_context_kept_and_index_volume_withheld():
    data = frame()
    opposed = candle(name='BearishEngulfing', direction=-1)
    both = decision_snapshot(data, 200, [candle(), opposed], {'snapshots': []}, allow_volume=False)
    assert both['filters']['context_candle']
    assert not both['filters']['uncontested_context']
    assert not both['filters']['macd_context_volume']
    assert both['relative_volume_prior20'] is None


def test_overlap_reserves_all_horizons_even_if_filter_rejects_and_final_bar_excluded(monkeypatch):
    data = frame(280)
    for i, direction in [(201,-1), (205,1), (225,-1), (271,1), (279,-1)]:
        data.loc[i:, 'st_direction'] = direction
    monkeypatch.setattr('pattern_intelligence.interpretation_backtest.trend_indicators', lambda _: data.copy())
    result = evaluate_interpretation(data, {'recognition_observations': [], 'level_analysis': {'snapshots': []}, 'formations': []})
    assert [r['decision']['index'] for r in result['ledger']] == [201,225]
    assert result['all_completed_flips_post_warmup'] == 4
    assert result['all_decisions'][1]['exclusion'] == 'Shared baseline reservation'
    assert result['all_decisions'][-1]['exclusion'] == 'Incomplete 20-bar completed outcome'
    assert result['full']['context_candle']['horizons']['5']['costs']['20']['cases'] == 0


def test_costs_zero_returns_fail_and_drawdown_includes_starting_capital():
    paths = [path(positive=False), path(positive=True)]
    score = score_paths(paths, 20, include_equity=True)
    assert score['mean_net_return'] == pytest.approx(-.002)
    assert score['max_trade_sequence_drawdown'] == pytest.approx(.012)
    assert score['wins'] == 1 and score['non_positive_outcomes'] == 1
    assert score_paths([{**path(), 'directional_return': 0}], 0)['wins'] == 0
    assert score_paths(paths)['max_trade_sequence_drawdown'] is None
    assert score_paths([])['observed_success_rate'] is None


def test_past_frequency_only_matured_outcomes_and_abstains_below_20():
    events = [event(i=200+21*j, positive=j%2==0) for j in range(23)]
    future = event(i=events[-1]['decision']['index']+1, positive=False)
    first = frequency_probe(events)
    assert first['ledger'][19]['context_frequency'] is None
    assert first['ledger'][20]['context_cases'] == 20
    assert first['ledger'][20]['context_frequency'] == .5
    assert first['scores']['context_frequency']['cases'] == 3
    augmented = frequency_probe(events+[future])
    assert augmented['ledger'][:-1] == first['ledger']
    assert augmented['ledger'][-1]['past_cases'] == 22
    assert all(r['last_matured_exit_index'] is None or r['last_matured_exit_index'] <= r['index'] for r in augmented['ledger'])


def test_chronological_blocks_purge_cross_boundary_outcomes():
    data = frame(301)  # Block boundaries: 200,220,240,260,280,300
    blocks = chronological_blocks(data, [event(201), event(225), event(275)])
    assert blocks[0]['boundary_exclusions'] == 1
    assert not blocks[0]['events']
    assert blocks[1]['boundary_exclusions'] == 1
    assert blocks[3]['boundary_exclusions'] == 1
    assert not blocks[4]['events']


def test_pattern_confirmation_separate_entry_and_structure_not_survivorship_filtered():
    data = frame()
    data.loc[206, 'Close'] = 105.
    c = candle(name='InvertedHammer')
    c['candle_review'].update(confirmation_required=True, follow_through='close_confirmation', confirmation_index=201)
    structures = [{'canonical_pattern':'DoubleBottom', 'expected_direction':1,
                   'formation_id':'failed_later', 'signal_state':'invalidated',
                   'transitions':[{'state':'breakout_confirmed', 'bar_index':200},
                                  {'state':'invalidated', 'bar_index':210}]}]
    report = evaluate_patterns(data, [c], structures)
    row = report['candles'][0]['net_20bps']
    assert row['context_ready_at_close']['cases'] == 0
    assert row['after_required_confirmation']['mean_net_return'] == pytest.approx(.048)
    assert row['shape_at_close']['mean_net_return'] == pytest.approx(-.002)
    assert report['structures'][0]['net_20bps']['cases'] == 1
    assert report['structures'][0]['ledger'][0]['id'] == 'failed_later'


def test_real_chart_pipeline_prefix_interpretation_invariant():
    from pattern_intelligence.features import add_technical_features
    from pattern_intelligence.service import PatternIntelligenceService
    n = 270
    close = 100+5*np.sin(np.arange(n)*np.pi/10)
    data = pd.DataFrame({'Date': pd.date_range('2024-01-01', periods=n), 'Open': close-.2,
                         'High': close+1, 'Low': close-1, 'Close': close, 'Volume': 1000.})
    service = PatternIntelligenceService()
    service._load_visual_verifier = lambda: None
    service._load_reviewed_model = lambda: None
    full = add_technical_features(data)
    scan = service._scan_history('TEST.NS', full, '1d')
    result = evaluate_interpretation(full, scan)
    prefix = full.iloc[:245].copy()
    prefix_result = evaluate_interpretation(prefix, service._scan_history('TEST.NS', prefix, '1d'))
    expected = [r['decision'] for r in result['all_decisions'] if r['decision']['index'] < 244]
    assert expected and expected == [r['decision'] for r in prefix_result['all_decisions']]


def test_age_review_requires_survival_by_decision_not_by_outcome(monkeypatch):
    data = frame(280)
    data.loc[:200, 'st_direction'] = -1
    data.loc[204:224, 'st_direction'] = -1
    calls = []
    def frequency(history, confirmed, anchor, age, horizons):
        calls.append((anchor['index'], age))
        return [{'cases':20, 'success_rate':.6, 'median_mae':.01}]
    monkeypatch.setattr('pattern_intelligence.interpretation_backtest.age_matched_outcomes', frequency)
    result = evaluate_age_review(data)
    zero = next(r for r in result['rows'] if r['age_bars'] == 0)
    assert zero['ledger'][0]['anchor_index'] == 201
    assert zero['ledger'][0]['outcome']['opposite_flip']  # Not rejected by hindsight
    age3 = next(r for r in result['rows'] if r['age_bars'] == 3)
    assert not any(r['anchor_index'] == 201 for r in age3['ledger'])  # Failed BY decision
    assert all(r['decision_index']+5 < len(data)-1 for age in result['rows'] for r in age['ledger'])
    assert zero['brier'] == pytest.approx(.36)  # All flat outcomes count as false


def test_age_review_abstains_on_small_cohort(monkeypatch):
    data = frame(270)
    data.loc[:200, 'st_direction'] = -1
    monkeypatch.setattr('pattern_intelligence.interpretation_backtest.age_matched_outcomes',
                        lambda *a, **kw:[{'cases':19, 'success_rate':1., 'median_mae':.01}])
    result = evaluate_age_review(data)
    assert all(row['forecast_cases'] == 0 and row['brier'] is None for row in result['rows'])
    assert result['rows'][0]['abstentions'] == 1
