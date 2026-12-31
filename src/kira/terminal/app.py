"""Kira Terminal's screen: the conversation inline, the composer and a status line below.

The conversation is written into the terminal's normal history. Only the composer, the
status line and the block Kira is still writing are redrawn. Panels (chats, projects,
model, quota, permissions, providers, help) open full screen and close with Esc.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from prompt_toolkit.application import Application, run_in_terminal
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, ThreadedCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, has_completions, has_selection
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent, merge_key_bindings
from prompt_toolkit.key_binding.defaults import load_key_bindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, Dimension, FormattedTextControl, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
from prompt_toolkit.output import ColorDepth, Output
from prompt_toolkit.renderer import CPR_Support, HeightIsUnknownError
from prompt_toolkit.selection import SelectionType
from prompt_toolkit.shortcuts import print_formatted_text
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from rich.console import ConsoleOptions, Group, RenderableType, RenderResult
from rich.cells import cell_len
from rich.text import Text

from kira.backends.kira_cloud import ECO_MODEL
from kira.domain.contracts import KiraError
from kira.domain.edition import window_available
from kira.domain.mentions import detect_composer_token, search_universal_mentions
from kira.terminal import commands, editing, look
from kira.terminal import render as rd
from kira.terminal.chat import Turn
from kira.terminal.connection import error_text
from kira.terminal.settings import ALERT_SECONDS, TerminalSettings
from kira.terminal.signals import BUSY, DONE, WAITING, TabSignals
from kira.terminal.texts import permission_label
from kira.terminal.workspace import STEERING_BACKENDS, Workspace
from kira.ui.receipts import Receipts
from kira.ui.text import current_language, tr

#: The characters of the status line while Kira works (the bars of its wave).
BARS = look.BARS
MUTED_FG = "#808080"
#: The permission's dot: green read only, yellow writing, red commands as the user.
#: The permission's dot: green read only, yellow writing in the project, orange trusted host
#: (commands without a fence), red full access.
PERMISSION_DOTS = {"read_only": "#6cc070", "project_write": "#e0b341", "trusted_host": "#ee8a3c",
                   "full_access": "#e0605a"}
STYLE = Style.from_dict({
    "prompt": f"bold {rd.ACCENT}",
    "placeholder": MUTED_FG,
    "status": MUTED_FG,
    "status.busy": rd.ACCENT,
    "status.warning": rd.WARNING,
    "frame": look.FRAME,
    "approval": f"bold {look.hexc(look.AMBER)}",
    "choice": f"bold {rd.ACCENT}",
    "key": "bold",
    "completion-menu": "bg:#303030 #d0d0d0",
    "completion-menu.completion.current": f"bg:{rd.ACCENT} #000000",
    "completion-menu.meta.completion": "bg:#303030 #909090",
    "completion-menu.meta.completion.current": f"bg:{rd.ACCENT} #000000",
    "toast": "#8fd18f bold",
})
#: How long «Copiato» and the like stay on the status line.
TOAST_SECONDS = 2.5
#: The narrowest terminal with the field on screen; below it a line asks to widen the terminal.
MIN_COLUMNS = 20


#: A decision or a question counts keys only after it has been on screen this long, and after
#: this long without typing: what was being written when it arrived never answers it.
ARM_SECONDS = 1.0
#: The letters of a decision's choices, in the app's language (digits 1, 2, 3 work in both).
DECISION_LETTERS = {"it": {"accept": "s", "accept_always": "a", "decline": "n"},
                    "en": {"accept": "y", "accept_always": "a", "decline": "n"}}
#: Lines of a decision's details shown under the composer; Ctrl+O shows all of them.
DETAIL_LINES = 14

#: Mentions of features that Kira Terminal does not have yet (Team, Kira's souls).
LATER_MENTIONS = frozenset({"team", "soul"})


class ComposerCompleter(Completer):
    """/ commands at the start, @ mentions anywhere: the window's rules and names."""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        token = detect_composer_token(document.text, document.cursor_position)
        if token is None:
            return
        start = int(token["start"]) - document.cursor_position
        if token["trigger"] == "/":
            for name, description in commands.matching(str(token["query"])):
                yield Completion(name + " ", start_position=start, display=name, display_meta=description)
            return
        root = Path(str(self.workspace.project.get("root") or "")) if self.workspace.project else None
        for item in search_universal_mentions(str(token["query"]), root, has_terminal=False, limit=12):
            if item.get("kind") in LATER_MENTIONS:
                continue
            insert = str(item.get("token") or "")
            if insert:
                yield Completion(insert + " ", start_position=start, display=str(item.get("label") or insert),
                                 display_meta=str(item.get("badge") or ""))


