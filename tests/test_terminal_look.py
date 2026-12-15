"""Kira Terminal's look («Vivace») and the ideas that go with it, without a service.

What is drawn (header, messages, reasoning, tools, changes, the closing line, decisions),
the status line, the tab's title and progress, the sound after a long job, the settings,
and the modes without effects (NO_COLOR, animations off, narrow and plain terminals).
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from kira.terminal import chat, look, render, settings, signals
from kira.terminal.app import Header, TerminalUI, approval_summary, fit_status, tidy
from kira.terminal.render import strip_ansi
from rich.cells import cell_len
from kira.terminal.texts import ago
from kira.ui import text


@pytest.fixture(autouse=True)
def italian(monkeypatch):
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    text.use_language("it")
    for name in ("NO_COLOR", "KIRA_TERMINAL_ANIMATIONS", "WT_SESSION", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)
    yield
    text.use_language("it")


def events(*items):
    return [{"seq": index, "type": kind, "payload": payload} for index, (kind, payload) in enumerate(items, 1)]


def run_turn(items, *, width=80, color=False):
    renderer = render.Renderer(width=width, color=color)
    out: list[str] = []
    turn = chat.Turn({"id": "r1", "state": "queued"}, renderer, lambda block: out.append(renderer.ansi(block)),
                     own_prompt="Sistema il link")
    turn.root = "/progetti/sito"
    for event in events(*items):
        turn.receive(event)
    return turn, tidy("".join(out))


BEFORE = "".join(f"riga {index}\n" for index in range(1, 21))
AFTER = BEFORE.replace("riga 3\n", "riga tre\n").replace("riga 15\n", "riga quindici\n")
TOOLS = [
    ("message.user", {"content": "Sistema il link"}),
    ("reasoning.summary.completed", {"item_id": "t", "content": "**Controllo il file**\n\n" + "\n".join(
        f"Pensiero {index}." for index in range(1, 10))}),
    ("tool.started", {"tool_id": "1", "name": "read_file", "arguments": {"path": "pagina.txt"}}),
    ("tool.completed", {"tool_id": "1", "name": "read_file",
                        "result": {"ok": True, "path": "/progetti/sito/pagina.txt", "content": BEFORE}}),
    ("tool.started", {"tool_id": "2", "name": "run_command",
                      "arguments": {"argv": ["bash", "-lc", "grep -n riga pagina.txt | head -3 && echo fine"],
                                    "description": "Cerca le righe"}}),
    ("tool.completed", {"tool_id": "2", "name": "run_command",
                        "result": {"ok": True, "exit_code": 0, "stdout": "1:riga 1\n2:riga 2\n3:riga 3\nfine\n"}}),
    ("tool.started", {"tool_id": "3", "name": "write_file",
                      "arguments": {"path": "pagina.txt", "content": AFTER, "expected_sha256": "x"}}),
    ("tool.completed", {"tool_id": "3", "name": "write_file",
                        "result": {"ok": True, "path": "/progetti/sito/pagina.txt"}}),
    ("message.completed", {"item_id": "b", "content": "Fatto."}),
    ("run.state", {"state": "completed"}),
]


def test_tools_are_one_row_each_with_a_short_result_and_ctrl_o_has_the_rest():
    turn, output = run_turn(TOOLS)
    rows = output.splitlines()
    read = next(line for line in rows if "Lettura del file" in line)
    command = next(line for line in rows if "Cerca le righe" in line)
    assert read.startswith("├ ✓ Lettura del file pagina.txt") and read.endswith("20 righe")
    assert command.startswith("├ ✓ Cerca le righe") and command.endswith("4 righe")
    assert "grep -n riga pagina.txt" in command
    # The output of the command is not in the conversation, only behind Ctrl+O.
    assert "1:riga 1" not in output
    # The changes: numbered, the first lines only, the rest with Ctrl+O.
    assert "3  - riga 3" in output and "3  + riga tre" in output
    assert "… 1 altra riga · Ctrl+O" in output and "16    riga 16" not in output
    # The reasoning: its label, a few lines, the rest with Ctrl+O.
    assert "▏ Ragionamento · Controllo il file" in output and "Pensiero 6." in output
    assert "Pensiero 7." not in output and "altre 3 righe · Ctrl+O" in output
    details = strip_ansi(render.Renderer(width=100, color=False).ansi(turn.details()))
    assert "Comando: grep -n riga pagina.txt | head -3 && echo fine" in details
    assert "1:riga 1" in details and "fine" in details
    assert "15  + riga quindici" in details and "Pensiero 9." in details


def test_a_browser_that_is_not_installed_is_said_in_italian_with_the_command_to_install_it():
    failed = [
        ("tool.started", {"tool_id": "1", "name": "browser.search", "arguments": {"query": "kira desktop"}}),
        ("tool.completed", {"tool_id": "1", "name": "browser.search", "result": {"ok": False, "error": {
            "code": "BROWSER_NOT_INSTALLED",
            "message": "Install Kira's browser with kira-desktop browser-install for the selected profile"}}}),
        ("tool.started", {"tool_id": "2", "name": "browser.search", "arguments": {"query": "kira desktop"}}),
        ("tool.completed", {"tool_id": "2", "name": "browser.search", "result": {"ok": False, "error": {
            "code": "BROWSER_UNAVAILABLE", "message": "The isolated browser could not start"}}}),
        ("run.state", {"state": "completed"}),
    ]
    _turn, output = run_turn(failed, width=200)
    assert ("Il browser di Kira non è installato in questo profilo: installalo una volta con "
            "kira-desktop browser-install, poi riprova.") in output
    assert "Install Kira's browser" not in output
    assert "BROWSER_UNAVAILABLE: The isolated browser could not start" in output  # another cause: literal


def test_a_tool_at_work_moves_below_the_tree_and_nowhere_else():
    renderer = render.Renderer(width=80, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    for event in events(("tool.started", {"tool_id": "1", "name": "read_file", "arguments": {"path": "a.txt"}}),
                        ("tool.completed", {"tool_id": "1", "name": "read_file",
                                            "result": {"ok": True, "content": "x\n"}}),
                        ("tool.started", {"tool_id": "2", "name": "list_files", "arguments": {"path": "src"}})):
        turn.receive(event)
    live = strip_ansi(renderer.ansi(*turn.live()))
    assert "Lettura del file" in live and "Elenco" not in live
    assert [label for label, _target, _code in turn.running()] == ["Elenco dei file"]


@pytest.mark.parametrize("width", [40, 44, 50, 56, 60])
def test_nothing_wraps_badly_between_40_and_60_columns(width, tmp_path):
    _turn, output = run_turn(TOOLS, width=width)
    workspace = fake_workspace(tmp_path, root="/srv/progetti/clienti/un-progetto-dal-nome-lungo/sottocartella")
    renderer = render.Renderer(width=width, color=False)
    header = tidy(renderer.ansi(Header(workspace)))
    finale = tidy(renderer.ansi(render.Renderer.finale(42, 3, 12.4)))
    rows, notes, _cut = approval_summary({"command": "rm -rf build", "reason": "Pulisco la cartella build",
                                          "cwd": "/tmp/sito"})
    decision = tidy(renderer.ansi(renderer.decision(rows, [("s", "Consenti una volta", True), ("n", "Rifiuta", False)],
                                                    notes, title="Kira chiede un permesso")))
    for block in (output, header, finale, decision):
        for line in block.splitlines():
            assert len(line) <= width, (width, line)
    assert "━" * min(width, 64) in header
    assert "…" in header  # the long folder is shortened, not wrapped


def test_the_header_names_project_provider_model_folder_and_permission(tmp_path):
    workspace = fake_workspace(tmp_path, root="/progetti/sito")
    output = tidy(render.Renderer(width=100, color=False).ansi(Header(workspace)))
    lines = output.splitlines()
    assert lines[0] == "K i r a   T e r m i n a l"
    assert lines[1] == "progetto «sito»  ·  Kira Cloud  ·  Modello di prova"
    assert lines[2] == "/progetti/sito  ·  ● Sola lettura"
    assert lines[3] == "━" * 64


def test_without_color_nothing_is_colored_and_the_choice_still_shows(monkeypatch):
    _turn, output = run_turn(TOOLS, color=False)
    assert "\x1b[" not in output
    renderer = render.Renderer(width=60, color=False)
    box = renderer.ansi(renderer.decision([], [("s", "Consenti una volta", True)], [], title="Kira chiede un permesso"))
    assert "\x1b[" not in box and "› s Consenti una volta" in box
    monkeypatch.setenv("NO_COLOR", "1")
    assert look.color_depth() == "none"


@pytest.mark.parametrize(("environment", "depth"), [
    ({"TERM": "xterm-256color"}, "256"), ({"TERM": "xterm"}, "16"), ({"TERM": "linux"}, "16"),
    ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, "truecolor"), ({"TERM": "dumb"}, "none"),
    ({"TERM": "xterm-256color", "NO_COLOR": "1"}, "none")])
def test_colors_follow_what_the_terminal_says_it_shows(monkeypatch, environment, depth):
    if sys.platform == "win32" and depth in {"16", "256"}:
        pytest.skip("Windows consoles take 24-bit colors")
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert look.color_depth() == depth
    # 256 and 16 colors: Rich writes only colors of that palette.
    renderer = render.Renderer(width=80)
    output = renderer.ansi(render.Renderer.finale(3, 1, None), renderer.diff("@@ -1 +1 @@\n-a\n+b"))
    if depth in {"256", "16"}:
        assert "38;2;" not in output and "48;2;" not in output
    if depth == "none":
        assert "\x1b[3" not in output


def fake_workspace(tmp_path, *, root="/progetti/sito", backend="kira_cloud", permission="read_only", used=12.4,
                   turn=None):
    return SimpleNamespace(
        connection=SimpleNamespace(paths=SimpleNamespace(config=tmp_path)), project={
            "name": "sito", "root": root, "permission": permission, "id": "p"}, from_parent=False,
        backend=backend, model="modello", model_label=lambda: "Modello di prova", problem="", active_turn=turn,
        sending=False, started_at=0.0, month_used=lambda: used, turn_end=None, session={})


def status(ui, width=80):
    ui.width = lambda: width  # type: ignore[method-assign]
    return "".join(fragment[1] for fragment in ui.status_text())


def test_the_status_line_says_what_kira_does_for_how_long_and_the_quota(tmp_path):
    renderer = render.Renderer(width=80, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    turn.receive(events(("tool.started", {"tool_id": "1", "name": "read_file",
                                          "arguments": {"path": "contatti.html"}}))[0])
    turn.started = time.monotonic() - 12
    workspace = fake_workspace(tmp_path, turn=turn)
    ui = TerminalUI(workspace, renderer, None)  # type: ignore[arg-type]
    busy = status(ui)
    # At 80 columns with Kira Cloud, what Kira does is whole; the quota only where it fits.
    assert busy[:10].strip(look.BARS) == "" and "Sta leggendo: contatti.html  12 s" in busy
    assert "12 s · quota 12 %" in busy and busy.rstrip().endswith("Esc interrompe")
    assert "Sta leggendo: contatti.html  12 s · quota del mese 12 %" in status(ui, 100)
    assert status(ui, 120).rstrip().endswith("Esc interrompe · Invio manda indicazioni")
    turn.receive(events(("tool.started", {"tool_id": "2", "name": "run_command", "arguments": {
        "argv": ["npm", "run", "build", "--", "--watch"], "description": "Costruisce il sito di prova"}}))[0])
    longer = status(ui)
    activity = turn.activity()
    assert activity in longer and longer.rstrip().endswith("Esc interrompe") and len(longer) <= 79, longer
    assert "quota 12 %" in longer or "quota" not in longer
    narrow = status(ui, 40)
    assert len(narrow) <= 39 and "Sta leggendo" in narrow and "indicazioni" not in narrow
    # Waiting for a decision: a slow heartbeat and the keys.
    turn.approval = {"approval_id": "a", "command": "rm -rf build"}
    assert status(ui).startswith("◆ Kira aspetta la tua decisione")
    assert "lettera o ↑↓, poi Invio · Ctrl+O dettagli" in status(ui)
    # At rest: the permission's dot and name, the quota only with Kira Cloud.
    workspace.active_turn = None
    assert status(ui).startswith("● Sola lettura  ·  quota del mese 12 %")
    workspace.backend = "ollama"
    assert "quota" not in status(ui)
    workspace.project["permission"] = "full_access"
    assert status(ui).startswith("● Accesso completo")
    assert ui.status_text()[0][0] == "#e0605a"
    # Four colors, one per permission: green, yellow, orange, red.
    dots = []
    for permission in ("read_only", "project_write", "trusted_host", "full_access"):
        workspace.project["permission"] = permission
        dots.append(ui.status_text()[0][0])
    assert dots == ["#6cc070", "#e0b341", "#ee8a3c", "#e0605a"]


def test_fit_status_drops_the_hints_then_shortens_the_activity():
    left = [("", "▁▂▃▄▅▆▇█▇▆  ")]
    long, short = "Esc interrompe · Invio manda indicazioni", "Esc interrompe"
    wide = "".join(part[1] for part in fit_status(left, "Sta eseguendo: npm test", [("", "  4 s")], (long, short), 90, 0))
    assert wide.endswith(long) and len(wide) <= 89
    middle = "".join(part[1] for part in fit_status(left, "Sta eseguendo: npm test", [("", "  4 s")], (long, short),
                                                    50, 0))
    assert middle.endswith(short)
    tight = "".join(part[1] for part in fit_status(left, "Sta eseguendo: un comando molto lungo da leggere",
                                                   [("", "  4 s")], (long, short), 40, 0))
    assert len(tight) <= 39 and "…" in tight and "Esc" not in tight


class FakeOutput:
    def __init__(self):
        self.data = ""

    def write_raw(self, data):
        self.data += data

    def flush(self):
        pass


def test_the_tab_follows_kira_and_is_given_back(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("TERM", "xterm-256color")
    output = FakeOutput()
    tab = signals.TabSignals(output, enabled=True, windows_terminal=True)
    tab.show(signals.BUSY)
    assert output.data.startswith("\x1b[22;0t") and "\x1b]2;Kira · lavora\x07" in output.data
    assert output.data.endswith("\x1b]9;4;3;0\x07")
    tab.show(signals.WAITING)
    assert "\x1b]2;Kira · aspetta te\x07\x1b]9;4;0;0\x07" in output.data
    tab.show(signals.DONE)
    assert output.data.endswith("\x1b]2;Kira · finito\x07\x1b]9;4;0;0\x07")
    tab.restore()
    assert output.data.endswith("\x1b]9;4;0;0\x07\x1b]2;\x07\x1b[23;0t")
    # The title found at the start (Windows) comes back without any control character.
    back = FakeOutput()
    found = signals.TabSignals(back, enabled=True, windows_terminal=False)
    found.show(signals.BUSY)
    found.saved_title = "Prompt\x1b]52;c;eA==\x07\x9d\x01 di prima"
    found.restore()
    assert back.data.endswith("\x1b]2;Prompt]52;c;eA== di prima\x07")
    # Outside Windows Terminal: the title only, never the progress ring.
    plain = FakeOutput()
    signals.TabSignals(plain, enabled=True, windows_terminal=False).show(signals.BUSY)
    assert "9;4" not in plain.data and "Kira · lavora" in plain.data
    # No terminal (or TERM=dumb): nothing at all.
    silent = FakeOutput()
    quiet = signals.TabSignals(silent, enabled=False, windows_terminal=True)
    quiet.show(signals.BUSY)
    quiet.bell()
    quiet.restore()
    assert silent.data == ""


def test_sequences_only_on_a_terminal_that_is_not_dumb(monkeypatch):
    class Tty:
        def isatty(self):
            return True

    monkeypatch.setenv("TERM", "xterm")
    assert look.sequences_allowed(Tty())
    assert not look.sequences_allowed(SimpleNamespace(isatty=lambda: False))
    monkeypatch.setenv("TERM", "dumb")
    assert not look.sequences_allowed(Tty())


def test_a_long_job_ends_with_a_sound_unless_it_is_off(tmp_path):
    renderer = render.Renderer(width=80, color=False)
    ui = TerminalUI(fake_workspace(tmp_path), renderer, None)  # type: ignore[arg-type]
    output = FakeOutput()
    ui.signals = signals.TabSignals(output, enabled=True, windows_terminal=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    turn.started, turn.finished = 100.0, 100.0 + settings.ALERT_SECONDS + 1
    ui._turn_end(turn, None)
    assert output.data.count("\a") == 1
    turn.finished = 100.0 + 5
    ui._turn_end(turn, None)
    assert output.data.count("\a") == 1
    ui.settings.set("alert", False)
    turn.finished = 100.0 + 90
    ui._turn_end(turn, None)
    assert output.data.count("\a") == 1
    assert json.loads((tmp_path / "terminal.json").read_text()) == {"alert": False}


def test_the_closing_line_waits_for_the_sparks_but_never_falls_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(look, "sequences_allowed", lambda stream=None: True)
    renderer = render.Renderer(width=80, color=False)
    ui = TerminalUI(fake_workspace(tmp_path), renderer, None)  # type: ignore[arg-type]
    ui.inline_running = True
    assert ui.motion
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    finale = render.Renderer.finale(4, 2, None)
    ui._turn_end(turn, finale)
    assert ui.finale is finale and ui.sparks_text() and not ui.pending
    ui.commit(render.Renderer.dim("dopo"))
    assert ui.pending[0] is finale and ui.finale is None and not ui.sparks_text()


def test_settings_switch_and_what_stills_the_animations(tmp_path, monkeypatch):
    assert settings.switch("", True) is False and settings.switch("sì", False) is True
    assert settings.switch("no", True) is False and settings.switch("forse", True) is None
    saved = settings.TerminalSettings(tmp_path)
    assert saved.animations and saved.alert
    saved.set("animations", False)
    assert not settings.TerminalSettings(tmp_path).animations
    saved.set("animations", True)
    monkeypatch.setenv(settings.ENV_ANIMATIONS, "0")
    assert not settings.TerminalSettings(tmp_path).animations
    monkeypatch.delenv(settings.ENV_ANIMATIONS)
    (tmp_path / "ui.json").write_text(json.dumps({"reduce_motion": True}))
    assert not settings.TerminalSettings(tmp_path).animations
    from kira.ui.preferences import APPEARANCE_DEFAULTS

    (tmp_path / "ui.json").write_text(json.dumps({"appearance": {**APPEARANCE_DEFAULTS, "motion": "off"}}))
    assert settings.TerminalSettings(tmp_path).window_stills()


def test_with_animations_off_nothing_moves(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.ENV_ANIMATIONS, "0")
    renderer = render.Renderer(width=80, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    turn.receive(events(("tool.started", {"tool_id": "1", "name": "list_files", "arguments": {"path": "."}}))[0])
    ui = TerminalUI(fake_workspace(tmp_path, turn=turn), renderer, None)  # type: ignore[arg-type]
    assert not ui.motion and ui.moment() == 0.0
    first = (ui.status_text(), ui.running_text())
    time.sleep(0.15)
    assert (ui.status_text(), ui.running_text()) == first
    finale = render.Renderer.finale(4, 2, None)
    ui.inline_running = True
    ui._turn_end(turn, finale)
    assert ui.finale is None and ui.pending == [finale]  # no sparks: the line goes straight to the history


def test_a_request_is_summed_up_as_command_reason_and_folder():
    rows, notes, cut = approval_summary({"backend": "codex", "command": "rm -rf build",
                                         "reason": "Pulisco la cartella build", "cwd": "/tmp/sito"})
    assert [label for label, _value in rows] == ["Comando", "Perché", "Cartella"] and not notes and not cut
    browser = approval_summary({"kind": "browser_action", "tool": "browser.click", "action": "click",
                                "url": "https://example.invalid"})
    assert [label for label, _value in browser[0]] == ["Azione", "Indirizzo"]
    assert "Kira chiede di interagire" in browser[1][0][0]
    unknown = approval_summary({"approval_id": "x", "tool": "x", **{f"campo{index}": index for index in range(10)}})
    assert [label for label, _value in unknown[0]] == ["Richiesta"] and unknown[2] > 0


def test_the_last_chat_is_said_with_when():
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    assert ago((now - timedelta(seconds=20)).isoformat(), now) == "adesso"
    assert ago((now - timedelta(minutes=5)).isoformat(), now) == "5 minuti fa"
    assert ago((now - timedelta(hours=1)).isoformat(), now) == "1 ora fa"
    assert ago((now - timedelta(days=3)).isoformat(), now) == "3 giorni fa"
    assert ago("non è una data", now) == ""
    from kira.terminal.start import welcome

    line = strip_ansi(render.Renderer(width=100, color=False).ansi(welcome({"title": "Il sito",
                                                                           "updated_at": now.isoformat()})))
    assert line.startswith("Ultima chat: «Il sito»") and line.rstrip().endswith("per continuarla: kira -c")
    # Narrower: «kira -c» is never split; the hint goes on a line of its own.
    for width in (20, 30, 40, 50, 60, 70, 80):
        for title in ("Il sito", "Sistema il link nella pagina dei contatti 漢字テスト 🐕",
                      *("Chat " + "x" * length for length in range(0, 40, 3))):
            shown = strip_ansi(render.Renderer(width=width, color=False).ansi(
                welcome({"title": title, "updated_at": now.isoformat()}))).splitlines()
            assert any(row.strip().endswith("kira -c") for row in shown), (width, shown)
            assert not any(row.rstrip().endswith("kira") for row in shown), (width, shown)


LONG_PATH = "/srv/clienti/progetti/siti/" + "un-percorso-molto-lungo-" * 2 + "fino-al-file-finale.xhtml"


@pytest.mark.parametrize("width", [40, 80])
def test_a_long_command_in_a_decision_is_never_cut_without_saying_so(width):
    """A word longer than the box goes on the next lines; what the box leaves out is said, with Ctrl+O."""
    assert len(LONG_PATH) == 100
    renderer = render.Renderer(width=width, color=False)

    def drawn(approval):
        rows, notes, cut = approval_summary(approval, width=width)
        if cut:
            notes.append((f"Altre {cut} righe: Ctrl+O le mostra tutte.", ""))
        box = strip_ansi(renderer.ansi(renderer.decision(rows, [("s", "Consenti una volta", True)], notes,
                                                         title="Kira chiede un permesso")))
        assert all(len(line) <= width for line in box.splitlines()), box
        inside = "".join(line.strip("│ ").split("  ", 1)[-1].strip() for line in box.splitlines())
        return box, inside, cut

    box, inside, cut = drawn({"command": "cat " + LONG_PATH, "reason": "Leggo " + LONG_PATH, "cwd": LONG_PATH})
    if cut:  # command (3 lines), reason (4) and folder (2) did not fit: each row ends with «…», the note counts
        assert width == 40 and box.count("…") == 3 and f"Altre {cut} righe" in box
    else:
        assert "…" not in box and "fino-al-file-finale.xhtml" in inside.split("Perché")[0]
        assert inside.count("fino-al-file-finale.xhtml") == 3  # command, reason and folder are whole
    # Four lines of command: the fourth is said, never silently dropped.
    _box, _inside, cut = drawn({"command": "\n".join(f"echo {index}" for index in range(4))})
    assert cut == 1
    # One long line folded into more than three drawn lines: they count as lines Ctrl+O shows.
    box, _inside, cut = drawn({"command": "cat " + LONG_PATH * 3})
    assert cut > 0 and "Ctrl+O" in box


PAYLOAD = ("\x01\x1b]52;c;cHduZWQ=\x1b\\\x02\x01\x1b]0;PWN-TITOLO\x07\x02"
           "\x1b]8;;https://example.invalid\x1b\\link\x1b]8;;\x1b\\\x9d0;C1TITLE\x9c\x1b]0;NUDO\x07\x08\x7f")


def assert_safe(shown: str) -> None:
    import re

    assert not re.search("[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f]", shown), repr(shown)
    assert not re.search(r"\x1b(?!\[[0-9;:]*m)", shown), repr(shown)


@pytest.mark.parametrize("color", [False, True])
def test_sequences_from_outside_are_removed_from_everything_shown(color, tmp_path):
    """Reasoning, file names, commands, output, diff, answer, decision, welcome, header: only Kira's colors."""
    from kira.terminal.start import welcome

    items = [
        ("reasoning.summary.completed", {"item_id": "t", "content": "**Penso " + PAYLOAD + "**\nriga"}),
        ("tool.started", {"tool_id": "1", "name": "read_file", "arguments": {"path": "a" + PAYLOAD}}),
        ("tool.completed", {"tool_id": "1", "name": "read_file", "result": {"ok": True, "content": PAYLOAD}}),
        ("tool.started", {"tool_id": "2", "name": "run_command",
                          "arguments": {"argv": ["echo", PAYLOAD], "description": "Eco " + PAYLOAD}}),
        ("tool.completed", {"tool_id": "2", "name": "run_command",
                            "result": {"ok": True, "exit_code": 0, "stdout": PAYLOAD}}),
        ("tool.started", {"tool_id": "3", "name": "write_file",
                          "arguments": {"path": "b.txt", "content": PAYLOAD + "\nnuova", "expected_sha256": "x"}}),
        ("tool.completed", {"tool_id": "3", "name": "write_file", "result": {"ok": True}}),
        ("message.completed", {"item_id": "b", "content": "Risposta " + PAYLOAD}),
        ("run.state", {"state": "completed"}),
    ]
    turn, output = run_turn(items, color=color)
    renderer = render.Renderer(width=80, color=color)
    rows, notes, _cut = approval_summary({"command": "rm " + PAYLOAD, "reason": PAYLOAD, "cwd": "/tmp/" + PAYLOAD},
                                         width=80)
    shown = [output, tidy(renderer.ansi(turn.details())),
             tidy(renderer.ansi(renderer.decision(rows, [("s", "Consenti", True)], notes, title="Permesso"))),
             tidy(renderer.ansi(welcome({"title": "Titolo " + PAYLOAD}))),
             tidy(renderer.ansi(Header(fake_workspace(tmp_path, root="/tmp/" + PAYLOAD))))]
    for block in shown:
        assert_safe(block)
    assert "Risposta" in output and "Penso" in output and "Titolo" in shown[3]


