import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The «Voce» bar under the message, shown when the chat's model is a voice model.
// It offers only the controls the catalog declares for that model; the message text
// is the text read aloud, and its cost is shown before it is sent.
Rectangle {
    id: bar
    objectName: "voiceBar"
    // The text area whose text is read aloud; expression tags are inserted into it.
    property var target: null
    readonly property int controlHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
    readonly property int smallFont: Math.max(10, appearance.uiFont.pixelSize - 1)
    // Re-read whenever the text or one of the choices changes (every choice notifies voice.changed).
    readonly property var estimate: {
        voice.active; voice.speed; voice.instructions; voice.dialogue; voice.selectedVoice
        return voice.estimate(target ? target.text : "")
    }
    visible: voice.active
    implicitHeight: visible ? content.implicitHeight + 14 : 0
    radius: 10
    color: appearance.colors.surface
    border.color: appearance.colors.border
    border.width: 1

    function insertTag(item) {
        if (!target) return
        if (item.insert.length > 0) {
            const position = target.cursorPosition
            target.insert(position, item.insert)
            target.cursorPosition = position + item.insert.length
        } else {
            // A paired tag wraps the selected words, or opens and closes around the cursor.
            const start = target.selectionStart, end = target.selectionEnd
            target.insert(end, item.close)
            target.insert(start, item.open)
            target.cursorPosition = start === end ? start + item.open.length : end + item.open.length + item.close.length
        }
        target.forceActiveFocus()
    }

    ColumnLayout {
        id: content
        anchors.fill: parent; anchors.margins: 7
        spacing: 6

        RowLayout {
            Layout.fillWidth: true; spacing: 6
            KIcon { name: "wave"; ink: appearance.colors.accent; width: 16; height: 16 }
            Text {
                objectName: "voiceBarTitle"
                text: qsTr("Voce")
                font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                color: appearance.colors.text; textFormat: Text.PlainText
            }
            Text {
                objectName: "voiceBarHint"
                Layout.fillWidth: true
                text: voice.promptMode ? qsTr("Descrivi l'audio da creare: voci, suoni, ambiente. Il testo non viene letto così com'è.") : voice.dialogue ? qsTr("Una battuta per riga: «A: …» e «B: …». Un'indicazione per la battuta va tra parentesi: «B (sorpreso): …».")
                                     : qsTr("Questo modello legge il tuo testo ad alta voce: non risponde e non usa strumenti.")
                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
                color: appearance.colors.muted; textFormat: Text.PlainText
                elide: Text.ElideRight
            }
            Rectangle {
                visible: voice.premium
                radius: 6; implicitHeight: 18; implicitWidth: premiumLabel.implicitWidth + 12
                color: Qt.rgba(appearance.colors.warning.r, appearance.colors.warning.g, appearance.colors.warning.b, 0.16)
                Text {
                    id: premiumLabel; anchors.centerIn: parent
                    text: qsTr("Premium"); textFormat: Text.PlainText
                    font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3); font.bold: true
                    color: appearance.colors.warning
                }
            }
        }

        Flow {
            Layout.fillWidth: true; spacing: 6
            KComboBox {
                objectName: "voiceFilterChoice"
                chip: true; visible: voice.showVoice && voice.voiceFilters.length > 0
                width: 150; height: bar.controlHeight
                model: voice.voiceFilters; textRole: "label"; valueRole: "code"
                currentIndex: { const rows = voice.voiceFilters; for (let i = 0; i < rows.length; i++) if (rows[i].code === voice.voiceFilter) return i; return 0 }
                onActivated: voice.setVoiceFilter(currentValue)
                Accessible.name: qsTr("Lingua delle voci")
            }
            Text {
                visible: voice.dialogue
                height: bar.controlHeight; verticalAlignment: Text.AlignVCenter
                text: "A"; font.bold: true; font.pixelSize: bar.smallFont; color: appearance.colors.muted; textFormat: Text.PlainText
            }
            KComboBox {
                objectName: "voiceChoice"
                chip: true; visible: voice.showVoice
                width: Math.min(340, Math.max(220, bar.width * 0.34)); height: bar.controlHeight
                model: voice.voices; textRole: "label"; valueRole: "id"
                currentIndex: { const rows = voice.voices; for (let i = 0; i < rows.length; i++) if (rows[i].id === voice.selectedVoice) return i; return -1 }
                displayText: currentIndex < 0 ? qsTr("Voce predefinita") : currentText
                onActivated: voice.setVoice(currentValue)
                Accessible.name: qsTr("Voce")
            }
            Text {
                visible: voice.dialogue
                height: bar.controlHeight; verticalAlignment: Text.AlignVCenter
                text: "B"; font.bold: true; font.pixelSize: bar.smallFont; color: appearance.colors.muted; textFormat: Text.PlainText
            }
            KComboBox {
                objectName: "voiceChoiceB"
                chip: true; visible: voice.dialogue
                width: Math.min(340, Math.max(220, bar.width * 0.34)); height: bar.controlHeight
                model: voice.voices; textRole: "label"; valueRole: "id"
                currentIndex: { const rows = voice.voices; for (let i = 0; i < rows.length; i++) if (rows[i].id === voice.selectedVoiceB) return i; return -1 }
                onActivated: voice.setVoiceB(currentValue)
                Accessible.name: qsTr("Seconda voce del dialogo")
            }
            KComboBox {
                objectName: "voiceLanguageChoice"
                chip: true; visible: voice.languages.length > 0
                width: 160; height: bar.controlHeight
                model: voice.languages; textRole: "label"; valueRole: "code"
                currentIndex: { const rows = voice.languages; for (let i = 0; i < rows.length; i++) if (rows[i].code === voice.language) return i; return 0 }
                onActivated: voice.setLanguage(currentValue)
                Accessible.name: qsTr("Lingua del parlato")
            }
            Row {
                visible: voice.speedAvailable
                height: bar.controlHeight; spacing: 4
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Velocità"); textFormat: Text.PlainText
                    font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont; color: appearance.colors.muted
                }
                Slider {
                    objectName: "voiceSpeed"
                    anchors.verticalCenter: parent.verticalCenter
                    width: 110
                    from: voice.speedMin; to: voice.speedMax; stepSize: 0.05
                    value: voice.speed
                    onMoved: voice.setSpeed(value)
                    Accessible.name: qsTr("Velocità del parlato")
                }
                Text {
                    objectName: "voiceSpeedLabel"
                    anchors.verticalCenter: parent.verticalCenter
                    text: voice.speedLabel; textFormat: Text.PlainText
                    font.family: appearance.codeFont.family; font.pixelSize: bar.smallFont; color: appearance.colors.text
                }
            }
            KButton {
                objectName: "voiceExpressionsButton"
                visible: voice.tagsAvailable
                text: qsTr("Espressioni"); subtle: true
                implicitHeight: bar.controlHeight; cornerRadius: height / 2
                checked: expressions.visible; quietSelection: true
                toolTipText: qsTr("Inserisce nel testo le indicazioni che questo modello riconosce (emozioni, modo di dire, suoni, pause)")
                onClicked: expressions.visible ? expressions.close() : expressions.open()
            }
            KButton {
                objectName: "voiceDialogueButton"
                visible: voice.dialogueAvailable
                text: qsTr("Dialogo"); subtle: !voice.dialogue; quietSelection: true; checked: voice.dialogue
                implicitHeight: bar.controlHeight; cornerRadius: height / 2
                toolTipText: qsTr("Due voci che si alternano: scrivi le battute come «A: …» e «B: …»")
                onClicked: voice.setDialogue(!voice.dialogue)
            }
        }

        TextField {
            id: instructions
            objectName: "voiceInstructions"
            visible: voice.instructionsLimit > 0
            Layout.fillWidth: true; Layout.preferredHeight: bar.controlHeight
            topPadding: 0; bottomPadding: 0; leftPadding: 10; rightPadding: 10
            verticalAlignment: TextInput.AlignVCenter
            font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
            color: appearance.colors.text
            placeholderText: qsTr("Indicazioni di stile, facoltative: per esempio «tono calmo e caldo, ritmo lento»")
            placeholderTextColor: appearance.colors.muted
            selectByMouse: true; maximumLength: Math.max(1, voice.instructionsLimit)
            text: voice.instructions
            onTextEdited: voice.setInstructions(text)
            Accessible.name: qsTr("Indicazioni di stile")
            background: Rectangle {
                radius: 8; color: appearance.colors.surfaceAlt
                border.width: instructions.activeFocus ? 2 : 1
                border.color: instructions.activeFocus ? appearance.colors.accent : appearance.colors.border
            }
        }

        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text {
                objectName: "voiceCharacters"
                text: bar.estimate.counter || ""
                font.family: appearance.codeFont.family; font.pixelSize: bar.smallFont
                color: bar.estimate.blocked && (bar.target && bar.target.text.trim().length > 0) ? appearance.colors.danger : appearance.colors.muted
                textFormat: Text.PlainText
            }
            Text {
                objectName: "voiceCost"
                visible: text.length > 0
                text: bar.estimate.cost ? qsTr("Costo stimato: %1").arg(bar.estimate.cost) : ""
                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont; font.weight: Font.DemiBold
                color: bar.estimate.confirm ? appearance.colors.warning : appearance.colors.text
                textFormat: Text.PlainText
            }
            Text {
                objectName: "voiceDuration"
                visible: text.length > 0
                text: bar.estimate.duration || ""
                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
                color: appearance.colors.muted; textFormat: Text.PlainText
            }
            Text {
                objectName: "voicePricingNotice"
                visible: voice.pricingNotice.length > 0
                Layout.fillWidth: true
                text: voice.pricingNotice
                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
                color: appearance.colors.warning; textFormat: Text.PlainText; elide: Text.ElideRight
            }
            Item { visible: voice.pricingNotice.length === 0; Layout.fillWidth: true }
        }
        Text {
            objectName: "voiceWarning"
            visible: text.length > 0
            Layout.fillWidth: true
            text: bar.estimate.warning || ""
            font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
            color: appearance.colors.danger; textFormat: Text.PlainText; wrapMode: Text.Wrap
        }
    }

    Popup {
        id: expressions
        objectName: "voiceExpressions"
        // Above the whole message card, so the text being edited stays visible.
        x: 0; y: -height - bar.y - 18
        width: bar.width
        padding: 10
        modal: false; dim: false; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        background: Rectangle { color: appearance.colors.surfaceRaised; radius: 12; border.color: appearance.colors.border }
        contentItem: ColumnLayout {
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Espressioni di %1").arg(voice.modelName)
                    font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                    color: appearance.colors.text; textFormat: Text.PlainText; elide: Text.ElideRight
                }
                KButton { iconName: "close"; subtle: true; implicitWidth: 26; implicitHeight: 26; onClicked: expressions.close(); Accessible.name: qsTr("Chiudi") }
            }
            Text {
                Layout.fillWidth: true
                text: [qsTr("Si inseriscono nel punto del cursore; quelle in coppia racchiudono il testo selezionato. Si pagano come caratteri."), voice.tagsNote].filter(function(part) { return part.length > 0 }).join(" ")
                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont
                color: appearance.colors.muted; textFormat: Text.PlainText; wrapMode: Text.Wrap
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(260, tagColumn.implicitHeight)
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ColumnLayout {
                    id: tagColumn
                    width: expressions.availableWidth - 12
                    spacing: 6
                    Repeater {
                        model: voice.tagGroups
                        delegate: ColumnLayout {
                            required property var modelData
                            Layout.fillWidth: true; spacing: 4
                            Text {
                                text: modelData.label
                                font.family: appearance.uiFont.family; font.pixelSize: bar.smallFont; font.bold: true
                                color: appearance.colors.muted; textFormat: Text.PlainText
                            }
                            Flow {
                                Layout.fillWidth: true; spacing: 4
                                Repeater {
                                    model: modelData.items
                                    delegate: KButton {
                                        required property var modelData
                                        objectName: "voiceTag_" + modelData.sample
                                        text: modelData.label; subtle: true
                                        implicitHeight: 24 + Math.max(0, appearance.uiFont.pixelSize - 13); cornerRadius: height / 2
                                        font.pixelSize: bar.smallFont
                                        toolTipText: modelData.sample
                                        onClicked: bar.insertTag(modelData)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
