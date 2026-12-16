#!/bin/sh
# Kira: the installation with one command, on Ubuntu 24.04 and 26.04 (x86_64, also in WSL2).
#
#   curl -fsSL https://kiradesktop.com/install.sh | sh
#   curl -fsSL https://kiradesktop.com/install.sh | sh -s -- --desktop
#
# This file is a template: scripts/build_install_scripts.py writes into it the version, the
# packages' checksums and sizes and the public key of the release, and the release workflow
# publishes the result next to the packages (it is in the signed SHA256SUMS too).
#
# What it does, in order: checks the system and the tools it needs before downloading anything;
# asks which edition to install only when there is a terminal, Kira is not installed and no
# option chose it; downloads SHA256SUMS, its signature and the package of this release's tag
# into a private temporary folder; verifies the Ed25519 signature of SHA256SUMS with the key
# written here and the package's checksum against both SHA256SUMS and the checksum written here;
# installs it with apt (sudo apt when not root), which may remove nothing but the other edition.
# With Kira already installed it keeps that edition and passes to `kira update`. It sends no
# data anywhere: it only downloads from GitHub. Everything is in functions and the last line
# runs them, so a download cut halfway runs nothing.
set -eu

KIRA_VERSION='@VERSION@'
KIRA_REPOSITORY='@REPOSITORY@'
# One line per package: name, SHA-256, size in bytes.
KIRA_FILES='@FILES@'
# The public keys that may sign SHA256SUMS (during a key change, the previous one too).
KIRA_KEYS='@KEYS@'
# The first version whose `kira-desktop stop-service --update` refuses under an open window.
KIRA_STOP_FOR_UPDATE='0.48.0'
# The first version with `kira update`.
KIRA_HAS_UPDATE='0.47.0'

TMP_DIR=''
BACKGROUND=''

# ------------------------------------------------------------------------- language and look

setup_language() {
  KIRA_LANG=en
  for value in "${LC_ALL:-}" "${LC_MESSAGES:-}" "${LANG:-}"; do
    if [ -n "$value" ]; then
      case $value in it*) KIRA_LANG=it ;; esac
      break
    fi
  done
  UTF8=no
  case "${LC_ALL:-}${LC_CTYPE:-}${LANG:-}" in *UTF-8*|*utf-8*|*UTF8*|*utf8*) UTF8=yes ;; esac
}

setup_look() {
  C_ACC='' C_OK='' C_ERR='' C_WARN='' C_DIM='' C_BOLD='' C_OFF=''
  E_ERR='' E_OFF=''
  if [ -z "${NO_COLOR:-}" ] && [ "${TERM:-}" != dumb ]; then
    if [ -t 1 ]; then
      C_ACC=$(printf '\033[1;38;5;173m') C_OK=$(printf '\033[32m') C_ERR=$(printf '\033[31m')
      C_WARN=$(printf '\033[33m') C_DIM=$(printf '\033[2m') C_BOLD=$(printf '\033[1m')
      C_OFF=$(printf '\033[0m')
    fi
    if [ -t 2 ]; then
      E_ERR=$(printf '\033[31m') E_OFF=$(printf '\033[0m')
    fi
  fi
  if [ "$UTF8" = yes ]; then
    MARK_OK='✓' MARK_ERR='✗' BAR_FULL='━' BAR_EMPTY='━' SPIN='⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏'
    BOX_TL='╭' BOX_TR='╮' BOX_BL='╰' BOX_BR='╯' BOX_H='─' BOX_V='│' DOT='·'
  else
    MARK_OK='OK' MARK_ERR='x' BAR_FULL='#' BAR_EMPTY='-' SPIN='| / - \'
    BOX_TL='+' BOX_TR='+' BOX_BL='+' BOX_BR='+' BOX_H='-' BOX_V='|' DOT='-'
  fi
  # A live line (progress bar, spinner) only on a terminal that shows colours.
  LIVE=no
  if [ -n "$C_OFF" ]; then LIVE=yes; fi
}

# m KEY [VALUE...]: the text in the person's language, with the values in place of %s.
m() {
  key=$1
  shift
  if [ "$KIRA_LANG" = it ]; then
    case $key in
      usage) fmt='Installa Kira %s su Ubuntu 24.04 o 26.04 (x86_64).

Uso:  curl -fsSL https://kiradesktop.com/install.sh | sh -s -- [opzioni]

  --terminal   Kira Terminal: solo il terminale (è la scelta di serie)
  --desktop    Kira Desktop: la finestra e il terminale
  --yes        risponde sì alle domande (non salta mai la verifica)
  --help       questo aiuto

