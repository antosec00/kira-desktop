"""Kira-managed durable history compaction for the DeepSeek Messages route."""

from __future__ import annotations

import math

from kira.backends.direct_context import SUMMARY_INSTRUCTIONS, SUMMARY_SCHEMA
from kira.backends.managed_context import MAX_INPUT_BYTES, ManagedContext
from kira.domain.context_policy import positive_integer
from kira.domain.contracts import Json

MAX_DEEPSEEK_INPUT_BYTES = MAX_INPUT_BYTES
MAX_DEEPSEEK_OUTPUT_TOKENS = 65_536
HEADROOM_TOKENS = 65_536


def context_policy(catalog: Json) -> Json:
    catalog_window = positive_integer(catalog.get("context_window"))
    fallback = catalog.get("catalog_fallback") is True
    window = min(catalog_window, 262_144) if catalog_window and fallback else catalog_window
    output_limit = min(MAX_DEEPSEEK_OUTPUT_TOKENS,
                       positive_integer(catalog.get("max_output_tokens")) or MAX_DEEPSEEK_OUTPUT_TOKENS)
    # Output plus headroom, bounded to half the window so that small windows
    # keep a usable input budget; windows of 256K tokens or more are unaffected.
    reserve = min(output_limit + HEADROOM_TOKENS, window // 2) if window else 0
    threshold = (max(1, min(math.floor(window * 0.8), window - reserve)) if window else None)
    return {"context_window": window,
        "default_context_window": positive_integer(catalog.get("context_window")),
        "max_context_window": positive_integer(catalog.get("max_context_window")),
        "max_output_tokens": output_limit, "reserved_tokens": reserve,
        "reservation_source": "deepseek_output_cap_plus_headroom",
        "compact_threshold": threshold,
        "capacity_source": "deepseek_catalog_fallback_conservative" if fallback else
            "deepseek_account_catalog" if window else "unavailable",
        "maximum_verified": bool(window and not fallback)}


class DeepSeekContext(ManagedContext):
    """Compact old, complete chat history while retaining originals in Kira."""

    LABEL = "DeepSeek"
    WIRE_FORMAT = "deepseek_messages_v1"
    USAGE_SOURCE = "deepseek_account"

    def _account_id(self) -> str:
        return str(self.ctx.session.get("context_account_id", "deepseek_account"))

    def _initial_policy(self) -> Json:
        return context_policy(self.catalog)

    def _summary_body(self, prompt: str) -> Json:
        return {"model": self.model, "stream": True, "think": False, "max_tokens": 8192,
            "messages": [{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                         {"role": "user", "content": prompt}],
            "format": {"type": "json_schema", "name": "kira_context_summary",
                       "schema": SUMMARY_SCHEMA}}
