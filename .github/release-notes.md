## Novità in Kira Desktop 0.37.0

- **Interfaccia più ordinata**: le funzioni sono le stesse, disposte con meno ingombro.
- **Colonna di lettura**: i messaggi stanno in una colonna centrale che segue la dimensione del testo scelta. I tuoi messaggi sono fumetti compatti a destra. Copia e Testo sono icone che compaiono al passaggio del mouse o con Tab, e restano visibili sull'ultima risposta di Kira. «Conversazione a tutta larghezza» resta disponibile in Impostazioni → Aspetto.
- **Ragionamento dentro la risposta**: il riepilogo del ragionamento è una riga chiusa sotto l'intestazione della risposta di Kira e si apre con un clic. I dettagli dell'esecuzione si aprono dalle azioni della risposta o dal suo stato. La riga di attività sopra il campo di scrittura mostra solo ciò che è in corso o chiede attenzione.
- **Campo di scrittura su una riga**: «+», modalità, modello, cerchio del contesto, microfono e Invia. Gli strumenti delle due file di icone sotto il campo sono ora nel menu «+» (allegati, file del progetto, cattura, browser, canvas, studio, memoria, domande, conoscenza, team; in «Altro» uso e costi, contesto, artefatti, coda, trigger, anima e altre azioni). Domande, team, trigger attivi e coda restano visibili accanto al modello quando servono.
- **Barra in alto a icone**: Ricerca, Riprendi, Azioni, Dettagli e tema, con il nome al passaggio del mouse. Il menu «⋯» raccoglie i comandi usati di rado: esportazioni, cartella del progetto, nuovo progetto, account e impostazioni. Nella barra laterale **Nuova chat** (Ctrl+Shift+N) e «+» accanto a Progetti.
- **Scheda account**: in fondo alla barra laterale nome, piano e saldo, mostrato una volta sola. Un clic apre il pannello dell'account.
- **Costi di Kira Cloud in euro**: sotto il campo di scrittura «Questa chat: 0,02 €»; lo stesso importo compare nel cerchio del contesto e in Uso e costi. Gli altri provider a consumo mantengono la propria valuta.
- **Stato del messaggio tradotto**: l'intestazione della risposta mostra per esempio «Sto rispondendo…» invece di una parola interna in inglese.
- **Nome del modello leggibile**: il chip del modello mostra il nome (per esempio «Kira Cloud · GLM 5.4»); identificativo e livello di ragionamento restano nel suggerimento.
- **Guide e immagini** aggiornate alla nuova interfaccia.

---

## What's New in Kira Desktop 0.37.0

- **A tidier interface**: the same features, laid out with less clutter.
- **Reading column**: messages sit in a centered column that follows the chosen text size. Your messages are compact bubbles on the right. Copy and Text are icons that appear on hover or with Tab, and stay visible on Kira's latest reply. "Full-width conversation" is still available in Settings → Appearance.
- **Reasoning inside the reply**: the reasoning summary is a closed line under the header of Kira's reply and opens with a click. The run's details open from the reply's actions or from its state. The activity row above the composer shows only what is running or needs attention.
- **One-row composer**: "+", mode, model, context ring, microphone and Send. The tools of the two icon rows under the composer are now in the "+" menu (attachments, project files, capture, browser, canvas, studio, memory, questions, knowledge, team; under "More" usage and costs, context, artifacts, queue, triggers, soul and more actions). Questions, team, active triggers and the queue stay visible next to the model when they need you.
- **Icon top bar**: Research, Resume, Actions, Details and the theme, with their names on hover. The "⋯" menu holds the rarely used commands: exports, project folder, new project, account and settings. In the sidebar, **New chat** (Ctrl+Shift+N) and "+" next to Projects.
- **Account card**: at the bottom of the sidebar, name, plan and balance, shown once. A click opens the account panel.
- **Kira Cloud costs in euro**: "This chat: 0.02 €" under the composer; the same amount appears in the context ring and in Usage and costs. Other pay-per-use providers keep their own currency.
- **Translated message state**: the reply header shows, for example, "Responding…" instead of an internal word.
- **Readable model name**: the model chip shows the name (for example "Kira Cloud · GLM 5.4"); the identifier and the reasoning level stay in the tooltip.
- **Guides and images** updated for the new interface.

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