Con Kira già installata tiene la tua edizione e passa a «kira update».' ;;
      bad_option) fmt='Opzione sconosciuta: %s (vedi --help).' ;;
      two_editions) fmt='Scegli --terminal oppure --desktop, non tutte e due.' ;;
      template) fmt='Questo è lo stampo dello script, senza versione né impronte: usa quello della release.' ;;
      bad_test_server) fmt='KIRA_INSTALL_TEST_SERVER accetta solo http://127.0.0.1:PORTA (prove sul proprio computer).' ;;
      unsupported_distro) fmt="Su %s non c'è un pacchetto di Kira: Kira si installa su Ubuntu 24.04 e 26.04 (anche in WSL2) e su Windows 10 e 11 a 64 bit." ;;
      unsupported_old) fmt='Ubuntu %s non è supportata: Kira richiede Ubuntu 24.04 o 26.04.' ;;
      unsupported_arch) fmt="Kira per Linux c'è solo per processori x86_64 (amd64); questo computer è %s." ;;
      no_openssl) fmt='Manca openssl, che serve a verificare la firma: installalo con «sudo apt install openssl» e riprova.' ;;
      no_downloader) fmt='Servono curl o wget per scaricare Kira: installane uno (per esempio «sudo apt install curl») e riprova.' ;;
      no_sudo) fmt="Per installare Kira serve sudo, che su questo sistema non c'è." ;;
      no_sudo_hint) fmt='Esegui lo stesso comando da root (per esempio dopo su -), oppure chiedi a chi amministra il computer.' ;;
      sudo_no_tty) fmt="sudo chiede una password, ma qui non c'è un terminale per scriverla." ;;
      sudo_no_tty_hint) fmt='Lancia il comando da un terminale, oppure da root.' ;;
      sudo_refused) fmt='sudo non ha dato i permessi per installare.' ;;
      question) fmt='Quale edizione installo?' ;;
      q_terminal) fmt='solo il terminale' ;;
      q_desktop) fmt='la finestra e il terminale' ;;
      q_prompt) fmt='Scrivi 1 o 2 e premi Invio [1]: ' ;;
      downloading) fmt='Scarico %s' ;;
      downloaded) fmt='Scaricato %s (%s)' ;;
      download_failed) fmt='Scaricamento non riuscito: %s non è arrivato.' ;;
      download_hint) fmt='Ho cancellato i file a metà. Riprova quando la rete funziona.' ;;
      verified) fmt='Firma e impronta verificate' ;;
      bad_signature) fmt='La firma di SHA256SUMS non è valida: non installo nulla e ho cancellato i file scaricati.' ;;
      bad_checksum) fmt="L'impronta del file scaricato non corrisponde: non installo nulla e ho cancellato il file." ;;
      bad_hint) fmt='Il file può essere danneggiato o modificato. Se succede di nuovo, scrivi a info@kiradesktop.com.' ;;
      install_with) fmt='Installo con:' ;;
      installing) fmt='Installo…' ;;
      installed) fmt='%s %s è installata.' ;;
      install_failed) fmt="L'installazione con apt non è riuscita. Le ultime righe di apt:" ;;
      install_failed_above) fmt="L'installazione con apt non è riuscita: il perché è nelle righe di apt qui sopra." ;;
      install_check_failed) fmt="apt ha finito, ma %s %s non risulta installata." ;;
      nothing_changed) fmt='Non ho cambiato nulla.' ;;
      uptodate) fmt='%s %s è già installata ed è aggiornata.' ;;
      newer) fmt='%s %s è già installata, più recente di questa (%s).' ;;
      will_update) fmt='%s %s è installata: la aggiorno alla %s.' ;;
      with_kira_update) fmt='%s %s è installata: la aggiorno con «kira update».' ;;
      desktop_has_terminal) fmt='Kira Desktop %s è già installata e comprende già Kira Terminal: scrivi kira in un terminale.' ;;
      replace_question) fmt='Vuoi sostituire Kira Desktop con la sola Kira Terminal? La finestra di Kira non ci sarà più; progetti, chat, impostazioni e accessi restano dove sono. [s/N] ' ;;
      replace_needs_yes) fmt='Senza un terminale non posso chiederti se sostituire Kira Desktop: se è quello che vuoi, aggiungi --yes.' ;;
      replaces_terminal) fmt='Kira Desktop prende il posto di Kira Terminal e la comprende: progetti, chat, impostazioni e accessi restano dove sono.' ;;
      autoremove) fmt='Le librerie grafiche che non servono più le togli con: ' ;;
      window_open_update) fmt="Kira Desktop è aperta (finestra o icona vicino all'orologio): aggiornala dalla finestra (Impostazioni → Dati locali → Aggiornamenti), oppure chiudila e riprova." ;;
      window_open) fmt="Kira Desktop è aperta (finestra o icona vicino all'orologio): chiudila e riprova." ;;
      terminal_open) fmt='Kira è aperta in un terminale: chiudila (scrivi /esci) e riprova.' ;;
      busy) fmt='Kira sta lavorando: riprova quando ha finito.' ;;
      not_stopped) fmt='Il servizio di Kira non si è fermato: chiudi Kira e riprova.' ;;
      start_terminal) fmt='Scrivi %s per iniziare.' ;;
      start_desktop) fmt='Apri Kira Desktop dal menu delle applicazioni, oppure scrivi %s.' ;;
      ready) fmt='%s %s è pronta.' ;;
      c_window) fmt='per aprire la finestra' ;;
      c_start) fmt='per iniziare' ;;
      c_update) fmt='per aggiornarla' ;;
      c_help) fmt='tutti i comandi' ;;
      count_line) fmt="Kira Desktop può inviare il conteggio anonimo delle installazioni (un identificativo casuale, la versione, il sistema e il tipo di installazione): lo spegni in Impostazioni → Dati locali → Aggiornamenti." ;;
      interrupted) fmt='Interrotto: ho cancellato i file scaricati.' ;;
      *) fmt=$key ;;
    esac
  else
    case $key in
      usage) fmt='Installs Kira %s on Ubuntu 24.04 or 26.04 (x86_64).