class TerminalUI:
    """The inline screen and its keys; the panels are run between two inline sessions."""

    def __init__(self, workspace: Workspace, renderer: rd.Renderer, history_file: Path | None):
        self.workspace = workspace
        self.renderer = renderer
        self.pending: list[RenderableType] = []
        self.flush_scheduled = False
        self.inline_running = False
        self.version = 0
        self._live_cache: tuple[tuple[int, int, int], StyleAndTextTuples] = ((-1, 0, 0), [])
        self._decision_cache: tuple[tuple[Any, ...], StyleAndTextTuples] = ((), [])
        self.exit_armed = 0.0
        self.leaving_busy = False
        # The decision or question on screen: which one, when keys start to count, the chosen row.
        self.asked = ""
        self.armed_at = 0.0
        self.choice: str | None = None
        # Letters pressed as a choice: if writing follows, they were writing, and go into the field.
        self.choice_keys = ""
        # Text that was already in the field when a question arrived: written for something else.
        self.written_before = False
        self.attachments: list[Json] = []
        self.result: str | tuple[str, str] | None = None
        self.settings = TerminalSettings(workspace.connection.paths.config)
        self.output = terminal_output()
        self.signals = TabSignals(self.output, enabled=look.sequences_allowed())
        # The mouse in the composer: only where the terminal is spoken to with sequences. The wheel
        # or a click on the conversation leave it to the terminal until the next key.
        self.mouse_possible = look.sequences_allowed() and editing.drag_only_mouse(self.output)
        self.mouse_released = False
        self._mouse_key = False
        self._dragging = False
        # A short note on the status line: (text, the shorter one for when Kira works, until when).
        self.toast: tuple[str, str, float] = ("", "", 0.0)
        # Until the header is ready, what is said waits: the clean start puts the header first.
        self.holding = True
        self.clean_start = False
        self.erase_lines = 0
        self.screen_used = False
        # The closing line of the last turn waits while its sparks fade (only in the redrawn area).
        self.finale: RenderableType | None = None
        # Since when Kira has worked without waiting for whoever uses it (the start of the turn,
        # or the last decision or answer): the sound counts this time, not the waiting.
        self._worked_turn: Turn | None = None
        self._worked_from = 0.0
        self._waiting = False
        self.sparks_from = 0.0
        self.sparks_until = 0.0
        self._wake = asyncio.Event()
        workspace.turn_end = self._turn_end
        try:
            history: Any = FileHistory(str(history_file)) if history_file else InMemoryHistory()
        except OSError:
            history = InMemoryHistory()
        # Searching the project's files must not hold up typing: suggestions come from a thread.
        self.buffer = Buffer(multiline=True, completer=ThreadedCompleter(ComposerCompleter(workspace)),
                             complete_while_typing=True,
                             history=history, enable_history_search=False)
        self.buffer.on_text_changed += self._field_changed
        self.app = self._application()
        self.app.key_processor.after_key_press += self._after_key

    @property
    def motion(self) -> bool:
        """Whether anything moves: the setting, the window's choice and KIRA_TERMINAL_ANIMATIONS."""
        return self.settings.animations and look.sequences_allowed()

    def moment(self) -> float:
        return time.monotonic() if self.motion else 0.0

    # -- output -----------------------------------------------------------------------------
    def commit(self, renderable: RenderableType) -> None:
        """A finished block for the terminal's history; printed above the composer."""
        if self.finale is not None and renderable is not self.finale:
            # Something new arrives while the sparks fade: the closing line goes first.
            self.pending.append(self.finale)
            self.finale = None
            self.sparks_until = 0.0
        self.pending.append(renderable)
        self.version += 1
        if not self.flush_scheduled:
            self.flush_scheduled = True
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().call_later(0.03, self._flush_soon)

    def _flush_soon(self) -> None:
        self.flush_scheduled = False
        if self.inline_running and self.app.is_running:
            asyncio.ensure_future(run_in_terminal(self.flush_now))
        elif not self.inline_running and not getattr(self, "panel_open", False) and not self.holding:
            self.flush_now()

    def columns(self) -> int:
        """The terminal's columns, as they are."""
        with contextlib.suppress(Exception):
            return max(1, int(self.app.output.get_size().columns))
        return 80

    def width(self) -> int:
        """The width Kira draws for: the terminal's, from :data:`MIN_COLUMNS` up."""
        return max(MIN_COLUMNS, self.columns())

    def narrow(self) -> bool:
        """Too narrow for the field: a short line asks to widen the terminal instead."""
        return self.columns() < MIN_COLUMNS

    def begin(self, first: RenderableType, *, clean: bool, erase_lines: int = 0) -> None:
        """The header goes first; with ``clean`` the screen is cleaned just before it is printed,
        after taking away the last ``erase_lines`` lines (Kira's own, done with)."""
        self.pending.insert(0, first)
        self.holding = False
        self.clean_start, self.erase_lines = clean, erase_lines
        self.version += 1

    def flush_now(self) -> None:
        if not self.pending:
            return
        if self.clean_start and self.output is not None:
            self.clean_start = False
            editing.clean_start(self.output, erase_lines=self.erase_lines)
        blocks, self.pending = self.pending, []
        self.renderer.width = self.width()
        text = "".join(tidy(self.renderer.ansi(block)) for block in blocks)
        options: dict[str, Any] = {"color_depth": prompt_color_depth()}
        if self.output is not None:
            options["output"] = self.output
        print_formatted_text(ANSI(text), end="", style=STYLE, **options)

    def changed(self) -> None:
        self.version += 1
        self._wake.set()
        self._follow_tab()
        if self.inline_running:
            self.app.invalidate()

    # -- what is drawn ------------------------------------------------------------------------
    def live_text(self) -> StyleAndTextTuples:
        """Kira's work still in progress: the open tool tree and the words being written."""
        width = self.width()
        rows = self._rows()
        turn = self.workspace.active_turn
        limit = max(3, rows - self._composer_height() - 6)
        if self._deciding():
            # A decision or a question comes first: what is still being written gets the rest.
            limit = rows - 1 - self._decision_height() - len(self.running_text_rows())
            if limit < 1:
                return []
        key = (self.version, width, limit)
        if self._live_cache[0] == key:
            return self._live_cache[1]
        parts = turn.live() if turn is not None else []
        fragments: StyleAndTextTuples = []
        if parts:
            self.renderer.width = width
            fragments = to_formatted_text(ANSI(rd.bounded_tail(tidy(self.renderer.ansi(Group(*parts))), limit)))
        self._live_cache = (key, fragments)
        return fragments

    def _rows(self) -> int:
        with contextlib.suppress(Exception):
            return int(self.app.output.get_size().rows)
        return 24

    def _composer_height(self) -> int:
        return min(8, self.buffer.document.line_count)

    def _deciding(self) -> bool:
        turn = self.workspace.active_turn
        return bool(turn is not None and (turn.approval or turn.question))

    def _decision_height(self) -> int:
        """The lines the decision or the question takes on screen."""
        if not self._deciding():
            return 0
        return 1 + sum(text.count("\n") for _style, text, *_rest in self.decision_text())

    def running_text_rows(self) -> list[tuple[str, str, bool]]:
        """The tools at work that fit: three at most, and with a decision only where there is room."""
        turn = self.workspace.active_turn
        rows = turn.running()[-3:] if turn is not None else []
        if rows and self._deciding():
            rows = rows[len(rows) - max(0, min(len(rows), self._rows() - 1 - self._decision_height())):]
        return rows

    def running_text(self) -> StyleAndTextTuples:
        """The tools at work, each with a short line that a light runs along."""
        rows = self.running_text_rows()
        if not rows:
            return []
        t = self.moment()
        bar = look.light_bar(t) if self.motion else [look.hexc(look.ACCENT)] * 14
        out: StyleAndTextTuples = []
        for label, target, code in rows:
            out.append(("class:frame", "│ "))
            out.extend(look.fragments("━" * len(bar), bar))
            out.append(("", " "))
            out.append(("#5fd7d7" if code else "bold", label))
            if target:
                out.append(("", " "))
                out.append((MUTED_FG, target))
            out.append(("", "\n"))
        out.pop()
        return out

    def sparks_text(self) -> StyleAndTextTuples:
        """The sparks after a turn: they fade in about a second and never reach the history."""
        now = time.monotonic()
        if now >= self.sparks_until:
            return []
        k = (now - self.sparks_from) / max(0.01, self.sparks_until - self.sparks_from)
        out: StyleAndTextTuples = [("", "  ")]
        for char, color in look.sparks(k):
            out.append((color, char + " "))
        return out

    # -- decisions and questions ------------------------------------------------------------------
    def _asked(self) -> str:
        """The decision or question on screen ('' if none); a new one starts the wait again."""
        turn = self.workspace.active_turn
        current = ""
        if turn is not None and turn.approval:
            current = "approval:" + str(turn.approval.get("approval_id") or id(turn.approval))
        elif turn is not None and turn.question:
            current = "question:" + str(turn.question.get("question_id") or id(turn.question))
        if current != self.asked:
            self.asked = current
            self.armed_at = time.monotonic() + ARM_SECONDS
            self.choice = None
            if current:
                # The field is hidden (or waits for an answer): a selection in it is not for now.
                self.buffer.exit_selection()
            self._release_choice_keys()
            self.written_before = current.startswith("question:") and bool(self.buffer.text.strip())
        return current

    def _field_changed(self, _buffer: Buffer) -> None:
        """An emptied field holds nothing written before the question any more."""
        if not self.buffer.text.strip():
            self.written_before = False

    def armed(self) -> bool:
        return bool(self._asked()) and time.monotonic() >= self.armed_at

    def _typed(self) -> None:
        """A key that is writing, not deciding: the choice is undone and the wait starts again."""
        self.armed_at = max(self.armed_at, time.monotonic() + ARM_SECONDS)
        self.choice = None
        self.changed()

    def _release_choice_keys(self) -> None:
        """Choice letters followed by writing were writing: they go into the field, none is lost."""
        keys, self.choice_keys = self.choice_keys, ""
        if keys:
            self.buffer.insert_text(keys)

    def decision_options(self) -> list[tuple[str, str, str]]:
        """(decision, letter, label) in the window's order; «always» only where the window has it."""
        turn = self.workspace.active_turn
        letters = DECISION_LETTERS.get(current_language(), DECISION_LETTERS["it"])
        options = [("accept", letters["accept"], tr("Consenti una volta"))]
        if turn is not None and can_always(self.workspace, turn.approval):
            options.append(("accept_always", letters["accept_always"], tr("Consenti sempre in questa chat")))
        options.append(("decline", letters["decline"], tr("Rifiuta")))
        return options

    def decision_text(self) -> StyleAndTextTuples:
        turn = self.workspace.active_turn
        if turn is None:
            return []
        self._asked()
        if turn.approval:
            return self._approval_box(turn.approval)
        out: StyleAndTextTuples = []
        if turn.question:
            out.append(("class:approval", look.sign("diamond") + " " + tr("Kira ti fa una domanda") + "\n"))
            for entry in turn.question.get("questions", []):
                if entry.get("header"):
                    out.append(("class:key", rd.clean(entry["header"]) + "\n"))
                out.append(("", rd.clean(entry.get("question") or "") + "\n"))
                for index, option in enumerate(entry.get("options") or [], start=1):
                    if isinstance(option, dict):
                        out.append(("class:key", f"  {index}. "))
                        out.append(("", rd.clean(option.get("label") or "")))
                        if option.get("description"):
                            out.append(("class:status", "  " + rd.clean(option["description"])))
                        out.append(("", "\n"))
            out.append(("class:status", tr("Scrivi la risposta (o il numero della scelta) e premi Invio.")))
            if self.written_before:
                out.append(("class:status.warning", "\n" + tr("Il testo nel campo l'hai scritto prima della domanda: "
                                                               "Invio lo manderebbe come risposta.")))
        return out

    def _approval_box(self, approval: Json) -> StyleAndTextTuples:
        """The request in short (command, why, folder) in a rounded box, with the choices as keys."""
        armed = self.armed()
        options = self.decision_options()
        writing = bool(self.buffer.text.strip())
        width, height = self.width(), self._rows()
        key = (id(approval), self.asked, self.choice, armed, writing, width, height, current_language(),
               self.renderer.color)
        if self._decision_cache[0] == key:
            return self._decision_cache[1]
        letters = " · ".join(letter for _decision, letter, _label in options)
        # The box always fits above the status line: the rows give up lines first (Ctrl+O has
        # them all), then the notes that only explain. In a very low terminal the notes become
        # one line each (the yellow warning from the start below LOW_ROWS), the blank line goes,
        # and the rows after the command go too (the reason first), counted in «Altre N righe».
        # The choices, how to choose and the box's border stay.
        drawn = ""
        for level in range(SQUEEZES + TIGHTER + 1):
            squeeze, tighter = min(level, SQUEEZES), max(0, level - SQUEEZES)
            short = tighter >= 1
            rows, notes, cut = approval_summary(approval, width=width, squeeze=squeeze,
                                                short=short or height < LOW_ROWS, fewer=max(0, tighter - 2))
            if squeeze == SQUEEZES:
                notes = [note for note in notes if note[1] != rd.MUTED]
            if not armed:
                notes.append((tr("Le scelte si attivano tra un attimo.") if short else
                              tr("Leggi la richiesta: le scelte si attivano tra un attimo."), rd.MUTED))
            elif self.choice is None:
                notes.append((tr("Scegli: {letters} o ↑↓, poi Invio", letters=letters) if short else
                              tr("Scegli con {letters} o ↑↓, poi Invio · Esc interrompe", letters=letters),
                              rd.MUTED))
            else:
                notes.append((tr("Invio conferma la scelta") + ("" if short else " · " + tr("Esc interrompe")),
                              "bold"))
            if cut == 1:
                notes.append((tr("Un’altra riga: Ctrl+O") if short else tr("Un’altra riga: Ctrl+O la mostra."),
                              rd.MUTED))
            elif cut:
                notes.append((tr("Altre {count} righe: Ctrl+O", count=cut) if short else
                              tr("Altre {count} righe: Ctrl+O le mostra tutte.", count=cut), rd.MUTED))
            if writing and squeeze < SQUEEZES:
                notes.append((tr("Quello che stavi scrivendo resta nel campo."), rd.MUTED))
            box = self.renderer.decision(rows, [(letter, label, decision == self.choice)
                                                for decision, letter, label in options], notes,
                                         title=tr("Kira chiede un permesso"), gap=tighter < 2)
            self.renderer.width = width
            drawn = tidy(self.renderer.ansi(box)).rstrip("\n")
            if drawn.count("\n") + 1 <= height - 1:
                break
        fragments = to_formatted_text(ANSI(drawn))
        self._decision_cache = (key, fragments)
        return fragments

    def status_text(self) -> StyleAndTextTuples:
        """What Kira is doing, for how long, the month's quota; the keys that matter on the right."""
        workspace = self.workspace
        turn = workspace.active_turn
        width = self.width()
        t = self.moment()
        left: StyleAndTextTuples = []
        elastic = ""
        tail: StyleAndTextTuples = []
        hints = short = ""
        extras: list[StyleAndTextTuples] = []
        quota = workspace.month_used() if workspace.backend == "kira_cloud" else None
        quota_text = ("  ·  " + tr("quota del mese {percent} %", percent=round(quota))) if quota is not None else ""
        toast, toast_short, until = self.toast
        if time.monotonic() >= until:
            toast = ""
        if workspace.problem:
            left.append(("class:status.warning", rd.clean(workspace.problem)))
        elif turn is not None and turn.approval:
            left.append(("bold " + look.pulse(t), look.sign("diamond") + " "))
            left.append(("class:approval", tr("Kira aspetta la tua decisione")))
            hints = tr("lettera o ↑↓, poi Invio · Ctrl+O dettagli")
        elif turn is not None and turn.question:
            left.append(("bold " + look.pulse(t), look.sign("diamond") + " "))
            left.append(("class:approval", tr("Kira ti fa una domanda")))
            hints = tr("Invio risponde alla domanda · Esc interrompe")
        elif turn is not None or workspace.sending:
            for bar, color in look.wave(t):
                left.append((color, bar))
            left.append(("", "  "))
            elastic = turn.activity() if turn is not None else tr("Invio della richiesta…")
            started = turn.started if turn is not None and turn.started else workspace.started_at
            seconds = int(time.monotonic() - started) if started else 0
            if seconds:
                tail.append((MUTED_FG, f"  {seconds} s"))
            if quota is not None:
                # What Kira is doing comes first: the quota only where it fits, if need be short.
                extras = [[(MUTED_FG, " · " + tr("quota del mese {percent} %", percent=round(quota)))],
                          [(MUTED_FG, " · " + tr("quota {percent} %", percent=round(quota)))]]
            steering = (workspace.backend in STEERING_BACKENDS
                        and not (workspace.backend == "openai_api" and workspace.api_media))
            hints = tr("Esc interrompe · Invio manda indicazioni") if steering else tr("Esc interrompe")
            short = tr("Esc interrompe")
        else:
            permission = str(workspace.project.get("permission", "")) if workspace.project else ""
            if permission:
                left.append((PERMISSION_DOTS.get(permission, MUTED_FG), "● "))
                left.append(("#a8a8a8", permission_label(permission).split(" · ")[0]))
            if quota_text:
                left.append((MUTED_FG, quota_text))
            if self.attachments:
                count = len(self.attachments)
                left.append(("class:status.busy", "  ·  " + (tr("{count} immagini allegate", count=count)
                                                              if count > 1 else tr("1 immagine allegata"))))
            hints = tr("Invio invia · Alt+Invio a capo · / comandi")
            if toast:
                left = [("class:toast", toast)]
            elif self.buffer.selection_state is not None:
                hints, short = tr("Ctrl+C copia · Canc cancella · scrivi per sostituire"), tr("Ctrl+C copia")
            elif self.mouse_released and self.settings.mouse and self.mouse_possible:
                hints, short = tr("mouse al terminale · un tasto lo riporta al campo"), ""
        if toast and (turn is not None or workspace.sending):
            # While Kira works what she does stays on the left: «Copiato» takes the hints' place.
            hints, short, extras = toast, toast_short, []
        return fit_status(left, elastic, tail, (hints, short), width, t, extras)

    # -- application ----------------------------------------------------------------------------
    def _application(self) -> Application[Any]:
        workspace = self.workspace
        deciding = Condition(lambda: bool(workspace.active_turn and workspace.active_turn.approval))
        placeholder = ConditionalProcessor(
            AfterInput(lambda: tr("Scrivi a Kira…"), style="class:placeholder"),
            filter=Condition(lambda: not self.buffer.text))

        def border(left: str, right: str) -> Window:
            return Window(FormattedTextControl(lambda: [("class:frame", left + "─" * max(0, self.width() - 2) + right)]),
                          height=1)

        # The composer in a rounded box with a soft orange border. Every width is exact: prompt_toolkit
        # shares out flexible widths one column at a time, on every redraw.
        self._composer_top = border("╭", "╮")
        self._field_window = Window(editing.FieldControl(self.buffer, input_processors=[placeholder]),
                                    wrap_lines=True, width=lambda: max(1, self.width() - 6),
                                    height=Dimension(min=1, max=8), dont_extend_height=True)
        composer = HSplit([
            Window(height=1),
            self._composer_top,
            VSplit([
                Window(char="│", style="class:frame", width=1),
                Window(FormattedTextControl([("", " "), ("class:prompt", "› ")]), width=3),
                self._field_window,
                Window(char=" ", width=1),
                Window(char="│", style="class:frame", width=1),
            ]),
            border("╰", "╯"),
        ])
        narrow = Condition(self.narrow)
        body = HSplit([
            ConditionalContainer(Window(FormattedTextControl(self.live_text, show_cursor=False), wrap_lines=False,
                                        dont_extend_height=True), filter=Condition(lambda: bool(self.live_text()))),
            ConditionalContainer(Window(FormattedTextControl(self.running_text, show_cursor=False), wrap_lines=False,
                                        dont_extend_height=True), filter=Condition(lambda: bool(self.running_text()))),
            ConditionalContainer(Window(FormattedTextControl(self.decision_text), wrap_lines=True,
                                        dont_extend_height=True),
                                 filter=Condition(lambda: bool(workspace.active_turn and (
                                     workspace.active_turn.approval or workspace.active_turn.question)))),
            ConditionalContainer(Window(FormattedTextControl(self.sparks_text, show_cursor=False),
                                        dont_extend_height=True),
                                 filter=Condition(lambda: time.monotonic() < self.sparks_until)),
            ConditionalContainer(composer, filter=~deciding & ~narrow),
            ConditionalContainer(Window(FormattedTextControl(lambda: [("class:status.warning",
                                                                       tr("Allarga il terminale"))]),
                                        wrap_lines=True, dont_extend_height=True),
                                 filter=~deciding & narrow),
            # Suggestions open below the composer: an inline screen has no room above it.
            ConditionalContainer(CompletionsMenu(max_height=8, scroll_offset=1, display_arrows=True),
                                 filter=has_completions & ~deciding & ~narrow),
            Window(FormattedTextControl(self.status_text), height=1),
        ])
        options: dict[str, Any] = {}
        if self.output is not None:
            options["output"] = self.output
        # No periodic redraw: the ticker redraws while Kira works or waits, and only then.
        app: Application[Any] = Application(
            layout=Layout(body, focused_element=self.buffer),
            key_bindings=merge_key_bindings([load_key_bindings(), self._keys(deciding)]),
            style=STYLE, full_screen=False, erase_when_done=True, mouse_support=Condition(self.mouse_wanted),
            refresh_interval=None, min_redraw_interval=1 / 14, color_depth=prompt_color_depth(), **options)
        app.ttimeoutlen = escape_wait()
        app.timeoutlen = 0.4
        return app

    # -- the mouse and the clipboard ---------------------------------------------------------------
    def mouse_wanted(self) -> bool:
        """Whether the terminal reports clicks and drags to Kira now (prompt_toolkit follows it).

        Only with the composer on screen, and where Kira knows where the composer is: the
        terminal answers the cursor position requests, or Windows tells it directly.
        """
        if not (self.mouse_possible and self.settings.mouse) or self.mouse_released or self._deciding():
            return False
        return sys.platform == "win32" or self.app.renderer.cpr_support is not CPR_Support.NOT_SUPPORTED

    def give_mouse_back(self) -> None:
        """Closing, even from outside: the terminal never stays with its mouse reports on."""
        if self.mouse_possible and self.output is not None and self.app.renderer._mouse_support_enabled:
            with contextlib.suppress(Exception):
                self.output.disable_mouse_support()
                self.output.flush()

    def release_mouse(self) -> None:
        """The mouse goes back to the terminal: its wheel scrolls the history, dragging selects."""
        if not self.mouse_released:
            self.mouse_released = True
            self._dragging = False
            self.changed()

    def _after_key(self, _processor: object) -> None:
        """Any key but a mouse report takes the mouse back for the composer."""
        if self._mouse_key:
            self._mouse_key = False
        elif self.mouse_released:
            self.mouse_released = False
            self.changed()

    def _composer_area(self) -> tuple[int, int, int, int, int] | None:
        """(top of the composer's box, and the field's x, y, width, height) in the layout's rows."""
        screen = self.app.renderer._last_screen
        if screen is None:
            return None
        positions = screen.visible_windows_to_write_positions
        top, field = positions.get(self._composer_top), positions.get(self._field_window)
        if top is None or field is None:
            return None
        return top.ypos, field.xpos, field.ypos, field.width, field.height

    def mouse(self, data: str) -> object:
        """A click, a drag or the wheel, as the terminal reports it (``ESC [ < …``).

        The wheel and a click above the composer (the conversation) give the mouse back to
        the terminal. A drag that started in the field keeps selecting when it leaves it.
        """
        self._mouse_key = True
        report = editing.mouse_report(data)
        if report is None:
            return NotImplemented
        code, column, row, pressed = report
        if code & editing.WHEEL:
            self.release_mouse()
            return None
        if not self.mouse_wanted():
            return NotImplemented  # a late report: the mouse is the terminal's now
        try:
            row -= 1 + self.app.renderer.rows_above_layout
        except HeightIsUnknownError:
            return NotImplemented
        column -= 1
        area = self._composer_area()
        if area is None:
            return NotImplemented
        top, x, y, width, height = area
        inside = x <= column < x + width and y <= row < y + height
        if pressed and not code & editing.MOTION:
            if row < top or code & 3:
                # On the conversation, or another button (the terminal's paste): the terminal's.
                self.release_mouse()
                return None
            self._dragging = inside
        elif code & editing.MOTION and self._dragging and not inside:
            # Dragging out of the field: the selection goes on to its first or last line.
            if row < y:
                row, column = y, x
            elif row >= y + height:
                row, column = y + height - 1, x + width - 1
            else:
                column = min(max(column, x), x + width - 1)
        elif not pressed:
            self._dragging = False
        handler = self.app.renderer.mouse_handlers.mouse_handlers[row][column]
        return handler(editing.mouse_event(code, column, row, pressed))

    def say_briefly(self, text: str, short: str = "") -> None:
        """A short note on the status line («Copiato»), gone after a moment; ``short`` while Kira works."""
        self.toast = (text, short, time.monotonic() + TOAST_SECONDS)
        self.changed()
        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().call_later(TOAST_SECONDS + 0.05, self.changed)

    def copy_selection(self, *, cut: bool) -> None:
        """Ctrl+C and Ctrl+X on a selection: to the clipboard, and say honestly whether it is there.

        Copying leaves the field and its selection as they are, as in any text field: a second
        Ctrl+C copies again. Cutting takes the text away (Ctrl+Z or Ctrl+Y bring it back).
        """
        data = self.buffer.cut_selection() if cut else self.buffer.document.cut_selection()[1]
        self.app.clipboard.set_data(data)  # Ctrl+Y puts it back in the field
        text = data.text
        sent = False
        if look.sequences_allowed() and self.output is not None:
            self.output.write_raw(editing.osc52(text))
            self.output.flush()
            sent = True
        known = sent and editing.osc52_known()

        def done() -> None:
            if cut:
                self.say_briefly(tr("Tagliato: è negli appunti."), tr("Tagliato"))
            else:
                self.say_briefly(tr("Copiato negli appunti."), tr("Copiato"))

        async def tell() -> None:
            copied = bool(editing.clipboard_tools()) and await asyncio.to_thread(editing.system_copy, text)
            if copied:
                done()
            elif cut:
                self.say_briefly(tr("Tagliato: negli appunti solo se il terminale li gestisce; Ctrl+Y lo rimette.")
                                 if sent else tr("Qui non trovo gli appunti: Ctrl+Y rimette il testo tagliato."),
                                 tr("Tagliato · Ctrl+Y lo rimette"))
            elif sent:
                self.say_briefly(tr("Inviato al terminale: il testo è negli appunti solo se il terminale li gestisce."),
                                 tr("Copia inviata al terminale"))
            else:
                self.say_briefly(tr("Qui non trovo gli appunti: il testo non è stato copiato."),
                                 tr("Appunti non trovati"))

        if known:
            done()
        else:
            self.workspace.spawn(tell())

    def clear_field(self) -> None:
        """Ctrl+C without a selection: the field empties, and Ctrl+Z brings the text back.

        Like :meth:`Buffer.reset` (the newest line of the history, no suggestions), but the
        undo stack stays, with the text just taken away on top.
        """
        buffer = self.buffer
        buffer.save_to_undo_stack()
        undo = list(buffer._undo_stack)
        buffer.reset()
        buffer._undo_stack = undo

    def _moving(self) -> bool:
        workspace = self.workspace
        return (workspace.active_turn is not None or workspace.sending
                or time.monotonic() < self.sparks_until)

    async def _tick(self) -> None:
        """Redraw while Kira works or waits: 12 times a second with animations, else once a second."""
        while True:
            if not self._moving():
                self._wake.clear()
                await self._wake.wait()
                continue
            if self.inline_running and self.app.is_running:
                self.app.invalidate()
            await asyncio.sleep(1 / look.FRAMES_PER_SECOND if self.motion else 1.0)

    def _follow_tab(self) -> None:
        """The tab's title and progress ring follow what Kira does; a sound when a long job stops for you."""
        workspace = self.workspace
        turn = workspace.active_turn
        waiting = turn is not None and bool(turn.approval or turn.question)
        if turn is not None:
            now = time.monotonic()
            if self._worked_turn is not turn:
                self._worked_turn, self._worked_from = turn, turn.started or now
            if waiting and not self._waiting and turn.started and now - self._worked_from >= ALERT_SECONDS:
                self._alert()  # Kira worked a long time and now waits for a decision or an answer
            elif self._waiting and not waiting:
                self._worked_from = now  # decided: the time counts again from here
        self._waiting = waiting
        if waiting:
            self.signals.show(WAITING)
        elif turn is not None or workspace.sending:
            self.signals.show(BUSY)
        elif self.signals.state in {BUSY, WAITING}:
            self.signals.show(DONE)

    def _alert(self) -> None:
        if self.settings.alert:
            self.signals.bell()

    def _turn_end(self, turn: Turn, finale: RenderableType | None) -> None:
        """A turn seen here ended: the tab, the sound after a long job, the sparks and «Fatto»."""
        self._follow_tab()
        worked_from = self._worked_from if self._worked_turn is turn else turn.started
        worked = (turn.finished or time.monotonic()) - worked_from if turn.started else 0.0
        # Stopped by whoever uses Kira (Esc, Ctrl+C, the window): they are there, no sound.
        if turn.state != "cancelled" and worked >= ALERT_SECONDS:
            self._alert()
        self._worked_turn, self._waiting = None, False
        if finale is None:
            return
        if self.motion and self.inline_running:
            now = time.monotonic()
            self.finale = finale
            self.sparks_from, self.sparks_until = now, now + look.SPARKS_SECONDS
            self._wake.set()
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().call_later(look.SPARKS_SECONDS, self._finale_now, finale)
            return
        self.commit(finale)

    def _finale_now(self, finale: RenderableType) -> None:
        if self.finale is finale:
            self.finale = None
            self.sparks_until = 0.0
            self.commit(finale)
            self.changed()

    def _keys(self, deciding: Condition) -> KeyBindings:
        keys = KeyBindings()
        workspace = self.workspace
        typing = ~deciding

        @keys.add("enter", filter=typing & has_completions & Condition(
            lambda: self.buffer.complete_state is not None and self.buffer.complete_state.current_completion is not None))
        def _complete(event: KeyPressEvent) -> None:
            completion = self.buffer.complete_state.current_completion  # type: ignore[union-attr]
            self.buffer.apply_completion(completion)  # type: ignore[arg-type]

        @keys.add("enter", filter=typing)
        def _submit(event: KeyPressEvent) -> None:
            text = self.buffer.text
            if text.endswith("\\") and self.buffer.cursor_position == len(text):
                # A backslash at the end goes to a new line, as in many terminal tools.
                self.buffer.delete_before_cursor(1)
                self.buffer.insert_text("\n")
                return
            if not text.strip() and not self.attachments:
                return
            turn = workspace.active_turn
            if turn is not None and turn.question and (not self.armed() or self.written_before):
                # The question has only just appeared, the person was still typing, or the text was
                # written before the question (as guidance, say): not an answer until it is clear.
                self._typed()
                self.written_before = False
                workspace.problem = tr("Il testo nel campo diventa la risposta: premi di nuovo Invio per mandarlo.")
                return
            self.buffer.append_to_history()
            self.buffer.reset()
            workspace.spawn(self.submit(text))

        @keys.add("escape", "enter", filter=typing)
        @keys.add("c-j", filter=typing)
        def _newline(event: KeyPressEvent) -> None:
            self.buffer.insert_text("\n")

        @keys.add("escape", eager=False)
        def _escape(event: KeyPressEvent) -> None:
            selected = self.buffer.selection_state is not None
            self.buffer.exit_selection()
            if self.buffer.complete_state is not None:
                self.buffer.cancel_completion()
                return
            if workspace.active_turn is not None:
                workspace.spawn(workspace.cancel())
                workspace.problem = ""
                return
            if not selected:
                workspace.problem = ""

        # The composer as an ordinary text field: a selection (Shift and the arrows, or the mouse)
        # is copied, cut, deleted or replaced by what is typed or pasted.
        # Only with the field on screen: a selection never acts where it cannot be seen.
        selected = has_selection & typing

        @keys.add("c-c", filter=selected, eager=True)
        def _copy(event: KeyPressEvent) -> None:
            self.copy_selection(cut=False)

        @keys.add("c-x", filter=selected, eager=True)
        def _cut(event: KeyPressEvent) -> None:
            self.copy_selection(cut=True)

        @keys.add("delete", filter=selected)
        @keys.add("backspace", filter=selected)
        def _delete_selection(event: KeyPressEvent) -> None:
            self.buffer.cut_selection()

        @keys.add(Keys.BracketedPaste, filter=selected)
        def _paste_over(event: KeyPressEvent) -> None:
            self.buffer.cut_selection()
            self.buffer.insert_text(event.data.replace("\r\n", "\n").replace("\r", "\n"))

        def _shift_vertical(up: bool) -> None:
            # A line up or down; on the first or last line to the start or end, as in a text field.
            # Never the history of sent messages (that stays on ↑↓ without Shift).
            document = self.buffer.document
            move = document.get_cursor_up_position() if up else document.get_cursor_down_position()
            if not move:
                move = -document.cursor_position if up else len(document.text) - document.cursor_position
            if not move:
                return
            if self.buffer.selection_state is None:
                self.buffer.start_selection(selection_type=SelectionType.CHARACTERS)
                started = self.buffer.selection_state
                if started is not None:
                    started.enter_shift_mode()
            self.buffer.cursor_position += move
            state = self.buffer.selection_state
            if state is not None and self.buffer.cursor_position == state.original_cursor_position:
                self.buffer.exit_selection()

        keys.add("s-up", filter=typing)(lambda event: _shift_vertical(True))
        keys.add("s-down", filter=typing)(lambda event: _shift_vertical(False))

        @keys.add(Keys.Vt100MouseEvent)
        def _mouse(event: KeyPressEvent) -> object:
            return self.mouse(event.data)

        @keys.add("c-c", filter=~selected)
        def _interrupt(event: KeyPressEvent) -> None:
            turn = workspace.active_turn
            if turn is not None and (turn.approval or turn.question):
                # While Kira waits for a decision or an answer, Ctrl+C does what Esc does: it stops
                # her, which answers «cancel». The field (hidden during a decision) stays as it is.
                self.buffer.exit_selection()
                workspace.spawn(workspace.cancel())
                workspace.problem = ""
                return
            if self.buffer.text:
                self.clear_field()
                return
            if workspace.active_turn is not None:
                workspace.spawn(workspace.cancel())
                return
            if time.monotonic() - self.exit_armed < 2:
                event.app.exit(result="exit")
                return
            self.exit_armed = time.monotonic()
            workspace.problem = tr("Premi di nuovo Ctrl+C per uscire.")
            asyncio.get_running_loop().call_later(2, self._clear_problem)

        @keys.add("c-d", filter=Condition(lambda: not self.buffer.text))
        def _quit(event: KeyPressEvent) -> None:
            self.leave()

        # Ctrl+Z takes back the last change in the field, again and again (Ctrl+_ too, as in
        # prompt_toolkit). The terminal is in raw mode: Ctrl+Z is a key, it never suspends Kira.
        # It never touches decisions or what was sent (↑ brings that back): during a decision it
        # does nothing (prompt_toolkit would write the character into the hidden field).
        @keys.add("c-z")
        def _undo(event: KeyPressEvent) -> None:
            if not deciding():
                self.buffer.undo()

        # While a decision is on screen the composer is hidden and nothing typed decides it:
        # writing goes on in the field, a choice needs its key (or ↑↓) and then Enter, and keys
        # count only once the decision has been visible, without typing, for ARM_SECONDS.
        # A choice letter typed as the start of a word is not lost: the next key that writes puts it
        # into the field first. The details are behind Ctrl+O, not a letter.
        @keys.add("<any>", filter=deciding)
        def _writing(event: KeyPressEvent) -> None:
            if event.data and event.data.isprintable():
                self._release_choice_keys()
                self.buffer.insert_text(event.data)
            self._typed()

        @keys.add("delete", filter=deciding)
        def _delete_while_deciding(event: KeyPressEvent) -> None:
            # Writing in the hidden field: a character, never a selection that cannot be seen.
            self.buffer.exit_selection()
            self.buffer.delete(1)
            self._typed()

        @keys.add(Keys.BracketedPaste, filter=deciding)
        def _paste_while_deciding(event: KeyPressEvent) -> None:
            # Pasted text is writing: it goes into the field whole, and never decides.
            self._release_choice_keys()
            self.buffer.insert_text(event.data.replace("\r\n", "\n").replace("\r", "\n"))
            self._typed()

        @keys.add("c-h", filter=deciding)
        @keys.add("backspace", filter=deciding)
        def _erase(event: KeyPressEvent) -> None:
            if self.choice_keys:
                # Taking back a choice letter: the choice goes back to the one before, if any.
                self.choice_keys = self.choice_keys[:-1]
                self.choice = _chosen(self.choice_keys[-1:]) if self.choice_keys else None
                self.changed()
                return
            self.buffer.delete_before_cursor(1)
            self._typed()

        def _chosen(key: str) -> str | None:
            for index, (decision, letter, _label) in enumerate(self.decision_options(), start=1):
                if key.lower() in {letter, str(index)}:
                    return decision
            return None

        def _choose(event: KeyPressEvent) -> None:
            decision = _chosen(event.data) if self.armed() else None
            if decision is None:
                _writing(event)
                return
            self.choice = decision
            self.choice_keys += event.data
            self.changed()

        for key in sorted({"s", "y", "a", "n", "1", "2", "3", "S", "Y", "A", "N"}):
            keys.add(key, filter=deciding)(_choose)

        # Ctrl+O: during a decision its details; otherwise the tools of the last turn.
        @keys.add("c-o", filter=deciding)
        def _details(event: KeyPressEvent) -> None:
            self.open_panel("decision")

        @keys.add("c-o", filter=typing)
        def _tools(event: KeyPressEvent) -> None:
            self.open_panel("tools")

        def _move(step: int) -> None:
            self.choice_keys = ""
            if not self.armed():
                self._typed()
                return
            options = [decision for decision, _letter, _label in self.decision_options()]
            if self.choice not in options:
                self.choice = options[0] if step > 0 else options[-1]
            else:
                self.choice = options[(options.index(self.choice) + step) % len(options)]
            self.changed()

        keys.add("down", filter=deciding)(lambda event: _move(1))
        keys.add("up", filter=deciding)(lambda event: _move(-1))

        @keys.add("enter", filter=deciding)
        def _confirm(event: KeyPressEvent) -> None:
            if not self.armed() or self.choice is None:
                if self.armed():
                    workspace.problem = tr("Prima scegli con la lettera o con ↑↓, poi premi Invio.")
                self._typed()
                return
            decision, self.choice, self.choice_keys = self.choice, None, ""
            workspace.problem = ""
            workspace.spawn(workspace.approve(decision))
        return keys

    def leave(self) -> None:
        """Ctrl+D or /esci. While Kira works, the first one only warns: the turn would go on unseen."""
        workspace = self.workspace
        if workspace.active_turn is not None and time.monotonic() - self.exit_armed >= 3:
            self.exit_armed = time.monotonic()
            waiting = bool(workspace.active_turn.approval or workspace.active_turn.question)
            workspace.problem = (tr("Kira aspetta una tua risposta: se esci resta in attesa. Ripeti per uscire.")
                                 if waiting else
                                 tr("Kira sta lavorando e continua anche se esci. Ripeti per uscire."))
            asyncio.get_running_loop().call_later(3, self._clear_problem)
            self.changed()
            return
        if workspace.active_turn is not None:
            self.leaving_busy = True
        self.app.exit(result="exit")

    def _clear_problem(self) -> None:
        self.workspace.problem = ""
        self.changed()

    # -- requests ---------------------------------------------------------------------------------
    async def submit(self, text: str) -> None:
        workspace = self.workspace
        workspace.problem = ""
        turn = workspace.active_turn
        if turn is not None and turn.question:
            await workspace.answer(text)
            return
        parsed = commands.parse(text)
        if parsed is not None:
            name, argument = parsed
            await commands.run(self, name, argument, text)
        else:
            attachments = [str(item["id"]) for item in self.attachments]
            if await workspace.send(text, attachments=attachments):
                self.attachments = []
            elif workspace.backend == "openai_api" and workspace.api_media and not self.buffer.text:
                self.buffer.insert_text(text)
        # A temporary outage needs no change of model. Keep the original slash
        # command or text ready for a manual retry, unless typing has resumed.
        refusal = workspace.cloud_refusal
        if refusal is not None and refusal.code == "PROVIDER_UNAVAILABLE":
            workspace.cloud_refusal = None
            if not self.buffer.text:
                self.buffer.insert_text(refusal.draft)

    def open_panel(self, name: str, argument: str = "") -> None:
        """Leave the inline screen to show a full-screen panel, then come back."""
        self.result = (name, argument)
        if self.app.is_running:
            self.app.exit(result=self.result)

    async def run(self) -> None:
        """The inline screen until the person leaves; panels in between."""
        ticker = asyncio.ensure_future(self._tick())
        try:
            await self._run()
        finally:
            ticker.cancel()
            with contextlib.suppress(BaseException):
                await ticker
            if self.finale is not None:
                self.pending.append(self.finale)
                self.finale = None
            self.flush_now()

    async def _run(self) -> None:
        while True:
            self.flush_now()
            self.inline_running = True
            try:
                result = await self.app.run_async()
            finally:
                self.inline_running = False
            if result in {None, "exit"}:
                if self.leaving_busy:
                    self.workspace.say(tr("Kira continua a lavorare: la ritrovi con kira -c o nella finestra.")
                                       if window_available() else
                                       tr("Kira continua a lavorare: la ritrovi con kira -c."), "warning")
                break
            if isinstance(result, tuple):
                self.panel_open = True
                try:
                    await commands.panel(self, result[0], result[1])
                except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
                    self.workspace.say(error_text(exc, tr("Operazione non riuscita.")), "error")
                finally:
                    self.panel_open = False
        self.flush_now()


