"""Kira next to the clock: the main window, the icon in the notification area, closing and quitting.

The window is not the application. Closing it (the X, Ctrl+W) hides it and Kira
stays next to the clock, where its icon opens it again; the service keeps working
as it always did. Where the desktop has no notification area (GNOME without the
status icons extension, WSLg) nothing would show that Kira is still on, so there
the X quits Kira.

"Quit Kira" closes everything: the window, the service and what the service
started (Kira Local, the isolated browser, MCP servers, tools, programs). It
never leaves the window waiting on a service that does not end:

1. it asks the service to stop (``service.shutdown``); work in progress makes
   the service refuse, and the user then chooses in a confirmation;
2. it waits, up to ``DISCONNECT_SECONDS``, for the service to close the
   connection, and only then closes its own: closing first, with an answer
   still unread, would reset the connection under the stopping service;
3. it watches the service's process (pid and start time from ``hello``) and,
   if it still runs ``LAST_RESORT_SECONDS`` after the request (past the
   service's own exit guard), ends that process;
4. it exits in any case.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QWindow

from kira.domain import ui_instance
from kira.domain.service_process import end_service, same_process
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.autostart import Autostart
    from kira.ui.controller import Workspace

Json = dict[str, Any]
LOGGER = logging.getLogger(__name__)

#: How long the service may take to answer the request to stop.
ANSWER_SECONDS = 10.0
#: How long the window waits for the service to close the connection.
DISCONNECT_SECONDS = 5.0
#: Past the service's exit guard (30 s): the last resort ends the process.
LAST_RESORT_SECONDS = 35.0
POLL_MS = 200


#: How often the icon asks the service what Kira is doing, with the window hidden and shown.
ACTIVITY_HIDDEN_MS = 3000
ACTIVITY_SHOWN_MS = 15000


def working(activity: Json) -> bool:
    """Whether Kira is at work: the orange dot on the icon."""
    return bool(activity.get("working") or activity.get("queued") or activity.get("teams")
                or activity.get("goals"))


def status_parts(activity: Json) -> list[str]:
    """The status of the icon's menu and text, in short parts; empty when Kira is idle."""
    rows = [row for row in activity.get("working", []) if isinstance(row, dict)]
    waiting = sum(1 for row in rows if row.get("waiting"))
    busy = len(rows) - waiting
    parts: list[str] = []
    if busy:
        parts.append(str(tr("Al lavoro in 1 chat")) if busy == 1 else str(tr("Al lavoro in {count} chat", count=busy)))
    if waiting:
        parts.append(str(tr("Aspetta te in 1 chat")) if waiting == 1
                     else str(tr("Aspetta te in {count} chat", count=waiting)))
    queued = int(activity.get("queued") or 0)
    if queued:
        parts.append(str(tr("{count} in coda", count=queued)))
    teams = int(activity.get("teams") or 0)
    if teams:
        parts.append(str(tr("1 Team al lavoro")) if teams == 1 else str(tr("{count} Team al lavoro", count=teams)))
    goals = int(activity.get("goals") or 0)
    if goals:
        parts.append(str(tr("1 obiettivo attivo")) if goals == 1 else str(tr("{count} obiettivi attivi", count=goals)))
    return parts


def _title(row: Json) -> str:
    return str(row.get("title") or "") or str(tr("Nuova chat"))


def notices(previous: Json, current: Json) -> list[tuple[str, str, str, str]]:
    """The notices from one reading of the activity to the next: answers ready, Kira waiting for you.

    They name the chat, never the text of the answer.
    """
    result: list[tuple[str, str, str, str]] = []
    before = {str(row.get("run_id")): row for row in previous.get("working", []) if isinstance(row, dict)}
    now = {str(row.get("run_id")): row for row in current.get("working", []) if isinstance(row, dict)}
    for row in current.get("finished", []):
        if not isinstance(row, dict):
            continue
        run_id = str(row.get("run_id"))
        if run_id in before and run_id not in now and row.get("state") == "completed":
            result.append((str(tr("Risposta pronta")),
                           str(tr("«{title}» · Kira ha finito. Clic per aprire la chat.", title=_title(row))),
                           str(row.get("project_id") or ""), str(row.get("session_id") or "")))
    for run_id, row in now.items():
        if row.get("waiting") and not before.get(run_id, {}).get("waiting"):
            text = (tr("«{title}» · serve la tua approvazione per continuare.", title=_title(row))
                    if row.get("waiting_for") == "approval"
                    else tr("«{title}» · serve una tua risposta per continuare.", title=_title(row)))
            result.append((str(tr("Kira aspetta te")), str(text),
                           str(row.get("project_id") or ""), str(row.get("session_id") or "")))
    return result


