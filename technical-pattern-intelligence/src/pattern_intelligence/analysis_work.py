"""Bounded, process-local coalescing for identical recognition work.

Only immutable source/model identities belong in this coordinator. Provider
receipts and chart response envelopes must still be assembled for each caller.
Running Python work is not forcibly interrupted when a waiting caller times out.
"""
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from threading import Condition


class AnalysisBusy(RuntimeError):
    """The local recognition budget is full; a later refresh may retry."""


@dataclass
class _Flight:
    future: Future = field(default_factory=Future)


class AnalysisWork:
    def __init__(self, max_running=2, max_inflight=8, max_callers=24,
                 queue_timeout=60, follower_timeout=120):
        if not 1 <= max_running <= max_inflight <= max_callers:
            raise ValueError("Invalid recognition work limits.")
        if queue_timeout <= 0 or follower_timeout <= 0:
            raise ValueError("Recognition wait limits must be positive.")
        self.max_running = max_running
        self.max_inflight = max_inflight
        self.max_callers = max_callers
        self.queue_timeout = queue_timeout
        self.follower_timeout = follower_timeout
        self._condition = Condition()
        self._flights = {}
        self._running = 0
        self._callers = 0
        self._counts = dict(started=0, completed=0, failed=0,
                            coalesced=0, rejected=0, wait_timeouts=0)

    def run(self, key, work):
        with self._condition:
            flight = self._flights.get(key)
            if self._callers >= self.max_callers or (flight is None and len(self._flights) >= self.max_inflight):
                self._counts['rejected'] += 1
                raise AnalysisBusy("Chart analysis is busy. Keep the current chart and retry shortly.")
            owner = flight is None
            if owner:
                flight = self._flights[key] = _Flight()
            else:
                self._counts['coalesced'] += 1
            self._callers += 1
            self._condition.notify_all()

        if not owner:
            try:
                return flight.future.result(timeout=self.follower_timeout)
            except FutureTimeout:
                # The work itself may raise TimeoutError. Preserve that shared
                # failure rather than misreporting it as a caller wait timeout.
                if flight.future.done():
                    return flight.future.result()
                with self._condition:
                    self._counts['wait_timeouts'] += 1
                raise AnalysisBusy("Chart analysis is still running. Retry shortly.") from None
            finally:
                with self._condition:
                    self._callers -= 1
                    self._condition.notify_all()

        acquired = False
        try:
            with self._condition:
                if not self._condition.wait_for(lambda: self._running < self.max_running,
                                                timeout=self.queue_timeout):
                    self._counts['wait_timeouts'] += 1
                    raise AnalysisBusy("Chart analysis is busy. Retry shortly.")
                self._running += 1
                self._counts['started'] += 1
                acquired = True
            result = work()
        except BaseException as error:
            with self._condition:
                self._counts['failed'] += 1
            flight.future.set_exception(error)
            raise
        else:
            with self._condition:
                self._counts['completed'] += 1
            flight.future.set_result(result)
            return result
        finally:
            with self._condition:
                if acquired:
                    self._running -= 1
                if self._flights.get(key) is flight:
                    self._flights.pop(key)
                self._callers -= 1
                self._condition.notify_all()

    def status(self):
        with self._condition:
            return {**self._counts, 'running': self._running,
                    'queued': len(self._flights) - self._running,
                    'inflight': len(self._flights), 'callers': self._callers,
                    'max_running': self.max_running, 'max_inflight': self.max_inflight,
                    'max_callers': self.max_callers,
                    'scope': 'recognition_only', 'response_cache': False}