Usage:  curl -fsSL https://kiradesktop.com/install.sh | sh -s -- [options]

  --terminal   Kira Terminal: the terminal only (the default)
  --desktop    Kira Desktop: the window and the terminal
  --yes        answers yes to the questions (never skips the verification)
  --help       this help

With Kira already installed it keeps your edition and passes to "kira update".' ;;
      bad_option) fmt='Unknown option: %s (see --help).' ;;
      two_editions) fmt='Choose --terminal or --desktop, not both.' ;;
      template) fmt='This is the template of the script, without version or checksums: use the one of the release.' ;;
      bad_test_server) fmt='KIRA_INSTALL_TEST_SERVER only accepts http://127.0.0.1:PORT (tests on your own computer).' ;;
      unsupported_distro) fmt='There is no Kira package for %s: Kira installs on Ubuntu 24.04 and 26.04 (also in WSL2) and on 64-bit Windows 10 and 11.' ;;
      unsupported_old) fmt='Ubuntu %s is not supported: Kira needs Ubuntu 24.04 or 26.04.' ;;
      unsupported_arch) fmt='Kira for Linux is only for x86_64 (amd64) processors; this computer is %s.' ;;
      no_openssl) fmt='openssl is missing, and it is needed to verify the signature: install it with "sudo apt install openssl" and try again.' ;;
      no_downloader) fmt='Downloading Kira needs curl or wget: install one (for example "sudo apt install curl") and try again.' ;;
      no_sudo) fmt='Installing Kira needs sudo, which this system does not have.' ;;
      no_sudo_hint) fmt='Run the same command as root (for example after su -), or ask whoever runs this computer.' ;;
      sudo_no_tty) fmt='sudo asks for a password, but there is no terminal here to type it.' ;;
      sudo_no_tty_hint) fmt='Run the command from a terminal, or as root.' ;;
      sudo_refused) fmt='sudo did not allow the installation.' ;;
      question) fmt='Which edition should I install?' ;;
      q_terminal) fmt='the terminal only' ;;
      q_desktop) fmt='the window and the terminal' ;;
      q_prompt) fmt='Type 1 or 2 and press Enter [1]: ' ;;
      downloading) fmt='Downloading %s' ;;
      downloaded) fmt='Downloaded %s (%s)' ;;
      download_failed) fmt='Download failed: %s did not arrive.' ;;
      download_hint) fmt='I deleted the partial files. Try again when the network works.' ;;
      verified) fmt='Signature and checksum verified' ;;
      bad_signature) fmt='The signature of SHA256SUMS is not valid: I install nothing and deleted the downloaded files.' ;;
      bad_checksum) fmt="The downloaded file's checksum does not match: I install nothing and deleted the file." ;;
      bad_hint) fmt='The file may be damaged or altered. If it happens again, write to info@kiradesktop.com.' ;;
      install_with) fmt='Installing with:' ;;
      installing) fmt='Installing…' ;;
      installed) fmt='%s %s is installed.' ;;
      install_failed) fmt='The installation with apt failed. The last lines of apt:' ;;
      install_failed_above) fmt='The installation with apt failed: the reason is in the lines of apt above.' ;;
      install_check_failed) fmt='apt finished, but %s %s is not installed.' ;;
      nothing_changed) fmt='Nothing was changed.' ;;
      uptodate) fmt='%s %s is already installed and up to date.' ;;
      newer) fmt='%s %s is already installed, newer than this one (%s).' ;;
      will_update) fmt='%s %s is installed: updating it to %s.' ;;
      with_kira_update) fmt='%s %s is installed: updating it with "kira update".' ;;
      desktop_has_terminal) fmt='Kira Desktop %s is already installed and already comprises Kira Terminal: type kira in a terminal.' ;;
      replace_question) fmt="Do you want to replace Kira Desktop with Kira Terminal alone? Kira's window will be gone; projects, chats, settings and sign-ins stay where they are. [y/N] " ;;
      replace_needs_yes) fmt='Without a terminal I cannot ask whether to replace Kira Desktop: if that is what you want, add --yes.' ;;
      replaces_terminal) fmt='Kira Desktop takes the place of Kira Terminal and comprises it: projects, chats, settings and sign-ins stay where they are.' ;;
      autoremove) fmt='The graphical libraries no longer needed go with: ' ;;
      window_open_update) fmt='Kira Desktop is open (window or icon by the clock): update it from its window (Settings → Local data → Updates), or close it and try again.' ;;
      window_open) fmt='Kira Desktop is open (window or icon by the clock): close it and try again.' ;;
      terminal_open) fmt='Kira is open in a terminal: close it (type /exit) and try again.' ;;
      busy) fmt='Kira is working: try again when it has finished.' ;;
      not_stopped) fmt="Kira's service did not stop: close Kira and try again." ;;
      start_terminal) fmt='Type %s to start.' ;;
      start_desktop) fmt='Open Kira Desktop from the applications menu, or type %s.' ;;
      ready) fmt='%s %s is ready.' ;;
      c_window) fmt='to open the window' ;;
      c_start) fmt='to start' ;;
      c_update) fmt='to update it' ;;
      c_help) fmt='every command' ;;
      count_line) fmt='Kira Desktop can send the anonymous installation count (a random identifier, the version, the system and the installation type): turn it off in Settings → Local data → Updates.' ;;
      interrupted) fmt='Interrupted: I deleted the downloaded files.' ;;
      *) fmt=$key ;;
    esac
  fi
  if [ "$UTF8" = yes ]; then
    # shellcheck disable=SC2059
    printf "$fmt" "$@"
  else
    # Outside UTF-8 the signs become plain ones.
    # shellcheck disable=SC2059
    printf "$fmt" "$@" | sed -e 's/…/.../g' -e 's/→/->/g' -e 's/«/"/g' -e 's/»/"/g'
  fi
}

