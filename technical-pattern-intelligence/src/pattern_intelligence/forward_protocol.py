"""Forward outcome evaluation harness (protocol ``forward-outcome-v1``).

Evaluates *recorded signals* against subsequent price bars under a frozen protocol.
It does not generate signals, train models or place orders. See
``config/forward-outcome-protocol-v1.json`` for the definitions, formulas and gates.

Two stages exist and are deliberately different:

``development``
    Chronological walk-forward diagnostics on retrospective data. Output is labelled
    ``development_diagnostic`` and can never support promotion.
``confirmatory``
    Untouched, prospective signals only: recorded after the protocol was frozen and
    before the entry bar opened, with forecasts made by a frozen model. The untouched
    set can be scored once per protocol hash. A second attempt is refused.

Weak and negative results are reported exactly like positive ones. Nothing here
promotes a forecast; ``promotion_assessment`` only says whether the stated evidence
gates are met, and a human decision is still required.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .research_controls import probability_report
from .research_provenance import provenance_block

PROTOCOL_VERSION = "forward-outcome-v1"
FORECAST_ORIGINS = ("walk_forward_refit", "frozen_prospective")
BASELINES = ("no_trade", "always_long", "always_short", "random_direction", "reference_trend")

DEFAULT_PROTOCOL = {
    "version": PROTOCOL_VERSION,
    "frozen_at_utc": None,
    "entry": "open of the first bar after the signal bar closes",
    "exit": "close of the h-th bar counted from the entry bar (entry bar is bar 1)",
    "horizons_bars": [1, 3, 5, 10],
    "primary_horizon_bars": 5,
    "success": "net return after round-trip cost is strictly positive",
    "round_trip_cost_bps": None,
    "adverse_excursion_limit": 0.03,
    "position_fraction": 0.10,
    "max_drawdown_limit": 0.15,
    "baselines": list(BASELINES),
    "random_seed": 20261116,
    "walk_forward": {"folds": 5, "min_train_dates": 60},
    "min_matured_signals_per_cell": 100,
    "min_untouched_signals": 300,
    "calibration_bins": 5,
    "confidence_z": 1.96,
}


class ProtocolRefusal(ValueError):
    """The harness refuses to run rather than leak, guess or flatter a result."""


class PromotionRefused(ProtocolRefusal):
    pass


# ------------------------------------------------------------------ protocol

def protocol_sha256(protocol) -> str:
    body = {k: v for k, v in protocol.items() if k != "frozen_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_protocol(protocol) -> dict:
    p = copy.deepcopy(protocol)
    if p.get("version") != PROTOCOL_VERSION:
        raise ProtocolRefusal(f"Unsupported protocol version {p.get('version')!r}")
    horizons = p.get("horizons_bars")
    if not isinstance(horizons, list) or not horizons or any(not isinstance(h, int) or h < 1 for h in horizons):
        raise ProtocolRefusal("horizons_bars must be positive integers")
    if p.get("primary_horizon_bars") not in horizons:
        raise ProtocolRefusal("primary_horizon_bars must be declared in advance and be one of the horizons")
    for key in ("position_fraction", "max_drawdown_limit", "adverse_excursion_limit"):
        if not isinstance(p.get(key), (int, float)) or not 0 < p[key] <= 1:
            raise ProtocolRefusal(f"{key} must be in (0, 1]")
    unknown = set(p.get("baselines", [])) - set(BASELINES)
    if unknown:
        raise ProtocolRefusal(f"Unknown baselines {sorted(unknown)}")
    return p


def freeze_protocol(protocol, frozen_at_utc) -> dict:
    """Return a frozen copy carrying its own hash. The caller writes it to a new directory."""
    p = validate_protocol(protocol)
    if p.get("frozen_at_utc"):
        raise ProtocolRefusal("Protocol is already frozen; create a new version instead of editing a frozen one")
    p["frozen_at_utc"] = _ts(frozen_at_utc, "frozen_at_utc").isoformat()
    p["frozen_sha256"] = protocol_sha256(p)
    return p


# ------------------------------------------------------------------ signals and bars

def _ts(value, name):
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError) as error:
        raise ProtocolRefusal(f"{name}: unreadable timestamp {value!r}") from error
    if pd.isna(stamp):
        raise ProtocolRefusal(f"{name}: missing timestamp")
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def validate_signal(raw) -> dict:
    sid = raw.get("signal_id")
    if not sid:
        raise ProtocolRefusal("Every signal needs a signal_id")
    if raw.get("direction") not in (-1, 1) or isinstance(raw.get("direction"), bool):
        raise ProtocolRefusal(f"{sid}: direction must be 1 (long) or -1 (short)")
    if not raw.get("symbol") or not raw.get("interval"):
        raise ProtocolRefusal(f"{sid}: symbol and interval are required")
    probability = raw.get("probability")
    if probability is not None and not (isinstance(probability, (int, float)) and 0 <= probability <= 1):
        raise ProtocolRefusal(f"{sid}: probability must be in [0, 1] or null")
    origin = raw.get("forecast_origin")
    if origin not in FORECAST_ORIGINS:
        raise ProtocolRefusal(f"{sid}: forecast_origin must be one of {FORECAST_ORIGINS}. In-sample forecasts are not accepted.")
    out = {"signal_id": str(sid), "symbol": raw["symbol"], "interval": raw["interval"],
           "direction": int(raw["direction"]), "probability": probability, "forecast_origin": origin,
           "signal_bar_time": _ts(raw.get("signal_bar_time"), f"{sid}.signal_bar_time"),
           "recorded_at_utc": _ts(raw["recorded_at_utc"], f"{sid}.recorded_at_utc") if raw.get("recorded_at_utc") else None,
           "reference_direction": raw.get("reference_direction")}
    if out["reference_direction"] not in (None, -1, 1):
        raise ProtocolRefusal(f"{sid}: reference_direction must be 1, -1 or null")
    return out


def prepare_bars(frame, closed_through) -> tuple:
    """Return validated closed bars. Bars after ``closed_through`` (forming/unreconciled) are excluded."""
    data = frame.copy()
    data["Date"] = pd.to_datetime(data["Date"], utc=True)
    data = data.sort_values("Date")
    if data["Date"].duplicated().any():
        raise ProtocolRefusal("Duplicate bar timestamps")
    closed = _ts(closed_through, "closed_through")
    excluded_open = int((data["Date"] > closed).sum())
    data = data[data["Date"] <= closed].reset_index(drop=True)
    ohlc = data[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
    valid = np.isfinite(ohlc).all(axis=1) & (ohlc > 0).all(axis=1) \
        & (ohlc[:, 1] >= ohlc[:, [0, 2, 3]].max(axis=1)) & (ohlc[:, 2] <= ohlc[:, [0, 1, 3]].min(axis=1))
    return data, {"bars": len(data), "invalid_bars": int((~valid).sum()), "excluded_after_closed_through": excluded_open,
                  "valid_mask": valid}


def outcome(bars, valid, index, direction, horizon, cost_bps):
    """Outcome of one signal at one horizon, or ``(None, reason)`` when it cannot be scored."""
    entry_index = index + 1
    exit_index = entry_index + horizon - 1
    if exit_index >= len(bars):
        return None, "unmatured"
    if not valid[entry_index:exit_index + 1].all():
        return None, "invalid_ohlc_in_window"
    entry = float(bars["Open"].iloc[entry_index])
    window = bars.iloc[entry_index:exit_index + 1]
    gross = direction * (float(bars["Close"].iloc[exit_index]) - entry) / entry
    if direction > 0:
        favourable = (float(window["High"].max()) - entry) / entry
        adverse = (entry - float(window["Low"].min())) / entry
    else:
        favourable = (entry - float(window["Low"].min())) / entry
        adverse = (float(window["High"].max()) - entry) / entry
    net = gross - cost_bps / 1e4
    return {"entry_index": entry_index, "exit_index": exit_index, "entry_price": entry,
            "gross_return": gross, "net_return": net, "success": net > 0,
            "favourable_excursion": max(0.0, favourable), "adverse_excursion": max(0.0, adverse),
            "exit_time": window["Date"].iloc[-1]}, None


# ------------------------------------------------------------------ statistics

def max_drawdown(returns, fraction) -> dict:
    """Stylised sequential equity: E_t = E_{t-1} * (1 + fraction * r_t); DD = max_t (1 - E_t / max_{s<=t} E_s)."""
    r = np.asarray(returns, dtype=float)
    if not len(r):
        return {"max_drawdown": None, "final_equity": 1.0, "trades": 0}
    equity = np.cumprod(1 + fraction * r)
    peak = np.maximum.accumulate(np.concatenate([[1.0], equity]))[1:]
    return {"max_drawdown": float(np.max(1 - equity / peak)), "final_equity": float(equity[-1]), "trades": int(len(r)),
            "note": "Stylised fixed-fraction sequential compounding by exit time. Ignores concurrent positions, "
                    "margin, liquidity and gaps between signals."}


def mean_interval(values, z):
    v = np.asarray(values, dtype=float)
    if len(v) < 2:
        return {"n": int(len(v)), "mean": float(v.mean()) if len(v) else None, "std_error": None, "lower": None, "upper": None}
    se = float(v.std(ddof=1) / math.sqrt(len(v)))
    return {"n": int(len(v)), "mean": float(v.mean()), "std_error": se,
            "lower": float(v.mean() - z * se), "upper": float(v.mean() + z * se)}


def non_overlapping(rows):
    """Greedy per symbol/interval: keep a signal only if it enters after the previous kept exit."""
    kept, last = [], {}
    for row in sorted(rows, key=lambda r: (r["symbol"], r["interval"], r["entry_index"], r["signal_id"])):
        key = (row["symbol"], row["interval"])
        if row["entry_index"] > last.get(key, -1):
            kept.append(row)
            last[key] = row["exit_index"]
    return kept


def summarize(rows, protocol) -> dict:
    z = protocol["confidence_z"]
    if not rows:
        return {"signals": 0, "status": "no_matured_signals"}
    net = [r["net_return"] for r in rows]
    independent = non_overlapping(rows)
    ci = mean_interval([r["net_return"] for r in independent], z)
    minimum = protocol["min_matured_signals_per_cell"]
    ordered = sorted(rows, key=lambda r: (r["exit_time"], r["signal_id"]))
    return {"signals": len(rows), "non_overlapping_signals": len(independent),
            "overlap_fraction": 1 - len(independent) / len(rows),
            "win_rate_net_positive": float(np.mean([r["success"] for r in rows])),
            "mean_gross_return": float(np.mean([r["gross_return"] for r in rows])),
            "mean_net_return": float(np.mean(net)), "median_net_return": float(np.median(net)),
            "net_return_interval_non_overlapping": ci,
            "mean_favourable_excursion": float(np.mean([r["favourable_excursion"] for r in rows])),
            "mean_adverse_excursion": float(np.mean([r["adverse_excursion"] for r in rows])),
            "adverse_excursion_limit_breaches": int(sum(r["adverse_excursion"] >= protocol["adverse_excursion_limit"] for r in rows)),
            "drawdown": max_drawdown([r["net_return"] for r in ordered], protocol["position_fraction"]),
            "status": "adequate_sample" if len(independent) >= minimum else "insufficient_sample",
            "minimum_non_overlapping": minimum}


def verdict(summary, protocol) -> str:
    if summary.get("signals", 0) == 0:
        return "no matured signals: nothing can be concluded"
    if summary["status"] != "adequate_sample":
        return (f"insufficient sample ({summary['non_overlapping_signals']} non-overlapping of "
                f"{summary['minimum_non_overlapping']} required): no conclusion")
    ci = summary["net_return_interval_non_overlapping"]
    if ci["upper"] is not None and ci["upper"] <= 0:
        return "negative: net return is below zero after costs"
    if ci["lower"] is not None and ci["lower"] > 0:
        return "positive net return after costs on this sample; still unconfirmed until untouched evidence"
    return "weak: net return is not distinguishable from zero after costs"


def _baseline_directions(rows, name, protocol):
    if name == "always_long":
        return [1] * len(rows)
    if name == "always_short":
        return [-1] * len(rows)
    if name == "random_direction":
        rng = np.random.default_rng(protocol["random_seed"])
        return [int(x) for x in rng.choice([-1, 1], size=len(rows))]
    return [r["reference_direction"] for r in rows]


def walk_forward_folds(times, label_ends, folds, min_train_dates) -> list:
    """Expanding chronological folds over unique signal dates with purge by label end.

    Each test chunk is a block of later dates. A training signal is kept only if its
    outcome ended strictly before the test chunk's first signal date, so no training label
    overlaps the test period. No shuffling.
    """
    dates = sorted({pd.Timestamp(t).normalize() for t in times})
    if len(dates) <= min_train_dates:
        raise ProtocolRefusal(f"Need more than {min_train_dates} distinct signal dates for walk-forward, found {len(dates)}")
    test_dates = dates[min_train_dates:]
    chunks = [c for c in np.array_split(np.arange(len(test_dates)), min(folds, len(test_dates))) if len(c)]
    out = []
    for chunk in chunks:
        start, end = test_dates[chunk[0]], test_dates[chunk[-1]]
        test = [i for i, t in enumerate(times) if start <= pd.Timestamp(t).normalize() <= end]
        train = [i for i, t in enumerate(times) if pd.Timestamp(t).normalize() < start and label_ends[i] < start]
        out.append({"test_start": start.isoformat(), "test_end": end.isoformat(), "train": train, "test": test})
    return out


# ------------------------------------------------------------------ evaluation

def _check_confirmatory(signals, protocol, registry_dir, prepared):
    if not protocol.get("frozen_at_utc") or not protocol.get("frozen_sha256"):
        raise ProtocolRefusal("Confirmatory stage needs a frozen protocol (frozen_at_utc and frozen_sha256). Freeze it first.")
    if protocol["frozen_sha256"] != protocol_sha256(protocol):
        raise ProtocolRefusal("Protocol content no longer matches its frozen hash; it was edited after freezing")
    frozen = pd.Timestamp(protocol["frozen_at_utc"])
    problems = []
    for s in signals:
        if s["forecast_origin"] != "frozen_prospective":
            problems.append(f"{s['signal_id']}: forecast_origin {s['forecast_origin']!r} is not frozen_prospective")
        elif s["recorded_at_utc"] is None:
            problems.append(f"{s['signal_id']}: no recorded_at_utc, so prospectivity cannot be shown")
        elif s["recorded_at_utc"] < frozen:
            problems.append(f"{s['signal_id']}: recorded before the protocol was frozen")
        elif s["signal_bar_time"] < frozen:
            problems.append(f"{s['signal_id']}: signal bar precedes the freeze time")
        else:
            bars = prepared.get((s["symbol"], s["interval"]), (None,))[0]
            if bars is not None:
                at = np.flatnonzero((bars["Date"] == s["signal_bar_time"]).to_numpy())
                if len(at) and at[0] + 1 < len(bars) and s["recorded_at_utc"] >= bars["Date"].iloc[at[0] + 1]:
                    problems.append(f"{s['signal_id']}: recorded after its entry bar opened, so it is not prospective")
    if problems:
        raise ProtocolRefusal(f"{len(problems)} signals are not untouched prospective evidence, for example: {problems[:3]}")
    if registry_dir is None:
        raise ProtocolRefusal("Confirmatory stage needs a registry directory to record that the untouched set was consumed")
    return Path(registry_dir) / f"untouched_consumed_{protocol['frozen_sha256']}.json"


def evaluate_signals(signals_raw, bars_by_cell, closed_through, costs_bps, protocol, *, stage="development",
                     registry_dir=None) -> dict:
    protocol = validate_protocol(protocol)
    if stage not in ("development", "confirmatory"):
        raise ProtocolRefusal("stage must be development or confirmatory")
    if not signals_raw:
        raise ProtocolRefusal("No signals supplied")
    signals = [validate_signal(s) for s in signals_raw]
    ids = [s["signal_id"] for s in signals]
    if len(ids) != len(set(ids)):
        raise ProtocolRefusal("signal_id values must be unique")
    for s in signals:
        if costs_bps.get(s["symbol"]) is None or not costs_bps[s["symbol"]] > 0:
            raise ProtocolRefusal(f"{s['symbol']}: supply a positive round-trip cost in basis points. A zero or missing cost is not accepted.")
    prepared, bar_notes = {}, {}
    for cell in sorted({(s["symbol"], s["interval"]) for s in signals}):
        if cell in bars_by_cell:
            prepared[cell] = prepare_bars(bars_by_cell[cell], closed_through)
            bar_notes[f"{cell[0]}|{cell[1]}"] = {k: v for k, v in prepared[cell][1].items() if k != "valid_mask"}
    marker = None
    if stage == "confirmatory":
        marker = _check_confirmatory(signals, protocol, registry_dir, prepared)
        if marker.exists():
            raise ProtocolRefusal("The untouched set for this frozen protocol was already consumed. A second look would leak it. "
                                  "Freeze a new protocol version and collect new prospective signals.")
        marker.parent.mkdir(parents=True, exist_ok=True)
        with open(marker, "x", encoding="utf-8") as handle:  # fails if two runs race
            json.dump({"consumed_at_utc": pd.Timestamp.now(tz="UTC").isoformat(), "protocol_sha256": protocol["frozen_sha256"],
                       "signals": len(signals)}, handle)
    excluded = {"unmatured": 0, "invalid_ohlc_in_window": 0, "signal_bar_not_in_data": 0, "no_bars_for_cell": 0}
    rows, horizon_keys = [], protocol["horizons_bars"]
    for s in signals:
        cell = (s["symbol"], s["interval"])
        if cell not in prepared:
            excluded["no_bars_for_cell"] += 1
            continue
        bars, meta = prepared[cell]
        match = np.flatnonzero((bars["Date"] == s["signal_bar_time"]).to_numpy())
        if not len(match):
            excluded["signal_bar_not_in_data"] += 1
            continue
        for h in horizon_keys:
            result, reason = outcome(bars, meta["valid_mask"], int(match[0]), s["direction"], h, costs_bps[s["symbol"]])
            if result is None:
                excluded[reason] += 1
                continue
            rows.append({**result, "signal_id": s["signal_id"], "symbol": s["symbol"], "interval": s["interval"],
                         "horizon": h, "direction": s["direction"], "probability": s["probability"],
                         "signal_time": s["signal_bar_time"], "reference_direction": s["reference_direction"],
                         "signal_index": int(match[0])})
    primary = protocol["primary_horizon_bars"]
    cells = {}
    for h in horizon_keys:
        for cell in sorted({(r["symbol"], r["interval"]) for r in rows}):
            subset = [r for r in rows if r["horizon"] == h and (r["symbol"], r["interval"]) == cell]
            cells.setdefault(f"{cell[0]}|{cell[1]}", {})[f"h{h}"] = summarize(subset, protocol)
    pooled = {f"h{h}": summarize([r for r in rows if r["horizon"] == h], protocol) for h in horizon_keys}
    baselines = _baseline_report(rows, bars_by_cell, prepared, costs_bps, protocol, primary)
    calibration = _calibration(rows, protocol, primary)
    walk = _walk_forward_report(rows, protocol, primary) if stage == "development" else None
    primary_summary = pooled[f"h{primary}"]
    report = {
        "stage": stage,
        "evidence_class": "development_diagnostic" if stage == "development" else "untouched_prospective",
        "protocol": {"version": protocol["version"], "sha256": protocol_sha256(protocol),
                     "frozen_at_utc": protocol.get("frozen_at_utc"), "primary_horizon_bars": primary,
                     "horizons_bars": horizon_keys, "multiplicity_note":
                     "Only the primary horizon is pre-declared. Other horizons are descriptive and inflate chance findings."},
        "signals_supplied": len(signals), "outcome_rows": len(rows), "excluded": excluded, "bars": bar_notes,
        "closed_through": _ts(closed_through, "closed_through").isoformat(),
        "costs_bps_round_trip": {k: costs_bps[k] for k in sorted({s["symbol"] for s in signals})},
        "pooled": pooled, "cells": cells, "baselines": baselines, "calibration": calibration, "walk_forward": walk,
        "verdict_primary_horizon": verdict(primary_summary, protocol),
        "limitations": [
            "Time exit at a fixed bar count. No stop or target is simulated, and no intrabar path is inferred from OHLC.",
            "Excursions use bar High/Low and are bounds, not fills.",
            "Round-trip cost is a supplied assumption per symbol, not measured execution.",
            "Calendar completeness, halts and corporate-action adjustment of the supplied bars are not verified here.",
            "Drawdown is a stylised sequential equity curve, not a portfolio simulation.",
            "A positive retrospective result is not evidence of a forecastable edge.",
        ],
        "provenance": provenance_block(PROTOCOL_VERSION, {"protocol_sha256": protocol_sha256(protocol), "stage": stage}),
    }
    report["promotion"] = promotion_assessment(report, protocol)
    return report


def _baseline_report(rows, bars_by_cell, prepared, costs_bps, protocol, primary):
    """Same signal bars, same entry/exit/cost, different direction rules. Paired against the signals."""
    base_rows = [r for r in rows if r["horizon"] == primary]
    out = {}
    signal_net = {r["signal_id"]: r["net_return"] for r in base_rows}
    for name in protocol["baselines"]:
        if name == "no_trade":
            out[name] = {"signals": len(base_rows), "mean_net_return": 0.0, "note": "Holding cash. No cost, no exposure."}
            continue
        directions = _baseline_directions(base_rows, name, protocol)
        net, paired = [], []
        skipped = 0
        for r, d in zip(base_rows, directions):
            if d is None:
                skipped += 1
                continue
            bars, meta = prepared[(r["symbol"], r["interval"])]
            result, _ = outcome(bars, meta["valid_mask"], r["signal_index"], d, primary, costs_bps[r["symbol"]])
            if result is not None:
                net.append(result["net_return"])
                paired.append(signal_net[r["signal_id"]] - result["net_return"])
        out[name] = {"signals": len(net), "skipped_missing_direction": skipped,
                     "mean_net_return": float(np.mean(net)) if net else None,
                     "signal_minus_baseline": mean_interval(paired, protocol["confidence_z"]) if paired else None}
    return out


def _calibration(rows, protocol, primary):
    chosen = [r for r in rows if r["horizon"] == primary and r["probability"] is not None]
    if not chosen:
        return {"status": "not_applicable", "note": "No signal carried a forecast probability."}
    y = np.array([int(r["success"]) for r in chosen])
    p = np.array([r["probability"] for r in chosen], dtype=float)
    reference = float(y.mean())  # in-sample frequency here; walk-forward folds use a prior-only rate
    report = probability_report(y, p, reference)
    base = report["baseline_brier"]
    report.update({"brier_formula": "mean((p - y)^2), y = 1 if net return > 0 else 0",
                   "baseline": "constant forecast equal to the sample success rate (flattering: uses the evaluated outcomes)",
                   "brier_skill_vs_sample_rate": (1 - report["brier"] / base) if base > 0 else None,
                   "status": "diagnostic"})
    return report


def _walk_forward_report(rows, protocol, primary):
    chosen = sorted([r for r in rows if r["horizon"] == primary], key=lambda r: (r["signal_time"], r["signal_id"]))
    wf = protocol["walk_forward"]
    try:
        folds = walk_forward_folds([r["signal_time"] for r in chosen], [r["exit_time"] for r in chosen],
                                   wf["folds"], wf["min_train_dates"])
    except ProtocolRefusal as refusal:
        return {"status": "not_run", "reason": str(refusal)}
    report = []
    for fold in folds:
        test = [chosen[i] for i in fold["test"]]
        train = [chosen[i] for i in fold["train"]]
        entry = {"test_start": fold["test_start"], "test_end": fold["test_end"], "train_signals": len(train),
                 "test_signals": len(test), "test": summarize(test, protocol)}
        probs = [r for r in test if r["probability"] is not None]
        if train and probs:
            prior = float(np.mean([r["success"] for r in train]))
            y = np.array([int(r["success"]) for r in probs])
            p = np.array([r["probability"] for r in probs], dtype=float)
            brier, base = float(np.mean((p - y) ** 2)), float(np.mean((prior - y) ** 2))
            entry["calibration"] = {"prior_rate_from_train_only": prior, "brier": brier, "baseline_brier": base,
                                    "brier_skill": (1 - brier / base) if base > 0 else None}
        report.append(entry)
    return {"status": "development_diagnostic", "folds": report, "purge": "training labels must end before the test chunk starts"}


def promotion_assessment(report, protocol) -> dict:
    """Which evidence gates are met. This never promotes anything."""
    reasons = []
    if report["stage"] != "confirmatory":
        reasons.append("no_untouched_evidence: development diagnostics can never support promotion")
    else:
        primary = report["pooled"][f"h{protocol['primary_horizon_bars']}"]
        if report["signals_supplied"] < protocol["min_untouched_signals"]:
            reasons.append(f"untouched_sample_too_small: {report['signals_supplied']} < {protocol['min_untouched_signals']}")
        ci = primary.get("net_return_interval_non_overlapping") or {}
        if primary.get("status") != "adequate_sample":
            reasons.append("insufficient_non_overlapping_signals")
        elif not (ci.get("lower") is not None and ci["lower"] > 0):
            reasons.append("net_return_lower_bound_not_above_zero")
        calibration = report.get("calibration", {})
        skill = calibration.get("brier_skill_vs_sample_rate")
        if calibration.get("status") == "not_applicable":
            reasons.append("no_forecast_probabilities_to_calibrate")
        elif skill is None or skill <= 0:
            reasons.append("brier_skill_not_above_zero")
        dd = (primary.get("drawdown") or {}).get("max_drawdown")
        if dd is not None and dd > protocol["max_drawdown_limit"]:
            reasons.append(f"max_drawdown_exceeds_limit: {dd:.3f} > {protocol['max_drawdown_limit']}")
        for name in ("random_direction", "reference_trend"):
            diff = (report["baselines"].get(name) or {}).get("signal_minus_baseline")
            if name in protocol["baselines"] and (not diff or diff["lower"] is None or diff["lower"] <= 0):
                reasons.append(f"does_not_beat_baseline_{name}")
    return {"evidence_gates_met": not reasons, "reasons_unmet": reasons, "promoted": False,
            "note": "Promotion is never automatic. Even when every gate is met, a named human decision and a new "
                    "artifact version are required."}


def require_promotion_evidence(report, protocol) -> None:
    """Call before any code path that would enable a forecast. Raises unless untouched evidence gates are met."""
    assessment = promotion_assessment(report, protocol)
    if not assessment["evidence_gates_met"]:
        raise PromotionRefused("Forecast promotion refused: " + "; ".join(assessment["reasons_unmet"]))
