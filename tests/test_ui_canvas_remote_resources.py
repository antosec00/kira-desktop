"""The Canvas Markdown preview and the QML engine never fetch a remote resource."""

from __future__ import annotations

import http.server
import threading

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl
from PySide6.QtQml import QQmlComponent, QQmlExpression
from shiboken6 import isValid

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.local_network import local_resource


@pytest.fixture
def recorder():
    requests: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            requests.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", requests
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def ui(qapp, qtbot, tmp_path):
    view = Workspace(Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime"))))
    view._connected_value = True
    view._project = {"id": "fixture-project", "name": "Synthetic workspace", "root": str(tmp_path)}
    engine = create_engine(view)
    window = engine.rootObjects()[0]
    qtbot.wait(60)
    yield view, engine, window
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(view)


def find(window, name):
    def visit(item):
        if item.objectName() == name:
            return item
        for child in item.childItems():
            if result := visit(child):
                return result
        return None
    return window.findChild(QObject, name) or visit(window.contentItem())


def test_project_editor_preserves_a_concurrent_edit_and_the_open_draft(ui, tmp_path):
    view, _, _ = ui
    document = tmp_path / "project.txt"
    document.write_bytes(b"first\r\n")
    assert view.canvas.openProjectFile(str(document))
    assert view.canvas.currentContent == "first\n"
    assert view.canvas.saveProjectFile("second\n")
    assert document.read_bytes() == b"second\r\n"
    view.canvas.updateEditorDraft("my draft\n")
    document.write_bytes(b"changed elsewhere\r\n")
    assert not view.canvas.saveProjectFile("my draft\n")
    view.canvas.refresh()
    assert view.canvas.currentContent == "my draft\n"
    assert document.read_bytes() == b"changed elsewhere\r\n"


def test_project_editor_applies_the_same_size_limit_on_refresh(ui, tmp_path, monkeypatch):
    from kira.ui import canvas_controller

    view, _, _ = ui
    monkeypatch.setattr(canvas_controller, "EDITOR_MAX_BYTES", 24)
    document = tmp_path / "project.txt"
    document.write_bytes(b"line one\n")
    assert view.canvas.openProjectFile(str(document))
    document.write_bytes(b"x" * 25)
    view.canvas.refresh()
    assert view.canvas.error
    assert view.canvas.currentContent == "line one\n"


def test_canvas_markdown_preview_shows_images_as_text_and_fetches_nothing(ui, recorder, tmp_path, qtbot):
    view, engine, window = ui
    address, requests = recorder
    document = tmp_path / "notes.md"
    document.write_text(f"# Notes\n\n![pixel]({address}/pixel.png?d=secret)\n\n"
                        "![share](file://kira-test-host/share/a.png)\n\n"
                        f"<img src=\"{address}/raw.png\">\n\n[a link]({address}/page)\n")
    assert view.canvas.openProjectFile(str(document))
    qtbot.wait(400)
    preview = find(window, "canvasDocPreviewText")
    assert preview is not None
    # TextEdit.RichText: the HTML of the safe renderer, never Qt's own Markdown.
    # 1 is TextEdit.RichText; Qt's own Markdown (3) would load the images.
    assert QQmlExpression(engine.rootContext(), preview, "textFormat === 1").evaluate()[0] is True
    html = preview.property("text")
    assert "<img" not in html.casefold()
    assert "pixel" in html and "a link" in html
    qtbot.wait(300)
    assert requests == []


def test_qml_engine_contacts_no_host_even_for_an_explicit_remote_image(ui, recorder, qtbot):
    _, engine, _ = ui
    address, requests = recorder
    component = QQmlComponent(engine)
    component.setData(
        (f'import QtQuick\nImage {{ property bool failed: status === Image.Error; '
         f'source: "{address}/direct.png"; asynchronous: true }}\n').encode(),
        QUrl("file:///synthetic/RemoteImage.qml"))
    image = component.create()
    assert image is not None, component.errorString()
    qtbot.waitUntil(lambda: image.property("failed"), timeout=5000)
    assert requests == []
    image.deleteLater()


@pytest.mark.parametrize(("url", "allowed"), [
    ("qrc:/qml/Main.qml", True), ("file:///srv/project/a.png", True),
    ("image://kira-canvas/frame", True), ("data:image/png;base64,AAAA", True),
    ("file://server/share/a.png", False), ("http://example.invalid/a.png", False),
    ("https://example.invalid/a.png", False), ("ftp://example.invalid/a", False)])
def test_local_resource_rule(url, allowed):
    assert local_resource(QUrl(url)) is allowed
