"""The chart page must not depend on an external script host.

Lightweight Charts 4.2.2 (Apache-2.0, TradingView) is vendored under web/vendor so a venue network failure cannot break the
chart. These tests check the page, the loader, the vendored file's identity, its licence and attribution, and that the app
serves it. They do not render a chart; the browser walkthrough does that.
"""
import hashlib
import re
from pathlib import Path

from test_ui_polish import asgi_get  # the same no-network ASGI helper

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
LIBRARY = WEB / "vendor" / "lightweight-charts-4.2.2.standalone.production.js"
LIBRARY_SHA256 = "7fc4e4e90feeb01c6f688fe2b99fc5a522efbd4b6b85925d92084b016d89a52b"


def test_no_script_or_stylesheet_in_the_app_loads_from_another_host():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    external = re.findall(r"""<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["'](https?://[^"']+)""", page, re.I)
    assert not external, f"index.html loads from another host: {external}"
    for path in WEB.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"""\.src\s*=\s*['"]https?://""", text), f"{path.name} injects a script from another host"
        assert not re.search(r"""importScripts\(\s*['"]https?://""", text), path.name
    loader = (WEB / "chart-library.js").read_text(encoding="utf-8")
    assert "unpkg.com" not in loader and "script.src='/assets/vendor/lightweight-charts-4.2.2.standalone.production.js'" in loader


def test_the_vendored_library_is_the_pinned_unmodified_file_with_its_licence_and_attribution():
    data = LIBRARY.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LIBRARY_SHA256, "the vendored file was modified or replaced"
    head = data[:400].decode("utf-8")
    assert "TradingView Lightweight Charts" in head and "v4.2.2" in head and "Apache License 2.0" in head
    licence = (WEB / "vendor" / "LICENSE-lightweight-charts-Apache-2.0.txt").read_text(encoding="utf-8")
    assert "Apache License" in licence and "Version 2.0" in licence
    notice = (WEB / "vendor" / "NOTICE-lightweight-charts.txt").read_text(encoding="utf-8")
    assert "TradingView, Inc." in notice and LIBRARY_SHA256 in notice and "4.2.2" in notice and "logo" in notice.lower()


def test_the_app_serves_the_vendored_library_without_caching():
    status, headers = asgi_get("/assets/vendor/lightweight-charts-4.2.2.standalone.production.js")
    assert status == 200 and headers["cache-control"] == "no-store"
    assert int(headers["content-length"]) == LIBRARY.stat().st_size
    assert asgi_get("/assets/vendor/LICENSE-lightweight-charts-Apache-2.0.txt")[0] == 200
    assert asgi_get("/")[0] == 200
