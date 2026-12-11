import QtQuick
import QtQuick.Controls

// How long whoever runs a Kira Cloud model may keep the data, in the gateway's own words:
// a shield whose sign tells the state (tick: zero retention, exclamation mark: kept for a
// while, question mark: not declared), then the words. A pill with a border on cards and in
// the editor's bar; plain on one line in lists and under the composer. Nothing shows, and no
// room is taken, when the catalog says nothing.
Rectangle {
    id: label
    objectName: "retentionLabel"
    // The model's data_retention as the catalog row carries it: {mode, days, label, labels}.
    property var retention: null
    // A pill with a border; false: shield and words on the line, with nothing around them.
    property bool pill: true
    // On a highlighted row the label takes the row's highlighted text colour.
    property bool emphasized: false
    property color emphasizedInk: appearance.colors.text
    // Hovering shows the words and the explanation, then this sentence if any.
    property bool explains: false
    // The shield alone in a round pill, for a really narrow place: the words stay in the
    // accessible name and, with `explains`, in the tooltip.
    property bool shieldOnly: false
    property string hint: ""
    readonly property string mode: retention && ["zero", "retained", "undeclared"].indexOf(retention.mode) >= 0
        ? retention.mode : ""
    readonly property string words: wordsFor(retention)
    readonly property string explanation: words.length > 0 ? explanationFor(retention) : ""
    // Narrower than its words: they end in an ellipsis, the shield and the explanation stay.
    readonly property bool shortened: !shieldOnly && caption.truncated
    readonly property string iconName: mode === "zero" ? "shield-check" : mode === "retained" ? "shield-alert"
        : "shield-question"
    // Not declared is a quiet grey: the secondary text grey, which stays readable on every
    // surface of the light themes, where the muted grey does not.
    readonly property color stateInk: mode === "zero" ? appearance.colors.success : mode === "retained"
        ? appearance.colors.warning : appearance.colors.textSecondary
    readonly property color ink: emphasized ? emphasizedInk : stateInk
    property int textSize: Math.max(9, appearance.uiFont.pixelSize - 2)
    readonly property int sidePadding: pill ? 6 : 0

    // The words for a data_retention value: the gateway's in the interface language, else the
    // label it gave. Kira adds none of its own. Also used for plain lists of models.
    function wordsFor(value) {
        if (!value || ["zero", "retained", "undeclared"].indexOf(value.mode) < 0)
            return ""
        const language = typeof localization !== "undefined" ? localization.language : ""
        const own = value.labels && typeof value.labels[language] === "string" ? value.labels[language].trim() : ""
        if (own.length > 0)
            return own
        return typeof value.label === "string" ? value.label.trim() : ""
    }

    // What the state means, in the words of the legend published on the site.
    function explanationFor(value) {
        if (!value)
            return ""
        if (value.mode === "zero")
            return qsTr("Kira Cloud manda le richieste di questo modello solo a server che non conservano testi, immagini e audio dopo la risposta.")
        if (value.mode === "undeclared")
            return qsTr("Chi esegue questo modello non dichiara pubblicamente se e per quanto conserva testi, immagini e audio.")
        if (value.mode !== "retained")
            return ""
        if (value.days === 1)
            return qsTr("Chi esegue questo modello può conservare testi, immagini e audio fino a 1 giorno, per esempio per i controlli contro gli abusi.")
        if (typeof value.days === "number" && value.days > 1)
            return qsTr("Chi esegue questo modello può conservare testi, immagini e audio fino a %1 giorni, per esempio per i controlli contro gli abusi.").arg(value.days)
        return qsTr("Chi esegue questo modello può conservare testi, immagini e audio per un periodo limitato, per esempio per i controlli contro gli abusi.")
    }

    visible: words.length > 0
    // Whole pixels: a layout that rounds the width down would otherwise cut the last letter.
    implicitWidth: words.length === 0 ? 0 : shieldOnly ? implicitHeight
        : Math.ceil(shield.width + caption.implicitWidth + 4 + sidePadding + (pill ? 7 : 0))
    implicitHeight: pill ? Math.max(20, caption.implicitHeight + 6) : Math.max(shield.height, caption.implicitHeight)
    radius: height / 2
    color: pill ? Qt.rgba(stateInk.r, stateInk.g, stateInk.b, 0.10) : "transparent"
    border.width: pill ? 1 : 0
    border.color: ink
    Accessible.role: Accessible.StaticText
    Accessible.name: words
    Accessible.description: hint.length > 0 && explanation.length > 0 ? explanation + " " + hint : explanation

    KIcon {
        id: shield
        objectName: "retentionShield"
        name: label.iconName
        ink: label.ink
        strokeWidth: 2
        width: label.textSize + 3; height: width
        anchors.left: parent.left; anchors.leftMargin: label.shieldOnly ? (label.width - width) / 2 : label.sidePadding
        anchors.verticalCenter: parent.verticalCenter
    }
    Text {
        id: caption
        objectName: "retentionWords"
        visible: !label.shieldOnly
        anchors.left: shield.right; anchors.leftMargin: 4
        anchors.right: parent.right; anchors.rightMargin: label.pill ? 7 : 0
        anchors.verticalCenter: parent.verticalCenter
        text: label.words
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: label.ink
        font.family: appearance.uiFont.family
        font.pixelSize: label.textSize
        font.weight: label.pill ? Font.Medium : Font.Normal
    }
    HoverHandler { id: hover; enabled: label.explains }
    ToolTip {
        id: tip
        objectName: "retentionTip"
        visible: label.explains && hover.hovered && label.words.length > 0
        delay: 300
        readonly property real lineWidth: Math.min(appearance.uiFont.pixelSize * 30,
            Math.max(titleLine.implicitWidth, bodyLine.implicitWidth, hintLine.visible ? hintLine.implicitWidth : 0) + 1)
        background: Rectangle { color: appearance.colors.surfaceAlt; border.color: appearance.colors.border; radius: 6 }
        contentItem: Column {
            spacing: 2
            Text {
                id: titleLine
                width: tip.lineWidth
                text: label.words
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                color: appearance.colors.text
                font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize - 1; font.weight: Font.DemiBold
            }
            Text {
                id: bodyLine
                objectName: "retentionTipExplanation"
                width: tip.lineWidth
                text: label.explanation
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                color: appearance.colors.text
                font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize - 1
            }
            Text {
                id: hintLine
                objectName: "retentionTipHint"
                visible: label.hint.length > 0
                width: tip.lineWidth
                text: label.hint
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                color: appearance.colors.textSecondary
                font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize - 1
            }
        }
    }
}
