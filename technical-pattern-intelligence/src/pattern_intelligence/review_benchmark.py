"""Independent-review benchmark for chart-pattern recognition.

This module manages human labels for the frozen Indian review pack and scores
the deployed rule engine against them. It never produces labels.

Rules enforced here, because the research gates depend on them:

* ``labels is None`` means *unreviewed*. ``[]`` means a human explicitly reviewed
  the window and saw no pattern. Evaluation refuses unreviewed windows rather
  than treating them as negatives.
* Every window needs at least two distinct reviewers (default). Disagreements
  need a recorded adjudication, or an explicit ``exclude_disputed`` run that
  reports them as excluded.
* A label file whose provenance shows detector, rule-engine, model or other
  automated authorship is refused. The detector's output is never a target.
* Synthetic test fixtures are refused unless the caller opts in, and then the
  result is stamped as not evidence.

Software cannot certify that a person really reviewed a window. The file records
the reviewers' attestation and the tool refuses visible contradictions.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .pattern_names import display_pattern_name
from .research_controls import localization_report, recognition_metrics
from .research_provenance import new_run_directory, provenance_block, sha256_file

PROTOCOL_VERSION = "recognition-benchmark-v1"
SCHEMA_VERSION = 3
WINDOW = 40
TREND_CONTEXTS = ("uptrend", "downtrend", "sideways", "unclear")
LOW_SUPPORT = 10
LOCALIZATION_IOU = 0.5
# Whole-token matches only, so ordinary names such as "Sai" or "Rai" are not flagged.
_AUTOMATED_TOKENS = {"detector", "rule", "rules", "engine", "ruleengine", "patternlens", "talib",
                     "auto", "automatic", "automated", "model", "bot", "script", "baseline",
                     "heuristic", "llm", "gpt", "ai", "algo", "algorithm", "machine",
                     "classifier", "synthetic"}
_AUTOMATED_SOURCES = {"detector", "rule_engine", "model", "algorithm", "llm", "auto", "script"}
_FORBIDDEN_KEYS = ("detector_labels", "detector_output", "detector_proposals", "proposals",
                   "predicted", "predictions", "rule_engine_labels")


class BenchmarkRefusal(ValueError):
    """The benchmark refuses to compute rather than produce a misleading number."""


PILOT_BANNER = "AI-reviewer pilot, not independent human validation"
PILOT_LABEL_SOURCE = "ai_reviewer_pilot"
# ai:model-<date>, optionally with a short run suffix so two AI passes on one date stay distinct.
PILOT_REVIEWER = re.compile(r"^ai:model-(?:\d{8}|\d{4}-\d{2}-\d{2})(?:-[a-z0-9]{1,8})?$")


def is_pilot_reviewer(identifier) -> bool:
    """The only reviewer id form the separate AI pilot accepts. The human benchmark never does."""
    return bool(PILOT_REVIEWER.fullmatch(str(identifier or "")))


def looks_automated(identifier) -> bool:
    tokens = [t for t in re.split(r"[^a-z0-9]+", str(identifier or "").lower()) if t]
    return not tokens or any(t in _AUTOMATED_TOKENS for t in tokens)


def _canonical(label) -> str:
    if not isinstance(label, str) or not label.strip():
        raise BenchmarkRefusal("Labels must be non-empty strings")
    return display_pattern_name(label.strip())


def _annotation(item, where):
    try:
        start, end = int(item["start_index"]), int(item["end_index"])
        label = _canonical(item["label"])
    except (KeyError, TypeError, ValueError) as error:
        raise BenchmarkRefusal(f"{where}: annotation needs label, start_index and end_index") from error
    if isinstance(item["start_index"], bool) or isinstance(item["end_index"], bool):
        raise BenchmarkRefusal(f"{where}: annotation indexes must be integers")
    if not 0 <= start <= end < WINDOW:
        raise BenchmarkRefusal(f"{where}: span {start}-{end} must lie inside the {WINDOW} visible candles")
    return {"label": label, "start_index": start, "end_index": end}


def _validate_review(raw, sample_id):
    where = f"window {sample_id}"
    if not isinstance(raw, dict):
        raise BenchmarkRefusal(f"{where}: a review must be an object")
    reviewer = raw.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise BenchmarkRefusal(f"{where}: every review needs a reviewer id")
    if raw.get("source") is not None and str(raw["source"]).lower() in _AUTOMATED_SOURCES:
        raise BenchmarkRefusal(f"{where}: review source {raw['source']!r} is automated; detector or model output is not an independent label")
    if raw.get("labels") is None:
        raise BenchmarkRefusal(f"{where}: reviewer {reviewer!r} left labels null (unreviewed)")
    if not isinstance(raw["labels"], list):
        raise BenchmarkRefusal(f"{where}: labels must be a list; [] means a reviewed no-pattern window")
    labels = sorted({_canonical(label) for label in raw["labels"]})
    annotations = raw.get("annotations")
    if annotations is not None:
        if not isinstance(annotations, list):
            raise BenchmarkRefusal(f"{where}: annotations must be a list")
        annotations = [_annotation(item, where) for item in annotations]
        if sorted({a["label"] for a in annotations}) != labels:
            raise BenchmarkRefusal(f"{where}: annotation labels must equal the label list")
    trend = raw.get("trend_context")
    if trend is not None and trend not in TREND_CONTEXTS:
        raise BenchmarkRefusal(f"{where}: trend_context must be one of {TREND_CONTEXTS} or null")
    return {"reviewer": reviewer.strip(), "labels": labels, "annotations": annotations,
            "trend_context": trend, "notes": raw.get("notes")}


def sample_reviews(sample) -> list:
    """Normalise schema 3 ``reviews`` and the schema 2 reviewer/second_reviewer fields."""
    sid = sample.get("id", "?")
    if "reviews" in sample:
        if not isinstance(sample["reviews"], list):
            raise BenchmarkRefusal(f"window {sid}: reviews must be a list")
        return [_validate_review(item, sid) for item in sample["reviews"]]
    reviews = []
    primary_labels = sample.get("labels")
    if sample.get("reviewed") is not True and primary_labels is not None:
        raise BenchmarkRefusal(f"window {sid}: labels present but reviewed is not true")
    if sample.get("reviewed") is True or primary_labels is not None:
        reviews.append(_validate_review({"reviewer": sample.get("reviewer"), "labels": primary_labels,
                                         "annotations": sample.get("annotations"),
                                         "trend_context": sample.get("trend_context"),
                                         "source": sample.get("source")}, sid))
    second = sample.get("second_reviewer")
    if isinstance(second, dict):
        reviews.append(_validate_review(second, sid))
    return reviews


def _check_candles(sample):
    candles = sample.get("candles")
    if not isinstance(candles, list) or len(candles) != WINDOW:
        raise BenchmarkRefusal(f"window {sample.get('id', '?')}: needs exactly {WINDOW} candles")
    for row in candles:
        if not {"Date", "Open", "High", "Low", "Close"} <= set(row):
            raise BenchmarkRefusal(f"window {sample.get('id', '?')}: candles need Date, Open, High, Low, Close")


def check_provenance(payload, all_reviews, allow_test_fixture=False, pilot=False) -> dict:
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        raise BenchmarkRefusal("Label file has no provenance block. Create it with the merge command from reviewer sheets.")
    if pilot:
        if provenance.get("label_source") != PILOT_LABEL_SOURCE or provenance.get("pilot") is not True \
                or provenance.get("human_validation") is not False:
            raise BenchmarkRefusal("A pilot evaluation needs provenance label_source 'ai_reviewer_pilot', pilot true and human_validation false")
    else:
        if provenance.get("pilot") or payload.get("pilot"):
            raise BenchmarkRefusal(f"This is an AI-reviewer pilot file. {PILOT_BANNER}. It cannot be evaluated as the human benchmark.")
        if provenance.get("label_source") != "human_review":
            raise BenchmarkRefusal(f"Provenance label_source is {provenance.get('label_source')!r}; only 'human_review' is accepted")
    if provenance.get("detector_generated") is not False:
        raise BenchmarkRefusal("Provenance must state detector_generated: false. Detector-generated labels are not independent targets.")
    declared = [(r.get("id") if isinstance(r, dict) else r) for r in provenance.get("reviewers", [])]
    for rid in declared + [review["reviewer"] for review in all_reviews]:
        if pilot:
            if not is_pilot_reviewer(rid):
                raise BenchmarkRefusal(f"Reviewer id {rid!r} is not of the form ai:model-<date>. The pilot accepts only those ids; "
                                       "human and other automated reviewers are not mixed into it")
        elif is_pilot_reviewer(rid):
            raise BenchmarkRefusal(f"Reviewer id {rid!r} is an AI-reviewer pilot id. {PILOT_BANNER}. "
                                   "Use the separate pilot evaluation; the human benchmark never accepts it")
        elif looks_automated(rid):
            raise BenchmarkRefusal(f"Reviewer id {rid!r} looks automated; labels must come from people")
    fixture = bool(provenance.get("synthetic_test_fixture"))
    if fixture and not allow_test_fixture:
        raise BenchmarkRefusal("This file is a synthetic test fixture, not evidence. Refusing to evaluate it as a benchmark.")
    return {"synthetic_test_fixture": fixture, "reviewers_declared": provenance.get("reviewers", [])}


def rule_engine_baseline(sample) -> dict:
    """Deployed morphology rules on the final candle of the window, with original spans."""
    from .chart_evidence import evidence_span
    from .features import add_technical_features
    from .patterns import PatternDetector
    from .service import _canonical_pattern
    frame = add_technical_features(pd.DataFrame(sample["candles"]))
    signals = [s for s in PatternDetector().detect_at(frame, len(frame) - 1) if s.source != "price_structure"]
    spans = {}
    for signal in signals:
        label = display_pattern_name(_canonical_pattern(signal.pattern, signal.expected_direction))
        event = signal.to_dict()
        event["bar_index"] = len(frame) - 1
        span = evidence_span(event, frame)
        spans[(label, span["start_index"], span["end_index"])] = {
            "label": label, "start_index": span["start_index"], "end_index": span["end_index"]}
    detected = list(spans.values())
    return {"labels": sorted({d["label"] for d in detected}), "spans": detected}


def _jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def _kappa(left, right):
    left, right = np.asarray(left, dtype=bool), np.asarray(right, dtype=bool)
    if not len(left):
        return None
    observed = float((left == right).mean())
    expected = float(left.mean() * right.mean() + (1 - left.mean()) * (1 - right.mean()))
    return None if expected >= 1 else (observed - expected) / (1 - expected)


def _spans_agree(a, b):
    if a["annotations"] is None or b["annotations"] is None:
        return None
    report = localization_report(a["annotations"], b["annotations"], LOCALIZATION_IOU)
    return report["matched"] == report["expected"] == report["detected"]


def _agreement(resolved):
    pairs = {}
    for item in resolved:
        reviews = item["reviews"]
        for i in range(len(reviews)):
            for j in range(i + 1, len(reviews)):
                key = tuple(sorted((reviews[i]["reviewer"], reviews[j]["reviewer"])))
                first, second = (reviews[i], reviews[j]) if reviews[i]["reviewer"] <= reviews[j]["reviewer"] else (reviews[j], reviews[i])
                pairs.setdefault(key, []).append((first, second))
    report = []
    for (a, b), items in sorted(pairs.items()):
        labels = sorted({l for x, y in items for l in x["labels"] + y["labels"]})
        span_flags = [f for f in (_spans_agree(x, y) for x, y in items) if f is not None]
        report.append({"reviewers": [a, b], "windows": len(items),
                       "exact_label_agreement": sum(x["labels"] == y["labels"] for x, y in items) / len(items),
                       "mean_jaccard": float(np.mean([_jaccard(x["labels"], y["labels"]) for x, y in items])),
                       "span_agreement_windows": len(span_flags),
                       "span_agreement": (sum(span_flags) / len(span_flags)) if span_flags else None,
                       "per_label_kappa": {l: _kappa([l in x["labels"] for x, _ in items], [l in y["labels"] for _, y in items])
                                           for l in labels},
                       "trend_context_agreement": _trend_agreement(items)})
    return report


def _trend_agreement(items):
    both = [(x["trend_context"], y["trend_context"]) for x, y in items if x["trend_context"] and y["trend_context"]]
    return (sum(a == b for a, b in both) / len(both)) if both else None


def _resolve(sample, reviews, min_reviewers, pilot=False):
    sid = sample["id"]
    reviewers = [r["reviewer"] for r in reviews]
    if len(reviewers) != len(set(reviewers)):
        raise BenchmarkRefusal(f"window {sid}: the same reviewer appears twice; independent review needs distinct people")
    adjudication = sample.get("adjudication")
    label_sets = {tuple(r["labels"]) for r in reviews}
    disputed = len(label_sets) > 1
    if adjudication is not None:
        adjudicated = _validate_review({"reviewer": adjudication.get("adjudicator"), "labels": adjudication.get("labels"),
                                        "annotations": adjudication.get("annotations"),
                                        "trend_context": adjudication.get("trend_context")}, sid)
        if (not is_pilot_reviewer(adjudicated["reviewer"])) if pilot else looks_automated(adjudicated["reviewer"]):
            raise BenchmarkRefusal(f"window {sid}: adjudicator {adjudicated['reviewer']!r} looks automated or is not acceptable here")
        if not str(adjudication.get("rationale") or "").strip():
            raise BenchmarkRefusal(f"window {sid}: an adjudication needs a written rationale")
        spans, trend, how = adjudicated["annotations"], adjudicated["trend_context"], "adjudicated"
        labels = adjudicated["labels"]
    elif disputed:
        return {"id": sid, "reviews": reviews, "status": "disputed"}
    else:
        labels, how = list(reviews[0]["labels"]), "agreed"
        annotated = [r for r in reviews if r["annotations"] is not None]
        spans = None
        if len(annotated) == len(reviews) and all(_spans_agree(annotated[0], other) for other in annotated[1:]):
            spans = annotated[0]["annotations"]
        trends = {r["trend_context"] for r in reviews}
        trend = next(iter(trends)) if len(trends) == 1 else None
    if not labels:
        spans = []  # a reviewed no-pattern window has no spans; detector alarms in it are localization false alarms
    return {"id": sid, "reviews": reviews, "status": how, "labels": labels, "spans": spans,
            "trend_context": trend, "was_disputed": disputed}


def _overlap_windows(items):
    count = 0
    for item in items:
        spans = item.get("spans") or []
        if any(not (a["end_index"] < b["start_index"] or b["end_index"] < a["start_index"])
               for i, a in enumerate(spans) for b in spans[i + 1:]):
            count += 1
    return count


def _stratified(truth, predicted, contexts):
    out = {}
    for context in sorted({c or "unspecified" for c in contexts}):
        idx = [i for i, c in enumerate(contexts) if (c or "unspecified") == context]
        metrics = recognition_metrics([truth[i] for i in idx], [predicted[i] for i in idx])
        out[context] = {"windows": len(idx),
                        "per_pattern": {k: {m: v[m] for m in ("tp", "fp", "fn", "precision", "recall", "f1")}
                                        for k, v in metrics["per_pattern"].items()}}
    return out


def evaluate_benchmark(payload, *, baseline=rule_engine_baseline, min_reviewers=None,
                       exclude_disputed=False, allow_test_fixture=False, source_sha256=None, pilot=False) -> dict:
    samples = payload.get("samples")
    if not isinstance(samples, list) or not samples:
        raise BenchmarkRefusal("Label file contains no windows")
    if not pilot and (payload.get("pilot") or (payload.get("provenance") or {}).get("pilot")):
        raise BenchmarkRefusal(f"This is an AI-reviewer pilot file. {PILOT_BANNER}. It cannot be evaluated as the human benchmark.")
    min_reviewers = (1 if pilot else 2) if min_reviewers is None else min_reviewers
    if min_reviewers < (1 if pilot else 2):
        raise BenchmarkRefusal("min_reviewers must be at least 2 for an independent benchmark")
    for sample in samples:
        _check_candles(sample)
    ids = [s.get("id") for s in samples]
    if len(ids) != len(set(ids)) or any(not i for i in ids):
        raise BenchmarkRefusal("Window ids must be present and unique")
    for sample in samples:
        for key in _FORBIDDEN_KEYS:
            if key in sample:
                raise BenchmarkRefusal(f"window {sample['id']}: contains {key!r}. Detector proposals must not be stored with labels.")
    reviews_by_id = {s["id"]: sample_reviews(s) for s in samples}
    unreviewed = [i for i, r in reviews_by_id.items() if not r]
    if unreviewed:
        raise BenchmarkRefusal(f"{len(unreviewed)} of {len(samples)} windows are unreviewed (null labels), for example {unreviewed[:5]}. "
                               "Unreviewed windows are never treated as negatives. Finish the review or extract a fully reviewed subset.")
    under = [i for i, r in reviews_by_id.items() if len({x['reviewer'] for x in r}) < min_reviewers]
    if under:
        raise BenchmarkRefusal(f"{len(under)} windows have fewer than {min_reviewers} distinct reviewers, for example {under[:5]}")
    fixture = check_provenance(payload, [r for rs in reviews_by_id.values() for r in rs], allow_test_fixture, pilot)
    resolved = [_resolve(s, reviews_by_id[s["id"]], min_reviewers, pilot) for s in samples]
    disputed = [r["id"] for r in resolved if r["status"] == "disputed"]
    if disputed and not exclude_disputed:
        raise BenchmarkRefusal(f"{len(disputed)} windows have unresolved reviewer disagreements, for example {disputed[:5]}. "
                               "Record an adjudication with a rationale, or run with exclude_disputed to report them as excluded.")
    scored = [r for r in resolved if r["status"] != "disputed"]
    if not scored:
        raise BenchmarkRefusal("No resolved windows remain to score")
    by_id = {s["id"]: s for s in samples}
    outputs = {r["id"]: baseline(by_id[r["id"]]) for r in scored}
    truth = [r["labels"] for r in scored]
    predicted = [outputs[r["id"]]["labels"] for r in scored]
    if len(scored) >= 20 and any(truth) and all(t == p for t, p in zip(truth, predicted)):
        raise BenchmarkRefusal("Labels are identical to the rule engine's output on every window. That indicates detector-generated "
                               "labels, which are not independent. Refusing to score.")
    metrics = recognition_metrics(truth, predicted)
    for entry in metrics["per_pattern"].values():
        entry["support"] = entry["tp"] + entry["fn"]
        entry["low_support"] = entry["support"] < LOW_SUPPORT
    localization, with_spans = {}, 0
    for item in scored:
        if item["spans"] is None:
            continue
        with_spans += 1
        for label in sorted({s["label"] for s in item["spans"]} | {d["label"] for d in outputs[item["id"]]["spans"]}):
            report = localization_report([s for s in item["spans"] if s["label"] == label],
                                         [d for d in outputs[item["id"]]["spans"] if d["label"] == label], LOCALIZATION_IOU)
            agg = localization.setdefault(label, {"expected": 0, "detected": 0, "matched": 0, "missed": 0,
                                                   "unmatched_detections": 0, "iou_sum": 0.0})
            for key in ("expected", "detected", "matched", "missed", "unmatched_detections"):
                agg[key] += report[key]
            agg["iou_sum"] += (report["matched_mean_iou"] or 0.0) * report["matched"]
    for agg in localization.values():
        agg["mean_iou_of_matches"] = agg.pop("iou_sum") / agg["matched"] if agg["matched"] else None
    metrics["localization_evaluated"] = bool(with_spans)
    status = ("test_fixture_not_evidence" if fixture["synthetic_test_fixture"]
              else "ai_reviewer_pilot" if pilot else "reviewed_benchmark")
    contexts = [r["trend_context"] for r in scored]
    return {
        **({"banner": PILOT_BANNER, "human_benchmark_eligible": False, "independent_human_validation": False} if pilot else {}),
        "status": status,
        "evidence": status == "reviewed_benchmark",
        "promotion_allowed": False,
        "windows_total": len(samples), "windows_scored": len(scored),
        "windows_disputed_excluded": disputed,
        "windows_adjudicated": sum(r["status"] == "adjudicated" for r in scored),
        "windows_with_agreed_spans": with_spans,
        "windows_with_overlapping_shapes": _overlap_windows(scored),
        "min_reviewers": min_reviewers,
        "baseline": "deployed rule engine, morphology labels at the final candle",
        "metrics": metrics,
        "localization": {"iou_threshold": LOCALIZATION_IOU, "per_pattern": localization},
        "by_trend_context": _stratified(truth, predicted, contexts),
        "reviewer_agreement": _agreement(resolved),
        "rows": [{"id": r["id"], "resolution": r["status"], "truth": r["labels"],
                  "baseline": outputs[r["id"]]["labels"], "trend_context": r["trend_context"],
                  "reviewers": [x["reviewer"] for x in r["reviews"]]} for r in scored],
        "provenance": provenance_block(PROTOCOL_VERSION, {"label_file_sha256": source_sha256,
                                                          "label_source": payload["provenance"].get("label_source"),
                                                          "pack_sha256": payload["provenance"].get("pack_sha256"),
                                                          "data_source": payload.get("source")}),
        "limitations": [
            "Human review provenance is recorded and attested, not certified by software.",
            "Classification and span metrics describe chart-shape recognition only. They say nothing about price outcomes.",
            "Per-pattern figures with low support are not stable. Treat them as unmeasured.",
            "The pack is archived daily Indian candles. It does not cover other intervals, feeds or regimes.",
        ],
    }


# ---------------------------------------------------------------- workflow

def load_labels(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def init_labels(pack_path, out_root) -> Path:
    """Copy a frozen pack into a new directory as an unlabelled schema 3 file. The pack is untouched."""
    pack = load_labels(pack_path)
    samples = []
    for sample in pack["samples"]:
        _check_candles(sample)
        clean = {k: v for k, v in sample.items()
                 if k not in ("reviewed", "labels", "reviewer", "annotations", "second_reviewer", "adjudication")}
        clean["reviews"] = []
        clean["adjudication"] = None
        samples.append(clean)
    out = new_run_directory(out_root)
    payload = {"schema_version": SCHEMA_VERSION, "blind": True, "source": pack.get("source"),
               "annotation_policy": pack.get("annotation_policy"),
               "image_root": str(Path(pack_path).resolve().parent),
               "pack_sha256": sha256_file(pack_path),
               "synthetic_test_fixture": bool(pack.get("synthetic_test_fixture")),
               "provenance": None, "samples": samples}
    payload["provenance_template"] = {"label_source": "human_review", "detector_generated": False,
                                      "note": "Filled in by merge from reviewer attestations. Do not edit by hand."}
    target = out / "labels.json"
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "PROVENANCE.json").write_text(json.dumps(provenance_block(
        PROTOCOL_VERSION, {"pack_sha256": sha256_file(pack_path), "pack_path": str(Path(pack_path).resolve())},
        action="init"), indent=2), encoding="utf-8")
    return target


def make_sheet(labels_path, reviewer, out_root) -> Path:
    """A blind per-reviewer sheet: no other reviewer's labels and no detector output."""
    if looks_automated(reviewer):
        raise BenchmarkRefusal(f"Reviewer id {reviewer!r} looks automated. Sheets are for people.")
    payload = load_labels(labels_path)
    if payload.get("pilot"):
        raise BenchmarkRefusal(f"{PILOT_BANNER}: pilot files are never used to issue human sheets")
    entries = [{"id": s["id"], "image": s.get("image"), "symbol": s.get("symbol"), "interval": s.get("interval"),
                "labels": None, "annotations": None, "trend_context": None, "notes": None}
               for s in payload["samples"]]
    sheet = {"schema_version": SCHEMA_VERSION, "kind": "reviewer_sheet", "reviewer": reviewer.strip(),
             "labels_file_sha256": sha256_file(labels_path), "image_root": payload.get("image_root"),
             "instructions": "See REVIEWER_GUIDE.md. null = not reviewed yet. [] = you looked and saw no pattern. "
                             "Do not consult detector proposals or other reviewers.",
             "attestation": {"human_review": False, "detector_proposals_not_consulted": False,
                             "set_both_true_when_you_have_finished": True},
             "entries": entries}
    out = new_run_directory(out_root)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", reviewer.strip())
    target = out / f"sheet_{safe}.json"
    target.write_text(json.dumps(sheet, indent=2), encoding="utf-8")
    return target


