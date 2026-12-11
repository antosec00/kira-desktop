"""Rules of Kira's picture editor shared by the interface, the service and Kira Cloud.

The catalog decides which tools a model may use (``capabilities.image_edit_tools``); these
rules only read it, and fill in for an older catalog that does not list them.
"""

from __future__ import annotations

#: The editor's tools, in the editor's order.
TOOLS = ("describe", "style", "select", "erase", "format")
#: Tools that change only a zone the user selects with the brush.
MASK_TOOLS = frozenset({"select", "erase"})
#: Tools whose answer Kira recomposes with the source's own pixels.
RECOMPOSED_TOOLS = frozenset({"select", "erase", "format"})
#: Reference pictures each tool sends at least: the source, plus its highlighted copy for
#: select and erase. Format sends only the enlarged canvas, which already holds the source.
MIN_REFERENCES = {"describe": 1, "style": 1, "select": 2, "erase": 2, "format": 1}
#: Without a catalog list, only the tools that send the source with a text are on.
FALLBACK_TOOLS = frozenset({"describe", "style"})
#: The aspect ratios Kira Cloud accepts for a picture.
ASPECT_RATIOS = ("1:1", "1:2", "2:1", "1:3", "3:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
                 "9:16", "16:9", "9:21", "21:9")
#: Pictures one message may carry, whatever the model accepts.
MAX_IMAGES = 4
#: Reference pictures a request may carry when the catalog does not say (the chat's rule).
DEFAULT_REFERENCE_LIMIT = 4


def reference_limit(value: object, *, listed: bool) -> int:
    """How many reference pictures the catalog allows; an unstated limit counts as the chat's."""
    if type(value) is int:
        return max(0, value)
    return DEFAULT_REFERENCE_LIMIT if listed else 0


def available_tools(listed: object, *, vision: bool, limit: object) -> list[str]:
    """The tools a model may use, in the editor's order.

    ``listed`` is the catalog's ``image_edit_tools``: used as it is, even when empty. When the
    catalog does not list them (an older gateway), describe and style are on for models that
    accept at least one reference picture. A tool never needs more pictures than allowed.
    """
    known = isinstance(listed, (list, tuple))
    allowed = reference_limit(limit, listed=known)
    if not vision or allowed < 1:
        return []
    wanted = {tool for tool in listed if isinstance(tool, str)} if isinstance(listed, (list, tuple)) \
        else FALLBACK_TOOLS
    return [tool for tool in TOOLS if tool in wanted and MIN_REFERENCES[tool] <= allowed]


def _amount(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value < 0:
        return None
    return float(value)


def price_estimate(per_image: object, per_reference: object, references: int) -> float | None:
    """The catalog's indicative price of one edit: the picture plus each reference sent.

    ``per_reference`` may be unknown (None): then the picture alone. No price, no estimate.
    """
    picture = _amount(per_image)
    if picture is None or picture <= 0:
        return None
    extra = _amount(per_reference)
    return picture + (extra * max(0, references) if extra is not None else 0.0)


def ratio_value(ratio: str) -> float:
    """Width over height of a ratio such as ``16:9``."""
    width, _, height = ratio.partition(":")
    return int(width) / int(height)
