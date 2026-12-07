"""The stored-news measurement must not report a speed when some pairs were never scored. No model is loaded."""
import argparse
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pattern_intelligence.news import sentiment
from pattern_intelligence.news.sources import Source
from pattern_intelligence.news.store import NewsStore

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("eafhat_measure", ROOT / "scripts" / "eafhat_measure.py")
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


def run(tmp_path, monkeypatch, unfinished):
    """The real command on ten stored stories, with a stand-in engine that stops with `unfinished` pairs left."""
    store = NewsStore(tmp_path / "artifacts" / "news" / "stock_news.sqlite3")
    source = Source("mint", "Mint", "https://example.com/feed", ("example.com",), "publisher", True, "test")
    now = datetime.now(timezone.utc)
    store.save(source, [{"title": f"Infosys wins order number {i}", "url": f"https://example.com/{i}", "feed_excerpt": "",
                         "published_at_utc": (now - timedelta(hours=1)).isoformat()} for i in range(10)])

    class Engine:
        state = "ready"

        def __init__(self, cache_db=None):
            pass

        def warm_up(self):
            pass

        def prime(self, jobs, wait_seconds=3.0):
            return unfinished if wait_seconds == 5 else 0

        def analyse(self, *args, **kwargs):
            return {"label": "unavailable", "score": None}

        def status(self):
            return {"model_version": None, "inference_version": None}

    written = {}
    monkeypatch.setattr(sentiment, "SentimentEngine", Engine)
    monkeypatch.setattr(measure, "APP", tmp_path)
    monkeypatch.setattr(measure, "header", lambda *args, **kwargs: {})
    monkeypatch.setattr(measure, "write", lambda name, payload, markdown: written.update(payload=payload, markdown=markdown))
    measure.cmd_stored_news(argparse.Namespace(wait=5))
    return written["payload"], written["markdown"]


def test_seven_of_ten_unfinished_is_incomplete_and_has_no_speed(tmp_path, monkeypatch):
    payload, markdown = run(tmp_path, monkeypatch, unfinished=7)
    assert payload["status"] == "incomplete" and payload["pairs_still_unscored"] == 7
    assert payload["seconds_per_pair"] is None and "scoring_seconds_all_pairs" not in payload
    assert "INCOMPLETE: 7 of 10 pairs" in markdown and "per pair" not in markdown


def test_a_complete_run_reports_the_speed(tmp_path, monkeypatch):
    payload, markdown = run(tmp_path, monkeypatch, unfinished=0)
    assert payload["status"] == "complete" and payload["seconds_per_pair"] == pytest.approx(payload["scoring_seconds_all_pairs"] / 10)
    assert "for 10 pairs" in markdown and "ms per pair" in markdown
