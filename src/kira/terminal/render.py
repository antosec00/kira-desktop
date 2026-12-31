"""Turn Kira's conversation into terminal text: Markdown, receipts, notices, the header.

Rich renders everything to ANSI text of a given width. The result is printed into the
terminal's own history (finished blocks) or shown in the live area above the composer
(the block still being written). ``NO_COLOR`` turns every color off; the palette uses
middle tones that read on dark and light terminals.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass
from typing import Any

from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.markdown import CodeBlock, Heading, Markdown
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme

from kira.terminal import look
from kira.terminal.look import light_background, no_color
from kira.ui.text import tr

__all__ = ["light_background", "no_color"]

#: Kira's orange, between the window's dark (#e0a06a) and light (#9a5b1d) accents.
ACCENT = "#c47a3c"
MUTED = "grey50"
SUCCESS = "green"
ERROR = "red"
WARNING = "#b7791f"

THEME = Theme({
    # Inline code and code blocks without a background: it would be black on a light terminal.
    "markdown.code": Style(bold=True, color="cyan"),
    "markdown.code_block": Style(),
    "markdown.h1": Style(bold=True, color=ACCENT),
    "markdown.h2": Style(bold=True, color=ACCENT),
    "markdown.h3": Style(bold=True),
    "markdown.h4": Style(bold=True, italic=True),
    "markdown.block_quote": Style(color=MUTED, italic=True),
    "markdown.list": Style(color=ACCENT),
    "markdown.item.number": Style(color=ACCENT),
    "markdown.table.border": Style(color=MUTED),
    "markdown.table.header": Style(bold=True),
    "markdown.link": Style(color="blue", underline=True),
    "markdown.hr": Style(color=MUTED),
    "kira.accent": Style(color=ACCENT),
    "kira.muted": Style(color=MUTED),
})


#: A control sequence, whole: CSI (ESC [ or its C1 form) with its parameters, a string (OSC, DCS,
#: SOS, PM, APC) with its end (BEL or ST), or another ESC with the characters that complete it.
#: A string without its end loses only ESC and the bracket: what follows stays readable.
#: A string's body stops at the start of another string, as in a terminal: so every start is
#: tried only up to the next one, and the time stays linear in the length of the text.
SEQUENCE = re.compile(r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
                      r"|(?:\x1b[\]PX^_]|[\x90\x98\x9d\x9e\x9f])[^\x07\x1b\x9c\x90\x98\x9d\x9e\x9f]*"
                      r"(?:\x07|\x1b\\|\x9c)"
                      r"|\x1b[ -/]*[0-~]")
#: Every control character but newline and tab: C0 (ESC too), DEL, C1.
CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")
#: The characters that change the direction of the text around them (U+061C, U+200E, U+200F,
#: U+202A-U+202E, U+2066-U+2069): a terminal that reorders text could show a part of a command
#: in another order. Taken away from what is drawn; the decision's box shows them as marks.
DIRECTION = "\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069"
#: What :func:`clean` takes away one character at a time: the controls and the direction marks.
UNSAFE = re.compile(f"[\x00-\x08\x0b-\x1f\x7f-\x9f{DIRECTION}]")
#: A mark that :func:`show_invisible` writes in place of an invisible character.
INVISIBLE_MARK = re.compile(r"‹U\+[0-9A-F]{4,6}›")


def clean(text: object) -> str:
    """Text from outside (a model, a tool, a file, a page, a title), safe to draw.

    Every ESC goes with its sequence, colors (SGR) too, and so does every other control
    character but newline and tab: the colors on screen are only Kira's. The characters that
    change the direction of the text go too; other invisible ones (the joiner of an emoji)
    stay. Done before the text reaches Rich, so widths, lines and «…» count what is really
    shown. The time is linear in the length of the text, whatever it holds.
    """
    value = "" if text is None else str(text)
    if not UNSAFE.search(value):
        return value
    return UNSAFE.sub("", SEQUENCE.sub("", value.replace("\r\n", "\n")))


def show_invisible(text: str) -> tuple[str, bool]:
    """``text`` with every invisible format character (Unicode Cf: direction, zero width, BOM,
    soft hyphen…) written as a mark like ``‹U+202E›``; True when there was one.

    For what someone is asked to allow: what will run is shown exactly, nothing hides in it.
    """
    if text.isascii():
        return text, False
    import unicodedata

    found = False
    out: list[str] = []
    for char in text:
        if unicodedata.category(char) == "Cf":
            found = True
            out.append(f"‹U+{ord(char):04X}›")
        else:
            out.append(char)
    return ("".join(out), True) if found else (text, False)


def has_controls(text: object) -> bool:
    """``text`` holds something :func:`clean` takes away (a line end ``\\r\\n`` does not count)."""
    return bool(CONTROLS.search(str(text or "").replace("\r\n", "\n")))


def json_text(value: object, *, invisible: bool = False, **options: Any) -> str:
    """JSON with every control character written as ``\\u``: C0 (as json does), DEL and C1 too.

    Lossless: whoever reads it gets the same characters; a terminal gets none of them. With
    ``invisible`` every invisible format character (direction, zero width…) is written as
    ``\\u`` too: a decision's details show them, they do not act on the text around them.
    """
    options.setdefault("ensure_ascii", False)
    text = json.dumps(value, **options)
    # Outside its strings JSON is plain ASCII: these characters can only be inside a string.
    text = re.sub("[\x7f-\x9f]", lambda found: f"\\u{ord(found.group()):04x}", text)
    if invisible and not text.isascii():
        import unicodedata

        text = "".join(json.dumps(char)[1:-1] if unicodedata.category(char) == "Cf" else char for char in text)
    return text


class Clean:
    """A renderable whose drawn text has no control character (the last guard of :meth:`Renderer.ansi`).

    Text from outside is cleaned before Rich sees it (:func:`clean`); whatever a new piece
    forgets still loses here its ESC, C1, other controls and direction marks (Rich counts them as zero
    columns, so the layout stays the same). Only Rich's own styles become colors.
    """

    def __init__(self, renderable: RenderableType):
        self.renderable = renderable

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for segment in console.render(self.renderable, options):
            if segment.control is None and UNSAFE.search(segment.text):
                yield Segment(UNSAFE.sub("", segment.text), segment.style)
            else:
                yield segment


class LeftHeading(Heading):
    """Headings on the left, like the window; Rich centres the first level."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        text = self.text.copy()
        text.justify = "left"
        if self.tag == "h1":
            yield Text("")
        yield text


