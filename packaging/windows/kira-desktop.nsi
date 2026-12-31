; Kira Desktop installer for Windows 10 and 11 (x64), compiled with NSIS 3 by
; scripts/build_windows.py --package. Per-user installation without
; administrator rights. Every file Kira needs is inside this program: it
; downloads nothing, runs no shell and no script other than Kira's own Python.
;
; Switches: /S silent; /D=<folder> (last) or /DIR=<folder> installation folder;
; /TELEMETRY=on|off the privacy choice in silent mode (otherwise left as it is);
; /UPDATE /WAITPID=<pid> used by Kira's own update: wait for that Kira to close,
; show only the progress page, keep folder, shortcuts and privacy choice, then
; start the new Kira. /VERYSILENT, /SILENT, /SUPPRESSMSGBOXES and /NORESTART
; are accepted from the in-app update of earlier Kira versions. /LANG=IT|EN
; chooses the language instead of the one of Windows.
; Uninstaller: /S silent, /PURGE also deletes the user data.
;
; Two editions from this one script (-DEDITION=desktop|terminal): Kira Desktop, the window and
; Kira Terminal, and Kira Terminal alone, without the window's libraries. Each has its folder,
; uninstaller and registry key, and an «edition» file in its folder; both use the same profile.
; One is installed at a time: Kira Desktop replaces Kira Terminal (the switch to the complete
; edition); Kira Terminal asks before it replaces Kira Desktop, which already comprises it (No
; by default), and when silent stops with exit code 3 unless /REPLACEDESKTOP is given.

Unicode true
Target amd64-unicode
ManifestDPIAware true
ManifestSupportedOS all
RequestExecutionLevel user
!ifdef KIRA_RECONSTRUCT
  ; The delta builder removes verbatim runtime files from this local image.
  ; The public standalone installer keeps its usual solid compression.
  SetCompressor zlib
  SetCompress off
!else
  SetCompressor /SOLID lzma
  SetCompressorDictSize 64
!endif
CRCCheck force
AllowSkipFiles off
XPStyle on

!ifndef VERSION | STAGE | OUTFILE | OUTNAME | ASSETS | ICON | LICENSE_IT | LICENSE_EN | PYTHON_VERSION | MAX_INSTDIR_LENGTH
  !error "Compile with scripts/build_windows.py --package"
!endif

; The uninstaller as a separate file, to be signed and put back (see release.yml).
!ifdef SIGNED_UNINSTALLER
  !uninstfinalize 'cp "${SIGNED_UNINSTALLER}" "%1"'
!else ifdef UNINSTALLER_EXPORT
  !uninstfinalize 'cp "%1" "${UNINSTALLER_EXPORT}"'
!endif

!ifndef EDITION
  !define EDITION "desktop"
!endif
!if "${EDITION}" == "terminal"
  !define PRODUCT "Kira Terminal"
  !define UNINSTALLER "Uninstall Kira Terminal.exe"
  !define EDITION_KEY "KiraTerminal"
  !define OTHER_PRODUCT "Kira Desktop"
  !define OTHER_UNINSTALLER "Uninstall Kira Desktop.exe"
  !define OTHER_EDITION_KEY "KiraDesktop"
  !define OTHER_EDITION "desktop"
  ; The Start menu entry an update looks for to keep the shortcuts there are.
  !define START_LINK "Kira Terminal.lnk"
  ; The texts that differ between the editions (the LangStrings below use them).
  !define TEXT_OptionsStart_IT "Aggiungi Kira Terminal al menu Start"
  !define TEXT_OptionsStart_EN "Add Kira Terminal to the Start menu"
  !define TEXT_CloseKira_IT "Kira Terminal è ancora aperta. Chiudila (scrivi /esci o premi Ctrl+C due volte), poi fai clic su Riprova."
  !define TEXT_CloseKira_EN "Kira Terminal is still open. Close it (type /exit or press Ctrl+C twice), then click Retry."
  !define TEXT_ErrorPathCharacters_IT "Il percorso della cartella di installazione non può contenere «;» o «%»: Windows li usa nel PATH e il comando kira non funzionerebbe. Scegli un'altra cartella."
  !define TEXT_ErrorPathCharacters_EN "The installation folder path cannot contain the characters ; or %: Windows uses them in the PATH and the kira command would not work. Choose another folder."
  !define TEXT_FinishText_IT "Kira Terminal ${VERSION} è installata.$\r$\n$\r$\nAprila dal menu Start o scrivi kira in un terminale nuovo. Per toglierla usa Impostazioni di Windows → App → App installate."
  !define TEXT_FinishText_EN "Kira Terminal ${VERSION} is installed.$\r$\n$\r$\nOpen it from the Start menu or type kira in a new terminal. To remove it, use Windows Settings → Apps → Installed apps."
!else if "${EDITION}" == "desktop"
  !define PRODUCT "Kira Desktop"
  !define UNINSTALLER "Uninstall Kira Desktop.exe"
  !define EDITION_KEY "KiraDesktop"
  !define OTHER_PRODUCT "Kira Terminal"
  !define OTHER_UNINSTALLER "Uninstall Kira Terminal.exe"
  !define OTHER_EDITION_KEY "KiraTerminal"
  !define OTHER_EDITION "terminal"
  !define START_LINK "Kira Desktop.lnk"
  !define TEXT_OptionsStart_IT "Aggiungi Kira Desktop e Kira Terminal al menu Start"
  !define TEXT_OptionsStart_EN "Add Kira Desktop and Kira Terminal to the Start menu"
  !define TEXT_CloseKira_IT "Kira Desktop è ancora aperta. Chiudi tutte le sue finestre, anche Kira Terminal, poi fai clic su Riprova."
  !define TEXT_CloseKira_EN "Kira Desktop is still open. Close all its windows, Kira Terminal too, then click Retry."
  !define TEXT_ErrorPathCharacters_IT "Il percorso della cartella di installazione non può contenere «;» o «%»: Windows li usa nel PATH e i comandi kira e kira-desktop non funzionerebbero. Scegli un'altra cartella."
  !define TEXT_ErrorPathCharacters_EN "The installation folder path cannot contain the characters ; or %: Windows uses them in the PATH and the kira and kira-desktop commands would not work. Choose another folder."
  !define TEXT_FinishText_IT "Kira Desktop ${VERSION} è installata.$\r$\n$\r$\nPuoi aprirla dal menu Start o dal Desktop. Per toglierla usa Impostazioni di Windows → App → App installate."
  !define TEXT_FinishText_EN "Kira Desktop ${VERSION} is installed.$\r$\n$\r$\nOpen it from the Start menu or the Desktop. To remove it, use Windows Settings → Apps → Installed apps."
!else
  !error "EDITION is desktop or terminal"
!endif
!define PUBLISHER "Kira Desktop"
; Where the installation writes outside its folder. Release builds use the
; defaults; an isolated test build (-D on the makensis command line) points
; them elsewhere so that it never touches the tester's own Kira.
!ifndef RUN_KEY
  !define RUN_KEY "Software\Microsoft\Windows\CurrentVersion\Run"
!endif
!ifndef UNINSTALL_KEY
  !define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${EDITION_KEY}"
!endif
; The other edition's entry, which tells where it is installed.
!ifndef OTHER_UNINSTALL_KEY
  !define OTHER_UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${OTHER_EDITION_KEY}"
!endif
!ifndef SETTINGS_KEY
  !define SETTINGS_KEY "Software\${PRODUCT}"
!endif
!ifndef DESKTOP_DIR
  !define DESKTOP_DIR "$DESKTOP"
!endif
!ifndef STARTMENU_DIR
  !define STARTMENU_DIR "$SMPROGRAMS"
!endif
!ifndef PINNED
  !define PINNED "$APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
