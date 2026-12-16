"""What Kira writes to a console, a pipe or a file: never a crash for a character, colors only if shown.

**Encoding** (the rule, for ``kira`` and ``kira-desktop`` alike):

- written to a pipe or a file (not a console), Kira writes UTF-8, whatever the system's
  code page (on Windows often cp1252, which has no «→»). ``python -I`` ignores
  ``PYTHONUTF8`` and ``PYTHONIOENCODING``, so Kira sets it itself; what it reads from a
  pipe is UTF-8 too;
- written to a console, the console's own encoding (on Windows, Python writes to the
  console in Unicode);
- in both cases a character the encoding has not got becomes «?» instead of an error;
- the JSON written to a pipe or a file (``kira -p --json``, ``kira rpc``, ``kira doctor``,
  the errors) is plain ASCII, with ``\\u`` for every other character: whoever reads it gets
  the same characters even if it decodes it with another code page.

**Colors** on Windows: the classic console (conhost) shows color codes as text unless
``ENABLE_VIRTUAL_TERMINAL_PROCESSING`` is on. Kira turns it on for its outputs at the
start; where it cannot, Kira Terminal writes no colors (:func:`virtual_terminal_refused`).
"""

from __future__ import annotations

import io
import sys
from typing import Any, Protocol, TextIO

ENABLE_PROCESSED_OUTPUT = 0x0001
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
STD_OUTPUT_HANDLE = -11
STD_ERROR_HANDLE = -12

#: None until :func:`enable_virtual_terminal` ran; then whether a console refused it.
_refused: bool | None = None


class ConsoleModes(Protocol):
    """The three calls of kernel32 Kira needs; tests give a console of their own."""

    def handle(self, which: int) -> Any: ...

    def get_mode(self, handle: Any) -> int | None: ...

    def set_mode(self, handle: Any, mode: int) -> bool: ...


class _Kernel32:
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        self._kernel32.GetStdHandle.restype = wintypes.HANDLE
        self._kernel32.GetStdHandle.argtypes = (wintypes.DWORD,)
        self._kernel32.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        self._kernel32.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        self._dword = wintypes.DWORD

    def handle(self, which: int) -> Any:
        return self._kernel32.GetStdHandle(which & 0xFFFFFFFF)

    def get_mode(self, handle: Any) -> int | None:
        mode = self._dword()
        if not handle or not self._kernel32.GetConsoleMode(handle, self._ctypes.byref(mode)):
            return None  # not a console: redirected to a pipe or a file
        return int(mode.value)

    def set_mode(self, handle: Any, mode: int) -> bool:
        return bool(self._kernel32.SetConsoleMode(handle, mode))


def enable_virtual_terminal(console: ConsoleModes | None = None, *, platform: str = sys.platform) -> bool:
    """Turn on the color codes of the Windows console for stdout and stderr; False if refused.

    Elsewhere (and for an output that is not a console) there is nothing to do: True.
    """
    global _refused
    if platform != "win32":
        _refused = False
        return True
    try:
        modes = console or _Kernel32()
    except (OSError, AttributeError, ImportError):
        _refused = True
        return False
    refused = False
    for which in (STD_OUTPUT_HANDLE, STD_ERROR_HANDLE):
        try:
            handle = modes.handle(which)
            mode = modes.get_mode(handle)
            if mode is None or mode & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
                continue
            wanted = mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING | ENABLE_PROCESSED_OUTPUT
            if not modes.set_mode(handle, wanted) or modes.get_mode(handle) != wanted:
                refused = True
        except (OSError, ValueError):
            refused = True
    _refused = refused
    return not refused


def virtual_terminal_refused() -> bool:
    """Whether a Windows console refused the color codes (then no colors are written)."""
    return bool(_refused)


def _is_console(stream: object) -> bool:
    try:
        return bool(getattr(stream, "isatty")())
    except (AttributeError, ValueError, OSError):
        return False


def _prepare(stream: TextIO | Any) -> None:
    # Only Python's own streams: a test's or a host's replacement is left as it is.
    if type(stream) is not io.TextIOWrapper:
        return
    try:
        if _is_console(stream):
            stream.reconfigure(errors="replace")
        else:
            stream.reconfigure(encoding="utf-8", errors="replace")
    except (ValueError, OSError, io.UnsupportedOperation):
        pass  # already read from: it stays as it is


def prepare_output() -> None:
    """At the start of every command: the encoding rule above, and the console's colors."""
    _prepare(sys.stdout)
    _prepare(sys.stderr)
    _prepare(sys.stdin)
    enable_virtual_terminal()


def json_ascii(stream: object | None = None) -> bool:
    """Whether JSON for ``stream`` (stdout by default) is written as plain ASCII: not a console."""
    return not _is_console(sys.stdout if stream is None else stream)
