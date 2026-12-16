"""The first start of a profile: which providers are on, and whether the person still chooses.

A new profile starts with every provider off and the person chooses at the first start.
A profile with any trace of an earlier Kira is an upgrade: it keeps the providers that
were on. The service decides once, before it creates its database, and records the
decision in its settings (``provider_setup``), so it is never taken again.

Everything here reads the profile only. In doubt (a file that cannot be read, a link,
anything unknown) the profile is an upgrade.
"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from kira.domain.paths import Paths
from kira.domain.providers import PROVIDERS

#: Service setting with the decision. Only the service writes it.
SETUP_KEY = "provider_setup"
#: New profile, nothing turned on yet: the choice opens at every start.
SETUP_NEW = "new"
#: New profile where the person turned a provider on: the choice no longer opens by itself.
SETUP_CHOSEN = "chosen"
#: Profile of an earlier Kira: providers as they were, no first-start choice.
SETUP_UPGRADE = "upgrade"
SETUP_VALUES = frozenset({SETUP_NEW, SETUP_CHOSEN, SETUP_UPGRADE})

#: Files that a command can write before the service's first start, none of them a use of
#: Kira: the service's lock and start log, the record of why systemd stopped a service that
#: had not decided yet, the random installation identifier of the update check, and what
#: ``kira update`` keeps (the last check, the «updating» mark). Only at the top of their folder.
_BEFORE_FIRST_START = frozenset({("data", "kira.lock"), ("data", "installation_id"),
                                 ("state", "service.log"), ("state", "service.previous.log"),
                                 ("state", "service-stop.json"),
                                 ("state", "update-check.json"), ("state", "updating.json")})
#: ``data/updates``: the packages ``kira update`` and the window download, and their ``.part``
#: files (:func:`kira.ui.releases.prepare_package`). Only a real folder, holding only files
#: with those names: never a link, nor a folder inside it.
_DOWNLOADS = "updates"
_DOWNLOADED = re.compile(r"\.?kira-(?:desktop|terminal)_[\w.+-]+\.(?:deb|exe)(?:\.[0-9a-f]+\.part)?")
#: The socket the window listens on before it starts the service (:mod:`kira.domain.ui_instance`),
#: seen only when the runtime folder lies inside the state folder (no XDG_RUNTIME_DIR, no KIRA_HOME).
_WINDOW_SOCKET = "window.sock"
_MAX_ENTRIES = 5000
_MAX_PREFERENCES_BYTES = 16384


def setup_state(value: object) -> str:
    """The recorded decision; anything unexpected counts as an upgrade (no first-start choice)."""
    return value if isinstance(value, str) and value in SETUP_VALUES else SETUP_UPGRADE


def _read_preferences(path: Path) -> dict[str, object] | None:
    """``ui.json`` as a dictionary, or ``None`` when it cannot be trusted."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_PREFERENCES_BYTES:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def installer_preferences(value: dict[str, object]) -> bool:
    """True when ``ui.json`` holds only what the Windows installer writes before the first start.

    The installer saves the privacy page's choice (``anonymous_telemetry``) with every other
    preference at its default. Any other value, key or a later Kira's marker is a trace.
    """
    from kira.ui.preferences import DEFAULTS  # Pure Python, no Qt: the same defaults the installer writes.

    if not set(value) <= set(DEFAULTS):
        return False
    for key, saved in value.items():
        if key == "anonymous_telemetry":
            if type(saved) is not bool:
                return False
        elif saved != DEFAULTS[key]:
            return False
    return True


def profile_is_new(paths: Paths) -> bool:
    """True only when the profile holds nothing of an earlier Kira.

    Looked at: the config, data and state folders of ``paths`` (``KIRA_HOME`` included).
    Not traces, because a command writes them before the service's first start: empty
    folders, the service's lock, start log and stop record, the installation identifier,
    the installer's ``ui.json``, what ``kira update`` writes before any start (the last
    check, the «updating» mark, the packages and ``.part`` files in ``data/updates``) and the
    window's socket. Each only under its own name, in its own place. Settings, database,
    chats, keys and every other file are traces. Links, unreadable entries and very large
    profiles count as traces.
    """
    seen = 0
    downloads = paths.data / _DOWNLOADS
    for part, root in (("config", paths.config), ("data", paths.data), ("state", paths.state)):
        try:
            info = root.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode):
            return False
        stack = [root]
        while stack:
            folder = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    children = list(entries)
            except OSError:
                return False
            for entry in children:
                seen += 1
                if seen > _MAX_ENTRIES:
                    return False
                try:
                    if entry.is_symlink():
                        return False
                    if entry.is_dir(follow_symlinks=False):
                        if folder == downloads:
                            return False  # nothing kira update writes there is a folder
                        stack.append(Path(entry.path))
                        continue
                    if (folder == paths.runtime and entry.name == _WINDOW_SOCKET
                            and stat.S_ISSOCK(entry.stat(follow_symlinks=False).st_mode)):
                        continue
                except OSError:
                    return False
                if folder == root and (part, entry.name) in _BEFORE_FIRST_START:
                    continue
                if folder == downloads:
                    try:
                        downloaded = entry.is_file(follow_symlinks=False)
                    except OSError:
                        return False
                    if downloaded and _DOWNLOADED.fullmatch(entry.name):
                        continue
                if part == "config" and folder == root and entry.name == "ui.json":
                    preferences = _read_preferences(Path(entry.path))
                    if preferences is not None and installer_preferences(preferences):
                        continue
                return False
    return True


def legacy_disabled_backends(config: Path) -> list[str]:
    """The providers turned off in the Hub by Kira 0.41 and earlier (``disabled_backends``).

    Read exactly as those versions read it: a file they would not accept means none.
    """
    value = _read_preferences(config / "ui.json")
    raw = value.get("disabled_backends") if value is not None else None
    if (not isinstance(raw, list) or len(raw) >= len(PROVIDERS) or len(set(map(str, raw))) != len(raw)
            or not all(isinstance(item, str) and item in PROVIDERS for item in raw)):
        return []
    return list(raw)
