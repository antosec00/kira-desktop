"""Kira Cloud desktop discovery with a fake clock and local IPC callbacks."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QDateTime, QLocale, Qt

from kira.ui import controller
from test_ui_kira_cloud_quota import account, evaluate, named, quota, set_account, ui  # noqa: F401


@pytest.fixture
def cloud(account, monkeypatch):  # noqa: F811
    workspace, calls = account
    clock = SimpleNamespace(now=workspace._cloud_last_tick)
    monkeypatch.setattr(controller, "time", SimpleNamespace(time=lambda: clock.now))
    workspace._settings["kira_cloud_enabled"] = True
    set_account(workspace, quota())
    return workspace, calls, clock


def test_refresh_every_fifteen_minutes_without_changing_provider(cloud):
    workspace, calls, clock = cloud
    workspace._backend, workspace._model = "ollama", "local-model"
    for _ in range(59):
        clock.now += 15
        workspace._cloud_catalog_tick()
    assert not calls
    clock.now += 15
    workspace._resource_timer.timeout.emit()
    request, = [c for c in calls if c[0] == "backend.discover"]
    assert request[1] == {"backend": "kira_cloud", "language": "it", "force": True}
    request[2]({"available": True, "models": [{"id": "test"}]})
    assert (workspace._backend, workspace._model) == ("ollama", "local-model")
    calls.clear()
    for _ in range(60):
        clock.now += 15
        workspace._cloud_catalog_tick()
    assert len(calls) == 1 and calls[0][1]["force"]


def test_wake_activation_and_manual_refresh_coalesce(cloud, qapp):
    workspace, calls, clock = cloud
    clock.now += 120  # slept without an application state change
    workspace._cloud_catalog_tick()
    qapp.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
    workspace.refreshModels("kira_cloud")
    assert len(calls) == 1
    calls[0][2]({"available": True, "models": []})
    clock.now += 5
    qapp.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
    assert len(calls) == 1
    clock.now += 35
    qapp.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
    assert len(calls) == 1
    qapp.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
    assert len(calls) == 2 and calls[-1][1]["force"]


@pytest.mark.parametrize("reason", ["disabled", "signed_out", "disconnected", "expired"])
def test_auto_refresh_does_not_query_unavailable_accounts(cloud, reason):
    workspace, calls, clock = cloud
    workspace._settings["kira_cloud_enabled"] = reason != "disabled"
    workspace._connected_value = reason != "disconnected"
    set_account(workspace, quota(), connected=reason != "signed_out", session_expired=reason == "expired")
    clock.now += 901
    workspace._cloud_catalog_tick()
    workspace._cloud_application_state(Qt.ApplicationState.ApplicationActive)
    assert calls == []


@pytest.mark.parametrize("change", ["switch", "logout", "disable"])
def test_previous_catalog_cannot_arrive_after_identity_change(cloud, change):
    workspace, calls, _ = cloud
    workspace.discover("kira_cloud")
    workspace._cloud_application_state(Qt.ApplicationState.ApplicationActive)
    assert len(calls) == 1
    workspace._catalogs["kira_cloud"] = {"catalog_updated_at": 1800000000}
    if change == "disable":
        workspace._receive_settings({"settings": {"kira_cloud_enabled": False}})
    else:
        set_account(workspace, quota(), connected=change != "logout", email="other@example.com")
    calls[0][2]({"available": True, "models": [{"id": "old"}], "catalog_updated_at": 1800000001})
    assert not workspace.cloudCatalogUpdatedAt
    assert "kira_cloud" not in workspace._catalogs
    assert len([c for c in calls if c[0] == "backend.discover"]) == 1


def test_logout_discards_inflight_refresh_without_requesting_a_new_catalog(cloud):
    workspace, calls, _ = cloud
    workspace._cloud_application_state(Qt.ApplicationState.ApplicationActive)
    workspace.kiraCloudAccount.logout()
    logout, = [c for c in calls if c[0] == "backend.account" and c[1]["action"] == "logout"]
    logout[2]({"connected": False})
    calls[0][2]({"available": True, "models": [{"id": "previous"}], "catalog_updated_at": 1800000001})
    assert "kira_cloud" not in workspace._catalogs
    assert len([c for c in calls if c[0] == "backend.discover" and c[1]["backend"] == "kira_cloud"]) == 1


def test_catalog_date_is_localized_and_visible_with_stale_warning(ui, qtbot):  # noqa: F811
    workspace, window, _ = ui
    set_account(workspace, quota())
    window.setProperty("page", 1)
    evaluate(window, "modelsPage.show('kira_cloud')")
    stamp = named(window, "kiraCloudCatalogUpdatedAt")
    warning = named(window, "kiraCloudStaleCatalog")
    assert not stamp.isVisible()
    catalog = workspace._catalogs["kira_cloud"]
    catalog.update(catalog_updated_at=1800000000, catalog_stale=True)
    workspace.changed.emit()
    qtbot.waitUntil(lambda: stamp.isVisible() and warning.isVisible())
    local = QDateTime.fromSecsSinceEpoch(1800000000).toLocalTime()
    for lang in ("it", "en", "it"):
        evaluate(window, f"localization.setLanguage('{lang}')")
        expected = QLocale(lang).toString(local, QLocale.FormatType.ShortFormat)
        qtbot.waitUntil(lambda: expected in stamp.property("text"))
    for invalid in (0, -1, True, 10**30, "unknown"):
        catalog["catalog_updated_at"] = invalid
        workspace.changed.emit()
        assert not stamp.isVisible()


@pytest.mark.parametrize("code", ["TIMEOUT", "INVALID_ARGUMENT", "INVALID_RESPONSE", "AUTH_REQUIRED", "PROVIDER_DISABLED"])
def test_failed_catalog_refresh_keeps_last_success_only_for_transient_errors(cloud, code):
    workspace, calls, _ = cloud
    workspace.refreshModels("kira_cloud")
    catalog = {"available": True, "models": [{"id": "test"}], "catalog_updated_at": 1700000000}
    calls[-1][2](catalog)
    workspace.refreshModels("kira_cloud")
    calls[-1][3]({"code": code})
    if code in {"AUTH_REQUIRED", "PROVIDER_DISABLED"}:
        assert not workspace.cloudCatalogUpdatedAt
        assert workspace._catalogs["kira_cloud"]["models"] == []
    else:
        assert workspace.cloudCatalogUpdatedAt
        assert workspace._catalogs["kira_cloud"] == {**catalog, "catalog_stale": True}


def test_retired_choice_keeps_chat_and_draft_until_explicit_change(ui, qtbot):  # noqa: F811
    workspace, window, calls = ui
    set_account(workspace, quota())
    workspace._adopt_session({**workspace._session, "model": "old-picture"})
    workspace.transcript.append(kind="assistant", body="Earlier reply", runId="previous")
    workspace.setDraftText("Messaggio da conservare")
    workspace.changed.emit()
    button = named(window, "chooseReplacementModel")
    qtbot.waitUntil(button.isVisible)
    assert "non è più disponibile" in named(window, "noProviderText").property("text")
    assert not workspace.workbench.canSubmit and workspace.selectedModel == "old-picture"
    calls.clear()
    workspace.send(workspace.draftText)
    assert not calls and not workspace._pending_intents
    evaluate(button, "clicked()")
    qtbot.waitUntil(lambda: evaluate(button, "modelPopover.opened && modelBox.popup.opened"))
    evaluate(button, "modelBox.popup.close(); modelPopover.close()")
    workspace.setModel("picture")
    configure = next(call for call in calls if call[0] == "session.configure")
    assert workspace.selectedModel == "old-picture"
    configure[2]({"session": {**workspace._session, "model": "picture"}})
    qtbot.waitUntil(lambda: not button.isVisible())
    assert workspace.sessionId == "s" and workspace.selectedModel == "picture"
    assert workspace.draftText == "Messaggio da conservare"
    assert workspace.transcript.rows[-1]["body"] == "Earlier reply"
    assert not any(c[0] in {"run.start", "session.create"} for c in calls)
    workspace.send(workspace.draftText)
    assert [c[0] for c in calls].count("run.start") == 1


def test_cloud_missing_selection_ignores_filters_and_stale_catalog(cloud):
    workspace, _, _ = cloud
    workspace._backend, workspace._model = "kira_cloud", "chosen"
    workspace._catalogs["kira_cloud"] = {"available": True, "models": [{"id": "chosen"}]}
    workspace.setModelQuery("unmatched")
    assert not workspace.cloudModelUnavailable
    workspace._catalogs["kira_cloud"] = {"available": True, "models": [{"id": "another"}], "catalog_stale": True}
    assert not workspace.cloudModelUnavailable
    workspace._catalogs["kira_cloud"]["catalog_stale"] = False
    assert workspace.cloudModelUnavailable
    workspace._invalidate_cloud_catalog()
    assert not workspace.cloudModelUnavailable


def test_service_refusal_releases_request_identity_and_refreshes_in_place(ui):  # noqa: F811
    workspace, _, calls = ui
    set_account(workspace, quota())
    workspace.setDraftText("Da rivedere")
    workspace.send(workspace.draftText)
    start = next(c for c in calls if c[0] == "run.start")
    start[3]({"code": "MODEL_UNAVAILABLE"})
    assert workspace.cloudModelUnavailable and not workspace._pending_intents
    assert not workspace.busy and workspace.draftText == "Da rivedere"
    refresh = next(c for c in calls if c[0] == "backend.discover" and c[1].get("force"))
    refresh[2]({"available": True, "models": [{"id": "kira-auto"}]})
    assert not workspace.cloudModelUnavailable and workspace.draftText == "Da rivedere"
    assert sum(c[0] == "run.start" for c in calls) == 1


def test_cloud_context_acknowledgement_keeps_rejected_and_newer_chips(ui):  # noqa: F811
    workspace, _, calls = ui
    set_account(workspace, quota())
    workspace.ambient.setManualContext("Editor", "Documento", "Contesto originale")
    workspace.mentions.addChip("web", "", "@web")
    workspace.setDraftText("Da conservare")
    workspace.send(workspace.draftText)
    start = next(c for c in calls if c[0] == "run.start")
    assert "Contesto originale" in start[1]["prompt"]
    start[3]({"code": "MODEL_UNAVAILABLE"})
    assert workspace.mentions.activeChipCount == 1
    assert workspace.ambient.hasCapturedContext and workspace.draftText == "Da conservare"
    refresh = next(c for c in calls if c[0] == "backend.discover" and c[1].get("force"))
    refresh[2]({"available": True, "models": [{"id": "kira-auto"}]})
    calls.clear()
    workspace.send(workspace.draftText)
    retry = next(c for c in calls if c[0] == "run.start")
    assert retry[1]["prompt"] == start[1]["prompt"]
    workspace.ambient.setManualContext("Editor", "Documento", "Contesto nuovo")
    workspace.mentions.addChip("terminal", "", "@terminal")
    retry[2]({"run": {"id": "ok", "session_id": "s", "state": "running"}})
    assert [c["kind"] for c in workspace.mentions.activeChips] == ["terminal"]
    assert workspace.ambient.hasCapturedContext and "Contesto nuovo" in workspace.ambient.contextPreview
