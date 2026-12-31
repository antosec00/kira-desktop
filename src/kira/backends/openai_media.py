"""Standalone OpenAI Image and Speech requests. No agent loop or chat history."""
from __future__ import annotations

import asyncio
import base64
import re
from typing import TYPE_CHECKING

import httpx

from kira.backends.ollama import cancellable
from kira.backends.openai_responses import ResponsesError, decode
from kira.domain import voice
from kira.domain.audio_files import MAX_AUDIO_BYTES, audio_type
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.image_edit import ASPECT_RATIOS, MAX_IMAGES, MIN_REFERENCES, TOOLS

if TYPE_CHECKING:
    from kira.backends.openai_api import OpenAIApiBackend

_IMAGE = re.compile(r"gpt-image-\d+(?:\.\d+)?(?:-(?:mini|sunburst|flare))?(?:-\d{4}-\d{2}-\d{2})?")
_AUDIO = re.compile(r"(?:tts-1(?:-hd)?|gpt-4o-mini-tts)(?:-\d{4}-\d{2}-\d{2})?")
_STANDARD = ("alloy", "ash", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer")
_EXTRA = ("ballad", "verse", "marin", "cedar")
_IMAGE_LIMIT = 48 * 1024 * 1024


def media_kind(model: str) -> str:
    if _IMAGE.fullmatch(model):
        return "image"
    return "audio" if _AUDIO.fullmatch(model) else ""


def catalog_entry(model: str) -> Json:
    kind = media_kind(model)
    if not kind:
        return {}
    image = kind == "image"
    row: Json = {"id": model, "name": model, "maker": "OpenAI",
                 "supported_reasoning_efforts": [], "tools_verified": False, "access_verified": False,
                 "capabilities": {"tools": False, "images": image, "streaming": False, "cancellation": True,
                                  "resume": False, "usage": image, "context_controls": False, "steering": False,
                                  "image_generation": image, "audio_generation": not image}}
    if image:
        row.update(max_reference_images=MAX_IMAGES, image_edit_tools=list(TOOLS))
    else:
        modern = model.startswith("gpt-4o-mini-tts")
        voices = _STANDARD + (_EXTRA if modern else ())
        row["audio"] = voice.audio_spec({"kind": "audio", "audio": {
            "voices": [{"id": name, "name": name.title()} for name in voices],
            "max_input_chars": 4096, "formats": ["wav"],
            "controls": {"speed": {"min": 0.25, "max": 4.0}, "instructions": modern}}})
    return row


def _size(model: str, ratio: str) -> str:
    if ratio in {"1:1", "3:2", "2:3"}:
        return {"1:1": "1024x1024", "3:2": "1536x1024", "2:3": "1024x1536"}[ratio]
    if ratio in ASPECT_RATIOS and model.startswith("gpt-image-2"):
        if ratio in {"16:9", "9:16"}:
            return "1536x864" if ratio == "16:9" else "864x1536"
        width, height = (int(n) for n in ratio.split(":"))
        scale = round((1_048_576 / (width * height)) ** 0.5 / 16) * 16
        return f"{width * scale}x{height * scale}"
    return "auto"


def _png(part: Json) -> bytes:
    url = part.get("image_url") if isinstance(part, dict) else None
    if (not isinstance(url, str) or not url.startswith("data:image/png;base64,")
            or len(url) > 12_000_024 or part.get("type") != "input_image"):
        raise ResponsesError("Invalid image reference", state="failed")
    data = base64.b64decode(url.split(",", 1)[1], validate=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ResponsesError("Image reference must be PNG", state="failed")
    return data


async def _image(backend: OpenAIApiBackend, ctx: RunContext, headers: dict[str, str],
                 tool_id: str) -> tuple[Json, Json]:
    if ctx.save_generated_image is None or not ctx.prompt.strip():
        raise ResponsesError("An image prompt and image storage are required", state="failed")
    refs = list(ctx.image_inputs.get(ctx.run_id) or [])
    edit = ctx.image_edit or {}
    if edit:
        tool = edit.get("tool")
        if tool not in TOOLS or len(refs) < MIN_REFERENCES[tool]:
            raise ResponsesError("Invalid image editor references", state="failed")
    elif not refs and ctx.generated_image_inputs:
        refs = (await ctx.generated_image_inputs())[:MAX_IMAGES]
    if len(refs) > MAX_IMAGES:
        raise ResponsesError("Too many image references", state="failed")
    body = {"model": ctx.model, "prompt": ctx.prompt.strip(), "output_format": "png",
            "size": _size(ctx.model, str(edit.get("aspect_ratio", "")))}
    route = "/images/edits" if refs else "/images/generations"
    kwargs: Json = {"json": body}
    if refs:
        kwargs = {"data": body, "files": [
            ("image[]", (f"reference-{i}.png", _png(part), "image/png")) for i, part in enumerate(refs)]}
    async with backend.client.stream("POST", route, headers=headers, timeout=httpx.Timeout(600, connect=10),
                                     **kwargs) as response:
        await backend._admission(response)
        payload = decode(await backend._bounded_body(response, _IMAGE_LIMIT))
    await backend._usage(ctx, payload, 0)
    rows = payload.get("data")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ResponsesError("OpenAI returned no usable image")
    value = rows[0].get("b64_json")
    if not isinstance(value, str) or len(value) > 44_739_244:
        raise ResponsesError("Invalid OpenAI image response")
    data = base64.b64decode(value, validate=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ResponsesError("Expected a PNG image from OpenAI")
    record = dict(await ctx.save_generated_image(data, "image/png", tool_id))
    preview = record.pop("preview", None)
    attachments = [{**preview, "path": record["path"]}] if isinstance(preview, dict) else []
    return ({"ok": True, "count": 1, "path": record["path"], "images": [record]},
            {"content": "", "attachments": attachments})


async def _speech(backend: OpenAIApiBackend, ctx: RunContext, headers: dict[str, str],
                  tool_id: str) -> tuple[Json, Json]:
    if ctx.save_generated_audio is None or ctx.image_inputs.get(ctx.run_id) or ctx.image_edit:
        raise ResponsesError("Speech requires text and audio storage", state="failed")
    spec = catalog_entry(ctx.model)["audio"]
    plan = voice.plan(spec, ctx.prompt.strip(), voice.options_for(ctx.model, ctx.settings.get("voice")))
    if plan["problem"]:
        raise ResponsesError("Check the speech text length and voice options", state="failed")
    body = {key: value for key, value in plan["body"].items()
            if key in {"input", "voice", "speed", "instructions", "response_format"}}
    body["model"] = ctx.model
    async with backend.client.stream("POST", "/audio/speech", headers=headers, json=body) as response:
        await backend._admission(response)
        data = await backend._bounded_body(response, MAX_AUDIO_BYTES)
    if audio_type(data) != ("wav", "audio/wav"):
        raise ResponsesError("Expected a WAV file from OpenAI")
    record = await ctx.save_generated_audio(data, "audio/wav", tool_id)
    clip = {**record, "model": ctx.model, "model_name": ctx.model, "voice": body["voice"],
            "chars": plan["chars"], "ai_generated": True}
    return {"ok": True, **clip}, {"content": "", "audio": clip}


async def media_run(backend: OpenAIApiBackend, ctx: RunContext) -> Json:
    """Only the current prompt and explicit media references reach these endpoints."""
    kind = media_kind(ctx.model)
    if (not kind or ctx.output_schema is not None or ctx.session.get("team_id")
            or any(t.get("name") in {"team", "goal"} for t in ctx.client_tools)):
        return {"state": "failed", "error": "Select a text model for agent work"}
    if ctx.cancel.is_set():
        return {"state": "cancelled"}
    tool_id = f"{ctx.run_id}:openai:{kind}"
    name = f"openai_api.{kind}_generation"
    await ctx.emit("tool.started", {"tool_id": tool_id, "name": name, "source": "openai_api",
                                   "arguments": {"model": ctx.model}})
    try:
        headers = await backend._headers(await backend._account(ctx.settings.get("openai_account_id")))
        request = _image if kind == "image" else _speech
        result, message = await cancellable(request(backend, ctx, headers, tool_id), ctx.cancel)
    except asyncio.CancelledError:
        await ctx.emit("tool.completed", {"tool_id": tool_id, "name": name, "result": {"ok": False,
                       "status": "unconfirmed"}})
        if not ctx.cancel.is_set():
            raise
        return {"state": "cancelled", "outcome": {"remote_generation_termination_confirmed": False}}
    except (ResponsesError, KiraError, httpx.HTTPError, TimeoutError, ValueError, OSError) as exc:
        error = str(exc) if isinstance(exc, ResponsesError) else "OpenAI media request or storage failed"
        await ctx.emit("tool.completed", {"tool_id": tool_id, "name": name,
                       "result": {"ok": False, "error": {"code": "media_failed", "message": error}}})
        return {"state": "failed", "error": error, "outcome": exc.details if isinstance(exc, ResponsesError) else {}}
    await ctx.emit("tool.completed", {"tool_id": tool_id, "name": name, "result": result})
    await ctx.emit("message.completed", {"item_id": tool_id, **message})
    return {"state": "completed", "outcome": {"model": ctx.model, "tool_rounds": 0}}
