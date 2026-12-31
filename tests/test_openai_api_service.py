"""API-key provider integration through service dispatch, a private database and synthetic HTTPS."""
import asyncio
import json
from pathlib import Path
import tempfile

import httpx
import pytest
import pytest_asyncio

from kira.domain import ambient, safe_git
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.pricing import calculate_cost_telemetry, openai_api_pricing, usage_amounts
from kira.domain.providers import (GOAL_BACKENDS, IN_PROCESS_BACKENDS, OPT_IN_PROVIDERS, PROVIDERS,
                                   TEAM_BACKENDS, WEB_BACKENDS, effective_tools)
from kira.service.desktop import native_environment
from kira.service.provider_routing import BACKENDS, PROVIDER_SETTINGS
from kira.service.server import Service
from kira.tools.runner import command_environment
from test_service_direct_context import Transport, run

API = "openai_api"
MODEL = "gpt-6.3-astra"
SYNTHETIC = "synthetic-openai-key-for-offline-tests"


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    transport = Transport()
    calls = []

    def respond(request):
        assert request.url.host == "api.openai.com"
        assert request.headers["authorization"] == "Bearer " + SYNTHETIC
        calls.append(request.url.path)
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": MODEL}, {"id": "text-embedding-3-small"}]})
        if request.url.path == "/v1/responses/input_tokens":
            return httpx.Response(200, json={"input_tokens": 100})
        assert request.url.path == "/v1/responses"
        return transport(request)

    class Client(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **{**kwargs, "transport": httpx.MockTransport(respond)})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    with tempfile.TemporaryDirectory(prefix="koai-") as folder:
        paths = Paths(*(Path(folder) / name for name in ("config", "data", "state", "runtime")))
        service = Service(paths)
        await service.start()
        try:
            project = (await service.dispatch("project.create", {
                "root": str(tmp_path), "name": "Synthetic", "permission": "project_write"}))["project"]
            yield service, project["id"], calls, transport
        finally:
            await service.close()


async def configure(service, key=SYNTHETIC):
    return await service.dispatch("backend.account", {"backend": API, "action": "configure", "api_key": key})


async def chat(api):
    service, project_id, _, _ = api
    await configure(service)
    await service.dispatch("settings.update", {"openai_api_enabled": True})
    return (await service.dispatch("session.create", {
        "backend": API, "model": MODEL, "project_id": project_id,
        "settings": {"reasoning_effort": "max", "tools": True, "token_budget": 50000}}))["session"]


def test_registration_and_environment(monkeypatch):
    assert BACKENDS == PROVIDERS and PROVIDERS.count(API) == 1
    assert all(API in backends for backends in (
        IN_PROCESS_BACKENDS, WEB_BACKENDS, TEAM_BACKENDS, GOAL_BACKENDS, OPT_IN_PROVIDERS))
    assert {"web_search", "tools", "reasoning_effort"} <= PROVIDER_SETTINGS[API]
    assert "openai_account_id" not in PROVIDER_SETTINGS[API]
    assert not effective_tools(API, False)
    monkeypatch.setenv("OPENAI_API_KEY", SYNTHETIC)
    assert "OPENAI_API_KEY" not in native_environment()
    assert "OPENAI_API_KEY" not in command_environment()
    assert "OPENAI_API_KEY" not in safe_git.environment()
    assert "OPENAI_API_KEY" not in ambient._helper_environment()


def test_astra_standard_estimate_long_prompts_writes_and_unpriced_ids():
    standard = openai_api_pricing(MODEL, 272000)
    assert (standard.input_per_m, standard.cached_input_per_m, standard.output_per_m) == (8, .4, 40)
    long = openai_api_pricing(MODEL + "-2026-12-01", 272001)
    assert (long.input_per_m, long.cached_input_per_m, long.output_per_m) == (16, .8, 60)
    usage = {"input_tokens": 300000, "cached_input_tokens": 100000,
             "cache_creation_input_tokens": 50000, "cache_creation_12h_input_tokens": 10000,
             "output_tokens": 2000, "source": API, "model": MODEL}
    expected = (150000 * 16 + 100000 * .8 + 40000 * 20 + 10000 * 40 + 2000 * 60) / 1e6
    assert usage_amounts(usage, "codex", "") == (302000, expected)
    telemetry = calculate_cost_telemetry(usage)
    assert telemetry["total_cost_usd"] == expected and telemetry["billing_mode"] == "api"
    assert openai_api_pricing("gpt-unpriced") is None
    assert not calculate_cost_telemetry({**usage, "model": "gpt-unpriced"})["measured"]
    assert usage_amounts({**usage, "charged_usd": .01}, API, MODEL)[1] == .01


