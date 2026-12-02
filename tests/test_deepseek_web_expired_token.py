"""DeepSeek Web: an expired token answers HTTP 200 with code 40003 / INVALID_TOKEN.

Every call that reads that envelope stops with one clear message and forgets the
token. Only synthetic replies (httpx.MockTransport); DeepSeek is never contacted.
"""

import asyncio
import base64

import httpx
import pytest

from kira.backends import deepseek_web
from kira.backends.deepseek_web import TOKEN_EXPIRED_MESSAGE, DeepSeekWebAuthError, DeepSeekWebBackend
from kira.service.redaction import Redactor
from kira.ui import run_errors

EXPIRED_BODIES = [
    {"code": 40003, "msg": "INVALID_TOKEN", "data": None},
    {"code": 40003, "msg": "", "data": None},
    {"code": 1, "msg": "INVALID_TOKEN", "data": None},
]


@pytest.fixture(autouse=True)
def _without_host_network_settings(monkeypatch):
    for name in ("ALL_PROXY", "all_proxy", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY",
                 "http_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(name, raising=False)


class Accounts:
    def __init__(self):
        self.token = "opaque-synthetic"
        self.expired = []

    def status(self):
        return {"connected": bool(self.token), "login": {"phase": "signed_in"}}

    async def expire(self, token):
        self.expired.append(token)
        if self.token == token:
            self.token = ""


async def backend_with(handler):
    accounts = Accounts()
    backend = DeepSeekWebBackend(accounts)
    await backend.client.aclose()
    backend.client = httpx.AsyncClient(base_url="https://chat.deepseek.com",
                                       transport=httpx.MockTransport(handler))
    return backend, accounts


def png_image():
    data = base64.b64encode(b"\x89PNG\r\n\x1a\nx").decode("ascii")
    return {"type": "input_image", "image_url": "data:image/png;base64," + data, "detail": "auto"}


async def expired_create_session(backend):
    return await backend._create_session("opaque-synthetic")


async def expired_challenge(backend):
    return await backend._challenge("opaque-synthetic", "/api/v0/chat/completion")


async def expired_upload(backend):
    async def challenge(token, target):
        return "pow-synthetic"
    backend._challenge = challenge
    return await backend._upload_image("opaque-synthetic", png_image(), "hif", asyncio.Event())


async def expired_fetch_files(backend):
    return await backend._wait_image_ready("opaque-synthetic", "file-1", asyncio.Event())


@pytest.mark.asyncio
@pytest.mark.parametrize("body", EXPIRED_BODIES)
@pytest.mark.parametrize("call,path", [
    (expired_create_session, "/api/v0/chat_session/create"),
    (expired_challenge, "/api/v0/chat/create_pow_challenge"),
    (expired_upload, "/api/v0/file/upload_file"),
    (expired_fetch_files, "/api/v0/file/fetch_files"),
])
async def test_expired_token_envelope_stops_every_call_and_expires_the_token(call, path, body):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=body)

    backend, accounts = await backend_with(handler)
    try:
        with pytest.raises(DeepSeekWebAuthError) as caught:
            await call(backend)
        assert str(caught.value) == TOKEN_EXPIRED_MESSAGE
        assert accounts.expired == ["opaque-synthetic"]
        assert seen == [path]
    finally:
        await backend.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("body", EXPIRED_BODIES)
async def test_discover_reports_an_expired_token_instead_of_available(body):
    backend, accounts = await backend_with(lambda request: httpx.Response(200, json=body))
    try:
        result = await backend.discover()
        assert result["available"] is False
        assert result["error_code"] == "AUTH_EXPIRED"
        assert result["error"] == TOKEN_EXPIRED_MESSAGE
        assert accounts.expired == ["opaque-synthetic"]
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_normal_replies_are_unchanged():
    def handler(request):
        if request.url.path == "/api/v0/users/current":
            return httpx.Response(200, json={"code": 0, "msg": "", "data": {"biz_code": 0, "biz_data": {}}})
        return httpx.Response(200, json={"code": 0, "msg": "", "data": {
            "biz_code": 0, "biz_data": {"chat_session": {"id": "chat-1"}}}})

    backend, accounts = await backend_with(handler)
    try:
        assert (await backend.discover())["available"] is True
        assert await backend._create_session("opaque-synthetic") == "chat-1"
        assert accounts.expired == []
    finally:
        await backend.close()


def test_message_survives_service_redaction_and_matches_the_interface():
    assert Redactor().text(TOKEN_EXPIRED_MESSAGE) == TOKEN_EXPIRED_MESSAGE
    assert run_errors.DEEPSEEK_WEB_TOKEN_EXPIRED == deepseek_web.TOKEN_EXPIRED_MESSAGE


@pytest.fixture
def interface_language(qapp, tmp_path):
    """Switch tr() to a language the way the app does: a Localization on an engine."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtQml import QQmlEngine

    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace
    from kira.ui.i18n import Localization

    made = []

    def switch(language):
        workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
        workspace.setUiPreference("language", language)
        engine = QQmlEngine()
        made.append((workspace, engine, Localization(workspace, engine)))

    yield switch
    for workspace, engine, _localization in made:
        engine.deleteLater()
        workspace.close()
        workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("language,expected", [
    ("it", "Token web DeepSeek scaduto: ricollegalo"),
    ("en", "DeepSeek web token expired: connect it again"),
])
def test_chat_error_panel_shows_the_message_in_the_interface_language(interface_language, language, expected):
    interface_language(language)
    run = {"id": "run", "state": "failed", "error": TOKEN_EXPIRED_MESSAGE, "backend": "deepseek_web",
           "model": "deepseek-v4-flash", "prompt": "privato"}
    shown = run_errors.run_error_presentation(run, "{}")
    assert shown["errorPreview"] == expected
    assert shown["code"] == "DEEPSEEK_WEB_TOKEN_EXPIRED"
    assert expected in shown["reportPreview"]
    assert "privato" not in shown["reportPreview"]


def test_models_page_says_the_web_token_expired(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent

    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    calls = []
    monkeypatch.setattr(view.client, "request", lambda method, params, done, failed=None, **kw: calls.append(
        (method, params, done)))
    try:
        account = view.deepseekAccount
        # The token was checked again and DeepSeek answered 40003.
        account._refresh_web()
        method, params, done = calls.pop()
        assert (method, params["action"]) == ("backend.account", "status")
        done({"connected": True, "login": {"phase": "signed_in"}})
        method, params, done = calls.pop()
        assert method == "backend.discover"
        done({"available": False, "models": [], "error_code": "AUTH_EXPIRED", "error": TOKEN_EXPIRED_MESSAGE})
        assert account.webConnected is False
        assert account.webStatus == "Token web DeepSeek scaduto: ricollegalo"
        assert account.webError == ""
        # Later status reads see the token forgotten by the service.
        account._refresh_web()
        _method, _params, done = calls.pop()
        done({"connected": False, "login": {"phase": "expired", "connected": False}})
        assert account.webStatus == "Token web DeepSeek scaduto: ricollegalo"
        account._refresh_web()
        _method, _params, done = calls.pop()
        done({"connected": False, "login": {"phase": "idle", "connected": False}})
        assert account.webStatus == "Token web DeepSeek non configurato."
    finally:
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
