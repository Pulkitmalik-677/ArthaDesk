"""NSE cross-check: mocked transport only.

The response bodies below are trimmed FIXTURES that follow the shapes the NSE MCP service returned on 17 November 2026. The
prices are synthetic. A socket-level trap fails any test that opens a connection, so a passing run proves the real service was
not contacted by these tests.
"""
import importlib.util
import json
import socket
from pathlib import Path

import pandas as pd
import pytest
import requests

from pattern_intelligence import nse_crosscheck as nc
from pattern_intelligence.nse_crosscheck import NseMcpClient, NseUnavailable

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def refuse(*a, **k):
        attempts.append(a)
        raise AssertionError("A network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.delenv(nc.ENABLE_ENV, raising=False)
    return attempts


def sse(message):
    return "event: message\ndata: " + json.dumps(message) + "\n\n"


def tool_result(payload, error=False):
    return {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": error}}


STOCK_QUOTE = {"updatedAt": "2026-11-17T09:41:11Z", "stock": {"type": "CM", "symbol": "RELIANCE", "series": "EQ", "lastTradedPrice": 1368.3,
               "preClosePrice": 1344.8, "latestTimestamp": "2026-11-17 15:10:11"}}
INDEX_QUOTE = {"nseTimestamp": "17-Nov-2026 15:10:14", "index": {"indexName": "NIFTY 50", "last": 25411.65, "previousClose": 25291.1}}
STOCK_HISTORY = {"symbol": "RELIANCE", "data": [{"symbol": "RELIANCE", "date": "2026-11-13", "close": 1340.0},
                                                {"symbol": "RELIANCE", "date": "2026-11-16", "close": 1344.8}]}
INDEX_HISTORY = {"index": "Nifty 50", "data": [{"indexName": "Nifty 50", "date": "2026-11-13", "close": 25200.0},
                                               {"indexName": "Nifty 50", "date": "2026-11-16", "close": 25291.1}]}
ROUTES = {"cm_get_stock_quote": STOCK_QUOTE, "cm_get_index_quote": INDEX_QUOTE, "get_stock_history": STOCK_HISTORY,
          "get_index_history": INDEX_HISTORY}


class FakeResponse:
    def __init__(self, text, status=200, headers=None):
        self.text, self.status_code, self.headers = text, status, headers or {}


class FakeSession:
    """Plays the MCP protocol: initialize (JSON, with a session id), initialized (202), tools/call (SSE)."""

    def __init__(self, routes=None, tool_status=200, init_status=200, raise_on=None, as_json=False):
        self.calls, self.trust_env, self.routes = [], True, routes or ROUTES
        self.tool_status, self.init_status, self.raise_on, self.as_json = tool_status, init_status, raise_on, as_json

    def post(self, url, data=None, headers=None, timeout=None, allow_redirects=None):
        body = json.loads(data)
        self.calls.append({"url": url, "body": body, "headers": headers, "timeout": timeout, "allow_redirects": allow_redirects})
        if self.raise_on:
            raise self.raise_on
        method = body.get("method")
        if method == "initialize":
            return FakeResponse(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "fixture"}}}), self.init_status,
                                {"Mcp-Session-Id": "fixture-session"})
        if method == "notifications/initialized":
            return FakeResponse("", 202)
        payload = tool_result(self.routes[body["params"]["name"]])
        return FakeResponse(json.dumps(payload) if self.as_json else sse(payload), self.tool_status)


def frame(rows):
    """Yahoo-style daily frame: naive UTC stamps at 03:45 (09:15 IST)."""
    return pd.DataFrame({"Date": [pd.Timestamp(d + " 03:45") for d, _ in rows], "Close": [c for _, c in rows]})


# ---------------------------------------------------------------- off by default

def test_off_by_default_reports_not_run_and_makes_no_call(no_network):
    report = nc.run_crosscheck(["RELIANCE.NS"], is_enabled=nc.enabled(), client=None)
    assert report["status"] == "not run: NSE cross-check is off" and report["network_calls_made"] == 0
    assert report["displayed_data_changed"] is False and report["banner"] == nc.BANNER and no_network == []


def test_enabled_only_by_the_flag_or_the_process_environment(monkeypatch):
    assert nc.enabled() is False and nc.enabled(flag=True) is True
    assert nc.enabled({nc.ENABLE_ENV: "1"}) is True
    for value in ("0", "true", "yes", "", " 1"):
        assert nc.enabled({nc.ENABLE_ENV: value}) is False


