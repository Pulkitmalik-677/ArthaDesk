from __future__ import annotations

from dataclasses import dataclass, replace
from collections import OrderedDict
from datetime import datetime, timezone
import contextlib
import io
import json
import os
from pathlib import Path
import re
import time
from threading import RLock
from weakref import WeakValueDictionary
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd
import numpy as np
import requests

from .settings import RAW_DATA_DIR, YFINANCE_CACHE_DIR, ensure_project_dirs
from .data_quality import validate_candles


REQUIRED_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]
# Installed yfinance.download resets process-global symbol dictionaries even
# with threads=False. Serialize calls, including higher-timeframe HTTP reads,
# so two client requests cannot mix or invalidate another symbol's result.
_YAHOO_DOWNLOAD_LOCK = RLock()
_CACHE_LOCKS = WeakValueDictionary()
_CACHE_STATE_LOCK = RLock()
_REFRESH_FAILURES = OrderedDict()


def _cache_lock(path):
    key = os.path.abspath(path)
    with _CACHE_STATE_LOCK:
        lock = _CACHE_LOCKS.get(key)
        if lock is None:
            lock = RLock();_CACHE_LOCKS[key] = lock
        return lock


def refresh_policy(symbol, interval, now=None):
    """Open candles refresh quickly even on daily/yearly charts.

    Session times are clock heuristics, not holiday or exchange verification.
    """
    spec = _interval_spec(interval)
    current = now or datetime.fromtimestamp(time.time(), timezone.utc)
    if current.tzinfo is None:current = current.replace(tzinfo=timezone.utc)
    indian = _is_indian_symbol(symbol)
    local = current.astimezone(ZoneInfo('Asia/Kolkata' if indian else 'America/New_York'))
    start_hour,start_minute,end_hour,end_minute = (9,15,15,30) if indian else (9,30,16,0)
    opening = local.replace(hour=start_hour,minute=start_minute,second=0,microsecond=0)
    closing = local.replace(hour=end_hour,minute=end_minute,second=0,microsecond=0)
    active = local.weekday()<5 and opening<=local<closing
    return {'effective_ttl_seconds':min(spec['ttl_seconds'],20) if active else spec['ttl_seconds'],
            'mode':'active_session_tail' if active else 'outside_regular_clock_cache',
            'regular_session_clock_window':active,'exchange_calendar_verified':False,
            'session_open_utc':opening.astimezone(timezone.utc).isoformat() if active else None}


def _refresh_metadata(path,status,policy,attempted=None,retry_in=None):
    observed = None
    if status in {'first_fetch','refreshed'}:
        observed = datetime.now(timezone.utc).isoformat()
    elif path.exists():
        observed = datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()
    return {'provider_observed_at_utc':observed,'provider_attempted_at_utc':attempted,
            'refresh_policy':policy,'refresh_retry_in_seconds':retry_in}

# Yahoo Finance does not offer 3-minute or yearly bars directly. Those are
# safely derived from its 1-minute and monthly bars respectively. Limits are
# provider limits, not product limits, and are surfaced in the UI/API.
INTERVAL_SPECS: dict[str, dict] = {
    "3m": {"provider_interval": "1m", "resample": "3min", "max_days": 7, "ttl_seconds": 30, "refresh_period": "1d"},
    "5m": {"provider_interval": "5m", "resample": None, "max_days": 60, "ttl_seconds": 30, "refresh_period": "5d"},
    "15m": {"provider_interval": "15m", "resample": None, "max_days": 60, "ttl_seconds": 45, "refresh_period": "5d"},
    "1h": {"provider_interval": "60m", "resample": None, "max_days": 730, "ttl_seconds": 90, "refresh_period": "1mo"},
    "1d": {"provider_interval": "1d", "resample": None, "max_days": None, "ttl_seconds": 600, "refresh_period": "5d"},
    "1wk": {"provider_interval": "1wk", "resample": None, "max_days": None, "ttl_seconds": 3600, "refresh_period": "3mo"},
    "1mo": {"provider_interval": "1mo", "resample": None, "max_days": None, "ttl_seconds": 21600, "refresh_period": "1y"},
    "1y": {"provider_interval": "1mo", "resample": "YS", "max_days": None, "ttl_seconds": 86400, "refresh_period": "5y"},
}


@dataclass(frozen=True)
class MarketDataResult:
    data: pd.DataFrame
    requested_interval: str
    provider_interval: str
    cache_status: str
    cache_path: str
    cache_age_seconds: int | None
    provider_note: str | None = None
    provider_name: str = "Yahoo Finance"
    provenance: dict | None = None
    provider_observed_at_utc: str | None = None
    provider_attempted_at_utc: str | None = None
    refresh_policy: dict | None = None
    refresh_retry_in_seconds: int | None = None


