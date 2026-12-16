"""Where the person reads a turn: the Kira Desktop window or Kira Terminal.

Kira Terminal says so when it starts a turn or queues one. The window, and the turns
Kira starts on its own, say nothing and count as the window's.
"""

from __future__ import annotations

from kira.domain.contracts import Json, KiraError

SURFACE_WINDOW = "window"
SURFACE_TERMINAL = "terminal"
SURFACES = frozenset({SURFACE_WINDOW, SURFACE_TERMINAL})

#: Added to the instructions of a turn started in Kira Terminal, which has no Canvas.
TERMINAL_INSTRUCTIONS = (
    "\nKira Terminal: the person is using Kira Terminal, Kira's text interface in a terminal, "
    "not the Kira Desktop window. Your reply is shown as formatted text in the terminal. There is "
    "no Canvas and no live preview here, so never say that something is shown next to the chat. "
    "Put short content directly in your reply. Create or change project files only when the "
    "current permission allows it; otherwise say which permission is needed: the person changes "
    "it with the /permessi command (/permissions in English). Pictures are not shown inline: when "
    "one is produced, Kira Terminal says where it is saved and how to open it."
)

#: Added after it in Kira Terminal alone, which has no window at all.
TERMINAL_EDITION_INSTRUCTIONS = (
    " This is Kira Terminal alone, installed without Kira Desktop: Kira's browser, Computer, Studio "
    "and the picture editor are not part of it (they exist only in Kira Desktop), so never offer them."
)


def surface(params: Json) -> str:
    """The surface a request names: the window when it names none."""
    value = params.get("surface", SURFACE_WINDOW)
    if not isinstance(value, str) or value not in SURFACES:
        raise KiraError("INVALID_ARGUMENT", "Unknown surface")
    return value