async def test_offline_preparation_never_contacts_an_off_provider(api):
    service, _, calls, _ = api
    assert not service.settings()["openai_api_enabled"]
    assert (await configure(service))["account"]["source"] == "saved"
    assert service.redactor.text(SYNTHETIC) == "[REDACTED]"
    assert (await service.dispatch("backend.discover", {"backend": API}))["disabled"]
    with pytest.raises(KiraError) as exc:
        await service.dispatch("backend.account", {"backend": API, "action": "check"})
    assert exc.value.code == "PROVIDER_DISABLED"
    assert not calls
    assert SYNTHETIC not in json.dumps(await service.dispatch("backend.account", {"backend": API, "action": "status"}))
    await service.dispatch("settings.update", {"openai_api_enabled": True})
    checked = await service.dispatch("backend.account", {"backend": API, "action": "check"})
    assert checked["account"]["checked"] and checked["account"]["model_count"] == 1
    catalog = await service.dispatch("backend.discover", {"backend": API})
    assert [row["id"] for row in catalog["models"]] == [MODEL]
    assert "max" in catalog["models"][0]["supported_reasoning_efforts"]
    assert calls == ["/v1/models", "/v1/models"]
    assert not (await configure(service, ""))["account"]["configured"]
    assert API not in service._control_backends
    with pytest.raises(KiraError) as exc:
        await service.prepare_provider(API, {})
    assert exc.value.code == "AUTH_REQUIRED"


async def test_session_switch_never_inherits_identity_or_hosted_search(api):
    service, project, _, _ = api
    await configure(service)
    await service.dispatch("settings.update", {"openai_api_enabled": True, "ollama_enabled": True})
    session = (await service.dispatch("session.create", {
        "project_id": project, "backend": "ollama", "model": "synthetic",
        "settings": {"web_search": "live"}}))["session"]
    switch = {"project_id": project, "session_id": session["id"], "backend": API, "model": MODEL,
              "reasoning_effort": "high", "request_id": "switch-to-api"}
    with pytest.raises(KiraError):
        await service.dispatch("session.switch", {**switch, "account_id": "no-plan"})
    switched = (await service.dispatch("session.switch", switch))["session"]
    assert switched["settings"]["web_search"] == "disabled"
    assert "openai_account_id" not in switched["settings"]
    with pytest.raises(KiraError):
        await service.dispatch("session.create", {"project_id": project, "backend": API, "model": MODEL,
                                                  "settings": {"openai_account_id": "no-plan"}})
    with pytest.raises(KiraError):
        await service.dispatch("backend.account", {"backend": API, "action": "configure", "api_key": None})
    with pytest.raises(KiraError):
        await service.dispatch("backend.account", {"backend": API, "action": "status", "token": "ignored"})


async def test_real_service_context_tools_local_usage_and_rotation(api, tmp_path):
    service, project, _, transport = api
    session = await chat(api)
    params = {"project_id": project, "session_id": session["id"]}
    transport.tool_requested = True
    await run(service, session, "Write the synthetic test result", "api-tools")
    assert (tmp_path / "result.txt").read_text() == "verified"
    body = transport.requests[0][1]
    assert body["reasoning"]["effort"] == "max"
    assert not any(tool.get("type") == "web_search" for tool in body["tools"])
    await service.dispatch("session.web.update", {**params, "web_search": "cached"})
    turn = await run(service, session, "Continue", "api-continue")
    event = next(e["payload"] for e in service.store.events(turn["id"])["events"] if e["type"] == "usage")
    assert event["source"] == API and event["model"] == MODEL
    assert usage_amounts(event, "codex", "other") == (110, .0012)
    assert any(tool.get("type") == "web_search" and tool["external_web_access"] is False
               for tool in transport.requests[-1][1]["tools"])
    context = await service.dispatch("session.context", params)
    assert context["policy"]["context_window"] == 1_050_000
    assert context["account_id"] == ""
    identity = service.openai_api_accounts.auth.identity()
    assert identity not in json.dumps(context)
    assert service.contexts.data.load(session)["account_id"] == identity
    usage = await service.dispatch("backend.usage", {"backend": API})
    assert usage["local_usage"]["requests"] == 3 and usage["local_usage"]["runs"] == 2
    assert usage["account"]["connected"] and usage["scope"] == "kira_recorded"
    assert SYNTHETIC not in json.dumps(service._snapshot(project, bounded=False))
    await configure(service, "different-synthetic-key")
    assert service.contexts.data.load(session) is None
    await service.dispatch("backend.account", {"backend": API, "action": "logout"})
    assert not (await service.dispatch("session.context", params))["account_id"]


async def test_manual_compaction_has_separate_metered_usage(api):
    service, project, _, _ = api
    session = await chat(api)
    await run(service, session, "A synthetic project constraint", "seed")
    params = {"project_id": project, "session_id": session["id"], "request_id": "compact"}
    await service.dispatch("session.context.compact", params)
    if task := service.contexts.tasks.get("compact"):
        await asyncio.wait_for(asyncio.shield(task), 10)
    event = await service.dispatch("session.context.compact", params)
    assert event["operation"]["status"] == "completed", event["operation"]
    usage = (await service.dispatch("backend.usage", {"backend": API}))["local_usage"]
    assert usage["context_compaction_requests"] == 2 and usage["requests"] == 3


