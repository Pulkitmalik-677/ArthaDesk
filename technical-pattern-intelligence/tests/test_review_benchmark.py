"""Tests for the reviewer benchmark.

Every label, reviewer and candle in this file is a SYNTHETIC TEST FIXTURE built to
exercise the code paths. None of it is evidence about the real chart pack, the rule
engine's accuracy or any reviewer. Fixture files carry synthetic_test_fixture=True and
the tool stamps their results as not evidence.
"""
import copy
import json
from pathlib import Path

import numpy as np
import pytest

from pattern_intelligence import review_benchmark as rb
from pattern_intelligence.review_benchmark import BenchmarkRefusal, evaluate_benchmark

FIXTURE_NOTE = "SYNTHETIC TEST FIXTURE - not evidence"


def candles(seed=0):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, rb.WINDOW))
    rows = []
    for i, c in enumerate(close):
        o = c + rng.normal(0, .3)
        rows.append({"Date": f"2026-01-{i + 1:02d}T00:00:00+00:00" if i < 31 else f"2026-02-{i - 30:02d}T00:00:00+00:00",
                     "Open": float(o), "High": float(max(o, c) + .5), "Low": float(min(o, c) - .5),
                     "Close": float(c), "Volume": 1000.0})
    return rows


def review(reviewer, labels, spans=None, trend=None):
    annotations = None if spans is None else [{"label": l, "start_index": a, "end_index": b} for l, a, b in spans]
    return {"reviewer": reviewer, "labels": labels, "annotations": annotations, "trend_context": trend}


def sample(sid, reviews, adjudication=None):
    return {"id": sid, "symbol": "TEST.FIXTURE", "interval": "1d", "candles": candles(len(sid)),
            "reviews": reviews, "adjudication": adjudication, "note": FIXTURE_NOTE}


def payload(samples, **provenance):
    base = {"label_source": "human_review", "detector_generated": False, "synthetic_test_fixture": True,
            "reviewers": [{"id": "Reviewer_A"}, {"id": "Reviewer_B"}]}
    base.update(provenance)
    return {"schema_version": 3, "source": FIXTURE_NOTE, "provenance": base, "samples": samples}


def stub(mapping):
    """Baseline stub returning scripted output per window id (fixture, not the real rule engine)."""
    def run(s):
        labels, spans = mapping[s["id"]]
        return {"labels": sorted(labels), "spans": [{"label": l, "start_index": a, "end_index": b} for l, a, b in spans]}
    return run


def evaluate(samples, mapping, provenance=None, **kw):
    options = dict(allow_test_fixture=True, baseline=stub(mapping))
    options.update(kw)
    return evaluate_benchmark(payload(samples, **(provenance or {})), **options)


A, B = "Reviewer_A", "Reviewer_B"


def both(labels, spans=None, trend=None):
    return [review(A, labels, spans, trend), review(B, labels, spans, trend)]


# ------------------------------------------------------------ refusals

def test_refuses_unreviewed_null_labels_and_never_treats_them_as_negative():
    samples = [sample("w1", both(["Doji"])), {**sample("w2", []), "reviews": []}]
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        evaluate(samples, {"w1": (["Doji"], []), "w2": ([], [])})
    null_review = sample("w3", [review(A, None), review(B, ["Doji"])])
    with pytest.raises(BenchmarkRefusal, match="null"):
        evaluate([null_review], {"w3": ([], [])})


def test_refuses_legacy_schema_two_window_with_null_labels():
    legacy = {"id": "L1", "candles": candles(1), "reviewed": False, "labels": None, "reviewer": None,
              "second_reviewer": None, "adjudication": None}
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        evaluate_benchmark(payload([legacy]), baseline=stub({}), allow_test_fixture=True)


