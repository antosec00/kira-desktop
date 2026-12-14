"""«Esci da Kira» with a stand-in service: it asks first while Kira works and never waits forever."""

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtGui import QWindow
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira.domain.paths import Paths
from kira.domain.service_process import process_started
from kira.ui import desktop as desktop_module
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.desktop import activity_lines


class Service:
    """Answers the window's requests the way a test needs."""

    def __init__(self, workspace, answers):
        self.workspace = workspace
        self.answers = answers
        self.requests = []

    def request(self, method, params, callback, failed=None, **_kwargs):
        self.requests.append((method, dict(params)))
        # Who asked (origin) goes to the service's log; the answers do not depend on it.
        key = tuple(sorted((k, v) for k, v in params.items() if k != "origin"))
        answer = self.answers.get((method, key), self.answers.get(method))
        if answer is None:
            return True  # never answered
        if "error" in answer:
            failed(answer["error"])
        else:
            callback(answer)
        return True


@pytest.fixture
def quitting(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_module, "DISCONNECT_SECONDS", 0.1)
    monkeypatch.setattr(desktop_module, "LAST_RESORT_SECONDS", 0.4)
    monkeypatch.setattr(desktop_module, "ANSWER_SECONDS", 0.3)
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    window = QWindow()
    window.show()
    shell = workspace.desktop
    shell.attach_window(window)
    exits, ended = [], []
    shell.set_exit(exits.append)
    shell._end_service = lambda pid, started: ended.append((pid, started))
    yield workspace, shell, window, exits, ended
    window.hide()
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def connect(workspace, monkeypatch, answers, pid, started):
    service = Service(workspace, answers)
    monkeypatch.setattr(workspace.client, "request", service.request)
    workspace._connected_value = True
    workspace.client.hello = {"pid": pid, "process_started": started}
    return service


@pytest.fixture
def running_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield child.pid, process_started(child.pid)
    child.kill()
    child.wait()


def test_without_a_service_kira_quits_at_once(quitting):
    workspace, shell, window, exits, ended = quitting
    shell.requestQuit()
    assert exits == [0] and not ended and not window.isVisible()


def test_a_service_that_stops_but_keeps_running_is_ended_by_its_pid(quitting, monkeypatch, qtbot, running_process):
    workspace, shell, window, exits, ended = quitting
    pid, started = running_process
    service = connect(workspace, monkeypatch, {"service.shutdown": {"stopping": True}}, pid, started)
    shell.requestQuit()
    assert service.requests == [("service.shutdown", {"origin": "menu"})]
    # Kira looks closed at once and does not restart the service meanwhile.
    assert not window.isVisible() and shell.quitState == "stopping" and workspace._service_hold
    qtbot.waitUntil(lambda: exits == [0], timeout=5000)
    assert ended == [(pid, started)]


def test_a_service_that_ends_is_not_touched(quitting, monkeypatch, qtbot):
    workspace, shell, window, exits, ended = quitting
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    started = process_started(child.pid)
    connect(workspace, monkeypatch, {"service.shutdown": {"stopping": True}}, child.pid, started)
    shell.requestQuit()
    # The service closes the connection, then its process ends.
    workspace._connected_value = False
    workspace.client.disconnected.emit()
    child.kill()
    child.wait()
    qtbot.waitUntil(lambda: exits == [0], timeout=5000)
    assert ended == []


def test_a_service_that_does_not_answer_is_not_waited_for_forever(quitting, monkeypatch, qtbot, running_process):
    workspace, shell, window, exits, ended = quitting
    pid, started = running_process
    connect(workspace, monkeypatch, {}, pid, started)
    shell.requestQuit()
    qtbot.waitUntil(lambda: exits == [0], timeout=5000)
    assert ended == [(pid, started)]


def test_busy_asks_first_and_kira_does_not_quit(quitting, monkeypatch, qtbot, running_process):
    workspace, shell, window, exits, ended = quitting
    pid, started = running_process
    activity = {"working": [{"title": "Relazione", "waiting": False}], "queued": 3,
                "queued_chats": [{"title": "Relazione", "count": 3}], "teams": 0, "goals": 0}
    service = connect(workspace, monkeypatch, {
        ("service.shutdown", ()): {"error": {"code": "BUSY", "message": "Active runs must finish"}},
        "service.activity": activity,
        ("service.shutdown", (("stop_work", True),)): {"stopping": True, "stopped_work": True},
    }, pid, started)
    asked = []
    shell.quitConfirmationRequested.connect(lambda: asked.append(True))
    shell.requestQuit()
    assert asked and shell.quitState == "confirm" and exits == [] and window.isVisible()
    assert shell.quitLines == ["Una risposta è in corso in «Relazione».",
                               "3 richieste aspettano in coda in «Relazione»."]
    shell.cancelQuit()
    assert shell.quitState == "" and exits == [] and window.isVisible()
    shell.requestQuit()
    shell.confirmQuit("stop")
    assert service.requests[-1] == ("service.shutdown", {"stop_work": True, "origin": "menu"})
    qtbot.waitUntil(lambda: exits == [0], timeout=5000)


