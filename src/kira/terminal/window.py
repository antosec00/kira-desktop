"""The «Kira Terminal» entry of the Windows Start menu: Kira Terminal in a window of its own.

The shortcut starts Kira's windowless Python with ``--kira-entry=terminal-window``; this opens
Kira Terminal in Windows Terminal where it is installed, otherwise in a console of its own,
in the person's home folder (Kira then offers the projects they already have).
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from collections.abc import MutableMapping
from pathlib import Path

#: The tab's first title; Kira Terminal then sets its own («Kira · lavora»…).
TITLE = "Kira Terminal"
#: Set only for the console this entry opens (Windows Terminal has ``--title``): Kira Terminal
#: then gives that window its name, which would otherwise be python.exe's path.
TITLE_VARIABLE = "KIRA_TERMINAL_TITLE"


def windows_terminal(environ: dict[str, str] | None = None) -> str | None:
    """Windows Terminal's program (``wt.exe``, an app alias in WindowsApps), or None.

    Never from the current folder: Windows would look there first, and a ``wt.exe`` inside a
    project would then run in Windows Terminal's place. The app alias comes first, then only
    the PATH's absolute folders (a relative one is the current folder again).
    """
    environ = dict(os.environ) if environ is None else environ
    local = environ.get("LOCALAPPDATA")
    folders = [str(Path(local) / "Microsoft" / "WindowsApps")] if local and os.path.isabs(local) else []
    folders += [entry.strip().strip('"') for entry in environ.get("PATH", "").split(os.pathsep)]
    for folder in folders:
        if not folder or not os.path.isabs(folder):
            continue
        program = os.path.join(folder, "wt.exe")
        # The alias is a link that only Windows follows: it has to exist, not to be a file.
        if os.path.lexists(program) and not os.path.isdir(program):
            return program
    return None


def kira_terminal_command(executable: str, launcher: str) -> list[str]:
    """Kira Terminal with the console Python next to ``executable`` (pythonw has no console)."""
    program = Path(executable)
    console = program.with_name("python.exe")
    python = str(console) if console.is_file() else executable
    if launcher.lower().endswith(".pyw") and Path(launcher).is_file():
        return [python, "-I", launcher, "--kira-entry=terminal"]
    return [python, "-P", "-m", "kira.cli", "--kira-entry=terminal"]


def window_command(kira: list[str], home: str, wt: str | None) -> tuple[list[str], int]:
    """(command, creation flags): a new Windows Terminal tab, or a new console."""
    if wt:
        # «;» separates wt's own commands: one in a path is written «\;».
        return [wt, "new-tab", "--title", TITLE, "-d", home, *(part.replace(";", "\\;") for part in kira)], 0
    return kira, getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)


def open_terminal_window() -> int:
    """Start Kira Terminal in a terminal window of Windows and return: Kira runs there."""
    kira = kira_terminal_command(sys.executable, sys.argv[0] if sys.argv else "")
    home = str(Path.home())
    wt = windows_terminal()
    # Windows Terminal first; if it cannot start, a console.
    for terminal in ([wt, None] if wt else [None]):
        command, flags = window_command(kira, home, terminal)
        environment = None if terminal else {**os.environ, TITLE_VARIABLE: TITLE}
        try:
            subprocess.Popen(command, cwd=home, creationflags=flags, close_fds=True, env=environment)
            return 0
        except OSError:
            continue
    return 1


def take_window_title(environ: MutableMapping[str, str] | None = None) -> str | None:
    """The title the Start menu entry asked for its console, or None.

    The variable leaves the environment either way: the programs Kira starts never see it.
    """
    environ = os.environ if environ is None else environ
    return TITLE if environ.pop(TITLE_VARIABLE, None) == TITLE else None


def set_console_title(title: str) -> bool:
    """The title of this program's console window (Windows only); True when it was set."""
    if sys.platform != "win32":
        return False
    with contextlib.suppress(AttributeError, OSError):
        import ctypes

        return bool(ctypes.windll.kernel32.SetConsoleTitleW(title))  # type: ignore[attr-defined]
    return False
