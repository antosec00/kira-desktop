## Novità in Kira Desktop 0.46.0

- **Kira Terminal**: la stessa Kira nel terminale, con gli stessi modelli, account, progetti e chat della finestra. Una chat iniziata nel terminale la ritrovi nella finestra, e viceversa.
  - **Come si apre:** scrivi `kira` nella cartella del progetto; `kira -c` continua l'ultima chat. Per gli script, `kira -p "richiesta"` manda una sola richiesta e stampa la risposta, e con `--json` la stampa in JSON. C'è anche la voce **Kira Terminal** nel menu Start di Windows (si apre in Windows Terminal, se c'è) e nel menu delle applicazioni su Linux.
  - **Esc** ferma Kira; durante una decisione lo fa anche Ctrl+C.
  - **Quando Kira ti chiede un permesso**, per esempio per agire su una pagina web con il suo browser, la richiesta arriva in un riquadro: scegli con la lettera o con ↑↓ e confermi con Invio. Lo stesso vale per le sue domande con delle scelte. Niente di quello che stai scrivendo prende la decisione al posto tuo.
  - **Il campo di testo** funziona come un normale campo: selezione con il mouse e con Maiusc+frecce, Ctrl+C per copiare, Ctrl+Z per annullare.
  - **Ctrl+O** mostra i dettagli: della decisione in corso, oppure degli strumenti dell'ultimo turno, con i comandi interi e la loro uscita.
  - **In Windows Terminal** la scheda dice cosa fa Kira («lavora», «aspetta te», «finito») e il cerchio di avanzamento gira mentre lavora.
  - Con `kira -p` e `--json`, se una richiesta non riesce, il messaggio riporta anche la spiegazione del provider, come nella finestra.
  - **Kira sa di essere nel terminale:** il Canvas c'è solo nella finestra, quindi nel terminale Kira non lo usa e mette i contenuti nella risposta o, se il permesso lo consente, nei file del progetto.
- **Il comando della finestra cambia:** prima `kira` apriva la finestra, ora apre Kira Terminal. La finestra si apre con `kira-desktop` oppure, come sempre, dall'icona e dal menu. Se avevi uno script o un collegamento che usava `kira` per aprire la finestra, cambialo in `kira-desktop`. Comandi come `kira doctor` o `kira stop-service` funzionano con tutti e due i nomi.
- **Su Windows `kira` e `kira-desktop` funzionano in ogni terminale**, come su Linux: l'installazione aggiunge i due comandi al `PATH` del tuo utente. Valgono nei terminali aperti dopo l'installazione o l'aggiornamento; chi aggiorna dalla 0.45 non deve fare niente.
- **Su Windows** un comando di Kira in una pipe, per esempio `kira rpc … | findstr …`, ora finisce subito anche quando accende il servizio di Kira; prima poteva restare in attesa.

**Se arrivi da una versione precedente alla 0.45.3:** questa versione contiene anche la correzione di sicurezza della 0.45.3: Kira non esegue file Python della cartella da cui la avvii.

---

## What's New in Kira Desktop 0.46.0

- **Kira Terminal**: the same Kira in the terminal, with the same models, accounts, projects and chats as the window. A chat started in the terminal is in the window too, and the other way round.
  - **How to open it:** type `kira` in the project's folder; `kira -c` continues the latest chat. For scripts, `kira -p "request"` sends one request and prints the answer, and with `--json` prints it as JSON. There is also a **Kira Terminal** entry in the Windows Start menu (it opens in Windows Terminal, if you have it) and in the application menu on Linux.
  - **Esc** stops Kira; during a decision Ctrl+C does too.
  - **When Kira asks for a permission**, for example to act on a web page with its browser, the request comes in a box: choose with the letter or with ↑↓ and confirm with Enter. The same goes for its questions with choices. Nothing you are typing takes the decision for you.
  - **The text field** works like an ordinary field: selection with the mouse and with Shift+arrows, Ctrl+C to copy, Ctrl+Z to undo.
  - **Ctrl+O** shows the details: of the decision on screen, or of the last turn's tools, with whole commands and their output.
  - **In Windows Terminal** the tab says what Kira is doing ("working", "waiting for you", "done") and the progress circle turns while it works.
  - With `kira -p` and `--json`, when a request fails, the message also gives the provider's explanation, as in the window.
  - **Kira knows it is in the terminal:** the Canvas exists only in the window, so in the terminal Kira does not use it and puts the content in its reply or, if the permission allows it, in the project's files.
- **The window's command changes:** `kira` used to open the window, now it opens Kira Terminal. The window opens with `kira-desktop` or, as always, from the icon and the menu. If you had a script or a shortcut that used `kira` to open the window, change it to `kira-desktop`. Commands such as `kira doctor` or `kira stop-service` work with both names.
- **On Windows `kira` and `kira-desktop` work in every terminal**, as on Linux: the installation adds the two commands to your user's `PATH`. They work in terminals opened after installing or updating; updating from 0.45 needs nothing from you.
- **On Windows** a Kira command in a pipe, for example `kira rpc … | findstr …`, now ends at once even when it starts Kira's service; before, it could keep waiting.

**If you are coming from a version before 0.45.3:** this version also includes the security fix of 0.45.3: Kira no longer runs Python files from the folder you start it in.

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

Download [`kira-desktop_windows_amd64_setup.exe`](https://github.com/__REPOSITORY__/releases/download/__TAG__/kira-desktop_windows_amd64_setup.exe) on Windows 10/11, or use the commands above on Ubuntu 24.04 / 26.04.
Full instructions for native Windows, Linux, and WSL2 are in
[Installation](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md).
If you upgrade from an earlier version, follow the
[upgrade procedure](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md#upgrading).
