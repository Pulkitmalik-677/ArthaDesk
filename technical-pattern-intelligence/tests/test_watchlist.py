"""The watchlist summary: validated input, saved data only, and the same reading as the News pane."""
import asyncio
import json
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pandas as pd
import pytest
import requests

from eafhat_fakes import engine
from pattern_intelligence import api, market_data, watchlist
from pattern_intelligence.news.entities import ENTITIES
from pattern_intelligence.news.sentiment import SentimentEngine
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sources import Source
from pattern_intelligence.news.store import NewsStore
from pattern_intelligence.request_limits import RequestBudget

HOST = "127.0.0.1:8037"


def call(path, query="", origin=None):
    """One GET through the whole app, middleware included."""
    headers = [(b"host", HOST.encode())] + ([(b"origin", origin.encode())] if origin else [])
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": query.encode(), "headers": headers,
             "client": ("127.0.0.1", 51000), "server": ("127.0.0.1", 8037), "root_path": ""}
    sent = []

    async def run():
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await api.app(scope, receive, send)

    asyncio.run(run())
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, json.loads(b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"))


def ask(*symbols):
    return call("/api/watchlist/summary", "symbols=" + quote(",".join(symbols), safe=""))


def save_bars(root, symbol="INFY.NS", last_close=121.0):
    """Sixty saved daily bars, the last two closing at 110 and `last_close`."""
    closes = [100 + i * .1 for i in range(58)] + [110.0, last_close]
    start = datetime(2026, 9, 1)
    frame = pd.DataFrame({"Date": [start + timedelta(days=i) for i in range(60)], "Open": [c - 1 for c in closes],
                          "High": [c + 1 for c in closes], "Low": [c - 2 for c in closes], "Close": closes,
                          "Volume": [1000.0] * 60})
    folder = root / "market_cache"
    folder.mkdir(parents=True, exist_ok=True)
    frame.to_csv(folder / (symbol.replace(".", "_").replace("^", "") + "_1d.csv"), index=False)


def forbid(*args, **kwargs):
    raise AssertionError("The watchlist summary must not fetch anything")


def news_service(tmp_path, titles, scorer_engine=None, probs=None):
    store = NewsStore(tmp_path / "news.sqlite3")
    source = Source("mint", "Mint", "https://example.com/feed", ("example.com",), "publisher", True, "test")
    now = datetime.now(timezone.utc)
    store.save(source, [{"title": title, "url": f"https://example.com/{i}", "feed_excerpt": "",
                         "published_at_utc": (now - timedelta(hours=i + 1)).isoformat()} for i, title in enumerate(titles)])
    model = scorer_engine or engine(tmp_path, probs)[0]
    return NewsService(store=store, sentiment=model, fetcher=forbid, network_enabled=True)


THREE = ["Infosys wins a large order", "Infosys raises its revenue guidance", "Infosys opens a new campus"]


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """The app with a temporary news store, price folder and request budget, and every download blocked."""
    monkeypatch.setattr(market_data, "RAW_DATA_DIR", tmp_path / "raw")
    monkeypatch.setattr(api, "request_budget", RequestBudget())
    monkeypatch.setattr(market_data.YahooMarketData, "_download", forbid)
    monkeypatch.setattr(requests.Session, "request", forbid)
    real_connect = socket.socket.connect

    def local_only(self, address):
        if not (isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}):
            forbid()
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)

    def use(titles=THREE, **options):
        service = news_service(tmp_path, titles, **options)
        monkeypatch.setattr(api, "news_service", service)
        if service.sentiment.state != "not_available":
            service.sentiment.prime([service._job(item, entity) for item in service.store.articles(100)
                                     for entity in service._links_for(item, None)], wait_seconds=10)
        return service

    save_bars(tmp_path / "raw")
    return use


@pytest.mark.parametrize("query", [
    "", "symbols=", "symbols=NOPE.NS", "symbols=INFY.NS,NOPE.NS", "symbols=INFY.NS,INFY.NS", "symbols=INFY.NS,,TCS.NS",
    "symbols=INFY.NS,", "symbols=infy.ns", "symbols=Infosys", "symbols=..%2F..%2Fetc", "symbols=%3Cscript%3E",
    "symbols=ALL", "symbols=" + "A" * 4000, "symbols=" + ",".join(list(ENTITIES)[:21]),
])
def test_bad_symbol_lists_are_refused(desk, query):
    desk()
    status, body = call("/api/watchlist/summary", query.replace("&", "%26").replace("^", "%5E"))
    assert status == 400 and body["detail"]


