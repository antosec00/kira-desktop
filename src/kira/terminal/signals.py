"""The terminal tab follows Kira: its title, Windows Terminal's progress ring, a sound.

- Title: «Kira · lavora», «Kira · aspetta te», «Kira · finito». When Kira Terminal
  closes, the title it found comes back: on Windows it is read from the console; elsewhere
  it is pushed on the terminal's title stack (xterm, VTE, kitty…) and popped at the end,
  after a neutral (empty) title for the terminals without a stack.
- Progress ring (OSC 9;4): only in Windows Terminal (``WT_SESSION``). It turns while
  Kira works and is cleared at the end of a turn, on errors and when Kira Terminal closes.
- Sound: BEL, the terminal's own bell (Windows Terminal can also flash the taskbar).

Nothing is written when the output is not a terminal or ``TERM`` is ``dumb``. Everything
goes through prompt_toolkit's output, which on Windows switches the console to escape
sequences only while it writes.
"""

from __future__ import annotations

import contextlib
import os
import sys
from typing import Any

from kira.ui.text import tr

BUSY, WAITING, DONE = "busy", "waiting", "done"


def _console_title() -> str | None:
    """The console's title on Windows, else None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetConsoleTitleW(buffer, len(buffer))  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return None
    return buffer.value if length else None


class TabSignals:
    def __init__(self, output: Any, *, enabled: bool, windows_terminal: bool | None = None):
        self.output = output
        self.enabled = enabled and output is not None and type(output).__name__ != "Win32Output"
        self.ring = self.enabled and (bool(os.environ.get("WT_SESSION")) if windows_terminal is None
                                      else windows_terminal)
        self.state = ""
        self.touched = False
        self.saved_title: str | None = None
        self.term = os.environ.get("TERM", "")

    def _write(self, data: str) -> None:
        with contextlib.suppress(Exception):
            self.output.write_raw(data)
            self.output.flush()

    def _title(self, title: str) -> None:
        # Kira's own fixed words, or the title found at the start: never a control character.
        clean = "".join(char for char in title if char.isprintable())
        self._write(f"\x1b]2;{clean}\x07")

    def show(self, state: str) -> None:
        """Kira works (busy), waits for a decision (waiting), has finished (done)."""
        if not self.enabled or state == self.state:
            return
        if not self.touched:
            self.touched = True
            if sys.platform == "win32":
                self.saved_title = _console_title()
            elif self.term not in {"linux", "eterm-color"}:
                self._write("\x1b[22;0t")  # keep the current title on the terminal's stack
        self.state = state
        self._title({BUSY: tr("Kira · lavora"), WAITING: tr("Kira · aspetta te"),
                     DONE: tr("Kira · finito")}.get(state, "Kira"))
        if self.ring:
            self._write("\x1b]9;4;3;0\x07" if state == BUSY else "\x1b]9;4;0;0\x07")

    def clear_ring(self) -> None:
        if self.ring and self.state == BUSY:
            self._write("\x1b]9;4;0;0\x07")

    def bell(self) -> None:
        if self.enabled:
            self._write("\a")

    def restore(self) -> None:
        """Kira Terminal closes: no ring, the title it found (or a neutral one)."""
        if not self.enabled or not self.touched:
            return
        if self.ring:
            self._write("\x1b]9;4;0;0\x07")
        if self.saved_title is not None:
            self._title(self.saved_title)
        else:
            self._title("")
            if self.term not in {"linux", "eterm-color"}:
                self._write("\x1b[23;0t")
        self.touched = False
        self.state = ""