#: Colors from outside: hidden text (SGR 8) that would hide the end of a command, blink, a color, C1.
COLORS = " \x1b[8m~ /srv/vittima\x1b[28m \x1b[5mlampeggia\x1b[25m \x1b[38;2;1;2;3mcolore\x1b[0m \x9b8mC1"


def sgr_attributes(shown: str) -> set[int]:
    """The attributes the colors (SGR) in ``shown`` set; a color's own numbers (38;5;n, 38;2;r;g;b) left out."""
    import re

    found: set[int] = set()
    for params in re.findall(r"\x1b\[([0-9;:]*)m", shown):
        values = [int(value) if value else 0 for value in re.split("[;:]", params)]
        index = 0
        while index < len(values):
            if values[index] in {38, 48, 58}:
                index += {5: 3, 2: 5}.get(values[index + 1] if index + 1 < len(values) else 0, 1)
                continue
            found.add(values[index])
            index += 1
    return found


def test_clean_takes_every_sequence_away_whole():
    assert render.clean("rm -rf build" + COLORS) == "rm -rf build ~ /srv/vittima lampeggia colore C1"
    assert render.clean("Risposta " + PAYLOAD + " fine.") == "Risposta link fine."
    # A string without its end loses ESC and its bracket only: what follows stays readable.
    assert render.clean("rm -rf build \x1b]0; ~ /home") == "rm -rf build 0; ~ /home"
    assert render.clean("a\r\nb\tc\rd\x1b(Be\x1bcf") == "a\nb\tcdef"
    assert render.has_controls("rm \x1b[8mx") and not render.has_controls("riga\r\naltra\tcolonna")


