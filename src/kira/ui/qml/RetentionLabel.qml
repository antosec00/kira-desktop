import QtQuick

// How long whoever runs a Kira Cloud model may keep the data, in the gateway's own words:
// a pill with a shield whose sign tells the state (tick: zero retention, exclamation mark:
// kept for a while, question mark: not declared). Nothing shows when the catalog says nothing.
Rectangle {
    id: label
    objectName: "retentionLabel"
    // The model's data_retention as the catalog row carries it: {mode, days, label, labels}.
    property var retention: null
    readonly property string mode: retention && ["zero", "retained", "undeclared"].indexOf(retention.mode) >= 0
        ? retention.mode : ""
    readonly property string words: wordsFor(retention)
    readonly property string iconName: mode === "zero" ? "shield-check" : mode === "retained" ? "shield-alert"
        : "shield-question"
    readonly property color ink: mode === "zero" ? appearance.colors.success : mode === "retained"
        ? appearance.colors.warning : appearance.colors.muted
    readonly property int textSize: Math.max(9, appearance.uiFont.pixelSize - 2)

    // The words for a data_retention value: the gateway's in the interface language, else its
    // own label, else Kira's for the same state. Also used for plain lists of models.
    function wordsFor(value) {
        if (!value || ["zero", "retained", "undeclared"].indexOf(value.mode) < 0)
            return ""
        const language = typeof localization !== "undefined" ? localization.language : ""
        const own = value.labels && typeof value.labels[language] === "string" ? value.labels[language].trim() : ""
        if (own.length > 0)
            return own
        const given = typeof value.label === "string" ? value.label.trim() : ""
        if (given.length > 0)
            return given
        if (value.mode === "zero")
            return qsTr("Conservazione zero")
        if (value.mode === "undeclared")
            return qsTr("Non dichiarato")
        if (value.days === 1)
            return qsTr("Senza conservazione zero (fino a 1 giorno)")
        if (typeof value.days === "number" && value.days > 1)
            return qsTr("Senza conservazione zero (fino a %1 giorni)").arg(value.days)
        return qsTr("Senza conservazione zero")
    }

    visible: words.length > 0
    implicitWidth: words.length > 0 ? shield.width + caption.implicitWidth + 17 : 0
    implicitHeight: Math.max(20, caption.implicitHeight + 6)
    radius: height / 2
    color: Qt.rgba(ink.r, ink.g, ink.b, 0.10)
    border.width: 1
    border.color: ink
    Accessible.role: Accessible.StaticText
    Accessible.name: words

    KIcon {
        id: shield
        objectName: "retentionShield"
        name: label.iconName
        ink: label.ink
        strokeWidth: 2
        width: label.textSize + 3; height: width
        anchors.left: parent.left; anchors.leftMargin: 6
        anchors.verticalCenter: parent.verticalCenter
    }
    Text {
        id: caption
        objectName: "retentionWords"
        anchors.left: shield.right; anchors.leftMargin: 4
        anchors.right: parent.right; anchors.rightMargin: 7
        anchors.verticalCenter: parent.verticalCenter
        text: label.words
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: label.ink
        font.family: appearance.uiFont.family
        font.pixelSize: label.textSize
        font.weight: Font.Medium
    }
}
