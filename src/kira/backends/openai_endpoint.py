"""The "OpenAI-compatible endpoint" provider: local model servers that speak Chat Completions.

llama-server (llama.cpp), LM Studio, Jan and vLLM serve their models at an
address such as ``http://127.0.0.1:8080/v1``. Kira lists the models from
``/v1/models`` and reads the context window from llama-server's ``/props``
(``default_generation_settings.n_ctx``) or vLLM's ``max_model_len``; without
either it uses the window set in Settings, or assumes 4096 tokens.

Long chats are compacted by Kira before the window fills up, as for Ollama
(``local_context``): the threshold is the same setting, and the server's
``usage.prompt_tokens`` calibrates the estimate. Tools go in the OpenAI
``tools`` field and are verified once with a side-effect-free probe; a server
that rejects them (llama-server without ``--jinja``) is reported clearly and
the chat continues without tools.

:class:`OpenAIEndpointBackend` takes the address and an optional key directly,
so that a provider whose server is started by Kira can reuse it with the
address and key its service supplies.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import ipaddress
import json
import os
import stat
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx

from kira import __version__
from kira.backends.chat_completions import (
    ChatCompletionsStream,
    bind_active_prompt,
    cancelable_sleep,
    chat_messages,
    compact_messages,
    confirmed_context_overflow,
    read_error_body,
    safe_error_detail,
    tool_definitions,
)
from kira.backends.direct_context import SUMMARY_INSTRUCTIONS, SUMMARY_SCHEMA
from kira.backends.endpoint_urls import http_origin
from kira.backends.local_context import ASSUMED_WINDOW, LocalContext, compact_percent, local_policy
from kira.backends.local_progress import read_timeout
from kira.backends.ollama import (
    CAPABILITIES,
    DISCOVERY_TIMEOUT,
    MAX_DISCOVERY_BYTES,
    MAX_MODELS,
    METADATA_TIMEOUT,
    OLLAMA_CHAT_READ_TIMEOUT,
    OllamaBackend,
    StreamError,
    _json_size,
    _model_name,
)
from kira.domain.context_policy import positive_integer
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.request_layout import clock, counted_by_provider, estimate_request

if TYPE_CHECKING:
    from kira.service.server import Service

BACKEND = "openai_compatible"
LABEL = "OpenAI-compatible endpoint"
DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
MAX_AUTH_BYTES = 65_536
MAX_KEY_CHARS = 4096
MAX_URL_CHARS = 2048
MIN_CONTEXT_WINDOW = 512
MAX_CONTEXT_WINDOW = 16_777_216
MAX_CATALOG_BYTES = 4_000_000
DEFAULT_REQUEST_MAX_TOKENS = 16_384
#: A server that is still loading its model answers 503: wait and send again.
RETRY_STATUS = frozenset({429, 502, 503, 504})
RETRY_BACKOFF_DELAYS: tuple[float, ...] = (1.5, 3.5, 7.0)
CATALOG_TTL = 30.0
#: The server reports these sources of the window; the setting and the assumption are Kira's.
SERVER_WINDOW = "endpoint_server"
SETTING_WINDOW = "endpoint_setting"
ASSUMED_WINDOW_SOURCE = "endpoint_default_assumed"

ENDPOINT_CAPABILITIES: Json = {**CAPABILITIES, "tools": False, "images": False}
#: Off until turned on in Settings → Connections (setting openai_compatible_enabled).
OFF_MESSAGE = "The OpenAI-compatible endpoint is off: turn it on in Settings → Connections."
#: No server answered at the address: the interface explains this code in its own language.
UNREACHABLE = "ENDPOINT_UNREACHABLE"


def disabled_catalog() -> Json:
    """The catalog of the provider while it is off: no server contacted, no warning."""
    return {"capabilities": ENDPOINT_CAPABILITIES, "available": False, "disabled": True, "models": [],
            "error_code": "PROVIDER_DISABLED", "error": OFF_MESSAGE}


class EndpointHTTPError(httpx.HTTPStatusError):
    """HTTP failure with a bounded, redacted diagnostic from the server."""

    def __init__(self, response: httpx.Response, label: str, detail: str) -> None:
        super().__init__(f"{label} HTTP {response.status_code}", request=response.request, response=response)
        self.safe_detail = detail


class EndpointContextOverflow(StreamError):
    """The server rejected the request because it does not fit the model's context."""

    context_overflow = True


