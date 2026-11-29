"""The QML engine reaches no network: interface content loads only local resources.

Text, images and documents shown by the interface can come from a model or a
project. A remote address in them must never be contacted just because it is
displayed. Kira's own content is local (``qrc``, ``file`` without a host,
image providers, ``data``); every other request of the engine fails at once.
Links the user clicks are opened elsewhere, after validation.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtQml import QQmlNetworkAccessManagerFactory

LOCAL_SCHEMES = frozenset({"qrc", "data", "image"})


def local_resource(url: QUrl) -> bool:
    """Whether the engine may load ``url``: a local resource, never a host."""
    scheme = url.scheme().lower()
    if scheme == "file":
        # file://host/share is a network share on Windows.
        return not url.host()
    return scheme in LOCAL_SCHEMES


class LocalOnlyNetworkAccessManager(QNetworkAccessManager):
    def createRequest(self, operation: QNetworkAccessManager.Operation, request: QNetworkRequest,
                      outgoingData: object = None) -> QNetworkReply:
        if not local_resource(request.url()):
            # An empty address fails without any lookup or connection.
            request = QNetworkRequest(QUrl())
        return super().createRequest(operation, request, outgoingData)  # type: ignore[arg-type]


class LocalOnlyNetworkFactory(QQmlNetworkAccessManagerFactory):
    def create(self, parent: QObject) -> QNetworkAccessManager:
        return LocalOnlyNetworkAccessManager(parent)
