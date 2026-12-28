"""Kira Terminal against a real Kira service with a scripted provider (tests/fixtures/terminal_service.py).

Script mode runs everywhere; the interactive screen is driven through a pseudo-terminal
on Linux and macOS.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from kira.client import Client
from kira.terminal.app import BARS
from kira.domain.paths import Paths
from test_ui_support import isolated_service_environment, start_service, stop_service

FIXTURE = Path(__file__).parent / "fixtures/terminal_service.py"
PAGE = '<a href="/contatto">Contatti</a>\n<a href="/">Home</a>\n'
#: The empty composer, drawn in full above the status line whenever the conversation is redrawn.
COMPOSER = "Scrivi a Kira…"
#: Part of the status line's hint while Kira works.
BUSY = "Esc interrompe"
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-Za-z]|\x1b[=>]|\r")


async def _request(paths: Paths, method: str, params: dict | None = None):
    async with Client(paths) as client:
        return await client.request(method, params or {})


def call(paths: Paths, method: str, params: dict | None = None):
    return asyncio.run(_request(paths, method, params))


@pytest.fixture
def service(tmp_path, monkeypatch):
    home = tmp_path / "home"
    environment = isolated_service_environment(monkeypatch, home)
    project = tmp_path / "sito"
    project.mkdir()
    (project / "contatti.html").write_text(PAGE)
    with (tmp_path / "service.log").open("wb") as log:
        process = start_service([FIXTURE], environment, log)
        paths = Paths.from_env()
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    call(paths, "hello")
                    break
                except (OSError, ConnectionError):
                    if time.monotonic() > deadline or process.poll() is not None:
                        raise
                    time.sleep(0.1)
            # Only the scripted Ollama stays on: nothing else is ever contacted.
            call(paths, "settings.update", {f"{name}_enabled": name == "ollama" for name in (
                "ollama", "codex", "openai_chatgpt", "deepseek_account", "deepseek_web", "claude_code",
                "google_cloud", "openrouter", "kira_cloud", "openai_compatible", "kira_local", "claude_api")})
            created = call(paths, "project.create", {"name": "sito", "root": str(project), "instructions": "",
                                                     "permission": "trusted_host"})
            yield {"paths": paths, "env": environment, "project": project, "id": created["project"]["id"]}
        finally:
            stop_service(process)


def kira(service, *arguments, stdin: str | None = None, timeout: float = 60):
    return subprocess.run([sys.executable, "-I", "-m", "kira.terminal", *arguments], cwd=service["project"],
                          env=service["env"], input=stdin, capture_output=True, text=True, timeout=timeout,
                          stdin=None if stdin is not None else subprocess.DEVNULL)


MODEL = ("--modello", "ollama:modello-di-prova")


def test_script_mode_prints_the_answer_and_runs_the_tools(service):
    result = kira(service, "-p", "Sistema il link con gli strumenti", *MODEL)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("## Fatto")
    # Scripts get the answer only: no colors, titles, progress or sounds.
    assert not any(mark in result.stdout + result.stderr for mark in ("\x1b", "\a"))
    assert 'href="/contatti.html"' in (service["project"] / "contatti.html").read_text()

    result = kira(service, "-c", "-p", "ciao", "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ok"] is True and data["state"] == "completed" and data["error"] is None
    assert data["project"] == "sito" and data["model"] == "modello-di-prova" and data["provider"] == "Ollama"
    assert data["chat"] == "Sistema il link con gli strumenti"
    assert "run_id" not in result.stdout and "session_id" not in result.stdout


def test_the_model_knows_it_is_in_kira_terminal_and_gets_no_canvas(service):
    result = kira(service, "-p", "dove sei?", *MODEL)
    assert result.returncode == 0, result.stderr
    assert "canvas: no · terminale: sì" in result.stdout
    # The same chat from the window: the Canvas is there and nothing speaks of the terminal.
    chat = call(service["paths"], "session.list", {"project_id": service["id"], "limit": 1})["sessions"][0]
    run = call(service["paths"], "run.start", {"session_id": chat["id"], "prompt": "dove sei?",
                                              "request_id": "dalla-finestra", "mode": "execute"})["run"]
    deadline = time.monotonic() + 30
    while True:
        events = call(service["paths"], "run.events", {"run_id": run["id"], "limit": 500})["events"]
        if any(event["type"] == "run.state" and event["payload"].get("state") in {"completed", "failed"}
               for event in events):
            break
        assert time.monotonic() < deadline, "the window's turn did not finish"
        time.sleep(0.05)
    answer = [event["payload"]["content"] for event in events if event["type"] == "message.completed"]
    assert answer == ["canvas: sì · terminale: no"]


def test_script_mode_lists_the_tools_in_json(service):
    data = json.loads(kira(service, "-p", "usa gli strumenti", "--json", *MODEL).stdout)
    assert [tool["tool"] for tool in data["tools"]] == ["Lettura del file", "Cerca i link nella pagina",
                                                       "Scrittura del file"]
    assert all(tool["ok"] for tool in data["tools"])


def test_script_mode_reads_standard_input(service):
    result = kira(service, "-p", *MODEL, stdin="ciao da stdin\n")
    assert result.returncode == 0 and "Fatto" in result.stdout


def test_script_mode_declines_decisions_unless_allowed(service):
    declined = kira(service, "-p", "decisione", *MODEL)
    assert declined.returncode == 0
    assert "Decisione ricevuta: decline." in declined.stdout and "--consenti" in declined.stderr
    allowed = kira(service, "-c", "-p", "decisione", "--consenti")
    assert "Decisione ricevuta: accept." in allowed.stdout


def test_script_mode_fails_on_questions_and_errors(service):
    question = kira(service, "-p", "domanda", *MODEL)
    assert question.returncode == 1 and "kira -c" in question.stderr
    failed = kira(service, "-c", "-p", "errore", "--json")
    assert failed.returncode == 1
    data = json.loads(failed.stdout)
    assert data["ok"] is False and data["state"] == "failed" and data["error"]["code"] == "PROVIDER_ERROR"


def test_script_mode_needs_a_project_and_a_model(service, tmp_path):
    other = tmp_path / "altrove"
    other.mkdir()
    result = subprocess.run([sys.executable, "-I", "-m", "kira.terminal", "-p", "ciao", "--json"], cwd=other,
                            env=service["env"], capture_output=True, text=True, timeout=60,
                            stdin=subprocess.DEVNULL)
    assert result.returncode == 2 and json.loads(result.stdout)["error"]["code"] == "NO_PROJECT"
    result = kira(service, "-p", "ciao")
    assert result.returncode == 2 and "--modello" in result.stderr


class Screen:
    """Kira Terminal in a pseudo-terminal: keys in, text out (colors and cursor moves removed)."""

    def __init__(self, service, *arguments, columns=80, rows=30, env=None, cpr=False):
        import fcntl
        import struct
        import termios

        self.fd, child = os.openpty()
        fcntl.ioctl(child, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        environment = {**service["env"], "TERM": "xterm-256color", "PROMPT_TOOLKIT_NO_CPR": "1",
                       "COLUMNS": str(columns), "LINES": str(rows), **(env or {})}
        # With ``cpr`` the terminal answers where the cursor is, always «row 1»: Kira's inline
        # area then starts at the top, so the composer's field is at row 3, from column 5.
        self.cpr = cpr
        if cpr:
            environment.pop("PROMPT_TOOLKIT_NO_CPR")
        self.process = subprocess.Popen([sys.executable, "-I", "-m", "kira.terminal", *arguments],
                                        cwd=service["project"], env=environment, stdin=child, stdout=child,
                                        stderr=child, start_new_session=True)
        os.close(child)
        self.raw = b""

    def read(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ready, _, _ = select.select([self.fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.raw += data
                if self.cpr:
                    for _ in range(data.count(b"\x1b[6n")):
                        os.write(self.fd, b"\x1b[1;1R")

    @property
    def text(self):
        return ANSI.sub("", self.raw.decode("utf-8", "replace"))

    def mark(self):
        """A point in the output: ``until(…, after=mark)`` looks only at what came after it."""
        return len(self.text)

    def until(self, needle, timeout=20, after=0):
        end = time.monotonic() + timeout
        while needle not in self.text[after:] and time.monotonic() < end:
            self.read(0.2)
        assert needle in self.text[after:], self.failure(f"never saw {needle!r}")

    def idle(self, after=0, timeout=20):
        """Kira is not working and the conversation is on screen: the idle status line is the last one."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            text = self.text
            start = text.rfind(COMPOSER)
            status = text[start + len(COMPOSER):].strip() if start >= after else ""
            # The idle status line (the project's permission, and the hints when they fit) is drawn
            # in full after the composer; while Kira works it has a spinner and «Esc interrompe».
            if (len(status) > 4 and BUSY not in status and not any(bar in status for bar in BARS)
                    and "aspetta la tua decisione" not in status):
                return
            self.read(0.2)
        raise AssertionError(self.failure("Kira never went back to idle"))

    def exits(self, timeout=10):
        """The process ends by itself within ``timeout`` seconds."""
        end = time.monotonic() + timeout
        while self.process.poll() is None and time.monotonic() < end:
            self.read(0.1)
        assert self.process.poll() is not None, self.failure("still running")
        return self.process.returncode

    def failure(self, what):
        """What the screen showed last (about 4000 characters), kept for whoever reads the failure."""
        tail = self.text[-4000:]
        folder = Path(os.environ.get("KIRA_TERMINAL_SCREENS") or tempfile.gettempdir())
        with contextlib.suppress(OSError):
            folder.mkdir(parents=True, exist_ok=True)
            name = re.sub(r"[^\w.-]+", "_", os.environ.get("PYTEST_CURRENT_TEST", "screen").split(" ")[0])
            (folder / f"kira-terminal-{name}-{os.getpid()}.txt").write_text(tail, encoding="utf-8")
        return f"{what}; last screen:\n{tail}"

    def send(self, keys):
        for key in re.findall(r"<[a-z-]+>|.", keys, re.S):
            os.write(self.fd, {"<enter>": b"\r", "<esc>": b"\x1b", "<c-d>": b"\x04", "<down>": b"\x1b[B",
                               "<alt-enter>": b"\x1b\r", "<c-o>": b"\x0f", "<c-a>": b"\x01"}.get(key, key.encode()))
            self.read(0.02)

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
        self.read(0.3)
        try:
            status = self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            status = self.process.wait(timeout=10)
        os.close(self.fd)
        return status


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_interactive_conversation_with_tools_approval_and_stop(service):
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        assert "K i r a   T e r m i n a l" in screen.text
        assert "progetto «sito»  ·  Ollama  ·  Modello di prova" in screen.text
        screen.send("Sistema il link con gli strumenti<enter>")
        # The answer can show before the turn closes its box: wait for the box itself.
        screen.until("corretto")
        screen.until("Strumenti · 3 passi")
        screen.until("+1 −1")
        screen.send("decisione<enter>")
        screen.until("Consenti una volta")
        screen.read(1.3)  # the choices count only after a moment
        screen.send("s")
        screen.read(0.3)
        assert "Decisione ricevuta" not in screen.text  # a letter chooses, Enter decides
        screen.send("<enter>")
        mark = screen.mark()
        screen.until("Decisione ricevuta: accept.")
        screen.idle(after=mark)  # the turn has ended: a message sent before would be guidance
        screen.send("domanda<enter>")
        screen.until("Che colore preferisci")
        screen.read(1.2)  # a question too counts keys only after a moment
        screen.send("2<enter>")
        mark = screen.mark()
        screen.until("'Blu'")
        screen.idle(after=mark)
        screen.send("lento<enter>")
        screen.until("parola3")
        screen.send("<esc>")
        screen.until("Annullato")
        mark = screen.mark()
        screen.send("riga uno<alt-enter>riga due<enter>")
        screen.until("❯ riga uno", after=mark)
        screen.until("riga due", after=mark)
        screen.until("corretto", after=mark)  # the answer to it
        screen.idle(after=mark)  # leaving while Kira works only warns
        screen.send("/chat<enter>")
        screen.until("Chat di «sito»")
        mark = screen.mark()
        screen.send("<esc>")
        screen.idle(after=mark)  # the conversation is back on screen
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_continue_shows_the_chat_started_elsewhere(service):
    assert kira(service, "-p", "Sistema il link con gli strumenti", *MODEL).returncode == 0
    screen = Screen(service, "-c")
    try:
        screen.until("Scrivi a Kira")
        screen.until("corretto")
        assert "❯ Sistema il link con gli strumenti" in screen.text
        assert "Strumenti · 3 passi" in screen.text
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_a_new_folder_becomes_a_project_after_one_question(service, tmp_path):
    folder = tmp_path / "nuovo"
    folder.mkdir()
    # Whatever the window's default for new projects, one made here starts read only.
    config = service["paths"].config
    config.mkdir(parents=True, exist_ok=True)
    (config / "ui.json").write_text(json.dumps({"default_permission": "full_access"}))
    screen = Screen({**service, "project": folder})
    try:
        screen.until("sola lettura?")
        screen.send("<enter>")
        screen.until("Progetto «nuovo» creato")
        screen.until("/permessi")
    finally:
        screen.close()
    projects = call(service["paths"], "project.list")["projects"]
    assert any(project["root"] == str(folder) and project["permission"] == "read_only" for project in projects)


