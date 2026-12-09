## Novità in Kira Desktop 0.40.0

- **Ollama: strumenti accesi nelle chat nuove**: con un modello Ollama che dichiara di saper usare gli strumenti, una chat nuova parte con gli strumenti attivi, anche se la chat da cui arrivi li aveva spenti. Prima di usarli Kira controlla comunque che il modello sappia davvero chiamarli. Se per la chat nuova scegli tu, la tua scelta resta anche quando cambi modello.
- **Ollama: stop ai giri che si ripetono**: se il modello fa tre volte di fila le stesse richieste agli strumenti e riceve gli stessi risultati, Kira ferma il turno, come già descritto nella guida. Prima con Ollama questo controllo non scattava, perché Ollama dà un identificativo nuovo a ogni chiamata.
- **Modello Ollama in memoria dopo l'uso**: nuova impostazione in Impostazioni → Connessioni. Di serie Kira chiede a Ollama di tenere il modello caricato per 10 minuti dopo ogni richiesta, così una pausa breve non costringe a ricaricarlo. Con 0 vale l'impostazione del server Ollama. Su un computer con poca memoria conviene un valore più basso.
- **Ollama da aggiornare**: se Ollama non sa leggere il formato di un modello, l'errore indica la versione installata e chiede di aggiornarla.
- **Guide aggiornate**: Provider, Guida utente e Contratti descrivono la nuova impostazione e il comportamento degli strumenti con Ollama.

---

## What's New in Kira Desktop 0.40.0

- **Ollama: tools on in new chats**: with an Ollama model that declares tool support, a new chat starts with tools on, even when the chat you come from had them off. Before using them Kira still checks that the model can really call them. If you choose for the new chat yourself, your choice stays when you change model.
- **Ollama: repeated rounds stop**: if the model makes the same tool requests three times in a row and gets the same results, Kira stops the turn, as the guide already said. Before, this check never triggered with Ollama, because Ollama gives every call a new identifier.
- **Keep the Ollama model loaded after use**: new setting in Settings → Connections. By default Kira asks Ollama to keep the model loaded for 10 minutes after every request, so a short pause does not force a reload. With 0 the Ollama server setting applies. On a computer with little memory a lower value is better.
- **Ollama needs an update**: if Ollama cannot read a model's format, the error names the installed version and asks to update it.
- **Updated guides**: Providers, User guide and Contracts describe the new setting and how tools behave with Ollama.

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
