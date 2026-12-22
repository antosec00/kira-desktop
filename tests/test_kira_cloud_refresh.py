"""Explicit Kira Cloud refreshes, cached discovery and stale catalog warnings."""

import pytest
from PySide6.QtCore import QMetaObject

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from test_kira_cloud import connected_backend
from test_ui_kira_cloud_quota import account, evaluate, named, quota, set_account, ui  # noqa: F401


def test_refresh_buttons_and_stale_warning(ui, qtbot, monkeypatch):  # noqa: F811
    workspace, window, calls = ui
    set_account(workspace, quota())
    window.setProperty("page", 1)
    evaluate(window, "modelsPage.show('kira_cloud')")
    workspace.kiraCloudAccount._busy = False
    workspace.kiraCloudAccount.changed.emit()
    qtbot.wait(120)
    catalog = workspace._catalogs["kira_cloud"]
    for request in list(calls):
        if request[0] == "backend.discover" and request[1]["backend"] == "kira_cloud":
            request[2](catalog)
    calls.clear()
    usage = []
    monkeypatch.setattr(workspace.accountUsage, "refresh", lambda: usage.append(True))
    warning = named(window, "kiraCloudStaleCatalog")
    assert not warning.isVisible()
    assert QMetaObject.invokeMethod(named(window, "kiraCloudRefreshBtn"), "clicked")
    assert any(r[0] == "backend.account" and r[1]["action"] == "refresh" for r in calls)
    assert usage
    request, = [r for r in calls if r[0] == "backend.discover"]
    assert request[1]["backend"] == "kira_cloud" and request[1]["force"] is True
    request[2]({**catalog, "catalog_stale": True})
    qtbot.waitUntil(warning.isVisible)
    calls.clear()
    assert QMetaObject.invokeMethod(named(window, "modelsRefreshButton"), "clicked")
    request, = [r for r in calls if r[0] == "backend.discover"]
    assert request[1]["force"] is True
    request[2](catalog)
    qtbot.waitUntil(lambda: not warning.isVisible())


def test_click_during_auto_discovery_queues_one_forced_request(account):  # noqa: F811
    workspace, calls = account
    workspace.discover("kira_cloud")
    assert "force" not in calls[0][1]
    workspace.refreshModels("kira_cloud")
    workspace.refreshModels("kira_cloud")
    assert len(calls) == 1
    calls[0][2]({"available": True, "models": []})
    assert len(calls) == 2 and calls[1][1]["force"] is True
    workspace.refreshModels("kira_cloud")
    calls[1][2]({"available": True, "models": []})
    assert len(calls) == 2
    workspace.refreshModels("ollama")
    assert calls[-1][1] == {"backend": "ollama"}


async def test_force_bypasses_cache_only_on_cloud(tmp_path, monkeypatch):
    service = Service(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    await service.start()
    try:
        monkeypatch.setattr(service.providers, "enabled", lambda name: True)
        data = {"data": [{"id": "first"}]}
        backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
        service._control_backends["kira_cloud"] = backend
        params = {"backend": "kira_cloud"}
        first = await service.dispatch("backend.discover", params)
        assert [m["id"] for m in first["models"]] == ["first"]
        data["data"].append({"id": "second"})
        cached = await service.dispatch("backend.discover", params)
        assert len(cached["models"]) == 1
        updated = await service.dispatch("backend.discover", {**params, "force": True})
        assert [m["id"] for m in updated["models"]] == ["first", "second"]
        for invalid in ({**params, "force": 1}, {"backend": "ollama", "force": True}):
            with pytest.raises(KiraError) as error:
                await service.dispatch("backend.discover", invalid)
            assert error.value.code == "INVALID_ARGUMENT"
    finally:
        await service.close()
