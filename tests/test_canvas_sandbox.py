"""The Canvas never starts Chromium without its sandbox (A2, controllo del 17/12).

The HTML of a Canvas artifact is written by the model. If the sandbox cannot
start, the image and the interactive preview are not made: the static preview
stays, and the interactive one says why, with the integrated browser's message.
"""

from __future__ import annotations

import asyncio
import base64
import types
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import MagicMock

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
    launches: list[object] = []
    monkeypatch.setattr(canvas_module, "find_chromium_executable", lambda data_dir=None: exe)
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", fake_sync_playwright(launches, failure))
    assert canvas_module.render_html_with_chromium_sync("<p>x</p>", tmp_path / "a.png") is False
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
    stream.start_or_update("<p>Example</p>", 720, 480)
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


class PreviewFrame(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.frames = []
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            self.frames.append(dict(attrs))


def test_static_html_uses_an_offline_context_and_an_opaque_frame(tmp_path, monkeypatch):
    import playwright.sync_api

    manager = MagicMock()
    chromium = manager.__enter__.return_value.chromium
    browser = chromium.launch.return_value
    context = browser.new_context.return_value
    page = context.new_page.return_value
    page.screenshot.side_effect = lambda **options: Path(options["path"]).write_bytes(b"fixture image")
    monkeypatch.setattr(canvas_module, "find_chromium_executable", lambda data_dir=None: tmp_path / "chromium")
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", lambda: manager)
    source = '<canvas id="art"></canvas><script>document.getElementById("art").getContext("2d").fillRect(0,0,4,4)</script>'
    assert canvas_module.render_html_with_chromium_sync(source, tmp_path / "preview.png")
    assert chromium.launch.call_args.kwargs["chromium_sandbox"]
    options = browser.new_context.call_args.kwargs
    assert options["offline"] and not options["accept_downloads"] and options["service_workers"] == "block"
    context.route.assert_called_once()
    context.route_web_socket.assert_called_once()
    page.goto.assert_not_called()
    frame, = PreviewFrame(page.set_content.call_args.args[0]).frames
    assert frame["sandbox"] == "allow-scripts" and source in frame["srcdoc"]
    assert "Content-Security-Policy" in frame["srcdoc"]


def test_svg_preserves_local_geometry_gradients_and_shape_reuse():
    from PySide6.QtGui import QImage

    source = ('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="24" viewBox="0 0 24 12">'
              '<defs><linearGradient id="wash"><stop stop-color="#118844"/></linearGradient>'
              '<rect id="tile" width="6" height="6" fill="url(#wash)"/></defs>'
              '<use href="#tile" x="1" y="1"/></svg>')
    cleaned = canvas_module.sanitize_svg(source)
    assert 'xlink:href="#tile"' in cleaned and 'url(#wash)' in cleaned
    image = QImage.fromData(cleaned.encode("utf-8"))
    assert (image.width(), image.height()) == (48, 24)
    assert image.pixelColor(4, 4).name() == "#118844"


def test_editor_previews_use_the_saved_snapshot(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QImage

    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    try:
        canvas = view.canvas
        path = str(tmp_path / "drawing.svg")
        svg = '<svg viewBox="0 0 40 20"><rect width="20" height="10" style="fill:navy"/></svg>'
        tab = {"path": path, "kind": "svg", "saved_content": svg, "content": "unsaved draft"}
        canvas._file_tabs = [tab]
        canvas._active_file_path = path
        drawing = base64.b64decode(canvas.previewUrl.split(",", 1)[1]).decode()
        assert '<rect width="20" height="10" fill="navy"' in drawing
        image = QImage.fromData(drawing.encode("utf-8"))
        assert not image.isNull() and image.pixelColor(4, 4).name() == "#000080"
        source = "<canvas></canvas><button>Draw</button>"
        tab.update(kind="html", saved_content=source)
        document = base64.b64decode(canvas.previewHtmlUrl.split(",", 1)[1]).decode()
        frame, = PreviewFrame(document).frames
        assert source in frame["srcdoc"] and "unsaved draft" not in document
        loaded = []
        monkeypatch.setattr(canvas._live, "start_or_update", lambda content, *_: loaded.append(content))
        canvas.openInteractivePreview()
        assert canvas.paneVisible and canvas.expanded and canvas.viewMode == "preview"
        assert loaded[-1] == source and not Path(path).exists()
    finally:
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_existing_svg_revision_builds_a_new_preview_from_its_source(tmp_path):
    paths = types.SimpleNamespace(data=tmp_path)
    service = canvas_module.CanvasService(types.SimpleNamespace(store=None, paths=paths, redactor=None))
    art = dict(id="sample", project_id="project", session_id="session", title="Drawing", kind="svg", language="svg",
               current_revision=1, created_at="", updated_at="")
    legacy = tmp_path / "sample-r1.svg"
    legacy.write_text("<svg/>")
    revision = dict(revision=1, preview_svg_path=str(legacy), preview_html_path="", summary="", origin="user",
                    sha256="", content='<svg><circle r="4" fill="teal"/></svg>')
    result = service._format_artifact_row(art, revision)
    preview = Path(result["preview_svg_path"])
    assert preview != legacy and 'fill="teal"' in preview.read_text()
    assert result["preview_url"] == preview.as_uri()
