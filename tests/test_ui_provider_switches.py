"""The interface with every provider off: nothing asked at startup, the choice, the empty state."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES, PROVIDERS
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.provider_choice import Machine

ALL_OFF = {flag: False for flag in PROVIDER_SWITCHES.values()}
pytestmark = pytest.mark.fresh_profile

UPGRADED = {**ALL_OFF, **{PROVIDER_SWITCHES[name]: True for name in PROVIDERS
                          if name not in {"openai_api", "openai_compatible", "claude_api", "kira_local"}}}


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    instance = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "ipc"))))
    requests = []

    def request(method, params, done, failed=None, **kwargs):
        refusal = instance._provider_guard(method, params)
        if refusal is not None:
            if failed:
                failed(refusal)
            return False
        requests.append((method, params, done))
        return True

    monkeypatch.setattr(instance.client, "request", request)
    yield instance, requests
    instance.close()
    instance.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def answer(requests, method, result, **match):
    for name, params, done in requests:
        if name == method and all(params.get(key) == value for key, value in match.items()):
            done(result)
            return
    raise AssertionError(f"no {method} request {match}")


def provider_requests(requests):
    return [(name, params.get("backend")) for name, params, _ in requests if name.startswith("backend.")]


def test_with_everything_off_startup_asks_no_provider(workspace):
    instance, requests = workspace
    instance._connected()
    # Before the service says which providers are on, nothing is asked.
    assert provider_requests(requests) == []
    assert not instance.providersKnown and not instance.firstStartPending
    answer(requests, "settings.get", {"settings": {**ALL_OFF, "provider_setup": "new"}})
    assert provider_requests(requests) == []
    assert [name for name, _, _ in requests].count("project.list") == 1
    assert instance.providersKnown and instance.firstStartPending
    assert instance.enabledBackends == [] and len(instance.disabledBackends) == len(PROVIDERS)
    assert not instance.providerReady
    # Panels and timers that ask for an account or a catalog are stopped before the service.
    for account in (instance.openaiApiAccount, instance.kiraCloudAccount, instance.openrouterAccount, instance.directAccount,
                    instance.deepseekAccount, instance.googleAccount):
        account.refresh()
    instance.discover("ollama")
    instance.discover("kira_cloud")
    assert provider_requests(requests) == []


def test_an_upgrade_asks_at_startup_what_041_asked(workspace):
    instance, requests = workspace
    instance._connected()
    answer(requests, "settings.get", {"settings": {**UPGRADED, "provider_setup": "upgrade"}})
    asked = provider_requests(requests)
    for expected in (("backend.discover", "ollama"), ("backend.discover", "codex"),
                     ("backend.discover", "openai_chatgpt"), ("backend.discover", "deepseek_account"),
                     ("backend.account", "kira_cloud"), ("backend.account", "openrouter")):
        assert expected in asked
    assert not any(backend in {"openai_api", "openai_compatible", "claude_api", "kira_local"} for _, backend in asked)
    assert not instance.firstStartPending and instance.providerReady


def test_turning_one_on_asks_only_that_one(workspace):
    instance, requests = workspace
    assert instance.setProviderEnabled("ollama", True) is False  # The service has not answered yet.
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    requests.clear()
    assert instance.setProviderEnabled("ollama", True) is True
    assert [(name, params) for name, params, _ in requests] == [("settings.update", {"ollama_enabled": True})]
    answer(requests, "settings.update", {"settings": {**ALL_OFF, "ollama_enabled": True,
                                                      "provider_setup": "chosen"}})
    assert provider_requests(requests) == [("backend.discover", "ollama")]
    assert instance.enabledBackends == ["ollama"] and instance.backend == "ollama"
    assert instance.providerReady and not instance.firstStartPending


def test_the_last_provider_can_be_turned_off(workspace):
    instance, requests = workspace
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "kira_cloud_enabled": True}})
    assert instance.backend == "kira_cloud"
    requests.clear()
    assert instance.setProviderEnabled("kira_cloud", False) is True
    answer(requests, "settings.update", {"settings": dict(ALL_OFF)})
    assert instance.enabledBackends == [] and not instance.providerReady
    # A provider that is off is never chosen as the one for a new chat.
    assert not instance.isProviderEnabled(instance.backend)
    instance.setBackend("ollama")
    assert instance.backend != "ollama" or not instance.providerReady


def test_a_provider_that_is_off_is_not_offered_to_teams(workspace):
    instance, _ = workspace
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "ollama_enabled": True}})
    assert instance.enabledBackends == ["ollama"]


def test_the_endpoint_and_claude_api_files_can_be_prepared_while_off(workspace):
    instance, _ = workspace
    instance._receive_settings({"settings": dict(ALL_OFF)})
    assert instance._provider_guard("backend.account", {"backend": "claude_api", "action": "status"}) is None
    assert instance._provider_guard("backend.account", {"backend": "openai_compatible",
                                                        "action": "configure"}) is None
    assert instance._provider_guard("backend.discover", {"backend": "claude_api"})["code"] == "PROVIDER_DISABLED"
    assert instance._provider_guard("backend.account", {"backend": "kira_cloud", "action": "status"})
    assert instance._provider_guard("project.list", {}) is None


def test_the_real_client_refuses_quietly(qapp):
    from kira.ui.ipc import LocalClient

    client = LocalClient("/nonexistent/kira.sock")
    client.compatible = True
    client.guard = lambda method, params: {"code": "PROVIDER_DISABLED", "message": "off"} \
        if method == "backend.discover" else None
    written, problems, refused = [], [], []
    client.socket.write = lambda payload: written.append(payload)
    client.problem.connect(problems.append)
    assert client.request("backend.discover", {"backend": "ollama"}, lambda _r: None, refused.append) is False
    assert client.request("backend.discover", {"backend": "ollama"}, lambda _r: None) is False
    assert refused == [{"code": "PROVIDER_DISABLED", "message": "off"}] and written == [] and problems == []
    client.deleteLater()



def sign_in_requests(requests):
    return [params for name, params, _ in requests
            if name == "backend.account" and params.get("action") in {"start_browser_login", "connect_token"}]


def test_signing_in_to_kira_turns_kira_cloud_on_first(workspace, monkeypatch):
    from kira.ui import kira_cloud_account

    opened = []
    # Never a real browser from a test: the address is only recorded.
    monkeypatch.setattr(kira_cloud_account.QDesktopServices, "openUrl",
                        staticmethod(lambda url: opened.append(url.toString()) or True))
    instance, requests = workspace
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    requests.clear()
    instance.kiraCloudAccount.startBrowserLogin()
    # Signing in is the wish to use Kira Cloud: it is turned on first, and nothing reaches it before.
    assert [(name, params) for name, params, _ in requests] == [("settings.update", {"kira_cloud_enabled": True})]
    answer(requests, "settings.update", {"settings": {**ALL_OFF, "kira_cloud_enabled": True,
                                                      "provider_setup": "chosen"}})
    assert "Kira Cloud" in instance.notice  # The interface says that it turned it on.
    assert sign_in_requests(requests) == [{"backend": "kira_cloud", "action": "start_browser_login"}]
    # The sign-in is the newest request of the panel: its answer is the one applied.
    answer(requests, "backend.account", {"code": "synthetic-code", "auth_url": "https://kiradesktop.com/accedi?app_code=x"},
           action="start_browser_login")
    assert instance.kiraCloudAccount.browserLoginPending is True
    assert opened == ["https://kiradesktop.com/accedi?app_code=x"]
    instance.kiraCloudAccount.cancelBrowserLogin()


def test_a_token_turns_kira_cloud_on_first_and_while_on_nothing_is_switched(workspace):
    instance, requests = workspace
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    requests.clear()
    instance.kiraCloudAccount.connectWithToken("  kira_usr_synthetic  ")
    assert [name for name, _, _ in requests] == ["settings.update"]
    answer(requests, "settings.update", {"settings": {**ALL_OFF, "kira_cloud_enabled": True,
                                                      "provider_setup": "chosen"}})
    assert sign_in_requests(requests) == [{"backend": "kira_cloud", "action": "connect_token",
                                           "token": "kira_usr_synthetic"}]
    # Already on: the sign-in starts at once and no switch is written.
    requests.clear()
    instance.kiraCloudAccount.startBrowserLogin()
    assert [name for name, _, _ in requests] == ["backend.account"]
    assert sign_in_requests(requests) == [{"backend": "kira_cloud", "action": "start_browser_login"}]


def test_no_sign_in_starts_unless_the_service_turned_kira_cloud_on(workspace):
    instance, requests = workspace
    instance.kiraCloudAccount.startBrowserLogin()  # The service has not said which providers are on.
    assert requests == [] and instance.notice == "Avvio del servizio…"
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    requests.clear()
    instance.kiraCloudAccount.startBrowserLogin()
    answer(requests, "settings.update", {"settings": {**ALL_OFF, "provider_setup": "new"}})
    assert sign_in_requests(requests) == [] and provider_requests(requests) == []


# -- the window ---------------------------------------------------------------------------------
def find(window, name):
    found = window.findChild(QObject, name)
    assert found is not None, name
    return found


@pytest.fixture
def window(workspace):
    instance, requests = workspace
    instance._preferences.update(onboarding_complete=True)
    engine = create_engine(instance)
    root = engine.rootObjects()[0]
    root.resize(1093, 614)
    yield instance, requests, root
    root.setProperty("closeConfirmed", True)
    root.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)


@pytest.mark.parametrize("language", ["it", "en"])
def test_recommended_names_fit_with_and_without_a_badge(window, qtbot, monkeypatch, language):
    instance, _, root = window
    instance._preferences["language"] = language
    instance.preferencesChanged.emit()
    monkeypatch.setattr(instance.providerChoice, "_probe", lambda: Machine(ollama_installed=True))
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    dialog = find(root, "providerChoiceDialog")
    qtbot.waitUntil(lambda: dialog.property("opened") and bool(instance.providerChoice.recommended))
    for width in (1380, 892, 880):
        root.resize(width, 760)
        QTest.qWait(100)
        cards = {item.objectName(): item for item in items(dialog.property("contentItem"))}
        for provider in ("openai_chatgpt", "kira_cloud", "ollama"):
            card = cards["recommended_" + provider]
            name = instance._backend_label_for(provider)
            label = next(item for item in items(card) if item.property("text") == name)
            assert not label.property("truncated"), (name, width)
            assert label.property("contentWidth") <= label.width() + 1
            assert label.property("contentHeight") <= label.height() + 1
            assert label.mapToItem(card, label.width(), label.height()).x() <= card.width()


def test_the_choice_opens_by_itself_only_on_a_new_profile(window, qtbot, qtlog):
    instance, requests, root = window
    dialog = find(root, "providerChoiceDialog")
    instance._connected_value = True
    instance._receive_settings({"settings": {**UPGRADED, "provider_setup": "upgrade"}})
    QTest.qWait(50)
    assert not dialog.property("opened")
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "upgrade"}})
    QTest.qWait(50)
    assert not dialog.property("opened")
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    qtbot.waitUntil(lambda: dialog.property("opened"), timeout=3000)
    # Small screen (1093×614 logical, as Windows at 125-150 %): the window fits and scrolls.
    assert dialog.property("height") <= root.property("height")
    assert dialog.property("width") <= root.property("width")
    assert find(root, "providerChoiceStart").property("enabled") is False
    assert find(root, "providerChoiceOthers").property("columns") == 2
    qtbot.waitUntil(lambda: instance.providerChoice.recommended != [], timeout=8000)
    shown = len(instance.providerChoice.recommended) + len(instance.providerChoice.others)
    assert shown == len(PROVIDERS)
    # Esc is «Salta per ora»: everything stays off.
    QTest.keyClick(root, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not dialog.property("opened"), timeout=3000)
    assert provider_requests(requests) == []
    assert instance.enabledBackends == []
    messages = [record.message for record in qtlog.records]
    assert not [m for m in messages if "ProviderChoiceDialog" in m or "noProvider" in m], messages


def test_the_empty_state_explains_and_offers_the_choice(window, qtbot):
    instance, _, root = window
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "upgrade"}})
    notice = find(root, "noProviderNotice")
    assert notice.property("visible") in (True, False)  # Laid out with the chat page.
    assert instance.providersKnown and not instance.providerReady
    assert find(root, "sendButton").property("enabled") is False
    text = find(root, "noProviderText").property("text")
    assert "Nessun provider è acceso" in text
    find(root, "chooseProvidersButton")
    # No provider that is off shows as the new chat's choice.
    assert find(root, "modelControlsSummary").property("text") == "Nessun provider acceso"


def test_the_choice_works_from_the_keyboard_and_names_its_controls(window, qtbot, qtlog):
    instance, requests, root = window
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    dialog = find(root, "providerChoiceDialog")
    qtbot.waitUntil(lambda: dialog.property("opened"), timeout=3000)
    qtbot.waitUntil(lambda: instance.providerChoice.recommended != [], timeout=8000)
    QTest.qWait(50)
    # Nothing is on: focus starts on «Salta per ora», never on a disabled «Inizia».
    assert find(root, "providerChoiceSkip").property("activeFocus") is True
    cloud = next(item for item in items(dialog.property("contentItem"))
                 if item.objectName() == "recommendedToggle_kira_cloud")
    # Tab reaches the cards: walk until Kira Cloud's «Accendi» has the focus, then Enter.
    for _ in range(40):
        if cloud.property("activeFocus"):
            break
        QTest.keyClick(root, Qt.Key.Key_Tab)
    assert cloud.property("activeFocus") is True
    QTest.keyClick(root, Qt.Key.Key_Return)
    switch = [call for call in requests if call[0] == "settings.update"]
    assert switch and switch[-1][1] == {"kira_cloud_enabled": True}
    messages = [record.message for record in qtlog.records]
    assert not [m for m in messages if "ProviderChoiceDialog" in m], messages


def test_the_account_panel_says_that_signing_in_turns_kira_cloud_on(window, qtbot, qtlog):
    instance, _, root = window
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "upgrade"}})
    dialog = find(root, "kiraAccountDialog")
    dialog.setProperty("visible", True)
    qtbot.waitUntil(lambda: dialog.property("opened"), timeout=3000)
    hint = next(item for item in dialog.findChildren(QObject, "kiraCloudOffHint"))
    assert hint.property("visible") is True
    assert hint.property("text") == "Kira Cloud è spento: quando accedi, Kira lo accende."
    instance._receive_settings({"settings": {**ALL_OFF, "kira_cloud_enabled": True, "provider_setup": "upgrade"}})
    qtbot.waitUntil(lambda: hint.property("visible") is False, timeout=3000)
    messages = [record.message for record in qtlog.records]
    assert not [m for m in messages if "KiraCloudPane" in m or "TypeError" in m], messages


def test_start_ignores_hardware_order_and_already_connected_cloud(workspace):
    instance, requests = workspace
    instance._settings.update({**ALL_OFF, "kira_cloud_enabled": True, "claude_api_enabled": True})
    choice = instance.providerChoice
    assert choice.setupTarget() == "kira_cloud"
    choice._machine = Machine(ram=32 * 1024**3, ollama_installed=False)
    assert choice.setupTarget() == "kira_cloud"
    instance.kiraCloudAccount._status = {"connected": True}
    assert choice.setupTarget() == "claude_api"
    instance._catalogs["claude_api"] = {"available": True, "models": [{"id": "test"}]}
    assert choice.setupTarget() == ""
    assert not requests
