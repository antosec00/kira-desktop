"""Kira Cloud catalog size, pagination and last-known results."""

import json
import tempfile
import time
from pathlib import Path

import httpx
import pytest

from kira.backends.ollama import MAX_DISCOVERY_BYTES, _json_size
from kira.client import Client
from kira.domain.catalog_pages import CatalogPages
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from kira.ui.ipc import LocalClient
from test_kira_cloud import connected_backend


def catalog(count):
    return {"data": [{"id": f"model-{i}", "name": f"Modello {i} • prova"} for i in range(count)]}


async def test_catalog_past_128_and_stale_recovery(tmp_path, monkeypatch):
    data = {**catalog(129), "catalog_updated_at": 1_700_000_000}
    backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
    try:
        first = await backend.discover()
        assert first["catalog_updated_at"] == 1_700_000_000
        data["catalog_updated_at"] += 60
        assert (await backend.discover())["catalog_updated_at"] == first["catalog_updated_at"]
        assert [row["id"] for row in first["models"]] == [row["id"] for row in data["data"]]
        with monkeypatch.context() as patch:
            async def fail():
                raise httpx.ReadTimeout("catalog timeout")
            patch.setattr(backend, "_load_catalog", fail)
            failed = await backend.discover(force=True)
            assert failed["catalog_updated_at"] == first["catalog_updated_at"]
            assert failed["available"] and failed["catalog_stale"]
            assert len(failed["models"]) == 129 and all(m["catalog_fallback"] for m in failed["models"])
            assert (await backend.discover())["catalog_stale"]
        fresh = await backend.discover(force=True)
        assert fresh["catalog_updated_at"] == 1_700_000_060
        assert not fresh.get("catalog_stale") and fresh["models"] == first["models"]
    finally:
        await backend.close()


async def test_large_catalog_over_real_ipc(tmp_path, monkeypatch):
    data = {**catalog(950), "catalog_updated_at": 1_700_000_000}
    with tempfile.TemporaryDirectory(prefix="kira-pages-") as runtime:
        paths = Paths(tmp_path / "config", tmp_path / "data", tmp_path / "state", Path(runtime))
        service = Service(paths)
        await service.start()
        try:
            monkeypatch.setattr(service.providers, "enabled", lambda name: True)
            backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
            service._control_backends["kira_cloud"] = backend
            method = "backend.discover"
            params = {"backend": "kira_cloud"}
            first = await service.dispatch(method, params)
            cursor = first["next_cursor"]
            follow = await service.dispatch(method, {**params, "cursor": cursor})
            assert first["catalog_updated_at"] == follow["catalog_updated_at"] == data["catalog_updated_at"]
            assert 0 < len(first["models"]) < len(data["data"])
            assert _json_size(first) <= MAX_DISCOVERY_BYTES
            async with Client(paths) as client:
                result = await client.request(method, {**params, "force": True})
                assert [row["id"] for row in result["models"]] == [row["id"] for row in data["data"]]
                assert "next_cursor" not in result
                assert result["catalog_updated_at"] == data["catalog_updated_at"]
                for invalid in [cursor, "bad", 1, None]:
                    with pytest.raises(KiraError) as err:
                        await client.request(method, {**params, "cursor": invalid})
                    assert err.value.code == "INVALID_ARGUMENT"
        finally:
            await service.close()


def test_qt_catalog_only_delivered_when_complete(qapp, monkeypatch):
    client = LocalClient("unused")
    client.compatible = True
    sent = []
    monkeypatch.setattr(client.socket, "write", sent.append)
    results, errors = [], []
    client.request("backend.discover", {"backend": "kira_cloud", "force": True}, results.append, errors.append)
    client._deliver({"id": next(iter(client._pending)), "result": {
        "available": True, "models": [{"id": "a"}], "next_cursor": "rev:1"}})
    assert not results and not errors and b"force" not in sent[-1]
    client._deliver({"id": next(iter(client._pending)), "result": {
        "available": True, "models": [{"id": "b"}]}})
    assert results == [{"available": True, "models": [{"id": "a"}, {"id": "b"}]}]
    assert not errors and not client._pending


def test_repeated_cursor_rejected():
    pages = CatalogPages()
    page = {"available": True, "models": [{"id": "a"}], "next_cursor": "rev:1"}
    assert pages.append(page) == "rev:1"
    with pytest.raises(KiraError, match="cursor"):
        pages.append(page)


@pytest.mark.parametrize("timestamp", [None, True, 0, -1, 1_700_000_000.0, 1_700_000_000_000, "supplier-note",
                                       {"source": "supplier-note"}, int(time.time()) + 86_400])
