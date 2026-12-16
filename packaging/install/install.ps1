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
# and passes to `kira update`. It sends no data anywhere: it only downloads from GitHub. It never
# closes the PowerShell window it runs in. Everything is in functions and the last lines run them.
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
    usage = "Installa Kira {0} su Windows 10 o 11 (64 bit), solo per il tuo utente.`n`nUso:  & ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) [opzioni]`n`n  -Terminal   Kira Terminal: solo il terminale (è la scelta di serie)`n  -Desktop    Kira Desktop: la finestra e il terminale`n  -Yes        risponde sì alle domande (non salta mai la verifica)`n  -Help       questo aiuto`n`nCon Kira già installata tiene la tua edizione e passa a «kira update»."
    two_editions = 'Scegli -Terminal oppure -Desktop, non tutte e due.'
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
    downloaded = 'Scaricato {0} ({1})'
    download_failed = 'Scaricamento non riuscito: {0} non è arrivato.'
    download_hint = 'Ho cancellato il file a metà. Riprova quando la rete funziona.'
    verified = 'Impronta verificata'
    bad_checksum = "L'impronta del file scaricato non corrisponde: non installo nulla e ho cancellato il file."
    bad_hint = 'Il file può essere danneggiato o modificato. Se succede di nuovo, scrivi a info@kiradesktop.com.'
    install_in = 'Installo in {0}, solo per il tuo utente.'
    installing = 'Installo…'
    installed = '{0} {1} è installata.'
    installer_cancelled = "L'installazione è stata annullata."
    installer_failed = "L'installazione non è riuscita: se Kira è aperta, chiudila e riprova."
    installer_code = "Il programma di installazione si è fermato (codice {0})."
    install_check_failed = "Il programma di installazione ha finito, ma {0} {1} non risulta installata."
    nothing_changed = 'Non ho cambiato nulla.'
    uptodate = '{0} {1} è già installata ed è aggiornata.'
    newer = '{0} {1} è già installata, più recente di questa ({2}).'
    will_update = '{0} {1} è installata: la aggiorno alla {2}.'
    with_kira_update = '{0} {1} è installata: la aggiorno con «kira update».'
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
    not_stopped = 'Il servizio di Kira non si è fermato: chiudi Kira e riprova.'
    start_terminal = 'Scrivi {0} per iniziare.'
    start_desktop = 'Apri Kira Desktop dal menu Start, oppure scrivi {0}.'
    ready = '{0} {1} è pronta.'
    c_window = 'per aprire la finestra'
    c_start = 'per iniziare'
    c_update = 'per aggiornarla'
    c_help = 'tutti i comandi'
    count_line = "Kira Desktop può inviare il conteggio anonimo delle installazioni (un identificativo casuale, la versione, il sistema e il tipo di installazione): lo spegni in Impostazioni → Dati locali → Aggiornamenti."
    interrupted = 'Interrotto: ho cancellato il file scaricato.'
  }
  $en = @{
    usage = "Installs Kira {0} on 64-bit Windows 10 or 11, for your user only.`n`nUsage:  & ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) [options]`n`n  -Terminal   Kira Terminal: the terminal only (the default)`n  -Desktop    Kira Desktop: the window and the terminal`n  -Yes        answers yes to the questions (never skips the verification)`n  -Help       this help`n`nWith Kira already installed it keeps your edition and passes to ""kira update""."
    two_editions = 'Choose -Terminal or -Desktop, not both.'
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
    downloaded = 'Downloaded {0} ({1})'
    download_failed = 'Download failed: {0} did not arrive.'
    download_hint = 'I deleted the partial file. Try again when the network works.'
    verified = 'Checksum verified'
    bad_checksum = "The downloaded file's checksum does not match: I install nothing and deleted the file."
    bad_hint = 'The file may be damaged or altered. If it happens again, write to info@kiradesktop.com.'
    install_in = 'Installing in {0}, for your user only.'
    installing = 'Installing…'
    installed = '{0} {1} is installed.'
    installer_cancelled = 'The installation was cancelled.'
    installer_failed = 'The installation failed: if Kira is open, close it and try again.'
    installer_code = 'The installer stopped (code {0}).'
    install_check_failed = 'The installer finished, but {0} {1} is not installed.'
    nothing_changed = 'Nothing was changed.'
    uptodate = '{0} {1} is already installed and up to date.'
    newer = '{0} {1} is already installed, newer than this one ({2}).'
    will_update = '{0} {1} is installed: updating it to {2}.'
    with_kira_update = '{0} {1} is installed: updating it with "kira update".'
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
    not_stopped = "Kira's service did not stop: close Kira and try again."
    start_terminal = 'Type {0} to start.'
    start_desktop = 'Open Kira Desktop from the Start menu, or type {0}.'
    ready = '{0} {1} is ready.'
    c_window = 'to open the window'
    c_start = 'to start'
    c_update = 'to update it'
    c_help = 'every command'
    count_line = 'Kira Desktop can send the anonymous installation count (a random identifier, the version, the system and the installation type): turn it off in Settings → Local data → Updates.'
    interrupted = 'Interrupted: I deleted the downloaded file.'
  }
  if ((Get-UICulture).TwoLetterISOLanguageName -eq 'it') { return $it }
  return $en
}
# ------------------------------------------------------------------------------- end of texts

