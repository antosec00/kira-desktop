## Novità in Kira Desktop 0.47.0

- **Kira Terminal da sola**: Kira Terminal si installa anche senza la finestra, per esempio su un server o su un computer che usi via SSH. Ha lo stesso servizio, gli stessi progetti, chat, permessi e provider, le immagini allegate, `kira -p`, `kira doctor`, `kira rpc` e `kira stop-service`. La finestra, l'icona vicino all'orologio, Kira Spotlight, il browser di Kira e Computer, Studio, il Canvas e la modifica delle immagini ci sono solo in Kira Desktop: Kira non li propone e, se li chiedi, lo dice in una riga.
- **Passare da un'edizione all'altra**: chiudi Kira (finestra e terminali) e installa l'altra edizione; profilo, chat e accessi restano. Su Ubuntu `apt` chiede prima di togliere l'edizione installata; su Windows l'installer di Kira Desktop prende il posto di Kira Terminal, mentre quello di Kira Terminal, sopra Kira Desktop, chiede prima di sostituirla. Se il servizio dell'edizione di prima è ancora acceso e non lavora, Kira lo ferma e avvia il suo, anche quando i file di prima non ci sono più. Su Ubuntu Kira Terminal toglie al primo avvio la voce dell'avvio all'accensione lasciata da Kira Desktop, se è quella di Kira.
- **Aggiornamenti dal terminale**, in Kira Desktop e in Kira Terminal: all'avvio, al massimo una volta al giorno, una riga dice che c'è una versione nuova. Il controllo segue l'impostazione **Cerca aggiornamenti all'avvio e ogni giorno**: nella finestra in **Impostazioni → Dati locali → Aggiornamenti**, in Kira Terminal con `/aggiorna spento` e `/aggiorna acceso`. `/aggiorna` controlla subito. `kira update` scarica il file della tua edizione, ne verifica firma e impronta e lo installa solo dopo la tua conferma; su Ubuntu ti mostra prima il comando `sudo apt install` esatto. Mentre l'aggiornamento lavora, nessuna finestra e nessun `kira` riaccende il servizio: dicono «Kira si sta aggiornando: riprova tra poco.». Con Kira Desktop aperta (la finestra, o solo l'icona vicino all'orologio), `kira update` non installa e ti chiede di aggiornare dalla finestra (**Impostazioni → Dati locali → Aggiornamenti**) oppure di chiuderla e riprovare.
- **Su Windows** la console classica mostra i colori di Kira Terminal, e un carattere che la console non sa scrivere non ferma più Kira: quando l'uscita va in un file o in un altro programma è in UTF-8, e il JSON solo in caratteri ASCII.
- **Pacchetti per Ubuntu**: i comandi e il servizio di Kira non scrivono più file nella cartella del programma, anche quando Kira gira come root, e il pacchetto porta con sé il codice Python già compilato. Dopo un aggiornamento gira sempre il codice nuovo, e `apt remove` non lascia la cartella in `/opt`.
- **Le immagini allegate** sono preparate in modo nuovo, senza le librerie della finestra: stesse regole di prima (orientamento, colori convertiti in sRGB, dimensioni e peso massimi).

---

## What's New in Kira Desktop 0.47.0

- **Kira Terminal alone**: Kira Terminal can also be installed without the window, for example on a server or on a computer you use over SSH. It has the same service, the same projects, chats, permissions and providers, image attachments, `kira -p`, `kira doctor`, `kira rpc` and `kira stop-service`. The window, the icon next to the clock, Kira Spotlight, Kira's browser and Computer, Studio, the Canvas and picture editing are only in Kira Desktop: Kira does not offer them and, if you ask for them, says so in one line.
- **Switching from one edition to the other**: close Kira (window and terminals) and install the other edition; profile, chats and sign-ins stay. On Ubuntu `apt` asks before it removes the installed edition; on Windows the Kira Desktop installer takes Kira Terminal's place, while the Kira Terminal installer, over Kira Desktop, asks before replacing it. If the previous edition's service is still running and idle, Kira stops it and starts its own, also when the previous files are gone. On Ubuntu Kira Terminal removes at its first start the start-at-login entry left by Kira Desktop, if it is Kira's.
- **Updates from the terminal**, in Kira Desktop and in Kira Terminal: at start, at most once a day, one line says a new version is out. The check follows the **Check for updates at launch and every day** setting: in the window under **Settings → Local data → Updates**, in Kira Terminal with `/update off` and `/update on`. `/update` checks right away. `kira update` downloads your edition's file, verifies its signature and checksum, and installs it only after you confirm; on Ubuntu it first shows you the exact `sudo apt install` command. While the update runs, no window and no `kira` starts the service again: they say «Kira is updating: try again shortly.». With Kira Desktop open (the window, or only the icon by the clock), `kira update` installs nothing and asks you to update from the window (**Settings → Local data → Updates**) or to close it and try again.
- **On Windows** the classic console shows Kira Terminal's colours, and a character the console cannot write no longer stops Kira: when the output goes to a file or another program it is UTF-8, and JSON only ASCII characters.
- **Ubuntu packages**: Kira's commands and service no longer write files in the program's folder, also when Kira runs as root, and the package brings Kira's Python code already compiled. After an upgrade the new code always runs, and `apt remove` leaves no folder in `/opt`.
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
