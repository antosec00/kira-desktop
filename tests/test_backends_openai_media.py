"""Isolated image/edit and speech contracts; synthetic payloads never leave the test."""
import asyncio
import base64
import json

import httpx
import pytest

from kira.backends.openai_api import OpenAIApiAccount, OpenAIApiBackend
from kira.backends.openai_media import catalog_entry, media_kind
from test_backends_openai_chatgpt import context

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-image"
WAV = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"synthetic-audio"


@pytest.fixture
def media(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    auth = OpenAIApiAccount(tmp_path / "profile")
    auth.configure("fixture")
    ctx, events, _ = context(tmp_path)
    ctx.session.update(backend="openai_api", model="gpt-image-2.6-flare", settings={})
    ctx.history = [{"role": "user", "content": "previous-turn"}]
    ctx.assistant_instructions = "private-instructions"
    ctx.prompt = "synthetic input"
    received = []

    async def save(data, mime, tool_id):
        received.append((data, mime, tool_id))
        record = {"path": "output", "mime": mime, "bytes": len(data)}
        if mime == "image/png":
            record["preview"] = {"id": "test-preview"}
        return record

    ctx.save_generated_image = save
    ctx.save_generated_audio = save
    return auth, ctx, events, received


async def run(media, handle):
    auth, ctx, _, _ = media
    backend = OpenAIApiBackend(auth, transport=httpx.MockTransport(handle))
    try:
        return await backend.run(ctx)
    finally:
        await backend.close()


@pytest.mark.parametrize("model,kind", [
    ("gpt-image-2.6-sunburst", "image"), ("gpt-image-2-2026-04-21", "image"),
    ("gpt-image-1-mini", "image"), ("gpt-4o-mini-tts-2025-12-15", "audio"),
    ("tts-1-hd", "audio"), ("gpt-6.3-astra", ""), ("gpt-realtime-2.1-mini", ""),
    ("gpt-4o-mini-transcribe", ""), ("gpt-image-2/other", "")])
def test_supported_media_families(model, kind):
    assert media_kind(model) == kind
    if kind:
        row = catalog_entry(model)
        assert not row["capabilities"]["tools"] and not row["capabilities"]["steering"]
        assert row["capabilities"][kind + "_generation"] is True


@pytest.mark.parametrize("edit", [False, True])
async def test_image_api_does_not_send_history_or_accept_a_url_in_place_of_bytes(media, edit):
    _, ctx, events, received = media
    if edit:
        ctx.image_inputs = {ctx.run_id: [{"type": "input_image", "detail": "auto",
            "image_url": "data:image/png;base64," + base64.b64encode(PNG).decode()}]}
        ctx.image_edit = {"tool": "format", "aspect_ratio": "16:9"}

    def handle(request):
        assert request.headers["authorization"] == "Bearer fixture"
        assert request.url.path == ("/v1/images/edits" if edit else "/v1/images/generations")
        assert b"private-instructions" not in request.content and b"previous-turn" not in request.content
        assert b"Fixture project" not in request.content
        if edit:
            assert b'name="image[]"' in request.content and PNG in request.content
            assert b"1536x864" in request.content
        else:
            assert json.loads(request.content)["prompt"] == ctx.prompt
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})

    assert (await run(media, handle))["state"] == "completed"
    assert received == [(PNG, "image/png", f"{ctx.run_id}:openai:image")]
    assert events[-1][1]["attachments"][0]["id"] == "test-preview"
    assert events[-2][1]["name"] == "openai_api.image_generation"


async def test_speech_only_sends_text_and_validated_voice_configuration(media):
    _, ctx, events, received = media
    ctx.session["model"] = "gpt-4o-mini-tts"

    def handle(request):
        assert request.url.path == "/v1/audio/speech"
        assert json.loads(request.content) == {"model": ctx.model, "input": ctx.prompt,
                                               "response_format": "wav", "voice": "alloy"}
        return httpx.Response(200, content=WAV)

    assert (await run(media, handle))["state"] == "completed"
    assert received[0][:2] == (WAV, "audio/wav")
    assert events[-1][1]["audio"]["ai_generated"]
    assert events[-2][1]["name"] == "openai_api.audio_generation"


@pytest.mark.parametrize("case", ["empty", "wrong_type", "refused", "too_many", "goal", "cancel", "long_speech"])
async def test_no_files_or_automatic_retries_on_invalid_media(media, case):
    _, ctx, events, received = media
    if case == "too_many":
        ctx.image_inputs = {ctx.run_id: [{}] * 5}
    if case == "goal":
        ctx.client_tools = [{"name": "goal"}]
    if case == "cancel":
        ctx.cancel = asyncio.Event()
        ctx.cancel.set()
    if case == "long_speech":
        ctx.session["model"] = "tts-1"
        ctx.prompt = "a" * 4097
    calls = []

    def handle(request):
        calls.append(request)
        if case == "empty":
            return httpx.Response(200, json={"data": [{"url": "https://example.invalid/never"}]})
        if case == "refused":
            return httpx.Response(403, json={"error": {"message": "secret-from-request"}})
        return httpx.Response(200, json={"data": [{"b64_json": "YWJj"}]})

    result = await run(media, handle)
    assert result["state"] in {"cancelled", "failed"} and not received
    assert len(calls) == int(case in {"empty", "wrong_type", "refused"})
    assert "secret-from-request" not in str(events) + str(result)
