"""Personal OpenAI API credentials and Responses model discovery, separate from ChatGPT."""
from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx

from kira.backends.openai_chatgpt import (
    CAPABILITIES as CAPABILITIES, ENDPOINT, UNSUPPORTED_SETTINGS as UNSUPPORTED_SETTINGS, ResponsesBackend,
)
from kira.backends.openai_media import catalog_entry, media_kind, media_run
from kira.backends.openai_responses import MAX_CATALOG_BYTES, ResponsesError, decode
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.pricing import openai_api_pricing

if TYPE_CHECKING:
    from kira.service.server import Service

BACKEND = "openai_api"
ASTRA = "gpt-6.3-astra"
ENV = "OPENAI_API_KEY"
_MAX_KEY = 4096
_RESTRICTED = re.compile(
    r"(?:^|-)(?:audio|realtime|tts|transcribe|whisper|image|live|search-api|embedding|moderation|instruct|"
    r"deep-research|diarize|preview-audio)(?:-|$)")
_ID = re.compile(r"[A-Za-z0-9._:-]{1,256}")


def _family(model: str) -> str:
    return model.split(":")[1] if model.startswith("ft:") and ":" in model else model


def _chat(model: str) -> bool:
    family = _family(model)
    return (bool(_ID.fullmatch(model)) and bool(re.match(r"^(?:gpt-(?:[4-9]|[1-9]\d)|o[134](?:-|$)|codex-mini)", family))
            and not _RESTRICTED.search(family) and not family.startswith(("gpt-4-", "gpt-4-turbo", "gpt-4-32k"))
            and family not in {"gpt-4", "o1-mini", "o1-preview"})


def _efforts(model: str) -> list[str]:
    family = _family(model)
    levels = ["low", "medium", "high"]
    if family.startswith(("gpt-6", "gpt-5.6")):
        return ([] if "-astra" in family or family.startswith(("gpt-6.1-sol", "gpt-6.2-sol")) else ["none"]) + levels + ["xhigh", "max"]
    if family.startswith(("gpt-5.5-pro", "gpt-5.4-pro", "gpt-5.2-pro")):
        return ["medium", "high", "xhigh"]
    if family.startswith(("gpt-5.5", "gpt-5.4", "gpt-5.2")):
        return ["none", *levels, "xhigh"]
    if family.startswith(("gpt-5.3-codex", "gpt-5.1-codex-max")):
        return [*levels, "xhigh"]
    if family.startswith(("o1-pro", "o3-pro", "gpt-5-pro")):
        return ["high"]
    if family.startswith("gpt-5.1"):
        return ["none", *levels]
    if family.startswith("gpt-5"):
        return ["minimal", *levels]
    if family.startswith(("o1", "o3", "o4")):
        return levels
    return []


def catalog(payload: Json) -> list[Json]:
    """The API lists identities, not capabilities. Never invent access from a price table."""
    entries = payload.get("data")
    if not isinstance(entries, list) or len(entries) > 8192:
        raise ResponsesError("Invalid OpenAI API model list")
    result: dict[str, Json] = {}
    for entry in entries:
        model = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(model, str) or model in result:
            continue
        if media_kind(model):
            result[model] = catalog_entry(model)
            continue
        if not _chat(model):
            continue
        efforts = _efforts(model)
        row: Json = {"id": model, "maker": "OpenAI", "name": "GPT-6.3 Astra" if model == ASTRA else model,
                     "capabilities": dict(CAPABILITIES), "supported_reasoning_efforts": efforts,
                     "access_verified": False, "tools_verified": False, "images_verified": False,
                     "history_mode": "durable_compacted_context"}
        if efforts:
            default = "medium"
            if model.startswith("gpt-5.5-pro"):
                default = "high"
            elif model.startswith(("gpt-5.4", "gpt-5.2", "gpt-5.1")) and "none" in efforts:
                default = "none"
            row["default_reasoning_effort"] = default if default in efforts else efforts[0]
        pricing = openai_api_pricing(model)
        if pricing:
            row.update(context_window=pricing.default_context_window, context_window_source="published_model_spec",
                       pricing={"currency": "USD", "input_per_1m": pricing.input_per_m,
                                "output_per_1m": pricing.output_per_m, "input_per_1m_usd": pricing.input_per_m,
                                "cached_input_per_1m_usd": pricing.cached_input_per_m,
                                "output_per_1m_usd": pricing.output_per_m})
        if model == ASTRA:
            row.update(context_window=1_050_000, max_context_window=1_050_000,
                       max_input_tokens=922_000, max_output_tokens=128_000)
        result[model] = row
    return sorted(result.values(), key=lambda row: (bool(media_kind(row["id"])), row["id"] != ASTRA))


