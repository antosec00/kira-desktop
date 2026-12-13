"""Long chats open, stay readable and keep up with live work, with invented data only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.models import CHAT_MAX_ROWS, TranscriptModel

sys.path.insert(0, str(Path(__file__).parent))
import long_chat_samples as samples  # noqa: E402

SOURCE = Path(__file__).resolve().parents[1] / "src"

# Opening a chat in a separate process: a view that never settles must fail the test, not hang
# the suite or fill the memory of the machine.
OPEN_IN_A_PROCESS = textwrap.dedent("""
    import faulthandler, json, os, resource, sys, time
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    # Stuck inside one event: the list never returns to the event loop.
    faulthandler.dump_traceback_later(45, exit=True)
    from PySide6.QtCore import QEventLoop, QObject
    from PySide6.QtQml import QQmlEngine, QQmlExpression
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from kira.domain.paths import Paths
    from kira.ui.app import create_engine
    from kira.ui.controller import Workspace
    from pathlib import Path
    home = Path(sys.argv[1])
    rows, user_at = int(sys.argv[2]), int(sys.argv[3])
    view = Workspace(Paths(*(home / part for part in ("config", "data", "state", "runtime"))))
    view._project = {"id": "fixture", "name": "Synthetic", "root": str(home), "permission": "read_only"}
    view._preferences.update(onboarding_complete=True)
    view.client.request = lambda *args, **kwargs: True
    engine = create_engine(view)
    window = engine.rootObjects()[0]
    window.resize(1280, 900)
    def qml(source):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, source)
        value, _ = expression.evaluate()
        return value.toVariant() if hasattr(value, "toVariant") else value
    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    pump(0.2)
    request = "\\n".join(f"Punto {n}: controlla la cartella e annota cosa manca, con un esempio." for n in range(60))
    view._chat_loading = True
    view.chatLoadingChanged.emit()
    view.transcript.begin_batch()
    for number in range(rows):
        if number == user_at:
            view.transcript.append(kind="user", title="TU", body=request, status="Completato")
        else:
            view.transcript.append(kind="assistant", title="KIRA", runId=f"run-{number}",
                                   body=f"Risposta {number}: tutto in ordine.", status="Completato")
    view.transcript.end_batch()
    view._chat_loading = False
    view.chatLoadingChanged.emit()
    view.transcriptChanged.emit()
    conversation = window.findChild(QObject, "conversation")
    began = time.monotonic()
    while time.monotonic() - began < 20 and not conversation.property("historyReady"):
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    pump(0.6)
    print(json.dumps({
        "ready": bool(conversation.property("historyReady")), "seconds": time.monotonic() - began,
        "view": qml("[conversation.count, conversation.contentY, conversation.originY, "
                    "conversation.contentHeight, conversation.height, conversation.atYEnd]"),
        "last": qml("(function(){ var it = conversation.itemAtIndex(conversation.count - 1);"
                    " return it ? [it.y, it.height] : null })()"),
        "request": qml("(function(){ var it = conversation.itemAtIndex(%d);"
                       " return it ? it.height : -1 })()" % user_at),
    }), flush=True)
    os._exit(0)
