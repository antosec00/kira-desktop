"""What Kira Terminal alone says about the features of Kira Desktop's window.

Kira Terminal alone is installed without the window's libraries (Qt) and without the
browser's (playwright): the window, the icon next to the clock, the start with the
computer, Kira Spotlight, Kira's browser and Computer, Studio, the Canvas and the picture
editor exist only in Kira Desktop. Asking for one gets one clear sentence, never an
error trace. Nothing here imports Qt.
"""

from __future__ import annotations

from kira.ui.text import tr


def switch_hint() -> str:
    """How to get the window's features: the other edition, with the same profile."""
    return tr("Per averla installa Kira Desktop, che comprende anche Kira Terminal: profilo, chat e accessi "
              "restano.")


def feature_label(feature: str) -> str:
    return {
        "window": tr("La finestra di Kira"),
        "spotlight": tr("Kira Spotlight"),
        "background": tr("Kira vicino all’orologio"),
        "browser": tr("Il browser di Kira"),
        "computer": tr("Computer"),
        "studio": tr("Studio"),
        "canvas": tr("Il Canvas"),
        "image_editor": tr("La modifica delle immagini"),
        "browser_install": tr("Il motore del browser di Kira"),
    }.get(feature, tr("Questa funzione"))


def desktop_only_text(feature: str = "", *, label: str = "") -> str:
    """«<feature> c'è solo in Kira Desktop», with how to get it; ``label`` names it as it is (a command)."""
    return tr("{feature} c’è solo in Kira Desktop: questa è Kira Terminal da sola, senza finestra. {hint}",
              feature=label or feature_label(feature), hint=switch_hint())


def service_refusal_text() -> str:
    """A request the service refused because it needs the window (kira.domain.edition.DESKTOP_ONLY_CODE)."""
    return tr("C’è solo in Kira Desktop: questa è Kira Terminal da sola, senza finestra né browser. {hint}",
              hint=switch_hint())
