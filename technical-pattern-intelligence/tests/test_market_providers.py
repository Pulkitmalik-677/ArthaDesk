from pattern_intelligence.market_data import AlpacaMarketData, MarketDataRouter, UpstoxMarketData
from pattern_intelligence.pattern_names import display_pattern_name
from pattern_intelligence.patterns import PatternDetector


class Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def test_alpaca_pages_and_source_separated_from_yahoo(monkeypatch):
    calls = []

    def get(url, params, headers, timeout):
        calls.append((url, dict(params), dict(headers), timeout))
        bar = lambda day, value: {"t": f"2026-09-{day}T20:00:00Z", "o": value,
                                   "h": value + 1, "l": value - 1, "c": value + .5, "v": 1000}
        return Response({"bars": [bar("24", 100)], "next_page_token": "next"}) if len(calls) == 1 else Response(
            {"bars": [bar("25", 101)], "next_page_token": None})

    monkeypatch.setattr("pattern_intelligence.market_data.requests.get", get)
    client = AlpacaMarketData("local-test-key", "local-test-secret", "iex")
    result = client.fetch_with_metadata("AAPL", "5d", "1d", cache=False)
    assert len(result.data) == 2
    assert result.provider_name == "Alpaca IEX"
    assert "alpaca_iex" in result.cache_path
    assert calls[0][1]["feed"] == "iex" and calls[0][1]["adjustment"] == "split"
    assert calls[1][1]["page_token"] == "next"
    assert calls[0][2]["APCA-API-KEY-ID"] == "local-test-key"


def test_router_selects_one_provider_per_symbol(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "local-test-key")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "local-test-secret")
    router = MarketDataRouter("auto")
    assert router._client("AAPL") is router.alpaca
    assert router._client("SPY") is router.alpaca
    assert router._client("^GSPC") is router.yahoo
    assert router._client("RELIANCE.NS") is router.yahoo


def test_indian_symbols_use_upstox_only_when_token_is_present(monkeypatch):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token")
    router = MarketDataRouter("auto")
    assert router._client("RELIANCE.NS") is router.upstox
    assert router._client("^NSEI") is router.upstox
    assert router._client("^NSEBANK") is router.upstox
    assert router._client("AAPL") is router.yahoo
    assert "upstox_india" in str(router.upstox._cache_path("RELIANCE.NS", "1d"))
    assert router.upstox._cache_path("RELIANCE.NS", "1d") != router.yahoo._cache_path("RELIANCE.NS", "1d")


def test_upstox_exact_instrument_mapping_and_candles(monkeypatch):
    calls = []

    def get(self, path, params=None):
        calls.append((path, params))
        if path == "/v2/instruments/search":
            return {"status": "success", "data": [
                {"segment": "BSE_EQ", "trading_symbol": "RELIANCE", "instrument_key": "BSE_EQ|other"},
                {"segment": "NSE_EQ", "trading_symbol": "RELIANCE", "instrument_key": "NSE_EQ|INE002A01018"}]}
        if "/intraday/" in path:
            return {"status": "success", "data": {"candles": [
                ["2026-09-29T09:15:00+05:30", 101, 103, 100, 102, 1500]]}}
        return {"status": "success", "data": {"candles": [
            ["2026-09-28T09:15:00+05:30", 100, 102, 99, 101, 1000]]}}

    monkeypatch.setattr(UpstoxMarketData, "_get", get)
    result = UpstoxMarketData("test-token").fetch_with_metadata("RELIANCE.NS", "5d", "15m", cache=False)
    assert len(result.data) == 2
    assert result.provider_name == "Upstox India REST"
    assert result.data["Date"].is_monotonic_increasing
    assert calls[0][1]["segments"] == "EQ"
    assert any("NSE_EQ%7CINE002A01018" in path for path, _ in calls[1:])


def test_pattern_names_are_reader_facing():
    assert display_pattern_name("BullishEngulfing") == "Bullish Engulfing"
    assert display_pattern_name("TA-Lib CDL3WHITESOLDIERS") == "Three Advancing White Soldiers"
    catalog = PatternDetector().available_patterns()
    assert all("display_name" in item for item in catalog)
