"""Bounded, shared WebSocket delivery of the existing REST-candle analysis.

This is dashboard transport, not a broker tick feed or a candle-close oracle.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
import logging
import traceback
from pathlib import Path
from urllib.parse import urlsplit

from .market_data import INTERVAL_SPECS, _validate_period

PROTOCOL = "patternlens.chart.v1"
logger = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ChartSubscription:
    symbol: str
    period: str = "2y"
    interval: str = "1d"
    seconds: int = 60

    @classmethod
    def parse(cls, symbol, query):
        symbol = symbol.strip().upper()
        if not re.fullmatch(r"BTC-USD|\^(?:NSEI|NSEBANK)|[A-Z0-9&-]{1,29}\.(?:NS|BO)", symbol):
            raise ValueError("Choose an Indian stock/index, or BTC-USD for 24/7 testing.")
        period, interval = query.get("period", "2y"), query.get("interval", "1d")
        if not re.fullmatch(r"max|[1-9][0-9]*(?:d|mo|y)", period):
            raise ValueError("Invalid history duration.")
        if interval not in INTERVAL_SPECS:
            raise ValueError("Unsupported timeframe.")
        _validate_period(period, INTERVAL_SPECS[interval])
        if period != "max":
            count, unit = re.fullmatch(r"([0-9]+)(d|mo|y)", period).groups()
            if int(count) * {"d": 1, "mo": 30, "y": 365}[unit] > 365 * 30:
                raise ValueError("Socket history is limited to 30 years or max.")
        try:
            seconds = int(query.get("seconds", 60))
        except (TypeError, ValueError):
            raise ValueError("Refresh interval must be 30–300 seconds.") from None
        if not 30 <= seconds <= 300:
            raise ValueError("Refresh interval must be 30–300 seconds.")
        return cls(symbol, period, interval, seconds)

    def as_dict(self):
        return {"symbol": self.symbol, "period": self.period,
                "interval": self.interval, "seconds": self.seconds}


# The only names this local app answers to. A request chooses its own Host header, so it is checked against this list.
LOOPBACK_HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?", re.I)


def allowed_host(host, port=None):
    """True for a loopback name carrying the server's own port (the port comes from the socket, not the request)."""
    match = LOOPBACK_HOST.fullmatch(host or "")
    return bool(match) and (port is None or int(match[1] or 80) == port)


def allowed_origin(origin, host):
    # Browser cross-origin access is denied. CLI clients may omit Origin.
    if not allowed_host(host):
        return False
    if origin is None:
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return (parsed.scheme in {"http", "https"} and parsed.netloc == host
            and not parsed.username and not parsed.password
            and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment)


class LoopbackOnly:
    """Reject every page, asset, API call and WebSocket whose Host is not this server's loopback address."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hosts = [value.decode("latin-1") for name, value in scope.get("headers", []) if name == b"host"]
            port = (scope.get("server") or (None, None))[1]
            if len(hosts) != 1 or not allowed_host(hosts[0], port):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                body = b'{"detail":"Open the app at its own local address."}'
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


@dataclass
class Channel:
    subscribers: set = field(default_factory=set)
    task: asyncio.Task | None = None
    last: dict | None = None
    sequence: int = 0


class ChartHub:
    def __init__(self, fetch, max_channels=8, max_clients=32):
        self.fetch = fetch
        self.max_channels, self.max_clients = max_channels, max_clients
        self.channels = {}
        self.lock = asyncio.Lock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chart-feed")
        self.closed = False

    async def subscribe(self, subscription):
        async with self.lock:
            if self.closed or sum(len(c.subscribers) for c in self.channels.values()) >= self.max_clients:
                raise RuntimeError("Chart connection capacity reached.")
            channel = self.channels.get(subscription)
            if channel is None:
                if len(self.channels) >= self.max_channels:
                    raise RuntimeError("Chart subscription capacity reached.")
                channel = self.channels[subscription] = Channel()
                channel.task = asyncio.create_task(self._produce(subscription, channel))
            queue = asyncio.Queue(maxsize=1)
            channel.subscribers.add(queue)
            if channel.last is not None:
                queue.put_nowait(channel.last)
            return queue

    async def unsubscribe(self, subscription, queue):
        task = None
        async with self.lock:
            channel = self.channels.get(subscription)
            if channel:
                channel.subscribers.discard(queue)
                if not channel.subscribers:
                    self.channels.pop(subscription)
                    task = channel.task
                    task.cancel()
        if task:
            await asyncio.gather(task, return_exceptions=True)

    @staticmethod
    def broadcast(channel, message):
        channel.last = message
        for queue in tuple(channel.subscribers):
            if queue.full():
                queue.get_nowait()  # Slow clients receive latest state, never an unbounded backlog.
            queue.put_nowait(message)

    async def _produce(self, subscription, channel):
        failures = 0
        while True:
            started=asyncio.get_running_loop().time()
            try:
                payload = await asyncio.get_running_loop().run_in_executor(
                    self.executor, self.fetch, subscription)
                channel.sequence += 1
                message = {"type": "chart", "protocol": PROTOCOL,
                           "sequence": channel.sequence, "server_time_utc": utc_now(),
                           "processing_seconds":round(asyncio.get_running_loop().time()-started,3),
                           "subscription": subscription.as_dict(),
                           "upstream": "periodic_rest_candles", "payload": payload}
                stale = payload["analysis"]["market_cache"]["status"] == "stale_cache_fallback"
                failures = min(failures + 1, 3) if stale else 0
                message['next_refresh_seconds']=min(300,subscription.seconds * 2 ** failures)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                frame = traceback.extract_tb(error.__traceback__)[-1]
                # Log diagnostic location/type, never provider messages or credentials.
                logger.warning("Chart refresh failed (%s at %s:%s)", type(error).__name__, Path(frame.filename).name, frame.lineno)
                failures = min(failures + 1, 3)
                message = {"type": "error", "protocol": PROTOCOL,
                           "server_time_utc": utc_now(), "subscription": subscription.as_dict(),
                           "message": "Data refresh failed. Any previous chart remains historical.",
                           "retry_in_seconds": min(300, subscription.seconds * 2 ** failures)}
            self.broadcast(channel, message)
            elapsed=asyncio.get_running_loop().time()-started
            await asyncio.sleep(max(1,min(300, subscription.seconds * 2 ** failures)-elapsed))

    async def close(self):
        async with self.lock:
            self.closed = True
            tasks = [channel.task for channel in self.channels.values()]
            self.channels.clear()
            for task in tasks:
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # An already-running provider call finishes under its existing request timeout.
        self.executor.shutdown(wait=False, cancel_futures=True)

    def status(self):
        return {"protocol": PROTOCOL, "websocket_enabled": not self.closed,
                "upstream": "periodic_rest_candles", "broker_tick_stream": False,
                "active_channels": len(self.channels),
                "connected_clients": sum(len(c.subscribers) for c in self.channels.values()),
                "max_channels": self.max_channels, "max_clients": self.max_clients,
                "refresh_seconds": {"minimum": 30, "maximum": 300},
                "completion_policy": "Final supplied bar excluded; exchange-calendar close unverified"}
