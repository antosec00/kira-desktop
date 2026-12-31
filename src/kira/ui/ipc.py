"""Non-blocking Qt transport for Kira's private local IPC protocol."""

import json
import logging
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtNetwork import QAbstractSocket, QLocalSocket, QTcpSocket

from kira.ui.presentation import tr
from kira.ui.service_errors import service_error_text

from kira import __version__
from kira.domain import ipc
from kira.domain.catalog_pages import CatalogPages
from kira.domain.contracts import IPC_VERSION, MAX_FRAME_BYTES, KiraError

Json = dict[str, Any]
Callback = Callable[[Json], None]
LOGGER = logging.getLogger(__name__)
NOTIFICATIONS = ("browser_event", "team_event", "event")


class IncompatibleFrame(ValueError):
    """A well-formed frame from a service speaking another IPC version."""


def parse_frame(line: bytes) -> Json:
    """Validate one frame completely before any interface code sees it."""
    message = json.loads(line)
    if not isinstance(message, dict) or type(message.get("version")) is not int:
        raise ValueError("Invalid envelope")
    if message["version"] != IPC_VERSION:
        raise IncompatibleFrame("Incompatible IPC version")
    for key in NOTIFICATIONS:
        if key in message:
            if not isinstance(message[key], dict):
                raise ValueError("Invalid notification")
            return message
    if not isinstance(message.get("error", {}), dict) or not isinstance(message.get("result", {}), dict):
        raise ValueError("Invalid response")
    return message


