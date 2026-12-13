"""The work panel (proposal C) and the compact receipts of Kira's operations.

Real Qt, synthetic projects and rows: no provider, no run.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace


@pytest.fixture
def work_ui(qapp, qtbot, qtlog, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._project = {"id": "p", "name": "Guida di viaggio", "root": str(tmp_path),
                          "permission": "project_write", "memory": {}}
    workspace._projects = [workspace._project]
    workspace._preferences.update(onboarding_complete=True, resume_hint_visible=False)
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: True)
    engine = create_engine(workspace)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    window.resize(1440, 900)
    qtbot.wait(60)
    yield workspace, window, engine.rootContext().contextProperty("localization")
    assert not any("binding loop" in record.message.lower() or "ReferenceError" in record.message
                   or "TypeError:" in record.message or "Unable to assign" in record.message
                   for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def item(root, name):
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := item(child, name):
            return found
    return None


def control(window, name):
    result = item(window.contentItem(), name)
    assert result is not None, name
    return result


def evaluate(obj, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(obj), obj, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def click(window, target):
    center = target.mapToScene(target.boundingRect().center())
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(round(center.x()), round(center.y())))


def tool(workspace, tool_id, title, arguments, *, status="confermato", run_id="run-1", **fields):
    return workspace.transcript.append(kind="tool", runId=run_id, toolId=tool_id, title=title,
                                       status=status, toolArguments=arguments, **fields)


def project_check(workspace, *, status="confermato"):
    workspace.transcript.append(kind="user", title="TU", body="Controlla che il progetto sia a posto.")
    tool(workspace, "1", "read_file", {"path": "README.md"}, body="# Guida")
    tool(workspace, "2", "read_file", {"path": "config.json"}, body="{}")
    tool(workspace, "3", "run_command", {"argv": ["echo", "prova"]}, status=status, body="prova",
         command="echo prova")
    workspace.transcript.append(kind="assistant", title="KIRA", runId="run-1",
                                body="Nessun problema trovato.")


def test_receipt_names_what_kira_did_and_opens_the_existing_details(work_ui, qtbot):
    workspace, window, localization = work_ui
    project_check(workspace)
    qtbot.wait(80)
    receipt = control(window, "toolGroupToggle_1")
    assert receipt.isVisible() and not receipt.property("expanded")
    assert receipt.property("summary") == "Ha letto 2 file · eseguito 1 comando"
    # A completed receipt shows its tick, not the word; the accessible name keeps it.
    assert receipt.property("text") == "Ha letto 2 file · eseguito 1 comando"
    assert evaluate(receipt, "Accessible.name") == "Ha letto 2 file · eseguito 1 comando · completato"
    assert item(receipt, "toolGroupStatus").property("statusSymbol") == "✓"
    assert item(receipt, "toolGroupDetailsHint").property("text") == "Dettagli"
    # The operations stay one compact line until asked for.
    assert not control(window, "toolReceipt_1").isVisible()
    click(window, receipt)
    qtbot.wait(60)
    assert receipt.property("expanded")
    assert item(receipt, "toolGroupDetailsHint").property("text") == "Nascondi"
    for row in (1, 2, 3):
        assert control(window, f"toolReceipt_{row}").isVisible()
    # Each operation still opens its own original output, as before.
    click(window, control(window, "toolReceipt_3"))
    qtbot.wait(40)
    assert control(window, "messageText_3").property("text") == "prova"
    localization.setLanguage("en")
    qtbot.wait(60)
    assert receipt.property("summary") == "Read 2 files · ran 1 command"
    localization.setLanguage("it")
    qtbot.wait(60)
    assert receipt.property("summary") == "Ha letto 2 file · eseguito 1 comando"


def test_failed_receipt_writes_its_outcome(work_ui, qtbot):
    workspace, window, _ = work_ui
    project_check(workspace, status="errore")
    qtbot.wait(80)
    receipt = control(window, "toolGroupToggle_1")
    # A new error no longer opens the whole block: its line counts it, in the danger colour.
    assert not receipt.property("expanded") and receipt.property("needsAttention")
    assert receipt.property("text") == "Ha letto 2 file · eseguito 1 comando"
    assert receipt.property("issueText") == "1 errore"
    assert "1 errore" in item(receipt, "toolGroupSummary").property("text")


def header_bounds(window, name):
    target = control(window, name)
    return target.mapRectToScene(target.boundingRect())


def panel_item(window, name):
    panel = window.findChild(QObject, "workPanel")
    assert panel is not None
    found = item(panel, name)
    assert found is not None, name
    return found


def test_closed_panel_is_interface_a(work_ui, qtbot):
    workspace, window, _ = work_ui
    project_check(workspace)
    qtbot.wait(80)
    assert workspace.uiPreferences["details_visible"] is False
    toggle = control(window, "detailsToggle")
    # Closed: the switch is an unchecked icon at the right end of the bar's actions, and
    # nothing of the panel exists or is derived.
    assert toggle.isVisible() and not toggle.property("checked")
    assert toggle.property("iconName") == "panel-right" and not toggle.property("text")
    assert evaluate(toggle, "Accessible.name") == "Apri il pannello di lavoro"
    assert header_bounds(window, "detailsToggle").left() > header_bounds(window, "headerMoreButton").right()
    assert not control(window, "detailsPanel").isVisible()
    assert not window.findChild(QObject, "detailsDrawer").property("visible")
    assert window.findChild(QObject, "workPanel") is None
    assert evaluate(window, "workPanelSideLoader.item === null && workPanelDrawerLoader.item === null")
    assert workspace.transcript._work_log_users == 0 and not workspace.transcript._work_log_timer.isActive()
    # The chat keeps the whole width beside the sidebar, as in A.
    conversation = control(window, "conversation")
    browser_split = control(window, "browserSplit")
    assert conversation.width() >= browser_split.width() - 50


def test_switch_opens_remembers_and_closes_with_escape(work_ui, qtbot, tmp_path):
    workspace, window, _ = work_ui
    project_check(workspace)
    qtbot.wait(80)
    conversation = control(window, "conversation")
    wide = conversation.width()
    toggle = control(window, "detailsToggle")
    click(window, toggle)
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is not None)
    panel = control(window, "detailsPanel")
    assert panel.isVisible() and toggle.property("checked")
    assert evaluate(toggle, "Accessible.name") == "Chiudi il pannello di lavoro"
    assert workspace.uiPreferences["details_visible"] is True
    # Beside the chat: the reading column stays whole and the chat yields the panel's width.
    assert conversation.width() == pytest.approx(wide - panel.width() - 6, abs=8)
    assert control(window, f"messageEntry_{workspace.transcript.rowCount() - 1}").width() >= 600
    assert workspace.transcript._work_log_users == 1
    restored = Workspace(workspace.paths)
    try:
        assert restored.uiPreferences["details_visible"] is True
    finally:
        restored.close()
        restored.deleteLater()
    # Esc inside the panel closes it and gives the focus back to the switch.
    panel_item(window, "workPanelTab_session").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not panel.isVisible())
    assert workspace.uiPreferences["details_visible"] is False
    assert toggle.hasActiveFocus()
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is None)
    assert workspace.transcript._work_log_users == 0


def test_shortcut_and_arrow_keys_drive_the_panel_from_the_keyboard(work_ui, qtbot):
    workspace, window, _ = work_ui
    project_check(workspace)
    qtbot.wait(80)
    shortcut = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    QTest.keyClick(window, Qt.Key.Key_D, shortcut)
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is not None)
    session = panel_item(window, "workPanelTab_session")
    qtbot.waitUntil(session.hasActiveFocus)
    assert evaluate(session, "Accessible.role") == evaluate(session, "Accessible.PageTab")
    QTest.keyClick(window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: window.property("workPanelTab") == "files")
    qtbot.waitUntil(lambda: panel_item(window, "workPanelTab_files").hasActiveFocus())
    QTest.keyClick(window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: window.property("workPanelTab") == "activity")
    QTest.keyClick(window, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: window.property("workPanelTab") == "session")
    QTest.keyClick(window, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: window.property("workPanelTab") == "activity")
    # Tab reaches the close button after the tabs.
    QTest.keyClick(window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: panel_item(window, "workPanelClose").hasActiveFocus())
    assert evaluate(panel_item(window, "workPanelClose"), "Accessible.name") == "Chiudi il pannello di lavoro"
    QTest.keyClick(window, Qt.Key.Key_D, shortcut)
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is None)
    assert workspace.uiPreferences["details_visible"] is False
    # The View menu names the same switch and its shortcut.
    entry = evaluate(window, 'JSON.stringify(window.topMenuItems("view").filter(function(e) { return e.id === "menuViewDetails" })[0])')
    assert '"label":"Mostra pannello di lavoro"' in entry and '"shortcut":"Ctrl+Shift+D"' in entry


def test_tabs_show_the_session_the_files_and_the_activity(work_ui, qtbot):
    workspace, window, localization = work_ui
    project_check(workspace, status="errore")
    workspace.transcript.update(3, toolResult={"error": "comando non trovato"})
    workspace._usage = {"input_tokens": 9100, "output_tokens": 420, "total_tokens": 9520}
    workspace.changed.emit()
    workspace.setUiPreference("details_visible", True)
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is not None)
    qtbot.wait(150)
    # Sessione: model, context, costs, queue and permissions, each with the panel that has more.
    for name in ("workPanelModelCard", "workPanelContextCard", "workPanelCostCard",
                 "workPanelQueueCard", "workPanelProjectCard"):
        assert panel_item(window, name).isVisible(), name
    assert panel_item(window, "workPanelContextLabel").property("text").endswith("%")
    assert panel_item(window, "workPanelPermission").property("value") == window.property("permissionLevel")
    assert panel_item(window, "workPanelQueue").property("value") == "0"
    click(window, panel_item(window, "workPanelOpenUsage"))
    qtbot.waitUntil(lambda: evaluate(window, "metricsDialog.visible"))
    # The Uso panel takes the same place; closing it brings the work panel back.
    evaluate(window, "metricsDialog.close()")
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is not None)
    qtbot.wait(150)
    # File: the files Kira read in this chat, newest first.
    qtbot.wait(100)
    click(window, panel_item(window, "workPanelTab_files"))
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanelFile_0") is not None
                    or item(window.findChild(QObject, "workPanel"), "workPanelFile_0") is not None)
    rows = [panel_item(window, f"workPanelFile_{index}") for index in range(2)]
    assert [evaluate(row, "Accessible.name") for row in rows] == ["config.json · Letto", "README.md · Letto"]
    # Attività: the operations, newest first, with their outcome.
    click(window, panel_item(window, "workPanelTab_activity"))
    qtbot.waitUntil(lambda: item(window.findChild(QObject, "workPanel"), "workPanelAction_2") is not None)
    first = panel_item(window, "workPanelAction_0")
    # The command itself names the operation, without its shell wrapper.
    assert evaluate(first, "Accessible.name").startswith("echo prova · Non riuscita")
    assert panel_item(window, "workPanelActivitySummary").property("text") == "Ha letto 2 file · eseguito 1 comando"
    # A listed operation is shown in the chat with its details open.
    evaluate(window, "transcriptModel.setToolGroupExpanded(1, false)")
    qtbot.wait(40)
    click(window, panel_item(window, "workPanelAction_2"))
    qtbot.wait(80)
    assert workspace.transcript.rows[1]["toolGroupExpanded"] and workspace.transcript.rows[1]["receiptExpanded"]
    localization.setLanguage("en")
    qtbot.wait(80)
    assert panel_item(window, "workPanelTab_activity").property("text") == "Activity"
    assert panel_item(window, "workPanelActivitySummary").property("text") == "Read 2 files · ran 1 command"
    localization.setLanguage("it")
    qtbot.wait(60)


def test_rows_stay_in_place_through_polls_and_streamed_text(work_ui, qtbot):
    workspace, window, _ = work_ui
    project_check(workspace)
    window.setProperty("workPanelTab", "activity")
    workspace.setUiPreference("details_visible", True)
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is not None)
    qtbot.waitUntil(lambda: item(window.findChild(QObject, "workPanel"), "workPanelAction_2") is not None)
    before = [panel_item(window, f"workPanelAction_{index}") for index in range(3)]
    changed = []
    workspace.transcript.workLogChanged.connect(lambda: changed.append(True))
    reply = len(workspace.transcript.rows) - 1
    for step in range(12):
        # Controller notifications (polls) and Kira's streamed reply change nothing listed.
        workspace.changed.emit()
        workspace.workbench.changed.emit()
        workspace.transcript.update(reply, body="Nessun problema trovato" + "." * step)
        qtbot.wait(30)
    qtbot.wait(200)
    assert not changed
    after = [panel_item(window, f"workPanelAction_{index}") for index in range(3)]
    assert all(a is b for a, b in zip(before, after))
    # A real change reaches the same row in place.
    workspace.transcript.update(3, status="errore")
    qtbot.waitUntil(lambda: bool(changed))
    assert panel_item(window, "workPanelAction_0") is before[0]
    assert item(before[0], "workPanelActionStatus").property("state") == "error"


def test_narrow_window_lays_the_panel_over_the_chat(work_ui, qtbot):
    workspace, window, _ = work_ui
    project_check(workspace)
    window.resize(1000, 760)
    qtbot.wait(80)
    conversation = control(window, "conversation")
    wide = conversation.width()
    click(window, control(window, "detailsToggle"))
    drawer = window.findChild(QObject, "detailsDrawer")
    qtbot.waitUntil(lambda: drawer.property("opened"))
    # Over the chat, not beside it: the reading column keeps its width.
    assert not control(window, "detailsPanel").isVisible()
    assert conversation.width() == wide
    assert control(window, "detailsToggle").property("checked")
    assert window.findChild(QObject, "workPanel") is not None
    panel_item(window, "workPanelTab_session").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not drawer.property("visible"))
    assert workspace.uiPreferences["details_visible"] is False
    qtbot.waitUntil(lambda: window.findChild(QObject, "workPanel") is None)


def test_ollama_lists_move_into_the_session_tab(work_ui, qtbot):
    workspace, window, _ = work_ui
    workspace._backend = "ollama"
    workspace.changed.emit()
    workspace.setUiPreference("details_visible", True)
    qtbot.waitUntil(lambda: window.findChild(QObject, "ollamaThinkMode") is not None)
    qtbot.wait(80)
    for name, accessible in (("ollamaContextPreset", "Dimensione contesto Ollama"),
                             ("ollamaThinkMode", "Modalità di ragionamento Ollama")):
        combo = window.findChild(QObject, name)
        assert combo.isVisible() and combo.isEnabled()
        assert evaluate(combo, "Accessible.name") == accessible
    assert window.findChild(QObject, "ollamaContextPreset").property("currentText") == "Predefinito Ollama"
    # Closed, they no longer exist anywhere.
    workspace.setUiPreference("details_visible", False)
    qtbot.waitUntil(lambda: window.findChild(QObject, "ollamaThinkMode") is None)
