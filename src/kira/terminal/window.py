"""The «Kira Terminal» entry of the Windows Start menu: Kira Terminal in a window of its own.

The shortcut starts Kira's windowless Python with ``--kira-entry=terminal-window``; this opens
Kira Terminal in Windows Terminal where it is installed, otherwise in a console of its own,
in the person's home folder (Kira then offers the projects they already have).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

#: The tab's first title; Kira Terminal then sets its own («Kira · lavora»…).
TITLE = "Kira Terminal"


def windows_terminal(environ: dict[str, str] | None = None) -> str | None:
    """Windows Terminal's program (``wt.exe``, an app alias in WindowsApps), or None."""
    environ = dict(os.environ) if environ is None else environ
    found = shutil.which("wt.exe", path=environ.get("PATH"))
    if found:
        return found
    local = environ.get("LOCALAPPDATA")
    alias = Path(local) / "Microsoft" / "WindowsApps" / "wt.exe" if local else None
    return str(alias) if alias is not None and os.path.lexists(alias) else None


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
        try:
            subprocess.Popen(command, cwd=home, creationflags=flags, close_fds=True)
            return 0
        except OSError:
            continue
    return 1
