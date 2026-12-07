"""Opt-in, read-only Angel One SmartAPI candle adapter (backup source).

Yahoo stays the default. Nothing here is wired into ``MarketDataRouter``, so the live app can never switch to it by
itself, and the five Angel One keys are read only by this module (process environment, then ``.env.local``) and never
exported. They are deliberately absent from ``local_config.LOCAL_KEYS``.

Gates, the same shape as the Upstox qualification:

* all four credentials present (API key, client code, PIN, TOTP secret), **and**
* ``ANGELONE_OPT_IN=1``.

Without them ``credential_gate`` reports ``not run: no credentials`` and no connection is opened. Only three requests are
ever allowed (login, historical candles, the public scrip master), within a request budget. No order, portfolio, profile or
streaming endpoint can be reached. The token lives in memory only and is never printed, saved or put in a URL.

The request shapes follow public SmartAPI documentation and tutorials as read on 17 November 2026. They have **not** been
verified against a live account: until keys are supplied this module is covered by mocked tests only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .market_data import normalise_ohlcv

NOT_RUN_NO_CREDENTIALS = "not run: no credentials"
NOT_RUN_NOT_OPTED_IN = "not run: not opted in"
CREDENTIAL_KEYS = ("ANGELONE_API_KEY", "ANGELONE_CLIENT_CODE", "ANGELONE_PIN", "ANGELONE_TOTP_SECRET", "ANGELONE_OPT_IN")
BASE_URL = "https://apiconnect.angelone.in"
LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
CANDLE_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
SCRIP_MASTER_URL = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
ALLOWED_REQUESTS = {("POST", BASE_URL + LOGIN_PATH), ("POST", BASE_URL + CANDLE_PATH), ("GET", SCRIP_MASTER_URL)}
INTERVALS = {"1m": "ONE_MINUTE", "5m": "FIVE_MINUTE", "15m": "FIFTEEN_MINUTE", "30m": "THIRTY_MINUTE", "60m": "ONE_HOUR", "1d": "ONE_DAY"}
# Days per request. Conservative: the provider returns a limited window per call and a smaller one for short intervals.
CHUNK_DAYS = {"ONE_MINUTE": 20, "FIVE_MINUTE": 60, "FIFTEEN_MINUTE": 100, "THIRTY_MINUTE": 100, "ONE_HOUR": 200, "ONE_DAY": 365}
PAUSE_SECONDS = 0.5
INDEX_NAMES = {"^NSEI": "Nifty 50", "^NSEBANK": "Nifty Bank"}
IST = ZoneInfo("Asia/Kolkata")


class AngelOneRefusal(RuntimeError):
    """A request or input this adapter will not make."""


# ---------------------------------------------------------------- credentials and gate

def read_local_credentials(project_root, environ=None) -> dict:
    """Process environment first, then ``.env.local``, for the five Angel One keys only. Values are returned, never exported."""
    env = os.environ if environ is None else environ
    values = {key: (env.get(key) or "").strip() for key in CREDENTIAL_KEYS}
    path = Path(project_root) / ".env.local"
    try:
        if path.stat().st_size <= 65536:
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = (part.strip() for part in line.split("=", 1))
                if key in CREDENTIAL_KEYS and not values[key]:
                    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                        value = value[1:-1]
                    values[key] = value.strip()
    except (OSError, UnicodeError):
        pass
    return values


def credential_gate(project_root, environ=None) -> dict:
    values = read_local_credentials(project_root, environ)
    missing = [k for k in CREDENTIAL_KEYS[:4] if not values[k]]
    if missing:
        return {"run": False, "status": NOT_RUN_NO_CREDENTIALS, "missing": [k for k in missing],
                "reason": "One or more Angel One credentials are not set in the process environment or .env.local. No network call was made."}
    if values["ANGELONE_OPT_IN"] != "1":
        return {"run": False, "status": NOT_RUN_NOT_OPTED_IN, "missing": [],
                "reason": "Set ANGELONE_OPT_IN=1 to allow a bounded, read-only run. No network call was made."}
    return {"run": True, "status": "ready", "credentials": {k: values[k] for k in CREDENTIAL_KEYS[:4]}}


def not_run_report(gate) -> dict:
    return {"status": gate["status"], "reason": gate["reason"], "provider": "Angel One SmartAPI", "network_calls_made": 0,
            "paid_api_usage_enabled": False, "orders_placed": False, "default_provider_unchanged": "Yahoo Finance"}


def totp(secret: str, at: float | None = None, digits: int = 6, step: int = 30) -> str:
    """RFC 6238 time-based one-time password (HMAC-SHA1), so no extra dependency is needed."""
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8), casefold=True)
    counter = struct.pack(">Q", int((time.time() if at is None else at) // step))
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


# ---------------------------------------------------------------- guarded read-only client

class GuardedAngelOne:
    """Login, candles and the public scrip master, nothing else, within a request budget."""

    def __init__(self, credentials, *, max_requests=60, session=None, sleep=time.sleep, now=None):
        self._credentials = dict(credentials)
        self._session = session or requests.Session()
        self._session.trust_env = False
        self._sleep, self._now = sleep, now or (lambda: datetime.now(timezone.utc))
        self.max_requests, self.requests_made = max_requests, 0
        self._jwt, self._scrip = None, None

    # -- the only door to the network ------------------------------------------------------
    def _send(self, method, url, **kwargs):
        if (method, url) not in ALLOWED_REQUESTS:
            raise AngelOneRefusal(f"{method} {url.split('?')[0]} is outside the read-only allowlist")
        if self.requests_made >= self.max_requests:
            raise AngelOneRefusal(f"Request budget of {self.max_requests} exhausted")
        self.requests_made += 1
        try:
            response = self._session.request(method, url, timeout=15, allow_redirects=False, **kwargs)
        except requests.RequestException as error:
            raise RuntimeError(f"Angel One request failed: {type(error).__name__}.") from error
        if response.status_code != 200:
            reason = {401: "credentials rejected", 403: "access denied or not entitled", 429: "rate limited"}.get(
                response.status_code, f"HTTP {response.status_code}")
            raise RuntimeError(f"Angel One {reason}; nothing was accepted.")
        try:
            return response.json()
        except ValueError as error:
            raise RuntimeError("Angel One returned invalid JSON.") from error

    def _headers(self, auth=True):
        headers = {"Content-Type": "application/json", "Accept": "application/json", "X-UserType": "USER", "X-SourceID": "WEB",
                   "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1", "X-MACAddress": "00:00:00:00:00:00",
                   "X-PrivateKey": self._credentials["ANGELONE_API_KEY"]}
        if auth:
            headers["Authorization"] = "Bearer " + self._jwt
        return headers

    def login(self):
        payload = self._send("POST", BASE_URL + LOGIN_PATH, headers=self._headers(auth=False), json={
            "clientcode": self._credentials["ANGELONE_CLIENT_CODE"], "password": self._credentials["ANGELONE_PIN"],
            "totp": totp(self._credentials["ANGELONE_TOTP_SECRET"], self._now().timestamp())})
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(payload, dict) or payload.get("status") is not True or not isinstance(data, dict) or not data.get("jwtToken"):
            raise RuntimeError(f"Angel One login was not accepted (code {_safe_code(payload)}).")
        self._jwt = str(data["jwtToken"])

    # -- instruments -----------------------------------------------------------------------
    def _scrip_master(self):
        if self._scrip is None:
            rows = self._send("GET", SCRIP_MASTER_URL, headers={"Accept": "application/json"})
            if not isinstance(rows, list):
                raise RuntimeError("Angel One scrip master was not a list.")
            self._scrip = rows
        return self._scrip

    def instrument(self, symbol):
        symbol = symbol.upper()
        rows = [r for r in self._scrip_master() if isinstance(r, dict) and r.get("exch_seg") == "NSE"]
        if symbol in INDEX_NAMES:
            match = [r for r in rows if r.get("name") == INDEX_NAMES[symbol] and str(r.get("instrumenttype", "")).startswith("AMXIDX")]
        elif symbol.endswith(".NS"):
            match = [r for r in rows if r.get("symbol") == symbol.removesuffix(".NS") + "-EQ"]
        else:
            raise ValueError("The Angel One adapter supports NSE stocks and the NIFTY 50 / Bank indices only.")
        if len(match) != 1 or not str(match[0].get("token", "")).isdigit():
            raise ValueError(f"Could not uniquely map {symbol} to an Angel One NSE instrument.")
        return str(match[0]["token"])

    # -- candles ---------------------------------------------------------------------------
    def fetch(self, symbol, days, interval):
        """Closed-window candles as the project's naive-UTC OHLCV frame. Same call shape as the Upstox guarded client."""
        if interval not in INTERVALS:
            raise ValueError(f"Unsupported interval {interval!r}. Choose one of {sorted(INTERVALS)}.")
        if self._jwt is None:
            self.login()
        token, name = self.instrument(symbol), INTERVALS[interval]
        end = self._now().astimezone(IST).replace(tzinfo=None)
        start, rows = end - timedelta(days=int(days)), []
        cursor = start
        while cursor < end:
            stop = min(cursor + timedelta(days=CHUNK_DAYS[name]), end)
            payload = self._send("POST", BASE_URL + CANDLE_PATH, headers=self._headers(), json={
                "exchange": "NSE", "symboltoken": token, "interval": name,
                "fromdate": cursor.strftime("%Y-%m-%d %H:%M"), "todate": stop.strftime("%Y-%m-%d %H:%M")})
            if not isinstance(payload, dict) or payload.get("status") is not True or not isinstance(payload.get("data"), list):
                raise RuntimeError(f"Angel One candle request was not accepted (code {_safe_code(payload)}).")
            rows.extend(payload["data"])
            cursor = stop
            if cursor < end:
                self._sleep(PAUSE_SECONDS)
        if not rows:
            raise RuntimeError(f"Angel One returned no {interval} candles for {symbol}.")
        if any(not isinstance(r, list) or len(r) < 6 for r in rows):
            raise RuntimeError("Angel One returned malformed candle rows.")
        frame = pd.DataFrame([r[:6] for r in rows], columns=["Date", "Open", "High", "Low", "Close", "Volume"])
        return normalise_ohlcv(frame)


def _safe_code(payload) -> str:
    """Only a short alphanumeric error code is ever repeated; never free text that might carry identifiers."""
    code = str(payload.get("errorcode", "")) if isinstance(payload, dict) else ""
    return code if code.isalnum() and len(code) <= 12 else "unknown"