say() { printf '%s\n' "$*"; }
ok() { printf '%s%s%s %s\n' "$C_OK" "$MARK_OK" "$C_OFF" "$*"; }

# fail [--changed] FIRST [MORE...]: a red line on standard error, the reason, and (unless
# --changed) that nothing was changed; then the script ends with status 1.
fail() {
  changed=no
  if [ "$1" = --changed ]; then changed=yes; shift; fi
  printf '%s%s %s%s\n' "$E_ERR" "$MARK_ERR" "$1" "$E_OFF" >&2
  shift
  for line in "$@"; do printf '  %s\n' "$line" >&2; done
  if [ "$changed" = no ]; then printf '  %s\n' "$(m nothing_changed)" >&2; fi
  exit 1
}

product() {
  if [ "$1" = desktop ]; then printf 'Kira Desktop'; else printf 'Kira Terminal'; fi
}

# The number of characters of a UTF-8 text (dash counts bytes).
text_width() { printf '%s' "$1" | LC_ALL=C tr -d '\200-\277' | wc -c | tr -d ' '; }

repeat() {
  count=$2
  out=''
  while [ "$count" -gt 0 ]; do out="$out$1"; count=$((count - 1)); done
  printf '%s' "$out"
}

size_text() {
  awk -v bytes="$1" 'BEGIN { printf "%.1f MB", bytes / 1000000 }' | {
    if [ "$KIRA_LANG" = it ]; then tr . ,; else cat; fi
  }
}

# ------------------------------------------------------------------------------- the checks

check_template() {
  case "$KIRA_VERSION$KIRA_REPOSITORY" in *@*) fail "$(m template)" ;; esac
}

# The release's address, or a server of the tests on this computer's loopback, and only in
# the exact form http://127.0.0.1:PORT.
setup_source() {
  BASE="https://github.com/$KIRA_REPOSITORY/releases/download/v$KIRA_VERSION"
  TEST_SERVER=no
  if [ -n "${KIRA_INSTALL_TEST_SERVER+set}" ]; then
    case $KIRA_INSTALL_TEST_SERVER in
      http://127.0.0.1:[1-9]*) port=${KIRA_INSTALL_TEST_SERVER#http://127.0.0.1:} ;;
      *) fail "$(m bad_test_server)" ;;
    esac
    case $port in *[!0-9]*|??????*) fail "$(m bad_test_server)" ;; esac
    if [ "$port" -gt 65535 ]; then fail "$(m bad_test_server)"; fi
    BASE="http://127.0.0.1:$port/$KIRA_REPOSITORY/releases/download/v$KIRA_VERSION"
    TEST_SERVER=yes
  fi
}

os_field() {
  sed -n "s/^$1=//p" "$OS_RELEASE" 2>/dev/null | head -n 1 | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}

check_system() {
  OS_RELEASE=/etc/os-release
  if [ "$TEST_SERVER" = yes ] && [ -n "${KIRA_INSTALL_TEST_OS_RELEASE:-}" ]; then
    OS_RELEASE=$KIRA_INSTALL_TEST_OS_RELEASE  # the tests simulate other systems
  fi
  if [ ! -r "$OS_RELEASE" ] && [ -r /usr/lib/os-release ]; then OS_RELEASE=/usr/lib/os-release; fi
  os_id=$(os_field ID)
  os_like=$(os_field ID_LIKE)
  os_version=$(os_field VERSION_ID)
  os_codename=$(os_field UBUNTU_CODENAME)
  SYSTEM_NAME=$(os_field PRETTY_NAME)
  if [ -z "$SYSTEM_NAME" ]; then SYSTEM_NAME="$(os_field NAME) $os_version"; fi
  if [ "$(uname -s)" != Linux ]; then fail "$(m unsupported_distro "$(uname -s)")"; fi
  UBUNTU=''
  if [ "$os_id" = ubuntu ]; then
    case $os_version in
      24.04|26.04) UBUNTU=$os_version ;;
      *) fail "$(m unsupported_old "$os_version")" ;;
    esac
  else
    case " $os_like " in
      *" ubuntu "*)
        # A system built on Ubuntu (Linux Mint, Pop!_OS…) says which Ubuntu it follows.
        case $os_codename in
          noble) UBUNTU=24.04 ;;
          resolute) UBUNTU=26.04 ;;
        esac ;;
    esac
    if [ -z "$UBUNTU" ]; then fail "$(m unsupported_distro "${SYSTEM_NAME:-Linux}")"; fi
  fi
  ARCH=$(uname -m)
  case $ARCH in
    x86_64|amd64) ;;
    aarch64|arm64) fail "$(m unsupported_arch "$ARCH (ARM)")" ;;
    *) fail "$(m unsupported_arch "$ARCH")" ;;
  esac
}

