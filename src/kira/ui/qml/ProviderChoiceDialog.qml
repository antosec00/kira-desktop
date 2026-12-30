import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The first start: every provider is off until the person turns one on. Kira shows what
// its local check found, three providers to start with and every other provider. Turning
// a provider on or off uses the Hub's own method (workspace.setProviderEnabled).
Dialog {
    id: dialog
    objectName: "providerChoiceDialog"
    font: appearance.uiFont
    modal: true; anchors.centerIn: parent
    padding: 0; topPadding: 0; bottomPadding: 0
    closePolicy: Popup.CloseOnEscape
    width: Math.min(1040, parent.width - 32)
    height: Math.min(content.implicitHeight + footer.implicitHeight + 2, parent.height - 32)
    readonly property bool wide: width >= 860
    readonly property bool firstStart: workspace.firstStartPending
    readonly property int enabledCount: (workspace.enabledBackends || []).length
    readonly property bool waiting: !workspace.providersKnown
    readonly property string mutedNote: waiting ? qsTr("Avvio del servizio…") : ""
    // "Inizia" opens Models on the first provider that still asks for access, a key or a server.
    signal setupRequested(string backend)
    signal chatRequested()
    title: qsTr("Scegli i provider")
    header: Item {}

    // Keyboard: Tab moves through the cards, Space or Enter turns one on, Esc is «Salta per ora».
    onOpened: {
        scroller.contentItem.contentY = 0
        providerChoice.check();
        (startButton.enabled ? startButton : skipButton).forceActiveFocus()
    }
    background: Rectangle { color: appearance.colors.surface; radius: 16; border.color: appearance.colors.border }

    // Tab can reach a control outside the clipped viewport. Include the provider
    // name and description whenever the whole card fits.
    function reveal(control, card) {
        const view = scroller.contentItem
        const target = card.height + 16 <= view.height ? card : control
        const top = target.mapToItem(view, 0, 0).y
        const bottom = top + target.height
        const delta = top < 8 ? top - 8 : Math.max(0, bottom + 8 - view.height)
        if (delta !== 0)
            view.contentY = Math.max(0, Math.min(view.contentHeight - view.height, view.contentY + delta))
    }

    function toggle(backend, on) {
        workspace.setProviderEnabled(backend, on)
    }
    function begin() {
        const target = providerChoice.setupTarget()
        dialog.close()
        if (target.length > 0) dialog.setupRequested(target)
        else dialog.chatRequested()
    }

    component Caption: Text {
        textFormat: Text.PlainText
        color: appearance.colors.muted
        font.family: appearance.uiFont.family
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
        font.letterSpacing: 0.8
        Accessible.role: Accessible.Heading
    }
    component Toggle: Switch {
        id: toggle
        implicitWidth: 52
        implicitHeight: 36
        enabled: !dialog.waiting
        Keys.onReturnPressed: { toggle.toggle(); toggle.toggled() }
        Keys.onEnterPressed: { toggle.toggle(); toggle.toggled() }
        indicator: Rectangle {
            x: toggle.leftPadding
            y: (toggle.height - height) / 2
            implicitWidth: 42; implicitHeight: 24
            radius: 12
            color: toggle.checked ? appearance.colors.accent : appearance.colors.surfaceAlt
            border.width: toggle.visualFocus ? 2 : 1
            border.color: toggle.visualFocus ? appearance.colors.accent : toggle.checked ? appearance.colors.accent : appearance.colors.border
            Rectangle {
                x: toggle.checked ? parent.width - width - 4 : 4
                anchors.verticalCenter: parent.verticalCenter
                width: 16; height: 16; radius: 8
                color: toggle.checked ? appearance.colors.accentText : appearance.colors.muted
                Behavior on x { enabled: window.motionEnabled; NumberAnimation { duration: 120 } }
            }
        }
        HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
    }

    contentItem: ColumnLayout {
        spacing: 0
        ScrollView {
            id: scroller
            objectName: "providerChoiceScroll"
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true; contentWidth: availableWidth
            ColumnLayout {
                id: content
                width: scroller.availableWidth
                spacing: 0
                Item { implicitHeight: 24 }
                RowLayout {
                    Layout.leftMargin: 28; Layout.rightMargin: 28; spacing: 14
                    Image {
                        source: "image://kira-mascot/default"
                        sourceSize.width: Math.round(46 * Screen.devicePixelRatio); sourceSize.height: Math.round(46 * Screen.devicePixelRatio)
                        Layout.preferredWidth: 46; Layout.preferredHeight: 46
                        fillMode: Image.PreserveAspectFit; Accessible.ignored: true
                    }
                    Text {
                        objectName: "providerChoiceTitle"
                        text: dialog.firstStart || dialog.enabledCount === 0 ? qsTr("Benvenuto in Kira") : qsTr("Scegli i provider")
                        textFormat: Text.PlainText; color: appearance.colors.textStrong
                        font.family: appearance.uiFont.family; font.bold: true; font.pixelSize: appearance.uiFont.pixelSize + 9
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        Accessible.role: Accessible.Heading
                    }
                }
                Text {
                    objectName: "providerChoiceIntro"
                    Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28; Layout.topMargin: 10
                    text: qsTr("Ho controllato il computer solo in locale per consigliarti da dove partire: questi dati non escono dal PC.")
                        + " " + (dialog.enabledCount === 0 ? qsTr("I provider sono tutti spenti finché non ne accendi uno.")
                                                           : qsTr("Accendi solo i provider che vuoi usare: quelli spenti non vengono mai contattati."))
                    textFormat: Text.PlainText; wrapMode: Text.Wrap; color: appearance.colors.textSecondary
                }
                // What the check found.
                Rectangle {
                    Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28; Layout.topMargin: 14
                    implicitHeight: machineGrid.implicitHeight
                    radius: 12; color: appearance.colors.surfaceAlt; border.color: appearance.colors.border
                    GridLayout {
                        id: machineGrid
                        anchors.left: parent.left; anchors.right: parent.right
                        columns: dialog.wide ? 3 : 1; columnSpacing: 0; rowSpacing: 0
                        Repeater {
                            model: [
                                { "label": qsTr("SCHEDA VIDEO"), "value": providerChoice.machine.gpu, "name": "providerChoiceGpu" },
                                { "label": qsTr("MEMORIA"), "value": providerChoice.machine.ram, "name": "providerChoiceRam" },
                                { "label": qsTr("OLLAMA"), "value": providerChoice.machine.ollama, "name": "providerChoiceOllama" }
                            ]
                            delegate: ColumnLayout {
                                required property var modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 1
                                Layout.margins: 12; Layout.leftMargin: 16; spacing: 2
                                Accessible.role: Accessible.StaticText
                                Accessible.name: modelData.label + ": " + modelData.value
                                Caption { text: modelData.label }
                                Text {
                                    objectName: modelData.name
                                    text: modelData.value; textFormat: Text.PlainText; color: appearance.colors.text
                                    Layout.fillWidth: true; wrapMode: Text.Wrap
                                }
                            }
                        }
                    }
                }
                Caption { text: qsTr("CONSIGLIATI PER TE"); Layout.leftMargin: 28; Layout.topMargin: 18 }
                Text {
                    objectName: "providerChoiceChecking"
                    visible: providerChoice.checking
                    text: qsTr("Controllo il computer…")
                    textFormat: Text.PlainText; color: appearance.colors.muted
                    Layout.leftMargin: 28; Layout.topMargin: 8
                }
                GridLayout {
                    objectName: "providerChoiceRecommended"
                    visible: !providerChoice.checking
                    Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28; Layout.topMargin: 9
                    columns: dialog.wide ? 3 : 2; columnSpacing: 10; rowSpacing: 10
                    Repeater {
                        model: providerChoice.recommended
                        delegate: Rectangle {
                            id: card
                            required property var modelData
                            objectName: "recommended_" + modelData.id
                            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.fillHeight: true
                            implicitHeight: cardColumn.implicitHeight + 34
                            radius: 14
                            color: modelData.on ? appearance.colors.accentSoft : appearance.colors.surface
                            border.width: modelData.on ? 2 : 1
                            border.color: modelData.on ? appearance.colors.accent : appearance.colors.border
                            Accessible.role: Accessible.Grouping
                            Accessible.name: modelData.name
                            ColumnLayout {
                                id: cardColumn
                                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                                anchors.margins: 17; spacing: 10
                                RowLayout {
                                    id: headingRow
                                    spacing: 8; Layout.fillWidth: true
                                    Text {
                                        text: card.modelData.name; textFormat: Text.PlainText; color: appearance.colors.textStrong
                                        font.family: appearance.uiFont.family; font.bold: true; font.pixelSize: appearance.uiFont.pixelSize + 3
                                        wrapMode: Text.Wrap
                                        Layout.maximumWidth: Math.max(0, cardColumn.width - (badge.visible ? badge.implicitWidth + headingRow.spacing : 0))
                                    }
                                    Rectangle {
                                        id: badge
                                        visible: card.modelData.badge.length > 0
                                        radius: height / 2; implicitHeight: badgeText.implicitHeight + 4; implicitWidth: badgeText.implicitWidth + 16
                                        color: card.modelData.id === "kira_cloud" ? appearance.colors.accentSoft : "transparent"
                                        border.color: card.modelData.id === "kira_cloud" ? appearance.colors.accent : appearance.colors.border
                                        Text {
                                            id: badgeText; anchors.centerIn: parent
                                            text: card.modelData.badge; textFormat: Text.PlainText
                                            color: card.modelData.id === "kira_cloud" ? appearance.colors.accent : appearance.colors.textSecondary
                                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                        }
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                                Text {
                                    text: card.modelData.text; textFormat: Text.PlainText; wrapMode: Text.Wrap
                                    color: appearance.colors.textSecondary; Layout.fillWidth: true
                                    font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 0.5)
                                }
                                Flow {
                                    Layout.fillWidth: true; spacing: 8
                                    KButton {
                                        objectName: "downloadOllamaButton"
                                        onVisualFocusChanged: if (visualFocus) dialog.reveal(this, card)
                                        visible: card.modelData.action === "download"
                                        text: qsTr("Scarica Ollama"); iconName: "external"
                                        toolTipText: qsTr("Apre ollama.com/download nel browser")
                                        Accessible.name: text
                                        onClicked: providerChoice.downloadOllama()
                                        Keys.onReturnPressed: clicked()
                                        Keys.onEnterPressed: clicked()
                                    }
                                    KButton {
                                        objectName: "recommendedToggle_" + card.modelData.id
                                        onVisualFocusChanged: if (visualFocus) dialog.reveal(this, card)
                                        enabled: !dialog.waiting
                                        text: card.modelData.on ? qsTr("Acceso ✓") : qsTr("Accendi")
                                        checkable: false
                                        tint: card.modelData.on ? appearance.colors.accent : "transparent"
                                        font.bold: card.modelData.on
                                        toolTipText: dialog.waiting ? qsTr("Avvio del servizio…")
                                            : card.modelData.on ? qsTr("Spegni %1").arg(card.modelData.name) : qsTr("Accendi %1").arg(card.modelData.name)
                                        Accessible.role: Accessible.CheckBox
                                        Accessible.checkable: true
                                        Accessible.checked: card.modelData.on
                                        Accessible.name: card.modelData.on ? qsTr("%1 acceso").arg(card.modelData.name) : qsTr("Accendi %1").arg(card.modelData.name)
                                        onClicked: dialog.toggle(card.modelData.id, !card.modelData.on)
                                        Keys.onReturnPressed: if (enabled) clicked()
                                        Keys.onEnterPressed: if (enabled) clicked()
                                    }
                                }
                            }
                        }
                    }
                }
                Caption { text: qsTr("TUTTI GLI ALTRI PROVIDER"); Layout.leftMargin: 28; Layout.topMargin: 18 }
                GridLayout {
                    objectName: "providerChoiceOthers"
                    Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28; Layout.topMargin: 9
                    // Two columns on small screens or at Windows scaling of 125–150 %: names stay on one line.
                    columns: dialog.width >= 980 && dialog.parent && dialog.parent.height >= 720 ? 4 : 2
                    columnSpacing: 10; rowSpacing: 10
                    Repeater {
                        model: providerChoice.others
                        delegate: Rectangle {
                            id: row
                            required property var modelData
                            objectName: "other_" + modelData.id
                            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.fillHeight: true
                            implicitHeight: Math.max(58, rowLayout.implicitHeight + 18)
                            radius: 10; color: "transparent"
                            border.color: modelData.on ? appearance.colors.accent : appearance.colors.border
                            RowLayout {
                                id: rowLayout
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 8
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 2
                                    Text {
                                        text: row.modelData.name; textFormat: Text.PlainText; wrapMode: Text.Wrap
                                        color: appearance.colors.textStrong; font.bold: true; Layout.fillWidth: true
                                    }
                                    Text {
                                        text: row.modelData.need; textFormat: Text.PlainText; wrapMode: Text.Wrap
                                        color: appearance.colors.muted; Layout.fillWidth: true
                                        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1.5)
                                    }
                                }
                                Toggle {
                                    objectName: "otherToggle_" + row.modelData.id
                                    onVisualFocusChanged: if (visualFocus) dialog.reveal(this, row)
                                    checked: row.modelData.on
                                    Accessible.name: row.modelData.name + ": " + row.modelData.need
                                    onToggled: { dialog.toggle(row.modelData.id, checked); checked = Qt.binding(function() { return row.modelData.on }) }
                                }
                            }
                        }
                    }
                }
                Item { implicitHeight: 18 }
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: appearance.colors.border }
        RowLayout {
            id: footer
            Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28; Layout.topMargin: 14; Layout.bottomMargin: 18
            spacing: 12
            Text {
                objectName: "providerChoiceWhere"
                Layout.fillWidth: true
                text: dialog.waiting ? qsTr("Avvio del servizio…")
                    : qsTr("Potrai cambiare idea quando vuoi in Modelli, con «Attiva provider» e «Disattiva provider».")
                textFormat: Text.PlainText; wrapMode: Text.Wrap; color: appearance.colors.textSecondary
            }
            KButton {
                id: skipButton
                objectName: "providerChoiceSkip"
                text: dialog.firstStart || dialog.enabledCount === 0 ? qsTr("Salta per ora") : qsTr("Chiudi")
                subtle: true
                toolTipText: "Esc"
                Accessible.name: text
                onClicked: dialog.close()
                Keys.onReturnPressed: dialog.close()
                Keys.onEnterPressed: dialog.close()
            }
            KButton {
                id: startButton
                objectName: "providerChoiceStart"
                text: qsTr("Inizia"); primary: true
                enabled: dialog.enabledCount > 0
                toolTipText: enabled ? qsTr("Inizia con i provider accesi") : qsTr("Accendi almeno un provider")
                Accessible.name: text
                Accessible.description: toolTipText
                onClicked: dialog.begin()
                Keys.onReturnPressed: if (enabled) dialog.begin()
                Keys.onEnterPressed: if (enabled) dialog.begin()
            }
        }
    }
}
