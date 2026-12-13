import QtQuick

// How much of Kira Cloud's monthly quota a model uses: one to four dots out of four.
// Drawn, not typed: an empty dot is a ring and stays empty on a highlighted row too.
Row {
    id: dots
    property int filled: 0
    property color ink: appearance.colors.text
    property color emptyInk: appearance.colors.muted
    property real size: Math.max(6, Math.round(appearance.uiFont.pixelSize * 0.5))
    spacing: Math.max(2, Math.round(size * 0.35))
    visible: filled > 0
    Accessible.role: Accessible.StaticText
    Accessible.name: qsTr("%1 su 4").arg(filled)
    Repeater {
        model: 4
        Rectangle {
            required property int index
            objectName: "usageDot"
            readonly property bool full: index < dots.filled
            width: dots.size; height: dots.size; radius: dots.size / 2
            anchors.verticalCenter: parent ? parent.verticalCenter : undefined
            color: full ? dots.ink : "transparent"
            border.width: full ? 0 : 1
            border.color: dots.emptyInk
        }
    }
}
