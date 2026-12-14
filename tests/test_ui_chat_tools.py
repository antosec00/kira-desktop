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
    monkeypatch.setattr("kira.ui.receipts.tr", lambda source, **values: "EN " + source.format(**values))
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
    # Nothing more specific than the operation's name: the general label stays.
    assert view.activityLabel == "Eseguo strumenti…"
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


# One block per turn ------------------------------------------------------------------------


def blocks(view):
    rows = view.transcript.rows
    return [(index, row["toolGroupCount"]) for index, row in enumerate(rows) if row["toolGroupStart"]]


def test_a_turns_operations_and_sentences_share_one_block(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Analizza i dati"})
    tool_round(view, 0, "Guardo il progetto.")
    tool_round(view, 1)
    tool_round(view, 2, "Ora eseguo lo script su tutte le stazioni.", calls=3)
    tool_round(view, 3)
    tool_round(view, 4, "Fatto: tutto in ordine.", calls=0)
    view._flush()
    rows = view.transcript.rows
    assert blocks(view) == [(1, 8)]
    header = rows[1]
    # The block starts at Kira's first sentence; the answer after the last operation stays outside.
    assert header["kind"] == "assistant" and header["stepHeading"] and not header["toolGroupExpanded"]
    assert [row["stepHeading"] for row in rows if row["kind"] == "assistant"] == [True, True, False]
    assert rows[-1]["body"] == "Fatto: tutto in ordine." and rows[-1]["toolGroupCount"] == 0
    assert header["toolGroupKinds"] == {"command": 6}
    assert header["toolGroupNote"] == "Ora eseguo lo script su tutte le stazioni."
    assert header["toolGroupLatest"] and header["toolGroupIssues"] == {} and header["toolGroupIssueOffset"] == -1
    assert all(row["toolGroupHidden"] for row in rows[2:9]) and not rows[9]["toolGroupHidden"]
    # Only the header carries the block's details.
    assert all(row["toolGroupNote"] == "" and row["toolGroupLatest"] is False for row in rows[2:9])
    # The reasoning goes with the first reply shown outside the block: rows of the view, where
    # the closed block is one row.
    assert view.transcript.shownRow(9) == 2 and view.transcript.firstReplyRows == {"run": 2}


def test_the_operation_in_progress_and_the_sentence_that_joins_the_block(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Analizza i dati"})
    tool_round(view, 0)
    emit(view, "message.delta", {"content": "Scarico le medie del 2025.", "item_id": "round-1"})
    view._flush()
    rows = view.transcript.rows
    # While it is the latest text, the sentence is a message of its own.
    assert rows[-1]["kind"] == "assistant" and rows[-1]["toolGroupCount"] == 0
    assert view.transcript.firstReplyRows == {"run": 2}
    emit(view, "message.completed", {"content": "Scarico le medie del 2025.", "item_id": "round-1"})
    emit(view, "tool.started", {"tool_id": "curl", "name": "run_command", "arguments": {
        "argv": ["bash", "-lc", 'curl -s -H "Authorization: [REDACTED]" https://example.org/medie'],
        "description": "Scarica le medie del 2025"}})
    header = rows[1]
    # Another operation follows: the sentence joins the block as a heading and as its note.
    assert blocks(view) == [(1, 3)] and rows[2]["stepHeading"] and rows[2]["toolGroupHidden"]
    assert header["toolGroupNote"] == "Scarico le medie del 2025."
    assert header["toolGroupCurrent"] == 'curl -s -H "Authorization: ••••" https://example.org/medie'
    assert header["toolGroupCurrentKind"] == "command" and header["toolGroupCurrentState"] == "running"
    assert view.transcript.firstReplyRows == {}
    emit(view, "tool.completed", {"tool_id": "curl", "name": "run_command", "result": {"ok": True, "exit_code": 0}})
    assert header["toolGroupCurrent"] == "" and header["toolGroupCurrentState"] == ""


def test_guidance_during_the_turn_and_team_cards_split_the_block_where_they_arrived(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Analizza i dati"})
    tool_round(view, 0)
    tool_round(view, 1)
    emit(view, "steering.accepted", {"request_id": "g1", "content": "Salta la stazione 07",
                                     "delivery_state": "provider_accepted"})
    tool_round(view, 2, "D’accordo, salto la 07.")
    emit(view, "team.delegation", {"team_id": "team-1", "delegation_id": "d1", "status": "running",
                                   "objective": "Verifica i dati"})
    tool_round(view, 3)
    view._flush()
    rows = view.transcript.rows
    kinds = [row["kind"] for row in rows]
    assert kinds.count("user") == 2
    starts = blocks(view)
    # Before the guidance, between the guidance and the Team card, after the Team card.
    assert len(starts) == 3
    guidance = kinds.index("user", 1)
    assert rows[guidance]["toolGroupCount"] == 0 and not rows[guidance]["toolGroupHidden"]
    assert starts[0] == (1, 2) and starts[1][0] == guidance + 1
    assert [rows[start]["toolGroupLatest"] for start, _ in starts] == [False] * (len(starts) - 1) + [True]
    team = [index for index, row in enumerate(rows) if row["kind"] == "team"]
    assert team and starts[2][0] == team[-1] + 1
    for index in team:
        assert rows[index]["toolGroupCount"] == 0 and not rows[index]["toolGroupHidden"]


def test_a_failure_is_counted_and_found_without_opening_the_block(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Analizza i dati"})
    tool_round(view, 0, calls=3)
    emit(view, "tool.started", {"tool_id": "bad", "name": "run_command",
                                "arguments": {"argv": ["bash", "-lc", "python3 analizza.py stazione-07.csv"]}})
    emit(view, "tool.completed", {"tool_id": "bad", "name": "run_command",
                                  "result": {"ok": False, "exit_code": 1, "stderr": "valore mancante"}})
    tool_round(view, 1, calls=2)
    rows = view.transcript.rows
    header = rows[1]
    assert header["toolGroupIssues"] == {"error": 1} and header["toolGroupAttention"]
    assert not header["toolGroupExpanded"] and rows[1 + header["toolGroupIssueOffset"]]["toolId"] == "bad"
    assert rows[1 + header["toolGroupIssueOffset"]]["receiptError"] == "exit 1"
    emit(view, "run.state", {"state": "cancelled"})
    assert header["toolGroupIssues"] == {"error": 1}


def test_counts_include_the_turns_operations_beyond_the_bounded_window(workspace, monkeypatch):
    view = workspace
    monkeypatch.setattr(view.transcript, "MAX_ROWS", 20)
    emit(view, "message.user", {"content": "Analizza i dati"})
    for number in range(30):
        tool_round(view, number)
    emit(view, "tool.started", {"tool_id": "bad", "name": "read_file", "arguments": {"path": "x"}})
    emit(view, "tool.completed", {"tool_id": "bad", "name": "read_file", "result": {"ok": False}})
    for number in range(30, 50):
        tool_round(view, number)
    rows = view.transcript.rows
    assert len(rows) == 20 and view.transcript.omitted == 32
    header = rows[0]
    assert header["toolGroupStart"] and header["toolGroupCount"] == 20
    # 50 commands and 1 failed read, although only 20 rows are still in memory.
    assert header["toolGroupKinds"] == {"read": 1, "command": 50}
    assert header["toolGroupIssues"] == {"error": 1} and header["toolGroupIssueOffset"] == -1
    # The counts survive switching chats and back, and a replay starts them again.
    state = view.transcript.snapshot_state()
    view.transcript.clear()
    assert view.transcript._evicted_work == {}
    view.transcript.restore_state(state)
    assert view.transcript.rows[0]["toolGroupKinds"] == {"read": 1, "command": 50}


def test_rows_kept_by_the_previous_version_get_the_block(qapp):
    model = TranscriptModel()
    old_fields = [name for name in TranscriptModel.FIELDS if name not in {
        "receiptCode", "toolGroupCurrent", "toolGroupCurrentKind", "toolGroupCurrentState", "toolGroupNote",
        "toolGroupIssues", "toolGroupIssueOffset", "toolGroupLatest", "stepHeading"}]
    rows = []
    for number, (kind, body) in enumerate([("user", "Analizza"), ("tool", ""), ("assistant", ""), ("tool", ""),
                                           ("assistant", "Fatto.")]):
        row = {name: "" for name in old_fields}
        row.update(kind=kind, body=body, runId="run" if kind != "user" else "", toolId=f"id-{number}",
                   title="run_command" if kind == "tool" else "KIRA", status="confermato",
                   attachments=[], audio={}, toolGroupKinds={}, toolGroupCount=0,
                   _receiptEvidence={"target": "bash"} if kind == "tool" else {}, _toolGroupToken=number)
        rows.append(row)
    model.restore_state({"rows": rows, "omitted": 0, "tool_group_states": {}, "tool_group_token": 9})
    assert [(row["toolGroupStart"], row["toolGroupCount"]) for row in model.rows] == [
        (False, 0), (True, 3), (False, 3), (False, 3), (False, 0)]
    assert model.rows[1]["receiptCode"] is False and model.rows[1]["toolGroupLatest"] is True
    # The closed block shows its header only.
    assert model.rowCount() == 3 and model.data(model.index(1), 256 + model.FIELDS.index(
        "toolGroupIssueOffset")) == -1


def test_a_chat_opened_again_shows_the_same_block(workspace, tmp_path, monkeypatch):
    view = workspace
    recorded = []
    original = view._event
    monkeypatch.setattr(view, "_event", lambda event: (recorded.append(copy.deepcopy(event)), original(event)))
    emit(view, "message.user", {"content": "Analizza i dati"})
    tool_round(view, 0, "Guardo il progetto.")
    tool_round(view, 1)
    emit(view, "tool.started", {"tool_id": "bad", "name": "read_file", "arguments": {"path": "x"}})
    emit(view, "tool.completed", {"tool_id": "bad", "name": "read_file", "result": {"ok": False}})
    tool_round(view, 2, "Fatto.", calls=0)
    emit(view, "run.state", {"state": "completed"})
    view._flush()
    fields = ("kind", "toolGroupStart", "toolGroupCount", "toolGroupHidden", "toolGroupKinds", "toolGroupNote",
              "toolGroupIssues", "toolGroupIssueOffset", "stepHeading", "receiptLabel")
    live = [{key: row[key] for key in fields} for row in view.transcript.rows]
    again = Workspace(Paths(*(tmp_path / "again" / part for part in ("config", "data", "state", "runtime"))))
    try:
        again._project, again._session, again._connected_value = view._project, view._session, True
        monkeypatch.setattr(again.client, "request", lambda *args, **kwargs: None)
        again._runs["run"] = {**view._runs["run"], "state": "running"}
        replay(again, recorded)
        assert [{key: row[key] for key in fields} for row in again.transcript.rows] == live
        # An old failure does not open the block when the chat is opened again either.
        assert not again.transcript.rows[1]["toolGroupExpanded"]
    finally:
        again.close()
        again.deleteLater()


def test_pictures_produced_during_the_turn_stay_outside_the_block(workspace):
    view = workspace
    emit(view, "message.user", {"content": "Disegna e controlla"})
    tool_round(view, 0)
    emit(view, "message.completed", {"content": "Ecco l’immagine.", "item_id": "picture", "attachments": [
        {"path": "/tmp/immagine.png", "name": "immagine.png", "mime": "image/png"}]})
    tool_round(view, 1)
    rows = view.transcript.rows
    picture = next(index for index, row in enumerate(rows) if row["toolId"] == "picture")
    assert rows[picture]["toolGroupCount"] == 0 and not rows[picture]["stepHeading"]
    assert len(blocks(view)) == 2