Json = dict[str, Any]


#: Controls that never reach the terminal from rendered text: C0 but tab, newline and ESC; DEL;
#: C1. \x01 and \x02 matter most: prompt_toolkit's ANSI() writes what is between them as it is.
UNSAFE_CONTROLS = re.compile(f"[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f{rd.DIRECTION}]")
#: An ESC that does not start a color (Rich writes only colors): one from a file, a page or an
#: answer, which could set the title, the clipboard or a link.
FOREIGN_ESCAPE = re.compile(r"\x1b(?!\[[0-9;:]*m)")
#: The spaces at the end of a line (before Rich's last colors): tried only from the first space of
#: a run, so a long run of spaces costs its length, not its square.
TRAILING_SPACES = re.compile(r"(?<! ) +((?:\x1b\[[0-9;]*m)*)$")


def tidy(text: str) -> str:
    """Rendered text, safe to show: no control sequence from outside, no padding at line ends.

    Everything shown (history, live area, decision, panels, Ctrl+O, the lines printed at the
    start) passes from here, so text from a model, a tool or a project cannot drive the
    terminal; the spaces Rich pads lines with go too (they would be copied).
    """
    text = FOREIGN_ESCAPE.sub("", UNSAFE_CONTROLS.sub("", text))
    return "\n".join(TRAILING_SPACES.sub(r"\1", line) for line in text.split("\n"))


