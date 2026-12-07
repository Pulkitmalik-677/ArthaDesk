"""Optional NSE cross-check. Off by default. Reports differences and never changes displayed data.

Compares the project's Yahoo daily closes and latest daily-bar price with NSE's own public MCP service
(``mcp.nseindia.in``, free, no key). It is a reporting aid for a person to read:

* **Off by default.** It runs only when asked (``--enable`` or ``ARTHADESK_NSE_CROSSCHECK=1`` in the process environment).
  It is not read from ``.env.local`` and nothing in the app calls it.
* **Read only.** Four tools are allowed (two live quotes, two daily histories) and nothing else, within a request budget.
  The app's caches, charts, quotes and snapshots are not written or altered. Reports go to a new timestamped folder.
* **Unavailable is a result.** If the endpoint is unreachable, slow, returns an error or a shape this code does not
  recognise, the symbol is reported as ``unavailable``. Nothing is guessed and no exception reaches the caller.

How to read a difference: NSE describes its quote feed as delayed by roughly one to three minutes, and the app's headline price is
the still-forming daily bar from a research provider, so small differences inside the session are expected. Daily closes
should agree to the tick. A difference is a prompt to inspect, not a correction. Use of NSE data is subject to NSE's own terms.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone

import requests

from .research_provenance import provenance_block

PROTOCOL_VERSION = "nse-crosscheck-v1"
BANNER = "Cross-check only. Displayed data was not changed."
NOT_RUN = "not run: NSE cross-check is off"
ENABLE_ENV = "ARTHADESK_NSE_CROSSCHECK"
ENDPOINTS = {"cmmkt": "https://mcp.nseindia.in/cmmkt/mcp", "bhavcopy": "https://mcp.nseindia.in/bhavcopy/cm/mcp"}
ALLOWED_TOOLS = {"cmmkt": {"cm_get_stock_quote", "cm_get_index_quote"}, "bhavcopy": {"get_stock_history", "get_index_history"}}
INDEX_NAMES = {"^NSEI": "NIFTY 50", "^NSEBANK": "NIFTY BANK"}
DEFAULT_SYMBOLS = ("^NSEI", "^NSEBANK", "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS")
CLOSE_TOLERANCE_PCT = 0.05   # about one tick on a mid-priced stock; daily closes are expected to match
QUOTE_TOLERANCE_PCT = 0.10   # in-session: different clocks and a forming daily bar
IST_OFFSET = timedelta(hours=5, minutes=30)


class NseUnavailable(RuntimeError):
    """Any transport, protocol or shape problem. The message is short and never carries response text."""


def enabled(environ=None, flag=False) -> bool:
    env = os.environ if environ is None else environ
    return bool(flag) or env.get(ENABLE_ENV) == "1"


# ---------------------------------------------------------------- MCP client (streamable HTTP, JSON-RPC)

class NseMcpClient:
    def __init__(self, session=None, max_requests=20, timeout=12):
        self._session = session or requests.Session()
        self._session.trust_env = False
        self.max_requests, self.timeout, self.requests_made = max_requests, timeout, 0
        self._sessions = {}

    def _post(self, server, body, session_id=None):
        if self.requests_made >= self.max_requests:
            raise NseUnavailable("request budget exhausted")
        self.requests_made += 1
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        try:
            response = self._session.post(ENDPOINTS[server], data=json.dumps(body), headers=headers, timeout=self.timeout,
                                          allow_redirects=False)
        except requests.RequestException as error:
            raise NseUnavailable(f"unreachable ({type(error).__name__})") from error
        if response.status_code not in (200, 202):
            raise NseUnavailable(f"HTTP {response.status_code}")
        return response

    @staticmethod
    def _decode(response):
        text = response.text if isinstance(response.text, str) else ""
        if not text.strip():
            return None
        data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        raw = data[-1] if data else text.strip()
        try:
            return json.loads(raw)
        except ValueError as error:
            raise NseUnavailable("unreadable response") from error

    def _handshake(self, server):
        if server in self._sessions:
            return self._sessions[server]
        init = self._post(server, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "arthadesk-crosscheck", "version": "1"}}})
        session_id = init.headers.get("Mcp-Session-Id")
        message = self._decode(init)
        if not isinstance(message, dict) or "result" not in message:
            raise NseUnavailable("handshake was not accepted")
        self._post(server, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id)
        self._sessions[server] = session_id
        return session_id

    def call(self, server, tool, arguments) -> dict:
        if server not in ALLOWED_TOOLS or tool not in ALLOWED_TOOLS[server]:
            raise NseUnavailable(f"tool {tool!r} is outside the read-only allowlist")
        session_id = self._handshake(server)
        response = self._post(server, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                       "params": {"name": tool, "arguments": arguments}}, session_id)
        message = self._decode(response)
        if not isinstance(message, dict) or "error" in message or not isinstance(message.get("result"), dict):
            raise NseUnavailable("tool call was not accepted")
        result = message["result"]
        content = result.get("content")
        if result.get("isError") or not isinstance(content, list) or not content or not isinstance(content[0], dict):
            raise NseUnavailable("tool returned an error")
        try:
            payload = json.loads(content[0].get("text", ""))
        except (ValueError, TypeError) as error:
            raise NseUnavailable("tool result was not JSON") from error
        if not isinstance(payload, dict):
            raise NseUnavailable("unexpected tool result")
        return payload


# ---------------------------------------------------------------- fetch NSE values

def nse_name(symbol):
    return ("index", INDEX_NAMES[symbol]) if symbol in INDEX_NAMES else ("stock", symbol.removesuffix(".NS").upper())


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def fetch_nse_quote(client, symbol) -> dict:
    kind, name = nse_name(symbol)
    if kind == "index":
        payload = client.call("cmmkt", "cm_get_index_quote", {"indexName": name})
        row, stamp = payload.get("index"), payload.get("nseTimestamp")
        keys = ("last", "previousClose")
    else:
        payload = client.call("cmmkt", "cm_get_stock_quote", {"symbol": name})
        row = payload.get("stock")
        stamp = row.get("latestTimestamp") if isinstance(row, dict) else None
        keys = ("lastTradedPrice", "preClosePrice")
    if not isinstance(row, dict):
        raise NseUnavailable("quote shape not recognised")
    price, previous = _number(row.get(keys[0])), _number(row.get(keys[1]))
    if price is None:
        raise NseUnavailable("quote shape not recognised")
    return {"price": price, "previous_close": previous, "nse_timestamp": stamp, "updated_at": payload.get("updatedAt")}


def fetch_nse_closes(client, symbol, months=1) -> list:
    kind, name = nse_name(symbol)
    if kind == "index":
        payload = client.call("bhavcopy", "get_index_history", {"indexName": name, "months": months})
    else:
        payload = client.call("bhavcopy", "get_stock_history", {"symbol": name, "months": months})
    rows = payload.get("data")
    if not isinstance(rows, list) or not rows:
        raise NseUnavailable("history shape not recognised")
    out = []
    for row in rows:
        close = _number(row.get("close")) if isinstance(row, dict) else None
        date = str(row.get("date", "")) if isinstance(row, dict) else ""
        if close is None or len(date) != 10:
            raise NseUnavailable("history row not recognised")
        out.append({"date": date, "close": close})
    return out


# ---------------------------------------------------------------- comparisons (pure)

def _pct(a, b):
    return None if not b else (a - b) / b * 100


def compare_daily_closes(yahoo_rows, nse_rows, tolerance_pct=CLOSE_TOLERANCE_PCT) -> dict:
    """Both inputs are lists of {date: 'YYYY-MM-DD', close}. Only dates present in both are compared."""
    yahoo, nse = {r["date"]: r["close"] for r in yahoo_rows}, {r["date"]: r["close"] for r in nse_rows}
    window = [d for d in nse if min(nse) <= d <= max(nse)]
    both = sorted(set(yahoo) & set(nse))
    rows = []
    for date in both:
        diff = _pct(yahoo[date], nse[date])
        rows.append({"date": date, "yahoo_close": yahoo[date], "nse_close": nse[date], "difference": yahoo[date] - nse[date],
                     "difference_pct": diff, "within_tolerance": diff is not None and abs(diff) <= tolerance_pct})
    outside = [r for r in rows if not r["within_tolerance"]]
    return {"compared": len(rows), "within_tolerance": len(rows) - len(outside), "outside_tolerance": len(outside),
            "tolerance_pct": tolerance_pct,
            "max_abs_difference_pct": max((abs(r["difference_pct"]) for r in rows if r["difference_pct"] is not None), default=None),
            "nse_dates_missing_in_yahoo": sorted(set(window) - set(yahoo)),
            "yahoo_dates_missing_in_nse": sorted(d for d in yahoo if min(nse) <= d <= max(nse) and d not in nse),
            "differences": rows if len(rows) <= 40 else outside,
            "note": "Daily closes should match. A mismatch after a split or bonus can be an adjustment-basis difference, not an error in either source."}


def compare_latest(yahoo_price, yahoo_source_time, nse_quote, tolerance_pct=QUOTE_TOLERANCE_PCT) -> dict:
    diff = _pct(yahoo_price, nse_quote["price"])
    return {"yahoo_price": yahoo_price, "yahoo_source_time": yahoo_source_time, "nse_price": nse_quote["price"],
            "nse_timestamp": nse_quote["nse_timestamp"], "difference": yahoo_price - nse_quote["price"], "difference_pct": diff,
            "tolerance_pct": tolerance_pct, "within_tolerance": diff is not None and abs(diff) <= tolerance_pct,
            "note": "Different clocks: NSE's quote feed is described as delayed by about one to three minutes, and the headline price is the "
                    "latest daily bar (still forming in session) from a research provider. Small differences in session are expected."}


# ---------------------------------------------------------------- runner

def _yahoo_rows(frame):
    rows = []
    for stamp, close in zip(frame["Date"], frame["Close"]):
        rows.append({"date": (stamp + IST_OFFSET).strftime("%Y-%m-%d"), "close": float(close)})
    return rows


def default_yahoo_fetch(symbol):
    from .market_data import YahooMarketData
    result = YahooMarketData().fetch_with_metadata(symbol, "1mo", "1d")
    return result.data


def run_crosscheck(symbols, *, is_enabled, client=None, yahoo_fetch=default_yahoo_fetch, months=1, now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    if not is_enabled:
        return {"banner": BANNER, "status": NOT_RUN, "network_calls_made": 0, "displayed_data_changed": False}
    client = client or NseMcpClient()
    report, any_compared = {}, False
    for symbol in symbols:
        entry = {}
        try:
            frame = yahoo_fetch(symbol)
            yahoo_rows = _yahoo_rows(frame)
            last = frame.iloc[-1]
            yahoo_price, yahoo_time = float(last["Close"]), (frame["Date"].iloc[-1]).isoformat()
        except Exception as error:  # a failing source is a result, not a crash; no message text is kept
            report[symbol] = {"status": "unavailable", "reason": f"Yahoo side failed: {type(error).__name__}"}
            continue
        try:
            entry["latest_quote"] = compare_latest(yahoo_price, yahoo_time, fetch_nse_quote(client, symbol))
        except NseUnavailable as error:
            entry["latest_quote"] = {"status": "unavailable", "reason": str(error)}
        try:
            entry["daily_closes"] = compare_daily_closes(yahoo_rows, fetch_nse_closes(client, symbol, months))
        except NseUnavailable as error:
            entry["daily_closes"] = {"status": "unavailable", "reason": str(error)}
        compared = [k for k in ("latest_quote", "daily_closes") if entry[k].get("status") != "unavailable"]
        entry["status"] = "compared" if compared else "unavailable"
        any_compared = any_compared or bool(compared)
        report[symbol] = entry
    return {"banner": BANNER, "status": "compared" if any_compared else "unavailable", "symbols": report,
            "displayed_data_changed": False, "network_calls_made": client.requests_made,
            "source": {"service": "NSE official MCP service", "endpoints": ENDPOINTS, "tools": {k: sorted(v) for k, v in ALLOWED_TOOLS.items()},
                       "key_required": False},
            "tolerances_pct": {"daily_close": CLOSE_TOLERANCE_PCT, "latest_quote": QUOTE_TOLERANCE_PCT},
            "limitations": ["A reporting aid. A difference is a prompt to inspect, not a correction, and nothing displayed is altered.",
                            "Use of NSE data is subject to NSE's own terms; reports are local and git-ignored.",
                            "The quote feed's delay is NSE's description and was not independently measured."],
            "provenance": provenance_block(PROTOCOL_VERSION, {"symbols": list(symbols), "months": months,
                                                              "checked_at_utc": now.isoformat()})}
