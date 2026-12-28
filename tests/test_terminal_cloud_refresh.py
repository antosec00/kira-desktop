"""Kira Terminal keeps the next picker current without touching the live prompt."""

from __future__ import annotations

import asyncio
import io
import json
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from prompt_toolkit.buffer import Buffer

from kira.domain.contracts import KiraError
from kira.terminal import commands, render, script, start
from kira.terminal.app import TerminalUI
from kira.terminal.workspace import CloudRefusal, Workspace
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
    assert "https://status.kiradesktop.com/" in info
    assert workspace.cloud_catalog_stale
    workspace.connection.request.side_effect = None
    workspace.connection.request.return_value["catalog_updated_at"] = STAMP + 900
    await workspace.discover("kira_cloud")
    assert workspace.cloud_catalog_updated_at == STAMP + 900
    assert not workspace.cloud_catalog_stale


@pytest.mark.parametrize("failure", ["response", "timeout"])
@pytest.mark.parametrize(("language", "retry", "url"), [
    ("it", "/modello", "https://status.kiradesktop.com/"),
    ("en", "/model", "https://status.kiradesktop.com/en/"),
])
async def test_first_picker_failure_explains_retry_and_keeps_other_providers(
        workspace, monkeypatch, language, retry, url, failure):
    text.use_language(language)
    workspace.connection.enabled = lambda: {"codex", "kira_cloud"}

    async def unavailable(method, params, **kwargs):
        if params["backend"] == "codex":
            return {"available": True, "models": [{"id": "other"}]}
        if failure == "timeout":
            raise TimeoutError("internal detail")
        return {"available": False, "error_code": "PROVIDER_UNAVAILABLE", "error": "internal detail",
                "account": {"connected": True}, "models": []}

    workspace.connection.request.side_effect = unavailable
    choose = AsyncMock(return_value=None)
    monkeypatch.setattr(commands.panels, "choose", choose)
    monkeypatch.setattr(commands, "_open_browser", lambda *_: pytest.fail("unexpected browser"))
    await commands.model(SimpleNamespace(workspace=workspace))
    assert [item.key for item in choose.await_args.args[1]] == ["codex\0other"]
    info = choose.await_args.kwargs["info"]
    assert text.tr("Impossibile caricare il catalogo di Kira Cloud.") in info
    assert retry in info.splitlines()[1].rstrip(".").split() and info.endswith(url)
    assert "internal detail" not in info and not workspace.cloud_catalog_updated_at
    workspace.connection.request.side_effect = None
    await commands.model(SimpleNamespace(workspace=workspace))
    assert url not in choose.await_args.kwargs["info"]
    assert not workspace.cloud_catalog_stale


@pytest.mark.parametrize(("language", "command", "prompt", "new_text"), [
    ("it", "/modello", "Scrivi due righe", ""),
    ("en", "/model", "/plan Write two lines", ""),
    ("it", "/modello", "/research Le strade romane", "Nuovo messaggio"),
])
async def test_retired_model_keeps_the_chat_and_restores_the_original_draft_after_selection(
        workspace, monkeypatch, language, command, prompt, new_text):
    text.use_language(language)
    spoken = []
    workspace.changed = lambda: None
    workspace.say = lambda msg, level: spoken.append(msg)
    workspace.project = {"id": "project"}
    workspace.backend, workspace.model = "kira_cloud", "old-model"
    workspace.session = {"id": "existing", "backend": workspace.backend, "model": workspace.model}
    ui = SimpleNamespace(workspace=workspace, buffer=Buffer(), commit=lambda _: None, attachments=[{"id": "photo"}])
    workspace.connection.request.side_effect = [
        KiraError("MODEL_UNAVAILABLE", "internal detail"),
        workspace.connection.request.return_value,
        {"session": {**workspace.session, "model": "kira-auto"}},
    ]
    await TerminalUI.submit(ui, prompt)
    assert command in spoken[0] and "internal detail" not in spoken[0]
    assert workspace.model == "old-model" and not workspace.turns and ui.attachments
    assert workspace.cloud_refusal == CloudRefusal("MODEL_UNAVAILABLE", prompt)

    async def choose(title, items, *, info, selected):
        assert text.tr("Il modello scelto non è nel catalogo di Kira Cloud. Scegline un altro per continuare.") in info
        assert selected == "kira_cloud\0old-model"
        return "choose", items[0]

    monkeypatch.setattr(commands.panels, "choose", choose)
    monkeypatch.setattr(commands, "header_for", lambda _: "")
    ui.buffer.insert_text(new_text)
    await commands.model(ui)
    assert workspace.session["id"] == "existing" and workspace.model == "kira-auto"
    assert ui.buffer.text == (new_text or prompt) and ui.attachments and workspace.cloud_refusal is None
    assert [call.args[0] for call in workspace.connection.request.await_args_list] == [
        "run.start", "backend.discover", "session.configure"]