function Get-KiraText([string]$Key, [object[]]$Values = @()) {
  $text = [regex]::Unescape($script:KiraTexts[$Key])
  if ($Values.Count -gt 0) { return ($text -f $Values) }
  return $text
}

function Initialize-KiraLook {
  $script:KiraColor = -not $env:NO_COLOR -and -not [Console]::IsOutputRedirected
  # Windows Terminal draws every sign; the classic console the ones of its fonts.
  $script:KiraModern = [bool]$env:WT_SESSION
  if ($script:KiraModern) {
    $script:KiraOk = [string][char]0x2713; $script:KiraErr = [string][char]0x2717
    $script:KiraBox = @([char]0x256D, [char]0x256E, [char]0x2570, [char]0x256F, [char]0x2500, [char]0x2502)
    $script:KiraBar = [string][char]0x2501
  } else {
    $script:KiraOk = [string][char]0x221A; $script:KiraErr = [string][char]0x00D7
    $script:KiraBox = @([char]0x250C, [char]0x2510, [char]0x2514, [char]0x2518, [char]0x2500, [char]0x2502)
    $script:KiraBar = '#'
  }
  $script:KiraDot = [string][char]0x00B7
  $script:KiraSpin = @(0x280B, 0x2819, 0x2839, 0x2838, 0x283C, 0x2834, 0x2826, 0x2827, 0x2807, 0x280F) |
    ForEach-Object { [string][char]$_ }
  # A live line (progress, spinner) only in Windows Terminal with colours.
  $script:KiraLive = $script:KiraColor -and $script:KiraModern
}

function Write-KiraLine([string]$Text, [string]$Color = '') {
  if ($Color -and $script:KiraColor) { Write-Host $Text -ForegroundColor $Color } else { Write-Host $Text }
}

function Write-KiraPart([string]$Text, [string]$Color = '') {
  if ($Color -and $script:KiraColor) { Write-Host $Text -ForegroundColor $Color -NoNewline }
  else { Write-Host $Text -NoNewline }
}

function Write-KiraOk([string]$Text) {
  Write-KiraPart ($script:KiraOk + ' ') 'Green'
  Write-KiraLine $Text
}

