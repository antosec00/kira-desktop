"""Desktop credential controls and capability-aware routing, using synthetic IPC only."""

import pytest
from PySide6.QtCore import QMetaObject

from test_ui_provider_switches import ALL_OFF, find, window as window, workspace as workspace

pytestmark = pytest.mark.fresh_profile
API = "openai_api"
MODEL = "gpt-6.3-astra"


def answer(calls, method, result, **match):
    for i, (name, params, done) in enumerate(calls):
        if method == name and all(params.get(k) == v for k, v in match.items()):
            calls.pop(i)
            done(result)
            return
    pytest.fail(f"{method} was not requested")


def catalog():
    return {"available": True, "models": [
        {"id": MODEL, "name": "GPT-6.3 Astra", "supported_reasoning_efforts": ["low", "medium", "high", "xhigh", "max"],
         "capabilities": {"tools": True, "images": True}},
        {"id": "test-text", "name": "Test", "capabilities": {"tools": False, "images": False}}]}


def enable(view):
    view._connected_value = True
    view._receive_settings({"settings": {**ALL_OFF, "openai_api_enabled": True, "provider_setup": "chosen"}})


def test_api_is_separate_from_chatgpt_and_keys_do_not_survive_the_form(window, qtbot):
    view, calls, root = window
    view._connected_value = True
    view._receive_settings({"settings": {**ALL_OFF, "provider_setup": "chosen"}})
    root.setProperty("page", 1)
    qtbot.waitUntil(lambda: find(root, "openaiApiBackendButton").isVisible())
    assert QMetaObject.invokeMethod(find(root, "openaiApiBackendButton"), "clicked")
    assert not find(root, "openaiApiPane").isVisible()
    assert not any(params.get("backend") == API for _, params, _ in calls)
    assert QMetaObject.invokeMethod(find(root, "providerEnableToggleButton"), "clicked")
    answer(calls, "settings.update", {"settings": {**ALL_OFF, "openai_api_enabled": True}}, openai_api_enabled=True)
    qtbot.waitUntil(lambda: find(root, "openaiApiPane").isVisible())
    answer(calls, "backend.account", {"source": "none", "configured": False}, action="status", backend=API)
    field = find(root, "openaiApiKey")
    assert not find(root, "openaiApiSave").isEnabled()
    field.setProperty("text", "synthetic-entry")
    assert field.property("displayText") != field.property("text")
    assert QMetaObject.invokeMethod(find(root, "openaiApiSave"), "clicked")
    assert field.property("text") == ""
    rate = find(root, "openaiApiExchange")
    rate.setProperty("text", "0,95")
    assert QMetaObject.invokeMethod(rate, "editingFinished")
    assert view.uiPreferences["openai_api_eur_per_usd"] == 0.95
    rate.setProperty("text", "")
    assert QMetaObject.invokeMethod(rate, "editingFinished")
    assert view.uiPreferences["openai_api_eur_per_usd"] == 0
    answer(calls, "backend.account", {"source": "saved", "configured": True},
           action="configure", backend=API, api_key="synthetic-entry")
    assert view.openaiApiAccount.saved and view.backend == API
    assert not view.planQuotaLimited and view.backendLabel == "OpenAI API"
    assert QMetaObject.invokeMethod(find(root, "openaiApiCheck"), "clicked")
    answer(calls, "backend.account", {"source": "saved", "configured": True, "checked": True, "model_count": 7},
           action="check", backend=API)
    assert "7" in find(root, "openaiApiStatus").property("text")
    assert QMetaObject.invokeMethod(find(root, "openaiApiRemove"), "clicked")
    answer(calls, "backend.account", {"source": "environment", "configured": True}, action="logout", backend=API)
    assert "OPENAI_API_KEY" in view.openaiApiAccount.statusText and not view.openaiApiAccount.saved
    assert not any(params.get("backend") == "openai_chatgpt" for _, params, _ in calls)


def test_replacing_a_key_or_disabling_the_provider_discards_stale_results(workspace):
    view, calls = workspace
    enable(view)
    view.discover(API)
    view.openaiApiAccount.saveKey("synthetic-entry")
    answer(calls, "backend.account", {"source": "saved", "configured": True}, action="configure")
    answer(calls, "backend.discover", catalog(), backend=API)
    assert not view.models
    answer(calls, "backend.discover", catalog(), backend=API)
    assert view.models[0]["id"] == MODEL
    view.openaiApiAccount.check()
    view._receive_settings({"settings": dict(ALL_OFF)})
    answer(calls, "backend.account", {"source": "saved", "configured": True, "checked": True, "model_count": 42},
           action="check")
    assert not view.openaiApiAccount.configured and not view.provider_catalog(API)
    assert not view.openaiApiAccount.busy and "42" not in view.openaiApiAccount.statusText


def test_catalog_controls_vision_tools_effort_team_and_search(workspace):
    view, calls = workspace
    enable(view)
    view.discover(API)
    answer(calls, "backend.discover", catalog(), backend=API)
    view.setModel(MODEL)
    assert view.efforts == ["low", "medium", "high", "xhigh", "max"]
    view.setEffort("max")
    assert view.imageInputsEnabled and view.canUseTools and view.toolsEnabled
    assert view.web.settings["web_search"] == "disabled"
    assert {"id": API, "name": "OpenAI API"} in view.teams.providerChoices
    view.teams.prepareDraft()
    assert view.teams.draft["backend"] == API and view.teams.draft["model"] == MODEL
    assert view.teams.draft["reasoning_effort"] == "max"
    view.setModel("test-text")
    assert not view.imageInputsEnabled and not view.canUseTools and not view.efforts


