"""Script mode: `kira -p "request"` sends one request and prints Kira's final answer.

The request goes to the project of the current folder, in a new chat (or the latest one
with ``-c``), with the project's permissions. Nobody is there to answer, so:

* a decision Kira asks for (a Codex command, an action in Kira's browser) is refused,
  unless ``--consenti`` allows it once for this request;
* a question Kira asks stops the request with an error;
* the exit code is 0 only when the turn completed.

``--json`` prints one JSON object (see :func:`summary`), without the service's internal
identifiers; every control character in it is written as ``\\u`` (lossless).

What goes to a pipe or a file is the model's text byte for byte. What goes to a terminal
(the answer, the errors) loses every control sequence first: an answer could otherwise set
the terminal's title or clipboard, or hide a part of itself.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import io
import os
import queue
import re
import sys
import threading
from pathlib import Path
from typing import Any, TextIO, cast

from kira.console import json_ascii
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES
from kira.terminal import render as rd
from kira.terminal.connection import Connection, ServiceProblem, error_text
from kira.terminal.texts import backend_label
from kira.terminal.workspace import Workspace, project_for
from kira.ui.text import tr
from kira.ui.run_errors import run_error_presentation

Json = dict[str, Any]
#: Below the service's limit for one request (200,000 bytes once encoded), with room for escapes.
MAX_INPUT = 150_000
EXIT_FAILED = 1
EXIT_USAGE = 2
#: How long a request given as text waits for standard input to start arriving.
STDIN_WAIT = 2.0


def read_prompt(text: str | None, stdin: TextIO, *, wait: float = STDIN_WAIT) -> str:
    """The request: the text after -p, then what arrives on standard input when it is a pipe.

    With a text, standard input is added only when it starts arriving within ``wait``
    seconds: a shell or a tool that leaves it open without writing must not hold the
    request. Without a text (``kira -p`` or ``kira -p -``) Kira waits for all of it.
    """
    parts = [text] if text and text != "-" else []
    if not stdin.isatty():
        data = _read_if_soon(stdin, wait) if parts else stdin.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError(tr("Il testo ricevuto è troppo lungo (oltre {count} caratteri).", count=MAX_INPUT))
        if data.strip():
            parts.append(data.rstrip("\n"))
    return "\n\n".join(parts).strip()


def _read_if_soon(stdin: TextIO, wait: float) -> str:
    lines: queue.Queue[str | None] = queue.Queue()

    try:
        descriptor: int | None = stdin.fileno()
    except (OSError, ValueError, io.UnsupportedOperation):
        descriptor = None

    def pump() -> None:
        try:
            if descriptor is None:
                for line in iter(stdin.readline, ""):
                    lines.put(line)
                return
            # The file descriptor, not sys.stdin: a thread left waiting holds no lock of
            # Python's, so the interpreter can still close sys.stdin when Kira exits.
            decoder = codecs.getincrementaldecoder(getattr(stdin, "encoding", None) or "utf-8")("replace")
            while chunk := os.read(descriptor, 65536):
                lines.put(decoder.decode(chunk))
            lines.put(decoder.decode(b"", final=True))
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    threading.Thread(target=pump, name="kira-stdin", daemon=True).start()
    try:
        line = lines.get(timeout=wait)
    except queue.Empty:
        return ""
    data: list[str] = []
    size = 0
    while line is not None and size <= MAX_INPUT:
        data.append(line)
        size += len(line)
        line = lines.get()
    return "".join(data)


class ScreenText:
    """A terminal's stream that shows text without control sequences (:func:`rd.clean`)."""

    def __init__(self, stream: TextIO):
        self.stream = stream

    def write(self, text: str) -> int:
        return self.stream.write(rd.clean(text))

    def flush(self) -> None:
        self.stream.flush()

    def isatty(self) -> bool:
        return True


def for_screen(stream: TextIO) -> TextIO:
    """``stream`` as it is for a pipe or a file; cleaned when it is a terminal."""
    try:
        terminal = stream.isatty()
    except (AttributeError, OSError, ValueError):
        terminal = False
    return cast(TextIO, ScreenText(stream)) if terminal else stream