# Everything needed is checked before downloading anything.
check_tools() {
  if ! command -v openssl >/dev/null 2>&1; then fail "$(m no_openssl)"; fi
  if command -v curl >/dev/null 2>&1; then
    DOWNLOADER=curl
  elif command -v wget >/dev/null 2>&1; then
    DOWNLOADER=wget
  else
    fail "$(m no_downloader)"
  fi
  for tool in sha256sum dpkg-query awk mktemp; do
    command -v "$tool" >/dev/null 2>&1 || fail "$(m unsupported_distro "$SYSTEM_NAME")"
  done
}

# Whether this run can ask questions: /dev/tty opens (with `curl | sh` standard input is the script).
check_terminal() {
  HAS_TTY=no
  if (: </dev/tty) 2>/dev/null; then HAS_TTY=yes; fi
}

check_privileges() {
  SUDO=''
  if [ "$(id -u)" = 0 ]; then return 0; fi
  if ! command -v sudo >/dev/null 2>&1; then fail "$(m no_sudo)" "$(m no_sudo_hint)"; fi
  SUDO=sudo
  if [ "$HAS_TTY" = no ] && ! sudo -n true 2>/dev/null; then
    fail "$(m sudo_no_tty)" "$(m sudo_no_tty_hint)"
  fi
}

# ------------------------------------------------------------------------- what is installed

installed_version() {
  dpkg-query -W -f='${db:Status-Status} ${Version}\n' "$1" 2>/dev/null | awk '$1 == "installed" { print $2 }' \
    | sed -e 's/^[0-9]*://' -e 's/[^0-9.].*$//'
}

# -1, 0 or 1: how version $1 compares to version $2 (numbers separated by dots).
version_compare() {
  awk -v a="$1" -v b="$2" 'BEGIN {
    n = split(a, x, "."); k = split(b, y, "."); if (k > n) n = k
    for (i = 1; i <= n; i++) {
      if (x[i] + 0 < y[i] + 0) { print -1; exit }
      if (x[i] + 0 > y[i] + 0) { print 1; exit }
    }
    print 0 }'
}

detect_installed() {
  INSTALLED='' INSTALLED_VERSION=''
  version=$(installed_version kira-desktop)
  if [ -n "$version" ]; then
    INSTALLED=desktop INSTALLED_VERSION=$version
    return 0
  fi
  version=$(installed_version kira-terminal)
  if [ -n "$version" ]; then INSTALLED=terminal INSTALLED_VERSION=$version; fi
}

file_field() {  # file_field NAME COLUMN: from KIRA_FILES (2 = checksum, 3 = size)
  printf '%s\n' "$KIRA_FILES" | awk -v name="$1" -v column="$2" '$1 == name { print $column; exit }'
}

package_name() { printf 'kira-%s_ubuntu%s_amd64.deb' "$1" "$UBUNTU"; }

# Kira's processes other than its service (a window, the icon by the clock, a terminal session),
# for the installed package's folder $1: "window", "terminal" or nothing.
open_kira() {
  open_kind=''
  me=$(id -u)
  for process in /proc/[0-9]*; do
    grep -qsF -e "$1/launcher.py" "$process/cmdline" || continue
    if [ "$me" != 0 ]; then
      owner=$(stat -c %u "$process" 2>/dev/null) || continue
      [ "$owner" = "$me" ] || continue
    fi
    arguments=$(tr '\0' '\n' < "$process/cmdline" 2>/dev/null) || continue
    case $arguments in *"$1/launcher.py"*) ;; *) continue ;; esac
    if printf '%s\n' "$arguments" | grep -qx -e service -e stop-service -e service-stopped; then continue; fi
    if printf '%s\n' "$arguments" | grep -qx -e '--kira-entry=terminal'; then
      [ -n "$open_kind" ] || open_kind=terminal
    else
      open_kind=window
    fi
  done
  printf '%s' "$open_kind"
}

# ------------------------------------------------------------------------------ the edition

ask_edition() {
  terminal_size=$(size_text "$(file_field "$(package_name terminal)" 3)")
  desktop_size=$(size_text "$(file_field "$(package_name desktop)" 3)")
  say "$C_ACC$(m question)$C_OFF"
  printf '  %s1%s  %s%-15s%s%-28s%s%9s%s\n' "$C_ACC" "$C_OFF" "$C_BOLD" "Kira Terminal" "$C_OFF" \
    "$(m q_terminal)" "$C_DIM" "$terminal_size" "$C_OFF"
  printf '  %s2%s  %s%-15s%s%-28s%s%9s%s\n' "$C_ACC" "$C_OFF" "$C_BOLD" "Kira Desktop" "$C_OFF" \
    "$(m q_desktop)" "$C_DIM" "$desktop_size" "$C_OFF"
  while :; do
    printf '%s' "$(m q_prompt)"
    answer=''
    IFS= read -r answer </dev/tty || answer=''
    case $answer in
      ''|1) EDITION=terminal; break ;;
      2) EDITION=desktop; break ;;
    esac
  done
  say ''
}

choose_edition() {
  if [ -n "$OPTION" ]; then
    EDITION=$OPTION
  elif [ -n "$INSTALLED" ]; then
    EDITION=$INSTALLED
  elif [ "$HAS_TTY" = yes ]; then
    ask_edition
  else
    EDITION=terminal
  fi
}

