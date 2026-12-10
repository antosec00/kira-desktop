## Novità in Kira Desktop 0.41.0

- **Kira Local (anteprima)**: nuovo provider che fa girare sul tuo computer i modelli che Ollama ha già scaricato, con llama-server di llama.cpp, senza copiarli. Non devi avviare niente: al primo messaggio Kira scarica una sola volta il motore adatto al tuo computer (CUDA con una GPU NVIDIA, Vulkan con le altre GPU, oppure solo processore), ne controlla l'integrità, lo avvia quando serve e lo spegne dopo 10 minuti di inattività. È spento di serie: si accende in Impostazioni → Connessioni → Kira Local (anteprima).
- **Kira Tune**: per Kira Local misura GPU, RAM, processore e disco, decide come dividere il modello tra scheda video e RAM e controlla la memoria prima di avviarlo. **Ottimizza per questo PC** prova alcune configurazioni vicine e cambia solo se ne trova una davvero più veloce.
- **Claude API**: nuovo provider per usare i modelli Claude, come Opus 5.5 e Sonnet 5.5, con la tua chiave API di Anthropic. Si paga a consumo con i crediti API della Console, compresi quelli inclusi nei piani Claude Max, Ultra e Team. Gli strumenti sono quelli di Kira e vedi il riassunto del ragionamento. La cache e una cronologia che cresce solo in coda tengono basso il costo delle chat lunghe; quando la chat riempie il contesto, Kira la riassume e continua. Credito esaurito, limiti e rifiuti sono spiegati nella lingua dell'interfaccia. È spento di serie: la chiave si salva in Impostazioni → Connessioni → Claude API e resta nel profilo privato di Kira.
- **Endpoint compatibile OpenAI**: nuovo provider per un server di modelli che avvii tu (llama-server, LM Studio, Jan, vLLM e simili). È spento finché non lo accendi, e se il server non risponde Kira lo dice nella lingua dell'interfaccia.
- **Chat Ollama lunghe**: quando una chat riempie la parte della finestra del modello scelta in Impostazioni → Connessioni (di serie il 75 %), Kira la riassume e continua da lì. Con 0 la compattazione è spenta.
- **Risposte lunghe dei modelli locali**: con Ollama, Kira Local e l'endpoint compatibile la riga di stato mostra che cosa sta facendo il modello, per esempio quale file sta scrivendo. Kira aspetta fino a 30 minuti senza dati prima di fermarsi e dice perché; una risposta ha un tetto di 32.768 token e Kira chiede al modello di scrivere a parti i file lunghi. Attesa e tetto si cambiano in Impostazioni → Connessioni.
- **Per chi sviluppa**: `scripts/bench_local.py` misura i server di modelli locali con la richiesta vera di Kira.
- **Guide aggiornate**: Provider, Guida utente, Contesto e memoria, Contratti, Sviluppo e Licenze di terze parti descrivono le novità.

---

## What's New in Kira Desktop 0.41.0

- **Kira Local (preview)**: a new provider that runs the models Ollama has already downloaded on your computer, with llama.cpp's llama-server, without copying them. You start nothing: at the first message Kira downloads, once, the engine that suits your computer (CUDA with an NVIDIA GPU, Vulkan with other GPUs, or CPU only), checks its integrity, starts it when needed and stops it after 10 idle minutes. It is off by default: turn it on in Settings → Connections → Kira Local (preview).
- **Kira Tune**: for Kira Local it measures GPU, RAM, processor and disk, decides how to split the model between graphics card and RAM, and checks the memory before starting it. **Optimize for this PC** tries a few nearby configurations and changes only when one is really faster.
- **Claude API**: a new provider for Claude models, such as Opus 5.5 and Sonnet 5.5, with your Anthropic API key. You pay as you go with the Console's API credits, including those that come with the Claude Max, Ultra and Team plans. The tools are Kira's and you see a summary of the reasoning. The cache and a history that only grows at the end keep long chats cheap; when the chat fills the context, Kira summarizes it and goes on. An exhausted credit, limits and refusals are explained in the interface language. It is off by default: save the key in Settings → Connections → Claude API; it stays in Kira's private profile.
- **OpenAI-compatible endpoint**: a new provider for a model server you start yourself (llama-server, LM Studio, Jan, vLLM and similar). It is off until you turn it on, and when the server does not answer Kira says so in the interface language.
- **Long Ollama chats**: when a chat fills the share of the model's window chosen in Settings → Connections (75 % by default), Kira summarizes it and goes on from there. With 0 compaction is off.
- **Long answers from local models**: with Ollama, Kira Local and the compatible endpoint the status line shows what the model is doing, for example which file it is writing. Kira waits up to 30 minutes without data before stopping and says why; an answer is capped at 32,768 tokens and Kira asks the model to write long files in parts. The wait and the cap can be changed in Settings → Connections.
- **For developers**: `scripts/bench_local.py` measures local model servers with Kira's real request.
- **Updated guides**: Providers, User guide, Context and memory, Contracts, Development and Third-party licenses describe the changes.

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
