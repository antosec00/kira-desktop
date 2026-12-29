import QtQuick
import QtQuick.Controls

Item {
    id: portrait
    objectName: "auroraPortrait"
    required property AuroraState status
    required property bool animate
    readonly property bool pulsing: visible && animate && status.active
    property real breath: 0
    Accessible.role: Accessible.Graphic
    Accessible.name: qsTr("Kira, mascotte dell'applicazione")
    Accessible.description: status.label
    HoverHandler { id: pointer }
    ToolTip.visible: pointer.hovered
    ToolTip.delay: 350
    ToolTip.text: status.label
    SequentialAnimation on breath {
        running: portrait.pulsing
        loops: Animation.Infinite
        NumberAnimation { from: 0; to: 1; duration: 1350; easing.type: Easing.InOutSine }
        NumberAnimation { from: 1; to: 0; duration: 1350; easing.type: Easing.InOutSine }
    }
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: portrait.status.ink
        opacity: portrait.pulsing ? 0.26 * portrait.breath : 0
        scale: portrait.pulsing ? 1 + portrait.breath * 0.24 : 1
    }
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        border.color: portrait.status.ink
        border.width: 2
        color: appearance.colors.sidebar
        Image {
            objectName: "kiraMascot"
            anchors.fill: parent
            anchors.margins: 3
            source: "image://kira-face/default"
            sourceSize.width: Math.max(44, Math.round(width * Screen.devicePixelRatio))
            sourceSize.height: Math.max(44, Math.round(height * Screen.devicePixelRatio))
            smooth: true
            scale: portrait.pulsing ? 1 + portrait.breath * 0.035 : 1
            Accessible.ignored: true
        }
    }
}