def test_refuses_single_reviewer_and_duplicate_reviewer():
    with pytest.raises(BenchmarkRefusal, match="fewer than 2"):
        evaluate([sample("w1", [review(A, ["Doji"])])], {"w1": (["Doji"], [])})
    with pytest.raises(BenchmarkRefusal, match="fewer than 2"):
        evaluate([sample("w1", [review(A, ["Doji"]), review(A, ["Doji"])])], {"w1": (["Doji"], [])})


@pytest.mark.parametrize("provenance,message", [
    ({"label_source": "rule_engine"}, "label_source"),
    ({"label_source": "detector"}, "label_source"),
    ({"detector_generated": True}, "detector_generated"),
    ({"detector_generated": None}, "detector_generated"),
])
def test_refuses_detector_generated_provenance(provenance, message):
    data = payload([sample("w1", both(["Doji"]))], **provenance)
    with pytest.raises(BenchmarkRefusal, match=message):
        evaluate_benchmark(data, baseline=stub({"w1": ([], [])}), allow_test_fixture=True)


def test_refuses_missing_provenance_automated_reviewers_sources_and_proposals():
    data = payload([sample("w1", both(["Doji"]))])
    data["provenance"] = None
    with pytest.raises(BenchmarkRefusal, match="no provenance"):
        evaluate_benchmark(data, baseline=stub({}), allow_test_fixture=True)
    for name in ("rule_engine", "PatternLens-detector", "talib_baseline", "gpt_labeler"):
        bad = payload([sample("w1", [review(name, ["Doji"]), review(B, ["Doji"])])])
        with pytest.raises(BenchmarkRefusal, match="automated"):
            evaluate_benchmark(bad, baseline=stub({}), allow_test_fixture=True)
    sourced = sample("w1", both(["Doji"]))
    sourced["reviews"][0]["source"] = "detector"
    with pytest.raises(BenchmarkRefusal, match="automated"):
        evaluate_benchmark(payload([sourced]), baseline=stub({}), allow_test_fixture=True)
    proposed = sample("w1", both(["Doji"]))
    proposed["detector_proposals"] = ["Doji"]
    with pytest.raises(BenchmarkRefusal, match="proposals"):
        evaluate_benchmark(payload([proposed]), baseline=stub({}), allow_test_fixture=True)


def test_ordinary_names_are_not_mistaken_for_automation():
    assert not rb.looks_automated("Sai")
    assert not rb.looks_automated("Rai_K")
    assert rb.looks_automated("") and rb.looks_automated("auto-labeler")


def test_refuses_test_fixture_without_opt_in_and_stamps_result_when_allowed():
    data = payload([sample("w1", both(["Doji"]))])
    with pytest.raises(BenchmarkRefusal, match="synthetic test fixture"):
        evaluate_benchmark(data, baseline=stub({"w1": (["Doji"], [])}))
    result = evaluate_benchmark(data, baseline=stub({"w1": (["Doji"], [])}), allow_test_fixture=True)
    assert result["status"] == "test_fixture_not_evidence" and result["evidence"] is False
    assert result["promotion_allowed"] is False


def test_refuses_labels_identical_to_the_detector_on_every_window():
    samples = [sample(f"w{i}", both(["Doji"] if i % 2 else [])) for i in range(20)]
    mapping = {f"w{i}": (["Doji"] if i % 2 else [], []) for i in range(20)}
    with pytest.raises(BenchmarkRefusal, match="identical to the rule engine"):
        evaluate(samples, mapping)


def test_refuses_bad_spans_labels_trend_and_candle_counts():
    for bad in ([("Doji", 5, 41)], [("Doji", 9, 3)]):
        with pytest.raises(BenchmarkRefusal, match="span|inside"):
            evaluate([sample("w1", both(["Doji"], bad))], {"w1": ([], [])})
    with pytest.raises(BenchmarkRefusal, match="annotation labels"):
        evaluate([sample("w1", both(["Doji"], [("Hammer", 1, 2)]))], {"w1": ([], [])})
    with pytest.raises(BenchmarkRefusal, match="trend_context"):
        evaluate([sample("w1", both(["Doji"], None, "sideways-ish"))], {"w1": ([], [])})
    short = sample("w1", both(["Doji"]))
    short["candles"] = short["candles"][:10]
    with pytest.raises(BenchmarkRefusal, match="40 candles"):
        evaluate([short], {"w1": ([], [])})
    with pytest.raises(BenchmarkRefusal, match="at least 2"):
        evaluate([sample("w1", both([]))], {"w1": ([], [])}, min_reviewers=1)


