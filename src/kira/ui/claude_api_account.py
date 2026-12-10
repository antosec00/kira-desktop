"""Settings → Connections → Claude API: which credential is used, the saved key, the models found.

The key never comes back from the service: the panel only knows whether one is saved
and which credential the requests use (Kira's key, ``ANTHROPIC_API_KEY`` or the sign-in
of ``ant auth login``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal, Slot

from kira.backends.claude_api import BACKEND, KEYS_URL, NO_CREDENTIAL
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property
from kira.ui.service_errors import claude_api_error_summary, service_error_text

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]


def credential_text(credential: str) -> str:
    """Which credential the requests use, in the interface language (never the credential)."""
    return {
        "saved_key": tr("In uso: la chiave salvata in Kira."),
        "environment_key": tr("In uso: la chiave della variabile ANTHROPIC_API_KEY."),
        "environment_token": tr("In uso: il token della variabile ANTHROPIC_AUTH_TOKEN."),
        "profile": tr("In uso: l’accesso fatto con ant auth login."),
        "invalid_profile": tr("Il profilo di accesso di Anthropic non si legge: ripeti ant auth login o salva una chiave."),
    }.get(credential, tr("Non configurato: salva una chiave qui sotto o accedi con ant auth login."))


class ClaudeApiAccountController(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._busy = False
        self._credential = "none"
        self._api_key_configured = False
        self._library = True
        self._loaded = False
        self._error = ""
        self._generation = 0
        workspace.client.disconnected.connect(self.close)

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @qt_property(str, notify=changed)
    def credential(self) -> str:
        return self._credential

    @qt_property(bool, notify=changed)
    def configured(self) -> bool:
        return self._credential not in {"none", "invalid_profile"}

    @qt_property(bool, notify=changed)
    def apiKeyConfigured(self) -> bool:
        return self._api_key_configured

    @qt_property(bool, notify=changed)
    def libraryAvailable(self) -> bool:
        return self._library

    @qt_property(str, notify=changed)
    def keysUrl(self) -> str:
        return KEYS_URL

    @qt_property(str, notify=changed)
    def statusText(self) -> str:
        """The credential in use, then the models found or the catalog's error."""
        if self._error:
            return self._error
        if not self._loaded:
            return ""
        if not self._library:
            return str(claude_api_error_summary("CLAUDE_API_LIBRARY_MISSING"))
        parts = [credential_text(self._credential)]
        catalog = self.workspace.provider_catalog(BACKEND)
        if self.configured and isinstance(catalog, dict) and catalog.get("disabled") is not True:
            if catalog.get("available"):
                count = len(catalog.get("models") or [])
                parts.append(tr("{count} modelli trovati.", count=str(count)))
            elif catalog.get("error_code") not in {None, NO_CREDENTIAL}:
                parts.append(str(claude_api_error_summary(catalog.get("error_code"), catalog)
                                 or catalog.get("error") or ""))
        return " ".join(part for part in parts if part)

    def _apply(self, result: Json) -> None:
        credential = result.get("credential")
        self._credential = credential if isinstance(credential, str) else "none"
        self._api_key_configured = result.get("api_key_configured") is True
        self._library = result.get("library") is not False
        self._loaded = True
        self.changed.emit()

    def _request(self, params: Json, *, saved: bool) -> None:
        if self._busy or not self.workspace.connected:
            return
        self._busy = True
        self._error = ""
        generation = self._generation
        self.changed.emit()

        def done(result: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            self._apply(result)
            if saved:
                self.workspace._catalogs.pop(BACKEND, None)
                if self.workspace.settings.get("claude_api_enabled") is True:
                    self.workspace.discover(BACKEND)

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            self._error = service_error_text(error, tr("Operazione non riuscita."))
            self.changed.emit()

        self.workspace.client.request("backend.account", {"backend": BACKEND, **params}, done, failed)

    @Slot()
    def refresh(self) -> None:
        self._request({"action": "status"}, saved=False)

    @Slot(str)
    def saveKey(self, api_key: str) -> None:
        if api_key.strip():
            self._request({"action": "configure", "api_key": api_key.strip()}, saved=True)

    @Slot()
    def removeKey(self) -> None:
        self._request({"action": "logout"}, saved=True)

    @Slot()
    def close(self) -> None:
        self._generation += 1
        self._busy = False
        self._error = ""
        self.changed.emit()
