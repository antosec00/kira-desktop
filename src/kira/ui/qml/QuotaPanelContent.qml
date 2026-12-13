import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Kira Cloud's quota of the month and Kira Eco today as two bars, with the renewal date and
// the quota's protection. In the composer's popup and in the Kira Cloud pane. Percentages
// only, never amounts: the budget behind them stays on the service.
ColumnLayout {
    id: panel
    objectName: "quotaPanel"
    // In the Kira Cloud pane: no heading of its own, and a word about the notices.
    property bool inPane: false
    // What this chat took so far ("0,4% della quota"), shown in the composer's popup.
    property string chatShare: ""
    signal modelsRequested()
    readonly property string renews: kiraCloudAccount.renewsText
    readonly property real month: kiraCloudAccount.monthUsedPct
    readonly property real eco: kiraCloudAccount.ecoUsedPct
    spacing: 14

    RowLayout {
        visible: !panel.inPane
        Layout.fillWidth: true
        spacing: 8
        Text {
            objectName: "quotaPanelTitle"
            Layout.fillWidth: true
            text: qsTr("Quota di %1").arg(kiraCloudAccount.planName)
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: appearance.colors.text
            font.family: appearance.uiFont.family
            font.pixelSize: appearance.uiFont.pixelSize + 1
            font.weight: Font.DemiBold
        }
        Text {
            visible: panel.renews.length > 0
            text: qsTr("si rinnova il %1").arg(panel.renews)
            textFormat: Text.PlainText
            color: appearance.colors.muted
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
        }
    }
    QuotaMeter {
        objectName: "quotaMonthMeter"
        Layout.fillWidth: true
        title: qsTr("Quota del mese")
        used: panel.month
        warnAt: kiraCloudAccount.warnAtPct
        summary: kiraCloudAccount.monthExhausted
            ? (panel.renews.length > 0 ? qsTr("Finita: gli altri modelli di Kira Cloud riprendono il %1").arg(panel.renews)
                                       : qsTr("Finita: gli altri modelli di Kira Cloud riprendono con la quota nuova"))
            : panel.renews.length > 0 ? qsTr("Hai usato il %1% · si rinnova il %2").arg(Math.round(panel.month)).arg(panel.renews)
            : qsTr("Hai usato il %1%").arg(Math.round(panel.month))
        note: qsTr("Vale per tutti i modelli di Kira Cloud. Ogni modello consuma in modo diverso: lo vedi nella scelta del modello.")
    }
    QuotaMeter {
        objectName: "quotaEcoMeter"
        Layout.fillWidth: true
        eco: true
        title: qsTr("Kira Eco oggi")
        used: panel.eco
        summary: kiraCloudAccount.ecoExhausted
            ? (kiraCloudAccount.ecoOverflowActive ? qsTr("Finito per oggi · fino a domani continua con la quota del mese")
                                                  : qsTr("Finito per oggi · riparte domani"))
            : qsTr("Hai usato il %1% · riparte domani").arg(Math.round(panel.eco))
        note: kiraCloudAccount.ecoNewChats > 0 && kiraCloudAccount.ecoOngoingChats > 0
            ? qsTr("Uso libero ogni giorno, fino a circa %1 chat nuove oppure %2 messaggi in una chat che continua. Finito quello di oggi, Kira ti chiede se continuare con la quota del mese.").arg(kformat.usageCount(kiraCloudAccount.ecoNewChats)).arg(kformat.usageCount(kiraCloudAccount.ecoOngoingChats))
            : qsTr("Uso libero ogni giorno, fino a un limite. Finito quello di oggi, Kira ti chiede se continuare con la quota del mese.")
    }
    Text {
        Layout.fillWidth: true
        text: qsTr("Testi lunghi, file, immagini e agente consumano di più.")
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.textSecondary
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
    }
    Text {
        objectName: "quotaChatShare"
        Layout.fillWidth: true
        visible: panel.chatShare.length > 0
        text: qsTr("Questa chat: %1").arg(panel.chatShare)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.textSecondary
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 7
        KIcon {
            name: kiraCloudAccount.protectionTriggered ? "shield-alert" : kiraCloudAccount.protectionEnabled ? "shield-check" : "shield-question"
            ink: kiraCloudAccount.protectionTriggered ? appearance.colors.warning : kiraCloudAccount.protectionEnabled ? appearance.colors.success : appearance.colors.muted
            strokeWidth: 2; Layout.preferredWidth: 14; Layout.preferredHeight: 14; Layout.alignment: Qt.AlignTop; Layout.topMargin: 1
        }
        Text {
            objectName: "quotaProtectionText"
            Layout.fillWidth: true
            text: !kiraCloudAccount.protectionEnabled ? qsTr("Protezione della quota disattivata: si riattiva dalla Console.")
                : kiraCloudAccount.protectionTriggered ? qsTr("Protezione della quota: oggi hai usato il %1% della quota del mese, il massimo per un giorno. Gli altri modelli di Kira Cloud riprendono domani. Si disattiva dalla Console.").arg(kiraCloudAccount.protectionPct)
                : qsTr("Protezione della quota: al massimo il %1% della quota del mese in un giorno. Si disattiva dalla Console.").arg(kiraCloudAccount.protectionPct)
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: kiraCloudAccount.protectionTriggered ? appearance.colors.warning : appearance.colors.muted
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
        }
    }
    RowLayout {
        visible: panel.inPane
        Layout.fillWidth: true
        spacing: 7
        Item { Layout.preferredWidth: 14; Layout.preferredHeight: 14 }
        Text {
            Layout.fillWidth: true
            text: qsTr("Avvisi nella chat: quando hai usato l'80% della quota del mese, quando finisce e quando finisce Kira Eco di oggi.")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: appearance.colors.muted
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
        }
    }
    RowLayout {
        visible: !panel.inPane
        Layout.fillWidth: true
        spacing: 8
        KButton { objectName: "quotaModelsButton"; text: qsTr("Consumo dei modelli"); iconName: "models"; subtle: true; leftAligned: true; implicitHeight: 32; cornerRadius: 16; onClicked: panel.modelsRequested() }
        KButton { objectName: "quotaConsoleButton"; text: qsTr("Console"); iconName: "external"; subtle: true; leftAligned: true; implicitHeight: 32; cornerRadius: 16; onClicked: kiraCloudAccount.openConsole() }
        Item { Layout.fillWidth: true }
    }
    KFormat { id: kformat }
}
