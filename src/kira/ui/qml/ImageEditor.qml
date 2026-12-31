import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The picture editor: a page over the chat to change a picture in its original chat. It only shows
// imageEditor's state and forwards what the user does; every edit is a turn of the same chat.
FocusScope {
    id: page
    objectName: "imageEditorContent"
    readonly property var colors: appearance.colors
    // A smaller window shows the tools as icons (their names in tooltips).
    readonly property bool narrow: width < 1180
    readonly property bool short: height < 640
    readonly property int smallFont: Math.max(9, appearance.uiFont.pixelSize - 2)
    readonly property int controlHeight: Math.max(28, appearance.uiFont.pixelSize + 15)
    readonly property bool masking: imageEditor.tool === "select" || imageEditor.tool === "erase"
    readonly property color selectFill: appearance.colors.accent
    readonly property color selectLine: appearance.dark ? Qt.lighter(appearance.colors.accent, 1.25) : Qt.darker(appearance.colors.accent, 1.25)
    readonly property color eraseInk: appearance.colors.danger

    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Modifica immagine")

    function leave() {
        if (imageEditor.hasUnsentSelection) leaveDialog.open()
        else imageEditor.close()
    }
    Keys.onEscapePressed: function(event) { event.accepted = true; page.leave() }
    // Enter presses the focused button too, like Space.
    Keys.onPressed: function(event) {
        if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
            return
        const item = page.Window.activeFocusItem
        if (item && item !== textField && item.enabled && typeof item.click === "function") {
            item.click()
            event.accepted = true
        }
    }
    Component.onCompleted: if (visible) textField.forceActiveFocus()
    onVisibleChanged: if (visible) textField.forceActiveFocus()

    // Nothing under the page reacts while it is open.
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        hoverEnabled: true
        onWheel: function(wheel) { wheel.accepted = true }
    }
    Rectangle { anchors.fill: parent; color: page.colors.background }

    component SmallButton: KButton {
        implicitHeight: Math.max(28, appearance.uiFont.pixelSize + 15)
        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2) + 1
        cornerRadius: 8
    }
    // A border drawn with dashes: the zones the model fills and the place of the next version.
    component DashedFrame: Canvas {
        property color ink: appearance.colors.border
        property real radius: 8
        onInkChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.reset()
            c.strokeStyle = ink
            c.lineWidth = 1.5
            c.setLineDash([5, 4])
            c.beginPath()
            c.roundedRect(1, 1, width - 2, height - 2, radius, radius)
            c.stroke()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ------------------------------------------------------------------ the top bar
        Rectangle {
            id: topBar
            objectName: "imageEditorTopBar"
            Layout.fillWidth: true
            implicitHeight: Math.max(52, appearance.uiFont.pixelSize + 38)
            color: page.colors.background
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: page.colors.border }
            // What must stay whole: the way back, the model's name with its retention, Before and
            // After, Save a copy and the versions. The title goes first when they do not fit; the
            // retention keeps only its shield (words in the tooltip) when even that is not enough.
            readonly property real controlsWidth: barRow.anchors.leftMargin + barRow.anchors.rightMargin
                + backButton.implicitWidth + compareBox.implicitWidth + saveButton.implicitWidth
                + versionsToggle.implicitWidth + 4 * barRow.spacing
            readonly property real modelWidth: Math.ceil(modelName.implicitWidth) + modelContent.spacing
                + retentionChip.implicitWidth + modelPicker.chrome
            readonly property bool retentionWhole: !modelPicker.visible
                || controlsWidth + barRow.spacing + modelWidth <= width
            readonly property bool titleShown: retentionWhole
                && controlsWidth + 2 * barRow.spacing + modelWidth + titleWords.advanceWidth <= width
            TextMetrics { id: titleWords; font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize + 3; font.weight: Font.Bold; text: qsTr("Modifica immagine") }
            // Where the model list opens: from the picker to the end of the bar, so that names and
            // retentions stay whole.
            Item {
                id: modelListSpan
                x: barRow.x + modelPicker.x
                width: Math.max(0, topBar.width - x - barRow.anchors.rightMargin)
                height: 1
            }
            RowLayout {
                id: barRow
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 12
                spacing: 10
                KButton {
                    id: backButton
                    objectName: "imageEditorBack"
                    text: qsTr("Torna alla chat")
                    iconName: "back"
                    subtle: true
                    leftAligned: true
                    // The words, the arrow's 39 px and 10 px after them, plus the style's own padding.
                    implicitWidth: Math.ceil(backWords.advanceWidth) + 53 + leftPadding + rightPadding
                    Layout.minimumWidth: implicitWidth
                    implicitHeight: page.controlHeight + 4
                    TextMetrics { id: backWords; font: backButton.font; text: backButton.text }
                    Accessible.name: qsTr("Torna alla chat")
                    onClicked: page.leave()
                }
                Text {
                    objectName: "imageEditorTitle"
                    // Shown only with room to spare: the model and its retention come first.
                    visible: topBar.titleShown
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: qsTr("Modifica immagine")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: page.colors.textStrong
                    font.family: appearance.uiFont.family
                    font.pixelSize: appearance.uiFont.pixelSize + 3
                    font.weight: Font.Bold
                    Accessible.role: Accessible.Heading
                    Accessible.name: text
                }
                Item { visible: !topBar.titleShown; Layout.fillWidth: true }
                KComboBox {
                    id: modelPicker
                    objectName: "imageEditorModel"
                    visible: imageEditor.models.length > 0
                    // Around the name and the retention: their margin, the arrow and the style's padding.
                    readonly property real chrome: 16 + leftPadding + rightPadding
                    Layout.preferredWidth: Math.ceil(modelContent.implicitWidth) + chrome
                    Layout.maximumWidth: Math.max(160, topBar.width - topBar.controlsWidth - barRow.spacing)
                    Layout.minimumWidth: Math.min(Math.ceil(modelContent.implicitWidth) + chrome,
                        Math.max(130, topBar.width - topBar.controlsWidth - barRow.spacing))
                    implicitHeight: page.controlHeight + 6
                    model: imageEditor.models
                    textRole: "name"
                    valueRole: "id"
                    currentIndex: indexOfValue(imageEditor.model)
                    enabled: !imageEditor.busy
                    detailFor: function(row) { return row.canEdit ? "" : qsTr("Non modifica immagini") }
                    // How long each model's data may be kept, as in the chat's list: shield and words
                    // in one column, so they line up; the list opens from the picker to the bar's end.
                    trailingFor: function(row) { const item = row && row.modelData !== undefined ? row.modelData : row; return item && item.retention && item.retention.mode ? item.retention : null }
                    trailing: Component { RetentionLabel { pill: false; retention: parent ? parent.value : null; emphasized: !!parent && parent.emphasized; emphasizedInk: parent ? parent.highlightedInk : appearance.colors.text } }
                    trailingWidth: {
                        const rows = imageEditor.models
                        let widest = 0
                        for (let i = 0; i < rows.length; i++) {
                            const words = retentionWords.wordsFor(rows[i].retention)
                            if (words.length > 0) widest = Math.max(widest, retentionMetrics.advanceWidth(words))
                        }
                        return widest > 0 ? Math.ceil(widest) + retentionWords.textSize + 9 : 0
                    }
                    listSpan: trailingWidth > 0 ? modelListSpan : null
                    onActivated: imageEditor.setModel(currentValue)
                    Accessible.name: qsTr("Modello per la modifica: %1").arg(imageEditor.modelName)
                        + (retentionChip.words.length > 0 ? ", " + retentionChip.words : "")
                    contentItem: Item {
                        implicitWidth: modelContent.implicitWidth
                        implicitHeight: modelContent.implicitHeight
                        RowLayout {
                            id: modelContent
                            anchors.left: parent.left; anchors.leftMargin: 12
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 8
                            Text {
                                id: modelName
                                objectName: "imageEditorModelName"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 40
                                text: imageEditor.modelName
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: page.colors.text
                                font.family: appearance.uiFont.family
                                font.pixelSize: appearance.uiFont.pixelSize
                            }
                            RetentionLabel {
                                id: retentionChip
                                objectName: "imageEditorRetention"
                                retention: imageEditor.retention
                                // As under the chat's text field: hovering explains the words.
                                explains: true
                                visible: words.length > 0 && topBar.retentionWhole
                                Layout.maximumWidth: Math.max(60, modelPicker.width - 130)
                            }
                            // A really narrow window: the shield alone, with the same tooltip.
                            RetentionLabel {
                                id: retentionShield
                                objectName: "imageEditorRetentionShield"
                                retention: imageEditor.retention
                                shieldOnly: true
                                explains: true
                                visible: words.length > 0 && !topBar.retentionWhole
                            }
                        }
                    }
                }
                // Kept only to measure the words of the model list.
                RetentionLabel { id: retentionWords; visible: false; Layout.preferredWidth: 0 }
                FontMetrics { id: retentionMetrics; font.family: appearance.uiFont.family; font.pixelSize: retentionWords.textSize }
                Rectangle {
                    id: compareBox
                    objectName: "imageEditorCompare"
                    implicitWidth: compareRow.implicitWidth + 4
                    Layout.minimumWidth: implicitWidth
                    implicitHeight: page.controlHeight + 6
                    radius: 10
                    color: "transparent"
                    border.color: page.colors.border
                    Row {
                        id: compareRow
                        anchors.centerIn: parent
                        spacing: 0
                        KButton {
                            objectName: "imageEditorBefore"
                            text: qsTr("Prima")
                            subtle: true; quietSelection: true; cornerRadius: 8
                            implicitHeight: page.controlHeight + 2
                            checked: imageEditor.compare === "before"
                            enabled: imageEditor.canCompare
                            toolTipText: qsTr("La versione da cui è partita questa modifica")
                            Accessible.name: qsTr("Prima: la versione da cui è partita questa modifica")
                            onClicked: imageEditor.setCompare("before")
                        }
                        KButton {
                            objectName: "imageEditorAfter"
                            text: qsTr("Dopo")
                            subtle: true; quietSelection: true; cornerRadius: 8
                            implicitHeight: page.controlHeight + 2
                            checked: imageEditor.compare === "after"
                            Accessible.name: qsTr("Dopo: la versione scelta")
                            onClicked: imageEditor.setCompare("after")
                        }
                    }
                }
                KButton {
                    id: saveButton
                    objectName: "imageEditorSave"
                    text: qsTr("Salva una copia…")
                    implicitHeight: page.controlHeight + 6
                    Layout.minimumWidth: implicitWidth
                    enabled: imageEditor.source.previewUrl !== undefined && imageEditor.source.previewUrl.length > 0
                    onClicked: saveDialog.open()
                }
                KButton {
                    id: versionsToggle
                    objectName: "imageEditorVersionsToggle"
                    iconName: "panel-right"
                    implicitHeight: page.controlHeight + 6
                    implicitWidth: implicitHeight
                    Layout.minimumWidth: implicitWidth
                    subtle: true; quietSelection: true
                    checked: imageEditor.versionsVisible
                    toolTipText: imageEditor.versionsVisible ? qsTr("Nascondi le versioni") : qsTr("Mostra le versioni")
                    Accessible.name: toolTipText
                    onClicked: imageEditor.setVersionsVisible(!imageEditor.versionsVisible)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            // -------------------------------------------------------------- the tools
            Rectangle {
                objectName: "imageEditorTools"
                Layout.fillHeight: true
                Layout.preferredWidth: page.narrow ? 62 : 96
                color: page.colors.background
                Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: page.colors.border }
                Column {
                    anchors.fill: parent
                    anchors.margins: 8
                    anchors.topMargin: 14
                    anchors.rightMargin: 9
                    spacing: 6
                    Repeater {
                        model: imageEditor.tools
                        delegate: Button {
                            id: toolButton
                            required property var modelData
                            objectName: "imageEditorTool_" + modelData.id
                            width: parent.width
                            height: page.narrow ? 46 : 62
                            hoverEnabled: true
                            focusPolicy: Qt.StrongFocus
                            checked: modelData.selected
                            padding: 0
                            Accessible.role: Accessible.Button
                            Accessible.name: modelData.enabled ? modelData.label : modelData.label + ", " + modelData.reason
                            Accessible.checkable: true
                            Accessible.checked: modelData.selected
                            onClicked: imageEditor.selectTool(modelData.id)
                            Keys.onReturnPressed: imageEditor.selectTool(modelData.id)
                            Keys.onEnterPressed: imageEditor.selectTool(modelData.id)
                            HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                            KToolTip {
                                visible: toolButton.hovered && (page.narrow || !toolButton.modelData.enabled)
                                text: toolButton.modelData.enabled ? toolButton.modelData.label
                                    : toolButton.modelData.label + " — " + toolButton.modelData.reason
                            }
                            background: Rectangle {
                                radius: 10
                                readonly property color accent: page.colors.accent
                                color: toolButton.checked ? Qt.rgba(accent.r, accent.g, accent.b, 0.13)
                                    : toolButton.down ? page.colors.pressed : toolButton.hovered ? page.colors.hover : "transparent"
                                border.width: toolButton.visualFocus ? 2 : toolButton.checked ? 1 : 0
                                border.color: page.colors.accent
                            }
                            contentItem: Item {
                                Column {
                                    anchors.centerIn: parent
                                    spacing: 4
                                    KIcon {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        name: toolButton.modelData.icon
                                        width: 20; height: 20
                                        ink: !toolButton.modelData.enabled ? page.colors.disabledText
                                            : toolButton.checked ? page.colors.accent : page.colors.textSecondary
                                    }
                                    Text {
                                        visible: !page.narrow
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        width: Math.min(implicitWidth, toolButton.width - 6)
                                        text: toolButton.modelData.label
                                        textFormat: Text.PlainText
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideRight
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont
                                        color: !toolButton.modelData.enabled ? page.colors.disabledText
                                            : toolButton.checked ? page.colors.accent : page.colors.textSecondary
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // -------------------------------------------------------------- the stage
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                Rectangle {
                    id: optionsBar
                    objectName: "imageEditorOptions"
                    Layout.fillWidth: true
                    implicitHeight: Math.max(48, optionsRow.implicitHeight + 14)
                    color: page.colors.background
                    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: page.colors.border }
                    RowLayout {
                        id: optionsRow
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.leftMargin: 16; anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 10
                        Text {
                            visible: page.masking
                            text: qsTr("Pennello")
                            textFormat: Text.PlainText
                            color: page.colors.textSecondary
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                        }
                        Slider {
                            id: brushSlider
                            objectName: "imageEditorBrush"
                            visible: page.masking
                            Layout.preferredWidth: page.narrow ? 90 : 140
                            from: 6; to: 160; stepSize: 1
                            value: imageEditor.brushSize
                            enabled: !imageEditor.busy
                            onMoved: imageEditor.setBrushSize(Math.round(value))
                            Accessible.name: qsTr("Dimensione del pennello")
                        }
                        SmallButton {
                            objectName: "imageEditorEraser"
                            visible: page.masking
                            text: qsTr("Gomma")
                            quietSelection: true
                            checked: imageEditor.eraser
                            enabled: !imageEditor.busy
                            toolTipText: qsTr("Toglie dalla selezione le parti su cui passi")
                            Accessible.name: qsTr("Gomma: toglie dalla selezione le parti su cui passi")
                            onClicked: imageEditor.setEraser(!imageEditor.eraser)
                        }
                        SmallButton {
                            objectName: "imageEditorUndoStroke"
                            visible: page.masking
                            text: qsTr("Annulla tratto")
                            enabled: imageEditor.strokeCount > 0 && !imageEditor.busy
                            toolTipText: qsTr("Toglie l'ultimo tratto del pennello")
                            onClicked: imageEditor.undoStroke()
                        }
                        SmallButton {
                            objectName: "imageEditorClearSelection"
                            visible: page.masking
                            text: qsTr("Annulla selezione")
                            enabled: imageEditor.strokeCount > 0 && !imageEditor.busy
                            onClicked: imageEditor.clearSelection()
                        }
                        CheckBox {
                            id: keepComposition
                            objectName: "imageEditorKeepComposition"
                            visible: imageEditor.tool === "style"
                            text: qsTr("Mantieni la composizione")
                            checked: imageEditor.keepComposition
                            enabled: !imageEditor.busy
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                            onToggled: imageEditor.setKeepComposition(checked)
                            contentItem: Text {
                                text: keepComposition.text
                                textFormat: Text.PlainText
                                font: keepComposition.font
                                color: page.colors.text
                                leftPadding: keepComposition.indicator.width + keepComposition.spacing
                                verticalAlignment: Text.AlignVCenter
                            }
                        }
                        Text {
                            visible: imageEditor.tool === "format"
                            text: qsTr("Formato")
                            textFormat: Text.PlainText
                            color: page.colors.textSecondary
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                        }
                        Repeater {
                            model: imageEditor.tool === "format" ? imageEditor.formats : []
                            delegate: SmallButton {
                                required property var modelData
                                objectName: "imageEditorFormat_" + modelData.id
                                text: modelData.id
                                primary: modelData.selected
                                enabled: modelData.enabled && !imageEditor.busy
                                cornerRadius: height / 2
                                Accessible.name: modelData.enabled ? qsTr("Formato %1").arg(modelData.id)
                                    : qsTr("Formato %1: %2").arg(modelData.id).arg(modelData.reason)
                                onClicked: imageEditor.setRatio(modelData.id)
                            }
                        }
                        Text {
                            objectName: "imageEditorHint"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 80
                            text: imageEditor.hint
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            maximumLineCount: 3
                            horizontalAlignment: imageEditor.tool === "describe" ? Text.AlignLeft : Text.AlignRight
                            color: page.colors.textSecondary
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                        }
                    }
                }

                // The styles, for Style.
                Rectangle {
                    objectName: "imageEditorStyles"
                    visible: imageEditor.tool === "style"
                    Layout.fillWidth: true
                    implicitHeight: styleGrid.implicitHeight + 20
                    color: page.colors.background
                    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: page.colors.border }
                    GridLayout {
                        id: styleGrid
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.leftMargin: 16; anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        columns: page.short && width > 760 ? 8 : 4
                        rowSpacing: 8
                        columnSpacing: 8
                        Repeater {
                            model: imageEditor.styles
                            delegate: Button {
                                id: styleCard
                                required property var modelData
                                objectName: "imageEditorStyle_" + modelData.id
                                Layout.fillWidth: true
                                Layout.preferredWidth: 10
                                implicitHeight: styleColumn.implicitHeight + 14
                                checked: modelData.selected
                                enabled: !imageEditor.busy
                                hoverEnabled: true
                                padding: 0
                                Accessible.role: Accessible.Button
                                Accessible.name: modelData.label
                                Accessible.checkable: true
                                Accessible.checked: modelData.selected
                                onClicked: imageEditor.setStyle(modelData.id)
                                Keys.onReturnPressed: imageEditor.setStyle(modelData.id)
                                Keys.onEnterPressed: imageEditor.setStyle(modelData.id)
                                HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                background: Rectangle {
                                    radius: 10
                                    color: styleCard.hovered ? page.colors.hover : page.colors.surface
                                    border.width: styleCard.checked || styleCard.visualFocus ? 2 : 1
                                    border.color: styleCard.checked || styleCard.visualFocus ? page.colors.accent : page.colors.border
                                }
                                contentItem: Item {
                                    ColumnLayout {
                                        id: styleColumn
                                        anchors.fill: parent
                                        anchors.margins: 7
                                        spacing: 5
                                        Rectangle {
                                            Layout.fillWidth: true
                                            implicitHeight: page.short ? 16 : 34
                                            radius: 6
                                            gradient: Gradient {
                                                orientation: Gradient.Horizontal
                                                GradientStop { position: 0; color: styleCard.modelData.from }
                                                GradientStop { position: 1; color: styleCard.modelData.to }
                                            }
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            text: styleCard.modelData.label
                                            textFormat: Text.PlainText
                                            elide: Text.ElideRight
                                            color: styleCard.checked ? page.colors.text : page.colors.textSecondary
                                            font.family: appearance.uiFont.family
                                            font.pixelSize: page.smallFont + 1
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // The picture.
                Rectangle {
                    id: stage
                    objectName: "imageEditorStage"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    color: appearance.dark ? Qt.darker(page.colors.background, 1.3) : Qt.darker(page.colors.background, 1.05)
                    readonly property var shown: imageEditor.image
                    readonly property var preview: imageEditor.compare === "after" ? imageEditor.formatPreview : ({})
                    readonly property bool previewing: preview.ratio !== undefined
                    readonly property real pictureRatio: shown.width > 0 && shown.height > 0 ? shown.width / shown.height : 4 / 3
                    readonly property real frameRatio: previewing ? preview.ratio : pictureRatio
                    readonly property real roomWidth: Math.max(20, width - 48)
                    readonly property real roomHeight: Math.max(20, height - 40)

                    Item {
                        id: frame
                        objectName: "imageEditorFrame"
                        anchors.centerIn: parent
                        width: Math.min(stage.roomWidth, stage.roomHeight * stage.frameRatio)
                        height: width / stage.frameRatio

                        // Where the model fills the enlarged frame (Format).
                        Repeater {
                            model: stage.previewing ? 2 : 0
                            delegate: Item {
                                required property int index
                                objectName: "imageEditorFormatZone"
                                readonly property bool sides: stage.preview.sides === true
                                x: sides ? (index === 0 ? 0 : pictureBox.x + pictureBox.width) : 0
                                y: sides ? 0 : (index === 0 ? 0 : pictureBox.y + pictureBox.height)
                                width: sides ? pictureBox.x : frame.width
                                height: sides ? frame.height : pictureBox.y
                                Rectangle {
                                    anchors.fill: parent
                                    radius: 6
                                    readonly property color accent: page.colors.accent
                                    color: Qt.rgba(accent.r, accent.g, accent.b, 0.08)
                                }
                                DashedFrame { anchors.fill: parent; ink: page.colors.accent; radius: 6 }
                                Text {
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    text: qsTr("Kira riempie questa zona")
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WordWrap
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                    color: page.colors.accent
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: page.smallFont + 1
                                }
                            }
                        }

                        Item {
                            id: pictureBox
                            x: stage.previewing ? frame.width * stage.preview.x : 0
                            y: stage.previewing ? frame.height * stage.preview.y : 0
                            width: stage.previewing ? frame.width * stage.preview.width : frame.width
                            height: stage.previewing ? frame.height * stage.preview.height : frame.height
                            // Screen pixels per pixel of the picture being edited.
                            readonly property real pixelScale: imageEditor.source.width > 0 ? width / imageEditor.source.width : 0
                            readonly property string viewKey: [Math.round(width), Math.round(height), page.selectFill, page.selectLine, page.eraseInk].join("|")
                            onViewKeyChanged: imageEditor.setView(Math.round(width), Math.round(height), String(page.selectFill), String(page.selectLine), String(page.eraseInk))
                            Component.onCompleted: imageEditor.setView(Math.round(width), Math.round(height), String(page.selectFill), String(page.selectLine), String(page.eraseInk))

                            Repeater {
                                // A soft shadow under the picture, in rings that fade outwards.
                                model: 6
                                delegate: Rectangle {
                                    required property int index
                                    anchors.fill: parent
                                    anchors.margins: -(index + 1) * 2
                                    anchors.topMargin: -(index + 1) * 2 + 4
                                    anchors.bottomMargin: -(index + 1) * 2 - 3
                                    radius: 4 + (index + 1) * 2
                                    color: Qt.rgba(0, 0, 0, appearance.dark ? 0.09 : 0.022)
                                }
                            }
                            Image {
                                id: picture
                                objectName: "imageEditorPicture"
                                anchors.fill: parent
                                source: stage.shown.previewUrl || ""
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                smooth: true
                                mipmap: true
                                opacity: imageEditor.running ? 0.55 : 1
                                Behavior on opacity { enabled: !appearance.reduceMotion; NumberAnimation { duration: 180 } }
                                Accessible.role: Accessible.Graphic
                                Accessible.name: imageEditor.compare === "before"
                                    ? qsTr("Prima: la versione da cui è partita questa modifica")
                                    : qsTr("Immagine da modificare, %1 × %2").arg(stage.shown.width || 0).arg(stage.shown.height || 0)
                            }
                            Image {
                                id: selectionLayer
                                objectName: "imageEditorSelection"
                                anchors.fill: parent
                                visible: page.masking && imageEditor.compare === "after" && source.toString().length > 0
                                source: imageEditor.overlayUrl
                                cache: false
                                smooth: true
                            }
                            Canvas {
                                // The stroke being drawn, before it joins the selection.
                                id: liveStroke
                                anchors.fill: parent
                                visible: page.masking
                                onPaint: {
                                    const c = getContext("2d")
                                    c.reset()
                                    const points = brushArea.points
                                    if (points.length === 0)
                                        return
                                    const ink = imageEditor.tool === "erase" ? page.eraseInk : page.selectFill
                                    c.strokeStyle = Qt.rgba(ink.r, ink.g, ink.b, imageEditor.eraser ? 0.22 : 0.42)
                                    c.fillStyle = c.strokeStyle
                                    c.lineWidth = imageEditor.brushSize
                                    c.lineCap = "round"
                                    c.lineJoin = "round"
                                    c.beginPath()
                                    if (points.length === 1) {
                                        c.arc(points[0][0], points[0][1], imageEditor.brushSize / 2, 0, Math.PI * 2)
                                        c.fill()
                                        return
                                    }
                                    c.moveTo(points[0][0], points[0][1])
                                    for (let i = 1; i < points.length; ++i)
                                        c.lineTo(points[i][0], points[i][1])
                                    c.stroke()
                                }
                            }
                            MouseArea {
                                // The brush works with a mouse, a pen or a finger.
                                id: brushArea
                                objectName: "imageEditorBrushArea"
                                anchors.fill: parent
                                enabled: page.masking && !imageEditor.busy && imageEditor.compare === "after"
                                hoverEnabled: true
                                preventStealing: true
                                cursorShape: enabled ? Qt.CrossCursor : Qt.ArrowCursor
                                property var points: []
                                function commit() {
                                    if (points.length > 0 && pictureBox.pixelScale > 0)
                                        imageEditor.addStroke(points, imageEditor.brushSize, pictureBox.pixelScale)
                                }
                                onPressed: function(mouse) {
                                    points = [[mouse.x, mouse.y]]
                                    liveStroke.requestPaint()
                                }
                                onPositionChanged: function(mouse) {
                                    if (!pressed || points.length === 0)
                                        return
                                    const last = points[points.length - 1]
                                    if (Math.abs(mouse.x - last[0]) + Math.abs(mouse.y - last[1]) < 2)
                                        return
                                    points.push([mouse.x, mouse.y])
                                    if (points.length >= 1500) {
                                        // A very long stroke continues as a new one.
                                        commit()
                                        points = [[mouse.x, mouse.y]]
                                    }
                                    liveStroke.requestPaint()
                                }
                                onReleased: {
                                    commit()
                                    points = []
                                    liveStroke.requestPaint()
                                }
                                onCanceled: {
                                    points = []
                                    liveStroke.requestPaint()
                                }
                            }
                            Rectangle {
                                // The brush's reach under the pointer.
                                objectName: "imageEditorBrushRing"
                                visible: brushArea.enabled && brushArea.containsMouse
                                width: imageEditor.brushSize; height: width; radius: width / 2
                                x: brushArea.mouseX - width / 2
                                y: brushArea.mouseY - height / 2
                                color: "transparent"
                                border.width: 1.5
                                border.color: imageEditor.tool === "erase" ? page.eraseInk : page.selectLine
                            }
                        }
                    }

                    Rectangle {
                        // Says on the picture that it is the version the chosen one started from.
                        objectName: "imageEditorComparing"
                        visible: imageEditor.compare === "before"
                        anchors.top: frame.top; anchors.topMargin: 10
                        anchors.horizontalCenter: frame.horizontalCenter
                        implicitWidth: comparingText.implicitWidth + 22
                        implicitHeight: comparingText.implicitHeight + 8
                        radius: height / 2
                        color: page.colors.surface
                        border.color: page.colors.border
                        Text {
                            id: comparingText
                            anchors.centerIn: parent
                            text: qsTr("Prima")
                            textFormat: Text.PlainText
                            color: page.colors.text
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont
                            font.weight: Font.DemiBold
                        }
                    }
                }

                // ---------------------------------------------------------- the message
                Rectangle {
                    id: composer
                    objectName: "imageEditorComposer"
                    Layout.fillWidth: true
                    implicitHeight: composerColumn.implicitHeight + 22
                    color: page.colors.background
                    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 1; color: page.colors.border }
                    ColumnLayout {
                        id: composerColumn
                        anchors.top: parent.top; anchors.topMargin: 11
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(880, parent.width - 32)
                        spacing: 7

                        // Original provider off: the page opens, nothing leaves until the user turns it on.
                        Rectangle {
                            objectName: "imageEditorKiraCloudOff"
                            visible: !imageEditor.providerOn
                            Layout.fillWidth: true
                            implicitHeight: offRow.implicitHeight + 16
                            radius: 10
                            color: page.colors.warningBackground
                            border.color: page.colors.warning
                            RowLayout {
                                id: offRow
                                anchors.fill: parent
                                anchors.margins: 8
                                anchors.leftMargin: 12
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        Layout.fillWidth: true
                                        text: imageEditor.openaiApi ? qsTr("OpenAI API è disattivato") : qsTr("Kira Cloud è spento")
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: page.colors.text
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: appearance.uiFont.pixelSize
                                        font.weight: Font.DemiBold
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: imageEditor.openaiApi ? qsTr("Salva la tua chiave in Modelli → OpenAI API.") : qsTr("Le modifiche passano da Kira Cloud: finché è spento non parte niente.")
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: page.colors.textSecondary
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont + 1
                                    }
                                }
                                KButton {
                                    objectName: "imageEditorTurnOn"
                                    text: imageEditor.openaiApi ? qsTr("Attiva provider") : qsTr("Accendi Kira Cloud")
                                    implicitHeight: page.controlHeight + 4
                                    onClicked: imageEditor.turnOnProvider()
                                }
                            }
                        }
                        Text {
                            objectName: "imageEditorApiPrice"
                            visible: imageEditor.providerOn && imageEditor.openaiApi
                            Layout.fillWidth: true
                            text: qsTr("OpenAI API · costo non disponibile")
                            color: page.colors.muted
                            wrapMode: Text.WordWrap
                            textFormat: Text.PlainText
                            font: appearance.uiFont
                        }
                        Text {
                            objectName: "imageEditorBlocker"
                            visible: imageEditor.providerOn && imageEditor.blocker.length > 0
                            Layout.fillWidth: true
                            text: imageEditor.blocker
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            color: page.colors.warning
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                        }
                        Rectangle {
                            objectName: "imageEditorError"
                            visible: imageEditor.error.text !== undefined
                            Layout.fillWidth: true
                            implicitHeight: errorRow.implicitHeight + 16
                            radius: 10
                            color: page.colors.dangerBackground
                            border.color: page.colors.danger
                            RowLayout {
                                id: errorRow
                                anchors.fill: parent
                                anchors.margins: 8
                                anchors.leftMargin: 12
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        objectName: "imageEditorErrorText"
                                        Layout.fillWidth: true
                                        text: imageEditor.error.text || ""
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: page.colors.text
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont + 1
                                    }
                                    Text {
                                        visible: imageEditor.error.retry === true
                                        Layout.fillWidth: true
                                        text: imageEditor.error.retryNote || ""
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: page.colors.textSecondary
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont
                                    }
                                }
                                KButton {
                                    objectName: "imageEditorRetry"
                                    visible: imageEditor.error.retry === true
                                    text: imageEditor.error.retryText || qsTr("Riprova")
                                    implicitHeight: page.controlHeight + 4
                                    enabled: !imageEditor.busy && imageEditor.blocker.length === 0
                                    onClicked: imageEditor.retry()
                                }
                                KButton {
                                    objectName: "imageEditorDismissError"
                                    iconName: "close"
                                    subtle: true
                                    implicitHeight: page.controlHeight
                                    implicitWidth: implicitHeight
                                    toolTipText: qsTr("Chiudi")
                                    Accessible.name: qsTr("Chiudi il messaggio")
                                    onClicked: imageEditor.dismissError()
                                }
                            }
                        }
                        RowLayout {
                            objectName: "imageEditorStatus"
                            visible: imageEditor.status.length > 0
                            Layout.fillWidth: true
                            spacing: 8
                            BusyIndicator {
                                running: visible && !appearance.reduceMotion
                                visible: imageEditor.busy
                                implicitWidth: 22; implicitHeight: 22
                            }
                            Text {
                                objectName: "imageEditorStatusText"
                                Layout.fillWidth: true
                                text: imageEditor.status
                                textFormat: Text.PlainText
                                wrapMode: Text.WordWrap
                                color: page.colors.textSecondary
                                font.family: appearance.uiFont.family
                                font.pixelSize: page.smallFont + 1
                            }
                            SmallButton {
                                objectName: "imageEditorStop"
                                visible: imageEditor.running
                                text: qsTr("Ferma")
                                onClicked: imageEditor.stop()
                            }
                        }
                        Text {
                            objectName: "imageEditorNotice"
                            visible: text.length > 0
                            Layout.fillWidth: true
                            text: imageEditor.notice.length > 0 ? imageEditor.notice : imageEditor.changedFramingNotice
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            color: page.colors.warning
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont + 1
                        }

                        Rectangle {
                            id: inputBox
                            objectName: "imageEditorInput"
                            Layout.fillWidth: true
                            implicitHeight: Math.max(46, inputRow.implicitHeight + 14)
                            radius: 14
                            color: page.colors.surface
                            border.width: textField.activeFocus ? 2 : 1
                            border.color: textField.activeFocus ? page.colors.accent : page.colors.border
                            RowLayout {
                                id: inputRow
                                anchors.fill: parent
                                anchors.margins: 7
                                anchors.leftMargin: 9
                                spacing: 8
                                KButton {
                                    objectName: "imageEditorAddReference"
                                    iconName: "plus"
                                    implicitHeight: page.controlHeight + 2
                                    implicitWidth: implicitHeight
                                    cornerRadius: 8
                                    enabled: imageEditor.referenceRoom > 0 && !imageEditor.busy && imageEditor.providerOn
                                    toolTipText: imageEditor.referenceRoom > 0 ? qsTr("Aggiungi immagini di riferimento")
                                        : qsTr("Con questo modello e questo strumento non c'è posto per altre immagini")
                                    Accessible.name: qsTr("Aggiungi immagini di riferimento")
                                    onClicked: referencePicker.open()
                                }
                                Repeater {
                                    model: imageEditor.references
                                    delegate: Item {
                                        id: referenceItem
                                        required property var modelData
                                        objectName: "imageEditorReference_" + modelData.id
                                        implicitWidth: page.controlHeight + 4
                                        implicitHeight: page.controlHeight + 4
                                        Image {
                                            anchors.fill: parent
                                            source: referenceItem.modelData.preview_url || ""
                                            fillMode: Image.PreserveAspectCrop
                                            asynchronous: true
                                            smooth: true
                                            Accessible.role: Accessible.Graphic
                                            Accessible.name: qsTr("Immagine di riferimento %1").arg(referenceItem.modelData.name || "")
                                        }
                                        KButton {
                                            objectName: "imageEditorRemoveReference_" + referenceItem.modelData.id
                                            anchors.right: parent.right; anchors.top: parent.top
                                            anchors.rightMargin: -6; anchors.topMargin: -6
                                            iconName: "close"; iconSize: 10
                                            implicitWidth: 18; implicitHeight: 18; cornerRadius: 9
                                            enabled: !imageEditor.busy
                                            Accessible.name: qsTr("Togli l'immagine di riferimento %1").arg(referenceItem.modelData.name || "")
                                            onClicked: imageEditor.removeReference(referenceItem.modelData.id)
                                        }
                                    }
                                }
                                TextField {
                                    id: textField
                                    objectName: "imageEditorText"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 80
                                    text: imageEditor.text
                                    placeholderText: imageEditor.placeholder
                                    placeholderTextColor: page.colors.muted
                                    color: page.colors.text
                                    selectionColor: page.colors.selection
                                    selectedTextColor: page.colors.selectedText
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: appearance.uiFont.pixelSize
                                    readOnly: imageEditor.busy
                                    selectByMouse: true
                                    background: null
                                    maximumLength: 4000
                                    Accessible.name: qsTr("Cosa cambiare")
                                    Accessible.description: imageEditor.placeholder
                                    onTextEdited: imageEditor.setText(text)
                                    onAccepted: imageEditor.submit()
                                }
                                KButton {
                                    id: submitButton
                                    objectName: "imageEditorSubmit"
                                    primary: true
                                    text: imageEditor.submitText
                                    implicitHeight: page.controlHeight + 4
                                    enabled: imageEditor.canSubmit
                                    Accessible.name: text
                                    onClicked: imageEditor.submit()
                                }
                            }
                        }
                        Text {
                            objectName: "imageEditorWaiting"
                            visible: text.length > 0
                            Layout.fillWidth: true
                            text: imageEditor.waitingFor
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            color: page.colors.textSecondary
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont
                        }
                        Text {
                            // A large photo: what the model's answer does to its resolution.
                            objectName: "imageEditorSizeNotice"
                            visible: text.length > 0
                            Layout.fillWidth: true
                            text: imageEditor.sizeNotice
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            color: page.colors.textSecondary
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont
                        }
                        Text {
                            objectName: "imageEditorHelp"
                            Layout.fillWidth: true
                            text: imageEditor.help
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            color: page.colors.muted
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont
                        }
                    }
                }
            }

            // ------------------------------------------------------------- the versions
            Rectangle {
                id: versionsColumn
                objectName: "imageEditorVersions"
                visible: imageEditor.versionsVisible
                Layout.fillHeight: true
                Layout.preferredWidth: page.narrow ? 190 : 220
                color: page.colors.background
                Rectangle { anchors.left: parent.left; width: 1; height: parent.height; color: page.colors.border }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    anchors.leftMargin: 13
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            Layout.fillWidth: true
                            text: qsTr("Versioni").toUpperCase()
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: page.colors.muted
                            font.family: appearance.uiFont.family
                            font.pixelSize: page.smallFont
                            font.letterSpacing: 1
                            Accessible.role: Accessible.Heading
                            Accessible.name: qsTr("Versioni")
                        }
                        KButton {
                            objectName: "imageEditorVersionsClose"
                            iconName: "close"; iconSize: 14
                            subtle: true
                            implicitWidth: 26; implicitHeight: 26; cornerRadius: 7
                            toolTipText: qsTr("Nascondi le versioni")
                            Accessible.name: qsTr("Nascondi le versioni")
                            onClicked: imageEditor.setVersionsVisible(false)
                        }
                    }
                    Text {
                        visible: imageEditor.versionsError.length > 0
                        Layout.fillWidth: true
                        text: imageEditor.versionsError
                        textFormat: Text.PlainText
                        wrapMode: Text.WordWrap
                        color: page.colors.warning
                        font.family: appearance.uiFont.family
                        font.pixelSize: page.smallFont
                    }
                    ListView {
                        id: versionList
                        objectName: "imageEditorVersionList"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 10
                        model: imageEditor.versions
                        boundsBehavior: Flickable.StopAtBounds
                        keyNavigationEnabled: false
                        ScrollBar.vertical: KScrollBar { }
                        function showChosen() {
                            const rows = imageEditor.versions
                            for (let i = 0; i < rows.length; ++i) {
                                if (rows[i].selected) {
                                    positionViewAtIndex(i, ListView.Contain)
                                    return
                                }
                            }
                        }
                        onCountChanged: Qt.callLater(showChosen)
                        onHeightChanged: Qt.callLater(showChosen)
                        Connections {
                            target: imageEditor
                            function onVersionsChanged() { Qt.callLater(versionList.showChosen) }
                        }
                        delegate: Button {
                            id: versionCard
                            required property var modelData
                            objectName: "imageEditorVersion_" + modelData.id
                            width: ListView.view.width - 4
                            implicitHeight: versionColumn.implicitHeight + 14
                            checked: modelData.selected
                            enabled: !imageEditor.busy || modelData.selected
                            hoverEnabled: true
                            padding: 0
                            Accessible.role: Accessible.Button
                            Accessible.name: modelData.title + (modelData.detail ? ", " + modelData.detail : "")
                            Accessible.checkable: true
                            Accessible.checked: modelData.selected
                            onClicked: imageEditor.selectVersion(modelData.id)
                            Keys.onReturnPressed: imageEditor.selectVersion(modelData.id)
                            Keys.onEnterPressed: imageEditor.selectVersion(modelData.id)
                            HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                            background: Rectangle {
                                radius: 10
                                color: versionCard.hovered && !versionCard.checked ? page.colors.hover : page.colors.surface
                                border.width: versionCard.checked || versionCard.visualFocus ? 2 : 1
                                border.color: versionCard.checked || versionCard.visualFocus ? page.colors.accent : page.colors.border
                            }
                            contentItem: Item {
                                ColumnLayout {
                                    id: versionColumn
                                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                                    anchors.margins: 7
                                    spacing: 5
                                    Image {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: versionCard.modelData.width > 0
                                            ? Math.min(160, width * versionCard.modelData.height / versionCard.modelData.width) : 100
                                        source: versionCard.modelData.previewUrl || ""
                                        fillMode: Image.PreserveAspectFit
                                        asynchronous: true
                                        smooth: true
                                        mipmap: true
                                        sourceSize.width: 360
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: versionCard.modelData.title
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: versionCard.checked ? page.colors.text : page.colors.textSecondary
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont + 1
                                        font.weight: versionCard.checked ? Font.DemiBold : Font.Normal
                                    }
                                    Text {
                                        visible: text.length > 0
                                        Layout.fillWidth: true
                                        text: versionCard.modelData.detail
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        maximumLineCount: 2
                                        elide: Text.ElideRight
                                        color: page.colors.muted
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont
                                    }
                                    Text {
                                        visible: versionCard.modelData.changedFraming
                                        Layout.fillWidth: true
                                        text: qsTr("Il modello ha cambiato anche il resto")
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        color: page.colors.warning
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: page.smallFont
                                    }
                                }
                            }
                        }
                        footer: Item {
                            width: versionList.width - 4
                            height: nextText.implicitHeight + 40
                            DashedFrame {
                                anchors.fill: parent
                                anchors.topMargin: 10
                                ink: page.colors.border
                                radius: 10
                            }
                            Text {
                                id: nextText
                                anchors.fill: parent
                                anchors.topMargin: 10
                                anchors.margins: 8
                                text: imageEditor.running ? qsTr("La modifica sta arrivando…") : qsTr("La prossima modifica comparirà qui")
                                textFormat: Text.PlainText
                                wrapMode: Text.WordWrap
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                color: page.colors.muted
                                font.family: appearance.uiFont.family
                                font.pixelSize: page.smallFont
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: leaveDialog
        objectName: "imageEditorLeaveDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: Math.min(460, (parent ? parent.width : 460) - 40)
        title: qsTr("Lasciare la selezione?")
        font: appearance.uiFont
        padding: 18
        background: Rectangle { color: page.colors.surfaceAlt; radius: 12; border.color: page.colors.border }
        onOpened: stayButton.forceActiveFocus()
        ColumnLayout {
            anchors.fill: parent
            spacing: 16
            Text {
                Layout.fillWidth: true
                text: qsTr("La zona che hai colorato non è stata inviata: se torni alla chat la perdi.")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: page.colors.text
                font.family: appearance.uiFont.family
                font.pixelSize: appearance.uiFont.pixelSize
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                KButton {
                    id: stayButton
                    objectName: "imageEditorStay"
                    text: qsTr("Resta nell'editor")
                    onClicked: leaveDialog.close()
                }
                KButton {
                    objectName: "imageEditorLeave"
                    text: qsTr("Torna alla chat")
                    primary: true
                    onClicked: { leaveDialog.close(); imageEditor.close() }
                }
            }
        }
    }
    KiraFileDialog {
        id: saveDialog
        objectName: "imageEditorSaveDialog"
        mode: "save"; purpose: "image"
        title: qsTr("Salva una copia dell'immagine")
        nameFilters: [qsTr("Immagine PNG (*.png)")]
        defaultSuffix: "png"
        suggestedName: imageEditor.suggestedName
        onAccepted: imageEditor.saveCopy(selectedFile.toString())
    }
    KiraFileDialog {
        id: referencePicker
        objectName: "imageEditorReferencePicker"
        mode: "open"; purpose: "attachments"
        title: qsTr("Aggiungi immagini di riferimento")
        acceptText: qsTr("Aggiungi")
        nameFilters: [qsTr("Immagini (*.png *.jpg *.jpeg *.webp *.gif)")]
        onAccepted: imageEditor.addReferences(selectedFiles)
    }
}
