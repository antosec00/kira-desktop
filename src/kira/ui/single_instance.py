"""The listening side of one window per profile (see ``kira.domain.ui_instance``)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from kira.domain import ui_instance
from kira.domain.paths import Paths

Handler = Callable[[str], str]


class InstanceServer(QObject):
    """Answers the requests of later starts of Kira and of the installer."""

    def __init__(self, handler: Handler, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._handler = handler
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.setMaxPendingConnections(8)
        self._server.newConnection.connect(self._accept)
        self._buffers: dict[QLocalSocket, bytes] = {}

    def listen(self, paths: Paths) -> bool:
        """Listen at this profile's address; False when that is not possible.

        Called after a request to the address found no window, so a socket file
        left behind by a window that ended abruptly is stale and is replaced.
        """
        try:
            target = ui_instance.address(paths)
            if sys.platform != "win32":
                Path(target).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        except (OSError, ValueError):
            return False
        if not self._server.listen(target):
            QLocalServer.removeServer(target)
            if not self._server.listen(target):
                return False
        return True

    @property
    def listening(self) -> bool:
        return self._server.isListening()

    def close(self) -> None:
        self._server.close()

    @Slot()
    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            connection = self._server.nextPendingConnection()
            if connection is None:
                return
            self._buffers[connection] = b""
            connection.readyRead.connect(lambda c=connection: self._read(c))
            connection.disconnected.connect(lambda c=connection: self._forget(c))
            if connection.bytesAvailable():
                self._read(connection)

    def _forget(self, connection: QLocalSocket) -> None:
        self._buffers.pop(connection, None)
        connection.deleteLater()

    def _read(self, connection: QLocalSocket) -> None:
        if connection not in self._buffers:
            return
        data = self._buffers[connection] + connection.readAll().data()
        if b"\n" not in data:
            if len(data) > ui_instance.MAX_LINE:
                self._buffers.pop(connection, None)
                connection.abort()
            else:
                self._buffers[connection] = data
            return
        self._buffers.pop(connection, None)
        command = data.split(b"\n", 1)[0].decode("ascii", "replace").strip()
        answer = self._handler(command) if command in ui_instance.COMMANDS else "unknown"
        connection.write((answer + "\n").encode("ascii", "replace"))
        connection.flush()
        connection.disconnectFromServer()