!endif
; The user's environment, where bin\ joins the PATH (an isolated test build names another key).
!ifndef ENVIRONMENT_KEY
  !define ENVIRONMENT_KEY "Environment"
!endif
!ifndef DATA_DIR
  !define DATA_DIR "$LOCALAPPDATA\Kira"
!endif
!ifndef DEFAULT_INSTDIR
  !define DEFAULT_INSTDIR "$LOCALAPPDATA\Programs\${PRODUCT}"
!endif
!ifndef OTHER_DEFAULT_INSTDIR
  !define OTHER_DEFAULT_INSTDIR "$LOCALAPPDATA\Programs\${OTHER_PRODUCT}"
!endif

Name "${PRODUCT}"
OutFile "${OUTFILE}"
InstallDir "${DEFAULT_INSTDIR}"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
BrandingText "${PRODUCT} ${VERSION}"
ShowInstDetails hide
ShowUninstDetails hide

!include MUI2.nsh
!include nsDialogs.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include StrFunc.nsh
${StrStr}

Var Existing        ; 1 when Kira is already installed in $INSTDIR
Var OldVersion
Var WelcomeText
Var Legacy          ; 1 when started by the in-app update of an earlier version
Var Update          ; 1 when started by this Kira's in-app update
Var WaitPid
Var SwapFailure
Var TelemetryState  ; ${BST_CHECKED} or ${BST_UNCHECKED}
Var TelemetryArg    ; on, off or empty (leave the setting as it is)
Var PrivacyCheck
Var WantDesktop
Var WantStart
!if "${EDITION}" == "desktop"
Var DesktopCheck    ; the Desktop shortcut's checkbox (Kira Terminal has no Desktop shortcut)
!endif
Var StartCheck
Var PurgeData
Var KeepRadio
Var OtherDir        ; the folder of the other edition when it is installed, otherwise empty
Var ReplaceOther    ; 1 when this installation removes the other edition first
Var OtherRemoved    ; 1 once this installation has removed the other edition
Var FailShown       ; 1 once Fail has shown why the installation stopped

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${ASSETS}/installer-welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${ASSETS}/installer-welcome.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "${ASSETS}/installer-header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "${ASSETS}/installer-header.bmp"
!define MUI_ABORTWARNING
!define MUI_UNABORTWARNING
!define MUI_CUSTOMFUNCTION_GUIINIT AskToReplaceOther

; ---------------------------------------------------------------- pages

!define MUI_PAGE_CUSTOMFUNCTION_PRE WelcomePre
!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$WelcomeText"
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipWhenUpdating
!insertmacro MUI_PAGE_LICENSE "$(LicenseFile)"
Page custom PrivacyPage PrivacyLeave
!define MUI_PAGE_CUSTOMFUNCTION_PRE DirectoryPre
; Kira's own text: .onVerifyInstDir swaps it with the reason Next is disabled, and back.
!define MUI_DIRECTORYPAGE_TEXT_TOP "$(DirectoryTop)"
!insertmacro MUI_PAGE_DIRECTORY
Page custom OptionsPage OptionsLeave
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipWhenUpdating
!define MUI_FINISHPAGE_TITLE "$(FinishTitle)"
!define MUI_FINISHPAGE_TEXT "$(FinishText)"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "$(FinishRun)"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchKira
!insertmacro MUI_PAGE_FINISH

UninstPage custom un.DataPage un.DataLeave
!insertmacro MUI_UNPAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "$(UnFinishTitle)"
!define MUI_FINISHPAGE_TEXT "$(UnFinishText)"
!insertmacro MUI_UNPAGE_FINISH

; English first: it is the language of a Windows in neither Italian nor English.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Italian"

LicenseLangString LicenseFile ${LANG_ENGLISH} "${LICENSE_EN}"
LicenseLangString LicenseFile ${LANG_ITALIAN} "${LICENSE_IT}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductName" "${PRODUCT}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "CompanyName" "${PUBLISHER}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileDescription" "${PRODUCT} Setup"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "LegalCopyright" "Copyright (c) 2026 Kira Desktop contributors. MIT License."
VIAddVersionKey /LANG=${LANG_ENGLISH} "OriginalFilename" "${OUTNAME}"

; ---------------------------------------------------------------- texts

LangString WelcomeTitle ${LANG_ITALIAN} "Benvenuto in ${PRODUCT}"
LangString WelcomeTitle ${LANG_ENGLISH} "Welcome to ${PRODUCT}"
LangString WelcomeFresh ${LANG_ITALIAN} "Questa procedura installa ${PRODUCT} ${VERSION} sul computer.$\r$\n$\r$\nKira si installa solo per il tuo utente e non chiede diritti di amministratore. Tutto ciò che serve è già qui dentro: durante l'installazione non viene scaricato nulla da Internet.$\r$\n$\r$\nFai clic su Avanti per continuare."
LangString WelcomeFresh ${LANG_ENGLISH} "This wizard installs ${PRODUCT} ${VERSION} on your computer.$\r$\n$\r$\nKira is installed for your user only and needs no administrator rights. Everything it needs is already in here: nothing is downloaded from the Internet during the installation.$\r$\n$\r$\nClick Next to continue."
LangString WelcomeUpgrade ${LANG_ITALIAN} "${PRODUCT} $OldVersion è già installato: questa procedura lo aggiorna alla versione ${VERSION}.$\r$\n$\r$\nProgetti, chat e impostazioni restano dove sono. Se Kira è aperta, chiudila prima di continuare: il servizio in background si ferma da solo.$\r$\n$\r$\nFai clic su Avanti per continuare."
LangString WelcomeUpgrade ${LANG_ENGLISH} "${PRODUCT} $OldVersion is already installed: this wizard updates it to version ${VERSION}.$\r$\n$\r$\nProjects, chats and settings stay where they are. If Kira is open, close it before you continue: the background service stops by itself.$\r$\n$\r$\nClick Next to continue."
LangString PreviousVersion ${LANG_ITALIAN} "(versione precedente)"
LangString PreviousVersion ${LANG_ENGLISH} "(earlier version)"

LangString PrivacyTitle ${LANG_ITALIAN} "Privacy"
LangString PrivacyTitle ${LANG_ENGLISH} "Privacy"
LangString PrivacySubtitle ${LANG_ITALIAN} "Cosa resta sul tuo computer e cosa puoi scegliere."
LangString PrivacySubtitle ${LANG_ENGLISH} "What stays on your computer and what you can choose."
LangString PrivacyText ${LANG_ITALIAN} "Progetti, chat, file e impostazioni restano sul tuo computer. Kira non invia i tuoi contenuti a nessuno: le richieste ai modelli vanno solo al provider che scegli tu.$\r$\n$\r$\nPer sapere quante persone usano Kira, all'avvio e una volta al giorno, durante il controllo degli aggiornamenti, Kira può inviare un conteggio delle installazioni con quattro dati: un identificativo casuale creato sul tuo computer, la versione di Kira, il sistema operativo e il tipo di installazione. Nessun nome, indirizzo email, percorso o contenuto."
LangString PrivacyText ${LANG_ENGLISH} "Projects, chats, files and settings stay on your computer. Kira sends your content to no one: requests to models go only to the provider you choose.$\r$\n$\r$\nTo know how many people use Kira, at startup and once a day, while checking for updates, Kira can send an installation count with four items: a random identifier created on your computer, the Kira version, the operating system and the installation type. No name, email address, path or content."
LangString PrivacyCheckbox ${LANG_ITALIAN} "Invia il conteggio delle installazioni"
LangString PrivacyCheckbox ${LANG_ENGLISH} "Send the installation count"
LangString PrivacyHint ${LANG_ITALIAN} "Puoi cambiare idea quando vuoi in Kira: Impostazioni → Dati locali → Aggiornamenti."
LangString PrivacyHint ${LANG_ENGLISH} "You can change your mind at any time in Kira: Settings → Local data → Updates."
LangString PrivacyLink ${LANG_ITALIAN} "Leggi l'informativa sulla privacy completa"
LangString PrivacyLink ${LANG_ENGLISH} "Read the full privacy policy"
; The policy in the installer's language, at the paragraph about the installation count.
LangString PrivacyUrl ${LANG_ITALIAN} "https://kiradesktop.com/privacy#conteggio-installazioni"
LangString PrivacyUrl ${LANG_ENGLISH} "https://kiradesktop.com/en/privacy#installation-count"

