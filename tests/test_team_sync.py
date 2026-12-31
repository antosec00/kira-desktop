"""Team reconnect and burst handling without a running provider or shared profile."""
import asyncio
import json

import pytest
from PySide6.QtCore import QByteArray

from kira.service.server import Client
from kira.ui.ipc import LocalClient
from test_ui_teams import (
    select, snapshot, team_event, team_ui as team_ui, team_workspace as team_workspace, visual_item,
)


def test_transient_disconnect_clears_only_after_snapshot_and_replay(team_workspace):
    workspace, teams, replies = team_workspace
    select(teams, replies)
    teams.setMessageDraft("unsent draft")
    replies.delayed.add("team.snapshot")
    teams.refresh()
    old = replies.pending.pop()
    workspace._connected_value = False
    old[3]({"code": "DISCONNECTED", "message": "Connessione interrotta."})
    teams._disconnected()
    assert not teams.error and "Riconnessione" in teams.syncNotice
    workspace._connected_value = True
    replies.delayed.add("team.subscribe")
    teams._ready()
    assert "Recupero" in teams.syncNotice
    old[2]({"team": snapshot(seq=99)})
    assert teams.team.get("last_seq") == 0
    replies.pending.pop()[2]({"team": snapshot(seq=1)})
    assert "Recupero" in teams.syncNotice
    replies.pending.pop()[2]({"events": [team_event(1)], "has_more": False})
    assert not teams.syncNotice and not teams.error
    assert teams.messageDraft == "unsent draft" and teams.lastActivity
    assert teams._cursors["team-a"] == 1
    assert not replies.calls("team.start") and not replies.calls("team.resume")


def test_read_failures_have_separate_lifetimes_and_do_not_erase_command_errors(team_workspace):
    _, teams, replies = team_workspace
    select(teams, replies)
    replies.delayed.add("team.list")
    teams.refreshTeams()
    replies.pending.pop()[3]({"code": "UNAVAILABLE", "message": "List unavailable"})
    assert teams.error
    teams.refresh()
    assert teams.error
    replies.delayed.clear()
    teams.refreshTeams()
    assert not teams.error
    teams._problem("Action refused")
    teams._disconnected()
    teams._ready()
    assert teams.error == "Action refused" and not teams.syncNotice


def test_replay_does_not_refetch_a_team_for_each_fragment(team_workspace, qtbot):
    _, teams, replies = team_workspace
    select(teams, replies)
    assert len(replies.calls("team.snapshot")) == len(replies.calls("team.subscribe")) == 1
    for seq in range(1, 2001):
        teams._event(team_event(seq, "member.activity", event_type="message.delta"))
    assert not teams._timer.isActive() and teams._cursors["team-a"] == 2000
    assert teams.lastActivity and not teams.activity.rows
    teams._event(team_event(2001, "step.state"))
    assert teams._timer.isActive()
    replies.snapshots["team-a"] = snapshot(seq=2001)
    qtbot.waitUntil(lambda: len(replies.calls("team.snapshot")) == 2)
    assert len(replies.calls("team.subscribe")) == 1
    assert teams.team["last_seq"] == 2001


def test_team_card_distinguishes_previous_work_from_a_queued_task(team_ui, qtbot):
    workspace, teams, replies, root = team_ui
    value = snapshot(round_index=2, steps=[
        {"id": "a", "member_id": "agent_1", "round_index": 1, "state": "completed"},
        {"id": "b", "member_id": "agent_1", "round_index": 2, "state": "queued"}])
    value["members"][1]["state"] = "completed"
    select(teams, replies, value)
    qtbot.waitUntil(lambda: visual_item(root.contentItem(), "teamNode_agent_1") is not None)
    card = visual_item(root.contentItem(), "teamNode_agent_1")
    assert card.property("countText") == "1/2"
    assert card.property("status") == "In coda" and card.property("displayState") == "queued"
    assert teams.team["members"][1]["state"] == "completed"
    workspace._connected_value = False
    teams._disconnected()
    notice = visual_item(root.contentItem(), "teamSyncNotice")
    assert notice.isVisible() and "Riconnessione" in notice.property("text")
    assert "Ultimo stato noto" in visual_item(root.contentItem(), "teamStateText").property("text")
    workspace._connected_value = True
    teams._ready()
    assert not notice.isVisible()


class Writer:
    def __init__(self):
        self.packets = []
        self.closed = False

    def write(self, packet):
        self.packets.append(packet)

    async def drain(self):
        await asyncio.sleep(0)

    def close(self):
        self.closed = True


async def test_large_team_stream_preserves_all_frames_and_rpc_order():
    writer = Writer()
    client = Client(writer)
    sent = []
    for seq in range(1, 2001):
        if seq == 500:
            sent.append({"version": 1, "id": "reply", "result": {}})
            client.send(sent[-1])
        kind = "team.approval" if seq == 1200 else "member.activity"
        sent.append({"version": 1, "team_event": team_event(seq, kind, event_type="message.delta")})
        client.send(sent[-1])
    assert not client.closed and client.queue.qsize() < 50
    pump = asyncio.create_task(client.pump())
    try:
        async with asyncio.timeout(3):
            while not client.queue.empty():
                await asyncio.sleep(0)
        client.send({"version": 1, "team_event": team_event(2001, "member.activity", event_type="message.delta")})
        async with asyncio.timeout(3):
            while not client.queue.empty():
                await asyncio.sleep(0)
        decoded = [json.loads(line) for packet in writer.packets for line in packet.splitlines()]
        assert decoded[:-1] == sent and decoded[-1]["team_event"]["seq"] == 2001
        assert all(len(packet) <= 16 * 1024 for packet in writer.packets)
    finally:
        pump.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pump


