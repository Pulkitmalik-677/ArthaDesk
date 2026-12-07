"""EAF-HAT serving logic with a tiny fake scorer, plus one integration test on the real checkpoint.

The fake scorer is not a model and says nothing about accuracy. The integration test is skipped, with a reason, when the
local checkpoint is absent (it is never committed).
"""
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from eafhat_fakes import FakeScorer, engine as fake_engine, scored
from pattern_intelligence.news import sentiment as sentiment_module
from pattern_intelligence.news.eafhat_model import EAF_PARAMS, build_eaf_text
from pattern_intelligence.news.eafhat_taxonomy import ASPECT_CONFIG, infer_aspect
from pattern_intelligence.news.sentiment import ScoreCache, SentimentEngine
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sources import Source
from pattern_intelligence.news.store import NewsStore

ROOT = Path(__file__).resolve().parents[1]


# --- input format ---------------------------------------------------------------------------------
def test_input_string_matches_the_research_format():
    assert build_eaf_text("Infosys", "Results", "Infosys profit grows", "", "revenue profit") == \
        "Infosys [SEP] Results [revenue profit] [SEP] Infosys profit grows"
    assert build_eaf_text("Infosys", "General", "Infosys news", "bullish | bearish", "") == \
        "Infosys [SENT:bullish | bearish] [SEP] General [SEP] Infosys news"


def test_research_parameters_are_unchanged():
    assert EAF_PARAMS["dropout"] == .20 and EAF_PARAMS["mha_heads"] == 12 and EAF_PARAMS["fusion_hidden"] == 1024
    assert EAF_PARAMS["lr_heads"] == 8e-5 and EAF_PARAMS["swa_start_epoch"] == 8 and EAF_PARAMS["grad_accum_steps"] == 4


def test_aspect_taxonomy_is_the_research_table_and_defaults_to_general():
    digest = hashlib.sha256(json.dumps(ASPECT_CONFIG, sort_keys=False).encode()).hexdigest()
    assert digest == "2ea2046d1f27d757c2f135b34a89fb2365c69f937e8d3cdb744ea103246b6a17" and len(ASPECT_CONFIG) == 16
    assert infer_aspect("Infosys profit grows") == "Results"
    assert infer_aspect("Nifty falls as rbi holds rates") == "Macro"
    assert infer_aspect("Market update") == "General"


def test_serve_time_row_uses_company_name_taxonomy_aspect_and_the_headline(tmp_path):
    engine, scorer = fake_engine(tmp_path)
    scored(engine, "Reliance profit rises", "Reliance", (0, 8), name="Reliance Industries")
    assert scorer.calls[0] == [("Reliance Industries", "Results", "Reliance profit rises")]


# --- cache ----------------------------------------------------------------------------------------
def test_scores_are_cached_once_and_survive_a_new_engine(tmp_path):
    engine, scorer = fake_engine(tmp_path)
    scored(engine, "Infosys profit grows", "Infosys", name="Infosys")
    scored(engine, "Infosys profit grows", "Infosys", name="Infosys")
    assert sum(len(c) for c in scorer.calls) == 1 and engine.cache.count() == 1
    again = SentimentEngine(cache_db=tmp_path / "scores.sqlite3", scorer=FakeScorer())
    assert again.analyse("Infosys profit grows", "Infosys", entity_name="Infosys")["label"] == "positive"
    assert again._scorer.calls == []


def test_cache_never_overwrites_and_keys_include_the_model_hash(tmp_path):
    cache = ScoreCache(tmp_path / "c.sqlite3")
    key = ("m1", "Infosys", "Results", "t")
    cache.put_many([(key, (.1, .2, .7))])
    cache.put_many([(key, (.9, .05, .05))])
    assert cache.get(key) == (.1, .2, .7) and cache.count() == 1
    cache.put_many([(("m2", "Infosys", "Results", "t"), (.9, .05, .05))])
    assert cache.count() == 2 and cache.count("m2") == 1


