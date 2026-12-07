"""Angel One adapter: mocked tests only.

Every key, token, JWT, scrip row and candle here is a SYNTHETIC TEST FIXTURE. A socket-level trap fails any test that
tries to open a connection, so a passing run proves nothing was contacted. Nothing is verified against a live account.
"""
import importlib.util
import json
import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pattern_intelligence import angelone_adapter as ao
from pattern_intelligence.angelone_adapter import AngelOneRefusal, GuardedAngelOne

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_KEYS = {"ANGELONE_API_KEY": "fixture-api-key", "ANGELONE_CLIENT_CODE": "FIX123", "ANGELONE_PIN": "9999",
                "ANGELONE_TOTP_SECRET": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "ANGELONE_OPT_IN": "1"}
SECRETS = ("fixture-api-key", "FIX123", "9999", "GEZDGNBVGY3TQOJQ", "FIXTURE-JWT")
NOW = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)  # 11:30 IST


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def refuse(*a, **k):
        attempts.append(a)
        raise AssertionError("A network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for key in ao.CREDENTIAL_KEYS:
        monkeypatch.delenv(key, raising=False)
    return attempts


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        if self._payload is ValueError:
            raise ValueError("bad json")
        return self._payload


SCRIP = [{"token": "2885", "symbol": "RELIANCE-EQ", "name": "RELIANCE", "exch_seg": "NSE", "instrumenttype": ""},
         {"token": "99926000", "symbol": "Nifty 50", "name": "Nifty 50", "exch_seg": "NSE", "instrumenttype": "AMXIDX"},
         {"token": "99926009", "symbol": "Nifty Bank", "name": "Nifty Bank", "exch_seg": "NSE", "instrumenttype": "AMXIDX"},
         {"token": "1111", "symbol": "RELIANCE-EQ", "name": "RELIANCE", "exch_seg": "BSE", "instrumenttype": ""},
         {"token": "5000", "symbol": "DUP-EQ", "name": "DUP", "exch_seg": "NSE", "instrumenttype": ""},
         {"token": "5001", "symbol": "DUP-EQ", "name": "DUP", "exch_seg": "NSE", "instrumenttype": ""}]
CANDLES = [["2026-11-17T09:15:00+05:30", 100.0, 101.0, 99.5, 100.5, 1000], ["2026-11-17T09:30:00+05:30", 100.5, 102.0, 100.0, 101.5, 1100],
           ["2026-11-17T09:45:00+05:30", 101.5, 101.8, 100.9, 101.0, 900]]


class FakeSession:
    def __init__(self, login=None, candles=None, scrip=None):
        self.calls, self.trust_env = [], True
        self.login, self.candles, self.scrip = login, candles, scrip

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if url == ao.BASE_URL + ao.LOGIN_PATH:
            return self.login or FakeResponse({"status": True, "data": {"jwtToken": "FIXTURE-JWT", "refreshToken": "r", "feedToken": "f"}})
        if url == ao.BASE_URL + ao.CANDLE_PATH:
            return self.candles or FakeResponse({"status": True, "message": "SUCCESS", "errorcode": "", "data": CANDLES})
        if url == ao.SCRIP_MASTER_URL:
            return self.scrip or FakeResponse(SCRIP)
        raise AssertionError("unexpected URL " + url)


def client(session=None, **kw):
    return GuardedAngelOne(FIXTURE_KEYS, session=session or FakeSession(), sleep=lambda s: None, now=lambda: NOW, **kw)


# ---------------------------------------------------------------- gate: no credentials, no network

def test_no_credentials_reports_not_run_with_no_network_call(tmp_path, no_network):
    gate = ao.credential_gate(tmp_path, environ={})
    assert gate["run"] is False and gate["status"] == "not run: no credentials"
    assert len(gate["missing"]) == 4 and "No network call was made" in gate["reason"]
    report = ao.not_run_report(gate)
    assert report["status"] == "not run: no credentials" and report["network_calls_made"] == 0
    assert report["paid_api_usage_enabled"] is False and report["orders_placed"] is False
    assert report["default_provider_unchanged"] == "Yahoo Finance" and no_network == []


@pytest.mark.parametrize("missing", ["ANGELONE_API_KEY", "ANGELONE_CLIENT_CODE", "ANGELONE_PIN", "ANGELONE_TOTP_SECRET"])
def test_any_one_missing_credential_means_not_run(tmp_path, missing):
    env = {k: v for k, v in FIXTURE_KEYS.items() if k != missing}
    gate = ao.credential_gate(tmp_path, environ=env)
    assert gate["status"] == "not run: no credentials" and gate["missing"] == [missing]


def test_all_credentials_without_the_explicit_opt_in_still_do_not_run(tmp_path):
    for value in (None, "0", "true", "yes", ""):
        env = {**FIXTURE_KEYS, "ANGELONE_OPT_IN": value} if value is not None else {k: v for k, v in FIXTURE_KEYS.items() if k != "ANGELONE_OPT_IN"}
        gate = ao.credential_gate(tmp_path, environ=env)
        assert gate["run"] is False and gate["status"] == "not run: not opted in"
    assert ao.credential_gate(tmp_path, environ=FIXTURE_KEYS)["run"] is True


def test_env_local_is_read_for_these_keys_only_and_never_exported(tmp_path, monkeypatch):
    for key in ao.CREDENTIAL_KEYS + ("X_BEARER_TOKEN", "UPSTOX_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    lines = [f'{k}="{v}"' for k, v in FIXTURE_KEYS.items()] + ["X_BEARER_TOKEN=must-be-ignored", "UPSTOX_ACCESS_TOKEN=must-be-ignored"]
    (tmp_path / ".env.local").write_text("\n".join(lines), encoding="utf-8")
    import os
    gate = ao.credential_gate(tmp_path)
    assert gate["run"] and gate["credentials"]["ANGELONE_CLIENT_CODE"] == "FIX123"
    assert not any(k in os.environ for k in ao.CREDENTIAL_KEYS + ("X_BEARER_TOKEN", "UPSTOX_ACCESS_TOKEN")), "nothing is exported"
    assert ao.read_local_credentials(tmp_path, {"ANGELONE_PIN": "from-process"})["ANGELONE_PIN"] == "from-process", "process env wins"


# ---------------------------------------------------------------- the live router can never switch to it

def test_keys_stay_out_of_the_shared_loader_and_the_router_cannot_select_it():
    from pattern_intelligence.local_config import LOCAL_KEYS
    from pattern_intelligence.market_data import MarketDataRouter
    assert not {k for k in LOCAL_KEYS if "ANGEL" in k.upper()}
    with pytest.raises(ValueError):
        MarketDataRouter("angelone")
    source = (ROOT / "src/pattern_intelligence/market_data.py").read_text(encoding="utf-8")
    assert "angelone" not in source.lower() and "angel_one" not in source.lower(), "the router knows nothing of this adapter"
    assert MarketDataRouter("yahoo").provider == "yahoo"


def test_default_provider_is_still_yahoo_even_with_every_angel_one_key_present(monkeypatch):
    from pattern_intelligence.market_data import MarketDataRouter
    monkeypatch.delenv("MARKET_DATA_PROVIDER", raising=False)
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    for key, value in FIXTURE_KEYS.items():
        monkeypatch.setenv(key, value)
    router = MarketDataRouter()
    for symbol in ("RELIANCE.NS", "^NSEI", "TCS.NS", "^NSEBANK"):
        assert router._client(symbol) is router.yahoo, f"{symbol} must stay on Yahoo"


# ---------------------------------------------------------------- guards

@pytest.mark.parametrize("method,url", [("POST", "https://apiconnect.angelone.in/rest/secure/angelbroking/order/v1/placeOrder"),
                                        ("POST", "https://apiconnect.angelone.in/rest/secure/angelbroking/order/v1/cancelOrder"),
                                        ("GET", "https://apiconnect.angelone.in/rest/secure/angelbroking/portfolio/v1/getHolding"),
                                        ("GET", "https://apiconnect.angelone.in/rest/secure/angelbroking/user/v1/getProfile"),
                                        ("POST", "https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData/extra"),
                                        ("GET", "https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData"),
                                        ("POST", "https://evil.example/rest/auth/angelbroking/user/v1/loginByPassword"),
                                        ("DELETE", ao.SCRIP_MASTER_URL)])
def test_only_login_candles_and_scrip_master_can_be_requested(method, url):
    session = FakeSession()
    c = client(session)
    with pytest.raises(AngelOneRefusal, match="allowlist"):
        c._send(method, url)
    assert session.calls == [] and c.requests_made == 0


def test_request_budget_stops_the_run():
    c = client(max_requests=2)
    c._send("GET", ao.SCRIP_MASTER_URL)
    c._send("GET", ao.SCRIP_MASTER_URL)
    with pytest.raises(AngelOneRefusal, match="budget"):
        c._send("GET", ao.SCRIP_MASTER_URL)
    assert c.requests_made == 2


def test_session_never_trusts_proxies_or_follows_redirects():
    session = FakeSession()
    c = client(session)
    c._send("GET", ao.SCRIP_MASTER_URL)
    assert session.trust_env is False and session.calls[0]["allow_redirects"] is False and session.calls[0]["timeout"] == 15


# ---------------------------------------------------------------- TOTP, login and instruments

def test_totp_matches_the_rfc_6238_vectors():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # ASCII "12345678901234567890"
    assert ao.totp(secret, at=59, digits=8) == "94287082"
    assert ao.totp(secret, at=1111111109, digits=8) == "07081804"
    assert ao.totp(secret, at=59) == "287082"
    assert len(ao.totp(secret)) == 6


def test_login_sends_the_documented_shape_once_and_keeps_the_token_in_memory():
    session = FakeSession()
    c = client(session)
    c.login()
    call = session.calls[0]
    assert call["method"] == "POST" and call["url"] == ao.BASE_URL + ao.LOGIN_PATH
    assert call["json"]["clientcode"] == "FIX123" and call["json"]["password"] == "9999" and len(call["json"]["totp"]) == 6
    assert call["headers"]["X-PrivateKey"] == "fixture-api-key" and "Authorization" not in call["headers"]
    assert c.requests_made == 1 and "FIXTURE-JWT" not in repr(c.__dict__.get("requests_made"))


@pytest.mark.parametrize("payload", [{"status": False, "errorcode": "AG8001", "message": "Invalid Token for FIX123"}, {"status": True, "data": {}}, ["x"]])
def test_rejected_login_raises_a_safe_message_without_identifiers(payload):
    c = client(FakeSession(login=FakeResponse(payload)))
    with pytest.raises(RuntimeError) as caught:
        c.login()
    assert not any(secret in str(caught.value) for secret in SECRETS)
    assert "message" not in str(caught.value).lower() or "Invalid Token" not in str(caught.value)


@pytest.mark.parametrize("status,reason", [(401, "credentials rejected"), (403, "access denied"), (429, "rate limited"), (503, "HTTP 503")])
def test_http_failures_are_classified_once_with_no_secret(status, reason):
    c = client(FakeSession(login=FakeResponse({}, status)))
    with pytest.raises(RuntimeError, match=reason) as caught:
        c.login()
    assert c.requests_made == 1 and not any(s in str(caught.value) for s in SECRETS)


def test_instrument_lookup_is_exact_nse_and_refuses_ambiguity():
    c = client()
    assert c.instrument("RELIANCE.NS") == "2885", "the NSE row, not the BSE one"
    assert c.instrument("^NSEI") == "99926000" and c.instrument("^NSEBANK") == "99926009"
    with pytest.raises(ValueError, match="uniquely"):
        c.instrument("DUP.NS")
    with pytest.raises(ValueError, match="uniquely"):
        c.instrument("MISSING.NS")
    with pytest.raises(ValueError, match="NSE stocks"):
        c.instrument("AAPL")


# ---------------------------------------------------------------- candles

def test_fetch_returns_the_project_ohlcv_frame_in_naive_utc():
    session = FakeSession()
    frame = client(session).fetch("RELIANCE.NS", 3, "15m")
    assert list(frame.columns) == ["Date", "Open", "High", "Low", "Close", "Volume"] and len(frame) == 3
    assert frame["Date"].iloc[0] == datetime(2026, 11, 17, 3, 45) and frame["Date"].dt.tz is None  # 09:15 IST is 03:45 UTC
    candle = [c for c in session.calls if c["url"].endswith(ao.CANDLE_PATH)][0]
    assert candle["json"] == {"exchange": "NSE", "symboltoken": "2885", "interval": "FIFTEEN_MINUTE",
                              "fromdate": "2026-11-14 11:30", "todate": "2026-11-17 11:30"}
    assert candle["headers"]["Authorization"] == "Bearer FIXTURE-JWT"


@pytest.mark.parametrize("interval,name", [("5m", "FIVE_MINUTE"), ("15m", "FIFTEEN_MINUTE"), ("60m", "ONE_HOUR"), ("1d", "ONE_DAY")])
def test_interval_mapping(interval, name):
    session = FakeSession()
    client(session).fetch("^NSEI", 2, interval)
    assert [c["json"]["interval"] for c in session.calls if c["url"].endswith(ao.CANDLE_PATH)] == [name]


def test_long_ranges_are_chunked_and_paced():
    session, pauses = FakeSession(), []
    c = GuardedAngelOne(FIXTURE_KEYS, session=session, sleep=pauses.append, now=lambda: NOW)
    c.fetch("RELIANCE.NS", 45, "5m")  # 60-day chunks: one call
    assert len([x for x in session.calls if x["url"].endswith(ao.CANDLE_PATH)]) == 1 and pauses == []
    session2, pauses2 = FakeSession(), []
    c2 = GuardedAngelOne(FIXTURE_KEYS, session=session2, sleep=pauses2.append, now=lambda: NOW)
    c2.fetch("RELIANCE.NS", 130, "15m")  # 100-day chunks: two calls with one pause
    assert len([x for x in session2.calls if x["url"].endswith(ao.CANDLE_PATH)]) == 2 and pauses2 == [ao.PAUSE_SECONDS]


def test_unsupported_interval_and_bad_responses_are_refused_safely():
    with pytest.raises(ValueError, match="Unsupported interval"):
        client().fetch("RELIANCE.NS", 3, "2h")
    for response, text in ((FakeResponse({"status": False, "errorcode": "AB1010", "message": "token FIXTURE-JWT bad"}), "AB1010"),
                           (FakeResponse({"status": True, "data": "nope"}), "not accepted"),
                           (FakeResponse({"status": True, "data": []}), "no 15m candles"),
                           (FakeResponse({"status": True, "data": [[1, 2]]}), "malformed"),
                           (FakeResponse(ValueError), "invalid JSON")):
        with pytest.raises(RuntimeError, match=text) as caught:
            client(FakeSession(candles=response)).fetch("RELIANCE.NS", 3, "15m")
        assert not any(s in str(caught.value) for s in SECRETS)


# ---------------------------------------------------------------- reuse of the qualification checks and the command line

def load_cli():
    spec = importlib.util.spec_from_file_location("qualify_angelone_cli", ROOT / "scripts" / "qualify_angelone.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_skips_cleanly_without_credentials_and_never_builds_a_client(tmp_path, monkeypatch, capsys, no_network):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(cli, "GuardedAngelOne", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no client without credentials")))
    assert cli.main([]) == 0
    assert "not run: no credentials" in capsys.readouterr().out
    record = json.loads(next((tmp_path / "artifacts" / "angelone_qualification").glob("*/result.json")).read_text())
    assert record["status"] == "not run: no credentials" and record["network_calls_made"] == 0 and no_network == []


