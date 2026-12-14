"""Long answers of local models in the interface: status line, failure summary, settings.

The events are the ones the service records (``backends/local_progress.py``); every
input is synthetic and no service or model runs.
"""

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from kira.domain.paths import Paths
from kira.ui import run_errors
from kira.ui.controller import Workspace
from kira.ui.local_runs import elapsed, failure_summary, progress_text

CATALOG = Path(__file__).parents[1] / "src/kira/ui/translations/en/local_runs.json"

SILENT_OLLAMA = {"error_code": "LOCAL_MODEL_SILENT", "provider": "ollama", "silence_seconds": 1800,
                 "limit_minutes": 30, "first_token_received": True, "last_phase": "content",
                 "tool_calls_buffered": True}
SILENT_PROMPT = {**SILENT_OLLAMA, "first_token_received": False, "last_phase": "prompt"}
SILENT_LLAMA = {**SILENT_OLLAMA, "provider": "kira_local", "tool_calls_buffered": False}
CAP_TOOL = {"done_reason": "length", "error_code": "LOCAL_OUTPUT_CAP", "max_output_tokens": 32768,
            "output_tokens": 32768, "prompt_tokens": 110000, "tool_execution": "not_started"}
CAP_TEXT = {key: value for key, value in CAP_TOOL.items() if key != "tool_execution"}


@pytest.fixture
def interface_language(qapp, tmp_path):
    """Switch tr() to a language the way the app does: a Localization on an engine."""
    from PySide6.QtQml import QQmlEngine

    from kira.ui.i18n import Localization

    made = []

    def switch(language):
        workspace = Workspace(Paths(*(tmp_path / language / part for part in ("config", "data", "state", "runtime"))))
        workspace.setUiPreference("language", language)
        engine = QQmlEngine()
        made.append((workspace, engine, Localization(workspace, engine)))

    yield switch
    for workspace, engine, _localization in made:
        engine.deleteLater()
        workspace.close()
        workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime"))))
    view._connected_value = True
    view._project = {"id": "project"}
    view._session = {"id": "session", "project_id": "project"}
    requests = []
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: requests.append(args))
    yield view, requests
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def emit(view, kind, payload=None):
    view._apply_event({"run_id": "run", "type": kind, "payload": payload or {}})


def notice(phase, **fields):
    return {"message": "English record", "source": "local_progress", "phase": phase, "provider": "ollama",
            "label": "Ollama", **fields}


def test_every_new_text_has_its_english_translation():
    import ast

    english = json.loads(CATALOG.read_text(encoding="utf-8"))
    tree = ast.parse((Path(__file__).parents[1] / "src/kira/ui/local_runs.py").read_text(encoding="utf-8"))
    sources = {node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)
               and getattr(node.func, "id", "") == "tr" and node.args and isinstance(node.args[0], ast.Constant)}
    assert sources - {"Sto pensando…"} <= set(english)


def test_elapsed_time_reads_in_seconds_then_minutes():
    assert [elapsed(value) for value in (0, 45, 60, 185, None)] == ["0 s", "45 s", "1 min", "3 min", "0 s"]


def test_the_status_line_follows_what_the_local_model_does(workspace):
    view, _ = workspace
    view._runs = {"run": {"id": "run", "session_id": "session", "state": "running"}}
    assert view.activityLabel == "Sto pensando…"
    emit(view, "backend.notice", notice("prompt", seconds=75, first_token_received=False))
    assert view.activityLabel == "Il modello sta leggendo la richiesta · 1 min"
    emit(view, "backend.notice", notice("reasoning", tokens=12034, seconds=660))
    assert view.activityLabel == "Il modello sta ragionando · 12.034 token · 11 min"
    emit(view, "message.delta", {"item_id": "message", "content": "Ecco il gioco. Procedo:"})
    assert view.activityLabel == "Sto rispondendo…"
    emit(view, "backend.notice", notice("silent", seconds=190, first_token_received=True,
                                        tool_calls_buffered=True))
    assert view.activityLabel == ("Il modello sta scrivendo senza mandare testo · 3 min (con Ollama succede "
                                  "mentre prepara una chiamata a uno strumento)")
    # Progress never becomes a row of the conversation.
    assert not [row for row in view.transcript.rows if row["kind"] == "notice"]
    emit(view, "message.completed", {"item_id": "message", "content": "Ecco il gioco. Procedo:"})
    assert view.activityLabel == "Sto pensando…"
    emit(view, "backend.notice", notice("tool_input", provider="kira_local", tool="write_file",
                                        path="giochi/index.html", chars=12345))
    assert view.activityLabel == "Il modello sta scrivendo con write_file (giochi/index.html) · 12.345 caratteri"
    emit(view, "tool.started", {"tool_id": "tool", "name": "write_file", "arguments": {"path": "index.html"}})
    # The operation in progress is named, as in every provider's turn.
    assert view.activityLabel == "Sta scrivendo: index.html"
    emit(view, "tool.completed", {"tool_id": "tool", "result": {"ok": True}})
    emit(view, "backend.notice", notice("silent", seconds=61, tool_calls_buffered=False))
    assert view.activityLabel == "Il modello sta lavorando senza mandare testo · 1 min"
    emit(view, "run.state", {"state": "completed"})
    assert view._local_progress == {}