def test_batches_are_used_for_many_stories(tmp_path):
    engine, scorer = fake_engine(tmp_path)
    jobs = [(f"Infosys profit grows {i}", "Infosys", None, "Infosys") for i in range(70)]
    assert engine.prime(jobs, wait_seconds=10) == 0
    assert max(len(c) for c in scorer.calls) <= 32 and sum(len(c) for c in scorer.calls) == 70


# --- no-label rule --------------------------------------------------------------------------------
@pytest.mark.parametrize("probs,label,score", [((.1, .1, .8), "positive", .7), ((.8, .1, .1), "negative", -.7),
                                               ((.4, .35, .25), "uncertain", -.15), ((.45, .1, .45), "uncertain", 0.0)])
def test_tone_is_positive_minus_negative_and_low_scores_get_no_label(tmp_path, probs, label, score):
    engine, _ = fake_engine(tmp_path, probs=lambda *row: probs)
    result = scored(engine, "Infosys profit grows", "Infosys", name="Infosys")
    assert result["label"] == label and result["score"] == pytest.approx(score)


# --- states: loading, missing files, no fallback ----------------------------------------------------
def test_loading_state_shows_no_sentiment(tmp_path):
    encoder = tmp_path / "enc"; encoder.mkdir()
    (encoder / "spm.model").write_bytes(b"x"); (encoder / "config.json").write_text("{}")
    checkpoint = tmp_path / "w.pt"; checkpoint.write_bytes(b"x")
    engine = SentimentEngine(cache_db=tmp_path / "s.sqlite3", checkpoint=checkpoint, encoder_dir=encoder)
    assert engine.state == "loading" and "EAF-HAT is loading" in engine.status()["note"]
    result = engine.analyse("Infosys profit grows", "Infosys")
    assert result["label"] == "unavailable" and result["score"] is None and result["scoring_state"] == "loading"
    if engine._thread is not None:  # analyse() started the background loader on these dummy files; let it finish
        engine._thread.join(120)


def test_missing_files_never_fall_back_to_another_model(tmp_path):
    engine = SentimentEngine(cache_db=tmp_path / "s.sqlite3", checkpoint=tmp_path / "x.pt", encoder_dir=tmp_path / "x")
    assert engine.state == "not_available" and engine.status()["trained_model_available"] is False
    assert engine.analyse("Infosys profit grows", "Infosys")["label"] == "unavailable"
    assert engine.enqueue([("Infosys profit grows", "Infosys", None, "Infosys")]) == 0
    source = Path(sentiment_module.__file__).read_text(encoding="utf-8")
    assert "joblib" not in source and "sklearn" not in source, "the serving module must not load another classifier"


def test_unvalidated_span_gives_no_sentiment(tmp_path):
    engine, _ = fake_engine(tmp_path)
    assert engine.analyse("Infosys profit grows", "Infosys", span=(0, 3), entity_name="Infosys")["label"] == "unavailable"


# --- service integration with the fake ------------------------------------------------------------
SOURCE = Source("fixture", "Fixture", "https://news.example.org/rss", ("news.example.org",))


def story(title="Infosys profit grows", url="https://news.example.org/a"):
    return {"title": title, "url": url, "timestamp_kind": "publisher_reported",
            "published_at_utc": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), "publisher_attribution": None}


def service_with(tmp_path, sha="ab" * 32):
    store = NewsStore(tmp_path / "news.sqlite3")
    engine = SentimentEngine(cache_db=store.path, scorer=FakeScorer(sha=sha))
    return NewsService(store, engine, lambda *a: ([], {"http_status": 200}), network_enabled=False)