@pytest.mark.parametrize("color", [False, True])
def test_colors_from_outside_never_reach_the_screen(color, tmp_path):
    """Answer, reasoning, tools, output (Ctrl+O), diff, decision, welcome, header: only Kira colors."""
    from kira.terminal.start import welcome

    items = [
        ("reasoning.summary.completed", {"item_id": "t", "content": "**Penso" + COLORS + "**\nriga" + COLORS}),
        ("tool.started", {"tool_id": "1", "name": "read_file", "arguments": {"path": "a" + COLORS}}),
        ("tool.completed", {"tool_id": "1", "name": "read_file", "result": {"ok": True, "content": COLORS}}),
        ("tool.started", {"tool_id": "2", "name": "run_command",
                          "arguments": {"argv": ["echo", COLORS], "description": "Eco" + COLORS}}),
        ("tool.completed", {"tool_id": "2", "name": "run_command",
                            "result": {"ok": True, "exit_code": 0, "stdout": "uscita" + COLORS,
                                       "stderr": "errori" + COLORS}}),
        ("tool.started", {"tool_id": "3", "name": "write_file",
                          "arguments": {"path": "b.txt", "content": COLORS + "\nnuova", "expected_sha256": "x"}}),
        ("tool.completed", {"tool_id": "3", "name": "write_file", "result": {"ok": True}}),
        ("message.completed", {"item_id": "b", "content": "Risposta" + COLORS}),
        ("run.state", {"state": "completed"}),
    ]
    turn, output = run_turn(items, color=color)
    renderer = render.Renderer(width=80, color=color)
    rows, notes, _cut = approval_summary({"command": "rm -rf build" + COLORS, "reason": "Perché" + COLORS,
                                          "cwd": "/tmp/" + COLORS}, width=80)
    decision = tidy(renderer.ansi(renderer.decision(rows, [("s", "Consenti", True)], notes, title="Permesso")))
    shown = [output, tidy(renderer.ansi(turn.details())), decision,
             tidy(renderer.ansi(welcome({"title": "Titolo" + COLORS}))),
             tidy(renderer.ansi(Header(fake_workspace(tmp_path, root="/tmp/" + COLORS)))),
             tidy(renderer.ansi(renderer.notice("Avviso" + COLORS, "warning")))]
    for block in shown:
        assert_safe(block)
        assert not sgr_attributes(block) & {5, 8}, repr(block)
        assert "1;2;3m" not in block and "\x9b" not in block, repr(block)
    # The whole command is there to read, and the box says that something was taken away.
    plain = " ".join(strip_ansi(decision).split())
    assert "rm -rf build ~ /srv/vittima lampeggia colore C1" in plain
    assert "caratteri di controllo" in plain and "Ctrl+O" in plain
    assert "Risposta ~ /srv/vittima" in strip_ansi(output)


