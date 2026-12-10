"""Settings → Connections: the address, key and context window of the OpenAI-compatible endpoint."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal, Slot

from kira.backends.openai_endpoint import BACKEND, DEFAULT_BASE_URL
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]


class EndpointAccountController(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._busy = False
        self._base_url = DEFAULT_BASE_URL
        self._api_key_configured = False
        self._context_window = 0
        self._error = ""
        self._saved = False
        self._generation = 0
        workspace.client.disconnected.connect(self.close)

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @qt_property(str, notify=changed)
    def baseUrl(self) -> str:
        return self._base_url

    @qt_property(str, notify=changed)
    def defaultBaseUrl(self) -> str:
        return DEFAULT_BASE_URL

    @qt_property(bool, notify=changed)
    def apiKeyConfigured(self) -> bool:
        return self._api_key_configured

    @qt_property(int, notify=changed)
    def contextWindow(self) -> int:
        return self._context_window

    @qt_property(str, notify=changed)
    def error(self) -> str:
        return self._error

    @qt_property(str, notify=changed)
    def statusText(self) -> str:
        if self._error:
            return self._error
        key = (tr("chiave salvata") if self._api_key_configured else tr("senza chiave"))
        if self._saved:
            return tr("Endpoint salvato: {url}, {key}. Aggiorna il catalogo dei modelli.",
                      url=self._base_url, key=key)
        return tr("Indirizzo: {url}, {key}.", url=self._base_url, key=key)

    def _apply(self, result: Json) -> None:
        url = result.get("base_url")
        self._base_url = url if isinstance(url, str) and url else DEFAULT_BASE_URL
        self._api_key_configured = result.get("api_key_configured") is True
        window = result.get("context_window")
        self._context_window = window if type(window) is int and window > 0 else 0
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
            self._saved = saved
            self._apply(result)
            if saved:
                self.workspace._catalogs.pop(BACKEND, None)
                self.workspace.discover(BACKEND)

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            self._error = str(error.get("message", tr("Errore")))
            self.changed.emit()

        self.workspace.client.request("backend.account", {"backend": BACKEND, **params}, done, failed)

    @Slot()
    def refresh(self) -> None:
        self._request({"action": "status"}, saved=False)

    @Slot(str, str, int)
    def configure(self, base_url: str, api_key: str, context_window: int) -> None:
        """Save the endpoint; an empty key keeps the saved one, a window of 0 is read from the server."""
        self._request({"action": "configure", "url": base_url.strip() or DEFAULT_BASE_URL,
                       "api_key": api_key, "context_window": max(0, int(context_window))}, saved=True)

    @Slot()
    def clearKey(self) -> None:
        self._request({"action": "logout"}, saved=True)

    @Slot()
    def close(self) -> None:
        self._generation += 1
        self._busy = False
        self._error = ""
        self.changed.emit()
