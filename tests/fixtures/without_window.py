"""Run Kira as Kira Terminal alone: PySide6, shiboken6 and playwright cannot be imported.

usage: without_window.py service | kira [arguments…]

``service`` runs the real Kira service (real providers: point one at a scripted server,
such as fake_openai_endpoint.py); ``kira`` runs the ``kira`` command with its arguments.
On exit the process writes to standard error, after ``KIRA-WINDOW-MODULES:``, the JSON
list of the window's modules that were loaded (it must stay empty).
"""

from __future__ import annotations

import atexit
import json
import sys

BLOCKED = ("PySide6", "shiboken6", "playwright")


class NotInstalled:
    """Like a computer where the window's libraries were never installed."""

    @staticmethod
    def find_spec(name, path=None, target=None):  # noqa: ANN001, ANN205 - importlib protocol
        if name.split(".")[0] in BLOCKED:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


def _report() -> None:
    loaded = sorted(name for name in sys.modules if name.split(".")[0] in BLOCKED
                    or name in {"kira.ui.app", "kira.ui.controller", "kira.ui.i18n", "kira.service.image_edit_paint"})
    print("KIRA-WINDOW-MODULES:" + json.dumps(loaded), file=sys.stderr, flush=True)


def main() -> int:
    sys.meta_path.insert(0, NotInstalled())
    atexit.register(_report)
    role, arguments = sys.argv[1], sys.argv[2:]
    if role == "service":
        from kira.service.server import main as service_main

        service_main()
        return 0
    from kira.cli import terminal_main

    return terminal_main(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
