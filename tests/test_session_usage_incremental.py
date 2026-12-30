"""Regression tests for live usage updates, replacements and chat caches."""

import pytest

from kira.ui import session_usage
from kira.ui.session_usage import SessionUsage


def publish(ledger):
    output = {}
    ledger.publish(output)
    return output.get("thread_total", {})


def test_one_new_round_never_reprices_old_rounds(monkeypatch):
    prices = []
    ledger = SessionUsage()

    def estimate(row, backend, model):
        prices.append((backend, model))
        return 2, 0.001

    monkeypatch.setattr(session_usage, "usage_amounts", estimate)
    sample = {"input_tokens": 1, "output_tokens": 1}
    for i in range(500):
        ledger.record(("run", i), sample, "claude_api", "model-a")
        assert publish(ledger)["requests"] == i + 1
    assert len(prices) == 500
    ledger.record(("other", 0), sample, "openrouter", "model-b")
    assert prices[-1] == ("openrouter", "model-b") and len(prices) == 501
    assert publish(ledger)["budgetUsd"] == 0.501


def test_replacing_measurements_keeps_only_the_latest_charge_and_quota():
    ledger = SessionUsage()
    key = ("first", "id")
    sample = {"input_tokens": 91, "output_tokens": 9, "cached_input_tokens": 7,
              "reasoning_output_tokens": 1, "charged_usd": 0.5, "charged_eur": 0.47,
              "quota_month_pct": 0.09, "quota_eco_pct": 1.03}
    ledger.record(key, sample, "kira_cloud", "eco")
    before = publish(ledger)
    ledger.record(key, sample, "kira_cloud", "eco")
    assert publish(ledger) == before
    ledger.record(("second", "id"), sample, "kira_cloud", "eco")
    assert publish(ledger)["totalTokens"] == 200
    ledger.record(key, {"input_tokens": 5, "output_tokens": 2, "total_tokens": 9}, "ollama", "local")
    assert publish(ledger) == {
        "totalTokens": 109, "inputTokens": 96, "outputTokens": 11, "reasoningOutputTokens": 1,
        "requests": 2, "cachedInputTokens": 7, "budgetUsd": 0.5,
        "quotaMonthPct": 0.09, "quotaEcoPct": 1.03,
    }
    ledger.record(key, {"input_tokens": 5}, "ollama", "local")
    assert publish(ledger) == before
    ledger.record(("second", "id"), {}, "kira_cloud", "eco")
    assert not publish(ledger)


def test_cached_chat_is_independent_and_keeps_real_zero():
    ledger = SessionUsage()
    record = {"input_tokens": 5, "output_tokens": 2, "charged_usd": 0.0, "charged_eur": 0}
    ledger.record(("a", 1), record, "kira_cloud", "eco")
    cached = ledger.snapshot()
    record["charged_usd"] = 0.245
    ledger.record(("a", 1), record, "kira_cloud", "eco")
    restored = cached.snapshot()
    assert publish(restored)["chargedUsd"] == 0
    restored.record(("a", 2), record, "kira_cloud", "eco")
    assert publish(restored)["chargedUsd"] == pytest.approx(0.245)
    assert publish(cached)["requests"] == publish(ledger)["requests"] == 1
    assert publish(ledger)["chargedUsd"] == 0.245


def test_only_usage_is_notified_for_a_burst_and_native_totals_win(qapp, tmp_path, monkeypatch):
    from PySide6.QtTest import QSignalSpy

    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    ui = Workspace(Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime"))))
    monkeypatch.setattr(ui.client, "request", lambda *args, **kwargs: True)
    ui._project = {"id": "p"}
    ui._session = {"id": "chat", "project_id": "p", "backend": "ollama", "model": "m", "settings": {}}
    ui._runs["run"] = {"id": "run", "session_id": "chat", "state": "running"}
    usage = QSignalSpy(ui.usageChanged)
    chat = QSignalSpy(ui.transcriptChanged)
    general = QSignalSpy(ui.changed)

    def send(seq, **extra):
        ui._event({"type": "usage", "seq": seq, "run_id": "run",
                   "payload": {"input_tokens": 10, "output_tokens": 1, **extra}})

    try:
        ui._hold_live()
        ui._hold_live()
        send(1)
        send(2)
        ui._release_live()
        assert usage.count() == 0
        ui._release_live()
        assert usage.count() == 1 and ui.usageData["thread_total"]["totalTokens"] == 22
        send(3, thread_total={"totalTokens": 1234})
        assert usage.count() == 2 and ui.usageData["thread_total"] == {"totalTokens": 1234}
        send(4)
        assert usage.count() == 3 and ui.usageData["thread_total"]["totalTokens"] == 44
        assert chat.count() == general.count() == 0
        ui._hold_live()
        send(5)
        ui._event({"type": "message.completed", "seq": 6, "run_id": "run",
                   "payload": {"item_id": "answer", "content": "Done"}})
        ui._release_live()
        assert general.count() == chat.count() == 1
        assert usage.count() == 4 and ui.usageData["thread_total"]["totalTokens"] == 55
    finally:
        ui.close()


@pytest.mark.parametrize("usage", [
    {"input_tokens": 40000, "cached_input_tokens": 35700, "cache_creation_input_tokens": 8000, "output_tokens": 300},
    {"input_tokens": 97, "cached_input_tokens": 600, "output_tokens": 1234},
    {"cached_input_tokens": 45, "cache_creation_input_tokens": 20, "output_tokens": 1000},
    {"input_tokens": 10, "output_tokens": 4000, "charged_usd": 0.0},
    {"input_tokens": 190, "output_tokens": 90, "charged_usd": 0.05},
])
def test_incremental_estimates_match_telemetry(usage):
    from kira.domain.pricing import calculate_cost_telemetry, usage_amounts

    for backend, model in (("ollama", "local"), ("claude_api", "claude-sonnet-4-6"), ("kira_cloud", "eco")):
        _, value = usage_amounts(usage, backend, model)
        assert value == calculate_cost_telemetry(usage, backend, model)["total_cost_usd"]


def test_new_catalog_overrides_cached_estimates(monkeypatch):
    from kira.domain import pricing

    monkeypatch.setattr(pricing, "_DYNAMIC_PRICING", {})
    model = "test-dynamic-price"
    first = pricing.resolve_model_pricing("openrouter", model)
    assert pricing.resolve_model_pricing("openrouter", model) is first
    pricing.register_catalog_pricing("openrouter", [
        {"id": model, "pricing": {"input_per_1m_usd": 17, "output_per_1m_usd": 35}},
    ])
    _, usd = pricing.usage_amounts({"input_tokens": 1000000, "output_tokens": 1000000}, "openrouter", model)
    assert usd == 52.0