header() {
  printf '%s%s %s%s%s %s %s %s %s%s\n' "$C_ACC" "$(product "$EDITION")" "$KIRA_VERSION" "$C_OFF" \
    "$C_DIM" "$DOT" "$SYSTEM_NAME" "$DOT" "$ARCH" "$C_OFF"
}

next_steps() {
  if [ "$EDITION" = desktop ]; then
    say "$(m start_desktop "$C_ACC"kira-desktop"$C_OFF")"
  else
    say "$(m start_terminal "$C_ACC"kira"$C_OFF")"
  fi
}

ask_replace() {
  say "$(m desktop_has_terminal "$INSTALLED_VERSION")"
  if [ "$YES" = yes ]; then return 0; fi
  if [ "$HAS_TTY" = no ]; then fail "$(m replace_needs_yes)"; fi
  printf '%s%s%s' "$C_WARN" "$(m replace_question)" "$C_OFF"
  answer=''
  IFS= read -r answer </dev/tty || answer=''
  case $answer in
    s|S|si|SI|Si|sì|y|Y|yes|YES|Yes) return 0 ;;
  esac
  say "$C_DIM$(m nothing_changed)$C_OFF"
  exit 0
}

# The same edition already installed: the same version or a newer one change nothing, and an
# update passes to `kira update` from the version that has it. Before any other check.
plan_same_edition() {
  REPLACING=''
  if [ -z "$INSTALLED" ] || [ "$INSTALLED" != "$EDITION" ]; then return 0; fi
  order=$(version_compare "$INSTALLED_VERSION" "$KIRA_VERSION")
  if [ "$order" = 0 ]; then
    header
    ok "$(m uptodate "$(product "$EDITION")" "$KIRA_VERSION")"
    say "  $C_DIM$(m nothing_changed)$C_OFF"
    next_steps
    exit 0
  fi
  if [ "$order" = 1 ]; then
    header
    ok "$(m newer "$(product "$EDITION")" "$INSTALLED_VERSION" "$KIRA_VERSION")"
    say "  $C_DIM$(m nothing_changed)$C_OFF"
    exit 0
  fi
  if [ "$(version_compare "$INSTALLED_VERSION" "$KIRA_HAS_UPDATE")" != -1 ]; then
    say "$(m with_kira_update "$(product "$EDITION")" "$INSTALLED_VERSION")"
    kira_command=$(command -v kira || printf '/usr/bin/kira')
    if [ "$HAS_TTY" = yes ]; then
      exec "$kira_command" update </dev/tty
    fi
    exec "$kira_command" update </dev/null
  fi
}

# What happens to the installed Kira: an update from a version without `kira update`, or the
# other edition (Kira Desktop goes only after a yes). Nothing of it may be open.
plan_installed() {
  if [ -z "$INSTALLED" ]; then
    header
    return 0
  fi
  header
  if [ "$INSTALLED" = "$EDITION" ]; then
    say "$(m will_update "$(product "$EDITION")" "$INSTALLED_VERSION" "$KIRA_VERSION")"
    check_closed update
    return 0
  fi
  if [ "$INSTALLED" = desktop ]; then
    ask_replace
    REPLACING=desktop
  else
    say "$(m replaces_terminal)"
    REPLACING=terminal
  fi
  check_closed switch
}

# Before downloading: nothing of the installed Kira may be open but its service.
check_closed() {
  open=$(open_kira "/opt/kira-$INSTALLED")
  if [ "$open" = window ]; then
    if [ "$1" = update ]; then fail "$(m window_open_update)"; fi
    fail "$(m window_open)"
  fi
  if [ "$open" = terminal ]; then fail "$(m terminal_open)"; fi
}

# Right before apt: the installed Kira's service stops if it is idle. Kira Desktop from the
# version that knows it stops as `kira update` does: never under an open window.
stop_installed() {
  if [ -z "$INSTALLED" ]; then return 0; fi
  check_closed "$( [ -n "$REPLACING" ] && echo switch || echo update)"
  if [ "$INSTALLED" = desktop ]; then
    command=$(command -v kira-desktop) || return 0
  else
    command=$(command -v kira) || return 0
  fi
  set -- stop-service
  if [ "$INSTALLED" = desktop ] && [ "$(version_compare "$INSTALLED_VERSION" "$KIRA_STOP_FOR_UPDATE")" != -1 ]; then
    set -- stop-service --update
  fi
  if output=$("$command" "$@" 2>&1 </dev/null); then return 0; fi
  case $output in
    *WINDOW_OPEN*) fail "$(m window_open)" ;;
    *BUSY*) fail "$(m busy)" ;;
    *) fail "$(m not_stopped)" ;;
  esac
}

# ------------------------------------------------------------------- download and verification

cleanup() {
  if [ -n "$BACKGROUND" ]; then kill "$BACKGROUND" 2>/dev/null || true; BACKGROUND=''; fi
  if [ -n "$TMP_DIR" ] && [ -d "$TMP_DIR" ]; then rm -rf -- "$TMP_DIR"; fi
  TMP_DIR=''
}

interrupted() {
  cleanup
  printf '\n%s\n' "$(m interrupted)" >&2
  exit 130
}

make_folder() {
  TMP_DIR=$(mktemp -d /tmp/kira.XXXXXX)
  # apt reads the package as its own user (_apt): the folder and the files are readable.
  chmod 0755 "$TMP_DIR"
}

