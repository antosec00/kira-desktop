"""Kira Terminal's screen: the conversation inline, the composer and a status line below.

The conversation is written into the terminal's normal history. Only the composer, the
status line and the block Kira is still writing are redrawn. Panels (chats, projects,
model, quota, permissions, providers, help) open full screen and close with Esc.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from prompt_toolkit.application import Application, run_in_terminal
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, ThreadedCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, has_completions
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent, merge_key_bindings
from prompt_toolkit.key_binding.defaults import load_key_bindings
from prompt_toolkit.layout import ConditionalContainer, Dimension, FormattedTextControl, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.shortcuts import print_formatted_text
from prompt_toolkit.styles import Style
from rich.console import Group, RenderableType
from rich.text import Text

from kira.backends.kira_cloud import ECO_MODEL
from kira.domain.contracts import KiraError
from kira.domain.mentions import detect_composer_token, search_universal_mentions
from kira.terminal import commands
from kira.terminal import render as rd
from kira.terminal.connection import error_text
from kira.terminal.texts import permission_label
from kira.terminal.workspace import Workspace
from kira.ui.text import current_language, tr

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
STYLE = Style.from_dict({
    "prompt": f"bold {rd.ACCENT}",
    "placeholder": "#808080",
    "status": "#808080",
    "status.busy": rd.ACCENT,
    "status.warning": rd.WARNING,
    "rule": "#808080",
    "approval": f"bold {rd.WARNING}",
    "choice": f"bold {rd.ACCENT}",
    "key": "bold",
    "completion-menu": "bg:#303030 #d0d0d0",
    "completion-menu.completion.current": f"bg:{rd.ACCENT} #000000",
    "completion-menu.meta.completion": "bg:#303030 #909090",
    "completion-menu.meta.completion.current": f"bg:{rd.ACCENT} #000000",
})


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
        self._live_cache: tuple[int, int, int, str] = (-1, 0, 0, "")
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

    # -- output -----------------------------------------------------------------------------
    def commit(self, renderable: RenderableType) -> None:
        """A finished block for the terminal's history; printed above the composer."""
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
        elif not self.inline_running and not getattr(self, "panel_open", False):
            self.flush_now()

    def width(self) -> int:
        with contextlib.suppress(Exception):
            return max(30, self.app.output.get_size().columns)
        return 80

    def flush_now(self) -> None:
        if not self.pending:
            return
        blocks, self.pending = self.pending, []
        self.renderer.width = self.width()
        text = "".join(tidy(self.renderer.ansi(block)) for block in blocks)
        print_formatted_text(ANSI(text), end="", style=STYLE)

    def changed(self) -> None:
        self.version += 1
        if self.inline_running:
            self.app.invalidate()

    # -- what is drawn ------------------------------------------------------------------------
    def live_ansi(self) -> str:
        width = self.width()
        rows = self._rows()
        turn = self.workspace.active_turn
        limit = max(3, rows - self._composer_height() - 4)
        key = (self.version, width, limit)
        if self._live_cache[:3] == key:
            return self._live_cache[3]
        parts = turn.live() if turn is not None else []
        text = ""
        if parts:
            self.renderer.width = width
            text = rd.bounded_tail(tidy(self.renderer.ansi(Group(*parts))), limit)
        self._live_cache = (*key, text)
        return text

    def _rows(self) -> int:
        with contextlib.suppress(Exception):
            return int(self.app.output.get_size().rows)
        return 24

    def _composer_height(self) -> int:
        return min(8, self.buffer.document.line_count)

    def live_text(self) -> Any:
        return ANSI(self.live_ansi())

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
        out: StyleAndTextTuples = []
        if turn.approval:
            description, cut = approval_description(turn.approval, limit=DETAIL_LINES)
            out.append(("class:approval", tr("Decisione richiesta") + "\n"))
            out.append(("", description.rstrip() + "\n"))
            if cut:
                out.append(("class:status", tr("Altre {count} righe: Ctrl+O le mostra tutte.", count=cut) + "\n"))
            for decision, letter, label in self.decision_options():
                chosen = decision == self.choice
                out.append(("class:choice" if chosen else "", ("› " if chosen else "  ") + label))
                out.append(("class:status", f"  {letter}\n"))
            letters = " · ".join(letter for _decision, letter, _label in self.decision_options())
            if not self.armed():
                out.append(("class:status", tr("Leggi la richiesta: le scelte si attivano tra un attimo.")))
            elif self.choice is None:
                out.append(("class:status", tr("Scegli con {letters} o ↑↓, poi Invio · Esc interrompe",
                                               letters=letters)))
            else:
                out.append(("class:key", tr("Invio conferma la scelta")))
                out.append(("class:status", " · " + tr("Esc interrompe")))
            if self.buffer.text.strip():
                out.append(("class:status", "\n" + tr("Quello che stavi scrivendo resta nel campo.")))
        elif turn.question:
            out.append(("class:approval", tr("Kira ti fa una domanda") + "\n"))
            for entry in turn.question.get("questions", []):
                if entry.get("header"):
                    out.append(("class:key", str(entry["header"]) + "\n"))
                out.append(("", str(entry.get("question") or "") + "\n"))
                for index, option in enumerate(entry.get("options") or [], start=1):
                    if isinstance(option, dict):
                        out.append(("class:key", f"  {index}. "))
                        out.append(("", str(option.get("label") or "")))
                        if option.get("description"):
                            out.append(("class:status", "  " + str(option["description"])))
                        out.append(("", "\n"))
            out.append(("class:status", tr("Scrivi la risposta (o il numero della scelta) e premi Invio.")))
            if self.written_before:
                out.append(("class:status.warning", "\n" + tr("Il testo nel campo l'hai scritto prima della domanda: "
                                                               "Invio lo manderebbe come risposta.")))
        return out

    def status_text(self) -> StyleAndTextTuples:
        workspace = self.workspace
        turn = workspace.active_turn
        out: StyleAndTextTuples = []
        width = self.width()
        hints = ""
        if workspace.problem:
            out.append(("class:status.warning", workspace.problem))
        elif turn is not None or workspace.sending:
            frame = SPINNER[int(time.monotonic() * 10) % len(SPINNER)]
            label = turn.activity() if turn is not None else tr("Invio della richiesta…")
            seconds = int(time.monotonic() - workspace.started_at) if workspace.started_at else 0
            out.append(("class:status.busy", f"{frame} {label}"))
            if seconds:
                out.append(("class:status", f" · {seconds} s"))
            # While a decision or a question waits, Enter confirms or answers it: it sends no guidance.
            if turn is not None and turn.approval:
                hints = tr("Esc interrompe")
            elif turn is not None and turn.question:
                hints = tr("Invio risponde alla domanda · Esc interrompe")
            else:
                hints = (tr("Esc interrompe · Invio manda indicazioni") if workspace.backend in STEERING
                         else tr("Esc interrompe"))
        else:
            out.append(("class:status", permission_label(str(workspace.project.get("permission", "")))
                        if workspace.project else ""))
            if self.attachments:
                out.append(("class:status.busy", " · " + tr("{count} immagini allegate", count=len(self.attachments))
                            if len(self.attachments) > 1 else " · " + tr("1 immagine allegata")))
            hints = tr("Invio invia · Alt+Invio a capo · / comandi")
        used = sum(len(text) for _style, text, *_ in out)
        if hints and used + len(hints) + 4 <= width:
            out.append(("", " " * (width - used - len(hints) - 1)))
            out.append(("class:status", hints))
        return out

    # -- application ----------------------------------------------------------------------------
    def _application(self) -> Application[Any]:
        workspace = self.workspace
        deciding = Condition(lambda: bool(workspace.active_turn and workspace.active_turn.approval))
        placeholder = ConditionalProcessor(
            AfterInput(lambda: tr("Scrivi a Kira…"), style="class:placeholder"),
            filter=Condition(lambda: not self.buffer.text))
        composer = VSplit([
            Window(FormattedTextControl([("class:prompt", "› ")]), width=2, dont_extend_width=True),
            Window(BufferControl(self.buffer, input_processors=[placeholder]), wrap_lines=True,
                   height=Dimension(min=1, max=8)),
        ])
        body = HSplit([
            Window(FormattedTextControl(self.live_text, show_cursor=False), wrap_lines=False,
                   dont_extend_height=True),
            ConditionalContainer(Window(FormattedTextControl(self.decision_text), wrap_lines=True,
                                        dont_extend_height=True),
                                 filter=Condition(lambda: bool(workspace.active_turn and (
                                     workspace.active_turn.approval or workspace.active_turn.question)))),
            Window(height=1, char="─", style="class:rule"),
            ConditionalContainer(composer, filter=~deciding),
            # Suggestions open below the composer: an inline screen has no room above it.
            ConditionalContainer(CompletionsMenu(max_height=8, scroll_offset=1, display_arrows=True),
                                 filter=has_completions & ~deciding),
            Window(FormattedTextControl(self.status_text), height=1),
        ])
        root = body
        app: Application[Any] = Application(
            layout=Layout(root, focused_element=self.buffer),
            key_bindings=merge_key_bindings([load_key_bindings(), self._keys(deciding)]),
            style=STYLE, full_screen=False, erase_when_done=True, mouse_support=False,
            refresh_interval=0.25, min_redraw_interval=0.04,
            color_depth=ColorDepth.DEPTH_1_BIT if rd.no_color() else None)
        app.ttimeoutlen = 0.08
        app.timeoutlen = 0.4
        return app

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
            if self.buffer.complete_state is not None:
                self.buffer.cancel_completion()
                return
            if workspace.active_turn is not None:
                workspace.spawn(workspace.cancel())
                workspace.problem = ""
                return
            workspace.problem = ""

        @keys.add("c-c")
        def _interrupt(event: KeyPressEvent) -> None:
            if self.buffer.text:
                self.buffer.reset()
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

        @keys.add("c-o", filter=deciding)
        def _details(event: KeyPressEvent) -> None:
            self.open_panel("decision")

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
            return
        attachments = [str(item["id"]) for item in self.attachments]
        if await workspace.send(text, attachments=attachments):
            self.attachments = []

    def open_panel(self, name: str, argument: str = "") -> None:
        """Leave the inline screen to show a full-screen panel, then come back."""
        self.result = (name, argument)
        if self.app.is_running:
            self.app.exit(result=self.result)

    async def run(self) -> None:
        """The inline screen until the person leaves; panels in between."""
        while True:
            self.flush_now()
            self.inline_running = True
            try:
                result = await self.app.run_async()
            finally:
                self.inline_running = False
            if result in {None, "exit"}:
                if self.leaving_busy:
                    self.workspace.say(tr("Kira continua a lavorare: la ritrovi con kira -c o nella finestra."),
                                       "warning")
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


