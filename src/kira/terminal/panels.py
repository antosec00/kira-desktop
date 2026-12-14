"""Full-screen panels: open only when needed, Esc goes back to the conversation.

A panel uses the terminal's alternate screen, so the conversation's history stays as it
was. Lists can be searched by typing; Enter chooses, Esc closes.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import (ConditionalContainer, Dimension, FormattedTextControl, HSplit, Layout,
                                   ScrollOffsets, Window)
from prompt_toolkit.layout.controls import BufferControl
from prompt_toolkit.filters import Condition
from prompt_toolkit.styles import Style

from kira.terminal import render as rd
from kira.ui.text import tr

STYLE = Style.from_dict({
    "title": f"bold {rd.ACCENT}",
    "hint": "#808080",
    "muted": "#808080",
    "section": f"bold {rd.ACCENT}",
    "selected": "reverse",
    "warning": rd.WARNING,
    "on": rd.SUCCESS,
    "off": "#808080",
    "input": "",
})


@dataclass
class Item:
    key: str
    label: str
    detail: str = ""
    description: str = ""
    section: str = ""
    style: str = ""
    selectable: bool = True
    data: Any = None
    words: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        # Names, titles and folders come from outside: drawn without their control sequences.
        self.label, self.detail, self.description, self.section = (
            rd.clean(self.label), rd.clean(self.detail), rd.clean(self.description), rd.clean(self.section))

    def matches(self, query: str) -> bool:
        haystack = " ".join((self.label, self.detail, self.description, self.section, self.words)).casefold()
        return all(word in haystack for word in query.casefold().split())


def _columns() -> int:
    from prompt_toolkit.application import get_app_or_none

    app = get_app_or_none()
    try:
        return int(app.output.get_size().columns) if app is not None else 80
    except Exception:  # noqa: BLE001 - a terminal without a size: the usual 80 columns
        return 80


def _style(no_color: bool) -> Style | None:
    return None if no_color else STYLE


async def choose(title: str, items: list[Item], *, info: str = "", hint: str = "", search: bool = True,
                 keys: dict[str, str] | None = None, selected: str = "") -> tuple[str, Item] | None:
    """A list to choose from. Returns ("choose", item), (action, item) for an extra key, or None.

    ``keys`` maps prompt_toolkit key names (for example ``"c-r"``) to action names.
    """
    query = Buffer(multiline=False)
    state = {"index": 0, "top": 0}

    def shown() -> list[Item]:
        text = query.text.strip()
        return [item for item in items if not text or item.matches(text)]

    def selectable(rows: list[Item]) -> list[int]:
        return [index for index, item in enumerate(rows) if item.selectable]

    rows0 = shown()
    picks = selectable(rows0)
    if selected:
        for index in picks:
            if rows0[index].key == selected:
                state["index"] = index
                break
    elif picks:
        state["index"] = picks[0]

    def move(step: int) -> None:
        rows = shown()
        picks = selectable(rows)
        if not picks:
            return
        current = state["index"] if state["index"] in picks else picks[0]
        position = picks.index(current) + step
        state["index"] = picks[max(0, min(len(picks) - 1, position))]

    def changed(_buffer: Buffer) -> None:
        picks = selectable(shown())
        state["index"] = picks[0] if picks else 0

    query.on_text_changed += changed

    def list_text() -> StyleAndTextTuples:
        rows = shown()
        out: StyleAndTextTuples = []
        width = _columns()
        if not rows:
            out.append(("class:muted", "  " + tr("Nessun risultato") + "\n"))
            return out
        last_section = None
        for index, item in enumerate(rows):
            if item.section and item.section != last_section:
                last_section = item.section
                out.append(("class:section", "  " + item.section + "\n"))
            mark = "›" if index == state["index"] and item.selectable else " "
            style = "class:selected" if index == state["index"] and item.selectable else (item.style or "")
            if index == state["index"] and item.selectable:
                out.append(("[SetCursorPosition]", ""))
            head = f" {mark} {item.label}"
            out.append((style, head))
            if item.detail:
                room = width - len(head) - 3
                detail = item.detail if len(item.detail) <= room else (
                    item.detail[:max(0, room - 1)] + "…" if room > 8 else "")
                if detail:
                    out.append(("class:muted" if style != "class:selected" else style, "  " + detail))
            out.append(("", "\n"))
            if item.description:
                for paragraph in item.description.splitlines():
                    for line in textwrap.wrap(paragraph, max(20, width - 6)) or [""]:
                        out.append(("class:muted", "     " + line + "\n"))
        return out

    bindings = KeyBindings()

    @bindings.add("escape", eager=True)
    @bindings.add("c-c")
    def _close(event: KeyPressEvent) -> None:
        event.app.exit(result=None)

    @bindings.add("up")
    @bindings.add("c-p")
    def _up(event: KeyPressEvent) -> None:
        move(-1)

    @bindings.add("down")
    @bindings.add("c-n")
    def _down(event: KeyPressEvent) -> None:
        move(1)

    @bindings.add("pageup")
    def _page_up(event: KeyPressEvent) -> None:
        move(-10)

    @bindings.add("pagedown")
    def _page_down(event: KeyPressEvent) -> None:
        move(10)

    @bindings.add("enter")
    def _enter(event: KeyPressEvent) -> None:
        rows = shown()
        if rows and 0 <= state["index"] < len(rows) and rows[state["index"]].selectable:
            event.app.exit(result=("choose", rows[state["index"]]))

    for key, action in (keys or {}).items():
        def _extra(event: KeyPressEvent, action: str = action) -> None:
            rows = shown()
            if rows and 0 <= state["index"] < len(rows) and rows[state["index"]].selectable:
                event.app.exit(result=(action, rows[state["index"]]))
        bindings.add(key)(_extra)

    header: list[Any] = [Window(FormattedTextControl([("class:title", " " + rd.clean(title))]), height=1)]
    if info:
        header.append(Window(FormattedTextControl(ANSI(info)), wrap_lines=True,
                             height=Dimension(max=12)))
    header.append(ConditionalContainer(
        HSplit([Window(height=1, char=" "),
                Window(BufferControl(query, input_processors=[]), height=1,
                       get_line_prefix=lambda *_: [("class:muted", " " + tr("Cerca:") + " ")])]),
        filter=Condition(lambda: search)))
    body = Window(FormattedTextControl(list_text, focusable=False, show_cursor=False),
                  scroll_offsets=ScrollOffsets(top=2, bottom=2), wrap_lines=False, always_hide_cursor=True)
    footer_hint = hint or tr("↑↓ scegli · Invio conferma · Esc torna alla conversazione")
    footer = Window(FormattedTextControl([("class:hint", " " + footer_hint)]), height=1)
    layout = Layout(HSplit([*header, Window(height=1, char=" "), body, footer]), focused_element=query)
    app: Application[Any] = Application(layout=layout, key_bindings=bindings, full_screen=True,
                                        style=_style(rd.no_color()), mouse_support=False)
    app.ttimeoutlen = 0.05
    if not search:
        # Letters choose nothing in a list without search: they stay unused.
        query.read_only = Condition(lambda: True)
    return await app.run_async()


async def show(title: str, text: str, *, hint: str = "", actions: dict[str, str] | None = None) -> str | None:
    """A page to read (quota, help); returns the action of an extra key, else None."""
    bindings = KeyBindings()
    state = {"line": 0}
    lines = text.rstrip("\n").split("\n")

    @bindings.add("escape", eager=True)
    @bindings.add("q")
    @bindings.add("enter")
    @bindings.add("c-c")
    def _close(event: KeyPressEvent) -> None:
        event.app.exit(result=None)

    @bindings.add("down")
    def _down(event: KeyPressEvent) -> None:
        state["line"] = min(max(0, len(lines) - 1), state["line"] + 1)

    @bindings.add("up")
    def _up(event: KeyPressEvent) -> None:
        state["line"] = max(0, state["line"] - 1)

    @bindings.add("pagedown")
    @bindings.add("space")
    def _page(event: KeyPressEvent) -> None:
        state["line"] = min(max(0, len(lines) - 1), state["line"] + 10)

    @bindings.add("pageup")
    def _page_up(event: KeyPressEvent) -> None:
        state["line"] = max(0, state["line"] - 10)

    for key, action in (actions or {}).items():
        def _act(event: KeyPressEvent, action: str = action) -> None:
            event.app.exit(result=action)
        bindings.add(key)(_act)

    def body() -> Any:
        return ANSI("\n".join(lines[state["line"]:]))

    layout = Layout(HSplit([
        Window(FormattedTextControl([("class:title", " " + title)]), height=1),
        Window(height=1, char=" "),
        Window(FormattedTextControl(body, show_cursor=False), wrap_lines=True),
        Window(FormattedTextControl([("class:hint", " " + (hint or tr("Esc torna alla conversazione")))]),
               height=1),
    ]))
    app: Application[Any] = Application(layout=layout, key_bindings=bindings, full_screen=True,
                                        style=_style(rd.no_color()), mouse_support=False)
    app.ttimeoutlen = 0.05
    return await app.run_async()


async def ask(title: str, question: str, *, secret: bool = False, default: str = "",
              info: str = "") -> str | None:
    """One line of text (a name, an address, a key hidden while it is typed); None on Esc."""
    buffer = Buffer(multiline=False)
    buffer.text = default
    buffer.cursor_position = len(default)
    bindings = KeyBindings()

    @bindings.add("escape", eager=True)
    @bindings.add("c-c")
    def _close(event: KeyPressEvent) -> None:
        event.app.exit(result=None)

    @bindings.add("enter")
    def _done(event: KeyPressEvent) -> None:
        event.app.exit(result=buffer.text)

    from prompt_toolkit.layout.processors import PasswordProcessor

    parts: list[Any] = [Window(FormattedTextControl([("class:title", " " + rd.clean(title))]), height=1),
                        Window(height=1, char=" ")]
    if info:
        parts.append(Window(FormattedTextControl(ANSI(info)), wrap_lines=True, height=Dimension(max=14)))
        parts.append(Window(height=1, char=" "))
    parts.append(Window(FormattedTextControl([("", " " + question)]), height=1, wrap_lines=True))
    parts.append(Window(BufferControl(buffer, input_processors=[PasswordProcessor(char="•")] if secret else []),
                        height=1, get_line_prefix=lambda *_: [("class:muted", " › ")]))
    parts.append(Window())
    parts.append(Window(FormattedTextControl([("class:hint", " " + tr("Invio conferma · Esc annulla"))]),
                        height=1))
    app: Application[Any] = Application(layout=Layout(HSplit(parts), focused_element=buffer),
                                        key_bindings=bindings, full_screen=True, style=_style(rd.no_color()))
    app.ttimeoutlen = 0.05
    return await app.run_async()


async def confirm(title: str, text: str, *, yes: str, no: str, warning: bool = False) -> bool:
    """An explicit yes or no; Esc is no."""
    items = [Item("yes", yes, style="class:warning" if warning else ""), Item("no", no)]
    result = await choose(title, items, info=text, search=False, selected="no")
    return bool(result and result[1].key == "yes")


Waiter = Callable[[], Any]
