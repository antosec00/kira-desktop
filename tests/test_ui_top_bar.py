"""The top bar keeps the chat title readable: icon actions beside it, never over it.

The account and its balance live once, in the sidebar's account card; "New project"
is the "+" beside Projects, and the rarely used commands are in the bar's "⋯" menu.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace

ACTIONS = ("projectResearchButton", "resumeWorkspaceButton", "quickActionsButton",
           "detailsToggle", "headerMoreButton")


def bounds(item):
    return item.mapRectToScene(item.boundingRect())


def evaluate(item, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def visual_item(root, name):
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := visual_item(child, name):
            return found
    return None


@pytest.fixture
def bar(qapp, qtbot, qtlog, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._connected_value = True
    workspace._project = {"id": "p", "name": "Guida di viaggio in montagna", "root": str(tmp_path / "p"),
                          "permission": "project_write", "memory": {}}
    workspace._projects = [workspace._project]
    workspace._session = {"id": "s", "project_id": "p", "backend": "ollama", "model": "m", "settings": {},
                          "title": "Capitolo sulle Dolomiti e sui rifugi"}
    workspace._sessions = [workspace._session]
    workspace._preferences["onboarding_complete"] = True
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: True)
    engine = create_engine(workspace)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    yield workspace, window
    assert not any("binding loop" in record.message.lower() or "ReferenceError" in record.message
                   or "TypeError:" in record.message for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def connect_account(workspace):
    workspace.kiraCloudAccount._status = {"connected": True, "name": "Giulia Bianchi", "plan_label": "Kira Start",
                                          "plan_active": True, "currency": "EUR", "total_remaining": 14.2}
    workspace.kiraCloudAccount.changed.emit()


@pytest.mark.parametrize("connected", [False, True])
def test_nothing_in_the_top_bar_covers_the_chat_title_at_any_width(bar, qtbot, connected):
    workspace, window = bar
    if connected:
        connect_account(workspace)
    header = window.findChild(QObject, "projectHeader")
    title = window.findChild(QObject, "projectHeaderTitle")
    kicker = window.findChild(QObject, "projectHeaderKicker")
    theme = window.findChild(QObject, "themeToggle")
    actions = [window.findChild(QObject, name) for name in ACTIONS]
    # The bar no longer carries the account, its balance or the orange "New project" button.
    assert visual_item(window.contentItem(), "topBarKiraAccountButton") is None
    assert visual_item(window.contentItem(), "headerNewProjectButton") is None
    kicker_shown = []
    for width in (2000, 1500, 1280, 1000, 880):
        window.resize(width, 800)
        qtbot.wait(80)
        title_bounds = bounds(title)
        assert title.property("text") == "Capitolo sulle Dolomiti e sui rifugi"
        assert title_bounds.width() >= 150, width
        beside = [*actions, theme]
        for index, control in enumerate(beside):
            rect = bounds(control)
            assert control.isVisible(), (width, control.objectName())
            # Icons only: the name is in the tooltip and the accessible name.
            assert not control.property("text") and control.property("iconName"), control.objectName()
            assert control.property("toolTipText"), control.objectName()
            assert evaluate(control, "Accessible.name"), control.objectName()
            assert not rect.intersects(title_bounds), (width, control.objectName())
            assert bounds(header).adjusted(-1, -1, 1, 1).contains(rect), (width, control.objectName())
            assert all(not rect.intersects(bounds(other)) for other in beside[index + 1:]), (width, control.objectName())
        kicker_shown.append(kicker.isVisible())
        if kicker.isVisible():
            assert kicker.property("text") == "Guida di viaggio in montagna"
            assert not bounds(kicker).intersects(title_bounds)
    # The project name yields to the chat title only on narrow windows, and stays gone narrower.
    assert kicker_shown[0] and not kicker_shown[-1]
    assert kicker_shown == sorted(kicker_shown, reverse=True)


def test_more_menu_keeps_export_new_project_and_account(bar, qtbot):
    workspace, window = bar
    connect_account(workspace)
    window.resize(1440, 900)
    qtbot.wait(60)
    popup = window.findChild(QObject, "appTopMenuPopup")
    more = window.findChild(QObject, "headerMoreButton")
    assert QMetaObject.invokeMethod(more, "clicked")
    qtbot.waitUntil(lambda: popup.property("opened"))
    content = popup.property("contentItem")
    for name in ("projectExportButton", "menuMoreExportMemory", "headerNewProjectButton",
                 "topBarKiraAccountButton", "menuMoreSettings"):
        entry = visual_item(content, name)
        assert entry is not None and entry.isVisible() and entry.isEnabled(), name
    assert visual_item(content, "headerNewProjectButton").property("text") == "Nuovo progetto…"
    # "New project" opens the same dialog as the sidebar's "+" and Ctrl+N.
    assert QMetaObject.invokeMethod(visual_item(content, "headerNewProjectButton"), "clicked")
    dialog = window.findChild(QObject, "newProjectDialog")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    QMetaObject.invokeMethod(dialog, "close")
    qtbot.waitUntil(lambda: not dialog.property("visible"))
    assert QMetaObject.invokeMethod(more, "clicked")
    qtbot.waitUntil(lambda: popup.property("opened"))
    assert QMetaObject.invokeMethod(visual_item(popup.property("contentItem"), "projectExportButton"), "clicked")
    qtbot.waitUntil(lambda: window.findChild(QObject, "projectExportDialog").property("opened"))
    assert not window.property("memoryExport")


def test_sidebar_new_project_plus_matches_the_old_button(bar, qtbot):
    workspace, window = bar
    window.resize(1440, 900)
    qtbot.wait(60)
    plus = visual_item(window.contentItem(), "sidebarNewProjectButton")
    assert plus.isVisible() and plus.property("toolTipText") == "Nuovo progetto · Ctrl+N"
    assert evaluate(plus, "Accessible.name") == "Nuovo progetto"
    assert QMetaObject.invokeMethod(plus, "clicked")
    dialog = window.findChild(QObject, "newProjectDialog")
    qtbot.waitUntil(lambda: dialog.property("opened"))


@pytest.mark.parametrize("connected", [False, True])
def test_account_card_shows_the_balance_once(bar, qtbot, connected):
    workspace, window = bar
    if connected:
        connect_account(workspace)
    window.resize(1440, 900)
    qtbot.wait(60)
    root = window.contentItem()
    card = visual_item(root, "kiraAccountNavButton")
    name = visual_item(card, "accountCardName")
    detail = visual_item(card, "accountCardDetail")
    dot = visual_item(card, "connectionDot")
    assert card.isVisible() and card.property("iconName") == "user"
    assert visual_item(root, "settingsNavButton").isVisible()
    assert dot.isVisible() and evaluate(dot, "Accessible.name") == workspace.connectionText
    assert workspace.connectionText in card.property("toolTipText")
    if connected:
        assert name.property("text") == "Giulia Bianchi"
        assert detail.property("text") == "Kira Start · 14,20 €"
        assert visual_item(card, "accountAvatar").isVisible()
    else:
        assert name.property("text") == "Accedi a Kira"
    # The balance appears in the card and nowhere else on screen.
    shown = [item for item in window.findChildren(QObject)
             if item.metaObject().indexOfProperty("text") >= 0 and item.property("visible")
             and isinstance(item.property("text"), str) and "14,20 €" in item.property("text")]
    assert [item.objectName() for item in shown] == (["accountCardDetail"] if connected else [])
    dialog = window.findChild(QObject, "kiraAccountDialog")
    assert QMetaObject.invokeMethod(card, "clicked")
    qtbot.waitUntil(lambda: dialog.property("visible"))


def test_footer_says_what_this_chat_cost_and_the_balance_only_when_it_runs_out(bar, qtbot):
    workspace, window = bar
    connect_account(workspace)
    window.resize(1440, 900)
    root = window.contentItem()
    cost = visual_item(root, "chatCostSummary")
    indicator = visual_item(root, "kiraCloudPlanIndicator")
    permission = visual_item(root, "chatPermissionSummary")
    # A local model has no charge to report.
    workspace._usage = {"source": "ollama", "model": "m", "input_tokens": 1200, "output_tokens": 80}
    workspace.changed.emit()
    qtbot.wait(60)
    assert permission.isVisible() and not cost.isVisible()
    # Kira Cloud: the chat's cost in euro, Italian style, next to the permission line.
    workspace._backend, workspace._model = "kira_cloud", "glm-5.4"
    workspace._usage = {"source": "kira_cloud", "model": "glm-5.4", "input_tokens": 9000, "output_tokens": 120,
                        "charged_usd": 0.0199, "charged_eur": 0.0184}
    workspace.changed.emit()
    qtbot.wait(60)
    assert cost.isVisible() and cost.property("text") == "Questa chat: 0,02 €"
    assert abs(bounds(cost).top() - bounds(permission).top()) < 4
    assert bounds(cost).left() > bounds(permission).left()
    assert not indicator.isVisible()
    # The balance comes back under the composer only when it needs attention.
    workspace.kiraCloudAccount._status["total_remaining"] = 0
    workspace.kiraCloudAccount.changed.emit()
    qtbot.wait(40)
    assert indicator.isVisible() and "credito esaurito" in indicator.property("text")