LangString OptionsTitle ${LANG_ITALIAN} "Collegamenti"
LangString OptionsTitle ${LANG_ENGLISH} "Shortcuts"
LangString OptionsSubtitle ${LANG_ITALIAN} "Scegli da dove vuoi aprire ${PRODUCT}."
LangString OptionsSubtitle ${LANG_ENGLISH} "Choose where you want to open ${PRODUCT} from."
LangString OptionsDesktop ${LANG_ITALIAN} "Crea un collegamento sul Desktop"
LangString OptionsDesktop ${LANG_ENGLISH} "Create a Desktop shortcut"
LangString OptionsStart ${LANG_ITALIAN} "${TEXT_OptionsStart_IT}"
LangString OptionsStart ${LANG_ENGLISH} "${TEXT_OptionsStart_EN}"
LangString OptionsFolder ${LANG_ITALIAN} "Kira verrà installata in:$\r$\n$INSTDIR"
LangString OptionsFolder ${LANG_ENGLISH} "Kira will be installed in:$\r$\n$INSTDIR"

LangString StepStop ${LANG_ITALIAN} "Arresto del servizio di Kira in esecuzione..."
LangString StepStop ${LANG_ENGLISH} "Stopping the running Kira service..."
LangString StepFiles ${LANG_ITALIAN} "Copia di ${PRODUCT} e del suo Python..."
LangString StepFiles ${LANG_ENGLISH} "Copying ${PRODUCT} and its Python..."
LangString StepReplace ${LANG_ITALIAN} "Rimozione di ${OTHER_PRODUCT} (progetti, chat e accessi restano)..."
LangString StepReplace ${LANG_ENGLISH} "Removing ${OTHER_PRODUCT} (projects, chats and sign-ins stay)..."
LangString StepSwap ${LANG_ITALIAN} "Sostituzione della versione precedente..."
LangString StepSwap ${LANG_ENGLISH} "Replacing the earlier version..."
LangString StepConfigure ${LANG_ITALIAN} "Registrazione delle tue scelte..."
LangString StepConfigure ${LANG_ENGLISH} "Saving your choices..."
LangString StepShortcuts ${LANG_ITALIAN} "Creazione dei collegamenti e della voce di disinstallazione..."
LangString StepShortcuts ${LANG_ENGLISH} "Creating shortcuts and the uninstall entry..."

LangString CloseKira ${LANG_ITALIAN} "${TEXT_CloseKira_IT}"
LangString CloseKira ${LANG_ENGLISH} "${TEXT_CloseKira_EN}"
LangString ErrorRunning ${LANG_ITALIAN} "${PRODUCT} è ancora in esecuzione: non ho cambiato nulla. Chiudila e riprova."
LangString ErrorRunning ${LANG_ENGLISH} "${PRODUCT} is still running: nothing was changed. Close it and try again."
LangString StepVerifyStart ${LANG_ITALIAN} "Verifica dell’avvio in un profilo temporaneo..."
LangString StepVerifyStart ${LANG_ENGLISH} "Checking startup in a temporary profile..."
LangString ErrorStartup ${LANG_ITALIAN} "La nuova versione non ha superato la verifica di avvio. Ho ripristinato la versione precedente."
LangString ErrorStartup ${LANG_ENGLISH} "The new version failed its startup check. The previous version has been restored."
LangString ErrorRecovery ${LANG_ITALIAN} "Ripristino incompleto. Conserva le cartelle .old in $INSTDIR e segui le istruzioni di ripristino prima di riprovare."
LangString ErrorRecovery ${LANG_ENGLISH} "Recovery incomplete. Keep the .old folders in $INSTDIR and follow the recovery instructions before retrying."
LangString ErrorInUse ${LANG_ITALIAN} "Alcuni file di ${PRODUCT} sono in uso: la versione installata è rimasta com'era. Chiudi Kira e riprova."
LangString ErrorInUse ${LANG_ENGLISH} "Some ${PRODUCT} files are in use: the installed version was left as it was. Close Kira and try again."
LangString ErrorReplace ${LANG_ITALIAN} "Non sono riuscito a togliere ${OTHER_PRODUCT} (codice $1): non ho installato nulla. Chiudi Kira e riprova."
LangString ErrorReplace ${LANG_ENGLISH} "${OTHER_PRODUCT} could not be removed (code $1): nothing was installed. Close Kira and try again."
; After the other edition was removed, «nothing was changed» would not be true.
LangString ErrorAfterReplace ${LANG_ITALIAN} "${OTHER_PRODUCT} è stata tolta, ma ${PRODUCT} non si è installata. Progetti, chat, impostazioni e accessi restano dove sono: chiudi Kira, se è aperta, e riavvia l'installazione."
LangString ErrorAfterReplace ${LANG_ENGLISH} "${OTHER_PRODUCT} was removed, but ${PRODUCT} was not installed. Projects, chats, settings and sign-ins stay where they are: close Kira if it is open, and run the installation again."
!if "${EDITION}" == "terminal"
LangString ReplaceDesktop ${LANG_ITALIAN} "Kira Desktop è già installata e comprende già Kira Terminal: scrivi kira in un terminale.$\r$\n$\r$\nVuoi sostituire Kira Desktop con la sola Kira Terminal? La finestra di Kira non ci sarà più; progetti, chat, impostazioni e accessi restano dove sono.$\r$\n$\r$\nSe scegli No, non cambia nulla."
LangString ReplaceDesktop ${LANG_ENGLISH} "Kira Desktop is already installed and already comprises Kira Terminal: type kira in a terminal.$\r$\n$\r$\nDo you want to replace Kira Desktop with Kira Terminal alone? Kira's window will be gone; projects, chats, settings and sign-ins stay where they are.$\r$\n$\r$\nIf you choose No, nothing changes."
!endif
LangString ErrorLongPath ${LANG_ITALIAN} "Il percorso della cartella di installazione è troppo lungo per Windows: scegline uno più corto ($INSTDIR)."
LangString ErrorLongPath ${LANG_ENGLISH} "The installation folder path is too long for Windows: choose a shorter one ($INSTDIR)."
LangString ErrorPathCharacters ${LANG_ITALIAN} "${TEXT_ErrorPathCharacters_IT}"
LangString ErrorPathCharacters ${LANG_ENGLISH} "${TEXT_ErrorPathCharacters_EN}"
LangString DirectoryTop ${LANG_ITALIAN} "${PRODUCT} verrà installata in questa cartella. Per sceglierne un'altra, fai clic su Sfoglia. Fai clic su Avanti per continuare."
LangString DirectoryTop ${LANG_ENGLISH} "${PRODUCT} will be installed in this folder. To choose another one, click Browse. Click Next to continue."
LangString ErrorTelemetry ${LANG_ITALIAN} "Kira è installata, ma la scelta sul conteggio delle installazioni non è stata salvata. Controllala in Kira: Impostazioni → Dati locali → Aggiornamenti."
LangString ErrorTelemetry ${LANG_ENGLISH} "Kira is installed, but the choice about the installation count was not saved. Check it in Kira: Settings → Local data → Updates."
LangString ShortcutComment ${LANG_ITALIAN} "Agente AI per i tuoi progetti"
LangString ShortcutComment ${LANG_ENGLISH} "AI agent for your projects"
LangString TerminalComment ${LANG_ITALIAN} "Kira nel terminale: gli stessi progetti e le stesse chat"
LangString TerminalComment ${LANG_ENGLISH} "Kira in the terminal: the same projects and chats"

