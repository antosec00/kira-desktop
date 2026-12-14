"""Kira Terminal's own settings: the sound at the end of a long job, the animations, the mouse.

They live in ``terminal.json`` next to the window's preferences (the profile's config
folder) and change with ``/suono``, ``/animazioni`` and ``/mouse``. The window's files are only read:
its «Riduci le animazioni» also stills Kira Terminal.

``KIRA_TERMINAL_ANIMATIONS=0`` turns the animations off for one start, whatever is saved.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from kira.ui.preferences import read_preferences

FILE = "terminal.json"
ENV_ANIMATIONS = "KIRA_TERMINAL_ANIMATIONS"
#: A job longer than this ends with a sound (when the sound is on).
ALERT_SECONDS = 30.0
DEFAULTS: dict[str, bool] = {"alert": True, "animations": True, "mouse": True}
OFF_WORDS = frozenset({"0", "no", "off", "false", "spento", "spente"})
ON_WORDS = frozenset({"1", "si", "sì", "yes", "on", "true", "acceso", "accese"})


class TerminalSettings:
    def __init__(self, folder: Path | None):
        self.folder = folder
        self.values: dict[str, bool] = dict(DEFAULTS)
        self.window: dict[str, Any] = {}
        if folder is None:
            return
        with contextlib.suppress(OSError, ValueError):
            saved = json.loads((folder / FILE).read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                self.values.update({key: value for key, value in saved.items()
                                    if key in DEFAULTS and type(value) is bool})
        with contextlib.suppress(OSError, ValueError):
            self.window = read_preferences(folder)

    @property
    def alert(self) -> bool:
        return self.values["alert"]

    @property
    def mouse(self) -> bool:
        """Clicks and drags in the composer are Kira's; off, the mouse is always the terminal's."""
        return self.values["mouse"]

    def window_stills(self) -> bool:
        """The window's «Riduci le animazioni» (Appearance: motion off, or the older switch)."""
        appearance = self.window.get("appearance")
        motion = appearance.get("motion") if isinstance(appearance, dict) else None
        return motion == "off" or (motion in {None, "legacy"} and self.window.get("reduce_motion") is True)

    def env_stills(self) -> bool:
        return os.environ.get(ENV_ANIMATIONS, "").strip().casefold() in OFF_WORDS

    @property
    def animations(self) -> bool:
        return self.values["animations"] and not self.env_stills() and not self.window_stills()

    def set(self, key: str, value: bool) -> bool:
        """Save a setting; False when the file cannot be written (the value holds until Kira closes).

        The file is read again first and only ``key`` changes: another Kira Terminal open at the
        same time keeps what it saved.
        """
        self.values[key] = value
        if self.folder is None:
            return False
        path = self.folder / FILE
        saved: dict[str, Any] = {}
        with contextlib.suppress(OSError, ValueError):
            current = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(current, dict):
                saved = {name: item for name, item in current.items() if name in DEFAULTS and type(item) is bool}
        saved[key] = value
        temporary: str | None = None
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            handle, temporary = tempfile.mkstemp(prefix=".terminal-", suffix=".json", dir=self.folder)
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(saved, stream, indent=2)
            os.replace(temporary, path)
            temporary = None
        except OSError:
            return False
        finally:
            if temporary is not None:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
        return True


def switch(argument: str, current: bool) -> bool | None:
    """The new value for «/suono [sì|no]»: the opposite without an argument, None if not understood."""
    word = argument.strip().casefold()
    if not word:
        return not current
    if word in ON_WORDS:
        return True
    if word in OFF_WORDS:
        return False
    return None
