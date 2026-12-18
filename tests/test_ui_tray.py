"""Kira next to the clock with a stand-in for the notification area: no real icon is shown."""

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
from PySide6.QtGui import QIcon, QWindow
from PySide6.QtWidgets import QSystemTrayIcon

from kira.domain import ui_instance
from kira.domain.paths import Paths
from kira.ui.controller import Workspace
from kira.ui.single_instance import InstanceServer
from kira.ui.tray import TOOLTIP_LIMIT, TrayIcon


class FakeTray(QObject):
    """Records what Kira asks of the notification area."""

    activated = Signal(QSystemTrayIcon.ActivationReason)
    messageClicked = Signal()

    def __init__(self):
        super().__init__()
        self.tooltip = ""
        self.icon = None
        self.visible = False
        self.messages = []
        self.menu = None

    def setIcon(self, icon):
        self.icon = icon

    def setToolTip(self, text):
        self.tooltip = text

    def setContextMenu(self, menu):
        self.menu = menu

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def showMessage(self, title, message, icon, msecs):
        self.messages.append((title, message))


def profile(tmp_path, name="profile"):
    base = tmp_path / name
    return Paths(*(base / part for part in ("config", "data", "state", "runtime")))


@pytest.fixture
def shell(qapp, tmp_path):
    workspace = Workspace(profile(tmp_path))
    window = QWindow()
    window.resize(320, 200)
    workspace.desktop.configure(tray_available=True)
    workspace.desktop.attach_window(window)
    yield workspace.desktop, window
    window.hide()
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_closing_the_window_hides_it_next_to_the_clock(shell, qtbot):
    desktop, window = shell
    desktop.workspace.setUiPreference("close_question_seen", True)
    window.show()
    desktop.windowCloseRequested()
    assert not window.isVisible() and desktop.quitState == ""
    desktop.showWindow()
    assert window.isVisible()


def test_without_a_notification_area_the_x_quits_kira(shell):
    desktop, window = shell
    exits = []
    desktop.set_exit(exits.append)
    desktop.configure(tray_available=False)
    window.show()
    desktop.windowCloseRequested()
    # Not connected to a service in this test: nothing to stop, Kira quits at once.
    assert exits == [0] and desktop.quitState == "done"


def test_started_with_the_computer_only_where_there_is_an_icon(shell):
    desktop, _ = shell
    desktop.configure(tray_available=True, start_hidden=True)
    assert desktop.startHidden is True
    desktop.configure(tray_available=False, start_hidden=True)
    assert desktop.startHidden is False


def test_a_click_on_the_icon_opens_the_window_and_never_hides_it(shell):
    desktop, window = shell
    tray = FakeTray()
    icon = TrayIcon(desktop, QIcon(), tray=tray)
    icon.show()
    assert tray.visible and tray.tooltip == "Kira Desktop" and len(tray.tooltip) <= TOOLTIP_LIMIT
    for reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
        window.hide()
        tray.activated.emit(reason)
        assert window.isVisible()
        tray.activated.emit(reason)
        assert window.isVisible()
    window.hide()
    tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert not window.isVisible()
    icon.close()
    assert not tray.visible


def test_the_menu_opens_kira(shell):
    desktop, window = shell
    tray = FakeTray()
    icon = TrayIcon(desktop, QIcon(), tray=tray)
    entries = [entry for entry in icon.entries() if entry.get("id") == "open"]
    assert entries[0]["label"] == "Apri Kira" and entries[0]["default"]
    entries[0]["action"]()
    assert window.isVisible()
    menu = tray.menu
    assert menu is not None and menu.defaultAction().text() == "Apri Kira"
    icon.close()


def test_spotlight_with_the_window_hidden_shows_the_window_first(shell):
    desktop, window = shell
    workspace = desktop.workspace
    window.hide()
    workspace.client.eventReceived.emit({"type": "ambient.toggle", "payload": {"selection": "testo"}})
    assert workspace.ambient.overlayVisible and window.isVisible()
    window.hide()
    assert desktop.handle_command(ui_instance.SPOTLIGHT) == ui_instance.ANSWER_OK
    assert window.isVisible()
    # The installer's «are you still there?» changes nothing.
    window.hide()
    assert desktop.handle_command(ui_instance.PING) == ui_instance.ANSWER_OK
    assert not window.isVisible() and desktop.quitState == ""


def test_each_profile_has_its_own_window_address(tmp_path):
    first, second = profile(tmp_path, "one"), profile(tmp_path, "two")
    assert ui_instance.address(first) != ui_instance.address(second)
    assert ui_instance.address(first) == ui_instance.address(profile(tmp_path, "one"))
    with pytest.raises(ValueError):
        ui_instance.request(first, "format-disk")


def ask(paths, command, answers):
    answers.append(ui_instance.request(paths, command, timeout=5))


