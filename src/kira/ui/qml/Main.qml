import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
    id: window
    objectName: "mainWindow"
    // Started with the computer, Kira shows only its icon next to the clock.
    visible: !desktop.startHidden
    width: 1380
    height: 900
    minimumWidth: 880
    minimumHeight: 620
    title: workspace.project.name ? workspace.project.name + " — Kira Desktop" : "Kira Desktop"
    color: appearance.colors.background
    font.family: appearance.uiFont.family
    font.pixelSize: appearance.uiFont.pixelSize
    palette.window: appearance.colors.background
    palette.windowText: appearance.colors.text
    palette.brightText: appearance.colors.text
    palette.base: appearance.colors.surface
    palette.text: appearance.colors.text
    palette.button: appearance.colors.surfaceAlt
    palette.buttonText: appearance.colors.text
    palette.highlight: appearance.colors.accent
    palette.highlightedText: appearance.colors.accentText
    palette.placeholderText: appearance.colors.muted
    palette.mid: appearance.colors.border
    palette.dark: appearance.colors.sidebar
    palette.alternateBase: appearance.colors.surfaceAlt
    palette.light: appearance.colors.border
    palette.midlight: appearance.colors.border
    palette.shadow: appearance.colors.border
    palette.toolTipBase: appearance.colors.surfaceAlt
    palette.toolTipText: appearance.colors.text
    palette.link: appearance.colors.accent
    palette.disabled.text: appearance.colors.disabledText
    palette.disabled.buttonText: appearance.colors.disabledText
    readonly property bool compact: workspace.density === "compact" || window.height < 720
    property int page: 0
    property bool projectsOverview: false
    // The picture editor covers the chat area; the sidebar shrinks to its icons meanwhile.
    readonly property bool imageEditorShown: typeof imageEditor !== "undefined" && imageEditor !== null
        && imageEditor.open && window.page === 0
    property alias workspacePanels: panelHost
    function showChat() {
        projectsOverview = false
        page = 0
    }
    function showProjectsOverview() {
        panelHost.closeCurrent()
        projectsOverview = true
        page = 0
        workspace.refreshProjects()
    }
    onPageChanged: {
        if (page !== 0) projectsOverview = false
        panelHost.closeCurrent()
    }
    // "Apri le opzioni del modello con la chat": the stored preference opens the
    // model popover whenever a chat is shown; closing it never changes the preference.
    readonly property string modelOptionsScope: workspace.modelControlsVisible + "|" + page + "|" + projectsOverview + "|" + hasProject + "|" + workspace.sessionId
    onModelOptionsScopeChanged: if (workspace.modelControlsVisible && page === 0 && !projectsOverview && hasProject && !workspace.busy) Qt.callLater(function() { modelPopover.open() })
    readonly property bool browserFocused: workspace.web.paneVisible && (workspace.web.expanded || window.width < 1120)
    readonly property bool studioFocused: workspace.studio.paneVisible && (workspace.studio.expanded || window.width < 1120)
    readonly property bool canvasFocused: workspace.canvas.paneVisible && (workspace.canvas.expanded || window.width < 1120)
    readonly property bool visualFocused: browserFocused || studioFocused || canvasFocused
    readonly property bool motionEnabled: !appearance.reduceMotion && window.visible && window.visibility !== Window.Minimized
    readonly property bool auroraTheme: appearance.style.theme === "aurora"
    AuroraState {
        id: aura
        objectName: "auroraState"
        connected: workspace.connected
        recording: ambient.recording
        needsDecision: !!workspace.approval.approval_id || workspace.browserControlWaiting
        teamWorking: teams.busy || assistant.teamActive
        activity: workspace.activityPhase
        statusText: workbench.activityLabel
    }
    AuroraLight {
        anchors.fill: parent
        anchors.leftMargin: sidebar.visible ? sidebar.width : 0
        anchors.topMargin: appMenuBar.height + projectHeader.height
        visible: window.auroraTheme && appearance.values.ambient_light && !window.imageEditorShown
        tint: aura.light
        changing: window.motionEnabled
    }
    readonly property bool chatMotionEnabled: motionEnabled && page === 0 && !projectsOverview
    readonly property var chatIndicators: workspace.chatStatusIndicators
    readonly property bool browserPresented: window.visible && window.visibility !== Window.Minimized && page === 0 && !projectsOverview
    onBrowserPresentedChanged: workspace.web.setWindowActive(browserPresented)
    // The work panel (Sessione · File · Attività) beside the chat; closed by default.
    // "details_visible" is its preference, as it was for the details panel it replaces.
    readonly property bool detailsVisible: workspace.uiPreferences.details_visible
    readonly property real workPanelWidth: Math.round(330 + Math.max(0, appearance.uiFont.pixelSize - 13) * 12)
    // Beside the chat while the chat keeps a readable column; over it otherwise.
    readonly property bool workPanelSide: workspaceColumn.width >= workPanelWidth + 540
    property string workPanelTab: "session"
    readonly property bool detailsDrawerRequested: detailsVisible && !workPanelSide && hasProject && page === 0 && !projectsOverview && !workspace.web.paneVisible && !workspace.studio.paneVisible && !workspace.canvas.paneVisible
    readonly property bool workPanelShown: detailsPanel.visible || detailsDrawer.visible
    function toggleWorkPanel(fromKeyboard) {
        if (!hasProject || page !== 0 || projectsOverview) return
        if (workPanelShown) { closeWorkPanel(fromKeyboard); return }
        // Another side panel (Uso, Contesto…) takes the same place: the work panel replaces it.
        panelHost.closeCurrent()
        workspace.setUiPreference("details_visible", true)
        if (fromKeyboard) Qt.callLater(focusWorkPanel)
    }
    function closeWorkPanel(returnFocus) {
        if (detailsDrawer.visible) detailsDrawer.close()
        workspace.setUiPreference("details_visible", false)
        if (returnFocus !== false) detailsToggle.forceActiveFocus(Qt.TabFocusReason)
    }
    function focusWorkPanel() {
        const loader = detailsDrawer.visible ? workPanelDrawerLoader : workPanelSideLoader
        if (loader.item) loader.item.focusTabs()
        else if (detailsDrawer.visible) Qt.callLater(focusWorkPanel)
    }
    // An operation listed in the work panel, shown in the chat with its details open.
    // The row is the operation's source row: a closed block opens first, so the view shows it.
    function showOperation(row) {
        if (row < 0) return
        transcriptModel.setToolGroupExpanded(row, true)
        transcriptModel.setReceiptExpanded(row, true)
        var shown = transcriptModel.shownRow(row)
        if (shown < 0) return
        window.followOutput = false
        if (detailsDrawer.visible) detailsDrawer.close()
        conversation.forceLayout()
        conversation.positionViewAtIndex(shown, ListView.Center)
    }
    function openWorkFile(path) {
        if (!path) return
        workspace.openMessageLink(String(path).split("/").map(encodeURIComponent).join("/"))
    }
    // The composer's context gauge: tokens, fill and this chat's cost. The work panel reads the same.
    readonly property var contextGauge: {
        localization.revision
        return metricsPresenter.contextGauge(
            workspace.usageData,
            typeof chatContext !== "undefined" ? chatContext.metricsContext : ({}),
            workspace.backend,
            workspace.selectedModel,
            prompt.text,
            workspace.transcriptTokenEstimate,
            workspace.selectedModelContextWindow,
            workspace.uiPreferences.openai_api_eur_per_usd || 0
        )
    }
    // What this chat may do, as the composer's footnote and the work panel state it.
    readonly property bool permissionModeReadOnly: !workspace.selectedActiveRunId && workbench.mode !== "execute"
    readonly property bool permissionReadOnly: workbench.conversationReadOnly || permissionModeReadOnly
    readonly property bool permissionHostAccess: !permissionReadOnly && ["trusted_host", "full_access"].indexOf(workspace.project.permission) >= 0
    // Below Host fidato Codex still runs commands itself, in its own sandbox.
    readonly property bool permissionCodexCommands: workspace.backend === "codex" && !permissionHostAccess
    readonly property string permissionLevel: workbench.conversationReadOnly ? qsTr("Conversazione in sola lettura") : permissionModeReadOnly ? qsTr("Modalità in sola lettura") : workspace.project.permission === "full_access" ? qsTr("Accesso completo · file oltre il progetto e comandi come il tuo utente") : workspace.project.permission === "trusted_host" ? qsTr("Host fidato · file nel progetto, comandi come il tuo utente") : workspace.project.permission === "project_write" ? (permissionCodexCommands ? qsTr("Scrittura nel progetto") : qsTr("Scrittura nel progetto · comandi Kira non autorizzati")) : qsTr("Sola lettura")
    onDetailsDrawerRequestedChanged: syncDetailsDrawer()
    Component.onCompleted: syncDetailsDrawer()
    function syncDetailsDrawer() {
        if (!detailsDrawer) return
        if (detailsDrawerRequested) detailsDrawer.open()
        else detailsDrawer.close()
    }
    readonly property int chatFontSize: appearance.contentFont.pixelSize
    // Readable message column: 780 px at the default 14 px text, scaled with the chosen size.
    readonly property real readingColumnWidth: Math.round(780 * chatFontSize / 14)
    // Set when the window may close without asking anything (Kira is quitting, or a test ends).
    property bool closeConfirmed: false
    // Who asked the window to close (close_button, close_shortcut, menu), read by onClosing.
    property string closeOrigin: "close_button"
    property bool followOutput: true
    property bool memoryExport: false
    property string eventDetails: ""
    property bool eventDetailsIsRun: false
    readonly property string eventDetailsTitle: eventDetailsIsRun ? qsTr("Dettagli dell'esecuzione") : qsTr("Dati registrati dello strumento")
    readonly property color muted: appearance.colors.muted
    readonly property color accent: appearance.colors.accent
    readonly property bool hasProject: Boolean(workspace.project.id)
    KFormat { id: kformat }

    // Tray tools are icons; their labels appear on request, their names always.
    component ChatToolButton: KButton {
        id: toolButton
        property string label: ""
        subtle: true
        text: workspace.toolLabels ? label : ""
        implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
        implicitWidth: text.length ? Math.max(38, toolLabel.advanceWidth + 44) : 34
        font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
        toolTipText: label
        Accessible.name: label
        TextMetrics { id: toolLabel; text: toolButton.label; font: toolButton.font }
    }

    // Header actions are icons; the name is in the tooltip and the accessible name.
    component HeaderSecondaryButton: KButton {
        property string label: ""
        property string compactIcon: ""
        iconName: compactIcon
        implicitWidth: 38
        implicitHeight: 38
        subtle: true
        Accessible.name: label
        toolTipText: label
    }
    // A sidebar destination: icon and name, an optional shortcut on the right; only the icon in the rail.
    component SidebarNavButton: KButton {
        id: navButton
        property string label: ""
        property string hint: ""
        text: sidebar.rail ? "" : label
        Layout.fillWidth: true; Layout.minimumWidth: 0
        // A name too long for one line wraps on two instead of being cut.
        wrapText: !sidebar.rail && navLabelMetrics.advanceWidth > width - 62 - (hint ? navHintMetrics.advanceWidth + 12 : 0)
        implicitHeight: wrapText ? Math.max(sidebarColumn.navHeight, appearance.uiFont.pixelSize * 2 + 16) : sidebarColumn.navHeight
        subtle: true; quietSelection: true; leftAligned: !sidebar.rail
        toolTipText: sidebar.rail ? label + (hint ? " · " + hint : "") : ""
        Accessible.name: label
        Text {
            visible: !sidebar.rail && navButton.hint.length > 0 && !navButton.wrapText
            anchors.right: parent.right; anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            text: appearance.shortcutLabel(navButton.hint)
            font.family: appearance.uiFont.family
            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
            color: appearance.colors.muted
            textFormat: Text.PlainText
        }
        TextMetrics { id: navHintMetrics; text: appearance.shortcutLabel(navButton.hint); font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2) }
        TextMetrics { id: navLabelMetrics; text: navButton.label; font: navButton.font }
    }
    // Side panels share one tab strip; each panel declares its own key.
    readonly property var inspectorTabs: [
        { key: "ricerca", label: qsTr("Ricerca del progetto"), icon: "research" },
        { key: "anima", label: qsTr("Anima di Kira"), icon: "anima" },
        { key: "contesto", label: qsTr("Contesto e memoria della chat"), icon: "context" },
        { key: "memoria", label: qsTr("Memoria del progetto"), icon: "memory" },
        { key: "conoscenza", label: qsTr("Conoscenza e strumenti"), icon: "knowledge" },
        { key: "uso", label: qsTr("Uso e risorse"), icon: "usage" },
        { key: "file", label: qsTr("Artefatti del progetto"), icon: "file" },
        { key: "riprendi", label: qsTr("Riprendi lavoro"), icon: "resume" }
    ]
    function openInspector(key) {
        if (key === "ricerca") researchDialog.open()
        else if (key === "anima") soulDialog.open()
        else if (key === "contesto") chatContextDialog.open()
        else if (key === "memoria") sharedMemoryDialog.open()
        else if (key === "conoscenza") assistantTeamPanel.showEnvironment()
        else if (key === "uso") metricsDialog.open()
        else if (key === "file") artifactsDialog.open()
        else if (key === "riprendi") resumeDialog.open()
    }

    property bool restoringDraft: false
    property int commandStart: -1
    property int mentionStart: -1
    property string pickerContext: ""
    function openActions(query) { actionPalette.initialQuery = query || ""; actionPalette.open() }
    // The team chip and the "+" menu's Team entry do the same thing.
    function openTeamControls() {
        if (assistantTeamPanel.hasTeamContext) assistantTeamPanel.toggleDetails()
        else assistant.configureTeam()
    }
    // The composer's "+" menu: every tool that used to sit in the two rows under the composer.
    function composerPlusEntries(more) {
        const hasChat = workspace.sessionId.length > 0
        if (more) {
            return [
                { header: qsTr("Chat") },
                { id: "chatUsageButton", label: qsTr("Uso e costi"), accessible: qsTr("Uso"), icon: "usage", checked: panelHost.activePanel === metricsDialog, action: function() { metricsDialog.open() } },
                { id: "chatContextButton", label: chatContext.compacting ? qsTr("Compattazione…") : qsTr("Contesto e memoria"), icon: "context", enabled: hasChat, checked: panelHost.activePanel === chatContextDialog, action: function() { chatContextDialog.open() } },
                { id: "chatFilesButton", label: qsTr("Artefatti del progetto"), accessible: qsTr("File"), icon: "file", checked: panelHost.activePanel === artifactsDialog, action: function() { artifactsDialog.open() } },
                { id: "composerPlusQueue", label: qsTr("Coda del progetto"), icon: "queue", badge: workbench.pendingCount, action: function() { workbenchDialog.openSection("queue") } },
                { id: "composerPlusTriggers", label: qsTr("Automazioni e trigger"), icon: "goal", badge: workbench.activeTriggerCount, action: function() { workbenchDialog.openSection("goal") } },
                { id: "chatSoulButton", label: souls.activeName ? qsTr("Anima · %1").arg(souls.activeName) : qsTr("Anima"), accessible: souls.activeName || qsTr("Anima"), icon: "anima", enabled: souls.available, checked: panelHost.activePanel === soulDialog, tooltip: qsTr("Anima di Kira · identità e ricordi"), action: function() { soulDialog.open() } },
                { id: "chatWebSettingsButton", label: qsTr("Impostazioni web"), icon: "settings", enabled: workspace.web.available, action: function() { webDialog.open() } },
                { separator: true },
                { id: "openSpotlightButton", label: qsTr("Kira Spotlight"), accessible: qsTr("Apri Kira Spotlight"), hint: "Alt+Space", icon: "spotlight", tooltip: qsTr("Apri Kira Spotlight (Alt+Spazio · globale: kira-desktop --spotlight)"), action: function() { ambient.openSpotlight() } },
                { id: "chatToolsButton", label: qsTr("Altre azioni della chat…"), accessible: qsTr("Strumenti della chat"), hint: "Ctrl+Shift+P", icon: "actions", tooltip: qsTr("Cronologia, obiettivo, modifiche e gestione chat"), action: function() { window.commandStart = -1; window.openActions("") } },
                { id: "toolLabelsToggle", label: qsTr("Etichette accanto alle icone"), accessible: qsTr("Etichette"), icon: "labels", checked: workspace.toolLabels, tooltip: qsTr("Mostra o nascondi le etichette accanto alle icone degli strumenti"), action: function() { workspace.setToolLabels(!workspace.toolLabels) } }
            ]
        }
        return [
            { header: qsTr("Aggiungi al messaggio") },
            { id: "promptAttach", label: qsTr("Allega file o immagini"), accessible: qsTr("Allega"), icon: "attach", enabled: !prompt.attachmentBusy, tooltip: workspace.imageInputsEnabled ? qsTr("Le immagini saranno inviate solo con il messaggio. La disponibilità della visione dipende dal modello.") : qsTr("Scegli file, oppure incolla o trascina file e immagini nel messaggio"), action: function() { prompt.chooseAttachments() } },
            { id: "projectFilesButton", label: qsTr("File del progetto"), hint: "@", icon: "file", tooltip: qsTr("Cerca file e @Mentions del progetto · @ nel messaggio"), action: function() { window.mentionStart = -1; window.openProjectFiles() } },
            { id: "captureContextButton", label: qsTr("Cattura finestra attiva"), accessible: qsTr("Cattura finestra o selezione attiva"), icon: "spotlight", checked: ambient.hasCapturedContext, tooltip: qsTr("Cattura testo selezionato e finestra attiva del sistema"), action: function() { ambient.captureContextNow() } },
            { separator: true },
            { header: qsTr("Strumenti") },
            { id: "chatWebButton", label: qsTr("Browser integrato"), accessible: qsTr("Browser"), icon: "browser", enabled: workspace.web.available, checked: workspace.web.paneVisible, tooltip: qsTr("Apri il browser integrato"), action: function() { workspace.studio.hideStudio(); workspace.canvas.hideCanvas(); workspace.web.showBrowser() } },
            { id: "chatCanvasButton", label: qsTr("Canvas"), icon: "canvas", enabled: workspace.connected, checked: workspace.canvas.paneVisible, tooltip: qsTr("Apri il Canvas interattivo (Mermaid, HTML/UI, SVG, Diff)"), action: function() { workspace.web.hideBrowser(); workspace.studio.hideStudio(); workspace.canvas.toggleCanvas() } },
            { id: "chatStudioButton", label: qsTr("Studio"), icon: "studio", visible: workspace.studio.available, enabled: workspace.connected, checked: workspace.studio.paneVisible, tooltip: qsTr("Apri il mondo creativo locale di questo progetto"), action: function() { workspace.studio.showStudio() } },
            { id: "sharedMemoryButton", label: qsTr("Memoria del progetto"), icon: "memory", checked: panelHost.activePanel === sharedMemoryDialog, action: function() { sharedMemoryDialog.open() } },
            { id: "composerPlusQuestions", label: qsTr("Domande"), hint: "Ctrl+Shift+Q", icon: "questions", badge: inputs.pendingCount, action: function() { inputDialog.open() } },
            { id: "chatKnowledgeButton", label: qsTr("Conoscenza e strumenti"), accessible: qsTr("Conoscenza"), icon: "knowledge", enabled: hasChat, action: function() { assistantTeamPanel.showEnvironment() } },
            { id: "composerPlusTeam", label: qsTr("Team"), icon: "team", checked: assistantTeamPanel.expanded, action: function() { window.openTeamControls() } },
            { id: "composerPlusMore", label: qsTr("Altro: uso, contesto, anima, coda…"), icon: "more", more: true, accessible: qsTr("Altri strumenti della chat") }
        ]
    }
    // Recorded state of one run, opened from Kira's reply to it.
    function openRunDetails(runId) {
        const details = workspace.runDetailsText(runId)
        if (!details) return
        window.eventDetails = details
        window.eventDetailsIsRun = true
        eventDialog.open()
    }
    function openProjectFiles() {
        pickerContext = JSON.stringify([workspace.project.id || "", workspace.sessionId])
        projectFileDialog.initialQuery = ""
        projectFileDialog.open()
    }
    // A "/" typed in the composer opens the palette; only choosing an action
    // there consumes it. Esc and every other route leave the draft untouched.
    function chooseAction(action) {
        if (commandStart >= 0 && prompt.text.slice(commandStart, commandStart + 1) === "/") {
            prompt.remove(commandStart, commandStart + 1)
        }
        commandStart = -1
        performAction(action)
    }
    // A suggested export name: the project and what is exported, without path characters.
    function exportName(label) {
        return ((workspace.project.name || "Kira") + " - " + label).replace(/[\\/:*?"<>|]+/g, "-")
    }
    function performAction(action) {
        if (action === "new_project") newProject.open()
        else if (action === "new_chat") { window.showChat(); workspace.newChat(); prompt.forceActiveFocus() }
        else if (action === "files") { mentionStart = -1; openProjectFiles() }
        else if (["queue", "history", "archives", "changes", "goal"].indexOf(action) >= 0) workbenchDialog.openSection(action)
        else if (action === "chat_tools") workbenchDialog.openSection("chat")
        else if (action === "chat") { workbenchDialog.close(); window.showChat() }
        else if (action === "context") chatContextDialog.open()
        else if (action === "compact") {
            // Direct providers compact from the context panel; a native compaction
            // is confirmed only when it can start. Otherwise the chat tools explain why.
            if (chatContext.directContext) chatContextDialog.open()
            else if (workbench.canCompact) { workbenchDialog.openSection("chat"); workbenchDialog.confirmCompact() }
            else workbenchDialog.openSection("chat")
        }
        else if (action === "export_chat") chatMarkdownExport.open()
        else if (action === "copy_last") workbench.copyLastOutput()
        else if (["execute", "plan", "review", "recap"].indexOf(action) >= 0) {
            workbench.setMode(action)
            window.showChat()
            if (action === "recap" && !prompt.text.trim()) prompt.text = qsTr("Riepiloga la conversazione, le decisioni prese e i prossimi passi.")
            if (action === "review" && !prompt.text.trim()) prompt.text = qsTr("Esamina le modifiche del progetto e segnala problemi concreti, senza modificare file.")
            prompt.forceActiveFocus()
        }
        else if (action === "model") { window.showChat(); modelPopover.open() }
        else if (action === "research") { window.showChat(); researchDialog.open() }
        else if (action === "editor") { window.showChat(); workspace.web.hideBrowser(); workspace.studio.hideStudio(); workspace.canvas.openProjectExplorer() }
        else if (action === "checkpoint") { workbench.createCheckpoint(""); workbenchDialog.openSection("changes") }
        else if (action === "spotlight") { ambient.openSpotlight() }
        else if (action === "permissions") memoryDialog.open()
        else if (action === "memory") sharedMemoryDialog.open()
        else if (action === "team") window.page = 4
        else if (action === "usage") metricsDialog.open()
        else if (action === "settings") window.page = 3
        else if (action === "diagnostics") diagnosticsDialog.open()
        else if (action === "feedback") feedbackDialog.open()
        else if (action === "native") actionDialog.open()
    }
    Connections { target: assistant; function onOpenTeamRequested() { window.page = 4 } }
    Connections {
        target: knowledge
        function onInsertRequested(text) {
            window.page = 0
            prompt.insert(prompt.cursorPosition, (prompt.text.length ? "\n\n" : "") + text)
            prompt.forceActiveFocus()
        }
    }
    function submitComposer() {
        if (!sendButton.enabled) return
        workbench.submit(prompt.text)
    }

    onClosing: function(close) {
        if (closeConfirmed) return
        // The window only hides next to the clock, or Kira quits where there is no icon.
        close.accepted = false
        // Who closed the window, for the service's log if Kira quits: the X unless said otherwise.
        var origin = window.closeOrigin
        window.closeOrigin = "close_button"
        // After the close event: a window hidden while it handles it would show again.
        Qt.callLater(function() { desktop.windowCloseRequested(origin) })
    }
    Shortcut { sequence: "Ctrl+W"; onActivated: { window.closeOrigin = "close_shortcut"; window.close() } }
    Shortcut { sequence: "Ctrl+Q"; onActivated: desktop.requestQuit("shortcut") }
    Shortcut { sequence: "Ctrl+Shift+Q"; enabled: hasProject; onActivated: inputDialog.open() }
    Shortcut { sequence: "Ctrl+Shift+P"; onActivated: { commandStart = -1; openActions("") } }
    Shortcut { sequence: "Ctrl+K"; onActivated: actionDialog.open() }
    Shortcut { sequence: "Ctrl+B"; onActivated: workspace.cycleSidebarMode() }
    // Ctrl+Shift+D: Ctrl+Alt+B would also be AltGr+B, a character on some keyboard layouts.
    Shortcut { sequence: "Ctrl+Shift+D"; enabled: hasProject && page === 0 && !projectsOverview; onActivated: window.toggleWorkPanel(true) }
    Shortcut { sequence: "Ctrl+Shift+R"; onActivated: if (hasProject) resumeDialog.open() }
    Shortcut { sequence: "Ctrl+N"; onActivated: newProject.open() }
    Shortcut { sequence: "Ctrl+Shift+N"; enabled: hasProject; onActivated: window.performAction("new_chat") }
    Shortcut { sequence: "Ctrl+L"; onActivated: { window.showChat(); prompt.forceActiveFocus() } }
    Shortcut { sequence: "Ctrl+Shift+C"; onActivated: workspace.copyTranscript() }
    Shortcut { sequence: "Alt+Space"; onActivated: ambient.toggleSpotlight() }
    Shortcut { sequence: "Alt+Shift+P"; enabled: hasProject && workspace.sessionId.length > 0; onActivated: workspace.pinSession(workspace.sessionId, !workspace.currentSessionPinned) }
    Connections {
        target: ambient
        function onRaiseMainWindowRequested() {
            window.showChat()
            window.show()
            window.raise()
            window.requestActivate()
            prompt.forceActiveFocus()
        }
        function onDictationTextReady(target, text) {
            if (target === "composer") {
                prompt.text = workspace.draftText
                prompt.cursorPosition = prompt.text.length
                prompt.forceActiveFocus()
            }
        }
    }
    Connections {
        target: workspace
        function onPromptAccepted() { prompt.text = ""; window.followOutput = true }
        function onChatChanged() { panelHost.closeCurrent(); window.commandStart = -1; window.mentionStart = -1; window.restoringDraft = true; prompt.text = workspace.draftText; window.restoringDraft = false; window.followOutput = true }
        function onProjectCreated() { newProject.close(); window.showChat() }
        function onTranscriptChanged() { conversation.scheduleFollow() }
        function onChatLoadingChanged() {
            conversation.historyReady = false
            if (!workspace.chatLoading) conversation.scheduleFollow()
        }
    }

    Connections {
        target: workbench
        function onShowPanel(section) { workbenchDialog.openSection(section) }
        function onInvokeAction(action) { window.performAction(action) }
        function onReplaceComposer(text) {
            window.page = 0
            prompt.insert(prompt.cursorPosition, (prompt.text.length ? "\n\n" : "") + text)
            prompt.forceActiveFocus()
        }
        function onInsertFile(text) {
            if (window.pickerContext !== JSON.stringify([workspace.project.id || "", workspace.sessionId])) return
            var position = prompt.cursorPosition
            if (window.mentionStart >= 0 && prompt.text.slice(window.mentionStart, window.mentionStart + 1) === "@") {
                position = window.mentionStart
                prompt.remove(position, position + 1)
            }
            prompt.insert(position, text + " ")
            window.mentionStart = -1
            prompt.forceActiveFocus()
        }
    }

    property string chatMenuSessionId: ""
    property string chatMenuTitle: ""
    property bool chatMenuPinned: false
    property bool chatMenuUnread: false
    property bool chatMenuArchived: false
    property bool chatMenuCopyExpanded: false
    property string projectMenuId: ""
    property string projectMenuName: ""
    property string projectMenuRoot: ""
    property string deleteProjectId: ""
    property string deleteProjectName: ""
    property string deleteProjectRoot: ""
    property string exportChatSessionId: ""
    property string activeTopMenu: ""

    function promptDeleteProject(projData) {
        if (!projData || !projData.id) return
        deleteProjectId = String(projData.id)
        deleteProjectName = String(projData.name || "")
        deleteProjectRoot = String(projData.root || "")
        deleteProjectDialog.open()
    }

    function openRenameChat(sessionId, title) {
        if (!sessionId) return
        renameChatDialog.chatId = sessionId
        chatNameInput.text = title || ""
        renameChatDialog.open()
    }

    function openChatContextMenu(sessionData, targetItem) {
        if (!sessionData || !sessionData.id) return
        chatMenuSessionId = String(sessionData.id)
        chatMenuTitle = String(sessionData.title || sessionData.label || qsTr("Nuova chat"))
        chatMenuPinned = Boolean(sessionData.pinned)
        chatMenuUnread = Boolean(sessionData.unread)
        chatMenuArchived = Boolean(sessionData.archived)
        chatMenuCopyExpanded = false
        if (targetItem) {
            const pt = targetItem.mapToItem(window.contentItem, 0, targetItem.height + 4)
            chatContextMenu.x = Math.max(8, Math.min(window.width - chatContextMenu.width - 8, pt.x))
            chatContextMenu.y = Math.max(8, Math.min(window.height - chatContextMenu.implicitHeight - 16, pt.y))
        }
        chatContextMenu.open()
    }

    function openProjectContextMenu(projData, targetItem) {
        if (!projData || !projData.id) return
        projectMenuId = String(projData.id)
        projectMenuName = String(projData.name || "")
        projectMenuRoot = String(projData.root || "")
        if (targetItem) {
            const pt = targetItem.mapToItem(window.contentItem, 0, targetItem.height + 4)
            projectContextMenu.x = Math.max(8, Math.min(window.width - projectContextMenu.width - 8, pt.x))
            projectContextMenu.y = Math.max(8, Math.min(window.height - projectContextMenu.implicitHeight - 16, pt.y))
        }
        projectContextMenu.open()
    }

    function openTopMenu(menuKey, targetButton) {
        if (appTopMenuPopup.opened && activeTopMenu === menuKey) {
            appTopMenuPopup.close()
            activeTopMenu = ""
            return
        }
        activeTopMenu = menuKey
        if (targetButton) {
            const pt = targetButton.mapToItem(window.contentItem, 0, targetButton.height + 2)
            appTopMenuPopup.x = Math.max(6, Math.min(window.width - appTopMenuPopup.width - 8, pt.x))
            appTopMenuPopup.y = Math.max(24, pt.y)
        }
        if (!appTopMenuPopup.opened) appTopMenuPopup.open()
    }

    function topMenuItems(menuKey) {
        const hasChat = hasProject && workspace.sessionId.length > 0
        if (menuKey === "file") {
            return [
                { id: "menuFileNewProject", label: qsTr("Nuovo progetto…"), shortcut: "Ctrl+N", icon: "folder-plus", enabled: true, action: function() { newProject.open() } },
                { id: "menuFileNewChat", label: qsTr("Nuova chat"), shortcut: "Ctrl+Shift+N", icon: "plus", enabled: hasProject, action: function() { window.performAction("new_chat") } },
                { separator: true },
                { id: "menuFileOpenFolder", label: qsTr("Apri cartella del progetto"), shortcut: "", icon: "folder", enabled: hasProject, action: function() { workspace.openProjectFolder() } },
                { id: "menuFileAttach", label: qsTr("Allega file del progetto…"), shortcut: "@", icon: "attach", enabled: hasProject, action: function() { window.performAction("files") } },
                { separator: true },
                { id: "menuFileExportChat", label: qsTr("Esporta chat in Markdown…"), shortcut: "", icon: "export", enabled: hasChat, action: function() { window.exportChatSessionId = workspace.sessionId; chatMarkdownExport.open() } },
                { id: "menuFileExportMemory", label: qsTr("Esporta memoria del progetto…"), shortcut: "", icon: "memory", enabled: hasProject, action: function() { window.memoryExport = true; exportDialog.open() } },
                { id: "menuFileBackup", label: qsTr("Backup database locale"), shortcut: "", icon: "drive", enabled: workspace.connected, action: function() { workspace.backup() } },
                { id: "menuFileDeleteProject", label: qsTr("Elimina progetto…"), shortcut: "", icon: "trash", enabled: hasProject, action: function() { window.promptDeleteProject(workspace.project) } },
                { separator: true },
                { id: "menuFileSettings", label: qsTr("Impostazioni"), shortcut: "", icon: "settings", enabled: true, action: function() { window.page = 3 } },
                { id: "menuFileCloseWindow", label: qsTr("Chiudi finestra"), shortcut: "Ctrl+W", icon: "close", enabled: true, action: function() { window.closeOrigin = "menu"; window.close() } },
                { id: "menuFileQuit", label: qsTr("Esci da Kira"), shortcut: "Ctrl+Q", icon: "close", enabled: true, action: function() { desktop.requestQuit("menu") } }
            ]
        }
        if (menuKey === "more") {
            return [
                { id: "projectExportButton", label: qsTr("Esporta chat in Markdown…"), shortcut: "", icon: "export", enabled: hasProject, action: function() { window.memoryExport = false; exportDialog.open() } },
                { id: "menuMoreExportMemory", label: qsTr("Esporta memoria del progetto…"), shortcut: "", icon: "memory", enabled: hasProject, action: function() { window.memoryExport = true; exportDialog.open() } },
                { id: "menuMoreOpenFolder", label: qsTr("Apri cartella del progetto"), shortcut: "", icon: "folder", enabled: hasProject, action: function() { workspace.openProjectFolder() } },
                { separator: true },
                { id: "headerNewProjectButton", label: qsTr("Nuovo progetto…"), shortcut: "Ctrl+N", icon: "folder-plus", enabled: true, action: function() { newProject.open() } },
                { id: "topBarKiraAccountButton", label: kiraCloudAccount.connected ? qsTr("Account Kira") : qsTr("Accedi a Kira"), shortcut: "", icon: "user", enabled: true, action: function() { if (kiraCloudAccount.connected) { kiraCloudAccount.refresh(); accountUsage.refresh() } kiraAccountDialog.open() } },
                { id: "menuMoreSettings", label: qsTr("Impostazioni"), shortcut: "", icon: "settings", enabled: true, action: function() { window.page = 3 } }
            ]
        }
        if (menuKey === "edit") {
            return [
                { id: "menuEditSearch", label: qsTr("Cerca progetti e azioni…"), shortcut: "Ctrl+K", icon: "search", enabled: true, action: function() { actionDialog.open() } },
                { id: "menuEditPalette", label: qsTr("Tavolozza comandi…"), shortcut: "Ctrl+Shift+P", icon: "actions", enabled: true, action: function() { window.commandStart = -1; window.openActions("") } },
                { separator: true },
                { id: "menuEditCopyTranscript", label: qsTr("Copia trascrizione visibile"), shortcut: "Ctrl+Shift+C", icon: "copy", enabled: hasChat, action: function() { workspace.copyTranscript() } },
                { id: "menuEditCopyMarkdown", label: qsTr("Copia trascrizione Markdown"), shortcut: "", icon: "document", enabled: hasChat, action: function() { workspace.copySessionItem(workspace.sessionId, "markdown") } },
                { id: "menuEditCopyLast", label: qsTr("Copia ultima risposta"), shortcut: "", icon: "copy", enabled: hasChat, action: function() { workbench.copyLastOutput() } },
                { id: "menuEditCopyPath", label: qsTr("Copia percorso del progetto"), shortcut: "", icon: "link", enabled: hasProject, action: function() { workspace.copySessionItem(workspace.sessionId || "project", "path") } },
                { separator: true },
                { id: "menuEditPermissions", label: qsTr("Memoria e permessi del progetto…"), shortcut: "", icon: "lock", enabled: hasProject, action: function() { memoryDialog.open() } }
            ]
        }
        if (menuKey === "view") {
            return [
                { id: "menuViewProjects", label: qsTr("Conversazione e Progetti"), shortcut: "", icon: "projects", enabled: true, action: function() { window.showProjectsOverview() } },
                { id: "menuViewModels", label: qsTr("Modelli e Provider"), shortcut: "", icon: "models", enabled: true, action: function() { window.page = 1 } },
                { id: "menuViewActivity", label: qsTr("Attività registrate"), shortcut: "", icon: "activity", enabled: true, action: function() { window.page = 2 } },
                { id: "menuViewTeam", label: qsTr("Team del progetto"), shortcut: "", icon: "team", enabled: hasProject, action: function() { window.page = 4 } },
                { id: "menuViewSettings", label: qsTr("Impostazioni"), shortcut: "", icon: "settings", enabled: true, action: function() { window.page = 3 } },
                { separator: true },
                { id: "menuViewSidebar", label: qsTr("Alterna barra laterale"), shortcut: "Ctrl+B", icon: "sidebar", enabled: true, action: function() { workspace.cycleSidebarMode() } },
                { id: "menuViewDetails", label: window.detailsVisible ? qsTr("Nascondi pannello di lavoro") : qsTr("Mostra pannello di lavoro"), shortcut: "Ctrl+Shift+D", icon: "panel-right", enabled: hasProject, action: function() { if (window.page !== 0 || window.projectsOverview) window.showChat(); window.toggleWorkPanel(false) } },
                { id: "menuViewToolLabels", label: workspace.toolLabels ? qsTr("Nascondi etichette strumenti") : qsTr("Mostra etichette strumenti"), shortcut: "", icon: "labels", enabled: true, action: function() { workspace.setToolLabels(!workspace.toolLabels) } },
                { separator: true },
                { id: "menuViewTheme", label: appearance.dark ? qsTr("Passa al tema chiaro") : qsTr("Passa al tema scuro"), shortcut: "", icon: appearance.dark ? "sun" : "moon", enabled: true, action: function() { appearance.setOption("mode", appearance.dark ? "light" : "dark") } }
            ]
        }
        if (menuKey === "chat") {
            return [
                { id: "menuChatNew", label: qsTr("Nuova chat"), shortcut: "Ctrl+Shift+N", icon: "plus", enabled: hasProject, action: function() { window.performAction("new_chat") } },
                { id: "menuChatRename", label: qsTr("Rinomina chat…"), shortcut: "", icon: "rename", enabled: hasChat, action: function() { window.openRenameChat(workspace.sessionId, workspace.sessionTitle) } },
                { id: "menuChatPin", label: workspace.currentSessionPinned ? qsTr("Rimuovi fissaggio") : qsTr("Fissa in alto"), shortcut: "", icon: "pin", enabled: hasChat, action: function() { workspace.pinSession(workspace.sessionId, !workspace.currentSessionPinned) } },
                { id: "menuChatUnread", label: workspace.currentSessionUnread ? qsTr("Segna come letta") : qsTr("Segna come non letta"), shortcut: "", icon: "unread", enabled: hasChat, action: function() { workspace.markSessionUnread(workspace.sessionId, !workspace.currentSessionUnread) } },
                { separator: true },
                { id: "menuChatBranch", label: qsTr("Dirama chat"), shortcut: "", icon: "branch", enabled: hasChat, action: function() { workspace.branchSession(workspace.sessionId) } },
                { id: "menuChatCompact", label: qsTr("Riduci contesto (Compatta)…"), shortcut: "", icon: "context", enabled: hasChat, action: function() { window.performAction("compact") } },
                { id: "menuChatExport", label: qsTr("Esporta Markdown…"), shortcut: "", icon: "export", enabled: hasChat, action: function() { window.exportChatSessionId = workspace.sessionId; chatMarkdownExport.open() } },
                { separator: true },
                { id: "menuChatArchive", label: workbench.sessionArchived ? qsTr("Ripristina dall'archivio") : qsTr("Archivia chat"), shortcut: "", icon: "archive", enabled: hasChat, action: function() { workspace.archiveSession(workspace.sessionId, !workbench.sessionArchived) } },
                { id: "menuChatDelete", label: qsTr("Elimina chat"), shortcut: "", icon: "trash", destructive: true, enabled: hasChat, action: function() { workspace.deleteSession(workspace.sessionId) } }
            ]
        }
        if (menuKey === "tools") {
            return [
                { id: "menuToolsEditor", label: qsTr("Editor di codice Kira"), shortcut: "", icon: "code", enabled: hasProject, action: function() { window.performAction("editor") } },
                { id: "menuToolsCanvas", label: qsTr("Canvas interattivo"), shortcut: "", icon: "studio", enabled: hasProject, action: function() { window.showChat(); workspace.web.hideBrowser(); workspace.studio.hideStudio(); workspace.canvas.toggleCanvas() } },
                { id: "menuToolsBrowser", label: qsTr("Browser integrato"), shortcut: "", icon: "browser", enabled: workspace.web.available, action: function() { window.showChat(); workspace.studio.hideStudio(); workspace.canvas.hideCanvas(); workspace.web.showBrowser() } },
                { id: "menuToolsStudio", label: qsTr("Studio creativo"), shortcut: "", icon: "image", enabled: workspace.studio.available, action: function() { window.showChat(); workspace.studio.showStudio() } },
                { separator: true },
                { id: "menuToolsQueue", label: qsTr("Coda del progetto"), shortcut: "", icon: "queue", enabled: hasProject, action: function() { workbenchDialog.openSection("queue") } },
                { id: "menuToolsChanges", label: qsTr("Modifiche e Checkpoint"), shortcut: "", icon: "file", enabled: hasProject, action: function() { workbenchDialog.openSection("changes") } },
                { id: "menuToolsGoal", label: qsTr("Obiettivo autonomo e Trigger"), shortcut: "", icon: "goal", enabled: hasProject, action: function() { workbenchDialog.openSection("goal") } },
                { id: "menuToolsArchives", label: qsTr("Archivio chat"), shortcut: "", icon: "archive", enabled: hasProject, action: function() { workbenchDialog.openSection("archives") } },
                { separator: true },
                { id: "menuToolsResearch", label: qsTr("Ricerca del progetto"), shortcut: "", icon: "research", enabled: hasProject, action: function() { researchDialog.open() } },
                { id: "menuToolsSoul", label: qsTr("Anima di Kira"), shortcut: "", icon: "anima", enabled: souls.available, action: function() { soulDialog.open() } },
                { id: "menuToolsSpotlight", label: qsTr("Spotlight rapido"), shortcut: "Alt+Space", icon: "spotlight", enabled: true, action: function() { ambient.openSpotlight() } }
            ]
        }
        return [
            { id: "menuHelpGuide", label: qsTr("Guida iniziale"), shortcut: "", icon: "help", enabled: true, action: function() { onboardingDialog.open() } },
            { id: "menuHelpProviders", label: qsTr("Scegli i provider…"), shortcut: "", icon: "models", enabled: true, action: function() { window.openProviderChoice() } },
            { id: "menuHelpResume", label: qsTr("Riprendi lavoro"), shortcut: "Ctrl+Shift+R", icon: "resume", enabled: hasProject, action: function() { resumeDialog.open() } },
            { id: "menuHelpUsage", label: qsTr("Uso e risorse misurati"), shortcut: "", icon: "usage", enabled: true, action: function() { metricsDialog.open() } },
            { id: "menuHelpDiagnostics", label: qsTr("Diagnostica di sistema"), shortcut: "", icon: "details", enabled: true, action: function() { diagnosticsDialog.open() } },
            { id: "menuHelpFeedback", label: qsTr("Invia feedback…"), shortcut: "", icon: "feedback", enabled: true, action: function() { feedbackDialog.open() } },
            { id: "menuHelpUpdates", label: qsTr("Controlla aggiornamenti"), shortcut: "", icon: "update", enabled: true, action: function() { updates.check(); updateDialog.open() } }
        ]
    }

    KiraPanelHost {
        id: panelHost
        x: mainRow.x + workspaceColumn.x
        y: mainRow.y + workspaceColumn.y + workspaceStack.y
        width: workspaceColumn.width
        height: workspaceStack.height
        onPanelPresented: {
            if (workspace.web.paneVisible) workspace.web.hideBrowser()
            if (workspace.studio.paneVisible) workspace.studio.hideStudio()
            if (detailsDrawer.visible) detailsDrawer.close()
        }
    }
    Connections {
        target: workspace.web
        function onChanged() {
            if (workspace.web.paneVisible) {
                workspace.studio.hideStudio()
                panelHost.closeCurrent()
            }
        }
    }
    Connections {
        target: workspace.studio
        function onChanged() { if (workspace.studio.paneVisible) panelHost.closeCurrent() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        Rectangle {
            id: appMenuBar
            objectName: "appMenuBar"
            Layout.fillWidth: true
            implicitHeight: window.compact ? 24 : 28
            color: appearance.colors.sidebar
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: appearance.colors.border }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 12
                spacing: 2
                Repeater {
                    model: [
                        { key: "file", label: qsTr("File"), objectName: "appMenuFile" },
                        { key: "edit", label: qsTr("Modifica"), objectName: "appMenuEdit" },
                        { key: "view", label: qsTr("Visualizza"), objectName: "appMenuView" },
                        { key: "chat", label: qsTr("Chat"), objectName: "appMenuChat" },
                        { key: "tools", label: qsTr("Strumenti"), objectName: "appMenuTools" },
                        { key: "help", label: qsTr("Aiuto"), objectName: "appMenuHelp" }
                    ]
                    delegate: KButton {
                        id: topMenuBtn
                        required property var modelData
                        objectName: modelData.objectName
                        text: modelData.label
                        subtle: true
                        quietSelection: true
                        checked: appTopMenuPopup.opened && window.activeTopMenu === modelData.key
                        implicitHeight: appMenuBar.implicitHeight - 4
                        implicitWidth: Math.max(42, topMenuBtnMetrics.advanceWidth + 18)
                        font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
                        Accessible.name: modelData.label
                        TextMetrics { id: topMenuBtnMetrics; text: topMenuBtn.text; font: topMenuBtn.font }
                        onClicked: window.openTopMenu(modelData.key, topMenuBtn)
                        onHoveredChanged: {
                            if (hovered && appTopMenuPopup.opened && window.activeTopMenu !== modelData.key) {
                                window.openTopMenu(modelData.key, topMenuBtn)
                            }
                        }
                    }
                }
                Item { Layout.fillWidth: true }
            }
        }
        RowLayout {
            id: mainRow
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
        Rectangle {
            id: sidebar
            objectName: "sidebar"
            readonly property color sidebarInk: appearance.colors.sidebar
            // Whole, icon rail or hidden: the same controls, less chrome.
            readonly property bool rail: workspace.sidebarMode === "rail" || window.imageEditorShown
            visible: workspace.sidebarMode !== "hidden"
            Layout.fillHeight: true
            Layout.preferredWidth: rail ? 62 + Math.max(0, appearance.uiFont.pixelSize - 13) * 2
                : (window.width < 1080 ? 188 : 248) + Math.max(0, appearance.uiFont.pixelSize - 13) * 2
            color: Qt.rgba(sidebarInk.r, sidebarInk.g, sidebarInk.b, appearance.values.sidebar_translucent ? 0.76 : 1)
            ScrollView {
                id: sidebarScroll
                anchors.fill: parent
                padding: sidebar.rail ? 10 : 14
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ColumnLayout {
                id: sidebarColumn
                width: sidebarScroll.availableWidth
                height: Math.max(sidebarScroll.availableHeight, implicitHeight)
                spacing: window.compact ? 2 : 4
                // Short windows tighten the sidebar so every control stays in view.
                readonly property real navHeight: (window.compact ? 34 : 38) + Math.max(0, appearance.uiFont.pixelSize - 13)
                RowLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.topMargin: 10
                    Layout.bottomMargin: window.compact ? 10 : 20
                    spacing: 10
                    AuroraPortrait {
                        Layout.preferredWidth: sidebar.rail ? 40 : 44
                        Layout.preferredHeight: Layout.preferredWidth
                        status: aura
                        animate: window.motionEnabled && appearance.values.live_avatar
                    }
                    Text {
                        objectName: "appVersionLabel"
                        visible: !sidebar.rail
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: 10
                        font.family: appearance.uiFont.family
                        font.styleName: appearance.uiFont.styleName
                        font.italic: appearance.uiFont.italic
                        textFormat: Text.PlainText
                        text: "Kira Desktop"
                        color: appearance.colors.text
                        font.pixelSize: appearance.uiFont.pixelSize + 6
                        font.weight: Font.DemiBold
                        font.letterSpacing: -0.2
                    }
                    KButton {
                        objectName: "sidebarCollapseButton"
                        // The top bar has the same toggle; a narrow sidebar keeps its room for the name.
                        visible: !sidebar.rail && sidebar.width >= 230
                        iconName: "sidebar"; subtle: true
                        implicitWidth: 30; implicitHeight: 30
                        onClicked: workspace.setSidebarMode("rail")
                        toolTipText: qsTr("Riduci la barra laterale a icone · Ctrl+B")
                        Accessible.name: qsTr("Riduci la barra laterale a icone")
                    }
                }
                KButton {
                    id: newChatNav
                    objectName: "newChatButton"
                    // The first thing a sidebar offers: a fresh chat in the open project.
                    text: sidebar.rail ? "" : qsTr("Nuova chat")
                    iconName: "pen"; leftAligned: !sidebar.rail
                    Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.bottomMargin: window.compact ? 2 : 6
                    implicitHeight: sidebarColumn.navHeight
                    enabled: hasProject
                    checked: hasProject && !workspace.sessionId && window.page === 0 && !window.projectsOverview
                    quietSelection: true
                    primary: window.auroraTheme
                    tint: primary ? "transparent" : appearance.colors.accent
                    background: Rectangle {
                        radius: 10
                        color: newChatNav.primary
                            ? (newChatNav.down ? Qt.darker(appearance.colors.accent, 1.12)
                                : newChatNav.hovered ? Qt.lighter(appearance.colors.accent, 1.06) : appearance.colors.accent)
                            : newChatNav.down ? appearance.colors.pressed
                            : Qt.rgba(appearance.colors.accent.r, appearance.colors.accent.g, appearance.colors.accent.b, newChatNav.hovered ? 0.24 : 0.15)
                        opacity: newChatNav.enabled ? 1 : 0.24
                        border.width: newChatNav.visualFocus ? 2 : 1
                        border.color: newChatNav.visualFocus ? appearance.colors.text : Qt.rgba(appearance.colors.accent.r, appearance.colors.accent.g, appearance.colors.accent.b, 0.30)
                    }
                    TextMetrics { id: newChatLabelMetrics; text: newChatNav.text; font: newChatNav.font }
                    Text {
                        id: newChatHint
                        // The shortcut shows when it fits beside the name; the tooltip always has it.
                        visible: !sidebar.rail && newChatNav.width > newChatLabelMetrics.advanceWidth + implicitWidth + 64
                        anchors.right: parent.right; anchors.rightMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        text: appearance.shortcutLabel("Ctrl+Shift+N")
                        font.family: appearance.uiFont.family
                        font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                        color: newChatNav.primary ? newChatNav.foreground : appearance.colors.muted
                        textFormat: Text.PlainText
                    }
                    onClicked: { workspace.newChat(); window.showChat() }
                    Accessible.name: qsTr("Nuova chat")
                    toolTipText: qsTr("Nuova chat nel progetto · Ctrl+Shift+N")
                }
                SidebarNavButton { objectName: "actionPaletteButton"; label: qsTr("Cerca"); hint: "Ctrl+K"; iconName: "search"; onClicked: actionDialog.open(); Accessible.name: appearance.isMac ? qsTr("Cerca progetti e azioni, Comando K") : qsTr("Cerca progetti e azioni, Control K") }
                SidebarNavButton { objectName: "activityNavButton"; label: qsTr("Attività"); iconName: "activity"; checked: window.page === 2; onClicked: window.page = 2 }
                SidebarNavButton { objectName: "teamNavButton"; label: qsTr("Team"); iconName: "team"; enabled: hasProject; checked: window.page === 4; onClicked: window.page = 4 }
                SidebarNavButton {
                    objectName: "assistantEnvironmentButton"
                    label: qsTr("Conoscenza e strumenti"); iconName: "knowledge"
                    enabled: hasProject && workspace.sessionId.length > 0
                    onClicked: { window.showChat(); assistantTeamPanel.showEnvironment() }
                    toolTipText: qsTr("Conoscenza, capacità e strumenti di Kira")
                }
                SidebarNavButton { objectName: "modelsNavButton"; label: qsTr("Modelli"); iconName: "models"; checked: window.page === 1; onClicked: window.page = 1 }
                RowLayout {
                    Layout.fillWidth: true; Layout.topMargin: window.compact ? 6 : 12
                    spacing: 2
                    KButton {
                        id: projectsNavButton
                        objectName: "projectsNavButton"
                        // The section title opens the projects overview; in the rail it is the folder icon.
                        Layout.fillWidth: true; Layout.minimumWidth: 0
                        implicitHeight: sidebar.rail ? sidebarColumn.navHeight : 26 + Math.max(0, appearance.uiFont.pixelSize - 13)
                        subtle: true; quietSelection: true; leftAligned: !sidebar.rail
                        iconName: sidebar.rail ? "projects" : ""
                        checked: window.page === 0 && (window.projectsOverview || !hasProject)
                        text: sidebar.rail ? "" : workspace.sessionFilter === "pinned" ? qsTr("PROGETTI · FISSATE")
                            : workspace.sessionFilter === "unread" ? qsTr("PROGETTI · NON LETTE")
                            : workspace.sessionFilter === "archived" ? qsTr("PROGETTI · ARCHIVIATE")
                            : qsTr("PROGETTI")
                        tint: workspace.sessionFilter !== "all" ? appearance.colors.accent : appearance.colors.muted
                        font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3); font.letterSpacing: 1.1
                        onClicked: window.showProjectsOverview()
                        Accessible.name: qsTr("Progetti")
                        toolTipText: qsTr("Tutti i progetti")
                    }
                    KButton {
                        id: chatFilterButton
                        objectName: "chatFilterButton"
                        visible: !sidebar.rail
                        iconName: "filter"
                        subtle: true
                        quietSelection: true
                        checked: workspace.sessionFilter !== "all" || chatFilterMenu.opened
                        implicitWidth: Math.ceil(26 * appearance.uiFont.pixelSize / 13)
                        implicitHeight: 26 + Math.max(0, appearance.uiFont.pixelSize - 13)
                        onClicked: {
                            const pt = chatFilterButton.mapToItem(window.contentItem, 0, chatFilterButton.height + 4)
                            chatFilterMenu.x = Math.max(8, Math.min(window.width - chatFilterMenu.width - 8, pt.x))
                            chatFilterMenu.y = Math.max(8, Math.min(window.height - chatFilterMenu.implicitHeight - 16, pt.y))
                            if (chatFilterMenu.opened) chatFilterMenu.close()
                            else chatFilterMenu.open()
                        }
                        Accessible.name: qsTr("Filtra chat")
                        toolTipText: qsTr("Filtra chat (Tutte, Fissate, Non lette, Archiviate)")
                    }
                    KButton {
                        objectName: "sidebarNewProjectButton"
                        visible: !sidebar.rail
                        iconName: "plus"; iconSize: 14; subtle: true
                        implicitWidth: Math.ceil(26 * appearance.uiFont.pixelSize / 13)
                        implicitHeight: 26 + Math.max(0, appearance.uiFont.pixelSize - 13)
                        onClicked: newProject.open()
                        Accessible.name: qsTr("Nuovo progetto")
                        toolTipText: qsTr("Nuovo progetto · Ctrl+N")
                    }
                }
                Item { visible: sidebar.rail; Layout.fillHeight: true }
                ListView {
                    id: projectList
                    objectName: "projectList"
                    visible: !sidebar.rail
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 60
                    clip: true
                    spacing: 5
                    model: workspace.projects
                    ScrollBar.vertical: ScrollBar {
                        interactive: projectList.contentHeight > projectList.height
                        policy: projectList.contentHeight > projectList.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
                    }
                    delegate: Column {
                        id: projectEntry
                        required property var modelData
                        property bool expanded: true
                        readonly property bool projectMenuOpen: projectContextMenu.opened && window.projectMenuId === modelData.id
                        readonly property bool projectActionsVisible: projectEntryHover.hovered || projectRowHover.hovered || projectMenuOpen
                        width: projectList.width - (projectList.contentHeight > projectList.height ? 10 : 0)
                        spacing: 3
                        HoverHandler { id: projectEntryHover }
                        Item {
                            id: projectHeaderRow
                            width: parent.width
                            height: 36 + Math.max(0, appearance.uiFont.pixelSize - 13)
                            HoverHandler { id: projectRowHover }
                            KButton {
                                id: projectSelectButton
                                objectName: "projectSelect_" + projectEntry.modelData.id
                                anchors.fill: parent
                                cornerRadius: 8
                                forceHover: projectRowHover.hovered || projectEntry.projectMenuOpen
                                text: (workspace.project.id === projectEntry.modelData.id && projectEntry.expanded ? "▾  " : "▸  ") + projectEntry.modelData.name
                                leftAligned: true; subtle: true
                                font.weight: workspace.project.id === projectEntry.modelData.id ? Font.DemiBold : Font.Normal
                                toolTipText: projectEntry.modelData.root
                                onClicked: {
                                    if (workspace.project.id === projectEntry.modelData.id) {
                                        if (window.projectsOverview) projectEntry.expanded = true
                                        else projectEntry.expanded = !projectEntry.expanded
                                    } else {
                                        projectEntry.expanded = true
                                        workspace.openProject(projectEntry.modelData.id)
                                    }
                                    window.showChat()
                                    window.followOutput = true
                                }
                            }
                            TapHandler {
                                acceptedButtons: Qt.RightButton
                                onTapped: window.openProjectContextMenu(projectEntry.modelData, projectMenuButton)
                            }
                            Row {
                                id: projectActionsRow
                                anchors.right: parent.right; anchors.rightMargin: 3
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 1
                                opacity: projectEntry.projectActionsVisible ? 1.0 : 0.0
                                Behavior on opacity {
                                    enabled: window.motionEnabled
                                    NumberAnimation { duration: 120; easing.type: Easing.OutCubic }
                                }
                                KButton {
                                    id: projectMenuButton
                                    objectName: "projectMenu_" + projectEntry.modelData.id
                                    iconName: "more-vertical"; iconSize: 14; cornerRadius: 6; subtle: true
                                    checked: projectEntry.projectMenuOpen; quietSelection: true
                                    implicitWidth: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                    implicitHeight: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                    toolTipText: qsTr("Opzioni progetto")
                                    Accessible.name: qsTr("Opzioni progetto %1").arg(projectEntry.modelData.name)
                                    onClicked: window.openProjectContextMenu(projectEntry.modelData, projectMenuButton)
                                }
                                KButton {
                                    objectName: "projectNewChat_" + projectEntry.modelData.id
                                    iconName: "plus"; iconSize: 14; cornerRadius: 6; subtle: true
                                    implicitWidth: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                    implicitHeight: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                    toolTipText: qsTr("Nuova chat nel progetto")
                                    Accessible.name: qsTr("Nuova chat in %1").arg(projectEntry.modelData.name)
                                    onClicked: { projectEntry.expanded = true; workspace.newChatInProject(projectEntry.modelData.id); window.showChat() }
                                }
                            }
                        }
                        Column {
                            id: chatChildren
                            x: 10; width: parent.width - 10; spacing: 2
                            visible: workspace.project.id === projectEntry.modelData.id && projectEntry.expanded
                            Repeater {
                                model: chatChildren.visible ? workspace.sessions : []
                                delegate: Item {
                                    id: chatEntry
                                    required property var modelData
                                    readonly property var activity: window.chatIndicators[modelData.id] || ({})
                                    readonly property bool indicatorVisible: !!activity.state
                                    readonly property bool isPinned: Boolean(modelData.pinned)
                                    readonly property bool isUnread: Boolean(modelData.unread)
                                    readonly property bool isArchived: Boolean(modelData.archived)
                                    readonly property bool menuOpenForChat: chatContextMenu.opened && window.chatMenuSessionId === modelData.id
                                    readonly property bool actionsVisible: chatRowHover.hovered || menuOpenForChat
                                    readonly property real listY: projectEntry.y + chatChildren.y + y
                                    width: chatChildren.width; height: 34 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                    HoverHandler { id: chatRowHover }
                                    KButton {
                                        id: chatSelect
                                        objectName: "chatSelect_" + chatEntry.modelData.id
                                        anchors.fill: parent
                                        cornerRadius: 8
                                        forceHover: chatRowHover.hovered || chatEntry.menuOpenForChat
                                        text: chatEntry.modelData.title || chatEntry.modelData.label || qsTr("Nuova chat")
                                        checked: workspace.sessionId === chatEntry.modelData.id && !window.projectsOverview
                                        quietSelection: true; selectionMark: true
                                        subtle: true; leftAligned: true
                                        font.weight: chatEntry.isUnread ? Font.DemiBold : Font.Normal
                                        toolTipText: text + " · " + (chatEntry.modelData.backend === "deepseek_web" ? "DeepSeek Web" : kformat.providerLabel(chatEntry.modelData.backend) + " · " + chatEntry.modelData.model)
                                            + (chatEntry.indicatorVisible ? " · " + chatEntry.activity.label : "")
                                        Accessible.name: qsTr("Apri chat %1").arg(text)
                                            + (chatEntry.indicatorVisible ? " · " + chatEntry.activity.label : "")
                                        TapHandler {
                                            acceptedButtons: Qt.RightButton
                                            onTapped: window.openChatContextMenu(chatEntry.modelData, chatSelect)
                                        }
                                        contentItem: Item {
                                            Rectangle {
                                                id: chatUnreadDot
                                                objectName: "chatUnreadDot_" + chatEntry.modelData.id
                                                visible: chatEntry.isUnread
                                                width: 7; height: 7; radius: 3.5
                                                color: appearance.colors.accent
                                                anchors.left: parent.left; anchors.leftMargin: 4
                                                anchors.verticalCenter: parent.verticalCenter
                                            }
                                            KIcon {
                                                id: chatPinBadge
                                                objectName: "chatPinBadge_" + chatEntry.modelData.id
                                                name: "pin"
                                                visible: chatEntry.isPinned && !chatEntry.isUnread
                                                width: 11; height: 11
                                                ink: appearance.colors.accent
                                                anchors.left: parent.left; anchors.leftMargin: 3
                                                anchors.verticalCenter: parent.verticalCenter
                                            }
                                            Text {
                                                anchors.fill: parent
                                                leftPadding: (chatEntry.isUnread || chatEntry.isPinned) ? 16 : 10
                                                rightPadding: (chatEntry.actionsVisible ? chatActionsRow.width + 8 : (chatAgeLabel.visible ? chatAgeLabel.implicitWidth + 12 : 8)) + (chatEntry.indicatorVisible && !chatEntry.actionsVisible ? 16 : 0)
                                                text: chatSelect.text; font: chatSelect.font; color: chatSelect.foreground
                                                textFormat: Text.PlainText; elide: Text.ElideRight
                                                verticalAlignment: Text.AlignVCenter
                                            }
                                            Text {
                                                id: chatAgeLabel
                                                objectName: "chatAge_" + chatEntry.modelData.id
                                                anchors.right: chatEntry.indicatorVisible ? chatStatusIcon.left : parent.right
                                                anchors.rightMargin: chatEntry.indicatorVisible ? 5 : 8
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: { localization.revision; return kformat.relativeTime(chatEntry.modelData.updated_at || chatEntry.modelData.created_at) }
                                                visible: text.length > 0 && !chatEntry.actionsVisible
                                                color: appearance.colors.muted
                                                font.family: appearance.uiFont.family
                                                font.styleName: appearance.uiFont.styleName
                                                font.weight: appearance.uiFont.weight
                                                font.italic: appearance.uiFont.italic
                                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                                textFormat: Text.PlainText
                                            }
                                            StatusIndicator {
                                                id: chatStatusIcon
                                                objectName: "chatStatus_" + chatEntry.modelData.id
                                                anchors.right: parent.right; anchors.rightMargin: 5
                                                anchors.verticalCenter: parent.verticalCenter
                                                visible: chatEntry.indicatorVisible && !chatEntry.actionsVisible
                                                state: chatEntry.activity.state || "idle"
                                                diameter: 10
                                                animate: window.motionEnabled && chatEntry.visible
                                                    && chatEntry.listY + chatEntry.height > projectList.contentY
                                                    && chatEntry.listY < projectList.contentY + projectList.height
                                            }
                                        }
                                        onClicked: { const sid = chatEntry.modelData.id; window.showChat(); workspace.selectSession(sid) }
                                    }
                                    KButton {
                                        objectName: "chatRename_" + chatEntry.modelData.id
                                        anchors.right: chatActionsRow.left
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitWidth: 4
                                        implicitHeight: 20
                                        opacity: 0.0
                                        subtle: true
                                        toolTipText: qsTr("Rinomina chat"); Accessible.name: qsTr("Rinomina chat")
                                        onClicked: window.openRenameChat(chatEntry.modelData.id, chatEntry.modelData.title || "")
                                    }
                                    Row {
                                        id: chatActionsRow
                                        anchors.right: parent.right; anchors.rightMargin: 3
                                        anchors.verticalCenter: parent.verticalCenter
                                        spacing: 1
                                        opacity: chatEntry.actionsVisible ? 1.0 : 0.0
                                        Behavior on opacity {
                                            enabled: window.motionEnabled
                                            NumberAnimation { duration: 120; easing.type: Easing.OutCubic }
                                        }
                                        KButton {
                                            id: chatMenuButton
                                            objectName: "chatMenu_" + chatEntry.modelData.id
                                            iconName: "more-vertical"; iconSize: 14; cornerRadius: 6; subtle: true
                                            checked: chatEntry.menuOpenForChat; quietSelection: true
                                            implicitWidth: Math.ceil(22 * appearance.uiFont.pixelSize / 13)
                                            implicitHeight: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                            toolTipText: qsTr("Opzioni chat")
                                            Accessible.name: qsTr("Opzioni chat")
                                            onClicked: window.openChatContextMenu(chatEntry.modelData, chatMenuButton)
                                        }
                                        KButton {
                                            id: chatPinButton
                                            objectName: "chatPin_" + chatEntry.modelData.id
                                            iconName: "pin"; iconSize: 14; cornerRadius: 6; subtle: true
                                            checked: chatEntry.isPinned; quietSelection: true
                                            implicitWidth: Math.ceil(22 * appearance.uiFont.pixelSize / 13)
                                            implicitHeight: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                            toolTipText: chatEntry.isPinned ? qsTr("Rimuovi fissaggio") : qsTr("Fissa chat")
                                            Accessible.name: chatEntry.isPinned ? qsTr("Rimuovi fissaggio") : qsTr("Fissa chat")
                                            onClicked: workspace.pinSession(chatEntry.modelData.id, !chatEntry.isPinned)
                                        }
                                        KButton {
                                            id: chatArchiveButton
                                            objectName: "chatArchive_" + chatEntry.modelData.id
                                            iconName: "archive"; iconSize: 14; cornerRadius: 6; subtle: true
                                            checked: chatEntry.isArchived; quietSelection: true
                                            implicitWidth: Math.ceil(22 * appearance.uiFont.pixelSize / 13)
                                            implicitHeight: Math.ceil(24 * appearance.uiFont.pixelSize / 13)
                                            toolTipText: chatEntry.isArchived ? qsTr("Ripristina dall'archivio") : qsTr("Archivia chat")
                                            Accessible.name: chatEntry.isArchived ? qsTr("Ripristina dall'archivio") : qsTr("Archivia chat")
                                            onClicked: workspace.archiveSession(chatEntry.modelData.id, !chatEntry.isArchived)
                                        }
                                    }
                                }
                            }
                            KButton {
                                width: parent.width; implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                visible: workspace.sessionsHasMore; enabled: !workspace.sessionsLoading
                                text: qsTr("Altre chat…"); subtle: true; onClicked: workspace.loadMoreSessions()
                            }
                        }
                    }
                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; anchors.top: parent.top; anchors.topMargin: 12; width: parent.width; visible: projectList.count === 0; text: qsTr("Un progetto conserva\ncontesto, file e risultati."); color: muted; lineHeight: 1.5; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
                }
                KButton {
                    objectName: "updateChip"
                    visible: updates.available
                    text: sidebar.rail ? "" : qsTr("Aggiorna a %1").arg(updates.latestVersion)
                    iconName: "update"; Layout.fillWidth: true; implicitHeight: sidebarColumn.navHeight
                    subtle: true; quietSelection: true; checked: true; leftAligned: !sidebar.rail
                    onClicked: updateDialog.open()
                    Accessible.name: qsTr("Aggiornamento disponibile · %1").arg(updates.latestVersion)
                    toolTipText: sidebar.rail ? qsTr("Aggiornamento disponibile · %1").arg(updates.latestVersion) : ""
                }
                // A lost connection to Kira's service is said in words, not only by the dot.
                Text {
                    id: connectionLabel
                    objectName: "connectionLabel"
                    visible: !workspace.connected && !sidebar.rail
                    Layout.fillWidth: true; Layout.leftMargin: 8; Layout.rightMargin: 8
                    text: workspace.connectionText
                    color: appearance.colors.warning
                    wrapMode: Text.WordWrap; textFormat: Text.PlainText
                    font.family: appearance.uiFont.family
                    font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2)
                }
                AuroraCloud {
                    Layout.fillWidth: true
                    visible: !sidebar.rail && !window.compact && kiraCloudAccount.connected
                    onClicked: accountCard.clicked()
                }
                // The account, once: initial, name, plan and balance, the service dot, and Settings.
                RowLayout {
                    objectName: "sidebarAccountCard"
                    Layout.fillWidth: true; Layout.topMargin: window.compact ? 2 : 6
                    spacing: 2
                    KButton {
                        id: accountCard
                        objectName: "kiraAccountNavButton"
                        iconName: "user"
                        readonly property string displayName: kiraCloudAccount.connected
                            ? (kiraCloudAccount.userName || kiraCloudAccount.userEmail || qsTr("Account Kira"))
                            : qsTr("Accedi a Kira")
                        // Counted by quota: the share of the month used, never an amount.
                        readonly property string detail: !kiraCloudAccount.connected ? workspace.connectionText
                            : kiraCloudAccount.paymentRequired ? kiraCloudAccount.planName
                            : kiraCloudAccount.quotaActive ? kiraCloudAccount.planName + " · " + qsTr("quota %1%").arg(Math.round(kiraCloudAccount.monthUsedPct))
                            : kiraCloudAccount.planName + " · " + kiraCloudAccount.totalAvailableText
                        readonly property bool lowBalance: kiraCloudAccount.connected
                            && (kiraCloudAccount.quotaActive ? kiraCloudAccount.monthExhausted : kiraCloudAccount.totalAvailable <= 0)
                        Layout.fillWidth: true; Layout.minimumWidth: 0
                        implicitHeight: sidebar.rail ? sidebarColumn.navHeight : 46 + Math.max(0, appearance.uiFont.pixelSize - 13) * 2
                        subtle: true; leftAligned: true
                        onClicked: {
                            if (kiraCloudAccount.connected) {
                                kiraCloudAccount.refresh()
                                accountUsage.refresh()
                            }
                            kiraAccountDialog.open()
                        }
                        toolTipText: kiraCloudAccount.paymentRequired ? kiraCloudAccount.chatFooterText : (kiraCloudAccount.connected && kiraCloudAccount.quotaActive
                            ? qsTr("Account Kira Cloud (%1) · Quota del mese %2% · Kira Eco oggi %3%").arg(kiraCloudAccount.planName).arg(Math.round(kiraCloudAccount.monthUsedPct)).arg(Math.round(kiraCloudAccount.ecoUsedPct))
                            : kiraCloudAccount.connected
                            ? qsTr("Account Kira Cloud (%1) · Totale residuo %2").arg(kiraCloudAccount.planName).arg(kiraCloudAccount.totalAvailableText)
                            : qsTr("Accedi o registrati su Kira Cloud")) + "\n" + workspace.connectionText
                        Accessible.name: kiraCloudAccount.connected
                            ? qsTr("Account Kira: %1 · %2").arg(displayName).arg(detail)
                            : qsTr("Accedi a Kira")
                        contentItem: Item {
                            Rectangle {
                                id: accountAvatar
                                objectName: "accountAvatar"
                                width: 30; height: 30; radius: 15
                                anchors.left: parent.left; anchors.leftMargin: sidebar.rail ? (parent.width - width) / 2 : 4
                                anchors.verticalCenter: parent.verticalCenter
                                color: kiraCloudAccount.connected ? appearance.colors.accentSoft : appearance.colors.surfaceAlt
                                border.width: 1; border.color: appearance.colors.border
                                Text {
                                    visible: kiraCloudAccount.connected
                                    anchors.centerIn: parent
                                    text: accountCard.displayName.charAt(0).toUpperCase()
                                    color: appearance.colors.accent
                                    font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                                    textFormat: Text.PlainText
                                }
                                KIcon { visible: !kiraCloudAccount.connected; name: "user"; ink: appearance.colors.textSecondary; width: 16; height: 16; anchors.centerIn: parent }
                                // Kira's service: green when connected, amber otherwise.
                                Rectangle {
                                    objectName: "connectionDot"
                                    width: 9; height: 9; radius: 4.5
                                    anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: -1
                                    color: workspace.connected ? appearance.colors.success : appearance.colors.warning
                                    border.width: 2; border.color: appearance.colors.sidebar
                                    Accessible.role: Accessible.Indicator
                                    Accessible.name: workspace.connectionText
                                }
                            }
                            Column {
                                visible: !sidebar.rail
                                anchors.left: accountAvatar.right; anchors.leftMargin: 8
                                anchors.right: parent.right; anchors.rightMargin: 2
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 1
                                Text {
                                    objectName: "accountCardName"
                                    width: parent.width
                                    text: accountCard.displayName
                                    color: kiraCloudAccount.connected ? appearance.colors.text : appearance.colors.accent
                                    font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize; font.weight: Font.DemiBold
                                    elide: Text.ElideRight; textFormat: Text.PlainText
                                }
                                Text {
                                    objectName: "accountCardDetail"
                                    width: parent.width
                                    text: accountCard.detail
                                    color: accountCard.lowBalance ? appearance.colors.warning : appearance.colors.muted
                                    font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                    elide: Text.ElideRight; textFormat: Text.PlainText
                                }
                            }
                        }
                    }
                    KButton {
                        objectName: "settingsNavButton"
                        visible: !sidebar.rail
                        iconName: "gear"; subtle: true; quietSelection: true
                        implicitWidth: 30; implicitHeight: 30
                        checked: window.page === 3
                        onClicked: window.page = 3
                        Accessible.name: qsTr("Impostazioni")
                        toolTipText: qsTr("Impostazioni")
                    }
                }
                // In the rail the gear sits under the avatar.
                KButton {
                    objectName: "settingsRailButton"
                    visible: sidebar.rail
                    iconName: "gear"; subtle: true; quietSelection: true
                    Layout.fillWidth: true; implicitHeight: sidebarColumn.navHeight
                    checked: window.page === 3
                    onClicked: window.page = 3
                    Accessible.name: qsTr("Impostazioni")
                    toolTipText: qsTr("Impostazioni")
                }
            }
            }
        }
        Rectangle { visible: workspace.sidebarMode !== "hidden"; Layout.fillHeight: true; width: 1; color: appearance.colors.border }
        ColumnLayout {
            id: workspaceColumn
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
            // Covered by the picture editor: out of reach of the keyboard and the pointer meanwhile.
            enabled: !window.imageEditorShown
            Rectangle {
                id: projectHeader
                objectName: "projectHeader"
                // One bar: where you are on the left, icon actions on the right. When room
                // runs out the project name yields to the chat title.
                readonly property bool compactKicker: width < 520 + headerActions.implicitWidth
                Layout.fillWidth: true
                implicitHeight: (window.compact ? 52 : 58) + Math.max(0, appearance.uiFont.pixelSize - 13)
                color: appearance.colors.background
                Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: appearance.colors.border }
                RowLayout {
                    id: headerLayout
                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 14
                    spacing: 8
                    KButton {
                        objectName: "sidebarToggle"; iconName: "sidebar"; subtle: true; quietSelection: true
                        implicitWidth: 38; implicitHeight: 38
                        checked: workspace.sidebarMode !== "full"
                        onClicked: workspace.cycleSidebarMode()
                        toolTipText: qsTr("Barra laterale: intera, a icone o nascosta · Ctrl+B")
                        Accessible.name: workspace.sidebarMode === "full" ? qsTr("Riduci la barra laterale a icone") : workspace.sidebarMode === "rail" ? qsTr("Nascondi la barra laterale") : qsTr("Mostra la barra laterale")
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 7
                        Text {
                            id: headerKicker; objectName: "projectHeaderKicker"
                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText
                            text: window.page === 0 ? (window.projectsOverview ? "" : (workspace.project.name || "")) : ["", qsTr("Inferenza e agenti"), qsTr("Evidenza durabile"), qsTr("Preferenze"), qsTr("Collaborazione")][window.page]
                            // The chat title keeps its room; the project name yields first.
                            visible: text.length > 0 && !projectHeader.compactKicker
                            color: muted; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1)
                            elide: Text.ElideRight; Layout.maximumWidth: Math.max(80, headerLayout.width * 0.26); Layout.minimumWidth: 0
                        }
                        Text { font.family: appearance.uiFont.family; textFormat: Text.PlainText; text: "›"; color: muted; visible: headerKicker.visible; font.pixelSize: appearance.uiFont.pixelSize + 1 }
                        Text { objectName: "projectHeaderTitle"; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: window.page === 0 ? ((window.projectsOverview || (!hasProject && workspace.projects.length > 0)) ? qsTr("Progetti") : (hasProject ? workspace.sessionTitle : qsTr("Il tuo prossimo progetto"))) : ["", qsTr("Modelli"), qsTr("Attività"), qsTr("Impostazioni"), qsTr("Team del progetto")][window.page]; color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 3; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: Math.min(150, implicitWidth) }
                    }
                    Row {
                        id: headerActions
                        objectName: "projectHeaderActions"
                        spacing: 2
                        Layout.minimumWidth: implicitWidth
                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                        HeaderSecondaryButton {
                            objectName: "projectResearchButton"; label: qsTr("Ricerca"); compactIcon: "research"
                            visible: hasProject && ((window.page === 0 && !window.projectsOverview) || window.page === 4)
                            enabled: projectResearch.available
                            badge: projectResearch.pendingProposals
                            checked: panelHost.activePanel === researchDialog; quietSelection: true
                            toolTipText: projectResearch.pendingProposals > 0 ? qsTr("Ricerca del progetto · proposte dell’assistente da esaminare: %1").arg(projectResearch.pendingProposalsText) : qsTr("Ricerca del progetto")
                            Accessible.name: toolTipText
                            onClicked: researchDialog.open()
                        }
                        HeaderSecondaryButton {
                            objectName: "resumeWorkspaceButton"; label: qsTr("Riprendi"); compactIcon: "resume"
                            visible: hasProject && window.page === 0 && !window.projectsOverview
                            checked: panelHost.activePanel === resumeDialog; quietSelection: true
                            toolTipText: qsTr("Riprendi lavoro · esiti, strumenti e prove · Ctrl+Shift+R"); Accessible.name: toolTipText
                            onClicked: resumeDialog.open()
                        }
                        HeaderSecondaryButton { objectName: "quickActionsButton"; label: qsTr("Azioni"); compactIcon: "actions"; toolTipText: qsTr("Azioni rapide · Ctrl+Shift+P"); Accessible.name: toolTipText; onClicked: { window.commandStart = -1; window.openActions("") } }
                        HeaderSecondaryButton {
                            id: headerMoreButton
                            objectName: "headerMoreButton"; label: qsTr("Altro"); compactIcon: "more"
                            checked: appTopMenuPopup.opened && window.activeTopMenu === "more"; quietSelection: true
                            toolTipText: qsTr("Altro · esporta, nuovo progetto, account")
                            Accessible.name: qsTr("Altre azioni")
                            onClicked: window.openTopMenu("more", headerMoreButton)
                        }
                        // The work panel's switch, last in the bar like the panel at the right edge.
                        HeaderSecondaryButton {
                            id: detailsToggle
                            objectName: "detailsToggle"; label: qsTr("Pannello di lavoro"); compactIcon: "panel-right"
                            visible: hasProject && window.page === 0 && !window.projectsOverview
                            checked: window.workPanelShown; quietSelection: true
                            onClicked: window.toggleWorkPanel(false)
                            toolTipText: checked ? qsTr("Chiudi il pannello di lavoro · Ctrl+Shift+D") : qsTr("Apri il pannello di lavoro: sessione, file e attività · Ctrl+Shift+D")
                            Accessible.name: checked ? qsTr("Chiudi il pannello di lavoro") : qsTr("Apri il pannello di lavoro")
                        }
                    }
                    KButton {
                        objectName: "themeToggle"; iconName: appearance.dark ? "sun" : "moon"; subtle: true
                        implicitWidth: 38; implicitHeight: 38
                        onClicked: appearance.setOption("mode", appearance.dark ? "light" : "dark")
                        toolTipText: appearance.dark ? qsTr("Passa al tema chiaro") : qsTr("Passa al tema scuro")
                        Accessible.name: toolTipText
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                visible: workspace.notice.length > 0
                implicitHeight: noticeText.implicitHeight + 24
                color: appearance.colors.surfaceAlt
                RowLayout {
                    anchors.fill: parent; anchors.margins: 10; anchors.leftMargin: 26
                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; id: noticeText; Layout.fillWidth: true; text: workspace.notice; color: appearance.colors.warning; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
                    KButton { objectName: "dismissNoticeButton"; text: "×"; subtle: true; implicitWidth: Math.ceil(26 * appearance.uiFont.pixelSize / 13); implicitHeight: 26 + Math.max(0, appearance.uiFont.pixelSize - 13); toolTipText: qsTr("Chiudi avviso"); Accessible.name: toolTipText; onClicked: workspace.dismissNotice() }
                }
            }
            Rectangle {
                // «Esci quando ha finito»: the wait is said, and can be cancelled, while the window shows.
                objectName: "closingBanner"
                Layout.fillWidth: true
                visible: desktop.closingWhenDone || desktop.activity.closing_when_done === true
                implicitHeight: closingBannerRow.implicitHeight + 16
                color: appearance.colors.surfaceAlt
                RowLayout {
                    id: closingBannerRow
                    anchors.fill: parent; anchors.margins: 8; anchors.leftMargin: 24; anchors.rightMargin: 24
                    Text {
                        objectName: "closingBannerText"
                        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                        Layout.fillWidth: true
                        text: qsTr("Kira si chiude appena finisce il lavoro in corso. Le richieste in coda restano in pausa e non parte nient’altro.")
                        color: appearance.colors.text; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
                    }
                    KButton { objectName: "closingCancel"; text: qsTr("Annulla la chiusura"); primary: true; onClicked: desktop.cancelWhenDone("window") }
                }
            }
            Rectangle {
                objectName: "inputBanner"
                Layout.fillWidth: true
                visible: inputs.pendingCount > 0
                implicitHeight: inputBannerRow.implicitHeight + 16
                color: appearance.colors.surfaceAlt
                RowLayout {
                    id: inputBannerRow
                    anchors.fill: parent; anchors.margins: 8; anchors.leftMargin: 24; anchors.rightMargin: 24
                    Text {
                        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                        Layout.fillWidth: true
                        text: (inputs.pendingCount === 1 ? qsTr("%1 richiesta in attesa di risposta") : qsTr("%1 richieste in attesa di risposta")).arg(inputs.pendingCount)
                        color: appearance.colors.text; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
                    }
                    KButton { objectName: "inputPendingOpen"; text: qsTr("Domande"); primary: true; onClicked: inputDialog.open(); toolTipText: qsTr("Apri le domande · Ctrl+Shift+Q") }
                }
            }
            Rectangle {
                objectName: "browserOtherChatLogin"
                visible: workspace.approval.kind === "browser_manual_login" && !workspace.web.manualApproval
                Layout.fillWidth: true; implicitHeight: browserOtherLoginRow.implicitHeight + 16
                color: appearance.colors.surfaceAlt
                RowLayout {
                    id: browserOtherLoginRow; anchors.fill: parent; anchors.margins: 8
                    ReadText { Layout.fillWidth: true; text: qsTr("Un’altra chat attende il tuo accesso nel browser.") }
                    KButton { text: qsTr("Apri chat"); onClicked: { window.page = 0; workspace.web.showManualApproval() } }
                    KButton { text: qsTr("Annulla"); enabled: !workspace.approvalBusy; onClicked: workspace.approve("decline") }
                }
            }
            StackLayout {
                id: workspaceStack
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: window.page
                Item {
                    ColumnLayout {
                        anchors.centerIn: parent
                        width: Math.min(parent.width - 70, firstCover.visible ? 740 : 540)
                        spacing: window.compact ? 12 : 18
                        visible: !hasProject && workspace.projects.length === 0
                        AuroraWelcome {
                            id: firstCover
                            headline: qsTr("Da dove iniziamo?")
                            visible: window.auroraTheme && !window.compact && workspaceStack.width >= 650
                            Layout.fillWidth: true
                            Layout.preferredHeight: Math.min(196, workspaceStack.height * 0.255)
                        }
                        Text { visible: !firstCover.visible; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Uno spazio per lavorare.\nUn filo da ritrovare."); color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + (window.width < 1000 ? 16 : 20); font.weight: Font.Medium; lineHeight: 1.2; Layout.fillWidth: true; wrapMode: Text.Wrap }
                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Scegli una cartella, collega un modello e porta avanti il lavoro. Conversazioni, strumenti e risultati restano nel progetto, anche quando chiudi questa finestra."); color: muted; font.pixelSize: appearance.uiFont.pixelSize + 2; lineHeight: 1.45; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        KButton { objectName: "firstProjectButton"; text: qsTr("Crea il primo progetto  →"); primary: true; implicitHeight: 44 + Math.max(0, appearance.uiFont.pixelSize - 13); Layout.topMargin: 12; onClicked: newProject.open() }
                        KButton { text: qsTr("Come funziona Kira"); subtle: true; visible: !workspace.onboardingComplete; onClicked: onboardingDialog.open() }
                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Kira Desktop organizza progetti, chat e risultati. Il provider scelto esegue i compiti AI."); visible: !workspace.onboardingComplete; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); Layout.fillWidth: true; wrapMode: Text.Wrap }
                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Modelli locali o in cloud  ·  Dati sul tuo computer"); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); Layout.topMargin: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    }
                    ScrollView {
                        id: projectsOverviewScroll
                        objectName: "projectsOverviewPage"
                        anchors.fill: parent
                        visible: workspace.projects.length > 0 && (window.projectsOverview || !hasProject)
                        clip: true
                        contentWidth: availableWidth
                        ColumnLayout {
                            id: projectsOverviewColumn
                            readonly property real sideMargin: appearance.fullWidth ? 28 : (projectsOverviewScroll.availableWidth < 900 ? 24 : Math.max(28, (projectsOverviewScroll.availableWidth - 960) / 2))
                            width: projectsOverviewScroll.availableWidth
                            spacing: 14
                            AuroraWelcome {
                                id: projectCover
                                visible: window.auroraTheme && !window.compact && projectsOverviewScroll.availableWidth >= 630
                                Layout.fillWidth: true
                                Layout.leftMargin: projectsOverviewColumn.sideMargin
                                Layout.rightMargin: projectsOverviewColumn.sideMargin
                                Layout.topMargin: 22
                                Layout.preferredHeight: Math.min(208, width * 0.26)
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.leftMargin: projectsOverviewColumn.sideMargin
                                Layout.rightMargin: projectsOverviewColumn.sideMargin
                                Layout.topMargin: projectCover.visible ? 4 : 28
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 6
                                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Progetti"); color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 11; font.weight: Font.DemiBold; font.letterSpacing: -0.2; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: Text.PlainText; text: qsTr("Ordinati per ultima attività. Seleziona un progetto per aprire la conversazione o avviarne una nuova."); color: appearance.colors.textSecondary; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                }
                                KButton { objectName: "overviewNewProjectButton"; text: qsTr("Nuovo progetto"); iconName: "plus"; primary: true; onClicked: newProject.open() }
                            }
                            Repeater {
                                model: workspace.projects
                                delegate: Rectangle {
                                    id: projectCard
                                    required property int index
                                    required property var modelData
                                    objectName: "projectOverviewCard_" + modelData.id
                                    readonly property bool isCurrent: workspace.project.id === modelData.id
                                    readonly property string activityStamp: modelData.updated_at || modelData.created_at || ""
                                    readonly property string relativeActivity: { localization.revision; return kformat.relativeTime(activityStamp) }
                                    Layout.fillWidth: true
                                    Layout.leftMargin: projectsOverviewColumn.sideMargin
                                    Layout.rightMargin: projectsOverviewColumn.sideMargin
                                    implicitHeight: projectCardBody.implicitHeight + 28
                                    radius: 14
                                    color: projectCardHover.hovered ? appearance.colors.surfaceAlt : appearance.colors.surface
                                    border.width: isCurrent ? 2 : 1
                                    border.color: isCurrent ? appearance.colors.accent : appearance.colors.border
                                    HoverHandler { id: projectCardHover; cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                    TapHandler {
                                        onTapped: {
                                            if (!projectCard.isCurrent) workspace.openProject(projectCard.modelData.id)
                                            window.showChat()
                                            window.followOutput = true
                                        }
                                    }
                                    ColumnLayout {
                                        id: projectCardBody
                                        anchors.fill: parent
                                        anchors.margins: 14
                                        anchors.leftMargin: 18
                                        anchors.rightMargin: 18
                                        spacing: 8
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 10
                                            KIcon { name: "projects"; ink: projectCard.isCurrent ? appearance.colors.accent : appearance.colors.textSecondary; Layout.preferredWidth: 18; Layout.preferredHeight: 18 }
                                            Text {
                                                objectName: "projectOverviewName_" + projectCard.modelData.id
                                                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic
                                                textFormat: Text.PlainText
                                                text: projectCard.modelData.name
                                                color: appearance.colors.text
                                                font.pixelSize: appearance.uiFont.pixelSize + 3
                                                font.weight: Font.DemiBold
                                                elide: Text.ElideRight
                                                Layout.maximumWidth: Math.max(180, projectCardBody.width * 0.55)
                                            }
                                            Rectangle {
                                                visible: projectCard.isCurrent
                                                implicitWidth: currentBadgeText.implicitWidth + 14
                                                implicitHeight: 20
                                                radius: 10
                                                color: appearance.colors.accentSoft
                                                Text {
                                                    id: currentBadgeText
                                                    anchors.centerIn: parent
                                                    text: qsTr("Aperto")
                                                    textFormat: Text.PlainText
                                                    font.family: appearance.uiFont.family
                                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                                    font.weight: Font.DemiBold
                                                    color: appearance.colors.accent
                                                }
                                            }
                                            Item { Layout.fillWidth: true }
                                            Text {
                                                objectName: "projectOverviewActivity_" + projectCard.modelData.id
                                                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                                                textFormat: Text.PlainText
                                                text: projectCard.relativeActivity.length > 0 ? qsTr("Ultima attività · %1").arg(projectCard.relativeActivity) : kformat.timestamp(projectCard.activityStamp)
                                                color: muted
                                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                            }
                                        }
                                        Text {
                                            font.family: appearance.codeFont.family; font.styleName: appearance.codeFont.styleName; font.weight: appearance.codeFont.weight; font.italic: appearance.codeFont.italic
                                            textFormat: Text.PlainText
                                            text: projectCard.modelData.root || ""
                                            color: muted
                                            font.pixelSize: Math.max(10, appearance.codeFont.pixelSize - 1)
                                            elide: Text.ElideMiddle
                                            Layout.fillWidth: true
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 8
                                            KIcon {
                                                name: "lock"
                                                ink: ["trusted_host", "full_access"].indexOf(projectCard.modelData.permission) >= 0 ? appearance.colors.warning : muted
                                                Layout.preferredWidth: 13; Layout.preferredHeight: 13
                                            }
                                            Text {
                                                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                                                textFormat: Text.PlainText
                                                text: projectCard.modelData.permission === "full_access" ? qsTr("Accesso completo")
                                                    : projectCard.modelData.permission === "trusted_host" ? qsTr("Host fidato")
                                                    : projectCard.modelData.permission === "project_write" ? qsTr("Scrittura nel progetto")
                                                    : qsTr("Sola lettura")
                                                color: ["trusted_host", "full_access"].indexOf(projectCard.modelData.permission) >= 0 ? appearance.colors.warning : muted
                                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                                elide: Text.ElideRight
                                                Layout.fillWidth: true
                                            }
                                            KButton {
                                                objectName: "projectOverviewNewChat_" + projectCard.modelData.id
                                                text: qsTr("Nuova chat")
                                                iconName: "plus"
                                                subtle: true
                                                implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                onClicked: { workspace.newChatInProject(projectCard.modelData.id); window.showChat() }
                                            }
                                            KButton {
                                                objectName: "projectOverviewOpen_" + projectCard.modelData.id
                                                text: projectCard.isCurrent ? qsTr("Torna alla chat") : qsTr("Apri progetto")
                                                primary: projectCard.isCurrent
                                                subtle: !projectCard.isCurrent
                                                implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                onClicked: {
                                                    if (!projectCard.isCurrent) workspace.openProject(projectCard.modelData.id)
                                                    window.showChat()
                                                    window.followOutput = true
                                                }
                                            }
                                            KButton {
                                                id: overviewCardMenuBtn
                                                objectName: "projectOverviewMenu_" + projectCard.modelData.id
                                                iconName: "more-vertical"
                                                subtle: true
                                                implicitWidth: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                toolTipText: qsTr("Opzioni progetto")
                                                Accessible.name: qsTr("Opzioni progetto %1").arg(projectCard.modelData.name)
                                                onClicked: window.openProjectContextMenu(projectCard.modelData, overviewCardMenuBtn)
                                            }
                                        }
                                    }
                                }
                            }
                            Item { Layout.preferredHeight: 16 }
                        }
                    }
                    SplitView {
                        id: browserSplit; objectName: "browserSplit"
                        anchors.fill: parent; visible: hasProject && !window.projectsOverview; orientation: Qt.Horizontal
                        // A thin line with a wider grip: the panes beside the chat keep a quiet edge.
                        handle: Item {
                            id: splitGrip
                            implicitWidth: 6
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: splitGrip.SplitHandle.pressed || splitGrip.SplitHandle.hovered ? 3 : 1; height: parent.height
                                color: splitGrip.SplitHandle.pressed ? appearance.colors.accent : appearance.colors.border
                            }
                        }
                        ColumnLayout {
                            id: chatColumn; objectName: "chatColumn"
                            visible: !window.visualFocused
                            SplitView.fillWidth: true; SplitView.minimumWidth: 430
                            spacing: 0
                            Rectangle {
                                objectName: "resumeHint"
                                visible: workspace.resumeHintVisible
                                Layout.fillWidth: true; implicitHeight: resumeBar.implicitHeight + 14; color: appearance.colors.surface
                                Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.topMargin: 10; Layout.bottomMargin: 6
                                radius: 10; border.color: appearance.colors.border
                                RowLayout {
                                    id: resumeBar; anchors.fill: parent; anchors.margins: 7; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 10
                                    ColumnLayout {
                                        Layout.fillWidth: true; spacing: 3
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Il prossimo passo"); color: accent; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 1) }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; text: qsTr("Ritrova esiti, promemoria e strumenti con «Riprendi»."); color: appearance.colors.muted; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2) }
                                    }
                                    KButton { objectName: "hideResumeHint"; text: qsTr("Nascondi"); subtle: true; implicitHeight: 30; onClicked: workspace.setUiPreference("resume_hint_visible", false); toolTipText: qsTr("Puoi mostrare di nuovo il suggerimento dalle Impostazioni.") }
                                }
                            }
                            Rectangle {
                                objectName: "branchContextBanner"; visible: workbench.parentSessionId.length > 0
                                Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.bottomMargin: 8
                                implicitHeight: branchRow.implicitHeight + 16; color: appearance.colors.surfaceAlt; radius: 10
                                RowLayout {
                                    id: branchRow; anchors.fill: parent; anchors.margins: 8
                                    Text { text: qsTr("Diramazione di una chat esistente. Il contesto è ereditato; chat originale e file restano invariati."); font: appearance.uiFont; color: appearance.colors.muted; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                                    KButton { objectName: "openParentChatButton"; text: qsTr("Apri chat originale"); onClicked: workspace.selectSession(workbench.parentSessionId) }
                                }
                            }
                            AssistantTeamPanel {
                                id: assistantTeamPanel
                                compactCompleted: true
                                dockDetails: true
                                onMemoryRequested: chatContextDialog.open()
                                onResearchRequested: researchDialog.open()
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24
                                Layout.topMargin: implicitHeight > 0 ? 8 : 0
                            }
                            RowLayout {
                                objectName: "chatGoalAnchor"
                                visible: !!workbench.goal.objective
                                Layout.fillWidth: true; Layout.leftMargin: 28; Layout.rightMargin: 28
                                Layout.topMargin: visible ? 10 : 0; Layout.bottomMargin: visible ? 6 : 0
                                KIcon { name: "goal"; ink: appearance.colors.accent; Layout.preferredWidth: 16; Layout.preferredHeight: 16 }
                                ColumnLayout {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 2
                                    Text { objectName: "chatGoalStatus"; text: workbench.goalStatusLabel + (workbench.goalCycleLabel.length ? " · " + workbench.goalCycleLabel : ""); font: appearance.uiFont; color: appearance.colors.accent; textFormat: Text.PlainText; elide: Text.ElideRight; Layout.fillWidth: true }
                                    Text { objectName: "chatGoalText"; text: workbench.goalPreview; font: appearance.uiFont; color: muted; textFormat: Text.PlainText; elide: Text.ElideRight; maximumLineCount: 2; wrapMode: Text.Wrap; Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                }
                                KButton { objectName: "chatGoalPause"; text: qsTr("Pausa"); visible: workbench.autonomousGoal.status === "active"; enabled: workspace.connected && !workbench.loading; subtle: true; implicitHeight: 28; onClicked: workbench.pauseGoal() }
                                KButton { text: qsTr("Apri"); subtle: true; implicitHeight: 28; onClicked: workbenchDialog.openSection("goal") }
                            }
                            Item {
                                Layout.fillWidth: true; Layout.fillHeight: true
                                ListView {
                                    id: conversation
                                    objectName: "conversation"
                                    anchors.fill: parent; anchors.margins: 23
                                    anchors.bottomMargin: 10
                                    // Visible delegates own their spacing so collapsed
                                    // group members do not accumulate empty gaps.
                                    clip: true; spacing: 0; model: transcriptModel
                                    cacheBuffer: count <= 48 ? 10000000 : 320
                                    reuseItems: false
                                    // Keep layout active while replay is staged, but reveal only
                                    // after the final rows have been positioned at the latest reply.
                                    opacity: historyReady && !workspace.chatLoading ? 1 : 0
                                    enabled: historyReady && !workspace.chatLoading
                                    property bool historyReady: !workspace.chatLoading
                                    property bool followPending: false
                                    property bool layoutStepping: false
                                    function scrollToEnd() {
                                        layoutStepping = true
                                        forceLayout()
                                        if (count > 0 && count <= 48 && (!itemAtIndex(0) || !itemAtIndex(count - 1))) {
                                            if (!itemAtIndex(0)) {
                                                positionViewAtBeginning()
                                                forceLayout()
                                            }
                                            var probe = 0
                                            var steps = 0
                                            while (!itemAtIndex(count - 1) && steps < count) {
                                                while (probe + 1 < count && itemAtIndex(probe + 1)) probe++
                                                var last = itemAtIndex(probe)
                                                if (!last) break
                                                contentY = Math.max(contentY + Math.max(64, height * 0.8), last.y + Math.max(1, last.height - 1))
                                                forceLayout()
                                                steps++
                                            }
                                        }
                                        positionViewAtEnd()
                                        forceLayout()
                                        positionViewAtEnd()
                                        layoutStepping = false
                                    }
                                    function scheduleFollow() {
                                        if (workspace.chatLoading || followPending) return
                                        if (!window.followOutput && historyReady) return
                                        followPending = true
                                        Qt.callLater(finishFollow)
                                    }
                                    function finishFollow() {
                                        if (!workspace.chatLoading) {
                                            if (window.followOutput || !historyReady) {
                                                scrollToEnd()
                                            }
                                            historyReady = true
                                        }
                                        followPending = false
                                    }
                                    property int appearanceRevision: appearance.revision + localization.revision
                                    property int readingAnchorIndex: -1
                                    property real readingAnchorOffset: 0
                                    property bool appearanceRelayout: false
                                    onAppearanceRevisionChanged: preserveReadingAnchor()
                                    onWidthChanged: preserveReadingAnchor()
                                    onContentYChanged: rememberReadingAnchor()
                                    function rememberReadingAnchor() {
                                        if (layoutStepping || appearanceRelayout) return
                                        if (count > 0 && height > 0) {
                                            var minimum = originY
                                            var maximum = Math.max(minimum, minimum + contentHeight - height)
                                            if (contentY < minimum || contentY > maximum) {
                                                contentY = Math.max(minimum, Math.min(maximum, contentY))
                                                return
                                            }
                                        }
                                        if (window.followOutput) return
                                        var row = indexAt(width / 2, contentY + 1)
                                        if (row < 0) row = indexAt(width / 2, contentY + spacing + 1)
                                        var visibleItem = itemAtIndex(row)
                                        if (visibleItem) {
                                            readingAnchorIndex = row
                                            readingAnchorOffset = visibleItem.y - contentY
                                        }
                                    }
                                    function preserveReadingAnchor() {
                                        if (window.followOutput || appearanceRelayout || readingAnchorIndex < 0) return
                                        var row = readingAnchorIndex
                                        var offset = readingAnchorOffset
                                        appearanceRelayout = true
                                        cancelFlick()
                                        function applyAnchor() {
                                            conversation.forceLayout()
                                            var visibleItem = conversation.itemAtIndex(row)
                                            if (visibleItem) {
                                                var minimum = conversation.originY
                                                var maximum = Math.max(minimum, minimum + conversation.contentHeight - conversation.height)
                                                conversation.contentY = Math.max(minimum, Math.min(maximum, visibleItem.y - offset))
                                            }
                                        }
                                        Qt.callLater(function() {
                                            applyAnchor()
                                            Qt.callLater(function() {
                                                applyAnchor()
                                                conversation.appearanceRelayout = false
                                                conversation.rememberReadingAnchor()
                                            })
                                        })
                                    }
                                    function isNearYEnd() {
                                        return atYEnd || (contentHeight > 0 && height > 0 && contentY + height >= originY + contentHeight - 2)
                                    }
                                    boundsBehavior: Flickable.StopAtBounds
                                    ScrollBar.vertical: KScrollBar {
                                        id: conversationBar; objectName: "conversationScrollBar"
                                        onPressedChanged: {
                                            if (pressed) { conversation.cancelFlick(); window.followOutput = false }
                                            else window.followOutput = conversation.isNearYEnd()
                                        }
                                    }
                                    onMovementStarted: window.followOutput = false
                                    onMovementEnded: window.followOutput = isNearYEnd()
                                    onCountChanged: scheduleFollow()
                                    onContentHeightChanged: scheduleFollow()
                                    // The composer or a bar below the chat can grow after the chat opens: a
                                    // reader at the end stays there.
                                    onHeightChanged: scheduleFollow()
                                    Connections {
                                        target: transcriptModel
                                        function onModelReset() {
                                            if (!workspace.chatLoading && conversation.count > 48 && window.followOutput) {
                                                conversation.positionViewAtEnd()
                                            }
                                            conversation.scheduleFollow()
                                        }
                                    }
                                    // Keep the inspected card anchored while its height changes.
                                    // A deferred follow-to-end must also observe followOutput.
                                    function toggleOutput(item) {
                                        cancelFlick()
                                        window.followOutput = false
                                        var offset = item.y - contentY
                                        if (item.outputExpanded) offset = Math.max(0, offset)
                                        var row = item.index
                                        transcriptModel.setOutputExpanded(transcriptModel.sourceRow(row), !item.outputExpanded)
                                        function restoreAnchor() {
                                            if (item.index !== row) return
                                            conversation.forceLayout()
                                            var minimum = conversation.originY
                                            var maximum = Math.max(minimum, minimum + conversation.contentHeight - conversation.height)
                                            conversation.contentY = Math.max(minimum, Math.min(maximum, item.y - offset))
                                        }
                                        restoreAnchor()
                                        Qt.callLater(restoreAnchor)
                                    }
                                    function toggleReceipt(item) {
                                        cancelFlick()
                                        window.followOutput = false
                                        var row = item.index
                                        var offset = Math.max(0, item.y - contentY)
                                        transcriptModel.setReceiptExpanded(transcriptModel.sourceRow(row), !item.receiptExpanded)
                                        function restoreAnchor() {
                                            if (item.index !== row) return
                                            conversation.forceLayout()
                                            var minimum = conversation.originY
                                            var maximum = Math.max(minimum, minimum + conversation.contentHeight - conversation.height)
                                            conversation.contentY = Math.max(minimum, Math.min(maximum, item.y - offset))
                                        }
                                        restoreAnchor()
                                        Qt.callLater(restoreAnchor)
                                    }
                                    function toggleToolGroup(item) {
                                        cancelFlick()
                                        window.followOutput = false
                                        var row = item.index
                                        var offset = item.y - contentY
                                        // A block with a failed step opens at that step: once open, all of the
                                        // block's rows follow its header in the view.
                                        var issue = !item.toolGroupExpanded && item.toolGroupIssueOffset > 0 ? row + item.toolGroupIssueOffset : -1
                                        transcriptModel.setToolGroupExpanded(transcriptModel.sourceRow(row), !item.toolGroupExpanded)
                                        function restoreAnchor() {
                                            if (item.index !== row) return
                                            conversation.forceLayout()
                                            if (issue >= 0) {
                                                conversation.positionViewAtIndex(issue, ListView.Center)
                                                conversation.rememberReadingAnchor()
                                                return
                                            }
                                            var minimum = conversation.originY
                                            var maximum = Math.max(minimum, minimum + conversation.contentHeight - conversation.height)
                                            conversation.contentY = Math.max(minimum, Math.min(maximum, item.y - offset))
                                            conversation.rememberReadingAnchor()
                                        }
                                        restoreAnchor()
                                        Qt.callLater(restoreAnchor)
                                    }
                                    delegate: Item {
                                        id: entry
                                        objectName: "messageEntry_" + index
                                        required property string kind
                                        required property string title
                                        required property string body
                                        required property string previewBody
                                        required property bool previewTruncated
                                        required property bool outputExpanded
                                        required property string status
                                        required property string runId
                                        required property string toolId
                                        required property string command
                                        required property string raw
                                        required property var attachments
                                        required property var audio
                                        required property bool toolGroupStart
                                        required property int toolGroupCount
                                        required property bool toolGroupExpanded
                                        required property bool toolGroupHidden
                                        required property bool toolGroupAttention
                                        required property string toolGroupStatus
                                        required property var toolGroupKinds
                                        required property string receiptLabel
                                        required property string receiptTarget
                                        required property string receiptError
                                        required property string receiptState
                                        required property bool receiptExpanded
                                        required property bool receiptCode
                                        required property string toolGroupCurrent
                                        required property string toolGroupCurrentKind
                                        required property string toolGroupCurrentState
                                        required property string toolGroupNote
                                        required property var toolGroupIssues
                                        required property int toolGroupIssueOffset
                                        required property bool toolGroupLatest
                                        required property bool stepHeading
                                        required property int index
                                        property bool showSource: false
                                        property bool pooled: false
                                        // Cached and pooled delegates must never animate offscreen.
                                        readonly property bool motionAvailable: (kind === "tool" || toolGroupStart) && window.chatMotionEnabled && !pooled
                                            && visible && conversation.opacity > 0 && conversation.height > 0
                                            && workspace.selectedActiveRunId === runId && runId.length > 0
                                        property bool viewportUpdatePending: false
                                        property bool receiptInViewport: false
                                        property bool groupInViewport: false
                                        function intersectsViewport(localY, itemHeight) {
                                            var top = y + localY
                                            return top + itemHeight > conversation.contentY
                                                && top < conversation.contentY + conversation.height
                                        }
                                        function scheduleViewportUpdate() {
                                            if (!motionAvailable) {
                                                receiptInViewport = false; groupInViewport = false
                                                return
                                            }
                                            if (viewportUpdatePending) return
                                            viewportUpdatePending = true
                                            Qt.callLater(updateViewport)
                                        }
                                        function updateViewport() {
                                            viewportUpdatePending = false
                                            if (!motionAvailable) {
                                                receiptInViewport = false; groupInViewport = false
                                                return
                                            }
                                            // Sample visibility and settled bounds outside the Control's
                                            // motion binding while list rows are being rebuilt.
                                            receiptInViewport = toolReceipt.visible && card.visible
                                                && intersectsViewport(card.y + messageColumn.y + toolReceipt.y, toolReceipt.height)
                                            groupInViewport = groupHeader.visible && intersectsViewport(groupHeader.y, groupHeader.height)
                                        }
                                        Component.onCompleted: {
                                            // The list places a new row by the height it has now, before the layout's deferred
                                            // pass. Settle the message column first: one pass gives the text its width, the next
                                            // measures it. Otherwise a long text measured at a few pixels wide makes the row
                                            // thousands of pixels tall, and the list keeps building and dropping it without end.
                                            messageColumn.ensurePolished()
                                            messageColumn.ensurePolished()
                                            scheduleViewportUpdate()
                                        }
                                        onYChanged: scheduleViewportUpdate()
                                        onHeightChanged: scheduleViewportUpdate()
                                        onWidthChanged: scheduleViewportUpdate()
                                        onMotionAvailableChanged: scheduleViewportUpdate()
                                        Connections {
                                            target: conversation
                                            enabled: entry.motionAvailable || entry.showSource
                                            function onContentYChanged() {
                                                if (entry.showSource && !conversation.layoutStepping
                                                    && (entry.y + entry.height < conversation.contentY - 450
                                                        || entry.y > conversation.contentY + conversation.height + 450)) {
                                                    entry.showSource = false
                                                }
                                                entry.scheduleViewportUpdate()
                                            }
                                            function onHeightChanged() { entry.scheduleViewportUpdate() }
                                        }
                                        readonly property bool stateNeedsAttention: ["failed", "interrupted", "cancelled", "errore", "incompleto"].indexOf(status) >= 0
                                        // Message actions appear on hover or keyboard focus; Kira's latest reply keeps them.
                                        readonly property bool hoverActions: kind === "user" || kind === "assistant"
                                        readonly property bool latestReply: kind === "assistant" && index === transcriptModel.latestAssistantRow
                                        HoverHandler { id: entryHover }
                                        readonly property real previewHeight: Math.max(1, Math.floor(Math.min(144, Math.max(messageFontMetrics.lineSpacing, conversation.height - 100)) / Math.ceil(messageFontMetrics.lineSpacing))) * Math.ceil(messageFontMetrics.lineSpacing)
                                        FontMetrics { id: messageFontMetrics; font: messageText.font }
                                        ListView.onPooled: pooled = true
                                        ListView.onReused: { pooled = false; showSource = false; messageReasoning.expanded = false }
                                        width: Math.min(conversation.width - conversationBar.width - 8, appearance.fullWidth ? Infinity : window.readingColumnWidth)
                                        readonly property real targetX: Math.max(0, (conversation.width - conversationBar.width - 8 - width) / 2)
                                        x: targetX
                                        onTargetXChanged: x = targetX
                                        onXChanged: if (!pooled && x !== targetX) x = targetX
                                        visible: !toolGroupHidden && !pooled
                                        // Kira's sentence inside a block is a heading there; its message card stays hidden.
                                        readonly property bool blockSentence: kind === "assistant" && toolGroupCount > 0
                                        height: toolGroupHidden ? 0 : (groupHeader.visible ? groupHeader.height : 0)
                                            + (card.visible ? card.implicitHeight + (groupHeader.visible ? 6 : 0) : 0)
                                            + (stepHeadingText.visible ? stepHeadingText.implicitHeight + 14 : 0)
                                            + (entry.kind === "tool" || entry.blockSentence ? 3 : window.compact ? 12 : 22)
                                        ToolGroupHeader {
                                            id: groupHeader
                                            objectName: "toolGroupToggle_" + entry.index
                                            width: parent.width
                                            visible: entry.toolGroupStart
                                            operationCount: entry.toolGroupCount
                                            expanded: entry.toolGroupExpanded
                                            needsAttention: entry.toolGroupAttention
                                            // The run's latest block while the run is active: Kira is still at work in it.
                                            readonly property bool live: entry.toolGroupStart && entry.toolGroupLatest
                                                && entry.runId.length > 0 && entry.runId === workspace.selectedActiveRunId
                                            outcome: entry.toolGroupCurrentState || (live ? "running" : entry.toolGroupStatus)
                                            summaryText: {
                                                localization.revision; workspace.revision
                                                if (!entry.toolGroupStart) return ""
                                                if (!entry.toolGroupLatest) return kformat.workSummary(entry.toolGroupKinds)
                                                return kformat.turnSummary(entry.toolGroupKinds, live, kformat.humanDuration(
                                                    live ? (activityIndicator.clockRunning ? activityIndicator.elapsedText : "")
                                                         : workspace.runDurationText(entry.runId)))
                                            }
                                            issueText: { localization.revision; return entry.toolGroupStart ? kformat.issueSummary(entry.toolGroupIssues) : "" }
                                            currentText: { localization.revision; return live ? kformat.currentAction(entry.toolGroupCurrentKind, entry.toolGroupCurrent) : "" }
                                            noteText: entry.toolGroupStart && !entry.toolGroupExpanded ? entry.toolGroupNote : ""
                                            motionEnabled: entry.motionAvailable && entry.groupInViewport
                                            onClicked: conversation.toggleToolGroup(entry)
                                        }
                                        Text {
                                            // Kira's sentence inside the turn's block, as a heading before the steps it led to.
                                            id: stepHeadingText
                                            objectName: "stepHeading_" + entry.index
                                            visible: entry.stepHeading && entry.toolGroupExpanded && !entry.toolGroupHidden
                                            x: 12; width: parent.width - 24
                                            y: groupHeader.visible ? groupHeader.height + 12 : 10
                                            text: entry.stepHeading ? entry.body : ""; textFormat: Text.PlainText
                                            wrapMode: Text.Wrap; maximumLineCount: 4; elide: Text.ElideRight
                                            font.family: appearance.contentFont.family
                                            font.pixelSize: appearance.uiFont.pixelSize
                                            font.weight: Font.DemiBold
                                            color: appearance.colors.text
                                        }
                                        Rectangle {
                                            id: card
                                            // The user's bubble fits its text, pictures and delivery state, up to 75% of the column.
                                            readonly property real userContentWidth: Math.max(messageText.visible ? userTextMeasure.implicitWidth + 4 : 0,
                                                entry.attachments.length ? entry.attachments.length * 198 - 8 : 0,
                                                headerRow.visible ? messageStatus.implicitWidth : 0)
                                            width: entry.kind === "user" ? Math.min(parent.width * 0.75, Math.max(48, userContentWidth + 28)) : parent.width
                                            x: entry.kind === "user" ? parent.width - width : 0
                                            visible: (entry.toolGroupCount === 0 || entry.toolGroupExpanded) && !entry.blockSentence
                                            y: groupHeader.visible ? groupHeader.height + 6 : 0
                                            implicitHeight: messageColumn.implicitHeight + (entry.kind === "tool" ? 0 : entry.kind === "state" ? 20 : entry.kind === "user" ? 18 : 26)
                                            radius: entry.kind === "user" ? 16 : 14
                                            bottomRightRadius: entry.kind === "user" ? 4 : radius
                                            // Unwrapped width of the user's text, measured by the same kind of control that shows it
                                            // (a plain Text measures a few pixels narrower and short lines would wrap).
                                            ReadText { id: userTextMeasure; visible: false; wrapMode: TextEdit.NoWrap; textFormat: TextEdit.PlainText; font: messageText.font; text: entry.kind === "user" ? entry.body.substring(0, 2000) : ""; Accessible.ignored: true }
                                            color: entry.kind === "user" ? appearance.colors.surfaceAlt : entry.kind === "state" || entry.kind === "team" ? appearance.colors.surface : "transparent"
                                            border.width: 0; border.color: appearance.colors.border
                                            ColumnLayout {
                                                id: messageColumn
                                                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                                                anchors.margins: entry.kind === "tool" ? 0 : entry.kind === "state" ? 10 : entry.kind === "user" ? 9 : 13
                                                anchors.leftMargin: entry.kind === "tool" ? 0 : entry.kind === "state" ? 10 : entry.kind === "user" ? 14 : 13
                                                anchors.rightMargin: entry.kind === "tool" ? 0 : entry.kind === "state" ? 10 : entry.kind === "user" ? 14 : 13
                                                spacing: entry.kind === "state" ? 6 : entry.kind === "user" ? 6 : 9
                                                ToolReceipt {
                                                    id: toolReceipt
                                                    objectName: "toolReceipt_" + entry.index
                                                    visible: entry.kind === "tool"
                                                    Layout.fillWidth: true
                                                    operationLabel: entry.receiptLabel || entry.title
                                                    codeLabel: entry.receiptCode
                                                    target: entry.receiptTarget
                                                    errorPreview: entry.receiptError
                                                    outcome: entry.receiptState
                                                    motionEnabled: entry.motionAvailable && entry.receiptInViewport
                                                    expanded: entry.receiptExpanded
                                                    onClicked: conversation.toggleReceipt(entry)
                                                }
                                                RowLayout {
                                                    id: headerRow
                                                    // Inside the user's bubble only a delivery state needs a row; its actions sit beside it.
                                                    visible: (entry.kind !== "tool" || entry.receiptExpanded) && (entry.kind !== "user" || entry.status.length > 0)
                                                    Layout.fillWidth: true
                                                    Rectangle {
                                                        visible: entry.kind === "state"
                                                        implicitWidth: stateTitle.implicitWidth + 16
                                                        implicitHeight: 23
                                                        radius: 7
                                                        color: entry.stateNeedsAttention ? appearance.colors.dangerBackground : appearance.colors.successBackground
                                                        Text {
                                                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic
                                                            id: stateTitle; objectName: "stateTitle_" + entry.index
                                                            anchors.centerIn: parent
                                                            textFormat: Text.PlainText; text: entry.title
                                                            color: entry.stateNeedsAttention ? appearance.colors.danger : appearance.colors.success
                                                            font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); font.weight: Font.DemiBold
                                                        }
                                                    }
                                                    Image { visible: entry.kind === "assistant"; source: "image://kira-face/default"; sourceSize.width: Math.max(20, Math.round(20 * Screen.devicePixelRatio)); sourceSize.height: Math.max(20, Math.round(20 * Screen.devicePixelRatio)); Layout.preferredWidth: 20; Layout.preferredHeight: 20; fillMode: Image.PreserveAspectFit; smooth: true; mipmap: false; Accessible.ignored: true }
                                                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; visible: entry.kind !== "state" && entry.kind !== "user"; textFormat: Text.PlainText; text: entry.kind === "tool" ? "⌘  " + entry.title : entry.kind === "assistant" ? "Kira" : entry.title; color: entry.kind === "assistant" ? appearance.colors.text : accent; font.pixelSize: entry.kind === "assistant" ? appearance.uiFont.pixelSize : Math.max(8, appearance.uiFont.pixelSize - 2); font.weight: Font.DemiBold; Layout.fillWidth: entry.kind !== "assistant"; elide: Text.ElideRight }
                                                    Item { visible: entry.kind === "user"; Layout.fillWidth: true }
                                                    Item { visible: entry.kind === "state"; Layout.fillWidth: true }
                                                    Text { visible: messageDuration.visible; text: "·"; textFormat: Text.PlainText; color: muted; font: messageDuration.font; Accessible.ignored: true }
                                                    Text { id: messageDuration; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; objectName: "messageDuration_" + entry.index; textFormat: Text.PlainText; text: { workspace.revision; if (entry.kind !== "assistant" || !entry.runId) return ""; if (entry.runId === workspace.selectedActiveRunId && activityIndicator.clockRunning) return activityIndicator.elapsedText; return workspace.runDurationText(entry.runId) || "" } color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); visible: entry.kind === "assistant" && text.length > 0 }
                                                    Text { visible: entry.kind === "assistant" && messageStatus.text.length > 0; text: "·"; textFormat: Text.PlainText; color: muted; font: messageDuration.font; Accessible.ignored: true }
                                                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; id: messageStatus; objectName: "messageStatus_" + entry.index; Layout.maximumWidth: entry.kind === "user" ? messageColumn.width : Infinity; Layout.minimumWidth: 0; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: { localization.revision; return kformat.messageStatus(entry.status) } color: entry.status === "errore" || entry.status === "incompleto" ? appearance.colors.danger : muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - (entry.kind === "assistant" ? 1 : 3)); visible: entry.kind !== "state"
                                                        // Kira's state opens the run's recorded details, like the action beside it.
                                                        HoverHandler { enabled: entry.kind === "assistant" && entry.runId.length > 0; cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                                        TapHandler { enabled: entry.kind === "assistant" && entry.runId.length > 0; onTapped: window.openRunDetails(entry.runId) } }
                                                    Item { visible: entry.kind === "assistant"; Layout.fillWidth: true }
                                                    RowLayout {
                                                        id: messageActions
                                                        objectName: "messageActions_" + entry.index
                                                        // The user's actions sit beside the bubble, Kira's at the end of its header.
                                                        parent: entry.kind === "user" ? userActionsHost : headerRow
                                                        readonly property bool focused: detailsButton.activeFocus || commandCopyButton.activeFocus || runDetailsButton.activeFocus || sourceButton.activeFocus || openTeamButton.activeFocus || copyButton.activeFocus
                                                        readonly property bool revealed: !entry.hoverActions || entry.latestReply || entryHover.hovered || focused
                                                        readonly property real iconButtonSize: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                        spacing: entry.hoverActions ? 2 : 5
                                                        opacity: revealed ? 1 : 0
                                                        Behavior on opacity { enabled: window.motionEnabled; NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                                                        KButton { id: detailsButton; objectName: "messageDetails_" + entry.index; text: entry.kind === "state" ? qsTr("Dettagli") : qsTr("Dati"); subtle: true; implicitHeight: entry.hoverActions ? messageActions.iconButtonSize : 23 + Math.max(0, appearance.uiFont.pixelSize - 13); implicitWidth: entry.kind === "state" ? 65 : 38; visible: entry.raw.length > 0; Accessible.name: entry.kind === "state" ? qsTr("Apri dettagli esecuzione") : entry.kind === "team" ? qsTr("Apri dati del team") : qsTr("Apri dati dello strumento"); onClicked: { window.eventDetails = entry.raw; window.eventDetailsIsRun = entry.kind === "state"; eventDialog.open() } }
                                                        KButton { id: commandCopyButton; objectName: "commandCopy_" + entry.index; text: qsTr("Copia comando"); subtle: true; implicitHeight: 23 + Math.max(0, appearance.uiFont.pixelSize - 13); implicitWidth: Math.ceil(105 * appearance.uiFont.pixelSize / 13); visible: entry.kind === "tool" && entry.command.length > 0; onClicked: workspace.copy(entry.command) }
                                                        KButton { id: runDetailsButton; objectName: "messageRunDetails_" + entry.index; text: ""; iconName: "details"; iconSize: 16; cornerRadius: 8; toolTipText: qsTr("Dettagli"); subtle: true; implicitHeight: messageActions.iconButtonSize; implicitWidth: messageActions.iconButtonSize; visible: entry.kind === "assistant" && entry.runId.length > 0; onClicked: window.openRunDetails(entry.runId); Accessible.name: qsTr("Apri dettagli esecuzione") }
                                                        KButton { id: sourceButton; objectName: "messageSource_" + entry.index; text: ""; iconName: entry.showSource ? "document" : "code"; iconSize: 16; cornerRadius: 8; toolTipText: entry.showSource ? qsTr("Formattato") : qsTr("Testo"); subtle: true; implicitHeight: messageActions.iconButtonSize; implicitWidth: messageActions.iconButtonSize; visible: entry.kind === "assistant" && entry.body.length > 0; onClicked: entry.showSource = !entry.showSource; Accessible.name: entry.showSource ? qsTr("Mostra messaggio formattato") : qsTr("Mostra Markdown originale") }
                                                        KButton { id: openTeamButton; objectName: "messageOpenTeam_" + entry.index; text: qsTr("Apri Team"); subtle: true; visible: entry.kind === "team" && entry.command.length > 0; onClicked: assistant.openTeam(entry.command) }
                                                        KButton { id: copyButton; objectName: "messageCopy_" + entry.index; text: entry.hoverActions ? "" : qsTr("Copia"); iconName: entry.hoverActions ? "copy" : ""; iconSize: 16; cornerRadius: entry.hoverActions ? 8 : 10; toolTipText: entry.hoverActions ? qsTr("Copia") : ""; subtle: true; implicitHeight: entry.hoverActions ? messageActions.iconButtonSize : 23 + Math.max(0, appearance.uiFont.pixelSize - 13); implicitWidth: entry.hoverActions ? messageActions.iconButtonSize : Math.ceil(48 * appearance.uiFont.pixelSize / 13); visible: entry.body.length > 0; onClicked: workspace.copy(entry.body); Accessible.name: qsTr("Copia messaggio o risultato originale") }
                                                    }
                                                }
                                                MessageReasoning {
                                                    id: messageReasoning
                                                    objectName: "messageReasoning_" + entry.index
                                                    // Only Kira's first reply to a run carries that run's reasoning.
                                                    runId: entry.kind === "assistant" && entry.runId.length > 0 && transcriptModel.firstReplyRows[entry.runId] === entry.index ? entry.runId : ""
                                                    indexKey: String(entry.index)
                                                    availableWidth: messageColumn.width
                                                    maximumBodyHeight: Math.max(80, Math.min(260, conversation.height * 0.4))
                                                    Layout.fillWidth: true
                                                }
                                                ImageAttachments { objectName: "messageImages_" + entry.index; images: entry.attachments; generated: entry.kind === "assistant"; editPhotos: entry.kind === "user"; Layout.fillWidth: true; Layout.preferredHeight: implicitHeight }
                                                AudioClip {
                                                    objectName: "messageAudio_" + entry.index
                                                    audio: entry.kind === "assistant" && entry.audio ? entry.audio : ({})
                                                    Layout.fillWidth: true; Layout.maximumWidth: 760; Layout.preferredHeight: implicitHeight
                                                    onSaveRequested: function(clip) { audioSaveDialog.audio = clip; audioSaveDialog.suggestedName = String(clip.name || "kira-audio.wav"); audioSaveDialog.open() }
                                                }
                                                ReadText {
                                                    id: messageText
                                                    objectName: "messageText_" + entry.index
                                                    Layout.fillWidth: true
                                                    visible: entry.body.length > 0 && (entry.kind !== "tool" || entry.receiptExpanded)
                                                    Layout.maximumHeight: entry.kind === "tool" && !entry.outputExpanded ? entry.previewHeight : Infinity
                                                    clip: entry.kind === "tool" && !entry.outputExpanded
                                                    textFormat: entry.kind === "assistant" && !entry.showSource ? TextEdit.RichText : TextEdit.PlainText
                                                    text: (entry.kind === "tool" && entry.toolGroupCount > 0 && !entry.toolGroupExpanded) ? "" : (entry.kind === "assistant" && !entry.showSource ? markdownRenderer.renderForAppearance(entry.body, appearance.revision + localization.revision) : entry.kind === "tool" && !entry.outputExpanded ? entry.previewBody : entry.body)
                                                    onLinkActivated: function(link) { workspace.openMessageLink(link) }
                                                    font.family: entry.kind === "tool" || entry.showSource ? appearance.codeFont.family : appearance.contentFont.family
                                                    font.styleName: entry.kind === "tool" || entry.showSource ? appearance.codeFont.styleName : appearance.contentFont.styleName
                                                    font.weight: entry.kind === "tool" || entry.showSource ? appearance.codeFont.weight : appearance.contentFont.weight
                                                    font.italic: entry.kind === "tool" || entry.showSource ? appearance.codeFont.italic : appearance.contentFont.italic
                                                    font.pixelSize: entry.kind === "tool" || entry.showSource ? appearance.codeFont.pixelSize : entry.kind === "state" ? Math.max(11, window.chatFontSize - 2) : window.chatFontSize
                                                    selectionColor: appearance.colors.selection
                                                    selectedTextColor: appearance.colors.selectedText
                                                    color: entry.kind === "state" ? (entry.stateNeedsAttention ? appearance.colors.danger : muted) : entry.kind === "tool" || entry.showSource ? appearance.colors.codeText : appearance.colors.text
                                                }
                                                KButton {
                                                    objectName: "outputToggle_" + entry.index
                                                    text: entry.outputExpanded ? qsTr("Riduci") : qsTr("Mostra tutto")
                                                    visible: entry.kind === "tool" && entry.receiptExpanded && (entry.previewTruncated || entry.outputExpanded || messageText.implicitHeight > entry.previewHeight)
                                                    subtle: true
                                                    implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                                    Layout.alignment: Qt.AlignLeft
                                                    onClicked: conversation.toggleOutput(entry)
                                                    Accessible.name: entry.outputExpanded ? qsTr("Riduci risultato dello strumento") : qsTr("Mostra tutto il risultato dello strumento")
                                                    toolTipText: entry.outputExpanded ? qsTr("Torna all'anteprima") : qsTr("Apri il risultato disponibile nella cronologia")
                                                }
                                            }
                                        }
                                        Item {
                                            id: userActionsHost
                                            objectName: "userActionsHost_" + entry.index
                                            visible: entry.kind === "user" && card.visible
                                            width: messageActions.implicitWidth; height: messageActions.implicitHeight
                                            x: Math.max(0, card.x - width - 6)
                                            y: card.y + card.height - height
                                        }
                                    }
                                }
                                Flickable {
                                    id: emptyConversationScroll
                                    objectName: "emptyConversationScroll"
                                    anchors.fill: parent; anchors.margins: 23; anchors.bottomMargin: 10
                                    visible: conversation.count === 0 && conversation.historyReady && !workspace.chatLoading
                                    clip: true
                                    contentWidth: width
                                    contentHeight: Math.max(height, emptyConversationHint.implicitHeight)
                                    boundsBehavior: Flickable.StopAtBounds
                                    ScrollBar.vertical: KScrollBar {}
                                    ColumnLayout {
                                        id: emptyConversationHint
                                        objectName: "emptyConversationHint"
                                        width: Math.min(emptyConversationScroll.width, window.auroraTheme ? 760 : 520)
                                        x: Math.max(0, (emptyConversationScroll.width - width) / 2)
                                        y: Math.max(0, (emptyConversationScroll.height - implicitHeight) / 2)
                                        spacing: 12
                                        AuroraWelcome {
                                            id: chatCover
                                            visible: window.auroraTheme && emptyConversationScroll.height >= 390 && emptyConversationScroll.width >= 540
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: Math.min(206, width * 0.27)
                                        }
                                        Text { visible: !chatCover.visible; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Ripartiamo da qui."); color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 12; font.weight: Font.Medium; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Chiedi di leggere un file, applicare una modifica e controllare il risultato. Vedrai le chiamate agli strumenti e gli esiti confermati dal servizio."); color: muted; font.pixelSize: appearance.uiFont.pixelSize; wrapMode: Text.WordWrap; lineHeight: 1.45; Layout.fillWidth: true }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Seleziona modello e permessi prima di iniziare."); color: accent; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                    }
                                }
                                Text {
                                    objectName: "chatHistoryLoading"
                                    anchors.centerIn: parent
                                    visible: workspace.chatLoading || !conversation.historyReady
                                    text: qsTr("Caricamento della chat…")
                                    textFormat: Text.PlainText
                                    color: muted
                                    font: appearance.uiFont
                                }
                                KButton {
                                    objectName: "jumpToLatestButton"
                                    readonly property real availableRight: parent.width - 23 - (conversationBar.visible ? conversationBar.width + 12 : 0)
                                    x: Math.max(23, Math.min(availableRight - width, Math.round((23 + availableRight - width) / 2)))
                                    anchors.bottom: parent.bottom
                                    anchors.bottomMargin: 16
                                    z: 4
                                    text: qsTr("↓  Ultimi aggiornamenti")
                                    visible: !window.followOutput && conversation.historyReady && !workspace.chatLoading
                                    onClicked: { window.followOutput = true; conversation.scrollToEnd() }
                                }
                            }
                            RunErrorPanel {
                                failure: workspace.runFailure
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 8
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                                onReportRequested: runErrorReportDialog.open()
                                onDetailsRequested: function(details) {
                                    window.eventDetails = details
                                    window.eventDetailsIsRun = true
                                    eventDialog.open()
                                }
                            }
                            ReasoningSummary {
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 4
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                                maximumBodyHeight: Math.max(64, Math.min(180, chatColumn.height * 0.22))
                            }
                            GridLayout {
                                id: activityStatus
                                objectName: "activityStatusRow"
                                readonly property bool stacked: width < 420 + Math.max(0, appearance.uiFont.pixelSize - 13) * 28
                                // Only what is happening or needs attention: a finished run keeps its
                                // state, duration and details in the header of Kira's reply.
                                readonly property bool attention: workspace.activityHasToolIssues
                                    || ["running", "waiting", "queued", "error", "unconfirmed"].indexOf(workbench.activityOutcome) >= 0
                                visible: workspace.busy || !workspace.connected || !!workbench.autonomousGoal.id || attention
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 6
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                                columns: stacked ? 1 : 3; columnSpacing: 8; rowSpacing: 2
                                ActivityIndicator {
                                    id: activityIndicator
                                    objectName: "activityIndicator"
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                    Layout.maximumWidth: implicitWidth
                                    label: workbench.activityLabel
                                    outcome: workbench.activityOutcome
                                    motionEnabled: window.chatMotionEnabled
                                    startedAt: workspace.activityStartedAt
                                    durationText: workspace.activityDurationText
                                    animate: workspace.activityAnimating && window.chatMotionEnabled
                                    clockEnabled: workspace.connected && window.visible && window.visibility !== Window.Minimized && window.page === 0
                                }
                                Text {
                                    objectName: "activityToolAttention"
                                    text: workspace.activityAttentionSummary
                                    visible: text.length > 0
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                    font: appearance.uiFont; color: appearance.colors.warning
                                    wrapMode: Text.Wrap; textFormat: Text.PlainText
                                }
                                Item { Layout.fillWidth: true; Layout.minimumWidth: 0; visible: !activityStatus.stacked && !workspace.activityHasToolIssues }
                                RowLayout {
                                    Layout.alignment: Qt.AlignRight; spacing: 8
                                KButton {
                                    objectName: "activityDetailsButton"; text: qsTr("Dettagli")
                                    implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                    subtle: true; enabled: workspace.activityCanInspect
                                    onClicked: { window.eventDetails = workspace.activityDetails; window.eventDetailsIsRun = true; eventDialog.open() }
                                    toolTipText: qsTr("Stato e dati registrati dell’esecuzione")
                                }
                                KButton {
                                    objectName: "stopRunButton"; text: qsTr("Ferma"); iconName: "stop"
                                    implicitHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                    destructive: true; visible: workspace.busy
                                    toolTipText: qsTr("Ferma l’esecuzione in corso")
                                    enabled: workspace.connected && workspace.selectedActiveRunId.length > 0
                                    onClicked: workspace.stop()
                                }
                                }
                            }
                            Rectangle {
                                id: noProviderNotice
                                objectName: "noProviderNotice"
                                readonly property bool missingModel: workspace.cloudModelUnavailable && !workspace.busy
                                visible: missingModel || (workspace.providersKnown && !workspace.providerReady)
                                readonly property bool chatProviderOff: workspace.sessionId.length > 0 && (workspace.enabledBackends || []).length > 0
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 6
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                                implicitHeight: noProviderRow.implicitHeight + 20
                                radius: 12; color: appearance.colors.warningBackground; border.color: appearance.colors.warning
                                Accessible.role: Accessible.AlertMessage
                                Accessible.name: noProviderText.text
                                RowLayout {
                                    id: noProviderRow
                                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                                    anchors.leftMargin: 14; anchors.rightMargin: 10; spacing: 12
                                    Text {
                                        id: noProviderText; objectName: "noProviderText"
                                        Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
                                        color: appearance.colors.text
                                        text: noProviderNotice.missingModel
                                            ? qsTr("Questo modello non è più disponibile su Kira Cloud. La chat e la bozza restano qui.")
                                            : noProviderNotice.chatProviderOff
                                            ? qsTr("Il provider di questa chat (%1) è spento: accendilo per continuare, oppure apri una nuova chat con un provider acceso.").arg(kformat.providerLabel(workspace.backend))
                                            : qsTr("Nessun provider è acceso: Kira non può ancora rispondere. Scegli da dove far lavorare i modelli.")
                                    }
                                    KButton {
                                        objectName: "chooseProvidersButton"
                                        visible: !noProviderNotice.missingModel
                                        text: qsTr("Scegli i provider"); primary: true
                                        Accessible.name: text
                                        onClicked: window.openProviderChoice()
                                    }
                                    KButton {
                                        objectName: "chooseReplacementModel"
                                        visible: noProviderNotice.missingModel
                                        enabled: workspace.connected && !assistant.active
                                        text: qsTr("Scegli un altro modello"); primary: true
                                        Accessible.name: text
                                        onClicked: {
                                            modelPopover.open()
                                            modelBox.forceActiveFocus()
                                            if (modelBox.count > 0) modelBox.popup.open()
                                        }
                                    }
                                }
                            }
                            // Kira Cloud's quota needs attention: 80%, over, protection, Kira Eco of today.
                            QuotaNotice {
                                id: quotaNotice
                                active: workspace.backend === "kira_cloud" && kiraCloudAccount.quotaActive
                                model: workspace.selectedModel
                                modelName: workspace.selectedModelName
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 6
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                            }
                            Rectangle {
                                id: composerCard
                                objectName: "composerCard"
                                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 5
                                // Aligned with the messages' reading column.
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth
                                Layout.alignment: Qt.AlignHCenter
                                implicitHeight: composerColumn.implicitHeight + (window.compact ? 18 : 24)
                                // A raised card: a touch lighter than the page, rounder, with a soft shadow.
                                color: appearance.dark ? appearance.colors.surface : Qt.lighter(appearance.colors.background, 1.06)
                                radius: 18
                                border.color: prompt.activeFocus ? appearance.colors.accent : appearance.colors.border; border.width: 1
                                Repeater {
                                    model: 6
                                    Rectangle {
                                        required property int index
                                        z: -1
                                        x: -(index + 1); y: -(index + 1) + 4
                                        width: composerCard.width + 2 * (index + 1); height: composerCard.height + 2 * (index + 1)
                                        radius: composerCard.radius + index + 1
                                        color: "transparent"
                                        border.width: 1
                                        border.color: Qt.rgba(0, 0, 0, (appearance.dark ? 0.10 : 0.035) * (6 - index) / 6)
                                    }
                                }
                                ColumnLayout {
                                    id: composerColumn; anchors.fill: parent; anchors.margins: window.compact ? 9 : 12; anchors.leftMargin: window.compact ? 12 : 16; spacing: window.compact ? 4 : 8
                                    Text { visible: workbench.mode !== "execute"; Layout.fillWidth: true; text: workbench.mode === "plan" ? qsTr("Pianifica in sola lettura. Per applicare il piano scegli Esegui e invia una nuova richiesta.") : workbench.mode === "review" ? qsTr("Revisione in sola lettura: controlla i problemi senza modificare file.") : qsTr("Riepiloga produce una risposta; non riduce il contesto del provider."); color: appearance.colors.muted; wrapMode: Text.Wrap; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2); font.family: appearance.uiFont.family; textFormat: Text.PlainText }
                                    Text { visible: !workbench.modeAvailable; text: qsTr("Questa modalità non è dichiarata disponibile dal provider selezionato. Aggiorna il catalogo o scegli un’altra modalità."); Layout.fillWidth: true; wrapMode: Text.Wrap; color: appearance.colors.warning; font: appearance.uiFont; textFormat: Text.PlainText }
                                    Text { visible: workbench.sessionArchived; text: qsTr("Chat archiviata: ripristinala da Strumenti della chat per continuare."); Layout.fillWidth: true; wrapMode: Text.Wrap; color: appearance.colors.warning; font: appearance.uiFont; textFormat: Text.PlainText }
                                    Text {
                                        objectName: "conversationAvailabilityNotice"
                                        visible: workbench.conversationNotice.length > 0
                                        text: workbench.conversationNotice
                                        Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 3
                                        color: appearance.colors.muted; font: appearance.uiFont; textFormat: Text.PlainText
                                    }
                                    ImageAttachments { objectName: "draftImageAttachments"; images: workspace.draftImages; editable: true; editPhotos: true; Layout.fillWidth: true; Layout.preferredHeight: implicitHeight }
                                    Text {
                                        visible: workspace.draftImages.length > 0 && !workspace.imageInputsEnabled && !workspace.cloudModelUnavailable; Layout.fillWidth: true
                                        text: qsTr("Il modello selezionato non supporta immagini. Cambia modello o rimuovi le immagini prima di inviare.")
                                        color: appearance.colors.muted; font: appearance.uiFont; textFormat: Text.PlainText; wrapMode: Text.Wrap
                                    }
                                    Rectangle {
                                        objectName: "composerAmbientChip"
                                        visible: ambient.hasCapturedContext
                                        Layout.fillWidth: true
                                        color: appearance.colors.surface
                                        radius: 8
                                        border.color: appearance.colors.border
                                        border.width: 1
                                        implicitHeight: composerChipRow.implicitHeight + 10
                                        RowLayout {
                                            id: composerChipRow
                                            anchors.fill: parent
                                            anchors.margins: 5
                                            spacing: 6
                                            KIcon { name: "context"; ink: appearance.colors.accent; width: 14; height: 14 }
                                            Text {
                                                objectName: "composerAmbientChipLabel"
                                                text: ambient.contextChipLabel
                                                font.family: appearance.uiFont.family
                                                font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                                font.bold: true
                                                color: appearance.colors.text
                                                textFormat: Text.PlainText
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                objectName: "composerAmbientChipPreview"
                                                visible: ambient.contextPreview.length > 0
                                                text: "· " + ambient.contextPreview
                                                font.family: appearance.codeFont.family
                                                font.pixelSize: Math.max(10, appearance.codeFont.pixelSize - 2)
                                                color: appearance.colors.muted
                                                textFormat: Text.PlainText
                                                elide: Text.ElideRight
                                                maximumLineCount: 1
                                                Layout.fillWidth: true
                                            }
                                            Item { visible: ambient.contextPreview.length === 0; Layout.fillWidth: true }
                                            KButton {
                                                objectName: "composerClearAmbientButton"
                                                subtle: true; iconName: "close"
                                                implicitWidth: 22; implicitHeight: 22
                                                Accessible.name: qsTr("Rimuovi contesto finestra attiva")
                                                toolTipText: qsTr("Rimuovi contesto finestra attiva")
                                                onClicked: ambient.clearContext()
                                            }
                                        }
                                    }
                                    RowLayout {
                                        id: composerMentionsBar
                                        objectName: "composerMentionsBar"
                                        visible: mentions.hasActiveChips
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Flow {
                                            objectName: "composerMentionsFlow"
                                            Layout.fillWidth: true
                                            spacing: 6
                                            Repeater {
                                                model: mentions.activeChips
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    required property int index
                                                    objectName: "composerMentionChip_" + index
                                                    radius: 8
                                                    color: appearance.colors.surface
                                                    border.color: appearance.colors.accent
                                                    border.width: 1
                                                    implicitWidth: chipInnerRow.implicitWidth + 12
                                                    implicitHeight: 24
                                                    RowLayout {
                                                        id: chipInnerRow
                                                        anchors.centerIn: parent
                                                        spacing: 5
                                                        Rectangle {
                                                            radius: 4
                                                            color: Qt.rgba(appearance.colors.accent.r, appearance.colors.accent.g, appearance.colors.accent.b, 0.16)
                                                            implicitWidth: chipBadgeText.implicitWidth + 8
                                                            implicitHeight: 16
                                                            Text {
                                                                id: chipBadgeText
                                                                anchors.centerIn: parent
                                                                text: modelData.badge || "CTX"
                                                                font.family: appearance.codeFont.family
                                                                font.pixelSize: 9
                                                                font.bold: true
                                                                color: appearance.colors.accent
                                                                textFormat: Text.PlainText
                                                            }
                                                        }
                                                        Text {
                                                            text: modelData.label || ""
                                                            font.family: appearance.codeFont.family
                                                            font.pixelSize: Math.max(10, appearance.codeFont.pixelSize - 2)
                                                            color: appearance.colors.text
                                                            textFormat: Text.PlainText
                                                        }
                                                        KButton {
                                                            objectName: "removeMentionChip_" + index
                                                            subtle: true
                                                            iconName: "close"
                                                            implicitWidth: 18
                                                            implicitHeight: 18
                                                            Accessible.name: qsTr("Rimuovi menzione")
                                                            toolTipText: qsTr("Rimuovi %1").arg(modelData.label || "")
                                                            onClicked: mentions.removeChip(index)
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                        KButton {
                                            objectName: "clearAllMentionsButton"
                                            visible: mentions.activeChipCount > 1
                                            subtle: true
                                            text: qsTr("Svuota")
                                            implicitHeight: 24
                                            onClicked: mentions.clearChips()
                                        }
                                    }
                                    Rectangle {
                                        id: composerInlinePopup
                                        objectName: "composerInlinePopup"
                                        visible: mentions.inlinePopupVisible
                                        Layout.fillWidth: true
                                        radius: 10
                                        color: appearance.colors.surface
                                        border.color: appearance.colors.accent
                                        border.width: 1
                                        implicitHeight: inlinePopupCol.implicitHeight + 12
                                        ColumnLayout {
                                            id: inlinePopupCol
                                            anchors.fill: parent
                                            anchors.margins: 6
                                            spacing: 3
                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                Text {
                                                    text: mentions.inlineTriggerKind === "@" ? qsTr("Suggerimenti @Mentions (Invio/Tab per completare)") : qsTr("Comandi rapidi /Slash (Invio/Tab per completare)")
                                                    font.family: appearance.uiFont.family
                                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                                    font.bold: true
                                                    color: appearance.colors.muted
                                                    textFormat: Text.PlainText
                                                    Layout.fillWidth: true
                                                }
                                                KButton {
                                                    subtle: true; iconName: "close"
                                                    implicitWidth: 18; implicitHeight: 18
                                                    Accessible.name: qsTr("Chiudi suggerimenti")
                                                    onClicked: mentions.dismissInlinePopup()
                                                }
                                            }
                                            Repeater {
                                                model: mentions.inlineSuggestions
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    required property int index
                                                    objectName: "inlineSuggestionRow_" + index
                                                    readonly property bool current: index === mentions.inlineSelectedIndex
                                                    Layout.fillWidth: true
                                                    implicitHeight: 28
                                                    radius: 6
                                                    color: current ? Qt.rgba(appearance.colors.accent.r, appearance.colors.accent.g, appearance.colors.accent.b, 0.14) : "transparent"
                                                    RowLayout {
                                                        anchors.fill: parent
                                                        anchors.leftMargin: 8; anchors.rightMargin: 8
                                                        spacing: 8
                                                        Rectangle {
                                                            radius: 4
                                                            color: Qt.rgba(appearance.colors.accent.r, appearance.colors.accent.g, appearance.colors.accent.b, 0.18)
                                                            implicitWidth: sugBadge.implicitWidth + 8
                                                            implicitHeight: 18
                                                            Text {
                                                                id: sugBadge
                                                                anchors.centerIn: parent
                                                                text: modelData.badge || "CTX"
                                                                font.family: appearance.codeFont.family
                                                                font.pixelSize: 9
                                                                font.bold: true
                                                                color: appearance.colors.accent
                                                                textFormat: Text.PlainText
                                                            }
                                                        }
                                                        Text {
                                                            text: modelData.label || ""
                                                            font.family: appearance.uiFont.family
                                                            font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                                                            font.bold: current
                                                            color: appearance.colors.text
                                                            textFormat: Text.PlainText
                                                        }
                                                        Text {
                                                            text: modelData.description || ""
                                                            font.family: appearance.uiFont.family
                                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                                            color: appearance.colors.muted
                                                            textFormat: Text.PlainText
                                                            elide: Text.ElideRight
                                                            Layout.fillWidth: true
                                                        }
                                                    }
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor
                                                        onClicked: {
                                                            var nextText = mentions.applyInlineSuggestion(index, prompt.text, prompt.cursorPosition)
                                                            prompt.text = nextText
                                                            prompt.cursorPosition = nextText.length
                                                            prompt.forceActiveFocus()
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Text {
                                        objectName: "composerVoiceStatus"
                                        visible: ambient.voiceStatusLabel.length > 0
                                        text: ambient.voiceStatusLabel
                                        Layout.fillWidth: true
                                        font.family: appearance.uiFont.family
                                        font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                        color: ambient.recording ? appearance.colors.danger : appearance.colors.accent
                                        textFormat: Text.PlainText
                                        elide: Text.ElideRight
                                    }
                                    ScrollView {
                                        id: composerScroll; objectName: "composerScroll"
                                        readonly property real minimumInputHeight: Math.ceil(promptMetrics.lineSpacing * (window.compact ? 1 : 2) + prompt.topPadding + prompt.bottomPadding)
                                        readonly property real maximumInputHeight: Math.max(minimumInputHeight,
                                            Math.min(workspace.draftImages.length > 0 && window.height < 800 ? 65 : window.compact ? 95 : 130, window.height * 0.18))
                                        readonly property real inputHeight: Math.max(minimumInputHeight, prompt.contentHeight + prompt.topPadding + prompt.bottomPadding)
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: Math.min(maximumInputHeight, inputHeight)
                                        Layout.minimumHeight: minimumInputHeight
                                        clip: true
                                        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                        FontMetrics { id: promptMetrics; font: prompt.font }
                                        AttachmentTextArea {
                                            attachmentContext: JSON.stringify([workspace.project.id || "", workspace.sessionId])
                                            id: prompt; objectName: "prompt"
                                            imageAttachments: workspace.imageInputsEnabled
                                            width: composerScroll.availableWidth
                                            height: composerScroll.inputHeight
                                            // From the typed text only: since Qt 6.11.3 the placeholder wraps, and its
                                            // height would bring up the scroll bar and narrow this width (binding loop).
                                            implicitHeight: contentHeight + topPadding + bottomPadding
                                            placeholderText: workbench.guidanceMode ? qsTr("Aggiungi indicazioni al turno in corso…") : workspace.audioGenerationSelected ? qsTr("Scrivi il testo da leggere ad alta voce…") : workspace.imageGenerationSelected ? qsTr("Descrivi l'immagine da creare, o allegane una da modificare…") : qsTr("Descrivi il prossimo passo… (@ per contesto, / per comandi)")
                                            onTextChanged: {
                                                workspace.setDraftText(text)
                                                if (!activeFocus || window.restoringDraft) return
                                                mentions.updateInputCursor(text, cursorPosition)
                                                var before = text.slice(0, cursorPosition)
                                                if (/(^|\s)\/$/.test(before) && !actionPalette.visible) {
                                                    window.commandStart = before.length - 1
                                                    window.openActions("")
                                                } else if (/(^|\s)@$/.test(before) && !projectFileDialog.visible) {
                                                    window.mentionStart = before.length - 1
                                                    window.openProjectFiles()
                                                }
                                            }
                                            onCursorPositionChanged: {
                                                if (activeFocus && !window.restoringDraft) {
                                                    mentions.updateInputCursor(text, cursorPosition)
                                                }
                                            }
                                            wrapMode: TextEdit.Wrap; selectByMouse: true; color: appearance.colors.text
                                            textFormat: TextEdit.PlainText; background: null
                                            font.pixelSize: window.chatFontSize; leftPadding: 2; rightPadding: 2; topPadding: 4; bottomPadding: 4
                                            Keys.onPressed: function(event) {
                                                if (mentions.inlinePopupVisible) {
                                                    if (event.key === Qt.Key_Down) {
                                                        mentions.moveInlineSelection(1)
                                                        event.accepted = true
                                                        return
                                                    }
                                                    if (event.key === Qt.Key_Up) {
                                                        mentions.moveInlineSelection(-1)
                                                        event.accepted = true
                                                        return
                                                    }
                                                    if (event.key === Qt.Key_Escape) {
                                                        mentions.dismissInlinePopup()
                                                        event.accepted = true
                                                        return
                                                    }
                                                    if (event.key === Qt.Key_Tab || ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)))) {
                                                        var nextText = mentions.applyInlineSuggestion(-1, prompt.text, prompt.cursorPosition)
                                                        prompt.text = nextText
                                                        prompt.cursorPosition = nextText.length
                                                        event.accepted = true
                                                        return
                                                    }
                                                }
                                                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && (event.modifiers & Qt.ControlModifier)) {
                                                    window.submitComposer()
                                                    event.accepted = true
                                                }
                                            }
                                        }
                                    }
                                    Text {
                                        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                                        objectName: "promptAttachmentStatus"
                                        Layout.fillWidth: true
                                        visible: prompt.attachmentBusy || prompt.attachmentError.length > 0
                                        text: prompt.attachmentBusy ? qsTr("Preparazione allegato…") : prompt.attachmentError
                                        color: prompt.attachmentBusy ? muted : appearance.colors.danger
                                        font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); textFormat: Text.PlainText; wrapMode: Text.Wrap
                                    }
                                    VoiceBar { target: prompt; Layout.fillWidth: true; Layout.preferredHeight: implicitHeight }
                                    // One row: what the message carries and where it goes on the left, how
                                    // it goes out on the right. Tools live in the "+" menu; states that need
                                    // attention (team, questions, triggers, queue) appear as chips while active.
                                    // Narrow columns stack the two groups instead of overflowing the card.
                                    GridLayout {
                                        id: composerChips; objectName: "composerChips"
                                        Layout.fillWidth: true; columnSpacing: 4; rowSpacing: 4
                                        readonly property bool narrow: composerColumn.width < 560 + (workspace.busy || teams.busy || assistant.active ? 150 : 0) || appearance.uiFont.pixelSize > 15
                                        // Labels give way before the rows stack, so the model chip keeps its text.
                                        readonly property bool tight: composerColumn.width < 700 || appearance.uiFont.pixelSize > 15
                                        readonly property real controlHeight: 32 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                        columns: narrow ? 1 : 2
                                        RowLayout {
                                        Layout.fillWidth: true; spacing: 4
                                        KButton {
                                            id: composerPlusButton; objectName: "composerPlusButton"
                                            iconName: "plus"; subtle: true; quietSelection: true; checked: composerPlusMenu.visible
                                            text: workspace.toolLabels ? qsTr("Strumenti") : ""
                                            cornerRadius: composerChips.controlHeight / 2
                                            implicitHeight: composerChips.controlHeight
                                            implicitWidth: text ? plusMetrics.advanceWidth + 48 : composerChips.controlHeight + 2
                                            TextMetrics { id: plusMetrics; text: composerPlusButton.text; font: composerPlusButton.font }
                                            onClicked: composerPlusMenu.visible ? composerPlusMenu.close() : composerPlusMenu.open()
                                            Accessible.name: qsTr("Aggiungi e strumenti")
                                            toolTipText: qsTr("Allega, file del progetto, cattura e strumenti della chat")
                                        }
                                        KComboBox {
                                            objectName: "composerModeChoice"; chip: true; implicitHeight: composerChips.controlHeight
                                            // Shares the row's slack with the model chip and elides before overflowing.
                                            Layout.fillWidth: true; Layout.minimumWidth: 64
                                            Layout.preferredWidth: (composerChips.tight ? 112 : 124) + Math.max(0, appearance.uiFont.pixelSize - 13) * 4
                                            Layout.maximumWidth: Layout.preferredWidth
                                            model: [qsTr("Esegui"), qsTr("Pianifica"), qsTr("Revisione"), qsTr("Riepiloga")]
                                            currentIndex: ["execute", "plan", "review", "recap"].indexOf(workbench.mode)
                                            Accessible.name: qsTr("Modalità della prossima richiesta")
                                            onActivated: workbench.setMode(["execute", "plan", "review", "recap"][index])
                                            // A single chevron, like the model chip; its ink is the indicators' muted colour.
                                            indicator: Item {
                                                property color color: appearance.colors.muted
                                                width: 12; height: 12
                                                x: parent.width - width - 12; y: (parent.height - height) / 2
                                                KIcon { anchors.fill: parent; name: "chevron-down"; ink: parent.color }
                                            }
                                        }
                                        KButton {
                                            id: modelChip; objectName: "modelControlsToggle"
                                            subtle: true; quietSelection: true; checked: modelPopover.visible
                                            cornerRadius: composerChips.controlHeight / 2
                                            implicitHeight: composerChips.controlHeight
                                            // The chip takes the slack of the row and shrinks to its icon first.
                                            Layout.fillWidth: true; Layout.minimumWidth: 46
                                            Layout.preferredWidth: Math.min(composerChips.tight ? 240 : 300, modelChipMetrics.advanceWidth + 72)
                                            Layout.maximumWidth: Layout.preferredWidth
                                            TextMetrics { id: modelChipMetrics; text: modelChipLabel.selectionSummary; font: modelChip.font }
                                            onClicked: modelPopover.visible ? modelPopover.close() : modelPopover.open()
                                            toolTipText: modelChipLabel.fullSummary + (workspace.accountLabel ? " · " + workspace.accountLabel : "")
                                            Accessible.name: modelPopover.visible ? qsTr("Nascondi opzioni del modello") : qsTr("Mostra opzioni del modello")
                                            Accessible.description: toolTipText
                                            background: Rectangle {
                                                radius: modelChip.cornerRadius
                                                color: modelChip.down ? appearance.colors.pressed : modelChip.checked ? appearance.colors.accentSoft : modelChip.hovered ? appearance.colors.hover : "transparent"
                                                border.width: modelChip.visualFocus ? 2 : 1
                                                border.color: modelChip.visualFocus ? appearance.colors.accent : appearance.colors.border
                                            }
                                            contentItem: Item {
                                                KIcon { name: "models"; ink: modelChip.foreground; width: 15; height: 15; anchors.left: parent.left; anchors.leftMargin: 11; anchors.verticalCenter: parent.verticalCenter }
                                                Text {
                                                    id: modelChipLabel; objectName: "modelControlsSummary"
                                                    // The chip names the model as the model lists do, and a reasoning level only when one was chosen;
                                                    // the tooltip and the accessible description keep the full label, the id and the provider default.
                                                    readonly property bool effortShown: kformat.offersEffort(workspace.backend) && !workspace.apiMediaSelected
                                                    readonly property string modelName: workspace.selectedModelName || qsTr("Scegli un modello")
                                                    readonly property string modelIdNote: workspace.selectedModel.length > 0 && workspace.selectedModel !== workspace.selectedModelName ? " (" + workspace.selectedModel + ")" : ""
                                                    // A new chat never shows a provider that is off as its choice.
                                                    readonly property bool noProvider: workspace.providersKnown && workspace.sessionId.length === 0
                                                        && (workspace.enabledBackends || []).indexOf(workspace.backend) < 0
                                                    readonly property string selectionSummary: noProvider ? qsTr("Nessun provider acceso")
                                                        : workspace.backendShortLabel + " · " + modelName + (effortShown && workspace.selectedEffort ? " · " + workspace.selectedEffort : "")
                                                    readonly property string fullSummary: noProvider ? qsTr("Nessun provider acceso")
                                                        : workspace.backendLabel + " · " + modelName + modelIdNote + (effortShown ? " · " + (workspace.selectedEffort || qsTr("Predefinito del provider")) : "")
                                                    anchors.fill: parent; leftPadding: 32; rightPadding: 26
                                                    text: selectionSummary; textFormat: Text.PlainText; elide: Text.ElideRight
                                                    font: modelChip.font; color: modelChip.foreground; verticalAlignment: Text.AlignVCenter
                                                }
                                                KIcon { name: "chevron-down"; ink: modelChip.foreground; width: 12; height: 12; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter }
                                            }
                                        }
                                        KButton {
                                            id: teamStatusButton
                                            objectName: "assistantConfigureTeam"
                                            readonly property bool paused: assistantTeamPanel.current.state === "paused"
                                                || (!!teams.team.id && teams.team.id === assistant.currentTeamId && teams.team.state === "paused")
                                            readonly property string stateText: paused ? qsTr("Team · %1").arg(qsTr("In pausa")) : assistantTeamPanel.hasDelegation ? qsTr("Team · %1").arg(assistant.current.label) : assistant.teamActive ? qsTr("Team al lavoro") : qsTr("Team")
                                            readonly property bool showState: paused || assistantTeamPanel.hasDelegation || assistant.teamActive
                                            // A chip only while a team is paused, delegated or working; otherwise Team is in the "+" menu.
                                            visible: showState
                                            text: stateText
                                            implicitHeight: composerChips.controlHeight
                                            // Measured text keeps the width independent of the live label's layout.
                                            implicitWidth: Math.min(composerChips.tight ? 120 : 180, teamMetrics.advanceWidth + 44)
                                            Layout.minimumWidth: 40
                                            subtle: true; quietSelection: true; checked: assistantTeamPanel.expanded
                                            font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1)
                                            TextMetrics { id: teamMetrics; text: teamStatusButton.stateText; font: teamStatusButton.font }
                                            contentItem: Item {
                                                KIcon { name: "team"; ink: teamStatusButton.paused ? appearance.colors.warning : teamStatusButton.foreground; width: 17; height: 17; anchors.left: parent.left; anchors.leftMargin: 10; anchors.verticalCenter: parent.verticalCenter }
                                                StatusIndicator {
                                                    objectName: "teamStatusIndicator"
                                                    visible: teamStatusButton.paused
                                                    anchors.left: parent.left; anchors.leftMargin: 20
                                                    anchors.top: parent.top; anchors.topMargin: 3
                                                    state: "paused"; diameter: 10
                                                }
                                                Text {
                                                    id: teamStatusLabel
                                                    anchors.fill: parent
                                                    leftPadding: 33; rightPadding: 10
                                                    text: teamStatusButton.stateText; font: teamStatusButton.font
                                                    color: teamStatusButton.paused ? appearance.colors.warning : teamStatusButton.foreground
                                                    textFormat: Text.PlainText; elide: Text.ElideRight
                                                    verticalAlignment: Text.AlignVCenter
                                                }
                                            }
                                            background: Rectangle {
                                                radius: composerChips.controlHeight / 2
                                                color: teamStatusButton.paused ? Qt.rgba(appearance.colors.warning.r, appearance.colors.warning.g, appearance.colors.warning.b, 0.10)
                                                    : teamStatusButton.down ? appearance.colors.pressed
                                                    : teamStatusButton.hovered || teamStatusButton.checked ? appearance.colors.hover : "transparent"
                                                border.width: teamStatusButton.visualFocus ? 2 : 1
                                                border.color: teamStatusButton.visualFocus ? appearance.colors.accent
                                                    : teamStatusButton.paused ? Qt.rgba(appearance.colors.warning.r, appearance.colors.warning.g, appearance.colors.warning.b, 0.35)
                                                    : appearance.colors.border
                                            }
                                            onClicked: window.openTeamControls()
                                            toolTipText: paused ? stateText : assistantTeamPanel.hasDelegation ? qsTr("Team · %1").arg(assistant.current.label) : qsTr("Configura un team per questo progetto")
                                            Accessible.name: stateText
                                        }
                                        ChatToolButton { objectName: "inputOpen"; visible: inputs.pendingCount > 0 || inputs.error.length > 0; label: qsTr("Domande"); text: label; iconName: "questions"; cornerRadius: composerChips.controlHeight / 2; implicitHeight: composerChips.controlHeight; badge: inputs.pendingCount; primary: inputs.pendingCount > 0; destructive: inputs.error.length > 0; onClicked: inputDialog.open(); toolTipText: inputs.error || qsTr("Domande · Ctrl+Shift+Q") }
                                        ChatToolButton { objectName: "chatTriggersButton"; visible: workbench.triggerSummaryBadge.length > 0; label: workbench.triggerSummaryBadge; text: composerChips.tight ? "" : label; iconName: "goal"; cornerRadius: composerChips.controlHeight / 2; implicitHeight: composerChips.controlHeight; Layout.maximumWidth: 180; badge: workbench.activeTriggerCount; primary: workbench.activeTriggerCount > 0; onClicked: workbenchDialog.openSection("goal"); toolTipText: workbench.triggerSummaryBadge }
                                        KButton { objectName: "projectQueueButton"; visible: workbench.pendingCount > 0; implicitHeight: composerChips.controlHeight; cornerRadius: composerChips.controlHeight / 2; iconName: "queue"; text: composerChips.tight ? String(workbench.pendingCount) : qsTr("Coda %1").arg(workbench.pendingCount); subtle: true; font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1); Accessible.name: (workbench.pendingCount === 1 ? qsTr("Coda del progetto: %1 richiesta") : qsTr("Coda del progetto: %1 richieste")).arg(workbench.pendingCount); toolTipText: qsTr("Coda del progetto · controlla, modifica e riordina le richieste"); onClicked: workbenchDialog.openSection("queue") }
                                        Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                        }
                                        RowLayout {
                                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter; spacing: 6
                                        KButton {
                                            id: contextWindowGauge; objectName: "contextWindowGauge"
                                            readonly property var gaugeData: window.contextGauge
                                            readonly property color levelColor: gaugeData.level === "critical" ? appearance.colors.danger : gaugeData.level === "warning" ? appearance.colors.warning : appearance.colors.accent
                                            readonly property real fill: Math.min(1, Math.max(0, (gaugeData.fill_percent || 0) / 100))
                                            // The numbers stay out of the row: they are in the tooltip and the accessible name.
                                            readonly property string displayLabel: workspace.toolLabels ? (gaugeData.short_label || "0%") : ""
                                            subtle: true; cornerRadius: composerChips.controlHeight / 2
                                            implicitHeight: composerChips.controlHeight
                                            implicitWidth: displayLabel ? gaugeMetrics.advanceWidth + 46 : composerChips.controlHeight + 2
                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            TextMetrics { id: gaugeMetrics; text: contextWindowGauge.displayLabel; font: contextWindowGauge.font }
                                            toolTipText: gaugeData.tooltip || qsTr("Finestra di contesto")
                                            Accessible.name: qsTr("Finestra di contesto: %1").arg(gaugeData.label || "0%") + (gaugeData.cost_badge ? " · " + gaugeData.cost_badge : "")
                                            onClicked: metricsDialog.open()
                                            contentItem: Item {
                                                Canvas {
                                                    id: contextRing
                                                    objectName: "contextWindowRing"
                                                    width: 20; height: 20
                                                    anchors.left: parent.left; anchors.leftMargin: contextWindowGauge.displayLabel ? 9 : (parent.width - width) / 2
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    readonly property real fill: contextWindowGauge.fill
                                                    readonly property color track: appearance.colors.border
                                                    readonly property color ink: contextWindowGauge.levelColor
                                                    onFillChanged: requestPaint()
                                                    onTrackChanged: requestPaint()
                                                    onInkChanged: requestPaint()
                                                    onPaint: {
                                                        const c = getContext("2d")
                                                        c.reset()
                                                        c.lineWidth = 3
                                                        c.lineCap = "round"
                                                        c.strokeStyle = track
                                                        c.beginPath(); c.arc(10, 10, 7.5, 0, Math.PI * 2); c.stroke()
                                                        if (fill > 0) {
                                                            c.strokeStyle = ink
                                                            c.beginPath()
                                                            c.arc(10, 10, 7.5, -Math.PI / 2, -Math.PI / 2 + Math.max(0.12, fill * Math.PI * 2))
                                                            c.stroke()
                                                        }
                                                    }
                                                }
                                                Text {
                                                    objectName: "contextWindowGaugeLabel"
                                                    visible: contextWindowGauge.displayLabel.length > 0
                                                    anchors.fill: parent; leftPadding: 34; rightPadding: 10
                                                    text: contextWindowGauge.displayLabel.length > 0 ? contextWindowGauge.displayLabel : (contextWindowGauge.gaugeData.short_label || "0%")
                                                    textFormat: Text.PlainText; elide: Text.ElideRight
                                                    font: contextWindowGauge.font
                                                    color: contextWindowGauge.gaugeData.level === "normal" ? appearance.colors.text : contextWindowGauge.levelColor
                                                    verticalAlignment: Text.AlignVCenter
                                                }
                                            }
                                        }
                                        KButton {
                                            objectName: "voiceDictationButton"
                                            // Only where dictation works: a recorder and a Whisper engine on this computer.
                                            visible: ambient.dictationAvailable
                                            iconName: ambient.recording ? "stop" : "mic"
                                            destructive: ambient.recording; subtle: !ambient.recording
                                            cornerRadius: composerChips.controlHeight / 2
                                            implicitHeight: composerChips.controlHeight; implicitWidth: composerChips.controlHeight + 2
                                            enabled: !ambient.transcribing
                                            Accessible.name: ambient.recording ? qsTr("Ferma dettatura vocale") : qsTr("Avvia dettatura vocale")
                                            toolTipText: ambient.recording ? qsTr("Ferma e trascrivi con Whisper") : qsTr("Dettatura vocale (Whisper sul computer)")
                                            onClicked: ambient.toggleDictation("composer")
                                        }
                                        // In the microphone's place, where Kira supports dictation: what to install.
                                        Text {
                                            objectName: "voiceDictationHint"
                                            visible: !ambient.dictationAvailable && ambient.dictationHint.length > 0
                                            text: ambient.dictationShortHint
                                            color: appearance.colors.textSecondary
                                            font.family: appearance.uiFont.family
                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            textFormat: Text.PlainText
                                            verticalAlignment: Text.AlignVCenter
                                            // It gives way to the other controls in a narrow row (then elided).
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 24
                                            Layout.preferredWidth: Math.min(implicitWidth, 200)
                                            Layout.maximumWidth: Math.min(implicitWidth, 200)
                                            elide: Text.ElideRight
                                            Accessible.name: ambient.dictationHint
                                            HoverHandler { id: voiceHintHover }
                                            ToolTip.visible: voiceHintHover.hovered
                                            ToolTip.text: ambient.dictationHint
                                            ToolTip.delay: 300
                                        }
                                        KButton {
                                            objectName: "queueComposerButton"; text: qsTr("Accoda")
                                            subtle: true; cornerRadius: composerChips.controlHeight / 2; implicitHeight: composerChips.controlHeight
                                            visible: !workspace.apiMediaSelected && (workspace.busy || teams.busy || assistant.active || workbench.guidanceRetryAvailable)
                                            toolTipText: qsTr("Accoda una richiesta separata; non cambia il turno attivo")
                                            enabled: workbench.composerReady && workbench.modeAvailable && !workbench.sessionArchived && !prompt.attachmentBusy && (prompt.text.trim().length > 0 || workspace.draftImages.length > 0 || mentions.hasActiveChips) && (workspace.draftImages.length === 0 || workspace.imageInputsEnabled) && workspace.selectedModel.length > 0 && workspace.providerReady
                                            onClicked: workbench.enqueue(prompt.text)
                                        }
                                        KButton {
                                            id: sendButton; objectName: "sendButton"
                                            // Guidance and retry keep their words: they change what the message does.
                                            iconName: workbench.guidanceRetryAvailable || workbench.guidanceMode ? "" : "send"
                                            text: workbench.guidanceRetryAvailable ? qsTr("Verifica invio") : workbench.guidanceMode ? qsTr("Invia indicazioni") : ""
                                            primary: true; cornerRadius: composerChips.controlHeight / 2
                                            implicitHeight: composerChips.controlHeight + 2
                                            implicitWidth: text ? Math.max(38, sendMetrics.advanceWidth + 28) : composerChips.controlHeight + 2
                                            TextMetrics { id: sendMetrics; text: sendButton.text; font: sendButton.font }
                                            toolTipText: workbench.guidanceRetryAvailable ? qsTr("Verifica la stessa richiesta con la sua identità originale") : workbench.guidanceMode ? qsTr("Invia indicazioni senza interrompere lo strumento in corso · Ctrl+Invio") : qsTr("Invia · Ctrl+Invio")
                                            Accessible.name: workbench.guidanceRetryAvailable ? qsTr("Verifica invio") : workbench.guidanceMode ? qsTr("Invia indicazioni") : qsTr("Invia")
                                            enabled: (workbench.canSubmit || workbench.goalCommandReady(prompt.text)) && !prompt.attachmentBusy && (prompt.text.trim().length > 0 || workspace.draftImages.length > 0 || mentions.hasActiveChips) && (workspace.draftImages.length === 0 || workspace.imageInputsEnabled) && workspace.selectedModel.length > 0 && workspace.providerReady
                                            onClicked: window.submitComposer()
                                        }
                                        }
                                    }
                                    Text {
                                        objectName: "guidanceDeliveryNotice"
                                        visible: workbench.guidanceNotice.length > 0
                                        text: workbench.guidanceNotice
                                        Layout.fillWidth: true; wrapMode: Text.Wrap
                                        color: workbench.guidanceWarning ? appearance.colors.warning : appearance.colors.accent
                                        font: appearance.uiFont; textFormat: Text.PlainText
                                    }
                                    Text { visible: workbench.draftStatus.length > 0; Layout.fillWidth: true; text: workbench.draftStatus; color: appearance.colors.warning; wrapMode: Text.Wrap; font: appearance.uiFont; textFormat: Text.PlainText }
                                    Text { visible: workbench.error.length > 0 && !workbenchDialog.visible; Layout.fillWidth: true; text: workbench.error; color: appearance.colors.warning; wrapMode: Text.Wrap; font: appearance.uiFont; textFormat: Text.PlainText
                                    }
                                }
                                ComposerPlusMenu {
                                    id: composerPlusMenu
                                    x: 0; y: -height - 8
                                    // Built only while open: the entries follow many states and a closed
                                    // menu must not rebuild its rows on every change of the chat. Both
                                    // pages are built so "Altro" opens with its rows (and icons) ready.
                                    mainEntries: visible ? window.composerPlusEntries(false) : []
                                    moreEntries: visible ? window.composerPlusEntries(true) : []
                                }
                                // Kira Cloud's quota of the month and Kira Eco today, from the line under the composer.
                                Popup {
                                    id: quotaPopover; objectName: "quotaPopover"
                                    width: Math.min(parent.width, 440)
                                    x: parent.width - width; y: -height - 8
                                    padding: 16; modal: false; dim: false; focus: true
                                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                                    background: Rectangle { color: appearance.colors.surfaceRaised; radius: 14; border.color: appearance.colors.border }
                                    contentItem: QuotaPanelContent {
                                        chatShare: workspace.sessionId.length > 0 && contextWindowGauge.gaugeData.cost_kind === "quota" ? (contextWindowGauge.gaugeData.cost_badge || "") : ""
                                        onModelsRequested: { quotaPopover.close(); window.page = 1; modelsPage.show("kira_cloud") }
                                    }
                                }
                                // Provider, model, effort and session live behind the composer's model chip.
                                Popup {
                                    id: modelPopover; objectName: "modelPopover"
                                    x: 0; y: -height - 8; width: parent.width
                                    padding: 14; modal: false; dim: false; focus: true
                                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                                    Component.onCompleted: if (workspace.modelControlsVisible && window.page === 0 && hasProject) Qt.callLater(function() { modelPopover.open() })
                                    background: Rectangle { color: appearance.colors.surfaceRaised; radius: 14; border.color: appearance.colors.border }
                                    contentItem: ColumnLayout {
                                        id: controlsColumn; objectName: "modelControlsExpanded"
                                        spacing: 8
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 8
                                            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Provider, modello e ragionamento"); color: appearance.colors.text; font.weight: Font.DemiBold; Layout.fillWidth: true }
                                            KButton { iconName: "refresh"; subtle: true; implicitWidth: 32; implicitHeight: 30; onClicked: workspace.refreshModels(workspace.backend); Accessible.name: qsTr("Aggiorna modelli"); toolTipText: qsTr("Aggiorna modelli") }
                                            KButton { objectName: "modelPopoverClose"; iconName: "close"; subtle: true; implicitWidth: 32; implicitHeight: 30; onClicked: modelPopover.close(); Accessible.name: qsTr("Chiudi le opzioni del modello"); toolTipText: Accessible.name }
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 8
                                            KComboBox {
                                                palette.dark: window.muted
                                                id: backendBox; objectName: "backendBox"
                                                readonly property var availableBackendIds: {
                                                    workspace.disabledBackends
                                                    const enabled = workspace.enabledBackends || []
                                                    // Only providers that are on; an open chat's own provider stays named even when off.
                                                    const all = ["kira_cloud", "ollama", "codex", "openai_chatgpt", "openai_api", "deepseek_account", "deepseek_web", "claude_code", "google_cloud", "openai_compatible", "claude_api", "kira_local", "openrouter"]
                                                    const list = all.filter(function(b) { return enabled.indexOf(b) >= 0 })
                                                    if (workspace.sessionId.length > 0 && workspace.backend && list.indexOf(workspace.backend) < 0) list.push(workspace.backend)
                                                    return list
                                                }
                                                Layout.preferredWidth: ["openai_chatgpt", "openai_api", "deepseek_account", "deepseek_web", "claude_code", "google_cloud", "openrouter", "openai_compatible", "claude_api", "kira_local"].indexOf(workspace.backend) >= 0 ? (chatColumn.width < 650 ? 160 : 255) : 110; implicitHeight: 35
                                                model: availableBackendIds.map(function(b) { return kformat.providerLabel(b) })
                                                currentIndex: availableBackendIds.indexOf(workspace.backend)
                                                onActivated: { workspace.setBackend(availableBackendIds[currentIndex]); currentIndex = Qt.binding(function() { return backendBox.availableBackendIds.indexOf(workspace.backend) }) }
                                                enabled: !workspace.busy && !assistant.active
                                                Accessible.name: qsTr("Provider")
                                                KToolTip { visible: backendBox.hovered; text: workspace.backendLabel }
                                            }
                                            KComboBox {
                                                palette.dark: window.muted
                                                id: modelBox; objectName: "modelBox"; model: workspace.organizedModels; textRole: "name"; valueRole: "id"
                                                Layout.fillWidth: true; implicitHeight: 35
                                                // Who makes each model and what it costs, beside its name.
                                                iconFor: function(row) { const item = row && row.modelData !== undefined ? row.modelData : row; return item && item.capabilities && item.capabilities.audio_generation === true ? "wave" : item && item.capabilities && item.capabilities.image_generation === true ? "image" : "" }
                                                detailFor: function(row) { return kformat.modelDetail(row && row.modelData !== undefined ? row.modelData : row) }
                                                // Kira Cloud's quota: how much each model uses, and Kira Eco's free use in green.
                                                dotsFor: function(row) { return kformat.usageDots(row && row.modelData !== undefined ? row.modelData : row) }
                                                accentFor: function(row) { const item = row && row.modelData !== undefined ? row.modelData : row; return kformat.usageShown(item) && kformat.usageIsEco(item) }
                                                // How long each model's data may be kept, in one column so the words line up;
                                                // the list then takes the whole panel, to keep the names whole.
                                                trailingFor: function(row) { const item = row && row.modelData !== undefined ? row.modelData : row; return item && item.data_retention ? item.data_retention : null }
                                                trailing: Component { RetentionLabel { pill: false; retention: parent ? parent.value : null; emphasized: !!parent && parent.emphasized; emphasizedInk: parent ? parent.highlightedInk : appearance.colors.text } }
                                                trailingWidth: {
                                                    const rows = workspace.organizedModels
                                                    let widest = 0
                                                    for (let i = 0; i < rows.length; i++) {
                                                        const words = modelRetentionWords.wordsFor(rows[i].data_retention)
                                                        if (words.length > 0) widest = Math.max(widest, modelRetentionMetrics.advanceWidth(words))
                                                    }
                                                    return widest > 0 ? Math.ceil(widest) + modelRetentionWords.textSize + 9 : 0
                                                }
                                                listSpan: trailingWidth > 0 ? controlsColumn : null
                                                RetentionLabel { id: modelRetentionWords; visible: false }
                                                FontMetrics { id: modelRetentionMetrics; font.family: appearance.uiFont.family; font.pixelSize: modelRetentionWords.textSize }
                                                // Read from the list being shown, so a new order never points at another model.
                                                currentIndex: { const rows = workspace.organizedModels; for (let i = 0; i < rows.length; i++) if (rows[i].id === workspace.selectedModel) return i; return -1 }
                                                displayText: currentIndex < 0 ? (workspace.selectedModel || qsTr("Scegli un modello…")) : currentText
                                                onActivated: workspace.setModel(currentValue)
                                                enabled: !workspace.busy && !assistant.active
                                                Accessible.name: qsTr("Modello")
                                            }
                                            KComboBox {
                                                palette.dark: window.muted
                                                id: effortBox; objectName: "effortBox"; model: [qsTr("Predefinito del provider")].concat(workspace.efforts)
                                                Layout.preferredWidth: chatColumn.width < 650 ? 122 : 150; implicitHeight: 35
                                                visible: kformat.offersEffort(workspace.backend) && !workspace.audioGenerationSelected && !workspace.apiMediaSelected
                                                currentIndex: Math.max(0, workspace.efforts.indexOf(workspace.selectedEffort) + 1)
                                                displayText: currentIndex === 0 && workspace.selectedEffort.length > 0 ? qsTr("%1 · salvato").arg(workspace.selectedEffort) : currentText
                                                onActivated: workspace.setEffort(currentIndex === 0 ? "" : currentText)
                                                enabled: !workspace.busy && !assistant.active
                                                Accessible.name: qsTr("Livello di ragionamento")
                                            }
                                        }
                                        ModelFilterBar { objectName: "popoverModelFilters"; view: workspace.modelView; compact: true; prefix: "popover"; quota: workspace.backend === "kira_cloud" && kiraCloudAccount.quotaActive; Layout.fillWidth: true; onSearchAccepted: if (modelBox.enabled) modelBox.popup.open() }
                                        // What the dots mean, under Kira Cloud's quota.
                                        RowLayout {
                                            objectName: "modelUsageLegend"
                                            visible: workspace.backend === "kira_cloud" && kiraCloudAccount.quotaActive
                                            Layout.fillWidth: true; spacing: 5
                                            readonly property int legendSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                            Text { text: qsTr("Consumo della quota del mese:"); textFormat: Text.PlainText; color: muted; font.family: appearance.uiFont.family; font.pixelSize: parent.legendSize }
                                            Repeater {
                                                model: [["leggero", 1], ["medio", 2], ["alto", 3], ["molto_alto", 4]]
                                                RowLayout {
                                                    required property var modelData
                                                    spacing: 3
                                                    UsageDots { filled: parent.modelData[1]; size: 6; emptyInk: muted }
                                                    Text { text: kformat.usageLevelName(parent.modelData[0]); textFormat: Text.PlainText; color: muted; font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2) }
                                                }
                                            }
                                            Item { Layout.fillWidth: true }
                                        }
                                        Text {
                                            objectName: "modelUsageNote"
                                            visible: workspace.backend === "kira_cloud" && kiraCloudAccount.quotaActive
                                            Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
                                            text: qsTr("I messaggi stimati vanno da una chat nuova a una chat che continua; testi lunghi, file, immagini e agente consumano di più. Kira Eco ha in più un uso libero ogni giorno.")
                                            color: muted
                                            font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 8
                                            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("SESSIONE"); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 4); font.letterSpacing: 1 }
                                            KComboBox {
                                                palette.dark: window.muted
                                                id: sessionBox; objectName: "sessionBox"; model: workspace.sessions; textRole: "label"; valueRole: "id"
                                                Layout.fillWidth: true; implicitHeight: 28
                                                currentIndex: indexOfValue(workspace.sessionId)
                                                displayText: currentIndex < 0 ? qsTr("Nuova · contesto della memoria condiviso") : currentText
                                                onActivated: workspace.selectSession(currentValue)
                                                enabled: !workspace.busy && !assistant.active
                                                Accessible.name: qsTr("Sessione")
                                            }
                                            CheckBox {
                                                id: ollamaTools; objectName: "ollamaToolsChoice"
                                                HoverHandler { id: ollamaToolsHover; cursorShape: appearance.pointerCursors && parent.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
                                                text: qsTr("Strumenti"); checked: workspace.toolsEnabled || workspace.backend !== "ollama"
                                                // Changing tools starts another chat, so a saved chat keeps its choice.
                                                visible: workspace.backend === "ollama"; enabled: workspace.canUseTools && !workspace.busy && !workspace.sessionId
                                                onClicked: workspace.setTools(checked)
                                                readonly property string hint: workspace.sessionId ? qsTr("Gli strumenti si scelgono per le nuove chat: apri una nuova chat per cambiarli.") : workspace.canUseTools ? qsTr("La prima esecuzione verifica il supporto del modello; se fallisce resta disponibile la chat.") : qsTr("Strumenti non dichiarati dal modello. La chat resta disponibile.")
                                                Accessible.description: hint
                                                // A disabled control still reports hover to its handler.
                                                KToolTip { visible: ollamaToolsHover.hovered; text: ollamaTools.hint }
                                            }
                                        }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; id: providerLabel; text: workspace.providerText; Layout.fillWidth: true; elide: Text.ElideRight; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3); KToolTip { visible: providerMouse.containsMouse; text: providerLabel.text } MouseArea { id: providerMouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton } }
                                    }
                                }
                            }
                            ColumnLayout {
                                objectName: "chatFootnote"
                                Layout.fillWidth: true; Layout.leftMargin: 30; Layout.rightMargin: 30; Layout.bottomMargin: 8; Layout.topMargin: 2
                                Layout.maximumWidth: appearance.fullWidth ? Infinity : window.readingColumnWidth - 12
                                Layout.alignment: Qt.AlignHCenter
                                spacing: 1
                                GridLayout {
                                    Layout.fillWidth: true; columnSpacing: 12; rowSpacing: 0
                                    columns: 1
                                    RowLayout {
                                        id: chatPermissionRow
                                        readonly property bool modeReadOnly: window.permissionModeReadOnly
                                        readonly property bool readOnly: window.permissionReadOnly
                                        readonly property bool hostAccess: window.permissionHostAccess
                                        // Below Host fidato Codex still runs commands itself, in its own
                                        // sandbox: the line says so and its tooltip what is not guaranteed.
                                        readonly property bool codexCommands: window.permissionCodexCommands
                                        Layout.fillWidth: true; spacing: 5
                                        KIcon { name: "lock"; ink: chatPermissionRow.hostAccess || chatPermissionRow.codexCommands ? appearance.colors.warning : muted; Layout.preferredWidth: 12; Layout.preferredHeight: 12 }
                                        Text {
                                            objectName: "chatPermissionSummary"
                                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText
                                            readonly property string level: window.permissionLevel
                                            readonly property string codexNotice: Qt.platform.os === "windows"
                                                ? qsTr("Con Codex i comandi non sono negati come con gli altri provider: li esegue Codex nella sua sandbox. Su Windows possono leggere tutti i file del tuo utente, non solo il progetto; scritture e rete sono limitate quanto lo consente la sandbox di Codex configurata sul tuo PC.")
                                                : qsTr("Con Codex i comandi non sono negati come con gli altri provider: li esegue Codex nella sua sandbox, senza rete. In Sola lettura non modificano file, in Scrittura nel progetto solo quelli del progetto. Leggono solo il progetto con Codex 0.162.1 o successivo; con versioni precedenti possono leggere tutti i tuoi file.")
                                            text: chatPermissionRow.codexCommands ? level + " · " + (Qt.platform.os === "windows" ? qsTr("comandi eseguiti da Codex, che può leggere tutti i tuoi file") : qsTr("comandi eseguiti da Codex nella sua sandbox")) : level
                                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            color: chatPermissionRow.hostAccess || chatPermissionRow.codexCommands ? appearance.colors.warning : muted
                                            Layout.fillWidth: true; wrapMode: Text.WordWrap
                                            // Beside a retention label this text gives way first: it wraps before the label shortens.
                                            Layout.preferredWidth: chatRetention.visible ? Math.min(implicitWidth, 140) : -1
                                            Layout.minimumWidth: chatRetention.visible ? Math.min(implicitWidth, 140) : 0
                                            Accessible.description: chatPermissionRow.codexCommands ? codexNotice : ""
                                            HoverHandler { id: permissionSummaryHover; enabled: chatPermissionRow.codexCommands }
                                            KToolTip { objectName: "codexPermissionNotice"; visible: chatPermissionRow.codexCommands && permissionSummaryHover.hovered; text: parent.codexNotice }
                                        }
                                        // How long the data sent to the model in use may be kept, from its catalog
                                        // row; a provider that does not say leaves the line as it was. When room is
                                        // short the permission text wraps first, then these words shorten.
                                        RetentionLabel {
                                            id: chatRetention
                                            objectName: "chatRetention"
                                            pill: false; explains: true
                                            retention: workspace.selectedModelRetention
                                            textSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            hint: qsTr("Nella pagina Modelli il filtro «Conservazione zero» mostra solo i modelli che non conservano i dati.")
                                            Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                            // Filling up to its own width: only so can the layout shorten it.
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: implicitWidth
                                            Layout.maximumWidth: implicitWidth
                                            Layout.minimumWidth: Math.min(implicitWidth, textSize * 6)
                                        }
                                        Text {
                                            objectName: "chatQuotaSeparator"
                                            visible: chatQuotaLine.visible && chatRetention.visible
                                            text: "·"
                                            textFormat: Text.PlainText
                                            font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            color: muted
                                            Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                        }
                                        // Kira Cloud counted by quota: the month's share and today's Kira Eco, in place of
                                        // the chat's cost. Hover explains it, a click opens the two bars.
                                        Text {
                                            id: chatQuotaLine
                                            objectName: "chatQuotaLine"
                                            onVisibleChanged: if (!visible && quotaPopover.visible) quotaPopover.close()
                                            readonly property real month: kiraCloudAccount.monthUsedPct
                                            readonly property real eco: kiraCloudAccount.ecoUsedPct
                                            readonly property string monthWords: kiraCloudAccount.monthExhausted ? qsTr("Quota del mese finita") : qsTr("Quota del mese %1%").arg(Math.round(month))
                                            readonly property string ecoWords: kiraCloudAccount.ecoExhausted ? qsTr("Kira Eco oggi finito") : qsTr("Kira Eco oggi %1%").arg(Math.round(eco))
                                            readonly property string share: workspace.sessionId.length > 0 && contextWindowGauge.gaugeData.cost_kind === "quota" ? (contextWindowGauge.gaugeData.cost_badge || "") : ""
                                            visible: workspace.backend === "kira_cloud" && kiraCloudAccount.quotaActive
                                            textFormat: Text.StyledText
                                            text: '<font color="' + (kiraCloudAccount.monthExhausted ? appearance.colors.danger : kiraCloudAccount.monthWarn ? appearance.colors.warning : quotaLineHover.hovered ? appearance.colors.text : muted) + '">'
                                                + (kiraCloudAccount.monthWarn || kiraCloudAccount.monthExhausted ? "<b>" + monthWords + "</b>" : monthWords) + "</font>"
                                                + '<font color="' + muted + '"> · </font>'
                                                + '<font color="' + (kiraCloudAccount.ecoExhausted ? appearance.colors.warning : quotaLineHover.hovered ? appearance.colors.text : muted) + '">' + ecoWords + "</font>"
                                            font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                            Accessible.role: Accessible.Button
                                            Accessible.name: monthWords + " · " + ecoWords
                                            Accessible.description: quotaLineTip.text
                                            Accessible.onPressAction: quotaPopover.open()
                                            HoverHandler { id: quotaLineHover; cursorShape: Qt.PointingHandCursor }
                                            TapHandler { onTapped: quotaPopover.visible ? quotaPopover.close() : quotaPopover.open() }
                                            KToolTip {
                                                id: quotaLineTip
                                                objectName: "chatQuotaTip"
                                                visible: quotaLineHover.hovered && !quotaPopover.visible
                                                text: [kiraCloudAccount.renewsText.length > 0
                                                          ? qsTr("Hai usato il %1% della quota del mese · si rinnova il %2.").arg(Math.round(chatQuotaLine.month)).arg(kiraCloudAccount.renewsText)
                                                          : qsTr("Hai usato il %1% della quota del mese.").arg(Math.round(chatQuotaLine.month)),
                                                       qsTr("Kira Eco ha un uso libero ogni giorno, che riparte a mezzanotte, ora italiana."),
                                                       chatQuotaLine.share.length > 0 ? qsTr("Questa chat: %1.").arg(chatQuotaLine.share) : "",
                                                       qsTr("Testi lunghi, file, immagini e agente consumano di più. Clicca per i dettagli.")].filter(function(part) { return part.length > 0 }).join(" ")
                                            }
                                        }
                                        Text {
                                            objectName: "chatRetentionSeparator"
                                            visible: chatRetention.visible && chatCostSummary.visible
                                            text: "·"
                                            textFormat: Text.PlainText
                                            font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            color: muted
                                            Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                        }
                                        // What this chat has cost so far, in the provider's currency (euro for Kira Cloud).
                                        Text {
                                            id: chatCostSummary
                                            objectName: "chatCostSummary"
                                            readonly property var gauge: contextWindowGauge.gaugeData
                                            // Counted by quota, the line above takes its place; the chat's share is in its details.
                                            visible: workspace.sessionId.length > 0 && (gauge.cost_badge || "").length > 0 && gauge.billing_mode === "api"
                                                && !chatQuotaLine.visible
                                            text: qsTr("Questa chat: %1").arg(gauge.cost_badge || "")
                                            font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 3)
                                            color: costHover.hovered ? appearance.colors.text : muted
                                            textFormat: Text.PlainText
                                            Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                            Accessible.role: Accessible.Button
                                            Accessible.name: text
                                            HoverHandler { id: costHover; cursorShape: Qt.PointingHandCursor }
                                            TapHandler { onTapped: metricsDialog.open() }
                                            KToolTip { visible: costHover.hovered; text: parent.gauge.tooltip || "" }
                                        }
                                    }
                                    RowLayout {
                                        visible: workspace.backend === "openai_chatgpt"
                                        Layout.fillWidth: true; spacing: 6
                                        Text {
                                            objectName: "chatGPTPlanIndicator"
                                            Layout.fillWidth: true
                                            text: workspace.planQuotaLimited ? qsTr("Limite di utilizzo raggiunto") : directAccount.planConnected ? qsTr("Stai usando il piano ChatGPT") : qsTr("Piano ChatGPT · accesso richiesto")
                                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            color: workspace.planQuotaLimited ? appearance.colors.warning : appearance.colors.muted
                                            textFormat: Text.PlainText; wrapMode: Text.Wrap
                                        }
                                        KButton {
                                            objectName: "chatGPTPlanUsage"; text: qsTr("Gestisci utilizzo")
                                            implicitHeight: 25 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            primary: workspace.planQuotaLimited; subtle: !workspace.planQuotaLimited
                                            onClicked: metricsDialog.open()
                                        }
                                    }
                                    RowLayout {
                                        // Claude Code reports its plan windows during each run; Kira shows the last notice.
                                        visible: workspace.backend === "claude_code" && accountUsage.planSummary.length > 0
                                        Layout.fillWidth: true; spacing: 6
                                        Text {
                                            objectName: "claudePlanIndicator"
                                            Layout.fillWidth: true
                                            text: accountUsage.planSummary
                                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            color: accountUsage.planWarning ? appearance.colors.warning : appearance.colors.muted
                                            textFormat: Text.PlainText; wrapMode: Text.Wrap
                                        }
                                        KButton {
                                            objectName: "claudePlanUsage"; text: qsTr("Dettagli")
                                            implicitHeight: 25 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            subtle: true
                                            Accessible.name: qsTr("Dettagli dell’utilizzo del piano Claude")
                                            onClicked: metricsDialog.open()
                                        }
                                    }
                                    RowLayout {
                                        // The balance lives in the account card; here only when it needs attention.
                                        visible: workspace.backend === "kira_cloud" && (!kiraCloudAccount.connected || (kiraCloudAccount.totalAvailable <= 0 && !kiraCloudAccount.quotaActive))
                                        Layout.fillWidth: true; spacing: 6
                                        Text {
                                            objectName: "kiraCloudPlanIndicator"
                                            Layout.fillWidth: true
                                            text: kiraCloudAccount.chatFooterText
                                            font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            color: appearance.colors.warning
                                            textFormat: Text.PlainText; wrapMode: Text.Wrap
                                        }
                                        KButton {
                                            objectName: "kiraCloudPlanUsage"
                                            text: kiraCloudAccount.connected ? qsTr("Account Kira") : qsTr("Accedi a Kira Cloud")
                                            implicitHeight: 25 + Math.max(0, appearance.uiFont.pixelSize - 13)
                                            font.pixelSize: Math.max(10, appearance.uiFont.pixelSize - 2)
                                            subtle: true
                                            onClicked: {
                                                if (kiraCloudAccount.connected) {
                                                    kiraCloudAccount.refresh()
                                                    accountUsage.refresh()
                                                    kiraAccountDialog.open()
                                                } else {
                                                    window.page = 1
                                                    modelsPage.show("kira_cloud")
                                                }
                                            }
                                        }
                                    }
                                }
                                Text {
                                    visible: workspace.backend === "openai_chatgpt" && workspace.planQuotaLimited
                                    Layout.fillWidth: true
                                    text: qsTr("Controlla il limite assegnato a Kira o attendi il ripristino del limite prima di riprovare.")
                                    textFormat: Text.PlainText; wrapMode: Text.Wrap
                                    font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; color: appearance.colors.muted
                                }
                            }
                        }
                        BrowserPane {
                            visible: workspace.web.paneVisible
                            SplitView.preferredWidth: Math.max(400, browserSplit.width * 0.55)
                            SplitView.minimumWidth: 340; SplitView.fillWidth: window.browserFocused
                            onSettingsRequested: webDialog.open()
                        }
                        StudioPane {
                            visible: workspace.studio.paneVisible
                            SplitView.preferredWidth: Math.max(400, browserSplit.width * 0.55)
                            SplitView.minimumWidth: 340; SplitView.fillWidth: window.studioFocused
                        }
                        CanvasPane {
                            visible: workspace.canvas.paneVisible
                            SplitView.preferredWidth: Math.max(520, browserSplit.width * 0.58)
                            SplitView.minimumWidth: 380; SplitView.fillWidth: window.canvasFocused
                        }
                        Item {
                            objectName: "workspacePanelSpace"
                            visible: panelHost.reservedWidth > 0
                            SplitView.preferredWidth: panelHost.reservedWidth
                            SplitView.minimumWidth: panelHost.reservedWidth
                            SplitView.maximumWidth: panelHost.reservedWidth
                        }
                        Rectangle {
                            id: detailsPanel; objectName: "detailsPanel"
                            SplitView.preferredWidth: window.workPanelWidth; SplitView.minimumWidth: window.workPanelWidth
                            color: appearance.colors.sidebar
                            visible: window.detailsVisible && window.workPanelSide && !workspace.web.paneVisible && !workspace.studio.paneVisible && !workspace.canvas.paneVisible && !panelHost.activePanel
                            Rectangle { anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom; width: 1; color: appearance.colors.border }
                            // Built only while shown: a closed panel creates nothing and derives nothing.
                            Loader { id: workPanelSideLoader; anchors.fill: parent; anchors.leftMargin: 1; active: detailsPanel.visible; sourceComponent: workPanelComponent }
                        }
                    }
                }
                ScrollView {
                    id: modelsScroll; clip: true; contentWidth: availableWidth
                    ColumnLayout {
                        id: modelsPage
                        readonly property real sideMargin: modelsScroll.availableWidth < 900 ? 24 : Math.max(28, (modelsScroll.availableWidth - 960) / 2)
                        // With a chat open (or when inspecting a disabled provider), the provider buttons
                        // only show and configure a provider; "Usa modello" is what moves the chat to it.
                        property string viewedBackend: ""
                        readonly property bool foreign: viewedBackend.length > 0 && viewedBackend !== workspace.backend
                        readonly property string shownBackend: viewedBackend.length > 0 ? viewedBackend : workspace.backend
                        readonly property bool shownProviderEnabled: providerEnabled(shownBackend)
                        readonly property var viewedCatalog: { workspace.models; return foreign ? workspace.catalogFor(viewedBackend) : ({}) }
                        // The list on this page, read through the same filters and order as the chat's model choice.
                        readonly property var shownRows: !shownProviderEnabled ? [] : foreign ? (viewedCatalog.models || []) : workspace.models
                        readonly property var shownView: { workspace.modelView; return workspace.modelViewFor(shownRows) }
                        readonly property var shownSections: { workspace.modelView; return workspace.modelSections(shownRows) }
                        // Filter the full catalog, but only create the cards the user has asked to see.
                        readonly property int batchSize: 40
                        property int cardLimit: batchSize
                        readonly property string filterKey: JSON.stringify([shownBackend, shownView.query, shownView.kind,
                            shownView.group, shownView.sort, shownView.zero_only])
                        onFilterKeyChanged: cardLimit = batchSize
                        readonly property int matchCount: shownSections.reduce((n, section) => n + section.models.length, 0)
                        readonly property var cardSections: {
                            if (matchCount <= cardLimit) return shownSections
                            const result = []
                            let remaining = cardLimit
                            for (const section of shownSections) {
                                if (remaining <= 0) break
                                result.push({id: section.id, total: section.models.length, models: section.models.slice(0, remaining)})
                                remaining -= section.models.length
                            }
                            return result
                        }
                        function providerEnabled(backend) {
                            const disabled = workspace.disabledBackends || []
                            return disabled.indexOf(backend) < 0
                        }
                        function show(backend) {
                            viewedBackend = backend
                            if (!providerEnabled(backend)) {
                                return
                            }
                            if (backend === "google_cloud") googleAccount.refresh()
                            if (backend === "openai_api") openaiApiAccount.refresh()
                            if (backend === "openrouter") openrouterAccount.refresh()
                            if (backend === "kira_cloud") kiraCloudAccount.refresh()
                            if (backend === "openai_compatible") endpointAccount.refresh()
                            if (backend === "claude_api") claudeApiAccount.refresh()
                            if (backend === "kira_local") kiraLocal.refresh()
                            if ((workspace.sessionId.length === 0 || backend === workspace.backend) && !workspace.busy && !assistant.active) {
                                workspace.setBackend(backend)
                            } else {
                                workspace.discover(backend)
                            }
                        }
                        width: modelsScroll.availableWidth; spacing: 18
                        RowLayout {
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; Layout.topMargin: 30
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 6
                                Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Hub Provider e Modelli"); color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 11; font.weight: Font.DemiBold; font.letterSpacing: -0.2; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: Text.PlainText; text: qsTr("Gestisci i provider locali e cloud integrati in Kira, abilita o disattiva ciascun servizio e scegli il modello attivo per chat, agenti e team."); color: appearance.colors.textSecondary; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            }
                            KButton { objectName: "modelsRefreshButton"; text: qsTr("Aggiorna"); iconName: "refresh"; enabled: modelsPage.shownProviderEnabled; onClicked: workspace.refreshModels(modelsPage.shownBackend); toolTipText: qsTr("Aggiorna il catalogo del provider selezionato") }
                        }
                        // Providers are a segmented row; the selected one carries the page.
                        Flow {
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; spacing: 6
                            KButton { objectName: "kiraCloudBackendButton"; text: qsTr("Kira Cloud") + (modelsPage.providerEnabled("kira_cloud") ? "" : " · Off"); opacity: modelsPage.providerEnabled("kira_cloud") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "kira_cloud"; onClicked: modelsPage.show("kira_cloud") }
                            KButton { objectName: "ollamaBackendButton"; text: "Ollama" + (modelsPage.providerEnabled("ollama") ? "" : " · Off"); opacity: modelsPage.providerEnabled("ollama") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "ollama"; onClicked: modelsPage.show("ollama") }
                            KButton { objectName: "codexBackendButton"; text: "Codex" + (modelsPage.providerEnabled("codex") ? "" : " · Off"); opacity: modelsPage.providerEnabled("codex") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "codex"; onClicked: modelsPage.show("codex") }
                            KButton { objectName: "directBackendButton"; text: qsTr("OpenAI · ChatGPT") + (modelsPage.providerEnabled("openai_chatgpt") ? "" : " · Off"); opacity: modelsPage.providerEnabled("openai_chatgpt") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "openai_chatgpt"; onClicked: modelsPage.show("openai_chatgpt") }
                            KButton { objectName: "openaiApiBackendButton"; text: "OpenAI API" + (modelsPage.providerEnabled("openai_api") ? "" : " · Off"); opacity: modelsPage.providerEnabled("openai_api") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "openai_api"; onClicked: modelsPage.show("openai_api") }
                            KButton { objectName: "deepseekBackendButton"; text: qsTr("DeepSeek API") + (modelsPage.providerEnabled("deepseek_account") ? "" : " · Off"); opacity: modelsPage.providerEnabled("deepseek_account") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "deepseek_account"; onClicked: modelsPage.show("deepseek_account") }
                            KButton { objectName: "deepseekWebBackendButton"; text: qsTr("DeepSeek Web") + (modelsPage.providerEnabled("deepseek_web") ? "" : " · Off"); opacity: modelsPage.providerEnabled("deepseek_web") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "deepseek_web"; onClicked: modelsPage.show("deepseek_web") }
                            KButton { objectName: "claudeCodeBackendButton"; text: qsTr("Claude Code") + (modelsPage.providerEnabled("claude_code") ? "" : " · Off"); opacity: modelsPage.providerEnabled("claude_code") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "claude_code"; onClicked: modelsPage.show("claude_code") }
                            KButton { objectName: "googleCloudBackendButton"; text: qsTr("Google Cloud · Vertex AI") + (modelsPage.providerEnabled("google_cloud") ? "" : " · Off"); opacity: modelsPage.providerEnabled("google_cloud") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "google_cloud"; onClicked: modelsPage.show("google_cloud") }
                            KButton { objectName: "kiraLocalBackendButton"; text: qsTr("Kira Local (anteprima)") + (modelsPage.providerEnabled("kira_local") ? "" : " · Off"); opacity: modelsPage.providerEnabled("kira_local") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "kira_local"; onClicked: modelsPage.show("kira_local") }
                            KButton { objectName: "endpointBackendButton"; text: qsTr("Endpoint compatibile OpenAI") + (modelsPage.providerEnabled("openai_compatible") ? "" : " · Off"); opacity: modelsPage.providerEnabled("openai_compatible") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "openai_compatible"; onClicked: modelsPage.show("openai_compatible") }
                            KButton { objectName: "claudeApiBackendButton"; text: "Claude API" + (modelsPage.providerEnabled("claude_api") ? "" : " · Off"); opacity: modelsPage.providerEnabled("claude_api") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "claude_api"; onClicked: modelsPage.show("claude_api") }
                            KButton { objectName: "openrouterBackendButton"; text: qsTr("OpenRouter con chiave propria") + (modelsPage.providerEnabled("openrouter") ? "" : " · Off"); opacity: modelsPage.providerEnabled("openrouter") || checked ? 1.0 : 0.55; cornerRadius: 17; checked: modelsPage.shownBackend === "openrouter"; onClicked: modelsPage.show("openrouter") }
                        }
                        // One status line: what the provider reported and the actions that follow.
                        Rectangle {
                            objectName: "providerStatusCard"
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin
                            implicitHeight: providerStatusRow.implicitHeight + 24; radius: 12
                            color: appearance.colors.surface; border.color: appearance.colors.border
                            RowLayout {
                                id: providerStatusRow; anchors.fill: parent; anchors.margins: 12; anchors.leftMargin: 16; spacing: 12
                                Rectangle { objectName: "providerStatusDot"; width: 10; height: 10; radius: 5; color: !modelsPage.shownProviderEnabled ? muted : modelsPage.foreign ? (modelsPage.viewedCatalog.available ? appearance.colors.success : modelsPage.viewedCatalog.error ? appearance.colors.warning : muted) : workspace.providerState === "error" ? appearance.colors.danger : workspace.providerState === "ok" ? appearance.colors.success : workspace.providerState === "warning" ? appearance.colors.warning : muted; Layout.alignment: Qt.AlignVCenter }
                                ReadText { objectName: "providerStatusText"; text: !modelsPage.shownProviderEnabled ? qsTr("%1 è disattivato · Riattivalo con il pulsante a destra per utilizzarlo nelle chat e nei team.").arg(kformat.providerLabel(modelsPage.shownBackend)) : !modelsPage.foreign ? workspace.providerText : modelsPage.viewedCatalog.available ? qsTr("%1 modelli disponibili. Questa chat usa %2: con «Usa modello» la continui con %3.").arg((modelsPage.viewedCatalog.models || []).length).arg(kformat.providerLabel(workspace.backend)).arg(kformat.providerLabel(modelsPage.viewedBackend)) : modelsPage.viewedCatalog.error ? qsTr("%1 non è ancora pronto: %2").arg(kformat.providerLabel(modelsPage.viewedBackend)).arg(modelsPage.viewedCatalog.error) : qsTr("Caricamento dei modelli…"); Layout.fillWidth: true; color: !modelsPage.shownProviderEnabled ? muted : !modelsPage.foreign && workspace.providerUnavailable ? appearance.colors.danger : appearance.colors.text; wrapMode: Text.Wrap }
                                KButton { objectName: "kiraCloudStatusLoginButton"; text: kiraCloudAccount.connected ? qsTr("Account Kira · %1").arg(kiraCloudAccount.planName) : qsTr("Accedi a Kira Account"); primary: !kiraCloudAccount.connected; visible: modelsPage.shownBackend === "kira_cloud" && modelsPage.shownProviderEnabled; onClicked: kiraAccountDialog.open() }
                                KButton { objectName: "codexLoginButton"; text: qsTr("Accedi con Codex"); iconName: "external"; visible: modelsPage.shownBackend === "codex" && modelsPage.shownProviderEnabled; onClicked: workspace.login() }
                                KButton {
                                    objectName: "providerEnableToggleButton"
                                    text: modelsPage.shownProviderEnabled ? qsTr("Disattiva provider") : qsTr("Attiva provider")
                                    iconName: modelsPage.shownProviderEnabled ? "close" : "check"
                                    primary: !modelsPage.shownProviderEnabled
                                    subtle: modelsPage.shownProviderEnabled
                                    enabled: workspace.providersKnown && !(modelsPage.shownProviderEnabled && workspace.busy && workspace.backend === modelsPage.shownBackend)
                                    toolTipText: !workspace.providersKnown ? qsTr("Avvio del servizio…")
                                        : modelsPage.shownProviderEnabled
                                        ? qsTr("Spegni %1: Kira non lo contatta più e non lo usa in chat, team e attività").arg(kformat.providerLabel(modelsPage.shownBackend))
                                        : qsTr("Accendi %1 per usarlo nelle chat e nei team").arg(kformat.providerLabel(modelsPage.shownBackend))
                                    Accessible.name: text
                                    onClicked: {
                                        const target = modelsPage.shownBackend
                                        // The service answers; the page then shows the provider as it is.
                                        if (workspace.setProviderEnabled(target, !modelsPage.shownProviderEnabled))
                                            modelsPage.viewedBackend = target
                                    }
                                }
                            }
                        }
                        OpenAIApiPane { objectName: "openaiApiPane"; objectPrefix: "openaiApi"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "openai_api"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        DirectAccountPane { objectPrefix: "modelsChatGPT"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "openai_chatgpt"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        DeepSeekAccountPane { visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "deepseek_account"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        DeepSeekWebPane { objectName: "deepseekWebPane"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "deepseek_web"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        GoogleCloudPane { objectName: "googleCloudPane"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "google_cloud"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        KiraCloudPane { objectName: "kiraCloudPane"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "kira_cloud"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        ReadText { objectName: "kiraLocalProviderNotice"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "kira_local"; text: qsTr("Anteprima. Kira usa i modelli che Ollama ha già scaricato su questo disco, senza copiarli e anche con Ollama spento, e li fa girare con llama-server sulla GPU. Al primo messaggio scarica il motore llama.cpp da GitHub; si spegne da solo dopo i minuti di inattività scelti in Impostazioni → Connessioni."); Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; color: appearance.colors.textSecondary }
                        ReadText { objectName: "endpointProviderNotice"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "openai_compatible"; text: qsTr("Modelli di un server locale compatibile OpenAI (llama-server, LM Studio, Jan, vLLM) all’indirizzo %1. Indirizzo, chiave e finestra di contesto si impostano in Impostazioni → Connessioni; Kira compatta le chat lunghe come con Ollama.").arg(endpointAccount.baseUrl); Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; color: appearance.colors.textSecondary }
                        OpenRouterPane { objectName: "openrouterPane"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "openrouter"; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        ReadText { objectName: "claudeCodePersonalNotice"; visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "claude_code"; text: qsTr("Claude Code usa l'accesso già fatto nel tuo Claude Code locale: Kira non legge né conserva le credenziali. Solo per uso personale: non distribuire Kira con questo provider. I permessi del progetto decidono gli strumenti di Claude Code; Kira blocca i percorsi fuori dal progetto e registra le azioni osservate."); Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; color: muted; wrapMode: Text.Wrap }
                        ModelFilterBar { objectName: "pageModelFilters"; view: modelsPage.shownView; prefix: "page"; quota: modelsPage.shownBackend === "kira_cloud" && kiraCloudAccount.quotaActive; visible: modelsPage.shownProviderEnabled && modelsPage.shownView.useful === true; Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin }
                        // What the labels on the cards mean, in the words of the legend published on the site.
                        RowLayout {
                            id: retentionLegend
                            objectName: "modelsRetentionLegend"
                            readonly property var zeroRow: modelsPage.shownRows.find(function(row) { return !!row.data_retention && row.data_retention.mode === "zero" }) || null
                            visible: modelsPage.shownProviderEnabled && modelsPage.shownBackend === "kira_cloud" && modelsPage.shownSections.length > 0
                                && modelsPage.shownRows.some(function(row) { return !!row.data_retention })
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin
                            spacing: 8
                            RetentionLabel {
                                objectName: "modelsRetentionLegendLabel"
                                pill: false
                                retention: retentionLegend.zeroRow ? retentionLegend.zeroRow.data_retention : null
                                textSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                Layout.alignment: Qt.AlignTop
                            }
                            Text {
                                objectName: "modelsRetentionLegendText"
                                text: qsTr("Kira Cloud manda le richieste solo a server che non conservano testi, immagini e audio dopo la risposta. Con gli altri modelli chi li esegue può conservarli per un periodo limitato (tra parentesi, se lo dichiara), per esempio per i controlli contro gli abusi.")
                                textFormat: Text.PlainText; wrapMode: Text.Wrap
                                color: appearance.colors.textSecondary
                                font.family: appearance.uiFont.family; font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                Layout.fillWidth: true; Layout.alignment: Qt.AlignTop
                            }
                        }
                        RowLayout {
                            objectName: "modelsNoMatch"
                            visible: modelsPage.shownProviderEnabled && modelsPage.shownRows.length > 0 && modelsPage.shownSections.length === 0
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; spacing: 10
                            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Nessun modello corrisponde alla ricerca o ai filtri scelti."); color: muted; font.pixelSize: appearance.uiFont.pixelSize; wrapMode: Text.Wrap; Layout.fillWidth: true }
                            KButton { text: qsTr("Mostra tutti"); onClicked: workspace.resetModelView() }
                        }
                        Repeater {
                          model: modelsPage.cardSections
                          delegate: ColumnLayout {
                            id: modelSection
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin
                            spacing: 10
                            Text {
                                objectName: "modelSectionTitle_" + modelSection.index
                                visible: String(modelSection.modelData.id || "").length > 0
                                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic
                                textFormat: Text.PlainText
                                text: kformat.modelGroupLabel(modelSection.modelData.id) + "  ·  " + (modelSection.modelData.total || modelSection.modelData.models.length)
                                color: appearance.colors.textSecondary
                                font.pixelSize: appearance.uiFont.pixelSize + 1; font.weight: Font.DemiBold
                                Layout.fillWidth: true; elide: Text.ElideRight
                            }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: modelsScroll.availableWidth - modelsPage.sideMargin * 2 < 700 ? 1 : 2; columnSpacing: 14; rowSpacing: 14
                            Repeater {
                                model: modelSection.modelData.models
                                delegate: Rectangle {
                                    id: modelCard
                                    required property var modelData
                                    objectName: "modelCard_" + modelData.id
                                    readonly property bool selected: !modelsPage.foreign && workspace.selectedModel === modelData.id
                                    readonly property var efforts: (modelData.supported_reasoning_efforts || []).map(function(value) { return typeof value === "string" ? value : String(value.reasoningEffort || value.reasoning_effort || "") })
                                    // Cards in one row share their height; the action stays at the bottom.
                                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 0
                                    implicitHeight: modelColumn.implicitHeight + 32; radius: 14
                                    color: appearance.colors.surface
                                    border.width: selected ? 2 : 1
                                    border.color: selected ? appearance.colors.accent : appearance.colors.border
                                    ColumnLayout {
                                        id: modelColumn; anchors.fill: parent; anchors.margins: 16; spacing: 6
                                        RowLayout {
                                            Layout.fillWidth: true; spacing: 10
                                            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: modelCard.modelData.name || modelCard.modelData.id; color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 4; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
                                            Text { font.family: appearance.codeFont.family; textFormat: Text.PlainText; text: modelCard.modelData.id; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); elide: Text.ElideMiddle; Layout.maximumWidth: 200 }
                                        }
                                        // How long the data may be kept, as Kira Cloud's catalog states it.
                                        RetentionLabel {
                                            objectName: "modelRetention_" + modelCard.modelData.id
                                            retention: modelsPage.shownBackend === "kira_cloud" ? modelCard.modelData.data_retention || null : null
                                            explains: true
                                            Layout.maximumWidth: modelColumn.width
                                        }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelMaker_" + modelCard.modelData.id; text: modelsPage.shownView.sort !== "recommended" && modelCard.modelData.group !== "__quick__" ? kformat.modelGroupLabel(modelCard.modelData.group) : ""; visible: text.length > 0; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); Layout.fillWidth: true; elide: Text.ElideRight }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelDescription_" + modelCard.modelData.id; text: String(modelCard.modelData.description || ""); visible: text.length > 0; color: appearance.colors.text; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); Layout.fillWidth: true; wrapMode: Text.Wrap }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelCapability_" + modelCard.modelData.id; text: modelsPage.shownBackend === "claude_code" ? qsTr("Agente Claude Code · azioni native osservate da Kira") : modelsPage.shownBackend === "deepseek_web" ? qsTr("Strumenti mediati da Kira · protocollo sperimentale") : modelCard.modelData.capabilities && modelCard.modelData.capabilities.audio_generation === true ? qsTr("Legge ad alta voce il testo del messaggio · nessuno strumento, nessuna cronologia inviata") : modelCard.modelData.capabilities && modelCard.modelData.capabilities.image_generation === true ? (modelCard.modelData.capabilities.images === true ? qsTr("Crea e modifica immagini · descrivi l'immagine o allegane una da modificare") : qsTr("Crea immagini da una descrizione")) : modelCard.modelData.tools_verified ? qsTr("Strumenti verificati") : modelCard.modelData.tools_metadata ? qsTr("Supporto strumenti dichiarato · verifica al primo uso") : modelsPage.shownBackend === "codex" ? qsTr("Agente Codex · l'accesso va confermato con un turno reale") : (["kira_cloud", "openai_chatgpt", "deepseek_account", "google_cloud"].indexOf(modelsPage.shownBackend) >= 0 || (["openai_api", "openrouter"].indexOf(modelsPage.shownBackend) >= 0 && modelCard.modelData.capabilities && modelCard.modelData.capabilities.tools === true)) ? qsTr("Strumenti gestiti da Kira · verifica al primo uso") : qsTr("Conversazione"); color: appearance.colors.textSecondary; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); Layout.fillWidth: true; wrapMode: Text.Wrap }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelSize_" + modelCard.modelData.id; visible: !!modelCard.modelData.size_bytes || modelsPage.shownBackend === "ollama"; text: modelCard.modelData.size_bytes ? qsTr("Dimensione modello: %1 GiB").arg(Number(modelCard.modelData.size_bytes / 1073741824).toLocaleString(Qt.locale(localization.language), "f", 2)) : qsTr("Dimensione / VRAM: consulta i dati disponibili sotto"); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3); Layout.fillWidth: true; wrapMode: Text.Wrap }
                                        // Kira Cloud's quota: how much of it the model uses, in place of its price.
                                        ColumnLayout {
                                            objectName: "modelUsage_" + modelCard.modelData.id
                                            readonly property bool eco: kformat.usageIsEco(modelCard.modelData)
                                            readonly property int dots: kformat.usageDots(modelCard.modelData)
                                            visible: modelsPage.shownBackend === "kira_cloud" && kformat.usageShown(modelCard.modelData) && usageCardLine.text.length > 0
                                            Layout.fillWidth: true; spacing: 2
                                            RowLayout {
                                                visible: parent.dots > 0
                                                spacing: 6
                                                Text { text: qsTr("Consumo"); textFormat: Text.PlainText; color: appearance.colors.text; font.family: appearance.uiFont.family; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
                                                UsageDots { objectName: "modelUsageDots_" + modelCard.modelData.id; filled: parent.parent.dots }
                                                Text { text: kformat.usageLevelName((modelCard.modelData.usage_estimate || {}).level); textFormat: Text.PlainText; color: appearance.colors.text; font.family: appearance.uiFont.family; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
                                            }
                                            Text {
                                                id: usageCardLine
                                                objectName: "modelUsageText_" + modelCard.modelData.id
                                                text: kformat.usageCardText(modelCard.modelData)
                                                textFormat: Text.PlainText; wrapMode: Text.Wrap; Layout.fillWidth: true
                                                color: parent.eco ? appearance.colors.success : parent.dots > 0 ? muted : appearance.colors.text
                                                font.family: appearance.uiFont.family; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
                                            }
                                        }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelPrice_" + modelCard.modelData.id; readonly property var pricing: modelCard.modelData.pricing || null; readonly property string unit: pricing && pricing.currency === "USD" ? "$" : "€"; readonly property bool perImage: !!pricing && pricing.per_image > 0; readonly property bool spoken: !!modelCard.modelData.capabilities && modelCard.modelData.capabilities.audio_generation === true; readonly property string voicePrice: spoken && pricing ? kformat.voicePrice(pricing) : ""; visible: !(modelsPage.shownBackend === "kira_cloud" && kformat.usageShown(modelCard.modelData)) && !!pricing && (perImage || voicePrice.length > 0 || pricing.input_per_1m > 0 || pricing.output_per_1m > 0); text: !visible ? "" : spoken ? qsTr("Costo indicativo: %1").arg(voicePrice) + (modelCard.modelData.premium === true ? " · " + qsTr("Premium") : "") + (modelCard.modelData.audio && modelCard.modelData.audio.free_lane === true ? " · " + qsTr("gratis quando disponibile") : "") : perImage ? qsTr("Costo indicativo: da %1 per immagine").arg(Number(pricing.per_image).toLocaleString(kformat.uiLocale(), "f", pricing.per_image < 0.1 ? 3 : 2) + " " + unit) : qsTr("Costo per 1M di token: %1 in ingresso · %2 in uscita").arg(Number(pricing.input_per_1m).toLocaleString(kformat.uiLocale(), "f", 2) + " " + unit).arg(Number(pricing.output_per_1m).toLocaleString(kformat.uiLocale(), "f", 2) + " " + unit); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); wrapMode: Text.Wrap; Layout.fillWidth: true }
                                        Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "modelScore_" + modelCard.modelData.id; readonly property real score: kformat.modelScore(modelCard.modelData); visible: score > 0; text: visible ? qsTr("Indice di capacità: %1 · da test indipendenti").arg(Number(score).toLocaleString(kformat.uiLocale(), "f", 0)) : ""; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1); wrapMode: Text.Wrap; Layout.fillWidth: true }
                                        Flow {
                                            visible: modelCard.efforts.length > 0
                                            Layout.fillWidth: true; spacing: 4
                                            Repeater {
                                                model: modelCard.efforts
                                                delegate: Rectangle {
                                                    required property string modelData
                                                    implicitWidth: effortLabel.implicitWidth + 14; implicitHeight: 20; radius: 10
                                                    color: workspace.selectedEffort === modelData && modelCard.selected ? appearance.colors.accentSoft : appearance.colors.surfaceAlt
                                                    Text { id: effortLabel; anchors.centerIn: parent; text: parent.modelData; textFormat: Text.PlainText; font.family: appearance.codeFont.family; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3); color: appearance.colors.textSecondary }
                                                }
                                            }
                                        }
                                        Item { Layout.fillHeight: true }
                                        RowLayout {
                                            Layout.fillWidth: true; Layout.topMargin: 4
                                            Item { Layout.fillWidth: true }
                                            Text { visible: modelCard.selected; font.family: appearance.uiFont.family; textFormat: Text.PlainText; text: qsTr("Selezionato"); color: appearance.colors.accent; font.weight: Font.DemiBold; font.pixelSize: appearance.uiFont.pixelSize }
                                            KButton { objectName: "useModel_" + modelCard.modelData.id; visible: !modelCard.selected; text: qsTr("Usa modello"); enabled: !workspace.busy && !assistant.active && modelsPage.shownProviderEnabled; onClicked: { if (modelsPage.foreign && workspace.sessionId.length > 0) { providerSwitch.chooseModel(modelsPage.viewedBackend, modelCard.modelData.id); return } if (modelsPage.foreign) workspace.setBackend(modelsPage.shownBackend); workspace.setModel(modelCard.modelData.id); if (hasProject) window.page = 0 } }
                                        }
                                    }
                                }
                            }
                        }
                          }
                        }
                        KButton {
                            objectName: "showMoreModels"
                            Layout.alignment: Qt.AlignHCenter
                            visible: modelsPage.matchCount > modelsPage.cardLimit
                            text: qsTr("Mostra altri modelli (%1 di %2)").arg(modelsPage.cardLimit).arg(modelsPage.matchCount)
                            onClicked: modelsPage.cardLimit += modelsPage.batchSize
                        }
                        // Raw provider data stay available, folded by default.
                        Rectangle {
                            visible: !modelsPage.foreign && modelsPage.shownProviderEnabled
                            Layout.fillWidth: true; Layout.leftMargin: modelsPage.sideMargin; Layout.rightMargin: modelsPage.sideMargin; Layout.bottomMargin: 30
                            implicitHeight: catalogColumn.implicitHeight + 2; radius: 12
                            color: appearance.colors.surface; border.color: appearance.colors.border
                            ColumnLayout {
                                id: catalogColumn; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; spacing: 0
                                KButton {
                                    id: catalogToggle; objectName: "catalogToggle"
                                    Layout.fillWidth: true; implicitHeight: 42
                                    text: qsTr("Diagnostica e catalogo grezzo del provider"); iconName: checked ? "chevron-down" : "chevron-right"
                                    subtle: true; quietSelection: true; leftAligned: true; checkable: true; checked: false
                                    Accessible.name: checked ? qsTr("Nascondi i dati del provider") : qsTr("Mostra i dati del provider")
                                }
                                ReadText { objectName: "catalogText"; visible: catalogToggle.checked; color: appearance.colors.codeText; text: workspace.catalogText; Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.bottomMargin: 16; font.family: appearance.codeFont.family; font.styleName: appearance.codeFont.styleName; font.weight: appearance.codeFont.weight; font.italic: appearance.codeFont.italic; font.pixelSize: appearance.codeFont.pixelSize - 1 }
                            }
                        }
                    }
                }
                ColumnLayout {
                    spacing: 18
                    Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: hasProject ? qsTr("Esecuzioni di %1").arg(workspace.project.name) : qsTr("Apri un progetto per vedere le esecuzioni."); color: appearance.colors.text; font.pixelSize: appearance.uiFont.pixelSize + 5; Layout.fillWidth: true; Layout.margins: 28; wrapMode: Text.WordWrap }
                    ListView {
                        id: activityList
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.leftMargin: 28; Layout.rightMargin: 28
                        clip: true; spacing: 12; model: workspace.activity
                        ScrollBar.vertical: ScrollBar {}
                        delegate: Rectangle {
                            required property var modelData
                            width: activityList.width; implicitHeight: activityColumn.implicitHeight + 26
                            color: appearance.colors.surfaceAlt; radius: 9; border.color: appearance.colors.border
                            ColumnLayout {
                                id: activityColumn; anchors.fill: parent; anchors.margins: 13; spacing: 9
                                RowLayout { Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: Text.PlainText; text: modelData.label; color: accent; font.weight: Font.Medium; Layout.fillWidth: true } Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; objectName: "activityStarted_" + modelData.id; text: kformat.timestamp(modelData.created_at); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3) } }
                                ReadText { text: modelData.requestExcerpt || modelData.prompt || ""; Layout.fillWidth: true }
                                RowLayout {
                                    KButton { text: qsTr("Apri chat"); subtle: true; onClicked: { workspace.selectSession(modelData.session_id); window.page = 0 } }
                                    KButton { text: qsTr("Dettagli"); subtle: true; onClicked: { window.eventDetails = modelData.details || ""; window.eventDetailsIsRun = true; eventDialog.open() } }
                                }
                                ReadText { text: modelData.error || ""; visible: text.length > 0; color: appearance.colors.danger; Layout.fillWidth: true }
                                Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Esecuzione %1").arg(modelData.id); color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 3); Layout.fillWidth: true; elide: Text.ElideMiddle }
                            }
                        }
                    }
                }
                SettingsPane {
                    onDiagnosticsRequested: diagnosticsDialog.open()
                    onSoulsRequested: soulDialog.open()
                    onUpdateRequested: updateDialog.open()
                }
                Loader {
                    objectName: "teamPageLoader"
                    active: window.page === 4
                    source: "TeamView.qml"
                }
            }
        }
        }
    }

    Loader {
        // Keep the editor alive once opened so returning from another page
        // preserves selection, focus and unsent edits.
        objectName: "imageEditorPage"
        active: false
        sourceComponent: ImageEditor {}
        Component.onCompleted: if (visible) active = true
        x: mainRow.x + workspaceColumn.x
        y: mainRow.y + workspaceColumn.y
        width: workspaceColumn.width
        height: workspaceColumn.height
        visible: window.imageEditorShown
        focus: visible
        onVisibleChanged: {
            if (visible) active = true
            else if (window.page === 0) prompt.forceActiveFocus()
        }
    }

    Popup {
        id: appTopMenuPopup
        objectName: "appTopMenuPopup"
        width: 280 + Math.max(0, appearance.uiFont.pixelSize - 13) * 8
        padding: 6
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: window.activeTopMenu = ""
        background: Rectangle {
            color: appearance.colors.surfaceAlt
            radius: 10
            border.color: appearance.colors.border
            border.width: 1
        }
        contentItem: ColumnLayout {
            spacing: 2
            Repeater {
                model: window.topMenuItems(window.activeTopMenu)
                delegate: Item {
                    id: topMenuRow
                    required property var modelData
                    readonly property bool isSep: Boolean(modelData.separator)
                    Layout.fillWidth: true
                    implicitHeight: isSep ? 9 : (30 + Math.max(0, appearance.uiFont.pixelSize - 13))
                    Rectangle {
                        visible: topMenuRow.isSep
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.leftMargin: 8; anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        height: 1
                        color: appearance.colors.border
                    }
                    KButton {
                        id: topMenuItemBtn
                        visible: !topMenuRow.isSep
                        objectName: topMenuRow.modelData.id || ""
                        anchors.fill: parent
                        text: topMenuRow.modelData.label || ""
                        iconName: topMenuRow.modelData.icon || ""
                        enabled: topMenuRow.modelData.enabled !== false
                        destructive: Boolean(topMenuRow.modelData.destructive)
                        subtle: true
                        leftAligned: true
                        Accessible.name: text
                        contentItem: Item {
                            KIcon {
                                visible: (topMenuRow.modelData.icon || "").length > 0
                                name: topMenuRow.modelData.icon || ""
                                ink: topMenuItemBtn.foreground
                                width: 16; height: 16
                                anchors.left: parent.left; anchors.leftMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                anchors.fill: parent
                                leftPadding: 34
                                rightPadding: topMenuShortcut.visible ? topMenuShortcut.implicitWidth + 18 : 12
                                text: topMenuItemBtn.text
                                font: topMenuItemBtn.font
                                color: topMenuItemBtn.foreground
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                verticalAlignment: Text.AlignVCenter
                            }
                            Text {
                                id: topMenuShortcut
                                visible: Boolean(topMenuRow.modelData.shortcut)
                                anchors.right: parent.right; anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                text: appearance.shortcutLabel(topMenuRow.modelData.shortcut || "")
                                font.family: appearance.codeFont.family
                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 2)
                                color: appearance.colors.muted
                                textFormat: Text.PlainText
                            }
                        }
                        onClicked: {
                            const fn = topMenuRow.modelData.action
                            appTopMenuPopup.close()
                            if (typeof fn === "function") fn()
                        }
                    }
                }
            }
        }
    }

    Popup {
        id: chatFilterMenu
        objectName: "chatFilterMenu"
        width: 210 + Math.max(0, appearance.uiFont.pixelSize - 13) * 6
        padding: 6
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            color: appearance.colors.surfaceAlt
            radius: 10
            border.color: appearance.colors.border
            border.width: 1
        }
        contentItem: ColumnLayout {
            spacing: 2
            Repeater {
                model: [
                    { key: "all", label: qsTr("Tutte le chat"), icon: "projects" },
                    { key: "pinned", label: qsTr("Fissate in alto"), icon: "pin" },
                    { key: "unread", label: qsTr("Non lette"), icon: "unread" },
                    { key: "archived", label: qsTr("Archiviate"), icon: "archive" }
                ]
                delegate: KButton {
                    required property var modelData
                    objectName: "chatFilter_" + modelData.key
                    Layout.fillWidth: true
                    implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    text: modelData.label
                    iconName: workspace.sessionFilter === modelData.key ? "check" : modelData.icon
                    checked: workspace.sessionFilter === modelData.key
                    quietSelection: true
                    subtle: true
                    leftAligned: true
                    Accessible.name: modelData.label
                    onClicked: {
                        workspace.setSessionFilter(modelData.key)
                        chatFilterMenu.close()
                    }
                }
            }
        }
    }

    Popup {
        id: projectContextMenu
        objectName: "projectContextMenu"
        width: 240 + Math.max(0, appearance.uiFont.pixelSize - 13) * 6
        padding: 6
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            color: appearance.colors.surfaceAlt
            radius: 10
            border.color: appearance.colors.border
            border.width: 1
        }
        contentItem: ColumnLayout {
            spacing: 2
            KButton {
                objectName: "projectMenuNewChat"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Nuova chat")
                iconName: "plus"; subtle: true; leftAligned: true
                onClicked: {
                    const pid = window.projectMenuId
                    projectContextMenu.close()
                    workspace.newChatInProject(pid)
                    window.page = 0
                }
            }
            KButton {
                objectName: "projectMenuOpenFolder"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Apri cartella del progetto")
                iconName: "folder"; subtle: true; leftAligned: true
                onClicked: {
                    const pid = window.projectMenuId
                    projectContextMenu.close()
                    if (workspace.project.id !== pid) workspace.openProject(pid)
                    workspace.openProjectFolder()
                }
            }
            KButton {
                objectName: "projectMenuPermissions"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Memoria e permessi…")
                iconName: "lock"; subtle: true; leftAligned: true
                onClicked: {
                    const pid = window.projectMenuId
                    projectContextMenu.close()
                    if (workspace.project.id !== pid) workspace.openProject(pid)
                    memoryDialog.open()
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.leftMargin: 8; Layout.rightMargin: 8; height: 1; color: appearance.colors.border }
            KButton {
                objectName: "projectMenuCopyPath"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Copia percorso progetto")
                iconName: "copy"; subtle: true; leftAligned: true
                onClicked: {
                    const rootPath = window.projectMenuRoot
                    projectContextMenu.close()
                    workspace.copy(rootPath)
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.leftMargin: 8; Layout.rightMargin: 8; height: 1; color: appearance.colors.border }
            KButton {
                objectName: "projectMenuDelete"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Elimina progetto…")
                iconName: "trash"; subtle: true; leftAligned: true; destructive: true
                Accessible.name: text
                onClicked: {
                    const proj = { id: window.projectMenuId, name: window.projectMenuName, root: window.projectMenuRoot }
                    projectContextMenu.close()
                    window.promptDeleteProject(proj)
                }
            }
        }
    }

    Popup {
        id: chatContextMenu
        objectName: "chatContextMenu"
        width: 245 + Math.max(0, appearance.uiFont.pixelSize - 13) * 6
        padding: 6
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            color: appearance.colors.surfaceAlt
            radius: 10
            border.color: appearance.colors.border
            border.width: 1
        }
        contentItem: ColumnLayout {
            spacing: 2
            KButton {
                objectName: "chatMenuRename"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Rinomina")
                iconName: "rename"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    const title = window.chatMenuTitle
                    chatContextMenu.close()
                    window.openRenameChat(sid, title)
                }
            }
            KButton {
                objectName: "chatMenuPin"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: window.chatMenuPinned ? qsTr("Rimuovi fissaggio") : qsTr("Fissa")
                iconName: "pin"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    const nextPinned = !window.chatMenuPinned
                    chatContextMenu.close()
                    workspace.pinSession(sid, nextPinned)
                }
            }
            KButton {
                objectName: "chatMenuUnread"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: window.chatMenuUnread ? qsTr("Segna come letta") : qsTr("Segna come non letta")
                iconName: "unread"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    const nextUnread = !window.chatMenuUnread
                    chatContextMenu.close()
                    workspace.markSessionUnread(sid, nextUnread)
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.leftMargin: 8; Layout.rightMargin: 8; height: 1; color: appearance.colors.border }
            KButton {
                id: chatMenuCopyToggleBtn
                objectName: "chatMenuCopyToggle"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Copia")
                iconName: "copy"; subtle: true; leftAligned: true
                checked: window.chatMenuCopyExpanded; quietSelection: true
                Accessible.name: text
                contentItem: Item {
                    KIcon {
                        name: "copy"
                        ink: chatMenuCopyToggleBtn.foreground
                        width: 16; height: 16
                        anchors.left: parent.left; anchors.leftMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        anchors.fill: parent
                        leftPadding: 34; rightPadding: 26
                        text: chatMenuCopyToggleBtn.text
                        font: chatMenuCopyToggleBtn.font
                        color: chatMenuCopyToggleBtn.foreground
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignVCenter
                    }
                    KIcon {
                        name: window.chatMenuCopyExpanded ? "chevron-down" : "chevron-right"
                        ink: appearance.colors.muted
                        width: 14; height: 14
                        anchors.right: parent.right; anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                onClicked: window.chatMenuCopyExpanded = !window.chatMenuCopyExpanded
            }
            ColumnLayout {
                visible: window.chatMenuCopyExpanded
                Layout.fillWidth: true
                Layout.leftMargin: 14
                spacing: 1
                KButton {
                    objectName: "chatMenuCopyMarkdown"
                    Layout.fillWidth: true
                    implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    text: qsTr("Copia trascrizione Markdown")
                    iconName: "document"; subtle: true; leftAligned: true
                    Accessible.name: text
                    onClicked: {
                        const sid = window.chatMenuSessionId
                        chatContextMenu.close()
                        workspace.copySessionItem(sid, "markdown")
                    }
                }
                KButton {
                    objectName: "chatMenuCopyTitle"
                    Layout.fillWidth: true
                    implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    text: qsTr("Copia titolo")
                    iconName: "labels"; subtle: true; leftAligned: true
                    Accessible.name: text
                    onClicked: {
                        const sid = window.chatMenuSessionId
                        chatContextMenu.close()
                        workspace.copySessionItem(sid, "title")
                    }
                }
                KButton {
                    objectName: "chatMenuCopyId"
                    Layout.fillWidth: true
                    implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    text: qsTr("Copia ID sessione")
                    iconName: "code"; subtle: true; leftAligned: true
                    Accessible.name: text
                    onClicked: {
                        const sid = window.chatMenuSessionId
                        chatContextMenu.close()
                        workspace.copySessionItem(sid, "id")
                    }
                }
                KButton {
                    objectName: "chatMenuCopyPath"
                    Layout.fillWidth: true
                    implicitHeight: 28 + Math.max(0, appearance.uiFont.pixelSize - 13)
                    text: qsTr("Copia percorso progetto")
                    iconName: "link"; subtle: true; leftAligned: true
                    Accessible.name: text
                    onClicked: {
                        const sid = window.chatMenuSessionId
                        chatContextMenu.close()
                        workspace.copySessionItem(sid, "path")
                    }
                }
            }
            KButton {
                objectName: "chatMenuBranch"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Dirama chat")
                iconName: "branch"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    chatContextMenu.close()
                    workspace.branchSession(sid)
                }
            }
            KButton {
                objectName: "chatMenuExport"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Esporta Markdown…")
                iconName: "export"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    window.exportChatSessionId = window.chatMenuSessionId
                    chatContextMenu.close()
                    chatMarkdownExport.open()
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.leftMargin: 8; Layout.rightMargin: 8; height: 1; color: appearance.colors.border }
            KButton {
                objectName: "chatMenuArchive"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: window.chatMenuArchived ? qsTr("Ripristina dall'archivio") : qsTr("Archivia")
                iconName: "archive"; subtle: true; leftAligned: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    const nextArch = !window.chatMenuArchived
                    chatContextMenu.close()
                    workspace.archiveSession(sid, nextArch)
                }
            }
            KButton {
                objectName: "chatMenuDelete"
                Layout.fillWidth: true
                implicitHeight: 30 + Math.max(0, appearance.uiFont.pixelSize - 13)
                text: qsTr("Elimina")
                iconName: "trash"; subtle: true; leftAligned: true; destructive: true
                Accessible.name: text
                onClicked: {
                    const sid = window.chatMenuSessionId
                    chatContextMenu.close()
                    workspace.deleteSession(sid)
                }
            }
        }
    }

    Component {
        id: workPanelComponent
        WorkPanel {
            tab: window.workPanelTab
            gauge: window.contextGauge
            permissionText: window.permissionLevel
            permissionWarning: window.permissionHostAccess || window.permissionCodexCommands
            // The side panels it opens take its place and unload it: each opens after the click.
            onTabChosen: function(key) { window.workPanelTab = key }
            onCloseRequested: Qt.callLater(window.closeWorkPanel)
            onModelRequested: Qt.callLater(function() { if (detailsDrawer.visible) detailsDrawer.close(); modelPopover.open() })
            onContextRequested: Qt.callLater(function() { chatContextDialog.open() })
            onSentContextRequested: Qt.callLater(function() { contextDialog.open() })
            onUsageRequested: Qt.callLater(function() { metricsDialog.open() })
            onQueueRequested: Qt.callLater(function() { workbenchDialog.openSection("queue") })
            onPermissionsRequested: Qt.callLater(function() { memoryDialog.open() })
            onArtifactsRequested: Qt.callLater(function() { artifactsDialog.open() })
            onActivityPageRequested: Qt.callLater(function() { window.page = 2 })
            onOperationRequested: function(row) { Qt.callLater(window.showOperation, row) }
            onFileRequested: function(path) { window.openWorkFile(path) }
        }
    }
    Drawer {
        id: detailsDrawer; objectName: "detailsDrawer"
        // A narrow window: the work panel slides over the chat instead of squeezing its column.
        edge: Qt.RightEdge; width: Math.min(window.workPanelWidth, window.width - 48); height: window.height
        modal: true; interactive: true
        onClosed: if (window.detailsDrawerRequested) workspace.setUiPreference("details_visible", false)
        background: Rectangle { color: appearance.colors.sidebar; border.color: appearance.colors.border }
        Loader { id: workPanelDrawerLoader; anchors.fill: parent; active: detailsDrawer.visible; sourceComponent: workPanelComponent }
    }

    Loader {
        id: inputDialog
        parent: Overlay.overlay
        anchors.fill: parent
        active: inputs.requests.length > 0
        source: "InputDialog.qml"
        function open() { active = true; if (item) item.open() }
        onLoaded: if (inputs.pendingCount > 0) item.open()
    }
    ActionPalette { id: actionPalette; parent: Overlay.overlay; onSelected: function(action) { window.chooseAction(action) }; onClosed: window.commandStart = -1 }
    ProjectFileDialog {
        id: projectFileDialog; parent: Overlay.overlay
        onMentionSelected: function(kind, value, token) {
            if (window.mentionStart >= 0 && prompt.text.slice(window.mentionStart, window.mentionStart + 1) === "@") {
                prompt.remove(window.mentionStart, window.mentionStart + 1)
            }
            window.mentionStart = -1
            mentions.chooseUniversalItem(kind, value, token)
            prompt.forceActiveFocus()
        }
        onClosed: window.mentionStart = -1
    }
    // Covers the window, popups included, until the startup stages are done.
    KiraLoadingScreen { parent: Overlay.overlay }
    UpdateDialog { id: updateDialog }
    WorkbenchDialog { id: workbenchDialog; parent: Overlay.overlay }
    KiraFileDialog {
        id: chatMarkdownExport; mode: "save"; purpose: "export"; title: qsTr("Esporta chat")
        nameFilters: [qsTr("Markdown (*.md)")]; defaultSuffix: "md"; suggestedName: window.exportName(qsTr("chat"))
        onAccepted: {
            const targetSid = window.exportChatSessionId || workspace.sessionId
            window.exportChatSessionId = ""
            if (targetSid && targetSid !== workspace.sessionId) workspace.exportSessionMarkdown(targetSid, selectedFile.toString())
            else workbench.exportChat(selectedFile.toString())
        }
    }
    WorkspaceDialog { id: resumeDialog; parent: Overlay.overlay; inspectorKey: "riprendi" }
    ActionDialog {
        id: actionDialog; parent: Overlay.overlay
        onProjectSelected: { window.showChat(); window.followOutput = true }
        onSoulRequested: function(soulId, viewMode) {
            window.showChat()
            souls.openSoulView(soulId, viewMode)
            soulDialog.open()
        }
        onResearchRequested: function(projectId, recordId) {
            window.showChat()
            if (projectId && (!workspace.project || workspace.project.id !== projectId)) {
                workspace.openProject(projectId)
            }
            researchDialog.open()
        }
        onCanvasRequested: function(projectId, artifactId) {
            window.showChat()
            if (projectId && (!workspace.project || workspace.project.id !== projectId)) {
                workspace.openProject(projectId)
            }
            workspace.canvas.openArtifactById(artifactId)
        }
    }
    DiagnosticsDialog { id: diagnosticsDialog; parent: Overlay.overlay }
    FeedbackDialog { id: feedbackDialog; parent: Overlay.overlay }
    ProviderSwitchDialog {
        id: providerSwitchDialog; parent: Overlay.overlay
        // A provider without access yet: show its setup on the models page.
        onConfigureRequested: function(backend) { window.page = 1; modelsPage.viewedBackend = backend; workspace.discover(backend) }
    }
    // The guide only navigates: provider, model and account stay the user's choice.
    OnboardingDialog { id: onboardingDialog; parent: Overlay.overlay; onCreateRequested: newProject.open(); onModelsRequested: window.page = 1 }
    ProviderChoiceDialog {
        id: providerChoiceDialog; parent: Overlay.overlay
        onSetupRequested: function(backend) { window.page = 1; modelsPage.show(backend) }
        onChatRequested: window.startWithProviders()
    }
    // The first start of a new profile opens the provider choice once the loading screen is gone,
    // at every start until a provider is turned on (Help → Choose providers… opens it any time).
    property bool providerChoiceOffered: false
    function offerProviderChoice() {
        if (!providerChoiceOffered && workspace.firstStartPending && workspace.startupStage === "ready") {
            providerChoiceOffered = true
            providerChoiceDialog.open()
        }
    }
    function openProviderChoice() { providerChoiceDialog.open() }
    function startWithProviders() {
        const on = workspace.enabledBackends || []
        const order = ["kira_local", "ollama", "kira_cloud", "codex", "claude_code", "openai_chatgpt"]
        const first = order.filter(function(b) { return on.indexOf(b) >= 0 }).concat(on)[0]
        if (first && workspace.sessionId.length === 0 && first !== workspace.backend) workspace.setBackend(first)
        window.page = 0
        if (hasProject) window.performAction("new_chat")
    }
    Connections {
        target: workspace
        function onChanged() { window.offerProviderChoice() }
        function onStartupChanged() { window.offerProviderChoice() }
    }

    KiraFileDialog {
        id: folderDialog; objectName: "projectFolderDialog"; mode: "folder"; purpose: "project"
        title: qsTr("Scegli la cartella del progetto")
        subtitle: qsTr("Kira lavorerà in questa cartella con i permessi che scegli per il progetto.")
        currentFolder: rootInput.text
        onAccepted: rootInput.text = selectedPath
    }
    // The header exports the selected chat as Markdown; project memory stays JSON.
    KiraFileDialog {
        id: exportDialog; objectName: "projectExportDialog"; title: window.memoryExport ? qsTr("Esporta memoria") : qsTr("Esporta chat")
        mode: "save"; purpose: "export"
        suggestedName: window.exportName(window.memoryExport ? qsTr("memoria") : qsTr("chat"))
        nameFilters: window.memoryExport ? [qsTr("JSON (*.json)"), qsTr("Testo (*.txt)"), qsTr("Tutti i file (*)")] : [qsTr("Markdown (*.md)")]
        defaultSuffix: window.memoryExport ? "json" : "md"
        onAccepted: { if (window.memoryExport) workspace.exportMemory(selectedFile.toString()); else workspace.exportTranscript(selectedFile.toString()) }
    }
    KiraSoulsDialog { id: soulDialog; inspectorKey: "anima" }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: newProject; objectName: "newProjectDialog"; title: qsTr("Un nuovo spazio di lavoro"); modal: true
        anchors.centerIn: parent; width: Math.min(590, window.width - 60)
        standardButtons: Dialog.NoButton
        onOpened: permissionInput.currentIndex = Math.max(0, ["read_only", "project_write", "trusted_host", "full_access"].indexOf(workspace.uiPreferences.default_permission))
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.border }
        ColumnLayout {
            width: parent.width; spacing: 14
            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: Text.PlainText; text: qsTr("Il progetto usa la cartella che scegli. I permessi valgono per le operazioni successive."); color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            TextField { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; id: nameInput; objectName: "projectNameInput"; placeholderText: qsTr("Nome del progetto"); Layout.fillWidth: true; selectByMouse: true }
            RowLayout {
                TextField { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; id: rootInput; objectName: "projectRootInput"; placeholderText: qsTr("Cartella del progetto"); Layout.fillWidth: true; selectByMouse: true }
                KButton { text: qsTr("Sfoglia…"); onClicked: folderDialog.open() }
            }
            TextArea { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: TextEdit.PlainText; id: instructionsInput; placeholderText: qsTr("Istruzioni del progetto (opzionali)"); Layout.fillWidth: true; Layout.preferredHeight: 86; wrapMode: TextEdit.Wrap; selectByMouse: true }
            KComboBox {
                palette.dark: window.muted
                id: permissionInput; objectName: "newProjectPermission"; Layout.fillWidth: true
                model: [qsTr("Sola lettura"), qsTr("Scrittura nel progetto"), qsTr("Host fidato · comandi come il tuo utente"), qsTr("Accesso completo")]
            }
            Text { objectName: "newProjectPermissionDescription"; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: permissionInput.currentIndex === 3 ? qsTr("Consenti lettura e scrittura anche fuori dal progetto e comandi come il tuo utente. Restano i limiti del sistema operativo, senza privilegi amministrativi automatici.") : permissionInput.currentIndex === 2 ? qsTr("Autorizzi i comandi sul computer con i tuoi permessi. Gli strumenti file restano nel progetto; i comandi non sono in una sandbox.") : permissionInput.currentIndex === 1 ? qsTr("Consenti lettura e scrittura dei file del progetto. Codex usa la propria sandbox workspace; i comandi Kira richiedono Host fidato o Accesso completo.") : qsTr("Consenti la lettura dei file. Modifiche e comandi Kira vengono rifiutati dal servizio."); color: permissionInput.currentIndex >= 2 ? appearance.colors.warning : muted; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2) }
            RowLayout {
                Layout.topMargin: 8; Item { Layout.fillWidth: true }
                KButton { text: qsTr("Annulla"); subtle: true; onClicked: newProject.close() }
                KButton { objectName: "createProjectButton"; text: qsTr("Crea progetto"); primary: true; enabled: workspace.connected && nameInput.text.trim().length > 0 && rootInput.text.length > 0; onClicked: workspace.createProject(nameInput.text, rootInput.text, instructionsInput.text, ["read_only", "project_write", "trusted_host", "full_access"][permissionInput.currentIndex]) }
            }
        }
    }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: memoryDialog; objectName: "projectPermissionDialog"; title: qsTr("Memoria e istruzioni del progetto"); modal: true
        anchors.centerIn: parent; width: Math.min(780, window.width - 60); height: Math.min(720, window.height - 70)
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.border }
        property string editingProject: ""
        readonly property bool sameProject: editingProject !== "" && editingProject === workspace.project.id
        onAboutToShow: editingProject = workspace.project.id || ""
        Connections {
            target: workspace
            function onChanged() {
                if (memoryDialog.visible && !memoryDialog.sameProject) memoryDialog.close()
            }
        }
        onOpened: { memoryInput.text = workspace.memoryText; editInstructions.text = workspace.project.instructions || ""; editPermission.currentIndex = ["read_only", "project_write", "trusted_host", "full_access"].indexOf(workspace.project.permission) }
        ColumnLayout {
            anchors.fill: parent; spacing: 12
            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Separa obiettivo, decisioni verificate, ipotesi, domande e prossimo passo. Collega le conclusioni a eventi, artefatti o hash; il testo qui è modificabile."); color: muted; Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 80; clip: true; TextArea { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: TextEdit.PlainText; id: editInstructions; placeholderText: qsTr("Istruzioni"); wrapMode: TextEdit.Wrap; selectByMouse: true } }
            KComboBox { palette.dark: window.muted; id: editPermission; objectName: "projectPermissionChoice"; Layout.fillWidth: true; model: [qsTr("Sola lettura"), qsTr("Scrittura nel progetto"), qsTr("Host fidato · nessuna sandbox per i comandi Kira"), qsTr("Accesso completo")]; enabled: !workspace.busy && !assistant.active && !teams.busy; Accessible.name: qsTr("Permessi del progetto") }
            Text { objectName: "projectPermissionDescription"; font: appearance.uiFont; textFormat: Text.PlainText; text: editPermission.currentIndex === 3 ? qsTr("Consenti lettura e scrittura anche fuori dal progetto e comandi come il tuo utente. Restano i limiti del sistema operativo, senza privilegi amministrativi automatici.") : editPermission.currentIndex === 2 ? qsTr("Autorizzi i comandi sul computer con i tuoi permessi. Gli strumenti file restano nel progetto; i comandi non sono in una sandbox.") : editPermission.currentIndex === 1 ? qsTr("Consenti lettura e scrittura dei file del progetto. Codex usa la propria sandbox workspace; i comandi Kira richiedono Host fidato o Accesso completo.") : qsTr("Consenti la lettura dei file. Modifiche e comandi Kira vengono rifiutati dal servizio."); color: editPermission.currentIndex >= 2 ? appearance.colors.warning : muted; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            ScrollView { Layout.fillWidth: true; Layout.fillHeight: true; clip: true; TextArea { color: appearance.colors.codeText; id: memoryInput; objectName: "memoryInput"; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; selectByMouse: true; font.family: appearance.codeFont.family; font.styleName: appearance.codeFont.styleName; font.weight: appearance.codeFont.weight; font.italic: appearance.codeFont.italic; font.pixelSize: appearance.codeFont.pixelSize } }
            RowLayout {
                KButton { text: qsTr("Esporta JSON"); onClicked: { window.memoryExport = true; exportDialog.open() } }
                KButton { text: qsTr("Contesto inviato"); onClicked: contextDialog.open() }
                KButton {
                    objectName: "projectPermissionDelete"
                    text: qsTr("Elimina progetto…")
                    iconName: "trash"; subtle: true; destructive: true
                    enabled: workspace.connected && !workspace.busy && !assistant.active && !teams.busy && !!(workspace.project && workspace.project.id)
                    onClicked: {
                        const proj = workspace.project
                        memoryDialog.close()
                        window.promptDeleteProject(proj)
                    }
                }
                Item { Layout.fillWidth: true }
                KButton { text: qsTr("Chiudi"); subtle: true; onClicked: memoryDialog.close() }
                KButton { objectName: "projectPermissionSave"; text: qsTr("Salva"); primary: true; enabled: workspace.connected && memoryDialog.sameProject && !workspace.memorySaving; onClicked: workspace.updateProject(editInstructions.text, ["read_only", "project_write", "trusted_host", "full_access"][editPermission.currentIndex], memoryInput.text) }
            }
        }
    }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: deleteProjectDialog; objectName: "deleteProjectDialog"; title: qsTr("Elimina progetto da Kira"); modal: true
        anchors.centerIn: parent; width: Math.min(540, window.width - 60)
        standardButtons: Dialog.NoButton
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.border }
        ColumnLayout {
            width: parent.width; spacing: 12
            Text {
                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: Font.DemiBold; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
                textFormat: Text.PlainText
                text: qsTr("Rimuovere «%1» da Kira?").arg(window.deleteProjectName)
                color: appearance.colors.text; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Text {
                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
                textFormat: Text.PlainText
                text: qsTr("Verranno rimosse le chat, la memoria e le impostazioni del progetto salvate in Kira. La cartella e tutti i tuoi file su disco non verranno toccati.")
                color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Rectangle {
                visible: window.deleteProjectRoot.length > 0
                Layout.fillWidth: true; radius: 8
                color: appearance.colors.surface; border.color: appearance.colors.border; border.width: 1
                implicitHeight: deleteRootLabel.implicitHeight + 16
                Text {
                    id: deleteRootLabel
                    anchors.fill: parent; anchors.margins: 8
                    font.family: appearance.codeFont.family; font.pixelSize: Math.max(9, appearance.codeFont.pixelSize - 1)
                    textFormat: Text.PlainText; text: window.deleteProjectRoot
                    color: appearance.colors.muted; wrapMode: Text.WrapAnywhere
                }
            }
            RowLayout {
                Layout.topMargin: 6; Item { Layout.fillWidth: true }
                KButton { objectName: "cancelDeleteProjectButton"; text: qsTr("Annulla"); subtle: true; onClicked: deleteProjectDialog.close() }
                KButton {
                    objectName: "confirmDeleteProjectButton"
                    text: qsTr("Elimina progetto")
                    iconName: "trash"; destructive: true
                    enabled: workspace.connected && window.deleteProjectId.length > 0
                    onClicked: {
                        const pid = window.deleteProjectId
                        deleteProjectDialog.close()
                        workspace.deleteProject(pid)
                    }
                }
            }
        }
    }
    KiraPanel {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: contextDialog; title: qsTr("Contesto fornito da Kira")
        standardButtons: Dialog.Close
        ColumnLayout {
            anchors.fill: parent
            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: qsTr("Questo è il contributo effettivamente inviato da Kira nell'ultima esecuzione. Il prompt interno del provider può contenere altro contesto non osservabile."); color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
            Text { objectName: "contextEstimateLine"; visible: workspace.contextEstimateText.length > 0; font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; textFormat: Text.PlainText; text: workspace.contextEstimateText; color: muted; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
            ScrollView { Layout.fillWidth: true; Layout.fillHeight: true; clip: true; ReadText { text: workspace.contextText; width: parent.width } }
            KButton { text: qsTr("Copia contesto"); onClicked: workspace.copy(workspace.contextText) }
        }
    }
    KiraPanel {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: eventDialog; objectName: "eventDialog"; title: window.eventDetailsTitle
        standardButtons: Dialog.Close
        property bool rawExpanded: false
        readonly property var parsed: {
            void localization.revision
            return workspace.presentEventDetails(window.eventDetails, window.eventDetailsIsRun)
        }
        onOpened: rawExpanded = false
        ScrollView {
            id: eventDetailsScroll
            anchors.fill: parent
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ColumnLayout {
                width: eventDetailsScroll.availableWidth
                spacing: 12

                // Status & Duration card
                Rectangle {
                    objectName: "eventDetailsStatusCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed)
                    Layout.fillWidth: true
                    implicitHeight: statusCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: statusCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 8
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Rectangle {
                                radius: 6
                                implicitHeight: statusBadgeLabel.implicitHeight + 8
                                implicitWidth: statusBadgeLabel.implicitWidth + 16
                                color: {
                                    const tone = String((eventDialog.parsed && eventDialog.parsed.statusTone) || "muted")
                                    if (tone === "success") return appearance.colors.successBackground
                                    if (tone === "warning") return appearance.colors.warningBackground
                                    if (tone === "danger") return appearance.colors.dangerBackground
                                    if (tone === "accent") return appearance.colors.accentSoft
                                    return appearance.colors.surfaceRaised
                                }
                                border.color: {
                                    const tone = String((eventDialog.parsed && eventDialog.parsed.statusTone) || "muted")
                                    if (tone === "success") return appearance.colors.success
                                    if (tone === "warning") return appearance.colors.warning
                                    if (tone === "danger") return appearance.colors.danger
                                    if (tone === "accent") return appearance.colors.accent
                                    return appearance.colors.border
                                }
                                Text {
                                    id: statusBadgeLabel
                                    objectName: "eventDetailsStatusBadge"
                                    anchors.centerIn: parent
                                    textFormat: Text.PlainText
                                    text: String((eventDialog.parsed && eventDialog.parsed.statusLabel) || "")
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                    font.weight: Font.DemiBold
                                    color: {
                                        const tone = String((eventDialog.parsed && eventDialog.parsed.statusTone) || "muted")
                                        if (tone === "success") return appearance.colors.success
                                        if (tone === "warning") return appearance.colors.warning
                                        if (tone === "danger") return appearance.colors.danger
                                        if (tone === "accent") return appearance.colors.accent
                                        return appearance.colors.textSecondary
                                    }
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                visible: Boolean(eventDialog.parsed && eventDialog.parsed.duration)
                                radius: 6
                                implicitHeight: durationBadgeLabel.implicitHeight + 8
                                implicitWidth: durationBadgeLabel.implicitWidth + 14
                                color: appearance.colors.surfaceRaised
                                border.color: appearance.colors.border
                                Text {
                                    id: durationBadgeLabel
                                    objectName: "eventDetailsDurationBadge"
                                    anchors.centerIn: parent
                                    textFormat: Text.PlainText
                                    text: "⏱ " + String((eventDialog.parsed && eventDialog.parsed.duration) || "")
                                    font.family: appearance.codeFont.family
                                    font.pixelSize: Math.max(8, appearance.codeFont.pixelSize - 1)
                                    color: appearance.colors.textSecondary
                                }
                            }
                        }
                        Text {
                            visible: Boolean(eventDialog.parsed && eventDialog.parsed.statusDescription)
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            text: String((eventDialog.parsed && eventDialog.parsed.statusDescription) || "")
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                            color: appearance.colors.textSecondary
                        }
                    }
                }

                // Error card (if present)
                Rectangle {
                    objectName: "eventDetailsErrorCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && eventDialog.parsed.errorText)
                    Layout.fillWidth: true
                    implicitHeight: errorCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.dangerBackground
                    border.color: appearance.colors.danger
                    ColumnLayout {
                        id: errorCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 6
                        Text {
                            textFormat: Text.PlainText
                            text: qsTr("Errore riscontrato")
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                            font.weight: Font.DemiBold
                            color: appearance.colors.danger
                            Layout.fillWidth: true
                        }
                        ReadText {
                            objectName: "eventDetailsErrorSummary"
                            text: String((eventDialog.parsed && eventDialog.parsed.errorText) || "")
                            Layout.fillWidth: true
                            color: appearance.colors.text
                            font.family: appearance.codeFont.family
                            font.pixelSize: Math.max(8, appearance.codeFont.pixelSize - 1)
                        }
                    }
                }

                // Request / Output card
                Rectangle {
                    objectName: "eventDetailsRequestCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && eventDialog.parsed.requestText)
                    Layout.fillWidth: true
                    implicitHeight: reqCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: reqCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                textFormat: Text.PlainText
                                text: (eventDialog.parsed && eventDialog.parsed.isRun) ? qsTr("Richiesta inviata") : qsTr("Contenuto registrato")
                                font.family: appearance.uiFont.family
                                font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                font.weight: Font.DemiBold
                                color: appearance.colors.muted
                                Layout.fillWidth: true
                            }
                            KButton {
                                text: qsTr("Copia")
                                subtle: true
                                implicitHeight: 26
                                onClicked: workspace.copy(String((eventDialog.parsed && eventDialog.parsed.requestText) || ""))
                            }
                        }
                        ReadText {
                            objectName: "eventDetailsRequestSummary"
                            text: String((eventDialog.parsed && eventDialog.parsed.requestText) || "")
                            Layout.fillWidth: true
                            color: appearance.colors.text
                        }
                    }
                }

                // Timings card
                Rectangle {
                    objectName: "eventDetailsTimeCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && (eventDialog.parsed.timeRows || []).length > 0)
                    Layout.fillWidth: true
                    implicitHeight: timeCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: timeCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 8
                        Text {
                            textFormat: Text.PlainText
                            text: qsTr("Tempi di esecuzione")
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                            font.weight: Font.DemiBold
                            color: appearance.colors.muted
                            Layout.fillWidth: true
                        }
                        Repeater {
                            model: (eventDialog.parsed && eventDialog.parsed.timeRows) ? eventDialog.parsed.timeRows : []
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 10
                                Text {
                                    textFormat: Text.PlainText
                                    text: String(modelData.label || "")
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                    color: appearance.colors.muted
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }
                                ReadText {
                                    text: String(modelData.value || "")
                                    font.family: appearance.codeFont.family
                                    font.pixelSize: Math.max(8, appearance.codeFont.pixelSize - 1)
                                    color: appearance.colors.text
                                }
                            }
                        }
                    }
                }

                // Outcome & Diagnostics card
                Rectangle {
                    objectName: "eventDetailsOutcomeCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && (eventDialog.parsed.outcomeRows || []).length > 0)
                    Layout.fillWidth: true
                    implicitHeight: outcomeCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: outcomeCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 8
                        Text {
                            textFormat: Text.PlainText
                            text: (eventDialog.parsed && eventDialog.parsed.isRun) ? qsTr("Esito e diagnostica") : qsTr("Parametri dello strumento")
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                            font.weight: Font.DemiBold
                            color: appearance.colors.muted
                            Layout.fillWidth: true
                        }
                        Repeater {
                            model: (eventDialog.parsed && eventDialog.parsed.outcomeRows) ? eventDialog.parsed.outcomeRows : []
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 10
                                Text {
                                    textFormat: Text.PlainText
                                    text: String(modelData.label || "")
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                    color: appearance.colors.muted
                                    Layout.preferredWidth: Math.min(180, outcomeCol.width * 0.44)
                                    Layout.alignment: Qt.AlignTop
                                    wrapMode: Text.WordWrap
                                }
                                ReadText {
                                    text: String(modelData.value || "")
                                    Layout.fillWidth: true
                                    Layout.alignment: Qt.AlignTop
                                    color: appearance.colors.text
                                    font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                                }
                            }
                        }
                    }
                }

                // Notes card (if any trailing notes exist)
                Rectangle {
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && eventDialog.parsed.notesText)
                    Layout.fillWidth: true
                    implicitHeight: notesCol.implicitHeight + 20
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: notesCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 10
                        ReadText {
                            text: String((eventDialog.parsed && eventDialog.parsed.notesText) || "")
                            Layout.fillWidth: true
                            color: appearance.colors.textSecondary
                            font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
                        }
                    }
                }

                // Technical References card
                Rectangle {
                    objectName: "eventDetailsRefCard"
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed && (eventDialog.parsed.referenceRows || []).length > 0)
                    Layout.fillWidth: true
                    implicitHeight: refCol.implicitHeight + 24
                    radius: 10
                    color: appearance.colors.surfaceAlt
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: refCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 8
                        Text {
                            textFormat: Text.PlainText
                            text: qsTr("Riferimenti tecnici")
                            font.family: appearance.uiFont.family
                            font.pixelSize: Math.max(9, appearance.uiFont.pixelSize - 1)
                            font.weight: Font.DemiBold
                            color: appearance.colors.muted
                            Layout.fillWidth: true
                        }
                        Repeater {
                            model: (eventDialog.parsed && eventDialog.parsed.referenceRows) ? eventDialog.parsed.referenceRows : []
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 10
                                Text {
                                    textFormat: Text.PlainText
                                    text: String(modelData.label || "")
                                    font.family: appearance.uiFont.family
                                    font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2)
                                    color: appearance.colors.muted
                                    Layout.preferredWidth: Math.min(130, refCol.width * 0.36)
                                    Layout.alignment: Qt.AlignTop
                                    wrapMode: Text.WordWrap
                                }
                                ReadText {
                                    text: String(modelData.value || "")
                                    Layout.fillWidth: true
                                    Layout.alignment: Qt.AlignTop
                                    font.family: appearance.codeFont.family
                                    font.pixelSize: Math.max(8, appearance.codeFont.pixelSize - 1)
                                    color: appearance.colors.textSecondary
                                }
                            }
                        }
                    }
                }

                // Raw JSON toggle & copy actions
                RowLayout {
                    visible: Boolean(eventDialog.parsed && eventDialog.parsed.parsed)
                    Layout.fillWidth: true
                    spacing: 8
                    KButton {
                        objectName: "eventDetailsToggleRaw"
                        subtle: true
                        text: eventDialog.rawExpanded ? qsTr("Nascondi dati grezzi (JSON)") : qsTr("Mostra dati grezzi (JSON)")
                        onClicked: eventDialog.rawExpanded = !eventDialog.rawExpanded
                    }
                    Item { Layout.fillWidth: true }
                    KButton {
                        objectName: "eventDetailsCopyRaw"
                        subtle: true
                        text: qsTr("Copia JSON")
                        onClicked: workspace.copy(window.eventDetails)
                    }
                }

                // Raw JSON container (always present in visual tree for literal inspection)
                Rectangle {
                    visible: !Boolean(eventDialog.parsed && eventDialog.parsed.parsed) || eventDialog.rawExpanded
                    Layout.fillWidth: true
                    implicitHeight: rawTextCol.implicitHeight + 20
                    radius: 10
                    color: appearance.colors.codeBackground
                    border.color: appearance.colors.border
                    ColumnLayout {
                        id: rawTextCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 10
                        ReadText {
                            id: rawEventDetailsText
                            objectName: "eventDetailsText"
                            color: appearance.colors.codeText
                            text: window.eventDetails
                            Layout.fillWidth: true
                            font.family: appearance.codeFont.family
                            font.styleName: appearance.codeFont.styleName
                            font.weight: appearance.codeFont.weight
                            font.italic: appearance.codeFont.italic
                            font.pixelSize: appearance.codeFont.pixelSize
                        }
                    }
                }
            }
        }
    }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: runErrorReportDialog
        objectName: "runErrorReportDialog"
        title: qsTr("Conferma invio segnalazione errore")
        modal: true
        anchors.centerIn: parent
        width: Math.min(720, window.width - 50)
        height: Math.min(580, window.height - 60)
        background: Rectangle { color: appearance.colors.surface; radius: 12; border.color: appearance.colors.border }
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            Text {
                font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic
                textFormat: Text.PlainText
                text: qsTr("Verifica l’esatto testo che stai per inviare. Il testo della tua richiesta, i file del progetto e le credenziali personali sono esclusi.")
                color: appearance.colors.muted
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1)
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 10
                color: appearance.colors.codeBackground
                border.color: appearance.colors.border
                ScrollView {
                    id: runErrorReportScroll
                    anchors.fill: parent
                    anchors.margins: 10
                    clip: true
                    contentWidth: availableWidth
                    ReadText {
                        id: runErrorReportPreviewText
                        objectName: "runErrorReportPreviewText"
                        color: appearance.colors.codeText
                        text: workspace.runErrorReportPreview
                        width: runErrorReportScroll.availableWidth
                        font.family: appearance.codeFont.family
                        font.styleName: appearance.codeFont.styleName
                        font.weight: appearance.codeFont.weight
                        font.italic: appearance.codeFont.italic
                        font.pixelSize: appearance.codeFont.pixelSize
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                KButton {
                    text: qsTr("Copia")
                    subtle: true
                    enabled: workspace.runErrorReportPreview.length > 0
                    onClicked: workspace.copy(workspace.runErrorReportPreview)
                }
                Item { Layout.fillWidth: true }
                KButton {
                    objectName: "cancelRunErrorReportButton"
                    text: qsTr("Annulla")
                    onClicked: runErrorReportDialog.close()
                }
                KButton {
                    objectName: "confirmRunErrorReportButton"
                    text: qsTr("Conferma e invia")
                    primary: true
                    enabled: !workspace.diagnosticsSending && !Boolean(workspace.runFailure.alreadyReported) && workspace.runErrorReportPreview.length > 0
                    onClicked: {
                        workspace.sendRunErrorReport()
                        runErrorReportDialog.close()
                    }
                }
            }
        }
    }
    KiraPanel {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: artifactsDialog; objectName: "artifactsDialog"; title: qsTr("Artefatti del progetto"); inspectorKey: "file"
        standardButtons: Dialog.Close
        ColumnLayout {
            anchors.fill: parent
            spacing: 10
            KButton {
                objectName: "artifactsOpenKiraExplorerButton"
                Layout.fillWidth: true
                text: qsTr("Esplora tutti i file nell'editor di Kira")
                primary: true
                onClicked: {
                    artifactsDialog.close()
                    workspace.canvas.openProjectExplorer()
                }
            }
            ListView {
                id: artifactList; Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8; model: workspace.artifacts
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    required property var modelData
                    width: artifactList.width
                    spacing: 6
                    KButton {
                        Layout.fillWidth: true
                        text: "↗  " + (modelData.rel_path || String(modelData.path).split("/").pop())
                        onClicked: workspace.openArtifact(modelData.path)
                        toolTipText: modelData.path
                    }
                    KButton {
                        objectName: "openArtifactInKira_" + String(modelData.path).split("/").pop()
                        text: qsTr("Editor Kira")
                        subtle: true
                        onClicked: {
                            artifactsDialog.close()
                            workspace.openInKiraEditor(modelData.path)
                        }
                        toolTipText: qsTr("Apri nell'editor integrato di Kira")
                    }
                }
                Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; textFormat: Text.PlainText; text: qsTr("Nessun artefatto registrato."); width: artifactList.width; wrapMode: Text.Wrap; visible: artifactList.count === 0; color: muted }
            }
        }
    }
    UsageDialog { id: metricsDialog; inspectorKey: "uso"; onContextRequested: chatContextDialog.open() }
    ContextDialog { id: chatContextDialog; inspectorKey: "contesto" }
    ResearchDialog { id: researchDialog; inspectorKey: "ricerca" }
    WebDialog { id: webDialog }
    ChatGPTWelcomeDialog { parent: Overlay.overlay }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: renameChatDialog; objectName: "renameChatDialog"
        property string chatId: ""
        title: qsTr("Rinomina chat"); modal: true; anchors.centerIn: parent
        width: Math.min(480, window.width - 40)
        background: Rectangle { color: appearance.colors.surface; radius: 12; border.color: appearance.colors.border }
        function save() {
            if (chatNameInput.text.trim().length === 0) return
            workspace.renameSession(chatId, chatNameInput.text)
            close()
        }
        onOpened: { chatNameInput.forceActiveFocus(); chatNameInput.selectAll() }
        contentItem: ColumnLayout {
            TextField { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; id: chatNameInput; objectName: "chatNameInput"; Layout.fillWidth: true; maximumLength: 120; selectByMouse: true; placeholderText: qsTr("Nome della chat"); Accessible.name: qsTr("Nome della chat"); onAccepted: renameChatDialog.save() }
            RowLayout {
                Item { Layout.fillWidth: true }
                KButton { text: qsTr("Annulla"); onClicked: renameChatDialog.close() }
                KButton { objectName: "saveChatName"; text: qsTr("Salva"); primary: true; enabled: chatNameInput.text.trim().length > 0; onClicked: renameChatDialog.save() }
            }
        }
    }
    KiraPanel {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: sharedMemoryDialog; objectName: "sharedMemoryDialog"; inspectorKey: "memoria"
        title: qsTr("Memoria del progetto")
        onOpened: workspace.refreshSharedContext()
        contentItem: ColumnLayout {
            spacing: 12
            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; text: qsTr("Le chat hanno cronologie separate. Kira condivide le note di questo progetto e brevi estratti recenti delle sue altre chat."); textFormat: Text.PlainText; wrapMode: Text.Wrap; color: appearance.colors.text; Layout.fillWidth: true }
            Switch { HoverHandler { cursorShape: appearance.pointerCursors && parent.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }  font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize; objectName: "shareChatsSwitch"; id: shareChatControl; enabled: workspace.connected && !workspace.memorySaving; Layout.fillWidth: true; text: qsTr("Usa estratti delle altre chat di questo progetto"); contentItem: Text { text: shareChatControl.text; font: appearance.uiFont; color: appearance.colors.text; textFormat: Text.PlainText; wrapMode: Text.Wrap; leftPadding: shareChatControl.indicator.width + 10; verticalAlignment: Text.AlignVCenter } checked: workspace.sharedSessionMemoryEnabled; onToggled: workspace.setSharedSessionMemory(checked) }
            Text { font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; text: qsTr("Massimo 5 chat e 6.000 caratteri di estratti. Le risposte precedenti non sono fatti verificati. Disattivare la condivisione evita nuovi invii, ma non rimuove ciò che il provider ha già ricevuto."); textFormat: Text.PlainText; wrapMode: Text.Wrap; color: muted; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 2); Layout.fillWidth: true }
            ScrollView {
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                ReadText { objectName: "sharedMemoryText"; width: parent.width; text: workspace.sharedContextLoading ? qsTr("Caricamento…") : workspace.sharedContextText; font.pixelSize: Math.max(8, appearance.uiFont.pixelSize - 1) }
            }
            RowLayout {
                KButton { text: qsTr("Modifica note del progetto"); enabled: !workspace.memorySaving; onClicked: { sharedMemoryDialog.close(); memoryDialog.open() } }
                Item { Layout.fillWidth: true }
                KButton { text: qsTr("Chiudi"); onClicked: sharedMemoryDialog.close() }
            }
        }
    }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        // Codex approvals and Kira's own browser consents share this dialog.
        id: approvalDialog; objectName: "approvalDialog"; title: qsTr("Decisione richiesta"); modal: true
        anchors.centerIn: parent; width: Math.min(690, window.width - 60); height: Math.min(530, window.height - 80)
        visible: Boolean(workspace.approval.approval_id) && workspace.approval.kind !== "browser_manual_login"
        closePolicy: Popup.NoAutoClose
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.warning }
        ColumnLayout {
            anchors.fill: parent; spacing: 14
            ScrollView { Layout.fillWidth: true; Layout.fillHeight: true; clip: true; ReadText { color: appearance.colors.codeText; font.pixelSize: appearance.codeFont.pixelSize; text: workspace.approval.description || ""; width: parent.width; font.family: appearance.codeFont.family; font.styleName: appearance.codeFont.styleName; font.weight: appearance.codeFont.weight; font.italic: appearance.codeFont.italic } }
            ReadText {
                objectName: "approvalAlwaysHint"
                visible: workspace.approvalCanAlways
                text: qsTr("Potrai revocare il consenso nelle impostazioni web della chat.")
                Layout.fillWidth: true; color: appearance.colors.muted
            }
            Flow {
                objectName: "approvalActions"
                Layout.fillWidth: true; spacing: 8; layoutDirection: Qt.RightToLeft
                KButton { objectName: "approvalAllowOnce"; text: qsTr("Consenti una volta"); primary: true; enabled: !workspace.approvalBusy && !workspace.web.busy; onClicked: workspace.approve("accept") }
                KButton { objectName: "approvalAllowAlways"; text: qsTr("Consenti sempre in questa chat"); visible: workspace.approvalCanAlways; enabled: !workspace.approvalBusy && !workspace.web.busy; onClicked: workspace.approve("accept_always") }
                KButton { objectName: "approvalDecline"; text: qsTr("Rifiuta"); enabled: !workspace.approvalBusy && !workspace.web.busy; onClicked: workspace.approve("decline") }
            }
        }
    }
    QuitConfirmation {}
    Connections {
        target: desktop
        function onCloseQuestionRequested() { closeQuestion.open() }
    }
    // The first time the window closes: Kira asks once, inside the window, and shows where its icon is.
    Dialog {
        id: closeQuestion; objectName: "closeQuestion"
        font: appearance.uiFont
        modal: true
        anchors.centerIn: parent; width: Math.min(520, window.width - 48)
        leftPadding: 22; rightPadding: 22; topPadding: 10; bottomPadding: 20
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.border }
        header: Text {
            text: qsTr("Kira resta vicino all'orologio?")
            font.family: appearance.uiFont.family; font.pixelSize: appearance.uiFont.pixelSize + 4; font.weight: Font.DemiBold
            color: appearance.colors.text; padding: 22; bottomPadding: 4; wrapMode: Text.WordWrap
        }
        ColumnLayout {
            width: parent.width; spacing: 14
            Text {
                text: qsTr("Se chiudi la finestra, Kira può restare accesa qui: finisce le risposte, porta avanti la coda e ti avvisa quando ha finito.")
                font: appearance.uiFont; color: appearance.colors.text; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            // Where the icon is: a sketch of the corner with the clock, in its usual light grey.
            Rectangle {
                objectName: "closeQuestionCorner"
                Layout.fillWidth: true; implicitHeight: 44; radius: 6
                color: "#eeeeee"; border.color: "#d9d9d9"
                RowLayout {
                    anchors.fill: parent; anchors.rightMargin: 12; spacing: 14
                    Item { Layout.fillWidth: true }
                    Text { text: "^"; visible: desktop.platform === "windows"; color: "#1a1a1a"; font.pixelSize: 15; font.bold: true }
                    Rectangle {
                        implicitWidth: 32; implicitHeight: 32; radius: 4
                        color: "transparent"; border.color: appearance.colors.accent; border.width: 2
                        Image { anchors.centerIn: parent; width: 20; height: 20; sourceSize: Qt.size(20, 20); source: "image://kira-tray/idle"; smooth: true }
                    }
                    Text {
                        text: Qt.formatTime(new Date(), "HH:mm") + "\n" + Qt.formatDate(new Date(), "dd/MM/yyyy")
                        horizontalAlignment: Text.AlignRight; color: "#1a1a1a"; font.pixelSize: 11; lineHeight: 1.1
                    }
                }
            }
            Text {
                text: desktop.platform === "windows" ? qsTr("Per chiuderla del tutto: clic destro sull'icona → Esci da Kira. Se non la vedi, apri la freccia ^.") : qsTr("Per chiuderla del tutto: clic destro sull'icona → Esci da Kira.")
                font: appearance.uiFont; color: appearance.colors.text; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Flow {
                Layout.fillWidth: true; spacing: 8; layoutDirection: Qt.RightToLeft
                KButton { objectName: "closeQuestionStay"; text: qsTr("Resta vicino all'orologio"); primary: true; onClicked: { closeQuestion.close(); desktop.answerCloseQuestion("tray") } }
                KButton { objectName: "closeQuestionQuit"; text: qsTr("Esci da Kira"); onClicked: { closeQuestion.close(); desktop.answerCloseQuestion("quit") } }
            }
            Text {
                text: qsTr("Puoi cambiarlo quando vuoi in Impostazioni → Finestra e file.")
                font.family: appearance.uiFont.family; font.pixelSize: Math.max(11, appearance.uiFont.pixelSize - 2)
                color: appearance.colors.muted; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
        }
    }
    KiraFileDialog {
        id: audioSaveDialog; objectName: "audioSaveDialog"
        property var audio: ({})
        mode: "save"; purpose: "audio"; title: qsTr("Salva audio")
        nameFilters: String(audio.name || "").toLowerCase().endsWith(".mp3") ? [qsTr("Audio MP3 (*.mp3)")] : [qsTr("Audio WAV (*.wav)")]
        defaultSuffix: String(audio.name || "").toLowerCase().endsWith(".mp3") ? "mp3" : "wav"
        onAccepted: audioPlayer.saveAs(audio, selectedFile.toString())
    }
    Dialog {
        font.family: appearance.uiFont.family; font.styleName: appearance.uiFont.styleName; font.weight: appearance.uiFont.weight; font.italic: appearance.uiFont.italic; font.pixelSize: appearance.uiFont.pixelSize
        id: voiceCostDialog; objectName: "voiceCostConfirmation"; title: qsTr("Confermi l'audio?"); modal: true
        property string message: ""
        anchors.centerIn: parent; width: 470
        background: Rectangle { color: appearance.colors.surfaceAlt; radius: 12; border.color: appearance.colors.border }
        onRejected: voice.cancelSend()
        ColumnLayout {
            width: parent.width; spacing: 18
            Text { font: appearance.uiFont; textFormat: Text.PlainText; text: voiceCostDialog.message; color: appearance.colors.text; wrapMode: Text.Wrap; Layout.fillWidth: true }
            RowLayout { Item { Layout.fillWidth: true } KButton { objectName: "voiceCostCancel"; text: qsTr("Annulla"); onClicked: voiceCostDialog.reject() } KButton { objectName: "voiceCostSend"; text: qsTr("Invia"); primary: true; onClicked: { voiceCostDialog.close(); voice.confirmSend() } } }
        }
    }
    Connections {
        target: voice
        function onConfirmationRequested(message) { voiceCostDialog.message = message; voiceCostDialog.open() }
    }
    KiraAccountDialog {
        id: kiraAccountDialog
        onOpenKiraCloudModels: {
            window.page = 1
            modelsPage.show("kira_cloud")
        }
    }
    AmbientOverlay {}
}
