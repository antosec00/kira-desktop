import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The provider's public reasoning summary for one run, as a closed line inside
// Kira's reply: "› Ragionamento · state". It opens on click to the summary or
// to the note that the provider gave none.
ColumnLayout {
    id: reasoning
    property string runId: ""
    property string indexKey: ""
    // Width of the reply; the closed line fits its label within it.
    property real availableWidth: 0
    property bool expanded: false
    property real maximumBodyHeight: 220
    readonly property var summary: { workspace.reasoning.revision; return runId ? workspace.reasoning.summaryFor(runId) : ({}) }
    readonly property bool isStreaming: summary.available === true && summary.partial === true && summary.terminal !== true
    readonly property string headline: !summary.available ? ""
        : summary.text && summary.stepTitle ? summary.stepTitle + (summary.stepCount > 1 ? " (" + summary.stepCount + ")" : "")
        : summary.status
    visible: workspace.uiPreferences.show_reasoning_summaries && summary.available === true
    spacing: 6

    KButton {
        id: toggle
        objectName: "messageReasoningToggle_" + reasoning.indexKey
        Layout.maximumWidth: Math.max(80, reasoning.availableWidth)
        implicitHeight: 26 + Math.max(0, appearance.uiFont.pixelSize - 13)
        implicitWidth: toggleMetrics.advanceWidth + (reasoning.isStreaming ? 56 : 44)
        subtle: true; cornerRadius: 7
        font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
        onClicked: reasoning.expanded = !reasoning.expanded
        Accessible.name: qsTr("Ragionamento") + " · " + reasoning.headline + " · " + (reasoning.expanded ? qsTr("aperto") : qsTr("chiuso"))
        toolTipText: qsTr("Riepiloghi pubblici forniti dal provider, distinti dalla risposta")
        TextMetrics { id: toggleMetrics; font: toggle.font; text: toggleLabel.text }
        contentItem: Item {
            KIcon {
                id: chevron
                name: reasoning.expanded ? "chevron-down" : "chevron-right"
                ink: appearance.colors.muted
                width: 14; height: 14
                anchors.left: parent.left; anchors.leftMargin: 7
                anchors.verticalCenter: parent.verticalCenter
            }
            StatusIndicator {
                objectName: "messageReasoningActivity_" + reasoning.indexKey
                visible: reasoning.isStreaming
                state: "running"; diameter: 8
                animate: reasoning.isStreaming && window.chatMotionEnabled
                anchors.left: chevron.right; anchors.leftMargin: 3
                anchors.verticalCenter: parent.verticalCenter
                Accessible.ignored: true
            }
            Text {
                id: toggleLabel
                anchors.fill: parent
                leftPadding: reasoning.isStreaming ? 36 : 25; rightPadding: 9
                text: qsTr("Ragionamento") + (reasoning.headline ? " · " + reasoning.headline : "")
                font: toggle.font
                color: appearance.colors.muted
                textFormat: Text.PlainText; elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
            }
        }
        background: Rectangle {
            radius: 7
            color: toggle.down ? appearance.colors.pressed : toggle.hovered ? appearance.colors.hover : appearance.colors.surface
            border.width: toggle.visualFocus ? 2 : 1
            border.color: toggle.visualFocus ? appearance.colors.accent : appearance.colors.border
        }
    }

    Rectangle {
        objectName: "messageReasoningBody_" + reasoning.indexKey
        visible: reasoning.expanded
        Layout.fillWidth: true
        implicitHeight: bodyColumn.implicitHeight + 16
        radius: 9
        color: appearance.colors.surface
        border.width: 1; border.color: appearance.colors.border
        Rectangle {
            x: 6; y: 8; width: 2; height: Math.max(0, parent.height - 16); radius: 1
            color: reasoning.isStreaming ? appearance.colors.accent : appearance.colors.muted
            opacity: reasoning.isStreaming ? 0.75 : 0.35
        }
        ColumnLayout {
            id: bodyColumn
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.leftMargin: 16; anchors.rightMargin: 10; anchors.topMargin: 8
            spacing: 4
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    objectName: "messageReasoningProvenance_" + reasoning.indexKey
                    Layout.fillWidth: true; Layout.minimumWidth: 0
                    text: (reasoning.summary.provider || "") + " · " + (reasoning.summary.status || "")
                    textFormat: Text.PlainText; wrapMode: Text.Wrap
                    font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName
                    font.italic: appearance.uiFont.italic
                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
                    color: appearance.colors.muted
                }
                KButton {
                    objectName: "messageReasoningHide_" + reasoning.indexKey
                    text: qsTr("Nascondi"); subtle: true
                    implicitHeight: 24 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
                    onClicked: workspace.setUiPreference("show_reasoning_summaries", false)
                    toolTipText: qsTr("Puoi riattivarli da Impostazioni · Lavoro")
                    Accessible.name: qsTr("Nascondi i riepiloghi del ragionamento")
                }
            }
            ScrollView {
                id: bodyScroll
                objectName: "messageReasoningScroll_" + reasoning.indexKey
                visible: !!reasoning.summary.text
                Layout.fillWidth: true; Layout.minimumWidth: 0
                Layout.preferredHeight: Math.min(reasoning.maximumBodyHeight, bodyText.implicitHeight + 4)
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ReadText {
                    id: bodyText
                    objectName: "messageReasoningText_" + reasoning.indexKey
                    width: bodyScroll.availableWidth
                    text: reasoning.summary.text || ""
                    textFormat: TextEdit.PlainText
                    color: appearance.colors.textSecondary
                    Accessible.name: qsTr("Riepilogo pubblico del provider")
                    onTextChanged: {
                        if (reasoning.expanded && reasoning.isStreaming && bodyScroll.contentItem
                                && bodyScroll.contentItem.contentHeight > bodyScroll.height) {
                            bodyScroll.contentItem.contentY = Math.max(
                                0, bodyScroll.contentItem.contentHeight - bodyScroll.height)
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true; Layout.minimumWidth: 0
                visible: reasoning.summary.truncated === true
                text: qsTr("Riepilogo limitato; sono mostrati solo i contenuti ricevuti entro il limite.")
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                font: appearance.uiFont; color: appearance.colors.muted
            }
        }
    }
}
