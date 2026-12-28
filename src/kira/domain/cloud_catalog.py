"""Public Kira Cloud links and catalog state shared by Desktop and Terminal."""

from __future__ import annotations

from kira.domain.contracts import Json


def status_url(language: str) -> str:
    """Return a localized public URL without account data."""
    return "https://status.kiradesktop.com/en/" if language == "en" else "https://status.kiradesktop.com/"


def selection_missing(model: str, rows: list[Json], *, stale: bool) -> bool:
    """A missing selection is meaningful only in a usable, up-to-date list."""
    if stale or not model or not rows:
        return False
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key.strip() == model:
            return False
    return True
