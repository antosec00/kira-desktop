"""Script mode: `kira -p "request"` sends one request and prints Kira's final answer.

The request goes to the project of the current folder, in a new chat (or the latest one
with ``-c``), with the project's permissions. Nobody is there to answer, so:

* a decision Kira asks for (a Codex command, an action in Kira's browser) is refused,
  unless ``--consenti`` allows it once for this request;
* a question Kira asks stops the request with an error;
* the exit code is 0 only when the turn completed.

``--json`` prints one JSON object (see :func:`summary`), without the service's internal
identifiers.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import Any, TextIO

from kira.domain.contracts import KiraError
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


def read_prompt(text: str | None, stdin: TextIO) -> str:
    """The request: the text after -p, then what arrives on standard input when it is a pipe."""
    parts = [text] if text and text != "-" else []
    if not stdin.isatty():
        data = stdin.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError(tr("Il testo ricevuto è troppo lungo (oltre {count} caratteri).", count=MAX_INPUT))
        if data.strip():
            parts.append(data.rstrip("\n"))
    return "\n\n".join(parts).strip()


def summary(workspace: Workspace, turn: Any, *, ok: bool, error: Json | None) -> Json:
    """The --json result: what happened, in words a script can rely on.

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
        "model": workspace.model,
        "tools": tools,
        "error": error,
    }


async def run_script(prompt: str, *, as_json: bool, allow: bool, continue_last: bool, model: str,
                     out: TextIO, err: TextIO) -> int:
    renderer = rd.Renderer(width=100, color=False)
    connection = Connection()
    workspace = Workspace(connection, renderer, commit=lambda _block: None, changed=lambda: None)
    turn = None

    def fail(code: str, message: str, status: int = EXIT_FAILED) -> int:
        if as_json:
            out.write(json.dumps(summary(workspace, turn, ok=False, error={"code": code, "message": message}),
                                 ensure_ascii=False) + "\n")
        else:
            err.write(message.rstrip() + "\n")
        return status

    try:
        await connection.open()
    except ServiceProblem as exc:
        return fail("SERVICE_UNAVAILABLE", str(exc))
    try:
        await workspace.load_projects()
        project, from_parent = project_for(workspace.projects, Path.cwd())
        if project is None:
            return fail("NO_PROJECT", tr("Questa cartella non è un progetto di Kira. Apri Kira Terminal una volta "
                                         "qui (kira) per crearlo, poi riprova."), EXIT_USAGE)
        await workspace.open_project(project, from_parent=from_parent)
        if continue_last:
            chosen = workspace.last_session()
            if chosen:
                await workspace.open_chat(chosen)
                if workspace.active_turn is not None:
                    return fail("BUSY", tr("Kira sta già lavorando in questa chat: aspetta che finisca."))
        workspace.default_model()
        if model:
            backend, _, name = model.partition(":") if ":" in model else (workspace.backend, "", model)
            if backend not in workspace.enabled:
                return fail("PROVIDER_DISABLED", tr("Il provider {provider} è spento: accendilo con /provider.",
                                                    provider=backend_label(backend) if backend else "?"), EXIT_USAGE)
            message = await workspace.choose_model(backend, name)
            del message
        if not workspace.backend or not workspace.model:
            return fail("NO_MODEL", tr("Nessun modello scelto per questo progetto: aprilo con kira e scegli un "
                                       "modello con /modello, oppure usa --modello."), EXIT_USAGE)
        if not await workspace.send(prompt):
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
                                              fallback_model=workspace.model, report=False)
        message = "\n".join(str(part) for part in (presentation.get("title"), presentation.get("summary"))
                            if part) or rd_state(turn.state)
        outcome = turn.run.get("outcome")
        error_code = outcome.get("error_code") if isinstance(outcome, dict) else None
        error = {"code": str(error_code or turn.state.upper()), "message": message}
    if as_json:
        out.write(json.dumps(summary(workspace, turn, ok=ok, error=error), ensure_ascii=False) + "\n")
    else:
        if turn.final_text:
            out.write(turn.final_text.rstrip() + "\n")
        if error:
            err.write(error["message"].rstrip() + "\n")
    out.flush()
    return 0 if ok else EXIT_FAILED


def rd_state(state: str) -> str:
    from kira.terminal.texts import state_label

    return state_label(state)


def main(text: str | None, *, as_json: bool, allow: bool, continue_last: bool, model: str) -> int:
    try:
        prompt = read_prompt(text, sys.stdin)
    except (ValueError, OSError) as exc:
        sys.stderr.write(str(exc) + "\n")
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
