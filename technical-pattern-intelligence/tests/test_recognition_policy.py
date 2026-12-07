from pattern_intelligence.recognition_policy import recognition_policy
from pattern_intelligence.service import PatternIntelligenceService
import pandas as pd


def test_identity_has_source_hash_and_callers_cannot_modify_cached_identity():
    identity=recognition_policy()
    assert len(identity['source_sha256'])==64
    assert identity['id']=='candlestick-context-20261102'
    identity['id']='modified response'
    assert recognition_policy()['id']=='candlestick-context-20261102'


def test_rule_policy_change_invalidates_identical_source_scan(monkeypatch,tmp_path):
    service=PatternIntelligenceService(artifacts_dir=tmp_path)
    bars=pd.DataFrame({'Date':pd.date_range('2026-01-01',periods=2),
        'Open':[100.,101.],'High':[102.,103.],'Low':[99.,100.],
        'Close':[101.,102.],'Volume':[1000.,1200.]})
    old=service._scan_key('TEST.NS',bars,'1d',None)
    monkeypatch.setattr('pattern_intelligence.service.recognition_policy',
        lambda:{'id':'changed-policy','source_sha256':'a'*64})
    assert old!=service._scan_key('TEST.NS',bars,'1d',None)
