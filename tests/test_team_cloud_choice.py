"""Team settings shown by Qt and submitted to the synthetic client must agree."""

import pytest
from PySide6.QtCore import QMetaObject, QObject

from kira.domain.providers import PROVIDERS, PROVIDER_SWITCHES, TEAM_BACKENDS
from test_ui_qml_fixes_main import click, evaluate, ui as ui, use_backend


def enable(workspace, *names):
    workspace._settings.update({flag: key in names for key, flag in PROVIDER_SWITCHES.items()})
    workspace.providersChanged.emit()


def open_team(window, qtbot):
    window.setProperty("page", 4)
    dialog = window.findChild(QObject, "teamEditor")
    assert QMetaObject.invokeMethod(dialog, "open")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    return window.findChild(QObject, "teamBackendInput"), window.findChild(QObject, "startTeamButton")


@pytest.mark.parametrize("extra", [(), ("codex",)])
def test_cloud_draft_is_visible_and_matches_team_start(ui, qtbot, extra):
    workspace, window, calls, _ = ui
    enable(workspace, "kira_cloud", *extra)
    use_backend(workspace, "kira_cloud", "eco")
    selector, start = open_team(window, qtbot)
    workspace.teams.setDraftText("goal", "Compare two synthetic revisions")
    assert selector.property("count") == 1 + len(extra)
    assert selector.property("displayText") == "Kira Cloud"
    assert selector.property("currentValue") == "kira_cloud"
    assert "Kira Cloud" in workspace.teams.providerText
    assert window.findChild(QObject, "teamModelInput").property("editText") == "eco"
    click(window, start)
    params, = [call[1] for call in calls if call[0] == "team.start"]
    assert (params["backend"], params["model"]) == ("kira_cloud", "eco")


def test_team_choice_tracks_switches_and_requires_explicit_model(ui, qtbot):
    workspace, window, calls, _ = ui
    enable(workspace, *PROVIDERS)
    use_backend(workspace, "kira_cloud", "eco")
    selector, start = open_team(window, qtbot)
    teams = workspace.teams
    teams.setDraftText("goal", "Review")
    assert [row["id"] for row in teams.providerChoices] == [b for b in PROVIDERS if b in TEAM_BACKENDS]
    assert selector.property("count") == len(TEAM_BACKENDS)
    enable(workspace, "claude_api")
    assert not start.isEnabled() and selector.property("count") == 0
    teams.startTeam()
    enable(workspace, "codex")
    assert not start.isEnabled() and selector.property("currentIndex") == -1
    teams.startTeam()
    evaluate(selector, "activated(0)")
    assert selector.property("currentValue") == "codex"
    assert not start.isEnabled() and not teams.draft["model"]
    teams.setDraftText("model", "  ")
    teams.startTeam()
    assert not start.isEnabled() and not any(call[0] == "team.start" for call in calls)
    teams.setDraftText("model", "explicit-model")
    assert start.isEnabled()
    click(window, start)
    params, = [call[1] for call in calls if call[0] == "team.start"]
    assert (params["backend"], params["model"]) == ("codex", "explicit-model")
