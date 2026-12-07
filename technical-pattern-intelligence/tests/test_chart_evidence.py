import pandas as pd
from pattern_intelligence.chart_evidence import evidence_span
from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.features import add_technical_features


def test_morphology_span_not_trend_lookback():
    assert evidence_span({'pattern':'BullishEngulfing','bar_index':12},None)['start_index']==11
    assert evidence_span({'pattern':'TA-Lib CDLMORNINGSTAR','bar_index':12},None)['start_index']==10
    assert evidence_span({'pattern':'TA-Lib CDLHIKKAKE','bar_index':12},None)['scope']=='detection_candle_only'


def test_first_two_candles_no_longer_blind_spot():
    data=pd.DataFrame({'Open':[10.,11.], 'High':[12.,11.2], 'Low':[9.,8.], 'Close':[11.,8.5],
                       'Volume':[100.,100.], 'Date':pd.date_range('2026-01-01',periods=2)})
    detector=PatternDetector()
    assert 'BearishEngulfing' in {e.pattern for e in detector.detect_at(add_technical_features(data),1)}
    data.loc[0,'Close']=10.
    assert 'Doji' in {e.pattern for e in detector.detect_at(add_technical_features(data),0)}


def test_mutable_latest_candle_replaces_shape_instead_of_accumulating():
    from pattern_intelligence.service import PatternIntelligenceService
    frame=pd.DataFrame({'Open':[10.]*25,'High':[12.]*25,'Low':[8.]*25,
                        'Close':[10.]*25,'Volume':[100.]*25,'Date':pd.date_range('2026-01-01',periods=25)})
    service=PatternIntelligenceService()
    service._load_visual_verifier=lambda:None
    before=service._scan_history('TEST',add_technical_features(frame),'1d')
    assert 'Doji' in {e['pattern'] for e in before['live_formations']}
    frame.loc[24,['Open','High','Low','Close']]=[8.,12.,8.,12.]
    after=service._scan_history('TEST',add_technical_features(frame),'1d')
    assert 'Doji' not in {e['pattern'] for e in after['live_formations']}
    assert all(e['signal_state']=='forming' for e in after['live_formations'])