def test_the_setting_is_not_in_the_env_local_loader_and_nothing_in_the_app_calls_it():
    from pattern_intelligence.local_config import LOCAL_KEYS
    assert nc.ENABLE_ENV not in LOCAL_KEYS
    for module in ("api.py", "service.py", "market_data.py", "market_board.py", "chart_stream.py", "cli.py"):
        assert "nse_crosscheck" not in (ROOT / "src/pattern_intelligence" / module).read_text(encoding="utf-8"), module


# ---------------------------------------------------------------- MCP client

def test_handshake_once_per_server_then_calls_with_the_session_id_and_sse_replies():
    session = FakeSession()
    client = NseMcpClient(session=session)
    assert client.call("cmmkt", "cm_get_stock_quote", {"symbol": "RELIANCE"})["stock"]["lastTradedPrice"] == 1368.3
    client.call("cmmkt", "cm_get_index_quote", {"indexName": "NIFTY 50"})
    methods = [c["body"].get("method") for c in session.calls]
    assert methods == ["initialize", "notifications/initialized", "tools/call", "tools/call"], "handshake happens once"
    assert session.calls[2]["headers"]["Mcp-Session-Id"] == "fixture-session"
    assert all(c["url"] == nc.ENDPOINTS["cmmkt"] and c["allow_redirects"] is False and c["timeout"] == 12 for c in session.calls)
    assert "text/event-stream" in session.calls[0]["headers"]["Accept"] and session.trust_env is False
    client.call("bhavcopy", "get_stock_history", {"symbol": "RELIANCE", "months": 1})
    assert [c["url"] for c in session.calls][-3] == nc.ENDPOINTS["bhavcopy"], "the second server gets its own handshake"


def test_plain_json_replies_are_also_understood():
    assert NseMcpClient(session=FakeSession(as_json=True)).call("cmmkt", "cm_get_index_quote", {"indexName": "NIFTY 50"})["index"]["last"] == 25411.65


@pytest.mark.parametrize("server,tool", [("cmmkt", "get_stock_history"), ("bhavcopy", "cm_get_stock_quote"), ("cmmkt", "cm_get_live_gainers"),
                                         ("bhavcopy", "get_top_movers"), ("bhavcopy", "get_corporate_actions"), ("other", "cm_get_stock_quote"),
                                         ("cmmkt", "nse_get_market_movers")])
def test_only_the_four_read_only_tools_on_their_own_servers_are_allowed(server, tool):
    session = FakeSession()
    with pytest.raises(NseUnavailable, match="allowlist"):
        NseMcpClient(session=session).call(server, tool, {})
    assert session.calls == []


def test_request_budget_is_enforced():
    client = NseMcpClient(session=FakeSession(), max_requests=3)
    client.call("cmmkt", "cm_get_stock_quote", {"symbol": "A"})  # initialize + initialized + call = 3
    with pytest.raises(NseUnavailable, match="budget"):
        client.call("cmmkt", "cm_get_stock_quote", {"symbol": "B"})


@pytest.mark.parametrize("make,reason", [
    (lambda: FakeSession(raise_on=requests.ConnectionError("down https://secret")), "unreachable"),
    (lambda: FakeSession(raise_on=requests.Timeout("slow")), "unreachable"),
    (lambda: FakeSession(init_status=503), "HTTP 503"),
    (lambda: FakeSession(tool_status=429), "HTTP 429"),
    (lambda: FakeSession(routes={**ROUTES, "cm_get_stock_quote": "not a dict"}), "unexpected tool result"),
])
def test_every_failure_becomes_unavailable_without_leaking_text(make, reason):
    with pytest.raises(NseUnavailable, match=reason) as caught:
        NseMcpClient(session=make()).call("cmmkt", "cm_get_stock_quote", {"symbol": "RELIANCE"})
    assert "secret" not in str(caught.value)


def test_jsonrpc_errors_error_flags_and_garbage_are_unavailable():
    class Odd(FakeSession):
        def __init__(self, kind):
            super().__init__()
            self.kind = kind

        def post(self, url, data=None, headers=None, timeout=None, allow_redirects=None):
            body = json.loads(data)
            if body.get("method") == "tools/call":
                if self.kind == "rpc_error":
                    return FakeResponse(sse({"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": "internal secret detail"}}))
                if self.kind == "is_error":
                    return FakeResponse(sse(tool_result({"x": 1}, error=True)))
                if self.kind == "garbage":
                    return FakeResponse("data: {not json")
                if self.kind == "empty":
                    return FakeResponse("")
            return super().post(url, data, headers, timeout, allow_redirects)
    for kind in ("rpc_error", "is_error", "garbage", "empty"):
        with pytest.raises(NseUnavailable) as caught:
            NseMcpClient(session=Odd(kind)).call("cmmkt", "cm_get_stock_quote", {"symbol": "RELIANCE"})
        assert "secret detail" not in str(caught.value)


