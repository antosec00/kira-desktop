"""Reasoning levels shared by the providers that publish them per model."""

from __future__ import annotations

# Effort levels, lowest to highest.
EFFORT_ORDER: tuple[str, ...] = ("minimal", "low", "medium", "high", "xhigh", "max")
OFF_VALUES = frozenset({"off", "none", "false", "disabled"})


def ordered_efforts(values: object) -> list[str]:
    """The known levels in ``values``, lowest first; anything else is dropped."""
    if not isinstance(values, list):
        return []
    names = {value.strip().lower() for value in values if isinstance(value, str)}
    return [level for level in EFFORT_ORDER if level in names]


def nearest_effort(level: str, supported: list[str]) -> str:
    """The accepted level closest to ``level``; on a tie the lower one.

    The same rule the Kira Cloud gateway applies: ``medium`` on low/high/max gives ``low``,
    ``xhigh`` on low/medium/high gives ``high``, ``minimal`` gives the lowest level.
    ``level`` is returned unchanged when it is accepted, unknown, or nothing is declared.
    """
    if not supported or level in supported or level not in EFFORT_ORDER:
        return level
    rank = EFFORT_ORDER.index(level)
    known = [item for item in supported if item in EFFORT_ORDER]
    if not known:
        return level
    return min(known, key=lambda item: (abs(EFFORT_ORDER.index(item) - rank), EFFORT_ORDER.index(item)))