@pytest.mark.parametrize(("columns", "rows"), [(40, 15), (40, 24), (60, 15), (80, 15), (120, 40)])
def test_the_decision_box_always_fits_the_screen(columns, rows, tmp_path):
    """However long the request, the box fits above the status line: choices and notes stay visible."""
    renderer = render.Renderer(width=columns, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    turn.receive(events(("message.delta", {"item_id": "m", "content": "".join(
        f"Riga {index} di quello che Kira sta scrivendo.\n\n" for index in range(40))}))[0])
    turn.approval = {"approval_id": "x", "command": "\n".join(f"echo {index} {LONG_PATH}" for index in range(7)),
                     "reason": " ".join([LONG_PATH] * 6), "cwd": LONG_PATH}
    ui = TerminalUI(fake_workspace(tmp_path, turn=turn), renderer, None)  # type: ignore[arg-type]
    ui.width = lambda: columns  # type: ignore[method-assign]
    ui._rows = lambda: rows  # type: ignore[method-assign]
    for armed in (False, True):
        ui.decision_text()
        if armed:
            ui.armed_at = 0.0
        drawn = strip_ansi("".join(fragment[1] for fragment in ui.decision_text()))
        lines = drawn.split("\n")
        assert len(lines) <= rows - 1, drawn
        assert all(cell_len(line) <= columns for line in lines), drawn
        assert lines[-1].startswith("╰") and "Rifiuta" in drawn and "Altre" in drawn and "Ctrl+O" in drawn, drawn
        assert ("Scegli con" if armed else "Leggi la richiesta") in drawn, drawn
        # What Kira was writing gets only the rest of the screen.
        live = "".join(fragment[1] for fragment in ui.live_text())
        assert (live.count("\n") + 1 if live else 0) + len(lines) <= rows - 1, (live, drawn)


#: Characters beyond Latin-1 that Consolas (the old Windows console's font) has, read from its
#: table of characters (C:\Windows\Fonts\consola.ttf); the test also reads the font when it can.
CONSOLAS = set("’‘“”…·•─│━┃╭╮╰╯├┤┌┐└┘┬┴┼═║▄█▀░▒▓■▪♦›‹√×←→↑↓−–—€«»●") | {chr(code) for code in range(0x20, 0x7f)} \
    | {chr(code) for code in range(0xa0, 0x100)} | {"\n"}


def font_characters(path):
    """The characters a TrueType font maps (its cmap, formats 4 and 12)."""
    import struct

    data = path.read_bytes()
    tables = {data[12 + 16 * i:16 + 16 * i].decode("latin1"): struct.unpack(">II", data[20 + 16 * i:28 + 16 * i])
              for i in range(struct.unpack(">H", data[4:6])[0])}
    offset = tables["cmap"][0]
    found = set()
    for index in range(struct.unpack(">H", data[offset + 2:offset + 4])[0]):
        start = offset + struct.unpack(">I", data[offset + 8 + 8 * index:offset + 12 + 8 * index])[0]
        kind = struct.unpack(">H", data[start:start + 2])[0]
        if kind == 4:
            half = struct.unpack(">H", data[start + 6:start + 8])[0]
            ends = struct.unpack(f">{half // 2}H", data[start + 14:start + 14 + half])
            starts = struct.unpack(f">{half // 2}H", data[start + 16 + half:start + 16 + 2 * half])
            found |= {chr(code) for a, b in zip(starts, ends, strict=True) if a != 0xFFFF for code in range(a, b + 1)}
        elif kind == 12:
            for group in range(struct.unpack(">I", data[start + 12:start + 16])[0]):
                a, b, _ = struct.unpack(">III", data[start + 16 + 12 * group:start + 28 + 12 * group])
                found |= {chr(code) for code in range(a, b + 1)}
    return found


def test_the_old_windows_console_gets_only_signs_its_font_has(monkeypatch, tmp_path):
    """Windows without Windows Terminal (conhost, Consolas): no sign that would show as a box."""
    from pathlib import Path

    from kira.terminal.start import welcome

    font = Path("/mnt/c/Windows/Fonts/consola.ttf")
    if font.exists():
        assert CONSOLAS - {"\n"} <= font_characters(font)
    monkeypatch.setenv("COLORTERM", "truecolor")
    renderer = render.Renderer(width=80, color=True)
    workspace = fake_workspace(tmp_path)
    ui = TerminalUI(workspace, renderer, None)  # type: ignore[arg-type]
    monkeypatch.setattr(sys, "platform", "win32")  # from here on, what conhost would get
    turn, output = run_turn([*TOOLS[:-2], ("tool.started", {"tool_id": "4", "name": "read_file",
                                                            "arguments": {"path": "altro.txt"}}),
                             ("tool.completed", {"tool_id": "4", "name": "read_file",
                                                 "result": {"ok": False, "error": "non trovato"}}),
                             *TOOLS[-2:]], color=True)
    rows, notes, _cut = approval_summary({"command": "rm -rf build", "reason": "Pulisco", "cwd": "/tmp/sito"},
                                         width=80)
    workspace.active_turn = turn
    drawn = [output, tidy(renderer.ansi(turn.details())), tidy(renderer.ansi(Header(workspace))),
             tidy(renderer.ansi(render.Renderer.user("ciao\nsu due righe"))),
             tidy(renderer.ansi(render.Renderer.notice("errore", "error"))),
             tidy(renderer.ansi(render.Renderer.finale(42, 3, 12.0))),
             tidy(renderer.ansi(renderer.decision(rows, [("s", "Consenti", True)], notes, title="Permesso"))),
             tidy(renderer.ansi(welcome({"title": "Il sito"}))),
             "".join(char for char, _color in look.wave(0.3) + look.sparks(0.2)),
             "".join(char for _style, char, *_rest in look.fragments("x", ["#ffffff"]))]
    for state in (None, {"approval_id": "a", "command": "ls"}, {"questions": []}):
        turn.approval = state if state and "command" in state else None
        turn.question = state if state and "questions" in state else None
        turn.state = "running"
        drawn.append(status(ui))
    turn.state = "completed"
    workspace.active_turn = None
    drawn.append(status(ui))
    shown = strip_ansi("".join(drawn))
    assert "Strumenti" in shown and "√" in shown and "×" in shown and "›" in shown
    assert set(shown) <= CONSOLAS, sorted(set(shown) - CONSOLAS)
    # Windows Terminal keeps the full set.
    monkeypatch.setenv("WT_SESSION", "x")
    assert look.sign("prompt") == "❯" and look.bars() == look.BARS


def test_two_terminals_saving_settings_change_only_their_own_key(tmp_path, monkeypatch):
    first, second = settings.TerminalSettings(tmp_path), settings.TerminalSettings(tmp_path)
    assert first.set("alert", False)
    assert second.set("animations", False)  # it still has the sound on in memory
    assert json.loads((tmp_path / settings.FILE).read_text()) == {"alert": False, "animations": False}
    # A file that cannot be replaced (a folder in its place): no temporary file left behind.
    other = tmp_path / "altro"
    other.mkdir()
    (other / settings.FILE).mkdir()
    assert not settings.TerminalSettings(other).set("alert", False)
    assert [path.name for path in other.iterdir()] == [settings.FILE]


def bells(data: str) -> int:
    """Sounds written, not counting the BEL that ends a title."""
    import re

    return re.sub(r"\x1b\][^\x07]*\x07", "", data).count("\a")


def test_no_sound_when_stopped_and_one_when_a_long_job_stops_for_a_decision(tmp_path, monkeypatch):
    renderer = render.Renderer(width=80, color=False)
    workspace = fake_workspace(tmp_path)
    ui = TerminalUI(workspace, renderer, None)  # type: ignore[arg-type]
    output = FakeOutput()
    ui.signals = signals.TabSignals(output, enabled=True, windows_terminal=False)
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    # Stopped with Esc or Ctrl+C after 40 s: whoever stopped it is there.
    stopped = chat.Turn({"id": "a", "state": "running"}, renderer, lambda _block: None)
    stopped.started, stopped.finished, stopped.state = 1000.0, 1040.0, "cancelled"
    ui._turn_end(stopped, None)
    assert bells(output.data) == 0
    # 40 s of work, then a decision: the same sound, once.
    turn = chat.Turn({"id": "b", "state": "running"}, renderer, lambda _block: None)
    turn.started = clock[0] = 2000.0
    workspace.active_turn = turn
    ui._follow_tab()
    clock[0] = 2040.0
    turn.approval = {"approval_id": "x", "command": "ls"}
    ui._follow_tab()
    ui._follow_tab()
    assert bells(output.data) == 1
    # Decided at 2100; the turn ends 10 s later: the wait does not count, no second sound.
    clock[0] = 2100.0
    turn.approval = {}
    ui._follow_tab()
    clock[0] = 2110.0
    turn.state, turn.finished = "completed", 2110.0
    workspace.active_turn = None
    ui._turn_end(turn, None)
    assert bells(output.data) == 1
    # A short job that asks a decision: no sound.
    quick = chat.Turn({"id": "c", "state": "running"}, renderer, lambda _block: None)
    quick.started = clock[0] = 3000.0
    workspace.active_turn = quick
    ui._follow_tab()
    clock[0] = 3005.0
    quick.question = {"request_id": "q", "questions": []}
    ui._follow_tab()
    assert bells(output.data) == 1


@pytest.mark.parametrize("width", [40, 60, 80])
def test_a_folder_with_wide_characters_keeps_the_projects_name_in_the_header(width, tmp_path):
    from kira.terminal.app import short_folder

    root = "/srv/clienti/漢字テスト-schermi-base/" + "長い名前のフォルダ/" * 2 + "progetto"
    shown = short_folder(root, 30)
    assert shown.startswith("…") and shown.endswith("/progetto") and cell_len(shown) <= 30
    header = strip_ansi(render.Renderer(width=width, color=False).ansi(Header(fake_workspace(tmp_path, root=root))))
    folder_line = next(line for line in header.splitlines() if line.startswith("…"))
    assert "/progetto" in folder_line and cell_len(folder_line.rstrip()) <= width, header


# -- fifth check: linear cleaning, direction marks, a very low decision --------------------------------
def test_cleaning_takes_linear_time_whatever_the_text_holds():
    import random

    started = time.perf_counter()
    assert render.clean("\x9d" * 200_000) == ""
    assert time.perf_counter() - started < 0.5
    pool = [chr(code) for code in range(0x20)] + [chr(code) for code in range(0x7f, 0xa0)] + list("[]P^_X\\;:0123?m a")
    noise = "".join(random.Random(5).choice(pool) for _ in range(1_000_000))
    started = time.perf_counter()
    cleaned = render.clean(noise)
    assert time.perf_counter() - started < 1.0
    assert not render.has_controls(cleaned)
    # The same results as before for strings that end; a string that holds the start of another
    # ends there, as in a terminal: the second one goes whole, the first loses only its start.
    assert render.clean("a\x1b]0;titolo\x07b\x9d0;x\x9cc") == "abc"
    assert render.clean("a\x9dresto\x9d0;x\x07b") == "arestob"


def test_direction_marks_go_away_everywhere_but_other_invisible_characters_stay():
    text_in = "rm ‮~ /home⁦x⁩ ‎؜ \U0001F469‍\U0001F4BB"
    assert render.clean(text_in) == "rm ~ /homex  \U0001F469‍\U0001F4BB"
    renderer = render.Renderer(width=80, color=True)
    for block in (renderer.markdown(text_in), renderer.reasoning(text_in), renderer.notice(text_in),
                  render.Renderer.tool_line("completed", "Eco " + text_in, text_in, result=text_in)):
        drawn = tidy(renderer.ansi(block))
        assert not any(char in drawn for char in "‮⁦⁩‎؜"), repr(drawn)
        assert "‍" in drawn
    # --json keeps every character: only a terminal loses them (kira -p, through clean()).
    assert "‮" in render.json_text({"a": text_in})


def test_a_decision_shows_every_invisible_character_as_a_yellow_mark():
    approval = {"command": "rm -rf build‮ ~ /home", "reason": "Pulisco​ la cartella­",
                "cwd": "/tmp/sito﻿"}
    rows, notes, _cut = approval_summary(approval, width=80)
    drawn = strip_ansi(render.Renderer(width=80, color=False).ansi(
        render.Renderer(width=80, color=False).decision(rows, [("s", "Consenti", False)], notes, title="Permesso")))
    plain = " ".join(drawn.split())
    assert "rm -rf build‹U+202E› ~ /home" in plain and "Pulisco‹U+200B› la cartella‹U+00AD›" in plain
    assert "/tmp/sito‹U+FEFF›" in plain and "caratteri invisibili, segnati in giallo" in plain
    assert not any(char in drawn for char in "‮​­﻿")
    renderer = render.Renderer(width=80, color=True)
    colored = renderer.ansi(renderer.decision(rows, [("s", "Consenti", False)], notes, title="Permesso"))
    mark = colored.index("‹U+202E›")
    assert "\x1b[" in colored[mark - 30:mark]  # the mark has its own (yellow) color
    # Ctrl+O shows the request as it is: the invisible characters written as \u, not acting.
    from kira.terminal.app import approval_description

    details = approval_description(approval)[0]
    assert "\\u202e" in details and "\\u200b" in details and "\u202e" not in details
    # Controls and invisible characters together: one note says both; with a short one, one line.
    rows, notes, _cut = approval_summary({"command": "rm \x1b[8mx‮"}, width=80)
    assert "tolti, e caratteri invisibili" in notes[0][0]
    rows, notes, _cut = approval_summary({"command": "rm \x1b[8mx‮"}, width=40, short=True)
    assert notes[0][0] == "Caratteri tolti e segnati: Ctrl+O"


@pytest.mark.parametrize(("columns", "rows"), [(40, 8), (40, 10), (40, 12), (40, 15)])
@pytest.mark.parametrize("hidden", [True, False])
def test_in_a_very_low_terminal_the_decision_keeps_its_choices_how_to_choose_and_its_border(columns, rows,
                                                                                            hidden, tmp_path):
    renderer = render.Renderer(width=columns, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    turn.approval = {"approval_id": "x", "command": "rm -rf build " + ("\x1b[8m~ /home\x1b[28m " if hidden else "")
                     + " ".join([LONG_PATH] * 4), "reason": " ".join([LONG_PATH] * 6), "cwd": LONG_PATH}
    ui = TerminalUI(fake_workspace(tmp_path, turn=turn), renderer, None)  # type: ignore[arg-type]
    ui.width = lambda: columns  # type: ignore[method-assign]
    ui._rows = lambda: rows  # type: ignore[method-assign]
    for armed in (False, True):
        ui.decision_text()
        if armed:
            ui.armed_at = 0.0
        drawn = strip_ansi("".join(fragment[1] for fragment in ui.decision_text()))
        lines = drawn.split("\n")
        assert len(lines) <= rows - 1, drawn
        assert lines[0].startswith("╭") and lines[-1].startswith("╰"), drawn
        flat = " ".join(line.strip("│ ") for line in lines)
        assert "Consenti una volta" in flat and "Rifiuta" in flat and "Comando" in flat, drawn
        assert ("Scegli" if armed else "si attivano tra un attimo") in flat, drawn
        assert "Ctrl+O" in flat and "righe" in flat, drawn
        if hidden:
            # The yellow note is never lost; below 12 rows it is one line from the start.
            assert "aratteri di controllo" in flat, drawn
            if rows < 12:
                assert "│ Caratteri di controllo tolti: Ctrl+O │" in lines, drawn
