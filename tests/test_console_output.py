"""What Kira writes never crashes for a character (cp1252 on Windows), and colors only where shown."""

from __future__ import annotations

import io
import json
import sys

import pytest

from kira import cli, console
from kira.domain.contracts import KiraError
from kira.terminal import look
from kira.terminal import render as rd

TEXT = "Impostazioni → Dati locali: è così ✓"


class TerminalBytes(io.BytesIO):
    def isatty(self) -> bool:
        return True


def cp1252(buffer: io.BytesIO | None = None) -> io.TextIOWrapper:
    """A stream like Windows' redirected output: the system's code page, strict."""
    return io.TextIOWrapper(buffer or io.BytesIO(), encoding="cp1252", errors="strict", write_through=True)


def windows_streams(monkeypatch):
    """Set in the test itself: pytest puts its own streams back between a fixture and the test."""
    out, err = cp1252(), cp1252()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(console, "_refused", None)
    return out, err


@pytest.fixture
def service_answers(monkeypatch):
    """The service answers ``rpc`` with the value given, or fails with it."""
    import kira.client as client_module

    answer: dict = {}

    async def ready(*args, **kwargs):
        return None

    class Answering:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def request(self, method, params=None):
            if isinstance(answer.get("value"), BaseException):
                raise answer["value"]
            return answer["value"]

    monkeypatch.setattr(client_module, "ensure_service", ready)
    monkeypatch.setattr(client_module, "Client", Answering)
    return answer


def test_redirected_output_in_cp1252_never_crashes(monkeypatch, service_answers):
    out, err = windows_streams(monkeypatch)
    service_answers["value"] = {"message": TEXT}
    assert cli.main(["rpc", "hello"]) == 0
    written = out.buffer.getvalue()
    # A pipe or a file: the JSON is plain ASCII, the same characters for whoever reads it.
    assert written.isascii() and json.loads(written) == {"message": TEXT}
    assert out.encoding.lower().replace("-", "") == "utf8"  # and anything else is UTF-8
    print(TEXT)
    assert out.buffer.getvalue()[len(written):].decode("utf-8") == TEXT + "\n"
    # An error with the same characters.
    service_answers["value"] = KiraError("FAILED", TEXT)
    assert cli.main(["rpc", "hello"]) == 1
    error = err.buffer.getvalue()
    assert error.isascii() and json.loads(error)["error"]["message"] == TEXT


def test_a_console_in_cp1252_shows_a_question_mark_instead_of_crashing(monkeypatch):
    screen = io.TextIOWrapper(TerminalBytes(), encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", screen)
    console.prepare_output()
    print(TEXT)
    assert screen.buffer.getvalue().decode("cp1252") == "Impostazioni ? Dati locali: è così ?\n"
    assert not console.json_ascii(screen)  # JSON on a console keeps its letters


def test_a_stream_kira_cannot_reconfigure_still_gets_ascii_json(monkeypatch):
    class HostStream(io.TextIOWrapper):
        """Another program's stream (a subclass): left as it is."""

    err = HostStream(io.BytesIO(), encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stderr", err)
    console.prepare_output()
    assert err.encoding == "cp1252"
    assert cli.print_error(KiraError("FAILED", TEXT)) == 1
    assert json.loads(err.buffer.getvalue())["error"]["message"] == TEXT


def test_json_for_kira_p_is_ascii_for_a_pipe_and_lossless():
    value = {"reply": TEXT + "\x1b[31m\x9b"}
    text = rd.json_text(value, ensure_ascii=True)
    assert text.isascii() and json.loads(text) == value
    assert TEXT in rd.json_text(value)  # on a console the letters stay


class FakeConsole:
    """kernel32 for one console: stdout and stderr, which may refuse the new mode."""

    def __init__(self, *, accepts: bool = True, redirected: bool = False):
        self.modes = {-11: 0x0003, -12: 0x0003}
        self.accepts, self.redirected = accepts, redirected
        self.asked: list[tuple[int, int]] = []

    def handle(self, which):
        return which

    def get_mode(self, handle):
        return None if self.redirected else self.modes[handle]

    def set_mode(self, handle, mode):
        self.asked.append((handle, mode))
        if self.accepts:
            self.modes[handle] = mode
        return self.accepts


def test_the_windows_console_gets_its_color_codes_turned_on(monkeypatch):
    monkeypatch.setattr(console, "_refused", None)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TERM", raising=False)
    fake = FakeConsole()
    assert console.enable_virtual_terminal(fake, platform="win32")
    assert all(mode & console.ENABLE_VIRTUAL_TERMINAL_PROCESSING for mode in fake.modes.values())
    assert not console.virtual_terminal_refused()
    monkeypatch.setattr(sys, "platform", "win32")
    assert look.color_depth() == "truecolor"
    # Already on: nothing is asked again.
    fake.asked.clear()
    assert console.enable_virtual_terminal(fake, platform="win32") and fake.asked == []
    # A console that refuses (an old conhost): no colors at all, never codes shown as text.
    assert not console.enable_virtual_terminal(FakeConsole(accepts=False), platform="win32")
    assert console.virtual_terminal_refused() and look.color_depth() == "none"
    from kira.terminal.render import Renderer

    assert Renderer().color is False
    # Output redirected to a file: not a console, nothing to turn on.
    redirected = FakeConsole(redirected=True)
    assert console.enable_virtual_terminal(redirected, platform="win32") and redirected.asked == []
    # Elsewhere nothing is touched.
    assert console.enable_virtual_terminal(FakeConsole(accepts=False), platform="linux")


def test_every_command_turns_the_console_colors_on_first(monkeypatch, service_answers):
    turned_on = []
    monkeypatch.setattr(console, "enable_virtual_terminal", lambda *args, **kwargs: turned_on.append(True))
    service_answers["value"] = {}
    out, _err = windows_streams(monkeypatch)
    assert cli.main(["rpc", "hello"]) == 0 and turned_on == [True]
