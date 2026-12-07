"""X readiness without activation.

Every test here is mock-only. The X token in these tests is a FIXTURE placeholder, not a credential. A socket-level trap
fails the test if anything even tries to open a connection, so a passing run proves the code made no network call.
Nothing reads `.env.local` or the real reviewed-accounts file, and nothing sets NEWS_ENABLE_X or X_API_SPEND_APPROVED
outside a test's own monkeypatched environment.
"""
import json
import shutil
import socket
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from pattern_intelligence.news import social
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.store import NewsStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_TOKEN = "fixture-token-not-a-credential"
X_VARIABLES = ["NEWS_ENABLE_X", "X_BEARER_TOKEN", "X_ALLOWED_ACCOUNTS", "X_API_SPEND_APPROVED", "X_REVIEWED_ACCOUNTS_FILE",
               "X_MAX_PAGES", "X_MAX_RESULTS_PER_PAGE"]
CONTROLS = {"NEWS_ENABLE_X": "opt_in", "X_BEARER_TOKEN": "token_configured", "X_API_SPEND_APPROVED": "spend_approved",
            "X_ALLOWED_ACCOUNTS": "allowlist_valid", "X_REVIEWED_ACCOUNTS_FILE": "review_manifest_valid"}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail on any attempt to open a socket, whatever library asks."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args)
        raise AssertionError("A network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for name in X_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return attempts


def configure(monkeypatch, tmp_path, **overrides):
    account = {"handle": "reviewed_source", "user_id": "12345678", "identity_source_url": "https://publisher.example/about",
               "reviewed_at_utc": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}
    manifest = tmp_path / "accounts.json"
    manifest.write_text(json.dumps({"accounts": [account]}), encoding="utf-8")
    values = {"NEWS_ENABLE_X": "1", "X_BEARER_TOKEN": FIXTURE_TOKEN, "X_ALLOWED_ACCOUNTS": "reviewed_source",
              "X_API_SPEND_APPROVED": "1", "X_REVIEWED_ACCOUNTS_FILE": str(manifest)}
    values.update(overrides)
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


# ---------------------------------------------------------------- disabled, setup-required and spend gate: no request

def test_default_install_is_disabled_and_makes_no_request(no_network):
    status = social.status()
    assert status["enabled"] is False and status["status"] == "setup_required"
    assert sorted(status["missing_controls"]) == sorted(CONTROLS.values()), "all five controls are missing by default"
    rows, meta = social.fetch_scoped_posts("RELIANCE.NS")
    assert rows == [] and meta["status"] == "setup_required" and meta["requests_made"] == 0 and meta["coverage_complete"] is False
    assert social.fetch_posts("RELIANCE.NS") == []
    assert no_network == []


@pytest.mark.parametrize("variable,control", list(CONTROLS.items()))
def test_each_missing_control_keeps_x_off_names_the_gap_and_makes_no_request(monkeypatch, tmp_path, no_network, variable, control):
    configure(monkeypatch, tmp_path, **{variable: None})
    status = social.status()
    assert status["enabled"] is False and control in status["missing_controls"]
    _, meta = social.fetch_scoped_posts("RELIANCE.NS")
    assert meta["status"] == "setup_required" and meta["requests_made"] == 0 and control in meta["missing_controls"]
    assert FIXTURE_TOKEN not in json.dumps(status) + json.dumps(meta)
    assert no_network == []


@pytest.mark.parametrize("value", [None, "0", "", "true", "yes", "TRUE", " 1"])
def test_spend_gate_needs_the_literal_one_and_nothing_else_counts(monkeypatch, tmp_path, no_network, value):
    configure(monkeypatch, tmp_path, X_API_SPEND_APPROVED=value)
    status = social.status()
    assert status["enabled"] is False and status["missing_controls"] == ["spend_approved"]
    assert social.fetch_scoped_posts("RELIANCE.NS")[1]["requests_made"] == 0
    assert no_network == []


@pytest.mark.parametrize("value", [None, "0", "true", "yes"])
def test_opt_in_needs_the_literal_one(monkeypatch, tmp_path, no_network, value):
    configure(monkeypatch, tmp_path, NEWS_ENABLE_X=value)
    assert social.status()["missing_controls"] == ["opt_in"] and social.fetch_scoped_posts("TCS.NS")[1]["requests_made"] == 0
    assert no_network == []


def test_unsupported_symbol_makes_no_request_even_when_fully_configured(monkeypatch, tmp_path, no_network):
    configure(monkeypatch, tmp_path)
    _, meta = social.fetch_scoped_posts("NOTASTOCK.NS")
    assert meta["status"] == "unsupported_symbol" and meta["requests_made"] == 0
    assert no_network == []


# ---------------------------------------------------------------- provider rejections: one request, safe classification

def reply(status, headers=None):
    return Mock(status_code=status, headers=headers or {}, json=Mock(return_value={}))


@pytest.mark.parametrize("code,kind", [(401, "credentials_rejected"), (402, "billing_or_quota_required"),
                                       (403, "entitlement_required"), (429, "rate_limited"), (400, "request_rejected"),
                                       (500, "provider_unavailable"), (503, "provider_unavailable")])
def test_provider_rejections_are_classified_once_without_retry_or_secret(monkeypatch, tmp_path, code, kind):
    configure(monkeypatch, tmp_path)
    session = Mock()
    session.get.return_value = reply(code, {"Retry-After": "1"})
    with pytest.raises(social.XFetchError) as caught:
        social.fetch_scoped_posts("INFY.NS", session=session)
    assert caught.value.kind == kind and session.get.call_count == 1, "no retry storm"
    assert FIXTURE_TOKEN not in str(caught.value) and FIXTURE_TOKEN not in repr(caught.value)
    assert 900 <= caught.value.retry_after_seconds <= 86400, "wait at least the shared refresh pause, never more than a day"


def test_rate_limit_reset_header_is_bounded(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    session = Mock()
    far = (datetime.now(timezone.utc) + timedelta(days=30)).timestamp()
    session.get.return_value = reply(429, {"x-rate-limit-reset": str(far)})
    with pytest.raises(social.XFetchError) as caught:
        social.fetch_scoped_posts("INFY.NS", session=session)
    assert caught.value.retry_after_seconds == 86400


@pytest.mark.parametrize("kind", ["credentials_rejected", "billing_or_quota_required", "entitlement_required", "rate_limited",
                                  "connection_unavailable", "provider_unavailable", "invalid_response"])
def test_service_stores_each_failure_as_a_plain_state_and_respects_the_shared_pause(monkeypatch, tmp_path, kind):
    configure(monkeypatch, tmp_path)
    monkeypatch.setattr("pattern_intelligence.news.service.registry", lambda: [])
    fetch = Mock(side_effect=social.XFetchError(kind, 1800))
    monkeypatch.setattr(social, "fetch_scoped_posts", fetch)
    service = NewsService(store=NewsStore(tmp_path / "news.sqlite3"), sentiment=Mock())
    first = service.refresh("INFY.NS")["x"]
    second = service.refresh("INFY.NS")["x"]
    assert first["status"] == kind
    assert second["status"] == first["status"] and fetch.call_count == 1, "the cooldown prevents a second paid search"
    assert FIXTURE_TOKEN not in json.dumps(first) + json.dumps(service._x_coverage("INFY.NS"))
    assert "last_success_at_utc" not in first, "a failed search must not look like a success"


# ---------------------------------------------------------------- the plain-language rendering of every state

def test_every_x_state_has_a_plain_message_in_the_reader():
    source = (ROOT / "web/news-reader.js").read_text(encoding="utf-8")
    for kind in ["rate_limited", "credentials_rejected", "entitlement_required", "billing_or_quota_required", "unavailable",
                 "partial_response", "unsupported_symbol", "waiting_for_search_slot", "connection_unavailable", "provider_unavailable",
                 "request_rejected", "invalid_response", "invalid_pagination"]:
        assert kind + ":'" in source, f"no plain message for {kind}"
    for control in CONTROLS.values():
        assert control + ":'" in source, f"no setup step for {control}"
    assert "X_SETUP.md" in source and "Keep credentials out of this page and chat" in source


# ---------------------------------------------------------------- secrets stay out of git

def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT.parent, capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT.parent / ".git").exists(), reason="needs a git checkout")
def test_local_credential_files_are_ignored_and_never_tracked():
    for path in ["technical-pattern-intelligence/.env.local", "technical-pattern-intelligence/.env",
                 "technical-pattern-intelligence/config/x-reviewed-accounts.local.json",
                 "technical-pattern-intelligence/config/nse-calendar.local.json"]:
        assert git("check-ignore", "-q", path).returncode == 0, f"{path} must be git-ignored"
    tracked = git("ls-files").stdout.splitlines()
    assert not [f for f in tracked if f.endswith(".env.local") or f.endswith("x-reviewed-accounts.local.json")]
    assert "technical-pattern-intelligence/.env.local.example" in tracked
    assert "technical-pattern-intelligence/config/x-reviewed-accounts.example.json" in tracked


