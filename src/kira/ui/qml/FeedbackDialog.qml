import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// «Aiuto → Invia feedback…»: write, then read the exact summary and confirm.
// Nothing is sent before «Conferma e invia»; the state lives in `feedback`.
Dialog {
    font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
    id: dialog
    objectName: "feedbackDialog"
    title: qsTr("Invia feedback")
    modal: true
    anchors.centerIn: parent
    width: Math.min(700, parent.width - 50)
    height: Math.min(740, parent.height - 50)
    padding: 18
    background: Rectangle { color: appearance.colors.surface; radius: 12; border.color: appearance.colors.border }
    onOpened: {
        feedback.opened()
        if (feedback.step === 1) messageArea.forceActiveFocus()
    }

    component SmallText: Text {
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.muted
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
    }
    component FieldLabel: Text {
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: appearance.colors.text
        font.family: appearance.uiFont.family
        font.pixelSize: appearance.uiFont.pixelSize
        font.bold: true
    }

    // Keep the editors in step with the controller (reset after a successful send).
    Connections {
        target: feedback
        function onChanged() {
            if (messageArea.text !== feedback.message) messageArea.text = feedback.message
            if (emailField.text !== feedback.email) emailField.text = feedback.email
        }
    }

    header: Item {
        implicitHeight: headerRow.implicitHeight + 28
        RowLayout {
            id: headerRow
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 18; anchors.rightMargin: 18
            spacing: 12
            Text {
                objectName: "feedbackTitle"
                text: dialog.title
                textFormat: Text.PlainText
                color: appearance.colors.textStrong
                font.family: appearance.uiFont.family
                font.pixelSize: appearance.uiFont.pixelSize + 2
                font.bold: true
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            Text {
                objectName: "feedbackStepLabel"
                text: feedback.step === 1 ? qsTr("1 di 2 · Scrivi") : qsTr("2 di 2 · Controlla cosa parte")
                textFormat: Text.PlainText
                color: appearance.colors.muted
                font.family: appearance.uiFont.family
                font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
            }
        }
        Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: appearance.colors.border }
    }

    StackLayout {
        anchors.fill: parent
        currentIndex: feedback.step === 2 ? 1 : 0

        // ------------------------------------------------------------ step 1
        ColumnLayout {
            spacing: 12
            ScrollView {
                id: writeScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth
                ColumnLayout {
                    width: writeScroll.availableWidth
                    spacing: 10
                    SmallText {
                        Layout.fillWidth: true
                        text: qsTr("Raccontaci un'idea, un problema o qualsiasi altra cosa: lo legge chi sviluppa Kira Desktop. Prima dell'invio vedrai esattamente cosa parte.")
                    }
                    FieldLabel { Layout.fillWidth: true; text: qsTr("Di che cosa si tratta?") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        KButton { objectName: "feedbackKindIdea"; text: qsTr("Idea"); checked: feedback.kind === "idea"; quietSelection: true; onClicked: feedback.setKind("idea"); Accessible.checkable: true }
                        KButton { objectName: "feedbackKindProblem"; text: qsTr("Problema"); checked: feedback.kind === "problem"; quietSelection: true; onClicked: feedback.setKind("problem"); Accessible.checkable: true }
                        KButton { objectName: "feedbackKindOther"; text: qsTr("Altro"); checked: feedback.kind === "other"; quietSelection: true; onClicked: feedback.setKind("other"); Accessible.checkable: true }
                    }
                    FieldLabel { Layout.fillWidth: true; text: qsTr("Messaggio") }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(110, appearance.uiFont.pixelSize * 8)
                        radius: 8
                        color: appearance.colors.background
                        border.color: messageArea.activeFocus ? appearance.colors.accent : appearance.colors.border
                        ScrollView {
                            id: messageScroll
                            anchors.fill: parent
                            anchors.margins: 2
                            clip: true
                            contentWidth: availableWidth
                            TextArea {
                                id: messageArea
                                objectName: "feedbackMessage"
                                width: messageScroll.availableWidth
                                // From the typed text only: since Qt 6.11.3 the placeholder wraps, and its
                                // height would bring up the scroll bar and narrow this width (binding loop).
                                implicitHeight: contentHeight + topPadding + bottomPadding
                                placeholderText: qsTr("Scrivi qui il tuo messaggio…")
                                textFormat: TextEdit.PlainText
                                wrapMode: TextEdit.Wrap
                                selectByMouse: true
                                font: appearance.uiFont
                                color: appearance.colors.text
                                background: null
                                Accessible.name: qsTr("Messaggio")
                                onTextChanged: feedback.setMessage(text)
                            }
                        }
                    }
                    Text {
                        objectName: "feedbackCounter"
                        Layout.alignment: Qt.AlignRight
                        text: feedback.counterText
                        textFormat: Text.PlainText
                        color: feedback.messageTooLong ? appearance.colors.danger : appearance.colors.muted
                        font.family: appearance.codeFont.family
                        font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        FieldLabel { text: qsTr("Email per la risposta") }
                        SmallText { Layout.fillWidth: true; text: qsTr("(facoltativa)") }
                    }
                    TextField {
                        id: emailField
                        objectName: "feedbackEmail"
                        Layout.fillWidth: true
                        selectByMouse: true
                        font: appearance.uiFont
                        inputMethodHints: Qt.ImhEmailCharactersOnly | Qt.ImhNoAutoUppercase
                        Accessible.name: qsTr("Email per la risposta (facoltativa)")
                        onTextChanged: feedback.setEmail(text)
                    }
                    SmallText {
                        objectName: "feedbackEmailError"
                        Layout.fillWidth: true
                        visible: !feedback.emailValid
                        text: qsTr("Controlla l'indirizzo email.")
                        color: appearance.colors.danger
                    }
                    SmallText {
                        Layout.fillWidth: true
                        text: qsTr("La usiamo solo per risponderti, da info@kiradesktop.com. Senza email il feedback resta anonimo.")
                    }
                    CheckBox {
                        id: attachBox
                        objectName: "feedbackAttachDetails"
                        Layout.fillWidth: true
                        text: qsTr("Allega dettagli tecnici")
                        checked: feedback.attachDetails
                        onClicked: feedback.setAttachDetails(checked)
                        font: appearance.uiFont
                        palette.windowText: appearance.colors.text
                        contentItem: Text { text: attachBox.text; font: attachBox.font; color: appearance.colors.text; wrapMode: Text.Wrap; leftPadding: attachBox.indicator.width + attachBox.spacing; verticalAlignment: Text.AlignVCenter }
                    }
                    SmallText {
                        Layout.fillWidth: true
                        Layout.leftMargin: attachBox.indicator.width + attachBox.spacing
                        text: qsTr("Diagnostica di Kira, provider e modello in uso, ultimo errore della chat e ID installazione. Aiutano a capire un problema; li vedrai nel riepilogo.")
                    }
                    Rectangle {
                        objectName: "feedbackInfoBox"
                        Layout.fillWidth: true
                        implicitHeight: infoColumn.implicitHeight + 20
                        radius: 8
                        color: appearance.colors.surfaceAlt
                        ColumnLayout {
                            id: infoColumn
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                            anchors.margins: 10
                            spacing: 4
                            SmallText {
                                objectName: "feedbackAlwaysIncluded"
                                Layout.fillWidth: true
                                color: appearance.colors.text
                                text: qsTr("Inclusi sempre: versione di Kira %1, sistema operativo (%2) e ID installazione, che senza dettagli tecnici il servizio conserva solo come impronta contro gli abusi.").arg(feedback.versionText).arg(feedback.osLabel)
                            }
                            SmallText {
                                Layout.fillWidth: true
                                text: qsTr("Non scrivere password o dati di altre persone. Conserviamo il feedback 90 giorni.")
                            }
                            KButton {
                                objectName: "feedbackPrivacyLink"
                                text: qsTr("Informativa privacy")
                                subtle: true
                                iconName: "external"
                                implicitHeight: 30
                                toolTipText: feedback.privacyUrl
                                onClicked: feedback.openPrivacy()
                            }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                KButton { objectName: "feedbackCancel"; text: qsTr("Annulla"); onClicked: dialog.close() }
                KButton {
                    objectName: "feedbackContinue"
                    text: feedback.preparing ? qsTr("Preparazione…") : qsTr("Continua")
                    primary: true
                    enabled: feedback.canContinue
                    onClicked: feedback.review()
                }
            }
        }

        // ------------------------------------------------------------ step 2
        ColumnLayout {
            spacing: 10
            SmallText {
                Layout.fillWidth: true
                text: qsTr("Questo è il testo esatto che verrà inviato al servizio di segnalazioni di Kira Desktop. Percorsi personali, token e chiavi sono già stati tolti, come le email nei dettagli tecnici: li vedi come [USER], [REDACTED] e [EMAIL].")
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 80
                radius: 10
                color: appearance.colors.codeBackground
                border.color: appearance.colors.border
                ScrollView {
                    id: previewScroll
                    anchors.fill: parent
                    anchors.margins: 10
                    clip: true
                    contentWidth: availableWidth
                    ReadText {
                        objectName: "feedbackPreviewText"
                        width: previewScroll.availableWidth
                        text: feedback.preview
                        color: appearance.colors.codeText
                        font.family: appearance.codeFont.family
                        font.styleName: appearance.codeFont.styleName
                        font.weight: appearance.codeFont.weight
                        font.italic: appearance.codeFont.italic
                        font.pixelSize: appearance.codeFont.pixelSize
                    }
                }
            }
            SmallText {
                objectName: "feedbackPreviewSize"
                Layout.fillWidth: true
                text: feedback.previewSizeText
            }
            Rectangle {
                objectName: "feedbackStatus"
                Layout.fillWidth: true
                visible: feedback.receiptCode.length > 0 || feedback.error.length > 0
                implicitHeight: statusText.implicitHeight + 16
                radius: 8
                color: feedback.receiptCode.length > 0 ? appearance.colors.successBackground : appearance.colors.dangerBackground
                ReadText {
                    id: statusText
                    objectName: "feedbackStatusText"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    anchors.margins: 8
                    color: feedback.receiptCode.length > 0 ? appearance.colors.success : appearance.colors.danger
                    text: feedback.receiptCode.length > 0
                        ? qsTr("Grazie! Feedback ricevuto · Codice %1. Se hai lasciato l'email, ti rispondiamo da info@kiradesktop.com.").arg(feedback.receiptCode)
                        : feedback.error
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                KButton { objectName: "feedbackBack"; text: qsTr("Indietro"); visible: feedback.receiptCode.length === 0; enabled: !feedback.sending; onClicked: feedback.back() }
                KButton { objectName: "feedbackCopyPreview"; text: qsTr("Copia"); subtle: true; enabled: feedback.preview.length > 0; onClicked: feedback.copyPreview() }
                Item { Layout.fillWidth: true }
                KButton { objectName: "feedbackCopyCode"; text: qsTr("Copia codice"); visible: feedback.receiptCode.length > 0; onClicked: feedback.copyCode() }
                KButton {
                    objectName: "feedbackCloseOrCancel"
                    text: feedback.receiptCode.length > 0 ? qsTr("Chiudi") : qsTr("Annulla")
                    onClicked: dialog.close()
                }
                KButton {
                    objectName: "feedbackConfirm"
                    visible: feedback.receiptCode.length === 0
                    primary: true
                    text: feedback.sending ? qsTr("Invio in corso…") : (feedback.error.length > 0 ? qsTr("Riprova") : qsTr("Conferma e invia"))
                    enabled: feedback.canSend
                    onClicked: feedback.send()
                }
            }
        }
    }
}