def test_the_installer_asks_the_window_to_quit(quitting):
    workspace, shell, window, exits, ended = quitting
    assert shell.handle_command("quit") == "ok"
    assert exits == [0]


def test_activity_sentences():
    assert activity_lines({}) == ["Kira sta finendo un lavoro in corso."]
    assert activity_lines({"working": [{}, {}], "queued": 1, "queued_chats": [{}, {}], "teams": 2, "goals": 1}) == [
        "2 risposte sono in corso.", "Una richiesta aspetta in coda.", "2 Team stanno lavorando.",
        "Un obiettivo autonomo è attivo."]


def test_the_confirmation_and_the_file_menu_in_the_real_window(qapp, qtbot, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    try:
        qtbot.wait(50)
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window,
                                    "topMenuItems('file').filter(e => e.id).slice(-2).map(e => e.label + '|' + e.shortcut).join(';')")
        labels, _ = expression.evaluate()
        assert labels == "Chiudi finestra|Ctrl+W;Esci da Kira|Ctrl+Q"
        workspace.desktop._quit_lines = ["Una risposta è in corso in «Relazione»."]
        workspace.desktop._set_quit_state("confirm")
        workspace.desktop.quitConfirmationRequested.emit()
        confirmation = window.findChild(QObject, "quitConfirmation")
        qtbot.waitUntil(lambda: confirmation.isVisible(), timeout=3000)
        workspace.desktop.cancelQuit()
        qtbot.waitUntil(lambda: not confirmation.isVisible(), timeout=3000)
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        workspace.close()


def test_quit_when_done_waits_next_to_the_clock_and_can_be_cancelled(quitting, monkeypatch, qtbot, running_process):
    workspace, shell, window, exits, ended = quitting
    pid, started = running_process
    service = connect(workspace, monkeypatch, {
        ("service.shutdown", ()): {"error": {"code": "BUSY", "message": "Active runs must finish"}},
        "service.activity": {"working": [{"title": "Relazione"}]},
        ("service.shutdown", (("when_done", True),)): {"stopping": False, "when_done": True, "active": True},
        "service.shutdown_cancel": {"cancelled": True},
    }, pid, started)
    shell.configure(tray_available=True)
    shell.requestQuit()
    shell.confirmQuit("when_done")
    assert ("service.shutdown", {"when_done": True, "origin": "menu"}) in service.requests
    assert shell.quitState == "when_done" and not window.isVisible() and exits == []
    assert workspace._service_hold
    # «Annulla» from the icon's menu: Kira stays.
    shell.cancelWhenDone()
    assert "service.shutdown_cancel" in [method for method, _ in service.requests]
    assert shell.quitState == "" and not workspace._service_hold and exits == []
    # Again, and this time the work ends: the service closes the connection by itself.
    shell.requestQuit()
    shell.confirmQuit("when_done")
    qtbot.wait(300)
    assert exits == [] and shell.quitState == "when_done"
    workspace._connected_value = False
    workspace.client.disconnected.emit()
    assert shell.quitState == "stopping"
    qtbot.waitUntil(lambda: exits == [0], timeout=5000)
    # The process still ran in this test, so the last resort ended it.
    assert ended == [(pid, started)]


def test_the_menu_while_closing_when_done(quitting):
    from PySide6.QtGui import QIcon

    from kira.ui.tray import TrayIcon
    from test_ui_tray import FakeTray

    workspace, shell, window, exits, ended = quitting
    icon = TrayIcon(shell, QIcon(), tray=FakeTray())
    shell._set_quit_state("when_done")
    entries = icon.entries()
    assert [entry["label"] for entry in entries[:2]] == ["Si chiude appena finisce", "Annulla"]
    assert entries[1]["enabled"] and not entries[0]["enabled"]
    icon.close()
