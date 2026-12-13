"""A long piece of work in the chat: readable commands, no empty replies, one block per turn."""

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from kira.domain.paths import Paths
from kira.ui.controller import Workspace
from kira.ui.models import TranscriptModel


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    view._project = {"id": "project", "root": str(tmp_path), "permission": "trusted_host"}
    view._session = {"id": "session", "project_id": "project"}
    view._connected_value = True
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: None)
    view._runs["run"] = {"id": "run", "project_id": "project", "session_id": "session",
                         "created_at": "2026-01-01T10:00:00Z", "state": "running"}
    yield view
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def emit(view, kind, payload, run="run"):
    event = {"run_id": run, "seq": view._cursors.get(run, 0) + 1,
             "type": kind, "timestamp": "2026-01-01T10:01:00Z", "payload": payload}
    original = copy.deepcopy(event)
    view._event(event)
    assert event == original
    return event


def command_row(arguments, title="run_command"):
    model = TranscriptModel()
    model.append(kind="tool", title=title, runId="run", toolId="tool", status="in esecuzione",
                 toolArguments=arguments)
    return model.rows[0]


@pytest.mark.parametrize("argv,shown", [
    (["bash", "-lc", "ls -la"], "ls -la"),
    (["/bin/bash", "--login", "-o", "pipefail", "-c", "pytest -q | tail -3"], "pytest -q | tail -3"),
    (["sh", "-c", "echo pronto"], "echo pronto"),
    (["zsh", "-c", "make test"], "make test"),
    (["cmd", "/d", "/c", "dir", "/b"], "dir /b"),
    (["cmd.exe", "/C", "type README.md"], "type README.md"),
    (["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "Get-ChildItem -Force"],
     "Get-ChildItem -Force"),
    (["pwsh", "-c", "Get-Date"], "Get-Date"),
    # Not a wrapper: the argv itself, quoted as a person would type it.
    (["python3", "collect.py", "--label", "Extract everything"], "python3 collect.py --label 'Extract everything'"),
    (["bash", "script.sh"], "bash script.sh"),
    (["bash", "-lc", ""], "bash -lc ''"),
])
def test_command_receipt_shows_the_command_without_its_shell_wrapper(qapp, argv, shown):
    row = command_row({"argv": argv})
    assert row["receiptLabel"] == shown and row["receiptCode"] is True
    assert row["receiptTarget"] == "" and row["receiptKind"] == "command"


def test_script_on_several_lines_shows_its_first_line_and_how_many_more(qapp, monkeypatch):
    row = command_row({"argv": ["bash", "-lc", "set -e\n\ncd dati\npython3 analizza.py\n"]})
    assert row["receiptLabel"] == "set -e (+2 righe)"
    assert command_row({"argv": ["bash", "-lc", "cd dati\nls"]})["receiptLabel"] == "cd dati (+1 riga)"
    long = command_row({"argv": ["bash", "-lc", "echo " + "x" * 400]})["receiptLabel"]
    assert long.startswith("echo xxx") and len(long) == 161 and long.endswith("…")
    model = TranscriptModel()
    model.append(kind="tool", title="run_command", runId="run", toolId="tool", status="confermato",
                 toolArguments={"argv": ["bash", "-lc", "cd dati\nls\npwd"]})
    monkeypatch.setattr("kira.ui.models.tr", lambda source, **values: "EN " + source.format(**values))
    model.retranslate()
    assert model.rows[0]["receiptLabel"] == "EN cd dati (+2 righe)"


def test_masked_secrets_are_shown_as_dots_only_in_the_views(workspace):
    view = workspace
    view.transcript.acquireWorkLog()
    arguments = {"argv": ["bash", "-lc", 'curl -s -H "Authorization: [REDACTED]" https://example.org/x']}
    emit(view, "tool.started", {"tool_id": "curl", "name": "run_command", "arguments": arguments})
    row = view.transcript.rows[0]
    assert row["receiptLabel"] == 'curl -s -H "Authorization: ••••" https://example.org/x'
    assert view.activityLabel == 'Sta eseguendo: curl -s -H "Authorization: ••••" https://example.org/x'
    view.transcript._publish_work_log()
    assert view.transcript.workActions[0]["label"] == row["receiptLabel"]
    assert view.transcript.workActions[0]["code"] is True
    # The recorded data and the copied command keep the service's own marker.
    assert "[REDACTED]" in row["raw"] and "••••" not in row["raw"]
    assert "[REDACTED]" in row["command"] and "[REDACTED]" in row["body"]


def test_status_line_names_the_operation_in_progress(workspace):
    view = workspace
    emit(view, "tool.started", {"tool_id": "one", "name": "read_file", "arguments": {"path": "dati/a.csv"}})
    assert view.activityLabel == "Sta leggendo: dati/a.csv"
    emit(view, "tool.completed", {"tool_id": "one", "name": "read_file", "result": {"ok": True}})
    emit(view, "tool.started", {"tool_id": "two", "name": "write_file",
                                "arguments": {"path": "rapporto.md", "content": "x", "expected_sha256": None}})
    assert view.activityLabel == "Sta scrivendo: rapporto.md"
    emit(view, "tool.completed", {"tool_id": "two", "name": "write_file", "result": {"ok": True}})
    emit(view, "tool.started", {"tool_id": "three", "name": "search_files", "arguments": {"query": "TODO"}})
    assert view.activityLabel == "Sta cercando: Ricerca nei file"
    emit(view, "tool.completed", {"tool_id": "three", "name": "search_files", "result": {"ok": True}})
    emit(view, "tool.started", {"tool_id": "four", "name": "run_command",
                                "arguments": {"argv": ["bash", "-lc", "pytest -q"]}})
    assert view.activityLabel == "Sta eseguendo: pytest -q"
    emit(view, "tool.completed", {"tool_id": "four", "name": "run_command", "result": {"ok": True}})
    assert view.activityLabel == "Sto pensando…"


def test_codex_and_claude_code_commands_lose_their_wrapper_too(qapp):
    codex = command_row({"command": "/bin/bash -lc 'grep -rn TODO .'"}, title="codex.commandExecution")
    assert codex["receiptLabel"] == "grep -rn TODO ." and codex["receiptCode"] is True
    quoted = command_row({"command": "/bin/bash -lc \"sed -n '1,80p' README.md\""}, title="codex.commandExecution")
    assert quoted["receiptLabel"] == "sed -n '1,80p' README.md"
    windows = command_row({"command": '"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "Get-ChildItem"'},
                          title="codex.commandExecution")
    assert windows["receiptLabel"] == "Get-ChildItem"
    plain = command_row({"tool": "Bash", "input": "{}", "source": "claude_code", "command": "cd src && ls"},
                        title="claude_code.Bash")
    assert plain["receiptLabel"] == "cd src && ls" and plain["receiptCode"] is True


def tool_round(view, number, text="", *, calls=1):
    """One request of Kira's tool loop: a reply (often empty) and its operations."""
    item = f"round-{number}"
    if text:
        emit(view, "message.delta", {"content": text, "item_id": item})
    emit(view, "message.completed", {"content": text, "item_id": item})
    for call in range(calls):
        tool_id = f"tool-{number}-{call}"
        emit(view, "tool.started", {"tool_id": tool_id, "name": "run_command",
                                    "arguments": {"argv": ["bash", "-lc", f"echo {number}-{call}"]}})
        emit(view, "tool.completed", {"tool_id": tool_id, "name": "run_command",
                                      "result": {"ok": True, "exit_code": 0}})


def test_a_request_that_only_asked_for_tools_leaves_no_empty_reply(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Controlla il progetto"})
    for number in range(3):
        tool_round(view, number)
    tool_round(view, 3, "Fatto.", calls=0)
    view._flush()
    kinds = [(row["kind"], row["body"].strip()) for row in view.transcript.rows if row["kind"] != "tool"]
    assert kinds == [("user", "Controlla il progetto"), ("assistant", "Fatto.")]
    assert not any(row["kind"] == "assistant" and not row["body"].strip() for row in view.transcript.rows)


def test_blank_streamed_text_never_becomes_a_reply(workspace):
    view = workspace
    emit(view, "message.delta", {"content": "\n\n", "item_id": "blank"})
    view._flush()
    assert view.transcript.rows == []
    emit(view, "message.completed", {"content": "\n\n", "item_id": "blank"})
    view._flush()
    assert view.transcript.rows == [] and not view._deltas
    # Blank text that turns into real text keeps it all.
    emit(view, "message.delta", {"content": "\n", "item_id": "real"})
    view._flush()
    emit(view, "message.delta", {"content": "Ecco.", "item_id": "real"})
    view._flush()
    assert [row["body"] for row in view.transcript.rows] == ["\nEcco."]
    # A row already shown that ends up blank is removed, and the lookup still finds the rest.
    view.transcript.append(kind="assistant", title="KIRA", body=" ", status="streaming", runId="run",
                           toolId="late")
    emit(view, "message.completed", {"content": " ", "item_id": "late"})
    assert [row["toolId"] for row in view.transcript.rows] == ["real"]
    assert view.transcript.find("run", "assistant", "real") == 0
    # Blank text still waiting when the run ends is dropped.
    emit(view, "message.delta", {"content": " ", "item_id": "pending"})
    view._flush()
    emit(view, "run.state", {"state": "completed"})
    assert not view._deltas


def test_a_reply_with_pictures_or_audio_but_no_text_stays(workspace):
    view = workspace
    emit(view, "message.completed", {"content": "", "item_id": "picture", "attachments": [
        {"path": "/tmp/immagine.png", "name": "immagine.png", "mime": "image/png"}]})
    emit(view, "message.completed", {"content": "", "item_id": "voice", "audio": {
        "path": "/tmp/voce.wav", "name": "voce.wav", "mime": "audio/wav"}})
    assert [row["toolId"] for row in view.transcript.rows] == ["picture", "voice"]


def replay(view, events):
    """Feed recorded events the way a chat opened from the history receives them: in one batch."""
    view._chat_loading = True
    view._replay_queue = ["run"]
    view.transcript.begin_batch()
    for event in events:
        view._event(copy.deepcopy(event))
    view._flush()
    view.transcript.end_batch()
    view._replay_queue = []
    view._chat_loading = False


def visible_rows(view):
    return [(row["kind"], row["body"].strip() if row["kind"] != "tool" else row["receiptLabel"],
             row["toolGroupStart"], row["toolGroupCount"])
            for row in view.transcript.rows if not row["toolGroupHidden"]]


def test_a_chat_opened_again_from_history_shows_the_same_rows(workspace, tmp_path, monkeypatch):
    view = workspace
    recorded = []
    original = view._event
    monkeypatch.setattr(view, "_event", lambda event: (recorded.append(copy.deepcopy(event)), original(event)))
    emit(view, "message.user", {"content": "Controlla il progetto"})
    for number in range(3):
        tool_round(view, number)
    tool_round(view, 3, "Fatto.", calls=0)
    view._flush()
    live = visible_rows(view)
    again = Workspace(Paths(*(tmp_path / "again" / part for part in ("config", "data", "state", "runtime"))))
    try:
        again._project, again._session, again._connected_value = view._project, view._session, True
        monkeypatch.setattr(again.client, "request", lambda *args, **kwargs: None)
        again._runs["run"] = dict(view._runs["run"])
        replay(again, recorded)
        assert visible_rows(again) == live
        assert not any(row["kind"] == "assistant" and not row["body"].strip() for row in again.transcript.rows)
    finally:
        again.close()
        again.deleteLater()
