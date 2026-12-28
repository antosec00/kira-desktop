import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Kira Cloud account: browser sign-in when disconnected, plan and credit when connected.
// An account the service counts by quota sees the quota's percentages instead of credit.
Rectangle {
    id: root
    property bool compact: false
    property bool showTokenLogin: false
    Layout.fillWidth: true
    implicitHeight: body.implicitHeight + 32
    radius: 12
    color: appearance.colors.surfaceAlt
    border.width: 1
    border.color: appearance.colors.border

    component CreditCard: Rectangle {
        id: card
        property string title: ""
        property string amountText: ""
        property string metaText: ""
        property real remainingPct: 0
        property color barColor: appearance.colors.accent
        Layout.fillWidth: true
        implicitHeight: cardColumn.implicitHeight + 22
        radius: 10
        color: appearance.colors.surface
        border.width: 1
        border.color: appearance.colors.border

        ColumnLayout {
            id: cardColumn
            anchors.fill: parent
            anchors.margins: 12
            spacing: 6

            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: card.title
                    color: appearance.colors.text
                    font.family: appearance.uiFont.family
                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                    font.bold: true
                    elide: Text.ElideRight
                }
                Text {
                    text: Math.round(card.remainingPct) + "%"
                    color: appearance.colors.muted
                    font.family: appearance.codeFont.family
                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
                    font.bold: true
                }
            }

            ReadText {
                Layout.fillWidth: true
                text: card.amountText
                color: appearance.colors.text
                font.bold: true
            }

            Rectangle {
                Layout.fillWidth: true
                height: 8
                radius: 4
                color: appearance.colors.surfaceAlt
                border.width: 1
                border.color: appearance.colors.border

                Rectangle {
                    width: Math.max(0, Math.min(parent.width, parent.width * (card.remainingPct / 100.0)))
                    height: parent.height
                    radius: 4
                    color: card.barColor
                }
            }

            ReadText {
                Layout.fillWidth: true
                visible: card.metaText.length > 0
                text: card.metaText
                color: appearance.colors.muted
            }
        }
    }

    ColumnLayout {
        id: body
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        GridLayout {
            id: heading
            Layout.fillWidth: true
            columns: root.width < 480 ? 1 : 2
            columnSpacing: 10
            rowSpacing: 4

            ColumnLayout {
                Layout.fillWidth: true
                Layout.rowSpan: heading.columns === 2 && kiraCloudAccount.connected ? 2 : 1
                spacing: 3

                ReadText {
                    Layout.fillWidth: true
                    objectName: "kiraCloudPaneTitle"
                    text: kiraCloudAccount.paymentRequired ? qsTr("Kira Cloud") : kiraCloudAccount.quotaActive ? qsTr("Kira Cloud · Account e quota del mese") : qsTr("Kira Cloud · Account e credito AI")
                    color: appearance.colors.text
                    font.bold: true
                }

                ReadText {
                    Layout.fillWidth: true
                    visible: !kiraCloudAccount.paymentRequired
                    text: qsTr("I modelli AI inclusi nel tuo piano Kira, pronti all'uso con tutti gli strumenti di Kira Desktop. Nessuna chiave da configurare.")
                    color: appearance.colors.muted
                }

                ReadText {
                    objectName: "kiraCloudCatalogUpdatedAt"
                    Layout.fillWidth: true
                    visible: kiraCloudAccount.connected && workspace.cloudCatalogUpdatedAt.length > 0
                    text: qsTr("Ultimo aggiornamento del catalogo: %1").arg(workspace.cloudCatalogUpdatedAt)
                    color: appearance.colors.muted
                }

                ReadText {
                    objectName: "kiraCloudStaleCatalog"
                    Layout.fillWidth: true
                    visible: kiraCloudAccount.connected && workspace.cloudCatalogStale
                    text: qsTr("Impossibile aggiornare il catalogo. Sono visibili gli ultimi modelli disponibili.")
                    color: appearance.colors.warning
                }
            }

            Rectangle {
                Layout.alignment: heading.columns === 2 ? Qt.AlignRight : Qt.AlignLeft
                visible: kiraCloudAccount.connected
                readonly property bool fine: kiraCloudAccount.quotaActive ? !kiraCloudAccount.monthExhausted : kiraCloudAccount.totalAvailable > 0
                radius: 8
                color: fine ? Qt.rgba(0.18, 0.72, 0.45, 0.16) : Qt.rgba(0.92, 0.62, 0.18, 0.18)
                border.width: 1
                border.color: fine ? Qt.rgba(0.18, 0.72, 0.45, 0.45) : Qt.rgba(0.92, 0.62, 0.18, 0.45)
                implicitWidth: badgeLabel.implicitWidth + 18
                implicitHeight: badgeLabel.implicitHeight + 10

                Text {
                    id: badgeLabel
                    objectName: "kiraCloudPlanBadge"
                    anchors.centerIn: parent
                    text: kiraCloudAccount.planName
                    color: appearance.colors.text
                    font.family: appearance.uiFont.family
                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                    font.bold: true
                }
            }

            KButton {
                objectName: "kiraCloudServiceStatusBtn"
                Layout.alignment: heading.columns === 2 ? Qt.AlignRight : Qt.AlignLeft
                enabled: !kiraCloudAccount.statusOpening
                text: qsTr("Stato del servizio")
                iconName: "external"
                iconSize: 15
                subtle: true
                leftAligned: true
                tint: kiraCloudAccount.connected && workspace.cloudCatalogStale ? appearance.colors.warning : appearance.colors.accent
                Accessible.name: qsTr("Apri lo stato di Kira Cloud nel browser")
                toolTipText: Accessible.name
                onClicked: kiraCloudAccount.openStatus()
            }
        }

        ReadText {
            objectName: "kiraCloudServiceStatusError"
            Layout.fillWidth: true
            visible: kiraCloudAccount.statusLinkError.length > 0
            text: kiraCloudAccount.statusLinkError
            color: appearance.colors.warning
        }

        // ---------------------------------------------------------------- signed out
        ColumnLayout {
            Layout.fillWidth: true
            visible: !kiraCloudAccount.connected
            spacing: 10

            ReadText {
                Layout.fillWidth: true
                visible: kiraCloudAccount.sessionExpired
                text: qsTr("La sessione Kira Cloud non è più valida. Accedi di nuovo per continuare.")
                color: appearance.colors.warning
            }

            // Signing in turns Kira Cloud on: said before the click, not discovered after it.
            ReadText {
                objectName: "kiraCloudOffHint"
                Layout.fillWidth: true
                visible: workspace.providersKnown && (workspace.enabledBackends || []).indexOf("kira_cloud") < 0
                text: qsTr("Kira Cloud è spento: quando accedi, Kira lo accende.")
                color: appearance.colors.text
            }

            ReadText {
                Layout.fillWidth: true
                text: kiraCloudAccount.browserOpenFailed
                    ? qsTr("Il browser non si è aperto: copia il link qui sotto e incollalo nel browser. Kira Desktop si collegherà da solo.")
                    : kiraCloudAccount.browserLoginPending
                    ? qsTr("Completa l'accesso nella pagina appena aperta nel browser: Kira Desktop si collegherà da solo.")
                    : qsTr("L'accesso avviene sul sito di Kira, nel tuo browser: qui non devi inserire alcuna password.")
                color: kiraCloudAccount.browserOpenFailed ? appearance.colors.warning
                    : kiraCloudAccount.browserLoginPending ? appearance.colors.accent : appearance.colors.muted
            }

            // The sign-in link to copy when no browser opened (WSL, no default
            // browser, company policy). It holds only this sign-in's short-lived code.
            Rectangle {
                objectName: "kiraCloudLoginLinkRow"
                Layout.fillWidth: true
                visible: kiraCloudAccount.browserLoginPending && kiraCloudAccount.browserLoginUrl.length > 0
                implicitHeight: loginLinkColumn.implicitHeight + 20
                radius: 8
                color: kiraCloudAccount.browserOpenFailed ? appearance.colors.warningBackground : "transparent"
                border.width: kiraCloudAccount.browserOpenFailed ? 2 : 1
                border.color: kiraCloudAccount.browserOpenFailed ? appearance.colors.warning : appearance.colors.border
                property bool highlighted: kiraCloudAccount.browserOpenFailed

                ColumnLayout {
                    id: loginLinkColumn
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 10
                    spacing: 6

                    ReadText {
                        Layout.fillWidth: true
                        text: qsTr("Il browser non si è aperto? Copia il link e incollalo nel browser:")
                        color: kiraCloudAccount.browserOpenFailed ? appearance.colors.text : appearance.colors.muted
                        font.bold: kiraCloudAccount.browserOpenFailed
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        TextField {
                            objectName: "kiraCloudLoginLinkField"
                            Layout.fillWidth: true
                            readOnly: true
                            selectByMouse: true
                            text: kiraCloudAccount.browserLoginUrl
                            font.family: appearance.codeFont.family
                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                            Accessible.name: qsTr("Link di accesso a Kira Cloud")
                        }

                        KButton {
                            objectName: "kiraCloudCopyLoginLinkBtn"
                            text: qsTr("Copia link")
                            primary: kiraCloudAccount.browserOpenFailed
                            onClicked: kiraCloudAccount.copyBrowserLoginUrl()
                        }
                    }
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 8

                KButton {
                    objectName: "kiraCloudBrowserLoginBtn"
                    primary: true
                    enabled: !kiraCloudAccount.busy && !kiraCloudAccount.browserLoginPending
                    text: kiraCloudAccount.browserLoginPending ? qsTr("In attesa del browser…") : qsTr("Accedi o registrati nel browser")
                    onClicked: kiraCloudAccount.startBrowserLogin()
                }

                KButton {
                    objectName: "kiraCloudCancelLoginBtn"
                    visible: kiraCloudAccount.browserLoginPending
                    subtle: true
                    text: qsTr("Annulla")
                    onClicked: kiraCloudAccount.cancelBrowserLogin()
                }

                KButton {
                    objectName: "kiraCloudTokenToggleBtn"
                    subtle: true
                    text: root.showTokenLogin ? qsTr("Nascondi accesso con token") : qsTr("Accedi con un token")
                    onClicked: root.showTokenLogin = !root.showTokenLogin
                }
            }

            RowLayout {
                Layout.fillWidth: true
                visible: root.showTokenLogin
                spacing: 8

                TextField {
                    id: tokenField
                    objectName: "kiraCloudTokenField"
                    Layout.fillWidth: true
                    selectByMouse: true
                    echoMode: TextInput.Password
                    placeholderText: qsTr("Token Kira Desktop dalla Console (kira_usr_…)")
                }

                KButton {
                    objectName: "kiraCloudTokenConnectBtn"
                    text: qsTr("Collega")
                    enabled: !kiraCloudAccount.busy && tokenField.text.trim().length > 0
                    onClicked: {
                        kiraCloudAccount.connectWithToken(tokenField.text)
                        tokenField.clear()
                    }
                }
            }
        }

        // ---------------------------------------------------------------- signed in
        ColumnLayout {
            Layout.fillWidth: true
            visible: kiraCloudAccount.connected
            spacing: 10

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: summaryRow.implicitHeight + 20
                radius: 10
                color: appearance.colors.surface
                border.width: 1
                border.color: appearance.colors.border

                RowLayout {
                    id: summaryRow
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 12

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3

                        ReadText {
                            Layout.fillWidth: true
                            text: kiraCloudAccount.userName.length > 0
                                ? (kiraCloudAccount.userName + " · " + kiraCloudAccount.userEmail)
                                : kiraCloudAccount.userEmail
                            color: appearance.colors.text
                            font.bold: true
                        }

                        ReadText {
                            Layout.fillWidth: true
                            visible: !kiraCloudAccount.paymentRequired && kiraCloudAccount.limitsText.length > 0
                            text: kiraCloudAccount.limitsText
                            color: appearance.colors.muted
                        }
                    }

                    ColumnLayout {
                        visible: !kiraCloudAccount.paymentRequired
                        spacing: 2
                        Layout.alignment: Qt.AlignRight

                        Text {
                            Layout.alignment: Qt.AlignRight
                            text: kiraCloudAccount.quotaActive ? qsTr("QUOTA DEL MESE") : qsTr("CREDITO DISPONIBILE")
                            color: appearance.colors.muted
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                            font.bold: true
                        }

                        Text {
                            objectName: "kiraCloudTotalAvailable"
                            Layout.alignment: Qt.AlignRight
                            text: kiraCloudAccount.quotaActive ? qsTr("%1% usata").arg(Math.round(kiraCloudAccount.monthUsedPct)) : kiraCloudAccount.totalAvailableText
                            color: kiraCloudAccount.quotaActive
                                ? (kiraCloudAccount.monthExhausted ? appearance.colors.danger : kiraCloudAccount.monthWarn ? appearance.colors.warning : appearance.colors.text)
                                : kiraCloudAccount.totalAvailable > 0 ? appearance.colors.text : appearance.colors.danger
                            font.family: appearance.codeFont.family
                            font.pixelSize: appearance.uiFont.pixelSize + 3
                            font.bold: true
                        }
                    }
                }
            }

            // Counted by quota: the month and today's Kira Eco as two bars, in place of the credit.
            Rectangle {
                objectName: "kiraCloudQuotaCard"
                Layout.fillWidth: true
                visible: kiraCloudAccount.quotaActive
                implicitHeight: quotaInPane.implicitHeight + 28
                radius: 10
                color: appearance.colors.surface
                border.width: 1
                border.color: appearance.colors.border
                QuotaPanelContent {
                    id: quotaInPane
                    inPane: true
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 14
                }
            }

            GridLayout {
                Layout.fillWidth: true
                visible: !kiraCloudAccount.paymentRequired && !kiraCloudAccount.quotaActive
                columns: root.compact || !kiraCloudAccount.hasExtraCredits ? 1 : 2
                rowSpacing: 10
                columnSpacing: 10

                CreditCard {
                    title: qsTr("CREDITO MENSILE DEL PIANO")
                    amountText: kiraCloudAccount.monthlyText
                    metaText: kiraCloudAccount.monthlyMetaText
                    remainingPct: kiraCloudAccount.monthlyRemainingPct
                }

                CreditCard {
                    visible: kiraCloudAccount.hasExtraCredits
                    title: qsTr("CREDITI EXTRA")
                    amountText: kiraCloudAccount.creditsText
                    metaText: qsTr("Si usano quando il credito mensile è esaurito. Non scadono.")
                    remainingPct: kiraCloudAccount.creditsRemainingPct
                    barColor: Qt.rgba(0.20, 0.78, 0.55, 0.90)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: kiraCloudAccount.paymentRequired || (kiraCloudAccount.totalAvailable <= 0.0 && !kiraCloudAccount.quotaActive)
                implicitHeight: zeroWarnText.implicitHeight + 18
                radius: 8
                color: Qt.rgba(0.92, 0.62, 0.18, 0.14)
                border.width: 1
                border.color: Qt.rgba(0.92, 0.62, 0.18, 0.45)

                ReadText {
                    id: zeroWarnText
                    anchors.fill: parent
                    anchors.margins: 9
                    text: kiraCloudAccount.paymentRequired ? kiraCloudAccount.chatFooterText : qsTr("Il tuo account è collegato ma non ha credito AI disponibile. Attiva o rinnova il piano dalla Console per usare i modelli Kira Cloud.")
                    color: appearance.colors.text
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 8

                KButton {
                    objectName: "kiraCloudRefreshBtn"
                    primary: true
                    enabled: !kiraCloudAccount.busy
                    text: kiraCloudAccount.busy ? qsTr("Aggiornamento…") : (kiraCloudAccount.quotaActive || kiraCloudAccount.paymentRequired) ? qsTr("Aggiorna i dati") : qsTr("Aggiorna credito")
                    onClicked: {
                        kiraCloudAccount.refresh()
                        workspace.refreshModels("kira_cloud")
                        accountUsage.refresh()
                    }
                }

                KButton {
                    objectName: "kiraCloudConsoleBtn"
                    enabled: !kiraCloudAccount.busy
                    text: qsTr("Gestisci il piano nella Console")
                    onClicked: kiraCloudAccount.openConsole()
                }

                KButton {
                    objectName: "kiraCloudLogoutBtn"
                    subtle: true
                    enabled: !kiraCloudAccount.busy
                    text: qsTr("Esci dall'account")
                    onClicked: kiraCloudAccount.logout()
                }
            }
        }

        ReadText {
            Layout.fillWidth: true
            visible: kiraCloudAccount.error.length > 0
            text: kiraCloudAccount.error
            color: appearance.colors.danger
        }
    }
}
