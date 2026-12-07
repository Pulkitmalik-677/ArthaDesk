"""Server and wiring checks for the 16 November UI polish.

The behaviour of the pure browser functions is tested in tests/chart_trend.test.cjs and tests/news_view.test.cjs
(which need Node.js). These tests cover what does not: the server chat wording, the coverage count, that each browser
script is actually wired to the new helpers, and the cache headers that stop an old page hiding an update.
All snapshots are SYNTHETIC TEST FIXTURES.
"""
import re
from pathlib import Path

from pattern_intelligence import api
from pattern_intelligence.chart_chat import ChartChat, evidence_facts
from pattern_intelligence.news.entities import ENTITIES

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


def snapshot():
    return {"snapshot_id": "a" * 24, "symbol": "NIFTY", "interval": "15m", "analysis_as_of": "2026-11-16 09:30:00",
            "analysis_index": 50, "feed_state": "cache_hit",
            "regime": {"direction": -1, "supertrend": 25272.0, "macd_histogram": -6.55, "macd_aligned": True,
                       "anchor_time": "2026-11-16 05:30:00", "bars_since_flip": 16, "rolling_vwap_20": None},
            "sequence": {"patterns": []}, "references": [{"id": "latest-five", "start_index": 46, "end_index": 50},
                                                         {"id": "trend-change", "start_index": 43, "end_index": 47}],
            "levels": [], "history": {"age_matched": []}}


# ---------------------------------------------------------------- Supertrend as-of candle

def test_server_chat_names_the_candle_the_supertrend_state_belongs_to():
    trend = next(f for f in evidence_facts(snapshot(), "overview") if f["id"] == "trend")
    assert "Bearish Supertrend 20/2 at 25,272.00" in trend["text"]
    assert "as of the last historical candle (2026-11-16 09:30:00 UTC; the final supplied candle is excluded)" in trend["text"]


def test_every_chat_answer_carries_the_scope_notice_and_the_trend_names_its_candle():
    bot = ChartChat()
    bot.remember(snapshot())
    answer = bot.answer("a" * 24, "NIFTY", "15m", "Does momentum agree with the trend?")
    assert "Analysis through 2026-11-16 09:30:00 UTC; final supplied candle excluded." in answer["scope_notice"]
    assert any("as of the last historical candle" in f["text"] for f in answer["facts"] if f["id"] == "trend")


def test_browser_surfaces_all_use_the_as_of_wording():
    assert "PatternLensTrend.asOf(chart,index)" in read("dashboard.js")
    assert "Interpretation as of" in read("dashboard.js") and "differs from the final supplied candle" in read("dashboard.js")
    assert "final supplied candle · close unverified" in read("chart-trend.js")
    assert "#regime-asof" in read("chart-workspace.js") and 'id="regime-asof"' in read("index.html")
    assert "Supertrend 20/2 state as of the last historical candle" in read("workspace-assistant.js")


# ---------------------------------------------------------------- news time and coverage

def test_the_curated_instruments_are_the_directory_and_the_news_alias_list():
    # The count comes from the data. Nothing here hard-codes how many instruments there are.
    catalogue = api.market_board.catalog()["instruments"]
    assert len(catalogue) == len(ENTITIES) and {row["symbol"] for row in catalogue} == set(ENTITIES)
    assert api.market_catalog()["instruments"] == catalogue


def test_coverage_line_and_first_seen_are_wired_into_the_news_surfaces():
    desk, reader, view = read("stock-desk.js"), read("news-reader.js"), read("news-view.js")
    assert "setDirectoryCount(instruments.length)" in desk and desk.count("coverageLine()") >= 3
    assert "id=\"news-coverage-line\"" in desk or "id=\\\"news-coverage-line\\\"" in desk
    assert reader.count("v.storyTimes(") == 2, "story cards and Morning brief entries both show first-seen"
    assert "news-coverage-line" in reader
    assert "later of the two" in view and "live blogs" in view


# ---------------------------------------------------------------- disclosures and caching

def test_prototype_strip_is_outside_main_and_styled_to_stay_visible():
    page, css = read("index.html"), read("workspace.css")
    assert page.index('class="prototype-strip"') < page.index("<main")
    assert re.search(r"\.prototype-strip\{[^}]*position:fixed[^}]*bottom:0", css)
    assert "Prototype</strong> · research aid, not investment advice" in page


def test_english_only_and_learning_aid_lines_are_visible_to_users():
    assert "English only" in read("chart-workspace.js")
    assert "A learning aid, not a certification or qualification" in read("knowledge.js")


def asgi_get(path):
    """GET through the real middleware stack, with no network and no extra test dependency."""
    import asyncio
    sent = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "path": path, "raw_path": path.encode(),
             "query_string": b"", "headers": [(b"host", b"127.0.0.1:8037")], "client": ("127.0.0.1", 1234),
             "server": ("127.0.0.1", 8037), "scheme": "http"}

    async def run():
        # ASGI semantics: one request message, then nothing until the client would disconnect. Newer Starlette
        # versions reject a receive() that keeps returning http.request.
        finished, first = asyncio.Event(), [True]

        async def receive():
            if first[0]:
                first[0] = False
                return {"type": "http.request", "body": b"", "more_body": False}
            await finished.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                finished.set()
        await api.app(scope, receive, send)
    asyncio.run(run())
    start = next(m for m in sent if m["type"] == "http.response.start")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}


def test_page_and_assets_are_never_served_from_a_cache():
    """The middleware sets no-store on every response, so an update cannot be hidden by a cached page or script."""
    for path in ["/", "/assets/dashboard.js", "/assets/workspace.css"]:
        status, headers = asgi_get(path)
        assert status == 200 and headers["cache-control"] == "no-store", path


def test_changed_assets_carry_a_fresh_version_and_every_referenced_asset_exists():
    page = read("index.html")
    refs = re.findall(r'/assets/([\w.-]+)\?v=([\w-]+)', page)
    assert refs
    for name, version in refs:
        assert (WEB / name).is_file(), name
    versions = dict(refs)
    for name in ["chart-trend.js", "dashboard.js", "chart-workspace.js", "workspace-assistant.js", "news-view.js",
                 "news-reader.js", "stock-desk.js", "workspace.css", "stock-desk.css"]:
        assert versions[name] >= "20261116", f"{name} changed on 16 November or later and needs a new cache-busting version"
