"""OpenRouter API backend and key management for Kira Desktop.

Supports all OpenRouter models (Anthropic Claude, Google Gemini, OpenAI GPT/o-series,
DeepSeek, xAI Grok, Qwen, Mistral, Meta Llama, and ``openrouter/auto``) over
OpenRouter's unified Chat Completions SSE API with:
- Dynamic model capability & context-window adaptation from ``/api/v1/models``
- Full Kira tool loop (files, shell, isolated Browser & Computer vision, Questions,
  Knowledge Base, Project Tools, MCP, Team delegation, Studio, and Autonomous Goals)
- Live reasoning token streaming (``reasoning`` / ``reasoning_details``) and
  multi-turn ``reasoning_details`` preservation across tool calls
- Automatic prompt caching (``session_id`` sticky routing + ``cache_control``)
- Automatic ``max_tokens`` adaptation on HTTP 402 credit-reservation checks
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import os
import re
import stat
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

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
from kira.backends.ollama import (
    CAPABILITIES,
    DISCOVERY_TIMEOUT,
    MAX_DISCOVERY_BYTES,
    MAX_MODELS,
    OllamaBackend,
    StreamError,
    _json_size,
    _model_name,
)
from kira.backends.reasoning_levels import EFFORT_ORDER, nearest_effort, ordered_efforts
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.pricing import ModelPricing, register_dynamic_model_pricing
from kira.domain.request_layout import (
    cache_breakpoint,
    clock,
    counted_by_provider,
    estimate_request,
    mark_cache_breakpoints,
    message_cache_ttl,
)

if TYPE_CHECKING:
    from kira.service.server import Service

BACKEND = "openrouter"
OPENROUTER_API_BASE = "https://openrouter.ai/api/v1"
OPENROUTER_REFERER = "https://github.com/antosec00/kira-desktop"
OPENROUTER_TITLE = "Kira Desktop"
MAX_AUTH_BYTES = 65_536
DEFAULT_REQUEST_MAX_TOKENS = 16_384
MAX_OPENROUTER_OUTPUT_TOKENS = 131_072
RATE_LIMIT_BACKOFF_DELAYS: tuple[float, ...] = (1.5, 3.5, 7.0)
FREE_FIRST_TOKEN_TIMEOUT = 15.0
DEFAULT_FIRST_TOKEN_TIMEOUT = 60.0

FREE_MODEL_FALLBACK_IDS: tuple[str, ...] = (
    "openrouter/free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3.5-super-vl:free",
)

OPENROUTER_CAPABILITIES: Json = {
    **CAPABILITIES,
    "tools": True,
    "images": True,
    "context_controls": True,
}

FEATURED_MODEL_IDS: tuple[str, ...] = (
    "openrouter/auto",
    "openrouter/free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "anthropic/claude-opus-5.6",
    "anthropic/claude-sonnet-5.6",
    "google/gemini-helium",
    "openai/gpt-6.3-astra",
    "deepseek/deepseek-v4.1-flash-1214",
    "mistralai/mistral-5-flash",
    "mistralai/mistral-5-nano",
    "minimax/minimax-m4",
    "meta/muse-glimmer-1.5",
    "meta/muse-ember-1.1",
    "prime-intellect/intellect-4",
    "subquadratic/subq-savant-1.5",
    "anthropic/claude-opus-5.5",
    "anthropic/claude-sonnet-5.5",
    "anthropic/claude-haiku-5.5",
    "google/gemini-4-carbon",
    "google/gemini-4-argon",
    "google/gemini-3.8-flash",
    "openai/gpt-6.1-terra-pro",
    "openai/gpt-6.1-terra",
    "openai/gpt-6.1-sol-pro",
    "deepseek/deepseek-v4.1-flash",
    "deepseek/deepseek-v4-pro-0813",
    "x-ai/grok-4.7",
    "qwen/qwen3.8-max-prime",
    "mistralai/mistral-large-4-0",
    "meta-llama/llama-4-maverick",
)

# Offline fallback when the live catalog cannot be read. Prices, limits and reasoning levels
# from https://openrouter.ai/api/v1/models (base rates, last additions 2026-12-22).
BUILTIN_MODEL_CATALOG: tuple[Json, ...] = (
    {
        "id": "openrouter/auto",
        "name": "OpenRouter: Auto Router (Best Model)",
        "context_length": 2_000_000,
        "top_provider": {"context_length": 2_000_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000002", "completion": "0.00001", "input_cache_read": "0.0000002"},
    },
    {
        "id": "openrouter/free",
        "name": "OpenRouter: Free Smart Router (Auto Free)",
        "context_length": 200_000,
        "top_provider": {"context_length": 200_000, "max_completion_tokens": 32_768},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0", "completion": "0"},
    },
    {
        "id": "nvidia/nemotron-3.5-lightning:free",
        "name": "NVIDIA: Nemotron 3.5 Lightning (free)",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 65_536},
        "architecture": {"input_modalities": ["text"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "temperature", "max_tokens"],
        "pricing": {"prompt": "0", "completion": "0"},
        "reasoning": {"mandatory": False},
    },
    {
        "id": "nvidia/nemotron-3.5-super-vl:free",
        "name": "NVIDIA: Nemotron 3.5 Super VL (free)",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 131_072},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "temperature", "max_tokens"],
        "pricing": {"prompt": "0", "completion": "0"},
        "reasoning": {"mandatory": False},
    },
    {
        "id": "anthropic/claude-opus-5.6",
        "name": "Anthropic: Claude Opus 5.6",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1000000, "max_completion_tokens": 128000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000004", "completion": "0.00002", "input_cache_read": "0.0000002", "input_cache_write": "0.000005"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "anthropic/claude-sonnet-5.6",
        "name": "Anthropic: Claude Sonnet 5.6",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1000000, "max_completion_tokens": 128000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000002", "completion": "0.00001", "input_cache_read": "0.0000001", "input_cache_write": "0.0000025"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "google/gemini-helium",
        "name": "Google: Gemini Helium",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 65536},
        "architecture": {"input_modalities": ["image", "text"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000015", "completion": "0.0000075", "input_cache_read": "0.000000075"},
        "reasoning": {"mandatory": True, "supported_efforts": ["xhigh", "high", "medium", "low", "minimal"], "default_effort": "medium"},
    },
    {
        "id": "openai/gpt-6.3-astra",
        "name": "OpenAI: GPT-6.3 Astra",
        "context_length": 1_050_000,
        "top_provider": {"context_length": 1050000, "max_completion_tokens": 128000},
        "architecture": {"input_modalities": ["image", "text"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000008", "completion": "0.00004", "input_cache_read": "0.0000004", "input_cache_write": "0.00001"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "deepseek/deepseek-v4.1-flash-1214",
        "name": "DeepSeek: DeepSeek V4.1 Flash 1214",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 943718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000000034", "completion": "0.00000046", "input_cache_read": "0.000000009"},
        "reasoning": {"mandatory": False, "supported_efforts": ["max", "high", "low", "none"], "default_effort": "high"},
    },
    {
        "id": "mistralai/mistral-5-flash",
        "name": "Mistral: Mistral 5 Flash",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 262144},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000000084", "completion": "0.00000024", "input_cache_read": "0.00000001"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "high", "low"], "default_effort": "high"},
    },
    {
        "id": "mistralai/mistral-5-nano",
        "name": "Mistral: Mistral 5 Nano",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 262144},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000000042", "completion": "0.00000012", "input_cache_read": "0.000000005"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "high", "low"], "default_effort": "high"},
    },
    {
        "id": "minimax/minimax-m4",
        "name": "MiniMax: MiniMax M4",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 943718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000008", "completion": "0.0000031", "input_cache_read": "0.00000005"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "max"},
    },
    {
        "id": "meta/muse-glimmer-1.5",
        "name": "Meta: Muse Glimmer 1.5",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 943718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000003", "completion": "0.0000012", "input_cache_read": "0.00000004"},
        "reasoning": {"mandatory": True, "supported_efforts": ["xhigh", "high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "meta/muse-ember-1.1",
        "name": "Meta: Muse Ember 1.1",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 943718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.00000007", "completion": "0.00000035", "input_cache_read": "0.000000002"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low", "minimal"], "default_effort": "max"},
    },
    {
        "id": "prime-intellect/intellect-4",
        "name": "Prime Intellect: INTELLECT-4",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1048576, "max_completion_tokens": 131072},
        "architecture": {"input_modalities": ["text"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000001", "completion": "0.0000004", "input_cache_read": "0.00000001"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "high", "low"], "default_effort": "max"},
    },
    {
        "id": "subquadratic/subq-savant-1.5",
        "name": "Subquadratic: SubQ Savant 1.5",
        "context_length": 4_194_304,
        "top_provider": {"context_length": 4194304, "max_completion_tokens": 32768},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.00000005", "completion": "0.00000025", "input_cache_read": "0.000000005"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low", "minimal"], "default_effort": "high"},
    },
    {
        "id": "anthropic/claude-opus-5.5",
        "name": "Anthropic: Claude Opus 5.5",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000004", "completion": "0.00002", "input_cache_read": "0.0000002"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "high"},
    },
    {
        "id": "anthropic/claude-sonnet-5.5",
        "name": "Anthropic: Claude Sonnet 5.5",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000002", "completion": "0.00001", "input_cache_read": "0.0000001"},
        "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "high"},
    },
    {
        "id": "anthropic/claude-haiku-5.5",
        "name": "Anthropic: Claude Haiku 5.5",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.0000001", "completion": "0.0000005", "input_cache_read": "0.00000001"},
        "reasoning": {"mandatory": False, "supported_efforts": ["max", "xhigh", "high", "medium", "low", "none"], "default_effort": "medium"},
    },
    {
        "id": "google/gemini-4-carbon",
        "name": "Google: Gemini 4 Carbon",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1_048_576, "max_completion_tokens": 943_718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000004", "completion": "0.00002", "input_cache_read": "0.0000002"},
        "reasoning": {"mandatory": True, "supported_efforts": ["high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "google/gemini-4-argon",
        "name": "Google: Gemini 4 Argon",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1_048_576, "max_completion_tokens": 943_718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000004", "completion": "0.00002", "input_cache_read": "0.0000002"},
        "reasoning": {"mandatory": True, "supported_efforts": ["high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "google/gemini-3.8-flash",
        "name": "Google: Gemini 3.8 Flash",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1_048_576, "max_completion_tokens": 65_536},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000000825", "completion": "0.000004125", "input_cache_read": "0.0000000825"},
        "reasoning": {"mandatory": True, "default_enabled": True, "supported_efforts": ["high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "openai/gpt-6.1-terra-pro",
        "name": "OpenAI: GPT-6.1 Terra Pro",
        "context_length": 1_050_000,
        "top_provider": {"context_length": 1_050_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000001", "completion": "0.000005", "input_cache_read": "0.00000005"},
        "reasoning": {"mandatory": True, "default_enabled": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"], "default_effort": "medium"},
    },
    {
        "id": "openai/gpt-6.1-terra",
        "name": "OpenAI: GPT-6.1 Terra",
        "context_length": 1_050_000,
        "top_provider": {"context_length": 1_050_000, "max_completion_tokens": 128_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "max_tokens"],
        "pricing": {"prompt": "0.000001", "completion": "0.000005", "input_cache_read": "0.00000005"},
        "reasoning": {"mandatory": False, "default_enabled": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low", "none"], "default_effort": "medium"},
    },
    {
        "id": "deepseek/deepseek-v4.1-flash",
        "name": "DeepSeek: DeepSeek V4.1 Flash",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1_048_576, "max_completion_tokens": 943_718},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000000503", "completion": "0.00000048", "input_cache_read": "0.000000018"},
        "reasoning": {"mandatory": False, "default_enabled": True, "supported_efforts": ["max", "high", "low", "none"], "default_effort": "high"},
    },
    {
        "id": "x-ai/grok-4.7",
        "name": "SpaceXSI: Grok 4.7",
        "context_length": 500_000,
        "top_provider": {"context_length": 500_000, "max_completion_tokens": 450_000},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000002", "completion": "0.000006", "input_cache_read": "0.0000005"},
        "reasoning": {"mandatory": True, "default_enabled": True, "supported_efforts": ["xhigh", "high", "medium", "low"], "default_effort": "high"},
    },
    {
        "id": "qwen/qwen3.8-max-prime",
        "name": "Qwen: Qwen3.8 Max Prime",
        "context_length": 1_000_000,
        "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 131_072},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.000004", "completion": "0.000012", "input_cache_read": "0.0000005"},
        "reasoning": {"mandatory": True, "default_enabled": True, "supported_efforts": ["xhigh", "high", "medium", "low", "minimal"], "default_effort": "xhigh"},
    },
    {
        "id": "mistralai/mistral-large-4-0",
        "name": "Mistral: Mistral Large 4",
        "context_length": 1_048_576,
        "top_provider": {"context_length": 1_048_576, "max_completion_tokens": 262_144},
        "architecture": {"input_modalities": ["text", "image"]},
        "supported_parameters": ["tools", "tool_choice", "reasoning", "reasoning_effort", "temperature", "max_tokens"],
        "pricing": {"prompt": "0.0000007", "completion": "0.0000021", "input_cache_read": "0.00000007"},
        "reasoning": {"mandatory": False, "default_enabled": True, "supported_efforts": ["high", "none"], "default_effort": "high"},
    },
)

_AFFORDABLE_TOKENS_RE = re.compile(r"can only afford\s+(\d+)", re.IGNORECASE)


class OpenRouterAuthError(StreamError):
    """Safe, non-secret OpenRouter authentication or configuration failure."""


class OpenRouterContextOverflow(StreamError):
    """A bounded HTTP rejection identifying an oversized prompt context."""

    context_overflow = True


class OpenRouterHTTPError(httpx.HTTPStatusError):
    """HTTP failure with a bounded, redacted OpenRouter diagnostic."""

    def __init__(self, response: httpx.Response, detail: str) -> None:
        super().__init__(
            f"OpenRouter HTTP {response.status_code}",
            request=response.request,
            response=response,
        )
        self.safe_detail = detail


def _extract_affordable_tokens(detail: str) -> int | None:
    match = _AFFORDABLE_TOKENS_RE.search(detail)
    if not match:
        return None
    try:
        value = int(match.group(1))
    except ValueError:
        return None
    return value if value > 0 else None


def _mask_key(api_key: str) -> str:
    cleaned = api_key.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 12:
        return cleaned[:4] + "…"
    return f"{cleaned[:9]}…{cleaned[-4:]}"


def _parse_custom_models(value: Any) -> list[str]:
    if isinstance(value, str):
        items = [part.strip() for part in value.replace("\n", ",").split(",")]
    elif isinstance(value, list):
        items = [str(part).strip() for part in value if isinstance(part, str)]
    else:
        return []
    result: list[str] = []
    for item in items:
        if not item or len(item) > 160 or any(ord(c) < 33 or ord(c) > 126 for c in item):
            continue
        if item not in result:
            result.append(item)
    return result[:32]


def _env_openrouter_key() -> str:
    val = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if val and len(val) <= 4096 and all(33 <= ord(c) <= 126 for c in val):
        return val
    return ""


class OpenRouterAccount:
    """Manage OpenRouter API key configuration and key/credit metadata in Kira's private profile."""

    def __init__(
        self,
        directory: Path,
        protect_secrets: Callable[[tuple[str, ...]], None] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.directory = directory
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise KiraError("UNSAFE_PATH", "OpenRouter credential storage cannot be a symlink")
        self.directory.chmod(0o700)
        info = self.directory.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise KiraError("UNSAFE_PATH", "OpenRouter credential storage must be private and user-owned")
        self.path = self.directory / "account.json"
        self.protect_secrets = protect_secrets
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            follow_redirects=False,
            trust_env=False,
        )
        self.api_key: str = ""
        self.custom_models: list[str] = []
        self.key_info: Json = {}
        self._load()

    def _load(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            env_key = _env_openrouter_key()
            if env_key and self.protect_secrets:
                self.protect_secrets((env_key,))
            return
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise KiraError("UNSAFE_PATH", "OpenRouter credential file must be private and user-owned")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_AUTH_BYTES + 1)
            if len(raw) > MAX_AUTH_BYTES:
                raise ValueError("OpenRouter credential file exceeds size limit")
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Invalid OpenRouter credential version")
            api_key = data.get("api_key", "")
            if not isinstance(api_key, str) or len(api_key) > 4096:
                raise ValueError("Invalid OpenRouter API key")
            if api_key and any(ord(c) < 33 or ord(c) > 126 for c in api_key):
                raise ValueError("OpenRouter API key contains invalid characters")
            self.api_key = api_key
            self.custom_models = _parse_custom_models(data.get("custom_models", []))
            raw_info = data.get("key_info")
            self.key_info = dict(raw_info) if isinstance(raw_info, dict) else {}
            secrets_to_protect = tuple(s for s in (self.api_key, _env_openrouter_key()) if s)
            if secrets_to_protect and self.protect_secrets:
                self.protect_secrets(secrets_to_protect)
        except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
            raise KiraError("CREDENTIAL_STORE", "OpenRouter account storage is invalid") from exc
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    def _save(self) -> None:
        payload: Json = {
            "version": 1,
            "api_key": self.api_key,
            "custom_models": self.custom_models,
            "key_info": self.key_info,
        }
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
        secrets_to_protect = tuple(s for s in (self.api_key, _env_openrouter_key()) if s)
        if secrets_to_protect and self.protect_secrets:
            self.protect_secrets(secrets_to_protect)

    def effective_api_key(self) -> str:
        return self.api_key or _env_openrouter_key()

    @property
    def connected(self) -> bool:
        return bool(self.effective_api_key())

    def status(self) -> Json:
        eff_key = self.effective_api_key()
        env_key = _env_openrouter_key()
        using_env = not self.api_key and bool(env_key)
        auth_source = "saved" if self.api_key else ("env" if env_key else "none")
        label = str(self.key_info.get("label") or _mask_key(eff_key))
        usage = self.key_info.get("usage")
        limit_rem = self.key_info.get("limit_remaining")
        return {
            "connected": bool(eff_key),
            "api_key_configured": bool(self.api_key),
            "env_key_detected": bool(env_key),
            "env_key_available": bool(env_key),
            "using_env_key": using_env,
            "auth_source": auth_source,
            "key_label": label,
            "label": label,
            "usage": usage,
            "usage_usd": usage,
            "usage_daily": self.key_info.get("usage_daily"),
            "usage_monthly": self.key_info.get("usage_monthly"),
            "limit": self.key_info.get("limit"),
            "limit_remaining": limit_rem,
            "limit_remaining_usd": limit_rem,
            "is_free_tier": self.key_info.get("is_free_tier"),
            "key_info": dict(self.key_info),
            "custom_models": list(self.custom_models),
        }

    async def refresh_key_info(self) -> Json:
        key = self.effective_api_key()
        if not key:
            self.key_info = {}
            return self.status()
        try:
            response = await self.client.get(
                f"{OPENROUTER_API_BASE}/key",
                headers={
                    "Authorization": f"Bearer {key}",
                    "HTTP-Referer": OPENROUTER_REFERER,
                    "X-Title": OPENROUTER_TITLE,
                    "User-Agent": f"Kira-Desktop/{__version__}",
                },
                timeout=12.0,
            )
            if response.status_code == 401:
                raise KiraError("AUTH_REJECTED", "Chiave API OpenRouter non valida o revocata (HTTP 401)")
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                self.key_info = {
                    "label": str(data.get("label") or _mask_key(key))[:80],
                    "usage": data.get("usage") if isinstance(data.get("usage"), (int, float)) else None,
                    "usage_daily": (
                        data.get("usage_daily") if isinstance(data.get("usage_daily"), (int, float)) else None
                    ),
                    "usage_monthly": (
                        data.get("usage_monthly") if isinstance(data.get("usage_monthly"), (int, float)) else None
                    ),
                    "limit": data.get("limit") if isinstance(data.get("limit"), (int, float)) else None,
                    "limit_remaining": (
                        data.get("limit_remaining")
                        if isinstance(data.get("limit_remaining"), (int, float))
                        else None
                    ),
                    "is_free_tier": data.get("is_free_tier") if isinstance(data.get("is_free_tier"), bool) else None,
                }
                if self.api_key:
                    self._save()
        except KiraError:
            raise
        except Exception:
            if not self.key_info.get("label"):
                self.key_info = {"label": _mask_key(key)}
        return self.status()

    def configure(self, api_key: str = "", custom_models: Any = None) -> Json:
        cleaned_key = api_key.strip()
        if cleaned_key:
            if len(cleaned_key) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in cleaned_key):
                raise KiraError("INVALID_ARGUMENT", "La chiave API OpenRouter non è valida")
            self.api_key = cleaned_key
            self.key_info = {"label": _mask_key(cleaned_key)}
        if custom_models is not None:
            self.custom_models = _parse_custom_models(custom_models)
        if not self.effective_api_key():
            raise KiraError("INVALID_ARGUMENT", "Inserisci una chiave API OpenRouter valida (sk-or-v1-...)")
        self._save()
        return self.status()

    def logout(self) -> Json:
        self.api_key = ""
        self.key_info = {}
        self._save()
        return self.status()

    def clear(self) -> Json:
        return self.logout()

    async def close(self) -> None:
        await self.client.aclose()