""")


def open_in_a_process(tmp_path, rows, user_at):
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                   "PYTHONPATH": os.pathsep.join(filter(None, [str(SOURCE), os.environ.get("PYTHONPATH")]))}
    try:
        finished = subprocess.run([sys.executable, "-c", OPEN_IN_A_PROCESS, str(tmp_path), str(rows), str(user_at)],
                                  capture_output=True, text=True, timeout=120, env=environment)
    except subprocess.TimeoutExpired:
        pytest.fail("the chat never settled: the view kept rebuilding its rows")
    lines = [line for line in finished.stdout.splitlines() if line.startswith("{")]
    if not lines and "Timeout" in finished.stderr:
        pytest.fail("the chat never settled: the view kept rebuilding its rows")
    assert lines, (finished.returncode, finished.stderr[-2000:])
    return json.loads(lines[-1])


@pytest.mark.parametrize("rows,user_at", [(60, 57), (200, 196), (30, 27)])
def test_a_long_request_right_above_the_end_opens_at_the_end(tmp_path, rows, user_at):
    # 0.45.0: with more rows than the list keeps around the view and a long request of the
    # user near the end (a closed block puts it right above the reply), the text measured the
    # request at the control's narrow default width, thousands of pixels tall: the list kept
    # building and destroying that row, the position ran away and the chat stayed empty.
    result = open_in_a_process(tmp_path, rows, user_at)
    count, content_y, origin_y, content_height, height, at_end = result["view"]
    assert result["ready"] and result["seconds"] < 15
    assert count == rows and at_end
    # The view shows the end of the chat: the last row is inside the visible area.
    last_y, last_height = result["last"]
    assert content_y <= last_y + last_height <= content_y + height + 2
    assert origin_y <= content_y <= origin_y + content_height
    # The request has its real height, a few hundred pixels, not a column of single letters.
    assert 300 < result["request"] < 3000


# Invented chats as long as the real ones ---------------------------------------------------


@pytest.fixture
def chat(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    monkeypatch.setattr(view, "discover", lambda *_args: None)
    yield view
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_a_chat_of_tens_of_thousands_of_events_opens_whole_and_quickly(chat):
    session, runs = samples.long_chat(turns=4, rounds=800, view=chat)
    events = sum(len(run["events"]) for run in runs)
    assert events > 25_000
    began = time.perf_counter()
    samples.open_long_chat(chat, session, runs)
    elapsed = time.perf_counter() - began
    model = chat.transcript
    assert not chat.chatLoading and model.omitted == 0
    # Generous: about 1 s on the development machine.
    assert elapsed < 10, elapsed
    rows = model.rows
    kinds = [row["kind"] for row in rows]
    assert kinds.count("team") == 1 and kinds.count("user") == 8
    headers = [row for row in rows if row["toolGroupStart"]]
    # Every step is kept and reachable from its block, even past the old 600-row window.
    assert sum(row["toolGroupCount"] for row in headers) == sum(1 for row in rows if row["toolGroupCount"])
    assert len(rows) > 3 * TranscriptModel.MAX_ROWS
    assert model.rowCount() == len(rows) - sum(1 for row in rows if row["toolGroupHidden"])
    assert model.rowCount() < 40
    assert rows[-1]["kind"] == "assistant" and "lotto 3" in rows[-1]["body"]
    assert any(row["attachments"] for row in rows)
    assert not any(row["kind"] == "assistant" and not row["body"].strip() and not row["toolGroupCount"]
                   and not row["attachments"] for row in rows)


def test_every_step_of_a_very_long_block_can_be_opened_and_reviewed(chat):
    session, runs = samples.long_chat(turns=1, rounds=1500, view=chat)
    samples.open_long_chat(chat, session, runs)
    model = chat.transcript
    header = next(index for index, row in enumerate(model.rows) if row["toolGroupStart"]
                  and row["toolGroupCount"] > 1000)
    count = model.rows[header]["toolGroupCount"]
    before = model.rowCount()
    model.setToolGroupExpanded(header, True)
    assert model.rowCount() == before + count - 1
    shown = model.shownRow(header)
    assert [model.sourceRow(shown + offset) for offset in range(count)] == list(range(header, header + count))
    failed = [index for index in range(header, header + count) if model.rows[index]["receiptState"] == "error"]
    assert failed and model.rows[header]["toolGroupIssueOffset"] == failed[0] - header
    model.setToolGroupExpanded(header, False)
    assert model.rowCount() == before


def test_live_work_with_thousands_of_events_stays_fast_and_publishes_in_bursts(chat):
    session, runs = samples.long_chat(turns=2, rounds=200, view=chat)
    samples.open_long_chat(chat, session, runs)
    live = samples.Run("run-live", "2026-12-13T12:00:00Z")
    live.row["state"] = "running"
    chat._runs[live.row["id"]] = dict(live.row)
    changes = []
    chat.changed.connect(lambda: changes.append(True))
    chat.transcriptChanged.connect(lambda: changes.append(True))
    live.add("message.user", {"content": "Continua."})
    for number in range(1500):
        live.tool_round(number, sentence="Controllo." if number % 25 == 0 else "", failed=number % 97 == 3)
    events = live.events
    began = time.perf_counter()
    for offset in range(0, len(events), 50):
        # The service delivers events in frames; one frame is one burst for the window.
        chat._hold_live()
        try:
            for event in events[offset:offset + 50]:
                chat._event(dict(event))
        finally:
            chat._release_live()
    chat._flush()
    elapsed = time.perf_counter() - began
    per_event = elapsed / len(events)
    # About 1-3 ms an event on the development machine: generous limit.
    assert per_event < 0.02, per_event
    # A few notifications per frame (before: two per event).
    assert len(changes) <= 3 * (len(events) // 50 + 2)
    model = chat.transcript
    header = next(row for row in reversed(model.rows) if row["toolGroupStart"])
    assert header["toolGroupCount"] > 1500
    assert header["toolGroupIssues"] == {"error": len([n for n in range(1500) if n % 97 == 3])}


def test_the_chat_keeps_more_rows_than_other_lists_and_evicts_in_chunks(qapp):
    model = TranscriptModel(max_rows=100, chunked_eviction=True)
    for number in range(100):
        model.append(kind="assistant", runId="run", body=f"Reply {number}")
    removed = []
    model.rowsRemoved.connect(lambda _parent, first, last: removed.append((first, last)))
    model.append(kind="assistant", runId="run", body="One more")
    # A chunk leaves at once, so a long turn does not shift the whole list at every event.
    assert removed == [(0, 4)] and len(model.rows) == 96 and model.omitted == 5
    assert CHAT_MAX_ROWS >= 10_000 and TranscriptModel.MAX_ROWS == 600


# The view ---------------------------------------------------------------------------------


def item(root, name):
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := item(child, name):
            return found
    return None


def evaluate(obj, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(obj), obj, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value.toVariant() if hasattr(value, "toVariant") else value


@pytest.fixture
def chat_ui(qapp, qtbot, qtlog, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    view._preferences.update(onboarding_complete=True)
    monkeypatch.setattr(view, "discover", lambda *_args: None)
    engine = create_engine(view)
    window = engine.rootObjects()[0]
    window.resize(1280, 900)
    qtbot.wait(40)
    yield view, window
    assert not any("binding loop" in record.message.lower() or "ReferenceError" in record.message
                   or "TypeError:" in record.message for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def open_in_window(view, qtbot, *, turns=3, rounds=400, failures=True):
    session, runs = samples.long_chat(turns=turns, rounds=rounds, view=view, failures=failures)
    samples.open_long_chat(view, session, runs)
    return session, runs


def test_a_long_chat_opens_at_the_end_in_the_window_and_scrolls(chat_ui, qtbot):
    view, window = chat_ui
    conversation = item(window.contentItem(), "conversation")
    began = time.perf_counter()
    open_in_window(view, qtbot)
    qtbot.waitUntil(lambda: conversation.property("historyReady"), timeout=20_000)
    opened = time.perf_counter() - began
    qtbot.wait(300)
    assert opened < 15, opened
    assert conversation.property("atYEnd")
    last = evaluate(conversation, "conversation.itemAtIndex(conversation.count - 1) !== null")
    assert last
    # Scrolling to the top and back stays inside the content.
    window.setProperty("followOutput", False)
    evaluate(conversation, "conversation.positionViewAtBeginning()")
    qtbot.wait(100)
    assert conversation.property("atYBeginning")
    evaluate(conversation, "conversation.positionViewAtEnd()")
    qtbot.wait(100)
    assert conversation.property("atYEnd")


def test_opening_and_closing_a_block_keeps_the_reading_position(chat_ui, qtbot):
    view, window = chat_ui
    conversation = item(window.contentItem(), "conversation")
    # A block with a failed step opens at that step instead (tested with the tool groups).
    open_in_window(view, qtbot, failures=False)
    qtbot.waitUntil(lambda: conversation.property("historyReady"), timeout=20_000)
    qtbot.wait(200)
    model = view.transcript
    header = next(index for index, row in enumerate(model.rows) if row["toolGroupStart"])
    shown = model.shownRow(header)
    window.setProperty("followOutput", False)
    evaluate(conversation, f"conversation.positionViewAtIndex({shown}, ListView.Beginning)")
    qtbot.wait(100)
    toggle = item(window.contentItem(), f"toolGroupToggle_{shown}")
    entry = item(window.contentItem(), f"messageEntry_{shown}")
    before = entry.y() - conversation.property("contentY")
    toggle.clicked.emit()
    qtbot.wait(200)
    assert model.rows[header]["toolGroupExpanded"]
    assert entry.y() - conversation.property("contentY") == pytest.approx(before, abs=2)
    toggle.clicked.emit()
    qtbot.wait(200)
    assert not model.rows[header]["toolGroupExpanded"]
    assert entry.y() - conversation.property("contentY") == pytest.approx(before, abs=2)


def test_live_work_follows_at_the_end_and_leaves_a_reader_where_they_are(chat_ui, qtbot):
    view, window = chat_ui
    conversation = item(window.contentItem(), "conversation")
    open_in_window(view, qtbot, turns=2, rounds=200)
    qtbot.waitUntil(lambda: conversation.property("historyReady"), timeout=20_000)
    qtbot.wait(200)
    live = samples.Run("run-live", "2026-12-13T12:00:00Z")
    live.row["state"] = "running"
    view._runs[live.row["id"]] = dict(live.row)
    live.add("message.user", {"content": "Continua."})
    for number in range(60):
        live.tool_round(number, sentence=f"Passo {number}: guardo i risultati.\n" * 3 if number % 5 == 0 else "")

    def deliver(events):
        view._hold_live()
        try:
            for event in events:
                view._event(dict(event))
        finally:
            view._release_live()
        view._flush()

    deliver(live.events[:200])
    qtbot.wait(300)
    assert conversation.property("atYEnd")
    # A reader goes up: new work does not pull them back.
    evaluate(conversation, "conversation.positionViewAtBeginning()")
    window.setProperty("followOutput", False)
    qtbot.wait(100)
    before = conversation.property("contentY")
    deliver(live.events[200:400])
    qtbot.wait(300)
    assert conversation.property("contentY") == pytest.approx(before, abs=2)
    # «Ultimi aggiornamenti» brings the reader back to the end, and the end is followed again.
    jump = item(window.contentItem(), "jumpToLatestButton")
    assert jump.isVisible()
    jump.clicked.emit()
    qtbot.wait(300)
    assert conversation.property("atYEnd") and window.property("followOutput")
    deliver(live.events[400:])
    qtbot.wait(300)
    assert conversation.property("atYEnd")


def selected_run(view):
    view._project = {"id": "project", "name": "Synthetic", "root": str(view.paths.data), "permission": "read_only"}
    view._session = {"id": "chat", "project_id": "project", "backend": "claude_api", "model": "m", "settings": {}}
    view._sessions = [dict(view._session)]
    view._connected_value = True
    view.client.request = lambda *args, **kwargs: True
    view._runs["run"] = {"id": "run", "session_id": "chat", "state": "running", "prompt": "Synthetic",
                         "created_at": "2026-01-01T00:00:00Z"}


def test_thousands_of_reasoning_deltas_build_the_same_bounded_summary(chat):
    # A real long chat had more than 23,000 summary deltas: each one used to measure the whole
    # summary again. The text and the byte limit are the same as when it is measured whole.
    from kira.ui.reasoning_controller import MAX_SUMMARY_BYTES

    selected_run(chat)
    pieces = [f"Passo {number} è fatto. " for number in range(6000)]
    began = time.perf_counter()
    for seq, piece in enumerate(pieces, 1):
        chat._event({"run_id": "run", "seq": seq, "type": "reasoning.summary.delta",
                     "payload": {"item_id": "one", "content": piece, "provider": "claude_api",
                                 "source": "provider_summary"}})
    elapsed = time.perf_counter() - began
    item = chat.reasoning._runs["run"]["items"]["one"]
    whole = "".join(pieces).encode("utf-8")
    assert len(whole) > MAX_SUMMARY_BYTES
    assert item["content"].encode("utf-8") == whole[:len(item["content"].encode("utf-8"))]
    assert MAX_SUMMARY_BYTES - 64 < len(item["content"].encode("utf-8")) <= MAX_SUMMARY_BYTES
    assert item["bytes"] == len(item["content"].encode("utf-8"))
    assert chat.reasoning._runs["run"]["truncated"]
    assert elapsed < 10, elapsed


def test_usage_totals_of_a_long_turn_are_counted_once_per_burst(chat, monkeypatch):
    selected_run(chat)
    totals = []
    original = chat._add_session_usage_total
    monkeypatch.setattr(chat, "_add_session_usage_total", lambda merged: (totals.append(1), original(merged)))
    chat._hold_live()
    try:
        for seq in range(1, 301):
            chat._event({"run_id": "run", "seq": seq, "type": "usage",
                         "payload": {"input_tokens": 100, "output_tokens": 10, "round": seq}})
    finally:
        chat._release_live()
    # Summed over every round once at the end of the burst, not once per event.
    assert len(totals) == 1
    single = dict(chat.usageData)
    chat._event({"run_id": "run", "seq": 301, "type": "usage",
                 "payload": {"input_tokens": 100, "output_tokens": 10, "round": 301}})
    assert len(totals) == 2 and chat.usageData != single


def test_a_reader_at_the_end_stays_there_when_the_chat_gets_shorter(chat_ui, qtbot):
    # When a chat opens, a bar can appear below it («Il prossimo passo», a longer composer):
    # the list gets shorter and the end of the chat must stay in sight.
    view, window = chat_ui
    conversation = item(window.contentItem(), "conversation")
    open_in_window(view, qtbot, turns=2, rounds=100)
    qtbot.waitUntil(lambda: conversation.property("historyReady"), timeout=20_000)
    qtbot.wait(200)
    assert conversation.property("atYEnd")
    view.setUiPreference("resume_hint_visible", True)
    qtbot.wait(300)
    assert item(window.contentItem(), "resumeHint").isVisible()
    assert conversation.property("atYEnd")
    # The latest turn fails after the chat is shown: its panel takes room below the chat.
    latest = max(view._runs.values(), key=lambda run: run["created_at"])
    latest.update(state="failed", error="Errore inventato")
    view.changed.emit()
    qtbot.wait(300)
    assert item(window.contentItem(), "chatRunError").isVisible()
    assert conversation.property("atYEnd")
    window.resize(1280, 700)
    qtbot.wait(300)
    assert conversation.property("atYEnd")
