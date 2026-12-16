"""«Kira is updating»: from the stop of the service to the end of apt or of the installer.

The updater (``kira update``, or the window's own update) marks the profile before it stops
the service and clears the mark when apt or the installer has finished, successfully or
not. Meanwhile no client starts the service again: not the window, not another ``kira``,
in either edition. They say «Kira si sta aggiornando: riprova tra poco» instead (and the
window tries again by itself).

The mark never stays behind: it names the process that holds it (its identifier and the
moment the system started it), so it counts as gone once that process has ended, and it
has a time limit of its own.

One update at a time: an updater that finds the mark held does nothing, and an updater
only ever clears its own mark (another one's stays until that one ends).
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.service_process import process_started

FILE = "updating.json"
#: Long enough for apt or the installer, with the password prompt; never longer.
MAX_SECONDS = 30 * 60
CODE = "UPDATING"


def _path(paths: Paths) -> Path:
    return paths.state / FILE


def _read(paths: Paths) -> dict[str, Any]:
    path = _path(paths)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def begin(paths: Paths, pid: int | None = None) -> None:
    """Mark the profile as updating, held by ``pid`` (this process by default)."""
    pid = os.getpid() if pid is None else int(pid)
    record = {"pid": pid, "started": process_started(pid) or "", "at": time.time()}
    paths.state.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _path(paths)
    temporary = path.with_name(f".{FILE}.{os.getpid()}")
    with contextlib.suppress(FileNotFoundError):
        temporary.unlink()
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(record, stream)
    os.replace(temporary, path)


def end(paths: Paths, pid: int | None = None) -> None:
    """The update held by ``pid`` (this process by default) has finished, or did not start:
    clients may start the service again. Another updater's mark is left alone."""
    pid = os.getpid() if pid is None else int(pid)
    record = _read(paths)
    if record and record.get("pid") == pid:
        _clear(paths, record)


def _clear(paths: Paths, record: dict[str, Any]) -> None:
    """Remove the mark, only if it is still ``record`` (not one written meanwhile)."""
    if _read(paths) == record:
        with contextlib.suppress(OSError):
            _path(paths).unlink()


def active(paths: Paths, *, now: float | None = None) -> bool:
    """Whether an update holds the profile: its process still runs and the time limit has not passed."""
    record = _read(paths)
    if not record:
        return False
    pid, started, at = record.get("pid"), record.get("started"), record.get("at")
    now = time.time() if now is None else now
    if type(pid) is not int or not isinstance(started, str) or not isinstance(at, (int, float)):
        _clear(paths, record)
        return False
    if not 0 <= now - at < MAX_SECONDS or not started or process_started(pid) != started:
        _clear(paths, record)  # its process has ended, or it is too old: nobody holds it
        return False
    return True


def message() -> str:
    from kira.ui.text import tr

    return str(tr("Kira si sta aggiornando: riprova tra poco."))


def refuse_while_updating(paths: Paths) -> None:
    """Raise UPDATING while an update holds the profile: the service must not start now."""
    if active(paths):
        raise KiraError(CODE, message())
