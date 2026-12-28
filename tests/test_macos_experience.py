"""Portable UI conventions and strictly unauthenticated, simulated public reads."""

from pathlib import Path
import json
import os
import sys
from types import SimpleNamespace

import httpx
import pytest
from PySide6.QtGui import QFontDatabase, QKeySequence

from kira.ui import preferences
from kira.ui.appearance import Appearance
from scripts import check_macos


def test_native_shortcuts_and_default_family(qapp):
    subject = SimpleNamespace(isMac=True)
    label = Appearance.shortcutLabel
    expected = QKeySequence("Ctrl+Shift+P").toString(QKeySequence.SequenceFormat.NativeText)
    assert label(subject, "Ctrl+Shift+P") == expected
    assert label(subject, "Cerca · Ctrl+Shift+P") == "Cerca · " + expected
    assert label(subject, "@") == "@"
    assert label(subject, "Esc") == "Esc"
    assert label(SimpleNamespace(isMac=False), "Ctrl+K") == "Ctrl+K"
    if sys.platform == "darwin":
        assert preferences.STYLE_DEFAULTS["ui_family"] == "system"
    else:
        assert preferences.STYLE_DEFAULTS["ui_family"] == "Noto Sans"


def test_restored_noto_preferences_use_the_mac_font_only_if_missing(qapp):
    example = {"ui_family": "Noto Sans", "content_family": "interface", "ui_style": "normal",
               "content_style": "normal"}
    mock = SimpleNamespace(isMac=True, style=example, _families=[], _config={"content_size": 14, "ui_size": 13})
    native = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    assert Appearance._font(mock, "ui").family() == native.family()
    assert Appearance._font(mock, "content").family() == native.family()
    mock._families = ["Noto Sans"]
    assert Appearance._font(mock, "ui").family() == "Noto Sans"
    assert example["ui_family"] == "Noto Sans"


def test_permissions_on_disposable_project_only(tmp_path):
    if sys.platform == "win32" or os.getuid() == 0:
        pytest.skip("Requires an unprivileged POSIX user")
    check_macos.check_access(tmp_path)


async def test_public_checks_require_opt_in_and_only_read_public_routes(tmp_path, monkeypatch):
    seen = []

    async def request(client, method, url, **kwargs):
        assert method == "GET"
        assert not kwargs.get("json")
        headers = httpx.Headers(kwargs["headers"])
        assert "Authorization" not in headers and "Cookie" not in headers
        assert url in {"https://kiradesktop.com/api/health", "https://kiradesktop.com/api/catalog-estimates",
                       "https://cloud.kiradesktop.com/health"}
        seen.append(url)
        result = {"ok": True, "status": "operational", "day": "2026-12-27",
                  "models": {"fixture": [1]}, "eco": [1, 1]}
        return httpx.Response(200, request=httpx.Request(method, url), json=result)

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    monkeypatch.delenv("KIRA_CLOUD_PORTAL_URL", raising=False)
    monkeypatch.delenv("KIRA_MAC_PUBLIC_CHECK", raising=False)
    app = Path(sys.executable).resolve().parent
    destination = tmp_path / "report.json"
    with pytest.raises(RuntimeError, match="explicitly"):
        await check_macos.public_checks(app, destination)
    assert not seen and not destination.exists()
    monkeypatch.setenv("KIRA_MAC_PUBLIC_CHECK", "1")
    await check_macos.public_checks(app, destination)
    assert len(set(seen)) == len(seen) == 3
    assert json.loads(destination.read_text()) == {"registry": 200, "estimates": 200, "gateway": 200}
