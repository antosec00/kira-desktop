"""«Aiuto → Invia feedback…»: an idea, a problem or anything else, sent only after review.

The window has two steps. The person writes, then reads the exact summary of what
will be sent and presses «Conferma e invia». Nothing leaves before that press, and
what leaves is the body the summary was built from. Feedback goes straight from the
interface to the Kira Desktop reporting service (POST /v1/feedback), independent of
the «Statistiche anonime» option: it never counts the installation.

The text stays in memory while the app is open, so closing the window by mistake
does not lose it; it is cleared after a successful send and never written to disk.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from kira import __version__
from kira.ui.i18n import locale
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property
# Sent through kira.ui.releases by its module name: a test replaces the one name used.
from kira.ui import releases
from kira.ui.releases import FEEDBACK_MAX_BODY_BYTES, detect_os_platform, feedback_body_bytes, redact_report_text, redact_user_text

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]

KINDS = ("idea", "problem", "other")
MESSAGE_MIN_CHARS = 10
MESSAGE_MAX_CHARS = 4000
EMAIL_MAX_CHARS = 254
DETAILS_MAX_BYTES = 16 * 1024
DIAGNOSTICS_TIMEOUT_MS = 8000
PRIVACY_URLS = {
    "it": "https://kiradesktop.com/privacy#feedback-app",
    "en": "https://kiradesktop.com/en/privacy#app-feedback",
}
OS_LABELS = {"windows": "Windows", "linux": "Linux", "wsl2": "WSL2", "macos": "macOS"}
_CONTROL_OR_SPACE = re.compile(r"[\s\x00-\x1f\x7f]")


def normalize_email(raw: Any) -> tuple[bool, str]:
    """Empty, or a plausible address: the same rule as the service (normalizeFeedbackEmail)."""
    if raw is None:
        return True, ""
    if not isinstance(raw, str):
        return False, ""
    email = raw.strip()
    if not email:
        return True, ""
    if len(email) > EMAIL_MAX_CHARS or _CONTROL_OR_SPACE.search(email):
        return False, ""
    parts = email.split("@")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False, ""
    domain = parts[1]
    if "." not in domain or domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False, ""
    return True, email


def clean_message(raw: str) -> str:
    """What is sent of the written text: credentials and personal paths removed, emails kept."""
    return redact_user_text(str(raw or "")).strip()


def message_problem(message: str) -> str:
    """'' when the cleaned message may be sent, else 'short' or 'long'."""
    if len(message) < MESSAGE_MIN_CHARS:
        return "short"
    if len(message) > MESSAGE_MAX_CHARS:
        return "long"
    return ""


def cut_utf8(text: str, max_bytes: int) -> str:
    """At most max_bytes of UTF-8, ending with «[…tagliato]» when something was cut."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    marker = "\n" + str(tr("[…tagliato]"))
    budget = max(0, max_bytes - len(marker.encode("utf-8")))
    return raw[:budget].decode("utf-8", "ignore").rstrip() + marker


def build_details(*, backend: str = "", model: str = "", last_error: str = "",
                  diagnostics: Json | None = None, service_connected: bool = True) -> str:
    """The technical block, already cleaned (paths, credentials, emails) and within 16 KB."""
    lines: list[str] = []
    provider = f"{backend} ({model})" if backend and model else (backend or model)
    lines.append(str(tr("Provider: {provider}", provider=provider or "—")))
    error = str(last_error or "").strip()
    if error:
        lines.append(str(tr("Ultimo errore della chat:")))
        lines.extend("  " + line for line in error.splitlines())
    else:
        lines.append(str(tr("Ultimo errore della chat: nessuno")))
    if diagnostics:
        lines.append(str(tr("Diagnostica:")))
        lines.append(json.dumps(diagnostics, ensure_ascii=False, indent=2, default=str))
    elif not service_connected:
        lines.append(str(tr("Diagnostica non disponibile: servizio non connesso")))
    else:
        lines.append(str(tr("Diagnostica non disponibile")))
    return cut_utf8(redact_report_text("\n".join(lines)).strip(), DETAILS_MAX_BYTES)


def build_feedback_body(*, kind: str, message: str, email: str, details: str, installation_id: str,
                        version: str = __version__, os_name: str = "", install: str = "",
                        language: str = "it") -> Json:
    """The JSON body, with details cut further if the whole body would pass 24 KB."""
    body: Json = {
        "installation_id": installation_id,
        "version": version,
        "os": os_name,
        "install_kind": install,
        "language": language if language in PRIVACY_URLS else "it",
        "kind": kind,
        "message": message,
        "email": email,
        "details": details,
    }
    budget = len(details.encode("utf-8"))
    while body["details"] and len(feedback_body_bytes(body)) > FEEDBACK_MAX_BODY_BYTES:
        # JSON escaping can make details larger on the wire than in UTF-8: scale the
        # budget by the room left for them, then trim a little more until it fits.
        encoded = len(json.dumps(body["details"], ensure_ascii=False).encode("utf-8"))
        room = FEEDBACK_MAX_BODY_BYTES - (len(feedback_body_bytes(body)) - encoded)
        budget = min(budget - 64, int(budget * room / max(1, encoded)) - 64)
        body["details"] = cut_utf8(details, budget) if budget > 64 else ""
    return body


