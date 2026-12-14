"""What the window says about a service that restarts or closes, and the way out of Kira.

A stopping or restarting service is explained in the interface language, a
restart that systemd made on its own (memory) is told on the interrupted run,
a command ended for lack of memory says so on its receipt, the «Esci da Kira»
confirmation starts on «Annulla», and closing «when done» can always be seen
and cancelled.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QTest

from kira.domain.contracts import DRAIN_REFUSAL
from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace, present_event_details, tool_summary
from kira.ui.models import TranscriptModel
from kira.ui.run_errors import run_error_presentation
from kira.ui.service_errors import service_error_text
from kira.ui.tray import TrayIcon
from test_ui_quit import Service, connect, quitting  # noqa: F401  (fixture)
from test_ui_tray import FakeTray


# ---------------------------------------------------------------- the service restarts or closes

def test_shutting_down_is_never_shown_in_raw_english():
    restarting = service_error_text({"code": "SHUTTING_DOWN",
                                     "message": "Service is draining; new work is not accepted"}, "fallback")
    assert restarting == "Il servizio di Kira si sta riavviando: riprova tra qualche secondo."
    closing = service_error_text({"code": "SHUTTING_DOWN", "message": DRAIN_REFUSAL}, "fallback")
    assert closing.startswith("Kira si chiude appena finisce il lavoro in corso")
    assert "draining" not in restarting + closing and "closes" not in closing


def interrupted_run(**outcome):
    return {"id": "run-1", "state": "interrupted", "prompt": "Synthetic build",
            "error": "Service restarted with an unfinished run. Effects may be uncertain; no operation was replayed.",
            "outcome": {"effects": "unknown", "automatic_replay": False, **outcome}}


def test_a_restart_for_lack_of_memory_is_told_on_the_interrupted_run():
    shown = run_error_presentation(interrupted_run(service_stop="out_of_memory"), "{}")
    assert shown["summary"].startswith("Kira si è riavviata perché il computer ha finito la memoria")
    assert "un comando usava troppa RAM" in shown["summary"]
    # The service's English stays in the details, not under the explanation.
    assert shown["errorPreview"] == "" and shown["code"] == "SERVICE_RESTARTED_OUT_OF_MEMORY"
    other = run_error_presentation(interrupted_run(), "{}", restart_reason="unexpected")
    assert other["summary"].startswith("Kira si è riavviata da sola dopo un arresto imprevisto")
    plain = run_error_presentation(interrupted_run(), "{}")
    assert "riavviata" not in str(plain["summary"]) and plain["errorPreview"]


def test_the_window_matches_the_runs_of_the_restart_from_hello(qapp, tmp_path):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    try:
        workspace.client.hello = {"restart_notice": {"reason": "out_of_memory", "run_ids": ["run-1"]}}
        assert workspace._restart_reason("run-1") == "out_of_memory"
        assert workspace._restart_reason("run-2") == ""
        workspace.client.hello = {}
        assert workspace._restart_reason("run-1") == ""
    finally:
        workspace.close()
        workspace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------- the receipt of the command

OUT_OF_MEMORY = {"ok": False, "argv": ["cargo", "test"], "exit_code": -9, "signal": 9,
                 "stdout": "", "stderr": "", "out_of_memory": {
                     "code": "command_out_of_memory",
                     "message": "The system ended this command because the computer ran out of memory"}}


def test_a_command_ended_for_lack_of_memory_says_so_on_its_receipt(qapp):
    model = TranscriptModel()
    model.append(kind="tool", title="run_command", runId="run", toolId="t1", status="errore",
                 body="", raw="Literal raw", toolResult=OUT_OF_MEMORY)
    receipt = model.rows[-1]
    assert receipt["receiptState"] == "error"
    assert receipt["receiptError"] == ("Chiuso dal sistema per memoria esaurita: il comando usava più RAM "
                                       "di quella disponibile.")
    assert "memoria esaurita" in tool_summary(OUT_OF_MEMORY)
    import json
    rows = present_event_details(json.dumps(OUT_OF_MEMORY), is_run=False)["outcomeRows"]
    assert {"label": "Chiuso dal sistema",
            "value": "Memoria esaurita: il comando usava più RAM di quella disponibile."} in rows


# ---------------------------------------------------------------- «Esci da Kira»

@pytest.fixture
def real_window(qapp, qtbot, tmp_path):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    qtbot.wait(50)
    yield workspace, window
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()


def test_the_confirmation_starts_on_cancel_and_the_keyboard_cannot_quit_at_once(real_window, qtbot,
                                                                                  monkeypatch):
    workspace, window = real_window
    shell = workspace.desktop
    asked = []
    monkeypatch.setattr(shell, "_ask_service", lambda params, accepted=None: asked.append(params))
    workspace._connected_value = True
    shell._quit_lines = ["Una risposta è in corso in «Relazione»."]
    shell._set_quit_state("confirm")
    shell.quitConfirmationRequested.emit()
    confirmation = window.findChild(QObject, "quitConfirmation")
    qtbot.waitUntil(lambda: confirmation.isVisible(), timeout=3000)
    cancel = confirmation.findChild(QObject, "quitCancel")
    when_done = confirmation.findChild(QObject, "quitWhenDone")
    stop = confirmation.findChild(QObject, "quitStop")
    qtbot.waitUntil(lambda: cancel.property("activeFocus"), timeout=3000)
    assert not confirmation.property("armed")
    assert when_done.property("focusPolicy") == Qt.FocusPolicy.NoFocus
    assert stop.property("focusPolicy") == Qt.FocusPolicy.NoFocus
    # Tab cannot reach the ways to quit yet; Return chooses «Annulla».
    QTest.keyClick(confirmation, Qt.Key.Key_Tab)
    assert not when_done.property("activeFocus") and not stop.property("activeFocus")
    QTest.keyClick(confirmation, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not confirmation.isVisible(), timeout=3000)
    assert asked == [] and shell.quitState == ""
    # A second later the buttons take the keyboard again.
    shell._set_quit_state("confirm")
    shell.quitConfirmationRequested.emit()
    qtbot.waitUntil(lambda: confirmation.property("armed") is True, timeout=3000)
    assert when_done.property("focusPolicy") == Qt.FocusPolicy.StrongFocus
    when_done.forceActiveFocus()
    QTest.keyClick(confirmation, Qt.Key.Key_Return)
    assert asked == [{"when_done": True}]
    shell._set_quit_state("")


def test_closing_when_done_shows_in_the_window_with_its_cancel(real_window, qtbot, monkeypatch):
    workspace, window = real_window
    shell = workspace.desktop
    service = connect(workspace, monkeypatch, {"service.shutdown_cancel": {"cancelled": True}}, 4242, "")
    banner = window.findChild(QObject, "closingBanner")
    assert not banner.property("visible")
    shell._set_quit_state("when_done")
    qtbot.waitUntil(lambda: banner.property("visible") is True, timeout=3000)
    text = window.findChild(QObject, "closingBannerText").property("text")
    assert text.startswith("Kira si chiude appena finisce il lavoro in corso")
    shell._set_quit_state("")
    qtbot.waitUntil(lambda: banner.property("visible") is False, timeout=3000)
    # Said by the service alone (asked by another window, or before this one started).
    shell._activity = {"closing_when_done": True}
    shell.activityChanged.emit()
    qtbot.waitUntil(lambda: banner.property("visible") is True, timeout=3000)
    window.findChild(QObject, "closingCancel").clicked.emit()
    assert ("service.shutdown_cancel", {"origin": "window"}) in service.requests
    qtbot.waitUntil(lambda: banner.property("visible") is False, timeout=3000)


def test_without_an_icon_the_window_stays_while_kira_closes_when_done(quitting, monkeypatch):  # noqa: F811
    workspace, shell, window, exits, ended = quitting
    service = connect(workspace, monkeypatch, {
        ("service.shutdown", ()): {"error": {"code": "BUSY", "message": "Active runs must finish"}},
        "service.activity": {"working": [{"title": "Relazione"}]},
        ("service.shutdown", (("when_done", True),)): {"stopping": False, "when_done": True, "active": True},
        "service.shutdown_cancel": {"cancelled": True},
    }, 4242, "")
    shell.configure(tray_available=False)
    shell.requestQuit("shortcut")
    shell.confirmQuit("when_done")
    assert shell.quitState == "when_done" and shell.closingWhenDone and window.isVisible()
    assert ("service.shutdown", {"when_done": True, "origin": "shortcut"}) in service.requests
    shell.cancelWhenDone("window")
    assert ("service.shutdown_cancel", {"origin": "window"}) in service.requests
    assert shell.quitState == "" and not workspace._service_hold


def test_the_icon_offers_cancel_whenever_the_service_closes_when_done(quitting, monkeypatch):  # noqa: F811
    workspace, shell, window, exits, ended = quitting
    activity = {"working": [{"title": "Relazione"}], "closing_when_done": True}
    service = connect(workspace, monkeypatch, {
        "service.activity": activity, "service.shutdown_cancel": {"cancelled": True},
    }, 4242, "")
    shell.configure(tray_available=True)
    icon = TrayIcon(shell, QIcon(), tray=FakeTray())
    try:
        assert "cancel-quit" not in [entry["id"] for entry in icon.entries()]
        shell.refreshActivity()
        # The window did not ask, but follows the service: it shows the closing and quits with it.
        assert shell.quitState == "when_done" and workspace._service_hold
        entries = icon.entries()
        assert [entry["label"] for entry in entries[:2]] == ["Si chiude appena finisce", "Annulla"]
        activity["closing_when_done"] = False  # what the service says once cancelled
        entries[1]["action"]()
        assert ("service.shutdown_cancel", {"origin": "tray"}) in service.requests
        assert shell.quitState == "" and not shell.activity.get("closing_when_done")
    finally:
        icon.close()


def test_each_way_out_names_itself_to_the_service(quitting, monkeypatch):  # noqa: F811
    workspace, shell, window, exits, ended = quitting
    asked = []

    def ask(self_params, accepted=None):
        asked.append(shell._quit_origin)
        shell._set_quit_state("")

    monkeypatch.setattr(shell, "_ask_service", ask)
    workspace._connected_value = True
    shell.configure(tray_available=True)
    icon = TrayIcon(shell, QIcon(), tray=FakeTray())
    try:
        next(entry for entry in icon.entries() if entry.get("id") == "quit")["action"]()
        shell.handle_command("quit")
        shell.requestQuit("shortcut")
        workspace.setUiPreference("close_question_seen", True)
        workspace.setUiPreference("close_action", "quit")
        shell.windowCloseRequested("close_shortcut")
        shell.windowCloseRequested()
    finally:
        icon.close()
    assert asked == ["tray", "installer", "shortcut", "close_shortcut", "close_button"]


def test_the_window_names_ctrl_q_ctrl_w_and_the_x(real_window, qtbot, monkeypatch):
    workspace, window = real_window
    shell = workspace.desktop
    asked = []

    def ask(params, accepted=None):
        asked.append(shell._quit_origin)
        shell._set_quit_state("")

    monkeypatch.setattr(shell, "_ask_service", ask)
    workspace._connected_value = True
    workspace.setUiPreference("close_question_seen", True)
    workspace.setUiPreference("close_action", "quit")
    window.requestActivate()
    QTest.keyClick(window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: asked == ["shortcut"], timeout=3000)
    QTest.keyClick(window, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: asked == ["shortcut", "close_shortcut"], timeout=3000)
    window.close()
    qtbot.waitUntil(lambda: asked == ["shortcut", "close_shortcut", "close_button"], timeout=3000)
