import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The work panel beside the chat: the session (model, context, costs, queue,
// permissions, project), the files Kira read or changed in this chat, and its
// latest operations. Everything here is a view over state the window already
// has; the buttons open the existing panels and dialogs. Only the chosen tab is
// built, and the panel itself exists only while it is shown.
FocusScope {
    id: panel
    objectName: "workPanel"
    // "session", "files" or "activity"; the window keeps the choice while the panel is closed.
    property string tab: "session"
    // The composer's context gauge (tokens, fill, cost) and the chat's permission line.
    property var gauge: ({})
    property string permissionText: ""
    property bool permissionWarning: false
    signal tabChosen(string key)
    signal closeRequested()
    signal modelRequested()
    signal contextRequested()
    signal sentContextRequested()
    signal usageRequested()
    signal queueRequested()
    signal permissionsRequested()
    signal artifactsRequested()
    signal activityPageRequested()
    signal operationRequested(int row)
    signal fileRequested(string path)

    readonly property var tabs: [
        { key: "session", label: qsTr("Sessione") },
        { key: "files", label: qsTr("File") },
        { key: "activity", label: qsTr("Attività") }
    ]
    // The work log is read once per notification; rows read their entry by position,
    // so an update changes rows in place instead of recreating them.
    readonly property var actions: transcriptModel.workActions
    readonly property var files: transcriptModel.workFiles
    readonly property var counts: transcriptModel.workCounts
    readonly property var artifacts: workspace.artifacts
    readonly property real gap: 12
    readonly property int smallSize: Math.max(10, appearance.uiFont.pixelSize - 2)
    readonly property int labelSize: Math.max(9, appearance.uiFont.pixelSize - 4)

    function chooseTab(key) {
        if (key !== tab) tabChosen(key)
    }
    function focusTabs() {
        for (let i = 0; i < tabRow.children.length; ++i) {
            const button = tabRow.children[i]
            if (button.objectName === "workPanelTab_" + tab) { button.forceActiveFocus(Qt.TabFocusReason); return }
        }
    }

    Component.onCompleted: transcriptModel.acquireWorkLog()
    Component.onDestruction: transcriptModel.releaseWorkLog()
    Keys.onEscapePressed: function(event) { event.accepted = true; panel.closeRequested() }
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Pannello di lavoro")

    KFormat { id: format }

    // A titled group of facts.
    component Card: Rectangle {
        id: card
        property string heading: ""
        default property alias content: cardColumn.data
        Layout.fillWidth: true
        implicitHeight: cardColumn.implicitHeight + 24
        radius: 12
        color: appearance.colors.surface
        border.width: 1; border.color: appearance.colors.border
        Accessible.role: Accessible.Grouping
        Accessible.name: heading
        ColumnLayout {
            id: cardColumn
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 12; anchors.leftMargin: 14; anchors.rightMargin: 14
            spacing: 5
            Text {
                text: card.heading.toUpperCase()
                textFormat: Text.PlainText
                font.family: appearance.uiFont.family; font.pixelSize: panel.labelSize; font.letterSpacing: 0.9
                color: appearance.colors.muted
                Layout.fillWidth: true; elide: Text.ElideRight
                Accessible.role: Accessible.Heading
                Accessible.name: card.heading
            }
        }
    }
    // A label and its value on one line; long values wrap under the label.
    component Fact: RowLayout {
        id: fact
        property string label: ""
        property string value: ""
        property color valueColor: appearance.colors.text
        property string detail: ""
        Layout.fillWidth: true
        spacing: 10
        Text {
            text: fact.label; textFormat: Text.PlainText
            font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
            color: appearance.colors.textSecondary
            Layout.alignment: Qt.AlignTop
        }
        Text {
            text: fact.value; textFormat: Text.PlainText
            font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize; font.weight: Font.DemiBold
            color: fact.valueColor
            horizontalAlignment: Text.AlignRight
            wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
            Layout.fillWidth: true; Layout.minimumWidth: 0
            Accessible.role: Accessible.StaticText
            Accessible.name: fact.label + ": " + fact.value
            Accessible.description: fact.detail
            HoverHandler { id: factHover; enabled: fact.detail.length > 0 }
            KToolTip { visible: factHover.hovered; text: fact.detail }
        }
    }
    // A quiet link-like action at the end of a card.
    component CardAction: KButton {
        subtle: true; leftAligned: true
        Layout.fillWidth: true
        implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
        font.pixelSize: panel.smallSize
        Accessible.name: text
    }
    component SectionLabel: Text {
        textFormat: Text.PlainText
        font.family: appearance.uiFont.family; font.pixelSize: panel.labelSize; font.letterSpacing: 0.9
        color: appearance.colors.muted
        Layout.fillWidth: true; Layout.leftMargin: 4; Layout.topMargin: 4
        Accessible.role: Accessible.Heading
    }
    component Note: Text {
        textFormat: Text.PlainText
        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
        color: appearance.colors.muted
        wrapMode: Text.Wrap
        Layout.fillWidth: true; Layout.leftMargin: 4; Layout.rightMargin: 4
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 10; Layout.rightMargin: 8; Layout.topMargin: 10; Layout.bottomMargin: 10
            spacing: 4
            Row {
                id: tabRow
                objectName: "workPanelTabs"
                spacing: 4
                Accessible.role: Accessible.PageTabList
                Accessible.name: qsTr("Schede del pannello di lavoro")
                Repeater {
                    model: panel.tabs.length
                    delegate: KButton {
                        id: tabButton
                        required property int index
                        readonly property var entry: panel.tabs[index] || ({})
                        objectName: "workPanelTab_" + entry.key
                        text: entry.label || ""
                        subtle: true; quietSelection: true
                        checked: panel.tab === entry.key
                        cornerRadius: 8
                        implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                        implicitWidth: tabLabel.advanceWidth + 24
                        font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                        TextMetrics { id: tabLabel; text: tabButton.text; font: tabButton.font }
                        Accessible.role: Accessible.PageTab
                        Accessible.name: text
                        Accessible.checked: checked
                        onClicked: panel.chooseTab(entry.key)
                        Keys.onLeftPressed: { const key = panel.tabs[(index + panel.tabs.length - 1) % panel.tabs.length].key; panel.chooseTab(key); Qt.callLater(panel.focusTabs) }
                        Keys.onRightPressed: { const key = panel.tabs[(index + 1) % panel.tabs.length].key; panel.chooseTab(key); Qt.callLater(panel.focusTabs) }
                    }
                }
            }
            Item { Layout.fillWidth: true }
            KButton {
                objectName: "workPanelClose"
                iconName: "close"; iconSize: 16; subtle: true
                implicitWidth: 32; implicitHeight: 32
                toolTipText: qsTr("Chiudi il pannello di lavoro · Esc")
                Accessible.name: qsTr("Chiudi il pannello di lavoro")
                onClicked: panel.closeRequested()
            }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: appearance.colors.border }
        Loader {
            id: tabLoader
            objectName: "workPanelContent"
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: panel.tab === "files" ? filesTab : panel.tab === "activity" ? activityTab : sessionTab
        }
    }

    Component {
        id: sessionTab
        ScrollView {
            objectName: "workPanelSession"
            clip: true; contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: panel.gap
                Item { implicitHeight: 0 }
                Card {
                    objectName: "workPanelModelCard"
                    heading: qsTr("Modello")
                    Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap
                    Fact { label: qsTr("Provider"); value: workspace.backendLabel || format.providerLabel(workspace.backend) }
                    Fact {
                        objectName: "workPanelModel"
                        label: qsTr("Modello")
                        value: workspace.selectedModelName || workspace.selectedModel || qsTr("Da selezionare")
                        detail: workspace.selectedModel.length > 0 && workspace.selectedModel !== workspace.selectedModelName ? workspace.selectedModel : ""
                    }
                    Fact {
                        objectName: "workPanelReasoning"
                        visible: workspace.backend !== "deepseek_web"
                        label: qsTr("Ragionamento")
                        value: workspace.backend === "ollama"
                            ? (workspace.selectedThink === "false" ? qsTr("Ragionamento interno disattivato")
                               : workspace.selectedThink === "true" ? qsTr("Ragionamento interno attivato")
                               : workspace.selectedThink.length > 0 ? qsTr("Livello %1").arg(workspace.selectedThink)
                               : qsTr("Predefinito del modello"))
                            : (workspace.selectedEffort || qsTr("Predefinito del provider"))
                    }
                    // What the model can do, folded: it is long and rarely needed.
                    CardAction {
                        id: capabilitiesToggle
                        objectName: "workPanelCapabilities"
                        property bool open: false
                        visible: (workspace.capabilitiesText || "").length > 0
                        text: qsTr("Capacità del modello")
                        iconName: open ? "chevron-down" : "chevron-right"; iconSize: 13
                        Accessible.name: text
                        Accessible.checked: open
                        Accessible.checkable: true
                        onClicked: open = !open
                    }
                    Text {
                        objectName: "workPanelCapabilitiesText"
                        visible: capabilitiesToggle.open && text.length > 0
                        text: workspace.capabilitiesText || ""
                        textFormat: Text.PlainText; wrapMode: Text.Wrap
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.muted
                        Layout.fillWidth: true; Layout.leftMargin: 4
                    }
                    RowLayout {
                        visible: workspace.backend === "ollama" || workspace.backend === "kira_local"
                        Layout.fillWidth: true
                        Text { text: qsTr("Contesto richiesto"); textFormat: Text.PlainText; font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize; color: appearance.colors.textSecondary; Layout.fillWidth: true; wrapMode: Text.Wrap }
                        KComboBox {
                            objectName: "ollamaContextPreset"; Layout.preferredWidth: 150
                            model: [workspace.backend === "kira_local" ? qsTr("Dal modello (num_ctx)") : qsTr("Predefinito Ollama"), qsTr("32K"), qsTr("128K"), qsTr("256K")]
                            currentIndex: [0, 32768, 131072, 262144].indexOf(workspace.requestedContext)
                            enabled: !workspace.busy && !assistant.active
                            onActivated: workspace.setContextSize([0, 32768, 131072, 262144][currentIndex])
                            Accessible.name: qsTr("Dimensione contesto Ollama")
                        }
                    }
                    Text {
                        visible: workspace.backend === "kira_local"
                        text: qsTr("Kira Local riavvia llama-server con il contesto scelto. Senza scelta usa il num_ctx del Modelfile di Ollama; la cache del contesto è in q8_0, ma 128K e 256K possono comunque richiedere molta memoria.")
                        textFormat: Text.PlainText; wrapMode: Text.Wrap
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.muted
                        Layout.fillWidth: true
                    }
                    Text {
                        visible: workspace.backend === "ollama"
                        text: qsTr("Il contesto effettivo dipende dal modello e dalla memoria disponibile. 128K e 256K possono richiedere molta RAM/VRAM; verifica i dati del modello in Ollama.")
                        textFormat: Text.PlainText; wrapMode: Text.Wrap
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.muted
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        visible: workspace.backend === "ollama"
                        Layout.fillWidth: true
                        Text { text: qsTr("Ragionamento interno del modello"); textFormat: Text.PlainText; font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize; color: appearance.colors.textSecondary; Layout.fillWidth: true; wrapMode: Text.Wrap }
                        KComboBox {
                            objectName: "ollamaThinkMode"; Layout.preferredWidth: 170
                            // The model's own controls when Ollama lists them (0.34.3+): off, on or named levels.
                            function label(value) {
                                return value === "" ? qsTr("Predefinito del modello") : value === "false" ? qsTr("Ragionamento interno disattivato")
                                    : value === "true" ? qsTr("Ragionamento interno attivato") : qsTr("Livello %1").arg(value)
                            }
                            model: workspace.thinkOptions.map(label)
                            currentIndex: Math.max(0, workspace.thinkOptions.indexOf(workspace.selectedThink))
                            displayText: currentIndex === 0 && workspace.selectedThink.length > 0 ? qsTr("%1 · salvato").arg(label(workspace.selectedThink)) : currentText
                            enabled: !workspace.busy && !assistant.active
                            onActivated: workspace.setThinkValue(workspace.thinkOptions[currentIndex])
                            Accessible.name: qsTr("Modalità di ragionamento Ollama")
                        }
                    }
                    Text {
                        visible: workspace.backend === "ollama"
                        text: qsTr("Il ragionamento interno non viene mostrato in Kira. Disattivarlo può lasciare più spazio alla risposta nella finestra del modello.")
                        textFormat: Text.PlainText; wrapMode: Text.Wrap
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.muted
                        Layout.fillWidth: true
                    }
                    Text {
                        text: workspace.backend !== "ollama" ? qsTr("Il catalogo non prova l'accesso: lo conferma un turno riuscito.") : qsTr("Gli strumenti dichiarati vengono verificati prima del primo utilizzo.")
                        textFormat: Text.PlainText; wrapMode: Text.Wrap
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.muted
                        Layout.fillWidth: true
                    }
                    CardAction { objectName: "workPanelChangeModel"; text: qsTr("Cambia modello o livello"); iconName: "models"; iconSize: 15; onClicked: panel.modelRequested() }
                }
                Card {
                    id: contextCard
                    objectName: "workPanelContextCard"
                    heading: qsTr("Contesto usato")
                    Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap
                    readonly property real fill: Math.min(1, Math.max(0, (Number(panel.gauge.fill_percent) || 0) / 100))
                    readonly property color levelColor: panel.gauge.level === "critical" ? appearance.colors.danger : panel.gauge.level === "warning" ? appearance.colors.warning : appearance.colors.accent
                    Rectangle {
                        objectName: "workPanelContextBar"
                        Layout.fillWidth: true; Layout.topMargin: 3
                        implicitHeight: 6; radius: 3
                        color: appearance.colors.border
                        Accessible.role: Accessible.ProgressBar
                        Accessible.name: qsTr("Contesto usato: %1").arg(panel.gauge.label || "0%")
                        Rectangle {
                            width: parent.width * contextCard.fill
                            height: parent.height; radius: 3
                            color: contextCard.levelColor
                        }
                    }
                    Text {
                        objectName: "workPanelContextLabel"
                        text: panel.gauge.label || "0%"
                        textFormat: Text.PlainText; elide: Text.ElideRight
                        font.family: appearance.uiFont.family; font.pixelSize: panel.smallSize
                        color: appearance.colors.textSecondary
                        Layout.fillWidth: true
                        HoverHandler { id: contextHover }
                        KToolTip { visible: contextHover.hovered && text.length > 0; text: panel.gauge.tooltip || "" }
                    }
                    CardAction { objectName: "workPanelOpenContext"; text: qsTr("Contesto e memoria"); iconName: "context"; iconSize: 15; enabled: workspace.sessionId.length > 0; onClicked: panel.contextRequested() }
                    CardAction { objectName: "workPanelSentContext"; text: qsTr("Contesto fornito da Kira"); iconName: "document"; iconSize: 15; onClicked: panel.sentContextRequested() }
                }
                Card {
                    id: costCard
                    objectName: "workPanelCostCard"
                    heading: kiraCloudAccount.quotaActive && workspace.backend === "kira_cloud" ? qsTr("Consumo") : qsTr("Costi")
                    Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap
                    readonly property string cost: panel.gauge.cost_badge || ""
                    Fact {
                        objectName: "workPanelChatCost"
                        label: qsTr("Questa chat")
                        // A real charge or list price as it is; a subscription or a local model only estimates.
                        value: costCard.cost.length === 0 ? qsTr("Nessun costo misurato")
                            : panel.gauge.billing_mode === "api" ? costCard.cost
                            : qsTr("%1 (stima)").arg(costCard.cost)
                        detail: panel.gauge.tooltip || ""
                    }
                    Fact {
                        objectName: "workPanelBalance"
                        visible: kiraCloudAccount.connected && !kiraCloudAccount.paymentRequired
                        // Counted by quota: the month's share and today's Kira Eco, never an amount.
                        label: kiraCloudAccount.quotaActive ? qsTr("Quota %1").arg(kiraCloudAccount.planName || qsTr("Kira Cloud"))
                                                            : qsTr("Saldo %1").arg(kiraCloudAccount.planName || qsTr("Kira Cloud"))
                        value: kiraCloudAccount.quotaActive
                            ? qsTr("Mese %1% · Kira Eco oggi %2%").arg(Math.round(kiraCloudAccount.monthUsedPct)).arg(Math.round(kiraCloudAccount.ecoUsedPct))
                            : kiraCloudAccount.totalAvailableText || ""
                        valueColor: (kiraCloudAccount.quotaActive ? kiraCloudAccount.monthExhausted || kiraCloudAccount.monthWarn
                                                                  : kiraCloudAccount.totalAvailable <= 0) ? appearance.colors.warning : appearance.colors.text
                    }
                    CardAction { objectName: "workPanelOpenUsage"; text: qsTr("Uso e costi"); iconName: "usage"; iconSize: 15; onClicked: panel.usageRequested() }
                }
                Card {
                    objectName: "workPanelQueueCard"
                    heading: qsTr("Coda e sicurezza")
                    Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap
                    Fact { objectName: "workPanelQueue"; label: qsTr("Richieste in coda"); value: String(workbench.pendingCount) }
                    Fact {
                        objectName: "workPanelPermission"
                        label: qsTr("Permessi")
                        value: panel.permissionText
                        valueColor: panel.permissionWarning ? appearance.colors.warning : appearance.colors.text
                    }
                    CardAction { objectName: "workPanelOpenQueue"; text: qsTr("Coda del progetto"); iconName: "queue"; iconSize: 15; onClicked: panel.queueRequested() }
                    CardAction { objectName: "workPanelOpenPermissions"; text: qsTr("Memoria e permessi del progetto"); iconName: "lock"; iconSize: 15; onClicked: panel.permissionsRequested() }
                }
                Card {
                    objectName: "workPanelProjectCard"
                    heading: qsTr("Progetto")
                    Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap
                    ReadText {
                        objectName: "workPanelProjectRoot"
                        text: workspace.project.root || ""
                        Layout.fillWidth: true
                        font.pixelSize: panel.smallSize
                        color: appearance.colors.textSecondary
                        Accessible.name: qsTr("Cartella del progetto: %1").arg(text)
                    }
                    CardAction { text: qsTr("Apri cartella"); iconName: "folder"; iconSize: 15; onClicked: workspace.openProjectFolder() }
                }
                Item { implicitHeight: 4 }
            }
        }
    }

    Component {
        id: filesTab
        ScrollView {
            objectName: "workPanelFiles"
            clip: true; contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: 4
                Item { implicitHeight: 6 }
                SectionLabel { text: qsTr("IN QUESTA CHAT"); Layout.leftMargin: panel.gap + 4; Accessible.name: qsTr("File in questa chat") }
                Note {
                    objectName: "workPanelNoFiles"
                    visible: panel.files.length === 0
                    text: qsTr("Kira non ha ancora letto o modificato file in questa chat.")
                    Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap
                }
                Repeater {
                    objectName: "workPanelFileRows"
                    // A count: an unchanged number keeps every row.
                    model: panel.files.length
                    delegate: RowLayout {
                        id: fileRow
                        required property int index
                        readonly property var file: panel.files[index] || ({})
                        readonly property string state: file.writes > 0 && file.reads > 0 ? qsTr("Letto e modificato")
                            : file.writes > 0 ? qsTr("Modificato") : qsTr("Letto")
                        Layout.fillWidth: true; Layout.leftMargin: panel.gap - 4; Layout.rightMargin: panel.gap - 4
                        spacing: 2
                        Button {
                            id: fileButton
                            objectName: "workPanelFile_" + fileRow.index
                            Layout.fillWidth: true; Layout.minimumWidth: 0
                            hoverEnabled: true
                            leftPadding: 8; rightPadding: 8; topPadding: 6; bottomPadding: 6
                            Accessible.name: (fileRow.file.path || "") + " · " + fileRow.state
                            Accessible.description: qsTr("Mostra l’operazione nella chat")
                            HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                            KToolTip { visible: fileButton.hovered; text: (fileRow.file.path || "") + "\n" + qsTr("Mostra l’operazione nella chat") }
                            onClicked: panel.operationRequested(fileRow.file.row)
                            background: Rectangle {
                                radius: 8
                                color: fileButton.down ? appearance.colors.pressed : fileButton.hovered ? appearance.colors.hover : "transparent"
                                border.width: fileButton.visualFocus ? 2 : 0
                                border.color: appearance.colors.accent
                            }
                            contentItem: RowLayout {
                                spacing: 9
                                KIcon { name: fileRow.file.writes > 0 ? "pen" : "file"; ink: appearance.colors.textSecondary; Layout.preferredWidth: 15; Layout.preferredHeight: 15; Layout.alignment: Qt.AlignTop | Qt.AlignLeft; Layout.topMargin: 1; Accessible.ignored: true }
                                ColumnLayout {
                                    spacing: 1
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                    Text {
                                        text: fileRow.file.path || ""
                                        textFormat: Text.PlainText; elide: Text.ElideMiddle
                                        font.family: appearance.codeFont.family; font.pixelSize: panel.smallSize
                                        color: appearance.colors.text
                                        Layout.fillWidth: true; Layout.minimumWidth: 0
                                    }
                                    Text {
                                        text: fileRow.state
                                        textFormat: Text.PlainText; elide: Text.ElideRight
                                        font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, panel.smallSize - 1)
                                        color: fileRow.file.state === "error" ? appearance.colors.danger : appearance.colors.muted
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }
                        KButton {
                            objectName: "workPanelOpenFile_" + fileRow.index
                            iconName: "external"; iconSize: 14; subtle: true
                            implicitWidth: 30; implicitHeight: 30
                            Layout.alignment: Qt.AlignVCenter
                            toolTipText: qsTr("Apri il file")
                            Accessible.name: qsTr("Apri il file %1").arg(fileRow.file.path || "")
                            onClicked: panel.fileRequested(fileRow.file.path || "")
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.topMargin: 8; Layout.bottomMargin: 4; Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap; height: 1; color: appearance.colors.border }
                SectionLabel { text: qsTr("ARTEFATTI DEL PROGETTO"); Layout.leftMargin: panel.gap + 4; Accessible.name: qsTr("Artefatti del progetto") }
                Note {
                    visible: panel.artifacts.length === 0
                    text: qsTr("I risultati compariranno qui.")
                    Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap
                }
                Repeater {
                    model: Math.min(12, panel.artifacts.length)
                    delegate: KButton {
                        required property int index
                        readonly property var artifact: panel.artifacts[index] || ({})
                        Layout.fillWidth: true; Layout.leftMargin: panel.gap - 4; Layout.rightMargin: panel.gap - 4
                        subtle: true; leftAligned: true
                        implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                        font.pixelSize: panel.smallSize
                        iconName: "file"; iconSize: 15
                        text: artifact.rel_path || String(artifact.path || "").split("/").pop()
                        toolTipText: String(artifact.path || "")
                        Accessible.name: text
                        onClicked: workspace.openArtifact(artifact.path)
                    }
                }
                KButton {
                    objectName: "workPanelAllArtifacts"
                    Layout.fillWidth: true; Layout.leftMargin: panel.gap - 4; Layout.rightMargin: panel.gap - 4; Layout.bottomMargin: 10
                    subtle: true; leftAligned: true
                    implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    font.pixelSize: panel.smallSize
                    iconName: "projects"; iconSize: 15
                    text: qsTr("Tutti gli artefatti del progetto")
                    Accessible.name: text
                    onClicked: panel.artifactsRequested()
                }
            }
        }
    }

    Component {
        id: activityTab
        ScrollView {
            objectName: "workPanelActivity"
            clip: true; contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: 2
                Item { implicitHeight: 6 }
                SectionLabel { text: qsTr("ULTIME AZIONI"); Layout.leftMargin: panel.gap + 4; Accessible.name: qsTr("Ultime azioni di Kira") }
                Note {
                    objectName: "workPanelActivitySummary"
                    visible: text.length > 0
                    text: { localization.revision; return format.workSummary(panel.counts) }
                    Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap; Layout.bottomMargin: 4
                }
                Note {
                    objectName: "workPanelNoActivity"
                    visible: panel.actions.length === 0
                    text: qsTr("Nessuna azione di Kira in questa chat.")
                    Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap
                }
                Repeater {
                    objectName: "workPanelActionRows"
                    // A count: an unchanged number keeps every row (and its drawn icon).
                    model: panel.actions.length
                    delegate: Button {
                        id: actionRow
                        required property int index
                        readonly property var operation: panel.actions[index] || ({})
                        objectName: "workPanelAction_" + index
                        Layout.fillWidth: true; Layout.leftMargin: panel.gap - 4; Layout.rightMargin: panel.gap - 4
                        hoverEnabled: true
                        leftPadding: 8; rightPadding: 8; topPadding: 6; bottomPadding: 6
                        Accessible.name: [operation.label || "", operation.target || "", actionStatus.stateLabel, operation.error || ""].filter(function(part) { return part.length > 0 }).join(" · ")
                        Accessible.description: qsTr("Mostra l’operazione nella chat")
                        HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                        KToolTip { visible: actionRow.hovered; text: qsTr("Mostra l’operazione nella chat") }
                        onClicked: panel.operationRequested(operation.row)
                        background: Rectangle {
                            radius: 8
                            color: actionRow.down ? appearance.colors.pressed : actionRow.hovered ? appearance.colors.hover : "transparent"
                            border.width: actionRow.visualFocus ? 2 : 0
                            border.color: appearance.colors.accent
                        }
                        contentItem: RowLayout {
                            spacing: 9
                            KIcon { name: format.workKindIcon(actionRow.operation.kind); ink: appearance.colors.textSecondary; Layout.preferredWidth: 15; Layout.preferredHeight: 15; Layout.alignment: Qt.AlignTop | Qt.AlignLeft; Layout.topMargin: 1; Accessible.ignored: true }
                            ColumnLayout {
                                spacing: 1
                                Layout.fillWidth: true; Layout.minimumWidth: 0
                                Text {
                                    objectName: "workPanelActionLabel"
                                    text: actionRow.operation.label || ""
                                    textFormat: Text.PlainText; elide: Text.ElideRight
                                    // A command names itself: the code font, like the chat's receipt.
                                    font.family: actionRow.operation.code ? appearance.codeFont.family : appearance.uiFont.family
                                    font.pixelSize: actionRow.operation.code ? Math.max(9, panel.smallSize - 1) : panel.smallSize
                                    color: appearance.colors.text
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                }
                                Text {
                                    visible: text.length > 0
                                    text: actionRow.operation.target || ""
                                    textFormat: Text.PlainText; elide: Text.ElideMiddle
                                    font.family: appearance.codeFont.family; font.pixelSize: Math.max(9, panel.smallSize - 1)
                                    color: appearance.colors.muted
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                }
                                Text {
                                    visible: text.length > 0
                                    text: actionRow.operation.error || ""
                                    textFormat: Text.PlainText; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                                    font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, panel.smallSize - 1)
                                    color: actionRow.operation.state === "error" ? appearance.colors.danger : appearance.colors.warning
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                }
                            }
                            StatusIndicator {
                                id: actionStatus
                                objectName: "workPanelActionStatus"
                                state: actionRow.operation.state || "unknown"
                                animate: false
                                Layout.alignment: Qt.AlignTop; Layout.topMargin: 2
                                Accessible.ignored: true
                            }
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; Layout.topMargin: 8; Layout.bottomMargin: 4; Layout.leftMargin: panel.gap; Layout.rightMargin: panel.gap; height: 1; color: appearance.colors.border }
                KButton {
                    objectName: "workPanelActivityPage"
                    Layout.fillWidth: true; Layout.leftMargin: panel.gap - 4; Layout.rightMargin: panel.gap - 4
                    subtle: true; leftAligned: true
                    implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    font.pixelSize: panel.smallSize
                    iconName: "activity"; iconSize: 15
                    text: qsTr("Attività registrate del progetto")
                    Accessible.name: text
                    onClicked: panel.activityPageRequested()
                }
                Note { text: qsTr("Il lavoro attivo continua alla chiusura della finestra. Arresto e sospensione del sistema sono eventi distinti."); Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap; Layout.topMargin: 4 }
                Note { text: qsTr("Vista limitata a 60 esecuzioni e 600 righe. Esporta per la cronologia completa."); Layout.leftMargin: panel.gap + 4; Layout.rightMargin: panel.gap; Layout.bottomMargin: 12 }
            }
        }
    }
}
