import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: settingsPage
    objectName: "settingsPage"
    signal diagnosticsRequested()
    signal soulsRequested()
    signal updateRequested()
    property int selectedSection: 0
    function showSection(index) {
        selectedSection = index
        pane.contentItem.contentY = 0
    }

    component Heading: Text {
        Layout.fillWidth: true
        Layout.topMargin: 16
        textFormat: Text.PlainText
        color: appearance.colors.text
        font: Qt.font({family: appearance.uiFont.family, pixelSize: appearance.uiFont.pixelSize + 6,
                       weight: Font.DemiBold, italic: appearance.uiFont.italic})
        wrapMode: Text.Wrap
    }
    component Note: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: appearance.colors.muted
        font: Qt.font({family: appearance.uiFont.family, pixelSize: Math.max(11, appearance.uiFont.pixelSize - 1),
                       weight: appearance.uiFont.weight, italic: appearance.uiFont.italic})
        wrapMode: Text.Wrap
        lineHeight: 1.25
    }
    component Rule: Rectangle {
        Layout.fillWidth: true
        Layout.topMargin: 10
        Layout.bottomMargin: 2
        implicitHeight: 1
        color: appearance.colors.border
    }
    component Toggle: Switch {
        id: toggle
        implicitWidth: 60
        implicitHeight: 40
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
            }
        }
        HoverHandler { cursorShape: appearance.pointerCursors ? Qt.PointingHandCursor : Qt.ArrowCursor }
    }
    component Label: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: appearance.colors.text
        font: appearance.uiFont
        wrapMode: Text.Wrap
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: workspace.density === "compact" ? 18 : 26
        spacing: 16
        RowLayout {
            Layout.fillWidth: true
            Heading { text: qsTr("Personalizza Kira"); Layout.topMargin: 0 }
            KButton { objectName: "diagnosticsButton"; text: qsTr("Diagnostica locale"); subtle: true; onClicked: settingsPage.diagnosticsRequested() }
        }
        Flow {
            objectName: "settingsCategories"
            Layout.fillWidth: true
            spacing: 6
            KButton { objectName: "settingsAppearanceCategory"; quietSelection: true; text: qsTr("Aspetto"); checked: settingsPage.selectedSection === 0; subtle: true; onClicked: settingsPage.showSection(0) }
            KButton { objectName: "settingsWorkCategory"; quietSelection: true; text: qsTr("Lavoro"); checked: settingsPage.selectedSection === 1; subtle: true; onClicked: settingsPage.showSection(1) }
            KButton { objectName: "settingsConnectionsCategory"; quietSelection: true; text: qsTr("Connessioni"); checked: settingsPage.selectedSection === 2; subtle: true; onClicked: settingsPage.showSection(2) }
            KButton { objectName: "settingsDataCategory"; quietSelection: true; text: qsTr("Dati locali"); checked: settingsPage.selectedSection === 3; subtle: true; onClicked: settingsPage.showSection(3) }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: appearance.colors.border }
        ScrollView {
            id: pane
            objectName: "settingsPane"
            readonly property color muted: appearance.colors.muted
            readonly property bool serviceEditable: workspace.connected && !workspace.busy && !teams.busy
            property alias selectedSection: settingsPage.selectedSection
            function showSection(index) { settingsPage.showSection(index) }
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ColumnLayout {
                width: Math.max(0, pane.availableWidth - 16)
                spacing: 0
                ColumnLayout {
                    objectName: "settingsAppearanceSection"
                    readonly property int settingsCategory: 0
                    visible: settingsPage.selectedSection === 0
                    Layout.fillWidth: true
                    spacing: 14
                    Label { objectName: "languageLabel"; text: qsTr("Lingua dell’interfaccia") }
                    KComboBox {
                        objectName: "languageChoice"
                        Layout.fillWidth: true
                        model: localization.languages
                        textRole: "name"
                        valueRole: "code"
                        currentIndex: localization.languages.findIndex(function(language) { return language.code === localization.language })
                        // A refused language leaves the previous one active: show that one again.
                        onActivated: {
                            localization.setLanguage(currentValue)
                            currentIndex = Qt.binding(function() { return localization.languages.findIndex(function(language) { return language.code === localization.language }) })
                        }
                        Accessible.name: qsTr("Lingua dell’interfaccia")
                    }
                    AppearancePane { Layout.fillWidth: true }
                    Item { implicitHeight: 20 }
                }
                ColumnLayout {
                    objectName: "settingsWorkSection"
                    readonly property int settingsCategory: 1
                    visible: settingsPage.selectedSection === 1
                    Layout.fillWidth: true
                    spacing: 14
                    Heading { text: qsTr("Anima di Kira") }
                    Note { text: qsTr("Crea le tue Kira: identità, modo di collaborare e ricordi con fonti. Scegli quale usare in ogni chat.") }
                    KButton {
                        objectName: "settingsSoulsButton"
                        text: qsTr("Le mie Kira")
                        enabled: workspace.connected
                        onClicked: settingsPage.soulsRequested()
                    }
                    Rule {}
                    Heading { text: qsTr("Conversazione") }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: pane.availableWidth < 560 ? 1 : 2
                        columnSpacing: 20
                        rowSpacing: 12
                        Label { text: qsTr("Densità dell’interfaccia") }
                        KComboBox {
                            palette.dark: pane.muted
                            objectName: "densityChoice"
                            Layout.preferredWidth: 230
                            Layout.fillWidth: pane.availableWidth < 560
                            model: [qsTr("Comoda"), qsTr("Compatta")]
                            currentIndex: workspace.density === "compact" ? 1 : 0
                            onActivated: workspace.setDensity(currentIndex === 1 ? "compact" : "comfortable")
                            Accessible.name: qsTr("Densità dell'interfaccia")
                        }
                        Label { text: qsTr("Barra laterale") }
                        KComboBox {
                            palette.dark: pane.muted
                            objectName: "sidebarModeChoice"
                            Layout.preferredWidth: 230
                            Layout.fillWidth: pane.availableWidth < 560
                            model: [qsTr("Intera"), qsTr("Solo icone"), qsTr("Nascosta")]
                            currentIndex: Math.max(0, ["full", "rail", "hidden"].indexOf(workspace.sidebarMode))
                            onActivated: workspace.setSidebarMode(["full", "rail", "hidden"][currentIndex])
                            Accessible.name: qsTr("Barra laterale")
                        }
                        Label { text: qsTr("Etichette accanto alle icone degli strumenti") }
                        Toggle {
                            objectName: "toolLabelsChoice"
                            checked: workspace.toolLabels
                            onToggled: workspace.setToolLabels(checked)
                            Accessible.name: qsTr("Etichette accanto alle icone degli strumenti")
                        }
                        Label { text: qsTr("Apri le opzioni del modello con la chat") }
                        Toggle {
                            objectName: "modelControlsChoice"
                            checked: workspace.modelControlsVisible
                            onToggled: workspace.setModelControlsVisible(checked)
                            Accessible.name: qsTr("Apri le opzioni del modello con la chat")
                        }
                        Label { text: qsTr("Mostra riepiloghi del ragionamento") }
                        Toggle {
                            objectName: "reasoningSummariesChoice"
                            checked: workspace.uiPreferences.show_reasoning_summaries
                            onToggled: workspace.setUiPreference("show_reasoning_summaries", checked)
                            Accessible.name: qsTr("Mostra riepiloghi del ragionamento")
                        }
                        Label { text: qsTr("Mostra il pannello di lavoro") }
                        Toggle {
                            objectName: "detailsChoice"
                            checked: workspace.uiPreferences.details_visible
                            onToggled: workspace.setUiPreference("details_visible", checked)
                            Accessible.name: qsTr("Mostra il pannello di lavoro")
                        }
                        Label { text: qsTr("Mostra il suggerimento «Il prossimo passo»") }
                        Toggle {
                            objectName: "resumeHintChoice"
                            checked: workspace.resumeHintVisible
                            onToggled: workspace.setUiPreference("resume_hint_visible", checked)
                            Accessible.name: qsTr("Mostra il suggerimento «Il prossimo passo»")
                        }
                    }
                    Rule {}
                    Heading { text: qsTr("Finestra e file") }
                    Label { text: qsTr("Quando chiudi la finestra") }
                    KComboBox {
                            palette.dark: pane.muted
                        objectName: "closeActionChoice"
                        Layout.fillWidth: true
                        enabled: desktop.trayAvailable
                        model: [qsTr("Kira resta vicino all'orologio"), qsTr("Kira si chiude del tutto")]
                        currentIndex: desktop.closeAction === "quit" ? 1 : 0
                        onActivated: {
                            workspace.setUiPreference("close_action", currentIndex === 1 ? "quit" : "tray")
                            // A choice made here is an answer: the first-time question is not asked.
                            workspace.setUiPreference("close_question_seen", true)
                        }
                        Accessible.name: qsTr("Quando chiudi la finestra")
                    }
                    Note {
                        objectName: "closeActionDescription"
                        text: !desktop.trayAvailable
                            ? qsTr("Su questo desktop non c'è l'area di notifica: chiudere la finestra chiude Kira del tutto, con la stessa domanda se sta ancora lavorando. Su KDE, o su GNOME con l'estensione delle icone di stato, Kira può restare vicino all'orologio.")
                            : desktop.closeAction === "quit"
                            ? qsTr("Chiudere la finestra chiude Kira del tutto, come «Esci da Kira»: se sta ancora lavorando, prima te lo chiede.")
                            : qsTr("La finestra si chiude e Kira continua: finisce le risposte e porta avanti la coda. Per chiuderla del tutto usa «Esci da Kira» dal menu dell'icona o da File (Ctrl+Q).")
                    }
                    Label { text: qsTr("Avvisami a finestra chiusa"); visible: desktop.trayAvailable }
                    Toggle {
                        objectName: "trayNotificationsChoice"
                        visible: desktop.trayAvailable
                        checked: workspace.uiPreferences.tray_notifications
                        onToggled: workspace.setUiPreference("tray_notifications", checked)
                        Accessible.name: qsTr("Avvisami a finestra chiusa")
                    }
                    Note {
                        visible: desktop.trayAvailable
                        text: desktop.platform === "windows"
                            ? qsTr("Quando una risposta è pronta o quando Kira aspetta una tua risposta o approvazione. Su Windows gli avvisi non compaiono se è attivo «Non disturbare».")
                            : qsTr("Quando una risposta è pronta o quando Kira aspetta una tua risposta o approvazione.")
                    }
                    Label { text: qsTr("Avvia Kira all'accensione, vicino all'orologio"); visible: desktop.trayAvailable }
                    Toggle {
                        objectName: "autostartChoice"
                        visible: desktop.trayAvailable
                        enabled: desktop.autostartAvailable
                        checked: desktop.autostartEnabled
                        onToggled: desktop.setAutostart(checked)
                        Accessible.name: qsTr("Avvia Kira all'accensione, vicino all'orologio")
                    }
                    Note {
                        objectName: "autostartDescription"
                        visible: desktop.trayAvailable
                        text: desktop.autostartAvailable
                            ? qsTr("Quando accendi il computer Kira parte con la finestra chiusa: vedi solo l'icona vicino all'orologio.")
                            : qsTr("Si può attivare solo con Kira installata dal programma di installazione o dal pacchetto .deb.")
                    }
                    Label { text: qsTr("Apri i file con") }
                    KComboBox {
                            palette.dark: pane.muted
                        objectName: "fileOpenerChoice"
                        Layout.fillWidth: true
                        model: [qsTr("Applicazione predefinita del sistema"), "Visual Studio Code", qsTr("Editor integrato di Kira")]
                        currentIndex: Math.max(0, ["system", "vscode", "kira"].indexOf(workspace.uiPreferences.file_opener))
                        onActivated: workspace.setUiPreference("file_opener", ["system", "vscode", "kira"][currentIndex])
                        Accessible.name: qsTr("Applicazione per aprire i file")
                    }
                    Note { text: qsTr("Si applica ai file locali aperti dai collegamenti e dagli artefatti. L'editor integrato di Kira apre codice e documenti direttamente accanto alla chat.") }
                    Rule {}
                    Heading { text: qsTr("Permessi dei nuovi progetti") }
                    KComboBox {
                            palette.dark: pane.muted
                        objectName: "permissionDefaultChoice"
                        Layout.fillWidth: true
                        model: [qsTr("Sola lettura"), qsTr("Scrittura nel progetto"), qsTr("Host fidato · comandi come il tuo utente"), qsTr("Accesso completo")]
                        currentIndex: ["read_only", "project_write", "trusted_host", "full_access"].indexOf(workspace.uiPreferences.default_permission)
                        onActivated: workspace.setUiPreference("default_permission", ["read_only", "project_write", "trusted_host", "full_access"][currentIndex])
                        Accessible.name: qsTr("Permessi iniziali dei nuovi progetti")
                    }
                    Note {
                        objectName: "defaultPermissionDescription"
                        text: qsTr("Preselezione per la creazione dei nuovi progetti: puoi modificarla prima di crearli. I permessi dei progetti esistenti restano invariati.")
                    }
                    Note {
                        objectName: "defaultPermissionWarning"
                        text: workspace.uiPreferences.default_permission === "full_access"
                            ? qsTr("Consenti lettura e scrittura anche fuori dal progetto e comandi come il tuo utente. Restano i limiti del sistema operativo, senza privilegi amministrativi automatici.")
                            : workspace.uiPreferences.default_permission === "trusted_host"
                            ? qsTr("Host fidato autorizza i comandi sul computer con i tuoi permessi. Gli strumenti file restano nel progetto; la cartella di lavoro non è una sandbox.")
                            : workspace.uiPreferences.default_permission === "project_write"
                            ? qsTr("Consenti lettura e scrittura dei file del progetto. Codex usa la propria sandbox workspace; i comandi Kira richiedono Host fidato o Accesso completo.")
                            : qsTr("Consenti la lettura dei file. Modifiche e comandi Kira vengono rifiutati dal servizio.")
                        color: ["trusted_host", "full_access"].indexOf(workspace.uiPreferences.default_permission) >= 0 ? appearance.colors.warning : pane.muted
                    }
                    Item { implicitHeight: 20 }
                }
                ColumnLayout {
                    objectName: "settingsConnectionsSection"
                    readonly property int settingsCategory: 2
                    visible: settingsPage.selectedSection === 2
                    Layout.fillWidth: true
                    spacing: 14
                    Heading { text: qsTr("Connessioni e limiti degli strumenti") }
                    Note {
                        objectName: "settingsBusyNotice"
                        text: workspace.busy || teams.busy
                            ? qsTr("C’è lavoro in corso. Connessioni e limiti saranno modificabili al termine; le preferenze dell’interfaccia restano disponibili.")
                            : qsTr("Queste impostazioni vengono applicate solo premendo Salva impostazioni.")
                    }
                    ColumnLayout {
                        objectName: "backendSettingsFields"
                        Layout.fillWidth: true
                        enabled: pane.serviceEditable
                        spacing: 12
                        Label { text: qsTr("Endpoint Ollama") }
                        TextField {
                            id: endpointInput
                            objectName: "settingsEndpoint"
                            text: workspace.settings.ollama_url || "http://127.0.0.1:11434"
                            Layout.fillWidth: true
                            selectByMouse: true
                            Accessible.name: qsTr("Endpoint Ollama")
                        }
                        Note { text: qsTr("Un indirizzo remoto invia il contesto a quel server. La modifica è una tua scelta esplicita.") }
                        Label { text: qsTr("Eseguibile Codex") }
                        TextField {
                            id: binaryInput
                            objectName: "settingsCodexBinary"
                            text: workspace.settings.codex_binary || "codex"
                            Layout.fillWidth: true
                            selectByMouse: true
                            Accessible.name: qsTr("Eseguibile Codex")
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: pane.availableWidth < 600 ? 1 : 2
                            columnSpacing: 20
                            rowSpacing: 12
                            Label { text: qsTr("Timeout strumenti (secondi)") }
                            SpinBox {
                                id: timeoutInput
                                objectName: "settingsToolTimeout"
                                from: 1; to: 86400; value: workspace.settings.tool_timeout || 120; editable: true
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Timeout strumenti in secondi")
                            }
                            Label { text: qsTr("Limite turni strumenti (0 = illimitati)") }
                            SpinBox {
                                id: roundsInput
                                objectName: "settingsToolRounds"
                                from: 0; to: 10000; value: workspace.settings.max_tool_rounds || 0; editable: true
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Limite turni strumenti, zero significa illimitati")
                            }
                            Label { text: qsTr("Output massimo per esecuzione (byte, fino a 16 MiB)") }
                            SpinBox {
                                id: outputInput
                                objectName: "settingsOutputLimit"
                                from: 4096; to: 16777216; stepSize: 4096
                                value: workspace.settings.max_output_bytes || 1048576; editable: true
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Output massimo per esecuzione in byte")
                            }
                            Label { text: qsTr("Modello Ollama in memoria dopo l’uso (minuti, 0 = impostazione di Ollama)") }
                            SpinBox {
                                id: keepAliveInput
                                objectName: "settingsOllamaKeepAlive"
                                from: 0; to: 1440; editable: true
                                value: workspace.settings.ollama_keep_alive_minutes !== undefined
                                    ? workspace.settings.ollama_keep_alive_minutes : 10
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Minuti in cui Ollama tiene il modello in memoria, zero lascia l’impostazione di Ollama")
                            }
                            Label { text: qsTr("Compatta le chat dei modelli locali (Ollama ed endpoint compatibile OpenAI) prima di riempire il contesto") }
                            Toggle {
                                id: compactInput
                                objectName: "settingsOllamaCompact"
                                checked: workspace.settings.ollama_compact_percent !== 0
                                Accessible.name: qsTr("Compatta le chat dei modelli locali prima di riempire il contesto")
                            }
                            Label { text: qsTr("Soglia di compattazione dei modelli locali (% della finestra di contesto)") }
                            SpinBox {
                                id: compactPercentInput
                                objectName: "settingsOllamaCompactPercent"
                                from: 50; to: 95; stepSize: 5; editable: true
                                enabled: compactInput.checked
                                value: workspace.settings.ollama_compact_percent || 75
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Percentuale della finestra di contesto oltre la quale Kira compatta una chat con un modello locale")
                            }
                            Label { text: qsTr("Attesa massima senza dati da un modello locale (minuti, 0 = nessun limite)") }
                            SpinBox {
                                id: localSilenceInput
                                objectName: "settingsLocalSilence"
                                from: 0; to: 1440; editable: true
                                value: workspace.settings.local_silence_minutes !== undefined
                                    ? workspace.settings.local_silence_minutes : 30
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Minuti senza dati dopo i quali Kira chiude la richiesta a un modello locale, zero significa nessun limite")
                            }
                            Label { text: qsTr("Lunghezza massima di una risposta di un modello locale (token, ragionamento compreso)") }
                            SpinBox {
                                id: localAnswerTokensInput
                                objectName: "settingsLocalAnswerTokens"
                                from: 1024; to: 1048576; stepSize: 1024; editable: true
                                value: workspace.settings.local_max_output_tokens || 32768
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Token massimi di una risposta di un modello locale, ragionamento compreso")
                            }
                        }
                        Note { text: qsTr("Valgono per Ollama, Kira Local e l’endpoint compatibile OpenAI su questo computer o in rete locale. Un modello locale può lavorare a lungo senza mandare testo, per esempio mentre scrive un file intero: la riga di stato della chat lo mostra e il pulsante Ferma resta sempre disponibile.") }
                        KButton {
                            objectName: "settingsSaveButton"
                            text: qsTr("Salva impostazioni")
                            primary: true
                            onClicked: workspace.saveSettings(endpointInput.text, binaryInput.text, timeoutInput.value, roundsInput.value, outputInput.value, keepAliveInput.value, compactInput.checked ? compactPercentInput.value : 0, localSilenceInput.value, localAnswerTokensInput.value)
                        }
                    }
                    Rule {}
                    Heading { text: qsTr("Endpoint compatibile OpenAI") }
                    Note {
                        text: qsTr("Per i server di modelli locali come llama-server, LM Studio, Jan e vLLM. Kira legge i modelli da /v1/models e la finestra di contesto dal server, quando la dichiara; gli strumenti vanno nel campo tools e llama-server li accetta solo se avviato con --jinja.")
                    }
                    ColumnLayout {
                        objectName: "endpointSettingsFields"
                        Layout.fillWidth: true
                        enabled: pane.serviceEditable && !endpointAccount.busy
                        spacing: 12
                        GridLayout {
                            Layout.fillWidth: true
                            columns: pane.availableWidth < 600 ? 1 : 2
                            columnSpacing: 20
                            rowSpacing: 12
                            Label { text: qsTr("Usa l’endpoint compatibile OpenAI (spento finché non lo accendi)") }
                            Toggle {
                                objectName: "settingsEndpointEnabled"
                                checked: workspace.settings.openai_compatible_enabled === true
                                onToggled: { workspace.setProviderEnabled("openai_compatible", checked); checked = Qt.binding(function() { return workspace.settings.openai_compatible_enabled === true }) }
                                Accessible.name: qsTr("Attiva l’endpoint compatibile OpenAI")
                            }
                        }
                        Label { text: qsTr("Indirizzo base") }
                        TextField {
                            id: endpointBaseInput
                            objectName: "settingsEndpointBaseUrl"
                            text: endpointAccount.baseUrl
                            placeholderText: endpointAccount.defaultBaseUrl
                            Layout.fillWidth: true
                            selectByMouse: true
                            Accessible.name: qsTr("Indirizzo base dell’endpoint compatibile OpenAI")
                        }
                        Note { text: qsTr("http:// solo verso questo computer e le reti private; per gli altri server serve https://.") }
                        Label { text: qsTr("Chiave (facoltativa)") }
                        TextField {
                            id: endpointKeyInput
                            objectName: "settingsEndpointApiKey"
                            echoMode: TextInput.Password
                            placeholderText: endpointAccount.apiKeyConfigured
                                ? qsTr("Vuoto per mantenere la chiave sullo stesso server")
                                : qsTr("Solo se il server la richiede, per esempio llama-server --api-key")
                            Layout.fillWidth: true
                            selectByMouse: true
                            Accessible.name: qsTr("Chiave facoltativa dell’endpoint compatibile OpenAI")
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: pane.availableWidth < 600 ? 1 : 2
                            columnSpacing: 20
                            rowSpacing: 12
                            Label { text: qsTr("Finestra di contesto se il server non la dichiara (token, 0 = 4096 presunti)") }
                            SpinBox {
                                id: endpointWindowInput
                                objectName: "settingsEndpointContextWindow"
                                from: 0; to: 16777216; stepSize: 1024; editable: true
                                value: endpointAccount.contextWindow
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Finestra di contesto dell’endpoint in token, usata se il server non la dichiara")
                            }
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 10
                            KButton {
                                objectName: "settingsEndpointSave"
                                text: qsTr("Salva endpoint")
                                primary: true
                                onClicked: { endpointAccount.configure(endpointBaseInput.text, endpointKeyInput.text, endpointWindowInput.value); endpointKeyInput.text = "" }
                            }
                            KButton {
                                objectName: "settingsEndpointClearKey"
                                text: qsTr("Rimuovi chiave")
                                visible: endpointAccount.apiKeyConfigured
                                onClicked: endpointAccount.clearKey()
                            }
                        }
                        Note { objectName: "settingsEndpointStatus"; text: endpointAccount.statusText }
                    }
                    Rule {}
                    Heading { text: qsTr("Claude API") }
                    Note {
                        text: qsTr("I modelli Claude con l’API di Anthropic, pagati a consumo con i crediti della Console. Funzionano qui anche i crediti API inclusi nei piani Claude Max, Ultra e Team.")
                    }
                    ColumnLayout {
                        objectName: "claudeApiSettings"
                        Layout.fillWidth: true
                        onVisibleChanged: if (visible && workspace.settings.claude_api_enabled === true) claudeApiAccount.refresh()
                        enabled: pane.serviceEditable && !claudeApiAccount.busy
                        spacing: 12
                        GridLayout {
                            Layout.fillWidth: true
                            columns: pane.availableWidth < 600 ? 1 : 2
                            columnSpacing: 20
                            rowSpacing: 12
                            Label { text: qsTr("Usa Claude API (spento finché non lo accendi)") }
                            Toggle {
                                objectName: "settingsClaudeApiEnabled"
                                checked: workspace.settings.claude_api_enabled === true
                                onToggled: { workspace.setProviderEnabled("claude_api", checked); checked = Qt.binding(function() { return workspace.settings.claude_api_enabled === true }) }
                                Accessible.name: qsTr("Attiva Claude API")
                            }
                        }
                        Label { text: qsTr("Chiave API di Anthropic") }
                        TextField {
                            id: claudeApiKeyInput
                            objectName: "settingsClaudeApiKey"
                            echoMode: TextInput.Password
                            placeholderText: claudeApiAccount.apiKeyConfigured
                                ? qsTr("Salvata; scrivine una nuova per sostituirla")
                                : qsTr("sk-ant-…, oppure lascia vuoto e usa ant auth login")
                            Layout.fillWidth: true
                            selectByMouse: true
                            Accessible.name: qsTr("Chiave API di Anthropic")
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 10
                            KButton {
                                objectName: "settingsClaudeApiSave"
                                text: qsTr("Salva")
                                primary: true
                                enabled: claudeApiKeyInput.text.trim().length > 0
                                onClicked: { claudeApiAccount.saveKey(claudeApiKeyInput.text); claudeApiKeyInput.text = "" }
                            }
                            KButton {
                                objectName: "settingsClaudeApiRemove"
                                text: qsTr("Rimuovi")
                                visible: claudeApiAccount.apiKeyConfigured
                                onClicked: claudeApiAccount.removeKey()
                            }
                            KButton {
                                objectName: "settingsClaudeApiKeysLink"
                                text: qsTr("Crea una chiave nella Console")
                                subtle: true
                                onClicked: Qt.openUrlExternally(claudeApiAccount.keysUrl)
                                toolTipText: claudeApiAccount.keysUrl
                            }
                        }
                        Note { objectName: "settingsClaudeApiStatus"; text: claudeApiAccount.statusText }
                    }
                    Rule {}
                    Heading { text: qsTr("Kira Local (anteprima)") }
                    Note {
                        text: qsTr("Anteprima: Kira fa girare da sola i modelli che Ollama ha già scaricato, con llama-server (llama.cpp) sulla GPU, senza copiarli e anche con Ollama spento. Al primo messaggio scarica il motore llama.cpp da GitHub nel profilo di Kira: circa 770 MB con una GPU NVIDIA (CUDA), circa 40 MB con le altre GPU (Vulkan), circa 25 MB senza GPU. Tutto resta su questo computer: l’unico accesso a internet è quel download.")
                    }
                    ColumnLayout {
                        objectName: "kiraLocalSettings"
                        Layout.fillWidth: true
                        onVisibleChanged: if (visible && workspace.settings.kira_local_enabled === true) kiraLocal.refresh()
                        enabled: pane.serviceEditable && !kiraLocal.busy
                        spacing: 12
                        GridLayout {
                            Layout.fillWidth: true
                            columns: pane.availableWidth < 600 ? 1 : 2
                            columnSpacing: 20
                            rowSpacing: 12
                            Label { text: qsTr("Mostra Kira Local (anteprima) nel selettore dei modelli") }
                            Toggle {
                                objectName: "settingsKiraLocalEnabled"
                                checked: workspace.settings.kira_local_enabled === true
                                onToggled: { kiraLocal.setEnabled(checked); checked = Qt.binding(function() { return workspace.settings.kira_local_enabled === true }) }
                                Accessible.name: qsTr("Attiva Kira Local (anteprima)")
                            }
                            Label { text: qsTr("Spegni llama-server dopo (minuti senza richieste)") }
                            SpinBox {
                                id: kiraLocalIdleInput
                                objectName: "settingsKiraLocalIdle"
                                from: 1; to: 1440; editable: true
                                value: workspace.settings.kira_local_idle_minutes || 10
                                onValueModified: { kiraLocal.setIdleMinutes(value); value = Qt.binding(function() { return workspace.settings.kira_local_idle_minutes || 10 }) }
                                Layout.preferredWidth: 190
                                Accessible.name: qsTr("Minuti senza richieste dopo i quali Kira spegne llama-server")
                            }
                        }
                        Note { visible: kiraLocal.downloadText.length > 0; text: kiraLocal.downloadText }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 10
                            KButton {
                                objectName: "settingsKiraLocalRefresh"
                                text: qsTr("Stato")
                                onClicked: kiraLocal.refresh()
                            }
                            KButton {
                                objectName: "settingsKiraLocalStop"
                                text: qsTr("Spegni ora")
                                visible: kiraLocal.running
                                onClicked: kiraLocal.stopNow()
                            }
                            KButton {
                                objectName: "settingsKiraLocalReinstall"
                                text: qsTr("Reinstalla il motore")
                                visible: kiraLocal.engineInstalled
                                onClicked: kiraLocal.reinstall()
                            }
                        }
                        Note { objectName: "settingsKiraLocalStatus"; visible: text.length > 0; text: kiraLocal.statusText }
                        Note { objectName: "settingsKiraLocalPlan"; visible: text.length > 0; text: kiraLocal.planText }
                        Note {
                            text: qsTr("Kira Tune calcola come dividere il modello tra GPU e RAM con la memoria libera in quel momento e non lo avvia se la RAM non basta, perché il PC si bloccherebbe. «Ottimizza per questo PC» prova 3-4 configurazioni vicine con l’ultimo modello avviato, misura le velocità e ricorda la più veloce per questo PC. Parte solo se nessuna chat sta usando Kira Local; durante la prova le chat di Kira Local aspettano.")
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 10
                            KButton {
                                objectName: "settingsKiraLocalTune"
                                text: kiraLocal.tuneModel.length > 0 ? qsTr("Ottimizza per questo PC (circa 2 minuti): %1").arg(kiraLocal.tuneModel) : qsTr("Ottimizza per questo PC (circa 2 minuti)")
                                visible: !kiraLocal.tuning
                                enabled: kiraLocal.canTune
                                onClicked: kiraLocal.tune()
                            }
                            KButton {
                                objectName: "settingsKiraLocalTuneCancel"
                                text: qsTr("Annulla la prova")
                                visible: kiraLocal.tuning
                                onClicked: kiraLocal.cancelTune()
                            }
                        }
                        Note { objectName: "settingsKiraLocalTuneStatus"; visible: text.length > 0; text: kiraLocal.tuneText }
                        Note { text: qsTr("I modelli sono collegati ai file di Ollama con collegamenti fisici: non occupano altro spazio, ma i GB restano occupati finché esistono i collegamenti, anche se togli il modello da Ollama. Kira si chiude senza lasciare llama-server aperto.") }
                    }
                    Rule {}
                    Heading { text: qsTr("Server MCP esterni") }
                    McpServersPane {}
                    Item { implicitHeight: 20 }
                }
                ColumnLayout {
                    objectName: "settingsDataSection"
                    readonly property int settingsCategory: 3
                    visible: settingsPage.selectedSection === 3
                    Layout.fillWidth: true
                    spacing: 14
                    Heading { text: qsTr("Dati locali e risorse") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 10
                        KButton { objectName: "settingsBackupButton"; text: qsTr("Backup del database"); enabled: workspace.connected; onClicked: workspace.backup() }
                        KButton { objectName: "settingsResourcesButton"; text: qsTr("Aggiorna risorse"); enabled: workspace.connected; onClicked: workspace.refreshResources() }
                    }
                    ReadText { text: workspace.resourcesText; Layout.fillWidth: true; font: appearance.codeFont }
                    Rule {}
                    Heading { text: qsTr("Aggiornamenti") }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 20
                        rowSpacing: 10
                        Label {
                            visible: updates.kind === "package"
                            text: qsTr("Includi le versioni beta")
                        }
                        Toggle {
                            objectName: "updateBetaChoice"
                            visible: updates.kind === "package"
                            enabled: updates.state !== "updating" && updates.state !== "manual"
                            checked: updates.betaEnabled
                            onToggled: updates.setBetaEnabled(checked)
                            Accessible.name: qsTr("Includi le versioni beta")
                        }
                        Note {
                            objectName: "updateChannelNote"
                            visible: updates.kind === "package"
                            Layout.columnSpan: 2
                            text: updates.betaEnabled
                                  ? qsTr("Canale beta. Include anche le versioni stabili. Le beta richiedono conferma.")
                                  : qsTr("Canale stabile. Kira propone solo versioni stabili più recenti di quella installata.")
                        }
                        Label { text: qsTr("Cerca aggiornamenti all’avvio e ogni giorno") }
                        Toggle {
                            objectName: "checkUpdatesChoice"
                            checked: updates.enabled
                            onToggled: updates.setEnabled(checked)
                            Accessible.name: qsTr("Cerca aggiornamenti all’avvio e ogni giorno")
                        }
                        Label {
                            visible: updates.kind === "package"
                            text: qsTr("Scarica gli aggiornamenti in background")
                        }
                        Toggle {
                            objectName: "prefetchUpdatesChoice"
                            visible: updates.kind === "package"
                            enabled: updates.enabled
                            checked: updates.prefetchEnabled
                            onToggled: updates.setPrefetchEnabled(checked)
                            Accessible.name: qsTr("Download automatico degli aggiornamenti")
                        }
                        Label {
                            visible: updates.supportsExitInstall
                            text: qsTr("Installa all’uscita se Kira non sta lavorando, senza riaprirla")
                        }
                        Toggle {
                            objectName: "installOnExitChoice"
                            visible: updates.supportsExitInstall
                            enabled: updates.prefetchEnabled && updates.state !== "updating"
                            checked: updates.installOnExit
                            onToggled: updates.setInstallOnExit(checked)
                            Accessible.name: qsTr("Installa all’uscita")
                        }
                        Label {
                            visible: updates.supportsExitInstall
                            text: qsTr("Usa aggiornamenti differenziali per ridurre il download")
                        }
                        Toggle {
                            objectName: "deltaUpdatesChoice"
                            visible: updates.supportsExitInstall
                            enabled: !updates.downloading && updates.state !== "updating"
                            checked: updates.deltaEnabled
                            onToggled: updates.setDeltaEnabled(checked)
                            Accessible.name: qsTr("Aggiornamenti differenziali")
                        }
                        Label {
                            visible: updates.kind === "package"
                            text: qsTr("Conserva la cronologia degli aggiornamenti su questo computer")
                        }
                        Toggle {
                            objectName: "updateHistoryChoice"
                            visible: updates.kind === "package"
                            checked: workspace.uiPreferences.update_history === true
                            onToggled: workspace.setUiPreference("update_history", checked)
                            Accessible.name: qsTr("Cronologia aggiornamenti")
                        }
                        Label { text: qsTr("Statistiche anonime di versione (ID casuale, versione e sistema operativo)") }
                        Toggle {
                            objectName: "anonymousTelemetryChoice"
                            checked: updates.telemetryEnabled
                            onToggled: updates.setTelemetryEnabled(checked)
                            Accessible.name: qsTr("Statistiche anonime di versione")
                        }
                    }
                    Note {
                        visible: updates.lastExitResult.length > 0
                        text: updates.lastExitResult
                    }
                    Note {
                        text: updates.kind === "source"
                              ? qsTr("Questa è una cartella dei sorgenti: Kira controlla il ramo remoto con git e aggiorna con git e uv.")
                              : updates.kind === "package"
                                ? qsTr("Kira chiede a GitHub l’ultima release, scarica il pacchetto per il tuo sistema e lo installa solo se la firma è valida.")
                                : qsTr("Questa installazione non si aggiorna da Kira: usa la pagina delle release.")
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 10
                        KButton {
                            objectName: "settingsCheckUpdates"
                            text: updates.state === "checking" ? qsTr("Controllo in corso…") : qsTr("Cerca aggiornamenti")
                            iconName: "refresh"
                            enabled: !updates.downloading && updates.state !== "checking" && updates.state !== "updating" && updates.state !== "manual"
                            onClicked: updates.check()
                        }
                        KButton {
                            objectName: "settingsOpenUpdate"
                            visible: updates.available
                            text: updates.betaOffer ? qsTr("Beta %1").arg(updates.latestVersion)
                                                    : qsTr("Aggiorna a %1").arg(updates.latestVersion)
                            primary: true
                            onClicked: settingsPage.updateRequested()
                        }
                    }
                    KButton {
                        objectName: "showUpdateHistory"
                        visible: updates.kind === "package"
                        text: historyPanel.visible ? qsTr("Nascondi cronologia") : qsTr("Cronologia aggiornamenti")
                        subtle: true
                        onClicked: {
                            if (!historyPanel.visible) historyPanel.text = updates.historyText()
                            historyPanel.visible = !historyPanel.visible
                        }
                    }
                    Note {
                        id: historyPanel
                        objectName: "localUpdateHistory"
                        visible: false
                    }
                    Note {
                        objectName: "settingsUpdateStatus"
                        visible: text.length > 0
                        text: updates.state === "checking" ? ""
                              : (updates.message.length ? updates.message
                                 : updates.available ? qsTr("È disponibile Kira %1.").arg(updates.latestVersion) : "")
                              + (updates.lastChecked.length ? (updates.message.length || updates.available ? "\n" : "")
                                 + qsTr("Ultimo controllo: %1").arg(updates.lastChecked) : "")
                    }
                    Rule {}
                    Heading { text: qsTr("Scorciatoie") }
                    Note { objectName: "settingsShortcuts"; text: appearance.shortcutLabel(qsTr("Ctrl+Invio · Invia messaggio\nCtrl+B · Barra laterale: intera, solo icone o nascosta\nCtrl+K · Cerca progetti e azioni\nCtrl+N · Nuovo progetto\nCtrl+L · Scrivi nella chat\nCtrl+Shift+N · Nuova chat nel progetto\nCtrl+Shift+P · Azioni rapide\nCtrl+Shift+R · Riprendi lavoro\nCtrl+Shift+Q · Apri le domande\nCtrl+Shift+C · Copia la conversazione")) }
                    Note {
                        Layout.topMargin: 16
                        Layout.bottomMargin: 28
                        text: qsTr("Kira Desktop %1 · %2\nLa ripresa dopo un’interruzione usa gli esiti registrati e non riesegue automaticamente operazioni incerte.").arg(workspace.appVersion).arg(appearance.systemLabel)
                    }
                    Item { implicitHeight: 20 }
                }
            }
        }
    }
}
