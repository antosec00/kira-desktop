## Novità in Kira Desktop 0.47.0

- **Kira Terminal da sola**: Kira Terminal si installa anche senza la finestra, per esempio su un server o su un computer che usi via SSH. Ha lo stesso servizio, gli stessi progetti, chat, permessi e provider, le immagini allegate, `kira -p`, `kira doctor`, `kira rpc` e `kira stop-service`. La finestra, l'icona vicino all'orologio, Kira Spotlight, il browser di Kira e Computer, Studio, il Canvas e la modifica delle immagini ci sono solo in Kira Desktop: Kira non li propone e, se li chiedi, lo dice in una riga.
- **Passare da un'edizione all'altra**: installa l'altra edizione; profilo, chat e accessi restano. Se il servizio dell'edizione di prima è ancora acceso e non lavora, Kira lo ferma e avvia il suo, anche quando i file di prima non ci sono più.
- **Aggiornamenti dal terminale**, in Kira Desktop e in Kira Terminal: all'avvio, al massimo una volta al giorno e se nella finestra il controllo degli aggiornamenti è acceso, una riga dice che c'è una versione nuova. `/aggiorna` controlla subito. `kira update` scarica il file della tua edizione, ne verifica firma e impronta e lo installa solo dopo la tua conferma; su Ubuntu ti mostra prima il comando `sudo apt install` esatto.
- **Le immagini allegate** sono preparate in modo nuovo, senza le librerie della finestra: stesse regole di prima (orientamento, colori convertiti in sRGB, dimensioni e peso massimi).

---

## What's New in Kira Desktop 0.47.0

- **Kira Terminal alone**: Kira Terminal can also be installed without the window, for example on a server or on a computer you use over SSH. It has the same service, the same projects, chats, permissions and providers, image attachments, `kira -p`, `kira doctor`, `kira rpc` and `kira stop-service`. The window, the icon next to the clock, Kira Spotlight, Kira's browser and Computer, Studio, the Canvas and picture editing are only in Kira Desktop: Kira does not offer them and, if you ask for them, says so in one line.
- **Switching from one edition to the other**: install the other edition; profile, chats and sign-ins stay. If the previous edition's service is still running and idle, Kira stops it and starts its own, also when the previous files are gone.
- **Updates from the terminal**, in Kira Desktop and in Kira Terminal: at start, at most once a day and if the update check is on in the window, one line says a new version is out. `/update` checks right away. `kira update` downloads your edition's file, verifies its signature and checksum, and installs it only after you confirm; on Ubuntu it first shows you the exact `sudo apt install` command.
- **Image attachments** are prepared in a new way, without the window's libraries: the same rules as before (orientation, colours converted to sRGB, maximum size and weight).

---

## Installazione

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
| **Kira Terminal alone** (without the window) | `kira-terminal_windows_amd64_setup.exe`, `kira-terminal_ubuntu24.04_amd64.deb`, `kira-terminal_ubuntu26.04_amd64.deb` |

Download [`kira-desktop_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe) on Windows 10/11, or use the commands above on Ubuntu 24.04 / 26.04.
Full instructions for native Windows, Linux, and WSL2 are in
[Installation](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md).
If you upgrade from an earlier version, follow the
[upgrade procedure](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md#upgrading).