class LocalClient(QObject):
    ready = Signal()
    disconnected = Signal()
    eventReceived = Signal(dict)
    # Around the frames of one read: a burst of events can be applied before views refresh.
    deliveryStarted = Signal()
    deliveryFinished = Signal()
    teamEvent = Signal(dict)
    browserEventReceived = Signal(dict)
    problem = Signal(object)

    def __init__(self, socket_path: str, parent: QObject | None = None):
        super().__init__(parent)
        self.socket_path = socket_path
        self.socket: QLocalSocket | QTcpSocket = (
            QTcpSocket(self) if ipc.tcp_transport() else QLocalSocket(self)
        )
        # The secret read with the loopback endpoint; empty on a Unix socket.
        self._token = ""
        # Requests that must not leave the interface (a provider that is off): the
        # check returns the refusal to give the caller, or None to send the request.
        self.guard: Callable[[str, Json], Json | None] | None = None
        self.socket.setReadBufferSize(MAX_FRAME_BYTES + 1)
        self.socket.connected.connect(self._authenticate)
        self.socket.readyRead.connect(self._read)
        self.socket.disconnected.connect(self._disconnected)
        self.socket.errorOccurred.connect(self._error)
        self._buffer = bytearray()
        self._pending: dict[str, tuple[Callback, Callback | None]] = {}
        # Frames already buffered from a closed connection are never delivered.
        self._connection = 0
        self.compatible = False
        self.hello: Json = {}
        self.incompatible = False
        self._retry = QTimer(self)
        self._retry.setInterval(1800)
        self._retry.timeout.connect(self.connect_service)

    @Slot()
    def connect_service(self) -> None:
        if self.incompatible:
            return
        if isinstance(self.socket, QTcpSocket):
            if self.socket.state() != QAbstractSocket.SocketState.UnconnectedState:
                return
            self._buffer.clear()
            try:
                # Read again at every attempt: a restarted service listens on
                # another port with another secret.
                host, port, self._token = ipc.read_endpoint(Path(self.socket_path))
                self.socket.connectToHost(host, port)
            except (OSError, ValueError):
                if not self.compatible and not self.incompatible:
                    self.problem.emit(tr("In attesa del servizio locale…"))
            self._retry.start()
            return
        if self.socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            return
        self._buffer.clear()
        self.socket.connectToServer(self.socket_path)
        self._retry.start()

    def _refuse_incompatible(self) -> None:
        """Another version needs user action; reconnecting in a loop cannot fix it."""
        self.incompatible = True
        self._retry.stop()
        self.problem.emit(
            tr("Servizio incompatibile. Attendi la fine dei lavori, arresta il servizio "
               "e riapri Kira dopo l'aggiornamento.")
        )
        self.socket.abort()

    @Slot()
    def _authenticate(self) -> None:
        """Present the loopback secret before the handshake; a Unix socket needs none."""
        if isinstance(self.socket, QTcpSocket):
            try:
                ipc.verify_tcp_peer(self.socket.localPort(), self.socket.peerPort())
            except OSError:
                self.socket.abort()
                return
            if not self._token:
                self._refuse_incompatible()
                return
        if not self._token:
            self._hello()
            return

        def refused(error: Json) -> None:
            if error.get("code") == "DISCONNECTED":
                return
            # The service restarted after the endpoint was read: the next
            # attempt reads the new secret. This is not another version.
            if not self.incompatible:
                self.problem.emit(tr("In attesa del servizio locale…"))
            self.socket.abort()

        self.request(ipc.AUTH_METHOD, {"token": self._token}, lambda _result: self._hello(),
                     refused, handshake=True)

    def _hello(self) -> None:
        def checked(result: Json) -> None:
            if result.get("version") != IPC_VERSION or result.get("app_version") != __version__:
                self._refuse_incompatible()
                return
            self.compatible = True
            # The service's process (pid and start time) for the last resort on quitting.
            self.hello = dict(result)
            self._retry.stop()
            # A window is connected: «kira update» leaves the update to it.
            self.request("client.identify", {"kind": "window"}, lambda _result: None, lambda _error: None)
            self.ready.emit()

        self.request("hello", {}, checked, self._hello_error, handshake=True)

    def _hello_error(self, error: Json) -> None:
        if error.get("code") == "DISCONNECTED":
            return
        self.incompatible = True
        self._retry.stop()
        self.problem.emit(str(error.get("message", tr("Handshake non riuscito"))))
        self.socket.abort()

    def request(
        self,
        method: str,
        params: Json,
        callback: Callback,
        failed: Callback | None = None,
        *,
        handshake: bool = False,
    ) -> bool:
        if not self.compatible and not handshake:
            error = {"code": "DISCONNECTED", "message": tr("Connessione al servizio in corso.")}
            if failed:
                failed(error)
            else:
                self.problem.emit(error["message"])
            return False
        refusal = self.guard(method, params) if self.guard is not None and not handshake else None
        if refusal is not None:
            # Quietly: whoever asked shows it where it belongs, nobody gets a popup.
            if failed:
                failed(refusal)
            return False
        request_id = str(uuid.uuid4())
        payload = json.dumps(
            {"version": IPC_VERSION, "id": request_id, "method": method, "params": params},
            ensure_ascii=False,
        ).encode() + b"\n"
        if len(payload) > MAX_FRAME_BYTES:
            error = {"code": "FRAME_TOO_LARGE",
                     "message": tr("La richiesta supera il limite IPC di {limit} byte.", limit=MAX_FRAME_BYTES)}
            if failed:
                failed(error)
            else:
                self.problem.emit(error["message"])
            return False
        if method == "backend.discover" and params.get("backend") == "kira_cloud" and "cursor" not in params:
            pages = CatalogPages()

            def received(page: Json) -> None:
                try:
                    cursor = pages.append(page)
                except KiraError as exc:
                    if failed:
                        failed({"code": exc.code, "message": str(exc)})
                    else:
                        self.problem.emit(str(exc))
                    return
                if cursor is None:
                    callback(page)
                else:
                    self.request(method, {"backend": "kira_cloud", "cursor": cursor}, received, failed)

            self._pending[request_id] = (received, failed)
        else:
            self._pending[request_id] = (callback, failed)
        self.socket.write(payload)
        return True

    @Slot()
    def _read(self) -> None:
        self.deliveryStarted.emit()
        try:
            self._read_frames()
        finally:
            self.deliveryFinished.emit()

    def _read_frames(self) -> None:
        self._buffer.extend(self.socket.readAll().data())
        connection = self._connection
        while connection == self._connection:
            end = self._buffer.find(b"\n")
            if end < 0:
                break
            if end > MAX_FRAME_BYTES:
                self._bad_frame(tr("Risposta del servizio troppo grande."))
                return
            # Consume before dispatch so a callback may safely disconnect.
            # Deleting a prefix avoids copying the rest of a burst for every frame.
            line = self._buffer[:end]
            del self._buffer[:end + 1]
            try:
                message = parse_frame(line)
            except IncompatibleFrame:
                self._refuse_incompatible()
                return
            except (ValueError, TypeError, RecursionError):
                self._bad_frame(tr("Risposta IPC non valida; riconnessione in corso."))
                return
            try:
                self._deliver(message)
            except Exception:
                # Interface code is not part of the protocol: its failure neither
                # drops the connection nor strands the frames already buffered.
                LOGGER.exception("Kira interface callback failed for an IPC frame")
        if connection == self._connection and len(self._buffer) > MAX_FRAME_BYTES:
            self._bad_frame(tr("Risposta del servizio troppo grande."))

    def _deliver(self, message: Json) -> None:
        if "browser_event" in message:
            self.browserEventReceived.emit(message["browser_event"])
        elif "team_event" in message:
            self.teamEvent.emit(message["team_event"])
        elif "event" in message:
            self.eventReceived.emit(message["event"])
        else:
            callbacks = self._pending.pop(str(message.get("id")), None)
            if callbacks is None:
                return
            callback, failed = callbacks
            if "error" in message:
                if failed:
                    failed(message["error"])
                else:
                    self.problem.emit(service_error_text(message["error"], tr("Errore")))
            else:
                callback(message.get("result", {}))

    def _bad_frame(self, message: str) -> None:
        self.problem.emit(message)
        self.socket.abort()

    @Slot()
    def _disconnected(self) -> None:
        self._connection += 1
        self.compatible = False
        callbacks, self._pending = self._pending, {}
        for _, failed in callbacks.values():
            if failed:
                failed({"code": "DISCONNECTED", "message": tr("Connessione interrotta.")})
        self.disconnected.emit()
        if not self.incompatible:
            self._retry.start()

    @Slot(QLocalSocket.LocalSocketError)
    @Slot(QAbstractSocket.SocketError)
    def _error(self, _error: QLocalSocket.LocalSocketError | QAbstractSocket.SocketError) -> None:
        if not self.compatible and not self.incompatible:
            self.problem.emit(tr("In attesa del servizio locale…"))

    def close(self) -> None:
        self._retry.stop()
        self.incompatible = True
        self.socket.abort()
