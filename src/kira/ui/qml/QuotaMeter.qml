import QtQuick
import QtQuick.Layouts

// One allowance of Kira Cloud as a bar: its name, the share used, a line under it.
// Only percentages: the budget behind them is never shown.
ColumnLayout {
    id: meter
    property string title: ""
    property string summary: ""
    property string note: ""
    property real used: 0
    // Kira Eco's daily allowance: green while it lasts, amber once today's is over.
    property bool eco: false
    property real warnAt: 80
    readonly property real share: Math.max(0, Math.min(100, used))
    readonly property color ink: eco ? (share >= 100 ? appearance.colors.warning : appearance.colors.success)
        : share >= 100 ? appearance.colors.danger : share >= warnAt ? appearance.colors.warning : appearance.colors.accent
    spacing: 5
    Accessible.role: Accessible.ProgressBar
    Accessible.name: title + " " + valueText.text

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: meter.title
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: appearance.colors.text
            font.family: appearance.uiFont.family
            font.pixelSize: appearance.uiFont.pixelSize
            font.weight: Font.DemiBold
        }
        Text {
            id: valueText
            objectName: "quotaMeterValue"
            text: Math.round(meter.share) + "%"
            textFormat: Text.PlainText
            color: meter.ink
            font.family: appearance.codeFont.family
            font.pixelSize: appearance.uiFont.pixelSize
            font.bold: true
        }
    }
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: 8
        radius: 4
        color: appearance.colors.surfaceAlt
        border.width: 1
        border.color: appearance.colors.border
        Rectangle {
            objectName: "quotaMeterFill"
            width: meter.share <= 0 ? 0 : Math.min(parent.width, Math.max(height, parent.width * meter.share / 100))
            height: parent.height
            radius: 4
            color: meter.ink
        }
    }
    Text {
        objectName: "quotaMeterSummary"
        Layout.fillWidth: true
        visible: text.length > 0
        text: meter.summary
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.textSecondary
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
    }
    Text {
        Layout.fillWidth: true
        visible: text.length > 0
        text: meter.note
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.muted
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
    }
}