# download URL FILE: one file, silently; status 0 when it arrived whole.
download() {
  if [ "$DOWNLOADER" = curl ]; then
    if [ "$TEST_SERVER" = yes ]; then protocols='=http'; else protocols='=https'; fi
    curl --fail --silent --location --proto "$protocols" --proto-redir "$protocols" --retry 2 \
      --connect-timeout 30 --output "$2" "$1"
  else
    if [ "$TEST_SERVER" = yes ]; then
      wget --quiet --tries=3 --timeout=30 --output-document="$2" "$1"
    else
      wget --quiet --https-only --tries=3 --timeout=30 --output-document="$2" "$1"
    fi
  fi
}

progress_line() {  # progress_line LABEL DONE TOTAL
  awk -v label="$1" -v done="$2" -v total="$3" -v full="$BAR_FULL" -v empty="$BAR_EMPTY" \
      -v acc="$C_ACC" -v dim="$C_DIM" -v off="$C_OFF" -v comma="$KIRA_LANG" 'BEGIN {
    width = 24; filled = (total > 0) ? int(width * done / total) : 0; if (filled > width) filled = width
    bar = ""; for (i = 0; i < filled; i++) bar = bar full
    rest = ""; for (i = filled; i < width; i++) rest = rest empty
    sizes = sprintf("%.1f MB / %.1f MB", done / 1000000, total / 1000000)
    if (comma == "it") gsub(/\./, ",", sizes)
    printf "\r\033[2K%s  %s%s%s%s%s  %s%s", label, acc, bar, off, dim, rest, sizes, off }'
}

download_package() {
  name=$1
  size=$(file_field "$name" 3)
  target="$TMP_DIR/$name"
  label=$(m downloading "$name")
  if [ "$LIVE" = no ]; then
    download "$BASE/$name" "$target" || fail "$(m download_failed "$name")" "$(m download_hint)"
  else
    download "$BASE/$name" "$target" &
    BACKGROUND=$!
    while kill -0 "$BACKGROUND" 2>/dev/null; do
      done_bytes=0
      if [ -f "$target" ]; then done_bytes=$(wc -c < "$target"); fi
      progress_line "$label" "$done_bytes" "$size"
      sleep 0.2
    done
    status=0
    wait "$BACKGROUND" || status=$?
    BACKGROUND=''
    printf '\r\033[2K'
    [ "$status" = 0 ] || fail "$(m download_failed "$name")" "$(m download_hint)"
  fi
  ok "$(m downloaded "$name" "$(size_text "$(wc -c < "$target")")")"
}

verify() {
  name=$1
  keys=0
  printf '%s\n' "$KIRA_KEYS" | awk -v folder="$TMP_DIR" '
    /-----BEGIN PUBLIC KEY-----/ { n++; file = folder "/key" n ".pem" }
    file != "" { print > file }
    /-----END PUBLIC KEY-----/ { close(file); file = "" }'
  signed=no
  for key in "$TMP_DIR"/key*.pem; do
    [ -f "$key" ] || continue
    keys=$((keys + 1))
    if openssl pkeyutl -verify -pubin -inkey "$key" -rawin -in "$TMP_DIR/SHA256SUMS" \
        -sigfile "$TMP_DIR/SHA256SUMS.sig" >/dev/null 2>&1; then
      signed=yes
    fi
  done
  if [ "$keys" = 0 ] || [ "$signed" = no ]; then
    fail --changed "$(m bad_signature)" "$(m bad_hint)"
  fi
  listed=$(awk -v name="$name" '$2 == name || $2 == "*" name { print $1 }' "$TMP_DIR/SHA256SUMS")
  written=$(file_field "$name" 2)
  actual=$(sha256sum "$TMP_DIR/$name" | awk '{ print $1 }')
  if [ -z "$listed" ] || [ "$listed" != "$written" ] || [ "$actual" != "$written" ]; then
    rm -f -- "$TMP_DIR/$name"
    fail --changed "$(m bad_checksum)" "$(m bad_hint)"
  fi
  ok "$(m verified)"
}

# Right before apt, the file is still the one verified (as kira update does).
still_verified() {
  actual=$(sha256sum "$TMP_DIR/$1" | awk '{ print $1 }')
  if [ "$actual" != "$(file_field "$1" 2)" ]; then
    fail --changed "$(m bad_checksum)" "$(m bad_hint)"
  fi
}

# --------------------------------------------------------------------------------- with apt

spinner() {  # spinner PID: until that process ends
  frames=$(printf '%s\n' "$SPIN" | awk '{ print NF }')
  label=$(m installing)
  tick=0
  while kill -0 "$1" 2>/dev/null; do
    glyph=$(printf '%s\n' "$SPIN" | cut -d ' ' -f $((tick % frames + 1)))
    seconds=$((tick / 10))
    if [ "$seconds" -gt 0 ]; then shown="  $C_DIM$seconds s$C_OFF"; else shown=''; fi
    printf '\r\033[2K%s%s%s %s%s' "$C_ACC" "$glyph" "$C_OFF" "$label" "$shown"
    sleep 0.1
    tick=$((tick + 1))
  done
  printf '\r\033[2K'
}

