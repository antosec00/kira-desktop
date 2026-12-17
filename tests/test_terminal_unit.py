"""Kira Terminal without a service: entry, rendering, turns, commands, script input."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kira import cli
from kira.terminal import chat, commands, render
from kira.terminal.app import approval_description, can_always, tidy
from kira.terminal.script import read_prompt
from kira.terminal.texts import qt_args
from kira.terminal.workspace import project_for, sensitive_folder
from kira.ui import text

SOURCE = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture(autouse=True)
def italian(monkeypatch):
    # Kira Terminal never loads the window's Qt translations; other tests in this process may.
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    text.use_language("it")
    yield
    text.use_language("it")


def test_importing_kira_terminal_loads_neither_qt_nor_the_window():
    code = ("import sys, kira.terminal, kira.terminal.start, kira.terminal.script, kira.terminal.app, "
            "kira.terminal.panels, kira.terminal.commands, kira.terminal.workspace, kira.terminal.chat\n"
            "heavy = sorted(name for name in sys.modules if name.startswith('PySide6') or name in "
            "{'kira.ui.app', 'kira.ui.controller', 'kira.ui.models', 'kira.ui.i18n', 'kira.service.server'})\n"
            "print(heavy)")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                            env={**os.environ, "PYTHONPATH": str(SOURCE)})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_the_window_starts_without_the_terminal_libraries():
    """The owner's Windows environment may not have them yet: only kira.terminal needs them."""
    code = ("import sys\n"
            "sys.modules['prompt_toolkit'] = sys.modules['rich'] = None  # not installed\n"
            "import kira.cli, kira.ui.text, kira.ui.receipts, kira.ui.run_errors\n"
            "from kira import cli\n"
            "print(cli.main(['--kira-entry=terminal', '-p', 'x']))\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                            env={**os.environ, "PYTHONPATH": str(SOURCE)})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"
    assert "Kira Terminal non è disponibile in questa installazione" in result.stderr
    assert "prompt_toolkit, rich" in result.stderr


def test_kira_is_the_terminal_and_kira_desktop_the_window(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("kira.terminal.main", lambda **options: calls.append(options) or 0)
    monkeypatch.setattr("kira.ui.app.main", lambda **options: calls.append({"window": options}) or 0,
                        raising=False)
    import kira.ui.app  # noqa: F401 - the window module is replaced above, never started
    assert cli.terminal_main([]) == 0
    assert cli.main(["--kira-entry=terminal", "-c"]) == 0
    assert cli.main(["-p", "ciao", "--json", "--consenti", "--modello", "ollama:m"]) == 0
    assert cli.main([]) == 0
    assert cli.terminal_main(["--finestra"]) == 0
    assert calls == [
        {"continue_last": False, "prompt": None, "as_json": False, "allow": False, "model": ""},
        {"continue_last": True, "prompt": None, "as_json": False, "allow": False, "model": ""},
        {"continue_last": False, "prompt": "ciao", "as_json": True, "allow": True, "model": "ollama:m"},
        {"window": {"background": False}},
        {"window": {"background": False}},
    ]
    for options in (["--json"], ["--consenti"], ["--modello", "m"], ["--finestra", "--json"]):
        for start in (cli.terminal_main, cli.main):  # kira and kira-desktop: never a window or a terminal
            with pytest.raises(SystemExit):
                start(options)
    assert len(calls) == 5
    with pytest.raises(SystemExit):
        cli.terminal_main(["--version"])
    assert capsys.readouterr().out.strip().startswith("Kira Terminal ")


def test_kira_keeps_every_subcommand_of_kira_desktop(monkeypatch):
    monkeypatch.setattr("kira.terminal.main", lambda **options: pytest.fail("not the terminal"))
    seen = []
    monkeypatch.setattr(cli, "stop_service",
                        lambda for_update=False: seen.append(("stop", for_update)) or _done({"running": False}))
    assert cli.terminal_main(["stop-service"]) == 0
    assert cli.terminal_main(["stop-service", "--update"]) == 0
    assert seen == [("stop", False), ("stop", True)]


async def _value(value):
    return value


def _done(value):
    return _value(value)


def test_without_a_terminal_kira_explains_what_to_do():
    result = subprocess.run([sys.executable, "-m", "kira.terminal"], capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=60,
                            env={**os.environ, "PYTHONPATH": str(SOURCE), "KIRA_HOME": "/nonexistent-kira"})
    assert result.returncode == 2
    assert "kira -p" in result.stderr


def test_split_markdown_ends_at_a_blank_line_outside_code():
    assert chat.split_markdown("Uno\n\nDue") == len("Uno\n\n")
    assert chat.split_markdown("```\na\n\nb") == 0
    assert chat.split_markdown("```\na\n\nb\n```\n\nfine") == len("```\na\n\nb\n```\n\n")


def test_rendered_lines_have_no_padding_and_no_color_without_color():
    renderer = render.Renderer(width=60, color=False)
    output = tidy(renderer.ansi(renderer.markdown("# Titolo\n\n- uno\n- due\n\n| a | b |\n|---|---|\n| 1 | 2 |")))
    assert "\x1b[" not in output
    assert all(line == line.rstrip() for line in output.splitlines())
    assert "Titolo" in output and "• uno" in output


def test_no_color_is_respected(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert render.no_color()
    monkeypatch.delenv("NO_COLOR")
    assert not render.no_color()


def events(*items):
    return [{"seq": index, "type": kind, "payload": payload} for index, (kind, payload) in enumerate(items, 1)]


def run_turn(items, *, width=80, replay=False):
    renderer = render.Renderer(width=width, color=False)
    out: list[str] = []
    turn = chat.Turn({"id": "r1", "state": "queued"}, renderer, lambda block: out.append(renderer.ansi(block)),
                     own_prompt="Sistema il link", replay=replay)
    turn.root = "/progetti/sito"
    for event in events(*items):
        turn.receive(event)
    return turn, tidy("".join(out))


def test_a_turn_with_tools_has_one_box_with_receipts_and_the_diff():
    before = '<a href="/contatto">\n<p>x</p>\n'
    after = '<a href="/contatti.html">\n<p>x</p>\n'
    turn, output = run_turn([
        ("message.user", {"content": "Sistema il link"}),
        ("reasoning.summary.completed", {"item_id": "t", "content": "**Controllo il file**"}),
        ("message.delta", {"item_id": "a", "content": "Guardo la pagina."}),
        ("tool.started", {"tool_id": "1", "name": "read_file", "arguments": {"path": "contatti.html"}}),
        ("tool.completed", {"tool_id": "1", "name": "read_file",
                            "result": {"ok": True, "path": "/progetti/sito/contatti.html", "content": before}}),
        ("tool.started", {"tool_id": "2", "name": "run_command",
                          "arguments": {"argv": ["grep", "-n", "href", "contatti.html"],
                                        "description": "Cerca i link"}}),
        ("tool.completed", {"tool_id": "2", "name": "run_command",
                            "result": {"ok": False, "exit_code": 137,
                                       "out_of_memory": {"code": "command_out_of_memory"}}}),
        ("tool.started", {"tool_id": "3", "name": "write_file",
                          "arguments": {"path": "contatti.html", "content": after, "expected_sha256": "x"}}),
        ("tool.completed", {"tool_id": "3", "name": "write_file",
                            "result": {"ok": True, "path": "/progetti/sito/contatti.html"}}),
        ("message.completed", {"item_id": "b", "content": "## Fatto\n\nLink corretto."}),
        ("run.state", {"state": "completed"}),
    ])
    assert turn.ended
    assert output.index("❯ Sistema il link") < output.index("Ragionamento") < output.index("Guardo la pagina.")
    assert output.count("╭ Strumenti · 3 passi") == 1 and "╰ ✓ Scrittura del file" in output
    assert "├ ✓ Lettura del file contatti.html" in output and "2 righe" in output
    assert "Cerca i link" in output and "grep -n href contatti.html" in output
    assert "memoria esaurita" in output
    write = next(line for line in output.splitlines() if "Scrittura del file" in line)
    assert "contatti.html" in write and write.rstrip().endswith("+1 −1")
    assert '1  - <a href="/contatto">' in output and '1  + <a href="/contatti.html">' in output
    assert output.index("╰ ✓") < output.index("Fatto")


def test_secrets_in_commands_stay_masked():
    _turn, output = run_turn([
        ("tool.started", {"tool_id": "1", "name": "run_command",
                          "arguments": {"argv": ["curl", "-H", "Authorization: Bearer [REDACTED]", "x"]}}),
        ("tool.completed", {"tool_id": "1", "name": "run_command", "result": {"ok": True, "exit_code": 0}}),
        ("run.state", {"state": "completed"}),
    ])
    assert "••••" in output and "REDACTED" not in output


def test_a_replayed_turn_is_rebuilt_from_its_events():
    turn, output = run_turn([
        ("message.user", {"content": "Ciao"}),
        ("tool.started", {"tool_id": "1", "name": "list_files", "arguments": {"path": "."}}),
        ("tool.completed", {"tool_id": "1", "name": "list_files", "result": {"ok": True}}),
        ("message.completed", {"item_id": "a", "content": "Fatto."}),
        ("run.state", {"state": "completed"}),
    ], replay=True)
    assert "Strumenti · 1 passo" in output and "Fatto." in output


def test_guidance_during_a_turn_keeps_the_order():
    _turn, output = run_turn([
        ("message.delta", {"item_id": "a", "content": "parola1 parola2 "}),
        ("message.user", {"content": "più breve", "source": "steer"}),
        ("message.completed", {"item_id": "b", "content": "Ricevuto."}),
        ("run.state", {"state": "completed"}),
    ])
    assert output.index("parola2") < output.index("più breve") < output.index("Ricevuto.")


def test_events_out_of_order_wait_for_the_missing_one():
    renderer = render.Renderer(width=80, color=False)
    turn = chat.Turn({"id": "r", "state": "running"}, renderer, lambda _block: None)
    assert turn.receive({"seq": 2, "type": "message.delta", "payload": {"item_id": "a", "content": "b"}}) is False
    assert turn.receive({"seq": 1, "type": "message.delta", "payload": {"item_id": "a", "content": "a"}}) is True
    assert turn.texts["a"]["text"] == "ab"


def test_an_approval_shows_the_windows_details_and_choices():
    approval = {"approval_id": "x", "backend": "codex", "command": "rm -rf build", "reason": "pulizia"}
    shown, cut = approval_description(approval)
    assert "rm -rf build" in shown and "approval_id" not in shown and cut == 0
    long = {**approval, "env": {f"VAR{index}": "x" for index in range(30)}}
    short, cut = approval_description(long, limit=14)
    assert len(short.splitlines()) == 15 and cut > 0
    assert len(approval_description(long)[0].splitlines()) == 14 + cut

    class Workspace:
        session = {"id": "s"}

    assert not can_always(Workspace(), approval)  # type: ignore[arg-type]
    browser = {"kind": "browser_action", "tool": "browser.click", "allow_always": True, "url": "https://x"}
    assert can_always(Workspace(), browser)  # type: ignore[arg-type]
    assert "Kira chiede di interagire" in approval_description(browser)[0]


def test_the_project_of_a_folder_is_its_own_or_the_closest_parent(tmp_path):
    root, inner = tmp_path / "sito", tmp_path / "sito" / "pagine"
    inner.mkdir(parents=True)
    projects = [{"id": "a", "root": str(tmp_path)}, {"id": "b", "root": str(root)}]
    assert project_for(projects, root) == (projects[1], False)
    assert project_for(projects, inner) == (projects[1], True)
    assert project_for([], inner) == (None, False)
    assert sensitive_folder(Path.home())
    assert sensitive_folder(Path("/"))
    assert not sensitive_folder(inner)


def test_a_project_on_home_or_a_drive_root_counts_only_for_that_folder(tmp_path, monkeypatch):
    home = tmp_path / "casa"
    below = home / "progetti" / "nuovo"
    below.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    on_home = {"id": "h", "root": str(home), "permission": "full_access"}
    on_root = {"id": "r", "root": "/", "permission": "full_access"}
    assert project_for([on_home, on_root], below) == (None, False)
    assert project_for([on_home], home) == (on_home, False)
    assert project_for([on_root], Path("/")) == (on_root, False)


def test_commands_follow_the_language_and_accept_both_names():
    assert commands.parse("/nuova") == ("new", "")
    assert commands.parse("/new") == ("new", "")
    assert commands.parse("/modello") == ("model", "")
    assert commands.parse("/plan sistema") == ("/plan", "sistema")
    assert commands.parse("/goal x") == ("later", "/goal")
    assert commands.parse("/boh")[0] == "unknown"
    assert commands.parse("ciao /nuova") is None
    assert commands.matching("mod")[0][0] == "/modello"
    text.use_language("en")
    assert commands.matching("mod")[0] == ("/model", "Provider and model")
    assert commands.matching("")[0][0] == "/chat"


def test_qt_style_placeholders():
    assert qt_args("Hai usato il %1% · si rinnova il %2", 18, "20 gennaio") == "Hai usato il 18% · si rinnova il 20 gennaio"


def test_script_prompt_joins_the_text_and_standard_input():
    class Pipe(io.StringIO):
        def isatty(self):
            return False

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    assert read_prompt("Spiega", Pipe("contenuto\n")) == "Spiega\n\ncontenuto"
    assert read_prompt("-", Pipe("solo stdin")) == "solo stdin"
    assert read_prompt("Solo testo", Terminal("")) == "Solo testo"
    with pytest.raises(ValueError):
        read_prompt(None, Pipe("x" * 200_000))
    with pytest.raises(ValueError):
        read_prompt("Spiega", Pipe("x" * 200_000))


def test_a_script_request_does_not_wait_for_a_silent_standard_input():
    """A tool that leaves standard input open without writing must not hold `kira -p "testo"`."""
    import os
    import time

    reader, writer = os.pipe()
    silent = os.fdopen(reader, encoding="utf-8")
    try:
        started = time.monotonic()
        assert read_prompt("Spiega", silent, wait=0.3) == "Spiega"
        assert time.monotonic() - started < 2
    finally:
        os.close(writer)  # the reading thread sees the end and stops; then the pipe can close
        time.sleep(0.2)
        silent.close()


def test_the_english_catalog_covers_the_terminal():
    text.use_language("en")
    assert text.tr("Scrivi a Kira…") == "Write to Kira…"
    assert text.tr("Strumenti · {count} passi", count=3) == "Tools · 3 steps"
    catalog = json.loads((SOURCE / "kira/ui/translations/en/terminal.json").read_text(encoding="utf-8"))
    assert all("OpenRouter" not in value and "API" not in value for value in catalog.values())


async def test_on_a_computer_with_kira_installed_the_installed_service_is_started(monkeypatch, tmp_path):
    from kira.domain.paths import Paths
    from kira.terminal import connection

    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    monkeypatch.setattr(connection, "installed_unit_applies", lambda: True)
    answers = iter([None, None, {"app_version": "x"}])

    async def reachable(_paths):
        return next(answers)

    async def no_user_manager(*argv, **options):
        raise FileNotFoundError("systemctl")

    started = []
    monkeypatch.setattr(connection, "_reachable", reachable)
    monkeypatch.setattr(connection.asyncio, "create_subprocess_exec", no_user_manager)
    monkeypatch.setattr(connection, "_start_installed_detached", started.append)
    monkeypatch.setattr(connection, "ensure_service", lambda *_: pytest.fail("never a service of this copy"))
    await connection.start_service(paths)
    assert started == [paths]


def test_kira_home_or_a_missing_installation_keep_the_usual_start(monkeypatch):
    from kira.terminal import connection

    monkeypatch.setenv("KIRA_HOME", "/tmp/x")
    assert not connection.installed_unit_applies()


def test_decision_letters_follow_the_language():
    from kira.terminal.commands import _decision_letters

    text.use_language("en")
    try:
        assert _decision_letters() == "y · a · n"
    finally:
        text.use_language("it")
    assert _decision_letters() == "s · a · n"


def test_the_installed_service_starts_in_its_own_folder(monkeypatch, tmp_path):
    """Never in the caller's folder (a project): -I for the modules, its state folder as cwd."""
    from kira.domain.paths import Paths
    from kira.terminal import connection

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    paths = Paths.from_env()
    seen = {}
    monkeypatch.setattr(connection.subprocess, "Popen", lambda command, **kwargs: seen.update(command=command, **kwargs))
    # The launcher is the one the installed unit names, in whatever folder the package put it.
    launcher = tmp_path / "opt" / "kira-terminal" / "launcher.py"
    monkeypatch.setattr(connection, "installed_launcher", lambda: launcher)
    connection._start_installed_detached(paths)
    assert seen["command"] == ["/usr/bin/python3", "-I", str(launcher), "service"]
    assert seen["cwd"] == str(paths.state)
    monkeypatch.setattr(connection, "installed_launcher", lambda: None)
    with pytest.raises(FileNotFoundError):
        connection._start_installed_detached(paths)


async def test_an_idle_service_of_another_version_is_replaced_and_said(monkeypatch, tmp_path):
    from kira.domain.paths import Paths
    from kira.terminal import connection

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(connection, "installed_unit_applies", lambda: False)
    found = [{"app_version": "0.45.1"}]
    monkeypatch.setattr(connection, "_reachable", lambda paths: _value(found.pop() if found else None))
    monkeypatch.setattr(connection, "ensure_service", lambda paths: _value(None))
    notice = await connection.start_service(Paths.from_env())
    assert "0.45.1" in notice and connection.__version__ in notice and "fermato" in notice
    assert await connection.start_service(Paths.from_env()) == ""  # none before: nothing to say


def test_script_output_never_shows_the_profiles_paths(tmp_path, monkeypatch):
    from kira.domain.paths import Paths
    from kira.terminal.script import hide_profile

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "profilo-segreto"))
    paths = Paths.from_env()
    image = paths.data / "artifacts" / "r1" / "img.png"
    shown = hide_profile({"reply": f"Salvata in {image}.", "tools": [{"target": str(paths.state / "service.log")}],
                          "project": "sito", "n": 3}, paths)
    assert "profilo-segreto" not in json.dumps(shown)
    assert shown["reply"] == "Salvata in (cartella del profilo di Kira)." and shown["n"] == 3


def test_an_unreachable_service_is_explained_without_paths(tmp_path):
    """The independent check's case: KIRA_HOME is a file, so no service can start."""
    home = tmp_path / "profilo-segreto"
    home.write_text("not a folder")
    env = {**os.environ, "KIRA_HOME": str(home), "PYTHONPATH": str(SOURCE)}
    result = subprocess.run([sys.executable, "-m", "kira.terminal", "-p", "ciao", "--json"], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    assert result.returncode == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "SERVICE_UNAVAILABLE" and "profilo-segreto" not in result.stdout + result.stderr


def test_reasoning_levels_follow_the_language():
    from kira.terminal.texts import effort_label

    assert [effort_label(value) for value in ("low", "medium", "high")] == ["basso", "medio", "alto"]
    text.use_language("en")
    try:
        assert [effort_label(value) for value in ("low", "xhigh")] == ["low", "very high"]
    finally:
        text.use_language("it")


def test_json_names_kira_cloud_models_by_kiras_ids_only():
    from kira.terminal.script import summary

    class Workspace:
        project = {"name": "sito"}
        session = {"title": "Chat"}
        backend = "kira_cloud"
        model = "kira-eco"

        def model_label(self):
            return "Kira Eco" if self.model == "kira-eco" else "GLM 5.4"

    workspace = Workspace()
    data = summary(workspace, None, ok=True, error=None)  # type: ignore[arg-type]
    assert (data["provider"], data["model"], data["model_name"]) == ("Kira Cloud", "kira-eco", "Kira Eco")
    workspace.model = "supplier/glm-5.4"
    data = summary(workspace, None, ok=True, error=None)  # type: ignore[arg-type]
    assert "supplier" not in json.dumps(data)


async def test_a_service_replaced_while_reconnecting_is_said(monkeypatch):
    from kira.terminal import start
    from kira.terminal.connection import replaced_text

    said = []

    class Connection:
        alive = False
        notices: list = []

        def take_notices(self):
            notices, self.notices = self.notices, []
            return notices

        async def close(self):
            pass

        async def open(self):
            self.alive = True
            self.notices = [replaced_text("0.45.1")]

    class Workspace:
        _pump = None
        active_turn = None
        problem = ""
        connection = Connection()

        def start_pump(self):
            pass

        def say(self, text, level="info"):
            said.append((level, text))

    class UI:
        workspace = Workspace()

        def changed(self):
            pass

    monkeypatch.setattr(start, "RECONNECT_SECONDS", 0)
    watcher = asyncio.create_task(start.keep_connected(UI()))  # type: ignore[arg-type]
    for _ in range(100):
        await asyncio.sleep(0.01)
        if len(said) >= 2:
            break
    watcher.cancel()
    assert said[0][1] == "Di nuovo collegato al servizio di Kira."
    assert said[1] == ("warning", replaced_text("0.45.1"))
    assert "0.45.1" in said[1][1]


def test_codex_retrying_its_connection_is_one_status_line_not_notices():
    renderer = render.Renderer(width=80, color=False)
    committed = []
    turn = chat.Turn({"id": "r", "state": "running", "backend": "codex"}, renderer, committed.append)
    for seq, attempt in enumerate(range(1, 6), start=1):
        turn.receive({"seq": seq, "type": "backend.notice",
                      "payload": {"message": f"Reconnecting... {attempt}/5", "will_retry": True}})
        assert turn.activity() == f"Codex riprova a collegarsi ({attempt}/5)…"
    assert not committed  # nothing in the conversation
    turn.receive({"seq": 6, "type": "message.delta", "payload": {"item_id": "a", "content": "Ciao"}})
    assert "riprova" not in turn.activity()
    text.use_language("en")
    try:
        turn.receive({"seq": 7, "type": "backend.notice", "payload": {"message": "Reconnecting... 1/5",
                                                                     "will_retry": True}})
        assert turn.activity() == "Codex is retrying the connection (1/5)…"
    finally:
        text.use_language("it")
    turn.receive({"seq": 8, "type": "run.state", "payload": {"state": "completed"}})
    assert not turn.retrying and turn.progress == ""


@pytest.mark.parametrize("flow", ["device_code", "browser"])
async def test_ctrl_a_on_codex_signs_in_like_the_window(monkeypatch, flow):
    from types import SimpleNamespace

    requests, said, shown = [], [], []

    class Workspace:
        async def request(self, method, params, **options):
            requests.append((method, params))
            if params.get("action") == "poll_login":
                return {"poll_status": "approved"}
            if params.get("flow") == "device_code":
                return {"type": "chatgptDeviceCode", "loginId": "l", "userCode": "ABCD-1234",
                        "verificationUrl": "https://auth.example.invalid/codex/device"}
            return {"type": "chatgpt", "loginId": "l", "authUrl": "https://auth.example.invalid/oauth"}

        def say(self, text, level="info"):
            said.append((level, text))

        async def discover(self, backend):
            requests.append(("discover", {"backend": backend}))

    async def choose(title, items, **options):
        return (flow, next(item for item in items if item.key == flow))

    async def show(title, page, **options):
        shown.append(page)
        await asyncio.sleep(30)

    monkeypatch.setattr(commands.panels, "choose", choose)
    monkeypatch.setattr(commands.panels, "show", show)
    monkeypatch.setattr(commands, "_open_browser", lambda url: False)
    monkeypatch.setattr(commands.asyncio, "sleep", fast_sleep)
    ui = SimpleNamespace(workspace=Workspace(), renderer=render.Renderer(width=80, color=False), width=lambda: 80)
    await commands.codex_account(ui)  # type: ignore[arg-type]
    start = {"backend": "codex", **({"flow": "device_code"} if flow == "device_code" else {})}
    assert requests == [("backend.login", start),
                        ("backend.account", {"backend": "codex", "action": "poll_login", "login_id": "l"}),
                        ("discover", {"backend": "codex"})]
    if flow == "device_code":
        assert "https://auth.example.invalid/codex/device" in shown[0] and "ABCD-1234" in shown[0]
    else:
        assert "https://auth.example.invalid/oauth" in shown[0] and "Accedi con un codice" in shown[0]
    assert said == [("info", "Codex collegato.")]


_real_sleep = asyncio.sleep


async def fast_sleep(seconds, *args):
    await _real_sleep(min(seconds, 0.001), *args)


async def test_esc_on_the_codex_page_gives_the_sign_in_up_in_the_service(monkeypatch):
    """Esc closes the page, stops asking and tells Codex: nothing keeps waiting in the service."""
    from types import SimpleNamespace

    requests, said = [], []

    class Workspace:
        async def request(self, method, params, **options):
            requests.append((method, params, options.get("timeout")))
            if params.get("action") == "poll_login":
                return {"poll_status": "pending"}
            if params.get("action") == "cancel_login":
                return {"cancelled": True}
            return {"type": "chatgptDeviceCode", "loginId": "l7", "userCode": "ABCD-1234",
                    "verificationUrl": "https://auth.example.invalid/codex/device"}

        def say(self, text, level="info"):
            said.append((level, text))

    async def choose(title, items, **options):
        return ("device_code", next(item for item in items if item.key == "device_code"))

    async def show(title, page, **options):
        await _real_sleep(0.05)  # a few questions, then Esc
        return None

    monkeypatch.setattr(commands.panels, "choose", choose)
    monkeypatch.setattr(commands.panels, "show", show)
    monkeypatch.setattr(commands.asyncio, "sleep", fast_sleep)
    ui = SimpleNamespace(workspace=Workspace(), renderer=render.Renderer(width=80, color=False), width=lambda: 80)
    await commands.codex_account(ui)  # type: ignore[arg-type]
    polls = [entry for entry in requests if entry[1].get("action") == "poll_login"]
    assert polls and all(timeout is not None and timeout <= 15 for _, _, timeout in polls)
    assert requests[-1] == ("backend.account", {"backend": "codex", "action": "cancel_login", "login_id": "l7"}, 10)
    assert not any(params.get("wait") for _, params, _ in requests)
    assert said == []
    count = len(requests)
    await _real_sleep(0.05)
    assert len(requests) == count  # no question left running after the page closed


async def test_codex_without_an_account_is_said_before_the_first_message():
    from types import SimpleNamespace

    from kira.terminal.workspace import Workspace

    async def request(method, params, **options):
        return {"models": [{"id": "gpt"}], "account": {"connected": False, "type": None,
                                                       "requires_openai_auth": True}}

    workspace = SimpleNamespace(backend="codex", models={}, accounts={}, request=request)
    await Workspace.discover(workspace, "codex")  # type: ignore[arg-type]
    assert workspace.models["codex"] == [{"id": "gpt"}]
    notice = Workspace.account_notice(workspace)  # type: ignore[arg-type]
    assert "Codex non è collegato" in notice and "Ctrl+A" in notice
    for account in ({"connected": True, "type": "chatgpt"},  # signed in (an expired one looks the same)
                    {"connected": False, "requires_openai_auth": False}):  # Codex with its own provider
        workspace.accounts["codex"] = account
        assert Workspace.account_notice(workspace) == ""  # type: ignore[arg-type]
    workspace.backend, workspace.accounts["ollama"] = "ollama", {"connected": False}
    assert Workspace.account_notice(workspace) == ""  # type: ignore[arg-type]


async def test_signing_in_says_where_for_each_provider(monkeypatch):
    """Never «from its program» for a provider that has none."""
    from types import SimpleNamespace

    said: list[str] = []
    workspace = SimpleNamespace(say=lambda message, level="info": said.append(message),
                                enabled={"deepseek_web", "openai_chatgpt", "google_cloud", "claude_code"})
    ui = SimpleNamespace(workspace=workspace)
    for alone in (True, False):
        monkeypatch.setattr(commands, "window_available", lambda: not alone)
        said.clear()
        for backend in ("deepseek_web", "openai_chatgpt", "google_cloud"):
            await commands.account(ui, backend)
        assert all("programma" not in message for message in said)
        assert all(("in Kira Desktop" if alone else "dalla finestra di Kira") in message for message in said)
        await commands.account(ui, "claude_code")
        assert "«claude»" in said[-1] and "suo programma" in said[-1]


async def test_kira_terminal_alone_says_what_belongs_to_kira_desktop(monkeypatch, tmp_path):
    """The window's commands and texts: one sentence naming Kira Desktop, never «kira-desktop»."""
    from types import SimpleNamespace

    from kira.domain import edition as editions
    from kira.terminal import update as update_module

    said: list[tuple[str, str]] = []
    workspace = SimpleNamespace(say=lambda message, level="info": said.append((message, level)),
                                connection=SimpleNamespace(paths=None))
    ui = SimpleNamespace(workspace=workspace)
    assert commands.parse("/aggiorna") == ("update", "") and commands.parse("/update spento") == ("update", "spento")
    monkeypatch.setattr(editions, "edition", lambda: editions.TERMINAL)
    for command in ("/spotlight", "/editor", "/diff"):
        await commands.run(ui, "later", command, command)
        assert "solo in Kira Desktop" in said[-1][0] and command in said[-1][0]
    await commands.run(ui, "later", "/goal", "/goal")
    assert said[-1][0] == "/goal c’è solo in Kira Desktop."
    assert all("kira-desktop" not in message and "ancora" not in message for message, _ in said)
    # In Kira Desktop's terminal: where it is, and no promise of a later version.
    monkeypatch.setattr(editions, "edition", lambda: editions.DESKTOP)
    monkeypatch.setattr(commands, "window_available", lambda: True)
    await commands.run(ui, "later", "/goal", "/goal")
    assert said[-1][0] == "/goal non c’è in Kira Terminal: c’è nella finestra di Kira Desktop."
    monkeypatch.setattr(editions, "edition", lambda: editions.TERMINAL)
    monkeypatch.setattr(commands, "window_available", editions.window_available)
    monkeypatch.setattr(update_module, "command_text", lambda paths, argument: ("aggiornata", "info"))
    await commands.run(ui, "update", "", "/aggiorna")
    assert said[-1] == ("aggiornata", "info")
    from kira.terminal import connection
    from kira.domain.contracts import KiraError
    from kira.terminal.desktop_only import service_refusal_text

    assert connection.error_text(KiraError("DESKTOP_ONLY", "x"), "") == service_refusal_text()
    assert "kira-desktop" not in connection.unreachable_text(None)
    monkeypatch.setattr(editions, "edition", lambda: editions.DESKTOP)
    monkeypatch.setattr(editions, "_importable", lambda name: True)
    await commands.run(ui, "later", "/spotlight", "/spotlight")
    assert "finestra di Kira Desktop" in said[-1][0]  # Kira Desktop still points to its window


def test_kira_terminal_alone_forgets_the_start_with_the_computer_kira_desktop_left(tmp_path, monkeypatch):
    from kira.terminal.desktop_only import forget_desktop_autostart
    from kira.ui import autostart

    command = tmp_path / "usr-bin" / "kira-desktop"  # where Kira Desktop's .deb put its command
    monkeypatch.setattr(autostart, "DEB_COMMAND", str(command))
    environ = {"XDG_CONFIG_HOME": str(tmp_path / "config")}
    entry = autostart.LinuxAutostartFile(environ)

    def left(exec_line: str = f"{command} --background") -> None:
        autostart.LinuxAutostartFile(environ).write(exec_line.split(" "))

    def forget(**overrides) -> bool:
        return forget_desktop_autostart(**{"environ": environ, "installed_terminal": True, "platform": "linux",
                                           **overrides})

    left()
    command.parent.mkdir()
    command.write_text("#!/bin/sh\n")
    assert not forget() and entry.path.exists()  # Kira Desktop is still installed
    command.unlink()
    assert not forget(installed_terminal=False) and not forget(platform="win32")
    assert not forget(environ={**environ, "KIRA_HOME": str(tmp_path / "p")})
    assert entry.path.exists()
    assert forget() and not entry.path.exists()
    assert not forget()  # nothing left: nothing to do
    left("/usr/local/bin/my-kira --background")  # an entry the person wrote stays
    assert not forget() and entry.path.exists()
