## Novità in Kira Desktop 0.49.0

- **Dettatura locale su Linux.** Kira trascrive nella lingua dell’interfaccia e non invia l’audio a servizi esterni. Se manca un registratore o un motore compatibile, Kira indica cosa installare. Per whisper.cpp, imposta `KIRA_WHISPER_MODEL` sul file del modello. Per dettare in italiano serve un modello multilingue.
- **Canvas.** Le anteprime interattive usano Chromium con la sandbox attiva. Se il sistema non lo consente, Kira mostra un’anteprima statica e spiega il motivo.
- **Obiettivi autonomi.** Ogni ciclo attende il salvataggio dei progressi del precedente. Se l’obiettivo viene raggiunto nell’ultimo ciclo consentito, Kira lo segna come completato.
- **Aggiornamenti.** Kira verifica il pacchetto scaricato prima di creare il backup. Conserva gli ultimi tre backup automatici e lascia intatte le copie manuali. Un nuovo tentativo dello stesso aggiornamento sostituisce solo la copia di quel tentativo. Kira elimina i vecchi pacchetti di installazione che non servono più.
- **Diagnostica.** I rapporti oscurano anche i token con prefissi riconosciuti e i nomi utente e computer nei prompt del terminale.
- **Modelli.** Nei menu e nelle impostazioni trovi «Kira Local (anteprima)» e «OpenRouter con chiave propria».

---

## What's New in Kira Desktop 0.49.0

- **Local dictation on Linux.** Kira transcribes in the interface language and never sends audio to external services. If a recorder or compatible engine is missing, Kira tells you what to install. For whisper.cpp, set `KIRA_WHISPER_MODEL` to the model file. Italian dictation requires a multilingual model.
- **Canvas.** Interactive previews run in sandboxed Chromium. If the system cannot run the sandbox, Kira shows a static preview and explains why.
- **Autonomous goals.** Each cycle waits for the previous cycle’s progress to be saved. If a goal is reached on the last allowed cycle, Kira marks it as completed.
- **Updates.** Kira verifies the downloaded package before creating a backup. It keeps the last three automatic backups and leaves manual backups untouched. Retrying an update replaces only the backup for that attempt. Kira also removes obsolete installer packages.
- **Diagnostics.** Reports now redact tokens with recognized prefixes as well as user and computer names in shell prompts.
- **Models.** Look for “Kira Local (preview)” and “OpenRouter with your own key” in menus and settings.

---

## Installazione

**Con un comando** (consigliato). Su Ubuntu 24.04 / 26.04, anche in WSL2:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh
```

Su Windows 10 / 11, in PowerShell:

```powershell
irm https://kiradesktop.com/install.ps1 | iex
```

Con `| sh -s -- --desktop` (su Windows `& ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) -Desktop`) installi Kira Desktop senza la domanda; `--terminal` / `-Terminal` installa Kira Terminal. Puoi leggere prima gli script di questa release: [`install.sh`](https://github.com/__REPOSITORY__/releases/download/__TAG__/install.sh) e [`install.ps1`](https://github.com/__REPOSITORY__/releases/download/__TAG__/install.ps1).

**A mano**, con i file qui sotto:

| Sistema | Pacchetto |
| --- | --- |
| **Windows 10 / 11 (64 bit, nativo)** | `kira-desktop_windows_amd64_setup.exe` |
| **Ubuntu 24.04 LTS** (anche in WSL2 su Windows) | `kira-desktop_ubuntu24.04_amd64.deb` |
| **Ubuntu 26.04 LTS** | `kira-desktop_ubuntu26.04_amd64.deb` |
| **Solo Kira Terminal** (senza la finestra) | `kira-terminal_windows_amd64_setup.exe`, `kira-terminal_ubuntu24.04_amd64.deb`, `kira-terminal_ubuntu26.04_amd64.deb` |

### Su Windows 10 / 11 (nativo)

Scarica ed esegui [`kira-desktop_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe), oppure da PowerShell:

```powershell
Invoke-WebRequest -Uri "https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe" -OutFile "$env:TEMP\kira-desktop_setup.exe"
Start-Process -FilePath "$env:TEMP\kira-desktop_setup.exe" -Wait
```

### Su Ubuntu 24.04 / 26.04

```sh
cd "$(mktemp -d)"
wget https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_ubuntu24.04_amd64.deb \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS.sig \
     https://raw.githubusercontent.com/__REPOSITORY__/__COMMIT__/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install --no-remove ./kira-desktop_ubuntu24.04_amd64.deb
kira-desktop
```

