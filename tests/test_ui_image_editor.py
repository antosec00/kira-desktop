"""The picture editor: a page over the chat to change a picture Kira Cloud made.

Real Qt with synthetic pictures and a recording client: nothing is sent anywhere.
"""

import hashlib
import os
import uuid
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES
from kira.domain.provider_choice import SETUP_KEY
from kira.ui.app import create_engine
from kira.ui.appearance import Appearance
from kira.ui.controller import Workspace
from kira.ui.i18n import Localization
from kira.ui.image_editor import edit_message

# The style of the real app (kira.ui.app.main): its controls have their own paddings.
QQuickStyle.setStyle("Basic")

QML = Path(__file__).parents[1] / "src/kira/ui/qml"
RETAINED = {"mode": "retained", "days": 30, "label": "Senza conservazione zero (fino a 30 giorni)",
            "labels": {"it": "Senza conservazione zero (fino a 30 giorni)",
                       "en": "No zero data retention (up to 30 days)"}}
ZERO = {"mode": "zero", "days": None, "label": "Conservazione zero",
        "labels": {"it": "Conservazione zero", "en": "Zero data retention"}}
ALL_TOOLS = ["describe", "style", "select", "erase", "format"]


def catalog():
    return {"available": True, "account": {"connected": True, "plan_active": True}, "models": [
        {"id": "nano-banana-3", "name": "Nano Banana 3", "max_reference_images": 14,
         "image_edit_tools": ALL_TOOLS, "data_retention": RETAINED,
         "pricing": {"currency": "EUR", "per_image": 0.0501, "per_reference_image": 0.002526},
         "capabilities": {"tools": False, "images": True, "image_generation": True}},
        # An older catalog without the list: describe and style only.
        {"id": "seedream", "name": "Seedream", "max_reference_images": 10, "data_retention": ZERO,
         "pricing": {"currency": "EUR", "per_image": 0.03},
         "capabilities": {"tools": False, "images": True, "image_generation": True}},
        {"id": "single", "name": "Single", "max_reference_images": 1, "image_edit_tools": ALL_TOOLS,
         "pricing": {"currency": "EUR", "per_image": 0.04},
         "capabilities": {"tools": False, "images": True, "image_generation": True}},
        {"id": "blind", "name": "Blind", "pricing": {"currency": "USD", "per_image": 0.02},
         "capabilities": {"tools": False, "images": False, "image_generation": True}},
        {"id": "kira-auto", "name": "Kira Auto",
         "capabilities": {"tools": True, "images": True, "image_generation": False}}]}


