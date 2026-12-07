"""AI-assisted pilot tier.

Everything here is a SYNTHETIC TEST FIXTURE. The tests prove structure and refusals: blind sheets, the reviewer id form,
the separation from the human benchmark in both directions, and the banner on every report. They say nothing about any
reviewer or about the rules' accuracy.
"""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from pattern_intelligence import ai_pilot, news_benchmark as nb, review_benchmark as rb
from pattern_intelligence.review_benchmark import PILOT_BANNER, BenchmarkRefusal, is_pilot_reviewer

ROOT = Path(__file__).resolve().parents[1]
AI = "ai:model-20261117"
AI2 = "ai:model-20261117-b"


def candles(seed):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, 40))
    rows = []
    for i, c in enumerate(close):
        o = c + rng.normal(0, .3)
        rows.append({"Date": f"2026-02-{i + 1:02d}T00:00:00+00:00" if i < 28 else f"2026-03-{i - 27:02d}T00:00:00+00:00",
                     "Open": float(o), "High": float(max(o, c) + .5), "Low": float(min(o, c) - .5), "Close": float(c), "Volume": 1000.0})
    return rows


def chart_master(tmp_path, count=4, extras=False):
    samples = []
    for i in range(count):
        sample = {"id": f"w{i}", "symbol": "SECRET.SYMBOL", "interval": "1d", "image": f"SECRET_{i}.png", "candles": candles(i),
                  "reviews": [], "adjudication": None}
        if extras:  # things that must never reach a pilot sheet, even if they sit in the source file
            sample["detector_labels"] = ["Doji"]
            sample["source_cache"] = "SECRET_CACHE.csv"
        samples.append(sample)
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"schema_version": 3, "source": "fixture", "pack_sha256": "f" * 64, "provenance": None,
                                "synthetic_test_fixture": True, "samples": samples}), encoding="utf-8")
    return path


def news_master(tmp_path, count=4):
    items = [{"item_id": f"i{i:03d}", "source_id": "s", "source_name": "Fixture Publisher", "title": f"Synthetic headline {i}",
              "excerpt": f"Synthetic excerpt {i}.", "url": f"https://secret.example/{i}", "published_at_utc": f"2026-11-0{i + 1}T06:00:00+00:00",
              "first_seen_at_utc": f"2026-11-0{i + 1}T09:00:00+00:00", "content_sha256": f"{i:04x}" + "a" * 60,
              "linker_output": ["RELIANCE.NS"], "reviews": [], "adjudication": None} for i in range(count)]
    path = tmp_path / "news_labels.json"
    path.write_text(json.dumps({"schema_version": 1, "kind": "news_label_master", "provenance": None, "synthetic_test_fixture": True,
                                "temporal_cutoff_utc": "2026-11-03T00:00:00+00:00", "items": items}), encoding="utf-8")
    return path


def fill_chart(path, answers, who):
    sheet = json.loads(Path(path).read_text())
    for entry, labels in zip(sheet["entries"], answers):
        entry["labels"] = labels
    sheet["attestation"] = {k: True for k in ai_pilot.ATTESTATION}
    sheet["reviewer"] = who
    Path(path).write_text(json.dumps(sheet))


def fill_news(path, label, who):
    sheet = json.loads(Path(path).read_text())
    for entry in sheet["entries"]:
        entry["label"] = label
    sheet["attestation"] = {k: True for k in ai_pilot.ATTESTATION}
    sheet["reviewer"] = who
    Path(path).write_text(json.dumps(sheet))


# ---------------------------------------------------------------- reviewer id form

@pytest.mark.parametrize("identifier", ["ai:model-20261117", "ai:model-2026-11-17", "ai:model-20261117-b", "ai:model-20261117-run2"])
def test_pilot_accepts_only_ai_model_date_ids(identifier):
    assert is_pilot_reviewer(identifier)


@pytest.mark.parametrize("identifier", ["", None, "ai:model", "ai:model-", "model-20261117", "ai:gpt-20261117", "ai:model-2026111",
                                        "ai:model-20261117-way-too-long-suffix", "AI:model-20261117", "ai:model-20261117 ", "rule_engine",
                                        "Reviewer_A", "ai:model-20261117/../x"])
