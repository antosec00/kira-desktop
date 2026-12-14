"""The terminal speaks the app's language: the preference the window saves (Italian by default)."""

from __future__ import annotations

from kira.domain.paths import Paths
from kira.ui import text
from kira.ui.preferences import read_preferences


def apply_language(paths: Paths | None = None) -> str:
    try:
        preferences = read_preferences((paths or Paths.from_env()).config)
    except (OSError, ValueError):
        preferences = {}
    return text.use_language(str(preferences.get("language") or "it"))