async def test_invalid_or_missing_timestamp_uses_fetch_time(tmp_path, monkeypatch, timestamp):
    data = {**catalog(1), "metadata": {"source": "supplier-note"}}
    if timestamp is not None:
        data["catalog_updated_at"] = timestamp
    backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
    try:
        start = int(time.time())
        first = await backend.discover()
        assert type(first["catalog_updated_at"]) is int
        assert start <= first["catalog_updated_at"] <= int(time.time())
        assert "supplier-note" not in json.dumps(first)
        data["data"] = None
        failed = await backend.discover(force=True)
        assert failed["catalog_stale"] and failed["catalog_updated_at"] == first["catalog_updated_at"]
    finally:
        await backend.close()


async def test_stale_pages_after_language_change_keep_timestamp(tmp_path, monkeypatch):
    data = {**catalog(950), "catalog_updated_at": 1_700_000_000}
    backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
    try:
        first = await backend.discover()
        backend.account.language = "en"
        backend._catalog_loaded_at = 0.0  # Invalidated by the service on language change.
        data["data"] = None
        stale = await backend.discover()
        with pytest.raises(KiraError):
            await backend.discover(cursor=first["next_cursor"])
        follow = await backend.discover(cursor=stale["next_cursor"])
        assert stale["catalog_stale"] and follow["catalog_stale"]
        assert stale["catalog_updated_at"] == follow["catalog_updated_at"] == first["catalog_updated_at"]
    finally:
        await backend.close()


async def test_retired_selection_never_probes_tools_or_sends_a_turn(tmp_path, monkeypatch):
    from test_kira_cloud import context

    requests = []
    backend = await connected_backend(tmp_path, lambda req: requests.append(req), monkeypatch, models=catalog(3))
    events = []
    try:
        # A fresh, complete list is sufficient even when the selection is an old image model.
        hits = []
        backend.client.event_hooks["request"].append(_record_requests(hits))
        outcome = await backend.run(context(tmp_path, events, model="retired-picture", tools=True))
        assert outcome["state"] == "failed"
        assert outcome["outcome"] == {"provider": "kira_cloud", "error_code": "model_unavailable"}
        assert not requests and hits == [("GET", "/v1/models")]
        assert not any(event.get("tools_verified") for _, event in events)
    finally:
        await backend.close()
        await backend.account.close()


def _record_requests(hits):
    async def record(request):
        hits.append((request.method, request.url.path))
    return record


@pytest.mark.parametrize("broken", [[], [{"id": "other"}, {}], None])
async def test_unusable_list_preserves_known_capabilities_without_confirming_a_removal(tmp_path, monkeypatch, broken):
    data = {"data": [{"id": "photo", "capabilities": {"image_output": True}}]}
    backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
    try:
        assert "image_output" in (await backend.prepare_model("photo"))["capabilities"]
        data["data"] = broken
        assert (await backend.discover(force=True))["catalog_stale"]
        assert "image_output" in (await backend.prepare_model("photo"))["capabilities"]
        with pytest.raises(KiraError) as failure:
            await backend.prepare_model("other")
        assert failure.value.code == "PROVIDER_UNAVAILABLE"
        data["data"] = [{"id": "other"}]
        assert (await backend.prepare_model("other"))["name"] == "other"
        with pytest.raises(KiraError) as missing:
            await backend.prepare_model("photo")
        assert missing.value.code == "MODEL_UNAVAILABLE"
    finally:
        await backend.close()
        await backend.account.close()


@pytest.mark.parametrize(("language", "hint"), [("it", "Riprova"), ("en", "Try again")])
async def test_first_catalog_failure_is_not_a_model_removal(tmp_path, monkeypatch, language, hint):
    backend = await connected_backend(tmp_path, None, monkeypatch)
    backend.account.language = language

    async def offline(*args, **kwargs):
        return httpx.Response(503, request=httpx.Request("GET", args[0]))

    monkeypatch.setattr(backend.client, "get", offline)
    try:
        with pytest.raises(KiraError) as failure:
            await backend.prepare_model("selected")
        assert failure.value.code == "PROVIDER_UNAVAILABLE" and hint in str(failure.value)
        assert not backend._details
    finally:
        await backend.close()
        await backend.account.close()


async def test_late_catalog_refusal_does_not_expire_new_login(tmp_path, monkeypatch):
    backend = await connected_backend(tmp_path, None, monkeypatch)

    async def changed_account(*args, **kwargs):
        backend.account.token = "new-session"
        return httpx.Response(401)

    monkeypatch.setattr(backend.client, "get", changed_account)
    try:
        with pytest.raises(KiraError) as failure:
            await backend.prepare_model("selected")
        assert failure.value.code == "AUTH_REQUIRED"
        assert backend.account.token == "new-session" and not backend.account.session_expired
    finally:
        await backend.close()
        await backend.account.close()