@pytest.mark.parametrize("language", ["it", "en"])
def test_progress_lines_are_translated(interface_language, language):
    interface_language(language)
    reasoning = progress_text(notice("reasoning", tokens=1200, seconds=200))
    writing = progress_text(notice("tool_input", tool="write_file", chars=900))
    silent = progress_text(notice("silent", seconds=180, tool_calls_buffered=True))
    if language == "it":
        assert reasoning == "Il modello sta ragionando · 1.200 token · 3 min"
        assert writing == "Il modello sta scrivendo con write_file · 900 caratteri"
        assert silent.startswith("Il modello sta scrivendo senza mandare testo · 3 min (con Ollama")
    else:
        assert reasoning == "The model is reasoning · 1,200 tokens · 3 min"
        assert writing == "The model is writing with write_file · 900 characters"
        assert silent == ("The model is writing without sending text · 3 min (with Ollama this happens while "
                          "it prepares a tool call)")


@pytest.mark.parametrize("language", ["it", "en"])
def test_failures_explain_the_likely_case_in_the_interface_language(interface_language, language):
    interface_language(language)
    italian = language == "it"
    buffered = failure_summary(SILENT_OLLAMA)
    assert ("chiamata a uno strumento molto lunga" if italian else "very long tool call") in buffered
    assert ("Kira Local (anteprima)" if italian else "Kira Local (preview)") in buffered
    assert ("a pezzi" if italian else "in parts") in buffered and ("30 minuti" if italian else "30 minutes") in buffered
    assert ("richiesta lunga" if italian else "long request") not in buffered
    prompt = failure_summary(SILENT_PROMPT)
    assert ("prima del primo token" if italian else "before the first token") in prompt
    assert ("strumento" if italian else "tool call") not in prompt
    llama = failure_summary(SILENT_LLAMA)
    assert "Ollama" not in llama and ("Ferma" if italian else "Stop") in llama
    cap = failure_summary(CAP_TOOL)
    assert ("32.768 token" if italian else "32,768 tokens") in cap
    assert ("non è stata eseguita" if italian else "was not executed") in cap
    assert ("ed è incompleta" if italian else "is incomplete") in failure_summary(CAP_TEXT)
    assert failure_summary({"error_code": "LOCAL_ENGINE_BUSY"}) is None


def test_the_failure_card_shows_the_summary_above_the_service_text():
    error = "Ollama sent nothing for 30 min after it had started answering. The model was most likely writing…"
    card = run_errors.run_error_presentation({"id": "run", "state": "interrupted", "error": error,
                                              "outcome": SILENT_OLLAMA, "backend": "ollama"}, "{}")
    assert card["summary"] == failure_summary(SILENT_OLLAMA) and card["errorPreview"] == error
    card = run_errors.run_error_presentation({"id": "run", "state": "interrupted", "error": "cap",
                                              "outcome": CAP_TOOL, "backend": "kira_local"}, "{}")
    # Kira Local's own engine codes would say that the engine failed: the cap is explained instead.
    assert "tetto di 32.768 token" in card["summary"]


def test_settings_save_the_silence_limit_and_the_answer_cap(workspace):
    view, requests = workspace
    view.saveSettings("http://127.0.0.1:11434", "codex", 120, 0, 1_048_576, 10, 75, 0, 65_536)
    method, params = requests[-1][:2]
    assert method == "settings.update"
    assert params["local_silence_minutes"] == 0 and params["local_max_output_tokens"] == 65_536
    view.saveSettings("http://127.0.0.1:11434", "codex", 120, 0, 1_048_576, 10, 75, 5000, 10)
    assert requests[-1][1]["local_silence_minutes"] == 1440 and requests[-1][1]["local_max_output_tokens"] == 1024


def test_codex_retrying_its_connection_is_one_status_line_not_notices(workspace):
    view, _ = workspace
    view._runs = {"run": {"id": "run", "session_id": "session", "state": "running", "backend": "codex"}}
    for attempt in range(1, 6):
        emit(view, "backend.notice", {"message": f"Reconnecting... {attempt}/5", "will_retry": True})
        assert view.activityLabel == f"Codex riprova a collegarsi ({attempt}/5)…"
    assert not [row for row in view.transcript.rows if row["kind"] == "notice"]
    emit(view, "reasoning.summary.delta", {"item_id": "think", "content": "**Controllo**"})
    assert view.activityLabel == "Sto pensando…"  # the turn goes on: the retry line is gone
