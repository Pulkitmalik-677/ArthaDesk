"""Tests for the news benchmark.

All headlines, reviewers, labels and timestamps here are SYNTHETIC TEST FIXTURES written to
exercise code paths. They are not real news and not evidence about the linker, the sentiment
model or any reviewer. The dataset-split metrics are deliberately not used anywhere.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from pattern_intelligence import news_benchmark as nb
from pattern_intelligence.news.entities import link_entities
from pattern_intelligence.review_benchmark import BenchmarkRefusal

A, B = "Reviewer_A", "Reviewer_B"
T0 = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)


def label(issuers=(), sentiment=None, lookalikes=()):
    return {"issuers": [{"symbol": s, "role": r} for s, r in issuers], "sentiment": sentiment or {},
            "alias_lookalikes": [{"symbol": s, "text": t} for s, t in lookalikes]}


def item(n, title, labels, *, source="Business Standard · Markets", day=0, excerpt=""):
    published = T0 + timedelta(days=day, minutes=n)
    return {"item_id": f"i{n:03d}", "source_id": "s", "source_name": source, "title": title, "excerpt": excerpt,
            "published_at_utc": published.isoformat(), "first_seen_at_utc": (published + timedelta(minutes=5)).isoformat(),
            "content_sha256": f"{n:064x}", "url": f"https://example.invalid/{n}",
            "reviews": [{"reviewer": A, "label": labels}, {"reviewer": B, "label": labels}], "adjudication": None}


def master(items, **prov):
    provenance = {"label_source": "human_review", "system_generated": False, "synthetic_test_fixture": True,
                  "reviewers": [{"id": A}, {"id": B}]}
    provenance.update(prov)
    return {"schema_version": 1, "kind": "news_label_master", "temporal_cutoff_utc": (T0 + timedelta(days=1)).isoformat(),
            "provenance": provenance, "items": items}


def stub(table):
    """Scripted pipeline output per item id: (links, {symbol: label}). A test fixture, not the real pipeline."""
    def run(it):
        links, sentiment = table[it["item_id"]]
        return {"links": [{"symbol": s, "mention": s, "start": 0, "end": 1} for s in links],
                "sentiment": {s: {"label": v, "score": 0.0} for s, v in sentiment.items()},
                "cluster_id": nb.title_cluster(it["title"])}
    return run


def evaluate(items, table, **kw):
    options = {"pipeline": stub(table), "allow_test_fixture": True}
    options.update(kw)
    return nb.evaluate_master(master(items), **options)


R, T = "RELIANCE.NS", "TCS.NS"
tgt = lambda s: (s, "target")
mention = lambda s: (s, "mention_only")


# ---------------------------------------------------------------- refusals

def test_refuses_unreviewed_single_reviewer_automated_and_fixture():
    good = item(1, "Reliance Industries posts profit", label([tgt(R)], {R: "positive"}))
    blank = {**item(2, "x", label()), "reviews": []}
    with pytest.raises(BenchmarkRefusal, match="unreviewed"):
        evaluate([good, blank], {"i001": ([R], {R: "positive"}), "i002": ([], {})})
    single = {**good, "reviews": good["reviews"][:1]}
    with pytest.raises(BenchmarkRefusal, match="distinct reviewers"):
        evaluate([single], {"i001": ([R], {R: "positive"})})
    robot = {**good, "reviews": [{"reviewer": "eafhat_model", "label": good["reviews"][0]["label"]}, good["reviews"][1]]}
    with pytest.raises(BenchmarkRefusal, match="automated"):
        evaluate([robot], {"i001": ([R], {R: "positive"})})
    with pytest.raises(BenchmarkRefusal, match="synthetic test fixture"):
        nb.evaluate_master(master([good]), pipeline=stub({"i001": ([R], {R: "positive"})}))
    for bad in ({"label_source": "linker"}, {"system_generated": True}, {"system_generated": None}):
        with pytest.raises(BenchmarkRefusal, match="system_generated|human_review"):
            nb.evaluate_master(master([good], **bad), pipeline=stub({"i001": ([R], {R: "positive"})}), allow_test_fixture=True)
    no_provenance = master([good])
    no_provenance["provenance"] = None
    with pytest.raises(BenchmarkRefusal, match="no provenance"):
        nb.evaluate_master(no_provenance, allow_test_fixture=True)


def test_malformed_labels_are_refused():
    bad_cases = [
        (label([("NOTASYMBOL.NS", "target")], {"NOTASYMBOL.NS": "positive"}), "not a supported symbol"),
        (label([tgt(R)], {}), "sentiment must be given"),
        (label([tgt(R)], {R: "bullish"}), "sentiment must be one of"),
        (label([mention(R)], {R: "positive"}), "sentiment must be given"),
        (label([(R, "bystander")], {}), "role"),
    ]
    for lab, message in bad_cases:
        with pytest.raises(BenchmarkRefusal, match=message):
            evaluate([item(1, "t", lab)], {"i001": ([], {})})


def test_disputes_need_a_written_adjudication_or_explicit_exclusion():
    base = item(1, "Reliance Industries posts profit", label([tgt(R)], {R: "positive"}))
    split = {**base, "reviews": [{"reviewer": A, "label": label([tgt(R)], {R: "positive"})},
                                 {"reviewer": B, "label": label([tgt(R)], {R: "negative"})}]}
    ok = item(2, "No company here", label())
    table = {"i001": ([R], {R: "positive"}), "i002": ([], {})}
    with pytest.raises(BenchmarkRefusal, match="unresolved disagreements"):
        evaluate([split, ok], table)
    assert evaluate([split, ok], table, exclude_disputed=True)["items_disputed_excluded"] == ["i001"]
    adjudicated = {**split, "adjudication": {**label([tgt(R)], {R: "negative"}), "adjudicator": "Reviewer_C", "rationale": "Loss reported."}}
    assert evaluate([adjudicated, ok], table)["all"]["sentiment"]["decisive_gold_pairs"] == 1
    for broken in ({"rationale": ""}, {"adjudicator": "auto_labeler"}):
        with pytest.raises(BenchmarkRefusal, match="adjudication"):
            evaluate([{**adjudicated, "adjudication": {**adjudicated["adjudication"], **broken}}, ok], table)


def test_refuses_labels_identical_to_pipeline_on_every_item():
    items, table = [], {}
    for n in range(20):
        issuers = [tgt(R)] if n % 2 else []
        items.append(item(n, f"Story {n}", label(issuers, {R: "positive"} if n % 2 else {})))
        table[f"i{n:03d}"] = ([R] if n % 2 else [], {R: "positive"} if n % 2 else {})
    with pytest.raises(BenchmarkRefusal, match="system-generated"):
        evaluate(items, table)


# ---------------------------------------------------------------- linking

def test_linking_precision_recall_false_links_and_missed_links():
    items = [item(1, "a", label([tgt(R)], {R: "positive"})), item(2, "b", label([tgt(T)], {T: "negative"})),
             item(3, "c", label()), item(4, "d", label([("UNSUPPORTED:Acme Ltd", "target")], {"UNSUPPORTED:Acme Ltd": "neutral"}))]
    table = {"i001": ([R], {R: "positive"}),      # correct
             "i002": ([], {}),                    # missed TCS
             "i003": ([R], {R: "positive"}),      # false link on a no-issuer item
             "i004": ([T], {T: "positive"})}      # false link on an unseen company
    result = evaluate(items, table)["all"]["linking"]
    assert (result["tp"], result["fp"], result["fn"]) == (1, 2, 1)
    assert result["precision"] == pytest.approx(1 / 3) and result["recall"] == .5
    assert result["items_without_supported_issuer"] == 2 and result["false_link_rate_on_items_without_supported_issuer"] == 1.0
    assert result["unseen_company_items"] == 1
    assert {f["item_id"] for f in result["false_links"]} == {"i003", "i004"}
    assert [m["item_id"] for m in result["missed_links"]] == ["i002"]


def test_common_noun_reliance_is_scored_against_the_real_linker():
    title = "Heavy reliance on imports hurts margins at paint makers"
    items = [item(1, title, label([], lookalikes=[(R, "reliance on imports")])),
             item(2, "Reliance Industries and RIL shares rise", label([tgt(R)], {R: "positive"}))]
    real = {i["item_id"]: ([e["symbol"] for e in link_entities(i["title"])], {}) for i in items}
    real["i002"] = (real["i002"][0], {R: "positive"})
    result = evaluate(items, real)["all"]["linking"]
    assert result["common_noun_lookalike_items"] == 1 and result["common_noun_false_links"] == 0
    assert result["fp"] == 0 and result["tp"] == 1  # the genuine Reliance Industries mention is still linked
    naive = {"i001": ([R], {}), "i002": ([R], {R: "positive"})}  # a linker that matched the bare word
    assert evaluate(items, naive)["all"]["linking"]["common_noun_false_link_rate"] == 1.0


# ---------------------------------------------------------------- sentiment and abstention

def sentiment_fixture():
    spec = [("positive", "positive"), ("positive", "negative"), ("negative", "negative"), ("negative", "uncertain"),
            ("neutral", "neutral"), ("neutral", "positive"), ("uncertain", "uncertain"), ("uncertain", "positive")]
    items, table = [], {}
    for n, (gold, system) in enumerate(spec):
        items.append(item(n, f"Reliance Industries story {n}", label([tgt(R)], {R: gold})))
        table[f"i{n:03d}"] = ([R], {R: system})
    items.append(item(20, "Stocks to watch: Reliance, TCS", label([mention(R)])))
    table["i020"] = ([R], {R: "uncertain"})          # correctly abstained mention-only
    items.append(item(21, "Market wrap mentions TCS", label([mention(T)])))
    table["i021"] = ([T], {T: "positive"})           # voted on a mention-only item
    return items, table


def test_sentiment_accuracy_coverage_and_abstention_by_hand():
    items, table = sentiment_fixture()
    s = evaluate(items, table)["all"]["sentiment"]
    # decisive gold (non-uncertain): 6; answered by system with a decisive label: 5 (one abstention)
    assert s["decisive_gold_pairs"] == 6 and s["coverage_decisive"] == pytest.approx(5 / 6)
    # correct among answered: positive->positive, negative->negative, neutral->neutral = 3 of 5
    assert s["accuracy_when_answered"] == pytest.approx(3 / 5) and s["accuracy_abstain_counts_wrong"] == pytest.approx(3 / 6)
    assert s["abstention"]["system_abstained_on_decisive"] == 1
    assert s["abstention"]["gold_uncertain_pairs"] == 2 and s["abstention"]["system_abstained_on_gold_uncertain"] == 1
    assert s["abstention"]["mention_only_pairs"] == 2 and s["abstention"]["mention_only_abstained"] == 1
    pos = s["per_class"]["positive"]  # tp 1; fp: neutral->positive (1); fn: positive->negative (1)
    assert (pos["tp"], pos["fp"], pos["fn"]) == (1, 1, 1)
    neg = s["per_class"]["negative"]  # tp 1; fp 1 (positive gold -> negative); fn 1 (abstained)
    assert (neg["tp"], neg["fp"], neg["fn"]) == (1, 1, 1)
    assert s["confusion_gold_by_system"]["positive"]["negative"] == 1
    assert all(v["low_support"] for v in s["per_class"].values())


def test_unavailable_model_is_reported_not_scored_as_wrong():
    items = [item(n, f"Reliance Industries story {n}", label([tgt(R)], {R: "positive"})) for n in range(3)]
    table = {f"i{n:03d}": ([R], {R: "unavailable"}) for n in range(3)}
    s = evaluate(items, table)["all"]["sentiment"]
    assert s["status"] == "not_evaluated_model_unavailable"


def test_unlinked_issuer_counts_as_linking_miss_only():
    items = [item(1, "x", label([tgt(R)], {R: "positive"}))]
    result = evaluate(items, {"i001": ([], {})})["all"]
    assert result["linking"]["fn"] == 1 and result["sentiment"]["target_pairs"] == 0


# ---------------------------------------------------------------- time, unseen issuers, duplicates, concentration

def test_temporal_and_unseen_issuer_partitions():
    items = [item(1, "r1", label([tgt(R)], {R: "positive"}), day=0), item(2, "r2", label([tgt(R)], {R: "positive"}), day=2),
             item(3, "t1", label([tgt(T)], {T: "negative"}), day=2), item(4, "n1", label(), day=2)]
    table = {i["item_id"]: ([], {}) for i in items}
    out = evaluate(items, table)["temporal"]
    assert out["development_at_or_before_cutoff"]["items"] == 1 and out["later_after_cutoff"]["items"] == 3
    unseen = out["later_with_issuers_unseen_in_development"]
    assert unseen["items"] == 1  # only the TCS story: Reliance appeared in development, no-issuer items are excluded
    assert "tune" in out["note"].lower()


def test_duplicate_groups_expose_semantic_duplicates_the_exact_title_key_misses():
    items = [item(1, "Reliance Industries Q2 profit rises 5%", label([tgt(R)], {R: "positive"})),
             item(2, "Reliance Industries Q2 profit rises 5%", label([tgt(R)], {R: "positive"})),       # identical copy
             item(3, "RIL net profit up five per cent in second quarter", label([tgt(R)], {R: "positive"}))]  # rewrite
    table = {i["item_id"]: ([R], {R: "positive"}) for i in items}
    data = master(items)
    data["duplicate_groups"] = [{"group_id": "g1", "item_ids": ["i001", "i002", "i003"], "annotator": A}]
    out = nb.evaluate_master(data, pipeline=stub(table), allow_test_fixture=True)["duplicates"]
    assert out["human_duplicate_pairs"] == 3 and out["pipeline_duplicate_pairs"] == 1
    assert out["recall"] == pytest.approx(1 / 3) and out["precision"] == 1.0
    assert out["extra_votes_from_unmerged_duplicates"] == 1  # two clusters vote for one event


def test_source_concentration_hhi_by_hand():
    items = [item(n, f"Reliance Industries story {n}", label([tgt(R)], {R: "positive"}), source=src)
             for n, src in enumerate(["BS · Markets"] * 3 + ["Mint · Markets"])]
    table = {i["item_id"]: ([R], {R: "positive"}) for i in items}
    c = evaluate(items, table)["source_concentration"]
    assert c["publishers"] == 2 and c["top_publisher_share"] == .75
    assert c["hhi"] == pytest.approx(.75 ** 2 + .25 ** 2) and c["effective_publishers"] == pytest.approx(1 / (.625))
    assert c["issuers_with_top_publisher_share_at_least_75pct"] == [R]


def test_report_never_claims_live_accuracy_or_reuses_dataset_split_metrics():
    items = [item(1, "a", label([tgt(R)], {R: "positive"})), item(2, "b", label())]
    report = evaluate(items, {"i001": ([R], {R: "positive"}), "i002": ([], {})})
    assert report["status"] == "test_fixture_not_evidence" and report["evidence"] is False
    assert report["claims"]["live_accuracy_claimed"] is False and report["claims"]["dataset_split_metrics_used"] is False
    assert "not live accuracy" in report["claims"]["dataset_split_note"] and report["fusion_allowed"] is False
    assert "labels_sha256" in report["provenance"]["inputs"] and report["provenance"]["protocol_version"] == nb.PROTOCOL_VERSION


# ---------------------------------------------------------------- fusion at signal time

def story(n, published_offset_h, seen_offset_h, symbol=R):
    published = T0 + timedelta(hours=published_offset_h)
    return {"symbol": symbol, "title": f"s{n}", "published_at_utc": published.isoformat(),
            "first_seen_at_utc": (T0 + timedelta(hours=seen_offset_h)).isoformat()}


def test_fusion_inputs_use_only_news_available_at_signal_time():
    signal_time = T0 + timedelta(hours=12)
    stories = [story(1, 6, 6.5),        # available, 6h old
               story(2, 8, 20),         # published before the signal but first seen after it: not available
               story(3, 13, 13),        # published after the signal
               story(4, 2, 2.1, T)]     # other symbol
    rows = nb.fusion_inputs([{"signal_id": "s", "symbol": R, "signal_time_utc": signal_time.isoformat()}], stories)
    assert [i["title"] for i in rows[0]["items"]] == ["s1"] and rows[0]["window_hours"] == 24
    assert all(nb.availability(i) <= signal_time for i in rows[0]["items"])


def test_live_blog_headline_changed_after_publication_is_not_used_early():
    # Published 02:26, but the content we hold was first seen at 12:20: it was not usable at 08:00.
    early = {"symbol": R, "title": "close summary", "published_at_utc": (T0 - timedelta(hours=3, minutes=34)).isoformat(),
             "first_seen_at_utc": (T0 + timedelta(hours=6, minutes=20)).isoformat()}
    rows = nb.fusion_inputs([{"signal_id": "s", "symbol": R, "signal_time_utc": (T0 + timedelta(hours=2)).isoformat()}], [early])
    assert rows[0]["items"] == [] and rows[0]["window_hours"] is None


def test_window_expands_only_when_empty_and_stops_at_first_non_empty():
    signal_time = T0 + timedelta(hours=100)
    rows = nb.fusion_inputs([{"signal_id": "s", "symbol": R, "signal_time_utc": signal_time.isoformat()}],
                            [story(1, 10, 10), story(2, 90, 90)])  # 90h old and 10h... relative to 100h: 10h-offset is 90h old, 90 is 10h old
    assert rows[0]["window_hours"] == 24 and [i["title"] for i in rows[0]["items"]] == ["s2"]
    older = nb.fusion_inputs([{"signal_id": "s", "symbol": R, "signal_time_utc": signal_time.isoformat()}], [story(1, 10, 10)])
    assert older[0]["window_hours"] == 168 and len(older[0]["items"]) == 1


def test_leak_guard_raises_when_future_news_is_joined():
    cutoff = T0 + timedelta(hours=1)
    leaked = [{"signal_id": "s", "cutoff_utc": cutoff.isoformat(), "items": [story(1, 0, 5)]}]
    with pytest.raises(BenchmarkRefusal, match="Leak"):
        nb.assert_no_future_news(leaked)
    with pytest.raises(BenchmarkRefusal, match="timezone"):
        nb.availability({"published_at_utc": "2026-11-01T00:00:00", "first_seen_at_utc": "2026-11-01T00:00:00+00:00"})


def test_fusion_comparison_needs_all_arms_and_is_never_deployable():
    y = [1, 0, 1, 0]
    result = nb.compare_fusion_arms(y, technical=[.6, .4, .6, .4], news=[.5, .5, .5, .5], fused=[.7, .3, .7, .3])
    assert result["brier"]["fused"] == pytest.approx(.09) and result["brier"]["technical_only"] == pytest.approx(.16)
    assert result["fused_beats_both_single_source_baselines"] is True
    assert result["deployment_allowed"] is False and result["evidence_class"] == "development_diagnostic"
    with pytest.raises(BenchmarkRefusal, match="missing or misaligned"):
        nb.compare_fusion_arms(y, technical=[.6, .4, .6, .4], news=None, fused=[.7, .3, .7, .3])
    with pytest.raises(BenchmarkRefusal, match="invalid probabilities"):
        nb.compare_fusion_arms(y, [.6, .4, .6, .4], [.5, .5, .5, 1.5], [.7, .3, .7, .3])


# ---------------------------------------------------------------- workflow

def articles(n=30):
    return [{"title": f"Synthetic headline {i}", "feed_excerpt": "x", "url": f"https://example.invalid/{i}",
             "published_at_utc": (T0 + timedelta(hours=i)).isoformat(), "first_seen_at_utc": (T0 + timedelta(hours=i, minutes=3)).isoformat(),
             "content_sha256": f"{i:04x}" + "a" * 60, "source_id": ["a", "b", "c"][i % 3], "source_name": f"Pub {i % 3} · Markets"}
            for i in range(n)]


def test_template_sampling_is_deterministic_stratified_and_blind_to_the_linker(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("sampling must not consult the linker")
    monkeypatch.setattr(nb, "link_entities", boom)
    one = nb.build_master(articles(), count=9, seed=1)
    two = nb.build_master(articles(), count=9, seed=1)
    assert [i["item_id"] for i in one["items"]] == [i["item_id"] for i in two["items"]]
    assert one["selection"]["by_source"] == {"a": 3, "b": 3, "c": 3}
    assert all(i["reviews"] == [] for i in one["items"]) and one["provenance"] is None
    with pytest.raises(BenchmarkRefusal, match="Need at least"):
        nb.build_master(articles(5), count=9, seed=1)


def test_end_to_end_template_sheet_merge_status_evaluate(tmp_path):
    base = nb.build_master(articles(12), count=6, seed=3)
    base["synthetic_test_fixture"] = True
    path = nb.write_master(base, tmp_path / "labels")
    with pytest.raises(BenchmarkRefusal, match="automated"):
        nb.make_sheet(path, "gpt_reviewer", tmp_path / "sheets")
    sheets = []
    for who in (A, B):
        sheet_path = nb.make_sheet(path, who, tmp_path / "sheets")
        sheet = json.loads(sheet_path.read_text())
        assert all(i["label"] is None for i in sheet["items"]) and "reviews" not in json.dumps(sheet)
        for entry in sheet["items"]:
            entry["label"] = label()  # every item: reviewed, no supported issuer
        sheet["attestation"] = {"human_review": True, "system_output_not_consulted": True}
        sheet_path.write_text(json.dumps(sheet))
        sheets.append(sheet_path)
    unattested = json.loads(sheets[0].read_text())
    unattested["attestation"]["human_review"] = False
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(unattested))
    with pytest.raises(BenchmarkRefusal, match="attested"):
        nb.merge_sheets(path, [bad], tmp_path / "labels")
    merged = nb.merge_sheets(path, sheets, tmp_path / "labels")
    status = nb.status_report(json.loads(merged.read_text()))
    assert status["fully_reviewed"] == 6 and status["ready_to_evaluate"]
    with pytest.raises(BenchmarkRefusal, match="synthetic test fixture"):
        nb.evaluate_file(merged, pipeline=stub({i["item_id"]: ([], {}) for i in base["items"]}))
    report = nb.evaluate_file(merged, pipeline=stub({i["item_id"]: ([], {}) for i in base["items"]}), allow_test_fixture=True)
    assert report["items_scored"] == 6 and report["all"]["linking"]["false_link_rate_on_items_without_supported_issuer"] == 0.0
    assert report["reviewer_agreement"]["issuer_set_agreement"] == 1.0


def test_load_articles_readonly_returns_latest_version_and_does_not_modify_store(tmp_path):
    from pattern_intelligence.news.store import NewsStore

    class Source:
        id, name, kind, access = "s", "Source · Feed", "publisher_feed", "personal_reader_only"
    store = NewsStore(tmp_path / "n.sqlite3")
    first = {"title": "old", "url": "https://example.invalid/1", "published_at_utc": T0.isoformat()}
    store.save(Source, [first], now=T0 + timedelta(hours=1))
    store.save(Source, [{**first, "title": "new"}], now=T0 + timedelta(hours=2))
    before = (tmp_path / "n.sqlite3").read_bytes()
    loaded = nb.load_articles_readonly(tmp_path / "n.sqlite3")
    assert [a["title"] for a in loaded] == ["new"]
    assert (tmp_path / "n.sqlite3").read_bytes() == before
