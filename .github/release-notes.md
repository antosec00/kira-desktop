## Novità in Kira Desktop 0.48.0

- **Installare Kira con un solo comando**, su Ubuntu 24.04 e 26.04 (anche in WSL2) e su Windows 10 e 11: `curl -fsSL https://kiradesktop.com/install.sh | sh` oppure, in PowerShell, `irm https://kiradesktop.com/install.ps1 | iex`. Se Kira non è installata chiede quale edizione vuoi, Kira Terminal o Kira Desktop (`--terminal`, `--desktop` e `--yes` evitano le domande; su Windows `-Terminal`, `-Desktop` e `-Yes`). Scarica i file di questa release, ne verifica l'impronta (su Ubuntu anche la firma di `SHA256SUMS`) e installa per il tuo utente su Windows, con `sudo apt` su Ubuntu dopo averti mostrato il comando. Con Kira già installata tiene la tua edizione e la aggiorna: in un terminale passa a `kira update`, senza terminale, con `--yes`/`-Yes` o da root (anche `curl … | sudo sh`) la aggiorna lui, con le stesse verifiche. Un Ctrl+C mentre `apt` lavora non lo ferma a metà. Gli script `install.sh` e `install.ps1` sono file della release, firmati con gli altri in `SHA256SUMS`: puoi leggerli prima di eseguirli. Non inviano dati.
- **`kira stop-service --update`** ferma il servizio come `kira update`: rifiuta finché Kira Desktop è aperta. Lo usa il comando di installazione prima di sostituire Kira.

---

## What's New in Kira Desktop 0.48.0

- **Install Kira with one command**, on Ubuntu 24.04 and 26.04 (also in WSL2) and on Windows 10 and 11: `curl -fsSL https://kiradesktop.com/install.sh | sh` or, in PowerShell, `irm https://kiradesktop.com/install.ps1 | iex`. When Kira is not installed it asks which edition you want, Kira Terminal or Kira Desktop (`--terminal`, `--desktop` and `--yes` skip the questions; on Windows `-Terminal`, `-Desktop` and `-Yes`). It downloads this release's files, verifies their checksum (on Ubuntu also the signature of `SHA256SUMS`) and installs for your user on Windows, with `sudo apt` on Ubuntu after showing you the command. With Kira already installed it keeps your edition and updates it: in a terminal it passes to `kira update`, without a terminal, with `--yes`/`-Yes` or as root (also `curl … | sudo sh`) it updates it itself, with the same verification. A Ctrl+C while `apt` works does not stop it halfway. The `install.sh` and `install.ps1` scripts are release files, signed with the others in `SHA256SUMS`: you can read them before running them. They send no data.
- **`kira stop-service --update`** stops the service as `kira update` does: refused while Kira Desktop is open. The installation command uses it before it replaces Kira.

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