def test_everything_else_is_not_a_pilot_reviewer(identifier):
    assert not is_pilot_reviewer(identifier)


def test_sheet_export_refuses_human_and_other_ids(tmp_path):
    chart, news = chart_master(tmp_path), news_master(tmp_path)
    for bad in ("Reviewer_A", "rule_engine", "ai:gpt-20261117"):
        with pytest.raises(BenchmarkRefusal, match="ai:model-<date>"):
            ai_pilot.export_chart_sheet(chart, bad, tmp_path / "out")
        with pytest.raises(BenchmarkRefusal, match="ai:model-<date>"):
            ai_pilot.export_news_sheet(news, bad, tmp_path / "out")


# ---------------------------------------------------------------- blind sheets

def test_chart_sheet_carries_only_dates_ohlc_and_timeframe(tmp_path):
    path = ai_pilot.export_chart_sheet(chart_master(tmp_path, extras=True), AI, tmp_path / "out")
    text = path.read_text()
    sheet = json.loads(text)
    assert sheet["banner"] == PILOT_BANNER and sheet["kind"] == ai_pilot.CHART_KIND and sheet["reviewer"] == AI
    for entry in sheet["entries"]:
        assert set(entry) == set(ai_pilot.CHART_ENTRY_FIELDS)
        assert entry["interval"] == "1d" and len(entry["candles"]) == 40
        assert all(set(c) == set(ai_pilot.CANDLE_FIELDS) for c in entry["candles"])
        assert entry["labels"] is None and entry["annotations"] is None
    for secret in ("SECRET.SYMBOL", "SECRET_", "SECRET_CACHE", "detector_labels", "Volume", "Doji"):
        assert secret not in text, f"{secret} leaked into a blind sheet"
    assert all(v is False for v in sheet["attestation"].values())


def test_news_sheet_carries_only_source_time_headline_and_excerpt(tmp_path):
    path = ai_pilot.export_news_sheet(news_master(tmp_path), AI, tmp_path / "out")
    text = path.read_text()
    sheet = json.loads(text)
    assert sheet["banner"] == PILOT_BANNER and sheet["kind"] == ai_pilot.NEWS_KIND
    for entry in sheet["entries"]:
        assert set(entry) == set(ai_pilot.NEWS_ENTRY_FIELDS) and entry["label"] is None
    for secret in ("secret.example", "first_seen", "content_sha256", "linker_output", "RELIANCE.NS\"]"):
        assert secret not in text, f"{secret} leaked into a blind sheet"


def test_assert_blind_rejects_added_fields_labels_and_identifying_names(tmp_path):
    sheet = json.loads(ai_pilot.export_chart_sheet(chart_master(tmp_path), AI, tmp_path / "out").read_text())
    for mutate in (lambda s: s["entries"][0].update({"detector_labels": ["Doji"]}), lambda s: s["entries"][0].update({"symbol": "X"}),
                   lambda s: s["entries"][0].update({"labels": ["Doji"]}), lambda s: s["entries"][0]["candles"][0].update({"Volume": 1}),
                   lambda s: s.update({"extra": 1})):
        broken = json.loads(json.dumps(sheet))
        mutate(broken)
        with pytest.raises(BenchmarkRefusal):
            ai_pilot.assert_blind(broken)
    ai_pilot.assert_blind(sheet)


def test_real_frozen_pack_exports_100_blind_windows_without_the_symbol():
    pack = ROOT / "artifacts/qualification/20261023T155451332803Z/reviews.json"
    if not pack.exists():
        pytest.skip("the frozen pack is a local, git-ignored artifact")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        labels = rb.init_labels(pack, Path(tmp) / "labels")
        text = ai_pilot.export_chart_sheet(labels, AI, Path(tmp) / "sheets").read_text()
        sheet = json.loads(text)
        assert len(sheet["entries"]) == 100
        for name in ("NSEI", "NSEBANK", "RELIANCE", "HDFCBANK", "ICICIBANK", ".png", "market_cache"):
            assert name not in text


