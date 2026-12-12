"""The loop exception handler that keeps harmless Windows socket resets out of the logs.

On Windows the proactor transport shuts its socket down after the connection is
over; when the other side reset it first, asyncio logs a traceback for WinError
10054/10053. These tests run on every platform: Windows is simulated where it
matters, and the real ``_call_connection_lost`` of the standard library raises
the error from a fake socket.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from asyncio.proactor_events import _ProactorSocketTransport
from typing import Any

import pytest

from kira.backends import kira_mcp
from kira.domain import loop_errors
from kira.domain.loop_errors import install_quiet_pipe_resets, quiet_pipe_resets
from kira.service import server as server_module

RESET = ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
ABORTED = ConnectionAbortedError(10053, "An established connection was aborted by the software in your host machine")


class _Socket:
    """A socket whose shutdown fails as it does on Windows after a reset."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    def fileno(self) -> int:
        return 1

    def shutdown(self, how: int) -> None:
        assert how == socket.SHUT_RDWR
        raise self.error

    def close(self) -> None:
        pass


class _Protocol(asyncio.Protocol):
    def __init__(self) -> None:
        self.lost: list[BaseException | None] = []

    def connection_lost(self, exc: BaseException | None) -> None:
        self.lost.append(exc)


def _closing_transport(error: BaseException | None = None) -> _ProactorSocketTransport:
    """A proactor transport ready for the standard library's ``_call_connection_lost``.

    Without an error it has no socket: only its methods are used, never run.
    """
    transport = _ProactorSocketTransport.__new__(_ProactorSocketTransport)
    transport._sock = _Socket(error) if error is not None else None
    transport._protocol = _Protocol()
    transport._server = None
    transport._called_connection_lost = False
    return transport


class _Loop:
    def __init__(self) -> None:
        self.forwarded: list[dict[str, Any]] = []

    def default_exception_handler(self, context: dict[str, Any]) -> None:
        self.forwarded.append(context)


def _handle(callback: Any) -> asyncio.Handle:
    loop = asyncio.new_event_loop()
    try:
        return asyncio.Handle(callback, (None,), loop)
    finally:
        loop.close()


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop_errors, "IS_WINDOWS", True)


@pytest.fixture
def not_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop_errors, "IS_WINDOWS", False)


def _report(error: BaseException | None, callback: Any = None) -> dict[str, Any]:
    if callback is None:
        callback = _closing_transport()._call_connection_lost
    context: dict[str, Any] = {"message": "Exception in callback", "handle": _handle(callback)}
    if error is not None:
        context["exception"] = error
    return context


