"""Kira Cloud sign-in: a link to copy when the browser does not open."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES
from kira.ui import kira_cloud_account
from kira.ui.app import create_engine
from kira.ui.controller import Workspace

LOGIN_URL = "https://kiradesktop.com/accedi?app_code=synthetic-code-123"


def evaluate(item, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


@pytest.fixture
def account(qapp, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._connected_value = True
    calls = []

    def request(method, params, done, failed=None, **kwargs):
        calls.append((method, dict(params), done))
        return True

    monkeypatch.setattr(workspace.client, "request", request)
    # The service has said that Kira Cloud is on: signing in goes straight to the sign-in.
    workspace._settings = {**{flag: False for flag in PROVIDER_SWITCHES.values()}, "kira_cloud_enabled": True}
    opened = []
    browser = {"opens": False}

    def open_url(url):
        opened.append(url.toString())
        return browser["opens"]

    monkeypatch.setattr(kira_cloud_account.QDesktopServices, "openUrl", staticmethod(open_url))
    yield workspace, workspace.kiraCloudAccount, calls, opened, browser
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def start(controller, calls):
    controller.startBrowserLogin()
    method, params, done = calls.pop()
    assert (method, params["action"]) == ("backend.account", "start_browser_login")
    done({"code": "synthetic-code-123", "auth_url": LOGIN_URL})


def test_link_is_highlighted_when_the_browser_does_not_open(account):
    _workspace, controller, calls, opened, _browser = account
    start(controller, calls)
    assert opened == [LOGIN_URL]
    assert controller.browserLoginPending is True
    assert controller.browserLoginUrl == LOGIN_URL
    assert controller.browserOpenFailed is True
    controller.copyBrowserLoginUrl()
    assert QGuiApplication.clipboard().text() == LOGIN_URL
    controller.cancelBrowserLogin()
    assert controller.browserLoginUrl == "" and controller.browserOpenFailed is False


def test_link_stays_available_but_quiet_when_the_browser_opens(account):
    _workspace, controller, calls, _opened, browser = account
    browser["opens"] = True
    start(controller, calls)
    assert controller.browserLoginUrl == LOGIN_URL
    assert controller.browserOpenFailed is False


@pytest.mark.parametrize("state", ["expired", "approved"])
def test_link_is_cleared_when_the_sign_in_ends(account, monkeypatch, state):
    workspace, controller, calls, _opened, _browser = account
    monkeypatch.setattr(workspace, "discover", lambda backend: None)
    start(controller, calls)
    controller._poll_browser_login()
    method, params, done = calls.pop()
    assert params["action"] == "poll_browser_login"
    done({"poll_status": state, "connected": state == "approved"})
    assert controller.browserLoginPending is False
    assert controller.browserLoginUrl == "" and controller.browserOpenFailed is False


def test_link_is_cleared_when_the_service_disconnects(account):
    _workspace, controller, calls, _opened, _browser = account
    start(controller, calls)
    controller.close()
    assert controller.browserLoginUrl == ""


@pytest.mark.parametrize("language", ["it", "en"])
def test_real_qml_row_shows_copies_and_disappears_on_cancel(account, qtbot, qtlog, language):
    workspace, controller, calls, _opened, _browser = account
    workspace.setUiPreference("language", language)
    workspace._preferences["onboarding_complete"] = True
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    try:
        dialog = window.findChild(QObject, "kiraAccountDialog")
        evaluate(dialog, "open()")
        qtbot.wait(30)
        row = next(item for item in dialog.findChildren(QObject, "kiraCloudLoginLinkRow"))
        assert row.property("visible") is False
        start(controller, calls)
        qtbot.wait(30)
        assert row.property("visible") is True
        assert row.property("highlighted") is True
        field = row.findChild(QObject, "kiraCloudLoginLinkField")
        assert field.property("text") == LOGIN_URL
        assert field.property("readOnly") is True
        QGuiApplication.clipboard().setText("")
        evaluate(row.findChild(QObject, "kiraCloudCopyLoginLinkBtn"), "clicked()")
        assert QGuiApplication.clipboard().text() == LOGIN_URL
        cancel = next(item for item in dialog.findChildren(QObject, "kiraCloudCancelLoginBtn"))
        evaluate(cancel, "clicked()")
        qtbot.wait(30)
        assert row.property("visible") is False
        assert controller.browserLoginUrl == ""
        assert not any("ReferenceError" in record.message or "TypeError:" in record.message
                       or "binding loop" in record.message.lower() for record in qtlog.records)
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