apt_install() {
  name=$1
  package="$TMP_DIR/$name"
  chmod 0644 "$package"
  if [ "$REPLACING" = desktop ] && [ "$YES" = no ] && [ "$HAS_TTY" = yes ]; then
    # Kira Desktop goes: apt shows what it removes and asks.
    set -- apt install "$package"
    interactive=yes
  elif [ -n "$REPLACING" ]; then
    set -- apt install -y "$package"
    interactive=no
  else
    set -- apt install -y --no-remove "$package"
    interactive=no
  fi
  if [ -n "$SUDO" ]; then set -- sudo "$@"; fi
  say "$(m install_with) $C_BOLD$*$C_OFF"
  if [ -n "$SUDO" ] && [ "$HAS_TTY" = yes ]; then
    sudo -v </dev/tty || fail "$(m sudo_refused)"
  fi
  stop_installed
  still_verified "$name"
  if [ "$interactive" = yes ]; then
    "$@" </dev/tty || fail --changed "$(m install_failed_above)"
    return 0
  fi
  log="$TMP_DIR/apt.log"
  status=0
  if [ "$LIVE" = yes ]; then
    DEBIAN_FRONTEND=noninteractive "$@" </dev/null >"$log" 2>&1 &
    BACKGROUND=$!
    spinner "$BACKGROUND"
    wait "$BACKGROUND" || status=$?
    BACKGROUND=''
  else
    say "$(m installing)"
    DEBIAN_FRONTEND=noninteractive "$@" </dev/null >"$log" 2>&1 || status=$?
  fi
  if [ "$status" != 0 ]; then
    printf '%s%s %s%s\n' "$E_ERR" "$MARK_ERR" "$(m install_failed)" "$E_OFF" >&2
    tail -n 20 "$log" | sed 's/^/    /' >&2 || true
    exit 1
  fi
}

check_installed() {
  version=$(installed_version "kira-$EDITION")
  if [ "$version" != "$KIRA_VERSION" ]; then
    fail --changed "$(m install_check_failed "$(product "$EDITION")" "$KIRA_VERSION")"
  fi
}

finish() {
  ok "$(m installed "$(product "$EDITION")" "$KIRA_VERSION")"
  if [ "$REPLACING" = desktop ]; then
    say "  $C_DIM$(m autoremove)$C_OFF${C_BOLD}sudo apt autoremove$C_OFF"
  fi
  say ''
  title=$(m ready "$(product "$EDITION")" "$KIRA_VERSION")
  inner=$(( $(text_width "$title") + 2 ))
  if [ "$inner" -lt 44 ]; then inner=44; fi
  line=$(repeat "$BOX_H" "$inner")
  say "  $C_ACC$BOX_TL$line$BOX_TR$C_OFF"
  printf '  %s%s%s %s%s%s%s%s%s%s\n' "$C_ACC" "$BOX_V" "$C_OFF" "$C_BOLD" "$title" "$C_OFF" \
    "$(repeat ' ' $((inner - 1 - $(text_width "$title"))))" "$C_ACC" "$BOX_V" "$C_OFF"
  if [ "$EDITION" = desktop ]; then
    box_row kira-desktop "$(m c_window)" "$inner"
  fi
  box_row kira "$(m c_start)" "$inner"
  box_row 'kira update' "$(m c_update)" "$inner"
  box_row 'kira --help' "$(m c_help)" "$inner"
  say "  $C_ACC$BOX_BL$line$BOX_BR$C_OFF"
  if [ "$EDITION" = desktop ]; then
    say "  $C_DIM$(m count_line)$C_OFF"
  fi
}

box_row() {  # box_row COMMAND WHAT INNER
  printf '  %s%s%s   %s%-15s%s%s%s%s%s\n' "$C_ACC" "$BOX_V" "$C_OFF" "$C_ACC" "$1" "$C_OFF" "$2" \
    "$(repeat ' ' $(($3 - 18 - $(text_width "$2"))))" "$C_ACC$BOX_V" "$C_OFF"
}

# ------------------------------------------------------------------------------------- main

parse_options() {
  OPTION='' YES=no
  for argument in "$@"; do
    case $argument in
      --terminal|--desktop)
        if [ -n "$OPTION" ] && [ "$OPTION" != "${argument#--}" ]; then
          printf '%s\n' "$(m two_editions)" >&2
          exit 2
        fi
        OPTION=${argument#--} ;;
      --yes|-y) YES=yes ;;
      --help|-h) say "$(m usage "$KIRA_VERSION")"; exit 0 ;;
      *) printf '%s\n' "$(m bad_option "$argument")" >&2; exit 2 ;;
    esac
  done
}

main() {
  setup_language
  setup_look
  parse_options "$@"
  check_template
  setup_source
  check_system
  check_tools
  check_terminal
  detect_installed
  choose_edition
  plan_same_edition
  check_privileges
  plan_installed
  trap cleanup EXIT
  trap interrupted INT TERM HUP
  make_folder
  name=$(package_name "$EDITION")
  download "$BASE/SHA256SUMS" "$TMP_DIR/SHA256SUMS" || fail "$(m download_failed SHA256SUMS)" "$(m download_hint)"
  download "$BASE/SHA256SUMS.sig" "$TMP_DIR/SHA256SUMS.sig" \
    || fail "$(m download_failed SHA256SUMS.sig)" "$(m download_hint)"
  download_package "$name"
  verify "$name"
  apt_install "$name"
  check_installed
  finish
}

main "$@"