def test_partial_frames_and_reentrant_disconnect_do_not_leak_into_next_connection(qapp, monkeypatch):
    client = LocalClient("unused")
    events = []
    frames = [json.dumps({"version": 1, "team_event": team_event(n, content="Caffè")},
                         ensure_ascii=False).encode() + b"\n" for n in range(1, 4)]
    split = frames[0].index("è".encode()) + 1
    parts = iter([frames[0][:split], frames[0][split:] + frames[1] + frames[2]])
    monkeypatch.setattr(client.socket, "readAll", lambda: QByteArray(next(parts)))
    def observe(event):
        events.append(event["seq"])
        if len(events) == 2:
            client._connection += 1
    client.teamEvent.connect(observe)
    client._read_frames()
    assert not events
    client._read_frames()
    assert events == [1, 2]
    client.close()


def test_evidence_disconnect_resumes_at_acknowledged_cursor_once(team_workspace):
    workspace, teams, replies = team_workspace
    value = snapshot()
    value["members"][1]["run_id"] = "run-1"
    select(teams, replies, value)
    replies.delayed.add("run.events")
    teams.openRunEvidence("run-1")
    replies.pending.pop()[2]({"events": [{"seq": 1, "run_id": "run-1", "type": "message.delta",
                                         "payload": {"content": "first"}}], "has_more": True})
    teams.loadRunEvidence()
    old = replies.pending.pop()
    workspace._connected_value = False
    old[3]({"code": "DISCONNECTED", "message": "Disconnected"})
    teams._disconnected()
    workspace._connected_value = True
    teams._ready()
    assert [r["after_seq"] for r in replies.calls("run.events")] == [0, 1, 1]
    replies.pending.pop()[2]({"events": [], "has_more": False})
    assert not teams.evidenceError and not teams.evidenceLoading
    teams._disconnected()
    teams._ready()
    assert len(replies.calls("run.events")) == 3


def test_new_assignment_keeps_last_result_separate(team_workspace):
    _, teams, replies = team_workspace
    value = snapshot(phase="assignments", steps=[
        {"id": "next", "title": "Current task", "member_id": "agent_1", "round_index": 2, "state": "running"}])
    value["members"][0]["state"] = "completed"
    value["members"][1]["last_output"] = "Previous report"
    select(teams, replies, value)
    leader, agent = teams.members
    assert leader["state_label"] == "In attesa"
    assert agent["active_step"] == "Current task" and agent["output_preview"] == "Previous report"


def test_invalid_stream_reference_closes_only_its_client():
    client = Client(Writer())
    client.send({"version": 1, "team_event": team_event(1, "member.activity", event_type="message.delta",
                                                        impossible=float("nan"))})
    assert client.closed and client.writer.closed


def test_five_cards_fit_one_large_row(team_ui, qtbot):
    _, teams, replies, root = team_ui
    root.resize(1510, 930)
    members = snapshot()["members"]
    members += [{**members[1], "id": f"agent_{i}"} for i in range(2, 5)]
    select(teams, replies, snapshot(members=members))
    first = visual_item(root.contentItem(), "teamNode_coordinator")
    last = visual_item(root.contentItem(), "teamNode_agent_4")
    qtbot.waitUntil(lambda: last.width() > 100 and last.y() == first.y() and last.x() > first.x())


def test_real_local_connection_drops_during_snapshot_then_recovers(team_workspace, qtbot, tmp_path, monkeypatch):
    from PySide6.QtNetwork import QHostAddress, QTcpServer
    from kira import __version__
    from kira.domain import ipc

    _, teams, _ = team_workspace
    monkeypatch.setattr(ipc, "tcp_transport", lambda: True)
    server = QTcpServer()
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    endpoint = tmp_path / "test-endpoint"
    token = ipc.new_token()
    ipc.write_endpoint(endpoint, server.serverPort(), token)
    client = LocalClient(str(endpoint))
    client._retry.setInterval(250)
    teams.client = client
    client.ready.connect(teams._ready)
    client.disconnected.connect(teams._disconnected)
    client.teamEvent.connect(teams._event)
    peers, offsets, notices = [], [], []
    teams.changed.connect(lambda: notices.append(teams.syncNotice))

    def accept():
        peer = server.nextPendingConnection()
        peers.append(peer)
        number = len(peers)
        authenticated = False

        def respond():
            nonlocal authenticated
            while peer.canReadLine():
                request = json.loads(bytes(peer.readLine()))
                method = request["method"]
                result = {}
                if not authenticated:
                    assert method == ipc.AUTH_METHOD and request["params"]["token"] == token
                    authenticated = True
                elif method == "hello":
                    result = {"version": 1, "app_version": __version__}
                elif method == "team.list":
                    result = {"teams": [snapshot()]}
                elif method == "team.snapshot":
                    if number == 1 and offsets:
                        peer.abort()
                        return
                    result = {"team": snapshot(seq=number)}
                elif method == "team.subscribe":
                    offsets.append(request["params"]["after_seq"])
                    result = {"events": [team_event(number, content="Caffè")], "has_more": False}
                packet = json.dumps({"version": 1, "id": request["id"], "result": result},
                                    ensure_ascii=False).encode() + b"\n"
                peer.write(packet)

        peer.readyRead.connect(respond)

    server.newConnection.connect(accept)
    try:
        client.connect_service()
        qtbot.waitUntil(lambda: teams._cursors.get("team-a") == 1)
        teams.refresh()
        qtbot.waitUntil(lambda: teams._cursors.get("team-a") == 2 and not teams.syncNotice)
        assert any("Riconnessione" in value for value in notices)
        assert any("Recupero" in value for value in notices)
        assert not teams.error and offsets == [0, 1] and teams.activity.rowCount() == 2
    finally:
        client.close()
        client.deleteLater()
        server.close()