async def test_unknown_price_pauses_bounded_automation_but_allows_manual_work(api):
    from datetime import UTC, datetime

    service, project, calls, _ = api
    await configure(service)
    await service.dispatch("settings.update", {"openai_api_enabled": True})
    session = (await service.dispatch("session.create", {
        "backend": API, "model": "gpt-unknown-price", "project_id": project,
        "settings": {"cost_budget_usd": 3.0}}))["session"]
    ids = {"project_id": project, "session_id": session["id"]}
    result = await service.dispatch("goal.start", {**ids, "request_id": "auto",
        "objective": "Run a synthetic task", "max_cycles": 2})
    assert result["autonomous"]["pause_reason"] == "price_unavailable"
    await service.dispatch("trigger.create", {**ids, "kind": "cron", "schedule": "@daily", "prompt": "Run"})
    assert not await service.triggers.evaluate_tick(now_dt=datetime(2026, 12, 10, 9, tzinfo=UTC))
    trigger = (await service.dispatch("trigger.list", ids))["triggers"][0]
    assert trigger["pause_reason"] == "price_unavailable" and not trigger["enabled"]
    assert trigger["status"] == "paused" and not calls
    toggled = await service.dispatch("trigger.toggle", {
        "project_id": project, "trigger_id": trigger["id"], "enabled": False})
    assert "pause_reason" not in toggled["trigger"]
    assert "pause_reason" not in service.triggers.session_budget_status(
        {**session, "settings": {"token_budget": 1000}})
    await run(service, session, "Continue manually", "manual")


async def test_team_rejects_chatgpt_identity_and_pauses_before_unpriced_run(api):
    service, project, calls, _ = api
    await configure(service)
    await service.dispatch("settings.update", {"openai_api_enabled": True})
    params = {"project_id": project, "request_id": "start", "backend": API,
              "model": "gpt-unknown-price", "mode": "automatic", "goal": "Check the sample data"}
    with pytest.raises(KiraError):
        await service.dispatch("team.start", {**params, "settings": {"openai_account_id": "not-an-api-key"}})
    result = await service.dispatch("team.start", {**params, "settings": {"cost_budget_usd": .5}})
    team_id = result["team"]["id"]
    if task := service.teams.tasks.get(team_id):
        await asyncio.wait_for(asyncio.shield(task), 10)
    team = (await service.dispatch("team.snapshot", {"team_id": team_id}))["team"]
    assert team["pause_reason"] == "price_unavailable" and team["state"] == "paused"
    assert not calls


async def test_key_cannot_change_mid_request_and_reloads_before_redaction(api):
    service, project, _, _ = api
    session = await chat(api)
    store = service.store.db
    store.execute("INSERT INTO runs (id, session_id, request_id, prompt, state, created_at, updated_at) "
                  "VALUES ('busy',?,'req','p','running','2026-01-01','2026-01-01')", (session["id"],))
    for action in ("configure", "logout"):
        with pytest.raises(KiraError) as err:
            payload = {"backend": API, "action": action}
            if action == "configure":
                payload["api_key"] = "new-synthetic-key"
            await service.dispatch("backend.account", payload)
        assert err.value.code == "BUSY"
    store.execute("UPDATE runs SET state='completed' WHERE id='busy'")
    await service.dispatch("settings.update", {"openai_api_enabled": False})
    restarted = Service(service.paths)
    await service.close()
    await restarted.start()
    try:
        assert restarted.redactor.text(SYNTHETIC) == "[REDACTED]"
        assert restarted.openai_api_accounts.auth.status()["configured"]
        assert not restarted.providers.enabled(API)
        context = await restarted.dispatch("session.context", {"project_id": project, "session_id": session["id"]})
        assert context["account_id"] == ""
        assert not restarted._control_backends
    finally:
        await restarted.close()


async def test_image_only_queue_reaches_responses_without_saving_inline_pixels(api, tmp_path):
    from PySide6.QtGui import QImage

    service, project, _, transport = api
    session = await chat(api)
    await service.dispatch("queue.pause", {"project_id": project})
    source = tmp_path / "sample.png"
    image = QImage(5, 7, QImage.Format.Format_RGB32)
    image.fill(0xFF542631)
    assert image.save(str(source))
    photo = (await service.dispatch("attachment.import", {"path": str(source)}))["attachment"]
    item = (await service.dispatch("queue.add", {"session_id": session["id"], "request_id": "queued-image",
                                                 "prompt": "", "attachments": [photo["id"]]}))["item"]
    assert item["attachments"] == [photo]
    await service.dispatch("queue.resume", {"project_id": project})
    async with asyncio.timeout(15):
        while not transport.requests or service.tasks:
            await asyncio.sleep(.01)
    request = transport.requests[-1][1]
    assert "data:image/png;base64," in json.dumps(request["input"])
    state = service.store.db.execute("SELECT items FROM direct_context_states WHERE session_id=?",
                                     (session["id"],)).fetchone()[0]
    assert "data:image" not in state and photo["id"] in state
