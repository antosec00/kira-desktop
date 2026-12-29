import QtQuick

Rectangle {
    id: banner
    property string headline: qsTr("Da dove ripartiamo?")
    objectName: "auroraWelcome"
    radius: 18
    color: "#10192e"
    clip: true
    Image {
        anchors.fill: parent
        source: banner.visible ? "../assets/aurora.webp" : ""
        fillMode: Image.PreserveAspectCrop
        verticalAlignment: Image.AlignTop
        asynchronous: true
        Accessible.ignored: true
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#ee10192e" }
            GradientStop { position: 0.46; color: "#a610192e" }
            GradientStop { position: 0.76; color: "transparent" }
        }
    }
    Column {
        x: 28
        width: parent.width * 0.55
        anchors.verticalCenter: parent.verticalCenter
        spacing: 9
        Text {
            text: "KIRA DESKTOP"
            font.family: appearance.uiFont.family
            font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 2
            color: "#ffbf91"
        }
        Text {
            text: banner.headline
            width: parent.width
            font.family: appearance.uiFont.family
            font.pixelSize: appearance.uiFont.pixelSize + 19
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 16
            font.weight: Font.DemiBold
            color: "#f7f8ff"
        }
    }
}
