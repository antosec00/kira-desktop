"""«Aiuto → Invia feedback…»: summary first, exact body, clear errors, no ping.

The reporting service is never contacted: every reply comes from httpx.MockTransport.
"""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira import __version__
from kira.domain.paths import Paths
from kira.ui import feedback as feedback_module
from kira.ui import releases as releases_module
from kira.ui.actions import quick_actions
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.feedback import (
    DETAILS_MAX_BYTES,
    build_details,
    build_feedback_body,
    build_feedback_preview,
    clean_message,
    cut_utf8,
    message_problem,
    normalize_email,
)
from kira.ui.releases import FEEDBACK_MAX_BODY_BYTES, FeedbackError, feedback_body_bytes, submit_feedback

INSTALL_ID = "3f6c2a9e-41b7-4c1d-9a55-0e7d2b8c91f4"
MESSAGE = "Quando incollo un'immagine nella chat l'anteprima resta grigia."


def body(**overrides):
    values = {"kind": "problem", "message": MESSAGE, "email": "", "details": "", "installation_id": INSTALL_ID,
              "version": "0.35.0", "os_name": "windows", "install": "package", "language": "it"}
    values.update(overrides)
    return build_feedback_body(**values)


# ---------------------------------------------------------------- 1. summary
def test_summary_without_details_lists_every_field_sent():
    sent = body()
    preview = build_feedback_preview(sent)
    assert set(sent) == {"installation_id", "version", "os", "install_kind", "language", "kind", "message",
                         "email", "details"}
    assert "Feedback · Problema" in preview
    assert "Versione di Kira: 0.35.0 · Sistema: windows · Installazione: package · Lingua: it" in preview
    assert f"ID installazione: {INSTALL_ID}" in preview
    assert "Email per la risposta: nessuna (feedback anonimo)" in preview
    assert MESSAGE in preview
    assert "Dettagli tecnici: non allegati" in preview
    assert sent["details"] == ""


def test_summary_with_details_and_email_shows_them_verbatim():
    details = build_details(backend="ollama", model="qwen3:8b", last_error="Richiesta non riuscita\nCodice: X",
                            diagnostics={"app_version": "0.35.0", "service": {"active_run_count": 0}})
    sent = body(details=details, email="giulia@example.com")
    preview = build_feedback_preview(sent)
    assert "Email per la risposta: giulia@example.com" in preview
    assert "Dettagli tecnici (allegati su tua richiesta)\n" + details in preview
    assert "Provider: ollama (qwen3:8b)" in details
    assert '"active_run_count": 0' in details
    for value in sent.values():
        assert str(value) in preview or value in {"problem"}


# --------------------------------------------------------------- 2. cleaning
def test_message_loses_credentials_and_paths_but_keeps_what_the_person_wrote():
    raw = ("Mi chiamo Giulia, scrivimi a giulia@example.com. Token Bearer abcdefghijklmnop, "
           "chiave sk-abcdefghijklmnopqrstu, file C:\\Users\\Giulia Rossi\\Desktop\\a.png, "
           "C:/Users/giulia/x, /mnt/c/Users/José/x, /home/giulia/x, api_key=supersegreto123")
    message = clean_message(raw)
    for secret in ("abcdefghijklmnop", "sk-abc", "Giulia Rossi", "C:/Users/giulia", "José", "/home/giulia",
                   "supersegreto123"):
        assert secret not in message
    assert "Mi chiamo Giulia" in message and "giulia@example.com" in message


def test_details_lose_emails_paths_and_credentials():
    error = json.dumps({"path": "C:\\Users\\Mario Rossi\\AppData\\x", "who": "mario@example.com",
                        "auth": "Bearer abcdefghijklmnop", "wsl": "/mnt/c/Users/mario/x", "home": "/home/mario/y"})
    details = build_details(backend="codex", model="m", last_error=error, diagnostics=None)
    for secret in ("Mario", "mario@example.com", "abcdefghijklmnop", "/mnt/c/Users/mario", "/home/mario"):
        assert secret not in details
    assert "[USER]" in details and "[EMAIL]" in details and "[REDACTED]" in details


def test_reply_email_is_never_cleaned():
    sent = body(email="mario.rossi@example.com", details=build_details(last_error="mario.rossi@example.com"))
    assert sent["email"] == "mario.rossi@example.com"
    assert "mario.rossi@example.com" not in sent["details"]


