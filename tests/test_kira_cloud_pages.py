"""Kira Cloud catalog size, pagination and last-known results."""

import tempfile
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
    data = catalog(129)
    backend = await connected_backend(tmp_path, None, monkeypatch, models=data)
    try:
        first = await backend.discover()
        assert [row["id"] for row in first["models"]] == [row["id"] for row in data["data"]]
        with monkeypatch.context() as patch:
            async def fail():
                raise httpx.ReadTimeout("catalog timeout")
            patch.setattr(backend, "_load_catalog", fail)
            failed = await backend.discover(force=True)
            assert failed["available"] and failed["catalog_stale"]
            assert len(failed["models"]) == 129 and all(m["catalog_fallback"] for m in failed["models"])
            assert (await backend.discover())["catalog_stale"]
        fresh = await backend.discover(force=True)
        assert not fresh.get("catalog_stale") and fresh["models"] == first["models"]
    finally:
        await backend.close()


async def test_large_catalog_over_real_ipc(tmp_path, monkeypatch):
    data = catalog(950)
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
            assert 0 < len(first["models"]) < len(data["data"])
            assert _json_size(first) <= MAX_DISCOVERY_BYTES
            async with Client(paths) as client:
                result = await client.request(method, {**params, "force": True})
                assert [row["id"] for row in result["models"]] == [row["id"] for row in data["data"]]
                assert "next_cursor" not in result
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
