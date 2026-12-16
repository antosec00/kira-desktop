"""Kira Terminal's look, «Vivace»: Kira's colors, their gradients and what moves while Kira works.

Everything here is pure: a moment ``t`` in, colored characters out, as Rich text for the
conversation or as prompt_toolkit fragments for the status line. The terminal decides
whether anything moves (``KIRA_TERMINAL_ANIMATIONS``, ``/animazioni``, the window's
«Riduci le animazioni»): without motion every function is called with the same ``t``.

Colors are written as 24-bit values; Rich and prompt_toolkit bring them down to what
the terminal shows (256 or 16 colors), see :func:`color_depth`. On a light background
the bright tones are darkened so that they stay readable.
"""

from __future__ import annotations

import math
import os
import sys

from rich.text import Text

RGB = tuple[float, float, float]

#: Kira's orange (#c47a3c), the same as the window's accent.
ACCENT: RGB = (196, 122, 60)
AMBER: RGB = (236, 172, 98)
PINK: RGB = (232, 112, 146)
VIOLET: RGB = (152, 116, 236)
CREAM: RGB = (255, 232, 200)
DARK: RGB = (40, 40, 40)
WHITE: RGB = (245, 245, 245)
#: The gradient that flows through the title and the status line.
FLOW = (ACCENT, AMBER, PINK, VIOLET, PINK, AMBER, ACCENT)
BARS = "▁▂▃▄▅▆▇█"
SPARKS = "✦✧⋆✧✦"
#: The same signs with characters that Consolas, the old Windows console's font, really has
#: (read from its table of characters): conhost shows a box for any other one.
CONSOLE_BARS = "░▒▓█"
CONSOLE_SPARKS = "*+·+*"
SIGNS = {"prompt": "❯", "done": "✓", "failed": "✗", "diamond": "◆", "gap": "⋯", "rail": "▏"}
CONSOLE_SIGNS = {"prompt": "›", "done": "√", "failed": "×", "diamond": "♦", "gap": "…", "rail": "│"}
#: Redraws per second while something moves; prompt_toolkit never draws more than 14.
FRAMES_PER_SECOND = 12
#: How long the sparks at the end of a turn take to fade.
SPARKS_SECONDS = 0.9



def no_color() -> bool:
    """https://no-color.org: any non-empty NO_COLOR turns colors off."""
    return bool(os.environ.get("NO_COLOR"))


def light_background() -> bool:
    """COLORFGBG ("15;0" dark, "0;15" light), set by many terminals; dark when unknown."""
    value = os.environ.get("COLORFGBG", "")
    try:
        background = int(value.rsplit(";", 1)[-1])
    except ValueError:
        return False
    return background in {7, 15} or 9 <= background <= 14


_LIGHT = light_background()


def hexc(rgb: RGB) -> str:
    """A color as #rrggbb; on a light background bright tones are darkened."""
    if _LIGHT:
        rgb = mix(rgb, (0, 0, 0), 0.32)
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(value))) for value in rgb)


def mix(a: RGB, b: RGB, k: float) -> RGB:
    return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k)


def smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def along(colors: tuple[RGB, ...], x: float) -> RGB:
    """The color at ``x`` (0…1, repeating) of a gradient through ``colors``."""
    x %= 1.0
    position = x * (len(colors) - 1)
    index = min(int(position), len(colors) - 2)
    return mix(colors[index], colors[index + 1], position - index)


FRAME = hexc(mix(ACCENT, DARK, 0.45))
MUTED = "grey50"


# -- the signs this console can show ------------------------------------------------------------
def old_console() -> bool:
    """Windows outside Windows Terminal: conhost, whose fonts lack many signs and borrow none."""
    return sys.platform == "win32" and not os.environ.get("WT_SESSION")


def sign(name: str) -> str:
    """One of Kira's signs (prompt, done, failed, diamond, gap, rail) as this console shows it."""
    return (CONSOLE_SIGNS if old_console() else SIGNS)[name]


def bars() -> str:
    return CONSOLE_BARS if old_console() else BARS


# -- colors per character -----------------------------------------------------------------------
def flat() -> bool:
    """With 16 colors a gradient would become noise: one color instead."""
    return color_depth() == "16"


def ramp(count: int, a: RGB, b: RGB) -> list[str]:
    """``count`` colors from ``a`` to ``b``."""
    if flat():
        return [hexc(a)] * count
    last = max(1, count - 1)
    return [hexc(mix(a, b, index / last)) for index in range(count)]