class PlainCodeBlock(CodeBlock):
    """Code coloured by language, without a background and without side padding."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        code = str(self.text).rstrip()
        yield Syntax(code, self.lexer_name, theme=self.theme, word_wrap=True, padding=(0, 0, 0, 2),
                     background_color="default")


class KiraMarkdown(Markdown):
    elements = {**Markdown.elements, "heading_open": LeftHeading, "fence": PlainCodeBlock,
                "code_block": PlainCodeBlock}


class Trimmed:
    """A renderable without its leading and trailing blank lines.

    Rich puts a blank line before lists and tables; Kira Terminal decides the spacing
    between blocks itself, so a message written in pieces looks like one written at once.
    """

    def __init__(self, renderable: RenderableType):
        self.renderable = renderable

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        lines = console.render_lines(self.renderable, options, pad=False)
        blank = [not "".join(segment.text for segment in line).strip() for line in lines]
        if all(blank):
            return
        first = blank.index(False)
        last = len(lines) - blank[::-1].index(False)
        for line in lines[first:last]:
            yield from line
            yield Segment.line()


@dataclass
class Gutter:
    """A renderable drawn after a fixed prefix on every line (the side of a receipt).

    ``first`` replaces the prefix on the first line (the ❯ of a message on several lines).
    """

    content: RenderableType
    prefix: str = "│ "
    style: str = MUTED
    first: Text | None = None

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = max(10, options.max_width - len(self.prefix))
        lines = console.render_lines(self.content, options.update(width=width), pad=False)
        prefix = Segment(self.prefix, console.get_style(self.style))
        for index, line in enumerate(lines):
            if index == 0 and self.first is not None:
                yield from self.first.render(console)
            else:
                yield prefix
            yield from line
            yield Segment.line()


@dataclass
class Bar:
    """Lines with a thin bar on the left that shades from one color to another (the reasoning)."""

    content: Text
    top: look.RGB = look.AMBER
    bottom: look.RGB = look.VIOLET

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        lines = console.render_lines(self.content, options.update(width=max(10, options.max_width - 2)), pad=False)
        colors = look.ramp(len(lines), self.top, self.bottom)
        for line, color in zip(lines, colors, strict=False):
            yield Segment(look.sign("rail") + " ", console.get_style(color))
            yield from line
            yield Segment.line()


@dataclass
class ToolLine:
    """One tool on one line: mark, verb, what it works on, and the short result on the right.

    What the tool works on is shortened with «…» so that the line never wraps; the whole
    command or path is in the details (Ctrl+O).
    """

    mark: Text
    label: str
    target: str = ""
    code: bool = False
    result: str = ""
    result_style: str = MUTED

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        line = Text()
        line.append_text(self.mark)
        line.append(self.label, style="cyan" if self.code and not self.target else "bold")
        result = self.result
        # What it works on fills the room left by the result; the result sits at a column
        # that stays the same from row to row, or right after a longer line.
        column = max(24, min(72, width - 14))
        limit = column - 2 if result else width
        room = limit - line.cell_len - 1
        if self.target and room >= 6:
            target = self.target if len(self.target) <= room else self.target[:room - 1] + "…"
            line.append(" ")
            line.append(target, style="cyan" if self.code else MUTED)
        if line.cell_len > width:
            line.truncate(width - 1)
            line.append("…")
        if result:
            gap = max(2, column - line.cell_len)
            if line.cell_len + gap + len(result) > width:
                line.append("\n  ")
                gap = 0
            line.append(" " * gap)
            line.append(result, style=self.result_style)
        yield line


@dataclass
class Tree:
    """A turn's tools: ╭ title, ├ one row per tool (with its details below), ╰ the last one."""

    title: Text
    items: list[tuple[RenderableType, list[RenderableType]]]
    closed: bool = True

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        frame = console.get_style(look.FRAME)
        yield Segment("╭ ", frame)
        yield from self.title.render(console)
        yield Segment.line()
        for index, (head, details) in enumerate(self.items):
            last = self.closed and index == len(self.items) - 1
            narrow = options.update(width=max(10, options.max_width - 2))
            for number, line in enumerate(console.render_lines(head, narrow, pad=False)):
                yield Segment(("╰ " if last else "├ ") if number == 0 else ("  " if last else "│ "), frame)
                yield from line
                yield Segment.line()
            indent = options.update(width=max(10, options.max_width - 4))
            for detail in details:
                for line in console.render_lines(detail, indent, pad=False):
                    yield Segment("    " if last else "│   ", frame)
                    yield from line
                    yield Segment.line()
        if self.closed:
            yield Segment.line()