def hide_profile(value: Any, paths: Paths) -> Any:
    """``value`` without the paths of Kira's profile (its database, logs, keys, artifacts).

    A script's output ends up in logs and tickets: what is inside the profile is named, not shown.
    """
    if isinstance(value, dict):
        return {key: hide_profile(item, paths) for key, item in value.items()}
    if isinstance(value, list):
        return [hide_profile(item, paths) for item in value]
    if not isinstance(value, str):
        return value
    roots = {str(folder) for folder in (paths.config, paths.data, paths.state, paths.runtime)}
    roots |= {str(Path(root).parent) for root in roots if os.environ.get("KIRA_HOME")}
    for root in sorted(roots, key=len, reverse=True):
        if root and root in value:
            # The path runs to a space or a quote; a closing stop or bracket stays in the sentence.
            value = re.sub(re.escape(root) + r"(?:[^\s\"'`]*[^\s\"'`.,;:!?)\]])?",
                           tr("(cartella del profilo di Kira)").replace("\\", "\\\\"), value)
    return value


def _model_id(workspace: Workspace) -> str:
    """The model as --modello takes it back: Kira's own id.

    For Kira Cloud that is the id of Kira's catalog (kira-eco, …). A route that names a supplier
    behind Kira Cloud ("vendor/model") is never shown: the name the window shows takes its place.
    """
    if workspace.backend == "kira_cloud" and "/" in workspace.model:
        return workspace.model_label()
    return workspace.model


def summary(workspace: Workspace, turn: Any, *, ok: bool, error: Json | None) -> Json:
    """The --json result: what happened, in words a script can rely on.

    ``model`` is the id --modello takes, ``model_name`` the name the window shows.
    ``tools[].status`` is ``completed``, ``error``, ``unconfirmed``, ``running``, ``waiting``,
    ``cancelled`` or ``queued`` (the window's receipt states).
    """
    tools = []
    for step in (turn.steps if turn is not None else []):
        receipt = step.receipt()
        state = str(receipt.get("receiptState") or "running")
        tools.append({"tool": str(receipt.get("receiptLabel") or step.name), "target": step.target(turn.root),
                      "status": state, "ok": state == "completed"})
    return {
        "ok": ok,
        "state": turn.state if turn is not None else "not_started",
        "reply": turn.final_text if turn is not None else "",
        "project": str(workspace.project.get("name") or ""),
        "chat": str(workspace.session.get("title") or ""),
        "provider": backend_label(workspace.backend) if workspace.backend else "",
        "model": _model_id(workspace),
        "model_name": workspace.model_label() if workspace.model else "",
        "tools": tools,
        "error": error,
    }


