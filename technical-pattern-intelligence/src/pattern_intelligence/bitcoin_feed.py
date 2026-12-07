"""Single-venue public Bitcoin REST candles for 24/7 infrastructure tests.

No credentials, orders, tick-stream claim or cross-market accuracy transfer.
Original responses are content-addressed; normalized caches stay venue-specific.
"""
from __future__ import annotations

from datetime import datetime, timezone
from collections import OrderedDict
import hashlib
import json
import math
from pathlib import Path
from threading import RLock
import time

import pandas as pd
import requests

from .market_data import (MarketDataResult, normalise_ohlcv, _read_cache,
                          _save_cache, _cache_age_seconds, _period_days, _resample, _cache_lock)
from .settings import RAW_DATA_DIR

_LOCK = RLock()
_FAILURES = OrderedDict()
SPECS = {"3m": (60, "3min"), "5m": (300, None), "15m": (900, None),
         "1h": (3600, None), "1d": (86400, None)}


class BitcoinMarketData:
    """BTC-USD means Coinbase BTC/USD, never a composite or Indian validation."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else RAW_DATA_DIR / "coinbase_bitcoin"

    def fetch_with_metadata(self, symbol, period="5d", interval="3m", cache=True):
        if symbol.upper() != "BTC-USD" or interval not in SPECS:
            raise ValueError("Bitcoin test feed supports BTC-USD at 3m/5m/15m/1h/1d only.")
        days = _period_days(period)
        if not days or days > 30 or (interval == "3m" and days > 7):
            raise ValueError("Bitcoin test history is limited to 7 days at 3m, otherwise 30 days.")
        granularity, rule = SPECS[interval]
        path = self.root / f"BTC_USD_{granularity}s.csv"
        with _cache_lock(path):
            cached = _read_cache(path) if cache and path.exists() else None
            age = _cache_age_seconds(path) if cached is not None else None
            now = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
            start = now - pd.Timedelta(days, unit="d")
            enough = cached is not None and cached.Date.min() <= start + pd.Timedelta(granularity, unit="s")
            status, note, attempted = "cache_hit", None, None
            observed = (datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                        if cached is not None else None)
            observed_basis = "saved_cache_write_time" if observed else None
            key=str(path.resolve())
            with _LOCK:failure=_FAILURES.get(key)
            retry_in=max(0,math.ceil(failure['retry_at']-time.monotonic())) if failure else 0
            if retry_in:
                if cached is None or not enough:
                    raise RuntimeError(f"Coinbase retry paused for {retry_in}s; no complete saved test window.")
                data,status=cached,"stale_cache_fallback"
                attempted=failure['attempted_at_utc']
                note=f"Coinbase refresh paused after failure; saved candles only. Retry in {retry_in}s."
            elif cached is None or not enough or age > 20:
                since = start if not enough else max(start, cached.Date.max() - pd.Timedelta(granularity * 3, unit="s"))
                attempted = datetime.now(timezone.utc).isoformat()
                try:
                    downloaded = self._download(since, now, granularity, cache)
                    if enough and downloaded.Date.max()<cached.Date.max():
                        raise ValueError("Coinbase tail is older than the saved source tail.")
                    data = normalise_ohlcv(pd.concat([cached, downloaded], ignore_index=True)) if cached is not None else downloaded
                    # Short chart windows must not erase previously fetched history.
                    retention=now-pd.Timedelta(7 if granularity==60 else 30,unit='d')
                    data = data[(data.Date >= retention.floor(f"{granularity}s")) & (data.Date<=now)].reset_index(drop=True)
                    if cache:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        _save_cache(data, path)
                        observed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                        observed_basis = "saved_cache_write_time"
                    else:
                        observed = datetime.now(timezone.utc).isoformat()
                        observed_basis = "provider_response_received"
                    status, age = ("refreshed" if cached is not None else "first_fetch"), 0
                    with _LOCK:_FAILURES.pop(key,None)
                except (requests.RequestException, ValueError, RuntimeError, OverflowError, OSError) as error:
                    with _LOCK:
                        count=min(_FAILURES.get(key,{}).get('count',0)+1,5)
                        delay=min(300,30*2**(count-1))
                        response=getattr(error,'response',None)
                        try:
                            delay=max(delay,min(3600,math.ceil(float(response.headers.get('Retry-After',0))))) if response is not None else delay
                        except (ValueError,TypeError,OverflowError):pass
                        _FAILURES[key]={'count':count,'retry_at':time.monotonic()+delay,'attempted_at_utc':attempted}
                        _FAILURES.move_to_end(key)
                        while len(_FAILURES)>128:_FAILURES.popitem(last=False)
                    retry_in=delay
                    if cached is None or not enough:
                        raise RuntimeError("Coinbase Bitcoin candles unavailable; no complete saved test window.") from error
                    data, status = cached, "stale_cache_fallback"
                    note = f"Coinbase refresh/cache update failed; saved Coinbase candles only. Retry in {retry_in}s."
            else:
                data = cached
            data = data[data.Date >= start.floor(f"{granularity}s")].reset_index(drop=True)
            output = _resample(data, rule)
            if rule:
                counts = data.set_index("Date").resample(rule).Close.count()
                current = now.floor(rule)
                allowed = counts[(counts == 3) | (counts.index == current)].index
                output = output[output.Date.isin(allowed)].reset_index(drop=True)
            return MarketDataResult(normalise_ohlcv(output), interval, f"{granularity}s", status,
                                    str(path), age, note, "Coinbase BTC/USD REST",
                                    {"venue": "Coinbase Exchange", "product": "BTC-USD", "market": "crypto_test",
                                     "calendar": "24x7_UTC", "adjustment": "unadjusted_spot",
                                     # Cache reads and failed refreshes retain the last successful
                                     # observation; this is not a last-trade timestamp.
                                     "receipt_time_utc": observed,
                                     "receipt_time_basis": observed_basis,
                                     "raw_response_directory": str(self.root / "responses"),
                                     "broker_tick_stream": False, "india_validation": False},
                                    provider_observed_at_utc=observed,
                                    provider_attempted_at_utc=attempted,
                                    refresh_policy={"effective_ttl_seconds": 20, "mode": "continuous_market_tail",
                                                    "market_calendar": "24x7_UTC", "exchange_calendar_verified": False},
                                    refresh_retry_in_seconds=retry_in or None)

    def _download(self, start, end, granularity, archive):
        rows = []
        cursor = start.floor(f"{granularity}s")
        session = requests.Session()
        session.trust_env = False
        deadline=time.monotonic()+60
        try:
            while cursor <= end:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise RuntimeError("Coinbase history request exceeded the 60s download budget.")
                stop = min(end, cursor + pd.Timedelta(granularity * 299, unit="s"))
                response = session.get("https://api.exchange.coinbase.com/products/BTC-USD/candles",
                    params={"granularity": granularity, "start": cursor.isoformat()+"Z", "end": stop.isoformat()+"Z"},
                    headers={"User-Agent": "PatternLens-research/1.0"}, timeout=min(20,remaining),allow_redirects=False)
                response.raise_for_status()
                if getattr(response,'status_code',200)!=200:raise ValueError("Unexpected Coinbase response status")
                payload = response.json()
                if time.monotonic()>deadline:raise RuntimeError("Coinbase history response exceeded the download budget.")
                if not isinstance(payload, list) or any(not isinstance(r, list) or len(r) != 6 for r in payload):
                    raise ValueError("Unexpected Coinbase candle schema")
                try:finite=all(math.isfinite(float(value)) for row in payload for value in row)
                except (ValueError,TypeError,OverflowError):finite=False
                if not finite:raise ValueError("Coinbase returned non-finite or nonnumeric candle values")
                if archive:
                    raw = json.dumps(payload, separators=(",", ":")).encode()
                    digest = hashlib.sha256(raw).hexdigest()
                    directory = self.root / "responses"
                    directory.mkdir(parents=True, exist_ok=True)
                    destination = directory / f"{digest}.json"
                    if not destination.exists():
                        destination.write_bytes(raw)
                rows.extend(payload)
                cursor += pd.Timedelta(granularity * 300, unit="s")
        finally:
            session.close()
        data = pd.DataFrame(rows, columns=["Date", "Low", "High", "Open", "Close", "Volume"])
        data["Date"] = pd.to_datetime(data.Date, unit="s", utc=True).dt.tz_localize(None)
        data = data[(data.Date >= start.floor(f"{granularity}s")) & (data.Date <= end)]
        return normalise_ohlcv(data)