# ------------------------------------------------------------ disagreements

def disputed_sample(sid="d1"):
    return sample(sid, [review(A, ["Doji"]), review(B, ["Hammer"])])


def test_unresolved_dispute_is_refused_unless_explicitly_excluded():
    samples = [sample("w1", both(["Doji"])), sample("w2", both([])), disputed_sample()]
    mapping = {"w1": (["Doji"], []), "w2": ([], []), "d1": ([], [])}
    with pytest.raises(BenchmarkRefusal, match="disagreements"):
        evaluate(samples, mapping)
    result = evaluate(samples, mapping, exclude_disputed=True)
    assert result["windows_disputed_excluded"] == ["d1"] and result["windows_scored"] == 2


def test_adjudication_resolves_dispute_and_requires_rationale_and_human():
    adjudication = {"adjudicator": "Reviewer_C", "labels": ["Hammer"], "rationale": "Long lower shadow after decline."}
    samples = [sample("w1", both(["Doji"])), sample("d1", [review(A, ["Doji"]), review(B, ["Hammer"])], adjudication)]
    mapping = {"w1": (["Doji"], []), "d1": (["Hammer"], [])}
    result = evaluate(samples, {"w1": (["Doji"], []), "d1": ([], [])})
    assert result["windows_adjudicated"] == 1
    row = next(r for r in result["rows"] if r["id"] == "d1")
    assert row["truth"] == ["Hammer"] and row["resolution"] == "adjudicated"
    for broken, message in (({**adjudication, "rationale": ""}, "rationale"), ({**adjudication, "adjudicator": "auto_bot"}, "automated")):
        with pytest.raises(BenchmarkRefusal, match=message):
            evaluate([sample("d1", [review(A, ["Doji"]), review(B, ["Hammer"])], broken)], mapping)


# ------------------------------------------------------------ metrics

def test_per_pattern_precision_recall_f1_false_alarms_and_misses():
    # truth/baseline per window: Doji tp, Doji fn, Hammer fp, no-pattern false alarm, true no-pattern
    samples = [sample("w1", both(["Doji"])), sample("w2", both(["Doji"])), sample("w3", both(["Hammer"])),
               sample("w4", both([])), sample("w5", both([]))]
    mapping = {"w1": (["Doji"], []), "w2": ([], []), "w3": (["Doji"], []), "w4": (["Hammer"], []), "w5": ([], [])}
    result = evaluate(samples, mapping)
    doji, hammer = result["metrics"]["per_pattern"]["Doji"], result["metrics"]["per_pattern"]["Hammer"]
    assert (doji["tp"], doji["fp"], doji["fn"]) == (1, 1, 1)
    assert doji["precision"] == .5 and doji["recall"] == .5 and doji["f1"] == .5
    assert (hammer["tp"], hammer["fp"], hammer["fn"]) == (0, 1, 1)
    assert hammer["precision"] == 0 and hammer["recall"] == 0
    assert result["metrics"]["reviewed_no_pattern_windows"] == 2
    assert result["metrics"]["no_pattern_false_alarm_rate"] == .5
    assert doji["low_support"] is True
    assert result["evidence"] is False and result["promotion_allowed"] is False