def kind_label(kind: str) -> str:
    return str({"idea": tr("Idea"), "problem": tr("Problema"), "other": tr("Altro")}.get(kind, kind))


def build_feedback_preview(body: Json) -> str:
    """The summary shown before sending: every field of the body, verbatim."""
    lines = [
        str(tr("Feedback · {kind}", kind=kind_label(str(body["kind"])))),
        str(tr("Versione di Kira: {version} · Sistema: {os} · Installazione: {install} · Lingua: {language}",
               version=body["version"], os=body["os"], install=body["install_kind"], language=body["language"])),
        str(tr("ID installazione: {id}", id=body["installation_id"])),
        (str(tr("Email per la risposta: {email}", email=body["email"])) if body["email"]
         else str(tr("Email per la risposta: nessuna (feedback anonimo)"))),
        "",
        str(tr("Messaggio")),
        str(body["message"]),
        "",
    ]
    if body["details"]:
        lines += [str(tr("Dettagli tecnici (allegati su tua richiesta)")), str(body["details"])]
    else:
        lines.append(str(tr("Dettagli tecnici: non allegati")))
    return "\n".join(lines)


class Feedback(QObject):
    """The two-step feedback window's state; exposed to QML as `feedback`."""

    changed = Signal()
    _finished = Signal(object)

    def __init__(self, workspace: Workspace, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._workspace = workspace
        self._kind = "idea"
        self._message = ""
        self._email = ""
        self._attach = False
        self._step = 1
        self._preparing = False
        self._generation = 0
        self._body: Json | None = None
        self._preview = ""
        self._sending = False
        self._receipt = ""
        self._error = ""
        self._os = detect_os_platform()
        self._finished.connect(self._on_finished)
        self._diagnostics_timer = QTimer(self)
        self._diagnostics_timer.setSingleShot(True)
        self._diagnostics_timer.setInterval(DIAGNOSTICS_TIMEOUT_MS)
        self._diagnostics_timer.timeout.connect(self._diagnostics_timed_out)

    # ------------------------------------------------------------------ state
    def _language(self) -> str:
        language = str(self._workspace.uiPreferences.get("language", "it"))
        return language if language in PRIVACY_URLS else "it"

    def _cleaned(self) -> str:
        return clean_message(self._message)

    @qt_property(str, notify=changed)
    def kind(self) -> str:
        return self._kind

    @qt_property(str, notify=changed)
    def message(self) -> str:
        return self._message

    @qt_property(str, notify=changed)
    def email(self) -> str:
        return self._email

    @qt_property(bool, notify=changed)
    def emailValid(self) -> bool:
        return normalize_email(self._email)[0]

    @qt_property(bool, notify=changed)
    def attachDetails(self) -> bool:
        return self._attach

    @qt_property(int, notify=changed)
    def messageLength(self) -> int:
        return len(self._message.strip())

    @qt_property(bool, notify=changed)
    def messageTooLong(self) -> bool:
        return message_problem(self._cleaned()) == "long"

    @qt_property(str, notify=changed)
    def counterText(self) -> str:
        return f"{locale().toString(self.messageLength)} / {locale().toString(MESSAGE_MAX_CHARS)}"

    @qt_property(bool, notify=changed)
    def canContinue(self) -> bool:
        return (self._kind in KINDS and not message_problem(self._cleaned()) and self.emailValid
                and not self._preparing and not self._sending)

    @qt_property(int, notify=changed)
    def step(self) -> int:
        return self._step

    @qt_property(bool, notify=changed)
    def preparing(self) -> bool:
        return self._preparing

    @qt_property(str, notify=changed)
    def preview(self) -> str:
        return self._preview

    @qt_property(int, notify=changed)
    def previewBytes(self) -> int:
        return len(feedback_body_bytes(self._body)) if self._body else 0

    @qt_property(str, notify=changed)
    def previewSizeText(self) -> str:
        size = locale().toString(self.previewBytes / 1024, "f", 1)
        return str(tr("{size} KB su un massimo di 24 KB · Non partono file, chat, progetti né credenziali.",
                      size=size))

    @qt_property(bool, notify=changed)
    def sending(self) -> bool:
        return self._sending

    @qt_property(str, notify=changed)
    def receiptCode(self) -> str:
        return self._receipt

    @qt_property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @qt_property(bool, notify=changed)
    def canSend(self) -> bool:
        return self._step == 2 and self._body is not None and not self._sending and not self._receipt

    @qt_property(str, notify=changed)
    def versionText(self) -> str:
        return __version__

    @qt_property(str, notify=changed)
    def osLabel(self) -> str:
        return OS_LABELS.get(self._os, self._os)

    @qt_property(str, notify=changed)
    def privacyUrl(self) -> str:
        return PRIVACY_URLS[self._language()]

    # ---------------------------------------------------------------- editing
    def _edit(self) -> None:
        # Any change after a review needs a new summary.
        self._body = None
        self._preview = ""
        self.changed.emit()

    @Slot(str)
    def setKind(self, kind: str) -> None:
        if kind in KINDS and kind != self._kind and not self._sending:
            self._kind = kind
            self._edit()

    @Slot(str)
    def setMessage(self, text: str) -> None:
        if text != self._message and not self._sending:
            self._message = str(text)
            self._edit()

    @Slot(str)
    def setEmail(self, text: str) -> None:
        if text != self._email and not self._sending:
            self._email = str(text)
            self._edit()

    @Slot(bool)
    def setAttachDetails(self, attach: bool) -> None:
        if bool(attach) != self._attach and not self._sending:
            self._attach = bool(attach)
            self._edit()

    # ------------------------------------------------------------------ steps
    @Slot()
    def opened(self) -> None:
        """A new window after a successful send starts empty; otherwise the text is kept."""
        if self._receipt:
            self.reset()
        elif not self._sending:
            self._step = 1
            self._error = ""
            self.changed.emit()

    @Slot()
    def reset(self) -> None:
        self._generation += 1
        self._diagnostics_timer.stop()
        self._kind, self._message, self._email, self._attach = "idea", "", "", False
        self._step, self._preparing, self._body, self._preview = 1, False, None, ""
        self._sending, self._receipt, self._error = False, "", ""
        self.changed.emit()

    @Slot()
    def back(self) -> None:
        if not self._sending:
            self._step = 1
            self._error = ""
            self.changed.emit()

    @Slot()
    def review(self) -> None:
        """Build the summary; with details, read the local diagnostics first."""
        if not self.canContinue:
            return
        self._error = ""
        self._generation += 1
        generation = self._generation
        workspace = self._workspace
        if not self._attach:
            self._show_review(None, connected=True)
            return
        if not workspace.connected:
            self._show_review(None, connected=False)
            return
        self._preparing = True
        self.changed.emit()
        self._diagnostics_timer.start()

        def done(result: Json) -> None:
            if generation == self._generation and self._preparing:
                self._show_review(result if isinstance(result, dict) else None, connected=True)

        def failed(_error: Json) -> None:
            if generation == self._generation and self._preparing:
                self._show_review(None, connected=True)

        workspace.client.request("system.diagnostics", {}, done, failed)

    @Slot()
    def _diagnostics_timed_out(self) -> None:
        if self._preparing:
            self._show_review(None, connected=self._workspace.connected)

    def _show_review(self, diagnostics: Json | None, *, connected: bool) -> None:
        self._diagnostics_timer.stop()
        self._preparing = False
        workspace = self._workspace
        details = ""
        if self._attach:
            failure = workspace.runFailure
            last_error = str(failure.get("reportPreview") or "") if failure.get("visible") else ""
            details = build_details(backend=str(workspace.backend or ""), model=str(workspace._model or ""),
                                    last_error=last_error, diagnostics=diagnostics, service_connected=connected)
        ok, email = normalize_email(self._email)
        self._body = build_feedback_body(
            kind=self._kind, message=self._cleaned(), email=email if ok else "", details=details,
            installation_id=workspace._installation_id(), os_name=self._os, install=releases.install_kind()[0],
            language=self._language())
        self._preview = build_feedback_preview(self._body)
        self._step = 2
        self.changed.emit()

    # ------------------------------------------------------------------- send
    @Slot()
    def send(self) -> None:
        """Send exactly the reviewed body; only «Conferma e invia» and «Riprova» call this."""
        if not self.canSend or self._body is None:
            return
        body = dict(self._body)
        self._sending = True
        self._error = ""
        self.changed.emit()

        def work() -> None:
            try:
                outcome: tuple[bool, str] = (True, releases.submit_feedback(body))
            except Exception as error:  # noqa: BLE001 - every failure keeps the text for another try
                outcome = (False, str(error) or str(tr("Invio non riuscito.")))
            with contextlib.suppress(RuntimeError):
                self._finished.emit(outcome)

        threading.Thread(target=work, name="kira-feedback", daemon=True).start()

    @Slot(object)
    def _on_finished(self, outcome: tuple[bool, str]) -> None:
        self._sending = False
        ok, text = outcome
        if ok:
            self._receipt = text
            # The written text is cleared only now; the summary stays on screen.
            self._kind, self._message, self._email, self._attach = "idea", "", "", False
        else:
            self._error = text
        self.changed.emit()

    # ------------------------------------------------------------------ extras
    @Slot()
    def copyPreview(self) -> None:
        if self._preview:
            QGuiApplication.clipboard().setText(self._preview)

    @Slot()
    def copyCode(self) -> None:
        if self._receipt:
            QGuiApplication.clipboard().setText(self._receipt)

    @Slot()
    def openPrivacy(self) -> None:
        self._workspace.browser.open(self.privacyUrl, lambda _result: None)
