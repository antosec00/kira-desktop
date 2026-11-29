"""Below Host fidato the chat says that Codex still runs commands, and what that does not guarantee."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject

from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace


def summary(qapp, qtbot, tmp_path, backend, permission):
    view = Workspace(Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime"))))
    view._connected_value = True
    view._backend = backend
    view._project = {"id": "fixture-project", "name": "Synthetic workspace", "root": str(tmp_path),
                     "permission": permission}
    engine = create_engine(view)
    window = engine.rootObjects()[0]
    qtbot.wait(80)
    try:
        def visit(item):
            if item.objectName() == "chatPermissionSummary":
                return item
            for child in item.childItems():
                if found := visit(child):
                    return found
            return None
        line = window.findChild(QObject, "chatPermissionSummary") or visit(window.contentItem())
        assert line is not None
        return line.property("text"), line.property("codexNotice")
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("permission", ["read_only", "project_write"])
def test_codex_chat_says_commands_still_run_in_codex_sandbox(qapp, qtbot, tmp_path, permission):
    text, notice = summary(qapp, qtbot, tmp_path, "codex", permission)
    assert "comandi eseguiti da Codex" in text
    assert "comandi Kira non autorizzati" not in text
    assert notice.startswith("Con Codex i comandi non sono negati")
    assert "possono leggere tutti" in notice


@pytest.mark.parametrize(("backend", "permission"), [("ollama", "read_only"), ("ollama", "project_write"),
                                                     ("codex", "trusted_host")])
def test_other_providers_and_host_permissions_show_no_codex_notice(qapp, qtbot, tmp_path, backend, permission):
    text, _ = summary(qapp, qtbot, tmp_path, backend, permission)
    assert "Codex" not in text
