"""Cross-check the real goal workbench with service policies and synthetic clients."""

import json

import pytest
from PySide6.QtCore import QObject
from kira.domain.providers import PROVIDERS, PROVIDER_SWITCHES
from kira.service.tool_policy import kira_tools_enabled
from test_knowledge import knowledge as knowledge, run
from test_ui_autonomous_goals import goal_result
from test_ui_workbench import evaluate, request, ui as ui, view as view


@pytest.mark.parametrize("tools", [True, False])
@pytest.mark.parametrize("backend", PROVIDERS)
def test_goal_controls_follow_effective_chat_tools(view, backend, tools):
    w, calls = view
    w._settings.update({flag: True for flag in PROVIDER_SWITCHES.values()})
    w._session.update(backend=backend, settings={"tools": tools})
    w._adopt_session(w._session)
    w.changed.emit()
    calls.clear()
    enabled = tools or backend in {"deepseek_account", "deepseek_web", "google_cloud",
                                   "openrouter", "kira_cloud", "claude_api"}
    assert w.toolsEnabled == kira_tools_enabled(w._session) == enabled
    available = backend != "deepseek_web" and enabled
    assert bool(w.workbench.goalUnavailableReason) != available
    w.workbench.startAutonomousGoal("Check the source")
    assert any(c[0] == "goal.start" for c in calls) == available


def test_unavailable_goal_leaves_draft_and_pause_intact(view):
    w, calls = view
    w._backend = "deepseek_web"
    w._session["backend"] = w._backend
    w.changed.emit()
    w.setDraftText("/goal Review")
    w.workbench.submit(w.draftText)
    assert w.draftText == "/goal Review" and w.workbench.error
    w.workbench.resumeGoal()
    assert not any(c[0] in {"run.start", "goal.start", "goal.resume"} for c in calls)
    w.workbench.pauseGoal()
    assert request(calls, "goal.pause")
    w._session = {}
    w.changed.emit()
    w.workbench.startAutonomousGoal("Review")
    assert not any(c[0] == "session.create" for c in calls)


def test_limit_is_part_of_start_and_budget_message_is_localized(ui, qtbot):
    workspace, calls, engine, window = ui
    panel = window.findChild(QObject, "workbenchDialog")
    evaluate(panel, 'openSection("goal")')
    request(calls, "goal.get")[2]({"goal": {"objective": "Check the source"}})
    qtbot.waitUntil(lambda: panel.property("opened"))
    selector = window.findChild(QObject, "goalCycleLimit")
    start = window.findChild(QObject, "startAutonomousGoalButton")
    resume = window.findChild(QObject, "resumeAutonomousGoalButton")
    assert selector.isVisible() and start.isEnabled()
    selector.setProperty("currentIndex", 2)
    evaluate(start, "clicked()")
    command = request(calls, "goal.start")
    assert command[1]["max_cycles"] == 3
    command[2](goal_result("paused", max_cycles=3))
    assert start.isVisible() and not resume.isVisible()
    assert selector.property("currentText") == "3"
    workspace.workbench._set_goal(goal_result("paused", id="external", max_cycles=2, cycle_count=2))
    assert selector.property("currentText") == "2"
    selector.setProperty("currentIndex", 1)
    workspace.workbench._set_goal(goal_result("paused", id="external", max_cycles=2, cycle_count=2))
    assert selector.property("currentText") == "1"
    workspace.workbench._set_goal(goal_result("paused", pause_reason="budget_exceeded"))
    assert not start.isVisible() and resume.isVisible()
    assert "Uso e risorse" in workspace.workbench.goalStopReason
    engine.rootContext().contextProperty("localization").setLanguage("en")
    assert "Usage and resources" in workspace.workbench.goalStopReason


@pytest.mark.parametrize("backend,tools,browser", [
    ("ollama", False, True), ("ollama", False, False), ("openai_chatgpt", False, True),
    ("deepseek_web", True, True), ("kira_cloud", True, False),
])
def test_browser_exception_does_not_grant_project_tools(knowledge, backend, tools, browser):
    data, store, _ = knowledge
    store.db.execute("UPDATE sessions SET backend=?,settings=? WHERE id='chat'",
                     (backend, json.dumps({"tools": tools, "browser_enabled": browser})))
    current = run(store)
    if backend == "ollama" and browser:
        data.register(current["id"], {"browser.navigate"})
    caps = {c["id"]: c for c in data.snapshot("project", "chat")["capabilities"]}
    assert caps["browser"]["allowed"] == (browser and (tools or backend == "ollama"))
    if backend == "ollama" and browser:
        assert caps["browser"]["status"] == "registered"
        assert not caps["project_tools"]["permitted_actions"]
    if backend == "deepseek_web":
        assert not caps["computer"]["allowed"] and caps["computer"]["status"] == "disabled"


def test_disabled_provider_can_still_pause_but_cannot_resume(view):
    w, calls = view
    w._settings.update({flag: False for flag in PROVIDER_SWITCHES.values()})
    w.changed.emit()
    assert "Modelli" in w.workbench.goalUnavailableReason
    w.workbench.resumeGoal()
    assert not any(c[0] == "goal.resume" for c in calls)
    w.workbench.pauseGoal()
    assert request(calls, "goal.pause")[1]["session_id"] == "chat"


def test_disabled_local_tools_prevent_even_new_chat_creation(view):
    w, calls = view
    w._session = {}
    w._backend, w._tools = "ollama", False
    w.changed.emit()
    w.workbench.startAutonomousGoal("Check", 3)
    assert w.workbench.error and not any(c[0] == "session.create" for c in calls)