class EndpointToolsRejected(StreamError):
    """The server does not accept the OpenAI ``tools`` field."""


# Settings -------------------------------------------------------------------


def local_address(host: str) -> bool:
    """Whether a host is this computer or a private network, where plain http is allowed."""
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def validate_base_url(value: Any) -> str:
    """The server's base address: http only to loopback and private networks, otherwise https."""
    if not isinstance(value, str):
        raise KiraError("INVALID_ARGUMENT", "The endpoint address must be text")
    text = value.strip().rstrip("/")
    if not text or len(text) > MAX_URL_CHARS or any(ord(char) < 33 or ord(char) > 126 for char in text):
        raise KiraError("INVALID_ARGUMENT", "Enter the endpoint address, for example " + DEFAULT_BASE_URL)
    parsed = urlparse(text)
    try:
        parsed.port
    except ValueError as exc:
        raise KiraError("INVALID_ARGUMENT", "The endpoint address has an invalid port") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise KiraError("INVALID_ARGUMENT", "The endpoint address must start with http:// or https://")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.params:
        raise KiraError("INVALID_ARGUMENT", "The endpoint address must not contain credentials, a query or a fragment; "
                        "enter the key in its own field")
    if parsed.scheme == "http" and not local_address(parsed.hostname):
        raise KiraError("INVALID_ARGUMENT", "http:// is allowed only for this computer and private networks "
                        "(127.0.0.1, 10.x, 172.16-31.x, 192.168.x); use https:// for any other server")
    return text


def _valid_key(value: str) -> bool:
    return len(value) <= MAX_KEY_CHARS and all(33 <= ord(char) <= 126 for char in value)


def _context_window(value: Any) -> int:
    if value is None or value == 0:
        return 0
    if type(value) is not int or not MIN_CONTEXT_WINDOW <= value <= MAX_CONTEXT_WINDOW:
        raise KiraError("INVALID_ARGUMENT", f"The context window must be 0 (read it from the server) or between "
                        f"{MIN_CONTEXT_WINDOW} and {MAX_CONTEXT_WINDOW} tokens")
    return value