def escape_wait() -> float:
    """How long an ESC waits for the rest of its sequence before it counts as the Esc key.

    Over ``ssh`` the pieces of a sequence (an arrow, a mouse report) can arrive apart: a
    longer wait keeps them together, at the price of a slightly slower Esc.
    """
    return 0.25 if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY") else 0.08


def terminal_output() -> Output | None:
    """prompt_toolkit's output for this terminal (None without one: the default is used)."""
    from prompt_toolkit.output.defaults import create_output

    try:
        return create_output()
    except Exception:  # noqa: BLE001 - no console (a pipe, a service): prompt_toolkit decides later
        return None


def prompt_color_depth() -> ColorDepth | None:
    """The colors prompt_toolkit writes: none with NO_COLOR, else what the terminal says it shows."""
    if os.environ.get("PROMPT_TOOLKIT_COLOR_DEPTH"):
        return None
    return {"none": ColorDepth.DEPTH_1_BIT, "16": ColorDepth.DEPTH_4_BIT, "256": ColorDepth.DEPTH_8_BIT,
            "truecolor": ColorDepth.DEPTH_24_BIT}[look.color_depth()]


def _width(parts: StyleAndTextTuples) -> int:
    return sum(get_cwidth(text) for _style, text, *_rest in parts)


def _cut(parts: StyleAndTextTuples, room: int) -> StyleAndTextTuples:
    """The fragments that fit in ``room`` columns, with «…» where they were cut."""
    if _width(parts) <= room:
        return parts
    out: StyleAndTextTuples = []
    used = 0
    for style, text, *_rest in parts:
        for char in text:
            width = get_cwidth(char)
            if used + width > room - 1:
                out.append(("", "…"))
                return out
            out.append((style, char))
            used += width
    return out