# ---------------------------------------------------------------- merge into a separate pilot file

def test_chart_pilot_merge_evaluate_and_stamp(tmp_path):
    master = chart_master(tmp_path)
    sheet = ai_pilot.export_chart_sheet(master, AI, tmp_path / "sheets")
    fill_chart(sheet, [["Doji"], [], ["Hammer"], []], AI)
    merged = ai_pilot.merge_chart_sheets(master, [sheet], tmp_path / "pilot")
    data = json.loads(merged.read_text())
    assert data["pilot"] is True and data["banner"] == PILOT_BANNER
    assert data["provenance"]["label_source"] == "ai_reviewer_pilot" and data["provenance"]["human_validation"] is False
    assert json.loads(master.read_text())["provenance"] is None, "the source file is never edited"
    stub = lambda s: {"labels": ["Doji"] if s["id"] == "w0" else [], "spans": []}
    report = rb.evaluate_file(merged, pilot=True, baseline=stub, allow_test_fixture=True, min_reviewers=1)
    assert report["banner"] == PILOT_BANNER and report["human_benchmark_eligible"] is False
    assert report["independent_human_validation"] is False and report["evidence"] is False
    assert report["status"] == "test_fixture_not_evidence"  # the fixture flag wins; a real pilot reads "ai_reviewer_pilot"
    real = json.loads(merged.read_text())
    real["provenance"]["synthetic_test_fixture"] = False
    real_path = tmp_path / "real_pilot.json"
    real_path.write_text(json.dumps(real))
    report = rb.evaluate_file(real_path, pilot=True, baseline=stub, min_reviewers=1)
    assert report["status"] == "ai_reviewer_pilot" and report["evidence"] is False and report["banner"] == PILOT_BANNER
    assert report["metrics"]["per_pattern"]["Doji"]["tp"] == 1


def test_news_pilot_merge_evaluate_and_stamp(tmp_path):
    master = news_master(tmp_path)
    sheet = ai_pilot.export_news_sheet(master, AI, tmp_path / "sheets")
    fill_news(sheet, {"issuers": [], "sentiment": {}}, AI)
    merged = ai_pilot.merge_news_sheets(master, [sheet], tmp_path / "pilot")
    pipeline = lambda item: {"links": [], "sentiment": {}, "cluster_id": nb.title_cluster(item["title"])}
    data = json.loads(merged.read_text())
    data["provenance"]["synthetic_test_fixture"] = False
    real = tmp_path / "real_news_pilot.json"
    real.write_text(json.dumps(data))
    report = nb.evaluate_file(real, pilot=True, pipeline=pipeline, min_reviewers=1)
    assert report["banner"] == PILOT_BANNER and report["status"] == "ai_reviewer_pilot"
    assert report["evidence"] is False and report["human_benchmark_eligible"] is False and report["fusion_allowed"] is False


def test_merge_refuses_bad_attestation_wrong_file_duplicates_and_non_pilot_sheets(tmp_path):
    master = chart_master(tmp_path)
    sheet = ai_pilot.export_chart_sheet(master, AI, tmp_path / "s1")
    with pytest.raises(BenchmarkRefusal, match="attestation"):
        ai_pilot.merge_chart_sheets(master, [sheet], tmp_path / "p")  # still unattested
    fill_chart(sheet, [[], [], [], []], AI)
    (tmp_path / "other").mkdir()
    other = chart_master(tmp_path / "other", count=5)  # different content, so a different hash
    with pytest.raises(BenchmarkRefusal, match="different labels file"):
        ai_pilot.merge_chart_sheets(other, [sheet], tmp_path / "p")
    twin = tmp_path / "twin.json"
    twin.write_text(sheet.read_text())
    with pytest.raises(BenchmarkRefusal, match="more than one sheet"):
        ai_pilot.merge_chart_sheets(master, [sheet, twin], tmp_path / "p")
    human = json.loads(sheet.read_text())
    human["reviewer"] = "Reviewer_A"
    hp = tmp_path / "human_sheet.json"
    hp.write_text(json.dumps(human))
    with pytest.raises(BenchmarkRefusal, match="ai:model-<date>"):
        ai_pilot.merge_chart_sheets(master, [hp], tmp_path / "p")
    leak = json.loads(sheet.read_text())
    leak["entries"][0]["symbol"] = "RELIANCE.NS"
    lp = tmp_path / "leaky.json"
    lp.write_text(json.dumps(leak))
    with pytest.raises(BenchmarkRefusal, match="whitelist"):
        ai_pilot.merge_chart_sheets(master, [lp], tmp_path / "p")