def _key(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{0,4096}", value.strip()):
        raise KiraError("INVALID_ARGUMENT", "Invalid OpenAI API key")
    return value.strip()


class OpenAIApiAccount:
    """A user-owned credential. A saved key takes precedence over the environment."""

    def __init__(self, directory: Path, protect_secrets: Callable[[tuple[str, ...]], None] | None = None):
        self.path = directory / "account.json"
        self._protect = protect_secrets
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink() or directory.stat().st_uid != os.getuid():
            raise KiraError("UNSAFE_PATH", "Invalid OpenAI API credential directory")
        directory.chmod(0o700)
        if directory.stat().st_mode & 0o077:
            raise KiraError("UNSAFE_PATH", "OpenAI API credentials require a private directory")
        self._saved = self._load()
        self._register()

    def _load(self) -> str:
        try:
            if self.path.is_symlink():
                raise KiraError("UNSAFE_PATH", "Linked OpenAI API credential file")
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                        or info.st_nlink != 1 or info.st_size > _MAX_KEY * 3):
                    raise KiraError("UNSAFE_PATH", "Invalid OpenAI API credential file")
                data = json.loads(stream.read(_MAX_KEY * 3 + 1))
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError
            return _key(data.get("api_key"))
        except FileNotFoundError:
            return ""
        except (ValueError, RecursionError, OSError):
            raise KiraError("CREDENTIAL_STORE", "Cannot read OpenAI API credentials") from None

    def _register(self) -> None:
        if self._protect:
            self._protect(tuple(v for v in (self._saved, os.environ.get(ENV, "").strip()) if v))

    def effective_api_key(self) -> str:
        return self._saved or _key(os.environ.get(ENV, ""))

    def identity(self) -> str:
        key = self.effective_api_key()
        if not key:
            raise KiraError("AUTH_REQUIRED", "Configure an OpenAI API key first")
        return "api-" + hashlib.sha256(key.encode()).hexdigest()[:24]

    @property
    def connected(self) -> bool:
        return bool(self.effective_api_key())

    def status(self) -> Json:
        return {"configured": self.connected, "connected": self.connected, "checked": False,
                "source": "saved" if self._saved else "environment" if self.connected else "none"}

    def configure(self, api_key: str) -> None:
        key = _key(api_key)
        tmp = self.path.with_name(f".account-{uuid4().hex}")
        try:
            if key:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(json.dumps({"version": 1, "api_key": key}).encode())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.path)
            else:
                self.path.unlink(missing_ok=True)
        except OSError:
            raise KiraError("CREDENTIAL_STORE", "Cannot save OpenAI API credentials") from None
        finally:
            tmp.unlink(missing_ok=True)
        self._saved = key
        self._register()


class OpenAIApiBackend(ResponsesBackend):
    provider_id = BACKEND
    auth_error = "OpenAI API credential or service request failed"
    default_web_search = "disabled"

    def __init__(self, auth: OpenAIApiAccount, *, transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(transport=transport)
        self.auth = auth

    async def run(self, ctx: RunContext) -> Json:
        if media_kind(ctx.model):
            return await media_run(self, ctx)
        return await super().run(ctx)

    def _reasoning(self, model: str) -> bool:
        return bool(_efforts(model))

    async def _account(self, chosen: Any = None) -> str:
        if chosen is not None:
            raise KiraError("INVALID_ARGUMENT", "ChatGPT accounts cannot be used with OpenAI API")
        return self.auth.identity()

    async def _headers(self, account: str) -> dict[str, str]:
        if account != self.auth.identity():
            raise KiraError("AUTH_REQUIRED", "OpenAI API credentials changed during the request")
        return {"Authorization": "Bearer " + self.auth.effective_api_key(), "Accept-Encoding": "identity"}

    async def discover(self) -> Json:
        result: Json = {"available": False, "models": [], "capabilities": dict(CAPABILITIES)}
        try:
            async with asyncio.timeout(20):
                headers = await self._headers(await self._account())
                async with self.client.stream("GET", ENDPOINT + "/models", headers=headers) as response:
                    await self._admission(response)
                    models = catalog(decode(await self._bounded_body(response, MAX_CATALOG_BYTES)))
            return {**result, "available": True, "models": models, "endpoint": ENDPOINT,
                    "account": {**self.auth.status(), "checked": True, "model_count": len(models)}}
        except KiraError as exc:
            return {**result, "error_code": exc.code, "error": self.auth_error}
        except ResponsesError as exc:
            code = "AUTH_REQUIRED" if exc.details.get("http_status") == 401 else "OPENAI_API_ERROR"
            return {**result, "error_code": code, "error": str(exc), "error_details": exc.details}
        except (httpx.HTTPError, TimeoutError):
            return {**result, "error_code": "OPENAI_API_ERROR", "error": "OpenAI API catalog unavailable"}


class OpenAIApiAccounts:
    def __init__(self, service: Service):
        self.service = service
        self._auth: OpenAIApiAccount | None = None
        self.changing = False

    @property
    def auth(self) -> OpenAIApiAccount:
        if self._auth is None:
            self._auth = OpenAIApiAccount(self.service.paths.config / "openai-api",
                functools.partial(self.service.redactor.set_provider_values, owner=BACKEND))
        return self._auth

    def busy(self) -> bool:
        return self.changing

    async def dispatch(self, action: str, params: Json | None = None) -> Json:
        if action == "status":
            return {"account": self.auth.status()}
        if self.changing:
            raise KiraError("BUSY", "OpenAI API account is busy")
        self.changing = True
        try:
            if action == "check":
                backend = OpenAIApiBackend(self.auth)
                try:
                    result = await backend.discover()
                finally:
                    await backend.close()
                if not result["available"]:
                    raise KiraError(result["error_code"], result["error"])
                return {"account": result["account"]}
            if action not in {"configure", "logout"}:
                raise KiraError("INVALID_ARGUMENT", "Unsupported OpenAI API account action")
            self.auth.configure("" if action == "logout" else _key((params or {}).get("api_key")))
            previous = self.service._control_backends.pop(BACKEND, None)
            if previous is not None:
                await previous.close()
            return {"account": self.auth.status()}
        finally:
            self.changing = False

    async def prepare(self) -> None:
        if self.changing:
            raise KiraError("BUSY", "OpenAI API account is busy")
        if self.service.backend_factory is not None and self._auth is None:
            return
        self.auth.identity()

    async def close(self) -> None:
        self._auth = None