def activity_lines(activity: Json) -> list[str]:
    """What is still running, one short sentence per kind, for the confirmation on quitting."""
    lines: list[str] = []
    working = [row for row in activity.get("working", []) if isinstance(row, dict)]
    if len(working) == 1:
        title = str(working[0].get("title") or "") or str(tr("Nuova chat"))
        lines.append(str(tr("Una risposta è in corso in «{title}».", title=title)))
    elif working:
        lines.append(str(tr("{count} risposte sono in corso.", count=len(working))))
    queued = int(activity.get("queued") or 0)
    chats = [row for row in activity.get("queued_chats", []) if isinstance(row, dict)]
    if queued and len(chats) == 1:
        title = str(chats[0].get("title") or "") or str(tr("Nuova chat"))
        lines.append(str(tr("Una richiesta aspetta in coda in «{title}».", title=title)) if queued == 1
                     else str(tr("{count} richieste aspettano in coda in «{title}».", count=queued, title=title)))
    elif queued:
        lines.append(str(tr("Una richiesta aspetta in coda.")) if queued == 1
                     else str(tr("{count} richieste aspettano in coda.", count=queued)))
    teams = int(activity.get("teams") or 0)
    if teams:
        lines.append(str(tr("Un Team sta lavorando.")) if teams == 1
                     else str(tr("{count} Team stanno lavorando.", count=teams)))
    goals = int(activity.get("goals") or 0)
    if goals:
        lines.append(str(tr("Un obiettivo autonomo è attivo.")) if goals == 1
                     else str(tr("{count} obiettivi autonomi sono attivi.", count=goals)))
    if not lines:
        lines.append(str(tr("Kira sta finendo un lavoro in corso.")))
    return lines