def fit_status(left: StyleAndTextTuples, elastic: str, tail: StyleAndTextTuples, choices: tuple[str, str],
               width: int, moment: float, extras: list[StyleAndTextTuples] | None = None) -> StyleAndTextTuples:
    """One status line that never wraps: the long hint, else the short one, else none; then the
    activity is shortened.

    ``extras`` (the quota, long then short) come after the whole activity and a hint, never in
    their place: without room for them the line is drawn as if they were not there.
    """
    room = width - 1
    need = _width(left) + _width(tail) + get_cwidth(elastic)
    for hint in choices:
        for extra in extras or []:
            if hint and need + _width(extra) + get_cwidth(hint) + 2 <= room:
                return fit_status(left, elastic, tail + extra, (hint, ""), width, moment)
    fixed = _width(left) + _width(tail)
    hints = ""
    for index, candidate in enumerate(choices):
        need = get_cwidth(elastic) if index == 0 else min(get_cwidth(elastic), 16)
        if candidate and fixed + need + get_cwidth(candidate) + 2 <= room:
            hints = candidate
            break
    hint_width = get_cwidth(hints) + 2 if hints else 0
    keep_hints = bool(hints)
    available = room - fixed - (hint_width if keep_hints else 0)
    parts: StyleAndTextTuples = list(left)
    if elastic:
        if available < 8 and tail:
            tail, available = [], available + _width(tail)
        text = elastic if get_cwidth(elastic) <= available else elastic[:max(1, available - 1)] + "…"
        parts.extend(look.fragments(text, look.flowing(len(text), moment, speed=0.35), bold=True))
    parts.extend(tail)
    parts = _cut(parts, room)
    if keep_hints:
        parts.append(("", " " * max(2, room - _width(parts) - get_cwidth(hints))))
        parts.append((MUTED_FG, hints))
    return parts