@pytest.mark.parametrize("stale", [False, True])
async def test_only_a_current_catalog_labels_a_model_missing_and_neither_blocks_retry(workspace, monkeypatch, stale):
    workspace.project = {"id": "project"}
    workspace.backend, workspace.model = "kira_cloud", "other-model"
    workspace.session = {"id": "existing", "backend": workspace.backend, "model": workspace.model}
    workspace.changed = lambda: None
    workspace.connection.request.side_effect = [
        {**workspace.connection.request.return_value, "catalog_stale": stale},
        {"run": {"id": "new", "state": "running", "session_id": "existing"}},
        {"events": []},
    ]
    choose = AsyncMock(return_value=None)
    monkeypatch.setattr(commands.panels, "choose", choose)
    await commands.model(SimpleNamespace(workspace=workspace))
    info = choose.await_args.kwargs["info"]
    assert ("Impossibile aggiornare il catalogo" in info) == stale
    assert ("Scegline" in info) != stale
    assert await workspace.send("ciao")
    assert workspace.active_turn.id == "new"


@pytest.mark.parametrize("code", ["MODEL_UNAVAILABLE", "PROVIDER_UNAVAILABLE"])
async def test_signed_out_catalog_does_not_restore_a_draft_from_a_late_refusal(workspace, code):
    workspace.project = {"id": "p"}
    workspace.backend, workspace.model = "kira_cloud", "old-model"
    workspace.session = {"id": "s", "backend": workspace.backend, "model": workspace.model}
    workspace.changed = lambda: None
    workspace.say = lambda *_: None

    async def sign_out(*_args):
        workspace.clear_cloud()
        raise KiraError(code, "not available")

    workspace.connection.request.side_effect = sign_out
    assert not await workspace.send("Message")
    assert workspace.cloud_refusal is None


@pytest.mark.parametrize(("language", "prompt", "typed", "url"), [
    ("it", "Scrivi due righe", "", "https://status.kiradesktop.com/"),
    ("en", "/plan Write two lines", "", "https://status.kiradesktop.com/en/"),
    ("it", "/research Le strade romane", "Testo nuovo", "https://status.kiradesktop.com/"),
])
async def test_temporary_outage_preserves_draft_without_a_model_change(workspace, language, prompt, typed, url):
    text.use_language(language)
    workspace.project = {"id": "p"}
    workspace.backend, workspace.model = "kira_cloud", "selected-model"
    workspace.session = {"id": "s", "backend": workspace.backend, "model": workspace.model}
    workspace.changed = lambda: None
    spoken = []
    workspace.say = lambda msg, level: spoken.append(msg)
    ui = SimpleNamespace(workspace=workspace, buffer=Buffer(), attachments=[{"id": "photo"}])
    ui.buffer.insert_text(typed)
    workspace.connection.request.side_effect = KiraError("PROVIDER_UNAVAILABLE", "internal detail")
    await TerminalUI.submit(ui, prompt)
    assert spoken[0].endswith(url) and "internal detail" not in spoken[0] and "/model" not in spoken[0]
    assert ui.buffer.text == (typed or prompt) and ui.attachments == [{"id": "photo"}]
    assert workspace.cloud_refusal is None and not workspace.turns and workspace.model == "selected-model"
    workspace.connection.request.assert_awaited_once()


@pytest.mark.parametrize(("language", "code", "expected"), [
    ("en", "MODEL_UNAVAILABLE", "--model."),
    ("it", "MODEL_UNAVAILABLE", "--modello."),
    ("en", "PROVIDER_UNAVAILABLE", "https://status.kiradesktop.com/en/"),
    ("it", "PROVIDER_UNAVAILABLE", "https://status.kiradesktop.com/"),
])
async def test_script_preserves_the_cloud_refusal_code(workspace, tmp_path, monkeypatch, language, code, expected):
    text.use_language(language)
    monkeypatch.chdir(tmp_path)
    conn = workspace.connection
    conn.paths = SimpleNamespace(**{key: tmp_path / key for key in ("config", "data", "state", "runtime")})
    conn.open, conn.close, conn.take_notices = AsyncMock(), AsyncMock(), lambda: []
    monkeypatch.setattr(script, "Connection", lambda: conn)
    conn.request.side_effect = [
        {"projects": [{"id": "p", "root": str(tmp_path)}]},
        {"sessions": []},
        {"session": {"id": "s", "backend": "kira_cloud", "model": "old-model"}},
        KiraError(code, "internal detail"),
    ]
    out = io.StringIO()
    result = await script.run_script("Hi", as_json=True, allow=False, continue_last=False,
                                     model="kira_cloud:old-model", out=out, err=io.StringIO())
    payload = json.loads(out.getvalue())
    assert result == script.EXIT_FAILED and payload["state"] == "not_started"
    assert payload["error"]["code"] == code and payload["error"]["message"].endswith(expected)
    assert "internal detail" not in out.getvalue()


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
@pytest.mark.parametrize("raised", [True, False])
async def test_auth_failure_drops_cached_models(workspace, monkeypatch, code, raised):
    await workspace.discover("kira_cloud")
    workspace.cloud_refusal = CloudRefusal("MODEL_UNAVAILABLE", "Previous account")
    if raised:
        workspace.connection.request.side_effect = KiraError(code, "unavailable")
    else:
        workspace.connection.request.return_value = {"available": False, "error_code": code}
    choose = AsyncMock(return_value=None)
    monkeypatch.setattr(commands.panels, "choose", choose)
    await commands.model(SimpleNamespace(workspace=workspace))
    assert choose.await_args.args[1] == []
    info = choose.await_args.kwargs["info"]
    assert "/provider" in info and "status.kiradesktop.com" not in info
    assert not workspace.kira_cloud and not workspace.cloud_catalog_updated_at
    assert workspace.cloud_refusal is None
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
