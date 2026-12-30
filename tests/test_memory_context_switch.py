"""Project memory callbacks must not change another project's UI."""

from PySide6.QtCore import QObject, QMetaObject

from test_ui_project_chats import controller as controller, request
from test_ui_project_chat_tree import view as view, named, click
from composer_menu import activate_composer_entry


def test_failed_context_reload_does_not_restore_stale_excerpt(controller):
    workspace, calls = controller
    workspace.refreshSharedContext()
    request(calls, "project.context")[2]({"enabled": True, "content": "Previous summary"})
    workspace.refreshSharedContext()
    request(calls, "project.context")[3]({"message": "Unavailable"})
    assert not workspace.sharedContextLoading
    assert workspace.sharedContextText == ""


def test_disabling_memory_discards_pending_preview_and_updates_project_list(controller):
    workspace, calls = controller
    workspace._projects = [workspace.project]
    workspace.refreshSharedContext()
    pending = request(calls, "project.context")
    workspace.setSharedSessionMemory(False)
    pending[2]({"enabled": True, "content": "Outdated"})
    assert workspace.sharedContextText == ""
    update = request(calls, "project.update")
    update[2]({"project": {"id": "project", "memory": {"share_session_summaries": False}}})
    request(calls, "project.context")[3]({"message": "Unavailable"})
    assert not workspace.sharedSessionMemoryEnabled
    assert workspace.sharedContextText == ""
    assert workspace.projects[0]["memory"]["share_session_summaries"] is False


def test_late_project_update_never_announces_save_in_another_project(controller):
    workspace, calls = controller
    workspace.updateProject("First", "read_only", "{}")
    pending = request(calls, "project.update")
    workspace._project = {"id": "other", "memory": {"notes": "Other"}}
    notice = workspace.notice
    pending[2]({"project": {"id": "project", "instructions": "First"}})
    assert workspace.notice == notice
    assert workspace.project == {"id": "other", "memory": {"notes": "Other"}}


def test_memory_editor_cannot_apply_old_project_settings_after_switch(view, qtbot):
    workspace, window, calls = view
    dialog = window.findChild(QObject, "projectPermissionDialog")
    QMetaObject.invokeMethod(dialog, "open")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    save = window.findChild(QObject, "projectPermissionSave")
    assert save.isEnabled()
    workspace._project = workspace._projects[1]
    workspace.changed.emit()
    qtbot.wait(50)
    assert not save.isEnabled()
    assert not any(c[0] == "project.update" for c in calls)


def test_failed_sharing_toggle_restores_confirmed_state(view, qtbot):
    workspace, window, calls = view
    activate_composer_entry(window, "sharedMemoryButton")
    qtbot.wait(80)
    request(calls, "project.context")[2]({"enabled": True, "content": "First"})
    toggle = named(window, "shareChatsSwitch")
    click(window, toggle)
    update = request(calls, "project.update")
    assert not toggle.isEnabled()
    update[3]({"message": "Rejected"})
    qtbot.wait(30)
    assert toggle.isEnabled() and toggle.property("checked") and workspace.sharedSessionMemoryEnabled
    assert workspace.notice == "Rejected"


def test_new_chat_rejects_context_started_before_session_creation(controller):
    workspace, calls = controller
    workspace.refreshSharedContext()
    pending = request(calls, "project.context")
    assert workspace.create_chat(lambda: None)
    request(calls, "session.create")[2]({"session": {"id": "new", "project_id": "project"}})
    pending[2]({"enabled": True, "content": "Context for an unbound draft"})
    assert workspace.sharedContextText == "" and not workspace.sharedContextLoading
