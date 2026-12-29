"""Match the native Windows title bar to the application menu."""

import sys

from PySide6.QtCore import QObject, Slot
from PySide6.QtQuick import QQuickWindow

from kira.ui.appearance import Appearance


def _colorref(value: str) -> int:
    """Convert the theme's #RRGGBB to a Windows COLORREF."""
    return int.from_bytes(bytes.fromhex(value[1:]), "little")


class WindowCaption(QObject):
    def __init__(self, window: QQuickWindow, appearance: Appearance) -> None:
        super().__init__(window)
        self.window = window
        self.appearance = appearance
        window.visibleChanged.connect(self._visibility_changed)
        appearance.changed.connect(self.refresh)
        self.refresh()

    @Slot(bool)
    def _visibility_changed(self, visible: bool) -> None:
        # A hide notification can also arrive while the native window is being destroyed.
        if visible:
            self.refresh()

    @Slot()
    def refresh(self) -> None:
        if sys.platform != "win32" or not self.window.isVisible():
            return
        import ctypes
        from ctypes import wintypes

        class HighContrast(ctypes.Structure):
            _fields_ = [("size", wintypes.UINT), ("flags", wintypes.DWORD),
                        ("scheme", wintypes.LPWSTR)]

        try:
            hc = HighContrast()
            hc.size = ctypes.sizeof(hc)
            # SPI_GETHIGHCONTRAST. Leave accessible system themes in control.
            if not ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.size, ctypes.byref(hc), 0):
                return
            colors = self.appearance.colors
            system = bool(hc.flags & 1)
            hwnd = wintypes.HWND(int(self.window.winId()))
            set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
            # Unsupported attributes leave the OS defaults intact.
            for attribute, value in (
                (20, int(not system and self.appearance.dark)),  # immersive dark mode
                (35, 0xFFFFFFFF if system else _colorref(colors["sidebar"])),
                (36, 0xFFFFFFFF if system else _colorref(colors["text"])),
            ):
                data = wintypes.DWORD(value)
                set_attribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))
        except (AttributeError, OSError):
            # Desktop composition may be unavailable in remote sessions.
            return