class DesktopShell(QObject):
    """What the window, the icon and later starts of Kira share; ``desktop`` in QML."""

    changed = Signal()
    # Only when the application sets the shell up: the window's ``visible`` binding
    # follows startHidden and must not show the window again at every change.
    configured = Signal()
    # The confirmation on quitting while Kira works; QML shows it in a small window of its own.
    quitConfirmationRequested = Signal()
    # The first time the window closes: stay next to the clock, or quit? Asked once.
    closeQuestionRequested = Signal()
    # What the service said Kira is doing (service.activity).
    activityChanged = Signal()
    # A notice to show next to the clock: title, text, project and chat it opens.
    noticeRequested = Signal(str, str, str, str)

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._window: QWindow | None = None
        self._tray_available = False
        self._start_hidden = False
        # Set by the application: how the process ends. Without it (tests, an
        # interface without its application) quitting only hides the window.
        self._exit: Callable[[int], None] | None = None
        self._end_service: Callable[[int, str], object] = end_service
        self._clock: Callable[[], float] = time.monotonic
        # "" | "asking" (the service is asked) | "confirm" (the user chooses) | "stopping"
        self._quit_state = ""
        self._quit_lines: list[str] = []
        # Who asked to quit, for the service's log: shortcut, menu, tray, close_button, close_shortcut, installer.
        self._quit_origin = "menu"
        self.update_before_quit: Callable[[Callable[[], None]], bool] | None = None
        self._close_origin = "close_button"
        self._quit_requested_at = 0.0
        self._service: tuple[int, str] = (0, "")
        self._answer_timer = QTimer(self)
        self._answer_timer.setSingleShot(True)
        self._answer_timer.timeout.connect(self._service_did_not_answer)
        self._disconnect_timer = QTimer(self)
        self._disconnect_timer.setSingleShot(True)
        self._disconnect_timer.timeout.connect(self._connection_released)
        self._process_timer = QTimer(self)
        self._process_timer.setInterval(POLL_MS)
        self._process_timer.timeout.connect(self._watch_process)
        self._finished = False
        workspace.preferencesChanged.connect(self.changed)
        self._activity: Json = {}
        self._autostart: Autostart | None = None
        self._activity_timer = QTimer(self)
        self._activity_timer.setInterval(ACTIVITY_SHOWN_MS)
        self._activity_timer.timeout.connect(self.refreshActivity)
        workspace.client.ready.connect(self._service_ready)
        workspace.client.disconnected.connect(self._client_disconnected)

    # ------------------------------------------------------------------ set up by the application

    def configure(self, *, tray_available: bool, start_hidden: bool = False,
                  autostart: Autostart | None = None) -> None:
        self._tray_available = tray_available
        if autostart is not None:
            self._autostart = autostart
        # Started with the computer: only the icon, never an invisible Kira without one.
        self._start_hidden = start_hidden and tray_available
        self.configured.emit()
        self.changed.emit()

    @qt_property(str, constant=True)
    def platform(self) -> str:
        """``windows`` or ``linux``: where to look for the icon is said differently."""
        return "windows" if sys.platform == "win32" else "linux"

    def attach_window(self, window: QWindow) -> None:
        self._window = window

    def set_exit(self, exit_process: Callable[[int], None]) -> None:
        self._exit = exit_process

    @qt_property(bool, notify=configured)
    def trayAvailable(self) -> bool:
        return self._tray_available

    # ------------------------------------------------------------------ start with the computer

    @qt_property(bool, notify=configured)
    def autostartAvailable(self) -> bool:
        """Only an installed Kira on a desktop with a notification area can start hidden at sign-in."""
        return self._tray_available and self._autostart is not None and self._autostart.available

    @qt_property(bool, notify=configured)
    def autostartEnabled(self) -> bool:
        return self.autostartAvailable and self._autostart is not None and self._autostart.enabled()

    @Slot(bool)
    def setAutostart(self, enabled: bool) -> None:
        if not self.autostartAvailable or self._autostart is None:
            return
        if not self._autostart.set_enabled(enabled):
            self.workspace._problem(tr("Non sono riuscito a cambiare l'avvio all'accensione."))
        self.configured.emit()

    @qt_property(bool, notify=configured)
    def startHidden(self) -> bool:
        return self._start_hidden

    # ------------------------------------------------------------------ what Kira is doing

    @qt_property("QVariantMap", notify=activityChanged)
    def activity(self) -> Json:
        return dict(self._activity)

    @qt_property(bool, notify=activityChanged)
    def working(self) -> bool:
        return working(self._activity)

    @Slot()
    def refreshActivity(self) -> None:
        """Ask the service what Kira is doing; where the icon can show it, or while Kira closes when done."""
        if ((not self._tray_available and self._quit_state != "when_done")
                or self._quit_state in {"stopping", "done"} or not self.workspace.connected):
            return
        self.workspace.client.request("service.activity", {}, self._receive_activity, lambda _error: None)

    def _receive_activity(self, activity: Json) -> None:
        previous = self._activity
        self._activity = dict(activity) if isinstance(activity, dict) else {}
        if self._activity.get("closing_when_done") is True and self._quit_state == "":
            # The service closes when the work is done (asked before this window started, or by
            # another one): this window follows it, shows it and can cancel it.
            self._adopt_when_done()
        if previous and self._notices_wanted():
            for notice in notices(previous, self._activity):
                self.noticeRequested.emit(*notice)
        self.activityChanged.emit()

    def _notices_wanted(self) -> bool:
        """Only with the window closed, and only if the user wants them (Settings)."""
        return (self._tray_available and self._window is not None and not self._window.isVisible()
                and self.workspace.uiPreferences.get("tray_notifications") is not False)

    @Slot(str, str)
    def openChat(self, project_id: str, session_id: str) -> None:
        """A click on a notice: the window, on that chat."""
        self.showWindow()
        if project_id and session_id:
            self.workspace.openProjectChat(project_id, session_id)

    @Slot()
    def stopKiraLocal(self) -> None:
        """«Spegni Kira Local» from the icon's menu: the graphics card is free again."""
        self.workspace.kiraLocal.stopNow()
        QTimer.singleShot(1500, self.refreshActivity)

    def _pace_activity(self) -> None:
        """Every 3 s with the window hidden, every 15 s while it shows (the dot still follows)."""
        if not self._tray_available or not self.workspace.connected or self._quit_state in {"stopping", "done"}:
            self._activity_timer.stop()
            return
        hidden = self._window is not None and not self._window.isVisible()
        self._activity_timer.setInterval(ACTIVITY_HIDDEN_MS if hidden else ACTIVITY_SHOWN_MS)
        if not self._activity_timer.isActive():
            self._activity_timer.start()

    @Slot()
    def _service_ready(self) -> None:
        self._pace_activity()
        self.refreshActivity()

    @Slot()
    def _client_disconnected(self) -> None:
        if self._quit_state == "when_done":
            # The work ended and the service stopped by itself: what is left is to make sure it ended.
            self._quit_requested_at = self._clock()
            self._set_quit_state("stopping")
        if self._quit_state == "stopping":
            self._connection_released()
        self._service_gone()

    def _service_gone(self) -> None:
        self._activity_timer.stop()
        if self._activity:
            self._activity = {}
            self.activityChanged.emit()

    # ------------------------------------------------------------------ the window

    @qt_property(bool, notify=changed)
    def windowShown(self) -> bool:
        return self._window is not None and self._window.isVisible()

    @Slot()
    def showWindow(self) -> None:
        """Bring the window back as it was, on the same chat."""
        window = self._window
        if window is None:
            return
        if window.windowStates() & Qt.WindowState.WindowMinimized:
            window.setWindowStates(window.windowStates() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.requestActivate()
        self._pace_activity()
        self.changed.emit()

    @Slot()
    def hideWindow(self) -> None:
        if self._window is not None:
            self._window.hide()
        self._pace_activity()
        self.refreshActivity()
        self.changed.emit()

    @qt_property(str, notify=changed)
    def closeAction(self) -> str:
        """What the X does: ``tray`` (hide next to the clock) or ``quit``; always ``quit`` without an icon."""
        if not self._tray_available:
            return "quit"
        return "quit" if self.workspace.uiPreferences.get("close_action") == "quit" else "tray"

    @Slot()
    @Slot(str)
    def windowCloseRequested(self, origin: str = "close_button") -> None:
        """The X or Ctrl+W: hide next to the clock, quit, or ask which the first time."""
        self._close_origin = origin
        if not self._tray_available:
            self.requestQuit(origin)
        elif not self.workspace.uiPreferences.get("close_question_seen"):
            self.closeQuestionRequested.emit()
        elif self.closeAction == "quit":
            self.requestQuit(origin)
        else:
            self.hideWindow()

    @Slot(str)
    def answerCloseQuestion(self, action: str) -> None:
        """The answer to the first-time question, kept, then carried out."""
        if action not in {"tray", "quit"}:
            return
        self.workspace.setUiPreference("close_action", action)
        self.workspace.setUiPreference("close_question_seen", True)
        self.changed.emit()
        if action == "quit":
            self.requestQuit(self._close_origin)
        else:
            self.hideWindow()

    # ------------------------------------------------------------------ quitting

    @qt_property(str, notify=changed)
    def quitState(self) -> str:
        return self._quit_state

    @qt_property("QVariantList", notify=changed)
    def quitLines(self) -> list[str]:
        return list(self._quit_lines)

    @qt_property(bool, notify=changed)
    def closingWhenDone(self) -> bool:
        """Kira closes as soon as the work is done: the window says it and offers to cancel."""
        return self._quit_state == "when_done"

    def _set_quit_state(self, state: str) -> None:
        self._quit_state = state
        self.changed.emit()

    @Slot()
    @Slot(str)
    def requestQuit(self, origin: str = "menu") -> None:
        """Quit Kira: at once when nothing runs, after a confirmation otherwise.

        ``origin`` says who asked, for the service's log only.
        """
        if self._quit_state == "confirm":
            self.quitConfirmationRequested.emit()
            return
        if self._quit_state and self._quit_state != "when_done":
            return
        if not self.workspace.connected:
            # No service to stop from here (it is not running, or not reachable).
            self._finish()
            return
        allow_update = (not self._quit_state and not self.working
                        and origin in {"menu", "tray", "shortcut", "close_button", "close_shortcut"})
        self._quit_origin = origin
        self._set_quit_state("asking")
        if allow_update and self.update_before_quit and self.update_before_quit(self._continue_quit):
            return
        self._continue_quit()

    def _continue_quit(self) -> None:
        if not self.workspace.connected:
            self._finish()
        else:
            self._ask_service({})

    @Slot(str)
    def confirmQuit(self, mode: str) -> None:
        """The choice in the confirmation: ``stop`` stops the work and quits, ``when_done`` waits for it."""
        if self._quit_state != "confirm" or mode not in {"stop", "when_done"}:
            return
        if not self.workspace.connected:
            self._finish()
            return
        self._set_quit_state("asking")
        if mode == "stop":
            self._ask_service({"stop_work": True})
        else:
            self._ask_service({"when_done": True}, self._closing_when_done)

    def _closing_when_done(self, _result: Json) -> None:
        """The service closes by itself once the work ends; Kira stays next to the clock meanwhile."""
        if self._quit_state != "asking":
            return
        self._answer_timer.stop()
        if self._tray_available and self._window is not None:
            # The icon next to the clock says it and can cancel it. Without an icon the
            # window stays, so that the wait is never invisible.
            self._window.hide()
        self._adopt_when_done()
        self.refreshActivity()

    def _adopt_when_done(self) -> None:
        self.workspace.holdService(True)
        self._quit_lines = []
        self._set_quit_state("when_done")

    @Slot()
    @Slot(str)
    def cancelWhenDone(self, origin: str = "tray") -> None:
        """«Annulla» in the icon's menu or «Annulla la chiusura» in the window: Kira does not close
        after all; the queues go on. Asked whenever the service says it closes, even if this window
        did not ask for it."""
        if self._quit_state != "when_done" and self._activity.get("closing_when_done") is not True:
            return

        def cancelled(_result: Json) -> None:
            if self._quit_state == "when_done":
                self.workspace.holdService(False)
                self._set_quit_state("")
            self._activity = {**self._activity, "closing_when_done": False}
            self.activityChanged.emit()
            self.refreshActivity()

        self.workspace.client.request("service.shutdown_cancel", {"origin": origin}, cancelled,
                                      lambda _error: None)

    @Slot()
    def cancelQuit(self) -> None:
        if self._quit_state == "confirm":
            self._quit_lines = []
            self._set_quit_state("")

    def _ask_service(self, params: Json, accepted: Callable[[Json], None] | None = None) -> None:
        self._quit_requested_at = self._clock()
        client = self.workspace.client
        self._service = (int(client.hello.get("pid") or 0), str(client.hello.get("process_started") or ""))
        self._answer_timer.start(int(ANSWER_SECONDS * 1000))
        params = {**params, "origin": self._quit_origin}
        if not client.request("service.shutdown", params, accepted or self._service_stopping, self._service_refused):
            self._answer_timer.stop()
            self._finish()

    def _service_refused(self, error: Json) -> None:
        if self._quit_state != "asking":
            return
        self._answer_timer.stop()
        if error.get("code") == "BUSY":
            # Kira is working: say what, and let the user choose.
            self.workspace.client.request("service.activity", {}, self._confirm, lambda _error: self._confirm({}))
            return
        if error.get("code") == "DISCONNECTED":
            # The service went away meanwhile: what is left is to make sure it ended.
            self._wait_for_service()
            return
        LOGGER.warning("Kira service refused to stop: %s", error.get("message"))
        self._set_quit_state("")

    def _confirm(self, activity: Json) -> None:
        self._quit_lines = activity_lines(activity if isinstance(activity, dict) else {})
        self._set_quit_state("confirm")
        self.quitConfirmationRequested.emit()

    def _service_stopping(self, _result: Json) -> None:
        if self._quit_state != "asking":
            return
        self._answer_timer.stop()
        self._wait_for_service()

    @Slot()
    def _service_did_not_answer(self) -> None:
        if self._quit_state == "asking":
            LOGGER.warning("Kira service did not answer the request to stop")
            self._wait_for_service()

    def _wait_for_service(self) -> None:
        """Kira looks closed from now on; the service is given its time to end."""
        self._set_quit_state("stopping")
        self._activity_timer.stop()
        self.workspace.holdService(True)
        if self._window is not None:
            self._window.hide()
        if self.workspace.connected:
            # _client_disconnected goes on as soon as the service closes the connection.
            self._disconnect_timer.start(int(DISCONNECT_SECONDS * 1000))
        else:
            self._connection_released()

    @Slot()
    def _connection_released(self) -> None:
        if self._quit_state != "stopping" or self._process_timer.isActive():
            return
        self._disconnect_timer.stop()
        # The service has closed its side (or did not in time): now this side closes.
        self.workspace.client.close()
        self._process_timer.start()
        self._watch_process()

    @Slot()
    def _watch_process(self) -> None:
        pid, started = self._service
        if not pid or not same_process(pid, started):
            self._finish()
            return
        if self._clock() - self._quit_requested_at >= LAST_RESORT_SECONDS:
            LOGGER.warning("Kira service %s still runs %s s after the request to stop; ending it",
                           pid, LAST_RESORT_SECONDS)
            try:
                self._end_service(pid, started)
            except OSError:
                LOGGER.exception("Kira service could not be ended")
            self._finish()

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._process_timer.stop()
        self._disconnect_timer.stop()
        self._answer_timer.stop()
        if self._window is not None:
            self._window.hide()
        self._set_quit_state("done")
        if self._exit is not None:
            self._exit(0)

    # ------------------------------------------------------------------ later starts of Kira

    def handle_command(self, command: str) -> str:
        """A request from a later start of Kira or from the installer."""
        if command == ui_instance.SPOTLIGHT:
            self.showWindow()
            self.workspace.ambient.openSpotlight()
        elif command == ui_instance.SHOW:
            self.showWindow()
        elif command == ui_instance.QUIT:
            # The installer: as "Quit Kira", with the confirmation if Kira is working.
            self.requestQuit("installer")
        elif command != ui_instance.PING:
            return "unknown"
        return ui_instance.ANSWER_OK