LangString FinishTitle ${LANG_ITALIAN} "${PRODUCT} è pronta"
LangString FinishTitle ${LANG_ENGLISH} "${PRODUCT} is ready"
LangString FinishText ${LANG_ITALIAN} "${TEXT_FinishText_IT}"
LangString FinishText ${LANG_ENGLISH} "${TEXT_FinishText_EN}"
LangString FinishRun ${LANG_ITALIAN} "Avvia ${PRODUCT}"
LangString FinishRun ${LANG_ENGLISH} "Start ${PRODUCT}"

LangString UnTitle ${LANG_ITALIAN} "Disinstalla ${PRODUCT}"
LangString UnTitle ${LANG_ENGLISH} "Uninstall ${PRODUCT}"
LangString UnSubtitle ${LANG_ITALIAN} "Scegli cosa fare dei tuoi dati."
LangString UnSubtitle ${LANG_ENGLISH} "Choose what to do with your data."
LangString UnText ${LANG_ITALIAN} "Il programma verrà rimosso da:$\r$\n$INSTDIR$\r$\n$\r$\nI tuoi progetti, le chat, le impostazioni e gli accessi salvati sono in:$\r$\n${DATA_DIR}"
LangString UnText ${LANG_ENGLISH} "The program will be removed from:$\r$\n$INSTDIR$\r$\n$\r$\nYour projects, chats, settings and saved sign-ins are in:$\r$\n${DATA_DIR}"
LangString UnKeep ${LANG_ITALIAN} "Conserva i miei dati (consigliato): se reinstalli Kira ritrovi tutto."
LangString UnKeep ${LANG_ENGLISH} "Keep my data (recommended): if you reinstall Kira, everything is still there."
LangString UnPurge ${LANG_ITALIAN} "Elimina anche i miei dati. Non si possono recuperare."
LangString UnPurge ${LANG_ENGLISH} "Also delete my data. It cannot be recovered."
LangString UnFinishTitle ${LANG_ITALIAN} "${PRODUCT} è stata disinstallata"
LangString UnFinishTitle ${LANG_ENGLISH} "${PRODUCT} has been uninstalled"
LangString UnFinishText ${LANG_ITALIAN} "${PRODUCT} è stata rimossa dal computer.$\r$\n$\r$\nFai clic su Chiudi per uscire."
LangString UnFinishText ${LANG_ENGLISH} "${PRODUCT} has been removed from your computer.$\r$\n$\r$\nClick Finish to close."
LangString UnDataKept ${LANG_ITALIAN} "I dati in ${DATA_DIR} sono stati conservati."
LangString UnDataKept ${LANG_ENGLISH} "The data in ${DATA_DIR} were kept."
LangString UnStepStop ${LANG_ITALIAN} "Chiusura di ${PRODUCT}..."
LangString UnStepStop ${LANG_ENGLISH} "Closing ${PRODUCT}..."
LangString UnStepRemove ${LANG_ITALIAN} "Rimozione di ${PRODUCT}..."
LangString UnStepRemove ${LANG_ENGLISH} "Removing ${PRODUCT}..."

; ---------------------------------------------------------------- shared steps

; $0 = 1 when a Kira process of this installation is running. A running
; program keeps its interpreter DLL open, so the DLL cannot be opened for writing.
!macro KiraInUse UN
Function ${UN}KiraInUse
  StrCpy $0 0
  ${If} ${FileExists} "$INSTDIR\runtime\Scripts\python312.dll"
    ClearErrors
    FileOpen $1 "$INSTDIR\runtime\Scripts\python312.dll" a
    ${If} ${Errors}
      StrCpy $0 1
    ${Else}
      FileClose $1
    ${EndIf}
  ${EndIf}
  ; An earlier layout; skipped when that earlier Kira itself started the update and waits for it.
  ${If} $0 == 0
  ${AndIf} $Legacy != 1
  ${AndIf} ${FileExists} "$INSTDIR\venv\Scripts\KiraDesktop.exe"
    ClearErrors
    FileOpen $1 "$INSTDIR\venv\Scripts\KiraDesktop.exe" a
    ${If} ${Errors}
      StrCpy $0 1
    ${Else}
      FileClose $1
    ${EndIf}
  ${EndIf}
FunctionEnd
!macroend
!insertmacro KiraInUse ""
!insertmacro KiraInUse "un."

; Stop an idle service with the Python and the Kira source already installed.
!macro StopKira UN
Function ${UN}StopKira
  StrCpy $1 ""
  ${If} ${FileExists} "$INSTDIR\runtime\Scripts\pythonw.exe"
    StrCpy $1 "$INSTDIR\runtime\Scripts\pythonw.exe"
  ${ElseIf} ${FileExists} "$INSTDIR\venv\Scripts\pythonw.exe"
    StrCpy $1 "$INSTDIR\venv\Scripts\pythonw.exe"
  ${EndIf}
  ${If} $1 != ""
  ${AndIf} ${FileExists} "$INSTDIR\app\src\kira\__init__.py"
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"
    File "${STAGE}/app/kira_setup.py"
    SetOutPath "$INSTDIR"
    ExecWait '"$1" -I "$PLUGINSDIR\kira_setup.py" stop-service "$INSTDIR\app\src"' $2
    ; Exit code for "Show details" only: the status line keeps the step shown to the user.
    SetDetailsPrint listonly
    DetailPrint "stop-service: $2"
    SetDetailsPrint both
  ${EndIf}
FunctionEnd
!macroend
!insertmacro StopKira ""
!insertmacro StopKira "un."

; Wait until no Kira process of this installation runs: up to ten seconds after
; the service stops, then ask to close the windows (or give up when silent).
!macro EnsureClosed UN
Function ${UN}EnsureClosed
  StrCpy $3 0
  check:
    Call ${UN}KiraInUse
    ${If} $0 == 0
      Return
    ${EndIf}
    IntOp $3 $3 + 1
    ${If} $3 < 20
      Sleep 500
      Goto check
    ${EndIf}
    ${IfNot} ${Silent}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(CloseKira)" IDCANCEL give_up
      Call ${UN}StopKira
      StrCpy $3 0
      Goto check
    ${EndIf}
  give_up:
    StrCpy $0 "$(ErrorRunning)"
    Call ${UN}Fail
FunctionEnd
!macroend

!macro Fail UN
Function ${UN}Fail
!if "${UN}" == ""
  ${If} $OtherRemoved == 1
    StrCpy $0 "$(ErrorAfterReplace)"
  ${EndIf}
!endif
  StrCpy $FailShown 1
  DetailPrint "$0"
  MessageBox MB_OK|MB_ICONSTOP "$0" /SD IDOK
  SetErrorLevel 2
  Abort
FunctionEnd
!macroend
!insertmacro Fail ""
!insertmacro Fail "un."
!insertmacro EnsureClosed ""
!insertmacro EnsureClosed "un."

; ---------------------------------------------------------------- installer

