"""Real Qt chat interactions with synthetic projects, never a provider run."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace


def item(root, name):
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := item(child, name):
            return found
    return None


def evaluate(obj, code):
    expression = QQmlExpression(QQmlEngine.contextForObject(obj), obj, code)
    result, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return result


def click(window, control):
    QTest.mouseClick(window, Qt.MouseButton.LeftButton,
                     pos=control.mapToScene(control.boundingRect().center()).toPoint())


@pytest.fixture
def chat_ui(qapp, tmp_path, qtbot, qtlog, monkeypatch):
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    view = Workspace(paths)
    view._project = {"id": "synthetic", "name": "Chat layout fixture", "root": str(tmp_path),
                     "permission": "read_only"}
    requests = []
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: requests.append(args))
    engine = create_engine(view)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    qtbot.wait(60)
    yield view, window, paths, requests
    assert not any("binding loop" in record.message.lower() for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_sidebar_default_toggle_persists_without_provider_calls(chat_ui, qtbot):
    view, window, paths, requests = chat_ui
    root = window.contentItem()
    panel = item(root, "detailsPanel")
    toggle = item(root, "detailsToggle")
    conversation = item(root, "conversation")
    assert not panel.isVisible() and toggle.isVisible()
    wide = conversation.width()
    click(window, toggle)
    qtbot.wait(50)
    assert panel.isVisible() and view.uiPreferences["details_visible"]
    assert conversation.width() < wide - 200
    restored = Workspace(paths)
    try:
        assert restored.uiPreferences["details_visible"]
    finally:
        restored.close()
        restored.deleteLater()
    toggle.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    qtbot.wait(40)
    assert not panel.isVisible()
    assert not requests


def test_narrow_details_overlay_has_real_content_and_close(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    window.resize(880, 620)
    qtbot.wait(40)
    toggle = item(window.contentItem(), "detailsToggle")
    assert toggle.isVisible()
    click(window, toggle)
    drawer = window.findChild(QObject, "detailsDrawer")
    qtbot.waitUntil(lambda: drawer.property("opened"))
    # The drawer holds the work panel: its tabs, the session's cards and its close button.
    close = window.findChild(QObject, "workPanelClose")
    assert view.uiPreferences["details_visible"]
    assert close.isVisible() and close.width() >= 30
    panel = window.findChild(QObject, "workPanel")
    assert item(panel, "workPanelTab_session").property("checked")
    assert item(panel, "workPanelModelCard").isVisible()
    click(window, close)
    qtbot.waitUntil(lambda: not drawer.property("visible"))
    qtbot.waitUntil(lambda: not view.uiPreferences["details_visible"])
    click(window, toggle)
    qtbot.waitUntil(lambda: drawer.property("opened"))
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not view.uiPreferences["details_visible"])


def test_chat_scrollbar_drag_and_new_output_keep_reading_position(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    for index in range(65):
        view.transcript.append(kind="assistant", title="KIRA", body=f"Result {index}\n" * 8)
    qtbot.wait(120)
    root = window.contentItem()
    conversation = item(root, "conversation")
    bar = item(root, "conversationScrollBar")
    thumb = item(bar, "scrollThumb")
    assert bar.width() >= 16 and thumb.height() >= 35
    assert bar.isVisible()
    before = conversation.property("contentY")
    center = thumb.mapToScene(thumb.boundingRect().center()).toPoint()
    destination = bar.mapToScene(QPointF(bar.width() / 2, bar.height() / 3)).toPoint()
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(window, destination, delay=80)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=destination)
    qtbot.wait(100)
    assert conversation.property("contentY") < before - 100
    assert not window.property("followOutput")
    position = conversation.property("contentY")
    view.transcript.append(kind="assistant", title="KIRA", body="A new result\n" * 20)
    view.transcriptChanged.emit()
    qtbot.wait(100)
    assert not window.property("followOutput")
    assert conversation.property("contentY") == pytest.approx(position, abs=2)
    # Every visible card reserves the whole scrollbar hit area plus a gutter.
    for child in conversation.childItems():
        for entry in child.childItems():
            if entry.objectName().startswith("messageEntry_"):
                assert entry.width() <= conversation.width() - bar.width() - 8


def test_chat_font_sizes_update_message_and_composer_independently_of_code(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    view.transcript.append(kind="assistant", title="KIRA", body="Synthetic **message**")
    view.transcript.append(kind="tool", title="Check", body="synthetic result")
    view.setUiPreference("chat_font_size", 19)
    qtbot.wait(50)
    root = window.contentItem()
    for name, size in (("messageText_0", 19), ("messageText_1", 12), ("prompt", 19)):
        assert evaluate(item(root, name), "font.pixelSize") == size


@pytest.mark.parametrize("tray", [True, False])
def test_closing_the_window_hides_it_or_quits_without_an_icon(chat_ui, qtbot, tray):
    view, window, _, requests = chat_ui
    exits = []
    view.desktop.configure(tray_available=tray)
    view.desktop.attach_window(window)
    view.desktop.set_exit(exits.append)
    view.setUiPreference("close_question_seen", True)
    window.close()
    qtbot.wait(40)
    assert not window.isVisible()
    # Not connected: with the icon Kira stays next to the clock, without it quits at once.
    assert exits == ([] if tray else [0])
    assert not requests


def test_the_first_close_asks_inside_the_window(chat_ui, qtbot):
    view, window, _, requests = chat_ui
    view.desktop.configure(tray_available=True)
    view.desktop.attach_window(window)
    window.close()
    qtbot.wait(40)
    question = window.findChild(QObject, "closeQuestion")
    assert window.isVisible() and question.property("visible")
    stay = window.findChild(QObject, "closeQuestionStay")
    assert stay is not None and stay.isVisible()
    click(window, stay)
    qtbot.wait(40)
    assert not window.isVisible() and view.uiPreferences["close_question_seen"] is True
    assert view.uiPreferences["close_action"] == "tray" and not requests


def test_new_project_default_permission_does_not_mutate_current(chat_ui, qtbot):
    view, window, _, requests = chat_ui
    view.setUiPreference("default_permission", "project_write")
    QTest.keyClick(window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    qtbot.wait(50)
    permission = item(window.contentItem(), "newProjectPermission")
    assert permission.isVisible() and permission.property("currentIndex") == 1
    assert view.project["permission"] == "read_only" and not requests


def test_details_preference_follows_window_size_without_changing_selection(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    view.setUiPreference("details_visible", True)
    qtbot.wait(40)
    assert item(window.contentItem(), "detailsPanel").isVisible()
    window.resize(880, 620)
    drawer = window.findChild(QObject, "detailsDrawer")
    qtbot.waitUntil(lambda: drawer.property("opened"))
    assert view.uiPreferences["details_visible"]
    window.resize(1380, 900)
    qtbot.waitUntil(lambda: not drawer.property("visible"))
    qtbot.wait(50)
    assert view.uiPreferences["details_visible"]
    assert item(window.contentItem(), "detailsPanel").isVisible()


def test_activity_dots_pause_for_reduced_motion_waits_and_hidden_window(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    view._connected_value = True
    view._session = {"id": "activity-chat", "project_id": "synthetic", "backend": "ollama",
                     "model": "fixture-model", "settings": {}}
    view._sessions = [view._session]
    view._runs = {"synthetic": {"id": "synthetic", "state": "running",
                                "session_id": "activity-chat", "project_id": "synthetic"}}
    view.changed.emit()
    qtbot.wait(50)
    activity = item(window.contentItem(), "activityIndicator")
    assert activity.property("label") == "Sto pensando…"
    assert activity.property("animating")
    view.setUiPreference("reduce_motion", True)
    qtbot.wait(30)
    assert not activity.property("animating")
    assert activity.property("label") == "Sto pensando…"
    view.setUiPreference("reduce_motion", False)
    qtbot.wait(30)
    assert activity.property("animating")
    window.showMinimized()
    qtbot.wait(30)
    assert not activity.property("animating")
    window.showNormal()
    qtbot.wait(30)
    assert activity.property("animating")
    window.hide()
    qtbot.wait(30)
    assert not activity.property("animating")
    window.show()
    view._runs["synthetic"]["state"] = "awaiting_input"
    view.changed.emit()
    qtbot.wait(40)
    assert not activity.property("animating")
    assert activity.property("label") != "Sto pensando…"
    view._runs["synthetic"]["state"] = "running"
    view._connected_value = False
    view.changed.emit()
    qtbot.wait(40)
    assert not activity.property("animating")


def test_chat_defaults_to_reading_column_and_jump_button_stays_clear_of_scrollbar(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    window.resize(1680, 900)
    for index in range(45):
        view.transcript.append(kind="assistant", title="KIRA", body=f"Wide layout item {index}\n" + "Content line. " * 18)
    qtbot.wait(100)
    root = window.contentItem()
    conversation = item(root, "conversation")
    bar = item(root, "conversationScrollBar")
    composer = item(root, "composerCard")
    jump = item(root, "jumpToLatestButton")
    # The composer lines up with the messages' reading column.
    assert composer.width() == pytest.approx(780)
    entry = next(
        entry for child in conversation.childItems() for entry in child.childItems()
        if entry.objectName().startswith("messageEntry_") and entry.width() > 0
    )
    # A centered reading column; the scrollbar stays at the edge of the chat area.
    assert entry.width() == pytest.approx(780)
    assert entry.x() == pytest.approx((conversation.width() - bar.width() - 8 - 780) / 2, abs=1)
    assert bar.mapToScene(QPointF(0, 0)).x() > entry.mapToScene(QPointF(entry.width(), 0)).x() + 100
    assert not jump.isVisible()

    # Drag thumb partway up: jump button appears cleanly centered and never touches the scrollbar.
    thumb = item(bar, "scrollThumb")
    center = thumb.mapToScene(thumb.boundingRect().center()).toPoint()
    destination = bar.mapToScene(QPointF(bar.width() / 2, bar.height() / 3)).toPoint()
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(window, destination, delay=60)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=destination)
    qtbot.wait(80)
    assert jump.isVisible()
    for width, height in ((1680, 900), (880, 620)):
        window.resize(width, height)
        qtbot.wait(50)
        jump_rect = jump.mapRectToScene(jump.boundingRect())
        bar_rect = bar.mapRectToScene(bar.boundingRect())
        conv_rect = conversation.mapRectToScene(conversation.boundingRect())
        assert jump_rect.left() >= conv_rect.left()
        assert jump_rect.right() <= bar_rect.left() - 8

    click(window, jump)
    qtbot.wait(80)
    assert window.property("followOutput")
    assert not jump.isVisible()


def test_projects_sidebar_button_shows_projects_sorted_by_latest_activity(chat_ui, qtbot):
    view, window, paths, _ = chat_ui
    view._projects = [
        {"id": "older", "name": "Older Project", "root": str(paths.data / "older"),
         "permission": "read_only", "created_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T10:00:00Z"},
        {"id": "synthetic", "name": "Chat layout fixture", "root": str(paths.data),
         "permission": "project_write", "created_at": "2026-01-01T08:00:00Z", "updated_at": "2026-01-01T08:00:00Z"},
        {"id": "middle", "name": "Middle Project", "root": str(paths.data / "middle"),
         "permission": "trusted_host", "created_at": "2026-01-02T12:00:00Z", "updated_at": "2026-01-02T12:00:00Z"},
    ]
    # Live run activity in the currently open project bumps it to the top of workspace.projects.
    view._runs = {"r1": {"id": "r1", "session_id": "s1", "state": "completed",
                         "created_at": "2026-01-03T15:00:00Z", "updated_at": "2026-01-03T15:00:00Z"}}
    view.changed.emit()
    qtbot.wait(50)
    assert [p["id"] for p in view.projects] == ["synthetic", "middle", "older"]

    root = window.contentItem()
    projects_nav = item(root, "projectsNavButton")
    overview = item(root, "projectsOverviewPage")
    split = item(root, "browserSplit")
    assert split.isVisible() and not overview.isVisible()

    click(window, projects_nav)
    qtbot.wait(60)
    assert window.property("projectsOverview")
    assert overview.isVisible() and not split.isVisible()
    card_top = item(root, "projectOverviewCard_synthetic")
    card_mid = item(root, "projectOverviewCard_middle")
    card_old = item(root, "projectOverviewCard_older")
    assert card_top.isVisible() and card_mid.isVisible() and card_old.isVisible()
    assert card_top.y() < card_mid.y() < card_old.y()

    click(window, item(root, "projectOverviewOpen_synthetic"))
    qtbot.wait(60)
    assert not window.property("projectsOverview")
    assert split.isVisible() and not overview.isVisible()


def test_user_bubble_is_compact_and_message_actions_appear_on_hover(chat_ui, qtbot):
    view, window, _, _ = chat_ui
    window.resize(1680, 900)
    view.transcript.append(kind="assistant", title="KIRA", body="Earlier synthetic reply", runId="r1")
    view.transcript.append(kind="user", title="TU", body="Short question?", runId="r2")
    view.transcript.append(kind="user", title="TU", body="A longer synthetic request. " * 40, runId="r3")
    view.transcript.append(kind="assistant", title="KIRA", body="Latest synthetic reply", runId="r3",
                           status="completo")
    qtbot.wait(120)
    root = window.contentItem()
    assert view.transcript.latestAssistantRow == 3
    short, long = item(root, "messageEntry_1"), item(root, "messageEntry_2")
    short_card = next(child for child in short.childItems() if child.property("radius") == 16)
    long_card = next(child for child in long.childItems() if child.property("radius") == 16)
    # Bubbles fit their text, right-aligned, and never exceed 75% of the column.
    assert short_card.width() < 260
    assert short_card.x() + short_card.width() == pytest.approx(short.width(), abs=1)
    assert long_card.width() == pytest.approx(long.width() * 0.75, abs=1)
    assert short_card.height() < 60
    assert item(root, "messageText_2").property("lineCount") > 2
    window.resize(1100, 800)
    qtbot.wait(80)
    assert long_card.width() == pytest.approx(long.width() * 0.75, abs=1)
    window.resize(1680, 900)
    qtbot.wait(80)
    assert long_card.width() == pytest.approx(long.width() * 0.75, abs=1)

    # Copy and source actions are hidden until hover or focus; Kira's latest reply keeps them.
    assert item(root, "messageActions_0").property("opacity") == 0
    assert item(root, "messageActions_1").property("opacity") == 0
    assert item(root, "messageActions_3").property("opacity") == 1
    for name in ("messageCopy_0", "messageSource_0", "messageCopy_1"):
        assert item(root, name).isVisible()
    copy = item(root, "messageCopy_1")
    assert copy.mapToScene(QPointF(copy.width(), 0)).x() < short_card.mapToScene(QPointF(0, 0)).x()
    QTest.mouseMove(window, short_card.mapToScene(short_card.boundingRect().center()).toPoint())
    qtbot.waitUntil(lambda: item(root, "messageActions_1").property("opacity") == 1)
    QTest.mouseMove(window, QPointF(2, 2).toPoint())
    qtbot.waitUntil(lambda: item(root, "messageActions_1").property("opacity") == 0)
    item(root, "messageCopy_0").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: item(root, "messageActions_0").property("opacity") == 1)
    QMetaObject.invokeMethod(item(root, "messageCopy_1"), "clicked")
    assert QGuiApplication.clipboard().text() == "Short question?"

    # Kira's header: name in sentence case with the muted state beside it.
    title = next(child for child in item(root, "messageStatus_3").parentItem().childItems()
                 if child.property("text") == "Kira")
    status = item(root, "messageStatus_3")
    assert status.property("text") == "completo"
    assert status.x() - (title.x() + title.width()) < 40
