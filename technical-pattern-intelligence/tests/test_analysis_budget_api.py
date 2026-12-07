"""Capacity exhaustion is retryable and never becomes a generic server error."""
import asyncio
import pytest
from fastapi import HTTPException

from pattern_intelligence import api
from pattern_intelligence.analysis_work import AnalysisBusy


def test_busy_chart_returns_retry_advice_without_source_or_model_details(monkeypatch):
    def busy(*args, **kwargs):
        raise AnalysisBusy('Chart analysis is busy. Keep the current chart and retry shortly.')
    monkeypatch.setattr(api.service,'chart_symbol',busy)
    with pytest.raises(HTTPException) as caught:
        api.chart('RELIANCE.NS',period='5d',interval='15m')
    assert caught.value.status_code==503 and caught.value.headers['Retry-After']=='5'
    assert 'retry' in caught.value.detail


def test_transport_exposes_only_bounded_recognition_counters():
    work=asyncio.run(api.transport_status())['recognition_work']
    assert work['max_running']==2 and work['max_inflight']==8 and work['max_callers']==24
    assert work['scope']=='recognition_only' and work['response_cache'] is False
    assert 'keys' not in work and 'source' not in work
