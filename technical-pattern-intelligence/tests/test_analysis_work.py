from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pandas as pd
import pytest

from pattern_intelligence.analysis_work import AnalysisBusy, AnalysisWork
from pattern_intelligence.features import add_technical_features
from pattern_intelligence.service import PatternIntelligenceService


def wait_state(work, predicate):
    with work._condition:
        assert work._condition.wait_for(lambda: predicate(work.status()), timeout=3)


def test_same_source_is_computed_once_and_failure_does_not_poison_retry():
    work = AnalysisWork()
    started, release = Event(), Event()
    calls = []
    error = ValueError('fixture failure')

    def fail():
        calls.append(1)
        started.set()
        assert release.wait(3)
        raise error

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(work.run, 'same-source', fail)
        assert started.wait(3)
        second = pool.submit(work.run, 'same-source', fail)
        wait_state(work, lambda s: s['coalesced'] == 1)
        release.set()
        for future in [first, second]:
            with pytest.raises(ValueError) as caught:
                future.result(3)
            assert caught.value is error
    assert calls == [1]
    assert work.status()['inflight'] == work.status()['callers'] == 0
    value = object()
    assert work.run('same-source', lambda: value) is value
    assert work.status()['completed'] == 1


def test_unique_work_and_duplicate_callers_are_bounded_without_dropping_owner():
    work = AnalysisWork(max_running=1, max_inflight=2, max_callers=3)
    started, release = Event(), Event()
    calls = []

    def first_job():
        calls.append('first')
        started.set()
        assert release.wait(3)
        return 'a'

    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(work.run, 'a', first_job)
        assert started.wait(3)
        queued = pool.submit(work.run, 'b', lambda: calls.append('second') or 'b')
        wait_state(work, lambda s: s['queued'] == 1)
        follower = pool.submit(work.run, 'a', lambda: pytest.fail('duplicate computation'))
        wait_state(work, lambda s: s['callers'] == 3)
        with pytest.raises(AnalysisBusy):
            work.run('a', lambda: None)
        with pytest.raises(AnalysisBusy):
            work.run('c', lambda: None)
        assert calls == ['first']
        release.set()
        assert first.result(3) == follower.result(3) == 'a'
        assert queued.result(3) == 'b'
    assert calls == ['first', 'second']
    assert work.status()['running'] == work.status()['inflight'] == 0
    assert work.status()['rejected'] == 2


def test_follower_timeout_does_not_cancel_running_recognition():
    work = AnalysisWork(follower_timeout=.02)
    started, release = Event(), Event()

    def slow():
        started.set()
        assert release.wait(3)
        return 'finished'

    with ThreadPoolExecutor(max_workers=1) as pool:
        owner = pool.submit(work.run, 'a', slow)
        assert started.wait(3)
        with pytest.raises(AnalysisBusy, match='still running'):
            work.run('a', lambda: pytest.fail('duplicate computation'))
        assert work.status()['running'] == 1
        assert work.status()['callers'] == 1
        release.set()
        assert owner.result(3) == 'finished'
    assert work.status()['wait_timeouts'] == 1
    assert work.status()['inflight'] == 0


def test_queued_timeout_releases_capacity_and_can_retry():
    work = AnalysisWork(max_running=1, queue_timeout=.02)
    started, release = Event(), Event()

    def slow():
        started.set()
        assert release.wait(3)

    with ThreadPoolExecutor(max_workers=1) as pool:
        owner = pool.submit(work.run, 'a', slow)
        assert started.wait(3)
        with pytest.raises(AnalysisBusy):
            work.run('b', lambda: pytest.fail('queued work should time out'))
        assert work.status()['inflight'] == 1
        release.set()
        owner.result(3)
    assert work.run('b', lambda: 'retry') == 'retry'


def test_real_worker_timeout_is_not_misreported_as_follower_wait_timeout():
    work = AnalysisWork()
    started, release = Event(), Event()

    def fail():
        started.set()
        assert release.wait(3)
        raise TimeoutError('worker timeout')

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(work.run, 'a', fail)
        assert started.wait(3)
        follower = pool.submit(work.run, 'a', fail)
        wait_state(work, lambda s: s['coalesced'] == 1)
        release.set()
        for future in [owner, follower]:
            with pytest.raises(TimeoutError, match='worker timeout'):
                future.result(3)
    assert work.status()['wait_timeouts'] == 0


def bars(count=30):
    close = pd.Series(range(count), dtype=float) + 100
    return pd.DataFrame({'Date': pd.date_range('2026-01-01', periods=count),
                         'Open': close, 'High': close+2, 'Low': close-2,
                         'Close': close+1, 'Volume': 1000.})


def test_service_coalesces_exact_source_but_does_not_reuse_changed_source(tmp_path):
    service = PatternIntelligenceService(artifacts_dir=tmp_path)
    started, release = Event(), Event()
    calls = []
    result = {'source': 'fixture'}

    def compute(*args):
        calls.append(args[4])
        started.set()
        assert release.wait(3)
        return result

    service._compute_scan_history = compute
    frame = bars()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(service._scan_history, 'TEST.NS', frame, '1d')
        assert started.wait(3)
        second = pool.submit(service._scan_history, 'TEST.NS', frame.copy(), '1d')
        wait_state(service.analysis_work, lambda s: s['coalesced'] == 1)
        release.set()
        assert first.result(3) is second.result(3) is result
    assert len(calls) == 1
    changed = frame.copy()
    changed.loc[len(changed)-1, 'Volume'] += 1
    service._scan_history('TEST.NS', changed, '1d')
    assert len(calls) == 2 and calls[0] != calls[1]


def test_older_scan_finishing_last_does_not_replace_newer_incremental_prefix(tmp_path):
    service = PatternIntelligenceService(artifacts_dir=tmp_path)
    service._load_reviewed_model = lambda: None
    started, release = Event(), Event()
    old = add_technical_features(bars())
    newer = old.copy()
    newer.loc[len(newer)-1, 'Close'] -= .1
    newer = add_technical_features(newer)
    old_key = service._scan_key('TEST.NS', old, '1d', None)
    compute = service._compute_scan_history

    def controlled(symbol, history, interval, lookback, key, generation):
        if key == old_key:
            started.set()
            assert release.wait(5)
        return compute(symbol, history, interval, lookback, key, generation)

    service._compute_scan_history = controlled
    service._load_visual_verifier = lambda: None
    with ThreadPoolExecutor(max_workers=2) as pool:
        older = pool.submit(service._scan_history, 'TEST.NS', old, '1d')
        assert started.wait(3)
        recent = pool.submit(service._scan_history, 'TEST.NS', newer, '1d')
        recent.result(5)
        release.set()
        older.result(5)
    prefix_key = ('TEST.NS', '1d', None, old_key[-1])
    columns = ['Date', 'Open', 'High', 'Low', 'Close', 'Volume']
    expected = pd.util.hash_pandas_object(newer[columns], index=False).to_numpy()
    assert (service._prefix_cache[prefix_key][0] == expected).all()
    assert service.analysis_work.status()['completed'] == 2
    assert len(service._scan_cache) == 2  # Both exact-source results remain valid.
