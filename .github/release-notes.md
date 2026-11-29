## Novità in Kira Desktop 0.32.3

- **Sicurezza: Git senza programmi del progetto**:
  - **Che cosa cambia**: Kira non esegue più alcun programma indicato dalla configurazione Git di un progetto quando lancia Git per il pannello **Modifiche**, le menzioni `@git` e `@git:log`, i blocchi del Canvas e i checkpoint. Una cartella che si limita a sembrare un repository viene rifiutata. Aggiornamento consigliato a chi apre in Kira cartelle scaricate o condivise.
  - **Git 2.38 o successivo**: serve per queste funzioni; con una versione precedente risultano non disponibili. Ubuntu 24.04 e 26.04 hanno già una versione adatta.
  - **Metadati Git**: fuori da **Accesso completo** lo strumento di scrittura di Kira, e ora anche quelli di Claude Code, non crea più metadati Git, compreso un file `HEAD`. Dettagli in [Permessi e sicurezza](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/PERMESSI_E_SICUREZZA.md#pagine-web-e-file-come-dati-non-fidati).
- **Anteprima Markdown del Canvas senza download**: l'anteprima usa lo stesso renderer della chat. Le immagini compaiono come testo e nessun indirizzo viene contattato senza un tuo clic; il motore dell'interfaccia carica soltanto risorse locali.
- **Codex con i permessi più bassi**:
  - **Su Linux** (anche in WSL2) con Codex 0.162.1 o successivo, in **Sola lettura** e **Scrittura nel progetto** i comandi eseguiti da Codex leggono e scrivono solo nel progetto. Se Codex non conferma questo limite, la richiesta non parte. Kira toglie a fine turno le cartelle vuote che la sandbox di Codex crea nel progetto.
  - **Nella chat** Kira indica quando Codex esegue comandi nella sua sandbox e, su Windows nativo, che quei comandi possono leggere tutti i file del tuo utente. Con versioni di Codex precedenti alla 0.162.1 vale lo stesso anche su Linux. Dettagli in [Permessi e sicurezza](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/PERMESSI_E_SICUREZZA.md#codex-con-i-permessi-più-bassi).
- **Installer Windows a 64 bit**: l'installer è ora un programma a 64 bit con un manifest che non chiede diritti di amministratore. La build si ferma se uno dei due manca.

---

## What's New in Kira Desktop 0.32.3

- **Security: Git without project programs**:
  - **What changes**: Kira no longer runs any program named by a project's Git configuration when it runs Git for the **Changes** panel, the `@git` and `@git:log` mentions, Canvas hunks and checkpoints. A folder that merely looks like a repository is refused. Updating is recommended to everyone who opens downloaded or shared folders in Kira.
  - **Git 2.38 or later**: required for these features; with an earlier version they are unavailable. Ubuntu 24.04 and 26.04 already ship a suitable version.
  - **Git metadata**: outside **Full access** Kira's write tool, and now Claude Code's write tools too, no longer create Git metadata, including a `HEAD` file. Details in [Permissions and security](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/PERMISSIONS_AND_SECURITY.md#web-pages-and-files-as-untrusted-data).
- **Canvas Markdown preview without downloads**: the preview uses the same renderer as the chat. Images appear as text and no address is contacted without your click; the interface engine loads only local resources.
- **Codex with the lowest permissions**:
  - **On Linux** (also in WSL2) with Codex 0.162.1 or later, in **Read only** and **Project write** the commands run by Codex read and write only inside the project. If Codex does not confirm this limit, the request does not start. At the end of the turn Kira removes the empty folders that the Codex sandbox creates in the project.
  - **In the chat** Kira says when Codex runs commands in its sandbox and, on native Windows, that those commands can read every file of your user. With Codex versions before 0.162.1 the same applies on Linux. Details in [Permissions and security](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/PERMISSIONS_AND_SECURITY.md#codex-with-the-lowest-permissions).
- **64-bit Windows installer**: the installer is now a 64-bit program with a manifest that does not ask for administrator rights. The build stops if either is missing.

---

## Installazione

| Sistema | Pacchetto |
| --- | --- |
| **Windows 10 / 11 (64 bit, nativo)** | `kira-desktop_windows_amd64_setup.exe` |
| **Ubuntu 24.04 LTS** (anche in WSL2 su Windows) | `kira-desktop_ubuntu24.04_amd64.deb` |
| **Ubuntu 26.04 LTS** | `kira-desktop_ubuntu26.04_amd64.deb` |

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
kira
```

Su Ubuntu 26.04 usa `kira-desktop_ubuntu26.04_amd64.deb`. Tutte le istruzioni per Windows nativo, Linux e WSL2 sono in
[Installazione](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/INSTALLAZIONE.md).
Se aggiorni da una versione precedente, segui la
[procedura di aggiornamento](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/INSTALLAZIONE.md#aggiornamento).

## Installation

| System | Package |
| --- | --- |
| **Windows 10 / 11 (64-bit, native)** | `kira-desktop_windows_amd64_setup.exe` |
| **Ubuntu 24.04 LTS** (also in WSL2 on Windows) | `kira-desktop_ubuntu24.04_amd64.deb` |
| **Ubuntu 26.04 LTS** | `kira-desktop_ubuntu26.04_amd64.deb` |

Download [`kira-desktop_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe) on Windows 10/11, or use the commands above on Ubuntu 24.04 / 26.04.
Full instructions for native Windows, Linux, and WSL2 are in
[Installation](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md).
If you upgrade from an earlier version, follow the
[upgrade procedure](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md#upgrading).
