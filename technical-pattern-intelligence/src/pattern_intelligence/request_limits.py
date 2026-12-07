"""Bounded local-prototype abuse controls. Not public authentication."""
from collections import OrderedDict
from threading import Lock
import time
import re


def validate_public_scope(symbol, period, interval):
    from .chart_stream import ChartSubscription
    # Reuse one instrument/history contract across HTTP and sockets.
    return ChartSubscription.parse(symbol,{"period":period,"interval":interval})


class RequestBudget:
    def __init__(self, limit=120, seconds=60, max_clients=256):
        self.limit,self.seconds,self.max_clients=limit,seconds,max_clients
        self._clients=OrderedDict();self._lock=Lock()

    def allow(self, peer, now=None):
        now=time.monotonic() if now is None else now
        with self._lock:
            start,count=self._clients.get(peer,(now,0))
            if now-start>=self.seconds:start,count=now,0
            accepted=count<self.limit
            self._clients[peer]=(start,count+int(accepted))
            self._clients.move_to_end(peer)
            while len(self._clients)>self.max_clients:self._clients.popitem(last=False)
            return accepted