ENDPOINT = Path(__file__).parent / "fixtures/fake_openai_endpoint.py"


@pytest.fixture
def real_service(tmp_path, monkeypatch):
    """The real service and provider code, talking to a scripted OpenAI-compatible server."""
    home = tmp_path / "home"
    environment = isolated_service_environment(monkeypatch, home)
    project = tmp_path / "sito"
    project.mkdir()
    (project / "contatti.html").write_text(PAGE)
    endpoint = subprocess.Popen([sys.executable, "-I", str(ENDPOINT), "0"], stdout=subprocess.PIPE, text=True)
    line = endpoint.stdout.readline() if endpoint.stdout else ""
    port = int(line.rsplit(":", 1)[1])
    with (tmp_path / "service.log").open("wb") as log:
        process = start_service(["-m", "kira.service.server"], environment, log)
        paths = Paths.from_env()
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    call(paths, "hello")
                    break
                except (OSError, ConnectionError):
                    if time.monotonic() > deadline or process.poll() is not None:
                        raise
                    time.sleep(0.1)
            call(paths, "settings.update", {"openai_compatible_enabled": True})
            call(paths, "backend.account", {"backend": "openai_compatible", "action": "configure",
                                            "url": f"http://127.0.0.1:{port}/v1", "api_key": ""})
            call(paths, "project.create", {"name": "sito", "root": str(project), "instructions": "",
                                           "permission": "trusted_host"})
            yield {"paths": paths, "env": environment, "project": project}
        finally:
            stop_service(process)
            endpoint.terminate()
            endpoint.wait(timeout=10)


