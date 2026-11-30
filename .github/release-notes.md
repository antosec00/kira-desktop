## Novità in Kira Desktop 0.34.0

- **Modelli vocali di Kira Cloud** (servono un account Kira Cloud con un piano attivo; l'audio si paga con il credito AI): nel pannello **Modelli** c'è il filtro **Audio** e nel selettore della chat i modelli vocali hanno l'icona a onda. Con un modello vocale il messaggio che scrivi è il testo da leggere: la risposta è un audio con voce sintetica.
  - **Barra «Voce»** sotto il messaggio, con i soli controlli che il modello offre: voce (con lingua e genere, dove noti), lingua, velocità, indicazioni di stile.
  - **Espressioni**: inserisce pause, suoni ed emozioni nella sintassi del modello, nel punto del cursore o attorno al testo selezionato. Si pagano come testo.
  - **Dialogo a due voci** per i modelli che lo prevedono: una battuta per riga, «A: …» e «B: …».
  - **Costo stimato prima dell'invio**, con i caratteri e la durata; sopra 0,10 € a messaggio Kira chiede conferma. Un testo oltre il limite del modello non parte.
  - **Lettore in chat**: riproduci, metti in pausa, riprendi, salva con nome. Se il progetto consente la scrittura, il file va in `generated_audio/` con la ricevuta, come le immagini in `generated_images/`; altrimenti Kira lo conserva tra i suoi dati privati. Il file WAV porta nei metadati la marcatura di voce sintetica generata con AI, che si perde se lo converti in un altro formato.
  - Un modello vocale legge e basta: non usa strumenti, non riceve la conversazione e si può alternare ai modelli di testo nella stessa chat.
  - La riproduzione non aggiunge dipendenze: su Windows usa `winsound` di Python, su Linux `pw-play`, `paplay` o `aplay`.
- **Descrizioni dei modelli nella lingua dell'interfaccia**: Kira Cloud riceve la lingua dell'app e le descrizioni seguono l'interfaccia.
- **Installer Windows**: il link all'informativa sulla privacy apre la pagina nella lingua dell'installazione, al paragrafo sul conteggio delle installazioni.
- **Politica di firma del codice**: una riga di stato dice che oggi gli installer non sono firmati.

---

## What's New in Kira Desktop 0.34.0

- **Kira Cloud voice models** (they need a Kira Cloud account with an active plan; audio is paid with the AI credit): the **Models** panel has an **Audio** filter and voice models carry a wave icon in the chat's model picker. With a voice model the message you write is the text to read: the answer is audio with a synthetic voice.
  - **«Voice» bar** under the message, with only the controls the model offers: voice (with language and gender, where known), language, speed, style directions.
  - **Expressions**: inserts pauses, sounds and emotions in the model's own syntax, at the cursor or around the selected text. They are paid as text.
  - **Two-voice dialogue** for the models that support it: one line per turn, «A: …» and «B: …».
  - **Estimated cost before sending**, with characters and duration; above 0.10 € per message Kira asks for confirmation. A text over the model's limit is not sent.
  - **Player in the chat**: play, pause, resume, save as. If the project allows writing, the file goes into `generated_audio/` with its receipt, like pictures in `generated_images/`; otherwise Kira keeps it with its private data. The WAV file carries the AI-generated synthetic voice marking in its metadata, which is lost if you convert it to another format.
  - A voice model only reads: it uses no tools, does not receive the conversation, and can alternate with text models in the same chat.
  - Playback adds no dependencies: on Windows it uses Python's `winsound`, on Linux `pw-play`, `paplay` or `aplay`.
- **Model descriptions in the interface language**: Kira Cloud receives the app's language and descriptions follow the interface.
- **Windows installer**: the privacy policy link opens the page in the installer's language, at the paragraph about the installation count.
- **Code signing policy**: a status line says that installers are not signed today.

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