Su Ubuntu 26.04 usa `kira-desktop_ubuntu26.04_amd64.deb`.

### Solo Kira Terminal (senza la finestra)

Su Windows scarica ed esegui [`kira-terminal_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-terminal_windows_amd64_setup.exe): si installa in `%LOCALAPPDATA%\Programs\Kira Terminal`, mette nel PATH solo `kira` e aggiunge «Kira Terminal» al menu Start. Su Ubuntu, con la verifica della firma e dell'impronta:

```sh
cd "$(mktemp -d)"
wget https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-terminal_ubuntu24.04_amd64.deb \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS.sig \
     https://raw.githubusercontent.com/__REPOSITORY__/__COMMIT__/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./kira-terminal_ubuntu24.04_amd64.deb
kira
```

Su Ubuntu 26.04 usa `kira-terminal_ubuntu26.04_amd64.deb`. Le due edizioni non stanno insieme: chiudi Kira (finestra e terminali) prima di cambiare edizione. Per passare all'edizione completa installa Kira Desktop senza `--no-remove` (`sudo apt install ./kira-desktop_ubuntu24.04_amd64.deb`); per tornare alla sola Kira Terminal installa il suo pacchetto, poi `sudo apt autoremove` toglie le librerie grafiche che non servono più. Profilo, chat e accessi restano.

Tutte le istruzioni per Windows nativo, Linux e WSL2 sono in
[Installazione](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/INSTALLAZIONE.md).
Se aggiorni da una versione precedente, segui la
[procedura di aggiornamento](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/INSTALLAZIONE.md#aggiornamento).

## Installation

**With one command** (recommended). On Ubuntu 24.04 / 26.04, also in WSL2:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh
```

On Windows 10 / 11, in PowerShell:

```powershell
irm https://kiradesktop.com/install.ps1 | iex
```

With `| sh -s -- --desktop` (on Windows `& ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) -Desktop`) you install Kira Desktop without the question; `--terminal` / `-Terminal` installs Kira Terminal. You can read this release's scripts first: [`install.sh`](https://github.com/__REPOSITORY__/releases/download/__TAG__/install.sh) and [`install.ps1`](https://github.com/__REPOSITORY__/releases/download/__TAG__/install.ps1).

**By hand**, with the files below:

| System | Package |
| --- | --- |
| **Windows 10 / 11 (64-bit, native)** | `kira-desktop_windows_amd64_setup.exe` |
| **Ubuntu 24.04 LTS** (also in WSL2 on Windows) | `kira-desktop_ubuntu24.04_amd64.deb` |
| **Ubuntu 26.04 LTS** | `kira-desktop_ubuntu26.04_amd64.deb` |
| **Kira Terminal alone** (without the window) | `kira-terminal_windows_amd64_setup.exe`, `kira-terminal_ubuntu24.04_amd64.deb`, `kira-terminal_ubuntu26.04_amd64.deb` |

Download [`kira-desktop_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe) on Windows 10/11, or use the commands above on Ubuntu 24.04 / 26.04.

### Kira Terminal alone (without the window)

On Windows download and run [`kira-terminal_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-terminal_windows_amd64_setup.exe): it installs in `%LOCALAPPDATA%\Programs\Kira Terminal`, puts only `kira` in the PATH and adds «Kira Terminal» to the Start menu. On Ubuntu, checking the signature and the checksum:

```sh
cd "$(mktemp -d)"
wget https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-terminal_ubuntu24.04_amd64.deb \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS \
     https://github.com/__REPOSITORY__/releases/download/__TAG__/SHA256SUMS.sig \
     https://raw.githubusercontent.com/__REPOSITORY__/__COMMIT__/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./kira-terminal_ubuntu24.04_amd64.deb
kira
```

On Ubuntu 26.04 use `kira-terminal_ubuntu26.04_amd64.deb`. The two editions do not live together: close Kira (window and terminals) before switching edition. To move to the complete edition install Kira Desktop without `--no-remove` (`sudo apt install ./kira-desktop_ubuntu24.04_amd64.deb`); to go back to Kira Terminal alone install its package, then `sudo apt autoremove` removes the graphical libraries no longer needed. Profile, chats and sign-ins stay.

Full instructions for native Windows, Linux, and WSL2 are in
[Installation](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md).
If you upgrade from an earlier version, follow the
[upgrade procedure](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md#upgrading).