def picture_copy(view, width=320, height=240, color="#d9b48f"):
    """A synthetic picture in Kira's private cache, as the service leaves a generated one."""
    identity = str(uuid.uuid4())
    directory = view.paths.data / "image-attachments"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{identity}.png"
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    painter = QPainter(image)
    painter.fillRect(width // 4, height // 3, width // 3, height // 3, QColor("#2b3a4a"))
    painter.end()
    assert image.save(str(path), "PNG")
    path.chmod(0o400)
    return {"id": identity, "name": f"kira-{identity[:8]}.png", "mime": "image/png", "width": width,
            "height": height, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def item(root, name):
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if (found := item(child, name)) is not None:
            return found
    return None


def walk(root):
    yield root
    for child in root.childItems():
        yield from walk(child)


def evaluate(obj, expression):
    script = QQmlExpression(QQmlEngine.contextForObject(obj), obj, expression)
    result, _ = script.evaluate()
    assert not script.hasError(), script.error().toString()
    return result


def center(target):
    return target.mapToScene(target.boundingRect().center()).toPoint()


def click(window, target):
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center(target))


def at(target, x, y):
    """A point of an item, as a window position."""
    return target.mapToScene(QPointF(x, y)).toPoint()


def type_text(window, text):
    for character in text:
        QTest.keyClick(window, character)


class App:
    """Kira with a chat of Kira Cloud that holds a generated picture; requests are only recorded."""

    def __init__(self, tmp_path, *, kira_cloud=True):
        view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
        project = tmp_path / "project"
        project.mkdir(parents=True, exist_ok=True)
        view._connected_value = True
        view._project = {"id": "project", "name": "Sito", "root": str(project), "permission": "project_write",
                         "memory": {}}
        view._projects = [view._project]
        view._session = {"id": "chat", "project_id": "project", "backend": "kira_cloud",
                         "model": "nano-banana-3", "settings": {}, "title": "Immagini"}
        view._sessions = [view._session.copy()]
        view._backend, view._model, view._effort = "kira_cloud", "nano-banana-3", ""
        view._settings.update({flag: False for flag in PROVIDER_SWITCHES.values()})
        view._settings["kira_cloud_enabled"] = kira_cloud
        view._settings[SETUP_KEY] = "chosen"
        view._catalogs = {"kira_cloud": catalog()} if kira_cloud else {}
        view._preferences["onboarding_complete"] = True
        view._runs["first"] = {"id": "first", "project_id": "project", "session_id": "chat",
                               "created_at": "2026-12-10T10:00:00Z", "state": "completed"}
        self.calls: list[tuple] = []
        view.client.request = self.request
        self.view = view
        self.picture = picture_copy(view)
        self.engine = create_engine(view)
        assert self.engine.rootObjects()
        self.window = self.engine.rootObjects()[0]
        self.window.resize(1380, 900)
        self.editor = self.engine.rootContext().contextProperty("imageEditor")
        self.localization = self.engine.rootContext().contextProperty("localization")

    def request(self, method, params=None, received=None, failed=None, *rest, **options):
        self.calls.append((method, params, received, failed))
        return True

    def methods(self):
        return [call[0] for call in self.calls]

    def last(self, method):
        return next(call for call in reversed(self.calls) if call[0] == method)

    def find(self, name):
        return item(self.window.contentItem(), name)

    def emit(self, run, kind, payload):
        self.view._event({"run_id": run, "seq": self.view._cursors.get(run, 0) + 1, "type": kind,
                          "timestamp": "2026-12-10T10:01:00Z", "payload": payload})

    def close(self):
        if self.localization.language != "it":
            self.localization.setLanguage("it")
        self.window.setProperty("closeConfirmed", True)
        self.window.close()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.view.close()
        self.view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def app(qapp, qtbot, qtlog, tmp_path):
    made: list[App] = []

    def build(**options):
        made.append(App(tmp_path / f"app{len(made)}", **options))
        qtbot.wait(60)
        return made[-1]

    yield build
    for each in made:
        each.close()
    problems = [record.message for record in qtlog.records
                if "binding loop" in record.message.lower()
                or any(name in record.message for name in ("ImageEditor.qml", "RetentionLabel.qml",
                                                           "ImageAttachments.qml"))]
    assert not problems, problems[:5]


def open_editor(app, qtbot):
    app.editor.openImage(app.picture)
    qtbot.waitUntil(lambda: app.find("imageEditorPage") is not None and app.find("imageEditorPage").isVisible())
    versions = app.last("image_edit.versions")
    assert versions[1] == {"session_id": "chat", "image_id": app.picture["id"]}
    return app.find("imageEditorPage")


# ------------------------------------------------------------------------------- the phrases
def test_each_tool_sends_its_fixed_sentence_in_the_interface_language(qapp, tmp_path):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    engine = QQmlEngine()
    localization = Localization(view, engine)
    try:
        assert edit_message("describe", "  fai il laptop\n di vetro ") == \
            "Descrivi — Modifica l'immagine allegata: fai il laptop di vetro"
        assert edit_message("style", "", style="watercolor") == \
            "Stile — Ridisegna l'immagine allegata in stile acquerello, mantenendo la composizione."
        assert edit_message("style", "colori caldi", style="oil", keep=False) == \
            "Stile — Ridisegna l'immagine allegata in stile pittura a olio. Colori caldi"
        assert edit_message("style", "art déco") == \
            "Stile — Ridisegna l'immagine allegata in stile art déco, mantenendo la composizione."
        assert edit_message("select", "un laptop di vetro.") == \
            ("Seleziona — Nella prima immagine cambia solo la zona evidenziata nella seconda: "
             "un laptop di vetro. Lascia tutto il resto com'è.")
        assert edit_message("erase", "") == \
            "Cancella — Nella prima immagine togli ciò che è evidenziato nella seconda e ricostruisci lo sfondo."
        assert edit_message("erase", "la tazza") == \
            ("Cancella — Nella prima immagine togli ciò che è evidenziato nella seconda e ricostruisci "
             "lo sfondo: la tazza.")
        assert edit_message("format", "", ratio="16:9") == \
            "Formato — Allarga la scena al formato 16:9 riempiendo le zone vuote in modo coerente."
        assert edit_message("format", "un prato", ratio="9:16") == \
            "Formato — Allarga la scena al formato 9:16 riempiendo le zone vuote in modo coerente: un prato."
        assert edit_message("unknown", "x") == ""

        localization.setLanguage("en")
        assert edit_message("describe", "make it night") == "Describe — Edit the attached image: make it night"
        assert edit_message("style", "", style="pixel") == \
            "Style — Redraw the attached image in pixel art style, keeping the composition."
        assert edit_message("select", "a glass laptop") == \
            ("Select — In the first image, change only the area highlighted in the second: a glass laptop. "
             "Leave everything else as it is.")
        assert edit_message("erase", "") == \
            "Erase — In the first image, remove what is highlighted in the second and rebuild the background."
        assert edit_message("format", "a meadow", ratio="21:9") == \
            "Format — Extend the scene to the 21:9 format, filling the empty areas consistently: a meadow."
    finally:
        localization.setLanguage("it")
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ----------------------------------------------------------------------- the retention label
def test_retention_label_shows_the_gateway_words_with_a_shield_for_each_state(qapp, qtbot, tmp_path):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    engine = QQmlEngine()
    appearance = Appearance(view, engine)
    localization = Localization(view, engine)
    engine.rootContext().setContextProperty("appearance", appearance)
    engine.rootContext().setContextProperty("localization", localization)
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(QML / "RetentionLabel.qml")))
    label = component.create()
    assert label is not None, [error.toString() for error in component.errors()]
    window = QQuickWindow()
    label.setParentItem(window.contentItem())
    window.show()
    colors = appearance.property("colors")
    try:
        def state():
            shield = item(label, "retentionShield")
            return (label.property("words"), shield.property("name"), label.property("ink"),
                    evaluate(label, "Accessible.name"), label.isVisible())

        label.setProperty("retention", RETAINED)
        assert state() == ("Senza conservazione zero (fino a 30 giorni)", "shield-alert", QColor(colors["warning"]),
                           "Senza conservazione zero (fino a 30 giorni)", True)
        assert evaluate(label, "border.color") == QColor(colors["warning"])  # the pill's border is in the ink
        assert evaluate(label, "radius") == label.height() / 2
        label.setProperty("retention", ZERO)
        assert state() == ("Conservazione zero", "shield-check", QColor(colors["success"]), "Conservazione zero",
                           True)
        label.setProperty("retention", {"mode": "undeclared", "days": None, "label": "Non dichiarato",
                                        "labels": {"it": "Non dichiarato", "en": "Not declared"}})
        assert state()[:2] == ("Non dichiarato", "shield-question") and state()[2] == QColor(colors["textSecondary"])
        # Kira never makes up words of its own: without the gateway's, nothing is shown.
        label.setProperty("retention", {"mode": "retained", "days": 7, "label": "", "labels": {}})
        assert state()[0] == "" and not label.isVisible()

        localization.setLanguage("en")
        label.setProperty("retention", dict(RETAINED))
        assert state()[0] == "No zero data retention (up to 30 days)"
        label.setProperty("retention", {"mode": "zero", "days": None, "label": "Conservazione zero", "labels": {}})
        assert state()[0] == "Conservazione zero"  # the label the gateway gave, when none is in this language
        label.setProperty("retention", {"mode": "undeclared", "days": None, "label": "Non dichiarato",
                                        "labels": {"it": "Non dichiarato", "en": "Not declared"}})
        assert state()[0] == "Not declared"

        # Nothing known: nothing shown, and it takes no room.
        for unknown in ({}, {"mode": "forever"}, None):
            label.setProperty("retention", unknown)
            assert label.property("words") == "" and not label.isVisible() and label.property("implicitWidth") == 0
    finally:
        localization.setLanguage("it")
        window.close()
        label.deleteLater()
        engine.deleteLater()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# --------------------------------------------------------------------------- opening the page
def test_the_card_opens_the_editor_over_the_chat_and_escape_goes_back(app, qtbot):
    ui = app()
    saved = Path(ui.view._project["root"]) / "generated_images" / ui.picture["name"]
    ui.emit("first", "message.completed", {"content": "", "item_id": "answer",
                                           "attachments": [{**ui.picture, "path": str(saved)}]})
    qtbot.waitUntil(lambda: ui.find("editImage_" + ui.picture["id"]) is not None, timeout=5000)
    button = ui.find("editImage_" + ui.picture["id"])
    qtbot.waitUntil(button.isVisible)
    assert button.property("text") == "Modifica"
    assert ui.find("openImage_" + ui.picture["id"]).isVisible()
    page = ui.find("imageEditorPage")
    assert not page.isVisible()
    assert ui.find("imageEditorContent") is None

    click(ui.window, button)
    qtbot.waitUntil(page.isVisible)
    assert ui.editor.property("open") is True
    editor = ui.find("imageEditorContent")
    assert editor is not None
    # A page over the chat area, not a window: the sidebar stays, as icons.
    sidebar = ui.find("sidebar")
    assert sidebar.property("rail") is True
    left = page.mapToScene(page.boundingRect().topLeft()).x()
    assert 0 <= left - sidebar.mapToScene(sidebar.boundingRect().topRight()).x() <= 12
    assert page.width() > 1000 and page.height() > 800
    prompt = ui.find("prompt")
    assert page.contains(page.mapFromScene(prompt.mapToScene(prompt.boundingRect().center())))
    # The text field is ready to type in, and the picture is the private copy.
    qtbot.waitUntil(lambda: ui.find("imageEditorText").hasActiveFocus())
    source = ui.find("imageEditorPicture").property("source").toLocalFile()
    assert source.endswith(ui.picture["id"] + ".png")
    assert ui.find("imageEditorRetention").property("words") == "Senza conservazione zero (fino a 30 giorni)"
    assert ui.find("imageEditorSubmit").property("text") == "Modifica · circa 0,053 €"
    assert not ui.find("imageEditorSubmit").property("enabled")
    assert ui.find("imageEditorWaiting").property("text") == "Scrivi cosa cambiare."
    assert "run.start" not in ui.methods()

    QTest.keyClick(ui.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not page.isVisible())
    assert ui.editor.property("open") is False and sidebar.property("rail") is False
    assert ui.find("imageEditorContent") is editor
    qtbot.waitUntil(lambda: prompt.hasActiveFocus())


