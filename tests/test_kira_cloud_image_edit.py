"""Kira Cloud and the picture editor: catalog fields, explicit format, the turn's own pictures only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from test_kira_cloud import IMAGE_MODELS, MODELS, PICTURE_URL, chunk, connected_backend, image_context, sse

EDIT_MODELS = {"object": "list", "data": [
    *MODELS["data"],
    {"id": "private-text", "name": "Private", "context_length": 64_000, "max_output_tokens": 8000,
     "capabilities": {"vision": False, "tools": True, "reasoning": False, "temperature": True, "prompt_cache": False},
     "data_retention": {"mode": "zero", "days": None, "label": "Conservazione   zero",
                        "labels": {"it": "Conservazione zero", "en": "Zero data retention", "fr": "Zéro", "de": 3}},
     "pricing": {"usd": {"input_per_mtok": 0.2, "output_per_mtok": 0.8}}},
    {"id": "nano-banana-3", "name": "Nano Banana 3", "context_length": 131072, "max_output_tokens": 16000,
     "capabilities": {"vision": True, "image_output": True, "files": False, "tools": False, "reasoning": False,
                      "temperature": False, "prompt_cache": False,
                      "image_edit_tools": ["describe", "style", "select", "erase", "format", "paint"]},
     "max_reference_images": 14,
     "data_retention": {"mode": "retained", "days": 30, "label": "Senza conservazione zero (fino a 30 giorni)",
                        "labels": {"it": "Senza conservazione zero (fino a 30 giorni)",
                                   "en": "No zero data retention (up to 30 days)"}},
     "pricing": {"eur": {"per_image": 0.0501, "per_reference_image": 0.002526},
                 "usd": {"per_image": 0.0541, "per_reference_image": 0.002728}}},
    {"id": "seedream", "name": "Seedream", "context_length": 8192,
     "capabilities": {"vision": True, "image_output": True, "image_edit_tools": ["describe", "style"]},
     "max_reference_images": 10, "data_retention": {"mode": "zero", "days": 7},
     "pricing": {"eur": {"per_image": 0.03, "per_reference_image": None}}},
    {"id": "recraft", "name": "Recraft", "context_length": 4096,
     "capabilities": {"vision": False, "image_output": True, "image_edit_tools": []},
     "max_reference_images": 0, "data_retention": {"mode": "mystery"},
     "pricing": {"eur": {"per_image": 0.04, "per_reference_image": None}}},
]}
SOURCE = {"type": "input_image", "image_url": "data:image/png;base64,U09VUkNF", "detail": "auto"}
ZONE = {"type": "input_image", "image_url": "data:image/png;base64,Wk9ORQ==", "detail": "auto"}


async def test_catalog_rows_carry_the_editor_tools_retention_and_reference_price(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backend = await connected_backend(tmp_path, lambda request: httpx.Response(404), monkeypatch, EDIT_MODELS)
    try:
        rows = {row["id"]: row for row in (await backend.discover())["models"]}
        banana = rows["nano-banana-3"]
        # Known tools only, in the editor's order.
        assert banana["image_edit_tools"] == ["describe", "style", "select", "erase", "format"]
        assert banana["data_retention"] == {
            "mode": "retained", "days": 30, "label": "Senza conservazione zero (fino a 30 giorni)",
            "labels": {"it": "Senza conservazione zero (fino a 30 giorni)", "en": "No zero data retention (up to 30 days)"}}
        assert banana["pricing"]["per_image"] == 0.0501 and banana["pricing"]["per_reference_image"] == 0.002526
        assert rows["seedream"]["image_edit_tools"] == ["describe", "style"]
        # Days only go with a declared retention, and Kira shows only the gateway's words: a field
        # that breaks either rule, or has an unknown mode, is not shown at all.
        assert "data_retention" not in rows["seedream"]
        assert rows["seedream"]["pricing"]["per_reference_image"] is None
        assert rows["recraft"]["image_edit_tools"] == [] and "data_retention" not in rows["recraft"]
        # Every model carries the retention the catalog states, with the gateway's words in one line;
        # the editor's fields are only for picture models.
        assert rows["private-text"]["data_retention"] == {
            "mode": "zero", "days": None, "label": "Conservazione zero",
            "labels": {"it": "Conservazione zero", "en": "Zero data retention"}}
        assert "image_edit_tools" not in rows["private-text"]
        assert not {"image_edit_tools", "data_retention"} & set(rows["kira-auto"])
        assert "per_reference_image" not in rows["kira-auto"]["pricing"]
    finally:
        await backend.close()
        await backend.account.close()
    # An older catalog that does not list the tools: the row does not invent them.
    older = await connected_backend(tmp_path / "older", lambda request: httpx.Response(404), monkeypatch, IMAGE_MODELS)
    try:
        rows = {row["id"]: row for row in (await older.discover())["models"]}
        assert "image_edit_tools" not in rows["kira-image"] and "data_retention" not in rows["kira-image"]
        assert rows["kira-image"]["pricing"]["per_reference_image"] is None
    finally:
        await older.close()
        await older.account.close()


async def test_an_edit_sends_its_own_pictures_and_the_chosen_format_never_one_read_in_the_text(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return sse(chunk({"images": [{"type": "image_url", "image_url": {"url": PICTURE_URL}}]}, "stop"))

    backend = await connected_backend(tmp_path, handler, monkeypatch, EDIT_MODELS)
    asked = 0

    async def latest() -> list[dict[str, Any]]:
        nonlocal asked
        asked += 1
        return [SOURCE]

    try:
        events: list[tuple[str, dict[str, Any]]] = []
        prompt = "Seleziona — Nella prima immagine cambia solo la zona evidenziata nella seconda: un poster 16:9."
        ctx, saved = image_context(tmp_path, events, model="nano-banana-3", prompt=prompt)
        ctx.image_inputs = {"run-1": [SOURCE, ZONE]}
        ctx.generated_image_inputs = latest
        ctx.image_edit = {"tool": "select"}
        assert (await backend.run(ctx))["state"] == "completed"
        (sent,) = requests
        # No format for a selection, even with a ratio in the user's words.
        assert "image_config" not in sent
        assert sent["messages"] == [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": SOURCE["image_url"], "detail": "auto"}},
            {"type": "image_url", "image_url": {"url": ZONE["image_url"], "detail": "auto"}}]}]
        started = next(payload for kind, payload in events if kind == "tool.started")
        assert started["arguments"]["edit"] == "select" and started["arguments"]["reference_images"] == 2
        assert len(saved) == 1

        # Format: the ratio chosen in the editor, whatever numbers the text holds.
        ctx, _ = image_context(tmp_path, [], model="nano-banana-3",
                               prompt="Formato — Allarga la scena al formato 21:9: aggiungi un quadro 4:3.")
        ctx.image_inputs = {"run-1": [SOURCE]}
        ctx.generated_image_inputs = latest
        ctx.image_edit = {"tool": "format", "aspect_ratio": "21:9"}
        assert (await backend.run(ctx))["state"] == "completed"
        assert requests[-1]["image_config"] == {"aspect_ratio": "21:9"}
        ctx, _ = image_context(tmp_path, [], model="nano-banana-3", prompt="Formato — 4:3")
        ctx.image_inputs = {"run-1": [SOURCE]}
        ctx.image_edit = {"tool": "format", "aspect_ratio": "7:5"}
        assert (await backend.run(ctx))["state"] == "completed"
        assert "image_config" not in requests[-1]
        # The chat's other pictures never join an edit.
        assert asked == 0
    finally:
        await backend.close()
        await backend.account.close()


async def test_a_tool_the_catalog_has_not_turned_on_is_refused_before_anything_is_sent(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return sse(chunk({"images": [{"type": "image_url", "image_url": {"url": PICTURE_URL}}]}, "stop"))

    backend = await connected_backend(tmp_path, handler, monkeypatch, EDIT_MODELS)
    older = await connected_backend(tmp_path / "older", handler, monkeypatch, IMAGE_MODELS)
    try:
        for client, model, tool, inputs in (
                (backend, "seedream", "select", [SOURCE, ZONE]),     # not tried with this model yet
                (backend, "recraft", "describe", [SOURCE]),          # reads no pictures
                (older, "kira-image", "erase", [SOURCE, ZONE])):     # an older catalog: describe and style only
            events: list[tuple[str, dict[str, Any]]] = []
            ctx, saved = image_context(tmp_path, events, model=model, prompt="Modifica")
            ctx.image_inputs = {"run-1": inputs}
            ctx.image_edit = {"tool": tool}
            outcome = await client.run(ctx)
            assert outcome["state"] == "interrupted" and "non è disponibile" in outcome["error"], (model, outcome)
            assert not saved and not any(kind.startswith("tool.") for kind, _ in events)
        assert requests == []
        # An edit without its pictures is refused too: it never falls back on the chat's pictures.
        ctx, _ = image_context(tmp_path, [], model="nano-banana-3", prompt="Modifica")
        ctx.image_edit = {"tool": "describe"}
        outcome = await backend.run(ctx)
        assert outcome["state"] == "interrupted" and requests == []
        # The same older catalog still allows describe for a model that reads pictures.
        ctx, saved = image_context(tmp_path, [], model="kira-image", prompt="Descrivi — più luce")
        ctx.image_inputs = {"run-1": [SOURCE]}
        ctx.image_edit = {"tool": "describe"}
        assert (await older.run(ctx))["state"] == "completed" and len(requests) == 1 and saved
    finally:
        for client in (backend, older):
            await client.close()
            await client.account.close()
