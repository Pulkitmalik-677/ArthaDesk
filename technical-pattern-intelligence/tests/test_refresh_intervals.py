"""Refresh intervals: the code, the screen and the docs must say the same thing.

Audit of 17 November 2026. The code is the source of truth:

* chart socket: default 60 s, selectable 30 / 60 / 120 / 300 s (the server accepts 30 to 300);
* quote board: polled every 30 s while visible, with a 20 s server cache;
* regular NSE clock window: an upstream candle refresh is capped at 20 s; outside it the interval's own TTL applies;
* selected-stock news: every 120 s while visible.

The audit found one documented number that disagreed with the code (market quotes refreshing "every minute"). These tests keep
the screen text, the docs and the constants from drifting apart again.
"""
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pattern_intelligence import market_board
from pattern_intelligence.chart_stream import ChartSubscription
from pattern_intelligence.market_data import INTERVAL_SPECS, refresh_policy

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def squash(text):
    return re.sub(r"\s+", " ", text)


# ---------------------------------------------------------------- the constants

def test_quote_board_is_polled_every_30_seconds_with_a_20_second_cache():
    assert market_board.BOARD_TTL_SECONDS == 20
    assert "'quote_poll_seconds':30" in read("src/pattern_intelligence/market_board.py")
    desk = read("web/stock-desk.js")
    assert "setInterval(refreshQuotes,30000)" in desk, "the browser polls the board every 30 s"
    assert "setInterval(()=>{if(active()&&!newsBusy)loadNews();},120000)" in desk, "selected-stock news every 120 s"
    assert "Automatic checks every 30s while visible" in desk


def test_chart_socket_defaults_to_60_seconds_and_accepts_30_to_300():
    assert ChartSubscription("RELIANCE.NS").seconds == 60
    assert ChartSubscription.parse("reliance.ns", {}).seconds == 60
    for seconds in (30, 60, 120, 300):
        assert ChartSubscription.parse("RELIANCE.NS", {"seconds": str(seconds)}).seconds == seconds
    for seconds in (29, 301, 0, -5):
        with pytest.raises(ValueError, match="30–300"):
            ChartSubscription.parse("RELIANCE.NS", {"seconds": str(seconds)})
    page = read("web/index.html")
    options = re.search(r'<select id="poll-seconds">(.*?)</select>', page, re.S).group(1)
    assert re.findall(r'<option value="(\d+)"( selected)?', options) == [("30", ""), ("60", " selected"), ("120", ""), ("300", "")]
    assert "Chart delivery every ${$('#poll-seconds').value}s · upstream cache applies" in read("web/dashboard.js")


def test_in_session_upstream_refresh_is_capped_at_20_seconds_and_outside_it_uses_the_interval_ttl():
    in_session = datetime(2026, 11, 17, 4, 30, tzinfo=timezone.utc)   # Tuesday 10:00 IST
    after_close = datetime(2026, 11, 17, 11, 0, tzinfo=timezone.utc)  # 16:30 IST
    weekend = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)       # Saturday 10:30 IST
    for interval in ("3m", "5m", "15m", "1h", "1d"):
        assert refresh_policy("RELIANCE.NS", interval, in_session)["effective_ttl_seconds"] == min(INTERVAL_SPECS[interval]["ttl_seconds"], 20)
        assert refresh_policy("RELIANCE.NS", interval, after_close)["effective_ttl_seconds"] == INTERVAL_SPECS[interval]["ttl_seconds"]
        assert refresh_policy("RELIANCE.NS", interval, weekend)["effective_ttl_seconds"] == INTERVAL_SPECS[interval]["ttl_seconds"]
    policy = refresh_policy("^NSEI", "15m", in_session)
    assert policy["regular_session_clock_window"] is True and policy["exchange_calendar_verified"] is False
    assert refresh_policy("^NSEI", "15m", datetime(2026, 11, 17, 3, 44, tzinfo=timezone.utc))["regular_session_clock_window"] is False  # 09:14 IST
    assert refresh_policy("^NSEI", "15m", datetime(2026, 11, 17, 10, 0, tzinfo=timezone.utc))["regular_session_clock_window"] is False   # 15:30 IST


# ---------------------------------------------------------------- the docs agree

def test_docs_state_the_same_intervals_as_the_code():
    readme, guide = squash(read("docs/ARCHITECTURE.md")), squash(read("docs/LIVE_DEMO.md"))
    assert "stock rail checks every **30 seconds** while visible; selected-stock news checks every 120 seconds" in readme
    assert "The board checks every 30 seconds while visible" in guide
    assert "market reference quotes are checked every 30 seconds" in guide and "Stock-news checks run every two minutes" in guide
    assert "Select 30/60/120/300 seconds" in guide
    for text in (readme, guide):
        assert not re.search(r"market (?:reference )?quotes? (?:refresh|are refreshed|update)s? every (?:minute|60)", text, re.I), \
            "quotes are polled every 30 seconds, not every minute"


def test_the_headline_price_and_chart_bar_labels_are_wired_and_documented():
    desk, page = read("web/stock-desk.js"), read("web/index.html")
    assert "ArthaPriceLabels.describe(" in desk and 'id="selected-price-basis"' in desk.replace("'", '"') or "selected-price-basis" in desk
    assert page.index("price-labels.js") < page.index("stock-desk.js"), "the helper loads before the desk that uses it"
    labels = read("web/price-labels.js")
    for phrase in ("latest daily bar close", "provider research data, not an exchange tick", "bar starting", "bar dated", "close unverified", "different bars"):
        assert phrase in labels, phrase
    assert "ArthaPriceLabels.chartOnlyNote(chart)" in desk and "'Chart close only · '+v.time(" not in desk, "a daily bar is not named by a 05:30 IST clock time"
    guide = squash(read("docs/LIVE_DEMO.md"))
    assert "Headline price: latest daily bar close" in guide and "Chart: last 15-minute bar close" in guide
