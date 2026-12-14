"""Turn Kira's conversation into terminal text: Markdown, receipts, notices, the header.

Rich renders everything to ANSI text of a given width. The result is printed into the
terminal's own history (finished blocks) or shown in the live area above the composer
(the block still being written). ``NO_COLOR`` turns every color off; the palette uses
middle tones that read on dark and light terminals.
"""

from __future__ import annotations

import io
import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.markdown import CodeBlock, Heading, Markdown
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme

from kira.ui.text import tr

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
    """A renderable drawn after a fixed prefix on every line (the side of a receipt)."""

    content: RenderableType
    prefix: str = "│ "
    style: str = MUTED

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = max(10, options.max_width - len(self.prefix))
        lines = console.render_lines(self.content, options.update(width=width), pad=False)
        prefix = Segment(self.prefix, console.get_style(self.style))
        for line in lines:
            yield prefix
            yield from line
            yield Segment.line()


class Renderer:
    """Render to ANSI text for a terminal of ``width`` columns."""

    def __init__(self, width: int = 80, *, color: bool | None = None):
        self.width = max(30, width)
        self.color = (not no_color()) if color is None else color
        self.code_theme = "ansi_light" if light_background() else "ansi_dark"

    def console(self, stream: io.StringIO, width: int | None = None) -> Console:
        return Console(file=stream, width=width or self.width, force_terminal=self.color,
                       color_system="truecolor" if self.color else None, no_color=not self.color,
                       theme=THEME, highlight=False, emoji=False, legacy_windows=False,
                       soft_wrap=False, record=False)

    def ansi(self, *renderables: RenderableType, width: int | None = None) -> str:
        stream = io.StringIO()
        console = self.console(stream, width)
        for renderable in renderables:
            console.print(renderable)
        return stream.getvalue()

    # -- pieces ---------------------------------------------------------------------------
    def markdown(self, text: str) -> RenderableType:
        return Trimmed(KiraMarkdown(text, code_theme=self.code_theme, hyperlinks=False, inline_code_theme=None))

    @staticmethod
    def user(text: str) -> RenderableType:
        body = Text(text.rstrip("\n"))
        prompt = Text("› ", style=Style(color=ACCENT, bold=True))
        return Group(Text(""), Gutter(body, prefix="› ", style=f"bold {ACCENT}") if "\n" in text
                     else Text.assemble(prompt, body), Text(""))

    @staticmethod
    def notice(text: str, level: str = "info") -> RenderableType:
        style = {"error": ERROR, "warning": WARNING}.get(level, MUTED)
        mark = {"error": "✗ ", "warning": "! "}.get(level, "· ")
        return Gutter(Text(text, style=style if level != "info" else ""), prefix=mark, style=style)

    @staticmethod
    def dim(text: str) -> RenderableType:
        return Text(text, style=MUTED)

    def tool_box(self, title: str, rows: list[RenderableType], *, closed: bool) -> RenderableType:
        lines: list[RenderableType] = [Text.assemble(("╭─ ", MUTED), (title, "bold"))]
        lines.extend(Gutter(row) for row in rows)
        if closed:
            lines.append(Text("╰─", style=MUTED))
        return Group(*lines)

    @staticmethod
    def step(icon: str, icon_style: str, label: str, target: str = "", *, code: bool = False,
             detail: Iterable[RenderableType] = ()) -> RenderableType:
        head = Text.assemble((icon + " ", icon_style))
        if code:
            head.append(label, style="cyan")
        else:
            head.append(label)
            if target:
                head.append("  ")
                head.append(target, style=MUTED)
        parts: list[RenderableType] = [head]
        parts.extend(Gutter(item, prefix="    ", style="") for item in detail)
        return Group(*parts)

    @staticmethod
    def diff(text: str, limit: int = 14) -> RenderableType:
        out = Text()
        lines = text.splitlines()
        shown = [line for line in lines if not line.startswith(("diff --git", "index "))][:limit]
        for line in shown:
            style = (SUCCESS if line.startswith("+") and not line.startswith("+++")
                     else ERROR if line.startswith("-") and not line.startswith("---")
                     else ACCENT if line.startswith("@@") else MUTED)
            out.append(line + "\n", style=style)
        hidden = len(lines) - len(shown)
        if hidden > 0:
            out.append(tr("… altre {count} righe", count=hidden) + "\n", style=MUTED)
        out.rstrip()
        return out

    @staticmethod
    def rule(text: str = "") -> RenderableType:
        return Text(text, style=MUTED)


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
