"""Small local installation receipts. An installer handoff is not a successful start."""
from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Any

from kira.domain.edition import EDITIONS, installation
from kira.domain.paths import Paths

FILE = "update-history.json"
LIMIT = 20
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
Json = dict[str, Any]


def _valid(row: Any) -> bool:
    return (isinstance(row, dict)
            and set(row) == {"edition", "previous", "target", "started", "observed", "size", "full", "kind"}
            and isinstance(row["edition"], str) and row["edition"] in EDITIONS
            and all(isinstance(row[k], str) and _VERSION.fullmatch(row[k]) for k in ("previous", "target"))
            and row["kind"] in ("delta", "full")
            and all(type(row[k]) is int and 0 <= row[k] < 2**33 for k in ("started", "observed", "size", "full")))


def read(paths: Paths) -> list[Json]:
    path = paths.state / FILE
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32768 or info.st_nlink != 1:
            return []
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            rows = json.loads(stream.read(32769))
        return [row for row in rows[:LIMIT] if _valid(row)] if isinstance(rows, list) else []
    except (OSError, ValueError, RecursionError):
        return []


def _write(paths: Paths, rows: list[Json]) -> None:
    paths.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = paths.state / FILE
    if paths.state.is_symlink() or target.is_symlink():
        return
    fd, path = tempfile.mkstemp(prefix=".update-history-", dir=paths.state)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(json.dumps(rows[:LIMIT]).encode())
        os.replace(path, target)
    finally:
        Path(path).unlink(missing_ok=True)


def handed_off(paths: Paths, previous: str, edition: str, release: Json, name: str, digest: str) -> None:
    """Compare published asset sizes, not partial transfers, retries or local disk usage."""
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError, AttributeError):
        assets = release["assets"]
        target = release["version"]
        full = assets[name]["size"]
        prefix = f"kira-{edition}_{target}_windows_amd64_v1_"
        delta = next((asset for asset in assets if asset.startswith(prefix)
                      and asset.endswith(f"_{digest}.kdelta")), None) if name.endswith(".exe") else None
        row = {"edition": edition, "previous": previous, "target": target, "started": int(time.time()),
               "observed": 0, "size": assets[delta]["size"] if delta else full, "full": full,
               "kind": "delta" if delta else "full"}
        if _valid(row):
            _write(paths, [row, *read(paths)])


def confirm_start(paths: Paths, version: str) -> None:
    """Confirm only the most recent attempt, only in a matching packaged installation."""
    rows = read(paths)
    if not rows or rows[0]["observed"] or rows[0]["target"] != version:
        return
    current = installation()
    if current.installed and current.edition == rows[0]["edition"]:
        rows[0]["observed"] = int(time.time())
        with contextlib.suppress(OSError):
            _write(paths, rows)
