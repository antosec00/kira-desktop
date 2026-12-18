"""The Canvas never starts Chromium without its sandbox (A2, controllo del 17/12).

The HTML of a Canvas artifact is written by the model. If the sandbox cannot
start, the image and the interactive preview are not made: the static preview
stays, and the interactive one says why, with the integrated browser's message.
"""

from __future__ import annotations

import asyncio
import types

import pytest

import kira.service.canvas as canvas_module
import kira.ui.canvas_controller as controller_module
from kira.ui.service_errors import browser_error_summary

SANDBOX_FAILURE = ("BrowserType.launch: Target page, context or browser has been closed\n"
                   "[pid=1][err] FATAL: zygote_host_impl_linux.cc: No usable sandbox! "
                   "Failed to move to new namespace")
OTHER_FAILURE = "BrowserType.launch: Executable doesn't exist at /nowhere/chrome"


class SyncChromium:
    def __init__(self, launches, failure):
        self.launches, self.failure = launches, failure

    def launch(self, **options):
        self.launches.append(options.get("chromium_sandbox"))
        raise RuntimeError(self.failure)


def fake_sync_playwright(launches, failure):
    class Manager:
        def __enter__(self):
            return types.SimpleNamespace(chromium=SyncChromium(launches, failure))

        def __exit__(self, *exc):
            return False

    return lambda: Manager()


@pytest.mark.parametrize("failure", [SANDBOX_FAILURE, OTHER_FAILURE], ids=["sandbox", "other"])
def test_the_png_preview_never_retries_without_the_sandbox(tmp_path, monkeypatch, failure):
    import playwright.sync_api

    exe = tmp_path / "chrome"
    exe.write_text("")
    html = tmp_path / "a.html"
    html.write_text("<p>x</p>")
    launches: list[object] = []
    monkeypatch.setattr(canvas_module, "find_chromium_executable", lambda data_dir=None: exe)
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", fake_sync_playwright(launches, failure))
    assert canvas_module.render_html_with_chromium_sync(html, tmp_path / "a.png") is False
    assert launches == [True]
    assert not (tmp_path / "a.png").exists()


class AsyncChromium:
    def __init__(self, launches, failure):
        self.launches, self.failure = launches, failure

    async def launch(self, **options):
        self.launches.append(options.get("chromium_sandbox"))
        raise RuntimeError(self.failure)


def fake_async_playwright(launches, failure):
    class Manager:
        async def __aenter__(self):
            return types.SimpleNamespace(chromium=AsyncChromium(launches, failure))

        async def __aexit__(self, *exc):
            return False

    return lambda: Manager()


class Signal:
    def __init__(self):
        self.values = []

    def emit(self, value=None):
        self.values.append(value)


@pytest.mark.parametrize(("failure", "notice"), [
    (SANDBOX_FAILURE, ["browser_sandbox_unavailable"]),
    (OTHER_FAILURE, []),
], ids=["sandbox", "other"])
def test_the_live_preview_never_retries_without_the_sandbox(tmp_path, monkeypatch, failure, notice):
    import playwright.async_api

    exe = tmp_path / "chrome"
    exe.write_text("")
    launches: list[object] = []
    monkeypatch.setattr(controller_module, "find_chromium_executable", lambda data_dir=None: exe)
    monkeypatch.setattr(playwright.async_api, "async_playwright", fake_async_playwright(launches, failure))
    owner = types.SimpleNamespace(liveFramePushed=Signal(), liveUnavailable=Signal())
    stream = controller_module._LiveCanvasStream(owner)
    asyncio.run(stream._async_loop())
    assert launches == [True]
    assert owner.liveUnavailable.values == notice

    # After a sandbox failure the stream does not start Chromium again for every
    # change of the pane: the static preview stays.
    started = []
    monkeypatch.setattr(stream, "_ensure_thread", lambda: started.append(True))
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
    stream.start_or_update(str(tmp_path / "a.html"), 720, 480)
    assert started == ([] if notice else [True])


def test_the_canvas_shows_the_browser_message_when_the_sandbox_is_unavailable(qapp, tmp_path):
    from PySide6.QtCore import QCoreApplication, QEvent

    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    try:
        canvas = view.canvas
        canvas.liveUnavailable.emit("browser_sandbox_unavailable")
        QCoreApplication.processEvents()
        expected = browser_error_summary("browser_sandbox_unavailable")
        assert expected and "sandbox" in expected
        assert canvas.error == expected
    finally:
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