def numbered_diff(text: str) -> list[tuple[str, str, str]]:
    """The lines of a unified diff as (line number, sign, text); «⋯» between two hunks."""
    import re

    rows: list[tuple[str, str, str]] = []
    old = new = 0
    for line in text.splitlines():
        if line.startswith(("diff --git", "index ", "--- ", "+++ ")) or line in {"---", "+++"}:
            continue
        hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
        if hunk:
            if rows:
                rows.append(("", look.sign("gap"), ""))
            old, new = int(hunk.group(1)), int(hunk.group(2))
        elif line.startswith("+"):
            rows.append((str(new), "+", line[1:]))
            new += 1
        elif line.startswith("-"):
            rows.append((str(old), "-", line[1:]))
            old += 1
        elif not line.startswith("\\"):
            rows.append((str(new) if new else "", " ", line[1:] if line.startswith(" ") else line))
            old, new = old + 1, new + 1
    return rows


class Renderer:
    """Render to ANSI text for a terminal of ``width`` columns."""

    def __init__(self, width: int = 80, *, color: bool | None = None):
        self.width = max(30, width)
        depth = look.color_depth()
        self.color = (depth != "none") if color is None else color
        self.code_theme = "ansi_light" if light_background() else "dracula"
        self.color_system: Any = {"truecolor": "truecolor", "256": "256", "16": "standard"}.get(depth, "truecolor")

    def console(self, stream: io.StringIO, width: int | None = None) -> Console:
        return Console(file=stream, width=width or self.width, force_terminal=self.color,
                       color_system=self.color_system if self.color else None, no_color=not self.color,
                       theme=THEME, highlight=False, emoji=False, legacy_windows=False,
                       soft_wrap=False, record=False)

    def ansi(self, *renderables: RenderableType, width: int | None = None) -> str:
        stream = io.StringIO()
        console = self.console(stream, width)
        for renderable in renderables:
            console.print(Clean(renderable))
        return stream.getvalue()

    # -- pieces ---------------------------------------------------------------------------
    def markdown(self, text: str) -> RenderableType:
        return Trimmed(KiraMarkdown(clean(text), code_theme=self.code_theme, hyperlinks=False, inline_code_theme=None))

    @staticmethod
    def user(text: str) -> RenderableType:
        """What the person wrote: ❯ in Kira's colors, then the words in bold."""
        body = Text(clean(text).rstrip("\n"), style="bold")
        prompt = look.gradient(look.sign("prompt") + " ", look.ACCENT, look.PINK)
        return Group(Text(""), Gutter(body, prefix="  ", style="", first=prompt) if "\n" in text
                     else Text.assemble(prompt, body), Text(""))

    @staticmethod
    def notice(text: str, level: str = "info") -> RenderableType:
        style = {"error": ERROR, "warning": WARNING}.get(level, MUTED)
        mark = {"error": look.sign("failed") + " ", "warning": "! "}.get(level, "· ")
        return Gutter(Text(clean(text), style=style if level != "info" else ""), prefix=mark, style=style)

    @staticmethod
    def dim(text: str) -> RenderableType:
        return Text(clean(text), style=MUTED)

    @staticmethod
    def reasoning(text: str, *, title: str = "", more: int = 0) -> RenderableType:
        """«Ragionamento», then the summary in grey italics, beside a bar from amber to violet."""
        text, title = clean(text), clean(title)
        body = Text(tr("Ragionamento") + (" · " + title if title else ""), style=MUTED)
        if text.strip():
            body.append("\n")
            body.append(text.strip(), style="italic grey62")
        if more:
            body.append("\n")
            body.append(more_lines(more), style=MUTED)
        return Bar(body)

    @staticmethod
    def tools(count: int, items: list[tuple[RenderableType, list[RenderableType]]], *,
              closed: bool) -> RenderableType:
        title = tr("Strumenti · 1 passo") if count == 1 else tr("Strumenti · {count} passi", count=count)
        return Tree(Text(title, style="grey62"), items, closed=closed)

    @staticmethod
    def tool_line(state: str, label: str, target: str = "", *, code: bool = False, result: str = "",
                  failed: bool = False) -> RenderableType:
        icon, style = {"completed": (look.sign("done"), f"bold {SUCCESS}"),
                       "error": (look.sign("failed"), f"bold {ERROR}"), "unconfirmed": ("?", WARNING),
                       "running": (look.sign("diamond"), look.hexc(look.ACCENT)),
                       "waiting": ("…", look.hexc(look.ACCENT)), "cancelled": ("■", MUTED),
                       "queued": ("·", MUTED)}.get(state, ("·", MUTED))
        return ToolLine(Text(icon + " ", style=style), clean(label), clean(target), code=code, result=clean(result),
                        result_style=ERROR if failed else MUTED)

    def diff(self, text: str, limit: int = 8) -> RenderableType:
        """Changed lines with their numbers, on soft red and green; the rest with Ctrl+O."""
        from rich.table import Table

        rows = numbered_diff(clean(text))
        shown = rows[:limit]
        light = light_background()
        removed = "#7a1f1f on #fbe3e3" if light else "#ffb3b3 on #3a1c1c"
        added = "#1f5f2a on #e1f5e4" if light else "#b6f0b6 on #173a20"
        if look.flat():
            # Soft backgrounds become grey with 16 colors: the signs' own colors instead.
            removed, added = "red", "green"
        grid = Table.grid(padding=(0, 1))
        grid.add_column(justify="right", style="grey42", no_wrap=True)
        grid.add_column()
        for number, sign, line in shown:
            style = removed if sign == "-" else added if sign == "+" else MUTED
            grid.add_row(number, Text(f" {sign} {line} " if sign in "+-" else f"   {line}", style=style))
        hidden = len(rows) - len(shown)
        if hidden > 0:
            return Group(grid, Text(more_lines(hidden), style=MUTED))
        return grid

    @staticmethod
    def finale(seconds: int, tools: int, quota: float | None, usage: str = "") -> RenderableType:
        """«✓ Fatto in N s», then how many tools and, with Kira Cloud, the month's quota."""
        out = Text(look.sign("done") + " ", style=f"bold {SUCCESS}")
        out.append_text(look.gradient(tr("Fatto in {seconds} s", seconds=seconds), look.AMBER, look.PINK))
        parts = []
        if tools:
            parts.append(tr("1 strumento") if tools == 1 else tr("{count} strumenti", count=tools))
        if usage:
            parts.append(usage)
        if quota is not None:
            parts.append(tr("quota del mese {percent} %", percent=round(quota)))
        if parts:
            out.append("  ·  " + "  ·  ".join(parts), style=MUTED)
        return Group(Text(""), out)

    def decision(self, rows: list[tuple[str, RenderableType]], choices: list[tuple[str, str, bool]],
                 notes: list[tuple[str, str]], *, title: str, gap: bool = True) -> RenderableType:
        """A request as a rounded amber box: what, why, where, and the choices as keys.

        ``gap``: a blank line between the request and the choices (not in a very low terminal).
        """
        from rich.box import ROUNDED
        from rich.panel import Panel
        from rich.table import Table

        amber = look.hexc(look.AMBER)
        body = Table.grid(padding=(0, 2))
        body.add_column(style=MUTED, justify="right", no_wrap=True)
        # A word longer than the box (a path, an address) goes on the next line: never «…».
        body.add_column(overflow="fold")
        for label, value in rows:
            body.add_row(label, value)
        chips = Text()
        for letter, label, chosen in choices:
            if not self.color:
                # Without colors the choice shows as a mark, like the composer's.
                chips.append(("› " if chosen else "  ") + f"{letter} {label}   ")
            elif chosen:
                chips.append(f" {letter} ", style=f"bold #1a1a1a on {amber}")
                chips.append(f" {label}   ", style="bold")
            else:
                chips.append(f" {letter} ", style=f"bold {amber}")
                chips.append(f" {label}   ", style="grey70")
        chips.rstrip()
        parts: list[RenderableType] = [body, Text(""), chips] if gap else [body, chips]
        for note, style in notes:
            parts.append(Text(note, style=style))
        return Panel(Group(*parts), title=Text(title, style=f"bold {amber}"), title_align="left",
                     box=ROUNDED, border_style=amber, expand=False, padding=(0, 1))


def more_lines(count: int) -> str:
    """What only Ctrl+O shows."""
    return tr("… 1 altra riga · Ctrl+O") if count == 1 else tr("… altre {count} righe · Ctrl+O", count=count)


def strip_ansi(text: str) -> str:
    """The visible characters of rendered text (for tests and plain captures)."""
    import re

    return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", text)


def bounded_tail(text: str, rows: int) -> str:
    """The last ``rows`` lines of rendered text (the live area never grows past the screen)."""
    lines = text.rstrip("\n").split("\n")
    if len(lines) <= rows:
        return text.rstrip("\n")
    return "\n".join(lines[-rows:])


def plain(value: Any) -> str:
    return str(value) if value is not None else ""
