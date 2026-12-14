"""Application text without Qt: the same catalogs as the window, for Kira Terminal.

The window translates through ``kira.ui.i18n`` (Qt translators). A process that never
loads Qt, such as Kira Terminal, uses the same JSON catalogs here: the Italian source
text, or the language chosen with :func:`use_language`. While the window's translation
module is loaded, everything is delegated to it, so the window is unchanged.
"""

from __future__ import annotations

import math
import sys
import warnings
from typing import Any

from kira.ui.language_catalog import CatalogError, load_catalog, supported_language

_language = "it"
_catalogs: dict[str, dict[str, str]] = {}


def _qt_i18n() -> Any:
    """The window's translation module, once something loaded it; never imported from here."""
    return sys.modules.get("kira.ui.i18n")


def use_language(code: str) -> str:
    """Translate into ``code`` from now on (the app's language preference); returns the one in use."""
    global _language
    _language = code if supported_language(code) else "it"
    return _language


def current_language() -> str:
    i18n = _qt_i18n()
    return str(i18n.current_language()) if i18n is not None else _language


def _catalog(code: str) -> dict[str, str]:
    if code not in _catalogs:
        try:
            _catalogs[code] = load_catalog(code)
        except CatalogError as error:
            warnings.warn(str(error), RuntimeWarning, stacklevel=3)
            _catalogs[code] = {}
    return _catalogs[code]


def tr(source: str, /, **values: Any) -> str:
    """Translate an application template, then substitute the literal values."""
    i18n = _qt_i18n()
    if i18n is not None:
        return str(i18n.tr(source, **values))
    translated = _catalog(_language).get(source, source)
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError, AttributeError):
        # Like the window: a malformed catalog entry falls back to the source template.
        try:
            return source.format(**values)
        except (KeyError, IndexError, ValueError, AttributeError):
            return source


def count(value: Any) -> str:
    """A whole number as the interface writes it: "1.234" in Italian, "1,234" in English."""
    metrics = sys.modules.get("kira.ui.metrics")
    if metrics is not None:
        return str(metrics.count(value))
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or value < 0 or int(value) != value):
        return tr("Non disponibile")
    grouped = f"{int(value):,}"
    return grouped.replace(",", ".") if current_language() == "it" else grouped