def test_brief_scores_through_the_engine_and_the_checkpoint_hash_is_in_the_ids(tmp_path):
    first, second = service_with(tmp_path / "a"), service_with(tmp_path / "b", sha="cd" * 32)
    for service in (first, second):
        service.store.save(SOURCE, [story()])
    brief = first.brief("INFY.NS", refresh=False)
    value = brief["articles"][0]["entities"][0]
    assert value["sentiment"]["method"] == "eaf_hat" and value["sentiment"]["model_entity"] == "Infosys"
    assert value["point_in_time_evidence"]["model_version"] == first.sentiment.inference_version()
    assert brief["model"]["model_version"] == "sha256:" + "ab" * 32
    assert first.brief("INFY.NS", refresh=False)["brief_id"] == brief["brief_id"]
    assert second.brief("INFY.NS", refresh=False)["brief_id"] != brief["brief_id"]
    assert first.stock_brief("INFY.NS", refresh=False)["brief_id"] != second.stock_brief("INFY.NS", refresh=False)["brief_id"]


def test_missing_model_gives_a_brief_without_any_sentiment_vote(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    engine = SentimentEngine(cache_db=store.path, checkpoint=tmp_path / "x.pt", encoder_dir=tmp_path / "x")
    service = NewsService(store, engine, lambda *a: ([], {"http_status": 200}), network_enabled=False)
    service.store.save(SOURCE, [story()])
    result = service.stock_brief("INFY.NS", refresh=False)
    assert result["model"]["state"] == "not_available" and result["overall"]["score"] is None
    assert all(s["stock_sentiment"]["label"] in ("unavailable", "uncertain") for s in result["stories"])


def test_background_backlog_scores_saved_stories(tmp_path):
    service = service_with(tmp_path)
    service.store.save(SOURCE, [story(), story("TCS profit falls", "https://news.example.org/b")])
    service.start_scoring()
    deadline = time.time() + 10
    while service.sentiment.cache.count() < 2 and time.time() < deadline:
        time.sleep(0.1)
    assert service.sentiment.cache.count() == 2


# --- the old classifier and its name are gone -------------------------------------------------------
def test_old_classifier_name_and_artifact_are_gone():
    name = "sent" + "fin"  # the public dataset keeps its own spelling, SEntFiN
    hits = []
    skip = {".venv", "artifacts", "data", "models", "__pycache__", "tmp", ".pytest_cache"}
    roots = [ROOT, ROOT.parent]
    for base in roots:
        for path in base.rglob("*") if base is ROOT else [p for p in base.iterdir() if p.is_file()]:
            if any(part in skip or part.startswith("pytest-cache") for part in path.relative_to(base).parts):
                continue
            if not path.is_file() or path.suffix.lower() not in {".py", ".js", ".md", ".json", ".ps1", ".html", ".css", ".txt", ".cjs", ".code-workspace"} \
                    or path.name == Path(__file__).name:
                continue
            for found in re.finditer(name, path.read_text(encoding="utf-8", errors="ignore"), re.I):
                if found.group() != "SEntFiN":
                    hits.append(f"{path.relative_to(base.parent)}:{found.group()}")
                    break
    assert not hits, hits
    assert not (ROOT / "artifacts" / "news_sentiment").exists() or not list((ROOT / "artifacts" / "news_sentiment").glob("*.joblib"))


# --- integration on the real checkpoint -------------------------------------------------------------
REAL = sentiment_module.CHECKPOINT_PATH


@pytest.mark.skipif(not REAL.is_file() or not (sentiment_module.ENCODER_DIR / "spm.model").is_file(),
                    reason="local EAF-HAT checkpoint (models/eafhat/eafhat.pt) or DeBERTa tokenizer files not present; they are never committed")
def test_real_checkpoint_scores_and_is_batch_invariant(tmp_path):
    engine = SentimentEngine(cache_db=tmp_path / "real.sqlite3")
    engine.warm_up()
    deadline = time.time() + 600
    while engine.state == "loading" and time.time() < deadline:
        time.sleep(1)
    assert engine.state == "ready", (engine.state, engine._error, engine.status()["load_error"])
    rows = [("Infosys", "Results", "Infosys profit grows strongly"), ("Infosys", "Risk", "Infosys faces fraud probe and penalty"),
            ("TCS", "General", "TCS holds board meeting")]
    together = engine._scorer.score(rows)
    alone = [engine._scorer.score([r])[0] for r in rows]
    for a, b in zip(together, alone):
        assert sum(a) == pytest.approx(1, abs=1e-4)
        assert max(abs(x - y) for x, y in zip(a, b)) < 2e-3
    assert together[0][2] > together[0][0] and together[1][0] > together[1][2]
    assert engine.status()["model_version"] == "sha256:" + engine.model_hash and len(engine.model_hash) == 64


def test_prime_queues_rows_that_arrive_while_the_model_is_still_loading(tmp_path):
    """A benchmark calls prime() before the model has loaded; the rows must still be scored once it is ready."""
    import threading
    gate = threading.Event()
    scorer = FakeScorer()
    engine = SentimentEngine(cache_db=tmp_path / "s.sqlite3", scorer=scorer)
    engine._state = "loading"  # as during a real load
    engine._scorer = None
    result = {}

    def finish_loading():
        gate.wait(5)
        engine._scorer = scorer
        engine._state = "ready"
        with engine._cv:
            engine._cv.notify_all()
    threading.Thread(target=finish_loading, daemon=True).start()
    engine._started = True  # the real loader thread is replaced by the helper above
    engine._thread = threading.Thread(target=engine._run, daemon=True)
    gate.set()
    left = []
    t = threading.Thread(target=lambda: left.append(engine.prime([("Infosys profit grows", "Infosys", None, "Infosys")], wait_seconds=15)))
    t.start()
    time.sleep(0.5)
    engine._thread.start()
    t.join(20)
    assert left == [0] and engine.cache.count() == 1


# --- 128-token limit ------------------------------------------------------------------------------
FILLER = "and the wider market kept watching every other development "
LATE = "The market closed. " + FILLER * 20 + "Infosys profit grows."


def test_company_inside_the_token_limit_is_scored_even_when_the_text_is_longer(tmp_path):
    engine, scorer = fake_engine(tmp_path)
    value = scored(engine, "Infosys profit grows. " + FILLER * 20, "Infosys", name="Infosys")
    assert value["label"] == "positive" and sum(len(call) for call in scorer.calls) == 1


def test_company_beyond_the_token_limit_gets_no_label_and_is_not_scored(tmp_path):
    engine, scorer = fake_engine(tmp_path)
    job = (LATE, "Infosys", None, "Infosys")
    assert engine.prime([job], wait_seconds=5) == 0  # nothing to wait for
    value = engine.analyse(LATE, "Infosys", entity_name="Infosys")
    assert value["label"] == "unavailable" and value["score"] is None and "class_scores" not in value
    assert value["abstention_reason"] == "evidence cut off" and value["scoring_state"] == "evidence_cut_off"
    assert engine.enqueue([job]) == 0 and scorer.calls == []


def test_an_earlier_mention_under_another_name_keeps_the_pair(tmp_path):
    engine, _ = fake_engine(tmp_path)
    text = "RIL shares moved. " + FILLER * 20 + "Reliance Industries profit grows."
    start = text.index("Reliance Industries")
    value = scored(engine, text, "Reliance Industries", (start, start + 19), name="Reliance Industries")
    assert value["label"] == "positive"


def test_cut_off_story_casts_no_vote_in_the_stock_score(tmp_path):
    engine, _ = fake_engine(tmp_path)
    store = NewsStore(tmp_path / "news.sqlite3")
    source = Source("mint", "Mint", "https://example.com/feed", ("example.com",), "publisher", True, "test")
    now = datetime.now(timezone.utc)
    store.save(source, [
        {"title": "Infosys profit grows", "url": "https://example.com/a", "feed_excerpt": "",
         "published_at_utc": (now - timedelta(hours=1)).isoformat()},
        {"title": "Market wrap for the day", "url": "https://example.com/b", "feed_excerpt": LATE,
         "published_at_utc": (now - timedelta(hours=2)).isoformat()}])
    result = NewsService(store=store, sentiment=engine, network_enabled=False).stock_brief("INFY.NS", refresh=False)
    late = next(a for a in result["stories"] if a["title"] == "Market wrap for the day")
    assert late["stock_sentiment"]["abstention_reason"] == "evidence cut off" and late["weight"] == 0
    assert result["overall"]["stories"] == 2 and result["overall"]["scored_stories"] == 1
    assert [d["title"] for d in result["explanation"]["drivers"]] == ["Infosys profit grows"]


@pytest.mark.skipif(not (ROOT / "models" / "deberta-v3-base" / "spm.model").is_file(),
                    reason="local tokenizer files are not committed")
def test_the_real_tokenizer_agrees_about_what_the_limit_removes():
    from transformers import AutoTokenizer
    from pattern_intelligence.news.eafhat_model import MAX_LEN
    scorer = sentiment_module.TorchScorer.__new__(sentiment_module.TorchScorer)
    scorer.tokenizer = AutoTokenizer.from_pretrained(str(ROOT / "models" / "deberta-v3-base"), use_fast=False,
                                                     local_files_only=True)
    engine = SentimentEngine.__new__(SentimentEngine)
    engine._scorer, engine._cut_memo = scorer, {}
    seen = set()
    for repeats in range(0, 30):
        text = "The market closed. " + FILLER * repeats + "Zomato profit grows."
        row = ("Zomato", "Results", text)
        kept = scorer.tokenizer(sentiment_module.model_input(row), truncation=True, max_length=MAX_LEN)["input_ids"]
        survives = scorer.tokenizer.decode(kept).count("Zomato") == 2  # the prefix and the sentence
        assert engine._cut_off(row, "Zomato") is (not survives), repeats
        seen.add(survives)
    assert seen == {True, False}


# --- queued and active counts ---------------------------------------------------------------------
class _Gate(FakeScorer):
    """Holds every batch until the test opens it, so the counts can be read while work is running."""
    def __init__(self, fail=False):
        super().__init__()
        self.started, self.release, self.fail = threading.Event(), threading.Event(), fail

    def score(self, rows):
        self.started.set()
        assert self.release.wait(10)
        if self.fail:
            raise RuntimeError("scoring broke")
        return super().score(rows)


def _jobs(n):
    return [(f"Infosys profit grows {i}", "Infosys", None, "Infosys") for i in range(n)]


def _counts(engine):
    scoring = engine.status()["scoring"]
    return scoring["queued"], scoring["active"], scoring["done"], scoring["pending"]


def _until(check):
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline
        time.sleep(.01)


@pytest.mark.parametrize("n", [1, 32, 33])
def test_status_counts_the_batch_that_is_being_scored(tmp_path, n):
    scorer = _Gate()
    engine = SentimentEngine(cache_db=tmp_path / "s.sqlite3", scorer=scorer)
    jobs = _jobs(n)
    with engine._cv:  # queue every job before the worker can take the first one
        assert engine.enqueue(jobs) == n
    assert scorer.started.wait(10)
    batch = min(n, 32)
    assert _counts(engine) == (n - batch, batch, 0, n)
    assert engine.enqueue(jobs) == 0 and _counts(engine) == (n - batch, batch, 0, n)  # not queued twice
    scorer.release.set()
    _until(lambda: engine.status()["scoring"]["done"] == n)
    assert _counts(engine) == (0, 0, n, 0) and engine.cache.count() == n


def test_a_failed_batch_leaves_nothing_counted_as_running(tmp_path):
    scorer = _Gate(fail=True)
    engine = SentimentEngine(cache_db=tmp_path / "s.sqlite3", scorer=scorer)
    engine.enqueue(_jobs(3))
    assert scorer.started.wait(10) and engine.status()["scoring"]["pending"] == 3
    scorer.release.set()
    _until(lambda: engine.state == "error")
    assert _counts(engine) == (0, 0, 0, 0) and engine.cache.count() == 0

