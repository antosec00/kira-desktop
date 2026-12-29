import QtQuick

Item {
    id: glow
    objectName: "auroraLight"
    required property color tint
    required property bool changing
    // Low-resolution cached gradients. No continuous animation on the workspace.
    component Wash: Canvas {
        required property color ink
        required property real coverage
        width: 192
        height: 96
        property bool mirrored: false
        transform: Scale {
            xScale: glow.width / 192
            yScale: glow.height * coverage / 96
        }
        onInkChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.clearRect(0, 0, 192, 96)
            const x = mirrored ? 58 : 122
            const y = mirrored ? 102 : -6
            const gradient = c.createRadialGradient(x, y, 0, x, y, 108)
            gradient.addColorStop(0, ink)
            gradient.addColorStop(1, Qt.rgba(ink.r, ink.g, ink.b, 0))
            c.fillStyle = gradient
            c.fillRect(0, 0, 192, 96)
        }
    }
    Wash {
        coverage: 0.56
        ink: glow.tint
        opacity: appearance.dark ? 0.155 : 0.085
        Behavior on ink { enabled: glow.visible && glow.changing; ColorAnimation { duration: 420 } }
    }
    Wash {
        y: glow.height * (1 - coverage)
        coverage: 0.47
        mirrored: true
        ink: "#46bcbd"
        opacity: appearance.dark ? 0.07 : 0.045
    }
}
