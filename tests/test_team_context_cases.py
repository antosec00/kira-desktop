"""Delayed replies must settle only the team and attempt they belong to."""

from PySide6.QtQuick import QQuickItem

from test_ui_teams import select, snapshot, team_ui as team_ui, team_workspace as team_workspace


def test_addressed_draft_waits_for_matching_roster(team_ui, qtbot):
    _, teams, replies, window = team_ui
    select(teams, replies)
    window.findChild(QQuickItem, "teamTabs").setProperty("currentIndex", 1)
    teams.setMessageDraft("Only the reviewer should see this")
    teams.setRecipientDraft("agent_1")
    replies.snapshots["team-b"] = snapshot("team-b")
    teams.selectTeam("team-b")
    replies.delayed.add("team.snapshot")
    teams.selectTeam("team-a")
    qtbot.wait(40)
    send = window.findChild(QQuickItem, "sendTeamMessageButton")
    recipient = window.findChild(QQuickItem, "teamMessageRecipient")
    assert not send.isEnabled(), (recipient.property("currentValue"), teams.recipientDraft)
    teams.sendMessage("all")
    assert not replies.calls("team.send_message")
    replies.pending.pop()[2]({"team": snapshot()})
    qtbot.wait(40)
    assert send.isEnabled()
    assert recipient.property("currentValue") == "agent_1"
    send.clicked.emit()
    assert replies.calls("team.send_message")[-1]["recipient_id"] == "agent_1"


def test_confirmed_message_does_not_reappear_after_project_change(team_workspace):
    workspace, teams, replies = team_workspace
    select(teams, replies)
    teams.setMessageDraft("Delivered once")
    teams.sendMessage("all")
    pending = replies.pending.pop()
    workspace._project = {"id": "project-b"}
    workspace.changed.emit()
    pending[2]({"message": {"id": "m"}})
    workspace._project = {"id": "project-a"}
    workspace.changed.emit()
    assert teams.selectedId == "team-a"
    assert not teams.messageDraft


def test_old_message_reply_cannot_clear_a_different_send_after_reconnect(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies)
    teams.setMessageDraft("First")
    teams.sendMessage("all")
    original = replies.pending.pop()
    teams._disconnected()
    teams._ready()
    retry = replies.pending.pop()
    assert retry[1] == original[1]
    retry[2]({"message": {"id": "m1"}})
    teams.setMessageDraft("Second")
    teams.sendMessage("all")
    latest = replies.pending.pop()
    original[3]({"code": "INVALID_ARGUMENT", "message": "Stale error"})
    assert teams.messagePending and not teams.error
    latest[2]({"message": {"id": "m2"}})
    assert not teams.messagePending and not teams.messageDraft


def test_stale_list_cannot_block_resume_after_newer_snapshot(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies, snapshot(seq=1))
    replies.delayed.add("team.list")
    teams.refreshTeams()
    pending = replies.pending.pop()
    replies.snapshots["team-a"] = snapshot(seq=2, state="paused")
    teams.refresh()
    assert teams.canResume
    pending[2]({"teams": [snapshot(seq=1)]})
    assert teams.canResume and teams.teams[0]["state"] == "paused"


def test_wrong_project_resume_response_cannot_take_over_selection(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies, snapshot(state="paused"))
    teams.resumeTeam()
    replies.pending.pop()[2]({"team": snapshot("other", project_id="foreign")})
    assert teams.selectedId == "team-a"
    assert teams.team["project_id"] == "project-a"
    assert teams.continuationOutcomeUncertain


def test_receipt_keeps_identical_text_now_addressed_to_another_member(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies)
    teams.setMessageDraft("Check this")
    teams.setRecipientDraft("agent_1")
    teams.sendMessage("agent_1")
    teams.setRecipientDraft("coordinator")
    replies.pending.pop()[2]({"message": {"id": "m"}})
    assert teams.messageDraft == "Check this" and teams.recipientDraft == "coordinator"


def test_old_list_and_error_do_not_replace_new_selection(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies)
    teams.setMessageDraft("First team message")
    teams.sendMessage("all")
    previous = replies.pending.pop()
    replies.snapshots["team-b"] = snapshot("team-b", state="paused")
    teams.selectTeam("team-b")
    previous[3]({"code": "INVALID_ARGUMENT", "message": "Error for team A"})
    assert not teams.error
    replies.delayed.add("team.list")
    teams.refreshTeams()
    old = replies.pending.pop()
    teams.refreshTeams()
    replies.pending.pop()[2]({"teams": [snapshot("team-b", state="paused")]})
    old[2]({"teams": [snapshot()]})
    assert teams.canResume and teams.teams[0]["id"] == "team-b"
