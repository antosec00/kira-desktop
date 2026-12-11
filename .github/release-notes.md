## Novità in Kira Desktop 0.42.0

- **Editor delle immagini (Kira Cloud)**: sotto un'immagine creata da Kira Cloud, e ora anche sotto le tue foto (nel campo di testo o in un messaggio già inviato), **Modifica** apre una pagina sopra la chat. Puoi descrivere la modifica, cambiare lo stile (acquerello, fumetto, pixel art e altri), colorare con il pennello una zona da cambiare o da cancellare e allargare il formato. Ogni modifica diventa una versione nuova: **Prima** e **Dopo** le confrontano, l'originale non si perde e **Salva una copia…** salva in PNG quella che scegli. Il prezzo si vede prima di ogni modifica. Se il modello non consegna l'immagine non paghi nulla, e Kira non riprova da sola. Quando cambi solo una zona di una foto grande, il resto resta a piena risoluzione.
- **Conservazione dei dati per ogni modello (Kira Cloud)**: accanto a ogni modello Kira mostra se chi lo esegue conserva testi, immagini e audio: «Conservazione zero» (solo quando è garantita), «Senza conservazione zero» con i giorni quando sono dichiarati, oppure «Non dichiarato». L'etichetta è nell'elenco dei modelli, sulle schede della pagina **Modelli**, nell'editor e nella riga sotto il campo di testo; passandoci sopra con il mouse compare la spiegazione. Il filtro **Conservazione zero** mostra solo i modelli che non conservano i dati.
- **Foto del telefono**: una foto troppo pesante non viene più rifiutata. Kira la riduce solo quanto serve per allegarla e la scheda lo dice, per esempio «2560 × 1920 · ridotta da 4032 × 3024»; il file sul computer non cambia. Quattro foto stanno sempre nello stesso messaggio. Quando un'immagine non si può allegare, Kira dice perché e cosa fare nella lingua dell'interfaccia: per esempio, le foto HEIC dell'iPhone vanno esportate in JPEG.
- **Scelta dei provider al primo avvio (solo nelle installazioni nuove)**: in un'installazione nuova tutti i provider sono spenti e Kira non ne contatta nessuno finché non li accendi. Al primo avvio **Benvenuto in Kira** mostra che cosa ha trovato sul computer (scheda video, RAM, Ollama) con un controllo solo locale, consiglia fino a tre provider e offre un interruttore per tutti gli altri; si riapre da **Aiuto → Scegli i provider…**. **Se aggiorni da una versione precedente non cambia niente**: restano accesi i provider di prima e la finestra non compare. Un provider spento non viene contattato, e accessi e chiavi salvati restano. Se accedi al tuo account Kira con Kira Cloud spento, Kira lo accende prima di accedere e te lo dice.
- **Kira Local**: per riconoscere la scheda video Kira avvia `nvidia-smi` solo dalle cartelle di sistema e riconosce Vulkan dal suo file, senza mai usare programmi della cartella corrente.
- **Guide aggiornate**: Provider, Guida utente, Chat e strumenti, Installazione, Contratti e Architettura descrivono le novità.

---

## What's New in Kira Desktop 0.42.0

- **Picture editor (Kira Cloud)**: under a picture Kira Cloud made, and now also under your own photos (in the text field or in a message already sent), **Edit** opens a page over the chat. You can describe the change, change the style (watercolour, comic, pixel art and more), paint with the brush an area to change or to erase, and widen the format. Every edit becomes a new version: **Before** and **After** compare them, the original is never lost, and **Save a copy…** saves the one you choose as PNG. You see the price before every edit. If the model does not deliver the picture you pay nothing, and Kira does not retry on its own. When you change only an area of a large photo, the rest stays at full resolution.
- **Data retention for every model (Kira Cloud)**: next to every model Kira shows whether whoever runs it keeps text, images and audio: "Zero data retention" (only when it is guaranteed), "No zero data retention" with the days when they are declared, or "Not declared". The label is in the model list, on the cards of the **Models** page, in the editor and on the line under the text field; hover over it for the explanation. The **Zero data retention** filter shows only the models that keep no data.
- **Phone photos**: a photo that is too heavy is no longer refused. Kira reduces it only as much as needed to attach it, and its card says so, for example "2560 × 1920 · reduced from 4032 × 3024"; the file on your computer does not change. Four photos always fit in the same message. When an image cannot be attached, Kira says why and what to do in the interface language: for example, iPhone HEIC photos need to be exported as JPEG.
- **Choosing providers at first start (new installations only)**: in a new installation every provider is off and Kira contacts none of them until you turn them on. At first start **Welcome to Kira** shows what it found on the computer (graphics card, RAM, Ollama) with a local-only check, recommends up to three providers and offers a switch for all the others; it opens again from **Help → Choose providers…**. **If you upgrade from an earlier version nothing changes**: the providers you had on stay on and the window does not appear. A provider that is off is never contacted, and saved sign-ins and keys stay. If you sign in to your Kira account while Kira Cloud is off, Kira turns it on first and tells you.
- **Kira Local**: to recognise the graphics card Kira starts `nvidia-smi` only from the system folders and recognises Vulkan from its file, never using programs from the current folder.
- **Updated guides**: Providers, User guide, Chat and tools, Installation, Contracts and Architecture describe the changes.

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