def normalise_ohlcv(frame: pd.DataFrame, minimum_rows: int = 2) -> pd.DataFrame:
    """Return chronological, non-duplicated OHLCV data without provider-specific columns."""
    if frame is None or frame.empty:
        raise ValueError("The market-data provider returned no rows.")

    data = frame.copy()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = [str(column[0]) for column in data.columns]

    rename_map = {column: str(column).title() for column in data.columns}
    data = data.rename(columns=rename_map)
    if "Date" not in data.columns:
        data = data.reset_index()
        data = data.rename(columns={data.columns[0]: "Date"})

    missing = {"Open", "High", "Low", "Close"} - set(data.columns)
    if missing:
        raise ValueError(f"Market data is missing OHLC columns: {sorted(missing)}")
    if "Volume" not in data.columns:
        data["Volume"] = 0.0

    data = data[REQUIRED_COLUMNS].copy()
    data["Date"] = pd.to_datetime(data["Date"], utc=True, errors="coerce").dt.tz_localize(None)
    for column in REQUIRED_COLUMNS[1:]:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    invalid = (~np.isfinite(data[["Open", "High", "Low", "Close"]]).all(axis=1)
               | (data["High"] < data[["Open", "Low", "Close"]].max(axis=1))
               | (data["Low"] > data[["Open", "High", "Close"]].min(axis=1)))
    if invalid.any():
        raise ValueError(f"Invalid OHLC geometry in {int(invalid.sum())} provider rows")
    data = data.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)
    if len(data) < minimum_rows:
        raise ValueError(f"At least {minimum_rows} OHLC rows are required for this request.")
    validate_candles(data)
    return data