def test_localization_counts_matches_misses_false_alarms_and_overlap():
    spans_truth = [("Doji", 38, 39), ("Hammer", 36, 38)]
    samples = [sample("w1", both(["Doji", "Hammer"], spans_truth)),
               sample("w2", both(["Doji"], [("Doji", 38, 39)])),
               sample("w3", both([]))]
    mapping = {"w1": (["Doji", "Hammer"], [("Doji", 38, 39), ("Hammer", 20, 21)]),
               "w2": (["Doji"], [("Doji", 30, 31)]),
               "w3": ([], [])}
    result = evaluate(samples, mapping)
    loc = result["localization"]["per_pattern"]
    assert loc["Doji"]["expected"] == 2 and loc["Doji"]["matched"] == 1 and loc["Doji"]["missed"] == 1
    assert loc["Doji"]["unmatched_detections"] == 1 and loc["Doji"]["mean_iou_of_matches"] == 1.0
    assert loc["Hammer"]["matched"] == 0 and loc["Hammer"]["missed"] == 1
    assert result["windows_with_overlapping_shapes"] == 1
    assert result["metrics"]["localization_evaluated"] is True


def test_windows_without_agreed_spans_are_not_localization_scored():
    first = review(A, ["Doji"], [("Doji", 38, 39)])
    second = review(B, ["Doji"], [("Doji", 10, 11)])
    result = evaluate([sample("w1", [first, second]), sample("w2", both([]))],
                      {"w1": (["Doji"], [("Doji", 38, 39)]), "w2": ([], [])})
    assert result["windows_with_agreed_spans"] == 1  # only w2 (no spans needed) is agreed; w1 spans disagree
    assert "Doji" not in result["localization"]["per_pattern"]


def test_trend_context_stratification_and_reviewer_agreement():
    samples = [sample("w1", both(["Doji"], None, "uptrend")), sample("w2", both(["Doji"], None, "downtrend")),
               sample("w3", [review(A, [], None, "sideways"), review(B, [], None, "unclear")])]
    result = evaluate(samples, {"w1": (["Doji"], []), "w2": ([], []), "w3": (["Hammer"], [])})
    assert set(result["by_trend_context"]) == {"uptrend", "downtrend", "unspecified"}
    assert result["by_trend_context"]["uptrend"]["per_pattern"]["Doji"]["tp"] == 1
    pair = result["reviewer_agreement"][0]
    assert pair["reviewers"] == [A, B] and pair["exact_label_agreement"] == 1.0
    assert pair["trend_context_agreement"] == pytest.approx(2 / 3)


def test_kappa_is_none_when_chance_agreement_is_total_and_one_for_identical():
    assert rb._kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert rb._kappa([True, True], [True, True]) is None
    assert rb._kappa([True, False, True, False], [False, True, False, True]) == -1.0


def test_real_rule_engine_baseline_runs_on_synthetic_candles():
    samples = [sample(f"w{i}", both([])) for i in range(3)]
    samples[0]["reviews"] = both(["Doji"])
    result = evaluate_benchmark(payload(samples), allow_test_fixture=True)
    assert result["status"] == "test_fixture_not_evidence" and result["windows_scored"] == 3
    assert result["provenance"]["protocol_version"] == rb.PROTOCOL_VERSION
    assert "git_commit" in result["provenance"]["code"]


# ------------------------------------------------------------ workflow

def labels_file(tmp_path):
    pack = {"schema_version": 2, "blind": True, "source": FIXTURE_NOTE, "annotation_policy": "fixture",
            "synthetic_test_fixture": True,
            "samples": [{"id": f"w{i}", "symbol": "TEST.FIXTURE", "interval": "1d", "image": f"w{i}.png",
                         "candles": candles(i), "reviewed": False, "labels": None, "reviewer": None,
                         "annotations": None, "second_reviewer": None, "adjudication": None} for i in range(3)]}
    source = tmp_path / "pack" / "reviews.json"
    source.parent.mkdir()
    source.write_text(json.dumps(pack), encoding="utf-8")
    return source


