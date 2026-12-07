import json
import pytest
from scripts.evaluate_review_set import evaluate
from pattern_intelligence.request_limits import RequestBudget, validate_public_scope
from pattern_intelligence.recognition_learning import features


def test_unreviewed_benchmark_does_not_generate_accuracy(tmp_path):
    path=tmp_path/"reviews.json"
    path.write_text(json.dumps({"samples":[{"reviewed":False}]*100}))
    report=evaluate(path)
    assert report["status"]=="blocked_no_independent_labels" and "metrics" not in report


def test_reviewed_evaluator_runs_without_network_or_future_returns(tmp_path):
    import pandas as pd
    frame=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=40).astype(str),
        "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    path=tmp_path/"reviews.json"
    path.write_text(json.dumps({"samples":[{"id":"fixture","reviewed":True,"reviewer":"unit-test-only",
        "labels":[],"annotations":[],"candles":frame.to_dict('records')}]}))
    report=evaluate(path)
    assert report["status"]=="reviewed_benchmark"
    assert report["metrics"]["windows"]==1 and report["rows"][0]["localization"]["expected"]==0


def test_foreign_browser_requests_fail_before_expensive_analysis():
    import asyncio
    from starlette.requests import Request
    from pattern_intelligence.api import prevent_stale_workspace
    request=Request({"type":"http","path":"/api/chart/RELIANCE.NS","method":"GET","scheme":"http",
        "headers":[(b'origin',b'https://foreign.invalid'),(b'host',b'127.0.0.1:8035')],"client":('127.0.0.1',1234)})
    async def forbidden_next(_):raise AssertionError('Foreign request must not start analysis')
    assert asyncio.run(prevent_stale_workspace(request,forbidden_next)).status_code==403


def test_rate_budget_is_peer_scoped_bounded_and_recovers():
    budget=RequestBudget(limit=2,max_clients=2)
    assert budget.allow("one",0) and budget.allow("one",1)
    assert not budget.allow("one",2)
    assert budget.allow("two",2) and budget.allow("three",3)
    assert len(budget._clients)==2
    assert budget.allow("three",65)


def test_http_socket_share_scope_validation():
    assert validate_public_scope("BTC-USD","1d","3m").symbol=="BTC-USD"
    for symbol in ("http://evil.invalid", "../config", "BTCUSDT", "AAPL"):
        with pytest.raises(ValueError):validate_public_scope(symbol,"1d","3m")


def test_numerical_classifier_does_not_require_rendered_images():
    import pandas as pd
    frame=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=40),
        "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    assert len(features(frame,include_image=False))==200
