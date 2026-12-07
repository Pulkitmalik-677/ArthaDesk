"""Qualification checks for an entitled Upstox Indian candle feed.

Runs only when the owner supplies local credentials and opts in. Without them it reports
``not run: no entitled credentials`` and makes no network call. It never places orders,
subscribes to paid streams or calls any endpoint outside a small read-only allowlist, and it
stops at a request budget.

The check functions are pure and operate on candle frames (naive-UTC ``Date``, as produced by
``market_data.normalise_ohlcv``), so they are tested offline on synthetic fixtures. A passing
run is software and data-consistency evidence for the supplied account. It is not a licence
to redistribute data and not evidence of forecasting skill.
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .momentum import indicators as app_indicators
from .research_provenance import provenance_block

PROTOCOL_VERSION = "upstox-qualification-v1"
NOT_RUN_NO_CREDENTIALS = "not run: no entitled credentials"
IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN, SESSION_CLOSE = time(9, 15), time(15, 30)
CREDENTIAL_KEYS = ("UPSTOX_ACCESS_TOKEN", "UPSTOX_QUALIFICATION_OPT_IN")
ALLOWED_PATH_PREFIXES = ("/v2/instruments/search", "/v3/historical-candle/")
DEFAULT_SYMBOLS = ("^NSEI", "^NSEBANK", "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS")


class QualificationRefusal(RuntimeError):
    """A request or input that the qualification run will not make."""


# ---------------------------------------------------------------- credentials

def read_local_credentials(project_root, environ=None) -> dict:
    """Read the two qualification keys from the process environment, then ``.env.local``.

    Deliberately separate from ``local_config``: that loader feeds the live app, where an Upstox token
    would silently switch the data source. Values are returned, never exported to ``os.environ``.
    """
    env = os.environ if environ is None else environ
    values = {key: (env.get(key) or "").strip() for key in CREDENTIAL_KEYS}
    source = {key: "process_env" for key, v in values.items() if v}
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
                    if values[key]:
                        source[key] = ".env.local"
    except (OSError, UnicodeError):
        pass
    return {"token": values["UPSTOX_ACCESS_TOKEN"] or None,
            "opt_in": values["UPSTOX_QUALIFICATION_OPT_IN"] == "1",
            "token_source": source.get("UPSTOX_ACCESS_TOKEN")}


def credential_gate(project_root, environ=None) -> dict:
    creds = read_local_credentials(project_root, environ)
    if not creds["token"]:
        return {"run": False, "status": NOT_RUN_NO_CREDENTIALS,
                "reason": "UPSTOX_ACCESS_TOKEN is not set in the process environment or .env.local. No network call was made."}
    if not creds["opt_in"]:
        return {"run": False, "status": "not run: qualification not opted in",
                "reason": "Set UPSTOX_QUALIFICATION_OPT_IN=1 to allow a bounded, read-only qualification run. No network call was made."}
    return {"run": True, "status": "ready", "token": creds["token"], "token_source": creds["token_source"]}


# ---------------------------------------------------------------- guarded client

class GuardedClient:
    """Read-only Upstox access with an allowlist and a request budget. Wraps the project's adapter."""

    def __init__(self, token, max_requests=60):
        from .market_data import UpstoxMarketData

        class _Guarded(UpstoxMarketData):
            requests_made = 0
            budget = max_requests

            def _get(inner, path, params=None):
                if not path.startswith(ALLOWED_PATH_PREFIXES):
                    raise QualificationRefusal(f"Endpoint {path.split('?')[0]!r} is outside the read-only allowlist")
                if inner.requests_made >= inner.budget:
                    raise QualificationRefusal(f"Request budget of {inner.budget} exhausted")
                inner.requests_made += 1
                return super()._get(path, params)

        self._adapter = _Guarded(access_token=token)

    @property
    def requests_made(self):
        return self._adapter.requests_made

    def fetch(self, symbol, days, interval):
        return self._adapter._download(symbol, f"{int(days)}d", interval)


# ---------------------------------------------------------------- helpers

def _interval_minutes(interval):
    return {"1m": 1, "5m": 5, "15m": 15, "60m": 60}[interval]


def with_ist(frame):
    data = frame.copy()
    stamp = pd.to_datetime(data["Date"]).dt.tz_localize("UTC").dt.tz_convert(IST)
    data["ist"] = stamp
    data["session"] = stamp.dt.date
    data["slot"] = stamp.dt.time
    return data


