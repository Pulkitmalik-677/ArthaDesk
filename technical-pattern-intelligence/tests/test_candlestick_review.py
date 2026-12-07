import numpy as np
import pandas as pd

from pattern_intelligence.candlestick_review import annotate_candles, context_fit
from pattern_intelligence.features import add_technical_features
from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.patterns import _pattern_role
from pattern_intelligence.support_resistance import build_levels
from pattern_intelligence.window_analysis import window_analysis


def history(n=40, rising=False):
    close = 100 + (1 if rising else -1) * np.arange(n) * .4
    return pd.DataFrame({'Date': pd.date_range('2026-01-01',periods=n),
                         'Open': close, 'Close': close, 'High': close+1, 'Low': close-1, 'Volume': 1000.})


def event(i=30, name='Hammer', direction=1, count=1):
    return {'pattern':name,'canonical_pattern':name,'source':'transparent_rule','role':'reversal',
            'bar_index':i,'chart_time':i,'expected_direction':direction,'shape_score':.8,'context_score':.6,
            'evidence_span':{'start_index':i-count+1,'end_index':i}}


def test_prior_trend_excludes_all_morphology_candles_and_own_new_level():
    frame = history()
    frame.loc[29:30,['Open','High','Low','Close']] = [200.,210.,190.,205.]
    events = [event(name='BullishEngulfing', count=2)]
    levels = build_levels(frame, events)
    annotate_candles(frame,events,levels)
    review = events[0]['candle_review']
    assert review['prior_trend']['state'] == 'falling'
    assert review['context_compatible'] is True
    assert review['location'] == 'no_nearby_zone'  # The shape cannot corroborate itself.


def test_hanging_man_confirmation_never_uses_the_last_unverified_close():
    frame = history(32, rising=True)
    frame.loc[30,['Open','High','Low','Close']] = [113.,114.,105.,113.5]
    frame.loc[31,['Open','High','Low','Close']] = [112.,113.,110.,111.]
    events = [event(name='HangingMan',direction=-1)]
    annotate_candles(frame,events,build_levels(frame,events))
    assert events[0]['candle_review']['follow_through'] == 'awaiting_close'
    expanded = pd.concat([frame,history(33,rising=True).iloc[-1:]],ignore_index=True)
    annotate_candles(expanded,events,build_levels(expanded,events))
    assert events[0]['candle_review']['follow_through'] == 'close_confirmation'
    assert events[0]['candle_review']['confirmation_index'] == 31
    assert any('HangingMan' in zone['sources'] for zone in build_levels(expanded,events)['latest']['zones'])


def test_reversal_in_sideways_history_is_shape_only():
    assert context_fit(event(), 'sideways') is False
    assert context_fit(event(), 'unavailable') is None
    assert context_fit(event(name='ThreeWhiteSoldiers'), 'sideways') is True


def test_thrusting_requires_continuing_trend_not_a_reversal():
    assert _pattern_role('TA-Lib CDLTHRUSTING', 'ta_lib_candlestick') == 'continuation'
    thrust = event(name='TA-Lib CDLTHRUSTING', direction=-1)
    thrust['role'] = 'continuation'
    assert context_fit(thrust, 'falling') is True
    assert context_fit(thrust, 'rising') is False
    assert _pattern_role('TA-Lib CDLSHORTLINE', 'ta_lib_candlestick') == 'momentum'


def test_engulfing_previous_doji_exception_and_real_body_not_wicks():
    frame = history()
    frame.loc[29,['Open','High','Low','Close']] = [88.,95.,80.,88.]
    frame.loc[30,['Open','High','Low','Close']] = [87.,90.,86.,89.5]
    detector = PatternDetector()
    detector._talib = None
    assert 'BullishEngulfing' in {row.pattern for row in detector.detect_at(add_technical_features(frame),30)}


def test_three_rising_gap_candles_are_not_automatically_soldiers():
    frame = history()
    frame.loc[28,['Open','High','Low','Close']] = [90.,94.2,89.8,94.]
    frame.loc[29,['Open','High','Low','Close']] = [105.,109.2,104.8,109.]
    frame.loc[30,['Open','High','Low','Close']] = [120.,124.2,119.8,124.]
    detector = PatternDetector()
    detector._talib = None
    assert 'ThreeWhiteSoldiers' not in {row.pattern for row in detector.detect_at(add_technical_features(frame),30)}
    frame.loc[29,['Open','High','Low','Close']] = [93.,97.2,92.8,97.]
    frame.loc[30,['Open','High','Low','Close']] = [96.,100.2,95.8,100.]
    assert 'ThreeWhiteSoldiers' in {row.pattern for row in detector.detect_at(add_technical_features(frame),30)}


def test_historical_sample_separates_context_and_adverse_excursion():
    frame = history()
    frame[['Open','Close']] = [100.,101.]
    frame.High,frame.Low = 102.,97.
    events = [event(i,name='Example') for i in [1,7,13,39]]
    for i,row in enumerate(events):
        row['candle_review'] = {'context_signature':'falling|near_support' if i!=1 else 'rising|near_support',
                               'prior_trend':{'state':'falling'},'location':'near_support','context_compatible':True}
    result = window_analysis(frame,events)['rows'][0]
    assert result['sample_size'] == 3 and result['non_positive_outcomes'] == 0
    assert result['same_context']['cases'] == 2 and result['same_context']['wins'] == 2
    assert abs(result['median_adverse_excursion']-.03) < 1e-10
