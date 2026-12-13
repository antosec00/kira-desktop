"""Kira's operations in a chat: kinds for compact receipts and the work panel's log.

The log is derived from the transcript rows that already exist; it is computed
only while a view uses it and announced only when something it shows changed.
"""

import pytest
from PySide6.QtTest import QSignalSpy

from kira.ui.models import TranscriptModel


def tool(model, tool_id, title, *, run_id="run-a", status="confermato", **fields):
    return model.append(kind="tool", runId=run_id, toolId=tool_id, title=title, status=status, **fields)


@pytest.mark.parametrize("title,arguments,kind", [
    ("read_file", {"path": "README.md"}, "read"),
    ("write_file", {"path": "notes.md"}, "write"),
    ("list_files", {"path": "."}, "search"),
    ("search_files", {"path": "src"}, "search"),
    ("run_command", {"argv": ["pytest", "-q"]}, "command"),
    ("web_search", {"query": "rifugi"}, "web"),
    ("browser.navigate", {"url": "https://example.org"}, "web"),
    ("computer.act", {"action": "click"}, "web"),
    ("kira_cloud.image_generation", {"model": "image"}, "other"),
    ("claude_code.Read", {"path": "a.py"}, "read"),
    ("claude_code.Edit", {"path": "a.py"}, "write"),
    ("claude_code.Grep", {"pattern": "def"}, "search"),
    ("claude_code.Bash", {"command": "ls"}, "command"),
    ("claude_code.WebFetch", {"url": "https://example.org"}, "web"),
    ("claude_code.TodoWrite", {}, "other"),
    ("claude_code.browser.search", {"query": "x"}, "web"),
    ("codex.commandExecution", {"command": "ls"}, "command"),
    ("codex.fileChange", {"changes": [{"path": "a.py"}, {"path": "b.py"}]}, "write"),
    ("codex.webSearch", {"query": "x"}, "web"),
    ("codex.dynamicToolCall", {"namespace": "browser", "tool": "search", "arguments": {}}, "web"),
    ("codex.mcpToolCall", {"server": "kira", "tool": "read_file", "arguments": {"path": "a"}}, "read"),
    ("Unknown tool", {}, "other"),
])
def test_each_operation_has_a_kind(qapp, title, arguments, kind):
    model = TranscriptModel()
    tool(model, "one", title, toolArguments=arguments)
    assert model.rows[0]["receiptKind"] == kind
    assert model.rows[0]["toolGroupKinds"] == {kind: 1}


def test_group_counts_kinds_in_summary_order_and_follows_later_identification(qapp):
    model = TranscriptModel()
    tool(model, "1", "run_command", toolArguments={"argv": ["ls"]})
    tool(model, "2", "read_file", toolArguments={"path": "a.md"})
    tool(model, "3", "read_file", toolArguments={"path": "b.md"})
    tool(model, "4", "codex.dynamicToolCall", status="in esecuzione")
    assert list(model.rows[0]["toolGroupKinds"].items()) == [("read", 2), ("command", 1), ("other", 1)]
    # The Codex call names the Kira tool only in a later update.
    model.update(3, toolArguments={"namespace": "browser", "tool": "navigate", "arguments": {}})
    assert list(model.rows[0]["toolGroupKinds"].items()) == [("read", 2), ("command", 1), ("web", 1)]
    # Only the header carries the counts: the other rows of the block keep neutral values.
    assert all(row["toolGroupKinds"] == {} for row in model.rows[1:])
    # Non-tool rows keep neutral values.
    model.append(kind="assistant", runId="run-a", body="Fatto.")
    assert model.rows[-1]["toolGroupKinds"] == {} and model.rows[-1]["receiptKind"] == ""


def test_work_log_is_idle_until_a_view_uses_it(qapp, qtbot):
    model = TranscriptModel()
    changed = QSignalSpy(model.workLogChanged)
    tool(model, "1", "read_file", toolArguments={"path": "README.md"})
    qtbot.wait(200)
    assert changed.count() == 0 and model.workActions == [] and model.workFiles == []
    assert not model._work_log_timer.isActive()
    model.acquireWorkLog()
    assert changed.count() == 1
    assert [action["label"] for action in model.workActions] == ["Lettura del file"]
    model.releaseWorkLog()
    tool(model, "2", "run_command", toolArguments={"argv": ["ls"]})
    qtbot.wait(200)
    assert changed.count() == 1 and not model._work_log_timer.isActive()


def test_work_log_lists_newest_operations_and_files_read_or_changed(qapp, qtbot):
    model = TranscriptModel()
    model.acquireWorkLog()
    model.append(kind="user", body="Controlla il progetto")
    tool(model, "1", "read_file", toolArguments={"path": "README.md"})
    tool(model, "2", "read_file", toolArguments={"path": "config.json"})
    tool(model, "3", "run_command", status="errore", toolArguments={"argv": ["echo", "prova"]},
         toolResult={"error": "boom"})
    tool(model, "4", "write_file", toolArguments={"path": "README.md"})
    tool(model, "5", "list_files", toolArguments={"path": "."})
    qtbot.waitUntil(lambda: len(model.workActions) == 5)
    actions = model.workActions
    assert [action["row"] for action in actions] == [5, 4, 3, 2, 1]
    assert [action["kind"] for action in actions] == ["search", "write", "command", "read", "read"]
    # A command names itself (code font), without a separate target.
    assert actions[2]["state"] == "error" and actions[2]["label"] == "echo prova" and actions[2]["code"]
    assert actions[2]["target"] == "" and actions[2]["error"]
    # One entry per file, newest first; list_files names a folder, not a file.
    assert model.workFiles == [
        {"path": "README.md", "reads": 1, "writes": 1, "row": 4, "state": "completed"},
        {"path": "config.json", "reads": 1, "writes": 0, "row": 2, "state": "completed"},
    ]
    assert model.workCounts == {"read": 2, "write": 1, "search": 1, "command": 1}


def test_work_log_announces_only_real_changes_and_resets_with_the_chat(qapp, qtbot):
    model = TranscriptModel()
    model.acquireWorkLog()
    tool(model, "1", "run_command", status="in esecuzione", toolArguments={"argv": ["make"]})
    qtbot.waitUntil(lambda: len(model.workActions) == 1)
    changed = QSignalSpy(model.workLogChanged)
    reply = model.append(kind="assistant", runId="run-a", body="Sto")
    for delta in range(20):
        model.update(reply, body="Sto lavorando" + "." * delta)
        model.update(0, body="output " * delta)
    qtbot.wait(250)
    # Streamed text and command output change nothing the log shows.
    assert changed.count() == 0
    model.update(0, status="confermato")
    qtbot.waitUntil(lambda: changed.count() == 1)
    assert model.workActions[0]["state"] == "completed"
    model.clear()
    qtbot.waitUntil(lambda: changed.count() == 2)
    assert model.workActions == [] and model.workFiles == [] and model.workCounts == {}


def test_work_log_is_bounded(qapp, qtbot):
    model = TranscriptModel()
    for number in range(model.MAX_WORK_FILES + 20):
        tool(model, str(number), "read_file", toolArguments={"path": f"file-{number}.md"})
    model.acquireWorkLog()
    assert len(model.workActions) == model.MAX_WORK_ACTIONS
    assert len(model.workFiles) == model.MAX_WORK_FILES
    assert model.workFiles[0]["path"] == f"file-{model.MAX_WORK_FILES + 19}.md"
    assert model.workCounts == {"read": model.MAX_WORK_FILES + 20}
