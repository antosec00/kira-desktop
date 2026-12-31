"""Settings UI interactions with a private store; no provider/service is started."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.preferences import read_preferences


def evaluate(obj, expression):
    script = QQmlExpression(QQmlEngine.contextForObject(obj), obj, expression)
    result, _ = script.evaluate()
    assert not script.hasError(), script.error().toString()
    return result


@pytest.fixture
def settings_ui(qapp, qtbot, tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime")))
    view = Workspace(paths)
    # Measure only requests triggered by settings controls, even on slow renderers.
    view._resource_timer.stop()
    view._connected_value = True
    view.desktop.configure(tray_available=True)
    view._project = {"id": "synthetic-project", "name": "Settings fixture", "root": str(tmp_path),
                     "permission": "read_only"}
    view.teams._project_id = "synthetic-project"
    requests = []
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: requests.append(args))
    engine = create_engine(view)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    window.setProperty("page", 3)
    qtbot.wait(40)
    yield view, window, requests
    window.setProperty("closeConfirmed", True)
    window.close()
    view.close()
    engine.deleteLater()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def control(window, name):
    item = window.findChild(QObject, name)
    assert item is not None, name
    return item


def reveal(window, item):
    pane = control(window, "settingsPane")
    ancestor = item
    while ancestor and ancestor.property("settingsCategory") is None:
        ancestor = ancestor.parentItem()
    if ancestor:
        index = ancestor.property("settingsCategory")
        if pane.property("selectedSection") != index:
            category = control(window, ("settingsAppearanceCategory", "settingsWorkCategory",
                                       "settingsConnectionsCategory", "settingsDataCategory")[index])
            center = category.mapToScene(QPointF(category.width() / 2, category.height() / 2)).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
            QTest.qWait(30)
            assert pane.property("selectedSection") == index
    offset = item.mapToItem(pane, QPointF(0, 0)).y() - 20
    evaluate(pane, "contentItem.contentY += " + str(offset))
    QTest.qWait(20)
    return item


def click(window, name):
    item = reveal(window, control(window, name))
    assert item.isEnabled()
    pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=pos)
    QTest.qWait(20)


def choose(window, name, index):
    item = reveal(window, control(window, name))
    # Keep hover from changing the highlighted row during keyboard navigation.
    QTest.mouseMove(window, QPointF(2, 2).toPoint())
    item.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    for _ in range(100):
        QTest.qWait(10)
        if evaluate(item, "popup.opened"):
            break
    assert evaluate(item, "popup.opened"), name
    QTest.keyClick(window, Qt.Key.Key_Home)
    for _ in range(index):
        QTest.keyClick(window, Qt.Key.Key_Down)
    QTest.keyClick(window, Qt.Key.Key_Return)
    QTest.qWait(20)
    assert item.property("currentIndex") == index


def test_preferences_edit_and_restore_without_running_work(settings_ui, qtbot):
    view, window, requests = settings_ui
    assert not requests, "Opening settings must not save or start anything"
    choose(window, "densityChoice", 1)
    choose(window, "closeActionChoice", 1)
    choose(window, "fileOpenerChoice", 1)
    choose(window, "permissionDefaultChoice", 2)
    choose(window, "reduceMotionChoice", 1)
    click(window, "modelControlsChoice")
    click(window, "detailsChoice")
    font = reveal(window, control(window, "chatFontChoice"))
    font.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Up)
    qtbot.wait(20)
    expected = {"density": "compact", "close_action": "quit", "close_question_seen": True, "file_opener": "vscode",
                "default_permission": "trusted_host", "reduce_motion": True,
                "model_controls_visible": True, "details_visible": True, "chat_font_size": 15}
    saved = read_preferences(view.paths.config)
    assert {key: saved[key] for key in expected} == expected
    assert view.project["permission"] == "read_only" and not requests
    # A separate Workspace reads the actual saved file, without changing the live instance.
    restored = Workspace(view.paths)
    restored.desktop.configure(tray_available=True)
    second_engine = create_engine(restored)
    assert second_engine.rootObjects()
    second = second_engine.rootObjects()[0]
    second.setProperty("page", 3)
    qtbot.wait(30)
    try:
        for name, value in (("densityChoice", 1), ("closeActionChoice", 1),
                            ("fileOpenerChoice", 1), ("permissionDefaultChoice", 2),
                            ("reduceMotionChoice", 1)):
            assert control(second, name).property("currentIndex") == value
        assert control(second, "chatFontChoice").property("value") == 15
        for name in ("modelControlsChoice", "detailsChoice"):
            assert control(second, name).property("checked")
        assert "esistenti restano invariati" in control(second, "defaultPermissionDescription").property("text")
        assert "non è una sandbox" in control(second, "defaultPermissionWarning").property("text")
    finally:
        second.setProperty("closeConfirmed", True)
        second.close()
        restored.close()
        second_engine.deleteLater()
        restored.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("busy_source", ["run", "team", "disconnected"])
def test_backend_edits_disabled_while_busy_but_gui_preferences_work(settings_ui, qtbot, busy_source):
    view, window, requests = settings_ui
    if busy_source == "run":
        view._runs = {"fixture-run": {"id": "fixture-run", "state": "running"}}
    elif busy_source == "team":
        view.teams._teams = [{"id": "fixture-team", "state": "running"}]
        view.teams.changed.emit()
    else:
        view._connected_value = False
    view.changed.emit()
    qtbot.wait(20)
    for name in ("settingsEndpoint", "settingsCodexBinary", "settingsToolTimeout",
                 "settingsToolRounds", "settingsOutputLimit", "settingsOllamaKeepAlive",
                 "settingsOllamaCompact", "settingsOllamaCompactPercent", "settingsSaveButton"):
        assert not control(window, name).isEnabled(), name
    for name in ("densityChoice", "chatFontChoice", "reduceMotionChoice", "detailsChoice",
                 "closeActionChoice", "trayNotificationsChoice", "fileOpenerChoice", "permissionDefaultChoice"):
        assert control(window, name).isEnabled(), name
    choose(window, "reduceMotionChoice", 1)
    assert view.uiPreferences["reduce_motion"] and not requests
    view._runs = {}
    view.teams._teams = []
    view._connected_value = True
    view.changed.emit()
    view.teams.changed.emit()
    qtbot.wait(20)
    assert control(window, "settingsSaveButton").isEnabled()


def test_backend_save_backup_and_resource_actions_are_explicit(settings_ui):
    view, window, requests = settings_ui
    assert not requests
    control(window, "settingsEndpoint").setProperty("text", "http://127.0.0.1:11435")
    control(window, "settingsCodexBinary").setProperty("text", "/fixture/codex")
    control(window, "settingsToolTimeout").setProperty("value", 90)
    control(window, "settingsToolRounds").setProperty("value", 8)
    control(window, "settingsOutputLimit").setProperty("value", 8192)
    assert control(window, "settingsOllamaKeepAlive").property("value") == 10
    control(window, "settingsOllamaKeepAlive").setProperty("value", 0)
    assert not requests
    click(window, "settingsSaveButton")
    assert requests[-1][:2] == ("settings.update", {
        "ollama_url": "http://127.0.0.1:11435", "codex_binary": "/fixture/codex",
        "tool_timeout": 90, "max_tool_rounds": 8, "max_output_bytes": 8192,
        "ollama_keep_alive_minutes": 0, "ollama_compact_percent": 75,
        "local_silence_minutes": 30, "local_max_output_tokens": 32768})
    control(window, "settingsLocalSilence").setProperty("value", 0)
    control(window, "settingsLocalAnswerTokens").setProperty("value", 65536)
    click(window, "settingsSaveButton")
    assert (requests[-1][1]["local_silence_minutes"], requests[-1][1]["local_max_output_tokens"]) == (0, 65536)
    control(window, "settingsOllamaCompactPercent").setProperty("value", 60)
    click(window, "settingsSaveButton")
    assert requests[-1][1]["ollama_compact_percent"] == 60
    control(window, "settingsOllamaCompact").setProperty("checked", False)
    assert not control(window, "settingsOllamaCompactPercent").isEnabled()
    click(window, "settingsSaveButton")
    assert requests[-1][1]["ollama_compact_percent"] == 0
    click(window, "settingsBackupButton")
    assert requests[-1][:2] == ("database.backup", {})
    click(window, "settingsResourcesButton")
    assert requests[-1][:2] == ("system.resources", {})
    assert not any(request[0] == "run.start" for request in requests)


@pytest.mark.parametrize("size", [(880, 620), (1380, 900)])
def test_settings_scroll_and_controls_fit_supported_window_sizes(settings_ui, qtbot, size):
    _, window, _ = settings_ui
    window.resize(*size)
    qtbot.wait(30)
    pane = control(window, "settingsPane")
    assert evaluate(pane, "contentItem.contentHeight > height")
    for name in ("densityChoice", "chatFontChoice", "closeActionChoice", "fileOpenerChoice",
                 "permissionDefaultChoice", "defaultPermissionDescription", "defaultPermissionWarning",
                 "settingsEndpoint", "settingsCodexBinary", "settingsToolTimeout",
                 "settingsToolRounds", "settingsOutputLimit", "settingsOllamaKeepAlive",
                 "settingsOllamaCompactPercent",
                 "settingsSaveButton", "settingsBackupButton", "settingsResourcesButton"):
        item = reveal(window, control(window, name))
        top_left = item.mapToScene(QPointF(0, 0))
        bottom_right = item.mapToScene(QPointF(item.width(), item.height()))
        assert item.width() > 60 and item.height() >= 16, name
        assert 0 <= top_left.x() < bottom_right.x() <= window.width(), name
        assert 0 <= top_left.y() < bottom_right.y() <= window.height(), name
        if name.endswith(("Description", "Warning")):
            assert item.height() >= item.property("contentHeight"), name
        if item.inherits("QQuickComboBox"):
            assert not evaluate(item, "contentItem.truncated"), name


def test_appearance_controls_persist_real_keyboard_and_pointer_edits(settings_ui, qtbot):
    view, window, requests = settings_ui
    choose(window, "appearanceModeChoice", 1)
    choose(window, "appearanceThemeChoice", 2)
    accent = reveal(window, control(window, "appearanceColor_accent"))
    accent.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    for character in "#4080c0":
        QTest.keyClick(window, Qt.Key(ord(character.upper())))
    QTest.keyClick(window, Qt.Key.Key_Return)
    slider = reveal(window, control(window, "appearanceContrastSlider"))
    slider.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Right)
    click(window, "smartPunctuationChoice")
    click(window, "sidebarTranslucentChoice")
    choose(window, "diffIndicatorsChoice", 1)
    qtbot.wait(30)
    saved = read_preferences(view.paths.config)["appearance"]
    assert saved["mode"] == "light" and saved["shared"]["theme"] == "warm"
    assert saved["shared"]["accent"] == "#4080c0"
    assert saved["contrast"] == 46
    assert saved["smart_punctuation"] and saved["sidebar_translucent"]
    assert saved["diff_indicators"] == "signs"
    assert not requests and view.project["permission"] == "read_only"


def test_theme_import_dialog_rejects_invalid_json_then_applies_appearance_only(settings_ui, qtbot):
    view, window, requests = settings_ui
    appearance = QQmlEngine.contextForObject(window).contextProperty("appearance")
    original = view.uiPreferences
    theme = json.loads(appearance.exportTheme())
    theme["appearance"]["mode"] = "light"
    theme["appearance"]["code_size"] = 17
    click(window, "importThemeButton")
    dialog = control(window, "themeJsonDialog")
    editor = control(window, "themeJsonInput")
    editor.setProperty("text", '{"provider":"unexpected"}')
    evaluate(control(window, "applyImportedThemeButton"), "clicked()")
    qtbot.wait(20)
    assert dialog.property("opened") and appearance.error
    assert view.uiPreferences == original
    editor.setProperty("text", json.dumps(theme))
    evaluate(control(window, "applyImportedThemeButton"), "clicked()")
    qtbot.waitUntil(lambda: not dialog.property("opened"))
    assert not appearance.error and appearance.codeFont.pixelSize() == 17
    assert {k: v for k, v in view.uiPreferences.items() if k != "appearance"} == {
        k: v for k, v in original.items() if k != "appearance"}
    assert not requests


def test_appearance_preview_code_follows_the_interface_language(settings_ui, qtbot):
    import html
    import re

    view, window, requests = settings_ui
    preview = control(window, "appearancePreviewText")

    def shown():
        return html.unescape(re.sub(r"<[^>]+>", "", preview.property("text")))

    italian = shown()
    assert "def saluta(nome):" in italian and 'f"Ciao, {nome}!"' in italian and 'titolo = "Pronto"' in italian
    view.setUiPreference("language", "en")
    qtbot.waitUntil(lambda: "greet" in shown())
    english = shown()
    assert "def greet(name):" in english and 'f"Hello, {name}!"' in english
    assert '- title = "Draft"' in english and '+ title = "Ready"' in english
    assert "saluta" not in english and "nome" not in english and "titolo" not in english
    assert "A theme for" in english


def test_kira_local_is_off_by_default_and_its_switch_saves_the_setting(settings_ui, qtbot):
    view, window, requests = settings_ui
    assert not requests
    switch = control(window, "settingsKiraLocalEnabled")
    assert switch.property("checked") is False
    assert "kira_local" not in evaluate(control(window, "backendBox"), "availableBackendIds.join(',')").split(",")
    click(window, "settingsKiraLocalEnabled")
    assert requests[-1][:2] == ("settings.update", {"kira_local_enabled": True})
    # The switch follows the service's saved state, and the selector offers Kira Local only then.
    view._receive_settings({"settings": {"kira_local_enabled": True, "kira_local_idle_minutes": 10}})
    qtbot.wait(20)
    assert switch.property("checked") is True
    assert "kira_local" in evaluate(control(window, "backendBox"), "availableBackendIds.join(',')").split(",")
    assert evaluate(control(window, "backendBox"), "kformat.providerLabel('kira_local')") == "Kira Local (anteprima)"
    assert not any(request[0] == "run.start" for request in requests)


def test_the_openai_compatible_endpoint_is_off_by_default_and_explains_a_silent_server(settings_ui, qtbot):
    view, window, requests = settings_ui
    switch = control(window, "settingsEndpointEnabled")
    assert switch.property("checked") is False
    assert "openai_compatible" in view.disabledBackends and not view.isProviderEnabled("openai_compatible")
    assert "openai_compatible" not in evaluate(control(window, "backendBox"), "availableBackendIds.join(',')").split(",")
    click(window, "settingsEndpointEnabled")
    assert requests[-1][:2] == ("settings.update", {"openai_compatible_enabled": True})
    requests[-1][2]({"settings": {"openai_compatible_enabled": True}})
    qtbot.wait(20)
    assert switch.property("checked") is True and view.isProviderEnabled("openai_compatible")
    # Turning it on asks that provider, and only it, for its status and its catalog.
    discover = next(call for call in reversed(requests) if call[0] == "backend.discover")
    assert discover[:2] == ("backend.discover", {"backend": "openai_compatible"})
    # A server that does not answer: a translated explanation, never the exception text.
    discover[2]({"available": False, "models": [], "error_code": "ENDPOINT_UNREACHABLE",
                     "endpoint": "http://127.0.0.1:8080/v1",
                     "error": "No server answers at http://127.0.0.1:8080/v1. Start the server."})
    view._backend = "openai_compatible"
    text = view.providerText
    assert text.startswith("Nessun server risponde a http://127.0.0.1:8080/v1. Avvia il server")
    assert "ENDPOINT_UNREACHABLE" not in text
    view.setUiPreference("language", "en")
    assert view.providerText.startswith("No server answers at http://127.0.0.1:8080/v1. Start the server (llama-server")


def test_kira_local_settings_show_the_plan_and_run_kira_tune_with_its_speeds(settings_ui, qtbot):
    view, window, requests = settings_ui
    view._receive_settings({"settings": {"kira_local_enabled": True, "kira_local_idle_minutes": 10}})
    local = view.kiraLocal
    gib = 1024 ** 3
    plan = {"model": "qwen4-35b-iq2s", "refused": False, "tuned": False, "plan": {
        "can_start": True, "context": 65536, "n_cpu_moe": 6,
        "vram": {"needed": int(10.5 * gib), "budget": int(10.8 * gib)},
        "ram": {"needed": 24 * gib, "reserve": 6 * gib, "available": 33 * gib},
        "warnings": [{"code": "projector_in_ram", "bytes": int(0.84 * gib)}]}}
    base = {"enabled": True, "running": None, "plan": plan, "tune": None,
            "last_model": {"model": "qwen4-35b-iq2s", "requested_context": None}}
    tune = reveal(window, control(window, "settingsKiraLocalTune"))
    # Showing the panel asks the service for Kira Local's state; it answers.
    refresh = [request for request in requests if request[:2] == ("backend.account", {
        "backend": "kira_local", "action": "status"})]
    assert refresh and local.busy
    refresh[-1][2](base)
    qtbot.wait(20)
    assert tune.property("visible") and tune.property("enabled")
    assert tune.property("text") == "Ottimizza per questo PC (circa 2 minuti): qwen4-35b-iq2s"
    shown = control(window, "settingsKiraLocalPlan").property("text")
    assert "Ultimo piano per qwen4-35b-iq2s" in shown and "Esperti di 6 strati in RAM" in shown
    assert "proiettore delle immagini" in shown
    click(window, "settingsKiraLocalTune")
    assert requests[-1][:2] == ("backend.account", {"backend": "kira_local", "action": "tune"})
    running = {**base, "tune": {"state": "running", "model": "qwen4-35b-iq2s", "step": 2, "total": 4}}
    requests[-1][2](running)  # the service answers: the trial runs in the background
    qtbot.wait(20)
    cancel = control(window, "settingsKiraLocalTuneCancel")
    assert cancel.property("visible") and not tune.property("visible")
    assert "configurazione 2 di 4" in control(window, "settingsKiraLocalTuneStatus").property("text")
    # Progress is read quietly while the trial runs.
    qtbot.waitUntil(lambda: requests[-1][1] == {"backend": "kira_local", "action": "status"}, timeout=3000)
    done = {**base, "tune": {"state": "done", "model": "qwen4-35b-iq2s", "context": 65536,
                             "before": {"generation_tps": 18.2, "prompt_tps": 160.0},
                             "after": {"label": "more_experts_on_gpu", "generation_tps": 23.4,
                                       "prompt_tps": 171.5}}}
    requests[-1][2](done)
    qtbot.wait(20)
    text = control(window, "settingsKiraLocalTuneStatus").property("text")
    assert "Prima: 18,2 token/s scritti" in text and "Ora: 23,4 token/s scritti" in text
    assert tune.property("visible") and not cancel.property("visible")
    # A chat receiving an answer: the trial cannot start.
    local._apply({**base, "running": {"model": "qwen4-35b-iq2s", "context_window": 65536, "in_use": True}})
    qtbot.wait(20)
    assert not tune.property("enabled")


def test_the_claude_api_is_off_by_default_and_its_panel_never_shows_the_key(settings_ui, qtbot):
    view, window, requests = settings_ui
    account = view.claudeApiAccount
    switch = control(window, "settingsClaudeApiEnabled")
    assert switch.property("checked") is False
    assert "claude_api" in view.disabledBackends and not view.isProviderEnabled("claude_api")
    assert "claude_api" not in evaluate(control(window, "backendBox"), "availableBackendIds.join(',')").split(",")
    assert evaluate(control(window, "backendBox"), "kformat.providerLabel('claude_api')") == "Claude API"
    # While it is off, showing the panel asks the service nothing and guesses no status.
    reveal(window, control(window, "settingsClaudeApiStatus"))
    assert not requests and account.statusText == ""
    account._apply({"connected": False, "credential": "none", "api_key_configured": False, "library": True})
    assert account.statusText.startswith("Non configurato")
    assert evaluate(control(window, "settingsClaudeApiKey"), "echoMode === TextInput.Password") is True
    assert not control(window, "settingsClaudeApiRemove").property("visible")
    # Saving a key sends it once; the answer names the credential, never the key.
    control(window, "settingsClaudeApiKey").setProperty("text", "sk-ant-test-0000")
    qtbot.wait(20)
    click(window, "settingsClaudeApiSave")
    assert requests[-1][:2] == ("backend.account", {"backend": "claude_api", "action": "configure",
                                                    "api_key": "sk-ant-test-0000"})
    assert control(window, "settingsClaudeApiKey").property("text") == ""
    requests[-1][2]({"connected": True, "credential": "saved_key", "api_key_configured": True, "library": True})
    qtbot.wait(20)
    assert account.statusText == "In uso: la chiave salvata in Kira."
    assert control(window, "settingsClaudeApiRemove").property("visible")
    assert "sk-ant-test-0000" not in account.statusText
    # Turning it on asks for the catalog; an exhausted credit is explained in the interface language.
    click(window, "settingsClaudeApiEnabled")
    assert requests[-1][:2] == ("settings.update", {"claude_api_enabled": True})
    requests[-1][2]({"settings": {"claude_api_enabled": True}})
    qtbot.wait(20)
    assert view.isProviderEnabled("claude_api")
    assert ("backend.account", {"backend": "claude_api", "action": "status"}) in [call[:2] for call in requests[-2:]]
    discover = next(call for call in reversed(requests) if call[0] == "backend.discover")
    assert discover[:2] == ("backend.discover", {"backend": "claude_api"})
    discover[2]({"available": False, "models": [], "error_code": "CLAUDE_API_CREDIT_EXHAUSTED",
                     "error": "The Claude API credit balance is exhausted."})
    view._backend = "claude_api"
    assert view.providerText == "Credito API esaurito: si rinnova con il piano o si ricarica nella Console."
    assert "esaurito" in account.statusText
    view.setUiPreference("language", "en")
    assert "API credit" in view.providerText and "Console" in view.providerText


def test_claude_api_failures_are_explained_in_the_interface_language():
    from kira.ui.run_errors import run_error_presentation

    run = {"state": "failed", "backend": "claude_api", "model": "claude-opus-5-5", "prompt": "hi",
           "error": "Claude declined to continue this request (category: cyber).",
           "outcome": {"error_code": "CLAUDE_API_REFUSAL", "category": "cyber", "explanation": "Not allowed."}}
    card = run_error_presentation(run, "")
    assert card["summary"].startswith("Claude ha rifiutato di continuare questa richiesta.")
    assert "cyber" in card["summary"] and "Not allowed." in card["summary"]
    assert card["errorPreview"] == ""
    limited = run_error_presentation({**run, "error": "The Claude API rate limit was reached (429).",
                                      "outcome": {"error_code": "CLAUDE_API_RATE_LIMITED",
                                                  "retry_after_seconds": 12}}, "")
    assert "12 secondi" in limited["summary"] and "429" not in limited["summary"]


def test_without_a_notification_area_the_close_row_explains_and_is_fixed(settings_ui, qtbot):
    view, window, requests = settings_ui
    view.desktop.configure(tray_available=False)
    qtbot.wait(20)
    choice = control(window, "closeActionChoice")
    assert not choice.isEnabled() and choice.property("currentIndex") == 1
    assert "non c'è l'area di notifica" in control(window, "closeActionDescription").property("text")
    assert not control(window, "trayNotificationsChoice").isVisible()
    assert not requests


def test_the_start_with_the_computer_row(settings_ui, qtbot):
    from kira.ui.autostart import Autostart
    from test_ui_autostart import FakeStore

    view, window, requests = settings_ui
    store = FakeStore()
    view.desktop.configure(tray_available=True, autostart=Autostart(["/usr/bin/kira-desktop", "--background"], store))
    qtbot.wait(20)
    choice = reveal(window, control(window, "autostartChoice"))
    assert choice.isVisible() and choice.isEnabled() and not choice.property("checked")
    click(window, "autostartChoice")
    assert store.value == "/usr/bin/kira-desktop --background" and choice.property("checked")
    assert "solo l'icona" in control(window, "autostartDescription").property("text")
    view.desktop.configure(tray_available=True, autostart=Autostart(None, FakeStore()))
    qtbot.wait(20)
    assert not choice.isEnabled()
    assert ".deb" in control(window, "autostartDescription").property("text")
    view.desktop.configure(tray_available=False)
    qtbot.wait(20)
    assert not choice.isVisible()
    assert not requests
