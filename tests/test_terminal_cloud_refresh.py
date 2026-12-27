"""Kira Terminal keeps the next picker current without touching the live prompt."""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kira.domain.contracts import KiraError
from kira.terminal import commands, render, start
from kira.terminal.workspace import Workspace
from kira.ui import text

STAMP = 1_700_000_000


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    previous = text.current_language()
    text.use_language("it")
    connection = SimpleNamespace(
        paths=SimpleNamespace(config=tmp_path), alive=True, enabled=lambda: {"kira_cloud"},
        request=AsyncMock(return_value={"available": True, "models": [{"id": "kira-auto"}],
                                        "catalog_updated_at": STAMP, "account": {"connected": True}}),
    )
    ws = Workspace(connection, render.Renderer(width=80), commit=lambda _: pytest.fail("unexpected output"),
                   changed=lambda: pytest.fail("unexpected redraw"))
    ws.kira_cloud = {"connected": True}
    yield ws
    text.use_language(previous)


async def _run_clock(workspace, monkeypatch, steps):
    """Advance the scheduler's own clocks without changing the event loop."""
    wall = mono = 0

    async def tick(seconds):
        nonlocal wall, mono
        assert seconds == 5
        try:
            wall_delta, mono_delta = next(steps)
        except StopIteration:
            raise asyncio.CancelledError from None
        wall += wall_delta
        mono += mono_delta

    monkeypatch.setattr(start, "asyncio", SimpleNamespace(sleep=tick))
    monkeypatch.setattr(start, "time", SimpleNamespace(time=lambda: wall, monotonic=lambda: mono))
    with pytest.raises(asyncio.CancelledError):
        await start.refresh_cloud_catalog(workspace)


async def test_cloud_only_after_fifteen_minutes_and_on_resume(workspace, monkeypatch):
    workspace.connection.enabled = lambda: {"kira_cloud", "codex"}
    workspace.backend, workspace.model = "codex", "other"
    workspace.models["codex"] = [{"id": "other"}]
    original = workspace.models.copy()

    def steps():
        yield from [(5, 5)] * 179
        assert workspace.models == original
        yield 5, 5
        assert workspace.connection.request.await_count == 1
        yield 120, 5  # Linux: suspend did not count against monotonic time
        yield 5, 5
        yield 120, 120  # a clock that includes sleep
        yield 5, 5

    await _run_clock(workspace, monkeypatch, steps())
    assert workspace.connection.request.await_count == 3
    for call in workspace.connection.request.await_args_list:
        assert call.args == ("backend.discover", {"backend": "kira_cloud", "force": True, "language": "it"})
    assert workspace.models["codex"] == original["codex"]
    assert workspace.cloud_catalog_updated_at == STAMP
    assert (workspace.backend, workspace.model) == ("codex", "other")


async def test_wait_for_enabled_signed_in_cloud_and_live_connection(workspace, monkeypatch):
    def steps():
        workspace.connection.enabled = lambda: {"codex"}
        yield 1000, 1000
        workspace.connection.enabled = lambda: {"kira_cloud"}
        workspace.kira_cloud = {"connected": False}
        yield 60, 60
        workspace.kira_cloud = {"connected": True}
        workspace.connection.alive = False
        yield 120, 5
        assert workspace.connection.request.await_count == 0
        workspace.connection.alive = True
        yield 5, 5

    await _run_clock(workspace, monkeypatch, steps())
    workspace.connection.request.assert_awaited_once()


async def test_coalesce_discovery_and_ignore_late_result_after_signout(workspace):
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(*args, **kwargs):
        started.set()
        await release.wait()
        return {"available": True, "models": [{"id": "old"}], "catalog_updated_at": STAMP}

    workspace.connection.request.side_effect = slow
    first = asyncio.create_task(workspace.discover("kira_cloud", force=True))
    await started.wait()
    second = asyncio.create_task(workspace.discover("kira_cloud", force=True))
    await asyncio.sleep(0)
    workspace.clear_cloud()
    release.set()
    assert await asyncio.gather(first, second) == [[], []]
    workspace.connection.request.assert_awaited_once()
    assert workspace.cloud_catalog_updated_at == 0
    assert "kira_cloud" not in workspace.models