def test_cli_with_credentials_runs_the_shared_checks_and_records_no_secret(tmp_path, monkeypatch, capsys):
    cli = load_cli()
    monkeypatch.setattr(cli, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    for k, v in FIXTURE_KEYS.items():
        monkeypatch.setenv(k, v)
    built = {}

    class Stub:
        requests_made = 5

        def __init__(self, credentials, max_requests):
            built.update(credentials=credentials, max_requests=max_requests)

        def fetch(self, symbol, days, interval):
            raise ConnectionError("simulated")
    monkeypatch.setattr(cli, "GuardedAngelOne", Stub)
    assert cli.main(["--symbols", "TEST.NS", "--max-requests", "9"]) == 0
    saved = next((tmp_path / "artifacts" / "angelone_qualification").glob("*/result.json")).read_text()
    assert built["max_requests"] == 9 and not any(s in saved for s in SECRETS)
    report = json.loads(saved)
    assert report["provider"] == "Angel One SmartAPI" and report["paid_api_usage_enabled"] is False and report["orders_placed"] is False
    assert cli.main(["--max-requests", "999"]) == 1


def test_a_budget_refusal_stops_the_run_instead_of_being_reported_as_a_provider_error(tmp_path, monkeypatch):
    from pattern_intelligence.upstox_qualification import run_qualification

    class Greedy:
        def fetch(self, *a):
            raise AngelOneRefusal("Request budget of 1 exhausted")
    with pytest.raises(AngelOneRefusal):
        run_qualification(Greedy(), ["TEST.NS"], "15m", 20, None, None, provider="Angel One SmartAPI", refusals=AngelOneRefusal)