def merge_sheets(labels_path, sheet_paths, out_root) -> Path:
    """Merge completed reviewer sheets into a new labels file. Inputs are never modified."""
    payload = load_labels(labels_path)
    if payload.get("pilot"):
        raise BenchmarkRefusal(f"{PILOT_BANNER}: pilot files are never merged into the human benchmark")
    expected_hash = sha256_file(labels_path)
    by_id = {s["id"]: s for s in payload["samples"]}
    reviewers, sheet_hashes = [], {}
    for path in sheet_paths:
        sheet = load_labels(path)
        if sheet.get("kind") != "reviewer_sheet":
            raise BenchmarkRefusal(f"{path}: not a reviewer sheet")
        reviewer = str(sheet.get("reviewer") or "").strip()
        if looks_automated(reviewer):
            raise BenchmarkRefusal(f"{path}: reviewer {reviewer!r} looks automated")
        attestation = sheet.get("attestation") or {}
        if attestation.get("human_review") is not True or attestation.get("detector_proposals_not_consulted") is not True:
            raise BenchmarkRefusal(f"{path}: the reviewer has not attested human review and no detector proposals")
        if reviewer in reviewers:
            raise BenchmarkRefusal(f"Reviewer {reviewer!r} supplied more than one sheet")
        if sheet.get("labels_file_sha256") != expected_hash:
            raise BenchmarkRefusal(f"{path}: sheet was made from a different labels file; merge it into the file it was issued for")
        reviewers.append(reviewer)
        sheet_hashes[reviewer] = sha256_file(path)
        for entry in sheet["entries"]:
            sample = by_id.get(entry.get("id"))
            if sample is None:
                raise BenchmarkRefusal(f"{path}: unknown window id {entry.get('id')!r}")
            if entry.get("labels") is None:
                continue  # still unreviewed; stays unreviewed
            if any(r.get("reviewer") == reviewer for r in sample["reviews"]):
                raise BenchmarkRefusal(f"window {sample['id']}: {reviewer!r} already reviewed it")
            review = _validate_review({"reviewer": reviewer, **{k: entry.get(k) for k in
                                       ("labels", "annotations", "trend_context", "notes", "source")}}, sample["id"])
            sample["reviews"].append({**review, "sheet_sha256": sheet_hashes[reviewer]})
    previous = payload.get("provenance") or {}
    known = list(previous.get("reviewers", []))
    payload["provenance"] = {"label_source": "human_review", "detector_generated": False,
                             "synthetic_test_fixture": bool(previous.get("synthetic_test_fixture")
                                                            or payload.get("synthetic_test_fixture")),
                             "reviewers": known + [{"id": r, "sheet_sha256": sheet_hashes[r]} for r in reviewers],
                             "pack_sha256": previous.get("pack_sha256") or payload.get("pack_sha256"),
                             "attested_by_reviewers": True}
    out = new_run_directory(out_root)
    target = out / "labels.json"
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "PROVENANCE.json").write_text(json.dumps(provenance_block(
        PROTOCOL_VERSION, {"parent_labels_sha256": expected_hash, "sheet_sha256": sheet_hashes}, action="merge"),
        indent=2), encoding="utf-8")
    return target


