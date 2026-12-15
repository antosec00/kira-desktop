"""Reach the Kira window already open for this profile: one window per profile.

The window listens on a private local address derived from the profile's
configuration folder, so profiles chosen with ``KIRA_HOME`` stay separate. On
Windows the address is a named pipe; elsewhere it is a Unix socket in the
profile's private runtime folder. A request is one line, the answer is one line.

This side uses only the standard library: the installer and a second start of
Kira call it before any Qt object exists.
"""

from __future__ import annotations

import hashlib
import os
import socket
import sys
import threading
import time
from pathlib import Path

from kira.domain.paths import Paths

#: The window shows itself (a second start, a click on a shortcut).
SHOW = "show"
#: The window shows itself with the Spotlight open (``kira-desktop --spotlight``).
SPOTLIGHT = "spotlight"
#: The window quits Kira as "Quit Kira" does, asking first if Kira is working (the installer).
QUIT = "quit"
#: Nothing happens; the answer only tells that the window is still there (the installer waits for it).
PING = "ping"
COMMANDS = frozenset({SHOW, SPOTLIGHT, QUIT, PING})
ANSWER_OK = "ok"
MAX_LINE = 64


def address(paths: Paths) -> str:
    """The window's address for this profile: a pipe name on Windows, a socket path elsewhere."""
    if sys.platform == "win32":
        folder = str(paths.config).replace("/", "\\").rstrip("\\").casefold()
        user = os.environ.get("USERNAME", "")
        digest = hashlib.sha256(f"{user}\0{folder}".encode()).hexdigest()[:24]
        return f"kira-desktop-window-{digest}"
    return str(paths.runtime / "window.sock")


def _pipe_path(name: str) -> str:
    return "\\\\.\\pipe\\" + name


def _exchange_windows(name: str, line: bytes, timeout: float) -> str | None:  # pragma: no cover - Windows only
    deadline = time.monotonic() + timeout
    try:
        import ctypes

        # The start the user just made may hand the foreground to the window it asks to show.
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
    while True:
        try:
            pipe = open(_pipe_path(name), "r+b", buffering=0)  # noqa: SIM115
            break
        except FileNotFoundError:
            return None
        except OSError:
            # Every instance of the pipe is busy for a moment: try again shortly.
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)
    answer: list[bytes] = []

    def talk() -> None:
        try:
            pipe.write(line)
            data = b""
            while not data.endswith(b"\n") and len(data) <= MAX_LINE:
                chunk = pipe.read(1)
                if not chunk:
                    break
                data += chunk
            answer.append(data)
        except OSError:
            pass

    worker = threading.Thread(target=talk, name="kira-window-request", daemon=True)
    worker.start()
    worker.join(max(0.1, deadline - time.monotonic()))
    if worker.is_alive():
        # A window that does not answer in time counts as no window; closing the
        # handle lets the thread end.
        pipe.close()
        return None
    pipe.close()
    return answer[0].decode("ascii", "replace").strip() if answer else None


def _exchange_unix(path: str, line: bytes, timeout: float) -> str | None:
    if not Path(path).exists():
        return None
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout)
        try:
            connection.connect(path)
            connection.sendall(line)
            data = b""
            while not data.endswith(b"\n") and len(data) <= MAX_LINE:
                chunk = connection.recv(MAX_LINE)
                if not chunk:
                    break
                data += chunk
        except OSError:
            return None
    return data.decode("ascii", "replace").strip()


def request(paths: Paths, command: str, timeout: float = 3.0) -> str | None:
    """Send ``command`` to this profile's open window; its answer, or None when no window answers."""
    if command not in COMMANDS:
        raise ValueError(f"Unknown window command: {command}")
    line = (command + "\n").encode("ascii")
    try:
        target = address(paths)
    except (OSError, ValueError):
        return None
    if sys.platform == "win32":
        return _exchange_windows(target, line, timeout)
    return _exchange_unix(target, line, timeout)