@pytest.mark.parametrize(("language", "pattern"), [("it", "%d/%m/%Y %H:%M"), ("en", "%Y-%m-%d %H:%M")])
async def test_picker_keeps_last_success_on_failure(workspace, monkeypatch, language, pattern):
    text.use_language(language)
    await workspace.discover("kira_cloud")
    workspace.connection.request.side_effect = TimeoutError()
    choose = AsyncMock(return_value=None)
    monkeypatch.setattr(commands.panels, "choose", choose)
    await commands.model(SimpleNamespace(workspace=workspace))
    assert workspace.connection.request.await_args.args[1]["force"] is True
    assert choose.await_args.args[1][0].key == "kira_cloud\0kira-auto"
    info = choose.await_args.kwargs["info"]
    assert datetime.fromtimestamp(STAMP).strftime(pattern) in info
    assert text.tr("Impossibile aggiornare il catalogo. Sono visibili gli ultimi modelli disponibili.") in info
    assert workspace.cloud_catalog_stale
    workspace.connection.request.side_effect = None
    workspace.connection.request.return_value["catalog_updated_at"] = STAMP + 900
    await workspace.discover("kira_cloud")
    assert workspace.cloud_catalog_updated_at == STAMP + 900
    assert not workspace.cloud_catalog_stale


async def test_new_login_does_not_join_previous_pending_request(workspace):
    started = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]

    async def slow(*args, **kwargs):
        index = workspace.connection.request.await_count - 1
        started[index].set()
        await release[index].wait()
        return {"available": True, "models": [{"id": str(index)}], "account": {"connected": True}}

    workspace.connection.request.side_effect = slow
    old = asyncio.create_task(workspace.discover("kira_cloud"))
    await started[0].wait()
    workspace.clear_cloud()
    new = asyncio.create_task(workspace.discover("kira_cloud"))
    await asyncio.wait_for(started[1].wait(), 2)
    release[0].set()
    assert await old == []
    joined = asyncio.create_task(workspace.discover("kira_cloud"))
    await asyncio.sleep(0)
    release[1].set()
    assert await new == await joined == [{"id": "1"}]
    assert workspace.connection.request.await_count == 2
    assert workspace.kira_cloud["connected"]


async def test_account_timeout_preserves_scheduled_catalog_checks(workspace, monkeypatch):
    workspace.changed = lambda: None
    workspace.connection.request.side_effect = TimeoutError()
    await workspace.refresh_kira_cloud()
    workspace.connection.request.side_effect = None
    await _run_clock(workspace, monkeypatch, iter([(1000, 1000)]))
    assert workspace.cloud_catalog_updated_at == STAMP


@pytest.mark.parametrize("code", ["AUTH_REQUIRED", "PROVIDER_DISABLED"])
async def test_auth_failure_drops_cached_models(workspace, code):
    await workspace.discover("kira_cloud")
    workspace.connection.request.side_effect = KiraError(code, "unavailable")
    assert await workspace.discover("kira_cloud", force=True) == []
    assert not workspace.kira_cloud and not workspace.cloud_catalog_updated_at
    assert "kira_cloud" not in workspace.models


@pytest.mark.parametrize(("language", "label"), [("it", "Piano sospeso"), ("en", "Plan suspended")])
async def test_payment_hold_keeps_console_access_and_replaces_the_quota(workspace, monkeypatch, language, label):
    text.use_language(language)
    workspace.changed = lambda: None
    status = {"connected": True, "payment_required": True, "plan_label": "Kira Start",
              "quota": {"month": {"used_pct": 85}}}
    workspace.connection.request.return_value = status
    await workspace.refresh_kira_cloud()
    assert workspace.month_used() is None
    page = commands.quota_page(workspace, status)
    assert label in page.plain and "Console" in page.plain
    choose = AsyncMock(return_value=None)
    monkeypatch.setattr(commands.panels, "choose", choose)
    await commands.kira_cloud_account(SimpleNamespace(workspace=workspace, width=lambda: 96, renderer=workspace.renderer))
    assert label in choose.await_args.kwargs["info"]
    workspace.connection.request.return_value = {**status, "payment_required": False, "plan_active": True}
    await workspace.refresh_kira_cloud()
    assert workspace.month_used() == 85


async def test_payment_refusal_refreshes_without_a_stale_quota_warning(workspace, monkeypatch):
    workspace.changed = lambda: None
    workspace.backend = "kira_cloud"
    workspace.kira_cloud = {"connected": True, "quota": {"month": {"used_pct": 85}}}
    workspace.connection.request.side_effect = TimeoutError()
    monkeypatch.setattr(workspace, "_show_error", lambda turn: None)
    turn = SimpleNamespace(replay=False, run={"outcome": {"error_code": "payment_required"}}, usage={})
    workspace._turn_ended(turn)
    await asyncio.gather(*workspace._tasks)
    workspace.connection.request.assert_awaited_once_with("backend.account", {"backend": "kira_cloud", "action": "refresh"})
    assert workspace.month_used() is None and not workspace.quota_warned
    assert workspace.kira_cloud["payment_required"]