def _run_closing_callback(error: BaseException, caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Run the real closing callback on a loop with the handler; the loop errors it logs."""
    transport = _closing_transport(error)
    loop = asyncio.new_event_loop()
    try:
        install_quiet_pipe_resets(loop)
        with caplog.at_level(logging.DEBUG):
            loop.call_soon(transport._call_connection_lost, None)
            loop.run_until_complete(asyncio.sleep(0))
    finally:
        loop.close()
        transport._sock = None  # the shutdown failed, so the standard library kept it
    assert transport._protocol.lost == [None]
    return [record for record in caplog.records if record.name == "asyncio" and record.levelno >= logging.ERROR]


@pytest.mark.parametrize("error", [RESET, ABORTED], ids=["WinError 10054", "WinError 10053"])
def test_a_reset_while_a_proactor_connection_closes_is_dropped_on_windows(windows, error):
    loop = _Loop()
    quiet_pipe_resets(loop, _report(error))  # type: ignore[arg-type]
    assert loop.forwarded == []


@pytest.mark.parametrize("error", [RESET, ABORTED], ids=["WinError 10054", "WinError 10053"])
def test_the_real_closing_callback_leaves_one_debug_line_and_no_traceback(windows, caplog, error):
    assert _run_closing_callback(error, caplog) == []
    lines = [record for record in caplog.records if record.name == "kira.asyncio"]
    assert len(lines) == 1
    assert lines[0].levelno == logging.DEBUG
    assert lines[0].exc_info is None


@pytest.mark.parametrize("error", [BrokenPipeError(32, "Broken pipe"), OSError(10022, "Invalid argument"),
                                   ConnectionRefusedError(10061, "Refused"), ValueError("not a socket error"),
                                   RuntimeError("closing failed")],
                         ids=["broken pipe", "other OSError", "refused", "ValueError", "RuntimeError"])
def test_another_error_while_a_proactor_connection_closes_is_still_reported(windows, caplog, error):
    loop = _Loop()
    context = _report(error)
    quiet_pipe_resets(loop, context)  # type: ignore[arg-type]
    assert loop.forwarded == [context]
    errors = _run_closing_callback(error, caplog)
    assert len(errors) == 1
    assert "_call_connection_lost" in errors[0].getMessage()
    assert errors[0].exc_info is not None and errors[0].exc_info[1] is error


class _OtherTransport:
    def _call_connection_lost(self, exc: BaseException | None) -> None:
        pass


def _plain_callback(exc: BaseException | None) -> None:
    pass


@pytest.mark.parametrize("callback", [
    _plain_callback,
    _OtherTransport()._call_connection_lost,
    _closing_transport().close,
    _closing_transport()._loop_reading,
], ids=["function", "same name, not a proactor transport", "close", "another proactor callback"])
def test_a_reset_in_another_callback_is_still_reported(windows, callback):
    loop = _Loop()
    context = _report(RESET, callback)
    quiet_pipe_resets(loop, context)  # type: ignore[arg-type]
    assert loop.forwarded == [context]


def test_a_reset_without_a_callback_is_still_reported(windows):
    # Reports about a task or a future carry no handle.
    loop = _Loop()
    contexts: list[dict[str, Any]] = [{"message": "Task exception was never retrieved", "exception": RESET},
                                      {"message": "Fatal error", "exception": RESET, "handle": None}]
    for context in contexts:
        quiet_pipe_resets(loop, context)  # type: ignore[arg-type]
    assert loop.forwarded == contexts


def test_a_report_without_an_exception_is_still_reported(windows):
    loop = _Loop()
    context = _report(None)
    quiet_pipe_resets(loop, context)  # type: ignore[arg-type]
    assert loop.forwarded == [context]


@pytest.mark.parametrize("error", [RESET, ABORTED], ids=["WinError 10054", "WinError 10053"])
def test_nothing_is_dropped_outside_windows(not_windows, caplog, error):
    loop = _Loop()
    context = _report(error)
    quiet_pipe_resets(loop, context)  # type: ignore[arg-type]
    assert loop.forwarded == [context]
    assert len(_run_closing_callback(error, caplog)) == 1


def test_the_service_loop_runs_with_the_handler(monkeypatch):
    seen: dict[str, Any] = {}

    class _Service:
        def __init__(self) -> None:
            self.stopping = asyncio.Event()

        async def start(self) -> None:
            seen["handler"] = asyncio.get_running_loop().get_exception_handler()
            self.stopping.set()

        async def close(self) -> None:
            seen["closed"] = True

    class _Guard:
        # The real guard ends the process 30 s after stopping began: here, that is pytest.
        def __init__(self, step) -> None:
            seen["guard_step"] = step()

        def start(self) -> None:
            seen["guarded"] = True

    monkeypatch.setattr(server_module, "Service", _Service)
    monkeypatch.setattr(server_module, "ExitGuard", _Guard)
    server_module.main()
    assert seen == {"handler": quiet_pipe_resets, "closed": True, "guard_step": "", "guarded": True}


def test_the_mcp_adapter_loop_runs_with_the_handler(monkeypatch):
    seen: dict[str, Any] = {}

    class _Stop(Exception):
        pass

    def install(loop: asyncio.AbstractEventLoop | None = None) -> None:
        install_quiet_pipe_resets(loop)
        seen["handler"] = asyncio.get_running_loop().get_exception_handler()
        raise _Stop

    monkeypatch.setattr(kira_mcp, "install_quiet_pipe_resets", install)
    with pytest.raises(_Stop):
        asyncio.run(kira_mcp._stdio({"tools": []}))
    assert seen == {"handler": quiet_pipe_resets}
