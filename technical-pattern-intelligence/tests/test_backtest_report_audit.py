import hashlib
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from pattern_intelligence.interpretation_backtest import evaluate_interpretation


@pytest.fixture
def tmp_path():
    # Keep generated fixtures in the writable project, like chart-export tests;
    # the user's OS-level pytest temp directory may have restrictive permissions.
    folder = Path(__file__).resolve().parents[1]/'artifacts'/'backtest_audit_tests'/uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def verifier():
    path = Path(__file__).resolve().parents[1]/'scripts/verify_interpretation_report.py'
    spec = importlib.util.spec_from_file_location('saved_backtest_verifier', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify


def saved_run(tmp_path, monkeypatch):
    frame = pd.DataFrame({'Date':pd.date_range('2024-01-01', periods=240),
                          'Open':100., 'High':101., 'Low':99., 'Close':100., 'Volume':1000.,
                          'event_atr':1., 'supertrend':98., 'st_direction':1,
                          'macd_histogram':1., 'ema_50':99., 'ema_200':99., 'adx_14':30.})
    frame.loc[201:, 'st_direction'] = -1
    monkeypatch.setattr('pattern_intelligence.interpretation_backtest.trend_indicators', lambda data:frame.copy())
    result = evaluate_interpretation(frame, {'recognition_observations':[], 'level_analysis':{'snapshots':[]}, 'formations':[]})
    data = frame[['Date','Open','High','Low','Close','Volume']]
    for suffix in ('source','candles'):
        data.to_csv(tmp_path/f'TEST_NS_1d_{suffix}.csv', index=False)
    digest = hashlib.sha256((tmp_path/'TEST_NS_1d_candles.csv').read_bytes()).hexdigest()
    manifest = {'checks_passed':True, 'inputs':[{'symbol':'TEST.NS', 'interval':'1d',
                                              'source_sha256':digest, 'normalized_sha256':digest}]}
    (tmp_path/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    (tmp_path/'TEST_NS_1d_results.json').write_text(json.dumps(result), encoding='utf-8')
    return result


def test_independent_saved_report_audit_passes_and_writes_examples(tmp_path, monkeypatch):
    saved_run(tmp_path, monkeypatch)
    result = verifier()(tmp_path)
    assert result['passed']
    assert result['independent_arithmetic_checks'] > 100
    assert result['instruments'][0]['examples'][0]['net_20bps'] == -.002
    assert (tmp_path/'VERIFICATION.md').exists()


def test_audit_rejects_corrupt_returns_and_published_counts(tmp_path, monkeypatch):
    report = saved_run(tmp_path, monkeypatch)
    report['ledger'][0]['outcomes']['5']['directional_return'] = .2
    report['full']['supertrend_only']['horizons']['5']['costs']['20']['cases'] = 99
    (tmp_path/'TEST_NS_1d_results.json').write_text(json.dumps(report), encoding='utf-8')
    result = verifier()(tmp_path)
    assert not result['passed']
    assert {'Return/excursion mismatch', 'Published aggregate mismatch'} <= {r['error'] for r in result['errors']}


def test_audit_rejects_changed_source_input(tmp_path, monkeypatch):
    saved_run(tmp_path, monkeypatch)
    with (tmp_path/'TEST_NS_1d_source.csv').open('a', encoding='utf-8') as handle:
        handle.write('\n')
    result = verifier()(tmp_path)
    assert not result['passed'] and result['errors'][0]['error'] == 'Exact source input hash mismatch'


@pytest.mark.parametrize('layer', ['context_frequency', 'age_frequency'])
def test_audit_rejects_manufactured_past_sample_size(tmp_path, monkeypatch, layer):
    report = saved_run(tmp_path, monkeypatch)
    if layer == 'context_frequency':
        report['frequency_probe']['ledger'][0]['context_cases'] = 20
        report['frequency_probe']['ledger'][0]['context_frequency'] = .9
    else:
        report['deployed_age_review']['rows'][0]['ledger'][0]['historical_cases'] = 20
        report['deployed_age_review']['rows'][0]['ledger'][0]['historical_frequency'] = .9
    (tmp_path/'TEST_NS_1d_results.json').write_text(json.dumps(report), encoding='utf-8')
    audit = verifier()(tmp_path)
    assert not audit['passed']
    expected = 'Matured frequency mismatch' if layer == 'context_frequency' else 'Age-frequency timing/count/outcome mismatch'
    assert expected in {error['error'] for error in audit['errors']}
