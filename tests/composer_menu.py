"""Reach a chat tool through the composer's "+" menu, as a user would."""

import time

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject

# Entries shown after "Altro" in the menu; the others are on its first page.
MORE_PAGE = frozenset({
    "chatUsageButton", "chatContextButton", "chatFilesButton", "composerPlusQueue", "composerPlusTriggers",
    "chatSoulButton", "chatWebSettingsButton", "openSpotlightButton", "chatToolsButton", "toolLabelsToggle",
})


def find_item(root, name):
    """The named item below root in the visual tree (menu rows are not QObject children)."""
    if root.objectName() == name:
        return root
    for child in root.childItems():
        if found := find_item(child, name):
            return found
    return None


def _wait(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the composer menu did not reach the expected state")
        QCoreApplication.processEvents()
        time.sleep(0.005)


def composer_entry(window, name):
    """Open the "+" menu (and its second page when needed) and return the named entry."""
    menu = window.findChild(QObject, "composerPlusMenu")
    assert menu is not None
    if not menu.property("opened"):
        plus = window.findChild(QObject, "composerPlusButton")
        assert plus is not None and plus.isVisible() and plus.isEnabled()
        assert QMetaObject.invokeMethod(plus, "clicked")
        _wait(lambda: menu.property("opened"))
    content = menu.property("contentItem")
    if name in MORE_PAGE and not menu.property("morePage"):
        assert QMetaObject.invokeMethod(find_item(content, "composerPlusMore"), "clicked")
        _wait(lambda: menu.property("morePage"))
    # Rows of a page just shown are laid out on the next polish.
    _wait(lambda: (entry := find_item(content, name)) is not None and entry.isVisible() and entry.width() > 0)
    return find_item(content, name)


def activate_composer_entry(window, name):
    """Choose a "+" menu entry; the menu closes and the entry's action runs."""
    entry = composer_entry(window, name)
    assert entry.isEnabled(), name
    assert QMetaObject.invokeMethod(entry, "clicked")
    menu = window.findChild(QObject, "composerPlusMenu")
    _wait(lambda: not menu.property("visible"))
