## Novità in Kira Desktop e Terminal 0.52.1

Questa versione migliora la ripresa del lavoro, soprattutto nelle chat lunghe e nei progetti con più agenti.

- **Obiettivi autonomi.** In **Obiettivo della chat → Cicli massimi** scegli 1, 3, 5, 10 o 20 cicli, oppure lascia **Senza limite**. Kira controlla le soglie della chat prima di avviare un nuovo ciclo o un’automazione. Le richieste manuali e il lavoro già avviato possono superarle.
- **Team.** Kira Cloud compare nel selettore dei provider compatibili. Se il primo piano fallisce, alla ripresa il coordinatore può ancora formare il gruppo. Le bozze dei messaggi conservano il destinatario.
- **Ricerca e memoria.** Puoi riprendere anche una bozza senza titolo. Cambiando progetto si azzera la ricerca. Su Windows è stato corretto un falso allarme durante la verifica di file già salvati.
- **Chat lunghe.** Kira aggiorna i consumi e l’indice delle risposte senza rileggere tutta la cronologia a ogni nuovo messaggio.
- **Download facoltativo.** In **Impostazioni → Dati locali → Aggiornamenti** puoi far scaricare a Kira Desktop le prossime versioni mentre lavori. La funzione è disattivata in partenza. Per installare premi **Aggiorna ora**.
- **Aggiornamenti.** Su Windows, se la sostituzione delle cartelle del programma fallisce, l’installer tenta di ripristinare la versione precedente. Su Ubuntu lo script di installazione controlla il servizio anche quando manca il comando di avvio.

---

## What's new in Kira Desktop and Terminal 0.52.1

This release improves how Kira resumes work, especially in long chats and projects with multiple agents.

- **Autonomous goals.** In the chat goal panel, use **Maximum cycles** to choose 1, 3, 5, 10 or 20 cycles, or leave **No limit** selected. Kira checks chat thresholds before starting a new cycle or automation. Manual requests and work already underway can exceed them.
- **Teams.** Kira Cloud appears in the list of compatible providers. If the first plan fails, the coordinator can still assemble the team on resume. Message drafts keep their intended recipient.
- **Research and memory.** Resume untitled drafts and start with a clear search when switching projects. Windows file verification no longer reports a false conflict for previously saved files.
- **Long chats.** Kira updates usage and the reply index without scanning the entire chat after every new message.
- **Optional downloads.** In **Settings → Local data → Updates**, Kira Desktop can download future versions while you work. This option is off by default. Click **Update now** to install.
- **Updates.** If the Windows installer cannot replace the program folders, it tries to restore the previous version. The Ubuntu installation script checks the service even when the launcher is missing.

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
