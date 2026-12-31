"""Private service and simulated OpenAI HTTPS. No network or project outside the fixtures."""
import asyncio
import base64
import json
from pathlib import Path
import tempfile

import httpx
import pytest
import pytest_asyncio

from kira.backends.openai_api import OpenAIApiBackend
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from test_image_edit_service import STROKES, answer_of, png, scene, turn
from test_kira_cloud_voice import wav_bytes
from test_service_direct_context import message, response

IMAGE = "gpt-image-2.6-flare"
AUDIO = "gpt-4o-mini-tts"
API = "openai_api"


@pytest_asyncio.fixture
async def media(monkeypatch, tmp_path):
    sent, contexts = [], []
    pictures = png(scene())

    def respond(request):
        assert request.url.host == "api.openai.com"
        assert request.headers["authorization"] == "Bearer synthetic-media"
        sent.append(request)
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": name} for name in (IMAGE, AUDIO, "gpt-6.3-astra")]})
        assert request.method == "POST"
        if request.url.path == "/v1/responses/input_tokens":
            return httpx.Response(200, json={"input_tokens": 100})
        if request.url.path == "/v1/responses":
            return response([message("Synthetic answer")])
        if request.url.path == "/v1/audio/speech":
            return httpx.Response(200, content=wav_bytes())
        assert request.url.path in ("/v1/images/generations", "/v1/images/edits")
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(pictures).decode()}]})

    class Client(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **{**kwargs, "transport": httpx.MockTransport(respond)})

    original = OpenAIApiBackend.run

    async def record(self, ctx):
        contexts.append(ctx)
        return await original(self, ctx)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(OpenAIApiBackend, "run", record)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with tempfile.TemporaryDirectory(prefix="koaim-") as home:
        service = Service(Paths(*(Path(home) / part for part in ("config", "data", "state", "run"))))
        await service.start()
        try:
            project = (await service.dispatch("project.create", {
                "name": "Media", "root": str(tmp_path), "permission": "project_write"}))["project"]
            await service.dispatch("settings.update", {"openai_api_enabled": True, "kira_cloud_enabled": False})
            await service.dispatch("backend.account", {
                "backend": API, "action": "configure", "api_key": "synthetic-media"})
            yield service, project["id"], sent, contexts
        finally:
            await service.close()


async def chat(media, model, **settings):
    service, project, _, _ = media
    return (await service.dispatch("session.create", {
        "backend": API, "model": model, "project_id": project, "settings": settings}))["session"]


def isolated(ctx):
    assert not ctx.supplied_context and not ctx.history and not ctx.client_tools
    assert not ctx.settings["tools"] and ctx.context_save is None and ctx.guidance is None
    assert ctx.request_input is None and ctx.context_catalog is None and ctx.client_tool_call is None


async def test_image_creation_editor_and_local_version_lineage(media, tmp_path):
    service, project, sent, contexts = media
    session = await chat(media, IMAGE)
    seed = await turn(service, session, "Synthetic sample", "first")
    source = answer_of(service, seed)
    assert Path(source["path"]).parent == tmp_path / "generated_images"
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "select", "strokes": STROKES})
    edit = prepared["image_edit"]
    edited = await turn(service, session, "Synthetic edit", "modify",
                        image_edit=edit, attachments=[source["id"], edit["highlight"]])
    picture = answer_of(service, edited)
    assert picture["edit"] == {"kind": "result", "tool": "select",
                               "source": source["id"], "outcome": "recomposed"}
    versions = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": picture["id"]})
    assert versions["root"] == source["id"] and len(versions["versions"]) == 2
    assert [r.url.path for r in sent] == ["/v1/images/generations", "/v1/images/edits"]
    assert sent[1].content.count(b'name="image[]"') == 2
    assert b"Synthetic sample" not in sent[1].content
    assert not service.store.all("SELECT * FROM direct_context_states")
    for ctx in contexts:
        isolated(ctx)
        assert ctx.save_generated_audio is None
    rows = service.store.events(edited["id"])["events"]
    assert any(e["type"] == "tool.completed" and e["payload"]["name"] == "openai_api.image_generation" for e in rows)
    assert any(e["type"] == "artifact.created" and e["payload"]["source"] == API for e in rows)
    assert not any(e["type"] == "context.supplied" for e in rows)
    with pytest.raises(KiraError):
        await service.dispatch("session.context.compact", {
            "session_id": session["id"], "project_id": project, "request_id": "no-compaction"})


async def test_spoken_text_uses_chat_voice_and_respects_read_only_project(media, tmp_path):
    service, project, sent, contexts = media
    session = await chat(media, AUDIO, voice={"model": AUDIO, "voice": "alloy"})
    assert session["settings"]["voice"]["voice"] == "alloy"
    voice = {"model": AUDIO, "voice": "marin", "speed": 1.25, "instructions": "Clear"}
    await service.dispatch("session.configure", {
        "project_id": project, "session_id": session["id"], "model": AUDIO, "voice": voice})
    await service.dispatch("project.update", {"project_id": project, "permission": "read_only"})
    done = await turn(service, session, "Speak this one message", "speech")
    isolated(contexts[0])
    assert contexts[0].save_generated_image is None
    assert len(sent) == 1 and sent[0].url.path == "/v1/audio/speech"
    assert json.loads(sent[0].content) == {
        **voice, "input": "Speak this one message", "response_format": "wav"}
    rows = service.store.events(done["id"])["events"]
    clip = next(e["payload"]["audio"] for e in rows if e["type"] == "message.completed")
    assert clip["ai_generated"] and Path(clip["path"]).read_bytes() == wav_bytes()
    assert not clip["in_project"] and not (tmp_path / "generated_audio").exists()
    assert any(e["type"] == "tool.completed" and e["payload"]["name"] == "openai_api.audio_generation" for e in rows)
    assert not any(e["type"] == "artifact.created" for e in rows)