def test_init_sheet_merge_status_end_to_end_is_blind_and_non_destructive(tmp_path):
    pack = labels_file(tmp_path)
    before = pack.read_bytes()
    labels = rb.init_labels(pack, tmp_path / "labels")
    assert pack.read_bytes() == before
    assert rb.status_report(labels)["unreviewed"] == 3 and not rb.status_report(labels)["ready_to_evaluate"]
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        rb.evaluate_file(labels, allow_test_fixture=True)
    with pytest.raises(BenchmarkRefusal, match="automated"):
        rb.make_sheet(labels, "rule_engine", tmp_path / "sheets")
    sheets = []
    for name, answers in ((A, [["Doji"], [], ["Hammer"]]), (B, [["Doji"], [], ["Hammer"]])):
        path = rb.make_sheet(labels, name, tmp_path / "sheets")
        sheet = json.loads(path.read_text())
        assert all(e["labels"] is None for e in sheet["entries"])  # blind: nothing pre-filled
        assert "reviews" not in json.dumps(sheet)
        for entry, labels_for in zip(sheet["entries"], answers):
            entry["labels"] = labels_for
        sheet["attestation"] = {"human_review": True, "detector_proposals_not_consulted": True}
        path.write_text(json.dumps(sheet), encoding="utf-8")
        sheets.append(path)
    unattested = json.loads(sheets[0].read_text())
    unattested["attestation"]["human_review"] = False
    bad = tmp_path / "unattested.json"
    bad.write_text(json.dumps(unattested))
    with pytest.raises(BenchmarkRefusal, match="attested"):
        rb.merge_sheets(labels, [bad], tmp_path / "labels")
    merged = rb.merge_sheets(labels, sheets, tmp_path / "labels")
    assert merged != labels and merged.parent != labels.parent
    status = rb.status_report(merged)
    assert status["fully_reviewed"] == 3 and status["ready_to_evaluate"]
    data = json.loads(merged.read_text())
    assert data["provenance"]["label_source"] == "human_review" and data["provenance"]["detector_generated"] is False
    with pytest.raises(BenchmarkRefusal, match="synthetic|identical|Refusing"):
        rb.evaluate_file(merged, baseline=stub({f"w{i}": ([], []) for i in range(3)}))
    again = rb.make_sheet(labels, A, tmp_path / "sheets")
    with pytest.raises(BenchmarkRefusal):
        rb.merge_sheets(merged, [again], tmp_path / "labels")  # sheet was issued for a different labels file


def test_merge_keeps_null_entries_unreviewed_and_subset_extracts_only_complete_windows(tmp_path):
    labels = rb.init_labels(labels_file(tmp_path), tmp_path / "labels")
    sheets = []
    for name in (A, B):
        path = rb.make_sheet(labels, name, tmp_path / "sheets")
        sheet = json.loads(path.read_text())
        sheet["entries"][0]["labels"] = ["Doji"]  # only the first window is reviewed
        sheet["attestation"] = {"human_review": True, "detector_proposals_not_consulted": True}
        path.write_text(json.dumps(sheet))
        sheets.append(path)
    merged = rb.merge_sheets(labels, sheets, tmp_path / "labels")
    status = rb.status_report(merged)
    assert status["fully_reviewed"] == 1 and status["unreviewed"] == 2 and not status["ready_to_evaluate"]
    subset = rb.extract_reviewed_subset(merged, tmp_path / "labels")
    assert len(json.loads(subset.read_text())["samples"]) == 1
    assert rb.list_disagreements(merged) == []


def test_frozen_real_pack_initialises_but_cannot_be_evaluated():
    pack = Path(__file__).resolve().parents[1] / "artifacts/qualification/20261023T155451332803Z/reviews.json"
    if not pack.exists():
        pytest.skip("frozen pack is a local, git-ignored artifact")
    data = json.loads(pack.read_text(encoding="utf-8"))
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        evaluate_benchmark({**data, "provenance": {"label_source": "human_review", "detector_generated": False}})