# ------------------------------------------------------------------- 3. send
def mock_client(reply, seen):
    def handler(request):
        seen.append(request)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_submit_sends_the_exact_body_and_headers(monkeypatch):
    monkeypatch.setenv("KIRA_TELEMETRY_URL", "https://telemetry.invalid")
    seen = []
    sent = body(email="giulia@example.com")
    with mock_client(httpx.Response(200, json={"ok": True, "feedback_id": "FB-7K2Q9DXA"}), seen) as client:
        assert submit_feedback(sent, client=client) == "FB-7K2Q9DXA"
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == "https://telemetry.invalid/v1/feedback"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["X-Kira-Install-Id"] == INSTALL_ID
    assert request.content == feedback_body_bytes(sent)
    assert json.loads(request.content) == sent


@pytest.mark.parametrize(("reply", "reason", "text"), [
    (httpx.Response(400, json={"ok": False, "error": "invalid_email"}), "invalid_email", "indirizzo email"),
    (httpx.Response(400, json={"ok": False, "error": "message_too_short"}), "invalid_message", "da 10 a 4.000"),
    (httpx.Response(400, json={"ok": False, "error": "message_too_long"}), "invalid_message", "da 10 a 4.000"),
    (httpx.Response(400, json={"ok": False, "error": "invalid_kind"}), "http", "HTTP 400"),
    (httpx.Response(413, json={"ok": False, "error": "payload_too_large"}), "too_large", "troppo grande"),
    (httpx.Response(429, json={"ok": False, "error": "rate_limited", "retry_after": 1800},
                    headers={"Retry-After": "1800"}), "rate_limited", "Riprova tra 30 minuti"),
    (httpx.Response(429, headers={"Retry-After": "61"}), "rate_limited", "Riprova tra 2 minuti"),
    (httpx.Response(429, json={"ok": False, "error": "rate_limited", "retry_after": 30}), "rate_limited",
     "Riprova tra un minuto"),
    (httpx.Response(503, json={"ok": False, "error": "feedback_closed"}), "closed", "momentaneamente chiuso"),
    (httpx.Response(503, json={"ok": False, "error": "storage_unavailable"}), "storage", "salvare il feedback"),
    (httpx.Response(500, text="oops"), "http", "HTTP 500"),
    (httpx.Response(405, json={"ok": False, "error": "method_not_allowed"}), "unavailable", "non è ancora disponibile"),
    (httpx.Response(200, json={"service": "kira-desktop-telemetry", "status": "online"}), "unavailable",
     "non è ancora disponibile"),
    (httpx.Response(200, text="<html></html>"), "unavailable", "non è ancora disponibile"),
    (httpx.Response(200, json={"ok": True, "feedback_id": "FB-0OIL1234"}), "unavailable", "non è ancora disponibile"),
    (httpx.Response(200, json={"ok": "true", "feedback_id": "FB-7K2Q9DXA"}), "unavailable", "non è ancora disponibile"),
    (httpx.ConnectError("offline"), "network", "verifica la connessione"),
])
def test_every_service_answer_has_its_own_message(reply, reason, text):
    seen = []
    with mock_client(reply, seen) as client, pytest.raises(FeedbackError) as caught:
        submit_feedback(body(), client=client)
    assert caught.value.reason == reason
    assert text in str(caught.value)
    assert [request.url.path for request in seen] == ["/v1/feedback"]


# ---------------------------------------------------------------- 4. limits
@pytest.mark.parametrize(("raw", "problem"), [
    ("", "short"), ("   corto   ", "short"), ("123456789", "short"), ("1234567890", ""),
    ("x" * 4000, ""), ("x" * 4001, "long"),
    # A path cleaned into [USER] counts as sent: 3995 + 6 characters is too long.
    ("x" * 3988 + " /home/a/b", "long"),
])
def test_message_length_is_checked_on_the_text_that_is_sent(raw, problem):
    assert message_problem(clean_message(raw)) == problem


@pytest.mark.parametrize(("raw", "ok"), [
    ("", True), ("   ", True), ("a@b.it", True), (" giulia@example.com ", True),
    ("a@b", False), ("a@@b.it", False), ("a@b.it@c.it", False), ("@b.it", False), ("a@", False),
    ("a b@c.it", False), ("a@.b.it", False), ("a@b.it.", False), ("a@b..it", False),
    ("a\x01@b.it", False), ("a@b.it\x7f", False), ("x" * 250 + "@b.it", False),
])
def test_email_rule_matches_the_service(raw, ok):
    assert normalize_email(raw)[0] is ok