def test_example_settings_ship_with_x_off_and_no_secret():
    example = (ROOT / ".env.local.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in example.splitlines() if "=" in line and not line.startswith("#"))
    assert values["NEWS_ENABLE_X"] == "0" and values["X_API_SPEND_APPROVED"] == "0"
    assert values["X_BEARER_TOKEN"] == "" and values["X_ALLOWED_ACCOUNTS"] == ""
    manifest = json.loads((ROOT / "config/x-reviewed-accounts.example.json").read_text(encoding="utf-8"))
    assert not social.reviewed_accounts(), "the example manifest must not be a usable account list"
    assert "bearer" not in json.dumps(manifest).lower()


def test_the_app_wide_settings_loader_only_knows_x_keys_and_never_exports_a_token(tmp_path):
    from pattern_intelligence.local_config import LOCAL_KEYS, load_local_settings
    assert LOCAL_KEYS == {"NEWS_ENABLE_X", "X_BEARER_TOKEN", "X_ALLOWED_ACCOUNTS", "X_API_SPEND_APPROVED",
                          "X_REVIEWED_ACCOUNTS_FILE", "X_MAX_PAGES", "X_MAX_RESULTS_PER_PAGE"}
    (tmp_path / ".env.local").write_text("X_BEARER_TOKEN=fixture-in-tmp\nUPSTOX_ACCESS_TOKEN=must-be-ignored\nPATH=ignored\n", encoding="utf-8")
    target = {}
    load_local_settings(tmp_path, target)
    assert target == {"X_BEARER_TOKEN": "fixture-in-tmp"}
