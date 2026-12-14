## Novità in Kira Desktop 0.45.3

- **Correzione di sicurezza: Kira non esegue più file Python della cartella da cui la avvii.** Prima, se avviavi Kira da un terminale dentro una cartella con certi file Python, per esempio quella di un progetto, Kira poteva eseguirli come se fossero suoi, con accesso alle chiavi dei tuoi account. Ora li ignora.
  - **Chi era interessato:** su Windows, chi avviava Kira dal terminale con `kira.cmd`; su ogni sistema, chi la avvia da una copia del codice. Chi apre Kira dall'icona o dal menu Start non era interessato, e nemmeno il pacchetto per Ubuntu (anche in WSL2).
- **Su Windows**, la cartella da cui avvii `kira.cmd` non resta più bloccata da Kira: ora si può rinominare o cancellare anche mentre Kira è aperta.

## Novità in Kira Desktop 0.45.2

- **Kira non si ferma più quando un comando esaurisce la memoria** (Linux): se un programma avviato dal modello usa tutta la RAM, il sistema chiude solo quel programma e Kira continua a lavorare. La ricevuta del comando lo dice: «Chiuso dal sistema per memoria esaurita».
- **Riavvii spiegati**: se Kira si riavvia da sola, la chat dice perché sulla richiesta interrotta, invece di un errore tecnico in inglese.
- **Aggiornamento senza passi a mano** (Linux): aggiornando da una versione precedente, Kira applica subito le nuove impostazioni del servizio.
- **Niente chiusure per sbaglio**: nella finestra «Esci da Kira» il pulsante pronto è «Annulla», e la tastiera non può confermare la chiusura appena la finestra compare.
- **Chiusura a lavoro finito sempre visibile**: mentre Kira aspetta di chiudersi, la finestra lo dice e offre «Annulla la chiusura»; anche il menu dell'icona vicino all'orologio mostra sempre «Annulla».

## Novità in Kira Desktop 0.45.1

- **Le chat molto lunghe si aprono di nuovo**: in alcuni casi, dopo «Caricamento chat», una chat lunga restava vuota. Ora si apre e va in fondo, all'ultimo messaggio.
- **Chat lunghissime veloci**: le chat con decine di migliaia di passaggi si aprono in circa un secondo, e aprire un riquadro con centinaia di passi è immediato.
- **Ogni passo resta consultabile**: la chat tiene fino a 10.000 righe invece di 600, e un riquadro chiuso conta come una riga sola.
- **Lavoro dal vivo leggero**: mentre Kira lavora per ore la finestra non rallenta più, la memoria resta contenuta e la chat rimane in fondo se ci sei.

## Novità in Kira Desktop 0.45.0

- **Un riquadro per turno nella chat**: tutto il lavoro di Kira in un turno sta in un solo riquadro, invece di un riquadro per ogni comando.
  - Mentre lavora, la riga dice per esempio **Al lavoro da 1 h 12 min · 32 comandi · 3 file letti**, con sotto il comando in corso e l'ultima cosa che Kira ha detto.
  - Alla fine diventa **Ha lavorato …**, e la risposta resta fuori dal riquadro, in primo piano.
  - Aperto, il riquadro mostra tutti i passi in ordine, con le frasi di Kira come titoletti.
- **Comandi leggibili**: al posto di «Esecuzione del comando · bash» vedi il comando vero, con la prima riga e «(+N righe)» per gli script lunghi. Vale nella chat, nel pannello **Attività** e nella riga **Sta eseguendo: …**. Quando il modello la scrive, sopra il comando compare anche una breve descrizione di cosa fa, ma il comando vero resta sempre visibile.
- **Errori a portata di clic**: gli errori non aprono più tutto il riquadro. La riga dice **1 errore**, e un clic ti porta al passo che non è riuscito.
- **Niente più righe vuote**: Kira non lascia più una risposta vuota dopo ogni passo fatto solo di strumenti, anche nelle chat che riapri dalla cronologia.
- **Chiavi nascoste**: nei comandi mostrati, chiavi e token già nascosti per sicurezza compaiono come «••••».
- **Uguale per tutti i provider**: Kira Cloud, Claude API, Google Cloud, Ollama, Kira Local (anteprima), Codex, Claude Code e gli altri. Con Claude Code compare anche la descrizione che scrive per ogni comando.

---

## What's New in Kira Desktop 0.45.3

- **Security fix: Kira no longer runs Python files from the folder you start it in.** Before, if you started Kira from a terminal inside a folder with certain Python files, such as a project's folder, Kira could run them as if they were its own, with access to your accounts' keys. Now it ignores them.
  - **Who was affected:** on Windows, anyone starting Kira from a terminal with `kira.cmd`; on any system, anyone starting it from a copy of the source code. Opening Kira from its icon or the Start menu was not affected, and neither was the Ubuntu package (also in WSL2).
- **On Windows**, the folder you start `kira.cmd` from is no longer held by Kira: it can now be renamed or deleted, even while Kira is open.

## What's New in Kira Desktop 0.45.2

- **Kira no longer stops when a command runs out of memory** (Linux): if a program started by the model uses all the RAM, the system ends only that program and Kira keeps working. The command's receipt says so: "Ended by the system because memory ran out".
- **Restarts explained**: if Kira restarts on its own, the chat says why on the interrupted request, instead of a technical error.
- **Updating needs no manual steps** (Linux): when updating from an earlier version, Kira applies the new service settings right away.
- **No accidental quitting**: in the "Quit Kira" window the ready button is "Cancel", and the keyboard cannot confirm quitting as soon as the window appears.
- **Closing when done, always visible**: while Kira waits to close, the window says so and offers "Cancel closing"; the menu of the icon next to the clock always shows "Cancel" too.

## What's New in Kira Desktop 0.45.1

- **Very long chats open again**: in some cases, after "Loading chat", a long chat stayed empty. Now it opens and goes to the bottom, at the last message.
- **Fast very long chats**: chats with tens of thousands of steps open in about a second, and opening a block with hundreds of steps is immediate.
- **Every step stays reviewable**: the chat keeps up to 10,000 rows instead of 600, and a closed block counts as a single row.
- **Light live work**: while Kira works for hours the window no longer slows down, memory stays contained and the chat stays at the bottom if you are there.

## What's New in Kira Desktop 0.45.0

- **One block per turn in the chat**: all of Kira's work in a turn sits in a single block, instead of one block for every command.
  - While it works, the line reads for example **Working for 1 h 12 min · 32 commands · 3 files read**, with the current command and the last thing Kira said underneath.
  - At the end it becomes **Worked for …**, and the answer stays outside the block, in front.
  - Opened, the block shows every step in order, with Kira's sentences as subheadings.
- **Readable commands**: instead of "Running the command · bash" you see the real command, with its first line and "(+N lines)" for long scripts. This applies in the chat, in the **Activity** panel and in the **Running: …** line. When the model writes one, a short description of what the command does appears above it, and the real command always stays visible.
- **Errors one click away**: errors no longer open the whole block. The line reads **1 error**, and a click takes you to the step that failed.
- **No more empty rows**: Kira no longer leaves an empty reply after each step made only of tools, also in chats you reopen from history.
- **Hidden keys**: in the commands shown, keys and tokens already hidden for safety appear as «••••».
- **The same for every provider**: Kira Cloud, Claude API, Google Cloud, Ollama, Kira Local (preview), Codex, Claude Code and the others. With Claude Code, the description it writes for each command appears too.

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
