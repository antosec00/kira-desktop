"""Tests for Cost Telemetry, Prompt Caching stats, Context Window gauge, Token Budgeting, and Sub-Agent Waterfall Timeline."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject
from PySide6.QtQuick import QQuickItem

from kira.domain.paths import Paths
from kira.domain.pricing import (
    calculate_cost_telemetry,
    estimate_context_gauge,
    evaluate_budget,
    resolve_model_pricing,
)
from kira.service.storage import Store, new_id, now
from kira.service.team_store import TeamStore
from kira.ui.app import create_engine
from kira.ui.controller import Workspace


def test_pricing_and_prompt_caching_savings_for_anthropic_deepseek_openai_and_ollama():
    # Anthropic Claude Sonnet 4.6: $3/M input, $0.30/M cached (90% discount), $15/M output
    usage_claude = {
        "source": "anthropic_api",
        "model": "claude-sonnet-4-6",
        "input_tokens": 100_000,
        "cached_input_tokens": 90_000,
        "output_tokens": 2_000,
        "total_tokens": 102_000,
    }
    res = calculate_cost_telemetry(usage_claude)
    assert res["billing_mode"] == "api"
    # 10k uncached * $3/M ($0.03) + 90k cached * $0.30/M ($0.027) + 2k output * $15/M ($0.03) = $0.087
    assert res["total_cost_usd"] == pytest.approx(0.087, rel=1e-4)
    # Without cache: 100k * $3/M ($0.30) + 2k * $15/M ($0.03) = $0.33 -> saved $0.243
    assert res["cache_savings_usd"] == pytest.approx(0.243, rel=1e-4)
    assert res["cache_hit_percent"] == pytest.approx(90.0)

    # DeepSeek Web subscription: subscription mode with cache discount on deepseek-chat
    p_ds = resolve_model_pricing("deepseek_web", "deepseek-chat")
    assert p_ds.billing_mode == "subscription"
    assert p_ds.cached_input_per_m < p_ds.input_per_m

    # Local Ollama: $0.00 cost
    res_local = calculate_cost_telemetry(
        {"input_tokens": 50_000, "output_tokens": 10_000},
        backend="ollama",
        model="qwen2.5-coder:32b",
    )
    assert res_local["billing_mode"] == "local"
    assert res_local["total_cost_usd"] == 0.0


def test_context_window_gauge_thresholds_and_draft_estimation():
    gauge_normal = estimate_context_gauge(
        {"last_request": {"input_tokens": 24_000}},
        backend="openai_api",
        model="gpt-5.4",
        draft_text="Hello world " * 100,
    )
    assert gauge_normal["level"] == "normal"
    assert gauge_normal["draft_tokens"] > 0
    assert 0 < gauge_normal["fill_percent"] < 65.0

    gauge_warn = estimate_context_gauge(
        {"last_request": {"input_tokens": 150_000}},
        backend="anthropic_api",
        model="claude-sonnet-4-6",
        catalog_window=200_000,
    )
    assert gauge_warn["level"] == "warning"
    assert gauge_warn["fill_percent"] == pytest.approx(75.0)

    gauge_crit = estimate_context_gauge(
        {"last_request": {"input_tokens": 180_000}},
        backend="anthropic_api",
        model="claude-sonnet-4-6",
        draft_text="x" * 8000,
        catalog_window=200_000,
    )
    assert gauge_crit["level"] == "critical"
    assert gauge_crit["fill_percent"] >= 85.0


def test_budget_evaluation_for_tokens_and_usd():
    ok = evaluate_budget(50_000, 0.40, token_budget=100_000, cost_budget_usd=1.0)
    assert ok["active"] and not ok["exceeded"] and not ok["warning"]

    warn = evaluate_budget(85_000, 0.40, token_budget=100_000, cost_budget_usd=1.0)
    assert warn["active"] and warn["warning"] and not warn["exceeded"]

    exceeded = evaluate_budget(60_000, 1.05, token_budget=100_000, cost_budget_usd=1.0)
    assert exceeded["active"] and exceeded["exceeded"] and exceeded["cost_exceeded"]


def test_team_store_waterfall_telemetry_and_tool_spans(tmp_path):
    store = Store(tmp_path / "kira.sqlite")
    teams_db = TeamStore(store, lambda _event: None)
    project = {
        "id": "proj-1",
        "name": "Telemetry Project",
        "root": str(tmp_path),
        "permission": "project_write",
    }
    ts = now()
    store.db.execute(
        "INSERT INTO projects VALUES (?,?,?,?,?,?,?,?)",
        (project["id"], project["name"], project["root"], "", project["permission"], "{}", ts, ts),
    )

    config = {
        "request_id": new_id(),
        "goal": "Inspect performance and caching",
        "mode": "manual",
        "backend": "claude_code",
        "model": "claude-sonnet-4-6",
        "settings": {"token_budget": 100_000, "cost_budget_usd": 0.50},
        "round_limit": 3,
        "concurrency": 2,
        "max_agents": 2,
    }
    members = [
        {"id": "coordinator", "name": "Coordinator", "role": "Lead", "instructions": "", "access": "read"},
        {"id": "agent_1", "name": "Profiler", "role": "Analyze spans", "instructions": "", "access": "read"},
    ]
    team = teams_db.create(project, config, "fp-1", members)
    member_row = teams_db.member(team["id"], "agent_1")
    run, _ = store.create_run(member_row["session_id"], new_id(), "Run profiler")
    run_id = run["id"]
    store.db.execute(
        "INSERT INTO team_steps VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (team["id"], 1, "step_1", "agent_1", "Profile SQLite queries", "Run profiler", "read", "[]", "completed", run_id, None, None, ts, ts),
    )
    store.db.execute(
        "INSERT INTO team_run_links VALUES (?,?,?,?,?,?)",
        (run_id, team["id"], "agent_1", 1, "step_1", 0),
    )
    store.event(run_id, "run.state", {"state": "running"})
    store.event(run_id, "tool.started", {"tool_id": "t1", "name": "read_file"})
    store.event(run_id, "tool.completed", {"tool_id": "t1", "name": "read_file", "output": "ok"})
    store.event(
        run_id,
        "usage",
        {
            "source": "claude_code",
            "model": "claude-sonnet-4-6",
            "input_tokens": 40_000,
            "cached_input_tokens": 30_000,
            "output_tokens": 1_500,
            "total_tokens": 41_500,
        },
    )
    store.event(run_id, "run.state", {"state": "completed"})

    telemetry = teams_db.telemetry(team["id"])
    assert telemetry["total_tokens"] == 41_500
    assert telemetry["cached_input_tokens"] == 30_000
    assert telemetry["cache_hit_percent"] == pytest.approx(75.0)
    assert telemetry["total_cost_usd"] > 0
    assert telemetry["cache_savings_usd"] > 0
    assert len(telemetry["spans"]) == 1
    span = telemetry["spans"][0]
    assert span["member_id"] == "agent_1"
    assert span["member_name"] == "Profiler"
    assert span["duration_ms"] >= 0
    assert len(span["tool_spans"]) == 1
    assert span["tool_spans"][0]["name"] == "read_file"
    assert span["tool_spans"][0]["status"] == "completed"
    assert telemetry["budget"]["active"] and not telemetry["budget"]["exceeded"]

    # A second request with a reported amount must not re-price the first request.
    store.event(run_id, "usage", {"input_tokens": 1, "output_tokens": 2, "charged_usd": 0.6})
    updated = teams_db.telemetry(team["id"])
    total = telemetry["total_cost_usd"] + 0.6
    assert updated["total_tokens"] == 41_503
    assert updated["total_cost_usd"] == pytest.approx(total)
    assert updated["spans"][0]["cost_usd"] == pytest.approx(total)
    assert updated["budget"]["cost_exceeded"]
    store.db.close()


def test_qml_context_window_gauge_and_usage_dialog_telemetry(qapp, qtbot, tmp_path):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    workspace = Workspace(paths)
    workspace._backend = "claude_code"
    workspace._model = "claude-sonnet-4-6"
    workspace._usage = {
        "source": "claude_code",
        "model": "claude-sonnet-4-6",
        "requests": 2,
        "input_tokens": 100_000,
        "cached_input_tokens": 80_000,
        "output_tokens": 2_000,
        "total_tokens": 102_000,
        "last_request": {
            "source": "claude_code",
            "model": "claude-sonnet-4-6",
            "input_tokens": 50_000,
            "cached_input_tokens": 40_000,
            "output_tokens": 1_000,
            "total_tokens": 51_000,
        },
    }
    engine = create_engine(workspace)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    try:
        gauge = window.findChild(QQuickItem, "contextWindowGauge")
        assert gauge is not None
        label = window.findChild(QQuickItem, "contextWindowGaugeLabel")
        assert label is not None
        assert "%" in label.property("text")

        # Update cost & token budgets and verify UsageDialog cards
        workspace.setCostBudgetUsd(2.0)
        workspace.setTokenBudget(500_000)
        assert workspace.costBudgetUsd == pytest.approx(2.0)
        assert workspace.tokenBudget == 500_000

        usage_dialog = window.findChild(QObject, "usageDialog")
        assert usage_dialog is not None
        QMetaObject.invokeMethod(usage_dialog, "open")
        qtbot.waitUntil(lambda: usage_dialog.property("opened"))
        for card_name in ("usageCostCard", "usagePromptCachingCard", "usageBudgetCard"):
            card = window.findChild(QQuickItem, card_name)
            assert card is not None and card.isVisible()
        QMetaObject.invokeMethod(usage_dialog, "close")
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        workspace.close()
        workspace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_workspace_accumulates_session_tokens_across_rounds_and_displays_real_total(qapp, tmp_path):
    from kira.ui.metrics import present_context_gauge

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    workspace = Workspace(paths)
    try:
        workspace._backend = "google_cloud"
        workspace._model = "gemini-4-argon"
        workspace._session = {"id": "sess-1", "backend": "google_cloud", "model": "gemini-4-argon"}
        workspace._runs["run-1"] = {"id": "run-1", "session_id": "sess-1", "state": "running"}

        workspace._apply_event({
            "run_id": "run-1",
            "seq": 1,
            "type": "usage",
            "payload": {"source": "google_cloud", "round": 0, "input_tokens": 20_000, "output_tokens": 500},
        })
        workspace._apply_event({
            "run_id": "run-1",
            "seq": 2,
            "type": "usage",
            "payload": {"source": "google_cloud", "round": 1, "input_tokens": 35_000, "output_tokens": 800},
        })

        usage = workspace.usageData
        assert usage["total_tokens"] == 35_800
        assert usage["requests"] == 2
        assert usage["thread_total"]["inputTokens"] == 55_000
        assert usage["thread_total"]["outputTokens"] == 1_300
        assert usage["thread_total"]["totalTokens"] == 56_300

        gauge = present_context_gauge(usage, backend="google_cloud", model="gemini-4-argon", catalog_window=1_048_576)
        assert gauge["session_total_tokens"] == 56_300
        assert "56" in gauge["short_label"] and "%" in gauge["short_label"]
        assert "56" in gauge["label"] and "tok" in gauge["label"]
    finally:
        workspace.close()
        workspace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)



def test_kira_cloud_chat_cost_is_shown_in_euro_and_other_providers_keep_their_currency(qapp, tmp_path):
    from kira.ui.metrics import present_context_gauge, present_telemetry

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    workspace = Workspace(paths)
    try:
        workspace._backend = "kira_cloud"
        workspace._model = "glm-5.4"
        workspace._session = {"id": "sess-1", "backend": "kira_cloud", "model": "glm-5.4"}
        workspace._runs["run-1"] = {"id": "run-1", "session_id": "sess-1", "state": "running"}
        for seq, (eur, usd) in enumerate(((0.0121, 0.013), (0.0063, 0.0069)), 1):
            workspace._apply_event({"run_id": "run-1", "seq": seq, "type": "usage", "payload": {
                "source": "kira_cloud", "round": seq - 1, "input_tokens": 9_000, "output_tokens": 100,
                "charged_usd": usd, "charged_eur": eur}})
        usage = workspace.usageData
        assert usage["thread_total"]["chargedEur"] == pytest.approx(0.0184)
        gauge = present_context_gauge(usage, backend="kira_cloud", model="glm-5.4", catalog_window=1_000_000)
        # The chat's cost in euro, written the Italian way; no dollar figure next to the balance.
        assert gauge["cost_badge"] == "0,02 €"
        assert "$" not in gauge["tooltip"] and "0,02 €" in gauge["tooltip"]
        rows = {row["label"]: row["value"] for row in present_telemetry(usage, backend="kira_cloud")["cost_card"]["rows"]}
        assert rows["Totale cumulativo sessione"] == "0,02 €"
        # Less than a cent is not rounded down to nothing.
        tiny = present_context_gauge({"source": "kira_cloud", "input_tokens": 10, "output_tokens": 1,
                                      "charged_eur": 0.0004}, backend="kira_cloud", model="glm-5.4")
        assert tiny["cost_badge"] == "< 0,01 €"
        # Providers without a euro charge keep their own currency.
        other = present_context_gauge({"source": "codex", "input_tokens": 10_000, "output_tokens": 100},
                                      backend="codex", model="gpt-5.5")
        assert other["cost_badge"].startswith("$")
    finally:
        workspace.close()
        workspace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)



@pytest.mark.parametrize(("backend", "model", "rates"), [
    # (input, cached input, output) per 1M tokens, list prices checked 2026-12-04.
    ("claude_code", "claude-opus-5-5", (4.00, 0.20, 20.00)),
    ("google_cloud", "claude-opus-4-6", (5.00, 0.50, 25.00)),
    ("claude_code", "claude-opus-4-1", (15.00, 1.50, 75.00)),
    ("claude_code", "claude-sonnet-5-5", (2.00, 0.10, 10.00)),
    ("openrouter", "anthropic/claude-sonnet-4.6", (3.00, 0.30, 15.00)),
    ("claude_code", "claude-haiku-4-5", (1.00, 0.10, 5.00)),
    ("deepseek_account", "deepseek-v4-pro", (1.32, 0.044, 3.96)),
    ("deepseek_account", "deepseek-flash", (0.30, 0.006, 1.20)),
    ("google_cloud", "gemini-4-carbon", (4.00, 0.20, 20.00)),
    ("google_cloud", "gemini-4-hydrogen", (1.50, 0.075, 7.50)),
    ("google_cloud", "gemini-3.5-flash-lite", (0.30, 0.03, 2.50)),
    ("codex", "gpt-5.5", (5.00, 0.50, 30.00)),
    ("codex", "gpt-5.4-mini", (0.75, 0.075, 4.50)),
    ("codex", "gpt-5", (1.25, 0.125, 10.00)),
])
def test_fallback_list_prices(backend, model, rates):
    pricing = resolve_model_pricing(backend, model)
    assert (pricing.input_per_m, pricing.cached_input_per_m, pricing.output_per_m) == pytest.approx(rates)
