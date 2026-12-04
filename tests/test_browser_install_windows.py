"""On Windows Kira downloads Chromium itself and keeps it only with the pinned SHA-256."""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import threading
import zipfile
from pathlib import Path

import pytest

from kira.domain.contracts import KiraError
from kira.tools import browser_install
from kira.tools.browser import engine_available

ROOT = Path(__file__).resolve().parents[1]


def playwright_package(root: Path, version: str = "999.0.0.1", revision: str = "4242") -> Path:
    package = root / "playwright"
    (package / "driver/package").mkdir(parents=True)
    (package / "driver/package/browsers.json").write_text(json.dumps(
        {"browsers": [{"name": "chromium", "revision": revision, "browserVersion": version}]}))
    return package


def chromium_zip(path: Path, extra: dict[str, bytes] | None = None) -> str:
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("chrome-win64/chrome.exe", b"MZ synthetic chrome")
        bundle.writestr("chrome-win64/resources.pak", b"synthetic")
        for name, data in (extra or {}).items():
            bundle.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def server(tmp_path):
    """A local HTTP server for the synthetic archives; nothing leaves the machine."""
    served = tmp_path / "served"
    served.mkdir()
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass
    handler = functools.partial(Quiet, directory=str(served))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield served, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_the_pinned_chromium_is_the_one_of_the_locked_playwright():
    lock = (ROOT / "uv.lock").read_text()
    assert 'name = "playwright"\nversion = "1.65.3"' in lock
    # Playwright 1.65.3 drives Chrome for Testing 159.0.8154.6 (revision 1255); 156.0.8078.4
    # (Playwright 1.64.0) stays for installations that still carry the older Playwright.
    assert set(browser_install.WINDOWS_CHROMIUM_SHA256) == {"156.0.8078.4", "159.0.8154.6"}
    assert all(url.startswith("https://") for url in browser_install.WINDOWS_CHROMIUM_URLS)


def test_a_verified_archive_is_unpacked_with_playwright_markers(tmp_path, server, monkeypatch):
    served, base = server
    digest = chromium_zip(served / "chrome-win64.zip")
    monkeypatch.setitem(browser_install.WINDOWS_CHROMIUM_SHA256, "999.0.0.1", digest)
    engine = tmp_path / "browser-engine"
    engine.mkdir()
    (engine / "chromium-1000").mkdir()
    package = playwright_package(tmp_path)
    assert browser_install.install_windows_chromium(engine, package, urls=(base + "/chrome-win64.zip",)) == 0
    target = engine / "chromium-4242"
    assert (target / "chrome-win64/chrome.exe").read_bytes() == b"MZ synthetic chrome"
    assert (target / "INSTALLATION_COMPLETE").is_file() and (target / "DEPENDENCIES_VALIDATED").is_file()
    # Earlier revisions stay; no partial files remain.
    assert sorted(path.name for path in engine.iterdir()) == ["chromium-1000", "chromium-4242"]
    assert engine_available(engine) is False  # the real Playwright pins another revision


def test_a_wrong_digest_falls_back_and_then_installs_nothing(tmp_path, server, monkeypatch):
    served, base = server
    chromium_zip(served / "chrome-win64.zip")
    monkeypatch.setitem(browser_install.WINDOWS_CHROMIUM_SHA256, "999.0.0.1", "0" * 64)
    engine = tmp_path / "browser-engine"
    engine.mkdir()
    urls = (base + "/missing.zip", base + "/chrome-win64.zip")
    with pytest.raises(KiraError) as error:
        browser_install.install_windows_chromium(engine, playwright_package(tmp_path), urls=urls)
    assert error.value.code == "BROWSER_DOWNLOAD"
    assert "404" in str(error.value) and "does not match the pinned" in str(error.value)
    assert list(engine.iterdir()) == []


def test_an_archive_with_unexpected_paths_is_refused(tmp_path, server, monkeypatch):
    served, base = server
    digest = chromium_zip(served / "chrome-win64.zip", {"../outside.txt": b"escape"})
    monkeypatch.setitem(browser_install.WINDOWS_CHROMIUM_SHA256, "999.0.0.1", digest)
    engine = tmp_path / "browser-engine"
    engine.mkdir()
    with pytest.raises(KiraError, match="Unexpected file"):
        browser_install.install_windows_chromium(engine, playwright_package(tmp_path),
                                                 urls=(base + "/chrome-win64.zip",))
    assert list(engine.iterdir()) == [] and not (tmp_path / "outside.txt").exists()


def test_an_unpinned_chromium_is_never_downloaded(tmp_path):
    engine = tmp_path / "browser-engine"
    engine.mkdir()
    with pytest.raises(KiraError) as error:
        browser_install.install_windows_chromium(engine, playwright_package(tmp_path, version="1.0"),
                                                 urls=("http://127.0.0.1:9/never",))
    assert error.value.code == "BROWSER_ENGINE_UNVERIFIED"