# -------------------------------------------------------------------------- tools per model
def test_tools_follow_the_model_and_say_why_one_is_off(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    models = ui.editor.property("models")
    # Only models that make pictures; the proposed one is the creator, here Nano Banana 3.
    assert [row["id"] for row in models] == ["nano-banana-3", "seedream", "single", "blind"]
    assert [row["canEdit"] for row in models] == [True, True, True, False]
    assert ui.editor.property("model") == "nano-banana-3"

    def tools():
        return {row["id"]: (row["enabled"], row["reason"]) for row in ui.editor.property("tools")}

    assert all(enabled for enabled, _ in tools().values())
    ui.editor.selectTool("select")
    ui.editor.setModel("seedream")
    # Unlisted tools: describe and style only; the editor goes back to a tool the model has.
    assert ui.editor.property("tool") == "describe"
    assert tools() == {"describe": (True, ""), "style": (True, ""),
                       "select": (False, "Non ancora provato con questo modello"),
                       "erase": (False, "Non ancora provato con questo modello"),
                       "format": (False, "Non ancora provato con questo modello")}
    assert ui.find("imageEditorRetention").property("words") == "Conservazione zero"
    qtbot.wait(30)
    button = ui.find("imageEditorTool_select")
    assert button.isVisible() and button.property("enabled")  # still there, still reachable
    assert evaluate(button, "Accessible.name") == "Seleziona, Non ancora provato con questo modello"
    click(ui.window, button)
    assert ui.editor.property("tool") == "describe"
    assert ui.find("imageEditorNotice").property("text") == "Seleziona: Non ancora provato con questo modello"

    ui.editor.setModel("single")
    assert tools()["select"] == (False, "Questo modello accetta una sola immagine")
    assert tools()["format"] == (True, "")
    ui.editor.setModel("blind")
    assert set(tools().values()) == {(False, "Questo modello non accetta immagini")}
    assert ui.editor.property("blocker") == "Blind non modifica immagini: scegli un altro modello."
    assert not ui.find("imageEditorSubmit").property("enabled")
    assert "run.start" not in ui.methods() and "session.configure" not in ui.methods()


# ------------------------------------------------------------------ the brush and the mask
def test_a_brush_stroke_selects_a_zone_that_the_service_turns_into_a_mask(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    click(ui.window, ui.find("imageEditorTool_select"))
    assert ui.editor.property("tool") == "select"
    area = ui.find("imageEditorBrushArea")
    qtbot.waitUntil(lambda: area.isVisible() and area.property("enabled") and area.width() > 100)
    start = at(area, area.width() * 0.3, area.height() * 0.5)
    QTest.mousePress(ui.window, Qt.MouseButton.LeftButton, pos=start)
    for step in range(1, 6):
        QTest.mouseMove(ui.window, start + QPoint(step * 20, step * 4))
    QTest.mouseRelease(ui.window, Qt.MouseButton.LeftButton, pos=start + QPoint(100, 20))
    qtbot.waitUntil(lambda: ui.editor.property("strokeCount") == 1)
    stroke = ui.editor.property("strokes")[0]
    # In the picture's own pixels, whatever the size on screen.
    scale = area.width() / ui.picture["width"]
    assert stroke["mode"] == "paint" and abs(stroke["size"] - 40 / scale) < 0.1
    assert abs(stroke["points"][0][0] - ui.picture["width"] * 0.3) < 1.5
    assert ui.editor.property("hasSelection") and ui.editor.property("hasUnsentSelection")
    layer = ui.find("imageEditorSelection")
    qtbot.waitUntil(layer.isVisible)
    assert layer.property("source").toString().startswith("image://kira-image-editor/selection-")

    # Undo and the eraser.
    click(ui.window, ui.find("imageEditorUndoStroke"))
    assert ui.editor.property("strokeCount") == 0 and not layer.isVisible()
    QTest.mousePress(ui.window, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(ui.window, Qt.MouseButton.LeftButton, pos=start)
    assert ui.editor.property("strokeCount") == 1  # a dot is a stroke too
    click(ui.window, ui.find("imageEditorEraser"))
    assert ui.editor.property("eraser") is True
    QTest.mousePress(ui.window, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(ui.window, Qt.MouseButton.LeftButton, pos=start)
    assert [row["mode"] for row in ui.editor.property("strokes")] == ["paint", "erase"]
    click(ui.window, ui.find("imageEditorEraser"))

    # Text, then send: the service prepares the highlighted copy, then the turn starts.
    text = ui.find("imageEditorText")
    text.forceActiveFocus()
    type_text(ui.window, "un laptop di vetro")
    assert ui.find("imageEditorSubmit").property("text") == "Modifica · circa 0,055 €"
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "image_edit.prepare"
    assert params["session_id"] == "chat" and params["source"] == ui.picture["id"] and params["tool"] == "select"
    assert params["strokes"] == ui.editor.property("strokes")
    assert ui.find("imageEditorStatusText").property("text") == "Preparo le immagini della modifica…"
    assert "run.start" not in ui.methods()
    highlight = str(uuid.uuid4())
    received({"image_edit": {"tool": "select", "source": ui.picture["id"], "mask": str(uuid.uuid4()),
                             "highlight": highlight},
              "attachments": [{"id": highlight, "name": "selection.png"}]})
    method, params, _, _ = ui.calls[-1]
    assert method == "run.start"
    assert params["prompt"] == ("Seleziona — Nella prima immagine cambia solo la zona evidenziata nella seconda: "
                                "un laptop di vetro. Lascia tutto il resto com'è.")
    assert params["attachments"] == [ui.picture["id"], highlight]
    assert params["image_edit"]["tool"] == "select" and params["image_edit"]["note"] == "un laptop di vetro"
    assert params["session_id"] == "chat" and params["mode"] == "execute" and params["request_id"]
    # The chat's own draft is untouched.
    assert ui.view.draftText == ""


def test_touch_draws_like_the_mouse(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.editor.selectTool("erase")
    area = ui.find("imageEditorBrushArea")
    qtbot.waitUntil(lambda: area.isVisible() and area.property("enabled") and area.width() > 100)
    device = QTest.createTouchDevice()
    start = at(area, area.width() * 0.5, area.height() * 0.5)
    QTest.touchEvent(ui.window, device).press(0, start, ui.window).commit()
    QTest.touchEvent(ui.window, device).move(0, start + QPoint(30, 10), ui.window).commit()
    QTest.touchEvent(ui.window, device).release(0, start + QPoint(30, 10), ui.window).commit()
    qtbot.waitUntil(lambda: ui.editor.property("strokeCount") == 1)
    assert ui.editor.property("hasSelection")


# ------------------------------------------------------------- versions, Before and After
def test_an_edit_becomes_a_version_and_before_shows_its_parent(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    original = dict(ui.picture)
    ui.last("image_edit.versions")[2]({"root": original["id"], "versions": [
        {**original, "parent": "", "tool": "", "cost": {}, "model": "nano-banana-3", "run_id": "first"}]})
    assert [row["title"] for row in ui.editor.property("versions")] == ["Originale · creata in chat"]
    assert not ui.find("imageEditorBefore").property("enabled")

    ui.editor.setText("rendi la scena notturna")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "run.start" and params["attachments"] == [original["id"]]
    assert params["image_edit"] == {"tool": "describe", "source": original["id"], "note": "rendi la scena notturna"}
    received({"run": {"id": "edit", "project_id": "project", "session_id": "chat", "state": "queued",
                      "created_at": "2026-12-10T10:02:00Z"}})
    assert ui.editor.property("running")
    assert ui.find("imageEditorStatusText").property("text") == "Nano Banana 3 sta modificando l'immagine…"
    assert ui.find("imageEditorStop").isVisible()

    edited = picture_copy(ui.view, color="#20304a")
    ui.emit("edit", "message.completed", {"content": "", "item_id": "edited", "attachments": [
        {**edited, "edit": {"kind": "result", "tool": "describe", "source": original["id"]}}]})
    ui.emit("edit", "run.state", {"state": "completed"})
    method, params, received, _ = ui.last("image_edit.versions")
    assert params == {"session_id": "chat", "image_id": edited["id"]}
    received({"root": original["id"], "versions": [
        {**original, "parent": "", "tool": "", "cost": {}, "model": "nano-banana-3", "run_id": "first"},
        {**edited, "parent": original["id"], "tool": "describe", "note": "rendi la scena notturna",
         "cost": {"eur": 0.0512, "usd": None}, "model": "nano-banana-3", "run_id": "edit"}]})
    rows = ui.editor.property("versions")
    assert [row["title"] for row in rows] == ["Originale · creata in chat", "1 · Descrivi · 0,051 €"]
    # Counted by quota: the share the service reported for the edit, never an amount.
    received({"root": original["id"], "versions": [
        {**original, "parent": "", "tool": "", "cost": {}, "model": "nano-banana-3", "run_id": "first"},
        {**edited, "parent": original["id"], "tool": "describe", "note": "rendi la scena notturna",
         "cost": {"eur": 0.0512, "usd": None, "quota": 0.45}, "model": "nano-banana-3", "run_id": "edit"}]})
    assert [row["title"] for row in ui.editor.property("versions")] == [
        "Originale · creata in chat", "1 · Descrivi · 0,5% della quota"]
    assert [row["selected"] for row in rows] == [False, True]
    assert rows[1]["detail"] == "rendi la scena notturna"
    assert ui.editor.property("text") == "" and not ui.editor.property("busy")
    qtbot.waitUntil(lambda: ui.find("imageEditorVersion_" + edited["id"]) is not None)
    picture = ui.find("imageEditorPicture")
    qtbot.waitUntil(lambda: picture.property("source").toLocalFile().endswith(edited["id"] + ".png"))

    before = ui.find("imageEditorBefore")
    assert before.property("enabled")
    click(ui.window, before)
    assert ui.editor.property("compare") == "before"
    qtbot.waitUntil(lambda: picture.property("source").toLocalFile().endswith(original["id"] + ".png"))
    assert ui.find("imageEditorComparing").isVisible()
    click(ui.window, ui.find("imageEditorAfter"))
    qtbot.waitUntil(lambda: picture.property("source").toLocalFile().endswith(edited["id"] + ".png"))

    # Choosing the original makes it the source of the next edit.
    click(ui.window, ui.find("imageEditorVersion_" + original["id"]))
    assert [row["selected"] for row in ui.editor.property("versions")] == [True, False]
    assert not ui.find("imageEditorBefore").property("enabled")


def test_a_failed_picture_is_not_retried_until_the_user_asks_and_pays_again(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.editor.selectTool("style")
    qtbot.waitUntil(lambda: ui.find("imageEditorStyle_watercolor") is not None
                    and ui.find("imageEditorStyle_watercolor").isVisible()
                    and ui.find("imageEditorStyle_watercolor").width() > 0)
    qtbot.wait(30)
    click(ui.window, ui.find("imageEditorStyle_watercolor"))
    assert ui.editor.property("style") == "watercolor"
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert params["prompt"] == ("Stile — Ridisegna l'immagine allegata in stile acquerello, "
                                "mantenendo la composizione.")
    assert params["image_edit"]["note"] == "Acquerello"
    received({"run": {"id": "edit", "project_id": "project", "session_id": "chat", "state": "queued",
                      "created_at": "2026-12-10T10:02:00Z"}})
    ui.emit("edit", "tool.completed", {"tool_id": "t", "name": "kira_cloud.image_generation", "result": {
        "ok": False, "error": {"code": "image_failed", "message": "upstream said no"}}})
    ui.emit("edit", "run.state", {"state": "failed", "error": "image_failed"})
    starts = ui.methods().count("run.start")
    assert ui.find("imageEditorError").isVisible()
    assert ui.find("imageEditorErrorText").property("text") == (
        "Il modello non ha consegnato l'immagine e non è stato addebitato niente. Kira non riprova da sola.")
    retry = ui.find("imageEditorRetry")
    assert retry.isVisible() and retry.property("text") == "Riprova · circa 0,053 €"
    assert "si paga di nuovo" in ui.editor.property("error")["retryNote"]
    qtbot.wait(50)
    assert ui.methods().count("run.start") == starts  # nothing again by itself

    click(ui.window, retry)
    method, params, received, _ = ui.last("run.start")
    assert ui.methods().count("run.start") == starts + 1
    assert params["prompt"].startswith("Stile — ")
    received({"run": {"id": "again", "project_id": "project", "session_id": "chat", "state": "queued",
                      "created_at": "2026-12-10T10:03:00Z"}})
    ui.emit("again", "tool.completed", {"tool_id": "t", "name": "kira_cloud.image_generation", "result": {
        "ok": False, "error": {"code": "content_blocked", "message": "blocked"}}})
    ui.emit("again", "run.state", {"state": "failed"})
    assert ui.find("imageEditorErrorText").property("text").startswith("Il modello ha rifiutato questa modifica")
    assert not ui.find("imageEditorRetry").isVisible()  # the same request would be refused again

    # A refusal of the service is said in the editor, not as a chat problem.
    ui.editor.dismissError()
    ui.editor.setText("matita leggera")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, _, _, failed = ui.calls[-1]
    assert method == "run.start"
    # The chat under the editor learns it is free again.
    with qtbot.waitSignal(ui.view.changed, timeout=1000):
        failed({"code": "insufficient_credit", "message": "credit"})
    assert not ui.view.property("busy")
    assert ui.find("imageEditorErrorText").property("text").startswith("Il credito di Kira Cloud non basta")
    assert not ui.find("imageEditorRetry").isVisible()


def test_a_model_change_becomes_the_chats_model_before_the_edit(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.editor.setModel("seedream")
    ui.editor.setText("più luce")
    assert ui.editor.property("submitText") == "Modifica · circa 0,030 €"
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "session.configure" and params["model"] == "seedream"
    assert ui.find("imageEditorStatusText").property("text") == "Scelgo Seedream per questa chat…"
    assert "run.start" not in ui.methods()
    received({"session": {**ui.view._session, "model": "seedream"}})
    qtbot.waitUntil(lambda: "run.start" in ui.methods())
    assert ui.last("run.start")[1]["prompt"] == "Descrivi — Modifica l'immagine allegata: più luce"


# ------------------------------------------------------------------------ Kira Cloud off
def test_with_kira_cloud_off_the_editor_opens_and_sends_nothing(app, qtbot):
    ui = app(kira_cloud=False)
    calls_before = len(ui.calls)
    page = open_editor(ui, qtbot)
    assert page.isVisible()
    # Only the local list of versions: no catalog, no turn.
    assert ui.methods()[calls_before:] == ["image_edit.versions"]
    off = ui.find("imageEditorKiraCloudOff")
    assert off.isVisible()
    texts = [child.property("text") for child in walk(off) if child.property("text")]
    assert "Kira Cloud è spento" in texts and "Accendi Kira Cloud" in texts
    assert not ui.find("imageEditorModel").isVisible()
    assert all(not row["enabled"] for row in ui.editor.property("tools"))
    ui.editor.setText("rendi la scena notturna")
    ui.editor.submit()
    QTest.keyClick(ui.window, Qt.Key.Key_Return)
    assert not ui.find("imageEditorSubmit").property("enabled")
    assert ui.methods()[calls_before:] == ["image_edit.versions"]

    click(ui.window, ui.find("imageEditorTurnOn"))
    method, params, received, _ = ui.calls[-1]
    assert method == "settings.update" and params == {"kira_cloud_enabled": True}
    assert "run.start" not in ui.methods()


# --------------------------------------------------------------- small screen and keyboard
def test_small_screen_keeps_every_word_and_the_keyboard_does_describe_and_style(app, qtbot):
    ui = app()
    ui.window.resize(1093, 614)
    page = open_editor(ui, qtbot)
    qtbot.wait(80)

    def clipped():
        found = []
        for child in walk(page):
            if child.isVisible() and child.metaObject().className() == "QQuickText" and child.property("truncated"):
                found.append(child.property("text"))
        return found

    right = page.mapToScene(page.boundingRect().topRight()).x()
    for name in ("imageEditorSave", "imageEditorVersionsToggle", "imageEditorModel", "imageEditorAfter"):
        control = ui.find(name)
        assert control.isVisible() and control.mapToScene(control.boundingRect().topRight()).x() <= right + 1, name
    for tool in ALL_TOOLS:
        ui.editor.selectTool(tool)
        qtbot.wait(30)
        assert not clipped(), (tool, clipped())
    ui.editor.selectTool("describe")
    # The tools as icons, their names in the tooltip and in the accessible name.
    button = ui.find("imageEditorTool_describe")
    labels = [child for child in walk(button) if child.metaObject().className() == "QQuickText"]
    assert labels and not any(label.isVisible() for label in labels)
    assert evaluate(button, "Accessible.name") == "Descrivi"
    # The versions close and open again.
    click(ui.window, ui.find("imageEditorVersionsClose"))
    assert not ui.find("imageEditorVersions").isVisible()
    click(ui.window, ui.find("imageEditorVersionsToggle"))
    assert ui.find("imageEditorVersions").isVisible()

    # Describe with the keyboard alone.
    text = ui.find("imageEditorText")
    text.forceActiveFocus()
    type_text(ui.window, "rendi la scena notturna")
    QTest.keyClick(ui.window, Qt.Key.Key_Return)
    method, params, _, failed = ui.calls[-1]
    assert method == "run.start" and params["prompt"] == "Descrivi — Modifica l'immagine allegata: rendi la scena notturna"
    failed({"code": "INVALID_ARGUMENT", "message": "Nope"})
    ui.editor.dismissError()

    # Style with the keyboard alone: Enter on the tool, Tab to a style, Space, Tab to the text, Enter.
    tool = ui.find("imageEditorTool_style")
    tool.forceActiveFocus()
    QTest.keyClick(ui.window, Qt.Key.Key_Return)
    assert ui.editor.property("tool") == "style"
    for _ in range(40):
        QTest.keyClick(ui.window, Qt.Key.Key_Tab)
        focused = ui.window.activeFocusItem()
        if focused is not None and focused.objectName().startswith("imageEditorStyle_"):
            break
    else:
        pytest.fail("Tab never reached a style")
    chosen = focused.objectName().removeprefix("imageEditorStyle_")
    QTest.keyClick(ui.window, Qt.Key.Key_Space)
    assert ui.editor.property("style") == chosen
    for _ in range(60):
        QTest.keyClick(ui.window, Qt.Key.Key_Tab)
        if ui.window.activeFocusItem() is text:
            break
    else:
        pytest.fail("Tab never reached the text")
    QTest.keyClick(ui.window, Qt.Key.Key_Return)
    method, params, _, _ = ui.calls[-1]
    assert method == "run.start" and params["prompt"].startswith("Stile — Ridisegna l'immagine allegata in stile ")


def test_escape_asks_before_losing_a_selection_that_was_not_sent(app, qtbot):
    ui = app()
    page = open_editor(ui, qtbot)
    ui.editor.selectTool("select")
    area = ui.find("imageEditorBrushArea")
    qtbot.waitUntil(lambda: area.isVisible() and area.width() > 100)
    point = at(area, area.width() / 2, area.height() / 2)
    QTest.mousePress(ui.window, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseRelease(ui.window, Qt.MouseButton.LeftButton, pos=point)
    assert ui.editor.property("hasUnsentSelection")
    dialog = ui.window.findChild(QObject, "imageEditorLeaveDialog")
    ui.find("imageEditorText").forceActiveFocus()
    QTest.keyClick(ui.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: dialog.property("opened"))
    assert page.isVisible()
    stay = ui.window.findChild(QObject, "imageEditorStay")
    click(ui.window, stay)
    qtbot.waitUntil(lambda: not dialog.property("visible"))
    assert ui.editor.property("open") and ui.editor.property("strokeCount") == 1
    click(ui.window, ui.find("imageEditorBack"))
    qtbot.waitUntil(lambda: dialog.property("opened"))
    click(ui.window, ui.window.findChild(QObject, "imageEditorLeave"))
    qtbot.waitUntil(lambda: not page.isVisible())
    assert ui.editor.property("open") is False


def test_save_a_copy_writes_a_png_only_where_the_user_chose(app, qtbot, tmp_path):
    ui = app()
    open_editor(ui, qtbot)
    target = tmp_path / "chosen" / "copia"
    target.parent.mkdir()
    ui.editor.saveCopy(QUrl.fromLocalFile(str(target)).toString())
    final = target.with_name("copia.png")
    qtbot.waitUntil(final.exists, timeout=5000)
    image = QImage(str(final))
    assert image.width() == ui.picture["width"] and image.height() == ui.picture["height"]
    assert sorted(path.name for path in target.parent.iterdir()) == ["copia.png"]
    # Never over a file the user did not choose.
    problems = []
    ui.view._problem = lambda message: problems.append(str(message))
    ui.editor.saveCopy(QUrl.fromLocalFile(str(target)).toString())
    qtbot.waitUntil(lambda: bool(problems), timeout=5000)
    assert problems[-1] == "Esiste già copia.png: scegli un altro nome."
    ui.editor.saveCopy("https://example.invalid/copia.png")
    assert problems[-1] == "Scegli un file locale in cui salvare l'immagine."


def test_the_page_follows_the_interface_language(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.localization.setLanguage("en")
    qtbot.wait(30)
    assert ui.find("imageEditorBack").property("text") == "Back to chat"
    assert ui.find("imageEditorTitle").property("text") == "Edit picture"
    assert ui.find("imageEditorRetention").property("words") == "No zero data retention (up to 30 days)"
    assert ui.editor.property("submitText") == "Edit · about 0.053 €" \
        or ui.editor.property("submitText") == "Edit · about 0,053 €"
    assert [row["label"] for row in ui.editor.property("tools")] == ["Describe", "Style", "Select", "Format",
                                                                     "Erase"]
    assert ui.editor.property("versions")[0]["title"] == "Original · made in the chat"


def test_a_start_lost_with_the_service_is_sent_again_with_the_same_identity(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.editor.setText("più luce")
    ui.editor.submit()
    _, params, _, failed = ui.last("run.start")
    failed({"code": "DISCONNECTED", "message": "gone"})
    # No error meanwhile: the chat keeps the start and sends it again once the service is back.
    assert ui.editor.property("error") == {} and ui.editor.property("busy")
    assert ui.find("imageEditorStatusText").property("text") == "Invio la modifica…"
    ui.view._send_start()
    _, again, received, _ = ui.last("run.start")
    assert again["request_id"] == params["request_id"] and ui.methods().count("run.start") == 2
    received({"run": {"id": "edit", "project_id": "project", "session_id": "chat", "state": "queued",
                      "created_at": "2026-12-10T10:02:00Z"}})
    assert ui.editor.property("running")


# ---------------------------------------------------------------------------- the user's photos
def test_a_photo_in_the_composer_opens_the_editor_and_leaves_the_composer_with_its_first_edit(app, qtbot):
    ui = app()
    photo = picture_copy(ui.view, 400, 300, color="#6a8fb0")
    assert ui.view.addDraftImage({**photo, "preview_url": ui.view.imagePreview(photo)}, ("project", "chat"))
    qtbot.waitUntil(lambda: (found := ui.find("editPhoto_" + photo["id"])) is not None and found.isVisible())
    qtbot.wait(120)  # the composer grows to show the photo
    button = ui.find("editPhoto_" + photo["id"])
    # The same button as on a picture Kira Cloud made, next to Rimuovi.
    assert button.property("text") == "Modifica" and button.property("iconName") == "pen"
    assert evaluate(button, "Accessible.name") == f"Modifica l'immagine {photo['name']}"
    remove = ui.find("removeImage_" + photo["id"])
    assert remove.isVisible()
    card_right = remove.mapToScene(remove.boundingRect().topRight()).x()
    assert button.mapToScene(button.boundingRect().topRight()).x() < card_right

    click(ui.window, button)
    page = ui.find("imageEditorPage")
    qtbot.waitUntil(page.isVisible)
    method, params, received, _ = ui.last("image_edit.versions")
    assert params == {"session_id": "chat", "image_id": photo["id"]}
    # Before the service answers, and after: the original is the user's photo.
    assert [row["title"] for row in ui.editor.property("versions")] == ["Originale · la tua foto"]
    received({"root": photo["id"], "versions": [{**photo, "parent": "", "tool": "", "cost": {}, "model": "",
                                                 "run_id": "", "origin": "draft"}]})
    assert [row["title"] for row in ui.editor.property("versions")] == ["Originale · la tua foto"]
    # A photo is made by no model: the editor proposes Nano Banana 3. A small photo needs no notice.
    assert ui.editor.property("model") == "nano-banana-3"
    assert not ui.find("imageEditorSizeNotice").isVisible()

    ui.editor.setText("metti un cappello al gatto")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, started, failed = ui.calls[-1]
    assert method == "run.start" and params["attachments"] == [photo["id"]]
    assert params["image_edit"] == {"tool": "describe", "source": photo["id"], "note": "metti un cappello al gatto"}
    # Refused: the photo stays in the composer.
    failed({"code": "INVALID_ARGUMENT", "message": "No"})
    assert [row["id"] for row in ui.view.draftImages] == [photo["id"]]
    ui.editor.dismissError()
    ui.editor.setText("metti un cappello al gatto")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, started, _ = ui.calls[-1]
    assert method == "run.start"
    started({"run": {"id": "photo-edit", "project_id": "project", "session_id": "chat", "state": "queued",
                     "created_at": "2026-12-10T10:02:00Z"}})
    # It went with its first edit: it does not leave a second time with the next message.
    assert ui.view.draftImages == []
    assert ui.view.draft_image_ids() == []


def test_a_photo_leaves_the_composer_even_when_the_editor_was_closed_before_the_start(app, qtbot):
    ui = app()
    photo = picture_copy(ui.view, 400, 300)
    assert ui.view.addDraftImage({**photo, "preview_url": ui.view.imagePreview(photo)}, ("project", "chat"))
    ui.editor.openPhoto(photo)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    ui.editor.setText("più luce")
    ui.editor.submit()
    method, _, started, _ = ui.calls[-1]
    assert method == "run.start"
    ui.editor.close()
    started({"run": {"id": "late", "project_id": "project", "session_id": "chat", "state": "queued",
                     "created_at": "2026-12-10T10:02:00Z"}})
    assert ui.view.draftImages == []


def test_a_photo_of_a_sent_message_is_editable_but_never_what_the_editor_prepared(app, qtbot):
    ui = app()
    photo = picture_copy(ui.view, 360, 270, color="#8a6f50")
    highlight = {**picture_copy(ui.view, 360, 270, color="#ff00c8"),
                 "edit": {"kind": "highlight", "session_id": "chat", "source": photo["id"]}}
    reduced = {**picture_copy(ui.view, 180, 135), "edit": {"kind": "reduced", "session_id": "chat",
                                                           "source": photo["id"]}}
    ui.view._runs["sent"] = {"id": "sent", "project_id": "project", "session_id": "chat",
                             "created_at": "2026-12-10T10:05:00Z", "state": "completed"}
    ui.emit("sent", "message.user", {"content": "Seleziona — un vaso", "attachments": [photo, highlight, reduced]})
    qtbot.waitUntil(lambda: (found := ui.find("editPhoto_" + photo["id"])) is not None and found.isVisible())
    for prepared in (highlight, reduced):
        shown = ui.find("editPhoto_" + prepared["id"])
        assert shown is None or not shown.isVisible()
        assert not ui.editor.canEdit(prepared)
    # A sent photo is never removed from its message.
    removed = ui.find("removeImage_" + photo["id"])
    assert removed is None or not removed.isVisible()
    click(ui.window, ui.find("editPhoto_" + photo["id"]))
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    assert ui.last("image_edit.versions")[1] == {"session_id": "chat", "image_id": photo["id"]}
    ui.editor.close()

    # In a chat with another provider the button is not there: Kira does not switch provider.
    ui.view._session = {**ui.view._session, "backend": "ollama", "model": "llama"}
    ui.view.changed.emit()
    qtbot.waitUntil(lambda: not ui.find("editPhoto_" + photo["id"]).isVisible())
    assert not ui.editor.property("chatEditable")


def test_a_large_photo_goes_reduced_and_the_editor_says_what_happens_to_its_resolution(app, qtbot):
    ui = app()
    photo = picture_copy(ui.view, 4000, 3000, color="#5d7a52")
    ui.editor.openImage(photo)
    page = ui.find("imageEditorPage")
    qtbot.waitUntil(page.isVisible)
    notice = ui.find("imageEditorSizeNotice")
    assert notice.isVisible()
    assert notice.property("text") == ("Foto grande (4000 × 3000): l'immagine nuova avrà la risoluzione del modello, "
                                       "più bassa.")
    ui.editor.selectTool("select")
    assert notice.property("text") == ("Foto grande (4000 × 3000): il resto resta a piena risoluzione, solo la zona "
                                       "cambiata avrà la risoluzione del modello.")
    ui.editor.selectTool("format")
    assert notice.property("text").endswith("più bassa.")

    # Describe on a large photo: the service prepares the reduced copy, which goes alone.
    ui.editor.selectTool("describe")
    ui.editor.setText("più luce")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "image_edit.prepare" and params == {"session_id": "chat", "source": photo["id"], "tool": "describe"}
    copy = str(uuid.uuid4())
    received({"image_edit": {"tool": "describe", "source": photo["id"], "reduced": copy},
              "attachments": [{"id": copy, "name": "foto-2048px.png"}]})
    method, params, _, failed = ui.calls[-1]
    assert method == "run.start" and params["attachments"] == [copy]
    assert params["image_edit"] == {"tool": "describe", "source": photo["id"], "reduced": copy, "note": "più luce"}
    failed({"code": "INVALID_ARGUMENT", "message": "No"})
    ui.editor.dismissError()

    # Select: the reduced copy and its highlighted twin, never the full photo.
    ui.editor.selectTool("select")
    area = ui.find("imageEditorBrushArea")
    qtbot.waitUntil(lambda: area.isVisible() and area.width() > 100)
    point = at(area, area.width() * 0.5, area.height() * 0.5)
    QTest.mousePress(ui.window, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseRelease(ui.window, Qt.MouseButton.LeftButton, pos=point)
    ui.editor.setText("un vaso")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "image_edit.prepare" and params["tool"] == "select"
    zone = str(uuid.uuid4())
    received({"image_edit": {"tool": "select", "source": photo["id"], "reduced": copy, "mask": str(uuid.uuid4()),
                             "highlight": zone},
              "attachments": [{"id": copy, "name": "foto-2048px.png"}, {"id": zone, "name": "foto-zone.png"}]})
    method, params, _, _ = ui.calls[-1]
    assert method == "run.start" and params["attachments"] == [copy, zone]


# ------------------------------------------------------------------------------------- prices
def test_prices_have_three_decimals_below_ten_cents_and_two_from_ten_cents_up(app, qtbot):
    from kira.ui.image_editor import amount_text

    assert amount_text(0.0551, "EUR") == "0,055 €" and amount_text(0.06, "EUR") == "0,060 €"
    assert amount_text(0.18, "EUR") == "0,18 €" and amount_text(0.1, "EUR") == "0,10 €"
    # An amount that rounds up to ten cents is written as one: «0,10 €», never «0,100 €».
    assert amount_text(0.09996, "EUR") == "0,10 €" and amount_text(0.0994, "EUR") == "0,099 €"
    assert amount_text(0.055, "USD") == "$0,055" and amount_text(0.134, "USD") == "$0,13"

    ui = app()
    ui.view._catalogs["kira_cloud"]["models"].insert(1, {
        "id": "nano-banana-pro", "name": "Nano Banana Pro", "max_reference_images": 14,
        "image_edit_tools": ALL_TOOLS, "data_retention": RETAINED,
        "pricing": {"currency": "EUR", "per_image": 0.1245, "per_reference_image": 0.0022},
        "capabilities": {"tools": False, "images": True, "image_generation": True}})
    open_editor(ui, qtbot)
    original = dict(ui.picture)
    # Below ten cents: three decimals, on the button and on Retry.
    assert ui.editor.property("submitText") == "Modifica · circa 0,053 €"
    ui.editor.setModel("nano-banana-pro")
    # From ten cents up: two decimals everywhere the editor shows a price.
    assert ui.editor.property("submitText") == "Modifica · circa 0,13 €"
    ui.editor.selectTool("select")
    assert ui.editor.property("priceText") == "circa 0,13 €"
    ui.editor.selectTool("describe")
    ui.editor.setText("più luce")
    click(ui.window, ui.find("imageEditorSubmit"))
    method, params, received, _ = ui.calls[-1]
    assert method == "session.configure"
    received({"session": {**ui.view._session, "model": "nano-banana-pro"}})
    qtbot.waitUntil(lambda: "run.start" in ui.methods())
    ui.last("run.start")[2]({"run": {"id": "pro", "project_id": "project", "session_id": "chat",
                                     "state": "queued", "created_at": "2026-12-10T10:02:00Z"}})
    ui.emit("pro", "tool.completed", {"tool_id": "t", "name": "kira_cloud.image_generation", "result": {
        "ok": False, "error": {"code": "image_failed", "message": "no"}}})
    ui.emit("pro", "run.state", {"state": "failed"})
    assert ui.find("imageEditorRetry").property("text") == "Riprova · circa 0,13 €"

    # The real cost of each version, with the same rule.
    ui.editor.dismissError()
    edited, cheap = picture_copy(ui.view, color="#20304a"), picture_copy(ui.view, color="#30404a")
    ui.last("image_edit.versions")[2]({"root": original["id"], "versions": [
        {**original, "parent": "", "tool": "", "cost": {}, "model": "nano-banana-3", "run_id": "first"},
        {**edited, "parent": original["id"], "tool": "describe", "cost": {"eur": 0.1312, "usd": None},
         "model": "nano-banana-pro", "run_id": "pro", "origin": "generated"},
        {**cheap, "parent": original["id"], "tool": "select", "cost": {"eur": 0.0601, "usd": None},
         "model": "nano-banana-3", "run_id": "cheap", "origin": "generated"}]})
    assert [row["title"] for row in ui.editor.property("versions")] == [
        "Originale · creata in chat", "1 · Descrivi · 0,13 €", "2 · Seleziona · 0,060 €"]


# ------------------------------------------------------------------------------- the top bar
def bar_state(ui):
    """What the top bar shows, and which of its words are cut."""
    page = ui.find("imageEditorPage")
    right = page.mapToScene(page.boundingRect().topRight()).x()
    cut = [child.property("text") for child in walk(ui.find("imageEditorTopBar"))
           if child.isVisible() and child.metaObject().className() == "QQuickText" and child.property("truncated")]
    outside = [name for name in ("imageEditorBack", "imageEditorModel", "imageEditorSave", "imageEditorVersionsToggle",
                                 "imageEditorAfter")
               if ui.find(name).mapToScene(ui.find(name).boundingRect().topRight()).x() > right + 1]
    return {"cut": cut, "outside": outside, "title": ui.find("imageEditorTitle").isVisible(),
            "chip": ui.find("imageEditorRetention").isVisible(),
            "shield": ui.find("imageEditorRetentionShield").isVisible()}


@pytest.mark.parametrize("family,size", [("", 13), ("DejaVu Sans", 15), ("DejaVu Sans", 16)])
def test_the_top_bar_keeps_the_way_back_the_model_and_its_retention_whole(app, qtbot, family, size):
    ui = app()
    appearance = ui.engine.rootContext().contextProperty("appearance")
    if family:
        appearance.setStyle("ui_family", family)
    appearance.setOption("ui_size", size)
    qtbot.waitUntil(lambda: appearance.property("uiFont").pixelSize() == size)
    open_editor(ui, qtbot)
    # The longest words of the catalog: «Senza conservazione zero (fino a 30 giorni)».
    assert ui.editor.property("retention")["label"] == "Senza conservazione zero (fino a 30 giorni)"
    for language in ("it", "en"):
        ui.localization.setLanguage(language)
        ui.window.resize(1380, 900)
        qtbot.wait(80)
        state = bar_state(ui)
        # The size of the owner's window: everything whole, the retention with its words.
        assert state["cut"] == [] and state["outside"] == [], (language, state)
        assert state["chip"] and not state["shield"], (language, state)
        ui.window.resize(1093, 614)
        qtbot.wait(80)
        state = bar_state(ui)
        assert state["cut"] == [] and state["outside"] == [], (language, state)
    ui.localization.setLanguage("it")


def test_a_really_narrow_window_keeps_the_shield_and_its_words_in_the_tooltip(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    ui.window.resize(1380, 900)
    qtbot.wait(80)
    assert bar_state(ui)["title"]  # with room to spare, the title too
    ui.window.resize(900, 600)
    qtbot.wait(80)
    state = bar_state(ui)
    assert not state["title"] and not state["chip"] and state["shield"], state
    assert state["cut"] == [] and state["outside"] == [], state
    shield = ui.find("imageEditorRetentionShield")
    assert evaluate(shield, "Accessible.name") == "Senza conservazione zero (fino a 30 giorni)"
    assert "Senza conservazione zero (fino a 30 giorni)" in evaluate(ui.find("imageEditorModel"), "Accessible.name")
    # The shield alone is round, without its words, and hovering it says the same as the whole label.
    assert shield.width() == shield.height() and not item(shield, "retentionWords").isVisible()
    tip = hover_tip(ui, qtbot, shield)
    assert tip.findChild(QObject, "retentionTipExplanation").property("text") == EXPLAINED


EXPLAINED = ("Chi esegue questo modello può conservare testi, immagini e audio fino a 30 giorni, per esempio per "
             "i controlli contro gli abusi.")


def hover_tip(ui, qtbot, label):
    """The tooltip of a retention label, shown by hovering it."""
    QTest.mouseMove(ui.window, center(label))
    tip = label.findChild(QObject, "retentionTip")
    qtbot.waitUntil(lambda: tip.property("visible") is True, timeout=2000)
    words = [child.property("text") for child in walk(tip.property("contentItem"))
             if child.metaObject().className() == "QQuickText"]
    assert words[0] == label.property("words")
    QTest.mouseMove(ui.window, QPoint(5, 5))
    qtbot.waitUntil(lambda: tip.property("visible") is False, timeout=2000)
    return tip


def test_the_retention_in_the_top_bar_explains_itself_like_the_one_under_the_text_field(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    qtbot.wait(80)
    chip = ui.find("imageEditorRetention")
    assert chip.isVisible() and chip.property("explains") is True
    assert evaluate(chip, "Accessible.description") == EXPLAINED
    tip = hover_tip(ui, qtbot, chip)
    assert tip.findChild(QObject, "retentionTipExplanation").property("text") == EXPLAINED


def test_the_model_list_of_the_editor_shows_each_retention_in_a_column_like_the_chat(app, qtbot):
    ui = app()
    open_editor(ui, qtbot)
    qtbot.wait(80)
    picker = ui.find("imageEditorModel")
    assert picker.property("trailingWidth") > 0
    click(ui.window, picker)
    qtbot.waitUntil(lambda: evaluate(picker, "popup.opened") is True, timeout=2000)
    qtbot.wait(80)
    popup = evaluate(picker, "popup")
    content = evaluate(picker, "popup.contentItem")
    rows = {}
    entries = [child for child in walk(content) if child.property("hasTrailing") is not None]
    for entry in entries:
        label = item(entry, "comboRowTrailing").property("item")
        rows[entry.property("text")] = (label, item(entry, "comboRowDetail").property("text"))
    assert set(rows) == {"Nano Banana 3", "Seedream", "Single", "Blind"}
    # The gateway's words in a column, never in the detail; a model without them leaves it empty.
    banana, seedream = rows["Nano Banana 3"][0], rows["Seedream"][0]
    assert banana.property("words") == "Senza conservazione zero (fino a 30 giorni)" and not banana.property("pill")
    assert seedream.property("words") == "Conservazione zero"
    assert rows["Single"][0] is None and rows["Blind"] == (None, "Non modifica immagini")
    assert rows["Nano Banana 3"][1] == "" and rows["Seedream"][1] == ""
    left = lambda label: label.mapToScene(QPointF(0, 0)).x()  # noqa: E731
    assert abs(left(banana) - left(seedream)) < 1
    # The words are whole: the list opens from the picker to the end of the bar.
    assert not item(banana, "retentionWords").property("truncated")
    assert popup.property("width") > picker.width()
    bar = ui.find("imageEditorTopBar")
    assert left(banana) + banana.width() <= bar.mapToScene(QPointF(bar.width(), 0)).x()
    # The row's accessible name carries the words too.
    names = [evaluate(entry, "Accessible.name") for entry in entries]
    assert "Nano Banana 3, Senza conservazione zero (fino a 30 giorni)" in names
    QTest.keyClick(ui.window, Qt.Key.Key_Escape)


@pytest.mark.parametrize("size", [13, 16])
def test_every_edit_button_keeps_its_word_whole(app, qtbot, size):
    ui = app()
    appearance = ui.engine.rootContext().contextProperty("appearance")
    appearance.setOption("ui_size", size)
    qtbot.waitUntil(lambda: appearance.property("uiFont").pixelSize() == size)
    photo = picture_copy(ui.view, 400, 300, color="#6a8fb0")
    ui.view.addDraftImage({**photo, "preview_url": ui.view.imagePreview(photo)}, ("project", "chat"))
    saved = Path(ui.view._project["root"]) / "generated_images" / ui.picture["name"]
    ui.emit("first", "message.completed", {"content": "", "item_id": "answer",
                                           "attachments": [{**ui.picture, "path": str(saved)}]})
    names = ("editImage_" + ui.picture["id"], "editPhoto_" + photo["id"])
    qtbot.waitUntil(lambda: all((found := ui.find(name)) is not None and found.isVisible() for name in names))
    for language, word in (("it", "Modifica"), ("en", "Edit")):
        ui.localization.setLanguage(language)
        qtbot.wait(60)
        for name in names:
            labels = [child for child in walk(ui.find(name)) if child.metaObject().className() == "QQuickText"
                      and child.property("text") == word]
            assert labels and not any(label.property("truncated") for label in labels), (name, language)
    ui.localization.setLanguage("it")