Function .onInit
  StrCpy $Legacy 0
  StrCpy $Update 0
  StrCpy $OtherRemoved 0
  StrCpy $FailShown 0
  StrCpy $TelemetryArg ""
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/LANG=" $R1
  ${IfNot} ${Errors}
    ${If} $R1 == "IT"
      StrCpy $LANGUAGE ${LANG_ITALIAN}
    ${ElseIf} $R1 == "EN"
      StrCpy $LANGUAGE ${LANG_ENGLISH}
    ${EndIf}
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/VERYSILENT" $R1
  ${IfNot} ${Errors}
    StrCpy $Legacy 1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/SILENT" $R1
  ${IfNot} ${Errors}
    StrCpy $Legacy 1
  ${EndIf}
  ${If} $Legacy == 1
    SetSilent silent
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/UPDATE" $R1
  ${IfNot} ${Errors}
  ${AndIfNot} ${Silent}
    ; Only the progress page shows; it closes by itself when the update is done.
    StrCpy $Update 1
    StrCpy $Legacy 0
    SetAutoClose true
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/WAITPID=" $WaitPid
  ClearErrors
  ${GetOptions} $R0 "/DIR=" $R1
  ${IfNot} ${Errors}
  ${AndIf} $R1 != ""
    ${GetOptions} $R0 "/DIR=" $R1
    ${StrStr} $R2 $R1 '"'
    ${If} $R2 == $R1
      StrCpy $R1 $R1 "" 1
    ${EndIf}
    StrCpy $R2 $R1 1 -1
    ${If} $R2 == '"'
      StrCpy $R1 $R1 -1
    ${EndIf}
    StrCpy $INSTDIR $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/TELEMETRY=" $R1
  ${IfNot} ${Errors}
    ${If} $R1 == "on"
    ${OrIf} $R1 == "off"
      StrCpy $TelemetryArg $R1
    ${EndIf}
  ${EndIf}

  ; An installation already in this folder: earlier versions wrote no registry entry. One of
  ; the other edition there is not updated but replaced (FindOtherEdition).
  StrCpy $Existing 0
  ${If} ${FileExists} "$INSTDIR\app\src\kira\__init__.py"
    Push "$INSTDIR"
    Call EditionAt
    Pop $R1
    ${If} $R1 == "${EDITION}"
      StrCpy $Existing 1
    ${EndIf}
  ${EndIf}
  StrCpy $OldVersion ""
  ${If} $Existing == 1
    Call ReadInstalledVersion
  ${EndIf}

  ; Shortcuts: both on a new installation; on an update, the ones that exist.
  StrCpy $WantDesktop 1
  StrCpy $WantStart 1
  ${If} $Existing == 1
    StrCpy $WantDesktop 0
    StrCpy $WantStart 0
    ${If} ${FileExists} "${DESKTOP_DIR}\Kira Desktop.lnk"
      StrCpy $WantDesktop 1
    ${EndIf}
    ${If} ${FileExists} "${STARTMENU_DIR}\${START_LINK}"
      StrCpy $WantStart 1
    ${EndIf}
    ${If} $WantDesktop == 0
    ${AndIf} $WantStart == 0
    ${AndIf} $Update != 1
    ${AndIfNot} ${Silent}
      StrCpy $WantStart 1
    ${EndIf}
  ${ElseIf} ${Silent}
    StrCpy $WantDesktop 0
  ${EndIf}
!if "${EDITION}" == "terminal"
  ; Kira Terminal has a Start menu entry, no Desktop shortcut.
  StrCpy $WantDesktop 0
!endif

  Call ReadTelemetryChoice
  Call FindOtherEdition
FunctionEnd

; Pushes the edition installed in the folder on the stack: its «edition» file, or "desktop"
; for a Kira installed before there were two editions (from 0.46 or earlier).
Function EditionAt
  Exch $0
  Push $1
  ClearErrors
  FileOpen $1 "$0\edition" r
  ${If} ${Errors}
    StrCpy $0 "desktop"
  ${Else}
    FileRead $1 $0 16
    FileClose $1
    ${If} $0 != "terminal"
      StrCpy $0 "desktop"
    ${EndIf}
  ${EndIf}
  Pop $1
  Exch $0
FunctionEnd

; The other edition, when it is installed: where its registry entry says, or its usual folder.
; Kira Desktop replaces Kira Terminal without asking; Kira Terminal asks first (AskToReplaceOther),
; and when silent it changes nothing unless /REPLACEDESKTOP is given.
Function FindOtherEdition
  StrCpy $OtherDir ""
  StrCpy $ReplaceOther 0
  ReadRegStr $R1 HKCU "${OTHER_UNINSTALL_KEY}" "InstallLocation"
  ${If} $R1 == ""
    StrCpy $R1 "${OTHER_DEFAULT_INSTDIR}"
  ${EndIf}
  ; This folder holds the other edition (a folder chosen by hand): that one is replaced.
  ${If} ${FileExists} "$INSTDIR\app\src\kira\__init__.py"
  ${AndIf} $Existing != 1
    StrCpy $R1 "$INSTDIR"
  ${EndIf}
  ${IfNot} ${FileExists} "$R1\${OTHER_UNINSTALLER}"
    Return
  ${EndIf}
  Push "$R1"
  Call EditionAt
  Pop $R2
  ${If} $R2 != "${OTHER_EDITION}"
    Return
  ${EndIf}
  StrCpy $OtherDir "$R1"
!if "${EDITION}" == "terminal"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/REPLACEDESKTOP" $R1
  ${IfNot} ${Errors}
    StrCpy $ReplaceOther 1
  ${ElseIf} ${Silent}
    ; Kira Desktop already comprises Kira Terminal: a silent installation changes nothing.
    SetErrorLevel 3
    Quit
  ${EndIf}
!else
  StrCpy $ReplaceOther 1
!endif
FunctionEnd

; Before the first page, in the installer's language. No is the default answer.
Function AskToReplaceOther
!if "${EDITION}" == "terminal"
  ${If} $OtherDir != ""
  ${AndIf} $ReplaceOther != 1
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(ReplaceDesktop)" IDYES replace
    SetErrorLevel 3
    Quit
    replace:
    StrCpy $ReplaceOther 1
  ${EndIf}
!endif
FunctionEnd

; Remove the other edition with its own uninstaller, silent and keeping the user's data, before
; anything of this one is copied. Its folder goes too when nothing else is left in it.
Function RemoveOtherEdition
  ${If} $ReplaceOther != 1
  ${OrIf} $OtherDir == ""
    Return
  ${EndIf}
  DetailPrint "$(StepReplace)"
  ; _?= runs that uninstaller in place, so that this installer waits for it to finish.
  ClearErrors
  ExecWait '"$OtherDir\${OTHER_UNINSTALLER}" /S _?=$OtherDir' $1
  ${If} ${Errors}
    StrCpy $1 "-"
  ${EndIf}
  SetDetailsPrint listonly
  DetailPrint "uninstall ${OTHER_EDITION}: $1"
  SetDetailsPrint both
  ${If} $1 != 0
  ${OrIf} ${FileExists} "$OtherDir\app\src\kira\__init__.py"
    StrCpy $0 "$(ErrorReplace)"
    Call Fail
  ${EndIf}
  ; From here on a failure says that the other edition is gone (Fail, .onInstFailed).
  StrCpy $OtherRemoved 1
  Delete "$OtherDir\${OTHER_UNINSTALLER}"
  RMDir "$OtherDir"
  ${If} $OtherDir == $INSTDIR
    StrCpy $Existing 0
  ${EndIf}
FunctionEnd

; The version in the installed source: __version__ = "x.y.z".
Function ReadInstalledVersion
  ClearErrors
  FileOpen $1 "$INSTDIR\app\src\kira\__init__.py" r
  ${If} ${Errors}
    Return
  ${EndIf}
  read:
    ClearErrors
    FileRead $1 $2
    ${If} ${Errors}
      Goto done
    ${EndIf}
    StrCpy $3 $2 15
    ${If} $3 == '__version__ = "'
      StrCpy $2 $2 "" 15
      ${StrStr} $3 $2 '"'
      StrLen $4 $3
      StrLen $5 $2
      IntOp $5 $5 - $4
      StrCpy $OldVersion $2 $5
      Goto done
    ${EndIf}
    Goto read
  done:
    FileClose $1
FunctionEnd

