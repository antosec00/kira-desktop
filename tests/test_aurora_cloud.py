"""Live sidebar presentation of the two Kira Cloud accounting modes."""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

from kira.domain.paths import Paths
from kira.ui.appearance import Appearance
from kira.ui.controller import Workspace


@pytest.fixture
def cloud(qapp, tmp_path, qtlog):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    source = Path(__file__).parents[1] / "src/kira/ui/qml/AuroraCloud.qml"
    engine = QQmlEngine()
    appearance = Appearance(workspace, engine)
    account = workspace.kiraCloudAccount
    engine.rootContext().setContextProperty("appearance", appearance)
    engine.rootContext().setContextProperty("kiraCloudAccount", account)
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(source)))
    card = component.create()
    assert card is not None, [error.toString() for error in component.errors()]
    window = QQuickWindow()
    window.resize(220, 100)
    card.setParentItem(window.contentItem())
    window.show()

    def update(**changes):
        account._status = {"connected": True, "service_available": True, "plan_active": True,
                           "email": "private@example.test", "total_remaining": 43.5, **changes}
        account.changed.emit()
        QCoreApplication.processEvents()

    yield card, update
    window.close()
    card.deleteLater()
    window.deleteLater()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any("binding loop" in r.message.lower() or "Error:" in r.message for r in qtlog.records)


def test_quota_and_credit_are_mutually_exclusive(cloud):
    card, update = cloud
    month = card.findChild(QObject, "auroraCloudMonth")
    other = card.findChild(QObject, "auroraCloudOther")
    update(quota={"month": {"used_pct": 81.1}, "eco": {"used_pct": 12}})
    assert month.property("percent") == 81.1 and other.property("percent") == 12
    assert card.property("warning") and "81%" in card.property("summary")
    assert "12%" in card.property("summary") and "€" not in card.property("toolTipText")
    assert card.height() <= 78
    update(monthly_limit=40, monthly_remaining=10, credits_limit=50, credits_remaining=33.5)
    assert "€" in card.property("toolTipText") and "@" not in card.property("toolTipText")
    assert month.property("percent") == 25 and other.property("percent") == 67
    assert "81%" not in card.property("summary")
    update(total_remaining=0)
    assert card.property("warning") and "%" not in card.property("summary")
    update(quota={"month": {"used_pct": 110}, "eco": {"used_pct": -1}})
    assert month.property("percent") == 100 and other.property("percent") == 0


@pytest.mark.parametrize("changes", [
    {"payment_required": True}, {"session_expired": True},
    {"connected": False}, {"service_available": False},
])
def test_unavailable_hides_stale_data(cloud, changes):
    card, update = cloud
    account = {"monthly_limit": 40, "monthly_remaining": 10, "credits_limit": 50,
               "credits_remaining": 33.5}
    update(**account)
    assert "25%" in card.property("summary")
    update(**account, **changes)
    for prop in ("summary", "toolTipText"):
        assert not any(char in card.property(prop) for char in "%€@")
    assert not card.property("available")
    assert card.findChild(QObject, "auroraCloudMonth").property("percent") == 0
    assert card.findChild(QObject, "auroraCloudOther").property("percent") == 0
