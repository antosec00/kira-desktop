"""Integration with the actual workspace, without a service or provider."""

from PySide6.QtCore import QObject
from PySide6.QtQml import QQmlEngine

import test_ui_run_status as status_tests

view = status_tests.view


def test_live_portrait_follows_only_the_active_chat_and_respects_motion(view, qtbot):
    workspace, window = view
    aura = window.findChild(QObject, "auroraState")
    avatar = window.findChild(QObject, "auroraPortrait")
    light = window.findChild(QObject, "auroraLight")
    appearance = QQmlEngine.contextForObject(window).contextProperty("appearance")
    appearance.setOption("motion", "off")
    assert aura.property("phase") == "offline"
    assert not avatar.property("pulsing")
    workspace._connected_value = True
    run = {"id": "test", "project_id": "synthetic", "state": "running", "session_id": "other"}
    workspace._runs["test"] = run
    workspace.changed.emit()
    assert aura.property("phase") == "unknown"
    run["session_id"] = "chat"
    workspace.changed.emit()
    assert aura.property("phase") == "thinking"
    assert avatar.property("pulsing")
    assert light.isVisible()
    thinking = aura.property("light")
    workspace._active_tools["test"] = {"read"}
    workspace.changed.emit()
    assert aura.property("phase") == "tools"
    assert aura.property("light") != thinking
    workspace._active_tools.clear()
    workspace._streaming_items["test"] = {"part"}
    workspace.changed.emit()
    assert aura.property("phase") == "reply"
    appearance.setOption("live_avatar", False)
    assert not avatar.property("pulsing")
    appearance.setOption("live_avatar", True)
    appearance.setOption("motion", "on")
    assert not avatar.property("pulsing")
    assert not light.property("changing")
    appearance.setOption("ambient_light", False)
    assert not light.isVisible()
    appearance.setOption("motion", "off")
    run["state"] = "awaiting_input"
    workspace.changed.emit()
    assert aura.property("phase") == "waiting"
    assert not avatar.property("pulsing")
    run["state"] = "failed"
    workspace.changed.emit()
    assert aura.property("phase") == "error"
    qtbot.wait(30)
