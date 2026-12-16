"""One rule for user names in reports and feedback, and receipts only for saved reports."""

import json

import httpx
import pytest

from kira.ui import releases as releases_module
from kira.ui.releases import UpdateError, redact_report_text, redact_user_text

# The same cases give the same result in the telemetry service (USER_PATH_RULES and
# EMAIL_IN_TEXT_RULE in kira-telemetry-worker/src/worker.js), checked once by hand
# with node on 2026-12-01. Keep both rules equal when changing either one.
PATH_CASES = [
    (r"C:\Users\Mario Rossi\Documents\x.txt", r"C:\Users\[USER]\Documents\x.txt"),
    (r"C:\Users\José\AppData", r"C:\Users\[USER]\AppData"),
    (json.dumps({"p": "C:\\Users\\mario\\AppData"}), '{"p": "C:\\\\Users\\\\[USER]\\\\AppData"}'),
    (json.dumps({"p": "C:\\Users\\José\\x"}), '{"p": "C:\\\\Users\\\\[USER]\\\\x"}'),
    (json.dumps({"p": "C:\\Users\\José\\x"}, ensure_ascii=False), '{"p": "C:\\\\Users\\\\[USER]\\\\x"}'),
    ("C:/Users/mario/x", "C:/Users/[USER]/x"),
    (r"c:\users\Bob\x", r"c:\users\[USER]\x"),
    ("/mnt/c/Users/Mario Rossi/x", "/mnt/c/Users/[USER]/x"),
    ("/Users/anna/Library", "/Users/[USER]/Library"),
    ("x/Users/bob", "x/Users/bob"),
    ("/home/fixture/projects", "/home/[USER]/projects"),
    ("/var/home/zz y", "/var/home/[USER] y"),
    (r"\\wsl$\Ubuntu\home\fixture\x", r"\\wsl$\Ubuntu\home\[USER]\x"),
    ("Errore: C:\\Users\\Ünal\\file\nriga 2 /home/a.b-c/x", "Errore: C:\\Users\\[USER]\\file\nriga 2 /home/[USER]/x"),
]


@pytest.mark.parametrize(("raw", "expected"), PATH_CASES)
def test_user_names_in_paths_are_removed_like_the_service(raw, expected):
    assert redact_report_text(raw) == expected
    assert redact_user_text(raw) == expected


def test_technical_blocks_lose_emails_but_user_text_keeps_them():
    text = "Scrivimi a mario.rossi@example.com, token Bearer abcdefghijklmnop e sk-abcdefghijklmnopqrstu"
    technical = redact_report_text(text)
    assert "mario.rossi@example.com" not in technical and "[EMAIL]" in technical
    assert "abcdefghijklmnop" not in technical and "sk-abc" not in technical
    written = redact_user_text(text)
    assert "mario.rossi@example.com" in written
    assert "abcdefghijklmnop" not in written and "sk-abc" not in written


def report(handler, tmp_path):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return releases_module.submit_diagnostic_report(
            payload_text="Errore C:\\Users\\Mario Rossi\\x scrivi a a@b.example", kind="package",
            data_dir=tmp_path, client=client)


@pytest.mark.parametrize("reply", [
    httpx.Response(503, json={"ok": False, "error": "storage_unavailable"}),
    httpx.Response(200, json={"ok": "true", "report_id": "KIRA-ABC123"}),
    httpx.Response(200, json={"ok": False, "report_id": "KIRA-ABC123"}),
    httpx.Response(200, json={"report_id": "KIRA-ABC123"}),
    httpx.Response(200, json={"service": "kira-desktop-telemetry"}),
    httpx.Response(200, text="<html>not json</html>"),
    httpx.Response(200, json=["KIRA-ABC123"]),
])
def test_report_receipt_needs_a_true_ok_from_the_service(tmp_path, reply):
    with pytest.raises(UpdateError):
        report(lambda request: reply, tmp_path)


def test_report_sends_redacted_text_and_no_ping(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "report_id": "KIRA-ABC123"})

    assert report(handler, tmp_path) == "KIRA-ABC123"
    # Sending a report never counts the installation: only /v1/diagnostics is called.
    assert [request.url.path for request in seen] == ["/v1/diagnostics"]
    body = json.loads(seen[0].content)
    assert "Mario" not in body["redacted_payload"] and "a@b.example" not in body["redacted_payload"]
    assert "[USER]" in body["redacted_payload"] and "[EMAIL]" in body["redacted_payload"]


def test_unsaved_report_message_is_clear(tmp_path):
    with pytest.raises(UpdateError, match="non ha salvato"):
        report(lambda request: httpx.Response(503, json={"ok": False, "error": "storage_unavailable"}), tmp_path)


class InlineThread:
    def __init__(self, target, name=None, daemon=None):
        self.target = target

    def start(self):
        self.target()


def test_error_report_from_the_chat_never_pings_with_statistics_off(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent

    import kira.ui.controller as controller_module
    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "report_id": "KIRA-ABC123"})

    # Never the real service, even if the replacement below stopped taking.
    monkeypatch.setenv("KIRA_TELEMETRY_URL", "https://telemetry.invalid")
    monkeypatch.setattr(releases_module, "http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(controller_module.threading, "Thread", InlineThread)
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: None)
    try:
        view.setUiPreference("anonymous_telemetry", False)
        view._project = {"id": "project", "name": "P", "root": str(tmp_path), "permission": "read_only"}
        view._session = {"id": "chat", "project_id": "project", "backend": "codex", "model": "m", "settings": {}}
        view._backend, view._model = "codex", "m"
        view._runs = {"run": {"id": "run", "project_id": "project", "session_id": "chat", "prompt": "p",
                              "state": "failed", "error": "Errore in C:\\Users\\Mario Rossi\\x",
                              "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:00:01Z"}}
        assert view.runFailure["visible"] is True
        view.sendRunErrorReport()
        assert seen == ["/v1/diagnostics"]
        assert view.runFailure["reportedCode"] == "KIRA-ABC123"
    finally:
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
