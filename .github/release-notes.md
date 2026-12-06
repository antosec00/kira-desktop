## Novità in Kira Desktop 0.38.0

- **Pannello di lavoro**: accanto alla chat, al posto di «Dettagli», con tre schede. **Sessione**: modello e livello di ragionamento, contesto usato, costi della chat e saldo, coda, permessi e cartella del progetto. **File**: i file che Kira ha letto o modificato in questa chat, poi gli artefatti del progetto. **Attività**: le ultime azioni di Kira con il loro esito; un clic mostra l'operazione nella chat. Si apre con l'ultima icona della barra in alto, con Visualizza → Mostra pannello di lavoro o con Ctrl+Shift+D; Esc lo chiude. Nelle finestre strette si apre sopra la chat. Parte chiuso e Kira ricorda la scelta.
- **Ricevute compatte**: le operazioni di Kira in una richiesta si leggono in una riga, per esempio «Ha letto 2 file · eseguito 1 comando», con la spunta quando l'esito è positivo o l'esito scritto accanto. Un clic su Dettagli apre le singole ricevute.
- **Importi nella lingua dell'interfaccia**: «14,20 €» in italiano e «14.20 €» in inglese, nella scheda dell'account, sotto il campo di scrittura e in Uso e costi.
- **Tempi relativi tradotti**: accanto a chat e progetti «5 min», «3 h», «4 g», «1 mese».
- **Esempio di codice tradotto** nell'anteprima di Impostazioni → Aspetto.
- **Guida inglese con immagini in inglese**.
- **Guide e immagini** aggiornate al pannello di lavoro e alle ricevute compatte.

---

## What's New in Kira Desktop 0.38.0

- **Work panel**: beside the chat, in place of "Details", with three tabs. **Session**: model and reasoning level, context used, the chat's costs and balance, queue, permissions and project folder. **Files**: the files Kira read or changed in this chat, then the project artifacts. **Activity**: Kira's latest actions with their outcome; a click shows the operation in the chat. It opens from the last icon of the top bar, from View → Show work panel or with Ctrl+Shift+D; Esc closes it. On narrow windows it opens over the chat. It starts closed and Kira remembers the choice.
- **Compact receipts**: Kira's operations in a request read as one line, for example "Read 2 files · ran 1 command", with a tick when the outcome is positive or the outcome written beside it. A click on Details opens the individual receipts.
- **Amounts in the interface language**: "14.20 €" in English and "14,20 €" in Italian, in the account card, under the composer and in Usage and costs.
- **Translated relative times**: beside chats and projects "5 min", "3 h", "4 d", "1 mo".
- **Translated code sample** in the Settings → Appearance preview.
- **English guide with English screenshots**.
- **Guides and images** updated for the work panel and the compact receipts.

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