# A red line, the reason, and (unless -Changed) that nothing was changed; the caller returns 1.
function Write-KiraFail([string[]]$Lines, [switch]$Changed) {
  Write-KiraLine ($script:KiraErr + ' ' + $Lines[0]) 'Red'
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

# -1, 0 or 1: how version A compares to version B.
function Compare-KiraVersion([string]$A, [string]$B) {
  $left = @($A.Split('.') | ForEach-Object { [int]($_ -replace '[^0-9].*$', '') })
  $right = @($B.Split('.') | ForEach-Object { [int]($_ -replace '[^0-9].*$', '') })
  for ($i = 0; $i -lt [Math]::Max($left.Count, $right.Count); $i++) {
    $x = 0; $y = 0
    if ($i -lt $left.Count) { $x = $left[$i] }
    if ($i -lt $right.Count) { $y = $right[$i] }
    if ($x -lt $y) { return -1 }
    if ($x -gt $y) { return 1 }
  }
  return 0
}

function Get-KiraFile([string]$Name) {
  foreach ($line in ($script:KiraFiles -split "`r?`n")) {
    $fields = $line.Trim() -split '\s+'
    if ($fields.Count -eq 3 -and $fields[0] -eq $Name) {
      return @{ Name = $fields[0]; Sha256 = $fields[1].ToLowerInvariant(); Size = [long]$fields[2] }
    }
  }
  return $null
}

# A path as the person may show it to others: $env:LOCALAPPDATA and %TEMP% instead of the user's folder.
function Get-KiraShownPath([string]$Path) {
  $local = [Environment]::GetFolderPath('LocalApplicationData')
  if ($local -and $Path.StartsWith($local, [StringComparison]::OrdinalIgnoreCase)) {
    return '$env:LOCALAPPDATA' + $Path.Substring($local.Length)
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
  return "$name $($script:KiraDot) x64"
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

# Kira's processes other than its service, from the installed folder: 'window', 'terminal' or ''.
function Get-KiraOpen([string]$Folder) {
  $kind = ''
  $prefix = $Folder.TrimEnd('\') + '\'
  $processes = @(Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue)
  foreach ($process in $processes) {
    $path = [string]$process.ExecutablePath
    $line = [string]$process.CommandLine
    if (-not $path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { continue }
    if ($line -match '\s(service|stop-service|service-stopped)(\s|$)') { continue }
    if ($line -match '--kira-entry=terminal') { if (-not $kind) { $kind = 'terminal' } }
    else { $kind = 'window' }
  }
  return $kind
}

# '' when nothing of the installed Kira is open but its service, else why not.
function Test-KiraClosed($Installed, [string]$Reason) {
  $open = Get-KiraOpen $Installed.Folder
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
  Write-KiraLine " $($script:KiraDot) $System" 'DarkGray'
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

function Save-KiraFile([string]$Url, [string]$Target, $File, [bool]$TestServer) {
  $label = Get-KiraText 'downloading' @($File.Name)
  $request = [System.Net.HttpWebRequest]::Create($Url)
  $request.UserAgent = 'kira-install'
  $request.Timeout = 60000
  $request.ReadWriteTimeout = 60000
  $response = $request.GetResponse()
  try {
    $scheme = $response.ResponseUri.Scheme
    if (-not $TestServer -and $scheme -ne 'https') { throw "Not https: $scheme" }
    $stream = $response.GetResponseStream()
    $out = [System.IO.File]::Create($Target)
    try {
      $buffer = New-Object byte[] 262144
      $done = [long]0
      $shown = [Diagnostics.Stopwatch]::StartNew()
      while (($read = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
        $out.Write($buffer, 0, $read)
        $done += $read
        if ($script:KiraLive -and $shown.ElapsedMilliseconds -ge 200) {
          $shown.Restart()
          $width = 24
          $filled = [int][Math]::Min($width, [Math]::Floor($width * $done / [Math]::Max(1, $File.Size)))
          Write-Host ("`r$label  ") -NoNewline
          Write-Host ($script:KiraBar * $filled) -ForegroundColor DarkYellow -NoNewline
          Write-Host ($script:KiraBar * ($width - $filled)) -ForegroundColor DarkGray -NoNewline
          Write-Host ("  $(Get-KiraSize $done) / $(Get-KiraSize $File.Size)") -ForegroundColor DarkGray -NoNewline
        }
      }
    } finally {
      $out.Dispose()
      $stream.Dispose()
    }
  } finally {
    $response.Close()
  }
  if ($script:KiraLive) { Write-Host ("`r" + (' ' * ([Console]::WindowWidth - 1)) + "`r") -NoNewline }
}

function Test-KiraChecksum([string]$Path, $File) {
  $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
  return ($actual -eq $File.Sha256)
}

# --------------------------------------------------------------------------------- install

function Invoke-KiraInstaller([string]$Path, [string[]]$Arguments) {
  $process = Start-Process -FilePath $Path -ArgumentList $Arguments -PassThru
  $null = $process.Handle  # keeps the exit code readable once it has ended
  $label = Get-KiraText 'installing'
  if ($script:KiraLive) {
    $tick = 0
    while (-not $process.HasExited) {
      $seconds = [int][Math]::Floor($tick / 10)
      Write-Host ("`r" + $script:KiraSpin[$tick % 10] + ' ') -ForegroundColor DarkYellow -NoNewline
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
  $box = $script:KiraBox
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
  if ($Edition -eq 'desktop') { Write-KiraLine ('  ' + (Get-KiraText 'count_line')) 'DarkGray' }
}

# ------------------------------------------------------------------------------------ main

function Install-Kira([bool]$WantTerminal, [bool]$WantDesktop, [bool]$AnswerYes, [bool]$ShowHelp) {
  $ErrorActionPreference = 'Stop'
  $ProgressPreference = 'SilentlyContinue'
  $script:KiraTexts = Get-KiraTexts
  Initialize-KiraLook
  if ($ShowHelp) { Write-KiraLine (Get-KiraText 'usage' @($KiraVersion)); return 0 }
  if ($WantTerminal -and $WantDesktop) { Write-KiraFail @((Get-KiraText 'two_editions')); return 2 }
  if (($KiraVersion + $KiraRepository + $KiraFiles).Contains('@')) {
    Write-KiraFail @((Get-KiraText 'template')); return 1
  }
  $source = Get-KiraSource
  if ($null -eq $source) { Write-KiraFail @((Get-KiraText 'bad_test_server')); return 1 }
  $why = Test-KiraSystem $source.Test
  if ($why) { Write-KiraFail @($why); return 1 }
  # GitHub accepts TLS 1.2 or newer; Windows PowerShell 5.1 may not offer it by default.
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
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
    if ((Compare-KiraVersion $installed.Version $KiraHasUpdate) -ge 0) {
      Write-KiraLine (Get-KiraText 'with_kira_update' @($product, $installed.Version))
      # In this console, so that `kira update` can ask and show apt or the installer.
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
      Write-KiraFail @((Get-KiraText 'download_failed' @($name)), (Get-KiraText 'download_hint'))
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

$KiraStatus = Install-Kira $Terminal.IsPresent $Desktop.IsPresent $Yes.IsPresent $Help.IsPresent
# Run as this file (powershell -File install.ps1), the status is the exit code. With irm | iex, a
# script block or a dot-source the PowerShell window (or the script that runs this) stays.
$KiraAsFile = $MyInvocation.MyCommand.CommandType -eq 'ExternalScript' -and $MyInvocation.InvocationName -ne '.' -and
  ([string]$MyInvocation.MyCommand.ScriptContents).Contains('function Install-Kira(')
if ($KiraAsFile -and $KiraStatus -ne 0) { exit $KiraStatus }
