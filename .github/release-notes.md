## Novità in Kira Desktop 0.43.0

- **Kira vicino all'orologio**: quando chiudi la finestra con la X, Kira resta accesa con la sua icona nell'area di notifica, vicino all'orologio, e finisce il lavoro: risposte, coda, Team e obiettivi. La prima volta Kira ti chiede che cosa deve fare la X (**Resta vicino all'orologio** o **Esci da Kira**); poi la scelta si cambia in **Impostazioni → Finestra e file**. Un clic sull'icona riapre la finestra. Il **pallino arancione** sull'icona dice che Kira sta lavorando, e il menu dell'icona dice che cosa sta facendo; mentre Kira Local (anteprima) è acceso, dal menu puoi spegnerlo con **Spegni Kira Local**. A finestra chiusa un avviso ti dice quando una risposta è pronta o quando Kira aspetta te: l'avviso dice solo il nome della chat, mai il testo della risposta. **Esci da Kira** (menu dell'icona, menu **File** o **Ctrl+Q**) chiude tutto e non resta mai appesa; se Kira sta lavorando puoi scegliere **Esci quando ha finito**. **Avvia Kira all'accensione, vicino all'orologio** è in **Impostazioni → Finestra e file** ed è spento di serie. Il programma di installazione chiude anche Kira nascosta vicino all'orologio, e la disinstallazione toglie l'avvio all'accensione. Su Linux l'icona richiede un'area di notifica: dove non c'è, la X chiude Kira del tutto.
- **Icona nitida**: la nuova icona di Kira, la sua testa con il collare su una tessera scura, è nitida a ogni dimensione: nella barra delle applicazioni, nei collegamenti, nel programma di installazione e nei menu di Linux. Vicino all'orologio, alle dimensioni più piccole, si vede il muso di Kira.
- **Kira Local (anteprima)**: Kira divide meglio il modello tra scheda video e RAM.
  - È più veloce con i testi lunghi, quando sulla scheda video c'è posto.
  - Lascia sempre circa 1 GB libero sulla scheda video per il desktop, il browser e la finestra di Kira.
  - La memoria in cui llama-server tiene le conversazioni passate, per riprenderle senza rileggerle, ha un limite calcolato sulla RAM del PC, e Kira la conta.
  - Prima di partire Kira controlla che ci sia memoria a sufficienza. Su Windows, se il file di paging ha una dimensione fissa ed è troppo piccolo, Kira non avvia il modello e spiega come sistemare: lasciare a Windows la gestione del file di paging, allargarlo o chiudere qualche programma.
- **Windows**: il registro del servizio non si riempie più di avvisi innocui quando una connessione viene chiusa dall'altra parte (WinError 10053 e 10054).
- **Guide aggiornate**: Guida utente, Provider, Chat e strumenti, Team, Obiettivi autonomi, Installazione, Sviluppo, Contratti e Architettura descrivono le novità; la tabella delle guide non si spezza più in due.

---

## What's New in Kira Desktop 0.43.0

- **Kira by the clock**: when you close the window with the X, Kira stays on with its icon in the notification area, by the clock, and finishes the work: answers, queue, Teams and goals. The first time, Kira asks what the X should do (**Keep it by the clock** or **Quit Kira**); after that the choice is in **Settings → Window and files**. A click on the icon opens the window again. The **orange dot** on the icon says Kira is working, and the icon's menu says what it is doing; while Kira Local (preview) is on, you can turn it off from the menu with **Turn off Kira Local**. With the window closed, a notice tells you when an answer is ready or when Kira needs you: it names only the chat, never the text of the answer. **Quit Kira** (the icon's menu, the **File** menu or **Ctrl+Q**) closes everything and never hangs; if Kira is working you can choose **Quit when done**. **Start Kira with the computer, by the clock** is in **Settings → Window and files** and is off by default. The installer also closes Kira when it is hidden by the clock, and uninstalling removes the start with the computer. On Linux the icon needs a notification area: where there is none, the X quits Kira completely.
- **Sharp icon**: Kira's new icon, her head and collar on a dark tile, is sharp at every size: on the taskbar, in the shortcuts, in the installer and in the Linux menus. By the clock, at the smallest sizes, you see Kira's muzzle.
- **Kira Local (preview)**: Kira splits the model better between the graphics card and RAM.
  - It is faster with long texts, when the graphics card has room.
  - It always leaves about 1 GB of the graphics card free for the desktop, the browser and Kira's window.
  - The memory where llama-server keeps past conversations, to resume them without reading them again, has a limit based on the computer's RAM, and Kira counts it.
  - Before starting, Kira checks that there is enough memory. On Windows, if the page file has a fixed size and is too small, Kira does not start the model and explains how to fix it: let Windows manage the page file, make it larger or close some programs.
- **Windows**: the service log no longer fills with harmless notices when the other side closes a connection (WinError 10053 and 10054).
- **Updated guides**: User guide, Providers, Chat and tools, Teams, Autonomous goals, Installation, Development, Contracts and Architecture describe the changes; the table of guides no longer splits in two.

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