def test_credential_error_does_not_echo_provider_payload(workspace, monkeypatch):
    view, _ = workspace
    enable(view)

    def rejected(method, params, done, failed):
        failed({"message": "problem with synthetic-entry"})
        return True

    monkeypatch.setattr(view.client, "request", rejected)
    view.openaiApiAccount.saveKey("synthetic-entry")
    assert view.openaiApiAccount.failed and not view.openaiApiAccount.busy
    assert "synthetic-entry" not in view.openaiApiAccount.statusText


def test_manual_exchange_rate_displays_only_estimates(qapp):
    from kira.ui.metrics import present_context_gauge, present_telemetry
    from kira.ui.preferences import valid_preference

    assert not valid_preference("openai_api_eur_per_usd", True)
    assert not valid_preference("openai_api_eur_per_usd", float("nan"))
    assert not valid_preference("openai_api_eur_per_usd", -2)
    assert valid_preference("openai_api_eur_per_usd", 0.9)
    usage = {"source": API, "model": MODEL, "input_tokens": 125_000, "output_tokens": 100}
    assert "$" in present_context_gauge(usage)["cost_badge"]
    gauge = present_context_gauge(usage, eur_per_usd=0.9)
    assert gauge["cost_badge"].startswith("≈ ") and "€" in gauge["cost_badge"]
    assert "$" in gauge["tooltip"] and "€" in gauge["tooltip"]
    report = present_telemetry(usage, cost_budget_usd=42, eur_per_usd=0.9)
    assert "€" in report["cost_card"]["rows"][1]["value"]
    assert "$" in report["budget_card"]["rows"][-1]["value"]
    unknown = {**usage, "model": "unlisted-unknown"}
    assert not present_context_gauge(unknown, eur_per_usd=0.9)["cost_badge"]
    assert "$" not in str(present_telemetry(unknown)["cost_card"]["rows"])


def test_api_switch_does_not_inherit_the_subscription_account(workspace):
    view, calls = workspace
    enable(view)
    view._project = {"id": "project"}
    view._adopt_session({"id": "chat", "project_id": "project", "title": "Original",
                         "backend": "openai_chatgpt", "model": "old", "provider_generation": 0,
                         "settings": {"openai_account_id": "connected", "tools": True}})
    view.setBackend(API)
    answer(calls, "session.providers", {"providers": []})
    assert calls[-1][:2] == ("backend.discover", {"backend": API})
    calls[-1][2](catalog())
    switch = view.providerSwitch
    switch.setModel(MODEL)
    switch.setEffort("max")
    assert switch.canApply
    switch.apply()
    params = next(params for method, params, done in calls if method == "session.switch")
    assert params["model"] == MODEL and params["reasoning_effort"] == "max"
    assert "account_id" not in params


def test_status_refresh_does_not_save_unsubmitted_text_or_echo_errors(window, qtbot):
    view, calls, root = window
    enable(view)
    root.setProperty("page", 1)
    qtbot.waitUntil(lambda: find(root, "openaiApiKey").isVisible())
    field = find(root, "openaiApiKey")
    field.setProperty("text", "synthetic-entry")
    view.openaiApiAccount.refresh()
    answer(calls, "backend.account", {"account": {"source": "none"}}, action="status")
    view.discover(API)
    answer(calls, "backend.discover", {"available": False, "error_code": "OPENAI_API_ERROR",
                                       "error": "synthetic-entry", "error_details": {"value": "synthetic-entry"}},
           backend=API)
    assert "synthetic-entry" not in repr(view.provider_catalog())
    assert "synthetic-entry" not in view.openaiApiAccount.statusText
    assert not any(params.get("action") == "configure" or "api_key" in params for _, params, _ in calls)
    root.setProperty("page", 0)
    qtbot.waitUntil(lambda: field.property("text") == "")


def test_missing_price_explains_automatic_pauses_and_never_appears_free(workspace):
    from kira.ui.metrics import price_unavailable

    view, _ = workspace
    enable(view)
    for reason in ("waiting_reason", "pause_reason"):
        view.workbench._goal = {"autonomous": {"status": "paused", reason: "price_unavailable"}}
        assert view.workbench.goalStopReason == price_unavailable()
    view.workbench._set_triggers({"triggers": [{"enabled": False, "status": "paused",
                                                "pause_reason": "price_unavailable"}]})
    assert view.workbench.triggerSummaryBadge
    assert view.workbench.triggers[0]["pauseLabel"] == price_unavailable()
    view.teams._team = {"id": "test", "backend": API, "model": "unlisted-unknown",
                        "pause_reason": "price_unavailable", "state": "paused"}
    assert view.teams.outcomeText == price_unavailable()
    assert "$" not in view.teams.telemetry["total_cost_label"]


def test_unpriced_round_is_not_repriced_after_model_change(qapp):
    from kira.ui.metrics import present_context_gauge, present_telemetry
    from kira.ui.session_usage import SessionUsage

    ledger = SessionUsage()
    usage = {"source": API, "input_tokens": 10_000, "output_tokens": 1_000}
    ledger.record(("run", 0), usage, API, "unpriced-test")
    ledger.record(("run", 1), usage, API, MODEL)
    ledger.publish(usage)
    assert "budgetUsd" not in usage["thread_total"]
    assert usage["thread_total"]["totalTokens"] == 22_000
    assert not present_context_gauge(usage, backend=API, model=MODEL)["cost_badge"]
    cumulative = present_telemetry(usage, backend=API, model=MODEL)["cost_card"]["rows"][-1]
    assert "$" not in cumulative["value"]
    ledger.record(("run", 0), usage, API, MODEL)
    ledger.publish(usage)
    assert usage["thread_total"]["budgetUsd"] > 0
    assert "priceUnavailable" not in usage["thread_total"]