async def run_script(prompt: str, *, as_json: bool, allow: bool, continue_last: bool, model: str,
                     out: TextIO, err: TextIO) -> int:
    out, err = for_screen(out), for_screen(err)
    renderer = rd.Renderer(width=100, color=False)
    connection = Connection()
    workspace = Workspace(connection, renderer, commit=lambda _block: None, changed=lambda: None)
    turn = None

    def fail(code: str, message: str, status: int = EXIT_FAILED) -> int:
        message = hide_profile(message, connection.paths)
        if as_json:
            result = hide_profile(summary(workspace, turn, ok=False, error={"code": code, "message": message}),
                                  connection.paths)
            out.write(rd.json_text(result, ensure_ascii=json_ascii(out)) + "\n")
        else:
            err.write(message.rstrip() + "\n")
        return status

    try:
        # An update that is ending (the installer reopens Kira) is waited for, a few seconds.
        await connection.open(wait_update=lambda text: (err.write(text + "\n"), err.flush()))
    except ServiceProblem as exc:
        return fail("SERVICE_UNAVAILABLE", str(exc))
    for notice in connection.take_notices():
        err.write(notice + "\n")
    try:
        await workspace.load_projects()
        project, from_parent = project_for(workspace.projects, Path.cwd())
        if project is None:
            return fail("NO_PROJECT", tr("Questa cartella non è un progetto di Kira. Apri Kira Terminal una volta "
                                         "qui (kira) per crearlo, poi riprova."), EXIT_USAGE)
        await workspace.open_project(project, from_parent=from_parent)
        if workspace.parent_notice():
            err.write(workspace.parent_notice() + "\n")
        if continue_last:
            chosen = workspace.last_session()
            if chosen:
                await workspace.open_chat(chosen)
                if workspace.active_turn is not None:
                    return fail("BUSY", tr("Kira sta già lavorando in questa chat: aspetta che finisca."))
        workspace.default_model()
        if model:
            # "provider:model" only when the part before the colon is a provider: local models are
            # often called like qwen3:8b, and that is a model of the project's provider.
            prefix, colon, rest = model.partition(":")
            backend, name = (prefix, rest) if colon and prefix in PROVIDER_SWITCHES else (workspace.backend, model)
            if not backend:
                return fail("NO_PROVIDER", tr("Con --modello indica anche il provider, per esempio "
                                              "--modello ollama:{model}.", model=model), EXIT_USAGE)
            if backend not in workspace.enabled:
                return fail("PROVIDER_DISABLED", tr("Il provider {provider} è spento: accendilo con /provider.",
                                                    provider=backend_label(backend) if backend else "?"), EXIT_USAGE)
            message = await workspace.choose_model(backend, name)
            del message
        if not workspace.backend or not workspace.model:
            return fail("NO_MODEL", tr("Nessun modello scelto per questo progetto: aprilo con kira e scegli un "
                                       "modello con /modello, oppure usa --modello."), EXIT_USAGE)
        if not await workspace.send(prompt):
            if workspace.cloud_refusal is not None:
                return fail(workspace.cloud_refusal.code, workspace.cloud_refusal.message(script=True))
            return fail("NOT_STARTED", tr("Avvio non riuscito"))
        turn = workspace.active_turn or (workspace.turns[workspace.order[-1]] if workspace.order else None)
        workspace.start_pump()
        while turn is not None and not turn.ended:
            if turn.approval:
                await workspace.approve("accept" if allow else "decline")
                if not allow:
                    err.write(tr("Kira ha chiesto una decisione: rifiutata (in modalità script serve --consenti).")
                              + "\n")
            if turn.question:
                await workspace.cancel()
                await asyncio.sleep(0.5)
                return fail("QUESTION", tr("Kira ha fatto una domanda a cui in modalità script non si può "
                                           "rispondere. Apri la chat con kira -c."))
            await asyncio.sleep(0.05)
        # The service names a new chat after its first request: report that name.
        with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
            current = next((row for row in await workspace.load_sessions()
                            if row.get("id") == workspace.session.get("id")), None)
            if current is not None:
                workspace.session = {**workspace.session, "title": current.get("title")}
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        code = exc.code if isinstance(exc, KiraError) else "UNAVAILABLE"
        return fail(code, error_text(exc, tr("Operazione non riuscita.")))
    except asyncio.CancelledError:
        if turn is not None and not turn.ended:
            await workspace.cancel()
        raise
    finally:
        await workspace.close()
        await connection.close()
    assert turn is not None
    ok = turn.state == "completed"
    error = None
    if not ok:
        presentation = run_error_presentation(turn.run, "", fallback_backend=workspace.backend,
                                              fallback_model=workspace.model, report=False, terminal=True)
        # The explanation, then the provider's own words as a detail.
        message = "\n".join(dict.fromkeys(str(part) for part in (presentation.get("title"), presentation.get("summary"),
                                                                  presentation.get("errorPreview")) if part)) \
            or rd_state(turn.state)
        outcome = turn.run.get("outcome")
        error_code = outcome.get("error_code") if isinstance(outcome, dict) else None
        error = {"code": str(error_code or turn.state.upper()), "message": message}
    if as_json:
        out.write(rd.json_text(hide_profile(summary(workspace, turn, ok=ok, error=error), connection.paths),
                               ensure_ascii=json_ascii(out)) + "\n")
    else:
        if turn.final_text:
            out.write(turn.final_text.rstrip() + "\n")
        if ok and workspace.backend == "openai_api" and workspace.api_media:
            for step in turn.steps:
                saved = step.saved_media_path
                if saved and saved not in turn.final_text:
                    out.write(hide_profile(saved, connection.paths) + "\n")
        if error:
            err.write(hide_profile(error["message"], connection.paths).rstrip() + "\n")
    out.flush()
    return 0 if ok else EXIT_FAILED


def rd_state(state: str) -> str:
    from kira.terminal.texts import state_label

    return state_label(state)


def main(text: str | None, *, as_json: bool, allow: bool, continue_last: bool, model: str) -> int:
    try:
        prompt = read_prompt(text, sys.stdin)
    except (ValueError, OSError) as exc:
        for_screen(sys.stderr).write(str(exc) + "\n")
        return EXIT_USAGE
    if not prompt:
        sys.stderr.write(tr("Scrivi la richiesta dopo -p, oppure mandala sullo standard input: "
                            "echo \"richiesta\" | kira -p") + "\n")
        return EXIT_USAGE
    try:
        return asyncio.run(run_script(prompt, as_json=as_json, allow=allow, continue_last=continue_last,
                                      model=model, out=sys.stdout, err=sys.stderr))
    except KeyboardInterrupt:
        return 130
