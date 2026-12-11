"""Data retention in the window: the model list, the zero-retention filter, the cards and the composer line.

Real Main.qml with a synthetic Kira Cloud catalog and a recording client: nothing is sent anywhere.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from test_data_retention import ROWS, kept, text, zero

LEGEND = ("Kira Cloud manda le richieste solo a server che non conservano testi, immagini e audio dopo la "
          "risposta. Con gli altri modelli chi li esegue può conservarli per un periodo limitato (tra parentesi, "
          "se lo dichiara), per esempio per i controlli contro gli abusi.")
HINT = "Nella pagina Modelli il filtro «Conservazione zero» mostra solo i modelli che non conservano i dati."


def walk(root):
    yield root
    for child in root.childItems():
        yield from walk(child)


def named(window, name):
    return next((item for item in walk(window.contentItem()) if item.objectName() == name), None)


def inside(root, name):
    return [item for item in walk(root) if item.objectName() == name]


def evaluate(item, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def click(window, item):
    assert item is not None and item.isVisible() and item.isEnabled()
    center = item.mapToScene(item.boundingRect().center())
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(round(center.x()), round(center.y())))


def contrast(first, second):
    def luminance(color):
        channels = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                    for value in (color.redF(), color.greenF(), color.blueF())]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    high, low = sorted((luminance(QColor(first)), luminance(QColor(second))), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.fixture
def app_window(qapp, qtbot, qtlog, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._connected_value = True
    workspace._project = {"id": "p", "name": "Documenti", "root": str(tmp_path / "p"),
                          "permission": "project_write", "memory": {}}
    workspace._projects = [workspace._project]
    workspace._backend, workspace._model, workspace._effort = "kira_cloud", "auto", ""
    workspace._catalogs = {"kira_cloud": {"available": True, "account": {"connected": True, "plan_active": True},
                                          "models": [dict(row) for row in ROWS]},
                           "ollama": {"available": True, "models": [{"id": f"local-{index}", "name": f"Local {index}",
                                                                     "family": "Local" if index % 2 else "Other"}
                                                                    for index in range(10)]}}
    workspace._preferences["onboarding_complete"] = True
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: True)
    engine = create_engine(workspace)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    window.resize(1380, 900)
    window.setProperty("page", 0)
    qtbot.wait(80)
    yield workspace, window, engine
    assert not any("ReferenceError" in record.message or "binding loop" in record.message.lower()
                   or "TypeError:" in record.message for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def switch(workspace, qtbot, backend, model):
    workspace._backend, workspace._model = backend, model
    workspace.changed.emit()
    qtbot.wait(60)


def list_rows(box):
    """The open list's rows: name, retention label (or None) and the label's left edge."""
    rows = []
    for entry in inside(evaluate(box, "popup.contentItem"), ""):
        if entry.property("hasTrailing") is None:
            continue
        loader = inside(entry, "comboRowTrailing")[0]
        label = loader.property("item")
        rows.append((entry.property("text"), label, loader.mapToScene(QPointF(0, 0)).x(), entry))
    return rows


def test_each_row_of_the_model_list_ends_with_its_retention_lined_up(app_window, qtbot):
    workspace, window, engine = app_window
    evaluate(window, "modelPopover.open()")
    qtbot.wait(80)
    box = window.findChild(QObject, "modelBox")
    evaluate(box, "popup.open()")
    qtbot.wait(120)
    rows = list_rows(box)
    assert len(rows) == len(ROWS)
    words = {name: label.property("words") for name, label, _, _ in rows}
    assert words["Auto"] == "Conservazione zero" and words["Alfa-Old"] == "Senza conservazione zero (fino a 30 giorni)"
    assert words["Beta-Sol"] == "Senza conservazione zero" and words["Delta-Open"] == "Non dichiarato"
    # One column: every label starts at the same place, none is cut, all are plain (no pill).
    assert len({round(x) for _, _, x, _ in rows}) == 1
    assert not any(label.property("shortened") or label.property("pill") for _, label, _, _ in rows)
    assert {label.property("iconName") for _, label, _, _ in rows} == {"shield-check", "shield-alert", "shield-question"}
    colors = engine.rootContext().contextProperty("appearance").property("colors")
    by_name = {name: (label, entry) for name, label, _, entry in rows}
    assert by_name["Gamma-Pro"][0].property("ink") == QColor(colors["warning"])
    assert by_name["Delta-Open"][0].property("ink") == QColor(colors["textSecondary"])
    # The row says it to a screen reader too; the label keeps the gateway's words as its name.
    assert by_name["Gamma-Pro"][1].property("text") == "Gamma-Pro"
    assert evaluate(by_name["Gamma-Pro"][1], "Accessible.name") == "Gamma-Pro, Senza conservazione zero (fino a 55 giorni)"
    assert evaluate(by_name["Gamma-Pro"][0], "Accessible.name") == "Senza conservazione zero (fino a 55 giorni)"
    assert "fino a 55 giorni" in evaluate(by_name["Gamma-Pro"][0], "Accessible.description")
    # The highlighted row: the label takes the row's highlighted text colour.
    box.setProperty("highlightedIndex", 0)
    qtbot.wait(40)
    highlighted = next(label for name, label, _, entry in rows if entry.property("highlighted"))
    assert highlighted.property("emphasized") is True
    assert highlighted.property("ink") == evaluate(box, "palette.highlightedText")
    # The list takes the whole panel, so names are not cut.
    column = window.findChild(QObject, "modelControlsExpanded")
    popup = evaluate(box, "popup")
    assert popup.property("width") == pytest.approx(column.width())
    assert popup.property("width") > box.width()
    evaluate(box, "popup.close()")

    # Another provider states nothing: the rows and the list are as before.
    switch(workspace, qtbot, "ollama", "local-1")
    assert box.property("trailingWidth") == 0
    evaluate(box, "popup.open()")
    qtbot.wait(120)
    assert all(label is None for _, label, _, _ in list_rows(box))
    assert evaluate(box, "popup").property("width") == pytest.approx(box.width())
    evaluate(box, "popup.close()")


def test_zero_retention_filter_appears_only_when_it_helps(app_window, qtbot):
    workspace, window, _ = app_window
    evaluate(window, "modelPopover.open()")
    qtbot.wait(80)
    chip = named(window, "popoverModelZeroRetention")
    box = window.findChild(QObject, "modelBox")
    assert chip.isVisible() and chip.property("text") == "Conservazione zero · 4" and not chip.property("checked")
    # Right after the kinds, before the order.
    kind = named(window, "popoverModelKind_image")
    assert kind.mapToScene(QPointF(0, 0)).x() < chip.mapToScene(QPointF(0, 0)).x()
    assert evaluate(chip, "Accessible.checkable") is True
    click(window, chip)
    qtbot.wait(60)
    assert workspace.modelView["zero_only"] is True and chip.property("checked")
    assert evaluate(chip, "Accessible.checked") is True
    # The model in use is zero already; the list shows only zero models.
    assert box.property("count") == 4
    assert named(window, "popoverModelReset").isVisible()
    # Within the text kind there are three.
    workspace.setModelKind("text")
    qtbot.wait(60)
    assert chip.property("text") == "Conservazione zero · 3" and box.property("count") == 3
    # A model in use that the filter hides stays listed, first, with its label.
    switch(workspace, qtbot, "kira_cloud", "gamma-pro")
    assert box.property("count") == 4 and box.property("currentIndex") == 0
    assert workspace.organizedModels[0]["data_retention"] == kept(55)
    click(window, named(window, "popoverModelReset"))
    qtbot.wait(60)
    assert workspace.modelView["zero_only"] is False and not chip.property("checked")
    assert box.property("count") == len(ROWS)

    # The same filter on the models page.
    evaluate(window, "modelPopover.close()")
    window.setProperty("page", 1)
    qtbot.wait(80)
    page_chip = named(window, "pageModelZeroRetention")
    assert page_chip.isVisible() and page_chip.property("text") == "Conservazione zero · 4"
    click(window, page_chip)
    qtbot.wait(60)
    assert workspace.modelView["zero_only"] is True and page_chip.property("checked")
    cards = sorted(item.objectName().removeprefix("modelCard_") for item in walk(window.contentItem())
                   if item.objectName().startswith("modelCard_") and item.isVisible())
    assert cards == ["alfa-pro", "auto", "beta-max", "beta-picture"]
    workspace.resetModelView()

    # A provider without retention, or a list with only one kind of model: no filter.
    switch(workspace, qtbot, "ollama", "local-1")
    assert not page_chip.isVisible()
    all_zero = [text(f"z{index}", "Alfa" if index % 2 else "Beta", zero()) for index in range(10)]
    workspace._catalogs["kira_cloud"]["models"] = all_zero
    switch(workspace, qtbot, "kira_cloud", "z1")
    assert named(window, "pageModelFilters").isVisible() and not page_chip.isVisible()


def test_models_page_cards_carry_the_pill_and_the_legend_explains_it(app_window, qtbot):
    workspace, window, engine = app_window
    window.setProperty("page", 1)
    qtbot.wait(100)
    colors = engine.rootContext().contextProperty("appearance").property("colors")
    auto = named(window, "modelRetention_auto")
    old = named(window, "modelRetention_alfa-old")
    assert auto.isVisible() and auto.property("pill") and auto.property("words") == "Conservazione zero"
    assert old.property("words") == "Senza conservazione zero (fino a 30 giorni)" and not old.property("shortened")
    assert evaluate(old, "border.color") == QColor(colors["warning"])
    # Under the name, above the description of what the model does.
    card = named(window, "modelCard_alfa-old")
    capability = named(window, "modelCapability_alfa-old")
    assert old.mapToItem(card, QPointF(0, 0)).y() < capability.mapToItem(card, QPointF(0, 0)).y()
    legend = named(window, "modelsRetentionLegend")
    bar = named(window, "pageModelFilters")
    assert legend.isVisible() and named(window, "modelsRetentionLegendText").property("text") == LEGEND
    assert legend.mapToScene(QPointF(0, 0)).y() > bar.mapToScene(QPointF(0, 0)).y()
    shield = named(window, "modelsRetentionLegendLabel")
    assert shield.property("words") == "Conservazione zero" and shield.property("ink") == QColor(colors["success"])

    # Another provider: no labels, no legend.
    switch(workspace, qtbot, "ollama", "local-1")
    assert not legend.isVisible()
    assert not [item for item in walk(window.contentItem())
                if item.objectName().startswith("modelRetention_") and item.isVisible()]


def test_the_line_under_the_composer_names_the_retention_of_the_model_in_use(app_window, qtbot):
    workspace, window, engine = app_window
    label = named(window, "chatRetention")
    # A new chat, before its first message: the label is there, the cost is not yet.
    assert workspace.sessionId == ""
    assert label.isVisible() and label.property("words") == "Conservazione zero" and not label.property("pill")
    assert not named(window, "chatCostSummary").isVisible() and not named(window, "chatRetentionSeparator").isVisible()
    assert evaluate(label, "Accessible.description") == (
        "Kira Cloud manda le richieste di questo modello solo a server che non conservano testi, immagini e audio "
        "dopo la risposta. " + HINT)
    assert label.findChild(QObject, "retentionTipHint").property("text") == HINT
    # It follows the model in use, at once, also for a picture model.
    switch(workspace, qtbot, "kira_cloud", "gamma-pro")
    assert label.property("words") == "Senza conservazione zero (fino a 55 giorni)"
    assert label.findChild(QObject, "retentionTipExplanation").property("text") == (
        "Chi esegue questo modello può conservare testi, immagini e audio fino a 55 giorni, per esempio per i "
        "controlli contro gli abusi.")
    switch(workspace, qtbot, "kira_cloud", "beta-sol")
    assert label.findChild(QObject, "retentionTipExplanation").property("text").endswith(
        "per un periodo limitato, per esempio per i controlli contro gli abusi.")
    switch(workspace, qtbot, "kira_cloud", "delta-open")
    assert label.property("words") == "Non dichiarato" and label.property("iconName") == "shield-question"
    switch(workspace, qtbot, "kira_cloud", "alfa-picture")
    assert workspace.imageGenerationSelected and label.property("words") == "Senza conservazione zero (fino a 30 giorni)"
    # Hovering shows the explanation and the way to the filter.
    switch(workspace, qtbot, "kira_cloud", "gamma-pro")
    center = label.mapToScene(label.boundingRect().center())
    QTest.mouseMove(window, QPoint(round(center.x()), round(center.y())))
    tip = label.findChild(QObject, "retentionTip")
    qtbot.waitUntil(lambda: tip.property("visible") is True, timeout=2000)
    QTest.mouseMove(window, QPoint(10, 10))

    # The language follows the interface.
    localization = engine.rootContext().contextProperty("localization")
    localization.setLanguage("en")
    qtbot.wait(80)
    assert label.property("words") == "No zero data retention (up to 55 days)"
    assert evaluate(label, "Accessible.description") == (
        "Whoever runs this model may keep text, images and audio for up to 55 days, for example for abuse checks. "
        "On the Models page, the “Zero data retention” filter shows only the models that do not keep data.")
    localization.setLanguage("it")
    qtbot.wait(80)
    assert label.property("words") == "Senza conservazione zero (fino a 55 giorni)"

    # Another provider: the line is exactly as before.
    switch(workspace, qtbot, "ollama", "local-1")
    assert not label.isVisible()
    assert not named(window, "chatRetentionSeparator").isVisible()
    permission = named(window, "chatPermissionSummary")
    assert evaluate(permission, "Layout.preferredWidth") == -1


@pytest.mark.parametrize("language", ["it", "en"])
def test_a_small_window_keeps_every_retention_text_whole(app_window, qtbot, language):
    workspace, window, engine = app_window
    engine.rootContext().contextProperty("localization").setLanguage(language)
    window.resize(1093, 614)
    switch(workspace, qtbot, "kira_cloud", "gamma-pro")
    label = named(window, "chatRetention")
    permission = named(window, "chatPermissionSummary")
    assert label.isVisible() and not label.property("shortened") and not permission.property("truncated")
    footnote = named(window, "chatFootnote")
    right = footnote.mapToScene(QPointF(footnote.width(), 0)).x()
    assert label.mapToScene(QPointF(label.width(), 0)).x() <= right + 1
    evaluate(window, "modelPopover.open()")
    qtbot.wait(80)
    for name in ("popoverModelZeroRetention", "popoverModelKind_all"):
        assert named(window, name).isVisible()
    box = window.findChild(QObject, "modelBox")
    evaluate(box, "popup.open()")
    qtbot.wait(120)
    rows = list_rows(box)
    assert rows and not any(label.property("shortened") for _, label, _, _ in rows)
    evaluate(box, "popup.close()")
    evaluate(window, "modelPopover.close()")
    window.setProperty("page", 1)
    qtbot.wait(80)
    assert not named(window, "modelRetention_gamma-pro").property("shortened")


def test_when_room_runs_out_the_permission_text_wraps_first_then_the_words_shorten(app_window, qtbot):
    workspace, window, _ = app_window
    switch(workspace, qtbot, "kira_cloud", "gamma-pro")
    label = named(window, "chatRetention")
    permission = named(window, "chatPermissionSummary")
    footnote = named(window, "chatFootnote")
    full = label.property("implicitWidth")
    one_line = permission.property("lineCount")
    # Narrow the line: first the permission text takes two lines, the label stays whole.
    evaluate(footnote, f"Layout.maximumWidth = {round(full + 200)}")
    qtbot.wait(80)
    assert permission.property("lineCount") > one_line and not label.property("shortened")
    # Narrower still: the words end in an ellipsis, the shield and the full words for a screen reader stay.
    # (the permission text keeps 140 px, the lock 12, and the gaps between them)
    evaluate(footnote, f"Layout.maximumWidth = {round(12 + 5 + 140 + 5 + full * 0.6)}")
    qtbot.wait(80)
    assert label.property("shortened") is True and label.width() < full
    assert inside(label, "retentionShield")[0].isVisible()
    assert evaluate(label, "Accessible.name") == "Senza conservazione zero (fino a 55 giorni)"
    assert "fino a 55 giorni" in evaluate(label, "Accessible.description")


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_retention_colours_are_readable_in_both_themes(app_window, qtbot, mode):
    _, window, engine = app_window
    appearance = engine.rootContext().contextProperty("appearance")
    appearance.setOption("mode", mode)
    qtbot.wait(40)
    colors = appearance.property("colors")
    for ink in ("success", "warning", "textSecondary"):
        for surface in ("background", "surface", "surfaceAlt", "surfaceRaised"):
            assert contrast(colors[ink], colors[surface]) >= 4.5, (mode, ink, surface)
    # The pill's own tint and the checked filter.
    for ink in ("success", "warning"):
        tint = QColor(colors[ink])
        base = QColor(colors["surface"])
        mixed = QColor.fromRgbF(*(0.9 * b + 0.1 * t for b, t in zip(
            (base.redF(), base.greenF(), base.blueF()), (tint.redF(), tint.greenF(), tint.blueF()), strict=True)))
        assert contrast(tint, mixed) >= 4.5, (mode, ink)
    assert contrast(colors["background"], colors["success"]) >= 4.5