def status_report(labels_path, min_reviewers=2) -> dict:
    payload = load_labels(labels_path)
    counts = {"windows": len(payload["samples"]), "unreviewed": 0, "partly_reviewed": 0,
              "fully_reviewed": 0, "disputed_unadjudicated": 0, "adjudicated": 0}
    for sample in payload["samples"]:
        reviews = sample_reviews(sample)
        distinct = len({r["reviewer"] for r in reviews})
        if not reviews:
            counts["unreviewed"] += 1
        elif distinct < min_reviewers:
            counts["partly_reviewed"] += 1
        else:
            counts["fully_reviewed"] += 1
            if sample.get("adjudication") is not None:
                counts["adjudicated"] += 1
            elif len({tuple(r["labels"]) for r in reviews}) > 1:
                counts["disputed_unadjudicated"] += 1
    counts["ready_to_evaluate"] = counts["windows"] > 0 and counts["fully_reviewed"] == counts["windows"] \
        and counts["disputed_unadjudicated"] == 0
    return counts


def list_disagreements(labels_path) -> list:
    out = []
    for sample in load_labels(labels_path)["samples"]:
        reviews = sample_reviews(sample)
        if len({tuple(r["labels"]) for r in reviews}) > 1:
            out.append({"id": sample["id"], "adjudicated": sample.get("adjudication") is not None,
                        "reviews": [{"reviewer": r["reviewer"], "labels": r["labels"]} for r in reviews]})
    return out


def extract_reviewed_subset(labels_path, out_root, min_reviewers=2) -> Path:
    """Copy only fully reviewed windows to a new file, so a partly finished pack can be scored honestly."""
    payload = load_labels(labels_path)
    keep = [s for s in payload["samples"]
            if len({r["reviewer"] for r in sample_reviews(s)}) >= min_reviewers]
    if not keep:
        raise BenchmarkRefusal("No window has the required number of reviewers")
    payload["samples"] = keep
    out = new_run_directory(out_root)
    target = out / "labels.json"
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "PROVENANCE.json").write_text(json.dumps(provenance_block(
        PROTOCOL_VERSION, {"parent_labels_sha256": sha256_file(labels_path), "kept": len(keep)}, action="subset"), indent=2),
        encoding="utf-8")
    return target


def evaluate_file(labels_path, **options) -> dict:
    path = Path(labels_path)
    return evaluate_benchmark(load_labels(path), source_sha256=sha256_file(path), **options)