def _home(path: str) -> str:
    """A folder with ~ for the home folder, as people write it."""
    with contextlib.suppress(ValueError, RuntimeError, OSError):
        home = str(Path.home())
        if path == home or path.startswith(home + os.sep):
            return "~" + path[len(home):]
    return path


#: How many times a decision's box gives up lines to fit the screen (the last time, its notes too).
SQUEEZES = 6
#: Then, in a very low terminal: short notes, no blank line, without the reason, without the next row.
TIGHTER = 4
#: Below these rows the yellow warning of a decision is one short line from the start.
LOW_ROWS = 12


def approval_summary(approval: Json, *, width: int | None = None, squeeze: int = 0, short: bool = False,
                     fewer: int = 0) -> tuple[list[tuple[str, RenderableType]], list[tuple[str, str]], int]:
    """A request in a few rows (what, why, where), notes, and how many lines only Ctrl+O shows.

    The rows come from the fields providers use (a command, its reason, its folder; the
    page and action of Kira's browser). A request without them shows the start of the
    request itself, as the window does. With ``width`` (the terminal's) every row's limit
    counts the lines as drawn in the box: a long path folds onto more lines, never cut
    without «…» and the note. ``squeeze`` lowers the limits (the command's last) so that
    the box fits a low screen; ``fewer`` leaves out that many rows after the first (the
    reason first, then from the last), counted with the lines only Ctrl+O shows.

    The values come from outside: control sequences are taken away before they are drawn,
    so nothing in the box can hide or color a part of the request; every invisible format
    character (direction, zero width…) is shown as a yellow mark like ‹U+202E›, so that what
    will run is what is seen. A yellow note says so (``short``: in one short line).
    """
    import shlex

    #: (label, text, style, at most this many drawn lines, the command: it gives up lines last)
    raw: list[tuple[str, str, str, int, bool]] = []
    notes: list[tuple[str, str]] = []
    hidden = marked = False

    def add(label: str, value: str, style: str, limit: int, firm: bool = False) -> None:
        nonlocal hidden, marked
        value, invisible = rd.show_invisible(value)
        marked = marked or invisible
        hidden = hidden or rd.has_controls(value)
        raw.append((label, rd.clean(value), style, limit, firm))

    command = approval.get("command")
    if isinstance(command, list) and all(isinstance(part, str) for part in command):
        command = Receipts._shell_script(command) or shlex.join(command)
    if isinstance(command, str) and command.strip():
        add(tr("Comando"), Receipts._shown(command.strip()), "bold cyan", 3, firm=True)
    elif str(approval.get("method", "")).startswith("item/fileChange"):
        add(tr("Cosa"), tr("Modifica dei file"), "bold", 1)
    kind = approval.get("kind")
    if kind in {"browser_action", "browser_manual_login"}:
        action = approval.get("action") or approval.get("tool") or approval.get("name")
        if isinstance(action, (str, int, float)) and str(action):
            add(tr("Azione"), str(action), "bold", 2)
        for key, label in (("url", tr("Indirizzo")), ("target", tr("Su"))):
            value = approval.get(key)
            if isinstance(value, str) and value:
                add(label, value, "", 2)
        notes.append((rd.clean(approval_description(approval)[0].split("\n\n")[0]), rd.MUTED))
    reason = approval.get("reason") or approval.get("description")
    if isinstance(reason, str) and reason.strip():
        add(tr("Perché"), reason.strip(), "", 4)
    folder = approval.get("cwd")
    if isinstance(folder, str) and folder:
        add(tr("Cartella"), _home(folder), "grey70", 2)
    if not raw:
        details = {key: value for key, value in approval.items() if key not in {"approval_id", "allow_always"}}
        add(tr("Richiesta"), rd.json_text(details, indent=2, default=str) if details else "", "", 6)
    if hidden or marked:
        if short:
            warning = (tr("Caratteri tolti e segnati: Ctrl+O") if hidden and marked else
                       tr("Caratteri di controllo tolti: Ctrl+O") if hidden else
                       tr("Caratteri invisibili segnati: Ctrl+O"))
        else:
            warning = (tr("La richiesta contiene caratteri di controllo, qui tolti, e caratteri invisibili, "
                          "segnati in giallo: Ctrl+O la mostra com’è.") if hidden and marked else
                       tr("La richiesta contiene caratteri di controllo, qui tolti: Ctrl+O la mostra com’è.")
                       if hidden else
                       tr("La richiesta contiene caratteri invisibili, segnati in giallo: Ctrl+O la mostra com’è."))
        notes.insert(0, (warning, rd.WARNING))
    cut = 0
    # In a very low terminal: without the reason first, then without the last rows (never the first).
    order = [index for index, entry in enumerate(raw) if entry[0] == tr("Perché") and index]
    order += [index for index in reversed(range(1, len(raw))) if index not in order]
    before = max(cell_len(label) for label, *_rest in raw)
    for index in sorted(order[:fewer], reverse=True):
        cut += len(drawn_lines(raw[index][1], max(4, width - 4 - before - 2) if width else None))
        del raw[index]
    # The box: border and padding (4 columns), the labels, the gap between the two columns (2).
    labels = max(cell_len(label) for label, *_rest in raw)
    room = max(4, width - 4 - labels - 2) if width else None
    rows: list[tuple[str, RenderableType]] = []
    for label, value, style, limit, firm in raw:
        # The command gives up its lines last, after every other row is down to one.
        limit = max(1, limit - (max(0, squeeze - 3) if firm else squeeze))
        lines = drawn_lines(value, room)
        if len(lines) > limit:
            cut += len(lines) - limit
            last = lines[limit - 1]
            while room is not None and last and cell_len(last) > room - 1:
                last = last[:-1]
            value = "\n".join([*lines[:limit - 1], last + "…"])
        shown = Text(value, style=style, overflow="fold")
        if marked:
            shown.highlight_regex(rd.INVISIBLE_MARK, f"bold {rd.WARNING}")
        rows.append((label, shown))
    return rows, notes, cut


