"""Kira Terminal's composer as an ordinary text field, the mouse, the clipboard and the clean start.

Without a service: the keys go through prompt_toolkit's own input, the mouse reports and the
sequences are checked on their own. The same things against the service are in
test_terminal_live.py.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.mouse_events import MouseButton, MouseEventType, MouseModifier
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.output.vt100 import Vt100_Output

from kira.terminal import app as terminal_app
from kira.terminal import commands, editing, look, render, settings
from kira.terminal.app import TerminalUI
from kira.ui import text


@pytest.fixture(autouse=True)
def italian(monkeypatch):
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    text.use_language("it")
    for name in ("NO_COLOR", "KIRA_TERMINAL_ANIMATIONS", "WT_SESSION", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)
    yield
    text.use_language("it")


def vt100(rows=24, columns=80):
    stream = io.StringIO()
    return Vt100_Output(stream, lambda: Size(rows=rows, columns=columns), term="xterm-256color"), stream


# -- the mouse -------------------------------------------------------------------------------------
def test_kira_asks_the_terminal_for_clicks_and_drags_never_for_every_movement():
    output, stream = vt100()
    assert editing.drag_only_mouse(output)
    output.enable_mouse_support()
    output.flush()
    sent = stream.getvalue()
    assert "\x1b[?1000h" in sent and "\x1b[?1002h" in sent and "\x1b[?1006h" in sent
    assert "1003h" not in sent
    output.disable_mouse_support()
    output.flush()
    assert all(f"\x1b[?{mode}l" in stream.getvalue() for mode in (1000, 1002, 1003, 1006))
    # The old Windows console API (and no terminal at all): the mouse stays the console's.
    assert not editing.drag_only_mouse(DummyOutput())
    assert not editing.drag_only_mouse(None)


@pytest.mark.parametrize(("data", "expected"), [
    ("\x1b[<0;12;3M", (0, 12, 3, True)),        # left button down (SGR)
    ("\x1b[<0;12;3m", (0, 12, 3, False)),       # released
    ("\x1b[<32;14;3M", (32, 14, 3, True)),      # dragging with the left button
    ("\x1b[<64;5;1M", (64, 5, 1, True)),        # the wheel
    ("\x1b[<2;5;1M", (2, 5, 1, True)),          # right button
    ("\x1b[32;12;3M", (0, 12, 3, True)),        # urxvt
    ("\x1b[M" + chr(32) + chr(44) + chr(35), (0, 12, 3, True)),  # the classic encoding
    ("\x1b[M" + chr(35) + chr(44) + chr(35), (3, 12, 3, False)),
    ("\x1b[<x;1;1M", None),
])
def test_mouse_reports_are_read_in_every_encoding(data, expected):
    assert editing.mouse_report(data) == expected


def test_a_report_becomes_prompt_toolkits_event():
    down = editing.mouse_event(0, 3, 1, True)
    assert (down.event_type, down.button, down.position.x, down.position.y) == (
        MouseEventType.MOUSE_DOWN, MouseButton.LEFT, 3, 1)
    drag = editing.mouse_event(32 | editing.SHIFT, 4, 1, True)
    assert drag.event_type is MouseEventType.MOUSE_MOVE and MouseModifier.SHIFT in drag.modifiers
    assert editing.mouse_event(0, 3, 1, False).event_type is MouseEventType.MOUSE_UP


# -- the clipboard --------------------------------------------------------------------------------
def test_osc52_carries_the_text_and_only_windows_terminal_is_known_to_take_it(monkeypatch):
    sequence = editing.osc52("città ✓")
    assert sequence.startswith("\x1b]52;c;") and sequence.endswith("\x07")
    assert base64.b64decode(sequence[7:-1]).decode() == "città ✓"
    assert not editing.osc52_known()
    monkeypatch.setenv("WT_SESSION", "1")
    assert editing.osc52_known()


def test_the_desktops_own_tools_copy_and_say_whether_it_worked(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(editing.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    assert editing.clipboard_tools() == []  # no desktop: nothing to call
    assert not editing.system_copy("x")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    assert [tool[0] for tool in editing.clipboard_tools()] == ["/usr/bin/wl-copy", "/usr/bin/xclip", "/usr/bin/xsel"]
    calls = []

    def run(command, **options):
        calls.append((command, options["input"]))
        assert options["stdout"] is editing.subprocess.DEVNULL  # the tool stays to serve the clipboard
        return SimpleNamespace(returncode=1 if command[0].endswith("wl-copy") else 0)

    monkeypatch.setattr(editing.subprocess, "run", run)
    assert editing.system_copy("ciao")
    assert calls == [(["/usr/bin/wl-copy"], b"ciao"), (["/usr/bin/xclip", "-selection", "clipboard"], b"ciao")]
    monkeypatch.setattr(editing.subprocess, "run", lambda command, **options: SimpleNamespace(returncode=1))
    assert not editing.system_copy("ciao")


# -- the clean start ----------------------------------------------------------------------------------
def test_the_clean_start_pushes_the_screen_into_the_history_and_starts_at_the_top():
    output, stream = vt100(rows=6)
    assert editing.clean_start(output)
    assert stream.getvalue() == "\n" * 6 + "\x1b[H"
    output, stream = vt100(rows=6)
    assert editing.clean_start(output, erase_lines=2)
    assert stream.getvalue() == "\x1b[2A\r\x1b[J" + "\n" * 6 + "\x1b[H"
    assert not editing.clean_start(DummyOutput())


def test_the_header_comes_first_and_the_screen_is_cleaned_just_before_it(tmp_path):
    ui = TerminalUI(workspace(tmp_path), render.Renderer(width=60, color=False), None)  # type: ignore[arg-type]
    output, stream = vt100(rows=5, columns=60)
    ui.output = output  # type: ignore[assignment]
    ui.commit(render.Renderer.dim("Progetto creato"))
    assert ui.holding and ui.pending  # said before the header: it waits
    ui.begin(render.Renderer.dim("INTESTAZIONE"), clean=True, erase_lines=2)
    ui.flush_now()
    written = stream.getvalue()
    assert written.startswith("\x1b[2A\r\x1b[J\n\n\n\n\n\x1b[H")
    assert written.index("INTESTAZIONE") < written.index("Progetto creato")
    ui.commit(render.Renderer.dim("dopo"))
    ui.flush_now()
    assert stream.getvalue().count("\x1b[H") == 1  # only once
    plain = TerminalUI(workspace(tmp_path), render.Renderer(width=60, color=False), None)  # type: ignore[arg-type]
    output, stream = vt100(rows=5, columns=60)
    plain.output = output  # type: ignore[assignment]
    plain.begin(render.Renderer.dim("INTESTAZIONE"), clean=False)
    plain.flush_now()
    assert "\x1b[H" not in stream.getvalue() and "\n\n\n" not in stream.getvalue()


# -- the composer and its keys ----------------------------------------------------------------------
def workspace(tmp_path, **extra):
    tasks = []

    def spawn(work):
        tasks.append(asyncio.ensure_future(work))
        return tasks[-1]

    said: list[str] = []
    return SimpleNamespace(
        say=lambda text, level="info": said.append(text), connection=SimpleNamespace(paths=SimpleNamespace(config=tmp_path)), project={
            "name": "sito", "root": str(tmp_path), "permission": "read_only", "id": "p"}, from_parent=False,
        backend="ollama", model="modello", model_label=lambda: "Modello", problem="", active_turn=None,
        sending=False, started_at=0.0, month_used=lambda: None, turn_end=None, session={}, spawn=spawn,
        tasks=tasks, cancelled=0, said=said, **extra)


def type_keys(tmp_path, monkeypatch, keys: list[str | object], *, start: str = "", busy: bool = False):
    """The composer with ``start`` in it, after ``keys``: (ui, the cancellations of the turn).

    A key that is not a string is called with the ui instead (a decision arriving, say).
    """
    monkeypatch.setattr(terminal_app, "terminal_output", lambda: DummyOutput())
    space = workspace(tmp_path)

    async def cancel():
        space.cancelled += 1

    async def approve(decision):
        space.decided.append(decision)

    space.cancel, space.approve, space.decided = cancel, approve, []
    if busy:
        space.active_turn = SimpleNamespace(approval=None, question=None, started=0.0, live=lambda: [],
                                            running=lambda: [], activity=lambda: "Sto rispondendo…")

    async def scenario():
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            ui = TerminalUI(space, render.Renderer(width=80, color=False), None)  # type: ignore[arg-type]
            ui.buffer.insert_text(start)
            ui.app.timeoutlen = ui.app.ttimeoutlen = 0.05
            running = asyncio.ensure_future(ui.app.run_async())
            await asyncio.sleep(0.1)
            for key in keys:
                if isinstance(key, str):
                    pipe.send_text(key)
                else:
                    key(ui)  # type: ignore[operator]
                await asyncio.sleep(0.15)
            ui.app.exit()
            await running
            for task in space.tasks:
                await task
            return ui

    return asyncio.run(scenario()), space


TEXT = "Scrivi una funzione che saluta"
SHIFT_HOME, SHIFT_LEFT, CTRL_SHIFT_LEFT = "\x1b[1;2H", "\x1b[1;2D", "\x1b[1;6D"


def test_typing_replaces_a_selection_made_with_shift_and_the_arrows(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "parla"], start=TEXT)
    assert ui.buffer.text == "Scrivi una funzione che parla"
    ui, _ = type_keys(tmp_path, monkeypatch, [SHIFT_LEFT, SHIFT_LEFT, "\x1b[3~"], start=TEXT)
    assert ui.buffer.text == "Scrivi una funzione che salu"  # Canc deletes the selection
    ui, _ = type_keys(tmp_path, monkeypatch, [SHIFT_HOME, "\x7f"], start=TEXT)
    assert ui.buffer.text == ""  # and so does Backspace


def test_pasting_replaces_the_selection(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x1b[200~risponde\r\nsempre\x1b[201~"], start=TEXT)
    assert ui.buffer.text == "Scrivi una funzione che risponde\nsempre"


def test_shift_up_selects_to_the_start_and_never_opens_the_history(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, ["\x1b[1;2A", "X"], start=TEXT)
    assert ui.buffer.text == "X"
    ui, _ = type_keys(tmp_path, monkeypatch, ["\x1b[1;2A", "Y"], start="uno\ndue")
    assert ui.buffer.text == "unoY"  # a line up, as in a text field


def test_ctrl_c_copies_a_selection_and_otherwise_clears_the_field(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x03"], start=TEXT)
    assert ui.buffer.text == TEXT and ui.app.clipboard.get_data().text == "saluta"
    # No terminal here and no desktop tool: nothing promises that the text was copied.
    assert "non è stato copiato" in ui.toast[0]
    ui, _ = type_keys(tmp_path, monkeypatch, ["\x03"], start=TEXT)
    assert ui.buffer.text == ""


def test_ctrl_x_cuts_and_ctrl_y_puts_it_back(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x18"], start=TEXT)
    assert ui.buffer.text == "Scrivi una funzione che " and "Ctrl+Y" in ui.toast[0]
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x18", "\x19"], start=TEXT)
    assert ui.buffer.text == TEXT


def test_esc_takes_the_selection_away_and_still_stops_kira(tmp_path, monkeypatch):
    ui, space = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x1b"], start=TEXT)
    assert ui.buffer.selection_state is None and ui.buffer.text == TEXT and space.cancelled == 0
    # While Kira works: Ctrl+C on a selection copies and does not stop her; Esc does both.
    ui, space = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x03"], start=TEXT, busy=True)
    assert space.cancelled == 0 and ui.buffer.text == TEXT
    ui, space = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x1b"], start=TEXT, busy=True)
    assert space.cancelled == 1 and ui.buffer.selection_state is None
    ui, space = type_keys(tmp_path, monkeypatch, ["\x03"], start="", busy=True)
    assert space.cancelled == 1  # without a selection Ctrl+C stops her, as before


def test_a_selection_shows_its_keys_on_the_status_line(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT], start=TEXT)
    ui.width = lambda: 100  # type: ignore[method-assign]
    line = "".join(fragment[1] for fragment in ui.status_text())
    assert "Ctrl+C copia · Canc cancella · scrivi per sostituire" in line
    ui.width = lambda: 40  # type: ignore[method-assign]
    assert "Ctrl+C copia" in "".join(fragment[1] for fragment in ui.status_text())


# -- the mouse in the composer ----------------------------------------------------------------------
def test_copying_says_copied_only_when_it_is_known(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal_app, "terminal_output", lambda: DummyOutput())
    monkeypatch.setattr(look, "sequences_allowed", lambda stream=None: True)
    monkeypatch.setattr(editing, "clipboard_tools", lambda: [])

    async def copy(windows_terminal: bool):
        if windows_terminal:
            monkeypatch.setenv("WT_SESSION", "1")
        else:
            monkeypatch.delenv("WT_SESSION", raising=False)
        space = workspace(tmp_path)
        ui = TerminalUI(space, render.Renderer(width=80, color=False), None)  # type: ignore[arg-type]
        output, stream = vt100()
        ui.output = output  # type: ignore[assignment]
        ui.buffer.insert_text("ciao mondo")
        ui.buffer.cursor_position = 5
        ui.buffer.start_selection()
        ui.buffer.cursor_position = 10
        ui.copy_selection(cut=False)
        for task in space.tasks:
            await task
        return ui.toast[0], stream.getvalue()

    said, sent = asyncio.run(copy(True))
    assert said == "Copiato negli appunti." and editing.osc52("mondo") in sent
    said, sent = asyncio.run(copy(False))
    assert "solo se il terminale li gestisce" in said and editing.osc52("mondo") in sent


def test_the_mouse_is_kiras_only_with_the_composer_on_screen_and_the_setting_on(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal_app, "terminal_output", lambda: vt100()[0])
    monkeypatch.setattr(look, "sequences_allowed", lambda stream=None: True)
    space = workspace(tmp_path)
    ui = TerminalUI(space, render.Renderer(width=80, color=False), None)  # type: ignore[arg-type]
    assert ui.mouse_possible
    ui.app.renderer.cpr_support = terminal_app.CPR_Support.SUPPORTED
    assert ui.mouse_wanted()
    # The wheel: the terminal gets the mouse; any key but a mouse report takes it back.
    assert ui.mouse("\x1b[<64;3;3M") is None and ui.mouse_released and not ui.mouse_wanted()
    ui._mouse_key = True
    ui._after_key(None)
    assert ui.mouse_released  # a mouse report is not a key
    ui._after_key(None)
    assert not ui.mouse_released and ui.mouse_wanted()
    # A decision hides the composer: the mouse goes to the terminal.
    space.active_turn = SimpleNamespace(approval={"command": "ls"}, question=None)
    assert not ui.mouse_wanted()
    space.active_turn = None
    # /mouse no: always the terminal's, saved for the next starts.
    commands.switch_setting(ui, "mouse", "no")
    assert not ui.mouse_wanted() and space.said[-1].startswith("Mouse spento")
    assert json.loads((tmp_path / settings.FILE).read_text()) == {"mouse": False}
    assert not settings.TerminalSettings(tmp_path).mouse
    commands.switch_setting(ui, "mouse", "sì")
    assert ui.mouse_wanted() and settings.TerminalSettings(tmp_path).mouse
    # A terminal that does not answer where the cursor is: Kira could not tell where the field is.
    ui.app.renderer.cpr_support = terminal_app.CPR_Support.NOT_SUPPORTED
    if sys.platform != "win32":
        assert not ui.mouse_wanted()


def test_mouse_is_a_command_in_both_languages():
    assert commands.parse("/mouse no") == ("mouse", "no")
    assert ("/mouse", "Mouse nel campo di testo: acceso o spento") in commands.matching("mou")


# -- fifth check: Ctrl+C keeps the selection, Ctrl+Z, a decision, pasting, the clipboard's time ---------
CTRL_C, CTRL_Z, DELETE = "\x03", "\x1a", "\x1b[3~"


def test_ctrl_c_twice_on_a_selection_leaves_the_field_and_the_selection_as_they_are(tmp_path, monkeypatch):
    for busy in (False, True):
        ui, space = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, CTRL_C, CTRL_C], start=TEXT, busy=busy)
        assert ui.buffer.text == TEXT and ui.app.clipboard.get_data().text == "saluta"
        assert ui.buffer.selection_state is not None and space.cancelled == 0
        assert ui.buffer.document.selection_range() == (len(TEXT) - len("saluta"), len(TEXT))
    # Cutting still takes the text away.
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x18"], start=TEXT)
    assert ui.buffer.text == "Scrivi una funzione che " and ui.buffer.selection_state is None


def test_ctrl_c_empties_the_field_and_ctrl_z_brings_it_back_step_by_step(tmp_path, monkeypatch):
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_C, CTRL_Z], start=TEXT)
    assert ui.buffer.text == TEXT
    ui, _ = type_keys(tmp_path, monkeypatch, ["uno due", CTRL_C, CTRL_Z, CTRL_Z])
    assert ui.buffer.text == "uno du"  # more than one step back
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_SHIFT_LEFT, "\x18", CTRL_Z], start=TEXT)
    assert ui.buffer.text == TEXT  # a cut too
    # Ctrl+_ (prompt_toolkit's own) still undoes; an empty field with nothing to undo stays empty.
    ui, _ = type_keys(tmp_path, monkeypatch, ["ab", "\x1f"])
    assert ui.buffer.text == "a"
    ui, _ = type_keys(tmp_path, monkeypatch, [CTRL_Z, CTRL_Z])
    assert ui.buffer.text == ""


def _decision_arrives(ui):
    ui.workspace.active_turn = SimpleNamespace(approval={"approval_id": "d", "command": "rm -rf build"},
                                               question=None, started=0.0, live=lambda: [], running=lambda: [],
                                               activity=lambda: "")
    ui.decision_text()  # drawn: the decision is on screen


def test_a_decision_takes_the_fields_selection_away(tmp_path, monkeypatch):
    """With the field hidden, Canc, Ctrl+C and Ctrl+X never act on a selection that cannot be seen."""
    ui, space = type_keys(tmp_path, monkeypatch, [SHIFT_HOME, _decision_arrives], start="ciao mondo")
    assert ui.buffer.selection_state is None and ui.buffer.text == "ciao mondo"

    def select_again(ui):
        ui.buffer.cursor_position = 0
        ui.buffer.start_selection()
        ui.buffer.cursor_position = 4

    for key in (DELETE, "\x18"):
        ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, select_again, key], start="ciao mondo")
        # «ciao» stays: at most the character at the cursor goes (Canc writes in the hidden field).
        assert ui.buffer.text in {"ciao mondo", "ciaomondo"} and not ui.toast[0], (key, ui.buffer.text)
    ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, select_again, CTRL_C], start="ciao mondo")
    assert not ui.toast[0] and ui.app.clipboard.get_data().text == ""  # nothing copied
    # Ctrl+C stops Kira as Esc does, and leaves the hidden field as it is.
    assert ui.buffer.text == "ciao mondo" and space.decided == [] and space.cancelled == 1
    # Ctrl+Z writes nothing into the hidden field and decides nothing.
    ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, CTRL_Z], start="ciao")
    assert ui.buffer.text == "ciao" and space.decided == []


def test_text_pasted_during_a_decision_goes_into_the_field_and_never_decides(tmp_path, monkeypatch):
    def armed(ui):
        ui.armed_at = 0.0

    paste = "\x1b[200~s\r\nriga due\rtre\x1b[201~"
    ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, armed, paste])
    assert ui.buffer.text == "s\nriga due\ntre" and ui.choice is None
    assert ui.armed_at > 0  # pasting is writing: the wait of a second starts again
    ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, armed, "s", paste, "\r"])
    assert ui.buffer.text == "ss\nriga due\ntre" and space.decided == []  # the letter was writing too


def test_the_clipboard_tools_have_one_time_limit_and_only_full_paths(tmp_path, monkeypatch):
    import os
    import time

    monkeypatch.setattr(sys, "platform", "linux")
    tools = tmp_path / "strumenti"
    tools.mkdir()
    for name in ("wl-copy", "xclip", "xsel"):
        (tools / name).write_text("#!/bin/sh\nexec sleep 30\n")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tools))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(editing, "CLIPBOARD_SECONDS", 0.6)
    assert len(editing.clipboard_tools()) == 3
    started = time.monotonic()
    assert not editing.system_copy("ciao")
    assert time.monotonic() - started < 1.5  # all three together, not 0.6 s each
    # An empty entry in PATH is the current folder: a project's «xclip» there is never run.
    monkeypatch.chdir(tools)
    monkeypatch.setenv("PATH", os.pathsep + str(tmp_path / "nessuna"))
    assert editing.clipboard_tools() == []


def test_over_ssh_a_sequence_waits_longer_for_its_pieces(tmp_path, monkeypatch):
    for name in ("SSH_CONNECTION", "SSH_TTY"):
        monkeypatch.delenv(name, raising=False)
    assert terminal_app.escape_wait() == 0.08
    monkeypatch.setenv("SSH_TTY", "/dev/pts/3")
    assert terminal_app.escape_wait() == 0.25
    monkeypatch.delenv("SSH_TTY")
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 50000 10.0.0.1 22")
    monkeypatch.setattr(terminal_app, "terminal_output", lambda: DummyOutput())
    ui = TerminalUI(workspace(tmp_path), render.Renderer(width=80, color=False), None)  # type: ignore[arg-type]
    assert ui.app.ttimeoutlen == 0.25


def test_the_field_is_there_down_to_twenty_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal_app, "terminal_output", lambda: DummyOutput())
    ui = TerminalUI(workspace(tmp_path), render.Renderer(width=80, color=False), None)  # type: ignore[arg-type]
    for columns, narrow in ((24, False), (20, False), (19, True), (8, True)):
        ui.columns = lambda columns=columns: columns  # type: ignore[method-assign]
        assert ui.narrow() is narrow and ui.width() == max(20, columns)


def _question_arrives(ui):
    ui.workspace.active_turn = SimpleNamespace(approval=None, question={"request_id": "q", "text": "Quale?"},
                                               started=0.0, live=lambda: [], running=lambda: [],
                                               activity=lambda: "")


def test_ctrl_c_during_a_decision_or_a_question_does_what_esc_does(tmp_path, monkeypatch):
    """It stops Kira (the decision is answered «cancel») and never touches the field."""
    for arrives in (_decision_arrives, _question_arrives):
        ui, space = type_keys(tmp_path, monkeypatch, [arrives, CTRL_C], start="sistema anche il css")
        assert space.cancelled == 1 and space.decided == [], arrives
        assert ui.buffer.text == "sistema anche il css", arrives
        ui, esc = type_keys(tmp_path, monkeypatch, [arrives, "\x1b"], start="sistema anche il css")
        assert (esc.cancelled, esc.decided, ui.buffer.text) == (1, [], "sistema anche il css"), arrives
        # With an empty field too: one Ctrl+C stops her, it never counts towards leaving.
        ui, space = type_keys(tmp_path, monkeypatch, [arrives, CTRL_C, CTRL_C])
        assert space.cancelled == 2 and "Ctrl+C" not in space.problem, arrives
    # Letters, Backspace and Canc during a decision are still writing in the hidden field.
    ui, space = type_keys(tmp_path, monkeypatch, [_decision_arrives, "ab", "\x7f", DELETE], start="x")
    assert ui.buffer.text == "xa" and space.cancelled == 0 and space.decided == []
    # Without a decision nothing changes: Ctrl+C empties the field while Kira works.
    ui, space = type_keys(tmp_path, monkeypatch, [CTRL_C], start="testo", busy=True)
    assert ui.buffer.text == "" and space.cancelled == 0