def test_a_later_start_reaches_the_open_window(qapp, qtbot, tmp_path):
    paths = profile(tmp_path)
    assert ui_instance.request(paths, ui_instance.SHOW, timeout=1) is None
    received = []

    def handler(command):
        received.append(command)
        return ui_instance.ANSWER_OK

    server = InstanceServer(handler)
    assert server.listen(paths)
    try:
        answers = []
        worker = threading.Thread(target=ask, args=(paths, ui_instance.SHOW, answers))
        worker.start()
        qtbot.waitUntil(lambda: bool(answers), timeout=5000)
        worker.join(5)
        assert answers == [ui_instance.ANSWER_OK] and received == [ui_instance.SHOW]
        # Another profile reaches no window.
        assert ui_instance.request(profile(tmp_path, "other"), ui_instance.SHOW, timeout=1) is None
    finally:
        server.close()
    # A socket left by a window that ended abruptly does not stop the next one.
    if not ui_instance.address(paths).startswith("kira-desktop-window-"):
        open(ui_instance.address(paths), "w").close()
    again = InstanceServer(handler)
    assert again.listen(paths)
    again.close()


def test_the_first_close_asks_once_and_remembers(shell):
    desktop, window = shell
    exits = []
    desktop.set_exit(exits.append)
    asked = []
    desktop.closeQuestionRequested.connect(lambda: asked.append(True))
    window.show()
    desktop.windowCloseRequested()
    assert asked == [True] and window.isVisible()
    desktop.answerCloseQuestion("tray")
    assert not window.isVisible() and desktop.workspace.uiPreferences["close_question_seen"] is True
    window.show()
    desktop.windowCloseRequested()
    assert asked == [True] and not window.isVisible() and exits == []


def test_the_first_close_can_choose_to_quit(shell):
    desktop, window = shell
    exits = []
    desktop.set_exit(exits.append)
    window.show()
    desktop.answerCloseQuestion("quit")
    assert exits == [0] and desktop.closeAction == "quit"
    assert desktop.workspace.uiPreferences["close_action"] == "quit"


def test_an_upgraded_profile_is_asked_too(shell):
    desktop, _ = shell
    # A preferences file from an earlier Kira: its old closing choice is not carried over.
    config = desktop.workspace.paths.config
    config.mkdir(parents=True, exist_ok=True)
    (config / "ui.json").write_text('{"confirm_close": "never"}')
    from kira.ui.preferences import read_preferences

    preferences = read_preferences(config)
    assert "confirm_close" not in preferences
    assert preferences["close_action"] == "tray" and preferences["close_question_seen"] is False


BUSY = {"working": [{"title": "A", "waiting": False}, {"title": "B", "waiting": False}], "queued": 3,
        "queued_chats": [], "teams": 0, "goals": 0, "kira_local": {"running": False}}


def test_the_status_row_the_dot_and_the_text_follow_the_activity(shell):
    desktop, _ = shell
    tray = FakeTray()
    idle, busy = QIcon(), QIcon()
    icon = TrayIcon(desktop, idle, tray=tray, working_icon=busy)
    status = icon.entries()[0]
    assert status["label"] == "Pronta" and not status["enabled"] and not status["dot"]
    assert tray.tooltip == "Kira Desktop" and tray.icon is idle
    desktop._receive_activity(BUSY)
    status = icon.entries()[0]
    assert status["label"] == "Al lavoro in 2 chat · 3 in coda" and status["dot"] == "#ffae1a"
    assert tray.tooltip == "Kira Desktop · al lavoro in 2 chat, 3 in coda" and tray.icon is busy
    desktop._receive_activity({**BUSY, "working": [{"title": "A", "waiting": True}], "queued": 0, "teams": 1})
    assert icon.entries()[0]["label"] == "Aspetta te in 1 chat · 1 Team al lavoro"
    desktop._receive_activity({})
    assert tray.icon is idle and tray.tooltip == "Kira Desktop"
    icon.close()


def test_the_text_over_the_icon_stays_within_the_windows_limit(shell):
    desktop, _ = shell
    icon = TrayIcon(desktop, QIcon(), tray=FakeTray())
    desktop._receive_activity({"working": [{"waiting": False}] * 12, "queued": 64, "teams": 9, "goals": 11,
                               "queued_chats": []})
    assert len(icon.tooltip()) <= TOOLTIP_LIMIT
    icon.close()


def test_activity_is_asked_more_often_with_the_window_hidden(shell, monkeypatch):
    desktop, window = shell
    asked = []
    monkeypatch.setattr(desktop.workspace.client, "request", lambda method, *args, **kwargs: asked.append(method))
    desktop.workspace._connected_value = True
    window.show()
    desktop.showWindow()
    assert desktop._activity_timer.interval() == 15000
    desktop.workspace.setUiPreference("close_question_seen", True)
    desktop.windowCloseRequested()
    assert desktop._activity_timer.interval() == 3000 and asked[-1] == "service.activity"
    desktop.workspace._connected_value = False


