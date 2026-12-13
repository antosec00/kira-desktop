"""Long chats open, stay readable and keep up with live work, with invented data only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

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