class EndpointAccount:
    """The endpoint's address, optional key and context window, in Kira's private profile."""

    def __init__(self, directory: Path, protect_secrets: Callable[[tuple[str, ...]], None] | None = None) -> None:
        self.directory = directory
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise KiraError("UNSAFE_PATH", "Endpoint settings storage cannot be a symlink")
        self.directory.chmod(0o700)
        info = self.directory.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise KiraError("UNSAFE_PATH", "Endpoint settings storage must be private and user-owned")
        self.path = self.directory / "account.json"
        self.protect_secrets = protect_secrets
        self.base_url = DEFAULT_BASE_URL
        self.api_key = ""
        self.context_window = 0
        self._load()

    def _load(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise KiraError("UNSAFE_PATH", "Endpoint settings file must be private and user-owned")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_AUTH_BYTES + 1)
            if len(raw) > MAX_AUTH_BYTES:
                raise ValueError("Endpoint settings file exceeds size limit")
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Invalid endpoint settings version")
            api_key = data.get("api_key", "")
            if not isinstance(api_key, str) or not _valid_key(api_key):
                raise ValueError("Invalid endpoint key")
            self.base_url = validate_base_url(data.get("base_url", DEFAULT_BASE_URL))
            self.api_key = api_key
            self.context_window = _context_window(data.get("context_window", 0))
            if self.api_key and self.protect_secrets:
                self.protect_secrets((self.api_key,))
        except (ValueError, TypeError, UnicodeError, KiraError) as exc:
            if isinstance(exc, KiraError) and exc.code == "UNSAFE_PATH":
                raise
            raise KiraError("CREDENTIAL_STORE", "Endpoint settings storage is invalid") from exc
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    def _save(self, base_url: str, api_key: str, context_window: int) -> None:
        payload: Json = {"version": 1, "base_url": base_url, "api_key": api_key,
                         "context_window": context_window}
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        tmp_path = self.directory / f"account.json.tmp.{os.getpid()}"
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        os.replace(tmp_path, self.path)
        self.base_url, self.api_key, self.context_window = base_url, api_key, context_window
        if self.protect_secrets:
            self.protect_secrets((api_key,) if api_key else ())

    def key_for_endpoint(self, base_url: str) -> str:
        return self.api_key if http_origin(base_url) == http_origin(self.base_url) else ""

    def status(self) -> Json:
        # The key itself, or any part of it, never leaves this object.
        return {"connected": True, "base_url": self.base_url, "default_base_url": DEFAULT_BASE_URL,
                "api_key_configured": bool(self.api_key), "context_window": self.context_window}

    def configure(self, base_url: Any = None, api_key: str = "", context_window: Any = None) -> Json:
        """A blank key preserves the saved credential only on the same origin."""
        new_url = validate_base_url(base_url) if base_url is not None else self.base_url
        new_window = _context_window(context_window) if context_window is not None else self.context_window
        cleaned_key = api_key.strip()
        if cleaned_key and not _valid_key(cleaned_key):
            raise KiraError("INVALID_ARGUMENT", "The endpoint key contains invalid characters")
        self._save(new_url, cleaned_key or self.key_for_endpoint(new_url), new_window)
        return self.status()

    def clear_key(self) -> Json:
        self._save(self.base_url, "", self.context_window)
        return self.status()