def test_the_working_picture_has_the_dot_in_its_corner(qapp):
    from kira.ui.tray_icons import TRAY_SIZES, tray_picture

    for size in TRAY_SIZES:
        plain, busy = tray_picture(size), tray_picture(size, working=True)
        assert plain.width() == size and busy.width() == size
        corner = busy.pixelColor(round(12.5 * size / 16), round(12.5 * size / 16))
        assert (corner.red(), corner.green(), corner.blue()) == (0xff, 0xae, 0x1a)
    # The thin ring around the dot is empty (wide enough to sample at 32 pixels).
    ring = tray_picture(32, working=True).pixelColor(25, 25 - 7)
    assert ring.alpha() < 80


def test_notices_while_the_window_is_closed(shell, monkeypatch):
    desktop, window = shell
    tray = FakeTray()
    icon = TrayIcon(desktop, QIcon(), tray=tray)
    opened = []
    monkeypatch.setattr(desktop.workspace, "openProjectChat", lambda project, chat: opened.append((project, chat)))
    working = {"working": [{"run_id": "r1", "project_id": "p", "session_id": "s1", "title": "Relazione",
                            "waiting": False},
                           {"run_id": "r2", "project_id": "p", "session_id": "s2", "title": "Bozza",
                            "waiting": False}],
               "finished": [], "queued": 0}
    window.hide()
    desktop._receive_activity(working)
    assert tray.messages == []  # the first reading is only the starting point
    desktop._receive_activity({
        "working": [{"run_id": "r2", "project_id": "p", "session_id": "s2", "title": "Bozza", "waiting": True,
                     "waiting_for": "approval"}],
        "finished": [{"run_id": "r1", "project_id": "p", "session_id": "s1", "title": "Relazione",
                      "state": "completed"}], "queued": 0})
    assert tray.messages == [
        ("Risposta pronta", "«Relazione» · Kira ha finito. Clic per aprire la chat."),
        ("Kira aspetta te", "«Bozza» · serve la tua approvazione per continuare.")]
    # A click opens the chat of the last notice shown.
    tray.messageClicked.emit()
    assert opened == [("p", "s2")] and window.isVisible()
    icon.close()


def test_no_notices_with_the_window_open_or_turned_off(shell):
    desktop, window = shell
    tray = FakeTray()
    icon = TrayIcon(desktop, QIcon(), tray=tray)
    before = {"working": [{"run_id": "r1", "title": "A", "waiting": False}], "finished": []}
    after = {"working": [], "finished": [{"run_id": "r1", "title": "A", "state": "completed"}]}
    window.show()
    desktop._receive_activity(before)
    desktop._receive_activity(after)
    window.hide()
    desktop.workspace.setUiPreference("tray_notifications", False)
    desktop._receive_activity(before)
    desktop._receive_activity(after)
    # A stopped answer is not «ready».
    desktop.workspace.setUiPreference("tray_notifications", True)
    desktop._receive_activity(before)
    desktop._receive_activity({"working": [], "finished": [{"run_id": "r1", "title": "A", "state": "cancelled"}]})
    assert tray.messages == []
    icon.close()


def test_kira_local_in_the_menu_only_while_it_runs(shell, monkeypatch):
    desktop, _ = shell
    icon = TrayIcon(desktop, QIcon(), tray=FakeTray())
    stopped = []
    monkeypatch.setattr(desktop.workspace.kiraLocal, "stopNow", lambda: stopped.append(True))
    assert [entry["id"] for entry in icon.entries() if not entry.get("separator")] == ["status", "open", "quit"]
    desktop._receive_activity({"working": [], "kira_local": {"running": True}})
    entries = {entry["id"]: entry for entry in icon.entries()}
    assert entries["kira-local"]["label"] == "Kira Local (anteprima) acceso" and not entries["kira-local"]["enabled"]
    # A menu item names the preview too (A10, controllo del 17/12).
    assert entries["stop-kira-local"]["label"] == "Spegni Kira Local (anteprima)"
    entries["stop-kira-local"]["action"]()
    assert stopped == [True]
    icon.close()


def test_only_the_muzzle_at_the_smallest_sizes(qapp):
    from kira.ui.icon import icon_frame
    from kira.ui.tray_icons import MUZZLE_SIZES, _source, tray_picture

    source = _source()
    assert MUZZLE_SIZES == {16, 20, 24}
    for size in (16, 20, 24):
        assert tray_picture(size) != icon_frame(source, size)
        # Rounded corners: the very corner is empty, the centre is not.
        picture = tray_picture(size)
        assert picture.pixelColor(0, 0).alpha() < 16 and picture.pixelColor(size // 2, size // 2).alpha() == 255
    assert tray_picture(32) == icon_frame(source, 32)