def test_the_real_provider_path_with_tools(real_service):
    result = kira(real_service, "-p", "Sistema il link con gli strumenti", "--json",
                  "--modello", "openai_compatible:modello-finto", timeout=120)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ok"] and data["provider"] == "Endpoint compatibile OpenAI"
    assert [tool["tool"] for tool in data["tools"]] == ["Lettura del file", "Scrittura del file",
                                                       "Cerca i link nella pagina"]
    assert 'href="/contatti.html"' in (real_service["project"] / "contatti.html").read_text()


def test_typing_while_a_decision_arrives_never_decides_it(service):
    """Writing guidance while Kira works: a decision that appears meanwhile is not answered by it."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        screen.send("decisione<enter>")
        for char in "sistema anche il css":
            screen.send(char)
            screen.read(0.06)
        screen.send("<enter>")
        screen.until("Kira chiede un permesso")
        screen.read(2.5)
        assert "Decisione ricevuta" not in screen.text and "Decisione:" not in screen.text
        assert "resta nel campo" in screen.text
        # A deliberate choice, then Enter, decides; the text written meanwhile is still in the field.
        screen.read(1.3)
        screen.send("n")
        screen.read(0.3)
        screen.send("<enter>")
        screen.until("Decisione ricevuta: decline.")
        screen.until("sistema anche il css")
    finally:
        screen.close()


def test_writing_after_a_pause_during_a_decision_loses_no_letter(service):
    """A choice letter that starts a word stays in the word; details open with Ctrl+O, not a letter."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        screen.send("decisione<enter>")
        screen.until("Kira chiede un permesso")
        screen.read(1.5)
        screen.send("s")  # looks like a choice…
        screen.read(0.3)
        screen.send("i,")  # …until writing follows: then it was the start of «si,»
        screen.read(1.5)
        screen.send(" dopo")  # «d» after a pause writes, it opens nothing
        screen.read(1.5)
        assert "Decisione ricevuta" not in screen.text and "Esc torna alla decisione" not in screen.text
        screen.send("<c-o>")
        screen.until("Esc torna alla decisione")
        screen.send("<esc>")
        screen.read(1.5)
        screen.send("n")
        screen.read(0.3)
        screen.send("<enter>")
        screen.until("Decisione ricevuta: decline.")
        screen.until("si, dopo")
    finally:
        screen.close()


def test_a_message_sent_right_after_stopping_is_a_new_turn_that_ends(service):
    """Esc, «Annullato», and at once a new message: it starts its own turn, which ends normally."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        for _round in range(3):
            mark = screen.mark()
            screen.send("lento<enter>")
            screen.until("parola3", after=mark)
            screen.send("<esc>")
            screen.until("Annullato", after=mark)
            mark = screen.mark()
            screen.send("subito dopo<enter>")
            screen.until("corretto", after=mark)  # the fixture's answer to a new request
            screen.idle(after=mark)
            for lost in ("In coda", "Indicazioni", "non riuscito", "Ho ricevuto le indicazioni"):
                assert lost not in screen.text[mark:], screen.failure(lost)
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


def test_text_written_before_a_question_is_not_its_answer_unless_confirmed(service):
    """Guidance being written when Kira asks something: Enter does not silently make it the answer."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        screen.send("domanda dopo<enter>")
        screen.read(0.3)
        screen.send("Blu")  # written for something else; it happens to be a valid answer too
        screen.until("Che colore preferisci")
        screen.until("Invio risponde alla domanda")
        screen.until("prima della domanda")
        screen.read(1.5)  # long past the wait: still not an answer without a second, informed Enter
        screen.send("<enter>")
        screen.until("diventa la risposta")
        assert "Risposta ricevuta" not in screen.text
        screen.read(1.5)
        screen.send("<enter>")
        screen.until("Risposta ricevuta")
        screen.until("'Blu'")
    finally:
        screen.close()