def test_pilot_merge_refuses_a_source_that_already_holds_human_reviews_or_is_a_pilot_file(tmp_path):
    master = chart_master(tmp_path)
    data = json.loads(master.read_text())
    data["samples"][0]["reviews"] = [{"reviewer": "Reviewer_A", "labels": [], "annotations": None, "trend_context": None}]
    mixed = tmp_path / "mixed.json"
    mixed.write_text(json.dumps(data))
    sheet = ai_pilot.export_chart_sheet(mixed, AI, tmp_path / "s")
    fill_chart(sheet, [[], [], [], []], AI)
    with pytest.raises(BenchmarkRefusal, match="already holds reviews"):
        ai_pilot.merge_chart_sheets(mixed, [sheet], tmp_path / "p")


# ---------------------------------------------------------------- the human benchmark stays closed to the pilot

def make_pilot_files(tmp_path):
    chart, news = chart_master(tmp_path), news_master(tmp_path)
    cs = ai_pilot.export_chart_sheet(chart, AI, tmp_path / "cs")
    fill_chart(cs, [[], [], [], []], AI)
    ns = ai_pilot.export_news_sheet(news, AI, tmp_path / "ns")
    fill_news(ns, {"issuers": [], "sentiment": {}}, AI)
    return ai_pilot.merge_chart_sheets(chart, [cs], tmp_path / "pc"), ai_pilot.merge_news_sheets(news, [ns], tmp_path / "pn")


def test_human_benchmark_refuses_pilot_files_sheets_merges_and_ai_ids(tmp_path):
    pilot_chart, pilot_news = make_pilot_files(tmp_path)
    for fn, args in ((rb.evaluate_file, (pilot_chart,)), (nb.evaluate_file, (pilot_news,))):
        with pytest.raises(BenchmarkRefusal, match="AI-reviewer pilot"):
            fn(*args, allow_test_fixture=True)
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        rb.make_sheet(pilot_chart, "Reviewer_A", tmp_path / "x")
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        nb.make_sheet(pilot_news, "Reviewer_A", tmp_path / "x")
    sheet = ai_pilot.export_chart_sheet(chart_master(tmp_path / "..") if False else pilot_chart, AI, tmp_path / "y") if False else None
    # human merge refuses an AI sheet and refuses to merge into a pilot file
    master = chart_master(tmp_path)
    ai_sheet = ai_pilot.export_chart_sheet(master, AI, tmp_path / "z")
    fill_chart(ai_sheet, [[], [], [], []], AI)
    with pytest.raises(BenchmarkRefusal, match="not a reviewer sheet|automated"):
        rb.merge_sheets(master, [ai_sheet], tmp_path / "h")
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        rb.merge_sheets(pilot_chart, [ai_sheet], tmp_path / "h")
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        nb.merge_sheets(pilot_news, [ai_sheet], tmp_path / "h")


def test_forging_the_human_label_source_does_not_let_ai_ids_into_the_human_benchmark(tmp_path):
    pilot_chart, pilot_news = make_pilot_files(tmp_path)
    for path, human_fn in ((pilot_chart, rb.evaluate_file), (pilot_news, nb.evaluate_file)):
        data = json.loads(path.read_text())
        data["provenance"].update({"label_source": "human_review", "pilot": False})
        data.pop("pilot", None)
        for unit in data.get("samples", []) + data.get("items", []):  # two AI reviewers, so only the id check can stop it
            unit["reviews"].append({**unit["reviews"][0], "reviewer": AI2})
        data["provenance"]["synthetic_test_fixture"] = True
        forged = tmp_path / ("forged_" + path.parent.name + ".json")
        forged.write_text(json.dumps(data))
        with pytest.raises(BenchmarkRefusal, match="AI-reviewer pilot|automated|AI-pilot"):
            human_fn(forged, allow_test_fixture=True)


