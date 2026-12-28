import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The composer's "+" menu: what a message can carry, then the chat's tools.
// Entries are { id, label, icon, hint, badge, enabled, visible, checked,
// accessible, action } or { header } or { separator }; the main page ends with
// "Altro", which shows the second list in the same popup.
// The owner rebuilds both lists whenever a state they show may have changed
// (polls, run events), often with nothing different. The rows are therefore
// counted, not bound to the lists: each one reads its entry by position, so a
// rebuilt list updates the rows in place instead of recreating them, and the
// icons (drawn on a Canvas, blank until repainted) do not flicker. Both pages
// are built while the menu is open, so "Altro" shows icons already drawn.
Popup {
    id: menu
    objectName: "composerPlusMenu"
    property var mainEntries: []
    property var moreEntries: []
    property bool morePage: false
    readonly property real rowHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
    width: 300 + Math.max(0, appearance.uiFont.pixelSize - 13) * 10
    padding: 6
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
    onAboutToShow: morePage = false
    enter: Transition {
        enabled: window.motionEnabled
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 110; easing.type: Easing.OutCubic }
    }
    background: Rectangle {
        color: appearance.colors.surfaceRaised
        radius: 12
        border.color: appearance.colors.border
        border.width: 1
    }
    contentItem: ScrollView {
        id: menuScroll
        implicitHeight: Math.min(menuColumn.implicitHeight, Math.max(160, window.height - 140))
        contentWidth: availableWidth
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ColumnLayout {
            id: menuColumn
            width: menuScroll.availableWidth
            spacing: 1
            KButton {
                objectName: "composerPlusBack"
                visible: menu.morePage
                Layout.fillWidth: true
                implicitHeight: menu.rowHeight
                text: qsTr("Indietro"); iconName: "back"; iconSize: 16
                subtle: true; leftAligned: true
                font.pixelSize: Math.max(11, appearance.uiFont.pixelSize)
                onClicked: menu.morePage = false
                Accessible.name: qsTr("Torna al menu principale")
            }
            Repeater {
                objectName: "composerPlusRows"
                // A count: an unchanged number keeps every row (a new array would not).
                model: menu.mainEntries.length + menu.moreEntries.length
                delegate: Item {
                    id: row
                    required property int index
                    readonly property bool onMorePage: index >= menu.mainEntries.length
                    readonly property var entry: (onMorePage ? menu.moreEntries[index - menu.mainEntries.length] : menu.mainEntries[index]) || ({})
                    readonly property bool isHeader: entry.header !== undefined
                    readonly property bool isSeparator: entry.separator === true
                    visible: onMorePage === menu.morePage && entry.visible !== false
                    Layout.fillWidth: true
                    implicitHeight: isSeparator ? 9 : isHeader ? 24 + Math.max(0, appearance.uiFont.pixelSize - 13) : menu.rowHeight
                    Rectangle {
                        visible: row.isSeparator
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.leftMargin: 6; anchors.rightMargin: 6
                        anchors.verticalCenter: parent.verticalCenter
                        height: 1; color: appearance.colors.border
                    }
                    Text {
                        visible: row.isHeader
                        anchors.fill: parent
                        leftPadding: 10; topPadding: 6
                        text: row.isHeader ? String(row.entry.header).toUpperCase() : ""
                        font.family: appearance.uiFont.family
                        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                        font.letterSpacing: 0.8
                        color: appearance.colors.muted
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                        Accessible.role: Accessible.Heading
                        Accessible.name: row.isHeader ? String(row.entry.header) : ""
                    }
                    KButton {
                        id: entryButton
                        visible: !row.isHeader && !row.isSeparator
                        objectName: row.entry.id || ""
                        anchors.fill: parent
                        text: row.entry.label || ""
                        enabled: row.entry.enabled !== false
                        checked: row.entry.checked === true
                        quietSelection: true
                        subtle: true; leftAligned: true; cornerRadius: 8
                        font.pixelSize: Math.max(11, appearance.uiFont.pixelSize)
                        toolTipText: row.entry.tooltip || ""
                        Accessible.name: row.entry.accessible || text
                        contentItem: Item {
                            KIcon {
                                id: entryIcon
                                visible: (row.entry.icon || "").length > 0
                                name: row.entry.icon || ""
                                ink: entryButton.enabled ? (entryButton.checked ? appearance.colors.accent : appearance.colors.textSecondary) : appearance.colors.disabledText
                                width: 17; height: 17
                                anchors.left: parent.left; anchors.leftMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                anchors.fill: parent
                                leftPadding: 37
                                rightPadding: entryHint.implicitWidth + (entryBadge.visible ? entryBadge.width + 8 : 0) + 18
                                text: entryButton.text
                                font: entryButton.font
                                color: entryButton.foreground
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                verticalAlignment: Text.AlignVCenter
                            }
                            Rectangle {
                                id: entryBadge
                                objectName: (row.entry.id || "") + "Badge"
                                visible: (row.entry.badge || 0) > 0
                                anchors.right: entryHint.left; anchors.rightMargin: entryHint.text ? 8 : 0
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.max(18, badgeText.implicitWidth + 10); height: 18; radius: 9
                                color: appearance.colors.accent
                                Text {
                                    id: badgeText
                                    anchors.centerIn: parent
                                    text: (row.entry.badge || 0) > 99 ? "99+" : String(row.entry.badge || 0)
                                    font.family: appearance.uiFont.family; font.pixelSize: 10; font.weight: Font.DemiBold
                                    color: appearance.colors.accentText
                                    textFormat: Text.PlainText
                                }
                            }
                            Text {
                                id: entryHint
                                anchors.right: parent.right; anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                text: appearance.shortcutLabel(row.entry.hint || "")
                                font.family: appearance.uiFont.family
                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                color: appearance.colors.muted
                                textFormat: Text.PlainText
                            }
                        }
                        onClicked: {
                            if (row.entry.more === true) {
                                menu.morePage = true
                                return
                            }
                            const action = row.entry.action
                            menu.close()
                            if (typeof action === "function") action()
                        }
                    }
                }
            }
        }
    }
}