class OpenRouterAccounts:
    """Service-side manager for OpenRouter credentials and configuration."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self._auth: OpenRouterAccount | None = None
        self.changing = False

    @property
    def auth(self) -> OpenRouterAccount:
        if self._auth is None:
            self._auth = OpenRouterAccount(
                self.service.paths.config / "openrouter",
                protect_secrets=functools.partial(
                    self.service.redactor.set_provider_values,
                    owner=BACKEND,
                ),
            )
        return self._auth

    def busy(self) -> bool:
        return self.changing

    async def dispatch(self, action: str, params: Json | None = None) -> Json:
        params = params or {}
        if action == "status":
            return self.auth.status()
        if self.changing:
            raise KiraError("BUSY", "Le impostazioni OpenRouter sono già in fase di aggiornamento")
        self.changing = True
        try:
            if action == "configure":
                api_key = str(params.get("api_key") or "")
                custom_models = params.get("custom_models")
                result = self.auth.configure(api_key=api_key, custom_models=custom_models)
                provider = self.service._control_backends.pop(BACKEND, None)
                if provider is not None:
                    await provider.close()
                return result
            if action == "refresh":
                return await self.auth.refresh_key_info()
            if action == "logout":
                result = self.auth.logout()
                provider = self.service._control_backends.pop(BACKEND, None)
                if provider is not None:
                    await provider.close()
                return result
            raise KiraError("INVALID_ARGUMENT", "Azione OpenRouter non supportata")
        finally:
            self.changing = False

    async def prepare(self) -> None:
        if self.changing:
            raise KiraError("BUSY", "Le impostazioni OpenRouter sono in fase di modifica")
        if self.service.backend_factory is not None and self._auth is None:
            return
        if not self.auth.connected:
            raise KiraError(
                "AUTH_REQUIRED",
                "Configura la tua chiave API OpenRouter nel pannello Modelli prima di usare questo provider",
            )

    async def close(self) -> None:
        if self._auth is not None:
            await self._auth.close()
            self._auth = None


def _parse_price_per_m(raw: Any, default: float = 0.0) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
    elif isinstance(raw, str) and raw.strip():
        try:
            val = float(raw.strip())
        except ValueError:
            return default
    else:
        return default
    if val < 0:
        return default
    return round(val * 1_000_000, 6)


# Kira's effort vocabulary in order; OpenRouter says "none" where Kira says "off".
LEGACY_EFFORTS: tuple[str, ...] = ("off", "low", "medium", "high", "xhigh")


def _reasoning_metadata(row: Json, supports_reasoning: bool) -> Json:
    """Levels Kira offers for a model, from the catalog's ``reasoning`` object.

    OpenRouter publishes ``reasoning.mandatory``, ``supported_efforts`` and
    ``default_effort`` (openrouter.ai/docs, "Reasoning tokens"): a mandatory model cannot
    turn reasoning off, so "off" is not offered there. Without the object Kira keeps the
    levels it offered before.
    """
    raw = row.get("reasoning")
    if not supports_reasoning:
        return {"efforts": [], "mandatory": False, "supported": None, "default": None}
    if not isinstance(raw, dict):
        return {"efforts": list(LEGACY_EFFORTS), "mandatory": False, "supported": None,
                "default": None}
    mandatory = raw.get("mandatory") is True
    listed = raw.get("supported_efforts")
    supported: list[str] | None = ordered_efforts(listed) or None
    efforts = list(supported) if supported else [level for level in LEGACY_EFFORTS if level != "off"]
    if not mandatory:
        efforts.insert(0, "off")
    default = raw.get("default_effort")
    return {"efforts": efforts, "mandatory": mandatory, "supported": supported,
            "default": default if isinstance(default, str) and default in EFFORT_ORDER else None}


def _model_detail_from_row(row: Json, *, fallback: bool = False) -> Json:
    model_id = str(row.get("id") or "").strip()
    name = str(row.get("name") or model_id).strip() or model_id
    raw_top = row.get("top_provider")
    top_provider: Json = raw_top if isinstance(raw_top, dict) else {}
    ctx_len = top_provider.get("context_length") or row.get("context_length") or 128_000
    context_window = int(ctx_len) if isinstance(ctx_len, int) and ctx_len > 0 else 128_000
    max_comp = top_provider.get("max_completion_tokens") or row.get("max_output_tokens")
    max_output_tokens = (
        int(max_comp)
        if isinstance(max_comp, int) and max_comp > 0
        else min(MAX_OPENROUTER_OUTPUT_TOKENS, max(4096, context_window // 4))
    )
    raw_arch = row.get("architecture")
    arch: Json = raw_arch if isinstance(raw_arch, dict) else {}
    raw_mods = arch.get("input_modalities")
    if not isinstance(raw_mods, list):
        row_mods = row.get("input_modalities")
        modalities: list[Any] = row_mods if isinstance(row_mods, list) else ["text"]
    else:
        modalities = raw_mods
    vision = "image" in modalities
    supported_params_raw = row.get("supported_parameters")
    supported_params: set[str] = (
        {str(p) for p in supported_params_raw if isinstance(p, str)}
        if isinstance(supported_params_raw, list)
        else set()
    )
    supports_tools = "tools" in supported_params
    supports_reasoning = any(
        p in supported_params for p in ("reasoning", "reasoning_effort", "include_reasoning")
    )
    supports_temperature = "temperature" in supported_params
    raw_pricing = row.get("pricing")
    pricing: Json = raw_pricing if isinstance(raw_pricing, dict) else {}
    in_per_m = _parse_price_per_m(pricing.get("prompt"), 1.0)
    out_per_m = _parse_price_per_m(pricing.get("completion"), 4.0)
    cache_read_per_m = _parse_price_per_m(pricing.get("input_cache_read"), in_per_m)
    cache_write_per_m = _parse_price_per_m(pricing.get("input_cache_write"), in_per_m)
    supports_cache_control = "input_cache_read" in pricing or model_id.startswith(
        ("anthropic/", "google/", "openai/", "deepseek/")
    )
    register_dynamic_model_pricing(
        BACKEND,
        model_id,
        ModelPricing(
            family=model_id,
            billing_mode="api",
            input_per_m=in_per_m,
            cached_input_per_m=cache_read_per_m,
            cache_write_per_m=cache_write_per_m,
            output_per_m=out_per_m,
            default_context_window=context_window,
        ),
    )
    model_caps = [
        *(["tools"] if supports_tools else []),
        *(["vision"] if vision else []),
    ]
    reasoning = _reasoning_metadata(row, supports_reasoning)
    efforts = reasoning["efforts"]
    return {
        "name": name,
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "capabilities": model_caps,
        "supported_parameters": sorted(supported_params),
        "supports_reasoning": supports_reasoning,
        "supports_temperature": supports_temperature,
        "supports_cache_control": supports_cache_control,
        "supported_reasoning_efforts": efforts,
        "reasoning_mandatory": reasoning["mandatory"],
        "reasoning_supported_efforts": reasoning["supported"],
        **({"default_reasoning_effort": reasoning["default"]} if reasoning["default"] else {}),
        "created": row.get("created") if isinstance(row.get("created"), int) else 0,
        "model_info": {
            "id": model_id,
            "name": name,
            "context_length": context_window,
            "max_completion_tokens": max_output_tokens,
            "input_modalities": list(modalities),
            "supported_parameters": sorted(supported_params),
            "pricing": {
                "input_per_1m_usd": in_per_m,
                "output_per_1m_usd": out_per_m,
                "cached_input_per_1m_usd": cache_read_per_m,
            },
        },
        "catalog_fallback": fallback,
    }


def _is_free_openrouter_model(model_id: str) -> bool:
    cleaned = model_id.strip().lower()
    return cleaned.endswith(":free") or cleaned == "openrouter/free"


class _OpenRouterUpstreamStallError(StreamError):
    """Raised when an OpenRouter upstream stalls on `: OPENROUTER PROCESSING` or mid-stream error before emitting tokens."""


class OpenRouterBackend(OllamaBackend):
    """OpenRouter Chat Completions streaming backend with full Kira tool and reasoning support."""

    def __init__(
        self,
        account: OpenRouterAccount,
        client: httpx.AsyncClient | None = None,
        backoff_delays: tuple[float, ...] = RATE_LIMIT_BACKOFF_DELAYS,
        first_token_timeout: float | None = None,
    ) -> None:
        super().__init__(OPENROUTER_API_BASE)
        if client is not None:
            self.client = client
        else:
            self.client = httpx.AsyncClient(
                base_url=OPENROUTER_API_BASE,
                timeout=httpx.Timeout(180.0, connect=10.0),
                follow_redirects=False,
                trust_env=False,
            )
        self.account = account
        self._details: dict[str, Json] = {}
        self._catalog_loaded_at: float = 0.0
        self._backoff_delays = backoff_delays
        self._first_token_timeout = first_token_timeout
        self._populate_builtin_details()

    def _populate_builtin_details(self) -> None:
        for row in BUILTIN_MODEL_CATALOG:
            model_id = str(row["id"])
            if model_id not in self._details:
                self._details[model_id] = _model_detail_from_row(row, fallback=True)
        for custom_id in self.account.custom_models:
            if custom_id not in self._details:
                self._details[custom_id] = _model_detail_from_row(
                    {
                        "id": custom_id,
                        "name": custom_id,
                        "context_length": 200_000,
                        "top_provider": {"context_length": 200_000, "max_completion_tokens": 32_768},
                        "architecture": {"input_modalities": ["text", "image"]},
                        "supported_parameters": [
                            "tools",
                            "tool_choice",
                            "reasoning",
                            "reasoning_effort",
                            "temperature",
                            "max_tokens",
                        ],
                    },
                    fallback=True,
                )

    async def _probe_tools(self, model: str, ctx: RunContext) -> bool:
        detail = await self._show(model)
        return "tools" in detail.get("capabilities", [])

    def _probe_outcome(self, provider: str, model: str, detail: Json) -> str:
        if detail.get("catalog_fallback"):
            return "not_run"
        return "passed" if "tools" in detail.get("capabilities", []) else "not_run"

    async def _show(self, model: str, *, refresh: bool = False) -> Json:
        model = _model_name(model)
        if not refresh and model in self._details:
            return self._details[model]
        with contextlib.suppress(Exception):
            await self._load_catalog()
        if model not in self._details:
            self._details[model] = _model_detail_from_row(
                {
                    "id": model,
                    "name": model,
                    "context_length": 200_000,
                    "top_provider": {"context_length": 200_000, "max_completion_tokens": 32_768},
                    "architecture": {"input_modalities": ["text", "image"]},
                    "supported_parameters": [
                        "tools",
                        "tool_choice",
                        "reasoning",
                        "reasoning_effort",
                        "temperature",
                        "max_tokens",
                    ],
                },
                fallback=True,
            )
        return self._details[model]

    async def _load_catalog(self) -> None:
        headers = {
            "HTTP-Referer": OPENROUTER_REFERER,
            "X-Title": OPENROUTER_TITLE,
            "User-Agent": f"Kira-Desktop/{__version__}",
        }
        key = self.account.effective_api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        response = await self.client.get(f"{OPENROUTER_API_BASE}/models", headers=headers, timeout=15.0)
        response.raise_for_status()
        if len(response.content) > 4_000_000:
            raise StreamError("OpenRouter model catalog exceeds size limit")
        payload = response.json()
        entries = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            raise StreamError("OpenRouter returned an invalid model catalog")
        loaded: dict[str, Json] = {}
        for row in entries:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            model_id = row["id"].strip()
            if not model_id:
                continue
            loaded[model_id] = _model_detail_from_row(row, fallback=False)
        for row in BUILTIN_MODEL_CATALOG:
            bid = str(row["id"])
            if bid not in loaded:
                loaded[bid] = _model_detail_from_row(row, fallback=True)
        for custom_id in self.account.custom_models:
            if custom_id not in loaded:
                loaded[custom_id] = _model_detail_from_row(
                    {
                        "id": custom_id,
                        "name": custom_id,
                        "context_length": 200_000,
                        "top_provider": {"context_length": 200_000, "max_completion_tokens": 32_768},
                        "architecture": {"input_modalities": ["text", "image"]},
                        "supported_parameters": [
                            "tools",
                            "tool_choice",
                            "reasoning",
                            "reasoning_effort",
                            "temperature",
                            "max_tokens",
                        ],
                    },
                    fallback=True,
                )
        self._details = loaded
        self._catalog_loaded_at = time.monotonic()

    def _prioritized_model_ids(self) -> list[str]:
        ordered: list[str] = []
        seen: set[str] = set()
        for custom_id in self.account.custom_models:
            if custom_id in self._details and custom_id not in seen:
                ordered.append(custom_id)
                seen.add(custom_id)
        for featured_id in FEATURED_MODEL_IDS:
            if featured_id in self._details and featured_id not in seen:
                ordered.append(featured_id)
                seen.add(featured_id)
        remaining = [
            (mid, det)
            for mid, det in self._details.items()
            if mid not in seen and not mid.endswith(":batch") and "tools" in det.get("capabilities", [])
        ]
        remaining.sort(key=lambda item: int(item[1].get("created") or 0), reverse=True)
        for mid, _ in remaining:
            if len(ordered) >= MAX_MODELS:
                break
            ordered.append(mid)
            seen.add(mid)
        if len(ordered) < MAX_MODELS:
            for mid in self._details:
                if len(ordered) >= MAX_MODELS:
                    break
                if mid not in seen and not mid.endswith(":batch"):
                    ordered.append(mid)
                    seen.add(mid)
        return ordered[:MAX_MODELS]

    async def discover(self, *, force: bool = False) -> Json:
        try:
            self._populate_builtin_details()
            status = self.account.status()
            if not self.account.connected:
                return {
                    "available": False,
                    "models": [],
                    "capabilities": OPENROUTER_CAPABILITIES,
                    "account": status,
                    "error_code": "AUTH_REQUIRED",
                    "error": "Inserisci la tua chiave API OpenRouter nel pannello Modelli per collegare i modelli.",
                }
            async with asyncio.timeout(DISCOVERY_TIMEOUT):
                if (
                    force
                    or self._catalog_loaded_at == 0.0
                    or time.monotonic() - self._catalog_loaded_at > 120.0
                ):
                    with contextlib.suppress(Exception):
                        await self._load_catalog()
                if force or self.account.key_info.get("usage") is None:
                    with contextlib.suppress(Exception):
                        await self.account.refresh_key_info()
            models: list[Json] = []
            for model_id in self._prioritized_model_ids():
                detail = self._details[model_id]
                caps = detail.get("capabilities", [])
                has_tools = "tools" in caps
                probe = self._probe_outcome(BACKEND, model_id, detail)
                has_vision = "vision" in caps
                has_reasoning = bool(detail.get("supports_reasoning"))
                models.append(
                    {
                        "id": model_id,
                        "name": detail["name"],
                        "capabilities": {
                            **OPENROUTER_CAPABILITIES,
                            "tools": has_tools,
                            "images": has_vision,
                            "reasoning": has_reasoning,
                        },
                        "tools_metadata": has_tools,
                        "tools_verified": probe == "passed",
                        "tool_probe": probe,
                        "context_window": detail.get("context_window"),
                        "max_output_tokens": detail.get("max_output_tokens"),
                        "supported_reasoning_efforts": list(detail.get("supported_reasoning_efforts", [])),
                        **({"default_reasoning_effort": detail["default_reasoning_effort"]}
                           if detail.get("default_reasoning_effort") else {}),
                        "catalog_fallback": detail.get("catalog_fallback") is True,
                    }
                )
            result: Json = {
                "available": True,
                "models": models[:MAX_MODELS],
                "capabilities": OPENROUTER_CAPABILITIES,
                "account": self.account.status(),
            }
            if _json_size(result) > MAX_DISCOVERY_BYTES:
                result["models"] = result["models"][:32]
            return result
        except Exception as exc:
            return {
                "available": False,
                "models": [],
                "capabilities": OPENROUTER_CAPABILITIES,
                "account": self.account.status(),
                "error_code": "PROVIDER_UNAVAILABLE",
                "error": f"OpenRouter non disponibile: {str(exc)[:200]}",
            }

    async def _stream(
        self,
        body: Json,
        ctx: RunContext | None = None,
        item_id: str | None = None,
    ) -> tuple[Json, Json]:
        api_key = self.account.effective_api_key()
        if not api_key:
            raise OpenRouterAuthError(
                "Configura la tua chiave API OpenRouter nel pannello Modelli prima di usare questo provider"
            )
        ctx_model = ctx.session.get("model") if ctx and isinstance(ctx.session, dict) else None
        model_id = _model_name(str(body.get("model") or ctx_model or "openrouter/auto"))
        detail = await self._show(model_id)
        caps = detail.get("capabilities", [])
        vision = "vision" in caps
        supports_reasoning = bool(detail.get("supports_reasoning", True))
        supports_temperature = bool(detail.get("supports_temperature", True))
        supports_cache_control = bool(detail.get("supports_cache_control", False))

        raw_source = body.get("messages", [])
        has_image_attachments = bool(ctx is not None and ctx.image_inputs.get(ctx.run_id))
        if has_image_attachments and ctx is not None:
            if not vision:
                raise StreamError(f"Il modello OpenRouter selezionato ({model_id}) non supporta allegati immagine")
            source = bind_active_prompt(raw_source, ctx, "OpenRouter")
        else:
            source = raw_source

        window_tokens = int(detail.get("context_window") or 128_000)
        max_context_chars = min(360_000, max(60_000, int(window_tokens * 1.8)))
        compacted_source = compact_messages(source, max_chars=max_context_chars)
        messages, system_text = chat_messages(
            compacted_source,
            ctx.image_inputs if ctx else {},
            vision=vision,
            label="OpenRouter",
            call_prefix="openrouter",
        )
        if body.get("format"):
            system_text += (
                "\nReturn one JSON object matching this schema, with no surrounding text: "
                + json.dumps(body["format"])
            )

        model_max_out = int(detail.get("max_output_tokens") or DEFAULT_REQUEST_MAX_TOKENS)
        requested_max = body.get("max_tokens", DEFAULT_REQUEST_MAX_TOKENS)
        if not isinstance(requested_max, int) or isinstance(requested_max, bool) or requested_max <= 0:
            requested_max = DEFAULT_REQUEST_MAX_TOKENS
        max_tokens = min(requested_max, model_max_out, max(1024, window_tokens // 4))
        if ctx:
            byte_limit = ctx.settings.get("max_output_bytes")
            if type(byte_limit) is int and byte_limit > 0:
                max_tokens = min(max_tokens, max(256, byte_limit // 4))

        effort = ctx.settings.get("reasoning_effort") if ctx else body.get("reasoning_effort")
        effort_str = effort.strip().lower() if isinstance(effort, str) else ""
        think = body.get("think")

        reasoning_cfg: Json | None = None
        if supports_reasoning:
            mandatory = detail.get("reasoning_mandatory") is True
            raw_supported = detail.get("reasoning_supported_efforts")
            supported = ([str(item) for item in raw_supported]
                         if isinstance(raw_supported, list) else None)
            if think is False or think in {"off", "false", "disabled"} or effort_str in {"off", "none"}:
                # A model whose reasoning is mandatory rejects {"enabled": false}: it runs
                # at its lowest effort instead.
                if not mandatory:
                    reasoning_cfg = {"enabled": False}
                elif supported:
                    reasoning_cfg = {"effort": supported[0]}
            elif effort_str in {"minimal", "low", "medium", "high", "xhigh", "max"}:
                reasoning_cfg = {"effort": nearest_effort(effort_str, supported or [])}
            elif think is True:
                reasoning_cfg = {"enabled": True}

        temperature_val: float | int | None = None
        if supports_temperature and isinstance(body.get("options"), dict):
            temp = body["options"].get("temperature")
            if isinstance(temp, (int, float)) and not isinstance(temp, bool):
                if not (reasoning_cfg and reasoning_cfg.get("enabled") is not False and model_id.startswith(("anthropic/", "openai/"))):
                    temperature_val = temp

        tools = body.get("tools", [])
        tool_defs: list[Json] = tool_definitions(tools) if isinstance(tools, list) and tools and "tools" in caps else []

        def breakdown(sent: list[Json]) -> Json:
            return estimate_request(sent, tool_defs, prompt=ctx.prompt if ctx else "",
                                    parts=ctx.supplied_parts if ctx else (),
                                    run_images=(ctx.image_inputs if ctx else {}) if vision else {})

        request_estimate = breakdown(compacted_source)
        session_id = str(ctx.session.get("id") or "")[:256] if ctx and isinstance(ctx.session, dict) else ""
        include_cache_control = supports_cache_control
        include_reasoning = reasoning_cfg is not None
        include_temperature = temperature_val is not None
        current_model_id = model_id
        free_fallback_queue: list[str] = (
            [
                candidate
                for candidate in FREE_MODEL_FALLBACK_IDS
                if candidate != current_model_id
                and (not has_image_attachments or candidate in {"openrouter/free", "nvidia/nemotron-3.5-super-vl:free"})
            ]
            if _is_free_openrouter_model(current_model_id)
            else []
        )

        # The duration of the explicit breakpoints of the request last built (empty without them).
        sent_cache_ttl = ""

        def build_request(cur_model: str, cur_messages: list[Json], cur_max_tokens: int) -> Json:
            nonlocal sent_cache_ttl
            req_msgs: list[Json] = []
            anthropic_explicit_cache = include_cache_control and cur_model.startswith("anthropic/")
            # 5 minutes, or an hour after a pause, chosen at this message's first request (see
            # request_layout.choose_cache_ttl). Every explicit breakpoint asks for the same
            # duration: a longer one may never follow a shorter one in the request.
            sent_cache_ttl = message_cache_ttl(ctx) if anthropic_explicit_cache else ""
            if system_text:
                if anthropic_explicit_cache:
                    req_msgs.append(
                        {
                            "role": "system",
                            "content": [
                                {
                                    "type": "text",
                                    "text": system_text,
                                    "cache_control": cache_breakpoint(sent_cache_ttl),
                                }
                            ],
                        }
                    )
                else:
                    req_msgs.append({"role": "system", "content": system_text})
            # With the system and tool breakpoints and the automatic one, the end of the history
            # is the fourth and last breakpoint Anthropic accepts: the next turn repeats it.
            req_msgs.extend(mark_cache_breakpoints(cur_messages, stable_context=False, ttl=sent_cache_ttl)
                            if anthropic_explicit_cache else cur_messages)
            req: Json = {
                "model": cur_model,
                "messages": req_msgs,
                "max_tokens": cur_max_tokens,
                "stream": True,
            }
            if session_id:
                req["session_id"] = session_id
            if include_cache_control:
                # The automatic marker stays at 5 minutes, after any 1-hour breakpoint: it covers
                # the end of the request, which changes with every message.
                req["cache_control"] = {"type": "ephemeral"}
            if tool_defs:
                if anthropic_explicit_cache:
                    req["tools"] = [
                        *tool_defs[:-1],
                        {**tool_defs[-1], "cache_control": cache_breakpoint(sent_cache_ttl)},
                    ]
                else:
                    req["tools"] = tool_defs
            if include_reasoning and reasoning_cfg is not None:
                req["reasoning"] = reasoning_cfg
            if include_temperature and temperature_val is not None:
                req["temperature"] = temperature_val
            return req

        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": OPENROUTER_REFERER,
            "X-Title": OPENROUTER_TITLE,
            "X-OpenRouter-Title": OPENROUTER_TITLE,
            "User-Agent": f"Kira-Desktop/{__version__}",
        }
        if session_id:
            headers["x-session-id"] = session_id

        reader = ChatCompletionsStream(provider=BACKEND, label="OpenRouter", ctx=ctx, item_id=item_id,
                                       call_prefix="openrouter", secret=api_key)

        rate_limit_retries = 0
        credit_cap_retried = False
        overflow_retried = False
        param_fallback_retried = False

        request_started_at = clock()
        while True:
            request_payload = build_request(current_model_id, messages, max_tokens)
            reader.reset()
            limit = int(ctx.settings.get("max_output_bytes", 4 * 1024 * 1024)) if ctx else 65_536
            if self._first_token_timeout is not None:
                first_token_deadline = self._first_token_timeout
            elif _is_free_openrouter_model(current_model_id):
                first_token_deadline = FREE_FIRST_TOKEN_TIMEOUT
            else:
                first_token_deadline = DEFAULT_FIRST_TOKEN_TIMEOUT

            try:
                # The attempt that answers is the one that read or wrote the cache.
                request_started_at = clock()
                async with self.client.stream(
                    "POST",
                    f"{OPENROUTER_API_BASE}/chat/completions",
                    json=request_payload,
                    headers=headers,
                    timeout=httpx.Timeout(300.0, connect=20.0, read=max(30.0, first_token_deadline + 15.0)),
                ) as response:
                    if response.status_code >= 400:
                        body_bytes = await read_error_body(response)
                        safe_detail = safe_error_detail(body_bytes, api_key)

                        if response.status_code == 402 and not credit_cap_retried:
                            affordable = _extract_affordable_tokens(safe_detail)
                            if affordable is not None and affordable >= 256:
                                credit_cap_retried = True
                                max_tokens = max(256, min(max_tokens - 1, int(affordable * 0.9)))
                                if ctx is not None:
                                    await ctx.emit(
                                        "backend.notice",
                                        {
                                            "message": (
                                                f"Adatto automaticamente max_tokens a {max_tokens} in base al credito "
                                                f"residuo della chiave OpenRouter su {current_model_id}."
                                            ),
                                            "model": current_model_id,
                                        },
                                    )
                                continue
                            if "max_tokens" in safe_detail.casefold() and max_tokens > 2048:
                                credit_cap_retried = True
                                max_tokens = max(1024, max_tokens // 4)
                                if ctx is not None:
                                    await ctx.emit(
                                        "backend.notice",
                                        {
                                            "message": (
                                                f"Riduco automaticamente max_tokens a {max_tokens} per rispettare "
                                                f"il credito disponibile su OpenRouter ({current_model_id})."
                                            ),
                                            "model": current_model_id,
                                        },
                                    )
                                continue

                        if response.status_code in {400, 413} and confirmed_context_overflow(body_bytes):
                            if not overflow_retried:
                                overflow_retried = True
                                compacted_source = compact_messages(
                                    source, max_chars=max(24_000, max_context_chars // 2)
                                )
                                messages, _ = chat_messages(
                                    compacted_source,
                                    ctx.image_inputs if ctx else {},
                                    vision=vision,
                                    label="OpenRouter",
                                    call_prefix="openrouter",
                                )
                                request_estimate = breakdown(compacted_source)
                                max_tokens = min(max_tokens, 4096)
                                continue
                            raise OpenRouterContextOverflow("OpenRouter rejected the request for context capacity")

                        if response.status_code == 400 and not param_fallback_retried and (
                            include_cache_control or include_reasoning or include_temperature
                        ):
                            param_fallback_retried = True
                            include_cache_control = False
                            include_temperature = False
                            continue

                        if response.status_code in {404, 408, 429, 500, 502, 503, 504} and free_fallback_queue:
                            prev_model = current_model_id
                            current_model_id = free_fallback_queue.pop(0)
                            if ctx is not None:
                                await ctx.emit(
                                    "backend.notice",
                                    {
                                        "message": (
                                            f"Il modello gratuito {prev_model} su OpenRouter è temporaneamente "
                                            f"saturo o non disponibile (HTTP {response.status_code}); passo "
                                            f"automaticamente a {current_model_id}."
                                        ),
                                        "model": current_model_id,
                                    },
                                )
                            continue

                        if response.status_code in {429, 500, 502, 503, 504} and rate_limit_retries < len(
                            self._backoff_delays
                        ):
                            delay = self._backoff_delays[rate_limit_retries]
                            rate_limit_retries += 1
                            if await cancelable_sleep(delay, ctx):
                                continue

                        raise OpenRouterHTTPError(response, safe_detail)

                    response.raise_for_status()
                    stream_started_at = time.monotonic()

                    def heartbeat() -> None:
                        # OpenRouter heartbeat comment (e.g. ": OPENROUTER PROCESSING").
                        # Enforce a strict first-token deadline so congested :free upstreams
                        # cannot freeze a turn indefinitely by resetting socket read timeouts.
                        if (
                            not reader.received
                            and (time.monotonic() - stream_started_at) >= first_token_deadline
                        ):
                            raise _OpenRouterUpstreamStallError(
                                f"Timeout in attesa del primo token da {current_model_id} "
                                "(keep-alive : OPENROUTER PROCESSING)"
                            )

                    def stream_error(err_obj: Json) -> None:
                        err_msg = reader.error_message(err_obj)
                        if not reader.received and (
                            free_fallback_queue
                            or any(
                                tok in err_msg.casefold()
                                for tok in (
                                    "timeout",
                                    "rate-limit",
                                    "rate limit",
                                    "provider returned error",
                                    "overloaded",
                                )
                            )
                        ):
                            raise _OpenRouterUpstreamStallError(f"OpenRouter stream error: {err_msg[:360]}")
                        raise StreamError(f"OpenRouter stream error: {err_msg[:360]}")

                    await reader.read(response, limit_bytes=limit * 2, on_comment=heartbeat,
                                      on_error=stream_error)
                    break
            except (_OpenRouterUpstreamStallError, httpx.TimeoutException, httpx.TransportError) as stall_exc:
                if not reader.received:
                    if free_fallback_queue:
                        prev_model = current_model_id
                        current_model_id = free_fallback_queue.pop(0)
                        if ctx is not None:
                            await ctx.emit(
                                "backend.notice",
                                {
                                    "message": (
                                        f"Il modello gratuito {prev_model} su OpenRouter è in coda senza risposta; "
                                        f"passo automaticamente a {current_model_id}."
                                    ),
                                    "model": current_model_id,
                                },
                            )
                        continue
                    if rate_limit_retries < len(self._backoff_delays):
                        delay = self._backoff_delays[rate_limit_retries]
                        rate_limit_retries += 1
                        if await cancelable_sleep(delay, ctx):
                            continue
                raise StreamError(
                    f"Il modello {current_model_id} su OpenRouter non ha inviato alcun token entro "
                    f"{int(max(1.0, first_token_deadline))}s ({stall_exc})."
                ) from stall_exc

        message, terminal = await reader.finish()
        terminal.update({
            "max_output_tokens": max_tokens,
            # Re-measured whenever a retry changes the request: the count is of this one.
            "request_estimate": counted_by_provider(request_estimate, reader.input_tokens),
            "request_started_at": request_started_at,
        })
        if sent_cache_ttl:
            terminal["cache_ttl"] = sent_cache_ttl
        return message, terminal
