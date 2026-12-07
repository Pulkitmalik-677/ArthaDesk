"""One chart/scan pipeline, with no network or synthetic accuracy claims."""
import json

import numpy as np
import pandas as pd

from pattern_intelligence import api
from pattern_intelligence.market_data import MarketDataResult
from pattern_intelligence.service import PatternIntelligenceService


def fake_service(monkeypatch):
    close = 100 + 5*np.sin(np.arange(85)*np.pi/10)
    frame = pd.DataFrame({'Date':pd.date_range('2026-01-01',periods=85),
                          'Open':close,'High':close+1,'Low':close-1,
                          'Close':close,'Volume':1000.})
    service = PatternIntelligenceService()
    service._load_visual_verifier = lambda: None
    service._load_reviewed_model = lambda: None
    service._higher_timeframe_context = lambda *args: None
    def fetch(*args, **kwargs):
        return MarketDataResult(frame.copy(), kwargs['interval'], kwargs['interval'],
                                'stale_cache_fallback', 'test-only', 600,
                                'Synthetic software fixture, not a market observation', 'Test fixture')
    monkeypatch.setattr(service.data_client,'fetch_with_metadata',fetch)
    return service,frame


def test_chart_and_scan_routes_expose_identical_causal_evidence(monkeypatch):
    service,_ = fake_service(monkeypatch)
    monkeypatch.setattr(api,'service',service)
    chart = api.chart('RELIANCE.NS',period='2y',interval='1d')
    scan = api.scan(api.ScanRequest(symbol='RELIANCE.NS',period='2y',interval='1d'))
    assert chart['analysis']['level_analysis'] == scan['level_analysis']
    assert chart['analysis']['window_analysis'] == scan['window_analysis']
    assert len(chart['analysis']['level_analysis']['snapshots']) == len(chart['chart']['candles'])-1
    assert chart['analysis']['market_cache']['status'] == 'stale_cache_fallback'
    candles = [event for event in scan['detected_signals'] if event['source'] != 'price_structure']
    assert candles and all('candle_review' in event for event in candles)
    assert all(event['ml_success_probability'] is None for event in candles)
    assert scan['level_analysis']['latest']['zones']
    json.dumps(chart,allow_nan=False)
    json.dumps(scan,allow_nan=False)


def test_mutating_forming_candle_refreshes_payload_but_not_completed_levels(monkeypatch):
    service,frame = fake_service(monkeypatch)
    before = service.chart_symbol('RELIANCE.NS','2y','1d')
    frame.loc[84,['Open','High','Low','Close']] = [200.,300.,150.,250.]
    after = service.chart_symbol('RELIANCE.NS','2y','1d')
    assert before['chart']['candles'][-1]['close'] != after['chart']['candles'][-1]['close']
    assert before['analysis']['level_analysis'] == after['analysis']['level_analysis']
    assert before['analysis']['momentum_analysis']['current'] == after['analysis']['momentum_analysis']['current']
