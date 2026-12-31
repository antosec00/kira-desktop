"""Deterministic model pricing, prompt-caching savings, context gauge, and token/cost budgeting."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import re
from typing import Any

Json = dict[str, Any]

# claude-opus-4-6, claude-sonnet-5, anthropic/claude-sonnet-4.6, claude-opus-4-20250514
_CLAUDE_VERSION = re.compile(r"(opus|sonnet|haiku|fable)[-_.]?(\d+)(?:[-.](\d{1,2})(?!\d))?")


@dataclass(frozen=True)
class ModelPricing:
    family: str
    billing_mode: str  # "local" | "subscription" | "api"
    input_per_m: float
    cached_input_per_m: float
    cache_write_per_m: float
    output_per_m: float
    default_context_window: int


def _valid_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0 or not math.isfinite(value):
        return None
    return value


def _valid_int(value: Any) -> int | None:
    num = _valid_number(value)
    if num is None:
        return None
    return int(num)


_DYNAMIC_PRICING: dict[tuple[str, str], ModelPricing] = {}


def register_dynamic_model_pricing(backend: str, model: str, pricing: ModelPricing) -> None:
    """Register live per-model pricing and context window discovered from a provider catalog."""
    b = (backend or "").strip().lower()
    m = (model or "").strip().lower()
    if not b or not m:
        return
    if len(_DYNAMIC_PRICING) >= 2048:
        _DYNAMIC_PRICING.pop(next(iter(_DYNAMIC_PRICING)), None)
    _DYNAMIC_PRICING[(b, m)] = pricing


def register_catalog_pricing(backend: str, models: Any) -> None:
    """Register the per-model USD rates carried by a provider catalog received in another process.

    The service registers live rates where it discovers them; the UI runs in its own process and
    would otherwise fall back to a generic rate, showing a cost unrelated to the real charge.
    """
    if not isinstance(models, list):
        return
    for row in models:
        if not isinstance(row, dict) or not isinstance(row.get("pricing"), dict):
            continue
        prices = row["pricing"]
        input_per_m = _valid_number(prices.get("input_per_1m_usd"))
        output_per_m = _valid_number(prices.get("output_per_1m_usd"))
        if input_per_m is None or output_per_m is None or (input_per_m <= 0 and output_per_m <= 0):
            continue
        cached = _valid_number(prices.get("cached_input_per_1m_usd"))
        window = _valid_int(row.get("context_window"))
        register_dynamic_model_pricing(backend, str(row.get("id") or ""), ModelPricing(
            family=str(row.get("id") or ""),
            billing_mode="api",
            input_per_m=float(input_per_m),
            cached_input_per_m=float(cached if cached is not None else input_per_m),
            cache_write_per_m=float(input_per_m),
            output_per_m=float(output_per_m),
            default_context_window=window or 128_000,
        ))


# OpenAI Standard text token estimates in USD per million, excluding tax,
# hosted tools and non-standard service tiers. See developers.openai.com/api/docs/pricing.
# Long context applies to the whole request, including cached prompt tokens.
_OPENAI_LONG_RATES = {
    # input, cache hit, output
    "gpt-6.3-astra": (8.0, 0.4, 40.0),
    "gpt-6.2-astra": (8.0, 0.4, 40.0),
    "gpt-6-astra": (10.0, 1.0, 50.0),
    "gpt-6.2-sol": (2.0, 0.1, 10.0),
    "gpt-6.1-sol": (2.0, 0.1, 10.0),
    "gpt-6-sol": (2.0, 0.2, 10.0),
    "gpt-6.1-terra": (1.0, 0.05, 5.0),
    "gpt-6-luna": (0.1, 0.01, 0.5),
    "gpt-5.6-sol": (5.0, 0.5, 30.0),
    "gpt-5.6-terra": (2.0, 0.2, 12.0),
    "gpt-5.6-luna": (0.2, 0.02, 1.2),
    "gpt-5.5": (5.0, 0.5, 30.0),
    "gpt-5.5-pro": (30.0, 30.0, 180.0),
    "gpt-5.4": (2.5, 0.25, 15.0),
    "gpt-5.4-pro": (30.0, 30.0, 180.0),
}
_OPENAI_STANDARD_RATES = {
    # input, cache hit, output, context window
    "gpt-5.4-mini": (0.75, 0.075, 4.5, 400_000),
    "gpt-5.4-nano": (0.20, 0.02, 1.25, 400_000),
    "gpt-5.2": (1.75, 0.175, 14.0, 400_000),
    "gpt-5.2-pro": (21.0, 21.0, 168.0, 400_000),
    "gpt-5.1": (1.25, 0.125, 10.0, 400_000),
    "gpt-4.1": (2.0, 0.5, 8.0, 1_047_576),
    "gpt-4.1-mini": (0.4, 0.1, 1.6, 1_047_576),
    "gpt-4o": (2.5, 1.25, 10.0, 128_000),
    "gpt-4o-mini": (0.15, 0.075, 0.6, 128_000),
}


def openai_api_pricing(model: str, prompt_tokens: int = 0) -> ModelPricing | None:
    """Return only published standard rates, including their dated snapshots."""
    name = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model.strip().lower())
    if name in _OPENAI_LONG_RATES:
        base, read, output = _OPENAI_LONG_RATES[name]
        if prompt_tokens > 272_000:
            base, read, output = base * 2, read * 2, output * 1.5
        write = base * 1.25 if name.startswith(("gpt-6", "gpt-5.6-")) else base
        return ModelPricing(name, "api", base, read, write, output, 1_050_000)
    if name in _OPENAI_STANDARD_RATES:
        base, read, output, window = _OPENAI_STANDARD_RATES[name]
        return ModelPricing(name, "api", base, read, base, output, window)
    return None


def resolve_model_pricing(backend: str, model: str = "") -> ModelPricing:
    """Return per-1M-token USD rates and default context window for a backend/model pair."""
    b = (backend or "").strip().lower()
    m = (model or "").strip().lower()

    dynamic = _DYNAMIC_PRICING.get((b, m))
    if dynamic is not None:
        return dynamic

    return _fallback_pricing(b, m)


@lru_cache(maxsize=256)
def _fallback_pricing(b: str, m: str) -> ModelPricing:
    """Only static prices are cached. Live catalog entries take precedence on every lookup."""
    if b == "openai_api":
        return openai_api_pricing(m) or ModelPricing("unknown", "api", 0, 0, 0, 0, 128_000)
    if b == "ollama":
        return ModelPricing(
            family=m or "ollama-local",
            billing_mode="local",
            input_per_m=0.0,
            cached_input_per_m=0.0,
            cache_write_per_m=0.0,
            output_per_m=0.0,
            default_context_window=32_768,
        )

    billing = "subscription" if b in {"claude_code", "openai_chatgpt", "deepseek_web"} else "api"

    def rate(family: str, input_per_m: float, cached_input_per_m: float, output_per_m: float,
             context_window: int, cache_write_per_m: float | None = None) -> ModelPricing:
        return ModelPricing(
            family=family,
            billing_mode=billing,
            input_per_m=input_per_m,
            cached_input_per_m=cached_input_per_m,
            cache_write_per_m=input_per_m if cache_write_per_m is None else cache_write_per_m,
            output_per_m=output_per_m,
            default_context_window=context_window,
        )

    # Fallback list prices, in USD per 1M tokens, for models whose provider publishes no live
    # rates (live catalogs register theirs above). Checked 2026-12-04 against:
    # Anthropic platform.claude.com "Pricing"; DeepSeek api-docs.deepseek.com "Models & Pricing";
    # Google aistudio.google.com/docs/pricing; OpenAI developers.openai.com/api/docs/pricing.

    # Anthropic: cache writes (5 min) 1.25x input; cache reads 10% of input, 5% on Opus 5.5 and
    # Sonnet 5.5, 2.5% on Fable 5.1 and 5.2. 1M context from the 4.6 generation.
    if b == "claude_code" or "claude" in m:
        claude = _CLAUDE_VERSION.search(m)
        line = claude.group(1) if claude else ("opus" if "opus" in m else "haiku" if "haiku" in m else
                                               "fable" if "fable" in m else "sonnet")
        version = (int(claude.group(2)), int(claude.group(3) or 0)) if claude else (0, 0)
        if line == "fable":
            prices = (8.00, 0.20, 40.00) if version >= (5, 2) else (
                (10.00, 0.25, 50.00) if version >= (5, 1) else (10.00, 1.00, 50.00))
            window = 1_000_000
        elif line == "opus":
            prices = (4.00, 0.20, 20.00) if version >= (5, 5) else (
                (5.00, 0.50, 25.00) if version >= (4, 5) else (15.00, 1.50, 75.00))
            window = 1_000_000 if version >= (4, 6) else 200_000
        elif line == "haiku":
            # Haiku 5.5: prompts up to 100K tokens ($0.50 / $2.50 above that).
            prices = (0.10, 0.01, 0.50) if version >= (5, 5) else (
                (1.00, 0.10, 5.00) if version >= (4, 5) else (0.80, 0.08, 4.00))
            window = 1_000_000 if version >= (5, 5) else 200_000
        else:
            line = "sonnet"
            prices = (2.00, 0.10, 10.00) if version >= (5, 5) else (
                (2.00, 0.20, 10.00) if version >= (5, 0) else (3.00, 0.30, 15.00))
            window = 1_000_000 if version >= (4, 6) else 200_000
        return rate(f"claude-{line}", prices[0], prices[1], prices[2], window,
                    cache_write_per_m=round(prices[0] * 1.25, 4))

    # DeepSeek (V4 Pro and Flash, automatic context caching): peak-hour rates, twice the off-peak.
    if b in {"deepseek_account", "deepseek_web"} or "deepseek" in m:
        if "pro" in m or "reasoner" in m or "r1" in m:
            return rate("deepseek-pro", 1.32, 0.044, 3.96, 1_000_000)
        return rate("deepseek-flash", 0.30, 0.006, 1.20, 1_000_000)

    # Google Gemini (Gemini API Standard rates; Vertex AI lists the same for these models).
    if b == "google_cloud" or "gemini" in m or "argon" in m:
        if "flash-lite" in m:
            return rate("gemini-flash-lite", 0.30, 0.03, 2.50, 1_048_576)
        if "flash" in m:
            # Gemini 3.8 Flash from 2027-01-01 ($0.75 / $3.75 until 2026-12-31).
            return rate("gemini-flash", 1.50, 0.15, 7.50, 1_048_576)
        if "hydrogen" in m:
            return rate("gemini-hydrogen", 1.50, 0.075, 7.50, 1_048_576)
        if "neon" in m:
            return rate("gemini-neon", 3.00, 0.15, 15.00, 1_048_576)
        if "gemini-3" in m:
            # Gemini 3.1 Pro preview, prompts up to 200K tokens.
            return rate("gemini-pro", 2.00, 0.20, 12.00, 1_048_576)
        if "gemini-2" in m:
            return rate("gemini-pro", 1.25, 0.31, 10.00, 1_048_576)
        # Gemini 4 Carbon and Argon.
        return rate("gemini-4", 4.00, 0.20, 20.00, 1_048_576)

    # OpenAI / Codex models (prompts up to 272K tokens). The page lists no context windows.
    window = 400_000 if b == "codex" else 200_000
    if "nano" in m or "luna" in m:
        return rate("openai-nano", 0.20, 0.02, 1.25, 200_000)
    if "mini" in m:
        return rate("openai-mini", 0.75, 0.075, 4.50, 200_000)
    if m.startswith(("o1", "o3", "o4")):
        return rate("openai-reasoning", 2.00, 0.50, 8.00, 200_000)
    if "gpt-4" in m:
        return rate("gpt-4", 2.00, 0.50, 8.00, 128_000)
    if m.endswith("-pro") or "-pro-" in m:
        return rate("openai-pro", 30.00, 30.00, 180.00, window)
    if "terra" in m:
        return rate("openai-terra", 2.00, 0.20, 12.00, window)
    if "-sol" in m or "gpt-5.5" in m or "gpt-5.6" in m:
        return rate("openai-flagship", 5.00, 0.50, 30.00, window)
    if "gpt-5.4" in m:
        return rate("openai-gpt-5.4", 2.50, 0.25, 15.00, window)
    if "gpt-5.2" in m or "gpt-5.3" in m:
        return rate("openai-gpt-5.2", 1.75, 0.175, 14.00, window)
    return rate("gpt-5-codex", 1.25, 0.125, 10.00, window)


#: Claude API list prices in USD per 1M tokens: (input, 5-minute cache write, 1-hour cache
#: write, cache read, output). Checked 2026-12-10 against platform.claude.com "Pricing".
_CLAUDE_API_RATES: dict[str, tuple[float, float, float, float, float]] = {
    "opus": (4.00, 5.00, 8.00, 0.20, 20.00),
    "sonnet": (2.00, 2.50, 4.00, 0.10, 10.00),
    "haiku": (0.10, 0.125, 0.20, 0.01, 0.50),
    "fable": (8.00, 10.00, 16.00, 0.20, 40.00),
}
#: Haiku 5.5 above 100K prompt tokens: the whole request at these prices.
_HAIKU_LONG_RATES = (0.50, 0.625, 1.00, 0.05, 2.50)
HAIKU_LONG_PROMPT = 100_000


def claude_api_rates(model: str, prompt_tokens: int = 0) -> tuple[float, float, float, float, float]:
    """(input, 5m write, 1h write, cache read, output) USD per 1M tokens of a Claude API model."""
    m = (model or "").strip().lower()
    claude = _CLAUDE_VERSION.search(m)
    line = claude.group(1) if claude else ""
    version = (int(claude.group(2)), int(claude.group(3) or 0)) if claude else (0, 0)
    current = {"opus": (5, 5), "sonnet": (5, 5), "haiku": (5, 5), "fable": (5, 2)}.get(line)
    if current is not None and version >= current:
        if line == "haiku" and prompt_tokens > HAIKU_LONG_PROMPT:
            return _HAIKU_LONG_RATES
        return _CLAUDE_API_RATES[line]
    # Earlier models: the generic Claude rates, 1-hour writes at twice the input price.
    pricing = resolve_model_pricing("claude_api", m or "claude")
    return (pricing.input_per_m, pricing.cache_write_per_m, pricing.input_per_m * 2,
            pricing.cached_input_per_m, pricing.output_per_m)


def claude_api_cost_usd(model: str, usage: Json) -> float | None:
    """The list-price cost of one Claude API request, from the ``usage`` Claude reported.

    ``input_tokens`` are the uncached ones; cache writes are split into 5-minute and 1-hour
    entries by ``cache_creation`` when Claude reports it (all at 5 minutes otherwise).
    """
    uncached = _valid_int(usage.get("input_tokens"))
    output = _valid_int(usage.get("output_tokens"))
    if uncached is None and output is None:
        return None
    reads = _valid_int(usage.get("cache_read_input_tokens")) or 0
    writes = _valid_int(usage.get("cache_creation_input_tokens")) or 0
    detail = usage.get("cache_creation")
    if not isinstance(detail, dict):
        detail = {}
    long_writes = _valid_int(detail.get("ephemeral_1h_input_tokens")) or 0
    short_writes = _valid_int(detail.get("ephemeral_5m_input_tokens"))
    if short_writes is None:
        short_writes = max(0, writes - long_writes)
    prompt = (uncached or 0) + reads + short_writes + long_writes
    rate_in, rate_5m, rate_1h, rate_read, rate_out = claude_api_rates(model, prompt)
    cost = ((uncached or 0) * rate_in + short_writes * rate_5m + long_writes * rate_1h
            + reads * rate_read + (output or 0) * rate_out) / 1_000_000.0
    return round(cost, 8)


def _usage_pricing(usage: Json, backend: str, model: str) -> tuple[str, str, ModelPricing]:
    resolved_backend = str(usage.get("source") or backend or "").strip()
    resolved_model = str(usage.get("model") or model or "").strip()
    if resolved_backend == "openai_api":
        pricing = openai_api_pricing(resolved_model, _valid_int(usage.get("input_tokens")) or 0)
        if pricing is not None:
            return resolved_backend, resolved_model, pricing
    return resolved_backend, resolved_model, resolve_model_pricing(resolved_backend, resolved_model)


def _input_split(inputs: int | None, reads: int | None, writes: int | None) -> tuple[int, int, int]:
    if inputs is None:
        return reads or 0, writes or 0, 0
    cached = min(inputs, reads or 0)
    written = min(inputs - cached, writes or 0)
    return cached, written, inputs - cached - written


def _token_costs(pricing: ModelPricing, uncached_tokens: int, cached_tokens: int,
                 write_tokens: int, output_tokens: int, usage: Json) -> tuple[float, float, float, float]:
    input_cost = (uncached_tokens / 1_000_000.0) * pricing.input_per_m
    cached_cost = (cached_tokens / 1_000_000.0) * pricing.cached_input_per_m
    write_cost = (write_tokens / 1_000_000.0) * pricing.cache_write_per_m
    if pricing.family in _OPENAI_LONG_RATES and pricing.cache_write_per_m > pricing.input_per_m:
        # A 12-hour cache write costs twice the 30-minute rate.
        writes_12h = min(write_tokens, _valid_int(usage.get("cache_creation_12h_input_tokens")) or 0)
        write_cost += (writes_12h / 1_000_000.0) * pricing.cache_write_per_m
    output_cost = (output_tokens / 1_000_000.0) * pricing.output_per_m
    return input_cost, cached_cost, write_cost, output_cost


def usage_amounts(event: Json, backend: str, model: str) -> tuple[int, float]:
    """Count one recorded request, falling back to its own rates only when no charge was reported."""
    usage = event.get("usage")
    if not isinstance(usage, dict):
        usage = event
    tokens = _valid_int(usage.get("total_tokens"))
    if not tokens:
        tokens = (_valid_int(usage.get("input_tokens")) or 0) + (_valid_int(usage.get("output_tokens")) or 0)
    charged = _valid_number(usage.get("charged_usd"))
    if charged is None:
        # Session totals need no UI labels, percentages, savings or rates table.
        inputs = _valid_int(usage.get("input_tokens"))
        outputs = _valid_int(usage.get("output_tokens")) or 0
        cached, written, uncached = _input_split(inputs, _valid_int(usage.get("cached_input_tokens")),
                                                 _valid_int(usage.get("cache_creation_input_tokens")))
        _, _, pricing = _usage_pricing(usage, backend, model)
        parts = _token_costs(pricing, uncached, cached, written, outputs, usage)
        charged = round(parts[0] + parts[1] + parts[2] + parts[3], 6)
    return tokens, float(charged)


def calculate_cost_telemetry(usage: Json, backend: str = "", model: str = "") -> Json:
    """Compute exact USD cost, prompt-caching hit rate, and cache savings from a usage mapping."""
    resolved_backend, resolved_model, pricing = _usage_pricing(usage, backend, model)

    raw_in = _valid_int(usage.get("input_tokens"))
    raw_cached = _valid_int(usage.get("cached_input_tokens"))
    raw_write = _valid_int(usage.get("cache_creation_input_tokens"))
    raw_out = _valid_int(usage.get("output_tokens"))
    raw_total = _valid_int(usage.get("total_tokens"))

    measured = raw_in is not None or raw_out is not None
    input_tokens = raw_in or 0
    cached_tokens, write_tokens, uncached_tokens = _input_split(raw_in, raw_cached, raw_write)
    output_tokens = raw_out or 0
    total_tokens = raw_total if raw_total is not None else (input_tokens + output_tokens if measured else 0)

    input_cost, cached_cost, write_cost, output_cost = _token_costs(
        pricing, uncached_tokens, cached_tokens, write_tokens, output_tokens, usage)
    total_cost = input_cost + cached_cost + write_cost + output_cost
    # A provider that reports what it actually charged is authoritative: list prices cannot know
    # cache-write surcharges, tiered rates or rounding.
    charged = _valid_number(usage.get("charged_usd"))
    charged_eur = _valid_number(usage.get("charged_eur"))
    # An account counted by quota: the share of the monthly quota (and of today's Kira Eco).
    quota_month = _valid_number(usage.get("quota_month_pct"))
    quota_eco = _valid_number(usage.get("quota_eco_pct"))
    if charged is not None:
        total_cost = float(charged)

    # What the same prompt + completion would have cost without prompt caching reads
    baseline_input_cost = (input_tokens / 1_000_000.0) * pricing.input_per_m
    baseline_total_cost = baseline_input_cost + output_cost
    cache_savings_usd = max(
        0.0,
        (cached_tokens / 1_000_000.0) * max(0.0, pricing.input_per_m - pricing.cached_input_per_m),
    )

    cache_hit_percent = (cached_tokens / input_tokens * 100.0) if input_tokens > 0 else 0.0
    cache_savings_percent = (
        (cache_savings_usd / baseline_input_cost * 100.0) if baseline_input_cost > 0 else 0.0
    )

    return {
        "measured": measured and (pricing.family != "unknown" or charged is not None),
        "backend": resolved_backend,
        "model": resolved_model,
        "family": pricing.family,
        "billing_mode": pricing.billing_mode,
        "input_tokens": input_tokens if raw_in is not None else None,
        "uncached_input_tokens": uncached_tokens if raw_in is not None else None,
        "cached_input_tokens": cached_tokens if raw_cached is not None else None,
        "cache_creation_input_tokens": write_tokens if raw_write is not None else None,
        "output_tokens": output_tokens if raw_out is not None else None,
        "total_tokens": total_tokens if measured else None,
        "input_cost_usd": round(input_cost, 6),
        "cached_input_cost_usd": round(cached_cost, 6),
        "cache_write_cost_usd": round(write_cost, 6),
        "output_cost_usd": round(output_cost, 6),
        "total_cost_usd": round(total_cost, 6),
        # Kira Cloud also reports the charge in euro, the currency of its balance.
        "charged_eur": round(float(charged_eur), 6) if charged_eur is not None else None,
        "quota_month_pct": round(float(quota_month), 4) if quota_month is not None else None,
        "quota_eco_pct": round(float(quota_eco), 4) if quota_eco is not None else None,
        "baseline_cost_usd": round(baseline_total_cost, 6),
        "cache_savings_usd": round(cache_savings_usd, 6),
        "cache_hit_percent": round(cache_hit_percent, 2),
        "cache_savings_percent": round(cache_savings_percent, 2),
        "rates_per_m": {
            "input": pricing.input_per_m,
            "cached_input": pricing.cached_input_per_m,
            "cache_write": pricing.cache_write_per_m,
            "output": pricing.output_per_m,
        },
    }


def estimate_context_gauge(
    usage: Json | None,
    context: Json | None = None,
    *,
    backend: str = "",
    model: str = "",
    draft_text: str = "",
    transcript_tokens: int = 0,
    catalog_window: int | None = None,
) -> Json:
    """Compute real-time context window occupancy and fill thresholds for the input bar."""
    u = usage if isinstance(usage, dict) else {}
    ctx = context if isinstance(context, dict) else {}
    raw_policy = ctx.get("policy")
    policy: Json = raw_policy if isinstance(raw_policy, dict) else {}
    raw_metrics = ctx.get("metrics")
    metrics: Json = raw_metrics if isinstance(raw_metrics, dict) else {}

    resolved_backend = str(backend or u.get("source") or ctx.get("backend") or "codex").strip()
    resolved_model = str(model or u.get("model") or ctx.get("model") or "").strip()
    pricing = resolve_model_pricing(resolved_backend, resolved_model)

    capacity = (
        _valid_int(policy.get("active_context_window"))
        or _valid_int(policy.get("context_window"))
        or _valid_int(u.get("model_context_window"))
        or _valid_int(catalog_window)
        or _valid_int(policy.get("max_context_window"))
        or pricing.default_context_window
    )

    raw_last = u.get("last_request")
    last_req: Json = raw_last if isinstance(raw_last, dict) else {}
    measured_history = (
        _valid_int(last_req.get("input_tokens"))
        or _valid_int(metrics.get("preflight_input_tokens"))
        or _valid_int(metrics.get("input_tokens"))
        or _valid_int(metrics.get("estimated_tokens"))
        or _valid_int(metrics.get("visible_estimated_tokens"))
        or _valid_int(u.get("input_tokens"))
    )
    is_measured = measured_history is not None
    history_tokens = measured_history if measured_history is not None else max(0, int(transcript_tokens or 0))

    draft_bytes = len((draft_text or "").strip().encode("utf-8"))
    draft_tokens = (draft_bytes + 3) // 4 if draft_bytes > 0 else 0
    used_tokens = history_tokens + draft_tokens

    fill_percent = min(100.0, (used_tokens / capacity) * 100.0) if capacity > 0 else 0.0
    compact_threshold = _valid_int(policy.get("compact_threshold"))
    if fill_percent >= 85.0:
        level = "critical"
    elif fill_percent >= 65.0 or (compact_threshold and used_tokens >= compact_threshold):
        level = "warning"
    else:
        level = "normal"

    return {
        "backend": resolved_backend,
        "model": resolved_model,
        "capacity_tokens": capacity,
        "history_tokens": history_tokens,
        "draft_tokens": draft_tokens,
        "used_tokens": used_tokens,
        "remaining_tokens": max(0, capacity - used_tokens),
        "fill_percent": round(fill_percent, 1),
        "level": level,
        "measured": is_measured,
        "compact_threshold": compact_threshold,
    }


def missing_api_price(backend: str, model: str, cost_budget_usd: float) -> bool:
    """An explicit money limit cannot safely admit an unpriced automatic API request."""
    return (cost_budget_usd > 0 and backend == "openai_api"
            and resolve_model_pricing(backend, model).family == "unknown")


def evaluate_budget(
    total_tokens: int,
    total_cost_usd: float,
    *,
    token_budget: int = 0,
    cost_budget_usd: float = 0.0,
) -> Json:
    """Evaluate token and cost usage against configured budget thresholds."""
    t_limit = max(0, int(token_budget or 0))
    c_limit = max(0.0, float(cost_budget_usd or 0.0))
    t_used = max(0, int(total_tokens or 0))
    c_used = max(0.0, float(total_cost_usd or 0.0))

    token_pct = (t_used / t_limit * 100.0) if t_limit > 0 else 0.0
    cost_pct = (c_used / c_limit * 100.0) if c_limit > 0 else 0.0
    max_pct = max(token_pct, cost_pct)

    token_exceeded = t_limit > 0 and t_used >= t_limit
    cost_exceeded = c_limit > 0 and c_used >= c_limit
    exceeded = token_exceeded or cost_exceeded
    warning = not exceeded and max_pct >= 80.0

    return {
        "active": t_limit > 0 or c_limit > 0,
        "token_budget": t_limit,
        "cost_budget_usd": round(c_limit, 4),
        "tokens_used": t_used,
        "cost_used_usd": round(c_used, 6),
        "token_percent": round(min(100.0, token_pct), 1) if t_limit > 0 else 0.0,
        "cost_percent": round(min(100.0, cost_pct), 1) if c_limit > 0 else 0.0,
        "max_percent": round(min(100.0, max_pct), 1),
        "token_exceeded": token_exceeded,
        "cost_exceeded": cost_exceeded,
        "exceeded": exceeded,
        "warning": warning,
        "level": "critical" if exceeded else ("warning" if warning else "normal"),
    }
