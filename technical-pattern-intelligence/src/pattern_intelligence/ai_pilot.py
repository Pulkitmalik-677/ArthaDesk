"""AI-assisted pilot tier for the chart and news benchmarks.

An AI reviewer is not an independent human, so this tier is kept entirely apart from the human benchmark:

* Reviewer ids must look like ``ai:model-<date>`` (for example ``ai:model-20261117``). The pilot accepts only those.
  The human benchmark refuses them, and a pilot file is refused by every human sheet, merge and evaluation command.
* Blind sheets are built from an explicit whitelist: dates, OHLC and timeframe for chart windows; source, time, headline
  and excerpt for news items. No detector, linker, sentiment, rule-engine or other reviewer output, no symbol, no image
  path, no volume, no URL and no first-seen time can reach a sheet.
* Pilot labels are merged into a *new* file in a separate directory. A file that already holds human reviews is refused,
  so AI and human labels can never meet in one file.
* Every pilot report carries the banner ``AI-reviewer pilot, not independent human validation`` and is marked
  ``human_benchmark_eligible: false``. It measures how the rules behave against an AI reading, nothing more.

This module never produces labels. It only exports sheets and merges sheets that a reviewer returned.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .news_benchmark import _validate_label as _validate_news_label
from .research_provenance import new_run_directory, provenance_block, sha256_file
from .review_benchmark import (PILOT_BANNER, PILOT_LABEL_SOURCE, BenchmarkRefusal, _check_candles, _validate_review,
                               is_pilot_reviewer, load_labels)

PROTOCOL_VERSION = "ai-pilot-v1"
CHART_KIND = "ai_pilot_chart_sheet"
NEWS_KIND = "ai_pilot_news_sheet"
CHART_ENTRY_FIELDS = ("id", "interval", "candles", "labels", "annotations", "trend_context", "notes")
CANDLE_FIELDS = ("Date", "Open", "High", "Low", "Close")
NEWS_ENTRY_FIELDS = ("item_id", "source_name", "title", "excerpt", "published_at_utc", "label")
SHEET_TOP_FIELDS = ("schema_version", "kind", "banner", "reviewer", "labels_file_sha256", "instructions", "attestation",
                    "entries", "label_example", "label_rules")
ATTESTATION = {"ai_reviewer": False, "detector_linker_sentiment_output_not_consulted": False,
               "human_reviewer_output_not_consulted": False}
# Words that would mean a sheet carries system or detector output. Checked on the finished sheet text.
_LEAK_KEYS = ("detector", "predicted", "proposal", "rule_engine", "pattern_name", "sentiment_score", "link", "symbol",
              "first_seen", "content_sha256", "url", "volume", "image", "cluster")


def _require_pilot_id(reviewer):
    if not is_pilot_reviewer(reviewer):
        raise BenchmarkRefusal(f"Pilot reviewer id {reviewer!r} must look like ai:model-<date>, for example ai:model-20261117. "
                               "Human ids belong to the human benchmark sheets")
    return str(reviewer).strip()


def assert_blind(sheet) -> None:
    """Refuse a sheet that carries anything outside the whitelist. Used on export and in tests."""
    if set(sheet) - set(SHEET_TOP_FIELDS):
        raise BenchmarkRefusal(f"Sheet has fields outside the whitelist: {sorted(set(sheet) - set(SHEET_TOP_FIELDS))}")
    allowed = CHART_ENTRY_FIELDS if sheet.get("kind") == CHART_KIND else NEWS_ENTRY_FIELDS
    for entry in sheet["entries"]:
        extra = set(entry) - set(allowed)
        if extra:
            raise BenchmarkRefusal(f"Entry has fields outside the whitelist: {sorted(extra)}")
        if sheet.get("kind") == CHART_KIND:
            for candle in entry["candles"]:
                if set(candle) != set(CANDLE_FIELDS):
                    raise BenchmarkRefusal("Candles carry only Date, Open, High, Low and Close")
        if entry.get("labels") is not None or entry.get("label") is not None:
            raise BenchmarkRefusal("A blind sheet must be exported unlabelled")
    keys = {k for entry in sheet["entries"] for k in entry}
    for entry in sheet["entries"]:
        for candle in entry.get("candles", []):
            keys |= set(candle)
    leaked = [k for k in _LEAK_KEYS if any(k in key.lower() for key in keys)]
    if leaked:
        raise BenchmarkRefusal(f"Sheet field names suggest system or identifying output: {leaked}")


def _sheet(kind, reviewer, labels_path, entries, extra):
    sheet = {"schema_version": 1, "kind": kind, "banner": PILOT_BANNER, "reviewer": reviewer,
             "labels_file_sha256": sha256_file(labels_path),
             "instructions": "Label from the supplied data alone. null = not reviewed, [] / empty issuers = reviewed and none found. "
                             "Do not use detector, linker or sentiment output, and do not read another reviewer's labels. "
                             "Set every attestation to true when finished.",
             "attestation": dict(ATTESTATION), "entries": entries, **extra}
    assert_blind(sheet)
    return sheet


def _write(sheet, out_root, reviewer):
    folder = new_run_directory(out_root)
    path = folder / f"pilot_sheet_{re.sub(r'[^A-Za-z0-9_-]+', '_', reviewer)}.json"
    path.write_text(json.dumps(sheet, indent=2), encoding="utf-8")
    return path


def export_chart_sheet(labels_path, reviewer, out_root) -> Path:
    reviewer = _require_pilot_id(reviewer)
    payload = load_labels(labels_path)
    entries = []
    for sample in payload["samples"]:
        _check_candles(sample)
        entries.append({"id": sample["id"], "interval": sample.get("interval"),
                        "candles": [{k: row[k] for k in CANDLE_FIELDS} for row in sample["candles"]],
                        "labels": None, "annotations": None, "trend_context": None, "notes": None})
    extra = {"label_rules": "labels: list of pattern names ending at the final (40th) candle. annotations: {label,start_index,end_index} "
                            "with indexes 0-39. trend_context: uptrend, downtrend, sideways or unclear."}
    return _write(_sheet(CHART_KIND, reviewer, labels_path, entries, extra), out_root, reviewer)


def export_news_sheet(master_path, reviewer, out_root) -> Path:
    reviewer = _require_pilot_id(reviewer)
    master = load_labels(master_path)
    entries = [{"item_id": i["item_id"], "source_name": i.get("source_name"), "title": i["title"], "excerpt": i.get("excerpt", ""),
                "published_at_utc": i["published_at_utc"], "label": None} for i in master["items"]]
    extra = {"label_example": {"issuers": [{"symbol": "RELIANCE.NS", "role": "target"}], "sentiment": {"RELIANCE.NS": "positive"},
                               "alias_lookalikes": [{"symbol": "RELIANCE.NS", "text": "reliance on imports"}]},
             "label_rules": "issuers: [] = none. role target|mention_only. sentiment positive|negative|neutral|uncertain for each target."}
    return _write(_sheet(NEWS_KIND, reviewer, master_path, entries, extra), out_root, reviewer)


def _guard_source(payload, items_key, review_key):
    if payload.get("pilot"):
        raise BenchmarkRefusal("The source file is already a pilot file")
    if any(item.get(review_key) for item in payload[items_key]) or payload.get("provenance"):
        raise BenchmarkRefusal("The source file already holds reviews or provenance. Pilot sheets merge only into a copy of an "
                               "unreviewed file, so AI and human labels never share a file")


def _check_sheet(sheet, kind, path, expected_hash, seen):
    if sheet.get("kind") != kind:
        raise BenchmarkRefusal(f"{path}: not an AI pilot sheet of the right kind")
    who = _require_pilot_id(sheet.get("reviewer"))
    attestation = sheet.get("attestation") or {}
    if set(ATTESTATION) - {k for k, v in attestation.items() if v is True}:
        raise BenchmarkRefusal(f"{path}: every attestation must be true (AI reviewer, no detector output, no other reviewer output)")
    if sheet.get("labels_file_sha256") != expected_hash:
        raise BenchmarkRefusal(f"{path}: the sheet was issued for a different labels file")
    if who in seen:
        raise BenchmarkRefusal(f"Reviewer {who!r} supplied more than one sheet")
    entries = [dict(e) for e in sheet["entries"]]
    # Blank only the label field each entry already has: the whitelist must see exactly the exported field set.
    check = {**sheet, "entries": [{k: (None if k in ("labels", "label") else v) for k, v in e.items()} for e in entries]}
    assert_blind(check)
    return who


def _provenance(payload, reviewers, hashes):
    return {"label_source": PILOT_LABEL_SOURCE, "pilot": True, "human_validation": False, "banner": PILOT_BANNER,
            "detector_generated": False, "system_generated": False,
            "synthetic_test_fixture": bool(payload.get("synthetic_test_fixture")),
            "reviewers": [{"id": r, "sheet_sha256": hashes[r]} for r in reviewers], "pack_sha256": payload.get("pack_sha256")}


def merge_chart_sheets(labels_path, sheet_paths, out_root) -> Path:
    payload = load_labels(labels_path)
    _guard_source(payload, "samples", "reviews")
    digest, by_id, reviewers, hashes = sha256_file(labels_path), {s["id"]: s for s in payload["samples"]}, [], {}
    for path in sheet_paths:
        sheet = load_labels(path)
        who = _check_sheet(sheet, CHART_KIND, path, digest, reviewers)
        reviewers.append(who)
        hashes[who] = sha256_file(path)
        for entry in sheet["entries"]:
            sample = by_id.get(entry.get("id"))
            if sample is None:
                raise BenchmarkRefusal(f"{path}: unknown window id {entry.get('id')!r}")
            if entry.get("labels") is None:
                continue
            review = _validate_review({"reviewer": who, **{k: entry.get(k) for k in ("labels", "annotations", "trend_context", "notes")}}, sample["id"])
            sample["reviews"].append({**review, "sheet_sha256": hashes[who]})
    payload["pilot"], payload["banner"] = True, PILOT_BANNER
    payload["provenance"] = _provenance(payload, reviewers, hashes)
    return _write_labels(payload, out_root, digest, hashes)


def merge_news_sheets(master_path, sheet_paths, out_root) -> Path:
    master = load_labels(master_path)
    _guard_source(master, "items", "reviews")
    digest, by_id, reviewers, hashes = sha256_file(master_path), {i["item_id"]: i for i in master["items"]}, [], {}
    for path in sheet_paths:
        sheet = load_labels(path)
        who = _check_sheet(sheet, NEWS_KIND, path, digest, reviewers)
        reviewers.append(who)
        hashes[who] = sha256_file(path)
        for entry in sheet["entries"]:
            item = by_id.get(entry.get("item_id"))
            if item is None:
                raise BenchmarkRefusal(f"{path}: unknown item id {entry.get('item_id')!r}")
            if entry.get("label") is None:
                continue
            _validate_news_label(entry["label"], item["item_id"])
            item["reviews"].append({"reviewer": who, "label": entry["label"], "sheet_sha256": hashes[who]})
    master["pilot"], master["banner"] = True, PILOT_BANNER
    master["provenance"] = _provenance(master, reviewers, hashes)
    return _write_labels(master, out_root, digest, hashes)


def _write_labels(payload, out_root, parent_digest, hashes) -> Path:
    folder = new_run_directory(out_root)
    path = folder / "labels.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (folder / "PROVENANCE.json").write_text(json.dumps(provenance_block(
        PROTOCOL_VERSION, {"parent_sha256": parent_digest, "sheet_sha256": hashes}, banner=PILOT_BANNER, action="pilot-merge"),
        indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- reading a pilot report against the reviewer's vocabulary
# The AI reviewer was given 19 classic candlestick patterns. The rule engine also names classes outside that list (High-Wave,
# Short/Long Line, Belt-hold and others). Counting those as "false alarms" against a reviewer who was never asked to label
# them would overstate the engine's errors, so the two are reported apart.
REVIEWER_CHART_VOCABULARY = (
    "Doji", "Hammer", "Hanging Man", "Inverted Hammer", "Shooting Star", "Spinning Top", "Marubozu", "Bullish Engulfing",
    "Bearish Engulfing", "Bullish Harami", "Bearish Harami", "Piercing Line", "Dark Cloud Cover", "Tweezer Top", "Tweezer Bottom",
    "Morning Star", "Evening Star", "Three White Soldiers", "Three Black Crows")


def _ratio(num, den):
    return None if not den else num / den


def vocabulary_split(report, vocabulary=REVIEWER_CHART_VOCABULARY) -> dict:
    """Split a chart pilot report into the reviewer's vocabulary and engine-only classes. Pure arithmetic on the report's rows."""
    if not report.get("banner") == PILOT_BANNER:
        raise BenchmarkRefusal("Only an AI-reviewer pilot report can be split")
    vocab = set(vocabulary)
    tp, fp, fn = {}, {}, {}
    engine_only, false_alarm_windows, engine_only_windows, only_engine_only_windows, reviewed_none = {}, [], [], [], 0
    for row in report["rows"]:
        truth, detected = set(row["truth"]), set(row["baseline"])
        for name in detected & vocab:
            (tp if name in truth else fp)[name] = (tp if name in truth else fp).get(name, 0) + 1
        for name in truth - detected:
            fn[name] = fn.get(name, 0) + 1
        extra = detected - vocab
        for name in extra:
            engine_only[name] = engine_only.get(name, 0) + 1
        if extra:
            engine_only_windows.append(row["id"])
        if not truth:
            reviewed_none += 1
            if detected & vocab:
                false_alarm_windows.append(row["id"])
            elif extra:
                only_engine_only_windows.append(row["id"])
    names = sorted(vocab | set(tp) | set(fn))
    per_pattern = {}
    for name in names:
        t, f, m = tp.get(name, 0), fp.get(name, 0), fn.get(name, 0)
        per_pattern[name] = {"tp": t, "fp": f, "fn": m, "support": t + m, "precision": _ratio(t, t + f), "recall": _ratio(t, t + m),
                             "low_support": (t + m) < 10}
    loc = {n: v for n, v in report.get("localization", {}).get("per_pattern", {}).items() if n in vocab}
    return {"banner": PILOT_BANNER, "reviewer_vocabulary": sorted(vocab), "windows": len(report["rows"]),
            "in_vocabulary": {"per_pattern": per_pattern, "true_positives": sum(tp.values()), "false_positives": sum(fp.values()),
                              "misses": sum(fn.values()), "localization_per_pattern": loc,
                              "reviewed_none_windows": reviewed_none, "reviewed_none_windows_with_vocabulary_false_alarm": len(false_alarm_windows),
                              "vocabulary_false_alarm_rate_on_reviewed_none": _ratio(len(false_alarm_windows), reviewed_none)},
            "engine_only_not_in_reviewer_vocabulary": {"detections_by_class": dict(sorted(engine_only.items(), key=lambda kv: (-kv[1], kv[0]))),
                                                       "windows_with_any": len(engine_only_windows),
                                                       "reviewed_none_windows_flagged_only_by_engine_only_classes": len(only_engine_only_windows),
                                                       "note": "Not scored as false alarms: the reviewer was not asked to label these classes."},
            "limitations": ["One AI reviewer, one pass. Textbook definitions shared with the rule engine, so agreement is not independent.",
                            "Cells under 10 examples are unstable. Treat them as unmeasured.",
                            "Chart-shape recognition on archived daily Indian candles only. Nothing about outcomes."]}


def index_link_split(report) -> dict:
    """Split news false links into index links (the reviewer did not label indices) and company links."""
    if not report.get("banner") == PILOT_BANNER:
        raise BenchmarkRefusal("Only an AI-reviewer pilot report can be split")
    linking = report["all"]["linking"]
    index_links = [f for f in linking.get("false_links", []) if str(f.get("symbol", "")).startswith("^")]
    company_links = [f for f in linking.get("false_links", []) if not str(f.get("symbol", "")).startswith("^")]
    return {"banner": PILOT_BANNER, "false_links_total": len(linking.get("false_links", [])), "index_links_not_labelled_by_reviewer": len(index_links),
            "company_false_links": len(company_links), "company_false_link_items": company_links,
            "missed_links": linking.get("missed_links", []),
            "note": "The reviewer's rubric excluded indices as issuers, so a link to NIFTY on a market-wrap story is a vocabulary mismatch, not a company false link."}