def test_pilot_evaluation_refuses_human_provenance_human_ids_mixed_reviewers_and_unreviewed(tmp_path):
    pilot_chart, pilot_news = make_pilot_files(tmp_path)
    data = json.loads(pilot_chart.read_text())
    data["provenance"]["label_source"] = "human_review"
    wrong = tmp_path / "wrong_source.json"
    wrong.write_text(json.dumps(data))
    with pytest.raises(BenchmarkRefusal, match="pilot evaluation needs"):
        rb.evaluate_file(wrong, pilot=True, allow_test_fixture=True, baseline=lambda s: {"labels": [], "spans": []})
    mixed = json.loads(pilot_chart.read_text())
    mixed["samples"][0]["reviews"].append({"reviewer": "Reviewer_A", "labels": [], "annotations": None, "trend_context": None})
    mixed_path = tmp_path / "mixed_reviewers.json"
    mixed_path.write_text(json.dumps(mixed))
    with pytest.raises(BenchmarkRefusal, match="ai:model-<date>"):
        rb.evaluate_file(mixed_path, pilot=True, allow_test_fixture=True, baseline=lambda s: {"labels": [], "spans": []})
    blank = json.loads(pilot_chart.read_text())
    blank["samples"][1]["reviews"] = []
    blank_path = tmp_path / "blank.json"
    blank_path.write_text(json.dumps(blank))
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        rb.evaluate_file(blank_path, pilot=True, allow_test_fixture=True, baseline=lambda s: {"labels": [], "spans": []})
    data = json.loads(pilot_news.read_text())
    data["items"][0]["reviews"].append({"reviewer": "Reviewer_A", "label": {"issuers": [], "sentiment": {}}})
    bad_news = tmp_path / "bad_news.json"
    bad_news.write_text(json.dumps(data))
    with pytest.raises(BenchmarkRefusal, match="not acceptable here"):
        nb.evaluate_file(bad_news, pilot=True, allow_test_fixture=True, pipeline=lambda i: {"links": [], "sentiment": {}, "cluster_id": "x"})


def test_pilot_still_refuses_detector_identical_labels(tmp_path):
    master = chart_master(tmp_path, count=24, extras=False)
    sheet = ai_pilot.export_chart_sheet(master, AI, tmp_path / "s")
    answers = [["Doji"] if i % 2 else [] for i in range(24)]
    fill_chart(sheet, answers, AI)
    merged = ai_pilot.merge_chart_sheets(master, [sheet], tmp_path / "p")
    copycat = lambda s: {"labels": ["Doji"] if int(s["id"][1:]) % 2 else [], "spans": []}
    with pytest.raises(BenchmarkRefusal, match="identical to the rule engine"):
        rb.evaluate_file(merged, pilot=True, allow_test_fixture=True, baseline=copycat, min_reviewers=1)


# ---------------------------------------------------------------- command line

def load_cli(name):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name[:-3] + "_pilot_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_pilot_flow_writes_to_pilot_directories_and_prints_the_banner(tmp_path, monkeypatch, capsys):
    chart_cli, news_cli = load_cli("recognition_benchmark.py"), load_cli("news_benchmark.py")
    for cli in (chart_cli, news_cli):
        monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    master = chart_master(tmp_path)
    assert chart_cli.main(["pilot-sheet", "--labels", str(master), "--reviewer", AI]) == 0
    out = capsys.readouterr().out
    assert PILOT_BANNER in out and "pilot_benchmark" in out and (tmp_path / "artifacts" / "pilot_benchmark" / "sheets").is_dir()
    assert not (tmp_path / "artifacts" / "recognition_benchmark").exists(), "pilot output stays out of the human directories"
    assert chart_cli.main(["pilot-sheet", "--labels", str(master), "--reviewer", "Reviewer_A"]) == 2
    assert chart_cli.main(["evaluate", "--labels", str(master)]) == 2
    nm = news_master(tmp_path)
    assert news_cli.main(["pilot-sheet", "--labels", str(nm), "--reviewer", AI]) == 0
    assert news_cli.main(["pilot-evaluate", "--labels", str(nm)]) == 2  # unreviewed, refused


