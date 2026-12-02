## Novità in Kira Desktop 0.35.0

- **Invia feedback**: nel menu **Aiuto** (e nelle **Azioni**, Ctrl+Shift+P) c'è **Invia feedback…**. Scegli Idea, Problema o Altro e scrivi il messaggio.
  - L'email per la risposta è facoltativa. La usiamo solo per risponderti.
  - I dettagli tecnici partono solo se spunti la casella.
  - Prima dell'invio vedi il testo esatto che parte. Niente parte prima di **Conferma e invia**.
  - Dopo l'invio ricevi un codice `FB-…`. Se l'invio non riesce, il testo resta e c'è **Riprova**.
  - Funziona anche con le statistiche anonime spente e non conta l'installazione.
- **Segnalazioni di errore più pulite**: i nomi utente nei percorsi spariscono anche con spazi e accenti, nel JSON, in `C:/Users`, `/mnt/c/Users`, `/Users` e `/home`. Le email nei dettagli tecnici diventano `[EMAIL]`.
- **Codice ricevuta solo se il report è salvato**: se il servizio non salva la segnalazione, l'app lo dice e non mostra un codice.
- **DeepSeek Web, token scaduto**: invece di un errore generico compare «Token web DeepSeek scaduto: ricollegalo». Kira dimentica il token scaduto.
- **Accesso a Kira Cloud senza browser**: se il browser non si apre, il pannello mostra il link con **Copia link**. Lo incolli nel browser e Kira Desktop si collega da solo.

---

## What's New in Kira Desktop 0.35.0

- **Send feedback**: the **Help** menu (and **Actions**, Ctrl+Shift+P) has **Send feedback…**. Choose Idea, Problem or Other and write your message.
  - The email for a reply is optional. We use it only to reply to you.
  - Technical details are sent only if you tick the box.
  - Before sending you see the exact text that goes out. Nothing leaves before **Confirm and send**.
  - After sending you get an `FB-…` code. If sending fails, your text stays and there is **Try again**.
  - It works with anonymous statistics turned off and never counts the installation.
- **Cleaner error reports**: user names in paths are removed also with spaces and accents, in JSON, in `C:/Users`, `/mnt/c/Users`, `/Users` and `/home`. Emails in technical details become `[EMAIL]`.
- **Receipt code only for saved reports**: if the service does not save a report, the app says so and shows no code.
- **DeepSeek Web, expired token**: instead of a generic error you see "DeepSeek web token expired: connect it again". Kira forgets the expired token.
- **Kira Cloud sign-in without a browser**: if the browser does not open, the panel shows the link with **Copy link**. Paste it into your browser and Kira Desktop connects by itself.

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