def drawn_lines(value: str, width: int | None) -> list[str]:
    """``value`` as the lines drawn in a column ``width`` wide: words wrap, longer ones fold."""
    if width is None:
        return value.splitlines() or [""]
    from rich.console import Console

    console = Console(width=width, color_system=None, legacy_windows=False)
    return [line.plain for line in Text(value, overflow="fold").wrap(console, width, overflow="fold")]


def approval_description(approval: Json, *, limit: int | None = None) -> tuple[str, int]:
    """What the approval is about, with the window's explanation for Kira's browser.

    With ``limit`` the details stop after that many lines; the second value is how many
    lines were left out (d shows them all).
    """

    kind = approval.get("kind")
    if kind == "browser_action" and approval.get("tool") == "computer.act":
        explanation = tr("Computer di Kira chiede di agire sulla pagina osservata. Controlla l’azione e il suo obiettivo prima di consentirla. Se la schermata cambia, Kira deve osservarla di nuovo.")
    elif kind == "browser_action":
        explanation = tr("Kira chiede di interagire con questa pagina. Un clic o l’inserimento di testo può inviare informazioni al sito o modificare dati. Controlla l’azione e consenti solo se corrisponde alla tua richiesta.")
    elif kind == "browser_manual_login":
        explanation = tr("Completa l’accesso manualmente nel browser integrato di Kira. Inserisci le credenziali solo sul sito, mai nella chat. Premi Ho finito per restituire il controllo a Kira, oppure Mantieni il controllo per continuare da solo.")
    else:
        explanation = ""
    # The same details as the window's dialog: the whole request, or for Kira's browser its action.
    if explanation:
        details = {key: approval[key] for key in ("tool", "name", "action", "url", "arguments", "target",
                                                  "persistent") if key in approval}
    else:
        details = {key: value for key, value in approval.items() if key not in {"approval_id", "allow_always"}}
    shown = rd.json_text(details, indent=2, default=str, invisible=True) if details else ""
    lines = shown.splitlines()
    cut = 0
    if limit is not None and len(lines) > limit:
        cut = len(lines) - limit
        shown = "\n".join(lines[:limit]) + "\n…"
    return "\n\n".join(part for part in (explanation, shown) if part), cut


