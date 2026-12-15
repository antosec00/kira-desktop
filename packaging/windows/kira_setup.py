"""Steps the Windows installer and uninstaller run with Kira's own Python.

Run as ``pythonw.exe -I kira_setup.py <command> <app src folder> [options]``. It
uses only the standard library and the Kira source it is given: no shell, no
network. The exit code is the result the installer checks.

- ``stop-service <src>``: close Kira's window of that installation (also when it
  is hidden next to the clock) as «Esci da Kira» does, then stop an idle Kira
  service of any version, before its files are replaced or removed.
- ``configure <src> [--telemetry on|off]``: record the choice made on the privacy
  page in Kira's settings (``anonymous_telemetry``) and prepare the English
  interface catalog. Without ``--telemetry`` the setting is left as it is.
- ``path-add <folder> [key]`` and ``path-remove <folder> [key]``: put the folder with
  the ``kira`` and ``kira-desktop`` commands in the user's PATH (``HKCU\\Environment``,
  never the system's), or take it out again. Only that entry changes: the rest of the
  value, its type (REG_EXPAND_SZ) and its ``%VARIABLES%`` stay as they are, however
  long it is (NSIS's own strings stop at 1024 characters and would cut it). ``key`` is
  another key under HKCU, for an isolated test build. A folder with «;» or «%» is
  refused with 4 and the PATH is left alone.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path


def _use(source: str) -> None:
    folder = str(Path(source).resolve())
    if folder not in sys.path:
        sys.path.insert(0, folder)


#: How long the installer waits for an open window to close Kira by itself.
WINDOW_CLOSE_SECONDS = 15.0


def close_window(wait: float = WINDOW_CLOSE_SECONDS) -> bool:
    """Ask the window of this profile to quit Kira; True when it has gone.

    The window stops the service itself, carefully, and asks the user first if
    Kira is still working. An installation older than the single window has no
    such window to ask.
    """
    try:
        from kira.domain import ui_instance
        from kira.domain.paths import Paths
    except ImportError:
        return False
    paths = Paths.from_env()
    if ui_instance.request(paths, ui_instance.QUIT) != ui_instance.ANSWER_OK:
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if ui_instance.request(paths, ui_instance.PING, timeout=1.0) != ui_instance.ANSWER_OK:
            return True
    return False


def stop_service(source: str) -> int:
    _use(source)
    close_window()
    from kira.cli import main

    return int(main(["stop-service"]) or 0)


def set_telemetry(enabled: bool) -> bool:
    """Write the choice into Kira's preferences; True when it is stored."""
    from kira.domain.paths import Paths
    from kira.ui.preferences import read_preferences, write_preferences

    config = Paths.from_env().config
    preferences = read_preferences(config)
    if preferences.get("anonymous_telemetry") is not enabled:
        preferences["anonymous_telemetry"] = enabled
        write_preferences(config, preferences)
    return read_preferences(config).get("anonymous_telemetry") is enabled


def prepare_catalog() -> None:
    # Only an early cache fill: Kira compiles the catalog itself when it is missing.
    try:
        from kira.ui.language_catalog import load_catalog, native_labels
        from kira.ui.translation_compiler import compiled_catalog

        compiled_catalog("en", load_catalog("en"), native_labels("en"))
    except Exception:  # noqa: BLE001
        pass


def configure(source: str, options: list[str]) -> int:
    _use(source)
    telemetry = ""
    if options[:1] == ["--telemetry"] and len(options) == 2 and options[1] in {"on", "off"}:
        telemetry = options[1]
    elif options:
        return 2
    status = 0
    if telemetry:
        try:
            status = 0 if set_telemetry(telemetry == "on") else 3
        except (OSError, ValueError):
            status = 3
    prepare_catalog()
    return status


#: Where Windows keeps the user's own environment variables (under HKEY_CURRENT_USER).
ENVIRONMENT_KEY = "Environment"

#: A folder with one of these is not one PATH entry: «;» splits it in two (the second one
#: relative to the current folder) and «%» makes Windows expand a variable in it. The
#: installer refuses such a folder; this is the second line of defence.
UNSAFE_IN_PATH = (";", "%")


def _check_folder(folder: str) -> None:
    if any(character in folder for character in UNSAFE_IN_PATH):
        raise ValueError(f"a folder with ; or % cannot be a PATH entry: {folder!r}")


def _same_folder(entry: str, folder: str, expand) -> bool:
    def norm(value: str) -> str:
        return expand(value.strip().strip('"')).rstrip("\\/").casefold()

    return bool(entry.strip()) and norm(entry) == norm(folder)


def path_with(value: str, folder: str, expand=os.path.expandvars) -> str | None:
    """The PATH ``value`` with ``folder`` as its last entry; None when it is already there.

    A PATH that ends with «;» (Windows' own user PATH does) keeps ending with it, so that
    ``path_without`` gives back exactly the value there was before.
    ValueError when ``folder`` has «;» or «%»: it would not be one entry.
    """
    _check_folder(folder)
    if any(_same_folder(entry, folder, expand) for entry in value.split(";")):
        return None
    if not value:
        return folder
    return value + folder + ";" if value.endswith(";") else value + ";" + folder


def path_without(value: str, folder: str, expand=os.path.expandvars) -> str | None:
    """The PATH ``value`` without ``folder``; None when it was not there.

    ValueError when ``folder`` has «;» or «%»: no single entry can be that folder.
    """
    _check_folder(folder)
    entries = value.split(";")
    kept = [entry for entry in entries if not _same_folder(entry, folder, expand)]
    return None if len(kept) == len(entries) else ";".join(kept)


def _announce_environment() -> None:
    """Tell open programs (Explorer first) that the environment changed: new terminals see it."""
    import ctypes
    from ctypes import wintypes

    result = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
        wintypes.HWND(0xFFFF), 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result))


def update_user_path(folder: str, add: bool, key: str = ENVIRONMENT_KEY, announce: bool = True) -> int:
    """Add ``folder`` to the user's PATH in ``HKCU\\key``, or remove it; 0 when done.

    4 when ``folder`` has «;» or «%»: the PATH is not even read.
    """
    try:
        _check_folder(folder)
    except ValueError:
        return 4
    import winreg

    def expand(value: str) -> str:
        return winreg.ExpandEnvironmentStrings(value)

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as handle:
        try:
            value, kind = winreg.QueryValueEx(handle, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or not isinstance(value, str):
            return 3  # something Kira does not know how to change: left alone
        changed = path_with(value, folder, expand) if add else path_without(value, folder, expand)
        if changed is None:
            return 0
        if changed:
            winreg.SetValueEx(handle, "Path", 0, kind, changed)
        else:
            winreg.DeleteValue(handle, "Path")
    if announce:
        try:
            _announce_environment()
        except (AttributeError, OSError):
            pass
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 2
    # pythonw.exe has no console: Kira's command line output goes nowhere.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    command, source, options = argv[0], argv[1], argv[2:]
    if command in {"path-add", "path-remove"} and len(options) <= 1:
        try:
            return update_user_path(source, command == "path-add", options[0] if options else ENVIRONMENT_KEY)
        except OSError:
            return 1
    if command == "stop-service" and not options:
        try:
            return stop_service(source)
        except Exception:  # noqa: BLE001
            # The installer then checks itself whether Kira's files are still in use.
            return 1
    if command == "configure":
        return configure(source, options)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
