"""The company search runs only when the publisher feeds are thin, and only for the company on screen."""
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote_plus

from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sources import Source, registry
from pattern_intelligence.news.store import NewsStore


class Scorer:
    def __init__(self, state="ready"):
        self.state = state

    def status(self):
        return {"state": self.state, "model_version": "fixture", "trained_model_available": self.state == "ready"}

    def analyse(self, text, mention, **_):
        if self.state != "ready":
            return {"label": "unavailable", "score": None, "scoring_state": "not_available"}
        return {"label": "positive", "score": .5, "model_version": "fixture", "scoring_state": "scored"}


def hours_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def found(title, publisher, number, hours=3):
    return {"title": f"{title} - {publisher}", "url": f"https://news.google.com/rss/articles/{number}",
            "published_at_utc": hours_ago(hours), "feed_excerpt": f"{title} {publisher}",
            "timestamp_kind": "publisher_reported", "publisher_attribution": publisher}


RESULTS = [
    found("Reliance Industries wins a gas order", "Business Daily", 1),
    found("Reliance Industries opens a new plant", "Market Wire", 2),
    found("Reliance Industries profit rises", "City Herald", 3),
    found("Reliance Industries shares gain", "The Economic Times", 4),
    found("Reliance Industries bonds priced", "Reuters", 5),
    found("A growing reliance on imports worries planners", "City Herald", 6),
    found("Reliance Industries had a good month", "City Herald", 7, hours=400),
    found("Reliance Industries is hiring", "LinkedIn", 8),
    found("Reliance Industries update 0!", "Another Paper", 9),
]


def service(tmp_path, state="ready", saved=1):
    calls = []

    def fetcher(source, conditional=None):
        calls.append(source)
        return ([dict(row) for row in RESULTS] if source.kind == "news_search" else []), {"http_status": 200}

    news = NewsService(NewsStore(tmp_path / "news.sqlite3"), Scorer(state), fetcher=fetcher)
    news.store.save(Source("fixture", "Fixture", "https://example.com/rss", ("example.com",)),
                    [{"title": f"Reliance Industries update {n}", "url": f"https://example.com/{n}",
                      "published_at_utc": hours_ago(2)} for n in range(saved)])
    return news, calls


def searches(calls):
    return [source for source in calls if source.kind == "news_search"]


def test_a_thin_company_is_searched_by_name_and_the_publisher_is_kept(tmp_path):
    news, calls = service(tmp_path)
    result = news.stock_brief("RELIANCE.NS")
    [source] = searches(calls)
    assert source.url.startswith("https://news.google.com/rss/search?")
    assert '"Reliance Industries" when:7d' in unquote_plus(source.url)
    assert result["overall"]["scored_stories"] == 4
    added = {story["title"]: story["source_name"] for story in result["stories"] if story["source_id"] == "google_news"}
    assert added == {"Reliance Industries wins a gas order": "Business Daily · via Google News",
                     "Reliance Industries opens a new plant": "Market Wire · via Google News",
                     "Reliance Industries profit rises": "City Herald · via Google News"}
    assert all(story["summary"]["method"] == "headline_only" for story in result["stories"] if story["source_id"] == "google_news")


def test_enough_stories_means_no_search(tmp_path):
    news, calls = service(tmp_path, saved=3)
    news.stock_brief("RELIANCE.NS")
    assert not searches(calls)


def test_no_search_without_the_model_or_without_a_refresh(tmp_path):
    for state in ("not_available", "loading", "error"):
        news, calls = service(tmp_path / state, state=state)
        news.stock_brief("RELIANCE.NS")
        assert not searches(calls)
    news, calls = service(tmp_path / "saved")
    news.stock_brief("RELIANCE.NS", refresh=False)
    assert not calls


def test_the_same_company_is_not_searched_again_within_half_an_hour(tmp_path):
    news, calls = service(tmp_path)
    news.fetcher = lambda source, conditional=None: (calls.append(source), ([], {"http_status": 200}))[1]
    news.stock_brief("RELIANCE.NS")
    news.stock_brief("RELIANCE.NS")
    assert len(searches(calls)) == 1


def test_the_search_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTHADESK_NEWS_SEARCH", "off")
    news, calls = service(tmp_path)
    news.stock_brief("RELIANCE.NS")
    assert not searches(calls)


def test_the_regular_feed_refresh_never_calls_the_search(tmp_path):
    news, calls = service(tmp_path)
    news.refresh()
    assert calls and not searches(calls)
    [entry] = [source for source in registry() if source.kind == "news_search"]
    assert entry.domains == ("news.google.com",) and "personal, non-commercial" in entry.reason
