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

import asyncio
import contextlib
import json
import os
import re
import stat
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.service_process import process_started

FILE = "updating.json"
#: Long enough for apt or the installer, with the password prompt; never longer.
MAX_SECONDS = 30 * 60
CODE = "UPDATING"
#: At the start, Kira Terminal (also ``kira -p`` and ``kira rpc``) waits this long for an
#: update that is ending (on Windows the installer starts Kira while it still holds the mark).
WAIT_SECONDS = 15.0

T = TypeVar("T")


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
    if 0 <= now - at < MAX_SECONDS and started:
        try:
            if process_started(pid) == started:
                return True
        except OSError:
            # Unknown is not exited. Keep the existing expiry as an upper bound.
            return True
    _clear(paths, record)
    return False


def message() -> str:
    from kira.ui.text import tr

    return str(tr("Kira si sta aggiornando: riprova tra poco."))


def waiting_message() -> str:
    from kira.ui.text import tr

    return str(tr("Kira si sta aggiornando: aspetto che finisca (al massimo {seconds} secondi)…",
                  seconds=int(WAIT_SECONDS)))


async def after_update(paths: Paths, start: Callable[[], Awaitable[T]], *, say: Callable[[str], object],
                       seconds: float | None = None) -> T:
    """``start()``; while it is refused with UPDATING, say so once, wait and try again.

    After ``seconds`` (:data:`WAIT_SECONDS`) the refusal of the last try is raised, with its
    usual message («Kira si sta aggiornando: riprova tra poco.»).
    """
    deadline = time.monotonic() + (WAIT_SECONDS if seconds is None else seconds)
    told = False
    while True:
        try:
            return await start()
        except KiraError as error:
            if error.code != CODE or time.monotonic() >= deadline:
                raise
        if not told:
            say(waiting_message())
            told = True
        while True:  # then try again as soon as the update has ended, or at the time limit
            await asyncio.sleep(0.2)
            if not active(paths) or time.monotonic() >= deadline:
                break


def refuse_while_updating(paths: Paths) -> None:
    """Raise UPDATING while an update holds the profile: the service must not start now."""
    if active(paths):
        raise KiraError(CODE, message())


#: A package downloaded by an update (``kira update`` or the window), or its partial file.
_PACKAGE = re.compile(r"^\.?(?:kira-desktop|kira-terminal)_(\d+)\.(\d+)\.(\d+)_"
                      r"(?:ubuntu[0-9.]+_amd64\.deb|windows_amd64_setup\.exe)(?:\.[0-9a-f]{32}\.part)?\Z")  # \Z: no final line break


def _version(text: str) -> tuple[int, int, int] | None:
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(text or "").strip())
    return (int(found[1]), int(found[2]), int(found[3])) if found else None


def prune_packages(paths: Paths, version: str) -> list[str]:
    """``version`` has started: its downloaded package and the earlier ones are no longer needed.

    Only Kira's own package names in ``data/updates`` (either edition, Linux or Windows, and
    their partial files) of ``version`` or older go; a newer one (an update not installed yet)
    stays, and nothing goes while an update is running. Links are never followed. Returns the
    names removed.
    """
    current = _version(version)
    folder = paths.data / "updates"
    if current is None or active(paths):
        return []
    if folder.is_symlink():
        return []
    return _prune(folder, current) + _prune(folder / "automatic", current)


def prune_prefetch(paths: Paths, verified: Path) -> list[str]:
    """Rotate only older automatic downloads of the same edition and platform."""
    folder = paths.data / "updates"
    match = _PACKAGE.fullmatch(verified.name)
    if (verified.parent != folder / "automatic" or not match or verified.name.startswith(".")
            or folder.is_symlink() or active(paths)):
        return []
    return _prune(verified.parent, (int(match[1]), int(match[2]), int(match[3])), keep=match)


def _prune(folder: Path, current: tuple[int, int, int], *, keep: re.Match[str] | None = None) -> list[str]:
    try:
        if folder.is_symlink() or not folder.is_dir():
            return []
        entries = list(folder.iterdir())
    except OSError:
        return []
    removed = []
    for entry in entries:
        found = _PACKAGE.match(entry.name)
        if found is None or (int(found[1]), int(found[2]), int(found[3])) > current:
            continue
        if keep is not None:
            if (entry.name == keep.string
                    or found.string[:found.start(1)].lstrip(".") != keep.string[:keep.start(1)]
                    or not found.string[found.end(3):].startswith(keep.string[keep.end(3):])):
                continue
        try:
            if not stat.S_ISREG(entry.lstat().st_mode):
                continue
            entry.unlink()
        except OSError:
            continue  # on Windows an installer that is still running keeps its file
        removed.append(entry.name)
    return removed