def test_twenty_symbols_are_accepted(desk):
    desk()
    status, body = ask(*list(ENTITIES)[:20])
    assert status == 200 and [row["symbol"] for row in body["rows"]] == list(ENTITIES)[:20]


def test_the_row_matches_the_news_pane_and_the_saved_bars(desk):
    service = desk()
    status, body = ask("INFY.NS")
    row = body["rows"][0]
    pane = call("/api/news/stock/INFY.NS")[1]
    assert status == 200
    assert (row["band"], row["score"], row["confidence"], row["counted_stories"], row["snapshot_id"]) == (
        pane["overall"]["label"], pytest.approx(pane["overall"]["score"]), pytest.approx(pane["overall"]["confidence"]["value"]),
        pane["overall"]["scored_stories"], pane["brief_id"])
    assert row["band"] == "bullish" and row["counted_stories"] == 3 and row["reason"] in (None, row["reasons"].get("pattern"))
    assert row["price"] == 121.0 and row["change_percent"] == pytest.approx(10.0) and row["price_date"] == "2026-10-30"
    assert row["latest_pattern"] is None or {"name", "date", "on_latest_bar"} == set(row["latest_pattern"])
    assert service.fetcher is forbid


def test_the_latest_pattern_is_read_from_the_saved_bars(desk, tmp_path):
    desk()
    path = tmp_path / "raw" / "market_cache" / "INFY_NS_1d.csv"
    frame = pd.read_csv(path)
    frame.loc[len(frame) - 1, ["Open", "High", "Low", "Close"]] = [110.0, 113.0, 107.0, 110.05]  # a doji
    frame.to_csv(path, index=False)
    pattern = ask("INFY.NS")[1]["rows"][0]["latest_pattern"]
    assert "Doji" in pattern["name"] and pattern["on_latest_bar"] and pattern["date"] == "2026-10-30"


def test_a_summary_does_not_push_out_the_snapshot_behind_the_open_pane(desk):
    service = desk()
    held = call("/api/news/stock/INFY.NS")[1]["brief_id"]
    before = list(service._snapshots)
    for _ in range(3):
        assert ask(*list(ENTITIES)[:20])[0] == 200
    assert list(service._snapshots) == before and held in service._snapshots


def test_missing_values_are_null_with_a_reason_never_zero(desk):
    desk(titles=["Infosys wins a large order"])
    rows = ask("INFY.NS", "TCS.NS")[1]["rows"]
    few, none = rows
    assert few["counted_stories"] == 1 and few["confidence"] is None and "Too few stories (1 counted" in few["reason"]
    assert few["band"] == "bullish"  # the pane shows the score with one story, so the row does too
    assert none["price"] is None and none["change_percent"] is None and none["latest_pattern"] is None
    assert none["band"] is None and none["score"] is None and none["confidence"] is None
    assert "No saved price" in none["reasons"]["price"] and none["reasons"]["news"] == "No recent stories"


def test_unclear_stories_give_no_band(desk):
    desk(probs=lambda *row: (.34, .33, .33))
    row = ask("INFY.NS")[1]["rows"][0]
    assert row["band"] is None and row["score"] is None and row["reasons"]["news"] == "No story has a clear label"


def test_without_the_model_every_reading_says_so(desk, tmp_path):
    missing = SentimentEngine(cache_db=tmp_path / "none.sqlite3", checkpoint=tmp_path / "absent.pt")
    missing.warm_up()
    desk(scorer_engine=missing)
    body = ask("INFY.NS", "TCS.NS")[1]
    assert body["model"]["state"] == "not_available"
    for row in body["rows"]:
        assert row["reasons"]["news"] == "Model not available"
        assert (row["band"], row["score"], row["confidence"], row["counted_stories"]) == (None, None, None, None)
    assert body["rows"][0]["price"] == 121.0  # prices do not depend on the model


def test_the_request_limit_and_origin_check_apply(desk, monkeypatch):
    desk()
    assert call("/api/watchlist/summary", "symbols=INFY.NS", origin="https://foreign.invalid")[0] == 403
    monkeypatch.setattr(api, "request_budget", RequestBudget(limit=2))
    assert [ask("INFY.NS")[0] for _ in range(3)] == [200, 200, 429]


def test_the_limit_matches_the_browser():
    assert watchlist.MAX_SYMBOLS == 20
