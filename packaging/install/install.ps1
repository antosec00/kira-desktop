# Kira: the installation with one command, on Windows 10 and 11 (64-bit, x64).
#
#   irm https://kiradesktop.com/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) -Desktop
#
# This file is a template: scripts/build_install_scripts.py writes into it the version and the
# installers' checksums and sizes, and the release workflow publishes the result next to the
# installers (it is in the signed SHA256SUMS too). The published file is plain ASCII: the texts
# below carry their other characters as \uXXXX, so PowerShell 5.1 reads them right however the
# file arrives.
#
# What it does, in order: checks the system before downloading anything; asks which edition to
# install only when there is a console to answer in, Kira is not installed and no option chose
# it; downloads the installer of this release's tag into a private temporary folder; checks its
# SHA-256 against the checksum written here (Get-FileHash); runs it for the current user only,
# silently (/S), without administrator rights. With Kira already installed it keeps that edition
# and updates it: in a console and without -Yes it passes to `kira update` (from the version that
# has it), otherwise it updates it itself the same way. It sends no data anywhere: it only
# downloads from GitHub. It never closes the PowerShell window it runs in.
#
# The whole script is one script block, run with the options it was given (@args): with
# irm | iex nothing of it stays in the person's session, neither functions nor variables (their
# $Yes or $Help keep their values), and the TLS setting it may widen goes back as it was.
& {
param(
  [switch]$Terminal,
  [switch]$Desktop,
  [switch]$Yes,
  [switch]$Help
)

$KiraVersion = '@VERSION@'
$KiraRepository = '@REPOSITORY@'
# One line per installer: name, SHA-256, size in bytes.
$KiraFiles = @'
@FILES@
'@
# The first version whose `kira-desktop stop-service --update` refuses under an open window.
$KiraStopForUpdate = '0.48.0'
# The first version with `kira update`.
$KiraHasUpdate = '0.47.0'

# ------------------------------------------------------------------------------------ texts
# Every character beyond ASCII is in this table only, and no text here holds a backslash
# (the published file writes them as \uXXXX, read back with [regex]::Unescape).
function Get-KiraTexts {
  $it = @{
    usage = "Installa Kira {0} su Windows 10 o 11 (64 bit), solo per il tuo utente.`n`nUso:  & ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) [opzioni]`n`n  -Terminal   Kira Terminal: solo il terminale (è la scelta di serie)`n  -Desktop    Kira Desktop: la finestra e il terminale`n  -Yes        risponde sì alle domande (non salta mai la verifica)`n  -Help       questo aiuto`n`nCon Kira già installata tiene la tua edizione e la aggiorna: in una console passa a «kira update» (dalla 0.47.0); senza console o con -Yes la aggiorna lo script, con la stessa verifica."
    two_editions = 'Scegli -Terminal oppure -Desktop, non tutte e due.'
    bad_option = 'Opzione non valida: {0}. Le opzioni sono -Terminal, -Desktop, -Yes e -Help, senza valori (vedi -Help).'
    template = "Questo è lo stampo dello script, senza versione né impronte: usa quello della release."
    bad_test_server = 'KIRA_INSTALL_TEST_SERVER accetta solo http://127.0.0.1:PORTA (prove sul proprio computer).'
    unsupported_arch = "Kira per Windows c'è solo per processori x64; questo computer è {0}."
    unsupported_32 = 'Kira richiede Windows 10 o 11 a 64 bit; questo è Windows a 32 bit.'
    unsupported_old = 'Kira richiede Windows 10 o 11 a 64 bit; questo è {0}.'
    question = 'Quale edizione installo?'
    question_text = 'Kira Terminal: solo il terminale ({0}). Kira Desktop: la finestra e il terminale ({1}).'
    choice_terminal = 'Solo il terminale'
    choice_desktop = 'La finestra e il terminale'
    downloading = 'Scarico {0}'
    download_start = 'Scarico {0}…'
    downloaded = 'Scaricato {0} ({1})'
    download_failed = 'Scaricamento non riuscito: {0} non è arrivato.'
    download_hint = 'Ho cancellato il file a metà. Riprova quando la rete funziona.'
    download_retry = 'Riprova quando la rete funziona.'
    disk_failed = 'Non riesco a scrivere {0} in {1}: probabilmente lo spazio sul disco è finito.'
    disk_hint = 'Ho cancellato il file a metà. Libera spazio e riprova.'
    disk_retry = 'Libera spazio e riprova.'
    verified = 'Impronta verificata'
    bad_checksum = "L'impronta del file scaricato non corrisponde: non installo nulla e ho cancellato il file."
    bad_hint = 'Il file può essere danneggiato o modificato. Se succede di nuovo, scrivi a info@kiradesktop.com.'
    install_in = 'Installo in {0}, solo per il tuo utente.'
    installing = 'Installo…'
    installed = '{0} {1} è installata.'
    installer_cancelled = "L'installazione è stata annullata."
    installer_failed = "L'installazione non è riuscita: se Kira è aperta, chiudila e riprova."
    installer_code = "Il programma di installazione si è fermato (codice {0})."
    installer_refused = "Il programma di installazione non ha sostituito Kira Desktop (codice 3)."
    install_check_failed = "Il programma di installazione ha finito, ma {0} {1} non risulta installata."
    nothing_changed = 'Non ho cambiato nulla.'
    uptodate = '{0} {1} è già installata ed è aggiornata.'
    newer = '{0} {1} è già installata, più recente di questa ({2}).'
    will_update = '{0} {1} è installata: la aggiorno alla {2}.'
    with_kira_update = '{0} {1} è installata: per aggiornarla passo a «kira update».'
    desktop_has_terminal = 'Kira Desktop {0} è già installata e comprende già Kira Terminal: scrivi kira in un terminale.'
    replace_question = 'Vuoi sostituire Kira Desktop con la sola Kira Terminal? La finestra di Kira non ci sarà più; progetti, chat, impostazioni e accessi restano dove sono.'
    replace_yes = 'Sostituisci Kira Desktop con Kira Terminal'
    yes_label = '&Sì'
    replace_no = 'Lascia Kira Desktop'
    replace_needs_yes = 'Senza una console non posso chiederti se sostituire Kira Desktop: se è quello che vuoi, aggiungi -Yes.'
    replaces_terminal = 'Kira Desktop prende il posto di Kira Terminal e la comprende: progetti, chat, impostazioni e accessi restano dove sono.'
    window_open_update = "Kira Desktop è aperta (finestra o icona vicino all'orologio): aggiornala dalla finestra (Impostazioni → Dati locali → Aggiornamenti), oppure chiudila e riprova."
    window_open = "Kira Desktop è aperta (finestra o icona vicino all'orologio): chiudila e riprova."
    terminal_open = 'Kira è aperta in un terminale: chiudila (scrivi /esci) e riprova.'
    busy = 'Kira sta lavorando: riprova quando ha finito.'
    updating = 'Kira si sta aggiornando: riprova tra poco.'
    not_stopped = 'Il servizio di Kira non si è fermato: chiudi Kira e riprova.'
    start_terminal = 'Scrivi {0} per iniziare.'
    start_desktop = 'Apri Kira Desktop dal menu Start, oppure scrivi {0}.'
    ready = '{0} {1} è pronta.'
    c_window = 'per aprire la finestra'
    c_start = 'per iniziare'
    c_update = 'per aggiornarla'
    c_help = 'tutti i comandi'
    count_line = "Quando cerca gli aggiornamenti (all'avvio e ogni giorno) Kira Desktop invia statistiche anonime di versione (un identificativo casuale, la versione, il sistema e il tipo di installazione): le spegni in Impostazioni → Dati locali → Aggiornamenti → «Statistiche anonime di versione»."
    new_window = "Hai lanciato lo script come file: in questa finestra kira non c'è ancora. Apri una nuova finestra di PowerShell."
    interrupted = 'Interrotto: ho cancellato il file scaricato.'
    interrupted_running = 'Interrotto: il programma di installazione era già partito e finisce da solo. In una nuova finestra di PowerShell «kira --version» dice quale versione è installata.'
    unexpected = 'Errore imprevisto: {0}'
    unexpected_changed = 'Il programma di installazione era già partito: in una nuova finestra di PowerShell «kira --version» dice quale versione è installata.'
  }
  $en = @{
    usage = "Installs Kira {0} on 64-bit Windows 10 or 11, for your user only.`n`nUsage:  & ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) [options]`n`n  -Terminal   Kira Terminal: the terminal only (the default)`n  -Desktop    Kira Desktop: the window and the terminal`n  -Yes        answers yes to the questions (never skips the verification)`n  -Help       this help`n`nWith Kira already installed it keeps your edition and updates it: in a console it passes to ""kira update"" (from 0.47.0); without a console or with -Yes the script updates it, with the same verification."
    two_editions = 'Choose -Terminal or -Desktop, not both.'
    bad_option = 'Not a valid option: {0}. The options are -Terminal, -Desktop, -Yes and -Help, without values (see -Help).'
    template = 'This is the template of the script, without version or checksums: use the one of the release.'
    bad_test_server = 'KIRA_INSTALL_TEST_SERVER only accepts http://127.0.0.1:PORT (tests on your own computer).'
    unsupported_arch = 'Kira for Windows is only for x64 processors; this computer is {0}.'
    unsupported_32 = 'Kira needs 64-bit Windows 10 or 11; this is 32-bit Windows.'
    unsupported_old = 'Kira needs 64-bit Windows 10 or 11; this is {0}.'
    question = 'Which edition should I install?'
    question_text = 'Kira Terminal: the terminal only ({0}). Kira Desktop: the window and the terminal ({1}).'
    choice_terminal = 'The terminal only'
    choice_desktop = 'The window and the terminal'
    downloading = 'Downloading {0}'
    download_start = 'Downloading {0}…'
    downloaded = 'Downloaded {0} ({1})'
    download_failed = 'Download failed: {0} did not arrive.'
    download_hint = 'I deleted the partial file. Try again when the network works.'
    download_retry = 'Try again when the network works.'
    disk_failed = 'I cannot write {0} in {1}: the disk is probably full.'
    disk_hint = 'I deleted the partial file. Free some space and try again.'
    disk_retry = 'Free some space and try again.'
    verified = 'Checksum verified'
    bad_checksum = "The downloaded file's checksum does not match: I install nothing and deleted the file."
    bad_hint = 'The file may be damaged or altered. If it happens again, write to info@kiradesktop.com.'
    install_in = 'Installing in {0}, for your user only.'
    installing = 'Installing…'
    installed = '{0} {1} is installed.'
    installer_cancelled = 'The installation was cancelled.'
    installer_failed = 'The installation failed: if Kira is open, close it and try again.'
    installer_code = 'The installer stopped (code {0}).'
    installer_refused = 'The installer did not replace Kira Desktop (code 3).'
    install_check_failed = 'The installer finished, but {0} {1} is not installed.'
    nothing_changed = 'Nothing was changed.'
    uptodate = '{0} {1} is already installed and up to date.'
    newer = '{0} {1} is already installed, newer than this one ({2}).'
    will_update = '{0} {1} is installed: updating it to {2}.'
    with_kira_update = '{0} {1} is installed: passing to "kira update" to update it.'
    desktop_has_terminal = 'Kira Desktop {0} is already installed and already comprises Kira Terminal: type kira in a terminal.'
    replace_question = "Do you want to replace Kira Desktop with Kira Terminal alone? Kira's window will be gone; projects, chats, settings and sign-ins stay where they are."
    replace_yes = 'Replace Kira Desktop with Kira Terminal'
    yes_label = '&Yes'
    replace_no = 'Keep Kira Desktop'
    replace_needs_yes = 'Without a console I cannot ask whether to replace Kira Desktop: if that is what you want, add -Yes.'
    replaces_terminal = 'Kira Desktop takes the place of Kira Terminal and comprises it: projects, chats, settings and sign-ins stay where they are.'
    window_open_update = 'Kira Desktop is open (window or icon by the clock): update it from its window (Settings → Local data → Updates), or close it and try again.'
    window_open = 'Kira Desktop is open (window or icon by the clock): close it and try again.'
    terminal_open = 'Kira is open in a terminal: close it (type /exit) and try again.'
    busy = 'Kira is working: try again when it has finished.'
    updating = 'Kira is updating: try again shortly.'
    not_stopped = "Kira's service did not stop: close Kira and try again."
    start_terminal = 'Type {0} to start.'
    start_desktop = 'Open Kira Desktop from the Start menu, or type {0}.'
    ready = '{0} {1} is ready.'
    c_window = 'to open the window'
    c_start = 'to start'
    c_update = 'to update it'
    c_help = 'every command'
    count_line = 'When it checks for updates (at start and every day) Kira Desktop sends anonymous version statistics (a random identifier, the version, the system and the installation type): turn them off in Settings → Local data → Updates → "Anonymous version statistics".'
    new_window = 'The script ran as a file: kira is not in this window yet. Open a new PowerShell window.'
    interrupted = 'Interrupted: I deleted the downloaded file.'
    interrupted_running = 'Interrupted: the installer had already started and finishes on its own. In a new PowerShell window "kira --version" says which version is installed.'
    unexpected = 'Unexpected error: {0}'
    unexpected_changed = 'The installer had already started: in a new PowerShell window "kira --version" says which version is installed.'
  }
  if ((Get-UICulture).TwoLetterISOLanguageName -eq 'it') { return $it }
  return $en
}
# ------------------------------------------------------------------------------- end of texts

# What the script keeps while it runs: in this script block's scope, gone when it ends.
$Kira = @{
  Texts = $null; Color = $false; Modern = $false; Live = $false; Ok = ''; Err = ''; Box = @(); Bar = ''
  Dot = ''; Spin = @(); Changed = $false; Done = $false; AsFile = $false; WriteFailed = $false
}

function Get-KiraText([string]$Key, [object[]]$Values = @()) {
  $text = [regex]::Unescape($Kira.Texts[$Key])
  if ($Values.Count -gt 0) { return ($text -f $Values) }
  return $text
}

function Initialize-KiraLook {
  $Kira.Color = -not $env:NO_COLOR -and -not [Console]::IsOutputRedirected
  # Windows Terminal draws every sign; the classic console the ones of its fonts.
  $Kira.Modern = [bool]$env:WT_SESSION
  if ($Kira.Modern) {
    $Kira.Ok = [string][char]0x2713; $Kira.Err = [string][char]0x2717
    $Kira.Box = @([char]0x256D, [char]0x256E, [char]0x2570, [char]0x256F, [char]0x2500, [char]0x2502)
    $Kira.Bar = [string][char]0x2501
  } else {
    $Kira.Ok = [string][char]0x221A; $Kira.Err = [string][char]0x00D7
    $Kira.Box = @([char]0x250C, [char]0x2510, [char]0x2514, [char]0x2518, [char]0x2500, [char]0x2502)
    $Kira.Bar = '#'
  }
  $Kira.Dot = [string][char]0x00B7
  $Kira.Spin = @(0x280B, 0x2819, 0x2839, 0x2838, 0x283C, 0x2834, 0x2826, 0x2827, 0x2807, 0x280F) |
    ForEach-Object { [string][char]$_ }
  # A live line (progress, spinner) only in Windows Terminal with colours.
  $Kira.Live = $Kira.Color -and $Kira.Modern
}

function Write-KiraLine([string]$Text, [string]$Color = '') {
  if ($Color -and $Kira.Color) { Write-Host $Text -ForegroundColor $Color } else { Write-Host $Text }
}

function Write-KiraPart([string]$Text, [string]$Color = '') {
  if ($Color -and $Kira.Color) { Write-Host $Text -ForegroundColor $Color -NoNewline }
  else { Write-Host $Text -NoNewline }
}

function Write-KiraOk([string]$Text) {
  Write-KiraPart ($Kira.Ok + ' ') 'Green'
  Write-KiraLine $Text
}

# A red line, the reason, and (unless -Changed) that nothing was changed; the caller returns 1.
function Write-KiraFail([string[]]$Lines, [switch]$Changed) {
  Write-KiraLine ($Kira.Err + ' ' + $Lines[0]) 'Red'
  foreach ($line in ($Lines | Select-Object -Skip 1)) { Write-KiraLine ('  ' + $line) }
  if (-not $Changed) { Write-KiraLine ('  ' + (Get-KiraText 'nothing_changed')) 'DarkGray' }
}

function Get-KiraProduct([string]$Edition) {
  if ($Edition -eq 'desktop') { return 'Kira Desktop' }
  return 'Kira Terminal'
}

function Get-KiraSize([long]$Bytes) {
  $culture = [Globalization.CultureInfo]::InvariantCulture
  if ((Get-UICulture).TwoLetterISOLanguageName -eq 'it') { $culture = [Globalization.CultureInfo]'it-IT' }
  return ([double]$Bytes / 1000000).ToString('0.0', $culture) + ' MB'
}

# -1, 0 or 1: how version A compares to version B. The numbers count first; then a version with a
# suffix (0.48.0-rc1, 0.48.0~rc1) is a pre-release, older than the same numbers without one.
function Compare-KiraVersion([string]$A, [string]$B) {
  $partA = [regex]::Match($A, '^([0-9.]*)(.*)$')
  $partB = [regex]::Match($B, '^([0-9.]*)(.*)$')
  $left = @($partA.Groups[1].Value.Split('.') | Where-Object { $_ } | ForEach-Object { [long]$_ })
  $right = @($partB.Groups[1].Value.Split('.') | Where-Object { $_ } | ForEach-Object { [long]$_ })
  for ($i = 0; $i -lt [Math]::Max($left.Count, $right.Count); $i++) {
    $x = 0; $y = 0
    if ($i -lt $left.Count) { $x = $left[$i] }
    if ($i -lt $right.Count) { $y = $right[$i] }
    if ($x -lt $y) { return -1 }
    if ($x -gt $y) { return 1 }
  }
  $suffixA = $partA.Groups[2].Value
  $suffixB = $partB.Groups[2].Value
  if ($suffixA -eq $suffixB) { return 0 }
  if (-not $suffixA) { return 1 }
  if (-not $suffixB) { return -1 }
  return [Math]::Sign([string]::CompareOrdinal($suffixA, $suffixB))
}

function Get-KiraFile([string]$Name) {
  foreach ($line in ($KiraFiles -split "`r?`n")) {
    $fields = $line.Trim() -split '\s+'
    if ($fields.Count -eq 3 -and $fields[0] -eq $Name) {
      return @{ Name = $fields[0]; Sha256 = $fields[1].ToLowerInvariant(); Size = [long]$fields[2] }
    }
  }
  return $null
}

# A text as the person may show it to others (a path, an error's message): $env:TEMP,
# $env:LOCALAPPDATA and $env:USERPROFILE instead of the folders with the user's name.
function Get-KiraShownPath([string]$Path) {
  $folders = @(
    @('$env:TEMP', ([IO.Path]::GetTempPath().TrimEnd('\', '/'))),
    @('$env:LOCALAPPDATA', [Environment]::GetFolderPath('LocalApplicationData')),
    @('$env:USERPROFILE', [Environment]::GetFolderPath('UserProfile')))
  foreach ($pair in $folders) {
    if ($pair[1].Length -lt 4) { continue }  # never a whole drive or a root
    # The whole folder only, not the start of a longer name (Temp, not Templates, nome, not
    # nome.bak); also at the end of a sentence (nome. or nome),).
    $Path = [regex]::Replace($Path, [regex]::Escape($pair[1]) + '(?=$|[\\/\s"'']|[.,;:!?)]+(?:$|[\s"'']))',
      $pair[0].Replace('$', '$$'), 'IgnoreCase')
  }
  return $Path
}

# ------------------------------------------------------------------------------ the checks

function Test-KiraInteractive {
  if (-not [Environment]::UserInteractive) { return $false }
  if ([Console]::IsInputRedirected) { return $false }
  foreach ($argument in [Environment]::GetCommandLineArgs()) {
    if ($argument -match '^-noni') { return $false }  # -NonInteractive
  }
  return $true
}

function Get-KiraSource {
  $base = "https://github.com/$KiraRepository/releases/download/v$KiraVersion"
  $test = [Environment]::GetEnvironmentVariable('KIRA_INSTALL_TEST_SERVER')
  if ($null -ne $test) {
    if ($test -notmatch '^http://127\.0\.0\.1:([1-9][0-9]{0,4})$' -or [int]$Matches[1] -gt 65535) { return $null }
    return @{ Base = "$test/$KiraRepository/releases/download/v$KiraVersion"; Test = $true }
  }
  return @{ Base = $base; Test = $false }
}

# '' when this Windows can run Kira, else why not.
function Test-KiraSystem([bool]$TestServer) {
  $arch = $env:PROCESSOR_ARCHITEW6432
  if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
  try {
    # Windows on ARM runs x64 programs too: the system's own processor is what counts.
    if ([string][System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq 'Arm64') { $arch = 'ARM64' }
  } catch { }
  $is64 = [Environment]::Is64BitOperatingSystem
  if ($TestServer -and $env:KIRA_INSTALL_TEST_ARCH) {  # the tests simulate other processors
    $arch = $env:KIRA_INSTALL_TEST_ARCH
    $is64 = $arch -ne 'x86'
  }
  if (-not $is64) { return (Get-KiraText 'unsupported_32') }
  if ($arch -ne 'AMD64') { return (Get-KiraText 'unsupported_arch' @($arch)) }
  if ([Environment]::OSVersion.Version.Major -lt 10) {
    return (Get-KiraText 'unsupported_old' @([Environment]::OSVersion.VersionString))
  }
  return ''
}

function Get-KiraSystemName {
  $name = 'Windows'
  try {
    $caption = (Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop).Caption
    if ($caption) { $name = ($caption -replace '^Microsoft\s+', '').Trim() }
  } catch { }
  return "$name $($Kira.Dot) x64"
}

# ---------------------------------------------------------------------- what is installed

function Get-KiraInstalled {
  foreach ($edition in @('desktop', 'terminal')) {
    $key = if ($edition -eq 'desktop') { 'KiraDesktop' } else { 'KiraTerminal' }
    $path = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$key"
    $entry = Get-ItemProperty -Path $path -ErrorAction SilentlyContinue
    if ($entry -and $entry.DisplayVersion -and $entry.InstallLocation) {
      return @{ Edition = $edition; Version = [string]$entry.DisplayVersion; Folder = [string]$entry.InstallLocation }
    }
  }
  return $null
}

# The folder of the profile's state, where Kira finds it (kira.domain.paths on Windows).
function Get-KiraStateFolder {
  if ($env:KIRA_HOME) { return (Join-Path $env:KIRA_HOME 'state') }
  if ($env:XDG_CONFIG_HOME -or $env:XDG_DATA_HOME -or $env:XDG_STATE_HOME -or $env:XDG_RUNTIME_DIR) {
    $base = $env:XDG_STATE_HOME
    if (-not $base) { $base = Join-Path $HOME '.local\state' }
    return (Join-Path $base 'kira')
  }
  $local = $env:LOCALAPPDATA
  if (-not $local) { $local = Join-Path $HOME 'AppData\Local' }
  return (Join-Path $local 'Kira\state')
}

# Whether an update holds the profile, as kira.domain.updating says: its mark (updating.json),
# written by `kira update` or by the window, names a process that still runs (the same identifier
# and start time) and is younger than 30 minutes. Meanwhile Kira is closed: no process shows it.
function Test-KiraMarkHeld {
  $mark = Join-Path (Get-KiraStateFolder) 'updating.json'
  # Usually there is no mark: Test-Path first, because a Get-Item that fails leaves a
  # "TerminatingError" line in PowerShell's transcripts (Start-Transcript) even when caught.
  if (-not (Test-Path -LiteralPath $mark -PathType Leaf)) { return $false }
  try {
    $item = Get-Item -LiteralPath $mark -Force -ErrorAction Stop
    if ($item.PSIsContainer -or $item.Length -gt 1024) { return $false }
    $record = [IO.File]::ReadAllText($mark) | ConvertFrom-Json -ErrorAction Stop
    $holder = [int]$record.pid
    $started = [string]$record.started
    $age = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - [double]$record.at
  } catch { return $false }
  if (-not $started -or $holder -le 0 -or $age -lt 0 -or $age -ge 1800) { return $false }
  $process = Get-Process -Id $holder -ErrorAction SilentlyContinue
  if (-not $process) { return $false }
  try { $ticks = [string]$process.StartTime.ToFileTime() } catch { return $true }  # unreadable: it may hold it
  return ($ticks -eq $started)
}

# The installed Kira from its processes and its profile: 'updating' (an installer of Kira runs,
# or an update holds the profile), 'window', 'terminal' or ''. Every program of Kira's folder
# counts (python.exe, pythonw.exe, KiraDesktop.exe...) but the service and what the service started:
# `launch_kira.pyw ... service` and `-m kira.service.server` (with -P from 0.46), which the window,
# `kira` and Kira Terminal start and which stays on with nothing open.
function Get-KiraOpen([string]$Folder) {
  $prefix = $Folder.TrimEnd('\') + '\'
  $processes = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue)
  foreach ($process in $processes) {
    # kira update and the window start Kira's installer from the profile (kira-desktop_0.48.0_...),
    # this script from its folder (kira-desktop_windows_amd64_setup.exe).
    if ([string]$process.Name -match '^kira-(desktop|terminal)_.*setup.*\.exe$') { return 'updating' }
  }
  if (Test-KiraMarkHeld) { return 'updating' }
  $ours = @($processes | Where-Object { ([string]$_.ExecutablePath).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
  $service = @{}
  foreach ($process in $ours) {
    $line = [string]$process.CommandLine
    if ($line -match 'launch_kira\.pyw"?\s+(--kira-entry=\S+\s+)?"?service"?(\s|$)' -or
        $line -match '^\s*("[^"]*"|\S+)(\s+-[A-Za-z]+)*\s+-m\s+"?kira\.service\.server"?(\s|$)') {
      $service[[string]$process.ProcessId] = $true
    }
  }
  # What the service started (a helper of its browser, the interpreter a venv's python.exe starts)
  # goes with it: only what started after it, since Windows reuses the identifier of a process that
  # ended (the window whose parent ended may have the service's identifier as its parent's).
  $byId = @{}
  foreach ($process in $processes) { $byId[[string]$process.ProcessId] = $process }
  do {
    $more = $false
    foreach ($process in $processes) {
      $id = [string]$process.ProcessId
      $parent = [string]$process.ParentProcessId
      if (-not $service.ContainsKey($id) -and $service.ContainsKey($parent) -and
          $null -ne $process.CreationDate -and $null -ne $byId[$parent].CreationDate -and
          $process.CreationDate -ge $byId[$parent].CreationDate) {
        $service[$id] = $true
        $more = $true
      }
    }
  } while ($more)
  $kind = ''
  foreach ($process in $ours) {
    $line = [string]$process.CommandLine
    if ($service.ContainsKey([string]$process.ProcessId)) { continue }
    # The commands this script runs itself, right after the launcher (and its entry).
    if ($line -match 'launch_kira\.pyw"?\s+(--kira-entry=\S+\s+)?"?(stop-service|service-stopped)"?(\s|$)') { continue }
    if ($line -match 'kira_setup\.py') { return 'updating' }  # Kira's installer at work
    if ($line -match '--kira-entry=terminal') { if (-not $kind) { $kind = 'terminal' } }
    else { $kind = 'window' }
  }
  return $kind
}

# '' when nothing of the installed Kira is open but its service, else why not.
function Test-KiraClosed($Installed, [string]$Reason) {
  $open = Get-KiraOpen $Installed.Folder
  if ($open -eq 'updating') { return (Get-KiraText 'updating') }
  if ($open -eq 'window') {
    if ($Reason -eq 'update') { return (Get-KiraText 'window_open_update') }
    return (Get-KiraText 'window_open')
  }
  if ($open -eq 'terminal') { return (Get-KiraText 'terminal_open') }
  return ''
}

# Right before the installer: the installed Kira's service stops if it is idle; Kira Desktop
# from the version that knows it stops as `kira update` does, never under an open window.
function Stop-KiraInstalled($Installed, [string]$Reason) {
  $why = Test-KiraClosed $Installed $Reason
  if ($why) { return $why }
  $command = Join-Path $Installed.Folder 'bin\kira.cmd'
  $arguments = @('stop-service')
  if ($Installed.Edition -eq 'desktop') {
    $command = Join-Path $Installed.Folder 'bin\kira-desktop.cmd'
    if ((Compare-KiraVersion $Installed.Version $KiraStopForUpdate) -ge 0) { $arguments += '--update' }
  }
  if (-not (Test-Path -LiteralPath $command)) { return '' }
  # Its JSON on standard error is text here, not an error of this script (Windows PowerShell 5.1).
  $ErrorActionPreference = 'Continue'
  $output = (& $command @arguments 2>&1 | Out-String)
  if ($LASTEXITCODE -eq 0) { return '' }
  if ($output -match 'WINDOW_OPEN') { return (Get-KiraText 'window_open') }
  if ($output -match 'BUSY') { return (Get-KiraText 'busy') }
  return (Get-KiraText 'not_stopped')
}

# ------------------------------------------------------------------------------ the edition

function Read-KiraEdition {
  $terminal = Get-KiraFile 'kira-terminal_windows_amd64_setup.exe'
  $desktop = Get-KiraFile 'kira-desktop_windows_amd64_setup.exe'
  $choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
    (New-Object System.Management.Automation.Host.ChoiceDescription '&Terminal', (Get-KiraText 'choice_terminal')),
    (New-Object System.Management.Automation.Host.ChoiceDescription '&Desktop', (Get-KiraText 'choice_desktop')))
  $text = Get-KiraText 'question_text' @((Get-KiraSize $terminal.Size), (Get-KiraSize $desktop.Size))
  $answer = $Host.UI.PromptForChoice((Get-KiraText 'question'), $text, $choices, 0)
  Write-Host ''
  if ($answer -eq 1) { return 'desktop' }
  return 'terminal'
}

function Read-KiraReplace {
  $choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
    (New-Object System.Management.Automation.Host.ChoiceDescription (Get-KiraText 'yes_label'), (Get-KiraText 'replace_yes')),
    (New-Object System.Management.Automation.Host.ChoiceDescription '&No', (Get-KiraText 'replace_no')))
  return ($Host.UI.PromptForChoice('', (Get-KiraText 'replace_question'), $choices, 1) -eq 0)
}

function Write-KiraHeader([string]$Edition, [string]$System) {
  Write-KiraPart "$(Get-KiraProduct $Edition) $KiraVersion" 'DarkYellow'
  Write-KiraLine " $($Kira.Dot) $System" 'DarkGray'
}

function Write-KiraNextSteps([string]$Edition) {
  $command = 'kira'
  $key = 'start_terminal'
  if ($Edition -eq 'desktop') { $command = 'kira-desktop'; $key = 'start_desktop' }
  $parts = (Get-KiraText $key @("`0")) -split "`0"
  Write-KiraPart $parts[0]
  Write-KiraPart $command 'DarkYellow'
  Write-KiraLine $parts[1]
}

# --------------------------------------------------------------- download and verification

# Downloads $Url into $Target. An error while writing the file (a full disk) sets
# $Kira.WriteFailed: the caller then does not blame the network.
function Save-KiraFile([string]$Url, [string]$Target, $File, [bool]$TestServer) {
  $label = Get-KiraText 'downloading' @($File.Name)
  if (-not $Kira.Live) { Write-KiraLine (Get-KiraText 'download_start' @($File.Name)) }
  $request = [System.Net.HttpWebRequest]::Create($Url)
  $request.UserAgent = 'kira-install'
  $request.Timeout = 60000
  $request.ReadWriteTimeout = 60000
  $response = $request.GetResponse()
  try {
    $scheme = $response.ResponseUri.Scheme
    if (-not $TestServer -and $scheme -ne 'https') { throw "Not https: $scheme" }
    $stream = $response.GetResponseStream()
    try { $out = [System.IO.File]::Create($Target) } catch { $Kira.WriteFailed = $true; throw }
    try {
      $buffer = New-Object byte[] 262144
      $done = [long]0
      $shown = [Diagnostics.Stopwatch]::StartNew()
      while (($read = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
        try { $out.Write($buffer, 0, $read) } catch { $Kira.WriteFailed = $true; throw }
        $done += $read
        if ($Kira.Live -and $shown.ElapsedMilliseconds -ge 200) {
          $shown.Restart()
          $width = 24
          $filled = [int][Math]::Min($width, [Math]::Floor($width * $done / [Math]::Max(1, $File.Size)))
          Write-Host ("`r$label  ") -NoNewline
          Write-Host ($Kira.Bar * $filled) -ForegroundColor DarkYellow -NoNewline
          Write-Host ($Kira.Bar * ($width - $filled)) -ForegroundColor DarkGray -NoNewline
          Write-Host ("  $(Get-KiraSize $done) / $(Get-KiraSize $File.Size)") -ForegroundColor DarkGray -NoNewline
        }
      }
    } finally {
      try { $out.Dispose() } catch { $Kira.WriteFailed = $true; throw }  # it writes what is left
      $stream.Dispose()
    }
  } finally {
    $response.Close()
  }
  if ($Kira.Live) { Write-Host ("`r" + (' ' * ([Console]::WindowWidth - 1)) + "`r") -NoNewline }
}

function Test-KiraChecksum([string]$Path, $File) {
  $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
  return ($actual -eq $File.Sha256)
}

# --------------------------------------------------------------------------------- install

function Invoke-KiraInstaller([string]$Path, [string[]]$Arguments) {
  $process = Start-Process -FilePath $Path -ArgumentList $Arguments -PassThru
  $Kira.Changed = $true  # from here the installer may change Kira, whatever happens to this script
  $null = $process.Handle  # keeps the exit code readable once it has ended
  $label = Get-KiraText 'installing'
  if ($Kira.Live) {
    $tick = 0
    while (-not $process.HasExited) {
      $seconds = [int][Math]::Floor($tick / 10)
      Write-Host ("`r" + $Kira.Spin[$tick % 10] + ' ') -ForegroundColor DarkYellow -NoNewline
      Write-Host $label -NoNewline
      if ($seconds -gt 0) { Write-Host "  $seconds s" -ForegroundColor DarkGray -NoNewline }
      Start-Sleep -Milliseconds 100
      $tick++
    }
    Write-Host ("`r" + (' ' * ([Console]::WindowWidth - 1)) + "`r") -NoNewline
  } else {
    Write-KiraLine $label
  }
  $process.WaitForExit()
  return $process.ExitCode
}

function Write-KiraFinish([string]$Edition) {
  $box = $Kira.Box
  Write-KiraOk (Get-KiraText 'installed' @((Get-KiraProduct $Edition), $KiraVersion))
  Write-Host ''
  $title = Get-KiraText 'ready' @((Get-KiraProduct $Edition), $KiraVersion)
  $inner = [Math]::Max($title.Length + 2, 44)
  $rows = @()
  if ($Edition -eq 'desktop') { $rows += , @('kira-desktop', (Get-KiraText 'c_window')) }
  $rows += , @('kira', (Get-KiraText 'c_start'))
  $rows += , @('kira update', (Get-KiraText 'c_update'))
  $rows += , @('kira --help', (Get-KiraText 'c_help'))
  Write-KiraLine ('  ' + $box[0] + ([string]$box[4] * $inner) + $box[1]) 'DarkYellow'
  Write-KiraPart ('  ' + $box[5] + ' ') 'DarkYellow'
  Write-KiraPart $title.PadRight($inner - 1) 'White'
  Write-KiraLine ([string]$box[5]) 'DarkYellow'
  foreach ($row in $rows) {
    Write-KiraPart ('  ' + $box[5] + '   ') 'DarkYellow'
    Write-KiraPart $row[0].PadRight(15) 'DarkYellow'
    Write-KiraPart $row[1].PadRight($inner - 18)
    Write-KiraLine ([string]$box[5]) 'DarkYellow'
  }
  Write-KiraLine ('  ' + $box[2] + ([string]$box[4] * $inner) + $box[3]) 'DarkYellow'
  # Run as a file, the PATH with Kira's bin is the one of that powershell process only.
  if ($Kira.AsFile) { Write-KiraLine ('  ' + (Get-KiraText 'new_window')) 'DarkYellow' }
  if ($Edition -eq 'desktop') { Write-KiraLine ('  ' + (Get-KiraText 'count_line')) 'DarkGray' }
}

# ------------------------------------------------------------------------------------ main

function Install-Kira([bool]$WantTerminal, [bool]$WantDesktop, [bool]$AnswerYes, [bool]$ShowHelp, [object[]]$Unknown) {
  $ErrorActionPreference = 'Stop'
  $ProgressPreference = 'SilentlyContinue'
  # A word that is not an option (-Destkop), or a value given to one (-Desktop:$false): never a
  # guess, as install.sh. Each option is a switch, present or not.
  if ($Unknown.Count -gt 0) {
    Write-KiraFail @((Get-KiraText 'bad_option' @(($Unknown | ForEach-Object { [string]$_ }) -join ' ')))
    return 2
  }
  if ($ShowHelp) { Write-KiraLine (Get-KiraText 'usage' @($KiraVersion)); return 0 }
  if ($WantTerminal -and $WantDesktop) { Write-KiraFail @((Get-KiraText 'two_editions')); return 2 }
  if (($KiraVersion + $KiraRepository + $KiraFiles).Contains('@')) {
    Write-KiraFail @((Get-KiraText 'template')); return 1
  }
  $source = Get-KiraSource
  if ($null -eq $source) { Write-KiraFail @((Get-KiraText 'bad_test_server')); return 1 }
  $why = Test-KiraSystem $source.Test
  if ($why) { Write-KiraFail @($why); return 1 }
  # GitHub accepts TLS 1.2 or newer; Windows PowerShell 5.1 may not offer it by default. With
  # SystemDefault Windows chooses (and offers 1.2); otherwise 1.2 is added. Put back at the end.
  $protocol = [Net.ServicePointManager]::SecurityProtocol
  if ($protocol -ne [Net.SecurityProtocolType]::SystemDefault) {
    [Net.ServicePointManager]::SecurityProtocol = $protocol -bor [Net.SecurityProtocolType]::Tls12
  }
  $interactive = Test-KiraInteractive
  $installed = Get-KiraInstalled
  $option = ''
  if ($WantTerminal) { $option = 'terminal' }
  if ($WantDesktop) { $option = 'desktop' }
  if ($option) { $edition = $option }
  elseif ($installed) { $edition = $installed.Edition }
  elseif ($interactive) { $edition = Read-KiraEdition }
  else { $edition = 'terminal' }
  $system = Get-KiraSystemName
  $product = Get-KiraProduct $edition
  $replacing = ''
  $reason = 'update'
  if ($installed -and $installed.Edition -eq $edition) {
    $order = Compare-KiraVersion $installed.Version $KiraVersion
    if ($order -eq 0) {
      Write-KiraHeader $edition $system
      Write-KiraOk (Get-KiraText 'uptodate' @($product, $KiraVersion))
      Write-KiraLine ('  ' + (Get-KiraText 'nothing_changed')) 'DarkGray'
      Write-KiraNextSteps $edition
      return 0
    }
    if ($order -gt 0) {
      Write-KiraHeader $edition $system
      Write-KiraOk (Get-KiraText 'newer' @($product, $installed.Version, $KiraVersion))
      Write-KiraLine ('  ' + (Get-KiraText 'nothing_changed')) 'DarkGray'
      return 0
    }
    # `kira update` asks before it installs and, without a console, only says what to run: so
    # only in a console and without -Yes; otherwise the script updates Kira itself.
    if ((Compare-KiraVersion $installed.Version $KiraHasUpdate) -ge 0 -and $interactive -and -not $AnswerYes -and
        -not [Console]::IsOutputRedirected) {
      $why = Test-KiraClosed $installed 'update'
      if ($why) { Write-KiraFail @($why); return 1 }
      Write-KiraLine (Get-KiraText 'with_kira_update' @($product, $installed.Version))
      # In this console, so that `kira update` can ask and show the installer.
      $Kira.Changed = $true
      $update = Start-Process -FilePath (Join-Path $installed.Folder 'bin\kira.cmd') -ArgumentList 'update' `
        -NoNewWindow -Wait -PassThru
      return $update.ExitCode
    }
    Write-KiraHeader $edition $system
    Write-KiraLine (Get-KiraText 'will_update' @($product, $installed.Version, $KiraVersion))
  } elseif ($installed) {
    Write-KiraHeader $edition $system
    $reason = 'switch'
    if ($installed.Edition -eq 'desktop') {
      Write-KiraLine (Get-KiraText 'desktop_has_terminal' @($installed.Version))
      if (-not $AnswerYes) {
        if (-not $interactive) { Write-KiraFail @((Get-KiraText 'replace_needs_yes')); return 1 }
        if (-not (Read-KiraReplace)) { Write-KiraLine (Get-KiraText 'nothing_changed') 'DarkGray'; return 0 }
      }
      $replacing = 'desktop'
    } else {
      Write-KiraLine (Get-KiraText 'replaces_terminal')
      $replacing = 'terminal'
    }
  } else {
    Write-KiraHeader $edition $system
  }
  if ($installed) {
    $why = Test-KiraClosed $installed $reason
    if ($why) { Write-KiraFail @($why); return 1 }
  }
  $name = "kira-${edition}_windows_amd64_setup.exe"
  $file = Get-KiraFile $name
  $folder = Join-Path ([IO.Path]::GetTempPath()) ('kira.' + [Guid]::NewGuid().ToString('N').Substring(0, 6))
  $null = New-Item -ItemType Directory -Path $folder
  try {
    $target = Join-Path $folder $name
    try {
      Save-KiraFile "$($source.Base)/$name" $target $file $source.Test
    } catch {
      if ($Kira.Live) { Write-Host '' }
      # "I deleted the partial file" only when some of it had arrived (the folder goes in finally).
      $partial = (Test-Path -LiteralPath $target) -and (Get-Item -LiteralPath $target).Length -gt 0
      if ($Kira.WriteFailed) {
        $hint = if ($partial) { 'disk_hint' } else { 'disk_retry' }
        Write-KiraFail @((Get-KiraText 'disk_failed' @($name, '$env:TEMP')), (Get-KiraText $hint))
      } else {
        $hint = if ($partial) { 'download_hint' } else { 'download_retry' }
        Write-KiraFail @((Get-KiraText 'download_failed' @($name)), (Get-KiraText $hint))
      }
      return 1
    }
    Write-KiraOk (Get-KiraText 'downloaded' @($name, (Get-KiraSize (Get-Item -LiteralPath $target).Length)))
    if (-not (Test-KiraChecksum $target $file)) {
      Write-KiraFail -Changed @((Get-KiraText 'bad_checksum'), (Get-KiraText 'bad_hint'))
      return 1
    }
    Write-KiraOk (Get-KiraText 'verified')
    $destination = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) "Programs\$product"
    Write-KiraLine (Get-KiraText 'install_in' @((Get-KiraShownPath $destination)))
    if ($installed) {
      $why = Stop-KiraInstalled $installed $reason
      if ($why) { Write-KiraFail @($why); return 1 }
    }
    # Right before the installer, the file is still the one verified.
    if (-not (Test-KiraChecksum $target $file)) {
      Write-KiraFail -Changed @((Get-KiraText 'bad_checksum'), (Get-KiraText 'bad_hint'))
      return 1
    }
    $arguments = @('/S')
    if ($replacing -eq 'desktop') { $arguments += '/REPLACEDESKTOP' }
    $code = Invoke-KiraInstaller $target $arguments
    if ($code -ne 0) {
      if ($code -eq 1) { Write-KiraFail @((Get-KiraText 'installer_cancelled')) }
      elseif ($code -eq 2) { Write-KiraFail -Changed @((Get-KiraText 'installer_failed')) }
      # 3: Kira Desktop is there and the installer of Kira Terminal was not told to replace it.
      elseif ($code -eq 3) { Write-KiraFail @((Get-KiraText 'installer_refused')) }
      else { Write-KiraFail -Changed @((Get-KiraText 'installer_code' @($code))) }
      return 1
    }
    $now = Get-KiraInstalled
    if (-not $now -or $now.Edition -ne $edition -or (Compare-KiraVersion $now.Version $KiraVersion) -ne 0) {
      Write-KiraFail -Changed @((Get-KiraText 'install_check_failed' @($product, $KiraVersion)))
      return 1
    }
    # The installer puts bin in the PATH of new consoles; this one gets it too.
    $bin = Join-Path $now.Folder 'bin'
    if (-not (($env:Path -split ';') -contains $bin)) { $env:Path = "$bin;$env:Path" }
    Write-KiraFinish $edition
    return 0
  } finally {
    Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
  }
}

# Run as this file (powershell -File install.ps1), the status is the exit code. With irm | iex, a
# script block or a dot-source the PowerShell window (or the script that runs this) stays.
$KiraCaller = Get-Variable -Name MyInvocation -Scope 1 -ValueOnly
$Kira.AsFile = $KiraCaller.MyCommand.CommandType -eq 'ExternalScript' -and $KiraCaller.InvocationName -ne '.' -and
  ([string]$KiraCaller.MyCommand.ScriptContents).Contains('function Install-Kira(')
$KiraStatus = 1
$KiraProtocol = [Net.ServicePointManager]::SecurityProtocol
try {
  $Kira.Texts = Get-KiraTexts
  Initialize-KiraLook
  $KiraStatus = Install-Kira $Terminal.IsPresent $Desktop.IsPresent $Yes.IsPresent $Help.IsPresent $args
  $Kira.Done = $true
} catch {
  # Something no check foresaw: one line in the person's language, and what changed.
  $Kira.Done = $true
  $KiraStatus = 1
  if ($Kira.Texts) {
    $lines = @((Get-KiraText 'unexpected' @((Get-KiraShownPath $_.Exception.Message))))
    if ($Kira.Changed) { Write-KiraFail -Changed ($lines + @((Get-KiraText 'unexpected_changed'))) }
    else { Write-KiraFail $lines }
  } else {
    Write-Host ('x ' + (Get-KiraShownPath $_.Exception.Message))
  }
} finally {
  [Net.ServicePointManager]::SecurityProtocol = $KiraProtocol
  if (-not $Kira.Done -and $Kira.Texts) {
    # Ctrl+C: the pipeline stops, so straight to the console.
    $key = if ($Kira.Changed) { 'interrupted_running' } else { 'interrupted' }
    [Console]::Error.WriteLine('')
    [Console]::Error.WriteLine((Get-KiraText $key))
  }
}
if ($Kira.AsFile -and $KiraStatus -ne 0) { exit $KiraStatus }
} @args
