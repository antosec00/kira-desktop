"""Registry navigation and draft recovery using synthetic UI responses."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from kira.ui.app import create_engine
from kira.ui.research_controller import ResearchController
from test_ui_research import evaluate, listed, record, research as research
from test_ui_support import wait_opened
from test_ui_research_ipc import visual_item


def test_project_filters_reset_without_losing_chat_continuity(research):
    workspace, editor, calls = research
    editor.setView("proposals")
    calls[-1][2](listed())
    editor.search("private")
    stale = calls[-1][2]
    workspace._session["id"] = "new-chat"
    workspace.changed.emit()
    assert editor.report["query"] == "private"
    workspace._project["id"] = "other"
    workspace.changed.emit()
    editor.open()
    stale(listed(records=[record()]))
    assert editor.busy and not editor.report["records"]
    assert calls[-1][1] == {"view": "knowledge", "project_id": "other", "limit": 20}
    assert editor.report["query"] == ""


def test_removing_reference_preserves_unregistered_lines_across_restart(research):
    workspace, editor, calls = research
    editor.setField("title", "Review")
    editor.captureDependencies("a.txt\nb.txt")
    calls[-1][2]({"dependencies": [{"path": name, "sha256": "a" * 64} for name in ("a.txt", "b.txt")]})
    editor.setField("dependency_paths", " a.txt \nb.txt\nc.txt")
    editor.removeItem("dependencies", 0)
    assert editor.editor["dependency_paths"] == "b.txt\nc.txt"
    editor.save()
    assert len(calls) == 1 and editor.error
    assert editor.flushDrafts()
    restored = ResearchController(workspace)
    restored.captureDependencies(restored.editor["dependency_paths"])
    assert calls[-1][1]["paths"] == ["b.txt", "c.txt"]
    calls[-1][2]({"dependencies": [{"path": name, "sha256": "b" * 64} for name in ("b.txt", "c.txt")]})
    restored.removeItem("dependencies", 1)
    restored.removeItem("dependencies", 0)
    restored.save()
    assert calls[-1][0] == "research.save" and not calls[-1][1]["record"]["dependencies"]


def test_retry_retains_new_paths_and_does_not_duplicate_save(research):
    _, editor, calls = research
    editor.setField("title", "Report")
    editor.save()
    submit = calls[-1]
    submit[3]({"code": "DISCONNECTED"})
    editor.setField("dependency_paths", "new.txt")
    editor.retryPending()
    assert calls[-1][1] == submit[1]
    calls[-1][2]({"record": {**submit[1]["record"], "id": "saved", "revision": 1}})
    assert editor.drafts == [{"key": "saved", "title": "Report"}]
    assert editor.editor["dependency_paths"] == "new.txt"


@pytest.mark.parametrize("enabled", [True, False])
def test_pending_action_names_the_sharing_change(research, enabled):
    _, editor, calls = research
    editor.configure(enabled)
    calls[-1][3]({"code": "DISCONNECTED"})
    assert ("attivare" if enabled else "disattivare") in editor.retryLabel.split()


def test_draft_list_only_offers_unsaved_changes_in_current_project(research):
    workspace, editor, calls = research
    editor.setField("body", "No title yet")
    editor.editRecord("record-a")
    calls[-1][2]({"record": record()})
    assert [row["key"] for row in editor.drafts] == ["new"]
    editor.setField("body", "Revised")
    editor.flushDrafts()
    restored = ResearchController(workspace)
    assert {row["key"] for row in restored.drafts} == {"new", "record-a"}
    restored.resumeDraft("new")
    assert restored.editor["body"] == "No title yet"
    restored.resumeDraft("record-a")
    assert restored.editor["body"] == "Revised"
    workspace._project["id"] = "other"
    workspace.changed.emit()
    restored.resumeDraft("record-a")
    assert not restored.drafts and not restored.editor["body"]


def test_qml_untitled_draft_and_search_on_project_switch(research, qtbot, qtlog):
    workspace, _, calls = research
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    window.resize(880, 620)
    editor = engine.rootContext().contextProperty("projectResearch")
    try:
        dialog = window.findChild(QObject, "researchDialog")
        editor.setField("body", "Unfinished")
        evaluate(dialog, "open()")
        calls[-1][2](listed())
        wait_opened(qtbot, dialog)
        button = visual_item(window.contentItem(), "researchResumeDraft_0")
        assert button and button.isVisible()
        evaluate(button, "clicked()")
        assert dialog.property("page") == "editor"
        assert window.findChild(QObject, "researchBody").property("text") == "Unfinished"
        search = window.findChild(QObject, "researchSearch")
        search.setProperty("text", "unsent")
        workspace._project["id"] = "another"
        workspace.changed.emit()
        assert search.property("text") == ""
        assert not editor.drafts
        assert not any("binding loop" in e.message.lower() or "TypeError" in e.message
                       or "ReferenceError" in e.message for e in qtlog.records)
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_old_reply_cannot_adopt_a_new_draft_after_retry(research):
    workspace, editor, calls = research
    editor.setField("title", "Initial")
    editor.save()
    first = calls[-1]
    workspace._project["id"] = "other"
    workspace.changed.emit()
    workspace._project["id"] = "project"
    workspace.changed.emit()
    editor.retryPending()
    assert calls[-1][1] == first[1]
    result = {"record": {**first[1]["record"], "id": "saved", "revision": 1}}
    calls[-1][2](result)
    calls[-1][2](listed())
    editor.newRecord()
    editor.setField("body", "A different draft")
    first[2](result)
    assert editor.editor["record_id"] == "new"
    assert editor.editor["body"] == "A different draft"
    assert not editor.report["pending_count"]