; The privacy checkbox starts from Kira's current setting: off only when the
; settings file says so (Kira writes it as "anonymous_telemetry": false).
Function ReadTelemetryChoice
  StrCpy $TelemetryState ${BST_CHECKED}
  ${If} $TelemetryArg == "off"
    StrCpy $TelemetryState ${BST_UNCHECKED}
    Return
  ${ElseIf} $TelemetryArg == "on"
    Return
  ${EndIf}
  ReadEnvStr $1 KIRA_HOME
  ${If} $1 != ""
    StrCpy $1 "$1\config\ui.json"
  ${Else}
    StrCpy $1 "${DATA_DIR}\config\ui.json"
  ${EndIf}
  ClearErrors
  FileOpen $2 $1 r
  ${If} ${Errors}
    Return
  ${EndIf}
  StrCpy $3 ""
  chunk:
    ClearErrors
    FileRead $2 $4 512
    ${If} ${Errors}
      Goto done
    ${EndIf}
    StrCpy $5 "$3$4"
    ${StrStr} $6 $5 '"anonymous_telemetry": false'
    ${If} $6 != ""
      StrCpy $TelemetryState ${BST_UNCHECKED}
      Goto done
    ${EndIf}
    StrCpy $3 $5 "" -40
    Goto chunk
  done:
    FileClose $2
FunctionEnd

Function SkipWhenUpdating
  ${If} $Update == 1
    Abort
  ${EndIf}
FunctionEnd

; Language strings are chosen here, not in .onInit: the language (/LANG= or
; Windows) applies only once .onInit has returned.
Function WelcomePre
  Call SkipWhenUpdating
  ${If} $OldVersion == ""
    StrCpy $OldVersion "$(PreviousVersion)"
  ${EndIf}
  ${If} $Existing == 1
    StrCpy $WelcomeText "$(WelcomeUpgrade)"
  ${Else}
    StrCpy $WelcomeText "$(WelcomeFresh)"
  ${EndIf}
FunctionEnd

Function PrivacyPage
  Call SkipWhenUpdating
  !insertmacro MUI_HEADER_TEXT "$(PrivacyTitle)" "$(PrivacySubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 84u "$(PrivacyText)"
  Pop $1
  ${NSD_CreateCheckbox} 0 88u 100% 12u "$(PrivacyCheckbox)"
  Pop $PrivacyCheck
  ${NSD_SetState} $PrivacyCheck $TelemetryState
  ${NSD_CreateLabel} 0 104u 100% 12u "$(PrivacyHint)"
  Pop $1
  ${NSD_CreateLink} 0 120u 100% 12u "$(PrivacyLink)"
  Pop $1
  ${NSD_OnClick} $1 OpenPrivacyPolicy
  nsDialogs::Show
FunctionEnd

Function PrivacyLeave
  ${NSD_GetState} $PrivacyCheck $TelemetryState
FunctionEnd

Function OpenPrivacyPolicy
  ExecShell "open" "$(PrivacyUrl)"
FunctionEnd

; Windows paths stay under 260 characters: a folder longer than the payload
; allows (MAX_INSTDIR_LENGTH, computed by the build) keeps Next disabled.
; A folder with «;» or «%» keeps it disabled too, and the page says why: its bin
; folder would not be one entry of the PATH («;» splits it, «%» is a variable).
Function .onVerifyInstDir
  StrLen $0 $INSTDIR
  ${If} $0 > ${MAX_INSTDIR_LENGTH}
    Abort
  ${EndIf}
  Call UnsafePathCharacter
  Pop $0
  ; The text above the folder field of the page on screen (none when there is no page).
  FindWindow $1 "#32770" "" $HWNDPARENT
  GetDlgItem $1 $1 1006
  ${If} $0 != ""
    SendMessage $1 ${WM_SETTEXT} 0 "STR:$(ErrorPathCharacters)"
    Abort
  ${EndIf}
  SendMessage $1 ${WM_SETTEXT} 0 "STR:$(DirectoryTop)"
FunctionEnd

; Pushes the first of «;» and «%» found in $INSTDIR, or "" when it has neither.
Function UnsafePathCharacter
  Push $1
  ${StrStr} $1 $INSTDIR ";"
  ${If} $1 != ""
    StrCpy $1 ";"
  ${Else}
    ${StrStr} $1 $INSTDIR "%"
    ${If} $1 != ""
      StrCpy $1 "%"
    ${EndIf}
  ${EndIf}
  Exch $1
FunctionEnd

; An update keeps the folder it is in: a second copy elsewhere would be another installation.
Function DirectoryPre
  ${If} $Existing == 1
  ${OrIf} $Update == 1
    Abort
  ${EndIf}
FunctionEnd

Function OptionsPage
  Call SkipWhenUpdating
  !insertmacro MUI_HEADER_TEXT "$(OptionsTitle)" "$(OptionsSubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
!if "${EDITION}" == "desktop"
  ${NSD_CreateCheckbox} 0 4u 100% 12u "$(OptionsDesktop)"
  Pop $DesktopCheck
  ${If} $WantDesktop == 1
    ${NSD_Check} $DesktopCheck
  ${EndIf}
!endif
  ${NSD_CreateCheckbox} 0 22u 100% 12u "$(OptionsStart)"
  Pop $StartCheck
  ${If} $WantStart == 1
    ${NSD_Check} $StartCheck
  ${EndIf}
  ${NSD_CreateLabel} 0 50u 100% 24u "$(OptionsFolder)"
  Pop $1
  nsDialogs::Show
FunctionEnd

Function OptionsLeave
!if "${EDITION}" == "desktop"
  ${NSD_GetState} $DesktopCheck $0
!else
  StrCpy $0 ${BST_UNCHECKED}
!endif
  ${NSD_GetState} $StartCheck $1
  StrCpy $WantDesktop 0
  StrCpy $WantStart 0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $WantDesktop 1
  ${EndIf}
  ${If} $1 == ${BST_CHECKED}
    StrCpy $WantStart 1
  ${EndIf}
FunctionEnd

; Kira's in-app update starts this program and closes: wait for it to be gone.
Function WaitForKira
  ${If} $WaitPid == ""
    Return
  ${EndIf}
  System::Call 'kernel32::OpenProcess(i 0x00100000, i 0, i $WaitPid) p.r1'
  ${If} $1 P<> 0
    System::Call 'kernel32::WaitForSingleObject(p r1, i 60000) i.r2'
    System::Call 'kernel32::CloseHandle(p r1)'
  ${EndIf}
FunctionEnd

; Only a replacement with an intact old pair can be rolled back. Run before
; publishing launchers, registration or preferences. A crash or missing binary
; is a failure even when no exit code was returned.
Function VerifyStartup
  ClearErrors
  IfFileExists "$INSTDIR\runtime.old\*.*" 0 done
  IfFileExists "$INSTDIR\app.old\*.*" 0 done
  DetailPrint "$(StepVerifyStart)"
  StrCpy $SwapFailure "$(ErrorStartup)"
  StrCpy $0 1
  ClearErrors
  ExecWait '"$INSTDIR\runtime\Scripts\pythonw.exe" -I -B "$INSTDIR\app\kira_setup.py" verify-start "$INSTDIR\app\src" "${VERSION}" "${EDITION}"' $0
  IfErrors rejected
  StrCmp $0 0 done rejected
  rejected:
    SetErrors
    Return
  done:
    ClearErrors
FunctionEnd

