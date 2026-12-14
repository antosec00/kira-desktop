"""Why the previous service stopped, so that a restart Kira did not ask for can be told in the chat.

Under the packaged systemd unit, ``ExecStopPost`` runs ``kira-desktop
service-stopped`` after every stop. systemd hands it the result of the run that
ended (``$SERVICE_RESULT``, ``$EXIT_CODE``, ``$EXIT_STATUS``); the command adds
how many processes of the unit the kernel ended for lack of memory and saves the
record in the profile's state folder. The next service reads it once, at start.

A record alone does not mean that the service restarted on its own: systemd
counts the automatic restarts of the unit (``NRestarts``, back to 0 at every
start that someone asked for), and only a start with a count above 0 is one.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from kira.domain import oom

#: The packaged user unit (packaging/kira-desktop.service).
UNIT = "kira-desktop.service"
RECORD_NAME = "service-stop.json"
#: systemd's documented values of $SERVICE_RESULT.
RESULTS = frozenset({"success", "protocol", "timeout", "exit-code", "signal", "core-dump", "watchdog",
                     "start-limit-hit", "resources", "oom-kill"})
#: Older records are not about the start that reads them.
RECORD_MAX_AGE = 300.0
OUT_OF_MEMORY = "out_of_memory"
UNEXPECTED = "unexpected"


def _word(value: object, limit: int = 32) -> str:
    """A short value of systemd's, kept only when it is a plain word."""
    text = str(value or "")[:limit]
    return text if text.replace("-", "").replace("_", "").isalnum() else ""


def stop_record(environ: Mapping[str, str], oom_kills: int | None, at: float) -> dict[str, Any] | None:
    result = environ.get("SERVICE_RESULT", "")
    if result not in RESULTS:
        return None
    return {"result": result, "exit_code": _word(environ.get("EXIT_CODE")),
            "exit_status": _word(environ.get("EXIT_STATUS")), "oom_kills": oom_kills, "at": at}


def save_stop_record(state: Path, environ: Mapping[str, str] | None = None) -> bool:
    """``kira-desktop service-stopped``: keep why the service stopped. Nothing outside systemd's stop."""
    record = stop_record(os.environ if environ is None else environ, oom.cgroup_oom_kills(), time.time())
    if record is None:
        return False
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = state / RECORD_NAME
    temporary = state / f".{RECORD_NAME}.{os.getpid()}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(record, stream)
    os.replace(temporary, path)
    return True


def take_stop_record(state: Path) -> dict[str, Any] | None:
    """Read the record once and remove it, so that only the next start sees it."""
    path = state / RECORD_NAME
    try:
        if path.is_symlink():
            path.unlink()
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        try:
            path.unlink()
        except OSError:
            pass
    return record if isinstance(record, dict) else None


def under_unit(cgroup: Path = Path("/proc/self/cgroup")) -> bool:
    """Whether this process runs in Kira's packaged unit."""
    try:
        return f"/{UNIT}" in cgroup.read_text()
    except OSError:
        return False


def automatic_restarts() -> int | None:
    """How many times systemd restarted the unit on its own since it was last started on request."""
    if not os.environ.get("INVOCATION_ID") or not under_unit():
        return None
    try:
        completed = subprocess.run(["systemctl", "--user", "show", "--property=NRestarts", "--value", UNIT],
                                   capture_output=True, text=True, timeout=5, check=False,
                                   stdin=subprocess.DEVNULL)
        return int(completed.stdout.strip()) if completed.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def restart_reason(record: dict[str, Any] | None, restarts: int | None, now: float) -> str | None:
    """``out_of_memory``, ``unexpected``, or None when this start is not an automatic restart."""
    if not record or not restarts or restarts < 1:
        return None
    result = record.get("result")
    at = record.get("at")
    if result not in RESULTS or result == "success" or not isinstance(at, (int, float)):
        return None
    if not 0 <= now - at <= RECORD_MAX_AGE:
        return None
    oom_kills = record.get("oom_kills")
    # With OOMPolicy=continue a command ended for lack of memory leaves the unit running; the
    # service itself ended by the kernel stops with SIGKILL while the unit counts a kill.
    if result == "oom-kill" or (record.get("exit_status") == "KILL" and type(oom_kills) is int and oom_kills > 0):
        return OUT_OF_MEMORY
    return UNEXPECTED