def can_always(workspace: Workspace, approval: Json) -> bool:
    """The window offers «always» only for its own browser actions (Workspace.approvalCanAlways)."""
    return (approval.get("allow_always") is True and approval.get("kind") == "browser_action"
            and approval.get("tool") in {"browser.click", "browser.type", "browser.press", "computer.act"}
            and bool(workspace.session))


class Packed:
    """Parts on one line with «  ·  » between them; a part that does not fit starts a new line."""

    def __init__(self, parts: list[Text]):
        self.parts = [part for part in parts if part.plain]

    def __rich_console__(self, console: Any, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        line = Text()
        for part in self.parts:
            if part.cell_len > width:
                part = part.copy()
                part.truncate(width - 1)
                part.append("…")
            if line.plain and line.cell_len + 5 + part.cell_len > width:
                yield line
                line = Text()
            if line.plain:
                line.append("  ·  ", style="grey42")
            line.append_text(part)
        if line.plain:
            yield line


def short_folder(path: str, width: int) -> str:
    """A long folder shortened from the left («…/sito/pagine»), so that it never wraps.

    Measured in columns: a wide character (漢, 🐕) takes two, and the end (the project's own
    folder) is what stays.
    """
    shown = _home(path)
    if cell_len(shown) <= width:
        return shown
    kept, used = [], 1
    for char in reversed(shown):
        used += cell_len(char)
        if used > width:
            break
        kept.append(char)
    return "…" + "".join(reversed(kept))


class Header:
    """K i r a   T e r m i n a l, the project with provider and model, the folder with the
    permission's dot, and a line from orange to violet."""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def __rich_console__(self, console: Any, options: ConsoleOptions) -> RenderResult:
        from kira.terminal.texts import backend_label

        workspace = self.workspace
        width = options.max_width
        title = "K i r a   T e r m i n a l" if width >= 30 else "Kira Terminal"
        yield look.text(title, look.flowing(len(title), 0.0), bold=True)
        parts: list[Text] = []
        project = rd.clean(workspace.project.get("name") or "")
        if project:
            name = tr("progetto «{name}»", name=project)
            if workspace.from_parent:
                name += " " + tr("(cartella madre)")
            parts.append(Text(name, style="bold"))
        if workspace.backend:
            parts.append(Text(backend_label(workspace.backend)))
            if workspace.model:
                parts.append(Text("Kira Eco" if workspace.model == ECO_MODEL and workspace.backend == "kira_cloud"
                                  else rd.clean(workspace.model_label()), style=look.hexc(look.AMBER)))
        yield Packed(parts)
        where: list[Text] = []
        root = rd.clean(workspace.project.get("root") or "")
        if root:
            where.append(Text(short_folder(root, width - 24 if width > 48 else width), style=rd.MUTED))
        permission = str(workspace.project.get("permission") or "")
        if permission:
            where.append(Text.assemble(("● ", PERMISSION_DOTS.get(permission, rd.MUTED)),
                                       (permission_label(permission).split(" · ")[0], "grey62")))
        yield Packed(where)
        yield look.gradient("━" * min(width, 64), look.ACCENT, look.VIOLET, bold=False)
        yield Text("")


def header(workspace: Workspace) -> RenderableType:
    """The first lines: Kira Terminal, the project, the provider and model, the folder and permission."""
    return Header(workspace)


def history_path(workspace: Workspace) -> Path | None:
    state = workspace.connection.paths.state
    try:
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = state / "terminal-history"
        if not path.exists():
            path.touch(mode=0o600)
        os.chmod(path, 0o600)
        return path
    except OSError:
        return None