# ---------------------------------------------------------------- vocabulary split (SYNTHETIC rows; proves arithmetic and refusals only)

def split_report():
    rows = [
        {"id": "a", "truth": ["Doji"], "baseline": ["Doji", "Long Line Candle"]},          # hit + an engine-only class
        {"id": "b", "truth": ["Hammer"], "baseline": []},                                   # a miss
        {"id": "c", "truth": [], "baseline": ["Doji"]},                                     # vocabulary false alarm
        {"id": "d", "truth": [], "baseline": ["High-Wave Candle", "Belt-hold"]},            # engine-only only: not a false alarm
        {"id": "e", "truth": [], "baseline": []},
    ]
    return {"banner": PILOT_BANNER, "rows": rows,
            "localization": {"per_pattern": {"Doji": {"expected": 1, "matched": 1}, "Belt-hold": {"expected": 0, "matched": 0}}}}


def test_vocabulary_split_keeps_engine_only_classes_out_of_the_false_alarms():
    out = ai_pilot.vocabulary_split(split_report())
    assert len(ai_pilot.REVIEWER_CHART_VOCABULARY) == 19
    vocab = out["in_vocabulary"]
    assert (vocab["true_positives"], vocab["false_positives"], vocab["misses"]) == (1, 1, 1)
    assert vocab["per_pattern"]["Doji"] == {"tp": 1, "fp": 1, "fn": 0, "support": 1, "precision": 0.5, "recall": 1.0, "low_support": True}
    assert vocab["per_pattern"]["Hammer"]["recall"] == 0.0 and vocab["per_pattern"]["Hammer"]["precision"] is None
    assert vocab["reviewed_none_windows"] == 3 and vocab["reviewed_none_windows_with_vocabulary_false_alarm"] == 1
    assert vocab["vocabulary_false_alarm_rate_on_reviewed_none"] == pytest.approx(1 / 3)
    assert set(vocab["localization_per_pattern"]) == {"Doji"}, "engine-only classes are not in the vocabulary localization"
    engine = out["engine_only_not_in_reviewer_vocabulary"]
    assert engine["detections_by_class"] == {"Belt-hold": 1, "High-Wave Candle": 1, "Long Line Candle": 1}
    assert engine["windows_with_any"] == 2 and engine["reviewed_none_windows_flagged_only_by_engine_only_classes"] == 1
    assert out["banner"] == PILOT_BANNER


def test_vocabulary_and_index_splits_refuse_a_report_without_the_pilot_banner():
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        ai_pilot.vocabulary_split({"banner": "Human benchmark", "rows": []})
    with pytest.raises(BenchmarkRefusal, match="pilot"):
        ai_pilot.index_link_split({"banner": "Human benchmark", "all": {"linking": {}}})


def test_index_link_split_separates_index_links_from_company_false_links():
    report = {"banner": PILOT_BANNER, "all": {"linking": {"false_links": [
        {"item_id": "1", "symbol": "^NSEI", "title": "Nifty wrap"}, {"item_id": "2", "symbol": "^NSEBANK", "title": "Bank Nifty"},
        {"item_id": "3", "symbol": "SBIN.NS", "title": "SBI"}], "missed_links": [{"item_id": "4", "symbol": "TCS.NS"}]}}}
    out = ai_pilot.index_link_split(report)
    assert (out["false_links_total"], out["index_links_not_labelled_by_reviewer"], out["company_false_links"]) == (3, 2, 1)
    assert [f["symbol"] for f in out["company_false_link_items"]] == ["SBIN.NS"] and out["missed_links"][0]["symbol"] == "TCS.NS"
