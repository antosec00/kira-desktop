"""Native team map with synthetic team snapshots and no provider calls."""

from PySide6.QtCore import Qt
from PySide6.QtQml import QQmlEngine
from PySide6.QtTest import QTest

import test_ui_teams as team_tests

team_workspace = team_tests.team_workspace
team_ui = team_tests.team_ui


def test_team_links_selection_and_addressed_draft(team_ui, qtbot):
    _, teams, replies, window = team_ui
    window.resize(1380, 900)

    def item(name):
        return team_tests.visual_item(window.contentItem(), name)

    graph = item("teamMap")
    assert not graph.isVisible()
    steps = [
        {"id": "plan", "title": "Plan", "member_id": "coordinator", "round_index": 1,
         "state": "completed"},
        {"id": "edit", "title": "Edit", "member_id": "agent_1", "round_index": 1,
         "state": "running", "depends_on": ["plan"]},
        {"id": "other", "title": "Other", "member_id": "coordinator", "round_index": 2,
         "state": "queued", "depends_on": ["edit"]},
    ]
    value = team_tests.select(teams, replies, team_tests.snapshot(steps=steps))
    qtbot.waitUntil(lambda: graph.isVisible() and graph.height() > 0)
    assert team_tests.evaluate(graph, "links.length") == 1
    edge = item("teamLink_coordinator_agent_1")
    assert edge.isVisible()
    edge.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert graph.property("selected") == "agent_1"
    assert item("teamTaskRow_edit").isVisible() and not item("teamTaskRow_plan").isVisible()
    assert item("teamAgentRow_agent_1").isVisible()
    assert not item("teamAgentRow_coordinator").isVisible()
    assert item("teamNode_agent_1").property("countText") == "0/1"
    steps[1]["state"] = "completed"
    teams._apply_snapshot({**value, "last_seq": 1})
    assert graph.property("selected") == "agent_1"
    assert item("teamNode_agent_1").property("countText") == "1/1"
    action = item("teamComposeForAgent")
    action.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert item("teamTabs").property("currentIndex") == 1
    assert teams.recipientDraft == "agent_1"
    assert not replies.calls("team.send_message")
    draft = item("teamMessageDraft")
    draft.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A)
    assert teams.messageDraft == "a"
    item("teamTabs").setProperty("currentIndex", 0)
    item("teamNode_coordinator").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert graph.property("selected") == "coordinator"
    assert not action.isEnabled()
    assert teams.recipientDraft == "agent_1"
    item("teamShowAll").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert item("teamTaskRow_edit").isVisible() and item("teamTaskRow_plan").isVisible()


def test_large_team_fits_small_window_and_respects_reduced_motion(team_ui, qtbot):
    _, teams, replies, window = team_ui
    window.resize(880, 620)
    appearance = QQmlEngine.contextForObject(window).contextProperty("appearance")
    appearance.setOption("ui_size", 18)
    appearance.setOption("motion", "on")
    members = team_tests.snapshot()["members"]
    members += [{**members[1], "id": f"agent_{i}", "name": "Long name " * 16}
                for i in range(2, 12)]
    team_tests.select(teams, replies, team_tests.snapshot(members=members))

    def item(name):
        return team_tests.visual_item(window.contentItem(), name)

    graph = item("teamMap")
    qtbot.waitUntil(lambda: graph.isVisible() and graph.height() > 0)
    last = item("teamNode_agent_11")
    qtbot.waitUntil(lambda: last.width() > 50 and last.y() > 0)
    bounds = last.mapRectToItem(graph, last.boundingRect())
    assert bounds.right() <= graph.width() + 1 and bounds.bottom() <= graph.height() + 1
    assert not item("teamStatus_agent_11").property("animating")
    last.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert graph.property("selected") == "agent_11"
    teams._apply_snapshot(team_tests.snapshot(seq=1))
    assert graph.property("selected") == ""