@pytest.mark.parametrize("model", [IMAGE, AUDIO])
async def test_no_automatic_media_calls(media, model):
    service, project, sent, contexts = media
    session = await chat(media, model)
    ids = {"project_id": project, "session_id": session["id"]}
    for method, params in [
        ("goal.start", {**ids, "objective": "No media", "request_id": "auto"}),
        ("queue.add", {"session_id": session["id"], "prompt": "Queued", "request_id": "queued"}),
        ("trigger.create", {**ids, "kind": "cron", "schedule": "@daily", "prompt": "Scheduled"}),
        ("team.start", {"project_id": project, "request_id": "team", "goal": "No media",
                        "mode": "automatic", "backend": API, "model": model}),
    ]:
        with pytest.raises(KiraError) as err:
            await service.dispatch(method, params)
        assert err.value.code == "UNSUPPORTED"
    assert not contexts and not sent and not service.store.all("SELECT * FROM runs")


async def test_timer_created_before_media_selection_is_paused(media):
    from datetime import UTC, datetime

    service, project, sent, _ = media
    session = await chat(media, "gpt-6.3-astra")
    ids = {"project_id": project, "session_id": session["id"]}
    await service.dispatch("trigger.create", {**ids, "kind": "cron", "schedule": "@daily", "prompt": "Scheduled"})
    await service.dispatch("session.configure", {**ids, "model": AUDIO})
    assert not await service.triggers.evaluate_tick(now_dt=datetime(2026, 12, 10, 9, tzinfo=UTC))
    trigger = (await service.dispatch("trigger.list", ids))["triggers"][0]
    assert trigger["status"] == "paused" and not trigger["enabled"] and not sent


async def test_wrong_media_refused_before_any_run(media, tmp_path):
    service, project, sent, contexts = media
    session = await chat(media, AUDIO)
    source = tmp_path / "sample.png"
    source.write_bytes(png(scene()))
    photo = (await service.dispatch("attachment.import", {"path": str(source)}))["attachment"]
    for extra in ({"attachments": [photo["id"]]}, {"prompt": "a" * 4097}):
        with pytest.raises(KiraError):
            await service.dispatch("run.start", {
                "session_id": session["id"], "prompt": "Audio", "request_id": "invalid", **extra})
    await service.dispatch("session.configure", {"project_id": project, "session_id": session["id"], "model": IMAGE})
    with pytest.raises(KiraError):
        await service.dispatch("session.configure", {
            "project_id": project, "session_id": session["id"], "model": IMAGE, "voice": {"model": IMAGE}})
    with pytest.raises(KiraError):
        await service.dispatch("run.start", {
            "session_id": session["id"], "prompt": "", "attachments": [photo["id"]], "request_id": "empty"})
    await asyncio.sleep(0)
    assert not contexts and not sent and not service.store.all("SELECT * FROM runs")


async def test_image_reference_is_scoped_to_the_current_provider_generation(media):
    service, project, sent, _ = media
    session = await chat(media, IMAGE)
    await turn(service, session, "First image", "first")
    await turn(service, session, "Follow up", "second")
    assert [r.url.path for r in sent] == ["/v1/images/generations", "/v1/images/edits"]
    await service.dispatch("settings.update", {"ollama_enabled": True})
    ids = {"project_id": project, "session_id": session["id"], "reasoning_effort": ""}
    await service.dispatch("session.switch", {
        **ids, "request_id": "away", "backend": "ollama", "model": "synthetic"})
    await service.dispatch("session.switch", {
        **ids, "request_id": "back", "backend": API, "model": IMAGE})
    await turn(service, session, "New generation", "third")
    assert sent[-1].url.path == "/v1/images/generations"
    assert json.loads(sent[-1].content)["prompt"] == "New generation"


async def test_switching_model_disables_then_restores_the_agent_loop(media):
    service, project, sent, contexts = media
    model = "gpt-6.3-astra"
    session = await chat(media, model, tools=True, reasoning_effort="high", web_search="cached")
    ids = {"project_id": project, "session_id": session["id"]}
    await turn(service, session, "Synthetic text history", "text")
    assert contexts[-1].context_save is not None
    await service.dispatch("session.configure", {**ids, "model": IMAGE})
    sent.clear()
    await turn(service, session, "Synthetic image", "picture")
    isolated(contexts[-1])
    assert len(sent) == 1 and sent[0].url.path == "/v1/images/generations"
    assert b"Synthetic text history" not in sent[0].content
    await service.dispatch("session.configure", {**ids, "model": model})
    await turn(service, session, "Synthetic follow-up", "follow-up")
    assert sent[-1].url.path == "/v1/responses"
    assert contexts[-1].context_save and contexts[-1].settings["tools"]
    assert json.loads(sent[-1].content)["reasoning"]["effort"] == "high"


async def test_media_replay_is_idempotent_and_plan_mode_preserves_project(media, tmp_path):
    service, _, sent, _ = media
    session = await chat(media, IMAGE)
    params = {"session_id": session["id"], "prompt": "Synthetic", "mode": "plan", "request_id": "once"}
    first = (await service.dispatch("run.start", params))["run"]
    if task := service.tasks.get(first["id"]):
        await asyncio.wait_for(asyncio.shield(task), 10)
    repeated = (await service.dispatch("run.start", params))["run"]
    assert first["id"] == repeated["id"] and repeated["state"] == "completed" and len(sent) == 1
    assert not (tmp_path / "generated_images").exists()
    assert Path(answer_of(service, first)["path"]).is_relative_to(service.paths.artifacts)