def _daily_sessions(daily):
    return {d for d in with_ist(daily)["session"]}


# ---------------------------------------------------------------- 1. exchange calendar

def check_calendar(daily, intraday, interval_minutes, calendar):
    observed = sorted(_daily_sessions(daily))
    if calendar is None:
        return {"status": "blocked", "reason": "No reviewed trading calendar supplied (--calendar). No verdict is made from an assumed holiday list.",
                "observed_session_dates": [d.isoformat() for d in observed]}
    for key in ("reviewed_by", "holidays"):
        if not calendar.get(key):
            return {"status": "blocked", "reason": f"Calendar file needs {key!r}. A calendar nobody reviewed is not a reference."}
    holidays = {date.fromisoformat(d) for d in calendar["holidays"]}
    special = {date.fromisoformat(s["date"]): s for s in calendar.get("special_sessions", [])}
    start, end = observed[0], observed[-1]
    expected = set()
    cursor = start
    while cursor <= end:
        if (cursor.weekday() < 5 and cursor not in holidays) or cursor in special:
            expected.add(cursor)
        cursor += timedelta(days=1)
    missing, extra = sorted(expected - set(observed)), sorted(set(observed) - expected)
    data = with_ist(intraday)
    latest = data["session"].max()
    short, long_, outside, duplicated = [], [], 0, int(data["Date"].duplicated().sum())
    slots_regular = int((datetime.combine(date.today(), SESSION_CLOSE) - datetime.combine(date.today(), SESSION_OPEN)).total_seconds() // 60 // interval_minutes)
    for session, rows in data.groupby("session"):
        if session == latest:
            continue  # the newest session may still be forming
        window = special.get(session, {})
        open_t = time.fromisoformat(window.get("open", SESSION_OPEN.isoformat()))
        close_t = time.fromisoformat(window.get("close", SESSION_CLOSE.isoformat()))
        expected_slots = int((datetime.combine(session, close_t) - datetime.combine(session, open_t)).total_seconds() // 60 // interval_minutes)
        inside = rows[(rows["slot"] >= open_t) & (rows["slot"] < close_t)]
        outside += len(rows) - len(inside)
        if len(inside) < expected_slots:
            short.append({"session": session.isoformat(), "bars": len(inside), "expected": expected_slots})
        elif len(inside) > expected_slots:
            long_.append({"session": session.isoformat(), "bars": len(inside), "expected": expected_slots})
    ok = not (missing or extra or short or long_ or outside or duplicated)
    return {"status": "pass" if ok else "fail", "reviewed_by": calendar["reviewed_by"], "sessions_expected": len(expected),
            "sessions_observed": len(observed), "missing_sessions": [d.isoformat() for d in missing],
            "unexpected_sessions": [d.isoformat() for d in extra], "short_sessions": short, "oversized_sessions": long_,
            "bars_outside_session_hours": outside, "duplicate_timestamps": duplicated,
            "regular_session_slots": slots_regular,
            "limits": "Only holidays and special sessions the reviewer listed are known. Unlisted halts are not detected."}


# ---------------------------------------------------------------- 2. gap and reconnect recovery

def check_recovery(first, second, interval_minutes, first_pulled_at, second_pulled_at):
    """Compare two pulls of the same range: late fills, revisions, vanished bars and closure behaviour."""
    a, b = first.set_index("Date"), second.set_index("Date")
    cols = ["Open", "High", "Low", "Close", "Volume"]
    both = a.index.intersection(b.index)
    changed = [t for t in both if not np.allclose(a.loc[t, cols].to_numpy(float), b.loc[t, cols].to_numpy(float), rtol=1e-9, atol=1e-9)]
    gap_filled = [t for t in b.index.difference(a.index) if t < a.index.max()]
    new_bars = [t for t in b.index.difference(a.index) if t >= a.index.max()]
    vanished = list(a.index.difference(b.index))
    step = pd.Timedelta(interval_minutes, unit="m")
    first_at = pd.Timestamp(first_pulled_at).tz_convert("UTC").tz_localize(None)
    second_at = pd.Timestamp(second_pulled_at).tz_convert("UTC").tz_localize(None)
    forming = [t for t in a.index if t + step > first_at]
    closed_since = [t for t in forming if t in b.index and t + step <= second_at]
    revised_after_close = [t for t in closed_since if t in changed]
    status = "fail" if vanished else "pass"
    return {"status": status, "bars_first": len(a), "bars_second": len(b), "revised_bars": len(changed),
            "revised_timestamps": [t.isoformat() for t in changed[:10]],
            "late_filled_gap_bars": len(gap_filled), "new_bars": len(new_bars), "vanished_bars": len(vanished),
            "forming_at_first_pull": len(forming), "closed_by_second_pull": len(closed_since),
            "revised_after_close": len(revised_after_close),
            "closure_reading": ("no forming bar closed between pulls; run with a longer delay to observe closure"
                                if not closed_since else
                                "bars that were forming changed after they closed; treat the latest bar as unreconciled until a later pull confirms it"
                                if revised_after_close else "bars that were forming were unchanged after closing"),
            "note": "A vanished bar is a failure: a provider that drops delivered candles cannot back a reconciled history."}


# ---------------------------------------------------------------- 3. candle closure and reconciliation

def check_reconciliation(intraday, daily, interval_minutes, price_tolerance=1e-4, volume_tolerance=5e-3):
    """Aggregate completed intraday sessions to OHLCV and compare with the daily endpoint."""
    i, d = with_ist(intraday), with_ist(daily)
    latest = i["session"].max()
    daily_by_session = {r["session"]: r for _, r in d.iterrows()}
    rows, mismatches = 0, []
    for session, part in i.groupby("session"):
        if session == latest or session not in daily_by_session:
            continue
        part = part.sort_values("Date")
        got = {"Open": part["Open"].iloc[0], "High": part["High"].max(), "Low": part["Low"].min(),
               "Close": part["Close"].iloc[-1], "Volume": part["Volume"].sum()}
        ref = daily_by_session[session]
        rows += 1
        bad = {}
        for field in ("Open", "High", "Low", "Close"):
            if abs(got[field] - ref[field]) > price_tolerance * abs(ref[field]):
                bad[field] = {"intraday": float(got[field]), "daily": float(ref[field])}
        if ref["Volume"] and abs(got["Volume"] - ref["Volume"]) > volume_tolerance * ref["Volume"]:
            bad["Volume"] = {"intraday": float(got["Volume"]), "daily": float(ref["Volume"])}
        if bad:
            mismatches.append({"session": session.isoformat(), **bad})
    if not rows:
        return {"status": "blocked", "reason": "No completed session present in both intraday and daily data"}
    return {"status": "pass" if not mismatches else "fail", "sessions_compared": rows, "mismatched_sessions": len(mismatches),
            "mismatches": mismatches[:10], "price_tolerance": price_tolerance, "volume_tolerance": volume_tolerance,
            "latest_session_excluded": latest.isoformat(),
            "note": "The newest session is excluded because its closure is not established. Index volume may be zero or absent."}


# ---------------------------------------------------------------- 4. corporate actions

def check_corporate_actions(symbol, daily, actions, jump_threshold=0.18):
    d = with_ist(daily).sort_values("Date").reset_index(drop=True)
    change = d["Close"].pct_change()
    candidates = [{"session": d["session"].iloc[k].isoformat(), "close_change": float(change.iloc[k])}
                  for k in range(1, len(d)) if abs(change.iloc[k]) >= jump_threshold]
    mine = [a for a in (actions or []) if a.get("symbol") == symbol]
    if actions is None:
        return {"status": "blocked", "reason": "No reviewed corporate-actions file supplied (--actions). Large daily jumps are listed as unreviewed candidates only.",
                "unreviewed_jump_candidates": candidates, "jump_threshold": jump_threshold}
    results = []
    by_session = {s: k for k, s in enumerate(d["session"])}
    for action in mine:
        ex = date.fromisoformat(action["ex_date"])
        k = by_session.get(ex)
        if k is None or k == 0:
            results.append({"ex_date": action["ex_date"], "kind": action["kind"], "classification": "ex_date_not_in_data"})
            continue
        if action["kind"] not in ("split", "bonus"):
            results.append({"ex_date": action["ex_date"], "kind": action["kind"], "classification": "not_classifiable_from_daily_gap"})
            continue
        ratio = float(action["ratio"])  # shares after per share before, e.g. 2 for a 1:2 split
        unadjusted_gap = 1 / ratio - 1
        observed = float(change.iloc[k])
        if abs(observed - unadjusted_gap) <= 0.05:
            cls = "series_unadjusted_gap_visible"
        elif abs(observed) < abs(unadjusted_gap) / 2:
            cls = "series_adjusted_or_no_visible_gap"
        else:
            cls = "inconclusive"
        results.append({"ex_date": action["ex_date"], "kind": action["kind"], "ratio": ratio, "observed_close_change": observed,
                        "unadjusted_gap_expected": unadjusted_gap, "classification": cls})
    unexplained = [c for c in candidates if c["session"] not in {a["ex_date"] for a in mine}]
    bad = [r for r in results if r["classification"] in ("series_unadjusted_gap_visible", "inconclusive", "ex_date_not_in_data")]
    return {"status": "fail" if bad else "pass" if results or not candidates else "review",
            "actions_checked": len(results), "results": results, "unexplained_jump_candidates": unexplained,
            "note": "Adjusted-or-unadjusted is judged from the daily gap against the reviewer's listed ratio. Intraday/daily basis "
                    "agreement is covered by the reconciliation check."}


# ---------------------------------------------------------------- 5. indicator parity

def reference_indicators(frame, atr_length=20, multiplier=2.0, fast=12, slow=26, signal=9):
    """Second implementation written from the definitions, without importing ``momentum``.

    Supertrend: Wilder ATR (seed = mean of the first window), final bands, flip on close crossing the opposite
    band. MACD: EMA(fast) - EMA(slow) with alpha = 2/(n+1) seeded by the first value and valid from index slow-1;
    the signal line is an EMA of valid MACD values, valid after ``signal`` of them.
    """
    high, low, close = (frame[c].to_numpy(float) for c in ("High", "Low", "Close"))
    n = len(close)
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    for t in range(1, n):
        tr[t] = max(high[t] - low[t], abs(high[t] - close[t - 1]), abs(low[t] - close[t - 1]))
    atr = np.full(n, np.nan)
    if n >= atr_length:
        atr[atr_length - 1] = tr[:atr_length].mean()
        for t in range(atr_length, n):
            atr[t] = (atr[t - 1] * (atr_length - 1) + tr[t]) / atr_length
    # The first true range is High-Low (no previous close). The project's seed uses the same convention.
    mid = (high + low) / 2
    upper, lower = mid + multiplier * atr, mid - multiplier * atr
    direction, line = np.zeros(n, dtype=int), np.full(n, np.nan)
    for t in range(atr_length - 1, n):
        if t == atr_length - 1:
            direction[t] = -1
        else:
            if not (upper[t] < upper[t - 1] or close[t - 1] > upper[t - 1]):
                upper[t] = upper[t - 1]
            if not (lower[t] > lower[t - 1] or close[t - 1] < lower[t - 1]):
                lower[t] = lower[t - 1]
            if direction[t - 1] < 0:
                direction[t] = 1 if close[t] > upper[t] else -1
            else:
                direction[t] = -1 if close[t] < lower[t] else 1
        line[t] = lower[t] if direction[t] > 0 else upper[t]

    def ema(values, span):
        alpha, out, state = 2 / (span + 1), np.full(len(values), np.nan), None
        for t, x in enumerate(values):
            if np.isnan(x):
                continue
            state = x if state is None else alpha * x + (1 - alpha) * state
            out[t] = state
        return out
    fast_e, slow_e = ema(close, fast), ema(close, slow)
    macd = fast_e - slow_e
    macd[: slow - 1] = np.nan
    sig = ema(macd, signal)
    valid = np.flatnonzero(~np.isnan(macd))
    if len(valid) >= signal:
        sig[valid[: signal - 1]] = np.nan
    else:
        sig[:] = np.nan
    return pd.DataFrame({"supertrend": line, "st_direction": direction, "macd": macd, "macd_signal": sig, "macd_histogram": macd - sig})


def check_indicator_parity(frame, relative_tolerance=1e-9):
    if len(frame) < 60:
        return {"status": "blocked", "reason": f"Need at least 60 bars for indicator parity, have {len(frame)}"}
    app = app_indicators(frame).reset_index(drop=True)
    ref = reference_indicators(frame)
    scale = float(np.nanmean(np.abs(frame["Close"].to_numpy(float))))
    fields, worst = {}, 0.0
    for column in ("supertrend", "macd", "macd_signal", "macd_histogram"):
        a, b = app[column].to_numpy(float), ref[column].to_numpy(float)
        nan_mismatch = int((np.isnan(a) != np.isnan(b)).sum())
        both = ~np.isnan(a) & ~np.isnan(b)
        diff = float(np.max(np.abs(a[both] - b[both]))) if both.any() else None
        fields[column] = {"compared": int(both.sum()), "max_abs_difference": diff, "warmup_mismatches": nan_mismatch}
        worst = max(worst, diff or 0.0, 0.0)
    direction_mismatch = int((app["st_direction"].to_numpy() != ref["st_direction"].to_numpy()).sum())
    ok = worst <= relative_tolerance * scale and direction_mismatch == 0 and all(f["warmup_mismatches"] == 0 for f in fields.values())
    return {"status": "pass" if ok else "fail", "bars": len(frame), "fields": fields, "supertrend_direction_mismatches": direction_mismatch,
            "tolerance_absolute": relative_tolerance * scale,
            "settings": {"supertrend": [20, 2], "macd": [12, 26, 9]},
            "note": "Project indicators against a second implementation on identical source bars. Both follow the same textbook definitions. "
                    "This is not parity with a vendor chart. Use indicator_reference.py with independently sourced values for that."}


# ---------------------------------------------------------------- runner

def run_qualification(client, symbols, interval, days, calendar, actions, *, now=None, sleep=None, second_pull_after_seconds=0,
                      requests_made=lambda: None, provider="Upstox", refusals=None):
    """Run every check for every symbol with an injected client (the real run uses GuardedClient).

    ``provider`` names the source in the report. ``refusals`` is the exception type a guard raises to stop the run."""
    refusals = refusals or QualificationRefusal
    now = now or (lambda: datetime.now(timezone.utc))
    minutes = _interval_minutes(interval)
    report = {}
    for symbol in symbols:
        entry = {}
        try:
            t1 = now()
            intraday = client.fetch(symbol, days, interval)
            daily = client.fetch(symbol, max(days, 120), "1d")
            if second_pull_after_seconds and sleep:
                sleep(second_pull_after_seconds)
            t2 = now()
            again = client.fetch(symbol, days, interval)
        except refusals:
            raise
        except Exception as error:  # provider failures are findings, not crashes; no message text is kept (may carry URLs)
            report[symbol] = {"status": "blocked", "reason": f"data retrieval failed: {type(error).__name__}"}
            continue
        entry["calendar"] = check_calendar(daily, intraday, minutes, calendar)
        entry["recovery"] = check_recovery(intraday, again, minutes, t1, t2)
        entry["reconciliation"] = check_reconciliation(intraday, daily, minutes)
        entry["corporate_actions"] = check_corporate_actions(symbol, daily, actions)
        entry["indicator_parity"] = check_indicator_parity(daily)
        entry["bars"] = {"intraday": len(intraday), "daily": len(daily)}
        report[symbol] = entry
    statuses = [c["status"] for r in report.values() for k, c in r.items() if isinstance(c, dict) and "status" in c]
    if any(s == "fail" for s in statuses):
        overall = "complete_with_failures"
    elif any(s in ("blocked", "review") for s in statuses) or not statuses:
        overall = "incomplete_inputs_missing"
    else:
        overall = "complete_all_pass"
    return {"status": overall, "provider": provider, "symbols": report, "interval": interval, "days": days,
            "requests_made": requests_made(), "paid_api_usage_enabled": False, "orders_placed": False,
            "verdict": "Data-consistency and software-parity evidence for this account on this date only. "
                       "It does not grant redistribution rights, verify streaming, or show forecasting skill.",
            "provenance": provenance_block(PROTOCOL_VERSION, {"symbols": list(symbols), "interval": interval,
                                                              "calendar_reviewed_by": (calendar or {}).get("reviewed_by")})}


def not_run_report(gate) -> dict:
    return {"status": gate["status"], "reason": gate["reason"], "network_calls_made": 0, "paid_api_usage_enabled": False,
            "orders_placed": False, "provenance": provenance_block(PROTOCOL_VERSION, {"token_present": False})}