STEERING = frozenset({"openai_chatgpt", "ollama", "deepseek_account", "google_cloud", "openrouter",
                      "kira_cloud", "openai_compatible", "claude_api", "kira_local"})
Json = dict[str, Any]


def tidy(text: str) -> str:
    """Rendered text without the spaces Rich pads lines with (they would be copied too)."""
    import re

    return "\n".join(re.sub(r" +((?:\x1b\[[0-9;]*m)*)$", r"\1", line) for line in text.split("\n"))


def approval_description(approval: Json, *, limit: int | None = None) -> tuple[str, int]:
    """What the approval is about, with the window's explanation for Kira's browser.

    With ``limit`` the details stop after that many lines; the second value is how many
    lines were left out (d shows them all).
    """
    import json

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
    shown = json.dumps(details, ensure_ascii=False, indent=2, default=str) if details else ""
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


def header(workspace: Workspace) -> RenderableType:
    """The first lines: Kira Terminal, the project, the provider and model, the month's quota."""
    project = str(workspace.project.get("name") or "")
    parts = [Text("Kira Terminal", style=f"bold {rd.ACCENT}")]
    if project:
        name = tr("progetto «{name}»", name=project)
        if workspace.from_parent:
            name += " " + tr("(cartella madre)")
        parts.append(Text(name))
    if workspace.backend:
        from kira.terminal.texts import backend_label

        parts.append(Text(backend_label(workspace.backend)))
        if workspace.model:
            parts.append(Text("Kira Eco" if workspace.model == ECO_MODEL and workspace.backend == "kira_cloud"
                              else workspace.model_label()))
    line = Text(" ")
    for index, part in enumerate(parts):
        if index:
            line.append(" · ", style=rd.MUTED)
        line.append_text(part)
    rows: list[RenderableType] = [line]
    used = workspace.month_used() if workspace.backend == "kira_cloud" else None
    if used is not None:
        rows.append(Text(" " + tr("Quota del mese") + f" {round(used)}%", style=rd.MUTED))
    if workspace.project.get("root"):
        rows.append(Text(" " + str(workspace.project["root"]), style=rd.MUTED))
    rows.append(Text(""))
    return Group(*rows)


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