class YahooMarketData:
    """Cache-first Yahoo Finance adapter with safe interval derivation and stale fallback."""

    def fetch(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> pd.DataFrame:
        return self.fetch_with_metadata(symbol, period, interval, cache).data

    def fetch_with_metadata(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> MarketDataResult:
        path = self._cache_path(symbol,_interval_spec(interval)['provider_interval'])
        # Coalesce a chart refresh and market-board check of the same cache.
        with _cache_lock(path):
            return self._fetch_with_metadata(symbol,period,interval,cache)

    def _fetch_with_metadata(self, symbol: str, period: str, interval: str, cache: bool) -> MarketDataResult:
        spec = _interval_spec(interval)
        _validate_period(period, spec)
        ensure_project_dirs()
        cache_path = self._cache_path(symbol, spec["provider_interval"])
        cached = _read_cache(cache_path) if cache and cache_path.exists() else None
        # Preserve data fetched by the first version of this project. Moving it
        # into the interval cache makes the upgrade fast instead of forcing a
        # needless redownload before a user can see a chart.
        if cached is None and cache:
            legacy_path = self._legacy_cache_path(symbol, period, spec["provider_interval"])
            if legacy_path.exists():
                cached = _read_cache(legacy_path)
                if cached is not None:
                    legacy_stat = legacy_path.stat()
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cached.to_csv(cache_path, index=False)
                    # Migration is not a provider fetch. Preserve age so an old
                    # snapshot cannot become a fresh cache hit by being copied.
                    os.utime(cache_path, (legacy_stat.st_atime, legacy_stat.st_mtime))
        cache_age = _cache_age_seconds(cache_path) if cached is not None else None
        # A long first-to-last span does not prove the gap between old history
        # and today's tail was fetched. Old caches need a full requested-window
        # backfill once; repeat it after the incremental overlap expires.
        backfill_ready = cached is not None and _backfill_ready(cache_path, period, spec)
        # Providers can return fewer sessions across holidays/new listings.
        # A successful full-window request may be reused without inventing
        # missing sessions or redownloading it on every socket heartbeat.
        enough_history = cached is not None and (_has_requested_coverage(cached, period) or backfill_ready)
        policy = refresh_policy(symbol,interval)
        fetched_before_open = (policy['regular_session_clock_window'] and cached is not None
            and cache_path.stat().st_mtime < datetime.fromisoformat(policy['session_open_utc']).timestamp())
        with _CACHE_STATE_LOCK:
            failure = _REFRESH_FAILURES.get(os.path.abspath(cache_path))
            retry_in = max(0,int(failure['retry_at']-time.monotonic()+.999)) if failure else 0
        if cached is not None and retry_in:
            return replace(self._result(_slice_period(_resample(cached,spec['resample']),period),interval,spec,
                'stale_cache_fallback',cache_path,cache_age,'Provider refresh retry is backing off; showing saved bars.'),
                **_refresh_metadata(cache_path,'stale_cache_fallback',policy,failure['attempted_at_utc'],retry_in))
        if cache and cached is None and retry_in:
            raise RuntimeError(f'Provider unavailable; refresh retry is backing off for {retry_in}s.')
        fresh = cached is not None and cache_age is not None and cache_age < policy['effective_ttl_seconds'] and enough_history and backfill_ready and not fetched_before_open

        if fresh:
            return replace(self._result(_slice_period(_resample(cached, spec["resample"]), period), interval, spec, "cache_hit", cache_path, cache_age),
                           **_refresh_metadata(cache_path,'cache_hit',policy))

        full_refresh = not enough_history or not backfill_ready
        provider_period = period if full_refresh else spec["refresh_period"]
        attempted = datetime.now(timezone.utc).isoformat()
        try:
            downloaded = self._download(symbol, provider_period, spec["provider_interval"])
            merged = _merge_ohlcv(cached, downloaded) if cached is not None else downloaded
            if cache:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                _save_cache(merged, cache_path)
                if full_refresh:
                    _save_backfill_metadata(cache_path, period, spec)
            status = "refreshed" if cached is not None else "first_fetch"
            result = _slice_period(_resample(merged, spec["resample"]), period)
            with _CACHE_STATE_LOCK:_REFRESH_FAILURES.pop(os.path.abspath(cache_path),None)
            return replace(self._result(result, interval, spec, status, cache_path, 0),
                           **_refresh_metadata(cache_path,status,policy,attempted))
        except (ValueError, RuntimeError, OSError, requests.RequestException) as error:
            with _CACHE_STATE_LOCK:
                key=os.path.abspath(cache_path);previous=_REFRESH_FAILURES.get(key,{})
                count=min(previous.get('count',0)+1,5);delay=min(300,30*2**(count-1))
                _REFRESH_FAILURES[key]={'count':count,'retry_at':time.monotonic()+delay,'attempted_at_utc':attempted}
                _REFRESH_FAILURES.move_to_end(key)
                while len(_REFRESH_FAILURES)>128:_REFRESH_FAILURES.popitem(last=False)
            if cached is None:
                raise
            # A live feed outage must not make previously fetched data unusable.
            result = _slice_period(_resample(cached, spec["resample"]), period)
            note = 'Provider refresh failed; showing the last saved source bars.'
            return replace(self._result(result, interval, spec, "stale_cache_fallback", cache_path, cache_age, note),
                           **_refresh_metadata(cache_path,'stale_cache_fallback',policy,attempted,delay))

    def _download(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        try:
            import yfinance as yf
        except ImportError as error:
            raise RuntimeError("Install project dependencies before using the market-data adapter.") from error

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                # yfinance reports failed retries directly to stderr even when
                # the request will safely fall back to our saved cache. Keep
                # the terminal/dashboard focused on the usable result.
                with _YAHOO_DOWNLOAD_LOCK, contextlib.redirect_stderr(io.StringIO()):
                    yf.set_tz_cache_location(str(YFINANCE_CACHE_DIR))
                    raw = yf.download(
                        tickers=symbol,
                        period=period,
                        interval=interval,
                        auto_adjust=False,
                        progress=False,
                        group_by="column",
                        threads=False,
                        timeout=20,
                    )
                    if raw is not None and isinstance(raw.columns, pd.MultiIndex):
                        tickers = set(raw.columns.get_level_values(-1).astype(str))
                        if tickers != {symbol.upper()}:
                            raise ValueError("Provider response does not match the requested symbol.")
                    return normalise_ohlcv(raw)
            except (ValueError, RuntimeError) as error:
                last_error = error
                if attempt == 0:
                    time.sleep(1)
        raise RuntimeError(f"Provider data download failed for {symbol} ({interval}, {period}). {last_error}")

    @staticmethod
    def _cache_path(symbol: str, provider_interval: str) -> Path:
        safe_symbol = re.sub(r"[^A-Za-z0-9_-]+", "_", symbol.upper()).strip("_")
        safe_interval = provider_interval.replace("/", "_")
        return RAW_DATA_DIR / "market_cache" / f"{safe_symbol}_{safe_interval}.csv"

    @staticmethod
    def _legacy_cache_path(symbol: str, period: str, provider_interval: str) -> Path:
        safe_symbol = re.sub(r"[^A-Za-z0-9_-]+", "_", symbol.upper()).strip("_")
        safe_interval = provider_interval.replace("/", "_")
        return RAW_DATA_DIR / f"{safe_symbol}_{period}_{safe_interval}.csv"

    @staticmethod
    def _result(
        data: pd.DataFrame,
        requested_interval: str,
        spec: dict,
        cache_status: str,
        cache_path: Path,
        cache_age_seconds: int | None,
        provider_note: str | None = None,
    ) -> MarketDataResult:
        if len(data) < 2:
            raise ValueError("Not enough cached or live bars exist for the requested period and timeframe.")
        return MarketDataResult(
            data=data.reset_index(drop=True),
            requested_interval=requested_interval,
            provider_interval=str(spec["provider_interval"]),
            cache_status=cache_status,
            cache_path=str(cache_path),
            cache_age_seconds=cache_age_seconds,
            provider_note=provider_note,
        )


class AlpacaMarketData(YahooMarketData):
    """US equity bars from one explicitly identified Alpaca feed.

    Alpaca and Yahoo caches never share files: their exchange coverage and
    adjustment rules differ, so splicing their bars would corrupt indicators.
    """

    TIMEFRAMES = {"1m": "1Min", "5m": "5Min", "15m": "15Min", "60m": "1Hour",
                  "1d": "1Day", "1wk": "1Week", "1mo": "1Month"}

    def __init__(self, key_id: str | None = None, secret_key: str | None = None, feed: str | None = None):
        self.key_id = key_id or os.getenv("ALPACA_API_KEY_ID")
        self.secret_key = secret_key or os.getenv("ALPACA_API_SECRET_KEY")
        self.feed = (feed or os.getenv("ALPACA_FEED", "iex")).lower()
        if self.feed not in {"iex", "sip"}:
            raise ValueError("ALPACA_FEED must be iex or sip.")

    def fetch_with_metadata(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> MarketDataResult:
        if not self.key_id or not self.secret_key:
            raise RuntimeError("Alpaca credentials are missing. Set ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY locally.")
        if not _is_us_equity_symbol(symbol):
            raise ValueError("Alpaca stock bars require a US equity or ETF symbol; indices such as ^GSPC are not supported.")
        spec = _interval_spec(interval)
        _validate_period(period, spec)
        cache_path = self._cache_path(symbol, spec["provider_interval"])
        # Split-adjusted historical bars can change after a corporate action.
        # Refresh the full daily+ history once per day instead of only merging
        # a short tail into older values with different adjustment factors.
        if cache and interval in {"1d", "1wk", "1mo", "1y"} and cache_path.exists() and _cache_age_seconds(cache_path) >= 86400:
            try:
                raw = self._download(symbol, period, spec["provider_interval"])
                sliced = _slice_period(_resample(raw, spec["resample"]), period)
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.{time.time_ns()}.tmp")
                raw.to_csv(temporary, index=False)
                temporary.replace(cache_path)
                return replace(self._result(sliced, interval, spec, "refreshed", cache_path, 0),
                               provider_name=f"Alpaca {self.feed.upper()}")
            except (RuntimeError, ValueError, OSError) as error:
                saved = _read_cache(cache_path)
                if saved is None:
                    raise
                sliced = _slice_period(_resample(saved, spec["resample"]), period)
                return replace(self._result(sliced, interval, spec,
                                            "stale_cache_fallback", cache_path, _cache_age_seconds(cache_path),
                                            f"Full-history refresh failed; showing saved bars. {error}"),
                               provider_name=f"Alpaca {self.feed.upper()}")
        result = super().fetch_with_metadata(symbol, period, interval, cache)
        return replace(result, provider_name=f"Alpaca {self.feed.upper()}")

    def _cache_path(self, symbol: str, provider_interval: str) -> Path:
        safe_symbol = re.sub(r"[^A-Za-z0-9_-]+", "_", symbol.upper()).strip("_")
        return RAW_DATA_DIR / "market_cache" / f"alpaca_{self.feed}" / f"{safe_symbol}_{provider_interval}.csv"

    def _legacy_cache_path(self, symbol: str, period: str, provider_interval: str) -> Path:
        # A legacy Yahoo file must never be imported into an Alpaca history.
        return RAW_DATA_DIR / "market_cache" / "no_alpaca_legacy" / f"{symbol}_{period}_{provider_interval}.csv"

    def _download(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        timeframe = self.TIMEFRAMES[interval]
        now = datetime.now(timezone.utc)
        if period == "max":
            start = "2016-01-01T00:00:00Z"
        else:
            match = re.fullmatch(r"(\d+)(d|mo|y)", period)
            if match is None:
                raise ValueError("Invalid Alpaca history period.")
            count, unit = int(match.group(1)), match.group(2)
            offset = pd.DateOffset(days=count) if unit == "d" else pd.DateOffset(months=count) if unit == "mo" else pd.DateOffset(years=count)
            start = (pd.Timestamp(now) - offset).isoformat()
        params = {"timeframe": timeframe, "start": start, "end": now.isoformat(),
                  "feed": self.feed, "adjustment": "split", "limit": 10000, "sort": "asc"}
        headers = {"APCA-API-KEY-ID": self.key_id, "APCA-API-SECRET-KEY": self.secret_key,
                   "Accept": "application/json"}
        url = f"https://data.alpaca.markets/v2/stocks/{symbol.upper()}/bars"
        bars: list[dict] = []
        for _ in range(20):
            for attempt in range(3):
                try:
                    response = requests.get(url, params=params, headers=headers, timeout=15)
                except requests.RequestException as error:
                    if attempt == 2:
                        raise RuntimeError(f"Alpaca request failed: {type(error).__name__}.") from error
                    time.sleep(attempt + 1)
                    continue
                if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    time.sleep(attempt + 1)
                    continue
                break
            if response.status_code != 200:
                reason = {401: "invalid credentials", 403: "feed not entitled",
                          429: "rate limited"}.get(response.status_code, f"HTTP {response.status_code}")
                raise RuntimeError(f"Alpaca {self.feed.upper()} {reason}; no new bars were accepted.")
            try:
                payload = response.json()
                page = payload.get("bars") or []
                if not isinstance(page, list):
                    raise ValueError("Invalid bars payload")
                bars.extend(page)
                token = payload.get("next_page_token")
            except (ValueError, AttributeError, TypeError) as error:
                raise RuntimeError("Alpaca returned an invalid bars response.") from error
            if not token:
                break
            params["page_token"] = token
        else:
            raise RuntimeError("Alpaca history exceeded the page limit; choose a shorter period.")
        if not bars:
            raise RuntimeError(f"Alpaca returned no {timeframe} bars for {symbol.upper()} in the selected period.")
        frame = pd.DataFrame(bars).rename(columns={"t": "Date", "o": "Open", "h": "High",
                                                   "l": "Low", "c": "Close", "v": "Volume"})
        return normalise_ohlcv(frame)


def _is_us_equity_symbol(symbol: str) -> bool:
    return re.fullmatch(r"[A-Z][A-Z0-9-]{0,14}", symbol.upper()) is not None


def _is_indian_symbol(symbol: str) -> bool:
    symbol = symbol.upper()
    return symbol.endswith((".NS", ".BO")) or symbol in {"^NSEI", "^NSEBANK"}


class UpstoxMarketData(YahooMarketData):
    """Authenticated, REST-polled Indian OHLCV; never shares Yahoo cache files.

    Broker access is optional. The token is read from the environment and is
    never stored with candles or returned by the API. This is candle polling,
    not the Upstox tick WebSocket.
    """

    BASE = "https://api.upstox.com"
    INDIA_TZ = ZoneInfo("Asia/Kolkata")
    FRAMES = {"1m": ("minutes", 1), "5m": ("minutes", 5), "15m": ("minutes", 15),
              "60m": ("hours", 1), "1d": ("days", 1), "1wk": ("weeks", 1), "1mo": ("months", 1)}
    INDEX_QUERY = {"^NSEI": "Nifty 50", "^NSEBANK": "Nifty Bank"}

    def __init__(self, access_token: str | None = None):
        self.access_token = access_token or os.getenv("UPSTOX_ACCESS_TOKEN")
        self._keys: dict[str, str] = {}

    def fetch_with_metadata(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> MarketDataResult:
        if not self.access_token:
            raise RuntimeError("UPSTOX_ACCESS_TOKEN is missing; set it in this terminal or use the Yahoo research fallback.")
        if not _is_indian_symbol(symbol):
            raise ValueError("Upstox adapter currently supports NSE/BSE stocks and NIFTY 50/BANK indices only.")
        spec = _interval_spec(interval)
        _validate_period(period, spec)
        cache_path = self._cache_path(symbol, spec["provider_interval"])
        # Re-fetch an entire daily-or-longer history each day: merging a tail
        # across a corporate action may splice incompatible price scales.
        if cache and interval in {"1d", "1wk", "1mo", "1y"} and cache_path.exists() and _cache_age_seconds(cache_path) >= 86400:
            try:
                raw = self._download(symbol, period, spec["provider_interval"])
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.{time.time_ns()}.tmp")
                raw.to_csv(temporary, index=False)
                temporary.replace(cache_path)
                result = self._result(_slice_period(_resample(raw, spec["resample"]), period), interval, spec, "refreshed", cache_path, 0)
                return replace(result, provider_name="Upstox India REST", provider_note="REST-polled candles; latest bar completion is unverified.")
            except (RuntimeError, ValueError, OSError) as error:
                saved = _read_cache(cache_path)
                if saved is None:
                    raise
                result = self._result(_slice_period(_resample(saved, spec["resample"]), period), interval, spec,
                                      "stale_cache_fallback", cache_path, _cache_age_seconds(cache_path),
                                      f"Full-history refresh failed; showing saved bars. {error}")
                return replace(result, provider_name="Upstox India REST")
        result = super().fetch_with_metadata(symbol, period, interval, cache)
        note = result.provider_note or "REST-polled candles; latest bar completion is unverified."
        return replace(result, provider_name="Upstox India REST", provider_note=note)

    def _cache_path(self, symbol: str, provider_interval: str) -> Path:
        safe_symbol = re.sub(r"[^A-Za-z0-9_-]+", "_", symbol.upper()).strip("_")
        return RAW_DATA_DIR / "market_cache" / "upstox_india" / f"{safe_symbol}_{provider_interval}.csv"

    def _legacy_cache_path(self, symbol: str, period: str, provider_interval: str) -> Path:
        return RAW_DATA_DIR / "market_cache" / "no_upstox_legacy" / f"{symbol}_{period}_{provider_interval}.csv"

    def _get(self, path: str, params: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.access_token}", "Accept": "application/json"}
        response = None
        for attempt in range(3):
            try:
                response = requests.get(f"{self.BASE}{path}", params=params, headers=headers, timeout=15)
            except requests.RequestException as error:
                if attempt == 2:
                    raise RuntimeError(f"Upstox request failed: {type(error).__name__}.") from error
                time.sleep(attempt + 1)
                continue
            if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                time.sleep(attempt + 1)
                continue
            break
        if response.status_code != 200:
            reason = {401: "token expired or invalid", 403: "market data not entitled", 429: "rate limited"}.get(
                response.status_code, f"HTTP {response.status_code}")
            raise RuntimeError(f"Upstox {reason}; no new bars were accepted.")
        try:
            payload = response.json()
        except ValueError as error:
            raise RuntimeError("Upstox returned invalid JSON.") from error
        if not isinstance(payload, dict) or payload.get("status") != "success" or not isinstance(payload.get("data"), (dict, list)):
            raise RuntimeError("Upstox returned an invalid data response.")
        return payload

    def _instrument_key(self, symbol: str) -> str:
        symbol = symbol.upper()
        if symbol in self._keys:
            return self._keys[symbol]
        index = symbol in self.INDEX_QUERY
        exchange = "BSE" if symbol.endswith(".BO") else "NSE"
        query = self.INDEX_QUERY.get(symbol, symbol.removesuffix(".NS").removesuffix(".BO"))
        payload = self._get("/v2/instruments/search", {"query": query, "exchanges": exchange,
                                                       "segments": "INDEX" if index else "EQ", "records": 30})
        rows = payload["data"]
        if not isinstance(rows, list):
            raise RuntimeError("Upstox instrument search returned an invalid list.")
        segment = f"{exchange}_{'INDEX' if index else 'EQ'}"
        exact = [item for item in rows if isinstance(item, dict) and item.get("segment") == segment and
                 str(item.get("trading_symbol", "")).upper() == query.upper() and item.get("instrument_key")]
        if len(exact) != 1:
            raise ValueError(f"Could not uniquely map {symbol} to an Upstox {segment} instrument. Check the symbol.")
        key = str(exact[0]["instrument_key"])
        self._keys[symbol] = key
        return key

    def _download(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        unit, step = self.FRAMES[interval]
        now = datetime.now(self.INDIA_TZ).date()
        if period == "max":
            start = pd.Timestamp("2022-01-01" if unit in {"minutes", "hours"} else "2000-01-01").date()
        else:
            match = re.fullmatch(r"(\d+)(d|mo|y)", period)
            if match is None:
                raise ValueError("Invalid Upstox history period.")
            count, measure = int(match.group(1)), match.group(2)
            offset = pd.DateOffset(days=count) if measure == "d" else pd.DateOffset(months=count) if measure == "mo" else pd.DateOffset(years=count)
            start = (pd.Timestamp(now) - offset).date()
        if unit in {"minutes", "hours"} and start < pd.Timestamp("2022-01-01").date():
            raise ValueError("Upstox documents intraday history only from January 2022; choose a shorter period.")
        key = quote(self._instrument_key(symbol), safe="")
        max_chunk_days = 30 if unit == "minutes" and step <= 15 else 90 if unit in {"minutes", "hours"} else 3650
        frames = []
        cursor = pd.Timestamp(start)
        final = pd.Timestamp(now)
        while cursor <= final:
            end = min(cursor + pd.DateOffset(days=max_chunk_days-1), final)
            path = f"/v3/historical-candle/{key}/{unit}/{step}/{end.date()}/{cursor.date()}"
            rows = self._get(path)["data"].get("candles")
            if not isinstance(rows, list):
                raise RuntimeError("Upstox historical candles response was invalid.")
            frames.extend(rows)
            cursor = end + pd.DateOffset(days=1)
        if unit in {"minutes", "hours"}:
            today = self._get(f"/v3/historical-candle/intraday/{key}/{unit}/{step}")["data"].get("candles")
            if not isinstance(today, list):
                raise RuntimeError("Upstox intraday candles response was invalid.")
            frames.extend(today)
        if not frames:
            raise RuntimeError(f"Upstox returned no {interval} bars for {symbol}.")
        if any(not isinstance(row, list) or len(row) < 6 for row in frames):
            raise RuntimeError("Upstox returned malformed candle rows.")
        return normalise_ohlcv(pd.DataFrame([row[:6] for row in frames],
                                             columns=["Date", "Open", "High", "Low", "Close", "Volume"]))


class MarketDataRouter:
    """Select one data source per request without mixing provider histories."""

    def __init__(self, provider: str | None = None):
        self.provider = (provider or os.getenv("MARKET_DATA_PROVIDER", "auto")).lower()
        if self.provider not in {"auto", "alpaca", "upstox", "yahoo", "coinbase"}:
            raise ValueError("MARKET_DATA_PROVIDER must be auto, alpaca, upstox, yahoo or coinbase.")
        from .bitcoin_feed import BitcoinMarketData
        self.bitcoin = BitcoinMarketData()
        self.yahoo = YahooMarketData()
        self.alpaca = AlpacaMarketData()
        self.upstox = UpstoxMarketData()

    def _client(self, symbol: str):
        if self.provider == "coinbase" or (self.provider == "auto" and symbol.upper() == "BTC-USD"):
            return self.bitcoin
        if self.provider == "yahoo":
            return self.yahoo
        if self.provider == "alpaca":
            return self.alpaca
        if self.provider == "upstox":
            return self.upstox
        if _is_indian_symbol(symbol) and self.upstox.access_token:
            return self.upstox
        if _is_us_equity_symbol(symbol) and self.alpaca.key_id and self.alpaca.secret_key:
            return self.alpaca
        return self.yahoo

    def fetch_with_metadata(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> MarketDataResult:
        client = self._client(symbol)
        try:
            return client.fetch_with_metadata(symbol, period, interval, cache)
        except (RuntimeError, ValueError) as error:
            if (self.provider == "auto" and client is self.yahoo and _is_us_equity_symbol(symbol)
                    and ("returned no rows" in str(error) or "Provider data download failed" in str(error))):
                raise RuntimeError(f"Yahoo could not supply {symbol.upper()} bars. The feed may be rate limited. Configure Alpaca credentials or retry later.") from error
            raise

    def fetch(self, symbol: str, period: str = "2y", interval: str = "1d", cache: bool = True) -> pd.DataFrame:
        return self.fetch_with_metadata(symbol, period, interval, cache).data

    def saved_bars(self, symbol: str, period: str = "2y", interval: str = "1d") -> tuple[pd.DataFrame, Path] | None:
        """Bars this provider already saved, with their file, or None. Never downloads."""
        spec = _interval_spec(interval)
        path = self._client(symbol)._cache_path(symbol, spec["provider_interval"])
        data = _read_cache(path) if path.exists() else None
        return None if data is None else (_slice_period(_resample(data, spec["resample"]), period), path)


def _interval_spec(interval: str) -> dict:
    normalised = interval.strip().lower()
    if normalised not in INTERVAL_SPECS:
        allowed = ", ".join(INTERVAL_SPECS)
        raise ValueError(f"Unsupported interval '{interval}'. Choose one of: {allowed}.")
    return INTERVAL_SPECS[normalised]


def _validate_period(period: str, spec: dict) -> None:
    if period == "max":
        if spec["max_days"] is not None:
            raise ValueError("This intraday timeframe has a provider history limit. Choose one of the offered short periods.")
        return
    match = re.fullmatch(r"(\d+)(d|mo|y)", period)
    if not match:
        raise ValueError("Period must look like 1d, 5d, 1mo, 6mo, 2y, 10y, 20y, or max.")
    number, unit = int(match.group(1)), match.group(2)
    days = number if unit == "d" else number * 30 if unit == "mo" else number * 365
    max_days = spec["max_days"]
    if max_days is not None and days > max_days:
        raise ValueError(f"The selected provider supports at most {max_days} days for this timeframe.")


def _read_cache(path: Path) -> pd.DataFrame | None:
    try:
        return normalise_ohlcv(pd.read_csv(path))
    except (OSError, ValueError, pd.errors.ParserError):
        return None


def _save_cache(data: pd.DataFrame, path: Path) -> None:
    """Readers see a complete old or new file, never a half-written CSV."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        data.to_csv(temporary, index=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _period_days(period: str) -> int | None:
    if period == "max":
        return None
    match = re.fullmatch(r"([1-9][0-9]*)(d|mo|y)", period)
    if match is None:
        return 0
    return int(match[1]) * {"d": 1, "mo": 30, "y": 365}[match[2]]


def _backfill_ready(path: Path, period: str, spec: dict) -> bool:
    try:
        metadata = json.loads(path.with_suffix(".coverage.json").read_text(encoding="utf-8"))
        if metadata["version"] != 1 or metadata["provider_interval"] != spec["provider_interval"]:
            return False
        age = time.time() - float(metadata["full_request_at_unix"])
        if not 0 <= age <= _period_days(spec["refresh_period"]) * 86400:
            return False
        saved_days, requested_days = _period_days(metadata["full_request_period"]), _period_days(period)
        return saved_days is None or (requested_days is not None and saved_days >= requested_days)
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _save_backfill_metadata(path: Path, period: str, spec: dict) -> None:
    # This records a complete-window REQUEST, not independently verified
    # exchange session coverage. Provider omissions remain possible.
    destination = path.with_suffix(".coverage.json")
    temporary = destination.with_name(f"{destination.name}.{os.getpid()}.{time.time_ns()}.tmp")
    metadata = {"version": 1, "provider_interval": spec["provider_interval"],
                "full_request_period": period, "full_request_at_unix": time.time(),
                "exchange_coverage_verified": False}
    try:
        temporary.write_text(json.dumps(metadata), encoding="utf-8")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _cache_age_seconds(path: Path) -> int:
    return max(0, int(time.time() - path.stat().st_mtime))


def _merge_ohlcv(cached: pd.DataFrame | None, downloaded: pd.DataFrame) -> pd.DataFrame:
    if cached is None or cached.empty:
        return downloaded
    return normalise_ohlcv(pd.concat([cached, downloaded], ignore_index=True))


def _resample(data: pd.DataFrame, rule: str | None) -> pd.DataFrame:
    if rule is None:
        return data
    indexed = data.set_index("Date")
    resampled = indexed.resample(rule).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Open", "High", "Low", "Close"]).reset_index()
    return normalise_ohlcv(resampled)


def _has_requested_coverage(data: pd.DataFrame, period: str) -> bool:
    if period == "max":
        return len(data) >= 2
    match = re.fullmatch(r"(\d+)(d|mo|y)", period)
    if not match:
        return False
    count, unit = int(match.group(1)), match.group(2)
    offset = pd.DateOffset(days=count) if unit == "d" else pd.DateOffset(months=count) if unit == "mo" else pd.DateOffset(years=count)
    return pd.Timestamp(data["Date"].min()) <= pd.Timestamp(data["Date"].max()) - offset


def _slice_period(data: pd.DataFrame, period: str) -> pd.DataFrame:
    if period == "max":
        return data
    match = re.fullmatch(r"(\d+)(d|mo|y)", period)
    if not match:
        return data
    count, unit = int(match.group(1)), match.group(2)
    offset = pd.DateOffset(days=count) if unit == "d" else pd.DateOffset(months=count) if unit == "mo" else pd.DateOffset(years=count)
    anchor = pd.Timestamp(data["Date"].max())
    sliced = data[pd.to_datetime(data["Date"]) >= anchor - offset].copy()
    return normalise_ohlcv(sliced, minimum_rows=2)


def load_ohlcv_csv(path: str | Path) -> pd.DataFrame:
    return normalise_ohlcv(pd.read_csv(path))