; Each successful move has a matching undo. Never update a locked app in
; place: a partial copy could leave code and runtime from different builds.
Function SwapFolders
  StrCpy $SwapFailure "$(ErrorInUse)"
  ClearErrors
  IfFileExists "$INSTDIR\runtime\*.*" 0 save_app
  Rename "$INSTDIR\runtime" "$INSTDIR\runtime.old"
  IfErrors failed
  save_app:
  IfFileExists "$INSTDIR\app\*.*" 0 put_runtime
  Rename "$INSTDIR\app" "$INSTDIR\app.old"
  IfErrors restore_runtime

  put_runtime:
  Rename "$INSTDIR\runtime.new" "$INSTDIR\runtime"
  IfErrors restore_app
  Rename "$INSTDIR\app.new" "$INSTDIR\app"
  IfErrors undo_runtime
  ${IfNot} ${FileExists} "$INSTDIR\runtime\Scripts\KiraDesktop.exe"
  ${OrIfNot} ${FileExists} "$INSTDIR\app\src\kira\__init__.py"
    Goto undo_app
  ${EndIf}
  Call VerifyStartup
  IfErrors undo_app
  RMDir /r "$INSTDIR\runtime.old"
  RMDir /r "$INSTDIR\app.old"
  Return

  undo_app:
    Rename "$INSTDIR\app" "$INSTDIR\app.new"
    IfErrors incomplete
  undo_runtime:
    Rename "$INSTDIR\runtime" "$INSTDIR\runtime.new"
    IfErrors incomplete
  restore_app:
    IfFileExists "$INSTDIR\app.old\*.*" 0 restore_runtime
    Rename "$INSTDIR\app.old" "$INSTDIR\app"
    IfErrors incomplete
  restore_runtime:
    IfFileExists "$INSTDIR\runtime.old\*.*" 0 failed
    Rename "$INSTDIR\runtime.old" "$INSTDIR\runtime"
    IfErrors incomplete
  failed:
    RMDir /r "$INSTDIR\runtime.new"
    RMDir /r "$INSTDIR\app.new"
    StrCpy $0 "$SwapFailure"
    Call Fail
  incomplete:
    ; Preserve all remaining folders and suppress automatic relaunch.
    StrCpy $Update 0
    StrCpy $0 "$(ErrorRecovery)"
    Call Fail
FunctionEnd

!macro KiraShortcut LINK
  CreateShortcut "${LINK}" "$INSTDIR\runtime\Scripts\KiraDesktop.exe" '-I "$INSTDIR\launch_kira.pyw"' \
    "$INSTDIR\kira.ico" 0 SW_SHOWNORMAL "" "$(ShortcutComment)"
!macroend

; «Kira Terminal» in the Start menu: Kira's windowless Python opens Kira Terminal in Windows
; Terminal where it is installed, otherwise in a console, in the user's folder.
!macro KiraTerminalShortcut LINK
  CreateShortcut "${LINK}" "$INSTDIR\runtime\Scripts\KiraDesktop.exe" \
    '-I "$INSTDIR\launch_kira.pyw" --kira-entry=terminal-window' \
    "$INSTDIR\kira.ico" 0 SW_SHOWNORMAL "" "$(TerminalComment)"
!macroend

Function WriteShortcuts
  SetOutPath "$INSTDIR"
!if "${EDITION}" == "terminal"
  ; Kira Terminal alone: only its entry in the Start menu.
  ${If} $WantStart == 1
    !insertmacro KiraTerminalShortcut "${STARTMENU_DIR}\Kira Terminal.lnk"
  ${Else}
    Delete "${STARTMENU_DIR}\Kira Terminal.lnk"
  ${EndIf}
!else
  ${If} $WantDesktop == 1
    !insertmacro KiraShortcut "${DESKTOP_DIR}\Kira Desktop.lnk"
  ${Else}
    Delete "${DESKTOP_DIR}\Kira Desktop.lnk"
  ${EndIf}
  ${If} $WantStart == 1
    !insertmacro KiraShortcut "${STARTMENU_DIR}\Kira Desktop.lnk"
    !insertmacro KiraTerminalShortcut "${STARTMENU_DIR}\Kira Terminal.lnk"
  ${Else}
    Delete "${STARTMENU_DIR}\Kira Desktop.lnk"
    Delete "${STARTMENU_DIR}\Kira Terminal.lnk"
  ${EndIf}
  ; A taskbar pin made from an earlier version points to its old program.
  ${If} ${FileExists} "${PINNED}\Kira Desktop.lnk"
    !insertmacro KiraShortcut "${PINNED}\Kira Desktop.lnk"
  ${EndIf}
!endif
FunctionEnd

Function WriteRegistry
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\kira.ico"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\${UNINSTALLER}"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\${UNINSTALLER}" /S'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "https://kiradesktop.com"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "HelpLink" "https://kiradesktop.com"
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  ; The single installation section already contains the unpacked size
  ; in KiB. Avoid traversing the entire installation after the swap.
  SectionGetSize 0 $0
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" "$0"
  WriteRegStr HKCU "${SETTINGS_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${SETTINGS_KEY}" "Version" "${VERSION}"
  WriteRegStr HKCU "${SETTINGS_KEY}" "Language" "$LANGUAGE"
FunctionEnd

Section "-${PRODUCT}"
  StrLen $0 $INSTDIR
  ${If} $0 > ${MAX_INSTDIR_LENGTH}
    StrCpy $0 "$(ErrorLongPath)"
    Call Fail
  ${EndIf}
  ; A new installation only: one already there (from 0.45 or earlier) is updated where it is,
  ; and kira_setup.py leaves the PATH alone for such a folder.
  Call UnsafePathCharacter
  Pop $0
  ${If} $0 != ""
  ${AndIf} $Existing != 1
    StrCpy $0 "$(ErrorPathCharacters)"
    Call Fail
  ${EndIf}
  SetOutPath "$INSTDIR"
  ; An interrupted previous swap may have left the only copy of the old
  ; program here. Do not remove it or another edition before recovery.
  ${If} ${FileExists} "$INSTDIR\runtime.old\*.*"
  ${OrIf} ${FileExists} "$INSTDIR\app.old\*.*"
    StrCpy $Update 0
    StrCpy $0 "$(ErrorRecovery)"
    Call Fail
  ${EndIf}
  Call WaitForKira
  ; The other edition goes first: one Kira at a time, with the same profile.
  SetOutPath "$TEMP"
  Call RemoveOtherEdition
  SetOutPath "$INSTDIR"
  DetailPrint "$(StepStop)"
  Call StopKira
  Call EnsureClosed

  DetailPrint "$(StepFiles)"
  RMDir /r "$INSTDIR\runtime.new"
  RMDir /r "$INSTDIR\app.new"
  SetOutPath "$INSTDIR\runtime.new"
  File /r "${STAGE}/runtime/*"
  ; Kira's Python is private: no user site-packages, no other environment (the
; programs are in runtime\Scripts, the usual layout of a Windows virtual environment).
  FileOpen $0 "$INSTDIR\runtime.new\pyvenv.cfg" w
  FileWrite $0 "home = $INSTDIR\runtime$\r$\ninclude-system-site-packages = false$\r$\nversion = ${PYTHON_VERSION}$\r$\n"
  FileClose $0
  SetOutPath "$INSTDIR\app.new"
  File /r "${STAGE}/app/*"

  DetailPrint "$(StepSwap)"
  ; Windows renames no folder that is a process's working directory (SetOutPath sets it).
  SetOutPath "$INSTDIR"
  Call SwapFolders
  File "${STAGE}/launch_kira.pyw"
  File "${STAGE}/kira.ico"
  File "${STAGE}/kira.cmd"
!if "${EDITION}" == "desktop"
  File "${STAGE}/kira-desktop.cmd"
  File "${STAGE}/Kira Desktop (Console).cmd"
!endif
  File "${STAGE}/requirements.lock.txt"
  ; The edition this folder holds, read by Kira and by the installers.
  File "${STAGE}/edition"
  ; Only the commands: this folder goes into the user's PATH (Kira Terminal: kira alone).
  SetOutPath "$INSTDIR\bin"
  File "${STAGE}/bin/kira.cmd"
!if "${EDITION}" == "desktop"
  File "${STAGE}/bin/kira-desktop.cmd"