def flowing(count: int, t: float, *, speed: float = 0.22) -> list[str]:
    """Colors of the gradient that flows along ``count`` characters at the moment ``t``."""
    if flat():
        return [hexc(ACCENT)] * count
    span = max(1, count) * 1.6
    return [hexc(along(FLOW, index / span - t * speed)) for index in range(count)]


def wave(t: float, count: int = 10) -> list[tuple[str, str]]:
    """The bars of the status line at the moment ``t``: (bar, color)."""
    out = []
    single = flat()
    levels = bars()
    for index in range(count):
        height = (math.sin(t * 7 - index * 0.65) + 1) / 2
        color = hexc(ACCENT) if single else hexc(along(FLOW, index / 12 - t * 0.15))
        out.append((levels[min(len(levels) - 1, int(height * len(levels)))], color))
    return out


def light_bar(t: float, width: int = 14) -> list[str]:
    """A short line with a light running along it (the tool at work)."""
    position = (t * 18) % (width + 6) - 3
    if flat():
        return [hexc(ACCENT) if abs(index - position) < 1.5 else "#808080" for index in range(width)]
    return [hexc(mix((60, 60, 60), along(FLOW, index / width), smooth(1 - abs(index - position) / 3)))
            for index in range(width)]


def pulse(t: float, a: RGB = AMBER, b: RGB = CREAM, speed: float = 3.0) -> str:
    """A slow heartbeat between two colors."""
    if flat():
        return hexc(a)
    return hexc(mix(a, b, (0.5 + 0.5 * math.sin(t * speed)) * 0.6))


def sparks(k: float, count: int = 15) -> list[tuple[str, str]]:
    """The sparks at the end of a turn, ``k`` from 0 (bright) to 1 (gone)."""
    signs = CONSOLE_SPARKS if old_console() else SPARKS
    chars = (signs * (count // len(signs) + 1))[:count]
    if flat():
        return [(char, hexc(ACCENT) if k < 0.6 else "#808080") for char in chars]
    return [(char, hexc(mix(along(FLOW, index / count + k), DARK, smooth(k)))) for index, char in enumerate(chars)]


# -- the same colors as Rich text or prompt_toolkit fragments --------------------------------
def text(value: str, colors: list[str], *, bold: bool = False, extra: str = "") -> Text:
    out = Text()
    prefix = ("bold " if bold else "") + (extra + " " if extra else "")
    for char, color in zip(value, colors, strict=False):
        out.append(char, style=prefix + color)
    return out


def fragments(value: str, colors: list[str], *, bold: bool = False) -> list[tuple[str, str]]:
    prefix = "bold " if bold else ""
    return [(prefix + color, char) for char, color in zip(value, colors, strict=False)]


def gradient(value: str, a: RGB, b: RGB, *, bold: bool = True) -> Text:
    return text(value, ramp(len(value), a, b), bold=bold)


# -- what the terminal can show ---------------------------------------------------------------------
def sequences_allowed(stream: object = None) -> bool:
    """Titles, progress and sounds only on a real terminal that is not «dumb»."""
    stream = stream if stream is not None else sys.stdout
    try:
        tty = bool(getattr(stream, "isatty")())
    except (AttributeError, ValueError):
        tty = False
    return tty and os.environ.get("TERM", "") != "dumb"


def color_depth() -> str:
    """'none', '16', '256' or 'truecolor': what Rich and prompt_toolkit should write.

    ``NO_COLOR``, ``TERM=dumb`` and a Windows console that refused the color codes
    (:mod:`kira.console`) give none. Windows and a terminal that says so in
    ``COLORTERM`` (or Windows Terminal) get 24-bit colors; a ``…-256color`` terminal 256;
    any other terminal (``xterm``, the Linux console) the 16 basic colors.
    """
    if no_color() or os.environ.get("TERM", "") == "dumb":
        return "none"
    from kira.console import virtual_terminal_refused

    if virtual_terminal_refused():  # a Windows console that would show the codes as text
        return "none"
    if os.environ.get("COLORTERM", "").casefold() in {"truecolor", "24bit"} or os.environ.get("WT_SESSION"):
        return "truecolor"
    if sys.platform == "win32":
        return "truecolor"
    term = os.environ.get("TERM", "")
    if "256color" in term or "truecolor" in term or "direct" in term:
        return "256"
    return "16"