# ---------------------------------------------------------------- comparison arithmetic

def test_daily_close_comparison_by_hand():
    yahoo = [{"date": "2026-11-13", "close": 1340.0}, {"date": "2026-11-16", "close": 1344.9}, {"date": "2026-11-12", "close": 1300.0}]
    nse = [{"date": "2026-11-13", "close": 1340.0}, {"date": "2026-11-16", "close": 1344.8}, {"date": "2026-11-14", "close": 1342.0}]
    result = nc.compare_daily_closes(yahoo, nse)
    assert result["compared"] == 2 and result["within_tolerance"] == 2 and result["outside_tolerance"] == 0  # 1344.9 vs 1344.8 is 0.007%
    by_date = {r["date"]: r for r in result["differences"]}
    assert by_date["2026-11-13"]["difference"] == 0 and by_date["2026-11-13"]["within_tolerance"] is True
    assert by_date["2026-11-16"]["difference"] == pytest.approx(0.1) and by_date["2026-11-16"]["difference_pct"] == pytest.approx(0.1 / 1344.8 * 100)
    assert result["nse_dates_missing_in_yahoo"] == ["2026-11-14"] and result["yahoo_dates_missing_in_nse"] == []  # 11-12 is before NSE's window


def test_a_close_outside_tolerance_is_reported_not_corrected():
    result = nc.compare_daily_closes([{"date": "2026-11-16", "close": 1400.0}], [{"date": "2026-11-16", "close": 1344.8}])
    assert result["outside_tolerance"] == 1 and result["differences"][0]["within_tolerance"] is False
    assert result["max_abs_difference_pct"] == pytest.approx(55.2 / 1344.8 * 100)
    assert "adjustment-basis" in result["note"]


def test_latest_quote_comparison_names_both_clocks_and_the_expected_gap():
    quote = nc.fetch_nse_quote(NseMcpClient(session=FakeSession()), "RELIANCE.NS")
    assert quote == {"price": 1368.3, "previous_close": 1344.8, "nse_timestamp": "2026-11-17 15:10:11", "updated_at": "2026-11-17T09:41:11Z"}
    near = nc.compare_latest(1367.0, "2026-11-17T03:45:00", quote)
    assert near["difference"] == pytest.approx(-1.3) and near["difference_pct"] == pytest.approx(-1.3 / 1368.3 * 100)
    assert near["within_tolerance"] is True and "Different clocks" in near["note"]
    far = nc.compare_latest(1400.0, "x", quote)
    assert far["within_tolerance"] is False


def test_indices_and_stocks_map_to_the_right_nse_names_and_tools():
    session = FakeSession()
    client = NseMcpClient(session=session)
    assert nc.fetch_nse_quote(client, "^NSEI")["price"] == 25411.65
    assert nc.fetch_nse_closes(client, "^NSEI")[-1] == {"date": "2026-11-16", "close": 25291.1}
    assert nc.fetch_nse_closes(client, "RELIANCE.NS")[0] == {"date": "2026-11-13", "close": 1340.0}
    calls = [c["body"]["params"] for c in session.calls if c["body"].get("method") == "tools/call"]
    assert {"name": "cm_get_index_quote", "arguments": {"indexName": "NIFTY 50"}} in calls
    assert {"name": "get_index_history", "arguments": {"indexName": "NIFTY 50", "months": 1}} in calls
    assert {"name": "get_stock_history", "arguments": {"symbol": "RELIANCE", "months": 1}} in calls
    assert nc.nse_name("^NSEBANK") == ("index", "NIFTY BANK") and nc.nse_name("M&M.NS") == ("stock", "M&M")


@pytest.mark.parametrize("payload", [{}, {"stock": "x"}, {"stock": {"lastTradedPrice": "1368"}}, {"stock": {"lastTradedPrice": float("nan")}}])
def test_unrecognised_quote_shapes_are_unavailable(payload):
    session = FakeSession(routes={**ROUTES, "cm_get_stock_quote": payload})
    with pytest.raises(NseUnavailable, match="shape not recognised"):
        nc.fetch_nse_quote(NseMcpClient(session=session), "RELIANCE.NS")


@pytest.mark.parametrize("payload", [{}, {"data": []}, {"data": [{"date": "2026-11-13"}]}, {"data": [{"date": "13-11", "close": 1}]}])
def test_unrecognised_history_shapes_are_unavailable(payload):
    session = FakeSession(routes={**ROUTES, "get_stock_history": payload})
    with pytest.raises(NseUnavailable):
        nc.fetch_nse_closes(NseMcpClient(session=session), "RELIANCE.NS")


