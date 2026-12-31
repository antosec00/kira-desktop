"""First-run provider selection in a compact desktop window with no live accounts."""

import pytest
from PySide6.QtCore import QMetaObject, Qt
from PySide6.QtTest import QTest

from kira.ui.provider_choice import Machine
from test_ui_provider_switches import ALL_OFF, find, window as window, workspace as workspace

pytestmark = pytest.mark.fresh_profile


@pytest.mark.parametrize("language, size, key", [("it", 13, Qt.Key.Key_Tab), ("en", 18, Qt.Key.Key_Backtab)])
def test_tab_keeps_each_provider_visible_in_a_compact_window(window, qtbot, monkeypatch, language, size, key):
    instance, calls, root = window
    root.resize(880, 620)
    instance.setUiPreference("language", language)
    instance.setUiPreference("appearance", {**instance.uiPreferences["appearance"], "ui_size": size})
    monkeypatch.setattr(instance.providerChoice, "_probe", lambda: Machine(ollama_installed=True))
    instance._connected_value = True
    instance._receive_settings({"settings": {**ALL_OFF, "provider_setup": "new"}})
    dialog = find(root, "providerChoiceDialog")
    qtbot.waitUntil(lambda: dialog.property("opened") and bool(instance.providerChoice.recommended))
    qtbot.wait(80)
    scroll = find(root, "providerChoiceScroll")
    seen = set()
    for _ in range(40):
        QTest.keyClick(root, key)
        qtbot.wait(15)
        focused = root.activeFocusItem()
        name = focused.objectName()
        if not name.startswith(("recommendedToggle_", "otherToggle_")):
            continue
        top = focused.mapToItem(scroll, 0, 0).y()
        assert 0 <= top and top + focused.height() <= scroll.height() + 1, (name, top, scroll.height())
        seen.add(name.split("_", 1)[1])
        if len(seen) == len(ALL_OFF):
            break
    assert len(seen) == len(ALL_OFF)
    assert not any(c[0] == "settings.update" for c in calls)


def test_onboarding_keeps_models_button_in_view(window, qtbot):
    instance, _, root = window
    instance._connected_value = True
    root.resize(880, 620)
    instance.setUiPreference("appearance", {**instance.uiPreferences["appearance"], "ui_size": 18})
    dialog = find(root, "onboardingDialog")
    assert QMetaObject.invokeMethod(dialog, "open")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    qtbot.wait(80)
    button = find(root, "onboardingModelsButton")
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.wait(30)
    guide = find(root, "onboardingGuide")
    assert 0 <= button.mapToItem(guide, 0, 0).y() <= guide.height() - button.height()
    bottom = button.mapToScene(button.boundingRect().bottomLeft()).y()
    footer = find(root, "completeOnboardingButton")
    assert bottom < footer.mapToScene(footer.boundingRect().topLeft()).y()
    create = find(root, "onboardingCreateButton")
    create.forceActiveFocus(Qt.FocusReason.BacktabFocusReason)
    qtbot.waitUntil(lambda: create.mapToItem(guide, 0, 0).y() >= 0)