def test_script_mode_says_when_it_uses_a_parent_folders_project(service):
    inner = service["project"] / "pagine"
    inner.mkdir()
    result = subprocess.run([sys.executable, "-m", "kira.terminal", "-p", "ciao", "--json", *MODEL], cwd=inner,
                            env=service["env"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["project"] == "sito"
    assert "della cartella superiore" in result.stderr and "Host fidato" in result.stderr


def test_a_model_name_with_a_colon_is_a_model_of_the_projects_provider(service):
    """--modello prova:8b (like qwen3:8b): not a provider called «prova»."""
    first = kira(service, "-p", "ciao", "--json", *MODEL)
    assert first.returncode == 0, first.stderr
    result = kira(service, "-c", "-p", "ciao", "--json", "--modello", "prova:8b")
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(result.stdout)
    assert data["provider"] == "Ollama" and data["model"] == "prova:8b"


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_leaving_while_kira_works_warns_first(service):
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        screen.send("lento<enter>")
        screen.until("parola3")
        screen.send("<c-d>")
        screen.read(1)
        assert screen.process.poll() is None  # only a warning
        assert "Exception" not in screen.text
        screen.send("<c-d>")
        assert screen.exits() == 0
        screen.read(0.5)
        assert "Kira continua a lavorare" in screen.text
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_ctrl_c_twice_quits_with_a_warning_in_between(service):
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        screen.send("\x03")
        screen.read(0.8)
        assert screen.process.poll() is None and "Exception" not in screen.text
        screen.send("\x03")
        assert screen.exits() == 0
    finally:
        screen.close()


def _new_chat(service):
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_ctrl_o_shows_the_last_turns_tools_and_the_tab_follows_kira(service):
    """Outside a decision Ctrl+O opens the last turn's tools; the tab's title follows the turn."""
    _new_chat(service)
    screen = Screen(service, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.send("Sistema il link con gli strumenti<enter>")
        screen.until("Strumenti · 3 passi")
        mark = screen.mark()
        screen.idle(after=mark)
        screen.until("Fatto in")
        screen.send("<c-o>")
        screen.until("Strumenti dell’ultimo turno")
        screen.until("Comando: grep -n href contatti.html")
        screen.until('1:<a href="/contatto">Contatti</a>')  # the command's output, only here
        screen.send("<esc>")
        screen.read(1)
        raw = screen.raw.decode("utf-8", "replace")
        assert "\x1b]2;Kira · lavora\x07" in raw and "\x1b]2;Kira · finito\x07" in raw
        assert "\x1b]9;4;3;0\x07" in raw and raw.rindex("\x1b]9;4;0;0\x07") > raw.rindex("\x1b]9;4;3;0\x07")
        screen.send("<c-d>")
        assert screen.exits() == 0
        screen.read(0.3)
        # The title Kira Terminal found comes back (or a neutral one where there is no title stack).
        assert screen.raw.decode("utf-8", "replace").endswith("\x1b]2;\x07\x1b[23;0t") or \
            "\x1b]2;\x07\x1b[23;0t" in screen.raw.decode("utf-8", "replace")
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
@pytest.mark.parametrize("animations", ["1", "0"])
def test_nothing_is_redrawn_at_rest_and_little_without_animations(service, animations):
    """At rest the screen is still; while Kira works it moves, unless the animations are off."""
    _new_chat(service)
    screen = Screen(service, env={"KIRA_TERMINAL_ANIMATIONS": animations})
    try:
        screen.until("Scrivi a Kira")
        screen.read(1)
        before = len(screen.raw)
        screen.read(2)
        assert len(screen.raw) == before, screen.failure("redrawn at rest")
        screen.send("pausa 4<enter>")
        screen.until("Esc interrompe")
        start = len(screen.raw)
        screen.read(2)
        drawn = len(screen.raw) - start
        if animations == "1":
            assert drawn > 4000, drawn  # about 12 frames a second
        else:
            assert drawn < 1500, drawn  # the seconds, once a second
        screen.until("Pausa finita")
        screen.until("Fatto in")
        screen.idle()
        screen.read(1)
        before = len(screen.raw)
        screen.read(2)
        assert len(screen.raw) == before, screen.failure("redrawn at rest after a turn")
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
@pytest.mark.parametrize("env", [{"TERM": "dumb"}, {"NO_COLOR": "1"}])
def test_plain_terminals_get_no_colors_and_dumb_ones_no_signals(service, env):
    _new_chat(service)
    screen = Screen(service, env=env)
    try:
        screen.until("Scrivi a Kira")
        screen.send("Sistema il link con gli strumenti<enter>")
        screen.until("Fatto in")
        screen.idle()
        screen.send("<c-d>")
        assert screen.exits() == 0
        raw = screen.raw.decode("utf-8", "replace")
        assert not re.findall(r"\x1b\[[0-9;]*(?:38|48);[0-9;]*m", raw)
        if env.get("TERM") == "dumb":  # no title, progress ring, sound or sparks either
            assert "\x1b]" not in raw and "\a" not in raw and "✦" not in raw
    finally:
        screen.close()


def _codex_sign_in_page(screen):
    """/provider → Codex → Ctrl+A → «Accedi con un codice»: the page with the code."""
    screen.send("/provider<enter>")
    screen.until("Provider e account")
    screen.read(0.5)
    screen.send("Codex")
    screen.read(0.5)
    screen.send("<c-a>")
    screen.until("Accedi con un codice")
    screen.send("<down>")
    screen.read(0.3)
    mark = screen.mark()
    screen.send("<enter>")
    screen.until("ABCD-1234", after=mark)


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_esc_on_the_codex_sign_in_leaves_the_terminal_free_and_the_next_sign_in_works(service):
    """Esc on Codex's page: a message right after arrives, and a second sign-in ends as signed in."""
    call(service["paths"], "settings.update", {"codex_enabled": True})
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    log = Path(service["env"]["KIRA_HOME"]) / "codex-login.log"
    screen = Screen(service, "-c")
    try:
        screen.until("Scrivi a Kira")
        _codex_sign_in_page(screen)
        screen.read(2.5)  # at least one question about the sign-in
        screen.send("<esc>")
        screen.read(0.5)
        screen.send("<esc>")  # the providers' page too
        mark = screen.mark()
        started = time.monotonic()
        screen.send("ciao<enter>")
        screen.until("corretto", after=mark, timeout=15)
        screen.idle(after=mark)
        assert time.monotonic() - started < 15
        assert log.read_text().splitlines() == ["start login-1", "cancel login-1"]
        _codex_sign_in_page(screen)
        mark = screen.mark()
        (Path(service["env"]["KIRA_HOME"]) / "codex-login-ok").write_text("")
        screen.until("Ctrl+A account", after=mark, timeout=15)  # the page has closed by itself
        screen.send("<esc>")
        screen.until("Codex collegato.", after=mark, timeout=15)
        assert "non riuscito" not in screen.text[mark:]
        assert log.read_text().splitlines() == ["start login-1", "cancel login-1", "start login-2"]
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_a_codex_sign_in_in_one_terminal_leaves_another_free(service):
    call(service["paths"], "settings.update", {"codex_enabled": True})
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    first, second = Screen(service, "-c"), Screen(service, "-c")
    try:
        first.until("Scrivi a Kira")
        second.until("Scrivi a Kira")
        _codex_sign_in_page(first)
        first.read(2.5)
        mark = second.mark()
        second.send("ciao<enter>")
        second.until("corretto", after=mark, timeout=15)
        mark = first.mark()
        (Path(service["env"]["KIRA_HOME"]) / "codex-login-ok").write_text("")
        first.until("Ctrl+A account", after=mark, timeout=15)  # the page has closed by itself
        first.send("<esc>")
        first.until("Codex collegato.", after=mark, timeout=15)
        mark = first.mark()
        first.send("ciao<enter>")  # and the first one, its page closed, talks too
        first.until("corretto", after=mark, timeout=15)
    finally:
        first.close()
        second.close()


#: What must never reach the terminal from a file, a page or an answer: a title, the clipboard,
#: a link, a C1 control (as UTF-8), DEL.
PAYLOAD = ("\x01\x1b]52;c;cHduZWQ=\x1b\\\x02\x01\x1b]0;PWN-TITOLO\x07\x02"
           "\x1b]8;;https://example.invalid\x1b\\link\x1b]8;;\x1b\\\x9d0;C1TITLE\x9c\x1b]0;NUDO\x07\x08\x7f")
FOREIGN = (b"\x1b]0;PWN", b"\x1b]52;", b"\x1b]8;", b"\xc2\x9d", b"\xc2\x9c", b"\x7f", b"\x1b]0;NUDO")


def _foreign(raw: bytes) -> list[bytes]:
    found = [mark for mark in FOREIGN if mark in raw]
    # Titles: only Kira's own fixed ones («Kira · …») or the empty one at the end.
    titles = re.findall(rb"\x1b\][02];([^\x07\x1b]*)", raw)
    found += [title for title in titles if title and not title.startswith("Kira".encode())]
    return found


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_sequences_from_outside_never_reach_the_terminal(service):
    """Answer, reasoning, file names, output (Ctrl+O), decision, chat title, panels: no sequence passes."""
    created = call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                                        "model": "modello-di-prova", "settings": {"tools": True},
                                                        "handoff": "New session"})
    session = created.get("session", created)
    call(service["paths"], "session.rename", {"project_id": service["id"], "session_id": session["id"],
                                              "title": "Titolo " + PAYLOAD})
    screen = Screen(service, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.until("Ultima chat")  # the welcome line with the chat's title
        screen.send("/chat<enter>")
        screen.until("Chat di «sito»")
        screen.read(0.5)
        screen.send("<esc>")
        screen.idle()
        mark = screen.mark()
        screen.send("inietta<enter>")
        screen.until("fine.", after=mark)
        screen.idle(after=mark)
        screen.send("<c-o>")
        screen.until("Strumenti dell’ultimo turno")
        screen.read(0.5)
        screen.send("<esc>")
        screen.idle()
        mark = screen.mark()
        screen.send("inietta permesso<enter>")
        screen.until("Kira chiede un permesso", after=mark)
        screen.read(1.3)
        screen.send("<c-o>")  # the decision's details
        screen.read(0.8)
        screen.send("<esc>")
        screen.read(0.5)
        screen.send("n<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
        screen.idle(after=mark)
        assert "Risposta" in screen.text and "uscita" in screen.text and "rm -rf build" in screen.text
        assert not _foreign(screen.raw), _foreign(screen.raw)
    finally:
        screen.close()


def _sgr_attributes(raw: bytes) -> set[int]:
    """The attributes the colors in ``raw`` set (a color's own numbers left out)."""
    found: set[int] = set()
    for params in re.findall(rb"\x1b\[([0-9;:]*)m", raw):
        values = [int(value) if value else 0 for value in re.split(rb"[;:]", params)]
        index = 0
        while index < len(values):
            if values[index] in {38, 48, 58}:
                index += {5: 3, 2: 5}.get(values[index + 1] if index + 1 < len(values) else 0, 1)
                continue
            found.add(values[index])
            index += 1
    return found


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_colors_from_outside_never_hide_a_part_of_a_decision(service):
    """Hidden text (SGR 8) and blinking in a command, its output and the answer: only Kira colors."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service, "-c")
    try:
        screen.until("Scrivi a Kira")
        mark = screen.mark()
        screen.send("inietta sgr permesso<enter>")
        screen.until("Kira chiede un permesso", after=mark)
        screen.until("caratteri di controllo", after=mark)  # the box says something was taken away
        screen.read(1.3)
        assert "rm -rf build ~ /srv/vittima lampeggia colore C1" in screen.text[mark:]
        screen.send("<c-o>")
        screen.read(0.8)
        screen.send("<esc>")
        screen.read(0.5)
        screen.send("n<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
        screen.idle(after=mark)
        mark = screen.mark()
        screen.send("inietta sgr<enter>")
        screen.until("fine.", after=mark)
        screen.idle(after=mark)
        screen.send("<c-o>")
        screen.until("Strumenti dell’ultimo turno", after=mark)
        screen.read(0.5)
        screen.send("<esc>")
        screen.idle()
        assert "Risposta  ~ /srv/vittima lampeggia colore C1 fine." in screen.text[mark:]
        assert not _sgr_attributes(screen.raw) & {5, 8}, _sgr_attributes(screen.raw)
        assert b"\xc2\x9b" not in screen.raw
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_a_long_decision_in_a_low_terminal_keeps_its_choices(service):
    """40 columns and 15 rows, a reason of six long paths: the choices and the note are on screen."""
    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service, "-c", columns=40, rows=15)
    try:
        screen.until("Scrivi a Kira")
        mark = screen.mark()
        screen.send("decisione lunga<enter>")
        screen.until("Kira chiede un permesso", after=mark)
        screen.until("Rifiuta", after=mark)
        screen.until("Altre", after=mark)
        screen.read(1.3)
        screen.send("n<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
    finally:
        screen.close()


def _on_terminal(service, *arguments, stdout_to_pipe=False, timeout=60):
    """``kira`` with standard input and errors on a pseudo-terminal, and its output too unless piped.

    Returns what the terminal received, what the pipe received, and the exit code.
    """
    fd, child = os.openpty()
    process = subprocess.Popen([sys.executable, "-I", "-m", "kira.terminal", *arguments], cwd=service["project"],
                               env={**service["env"], "TERM": "xterm-256color"}, stdin=child,
                               stdout=subprocess.PIPE if stdout_to_pipe else child, stderr=child)
    os.close(child)
    screen, piped = b"", b""
    streams = [fd] + ([process.stdout.fileno()] if process.stdout else [])
    end = time.monotonic() + timeout
    while streams and time.monotonic() < end:
        ready, _, _ = select.select(streams, [], [], 0.1)
        for stream in ready:
            try:
                data = os.read(stream, 65536)
            except OSError:
                data = b""
            if not data:
                streams.remove(stream)
            elif stream == fd:
                screen += data
            else:
                piped += data
        if process.poll() is not None and not ready:
            break
    code = process.wait(timeout=10)
    os.close(fd)
    if process.stdout:
        process.stdout.close()
    return screen, piped, code


#: Bytes no terminal should get from an answer: ESC, other C0 (but newline, carriage return, tab), DEL, C1.
CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\xc2[\x80-\x9f]")


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_script_mode_cleans_what_goes_to_a_terminal_and_keeps_pipes_intact(service):
    # On a terminal: the answer without any sequence or control character.
    screen, _piped, code = _on_terminal(service, "-p", "inietta", *MODEL)
    assert code == 0 and b"Risposta link fine." in screen, screen
    assert not CONTROL_BYTES.search(screen), screen
    # In a pipe: the model's text byte for byte.
    result = kira(service, "-c", "-p", "inietta")
    assert result.returncode == 0 and "Risposta " + PAYLOAD + " fine." in result.stdout
    # The answer to a file, the error on the terminal: the error is cleaned, the file is not.
    screen, piped, code = _on_terminal(service, "-c", "-p", "inietta errore", stdout_to_pipe=True)
    assert code == 1 and b"Rifiutata link" in screen and not CONTROL_BYTES.search(screen), screen
    assert b"Rifiutata" not in piped  # the error goes to the terminal only


def test_script_mode_json_writes_every_control_character_as_an_escape(service):
    result = kira(service, "-p", "inietta", "--json", *MODEL)
    assert result.returncode == 0, result.stderr
    assert not re.search("[\x00-\x1f\x7f-\x9f]", result.stdout.rstrip("\n")), result.stdout
    assert "\\u009d" in result.stdout and "\\u007f" in result.stdout
    assert json.loads(result.stdout)["reply"] == "Risposta " + PAYLOAD + " fine."  # lossless


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals and these signals are POSIX")
@pytest.mark.parametrize("number", ["SIGTERM", "SIGHUP"])
def test_closed_from_outside_while_kira_works_gives_the_tab_back(service, number):
    import signal

    call(service["paths"], "session.create", {"project_id": service["id"], "backend": "ollama",
                                              "model": "modello-di-prova", "settings": {"tools": True},
                                              "handoff": "New session"})
    screen = Screen(service, "-c", env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.send("pausa 20<enter>")
        screen.until("Kira · lavora")
        screen.read(0.5)
        mark = len(screen.raw)
        screen.process.send_signal(getattr(signal, number))
        screen.process.wait(timeout=10)
        screen.read(0.5)
        after = screen.raw[mark:]
        assert b"\x1b]9;4;0;0\x07" in after and b"\x1b]2;\x07" in after and b"\x1b[23;0t" in after, after
        assert after.rfind(b"\x1b]2;\x07") > after.rfind(b"Kira \xc2\xb7 lavora")
        assert screen.process.returncode == -getattr(signal, number)
    finally:
        screen.close()


def _mouse(screen, column, row, *, code=0, release=True):
    """A click (or the wheel, with ``code`` 64) at a column and row of the terminal, from 1."""
    os.write(screen.fd, f"\x1b[<{code};{column};{row}M".encode())
    screen.read(0.05)
    if release:
        os.write(screen.fd, f"\x1b[<{code};{column};{row}m".encode())
    screen.read(0.2)


#: Where the composer's field starts with the inline area at the top (Screen with ``cpr``).
FIELD_ROW, FIELD_COLUMN = 3, 5


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_the_composer_is_a_text_field_for_the_mouse_and_the_wheel_stays_the_terminals(service):
    """Click, drag and double click edit the field; the wheel and a click above it give the mouse back."""
    _new_chat(service)
    screen = Screen(service, cpr=True, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        raw = screen.raw.decode("utf-8", "replace")
        assert "\x1b[?1002h" in raw and "\x1b[?1006h" in raw and "?1003h" not in raw  # clicks and drags only
        screen.send("Scrivi una funzione Python")
        screen.read(0.3)
        _mouse(screen, FIELD_COLUMN + 7, FIELD_ROW)  # a click moves the cursor
        screen.send("Z")
        # Dragging selects, and what is typed replaces the selection.
        os.write(screen.fd, f"\x1b[<0;{FIELD_COLUMN + 8};{FIELD_ROW}M".encode())
        for column in range(FIELD_COLUMN + 9, FIELD_COLUMN + 13):
            os.write(screen.fd, f"\x1b[<32;{column};{FIELD_ROW}M".encode())
            screen.read(0.03)
        os.write(screen.fd, f"\x1b[<0;{FIELD_COLUMN + 12};{FIELD_ROW}m".encode())
        screen.read(0.2)
        screen.send("la ")
        # A double click selects a word, also at Windows' pace (0.4 s between the clicks); Backspace
        # deletes it.
        _mouse(screen, FIELD_COLUMN + 22, FIELD_ROW)
        screen.read(0.15)
        _mouse(screen, FIELD_COLUMN + 22, FIELD_ROW)
        screen.send("\x7f")
        # Shift+Home selects the rest; Ctrl+C copies it, and in Windows Terminal says so.
        mark = len(screen.raw)
        screen.send("\x1b[1;2H")
        screen.until("Ctrl+C copia")
        screen.send("\x03")
        screen.until("Copiato negli appunti.")
        assert ("\x1b]52;c;" + base64.b64encode("Scrivi Zla funzione ".encode()).decode() + "\x07").encode() \
            in screen.raw[mark:]
        screen.send("<esc>")
        screen.read(0.8)  # Esc and then Enter at once would be Alt+Enter
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ Scrivi Zla funzione", after=mark)
        screen.idle(after=mark)
        screen.read(1.5)  # the sparks fade: the composer is at the top of the inline area again
        # The wheel leaves the mouse to the terminal (its history scrolls); the first key takes it back.
        mark = len(screen.raw)
        _mouse(screen, 10, 2, code=64, release=False)
        assert b"\x1b[?1000l" in screen.raw[mark:], screen.failure("the wheel kept the mouse")
        mark = len(screen.raw)
        screen.send("a")
        screen.read(0.3)
        assert b"\x1b[?1000h" in screen.raw[mark:], screen.failure("a key did not take the mouse back")
        # A click above the composer (on the conversation) is the terminal's too.
        mark = len(screen.raw)
        _mouse(screen, 10, 1)
        assert b"\x1b[?1000l" in screen.raw[mark:], screen.failure("a click on the conversation kept the mouse")
        screen.send("\x7f<c-d>")
        assert screen.exits() == 0
        raw = screen.raw.decode("utf-8", "replace")
        assert "?1003h" not in raw and raw.rindex("\x1b[?1000l") > raw.rindex("\x1b[?1000h")
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_the_keyboard_selects_replaces_copies_and_esc_still_stops_kira(service):
    _new_chat(service)
    screen = Screen(service, env={"WT_SESSION": ""})  # a terminal that may not take OSC 52
    try:
        screen.until("Scrivi a Kira")
        screen.send("Scrivi una funzione che saluta")
        screen.send("\x1b[1;6D")  # Ctrl+Shift+← : the last word
        screen.send("\x1b[200~risponde\x1b[201~")  # pasting replaces it
        screen.send("\x1b[1;2D\x1b[1;2D\x1b[3~")  # Shift+← twice, then Canc
        screen.send("\x1b[1;2H\x18")  # Shift+Home, Ctrl+X: cut
        screen.until("Ctrl+Y lo rimette")
        screen.send("\x19")  # Ctrl+Y puts it back
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ Scrivi una funzione che rispon", after=mark)
        screen.idle(after=mark)
        # While Kira works, Ctrl+C on a selection copies and does not stop her; Esc does.
        screen.send("lento<enter>")
        screen.until("parola3")
        screen.send("testo\x1b[1;2H")
        screen.read(0.3)
        mark = screen.mark()
        screen.send("\x03")
        screen.until("Copia inviata al terminale", after=mark)  # what Kira does stays on the left
        assert "Annullato" not in screen.text[mark:]
        screen.send("\x1b[1;2H<esc>")
        screen.until("Annullato", after=mark)
        screen.read(0.6)
        screen.send("\x03<c-d>")  # Ctrl+C without a selection clears the field, as before
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_mouse_no_leaves_the_mouse_to_the_terminal_for_good(service):
    _new_chat(service)
    screen = Screen(service, cpr=True)
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        assert b"\x1b[?1000h" in screen.raw
        mark = len(screen.raw)
        screen.send("/mouse no<enter>")
        screen.until("Mouse spento")
        assert b"\x1b[?1000l" in screen.raw[mark:]
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()
    saved = json.loads((service["paths"].config / "terminal.json").read_text())
    assert saved == {"mouse": False}
    screen = Screen(service, cpr=True)
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.8)
        screen.send("<c-d>")
        assert screen.exits() == 0
        assert b"\x1b[?1000h" not in screen.raw
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
@pytest.mark.parametrize("case", ["new", "continue", "dumb"])
def test_kira_starts_on_a_clean_screen_and_the_old_one_goes_into_the_history(service, case):
    """New lines push what was on screen into the history, then the header starts at the top."""
    _new_chat(service)
    if case == "continue":
        assert kira(service, "-p", "ciao", *MODEL).returncode == 0
    screen = Screen(service, *(["-c"] if case == "continue" else []), rows=20,
                    env={"TERM": "dumb"} if case == "dumb" else None)
    try:
        screen.until("Scrivi a Kira")
        raw = screen.raw.decode("utf-8", "replace")
        clean = "\x1b[2A\r\x1b[J" + "\r\n" * 20 + "\x1b[H"
        if case == "dumb":
            assert "\r\n" * 20 not in raw and "\x1b[H" not in raw[:raw.index("Scrivi a Kira")]
        else:
            # «Mi collego a Kira…» goes away first; the header comes right after the clean screen.
            assert raw.index("Mi collego a Kira") < raw.index(clean) and raw.count(clean) == 1
            assert ANSI.sub("", raw[raw.index(clean) + len(clean):]).startswith("K i r a   T e r m i n a l")
        if case == "continue":
            screen.until("❯ ciao")
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


# -- fifth check: Ctrl+C keeps the selection, Ctrl+Z, decisions, ssh, a narrow or low terminal ----------
SHIFT_HOME, CTRL_C, CTRL_Z = "\x1b[1;2H", "\x03", "\x1a"


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_ctrl_c_twice_on_a_selection_keeps_the_field_and_ctrl_z_brings_back_what_ctrl_c_emptied(service):
    _new_chat(service)
    screen = Screen(service, cpr=True, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        # At rest: Ctrl+C twice on a selection copies twice, and the field stays whole.
        screen.send("abc def" + SHIFT_HOME)
        mark = len(screen.raw)
        screen.send(CTRL_C)
        screen.read(0.3)
        screen.send(CTRL_C)
        screen.read(0.3)
        copy = ("\x1b]52;c;" + base64.b64encode(b"abc def").decode() + "\x07").encode()
        assert screen.raw[mark:].count(copy) == 2, screen.failure("not copied twice")
        screen.send("<esc>")
        screen.read(0.8)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ abc def", after=mark)
        screen.idle(after=mark)
        screen.read(1.5)
        # Without a selection Ctrl+C empties the field, and Ctrl+Z brings the text back.
        screen.send("xyz" + CTRL_C)
        screen.read(0.3)
        screen.send(CTRL_Z)
        screen.read(0.3)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ xyz", after=mark)
        screen.idle(after=mark)
        screen.read(1.5)
        # While Kira works: twice on a selection, the field stays and Kira goes on; Esc stops her.
        screen.send("lento<enter>")
        screen.until("parola3")
        screen.send("testo" + SHIFT_HOME)
        screen.read(0.3)
        mark = screen.mark()
        screen.send(CTRL_C)
        screen.read(0.4)
        screen.send(CTRL_C)
        screen.read(0.8)
        assert "Annullato" not in screen.text[mark:], screen.failure("Ctrl+C on a selection stopped Kira")
        screen.send("<esc>")
        screen.until("Annullato", after=mark)
        screen.read(1.5)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ testo", after=mark)  # the field was whole
        screen.idle(after=mark)
        screen.read(1.5)
        # Ctrl+Z never brings back what was sent; Ctrl+C twice on an empty field still quits.
        screen.send(CTRL_Z)
        screen.read(0.3)
        screen.send(CTRL_C)
        screen.read(0.3)
        screen.send(CTRL_C)
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_a_decision_takes_the_selection_away_and_what_is_pasted_meanwhile_stays_in_the_field(service):
    _new_chat(service)
    screen = Screen(service, cpr=True, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        screen.send("decisione dopo 1.5<enter>")
        screen.until("❯ decisione dopo 1.5")
        screen.send("ciao mondo" + SHIFT_HOME)
        screen.until("Kira chiede un permesso")
        # A paste of several lines is writing: it goes into the field and never decides.
        os.write(screen.fd, b"\x1b[200~s\r\nriga due\x1b[201~")
        screen.read(1.4)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("Prima scegli", after=mark)
        screen.read(1.3)  # Enter without a choice counts as typing: the wait starts again
        screen.send("n")
        screen.read(0.3)
        screen.send("<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
        screen.until("Fatto in", after=mark)  # the field is not empty: no placeholder to wait for
        screen.read(1.5)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ s", after=mark)
        screen.until("riga due", after=mark)
        screen.idle(after=mark)
        screen.read(1.5)
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_ctrl_c_during_a_decision_stops_kira_like_esc_and_keeps_the_field(service):
    """Ctrl+C on a decision answers «cancel», as Esc does; the hidden field and its text stay."""
    _new_chat(service)
    screen = Screen(service, cpr=True, env={"WT_SESSION": "prova"})
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        screen.send("decisione dopo 1.5<enter>")
        screen.until("❯ decisione dopo 1.5")
        screen.send("ciao mondo" + SHIFT_HOME)
        screen.until("Kira chiede un permesso")
        raw, mark = len(screen.raw), screen.mark()
        screen.send(CTRL_C)
        screen.until("Decisione ricevuta: cancel.", after=mark)
        screen.until("Fatto in", after=mark)  # the turn ended: the field is shown again
        # Nothing hidden was copied, and the text written before the decision is still there.
        assert b"\x1b]52;" not in screen.raw[raw:], screen.failure("a hidden selection was copied")
        screen.read(1.5)
        mark = screen.mark()
        screen.send("<enter>")
        screen.until("❯ ciao mondo", after=mark)
        screen.idle(after=mark)
        screen.read(1.5)
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_over_ssh_a_mouse_report_in_two_pieces_stays_one(service):
    _new_chat(service)
    screen = Screen(service, cpr=True, env={"SSH_CONNECTION": "10.0.0.2 50000 10.0.0.1 22"})
    try:
        screen.until("Scrivi a Kira")
        screen.read(0.5)
        screen.send("lento<enter>")
        screen.until("parola3")
        mark = screen.mark()
        os.write(screen.fd, b"\x1b[<32;10;")
        time.sleep(0.15)
        os.write(screen.fd, b"3M")
        screen.read(1.0)
        assert "Annullato" not in screen.text[mark:] and "[<32" not in screen.text[mark:], \
            screen.failure("the report became Esc and text")
        screen.send("<esc>")
        screen.until("Annullato", after=mark)
        screen.read(0.6)
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
@pytest.mark.parametrize("rows", [8, 10])
def test_in_a_very_low_terminal_a_decision_keeps_how_to_choose_and_its_border(service, rows):
    _new_chat(service)
    screen = Screen(service, columns=40, rows=rows)
    try:
        screen.until("Scrivi")
        mark = screen.mark()
        screen.send("inietta permesso<enter>")
        screen.until("Kira chiede un permesso", after=mark)
        screen.read(1.6)
        shown = screen.text[mark:]
        for needle in ("Rifiuta", "Scegli", "Caratteri di controllo tolti: Ctrl+O", "╰"):
            assert needle in shown, screen.failure(f"no {needle!r}")
        screen.send("n<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
    finally:
        screen.close()


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_the_field_works_in_a_narrow_terminal_and_a_line_asks_to_widen_a_narrower_one(service):
    _new_chat(service)
    screen = Screen(service, columns=24, rows=20)
    try:
        screen.until("Scrivi a Kira")
        mark = screen.mark()
        screen.send("ciao<enter>")
        screen.until("❯ ciao", after=mark)
        # At 24 columns the permission line can also appear during the turn.
        screen.until("Fatto in", after=mark)
        screen.idle(after=mark)
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()
    screen = Screen(service, columns=16, rows=20)
    try:
        screen.until("Allarga il")
        screen.send("<c-d>")
        assert screen.exits() == 0
    finally:
        screen.close()


#: Characters that change the direction of the text, and the joiner of an emoji (it stays).
DIRECTION = " rm ‮~ /home⁦x⁩ \U0001F469‍\U0001F4BB"


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_direction_marks_never_reach_the_terminal_and_a_decision_shows_them(service):
    _new_chat(service)
    screen = Screen(service)
    try:
        screen.until("Scrivi a Kira")
        mark = screen.mark()
        screen.send("inietta direzione<enter>")
        screen.until("fine.", after=mark)
        screen.idle(after=mark)
        mark = screen.mark()
        screen.send("inietta direzione permesso<enter>")
        screen.until("Kira chiede un permesso", after=mark)
        screen.until("‹U+202E›", after=mark)
        screen.until("invisibili", after=mark)
        screen.read(1.3)
        screen.send("n<enter>")
        screen.until("Decisione ricevuta: decline.", after=mark)
        raw = screen.raw.decode("utf-8", "replace")
        assert not any(char in raw for char in "‮⁦⁩"), screen.failure("a direction mark was drawn")
        assert "‍" in raw
    finally:
        screen.close()
    # kira -p: on a terminal without them, in a pipe byte for byte; --json in a pipe is plain ASCII
    # (kira.console), and whoever reads it gets the same characters.
    shown, _piped, code = _on_terminal(service, "-p", "inietta direzione", *MODEL)
    text = shown.decode()
    assert code == 0 and "Risposta  rm ~ /homex " in text and "‮" not in text and "‍" in text, text
    result = kira(service, "-c", "-p", "inietta direzione")
    assert result.returncode == 0 and "Risposta " + DIRECTION + " fine." in result.stdout
    result = kira(service, "-c", "-p", "inietta direzione", "--json")
    assert json.loads(result.stdout)["reply"] == "Risposta " + DIRECTION + " fine."
    assert result.stdout.isascii() and "\\u202e" in result.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="pseudo-terminals are POSIX")
def test_an_answer_full_of_string_starts_is_cleaned_at_once(service):
    started = time.monotonic()
    shown, _piped, code = _on_terminal(service, "-p", "molti c1", *MODEL)
    assert code == 0 and b"Inizio  fine." in shown, shown[-300:]
    assert time.monotonic() - started < 10