# ---------------------------------------------------------------- the runner and the command line

def yahoo_stub(symbol):
    return frame([("2026-11-13", 1340.0), ("2026-11-16", 1344.8), ("2026-11-17", 1367.0)])


def test_runner_reports_differences_and_never_changes_displayed_data():
    report = nc.run_crosscheck(["RELIANCE.NS"], is_enabled=True, client=NseMcpClient(session=FakeSession()), yahoo_fetch=yahoo_stub)
    assert report["status"] == "compared" and report["displayed_data_changed"] is False and report["banner"] == nc.BANNER
    entry = report["symbols"]["RELIANCE.NS"]
    assert entry["status"] == "compared" and entry["latest_quote"]["yahoo_price"] == 1367.0
    assert entry["daily_closes"]["compared"] == 2 and entry["daily_closes"]["within_tolerance"] == 2
    assert report["source"]["key_required"] is False and report["network_calls_made"] > 0
    assert any("NSE's own terms" in text for text in report["limitations"])


def test_an_unreachable_endpoint_is_reported_as_unavailable_not_an_error():
    session = FakeSession(raise_on=requests.ConnectionError("no route"))
    report = nc.run_crosscheck(["RELIANCE.NS", "^NSEI"], is_enabled=True, client=NseMcpClient(session=session), yahoo_fetch=yahoo_stub)
    assert report["status"] == "unavailable"
    for entry in report["symbols"].values():
        assert entry["status"] == "unavailable" and entry["latest_quote"]["status"] == "unavailable"
        assert "unreachable" in entry["latest_quote"]["reason"]
    assert report["displayed_data_changed"] is False


def test_partial_availability_and_a_failing_yahoo_side_are_both_reported():
    only_history = FakeSession(routes={**ROUTES, "cm_get_stock_quote": {}})
    report = nc.run_crosscheck(["RELIANCE.NS"], is_enabled=True, client=NseMcpClient(session=only_history), yahoo_fetch=yahoo_stub)
    entry = report["symbols"]["RELIANCE.NS"]
    assert entry["latest_quote"]["status"] == "unavailable" and entry["daily_closes"]["compared"] == 2 and entry["status"] == "compared"
    broken = nc.run_crosscheck(["RELIANCE.NS"], is_enabled=True, client=NseMcpClient(session=FakeSession()),
                               yahoo_fetch=lambda s: (_ for _ in ()).throw(ConnectionError("https://secret")))
    assert broken["symbols"]["RELIANCE.NS"]["reason"] == "Yahoo side failed: ConnectionError" and "secret" not in json.dumps(broken)


def load_cli():
    spec = importlib.util.spec_from_file_location("check_nse_crosscheck_cli", ROOT / "scripts" / "check_nse_crosscheck.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_is_off_without_the_flag_and_writes_a_not_run_record(tmp_path, monkeypatch, capsys, no_network):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "not run: NSE cross-check is off" in out and "No network call was made" in out
    record = json.loads(next((tmp_path / "artifacts" / "nse_crosscheck").glob("*/result.json")).read_text())
    assert record["status"] == "not run: NSE cross-check is off" and record["network_calls_made"] == 0 and no_network == []


def test_cli_enabled_runs_and_prints_each_symbol_and_the_banner(tmp_path, monkeypatch, capsys):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "NseMcpClient", lambda max_requests: NseMcpClient(session=FakeSession(), max_requests=max_requests))
    real = nc.run_crosscheck
    monkeypatch.setattr(cli, "run_crosscheck", lambda *a, **k: real(*a, **{**k, "yahoo_fetch": yahoo_stub}))
    assert cli.main(["--enable", "--symbols", "RELIANCE.NS"]) == 0
    out = capsys.readouterr().out
    assert nc.BANNER in out and "RELIANCE.NS: compared" in out and "yahoo 1367.00 vs NSE 1368.30" in out and "Overall: compared" in out


def test_cli_with_an_unreachable_endpoint_exits_zero_with_unavailable(tmp_path, monkeypatch, capsys):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "NseMcpClient", lambda max_requests: NseMcpClient(session=FakeSession(raise_on=requests.ConnectionError("x")), max_requests=max_requests))
    real = nc.run_crosscheck
    monkeypatch.setattr(cli, "run_crosscheck", lambda *a, **k: real(*a, **{**k, "yahoo_fetch": yahoo_stub}))
    assert cli.main(["--enable", "--symbols", "RELIANCE.NS"]) == 0
    assert "Overall: unavailable" in capsys.readouterr().out
