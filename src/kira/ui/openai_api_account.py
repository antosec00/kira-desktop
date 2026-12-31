"""Desktop controls for the personal OpenAI API credential, independent of ChatGPT."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal, Slot

from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
BACKEND = "openai_api"


class OpenAIApiAccountController(QObject):
    changed = Signal()
    credentialChanged = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self.generation = 0
        self._source = ""
        self._action = ""
        self._failed = False
        self._checked_count: int | None = None
        workspace.client.disconnected.connect(self.close)

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return bool(self._action)

    @qt_property(bool, notify=changed)
    def configured(self) -> bool:
        return self._source in {"saved", "environment"}

    @qt_property(bool, notify=changed)
    def saved(self) -> bool:
        return self._source == "saved"

    @qt_property(bool, notify=changed)
    def failed(self) -> bool:
        return self._failed

    @qt_property(str, notify=changed)
    def statusText(self) -> str:
        if self.busy:
            return tr("Operazione in corso…")
        if self._failed:
            return tr("Operazione non riuscita. Controlla la connessione e i permessi della chiave OpenAI.")
        if self._checked_count is not None:
            return tr("Connessione verificata. Modelli nel catalogo: {count}.", count=self._checked_count)
        if self._source == "environment":
            return tr("In uso la variabile OPENAI_API_KEY.")
        if self.saved:
            return tr("In uso la chiave OpenAI salvata in Kira.")
        return tr("Inserisci una chiave o imposta OPENAI_API_KEY prima di avviare Kira.")

    def _request(self, action: str, **fields: str) -> None:
        if self.busy or not self.workspace.connected or not self.workspace.isProviderEnabled(BACKEND):
            return
        self._action = action
        self._failed = False
        self._checked_count = None
        generation = self.generation
        self.changed.emit()

        def failed(_error: Json) -> None:
            if generation != self.generation:
                return
            # A provider diagnostic could quote part of the credential.
            self._action = ""
            self._failed = True
            self.changed.emit()

        def done(result: Json) -> None:
            if generation != self.generation:
                return
            account = result.get("account", result)
            if not isinstance(account, dict):
                failed({})
                return
            self._action = ""
            source = account.get("source")
            self._source = source if source in ("saved", "environment") else "none"
            if action == "check":
                count = account.get("model_count")
                if account.get("checked") is True and type(count) is int and count >= 0:
                    self._checked_count = count
                else:
                    self._failed = True
            if action in ("configure", "logout"):
                # Replacing a key can change the catalog even if the source stays "saved".
                self._invalidate()
                self.credentialChanged.emit()
                self.workspace.discover(BACKEND)
            self.changed.emit()

        self.workspace.client.request("backend.account", {"backend": BACKEND, "action": action, **fields},
                                      done, failed)

    def _invalidate(self) -> None:
        self.generation += 1
        self.workspace._catalog_pending.discard((BACKEND, ""))
        self.workspace._catalogs.pop(BACKEND, None)
        self.workspace.changed.emit()

    @Slot()
    def refresh(self) -> None:
        self._request("status")

    @Slot(str)
    def saveKey(self, key: str) -> None:
        if key.strip():
            self._request("configure", api_key=key.strip())

    @Slot()
    def removeKey(self) -> None:
        if self.saved:
            self._request("logout")

    @Slot()
    def check(self) -> None:
        if self.configured:
            self._request("check")

    @Slot()
    def close(self) -> None:
        self._source = self._action = ""
        self._failed = False
        self._checked_count = None
        self._invalidate()
        self.changed.emit()
