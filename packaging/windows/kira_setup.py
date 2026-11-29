"""Steps the Windows installer and uninstaller run with Kira's own Python.

Run as ``pythonw.exe -I kira_setup.py <command> <app src folder> [options]``. It
uses only the standard library and the Kira source it is given: no shell, no
network. The exit code is the result the installer checks.

- ``stop-service <src>``: stop an idle Kira service of that installation, of any
  version, before its files are replaced or removed.
- ``configure <src> [--telemetry on|off]``: record the choice made on the privacy
  page in Kira's settings (``anonymous_telemetry``) and prepare the English
  interface catalog. Without ``--telemetry`` the setting is left as it is.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _use(source: str) -> None:
    folder = str(Path(source).resolve())
    if folder not in sys.path:
        sys.path.insert(0, folder)


def stop_service(source: str) -> int:
    _use(source)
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


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 2
    # pythonw.exe has no console: Kira's command line output goes nowhere.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    command, source, options = argv[0], argv[1], argv[2:]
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
