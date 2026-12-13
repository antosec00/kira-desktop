import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A notice over the composer when Kira Cloud's quota needs attention: 80% of the month used,
// the month's quota over, the quota's protection reached today, today's Kira Eco over (Kira
// asks whether to go on with the month's quota), or both over. Shown only to accounts the
// service counts by quota; which one comes from kiraCloudAccount.noticeFor().
Rectangle {
    id: notice
    objectName: "quotaNotice"
    // The model of this chat: named when it stops.
    property string modelName: ""
    property string model: ""
    property bool active: true
    readonly property string kind: active ? (kiraCloudAccount.quotaRevision, kiraCloudAccount.noticeFor(model)) : ""
    readonly property string renews: kiraCloudAccount.renewsText
    readonly property bool calm: kind === "eco"
    readonly property bool ecoLeft: !kiraCloudAccount.ecoExhausted
    // "Passa a Kira Eco" only from another model.
    readonly property bool offerEco: ecoLeft && model !== kiraCloudAccount.ecoModel
    // Kira Local is offered only when it can answer here: on, with a model on disk.
    readonly property bool localReady: workspace.kiraLocalReady
    readonly property bool needsLocal: kind === "month" || kind === "eco_month"
    onNeedsLocalChanged: if (needsLocal) workspace.checkKiraLocal()
    Component.onCompleted: if (needsLocal) workspace.checkKiraLocal()
    readonly property color edge: calm ? appearance.colors.accent : appearance.colors.warning
    visible: kind.length > 0
    radius: 12
    color: calm ? appearance.colors.accentSoft : appearance.colors.warningBackground
    border.color: edge
    implicitHeight: noticeRow.implicitHeight + 22
    Accessible.role: Accessible.AlertMessage
    Accessible.name: title.text + " " + body.text

    // The notice's buttons: label, whether it leads, and what it does.
    readonly property var buttons: {
        const eco = { id: "eco", text: qsTr("Passa a Kira Eco") }
        const local = { id: "local", text: qsTr("Usa Kira Local (anteprima)") }
        switch (kind) {
        case "warn": return offerEco ? [eco] : []
        case "month": return (offerEco ? [eco] : []).concat(localReady ? [local] : [])
        case "protection": return offerEco ? [eco, { id: "console", text: qsTr("Apri la Console") }] : [{ id: "console", text: qsTr("Apri la Console") }]
        case "eco": return [{ id: "overflow", text: qsTr("Continua con la quota del mese") }, { id: "wait", text: qsTr("Aspetto domani") }]
        case "eco_month": return localReady ? [local] : []
        }
        return []
    }
    function act(id) {
        if (id === "eco") kiraCloudAccount.useEco()
        else if (id === "local") kiraCloudAccount.useKiraLocal()
        else if (id === "console") kiraCloudAccount.openConsole()
        else if (id === "overflow") kiraCloudAccount.allowEcoOverflow()
        else if (id === "wait") kiraCloudAccount.waitForEco()
    }

    RowLayout {
        id: noticeRow
        anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 14; anchors.rightMargin: 8; spacing: 12
        KIcon { name: notice.calm ? "usage" : "shield-alert"; ink: notice.edge; strokeWidth: 2; Layout.preferredWidth: 18; Layout.preferredHeight: 18; Layout.alignment: Qt.AlignTop; Layout.topMargin: 2 }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            Text {
                id: title
                objectName: "quotaNoticeTitle"
                Layout.fillWidth: true
                wrapMode: Text.Wrap; textFormat: Text.PlainText
                color: appearance.colors.text
                font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                text: notice.kind === "warn" ? (Math.round(kiraCloudAccount.warnAtPct) === 80 ? qsTr("Hai usato l'80% della quota del mese")
                                                                                           : qsTr("Hai usato il %1% della quota del mese").arg(Math.round(kiraCloudAccount.warnAtPct)))
                    : notice.kind === "month" ? qsTr("La quota del mese è finita")
                    : notice.kind === "protection" ? qsTr("Oggi la protezione della quota ha fermato Kira Cloud")
                    : notice.kind === "eco" ? qsTr("Kira Eco di oggi è finito")
                    : notice.kind === "eco_month" ? qsTr("Kira Eco di oggi è finito, e anche la quota del mese") : ""
            }
            Text {
                id: body
                objectName: "quotaNoticeBody"
                Layout.fillWidth: true
                wrapMode: Text.Wrap; textFormat: Text.PlainText
                color: appearance.colors.textSecondary
                font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                readonly property string who: notice.modelName || qsTr("Questo modello")
                text: notice.kind === "warn"
                    ? [notice.renews.length > 0 ? qsTr("Si rinnova il %1.").arg(notice.renews) : "",
                       qsTr("Testi lunghi, file, immagini e agente consumano di più."),
                       qsTr("Per le richieste semplici puoi passare a Kira Eco: ha un uso libero ogni giorno che non tocca la quota del mese.")].filter(function(part) { return part.length > 0 }).join(" ")
                    : notice.kind === "month"
                    ? (notice.renews.length > 0 ? qsTr("%1 e gli altri modelli di Kira Cloud si fermano fino al rinnovo, il %2.").arg(who).arg(notice.renews)
                                                : qsTr("%1 e gli altri modelli di Kira Cloud si fermano fino al rinnovo della quota.").arg(who))
                      + " " + (notice.ecoLeft
                               ? (notice.localReady ? qsTr("Restano Kira Eco, con il suo uso libero ogni giorno, e Kira Local (anteprima), che lavora sul tuo computer.")
                                                    : qsTr("Resta Kira Eco, con il suo uso libero ogni giorno."))
                               : (notice.localReady ? qsTr("Kira Eco riparte domani; intanto puoi usare Kira Local (anteprima), che lavora sul tuo computer.")
                                                    : qsTr("Kira Eco riparte domani.")))
                    : notice.kind === "protection"
                    ? qsTr("Oggi hai usato il %1% della quota del mese, il massimo per un giorno: gli altri modelli di Kira Cloud riprendono domani.").arg(kiraCloudAccount.protectionPct)
                      + " " + (notice.ecoLeft ? qsTr("Kira Eco resta disponibile con il suo uso libero di oggi.") : "")
                      + (notice.ecoLeft ? " " : "") + qsTr("La protezione si disattiva dalla Console.")
                    : notice.kind === "eco"
                    ? qsTr("Puoi continuare con Kira Eco consumando la quota del mese, di cui hai usato il %1%. Oppure aspetta domani, quando l'uso libero di Kira Eco riparte.").arg(Math.round(kiraCloudAccount.monthUsedPct))
                    : notice.kind === "eco_month"
                    ? (notice.renews.length > 0 ? qsTr("Kira Eco riparte domani; gli altri modelli di Kira Cloud il %1, con la quota nuova.").arg(notice.renews)
                                                : qsTr("Kira Eco riparte domani; gli altri modelli di Kira Cloud con la quota nuova."))
                      + (notice.localReady ? " " + qsTr("Intanto puoi usare Kira Local (anteprima), che lavora sul tuo computer.") : "")
                    : ""
            }
            Flow {
                Layout.fillWidth: true
                Layout.topMargin: 6
                spacing: 8
                Repeater {
                    model: notice.buttons
                    KButton {
                        required property var modelData
                        required property int index
                        objectName: "quotaNoticeButton_" + modelData.id
                        text: modelData.text
                        primary: index === 0
                        subtle: index > 0
                        enabled: !kiraCloudAccount.busy && !workspace.busy
                        implicitHeight: 32; cornerRadius: 16
                        onClicked: notice.act(modelData.id)
                    }
                }
            }
        }
        KButton {
            objectName: "quotaNoticeClose"
            visible: notice.kind === "warn"
            iconName: "close"; subtle: true
            implicitWidth: 30; implicitHeight: 30; cornerRadius: 15
            Accessible.name: qsTr("Chiudi l'avviso")
            toolTipText: qsTr("Chiudi l'avviso fino al prossimo mese")
            Layout.alignment: Qt.AlignTop
            onClicked: kiraCloudAccount.dismissWarning()
        }
    }
}