class EndpointAccounts:
    """Service-side manager of the endpoint settings."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self._auth: EndpointAccount | None = None
        self.changing = False

    @property
    def auth(self) -> EndpointAccount:
        if self._auth is None:
            self._auth = EndpointAccount(
                self.service.paths.config / "openai-compatible",
                protect_secrets=functools.partial(self.service.redactor.set_provider_values, owner=BACKEND),
            )
        return self._auth

    def busy(self) -> bool:
        return self.changing

    async def _drop_backend(self) -> None:
        provider = self.service._control_backends.pop(BACKEND, None)
        if provider is not None:
            await provider.close()

    async def dispatch(self, action: str, params: Json | None = None) -> Json:
        params = params or {}
        if action == "status":
            return self.auth.status()
        if self.changing:
            raise KiraError("BUSY", "The endpoint settings are already being updated")
        self.changing = True
        try:
            if action == "configure":
                result = self.auth.configure(base_url=params.get("url"), api_key=str(params.get("api_key") or ""),
                                             context_window=params.get("context_window"))
            elif action == "logout":
                result = self.auth.clear_key()
            else:
                raise KiraError("INVALID_ARGUMENT", "Unsupported endpoint action")
            await self._drop_backend()
            return result
        finally:
            self.changing = False

    async def prepare(self) -> None:
        if self.changing:
            raise KiraError("BUSY", "The endpoint settings are being changed")

    def backend(self) -> OpenAIEndpointBackend:
        auth = self.auth
        key = functools.partial(auth.key_for_endpoint, auth.base_url)
        return OpenAIEndpointBackend(auth.base_url, key, context_window=auth.context_window)

    async def close(self) -> None:
        self._auth = None


# Context ------------------------------------------------------------------------


class EndpointContext(LocalContext):
    """Kira's compacted chat context for a model behind a Chat Completions server."""

    WIRE_FORMAT = "openai_chat_v1"

    def __init__(self, backend: OpenAIEndpointBackend, ctx: Any):
        self.LABEL = backend.label
        self.USAGE_SOURCE = backend.backend_id
        super().__init__(backend, ctx)

    def _initial_policy(self) -> Json:
        window, source = self.backend.configured_window()
        return local_policy(window, self.percent, source)

    async def _refresh_policy(self) -> None:
        """The window the server reports, else the setting, else the assumed one."""
        try:
            self.detail = await self.backend._show(self.model)
        except Exception:
            self.detail = self.detail or {}
        window = positive_integer(self.detail.get("context_window"))
        source = self.detail.get("window_source")
        if window is None or not isinstance(source, str):
            window, source = self.backend.configured_window()
        self._apply_policy(local_policy(window, self.percent, source,
                                        positive_integer(self.detail.get("trained_window"))))

    def _summary_body(self, prompt: str) -> Json:
        return {"model": self.model, "stream": True, "format": SUMMARY_SCHEMA,
                "messages": [{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                             {"role": "user", "content": prompt}],
                "options": {"temperature": 0}, "max_tokens": self._summary_output_tokens()}


# Backend ------------------------------------------------------------------------


def _tools_rejected(detail: str) -> bool:
    """Whether an error says that the server does not accept tools (llama-server without --jinja)."""
    text = detail.casefold()
    return "jinja" in text or ("tool" in text and any(
        word in text for word in ("not supported", "unsupported", "requires", "not allowed",
                                  "unknown", "unrecognized", "does not support")))


class OpenAIEndpointBackend(OllamaBackend):
    """Chat Completions streaming to a local model server, with Kira's full tool loop."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        api_key: str | Callable[[], str] = "",
        *,
        backend: str = BACKEND,
        label: str = LABEL,
        context_window: int = 0,
        client: httpx.AsyncClient | None = None,
        backoff_delays: tuple[float, ...] = RETRY_BACKOFF_DELAYS,
    ) -> None:
        base_url = validate_base_url(base_url)
        super().__init__(base_url)
        self.client = client or httpx.AsyncClient(
            base_url=self.endpoint, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(180.0, connect=5.0))
        self.backend_id = backend
        self.label = label
        self._api_key = api_key
        self.context_window_setting = context_window if type(context_window) is int and context_window > 0 else 0
        self._backoff_delays = backoff_delays
        self._catalog_loaded_at = 0.0
        self._server: Json = {}
        self._tools_rejection = ""
        self.answer_label = label

    def serves_local_models(self) -> bool:
        """Kira Local, or a server on this computer or a private network: the local-model limits apply."""
        host = urlparse(self.endpoint).hostname or ""
        return self.backend_id != BACKEND or local_address(host)

    # Connection ----------------------------------------------------------------

    def api_key(self) -> str:
        key = self._api_key() if callable(self._api_key) else self._api_key
        return key if isinstance(key, str) else ""

    def _headers(self) -> dict[str, str]:
        headers = {"User-Agent": f"Kira-Desktop/{__version__}", "Accept-Encoding": "identity"}
        key = self.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _root(self) -> str:
        """The server's root, where llama-server serves /props."""
        return self.endpoint[:-3] if self.endpoint.endswith("/v1") else self.endpoint

    async def _get(self, url: str) -> Json:
        async with self.client.stream("GET", url, headers=self._headers(), timeout=METADATA_TIMEOUT) as response:
            if response.status_code >= 400:
                detail = safe_error_detail(await read_error_body(response), self.api_key())
                raise EndpointHTTPError(response, self.label, detail)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_CATALOG_BYTES:
                    raise StreamError(f"{self.label} metadata exceeds its size limit")
        try:
            value = json.loads(bytes(body))
        except ValueError as exc:
            raise StreamError(f"{self.label} returned invalid JSON metadata") from exc
        if not isinstance(value, dict):
            raise StreamError(f"{self.label} metadata must be an object")
        return value

    # Catalog -------------------------------------------------------------------

    def configured_window(self) -> tuple[int, str]:
        if self.context_window_setting:
            return self.context_window_setting, SETTING_WINDOW
        return ASSUMED_WINDOW, ASSUMED_WINDOW_SOURCE

    def _detail(self, row: Json) -> Json:
        model_id = str(row["id"])
        meta = row.get("meta")
        if not isinstance(meta, dict):
            meta = {}
        trained = positive_integer(meta.get("n_ctx_train"))
        window = positive_integer(self._server.get("n_ctx")) or positive_integer(row.get("max_model_len"))
        if window is not None:
            source = SERVER_WINDOW
        else:
            window, source = self.configured_window()
        vision = self._server.get("vision") is True
        return {"name": model_id, "capabilities": ["tools", *(["vision"] if vision else [])],
                "context_window": window, "window_source": source, "trained_window": trained,
                "model_info": {"id": model_id, **({"owned_by": row["owned_by"]}
                                                  if isinstance(row.get("owned_by"), str) else {})}}

    async def _load_catalog(self) -> None:
        payload = await self._get("/models")
        rows = payload.get("data")
        if not isinstance(rows, list):
            # Ollama's own /v1/models and llama-server both answer {"data": [...]}.
            rows = payload.get("models")
        if not isinstance(rows, list):
            raise StreamError(f"{self.label} returned an invalid model list")
        server: Json = {}
        with contextlib.suppress(Exception):
            # llama-server only: the context of each slot and the model's input modalities.
            props = await self._get(self._root() + "/props")
            settings = props.get("default_generation_settings")
            n_ctx = positive_integer(settings.get("n_ctx")) if isinstance(settings, dict) else None
            if n_ctx:
                server["n_ctx"] = n_ctx
            modalities = props.get("modalities")
            if isinstance(modalities, dict) and modalities.get("vision") is True:
                server["vision"] = True
        self._server = server
        details: dict[str, Json] = {}
        for row in rows[:MAX_MODELS]:
            if isinstance(row, dict):
                identity = row.get("id", row.get("model", row.get("name")))
                if isinstance(identity, str) and identity.strip() and len(identity.encode()) <= 512:
                    details[identity.strip()] = self._detail({**row, "id": identity.strip()})
        self._details = details
        self._catalog_loaded_at = time.monotonic()

    async def _show(self, model: str, *, refresh: bool = False) -> Json:
        model = _model_name(model)
        stale = time.monotonic() - self._catalog_loaded_at > CATALOG_TTL
        if refresh or stale or model not in self._details:
            with contextlib.suppress(Exception):
                await self._load_catalog()
        if model not in self._details:
            # Servers that load models on request (LM Studio) may not list them yet.
            self._details[model] = self._detail({"id": model})
        return self._details[model]

    async def discover(self, *, force: bool = False) -> Json:
        base: Json = {"capabilities": ENDPOINT_CAPABILITIES, "endpoint": self.endpoint,
                      "account": {"connected": True, "base_url": self.endpoint,
                                  "api_key_configured": bool(self.api_key())}}
        try:
            async with asyncio.timeout(DISCOVERY_TIMEOUT):
                await self._load_catalog()
        except EndpointHTTPError as exc:
            status = exc.response.status_code
            code = "AUTH_REJECTED" if status in {401, 403} else "PROVIDER_UNAVAILABLE"
            reason = ("the server rejected the key; check it in Settings → Connections"
                      if status in {401, 403} else exc.safe_detail or "error")
            return {**base, "available": False, "models": [], "error_code": code,
                    "error": f"{self.label} at {self.endpoint}: HTTP {status}, {reason}"[:400]}
        except (httpx.TransportError, TimeoutError):
            # Nothing listens at the address (or it never answered): a fixed message, no exception text.
            return {**base, "available": False, "models": [], "error_code": UNREACHABLE,
                    "error": f"No server answers at {self.endpoint}. Start the server (llama-server, "
                             "LM Studio, Jan, vLLM) or change the address in Settings → Connections."}
        except (httpx.HTTPError, StreamError, ValueError) as exc:
            reason = str(exc)[:200] or type(exc).__name__
            return {**base, "available": False, "models": [], "error_code": "PROVIDER_UNAVAILABLE",
                    "error": f"{self.label} unavailable at {self.endpoint}: {reason}. Start the server "
                             "or change its address in Settings → Connections."}
        models: list[Json] = []
        for model_id, detail in self._details.items():
            probe = self._probe_outcome(self.backend_id, model_id, detail)
            vision = "vision" in detail["capabilities"]
            models.append({
                "id": model_id, "name": detail["name"],
                "capabilities": {**ENDPOINT_CAPABILITIES, "tools": probe == "passed", "images": vision},
                "tools_metadata": probe != "failed", "tools_verified": probe == "passed", "tool_probe": probe,
                "context_window": detail["context_window"], "context_window_source": detail["window_source"],
                **({"trained_context_window": detail["trained_window"]} if detail.get("trained_window") else {}),
                "supported_reasoning_efforts": [],
            })
        result: Json = {**base, "available": True, "models": models}
        if _json_size(result) > MAX_DISCOVERY_BYTES:
            result["models"] = models[:32]
        return result

    # Tools -----------------------------------------------------------------------

    async def _probe_tools(self, model: str, ctx: RunContext) -> bool:
        self._tools_rejection = ""
        passed = await super()._probe_tools(model, ctx)
        if not passed and self._tools_rejection:
            await ctx.emit("backend.notice", {"message": self._tools_rejection, "level": "warning",
                                              "model": model, "tools_verified": False})
        return passed

    # Context ---------------------------------------------------------------------

    def _kira_compaction(self, ctx: RunContext) -> bool:
        return (ctx.context_save is not None and ctx.session.get("backend") == self.backend_id
                and bool(compact_percent(ctx.settings)))

    def _managed_context(self, ctx: RunContext) -> Any | None:
        return EndpointContext(self, ctx) if self._kira_compaction(ctx) else None

    async def compact_context(self, ctx: RunContext) -> Json:
        """Manual compaction (Context and memory → Compact now)."""
        self.configure_local(ctx)
        return await EndpointContext(self, ctx).compact_now()

    # Streaming ---------------------------------------------------------------------

    async def _stream(self, body: Json, ctx: RunContext | None = None,
                      item_id: str | None = None) -> tuple[Json, Json]:
        label = self.label
        model = _model_name(body.get("model") or (ctx.model if ctx else ""))
        detail = await self._show(model)
        caps = detail.get("capabilities", [])
        vision = "vision" in caps
        window = int(detail.get("context_window") or ASSUMED_WINDOW)
        window_known = detail.get("window_source") != ASSUMED_WINDOW_SOURCE
        image_inputs = ctx.image_inputs if ctx else {}

        raw_source = body.get("messages", [])
        if ctx is not None and ctx.image_inputs.get(ctx.run_id):
            if not vision:
                raise StreamError(f"The model {model} on the {label} does not accept image attachments")
            source = bind_active_prompt(raw_source, ctx, label)
        else:
            source = raw_source
        # Kira's compacted context already keeps the request below its threshold; otherwise
        # old tool outputs are bounded by characters, as for the other HTTP providers.
        managed = ctx is not None and self._kira_compaction(ctx)
        max_chars = min(360_000, max(12_000, int(window * 1.8)))
        sent_source = source if managed else compact_messages(source, max_chars=max_chars)
        messages, system_text = chat_messages(sent_source, image_inputs, vision=vision, label=label,
                                              call_prefix=self.backend_id)
        schema = body.get("format")
        if isinstance(schema, dict):
            system_text += ("\nReturn one JSON object matching this schema, with no surrounding text: "
                            + json.dumps(schema))

        requested = body.get("max_tokens", DEFAULT_REQUEST_MAX_TOKENS)
        if type(requested) is not int or requested <= 0:
            requested = DEFAULT_REQUEST_MAX_TOKENS
        # Some servers (vLLM) refuse a request whose prompt and max_tokens exceed the window, so the
        # answer stays within a quarter of it. Kira Local's llama-server stops by itself when its
        # context is full: it gets the whole cap.
        bounded = window_known and self.backend_id == BACKEND
        max_tokens = min(requested, max(1024, window // 4)) if bounded else requested
        if ctx:
            byte_limit = ctx.settings.get("max_output_bytes")
            if type(byte_limit) is int and byte_limit > 0:
                max_tokens = min(max_tokens, max(256, byte_limit // 4))

        options = body.get("options")
        if not isinstance(options, dict):
            options = {}
        tools = body.get("tools", [])
        tool_defs = tool_definitions(tools) if isinstance(tools, list) and tools and "tools" in caps else []

        def estimate(sent: list[Json]) -> Json | None:
            if ctx is None:
                return None
            return estimate_request(sent, tool_defs, prompt=ctx.prompt, parts=ctx.supplied_parts,
                                    run_images=image_inputs if vision else {})

        request_estimate = estimate(sent_source)
        # Optional fields some servers reject: dropped once after an HTTP 400.
        optional = True

        def build_request() -> Json:
            request: Json = {"model": model, "messages": ([{"role": "system", "content": system_text}]
                                                          if system_text else []) + messages,
                             "stream": True, "max_tokens": max_tokens}
            if tool_defs:
                request["tools"] = tool_defs
            if optional:
                request["stream_options"] = {"include_usage": True}
                for name in ("temperature", "seed"):
                    value = options.get(name)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        request[name] = value
                if isinstance(schema, dict):
                    request["response_format"] = {"type": "json_schema", "json_schema": {
                        "name": "kira_output", "schema": schema}}
            return request

        key = self.api_key()
        activity = self.activity(ctx)
        reader = ChatCompletionsStream(provider=self.backend_id, label=label, ctx=ctx, item_id=item_id,
                                       call_prefix=self.backend_id, secret=key, activity=activity)
        read = read_timeout(self.silence_limit) if activity else OLLAMA_CHAT_READ_TIMEOUT
        limit = int(ctx.settings.get("max_output_bytes", 4 * 1024 * 1024)) if ctx else 4 * 1024 * 1024
        retries = 0
        overflow_retried = False
        request_started_at = clock()
        while True:
            reader.reset()
            request_started_at = clock()
            opening = self.client.stream("POST", "/chat/completions", json=build_request(), headers=self._headers(),
                                         timeout=httpx.Timeout(read, connect=5.0, write=180.0, pool=5.0))
            # A local server sends its headers with the first token: the wait is watched too.
            async with (activity.opened(opening) if activity else opening) as response:
                if response.status_code >= 400:
                    error_body = await read_error_body(response)
                    status = response.status_code
                    detail_text = safe_error_detail(error_body, key)
                    if status in {401, 403}:
                        raise EndpointHTTPError(response, label, "the server rejected the key; check it in "
                                                "Settings → Connections")
                    if tool_defs and status in {400, 422, 500, 501} and _tools_rejected(detail_text):
                        self._tools_rejection = (
                            f"The {label} at {self.endpoint} rejected Kira's tools ({detail_text[:240]}). "
                            "llama-server accepts tools only when it is started with --jinja; other servers "
                            "need a model and chat template with tool calling. This chat continues without "
                            "tools.")
                        raise EndpointToolsRejected(self._tools_rejection)
                    if status in {400, 413} and confirmed_context_overflow(error_body):
                        if managed or overflow_retried:
                            # Kira's context compacts and sends the request again once.
                            raise EndpointContextOverflow(
                                f"The {label} rejected the request for context capacity ({detail_text[:240]})")
                        overflow_retried = True
                        sent_source = compact_messages(source, max_chars=max(6_000, max_chars // 2))
                        messages, _ = chat_messages(sent_source, image_inputs, vision=vision, label=label,
                                                    call_prefix=self.backend_id)
                        request_estimate = estimate(sent_source)
                        max_tokens = min(max_tokens, 4096)
                        continue
                    if status in {400, 422} and optional:
                        optional = False
                        continue
                    if status in RETRY_STATUS and retries < len(self._backoff_delays):
                        delay = self._backoff_delays[retries]
                        retries += 1
                        if await cancelable_sleep(delay, ctx):
                            continue
                    raise EndpointHTTPError(response, label, detail_text)
                await reader.read(response, limit_bytes=max(limit, 1024 * 1024) * 8)
                break

        message, terminal = await reader.finish()
        terminal.update({
            "max_output_tokens": max_tokens,
            # The provider's count of the request this estimate describes.
            "request_estimate": counted_by_provider(request_estimate, reader.input_tokens) or {},
            "request_started_at": request_started_at,
        })
        return message, terminal
