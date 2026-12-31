"""Incremental, replaceable measurements for the active transcript."""

from copy import copy
from dataclasses import dataclass
import math
from typing import Any

from kira.domain.contracts import Json
from kira.domain.pricing import openai_api_pricing, usage_amounts


def _amount(value: Any) -> float | None:
    if isinstance(value, (float, int)) and not isinstance(value, bool) and value >= 0 and math.isfinite(value):
        return float(value)
    return None


@dataclass(frozen=True, slots=True)
class _Measurement:
    inputs: int
    outputs: int
    total: int
    cached: int
    reasoning: int
    usd: float
    estimated: bool
    unpriced: bool
    eur: float | None
    month: float | None
    eco: float | None


class SessionUsage:
    """Keep only additive fields. Duplicate round IDs replace their previous contribution."""

    def __init__(self) -> None:
        self._rounds: dict[tuple[str, int | str], _Measurement] = {}
        self.inputs = self.outputs = self.total = self.cached = self.reasoning = 0
        self.estimates = self.unpriced = self.eur_count = self.quota_count = 0
        self.usd = self.eur = self.month = self.eco = 0.0

    def snapshot(self) -> "SessionUsage":
        # Rows are immutable. Copying the index keeps cached chats independent.
        result = copy(self)
        result._rounds = self._rounds.copy()
        return result

    def _apply(self, row: _Measurement, sign: int) -> None:
        self.inputs += sign * row.inputs
        self.outputs += sign * row.outputs
        self.total += sign * row.total
        self.cached += sign * row.cached
        self.reasoning += sign * row.reasoning
        self.usd += sign * row.usd
        self.estimates += sign * row.estimated
        self.unpriced += sign * row.unpriced
        if row.eur is not None:
            self.eur += sign * row.eur
            self.eur_count += sign
        if row.month is not None or row.eco is not None:
            self.quota_count += sign
            if row.month is not None and row.month <= 100:
                self.month += sign * row.month
            if row.eco is not None and row.eco <= 100:
                self.eco += sign * row.eco

    def record(self, key: tuple[str, int | str], usage: Json, backend: str, model: str) -> None:
        inputs, outputs = usage.get("input_tokens"), usage.get("output_tokens")
        old = self._rounds.get(key)
        if type(inputs) is not int or type(outputs) is not int:
            if old is not None:
                self._apply(old, -1)
                del self._rounds[key]
            return
        total = usage.get("total_tokens")
        cached = usage.get("cached_input_tokens")
        reasoning = usage.get("reasoning_output_tokens")
        reported = _amount(usage.get("charged_usd"))
        unpriced = (reported is None and (usage.get("source") or backend) == "openai_api"
                    and openai_api_pricing(str(usage.get("model") or model)) is None)
        row = _Measurement(
            inputs, outputs, total if type(total) is int else inputs + outputs,
            cached if type(cached) is int else 0, reasoning if type(reasoning) is int else 0,
            reported if reported is not None else usage_amounts(usage, backend, model)[1],
            reported is None, unpriced, _amount(usage.get("charged_eur")),
            _amount(usage.get("quota_month_pct")), _amount(usage.get("quota_eco_pct")),
        )
        if old is not None:
            self._apply(old, -1)
        self._rounds[key] = row
        self._apply(row, 1)

    def publish(self, usage: Json) -> None:
        count = len(self._rounds)
        if not count:
            return
        totals: Json = {
            "totalTokens": self.total, "inputTokens": self.inputs, "cachedInputTokens": self.cached,
            "outputTokens": self.outputs, "reasoningOutputTokens": self.reasoning, "requests": count,
        }
        if self.unpriced:
            # A later switch to a priced model must not re-price these earlier rounds.
            totals["priceUnavailable"] = True
        else:
            totals["budgetUsd" if self.estimates else "chargedUsd"] = round(self.usd, 6)
        if self.eur_count == count:
            totals["chargedEur"] = round(self.eur, 6)
        if self.quota_count:
            totals["quotaMonthPct"] = round(self.month, 4)
            totals["quotaEcoPct"] = round(self.eco, 4)
        usage["thread_total"] = totals
        usage.setdefault("requests", count)
