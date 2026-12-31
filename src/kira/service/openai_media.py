"""Admission and isolated run context for manually requested OpenAI images and speech."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from kira.backends.openai_media import catalog_entry, media_kind
from kira.domain import voice
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.image_edit import available_tools

if TYPE_CHECKING:
    from kira.service.server import Service


def kind(session: Json) -> str:
    return media_kind(str(session.get("model", ""))) if session.get("backend") == "openai_api" else ""


def require_conversation(session: Json) -> None:
    if kind(session):
        raise KiraError("UNSUPPORTED", "OpenAI image and speech models require a manual request")


def validate(session: Json, prompt: str, attachments: list[str], edit: Json | None) -> None:
    """Refuse an invalid media request before saving it or making any provider request."""
    media = kind(session)
    if not media:
        return
    model = session["model"]
    entry = catalog_entry(model)
    if media == "audio":
        if attachments or edit is not None:
            raise KiraError("UNSUPPORTED_IMAGES", "A speech model accepts text only")
        options = voice.options_for(model, session["settings"].get("voice"))
        if voice.plan(entry["audio"], prompt.strip(), options)["problem"]:
            raise KiraError("INVALID_ARGUMENT", "Invalid text or voice options for this speech model")
    else:
        if not prompt.strip():
            raise KiraError("INVALID_ARGUMENT", "An image prompt is required")
        limit = entry["max_reference_images"]
        if len(attachments) > limit or (edit and edit["tool"] not in available_tools(
                entry["image_edit_tools"], vision=entry["capabilities"]["images"], limit=limit)):
            raise KiraError("UNSUPPORTED_IMAGES", "Unsupported reference images or edit tool for this image model")


async def _forbidden(*_args: object) -> Json:
    raise KiraError("UNSUPPORTED", "Image and speech generation cannot execute agent tools")


def context(service: Service, session: Json, project: Json, run: Json, mode: str,
            cancel: asyncio.Event) -> RunContext:
    """Only the current message and its approved attachments, never the project or chat transcript."""
    run_id = run["id"]
    images: dict[str, list[Json]] = {}
    settings: Json = {"tools": False}
    if kind(session) == "image":
        images, _ = service.image_inputs.for_context(run_id, [])
        options = service.generated_images.attach(session, project, run_id, mode, {})
    else:
        if "voice" in session["settings"]:
            settings["voice"] = session["settings"]["voice"]
        options = service.generated_audio.attach(session, project, run_id, mode, {})
    return RunContext(run_id=run_id, prompt=run["prompt"], cancel=cancel, mode=mode,
                      project={"permission": project["permission"]},
                      session={"backend": session["backend"], "model": session["model"], "settings": settings},
                      supplied_context="", image_inputs=images, disable_native_agents=True,
                      emit=lambda name, payload: service.emit(run_id, name, payload),
                      execute_tool=_forbidden, approve=_forbidden, **options)
