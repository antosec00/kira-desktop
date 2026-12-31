import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: pane
    required property string objectPrefix
    Layout.fillWidth: true
    implicitHeight: content.implicitHeight + 32
    radius: 12
    color: appearance.colors.surfaceAlt
    border.color: appearance.colors.border
    readonly property bool ready: workspace.connected && !openaiApiAccount.busy
    onVisibleChanged: if (!visible) apiKey.text = ""

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10
        ReadText {
            Layout.fillWidth: true
            text: qsTr("Chiave API OpenAI")
            font.bold: true
        }
        ReadText {
            Layout.fillWidth: true
            text: qsTr("OpenAI addebita le richieste al tuo progetto API. La fatturazione è separata dal piano ChatGPT e dal credito Kira Cloud.")
            color: appearance.colors.muted
        }
        TextField {
            id: apiKey
            objectName: pane.objectPrefix + "Key"
            Layout.fillWidth: true
            echoMode: TextInput.Password
            inputMethodHints: Qt.ImhHiddenText | Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
            selectByMouse: true
            placeholderText: openaiApiAccount.saved ? qsTr("Inserisci una nuova chiave per sostituire quella salvata") : qsTr("Chiave API OpenAI")
            Accessible.name: qsTr("Chiave API OpenAI")
            onAccepted: if (save.enabled) save.clicked()
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            KButton {
                id: save
                objectName: pane.objectPrefix + "Save"
                text: qsTr("Salva chiave")
                primary: true
                enabled: pane.ready && apiKey.text.trim().length > 0
                onClicked: {
                    openaiApiAccount.saveKey(apiKey.text)
                    apiKey.text = ""
                }
            }
            KButton {
                objectName: pane.objectPrefix + "Check"
                text: qsTr("Verifica connessione")
                enabled: pane.ready && openaiApiAccount.configured && apiKey.text.length === 0
                toolTipText: qsTr("Verifica l’accesso al catalogo senza inviare messaggi.")
                onClicked: openaiApiAccount.check()
            }
            KButton {
                objectName: pane.objectPrefix + "Remove"
                text: qsTr("Rimuovi chiave salvata")
                visible: openaiApiAccount.saved
                enabled: pane.ready
                onClicked: {
                    apiKey.text = ""
                    openaiApiAccount.removeKey()
                }
            }
        }
        ReadText {
            objectName: pane.objectPrefix + "Status"
            Layout.fillWidth: true
            text: openaiApiAccount.statusText
            color: openaiApiAccount.failed ? appearance.colors.danger : appearance.colors.textSecondary
        }
        RowLayout {
            visible: pane.objectPrefix === "openaiApi"
            Layout.fillWidth: true
            ReadText {
                Layout.fillWidth: true
                color: appearance.colors.muted
                text: qsTr("Stima facoltativa in euro. Inserisci il valore di 1 USD in EUR o lascia vuoto per usare i dollari. I budget restano in USD.")
            }
            TextField {
                id: exchange
                objectName: "openaiApiExchange"
                Accessible.name: qsTr("Euro per 1 USD")
                Layout.preferredWidth: 132
                text: workspace.uiPreferences.openai_api_eur_per_usd > 0
                      ? Number(workspace.uiPreferences.openai_api_eur_per_usd).toLocaleString(Qt.locale(localization.language), "f", 4) : ""
                placeholderText: qsTr("Euro per 1 USD")
                inputMethodHints: Qt.ImhFormattedNumbersOnly
                validator: RegularExpressionValidator { regularExpression: /([0-9]{1,2}([.,][0-9]{0,4})?)?/ }
                onEditingFinished: {
                    const value = Number(text.trim().replace(",", "."))
                    if (acceptableInput && isFinite(value))
                        workspace.setUiPreference("openai_api_eur_per_usd", value)
                }
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            KButton {
                objectName: pane.objectPrefix + "KeysLink"
                text: qsTr("Gestisci chiavi")
                subtle: true
                iconName: "external"
                onClicked: Qt.openUrlExternally("https://platform.openai.com/api-keys")
            }
            KButton {
                objectName: pane.objectPrefix + "UsageLink"
                text: qsTr("Consumi OpenAI")
                subtle: true
                iconName: "external"
                onClicked: Qt.openUrlExternally("https://platform.openai.com/usage")
            }
        }
    }
}