!endif
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\licenses"
  SetOutPath "$INSTDIR\licenses"
  File /r "${STAGE}/licenses/*"
  SetOutPath "$INSTDIR\tools"
  File "${STAGE}/tools/uv.exe"
  File "${STAGE}/tools/uv-LICENSE.txt"
  SetOutPath "$INSTDIR"
  ; Files of earlier installers that this layout no longer uses. An earlier Kira
  ; that started this update still runs from venv: Kira removes it at its next start.
  Delete "$INSTDIR\Kira Desktop.vbs"
  Delete "$INSTDIR\setup_windows_env.py"
  ${If} $Legacy != 1
    RMDir /r "$INSTDIR\venv"
    ; Its libraries may hold paths over 260 characters: remove those with an extended-length path.
    RMDir /r "\\?\$INSTDIR\venv"
  ${EndIf}

  DetailPrint "$(StepConfigure)"
  StrCpy $1 ""
  ${If} $Update != 1
  ${AndIfNot} ${Silent}
    ${If} $TelemetryState == ${BST_CHECKED}
      StrCpy $TelemetryArg "on"
    ${Else}
      StrCpy $TelemetryArg "off"
    ${EndIf}
  ${EndIf}
  ${If} $TelemetryArg != ""
    StrCpy $1 " --telemetry $TelemetryArg"
  ${EndIf}
  ExecWait '"$INSTDIR\runtime\Scripts\pythonw.exe" -I "$INSTDIR\app\kira_setup.py" configure "$INSTDIR\app\src"$1' $0
  SetDetailsPrint listonly
  DetailPrint "configure: $0"
  SetDetailsPrint both
  ${If} $0 != 0
  ${AndIf} $TelemetryArg != ""
    MessageBox MB_OK|MB_ICONEXCLAMATION "$(ErrorTelemetry)" /SD IDOK
  ${EndIf}

  ; `kira` and `kira-desktop` in every new terminal: bin\ joins the user's PATH (never the
  ; system's), once. Kira's Python edits the value: NSIS strings would cut a long PATH.
  ExecWait '"$INSTDIR\runtime\Scripts\pythonw.exe" -I "$INSTDIR\app\kira_setup.py" path-add "$INSTDIR\bin" "${ENVIRONMENT_KEY}"' $0
  SetDetailsPrint listonly
  DetailPrint "path-add: $0"
  SetDetailsPrint both

  DetailPrint "$(StepShortcuts)"
  Call WriteShortcuts
  WriteUninstaller "$INSTDIR\${UNINSTALLER}"
  Call WriteRegistry
SectionEnd

Function LaunchKira
  SetOutPath "$INSTDIR"
!if "${EDITION}" == "terminal"
  ; Kira Terminal in a terminal window, as from its Start menu entry.
  Exec '"$INSTDIR\runtime\Scripts\KiraDesktop.exe" -I "$INSTDIR\launch_kira.pyw" --kira-entry=terminal-window'
!else
  Exec '"$INSTDIR\runtime\Scripts\KiraDesktop.exe" -I "$INSTDIR\launch_kira.pyw"'
!endif
FunctionEnd

Function .onInstSuccess
  ${If} $Update == 1
    Call LaunchKira
  ${EndIf}
FunctionEnd

; Relaunch only if the swap was not left incomplete. A failure after the other
; edition was removed says so, also when NSIS stopped by itself (for example a full disk).
Function .onInstFailed
  ${If} $OtherRemoved == 1
  ${AndIf} $FailShown != 1
    MessageBox MB_OK|MB_ICONSTOP "$(ErrorAfterReplace)" /SD IDOK
    SetErrorLevel 2
  ${EndIf}
  ${If} $Update == 1
    ${If} ${FileExists} "$INSTDIR\runtime\Scripts\KiraDesktop.exe"
      Call LaunchKira
    ${EndIf}
  ${EndIf}
FunctionEnd

; ---------------------------------------------------------------- uninstaller

Function un.onInit
  ReadRegStr $0 HKCU "${SETTINGS_KEY}" "Language"
  ${If} $0 != ""
    StrCpy $LANGUAGE $0
  ${EndIf}
  StrCpy $Legacy 0
  StrCpy $Update 0
  StrCpy $PurgeData 0
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/PURGE" $R1
  ${IfNot} ${Errors}
    StrCpy $PurgeData 1
  ${EndIf}
FunctionEnd

Function un.DataPage
  !insertmacro MUI_HEADER_TEXT "$(UnTitle)" "$(UnSubtitle)"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 64u "$(UnText)"
  Pop $1
  ${NSD_CreateFirstRadioButton} 0 72u 100% 14u "$(UnKeep)"
  Pop $KeepRadio
  ${NSD_CreateAdditionalRadioButton} 0 90u 100% 14u "$(UnPurge)"
  Pop $1
  ${If} $PurgeData == 1
    ${NSD_Check} $1
  ${Else}
    ${NSD_Check} $KeepRadio
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function un.DataLeave
  ${NSD_GetState} $KeepRadio $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $PurgeData 0
  ${Else}
    StrCpy $PurgeData 1
  ${EndIf}
FunctionEnd

Section "Uninstall"
  SetOutPath "$TEMP"
  DetailPrint "$(UnStepStop)"
  Call un.StopKira
  Call un.EnsureClosed
  SetOutPath "$TEMP"

  DetailPrint "$(UnStepRemove)"
  ; Only the entry of bin\ leaves the user's PATH, while Kira's Python is still there.
  ${If} ${FileExists} "$INSTDIR\runtime\Scripts\pythonw.exe"
  ${AndIf} ${FileExists} "$INSTDIR\app\kira_setup.py"
    ExecWait '"$INSTDIR\runtime\Scripts\pythonw.exe" -I "$INSTDIR\app\kira_setup.py" path-remove "$INSTDIR\bin" "${ENVIRONMENT_KEY}"' $0
    SetDetailsPrint listonly
    DetailPrint "path-remove: $0"
    SetDetailsPrint both
  ${EndIf}
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\runtime.new"
  RMDir /r "$INSTDIR\runtime.old"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\app.new"
  RMDir /r "$INSTDIR\app.old"
  RMDir /r "$INSTDIR\venv"
  RMDir /r "\\?\$INSTDIR\venv"
  RMDir /r "$INSTDIR\licenses"
  RMDir /r "$INSTDIR\tools"
  Delete "$INSTDIR\launch_kira.pyw"
  Delete "$INSTDIR\kira.ico"
  Delete "$INSTDIR\kira.cmd"
  Delete "$INSTDIR\kira-desktop.cmd"
  Delete "$INSTDIR\Kira Desktop (Console).cmd"
  Delete "$INSTDIR\bin\kira.cmd"
  Delete "$INSTDIR\bin\kira-desktop.cmd"
  RMDir "$INSTDIR\bin"
  Delete "$INSTDIR\requirements.lock.txt"
  Delete "$INSTDIR\edition"
  Delete "$INSTDIR\Kira Desktop.vbs"
  Delete "$INSTDIR\setup_windows_env.py"
  Delete "$INSTDIR\${UNINSTALLER}"
  ; Only an empty folder is removed: nothing the user put there is deleted.
  RMDir "$INSTDIR"

  Delete "${STARTMENU_DIR}\Kira Terminal.lnk"
!if "${EDITION}" == "desktop"
  Delete "${DESKTOP_DIR}\Kira Desktop.lnk"
  Delete "${STARTMENU_DIR}\Kira Desktop.lnk"
  Delete "${PINNED}\Kira Desktop.lnk"
!endif
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  DeleteRegKey HKCU "${SETTINGS_KEY}"
!if "${EDITION}" == "desktop"
  ; «Avvia Kira all'accensione»: the value Kira wrote in the current user's Run key.
  DeleteRegValue HKCU "${RUN_KEY}" "Kira Desktop"
!endif

  ${If} $PurgeData == 1
    RMDir /r "${DATA_DIR}"
  ${Else}
    DetailPrint "$(UnDataKept)"
  ${EndIf}
SectionEnd
