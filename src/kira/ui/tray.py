"""Kira's icon next to the clock and its menu.

The menu is described as plain entries first (``entries()``), so it can be
checked without a desktop; ``QMenu`` only draws them. On Linux the menu travels
over D-Bus, where bold text and icons may not show: the entries say everything
with their text.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

from PySide6.QtCore import QObject, QThread, Slot
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from kira.ui.desktop import DesktopShell, status_parts
from kira.ui.presentation import tr
from kira.ui.tray_icons import ON_COLOR, WORKING_COLOR, dot_icon, tray_icon

Json = dict[str, Any]
#: Windows cuts the text shown over the icon at 127 characters.
TOOLTIP_LIMIT = 127


class TrayLike(Protocol):
    """What Kira uses of ``QSystemTrayIcon``; tests give a stand-in."""

    activated: Any
    messageClicked: Any

    def setIcon(self, icon: QIcon) -> None: ...
    def setToolTip(self, text: str) -> None: ...
    def setContextMenu(self, menu: QMenu) -> None: ...
    def show(self) -> None: ...
    def hide(self) -> None: ...
    def showMessage(self, title: str, message: str, icon: QIcon, msecs: int) -> None: ...


def tray_available(wait_seconds: float = 0.0) -> bool:
    """Whether this desktop shows icons next to the clock; only a QApplication can tell.

    At sign-in Kira may start before the panel that holds the icons:
    ``wait_seconds`` gives the panel that long to appear.
    """
    if not isinstance(QApplication.instance(), QApplication):
        return False
    deadline = time.monotonic() + wait_seconds
    while not QSystemTrayIcon.isSystemTrayAvailable():
        if time.monotonic() >= deadline:
            return False
        QThread.msleep(250)
    return True


class TrayIcon(QObject):
    """The icon, its text, its menu and the clicks on it."""

    def __init__(self, shell: DesktopShell, icon: QIcon | None = None, tray: TrayLike | None = None,
                 parent: QObject | None = None, working_icon: QIcon | None = None) -> None:
        super().__init__(parent or shell)
        self.shell = shell
        self._icon = icon if icon is not None else tray_icon()
        self._working_icon = working_icon if working_icon is not None else tray_icon(working=True)
        self._shows_working = False
        icon = self._icon
        self._tray: TrayLike = tray if tray is not None else QSystemTrayIcon(self)
        self._menu: QMenu | None = QMenu() if isinstance(QApplication.instance(), QApplication) else None
        if self._menu is not None:
            self._menu.aboutToShow.connect(self._menu_opening)
            self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._activated)
        self._tray.setIcon(icon)
        self.refresh()
        shell.changed.connect(self.refresh)
        shell.activityChanged.connect(self.refresh)
        # Windows tells which notice was clicked only as «the last one».
        self._notice_target = ("", "")
        shell.noticeRequested.connect(self._notice)
        self._tray.messageClicked.connect(self._notice_clicked)

    @property
    def tray(self) -> TrayLike:
        return self._tray

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def close(self) -> None:
        self._tray.hide()
        if self._menu is not None:
            self._menu.deleteLater()
            self._menu = None

    # ------------------------------------------------------------------ what it shows

    def tooltip(self) -> str:
        parts = status_parts(self.shell.activity)
        if not parts:
            return "Kira Desktop"
        text = ", ".join(parts)
        return ("Kira Desktop · " + text[:1].lower() + text[1:])[:TOOLTIP_LIMIT]

    def entries(self) -> list[Json]:
        """The menu, top to bottom: label, whether it can be chosen, what it does."""
        activity = self.shell.activity
        parts = status_parts(activity)
        status: list[Json] = [{"id": "status", "label": " · ".join(parts) if parts else str(tr("Pronta")),
                               "enabled": False, "dot": WORKING_COLOR if parts else ""}]
        # Read from the service as well: Kira may close when done although this window did not ask.
        if self.shell.quitState == "when_done" or activity.get("closing_when_done") is True:
            status = [{"id": "status", "label": str(tr("Si chiude appena finisce")), "enabled": False,
                       "dot": WORKING_COLOR},
                      {"id": "cancel-quit", "label": str(tr("Annulla")), "enabled": True,
                       "action": self.shell.cancelWhenDone}]
        local_on = bool((activity.get("kira_local") or {}).get("running"))
        if local_on:
            status.append({"id": "kira-local", "label": str(tr("Kira Local (anteprima) acceso")),
                           "enabled": False, "dot": ON_COLOR})
        return [
            *status,
            {"id": "separator-status", "separator": True},
            {"id": "open", "label": str(tr("Apri Kira")), "enabled": True, "default": True,
             "action": self.shell.showWindow},
            *([{"id": "stop-kira-local", "label": str(tr("Spegni Kira Local (anteprima)")), "enabled": True,
                "action": self.shell.stopKiraLocal}] if local_on else []),
            {"id": "separator-quit", "separator": True},
            {"id": "quit", "label": str(tr("Esci da Kira")), "enabled": True,
             "action": lambda: self.shell.requestQuit("tray")},
        ]

    @Slot()
    def refresh(self) -> None:
        if self.shell.quitState in {"stopping", "done"}:
            # Kira looks closed as soon as it is quitting.
            self._tray.hide()
            return
        working = self.shell.working
        if working != self._shows_working:
            self._shows_working = working
            self._tray.setIcon(self._working_icon if working else self._icon)
        self._tray.setToolTip(self.tooltip())
        self._refresh_menu()

    @Slot()
    def _menu_opening(self) -> None:
        # What the menu says is asked again each time it opens.
        self.shell.refreshActivity()
        self._refresh_menu()

    @Slot()
    def _refresh_menu(self) -> None:
        menu = self._menu
        if menu is None or menu.isVisible():
            return
        menu.clear()
        for entry in self.entries():
            if entry.get("separator"):
                menu.addSeparator()
                continue
            action = QAction(entry["label"], menu)
            if entry.get("dot"):
                action.setIcon(dot_icon(entry["dot"]))
            menu.addAction(action)
            action.setObjectName(f"tray-{entry['id']}")
            action.setEnabled(bool(entry["enabled"]))
            callback: Callable[[], None] | None = entry.get("action")
            if callback is not None:
                action.triggered.connect(lambda _checked=False, run=callback: run())
            if entry.get("default"):
                menu.setDefaultAction(action)

    # ------------------------------------------------------------------ notices

    @Slot(str, str, str, str)
    def _notice(self, title: str, text: str, project_id: str, session_id: str) -> None:
        self._notice_target = (project_id, session_id)
        self._tray.showMessage(title, text, self._icon, 10000)

    @Slot()
    def _notice_clicked(self) -> None:
        self.shell.openChat(*self._notice_target)

    # ------------------------------------------------------------------ clicks

    @Slot(QSystemTrayIcon.ActivationReason)
    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        # A click never hides the window: one gesture, one meaning.
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.shell.showWindow()
