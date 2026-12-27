"""Who the running Kira service process is, so that nobody else is ever ended in its place.

The service reports its process identifier and the moment the operating system
started that process (``hello``). A process keeps its start time for life, so the
pair names one process: an identifier the system has since given to another
program has another start time and is left alone.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from kira.domain import macos_process
from kira.domain.compat import windows_process_identity

#: The packaged user unit (packaging/kira-desktop.service).
SYSTEMD_UNIT = "kira-desktop.service"


def process_started(pid: int) -> str | None:
    """The system's start time of a running process, as an opaque string; None once it has ended."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        info = windows_process_identity(pid)
        if info is None or info.get("state") == "Z":
            return None
        return str(info["start_ticks"])
    if sys.platform == "darwin":
        # Propagate inspection errors so an update lock is not mistaken for
        # a stale one when the operating system cannot answer.
        return macos_process.process_started(pid) if pid < 2**31 else None
    try:
        # Field 22 of /proc/<pid>/stat, counted after the command name in parentheses.
        parts = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None
    if not parts or parts[0] in {"Z", "X"} or len(parts) < 20:
        return None
    return parts[19]


def same_process(pid: int, started: str) -> bool:
    """Whether the process reported as ``pid`` started at ``started`` is still running."""
    try:
        return bool(started) and process_started(pid) == started
    except OSError:
        return False


def _systemd_unit(pid: int) -> str:
    """The user unit that runs ``pid``, when it is Kira's packaged one."""
    try:
        groups = (Path("/proc") / str(pid) / "cgroup").read_text()
    except OSError:
        return ""
    return SYSTEMD_UNIT if f"/{SYSTEMD_UNIT}" in groups else ""


def _terminate_windows(pid: int, started: str) -> bool:  # pragma: no cover - Windows only
    import ctypes

    process_terminate, query_limited = 0x0001, 0x1000
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(process_terminate | query_limited, False, int(pid))
    if not handle:
        return False
    try:
        created, ended, kernel, user = (ctypes.c_ulonglong(0) for _ in range(4))
        if not kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(ended),
                                        ctypes.byref(kernel), ctypes.byref(user)):
            return False
        # Checked on the very handle that is ended: no other process can take its place.
        if str(created.value) != started:
            return False
        return bool(kernel32.TerminateProcess(handle, 0))
    finally:
        kernel32.CloseHandle(handle)


def end_service(pid: int, started: str, *, grace: float = 5.0) -> bool:
    """Last resort when a stopping service does not exit: end that process, and only that one.

    On Windows the process is terminated. Under Kira's systemd unit, systemd is
    asked to stop the unit (it ends whatever is left after its own time limit).
    On macOS only the normal IPC stop is supported. Otherwise the process
    gets SIGTERM and, ``grace`` seconds later, SIGKILL.
    """
    if not same_process(pid, started):
        return False
    if sys.platform == "win32":
        return _terminate_windows(pid, started)
    # On macOS the normal shutdown is via IPC. Never use a bare PID as a
    # last resort for a service that might have been replaced in the meantime.
    if sys.platform == "darwin":
        return False
    unit = _systemd_unit(pid)
    if unit:
        try:
            subprocess.Popen(["systemctl", "--user", "stop", unit], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            pass
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if not same_process(pid, started):
            return True
        time.sleep(0.1)
    if same_process(pid, started):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            return False
    return True
