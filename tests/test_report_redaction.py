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


# Invented values with the shape of real tokens (A6, controllo del 17/12): each
# known prefix is hidden in technical blocks and in text a person writes.
KNOWN_TOKEN_CASES = [
    ("kira_usr_", "kira_usr_" + "0123456789abcdef" * 3),
    ("ghp_", "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    ("gho_", "gho_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    ("ghu_", "ghu_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    ("ghs_", "ghs_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    ("ghr_", "ghr_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    ("github_pat_", "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJ"),
    ("glpat-", "glpat-" + "x1Y2z3A4b5C6d7E8f9G0"),
    ("AIza", "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q"),
    ("ya29.", "ya29." + "a0AfH6SMB1c2D3e4F5g6H7i8J9k0L1m2N3o4P5q6R7s8"),
    ("AKIA", "AKIA" + "ABCDEFGHIJKLMNOP"),
    ("ASIA", "ASIA" + "QRSTUVWXYZ234567"),
    ("xoxb-", "xoxb-" + "123456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx"),
    ("xoxp-", "xoxp-" + "123456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx"),
    ("xoxa-", "xoxa-" + "2-123456789012-AbCdEfGhIjKlMnOp"),
    ("xoxr-", "xoxr-" + "123456789012-AbCdEfGhIjKlMnOpQr"),
    ("xoxs-", "xoxs-" + "123456789012-AbCdEfGhIjKlMnOpQr"),
]


@pytest.mark.parametrize(("prefix", "token"), KNOWN_TOKEN_CASES, ids=[case[0] for case in KNOWN_TOKEN_CASES])
def test_tokens_with_a_known_prefix_are_hidden(prefix, token):
    for text in (f"curl -H x {token} fallito", f"https://example.invalid/?k={token}&x=1", f"{token}\n"):
        for redact in (redact_report_text, redact_user_text):
            cleaned = redact(text)
            assert token not in cleaned, (prefix, cleaned)
            assert token[len(prefix):][-12:] not in cleaned, (prefix, cleaned)
            assert "[REDACTED]" in cleaned


@pytest.mark.parametrize("text", [
    "Token Kira Desktop dalla Console (kira_usr_…)",
    "I gettoni di GitHub iniziano con ghp_ o github_pat_, quelli di GitLab con glpat-.",
    "AIza e ya29. sono prefissi di Google; AKIA e ASIA di AWS; xoxb- di Slack.",
    "ASIAN food, AKIAB, ghp_short",
])
def test_the_bare_prefixes_in_prose_stay_readable(text):
    assert redact_report_text(text) == text


@pytest.mark.parametrize(("raw", "expected"), [
    ("mario@pc-di-mario:~/progetto$ ls", "[USER]@[HOST]:~/progetto$ ls"),
    ("root@kira-box:/# whoami", "[USER]@[HOST]:/# whoami"),
    ("(venv) anna.b@WORKSTATION-7:~$ kira", "(venv) [USER]@[HOST]:~$ kira"),
    ("riga 1\nmario@pc:~/x$ make\nriga 3", "riga 1\n[USER]@[HOST]:~/x$ make\nriga 3"),
])
def test_shell_prompts_lose_user_and_machine(raw, expected):
    assert redact_report_text(raw) == expected
    assert redact_user_text(raw) == expected


def test_an_email_followed_by_a_colon_is_not_a_prompt():
    assert redact_user_text("Scrivimi: mario@example.com: grazie") == "Scrivimi: mario@example.com: grazie"


# Revisione indipendente (A6): the small gaps that were left, and the email rule that
# was slow on long texts.
@pytest.mark.parametrize("text", [
    "TOKEN_ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "x_kira_usr_" + "0123456789abcdef" * 3,
    "GH_TOKEN=github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJ",
    "AWS_KEY_AKIAABCDEFGHIJKLMNOP",
    "SLACK_APP_TOKEN=xapp-1-A0123456789-1234567890123-abcdef0123456789abcdef",
    "app di Slack xapp-1-A0123456789-1234567890123-abcdef0123456789abcdef fallita",
])
def test_tokens_glued_to_a_name_and_slack_app_tokens_are_hidden(text):
    body = text.split("_", 1)[-1] if text.startswith(("TOKEN_", "x_", "AWS_KEY_")) else text
    body = body.removesuffix(" fallita")
    for redact in (redact_report_text, redact_user_text):
        cleaned = redact(text)
        assert "[REDACTED]" in cleaned, cleaned
        assert body[-12:] not in cleaned, cleaned


@pytest.mark.parametrize(("raw", "expected"), [
    ("[mario@fedora ~]$ ls", "[[USER]@[HOST] ~]$ ls"),
    ("[root@srv-01 progetto]# make", "[[USER]@[HOST] progetto]# make"),
    ("riga\n[anna.b@WORK-7 x]$ kira", "riga\n[[USER]@[HOST] x]$ kira"),
])
def test_fedora_style_prompts_lose_user_and_machine(raw, expected):
    assert redact_report_text(raw) == expected
    assert redact_user_text(raw) == expected


@pytest.mark.parametrize("text", [
    "pkg @types/node@20:/x",
    "npm i lodash@4.17.21 e @scope/pkg@1.2.3:/dist",
    "[nota: mario@example.com scrive]",
])
def test_package_names_and_notes_are_not_prompts(text):
    assert redact_user_text(text) == text


# Seconda revisione (minore 4): a prompt or a remote path after «/» («ssh://», «./bin/»)
# still loses user and machine; only a package version («@types/node@20:/x») is left.
@pytest.mark.parametrize(("raw", "expected"), [
    ("ssh://mario@pc-di-mario:/srv/x", "ssh://[USER]@[HOST]:/srv/x"),
    ("sftp://mario@nas-casa:/volume1", "sftp://[USER]@[HOST]:/volume1"),
    ("./bin/mario@pc-di-mario:~/x", "./bin/[USER]@[HOST]:~/x"),
    ("scp://anna@192.168.1.10:/backup", "scp://[USER]@[HOST]:/backup"),
    ("rsync -a x mario@10.0.0.7:/backup", "rsync -a x [USER]@[HOST]:/backup"),
])
def test_remote_paths_after_a_slash_lose_user_and_machine(raw, expected):
    assert redact_report_text(raw) == expected
    assert redact_user_text(raw) == expected


# Terza revisione (minore 6): a package tag or a «v» version is not a machine; a host that
# only starts like one still is.
@pytest.mark.parametrize("text", [
    "pkg@latest:/x",
    "npx create-app@next:/tmp",
    "go get github.com/a/b@v1.2.3:/x",
    "pnpm add react@canary:/tmp e vite@nightly:/x",
    "npm i pkg@1.2.3-beta.1:/dist",
])
def test_package_tags_and_v_versions_are_not_prompts(text):
    assert redact_report_text(text) == text
    assert redact_user_text(text) == text


@pytest.mark.parametrize(("raw", "expected"), [
    ("ssh://mario@latest-box:/srv", "ssh://[USER]@[HOST]:/srv"),
    ("mario@v1.example.com:/srv", "[USER]@[HOST]:/srv"),
    ("mario@next-pc:~/x$ ls", "[USER]@[HOST]:~/x$ ls"),
    ("scp://anna@192.168.1.10:/backup", "scp://[USER]@[HOST]:/backup"),
    ("mario@pc-v2:~$ ls", "[USER]@[HOST]:~$ ls"),
])
def test_hosts_that_only_start_like_a_version_or_a_tag_still_lose_user_and_machine(raw, expected):
    assert redact_report_text(raw) == expected
    assert redact_user_text(raw) == expected


def test_a_long_text_is_cleaned_quickly():
    """At least 200,000 characters, the shapes that made the old email rule quadratic."""
    import time

    size = 200_000
    texts = {
        "letters": "a" * size,
        "dashes": "a-" * (size // 2),
        "after an at": "u@" + "h" * size,
        "dots": "a" + ".a" * (size // 2) + "@",
        "slashes and ats": ("/" + "a" * 63 + "@") * (size // 65 + 1),
        "remote paths": ("ssh://u@h" * (size // 9 + 1)),
        "versions and tags": ("/a@v1.2.3-" + "b" * 40 + "latest") * (size // 56 + 1),
        "log": ("riga /home/fixture/x token Bearer abcdefghijkl mario@example.com ok\n" * 3000)[:size],
    }
    for name, text in texts.items():
        assert len(text) >= size
        started = time.perf_counter()
        redact_report_text(text)
        elapsed = time.perf_counter() - started
        assert elapsed < 3.0, f"{name}: {elapsed:.1f} s"


def test_long_addresses_are_still_hidden():
    local = "nome.cognome+etichetta-" * 4  # longer than any real local part
    cleaned = redact_report_text(f"scrivi a {local}x@posta.example.com subito")
    assert "posta.example.com" not in cleaned and "[EMAIL]" in cleaned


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
