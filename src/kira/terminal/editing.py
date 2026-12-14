"""The composer as an ordinary text field, and the clean start.

The mouse: a click moves the cursor, dragging selects, a double click selects a word. Kira
asks the terminal only for clicks and drags (``?1002``), never for every movement
(``?1003``). The wheel and a click on the conversation leave the mouse to the terminal
(its history scrolls and its own selection works); the next key takes it back.

The clipboard: OSC 52, which Windows Terminal understands, and on a Linux desktop
``wl-copy``, ``xclip`` or ``xsel`` when they are there. «Copied» is said only when it is
known to have worked.

The clean start: what was on the screen goes up into the terminal's history (nothing is
erased), and Kira starts from the first row.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import time
from typing import Any

from prompt_toolkit.layout.controls import BufferControl
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType, MouseModifier
from prompt_toolkit.output import Output
from prompt_toolkit.output.vt100 import Vt100_Output

#: Clicks and drags (1000, 1002), in the SGR encoding (1006; 1015 for urxvt), as prompt_toolkit
#: does but without 1003 (every movement of the mouse, even without a button).
MOUSE_ON = "\x1b[?1000h\x1b[?1002h\x1b[?1015h\x1b[?1006h"
MOUSE_OFF = "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1015l\x1b[?1006l"
#: The bits of a mouse report's button code.
WHEEL, MOTION = 64, 32
SHIFT, ALT, CONTROL = 4, 8, 16
#: Two clicks this close make a double click: the systems' default (prompt_toolkit waits only 0.3 s).
DOUBLE_CLICK_SECONDS = 0.5
#: How long the desktop's clipboard tools have, all of them together.
CLIPBOARD_SECONDS = 3.0


class FieldControl(BufferControl):
    """A selection made with the mouse behaves like one made with Shift: typing replaces it.

    A double click is two clicks on the same spot within :data:`DOUBLE_CLICK_SECONDS`.
    """

    _last_up: tuple[float, int, int] = (0.0, -1, -1)

    def mouse_handler(self, mouse_event: MouseEvent) -> Any:
        if mouse_event.event_type is MouseEventType.MOUSE_UP:
            now, (x, y) = time.time(), mouse_event.position
            then, last_x, last_y = self._last_up
            self._last_up = (now, x, y)
            double = now - then < DOUBLE_CLICK_SECONDS and y == last_y and abs(x - last_x) <= 1
            # prompt_toolkit's own rule (two releases within 0.3 s) decides on this time stamp.
            self._last_click_timestamp = now if double else None
        result = super().mouse_handler(mouse_event)
        state = self.buffer.selection_state
        if state is not None and not state.shift_mode:
            state.enter_shift_mode()
        return result


def drag_only_mouse(output: Output | None) -> bool:
    """Make ``output`` ask for clicks and drags only; False where the mouse is not Kira's to use.

    Only terminals spoken to with escape sequences (Linux, macOS, Windows 10 and later):
    the old Windows API would also turn the console's Quick Edit off and not give it back.
    """
    target = getattr(output, "vt100_output", output)
    if not isinstance(target, Vt100_Output):
        return False

    def enable() -> None:
        target.write_raw(MOUSE_ON)

    def disable() -> None:
        target.write_raw(MOUSE_OFF)

    target.enable_mouse_support = enable  # type: ignore[method-assign]
    target.disable_mouse_support = disable  # type: ignore[method-assign]
    return True


def mouse_report(data: str) -> tuple[int, int, int, bool] | None:
    """(button code, column, row, pressed) of a terminal's mouse report, columns and rows from 1.

    SGR (``ESC [ < b ; x ; y M``, ``m`` when released), urxvt (``ESC [ b ; x ; y M``) and the
    classic one (``ESC [ M`` and three characters). ``pressed`` is False for a release.
    """
    try:
        if data[2:3] == "M":
            code, column, row = (ord(char) - (0xDC00 if ord(char) >= 0xDC00 else 0) - 32 for char in data[3:6])
            return code, column, row, code & 3 != 3 or bool(code & (WHEEL | MOTION))
        body = data[2:]
        if body.startswith("<"):
            code, column, row = (int(part) for part in body[1:-1].split(";"))
            return code, column, row, body.endswith("M")
        code, column, row = (int(part) for part in body[:-1].split(";"))
        code -= 32
        return code, column, row, code & 3 != 3 or bool(code & (WHEEL | MOTION))
    except (ValueError, TypeError):
        return None


def mouse_event(code: int, column: int, row: int, pressed: bool) -> MouseEvent:
    """The event prompt_toolkit's controls take, at (column, row) of the layout."""
    from prompt_toolkit.data_structures import Point

    buttons = {0: MouseButton.LEFT, 1: MouseButton.MIDDLE, 2: MouseButton.RIGHT, 3: MouseButton.NONE}
    button = buttons[code & 3]
    if code & MOTION:
        kind = MouseEventType.MOUSE_MOVE
    elif pressed and button is not MouseButton.NONE:
        kind = MouseEventType.MOUSE_DOWN
    else:
        kind = MouseEventType.MOUSE_UP
    modifiers = frozenset(modifier for bit, modifier in ((SHIFT, MouseModifier.SHIFT), (ALT, MouseModifier.ALT),
                                                         (CONTROL, MouseModifier.CONTROL)) if code & bit)
    return MouseEvent(position=Point(x=column, y=row), event_type=kind, button=button, modifiers=modifiers)


# -- the clipboard -----------------------------------------------------------------------------------
def osc52(text: str) -> str:
    """The sequence that puts ``text`` on the clipboard of a terminal that allows it."""
    return "\x1b]52;c;" + base64.b64encode(text.encode("utf-8")).decode("ascii") + "\x07"


def osc52_known() -> bool:
    """Terminals known to take OSC 52 without asking: Windows Terminal (also from WSL)."""
    return bool(os.environ.get("WT_SESSION"))


def _installed(name: str) -> str | None:
    """Where the tool ``name`` is, only as a full path: an empty entry in PATH (or ``.``) would
    find a file of the current folder, which may be a project's and not the system's."""
    found = shutil.which(name)
    return found if found and os.path.isabs(found) else None


def clipboard_tools() -> list[list[str]]:
    """The commands that copy on this Linux desktop (Wayland first), only those installed."""
    if not sys.platform.startswith("linux"):
        return []
    found: list[list[str]] = []
    wayland = _installed("wl-copy") if os.environ.get("WAYLAND_DISPLAY") else None
    if wayland:
        found.append([wayland])
    if os.environ.get("DISPLAY"):
        xclip, xsel = _installed("xclip"), _installed("xsel")
        if xclip:
            found.append([xclip, "-selection", "clipboard"])
        if xsel:
            found.append([xsel, "--clipboard", "--input"])
    return found


def system_copy(text: str) -> bool:
    """Copy with the desktop's own tool; True when one of them says it worked.

    The tools stay in the background to serve the clipboard: their output goes nowhere, so
    nothing waits for them once they have read the text. All of them together have
    :data:`CLIPBOARD_SECONDS`: a tool that hangs does not hold up the answer for longer.
    """
    deadline = time.monotonic() + CLIPBOARD_SECONDS
    for command in clipboard_tools():
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            result = subprocess.run(command, input=text.encode("utf-8"), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=left, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            return True
    return False


# -- the clean start ---------------------------------------------------------------------------------
def clean_start(output: Output, *, erase_lines: int = 0) -> bool:
    """What was on the screen goes up into the history, then the cursor goes to the first row.

    As many new lines as the terminal is high push every line on screen into the history
    (nothing is erased); ``erase_lines`` first takes away the lines just printed above the
    cursor («Mi collego a Kira…»), which have done their job. False when ``output`` cannot.
    """
    target = getattr(output, "vt100_output", output)
    if not isinstance(target, Vt100_Output):
        return False
    try:
        rows = max(1, int(output.get_size().rows))
    except Exception:  # noqa: BLE001 - no size: nothing to clean
        return False
    output.write_raw((f"\x1b[{erase_lines}A\r\x1b[J" if erase_lines > 0 else "") + "\n" * rows + "\x1b[H")
    output.flush()
    return True