def test_details_are_cut_before_the_summary_and_the_summary_is_what_is_sent():
    huge = "riga di diagnostica\n" * 4000
    details = build_details(last_error=huge)
    assert len(details.encode("utf-8")) <= DETAILS_MAX_BYTES
    assert details.endswith("[…tagliato]")
    seen = []
    sent = body(details=details)
    with mock_client(httpx.Response(200, json={"ok": True, "feedback_id": "FB-7K2Q9DXA"}), seen) as client:
        submit_feedback(sent, client=client)
    wire = json.loads(seen[0].content)
    assert wire["details"] == details
    assert wire["details"] in build_feedback_preview(sent)


def test_whole_body_stays_under_24_kb_even_with_heavy_escaping():
    details = cut_utf8('\\"' * 10000, DETAILS_MAX_BYTES)
    sent = body(message="é" * 4000, details=details)
    assert len(feedback_body_bytes(sent)) <= FEEDBACK_MAX_BODY_BYTES
    assert sent["details"].endswith("[…tagliato]")


# ---------------------------------------------------------- controller tests
class InlineThread:
    def __init__(self, target, name=None, daemon=None):
        self.target = target

    def start(self):
        self.target()


@pytest.fixture
def app(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    view._connected_value = True
    view._project = {"id": "project", "name": "P", "root": str(tmp_path), "permission": "read_only"}
    view._session = {"id": "chat", "project_id": "project", "backend": "ollama", "model": "qwen3:8b", "settings": {}}
    view._backend, view._model = "ollama", "qwen3:8b"
    view._preferences["onboarding_complete"] = True
    requests = []

    def request(method, params, done, failed=None, **kwargs):
        requests.append((method, params, done, failed))
        return True

    monkeypatch.setattr(view.client, "request", request)
    monkeypatch.setattr(feedback_module.threading, "Thread", InlineThread)
    monkeypatch.setenv("KIRA_TELEMETRY_URL", "https://telemetry.invalid")
    wire = {"seen": [], "reply": httpx.Response(200, json={"ok": True, "feedback_id": "FB-7K2Q9DXA"})}

    def handler(request):
        wire["seen"].append(request)
        reply = wire["reply"]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(releases_module, "http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    yield view, requests, wire
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def controller(view):
    return feedback_module.Feedback(view, view)


def test_feedback_works_with_statistics_off_and_never_pings(app):
    view, _requests, wire = app
    view.setUiPreference("anonymous_telemetry", False)
    fb = controller(view)
    fb.setKind("other")
    fb.setMessage(MESSAGE)
    fb.review()
    assert fb.step == 2 and wire["seen"] == []
    fb.send()
    assert [request.url.path for request in wire["seen"]] == ["/v1/feedback"]
    assert fb.receiptCode == "FB-7K2Q9DXA"


def test_details_without_the_service_say_so_and_still_send(app):
    view, requests, wire = app
    view._connected_value = False
    fb = controller(view)
    fb.setMessage(MESSAGE)
    fb.setAttachDetails(True)
    fb.review()
    assert not any(method == "system.diagnostics" for method, *_ in requests)
    assert "Diagnostica non disponibile: servizio non connesso" in fb.preview
    fb.send()
    assert fb.receiptCode == "FB-7K2Q9DXA"
    assert "Diagnostica non disponibile: servizio non connesso" in json.loads(wire["seen"][0].content)["details"]


def test_details_read_the_local_diagnostics_and_the_last_chat_error_without_the_request(app):
    view, requests, _wire = app
    view._runs = {"run": {"id": "run", "project_id": "project", "session_id": "chat",
                          "prompt": "Messaggio privato segreto dell'utente", "state": "failed",
                          "error": "Errore in C:\\Users\\Mario Rossi\\x", "created_at": "2026-12-01T10:00:00Z",
                          "updated_at": "2026-12-01T10:00:01Z"}}
    fb = controller(view)
    fb.setMessage(MESSAGE)
    fb.setAttachDetails(True)
    fb.review()
    assert fb.preparing is True and fb.step == 1
    method, params, done, _failed = requests[-1]
    assert method == "system.diagnostics" and params == {}
    done({"app_version": __version__, "database_schema": 41})
    assert fb.step == 2
    preview = fb.preview
    assert "Provider: ollama (qwen3:8b)" in preview
    assert '"database_schema": 41' in preview
    assert "Ultimo errore della chat:" in preview
    assert "Messaggio privato segreto" not in preview
    assert "Mario Rossi" not in preview


def test_success_clears_the_text_and_the_next_window_starts_empty(app):
    view, _requests, _wire = app
    fb = controller(view)
    fb.setMessage(MESSAGE)
    fb.setEmail("giulia@example.com")
    fb.review()
    fb.send()
    assert fb.receiptCode == "FB-7K2Q9DXA" and fb.canSend is False
    assert fb.message == "" and fb.email == ""
    fb.copyCode()
    assert QGuiApplication.clipboard().text() == "FB-7K2Q9DXA"
    fb.opened()
    assert fb.step == 1 and fb.receiptCode == "" and fb.preview == ""


def test_text_survives_closing_the_window_and_errors(app):
    view, _requests, wire = app
    wire["reply"] = httpx.ConnectError("offline")
    fb = controller(view)
    fb.setMessage(MESSAGE)
    fb.review()
    fb.send()
    assert "verifica la connessione" in fb.error
    assert fb.message == MESSAGE and fb.canSend is True
    fb.opened()  # closed by mistake and opened again
    assert fb.message == MESSAGE and fb.step == 1


# ------------------------------------------------------------- 5. real QML
def evaluate(item, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


@pytest.fixture
def window(app, qtbot, qtlog):
    view, requests, wire = app
    engine = create_engine(view)
    root = engine.rootObjects()[0]
    yield view, root, engine.rootContext().contextProperty("feedback"), requests, wire
    assert not any("binding loop" in record.message.lower() or "ReferenceError" in record.message
                   or "TypeError:" in record.message for record in qtlog.records)
    root.setProperty("closeConfirmed", True)
    root.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def find(root, name):
    item = root.findChild(QObject, name)
    assert item is not None, name
    return item


def test_menu_and_quick_actions_open_the_feedback_window(window, qtbot):
    _view, root, _fb, _requests, _wire = window
    items = evaluate(root, "topMenuItems('help').map(function(item) { return item.id })").toVariant()
    assert "menuHelpFeedback" in items
    assert items.index("menuHelpFeedback") == items.index("menuHelpDiagnostics") + 1
    assert [row["id"] for row in quick_actions("feedback", False, False)] == ["feedback"]
    assert [row["id"] for row in quick_actions("segnala", False, False)] == ["feedback"]
    dialog = find(root, "feedbackDialog")
    evaluate(root, "performAction('feedback')")
    qtbot.wait(30)
    assert dialog.property("visible") is True
    evaluate(dialog, "close()")
    qtbot.wait(30)
    evaluate(root, "topMenuItems('help').filter(function(item) { return item.id === 'menuHelpFeedback' })[0].action()")
    qtbot.wait(30)
    assert dialog.property("visible") is True


def test_real_window_review_confirm_success_and_retry(window, qtbot):
    _view, root, fb, _requests, wire = window
    dialog = find(root, "feedbackDialog")
    evaluate(dialog, "open()")
    qtbot.wait(30)
    continue_button = find(dialog, "feedbackContinue")
    message = find(dialog, "feedbackMessage")
    email = find(dialog, "feedbackEmail")
    assert continue_button.property("enabled") is False
    message.setProperty("text", "corto")
    assert continue_button.property("enabled") is False
    message.setProperty("text", MESSAGE + " C:\\Users\\Giulia Rossi\\a.png")
    assert continue_button.property("enabled") is True
    email.setProperty("text", "giulia@")
    assert continue_button.property("enabled") is False
    assert find(dialog, "feedbackEmailError").property("visible") is True
    email.setProperty("text", "giulia@example.com")
    assert continue_button.property("enabled") is True
    evaluate(find(dialog, "feedbackKindProblem"), "clicked()")
    assert fb.kind == "problem"
    assert find(dialog, "feedbackKindProblem").property("checked") is True

    # Step 2: the summary is on screen and nothing has left yet.
    evaluate(continue_button, "clicked()")
    qtbot.wait(30)
    assert fb.step == 2
    assert find(dialog, "feedbackStepLabel").property("text") == "2 di 2 · Controlla cosa parte"
    preview = find(dialog, "feedbackPreviewText").property("text")
    assert "Giulia Rossi" not in preview and "C:\\Users\\[USER]\\a.png" in preview
    assert wire["seen"] == []

    # A failure keeps the text and offers «Riprova».
    wire["reply"] = httpx.Response(503, json={"ok": False, "error": "storage_unavailable"})
    confirm = find(dialog, "feedbackConfirm")
    assert confirm.property("text") == "Conferma e invia"
    evaluate(confirm, "clicked()")
    qtbot.wait(30)
    assert len(wire["seen"]) == 1
    assert confirm.property("text") == "Riprova" and confirm.property("enabled") is True
    assert "salvare il feedback" in find(dialog, "feedbackStatusText").property("text")
    assert fb.message.startswith(MESSAGE)

    # «Riprova» sends the same exact body, which is what the summary showed.
    wire["reply"] = httpx.Response(200, json={"ok": True, "feedback_id": "FB-7K2Q9DXA"})
    evaluate(confirm, "clicked()")
    qtbot.wait(30)
    assert len(wire["seen"]) == 2 and wire["seen"][0].content == wire["seen"][1].content
    sent = json.loads(wire["seen"][1].content)
    assert build_feedback_preview(sent) == preview
    assert sent["kind"] == "problem" and sent["email"] == "giulia@example.com"
    status = find(dialog, "feedbackStatusText").property("text")
    assert "FB-7K2Q9DXA" in status and status.startswith("Grazie! Feedback ricevuto")
    assert confirm.property("visible") is False and fb.canSend is False
    assert find(dialog, "feedbackCopyCode").property("visible") is True
    assert find(dialog, "feedbackBack").property("visible") is False


# ------------------------------------------- 8. minimum width, languages, sizes
def rect(item, root):
    """An item's rectangle in window coordinates; a Popup reports x/y in the overlay, which fills it."""
    if hasattr(item, "mapToItem"):
        point = item.mapToItem(root.contentItem(), QPointF(0, 0))
        return point.x(), point.y(), item.property("width"), item.property("height")
    return item.property("x"), item.property("y"), item.property("width"), item.property("height")


def inside(item, container, root):
    x, y, w, h = rect(item, root)
    cx, cy, cw, ch = rect(container, root) if container is not root else (0, 0, root.width(), root.height())
    return x >= cx - 0.5 and y >= cy - 0.5 and x + w <= cx + cw + 0.5 and y + h <= cy + ch + 0.5


@pytest.mark.parametrize("language,ui_size", [("it", 13), ("en", 13), ("it", 18), ("en", 18)])
def test_window_fits_at_minimum_width_in_both_languages(window, qtbot, language, ui_size):
    view, root, fb, _requests, _wire = window
    view.setUiPreference("language", language)
    view.setUiPreference("appearance", {**view.uiPreferences["appearance"], "ui_size": ui_size})
    root.setWidth(880)
    root.setHeight(620)
    qtbot.wait(30)
    dialog = find(root, "feedbackDialog")
    evaluate(dialog, "open()")
    qtbot.wait(60)
    assert inside(dialog, root, root)
    english = language == "en"
    assert find(dialog, "feedbackTitle").property("text") == ("Send feedback" if english else "Invia feedback")
    for name in ("feedbackKindIdea", "feedbackKindProblem", "feedbackKindOther", "feedbackCancel",
                 "feedbackContinue", "feedbackStepLabel", "feedbackTitle"):
        assert inside(find(dialog, name), dialog, root), name
    assert find(dialog, "feedbackTitle").property("truncated") is False
    assert find(dialog, "feedbackContinue").property("text") == ("Continue" if english else "Continua")
    fb.setMessage(MESSAGE)
    fb.setAttachDetails(True)
    view._connected_value = False
    fb.review()
    qtbot.wait(60)
    assert fb.step == 2
    for name in ("feedbackBack", "feedbackCopyPreview", "feedbackCloseOrCancel", "feedbackConfirm",
                 "feedbackPreviewSize"):
        assert inside(find(dialog, name), dialog, root), name
    confirm = find(dialog, "feedbackConfirm")
    assert confirm.property("text") == ("Confirm and send" if english else "Conferma e invia")
    back, cancel = find(dialog, "feedbackBack"), find(dialog, "feedbackCloseOrCancel")
    assert rect(back, root)[0] + rect(back, root)[2] <= rect(cancel, root)[0]
    preview = find(dialog, "feedbackPreviewText").property("text")
    assert ("service not connected" in preview) if english else ("servizio non connesso" in preview)
