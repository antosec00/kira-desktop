"""«Start Kira with the computer, next to the clock»: the entry the system reads at sign-in.

Windows keeps it as a value of ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``
(no administrator rights; the uninstaller removes it), Linux as
``~/.config/autostart/kira-desktop.desktop``. The entry itself is the setting:
nothing is copied into Kira's preferences, so removing it from the system's own
settings is seen at once.

Only an installed Kira (the Windows installer or the ``.deb`` package) offers it,
with the command of that installation, and only on the default profile: a source
checkout or a ``KIRA_HOME`` profile has no stable command to start with.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from kira.ui.updates import install_kind

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
#: The value's name; the installer's uninstaller deletes the same name.
RUN_VALUE = "Kira Desktop"
DESKTOP_FILE = "kira-desktop.desktop"
DEB_COMMAND = "/usr/bin/kira-desktop"
BACKGROUND = "--background"


class EntryStore(Protocol):
    """Where the system keeps the entry: the Run key, or the autostart folder."""

    def read(self) -> str | None: ...

    def write(self, command: list[str]) -> None: ...

    def delete(self) -> None: ...


class WindowsRunKey:
    """The current user's Run key; ``winreg`` exists only on Windows."""

    def read(self) -> str | None:
        if sys.platform != "win32":
            return None
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, kind = winreg.QueryValueEx(key, RUN_VALUE)
        except OSError:
            return None
        return str(value) if kind in {winreg.REG_SZ, winreg.REG_EXPAND_SZ} else None

    def write(self, command: list[str]) -> None:
        if sys.platform != "win32":
            raise OSError("The Run key exists only on Windows")
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(command))

    def delete(self) -> None:
        if sys.platform != "win32":
            return
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_VALUE)
        except FileNotFoundError:
            pass


class LinuxAutostartFile:
    """``$XDG_CONFIG_HOME/autostart/kira-desktop.desktop`` (``~/.config`` when unset)."""

    def __init__(self, environ: Mapping[str, str] | None = None, home: Path | None = None) -> None:
        environ = os.environ if environ is None else environ
        configured = environ.get("XDG_CONFIG_HOME", "")
        base = Path(configured) if configured and Path(configured).is_absolute() else (home or Path.home()) / ".config"
        self.path = base / "autostart" / DESKTOP_FILE

    def read(self) -> str | None:
        try:
            text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        hidden = False
        command = None
        for line in text.splitlines():
            if line.startswith("Exec="):
                command = line[len("Exec="):].strip()
            elif line.strip() in {"Hidden=true", "X-GNOME-Autostart-enabled=false"}:
                hidden = True
        return None if hidden else command

    def write(self, command: list[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Kira Desktop\n"
            "Comment=Start Kira next to the clock\n"
            "Comment[it]=Avvia Kira vicino all'orologio\n"
            f"Exec={' '.join(command)}\n"
            "Icon=kira-desktop\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def launch_command(*, platform: str = sys.platform, environ: Mapping[str, str] | None = None,
                   kind: tuple[str, Path | None] | None = None, deb_command: str = DEB_COMMAND) -> list[str] | None:
    """The command that starts this installation hidden next to the clock; None where there is none."""
    environ = os.environ if environ is None else environ
    if environ.get("KIRA_HOME"):
        return None
    kind_name, root = kind if kind is not None else install_kind()
    if kind_name != "package":
        return None
    if platform == "win32":
        if root is None or getattr(sys, "frozen", False):
            return None
        launcher = root / "launch_kira.pyw"
        for program in (root / "runtime" / "Scripts" / "KiraDesktop.exe",
                        root / "venv" / "Scripts" / "KiraDesktop.exe"):
            if program.is_file() and launcher.is_file():
                return [str(program), "-I", str(launcher), BACKGROUND]
        return None
    if platform.startswith("linux"):
        # The .deb packages install Kira under /opt/kira-desktop with this command.
        return [deb_command, BACKGROUND] if Path(deb_command).is_file() else None
    return None


def default_store(platform: str = sys.platform) -> EntryStore | None:
    if platform == "win32":
        return WindowsRunKey()
    if platform.startswith("linux"):
        return LinuxAutostartFile()
    return None


class Autostart:
    """Reads and changes the entry; ``command`` is None where Kira cannot offer it."""

    def __init__(self, command: list[str] | None, store: EntryStore | None,
                 platform: str = sys.platform) -> None:
        self.command = command if store is not None else None
        self.store = store
        self.platform = platform

    @classmethod
    def for_this_installation(cls) -> Autostart:
        return cls(launch_command(), default_store())

    @property
    def available(self) -> bool:
        return self.command is not None

    def text(self) -> str:
        assert self.command is not None
        return subprocess.list2cmdline(self.command) if self.platform == "win32" else " ".join(self.command)

    def enabled(self) -> bool:
        if not self.available or self.store is None:
            return False
        try:
            return self.store.read() is not None
        except OSError:
            return False

    def set_enabled(self, enabled: bool) -> bool:
        """Write or remove the entry; True when the system now holds what was asked."""
        if not self.available or self.store is None or self.command is None:
            return False
        try:
            if enabled:
                self.store.write(self.command)
            else:
                self.store.delete()
        except OSError:
            return False
        return self.enabled() is enabled

    def refresh(self) -> None:
        """An entry left by an earlier place of the installation points at this one again."""
        if not self.available or self.store is None or self.command is None:
            return
        try:
            current = self.store.read()
            if current is not None and current != self.text():
                self.store.write(self.command)
        except OSError:
            pass
