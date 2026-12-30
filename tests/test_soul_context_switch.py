"""Chat-scoped identity state and durable drafts, with synthetic IPC only."""

from kira.ui.soul_controller import SoulController
from test_ui_souls import editor as editor, selected, snapshot, soul


def test_new_chat_choice_tracks_renames_and_archive_across_projects(editor):
    workspace, controller, replies = selected(editor)
    workspace._session = {}
    workspace.changed.emit()
    controller.applyToChat()
    assert controller.newChatSoulId == "a"
    workspace._project["id"] = "other"
    workspace.changed.emit()
    assert not controller.newChatSoulId and not controller.notice
    controller.applyToChat()
    controller.edit("Changed", "Updated core", "manual")
    controller.save()
    renamed = soul(name="Changed", revision=2)
    replies.reply("soul.update", {"soul": renamed})
    assert controller.activeName == "Changed"
    replies.reply("soul.list", {"souls": [renamed]})
    replies.reply("soul.get", {"soul": renamed})
    controller.archive()
    replies.reply("soul.archive", {"soul": soul(revision=3, archived=True)})
    assert not controller.newChatSoulId and not controller.activeName
    workspace._project["id"] = "project"
    workspace.changed.emit()
    assert not controller.hasSelection
    assert not SoulController(workspace).newChatSoulId


def test_chat_change_drops_memory_pages_and_old_source_response(editor):
    workspace, controller, replies = selected(editor)
    controller.setView("memories")
    replies.reply("soul.proposals", {"proposals": [], "has_more": True, "next_offset": 20})
    replies.reply("soul.memories", {"memories": [{"source_id": "old"}], "has_more": True, "next_offset": 20})
    controller.readSource("old")
    old = replies.take("soul.source")
    workspace._session = {**workspace._session, "id": "next"}
    workspace.chatChanged.emit()
    old[2]({"source": {"id": "old", "content": "Old source"}})
    assert not controller.source["content"] and not controller.memories
    assert not controller.pages.get("memories") and not controller.pages.get("proposals")
    controller.more("memories")
    assert replies.methods()[-1] == "soul.source"


def test_late_create_acknowledgment_retires_saved_draft_without_changing_chat(editor):
    workspace, controller, replies = selected(editor)
    controller.newIdentity()
    controller.edit("New", "New core", "manual")
    controller.save()
    old = replies.take("soul.create")
    workspace._session = {**workspace._session, "id": "next"}
    workspace.chatChanged.emit()
    old[2]({"soul": soul("created", name="New", core="New core")})
    assert not controller.pending and not controller.dirty
    assert not controller.selected["id"] and not controller.activeName
    assert not SoulController(workspace).dirty
    controller.save()
    assert replies.methods().count("soul.create") == 1


def test_replayed_request_cannot_settle_a_later_mutation(editor):
    workspace, controller, replies = selected(editor)
    controller.applyToChat()
    original = replies.take("soul.bind")
    workspace._session = {**workspace._session, "id": "next"}
    workspace.chatChanged.emit()
    controller.retryPending()
    retry = replies.take("soul.bind")
    assert retry[1] == original[1]
    retry[2]({"snapshot": snapshot("a")})
    replies.reply("soul.list", {"souls": [soul()]})
    replies.reply("soul.snapshot", {"snapshot": snapshot(session_id="next")})
    replies.reply("soul.get", {"soul": soul()})
    controller.applyToChat()
    assert controller.pending
    original[2]({"snapshot": snapshot("a")})
    assert controller.pending and SoulController(workspace).pending
    assert not controller.activeName
