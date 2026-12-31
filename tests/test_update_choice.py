"""Initial defaults and manual checks in a real window with a synthetic release feed."""

import sys

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtTest import QTest
from kira.domain.paths import Paths
from kira.ui import releases
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from test_ui_workbench import evaluate


def test_background_download_switch_is_a_separate_persisted_choice(tmp_path, qapp, qtbot, monkeypatch):
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    workspace = Workspace(paths)
    workspace._preferences.update(language="it", onboarding_complete=True)
    workspace._connected_value = True
    monkeypatch.setattr(workspace.client, "request", lambda *args: True)
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    try:
        window.setProperty("page", 3)
        window.resize(1150, 840)
        qtbot.wait(150)
        pane = window.findChild(QObject, "settingsPane")
        evaluate(pane, "showSection(3)")
        qtbot.wait(150)
        history = window.findChild(QObject, "updateHistoryChoice")
        assert history.isVisible() and not history.property("checked")
        history.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        qtbot.waitUntil(lambda: workspace.uiPreferences["update_history"] is True)
        show = window.findChild(QObject, "showUpdateHistory")
        show.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        panel = window.findChild(QObject, "localUpdateHistory")
        qtbot.waitUntil(panel.isVisible)
        assert "Nessuna installazione" in panel.property("text")
        toggle = window.findChild(QObject, "prefetchUpdatesChoice")
        assert toggle.isVisible() and toggle.isEnabled() and not toggle.property("checked")
        delta = window.findChild(QObject, "deltaUpdatesChoice")
        assert delta.isVisible() == (sys.platform == "win32")
        assert not delta.property("checked")
        if sys.platform == "win32":
            delta.forceActiveFocus()
            QTest.keyClick(window, Qt.Key.Key_Space)
            qtbot.waitUntil(lambda: workspace.uiPreferences["delta_updates"] is True)
            assert not workspace.uiPreferences["prefetch_updates"]
        toggle.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        qtbot.wait(80)
        assert workspace.uiPreferences["prefetch_updates"] is True
        assert toggle.property("checked")
        updates = engine.rootContext().contextProperty("updates")
        auto = window.findChild(QObject, "installOnExitChoice")
        assert auto.isVisible() == (sys.platform == "win32")
        assert not updates.installOnExit
        if sys.platform == "win32":
            auto.forceActiveFocus()
            QTest.keyClick(window, Qt.Key.Key_Space)
            qtbot.waitUntil(lambda: updates.installOnExit)
            assert auto.property("checked")
        updates.setEnabled(False)
        assert not updates.installOnExit
        assert not toggle.isEnabled() and not updates.prefetchEnabled
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        workspace.close()
