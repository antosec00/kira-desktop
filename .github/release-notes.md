## Novità in Kira Desktop 0.39.0

- **Richieste in ordine stabile**: con i provider che non mantengono un proprio thread, come Kira Cloud, Google Cloud e Ollama, Kira mette prima ciò che resta uguale (strumenti, istruzioni, contesto del progetto, cronologia della chat) e in fondo ciò che cambia a ogni richiesta. Così il fornitore riconosce la parte già inviata e può rileggerla dalla sua cache: risposte più rapide e, dove i token in cache costano meno, messaggi successivi di una chat più economici.
- **Ricordo automatico per i modelli Claude**: Kira sceglie da sola per quanto tempo il fornitore tiene in cache la chat. 5 minuti se scrivi di seguito, 1 ora quando torni in una chat dopo una pausa di 5 minuti o più. Il primo messaggio dopo la pausa costa un po' di più, i messaggi che seguono entro l'ora molto meno; se scrivi di seguito paghi come prima. Per esempio, in una nostra prova su Kira Cloud con Claude Sonnet e pause di 6 minuti e mezzo, rispetto al primo messaggio della chat il primo messaggio dopo una pausa è costato circa il 55% in più e quello dopo la pausa successiva l'84% in meno, con l'89% dei token in ingresso letto dalla cache. È un esempio, non una garanzia: dipende dalla chat e dalle pause.
- **Conteggio dell'ultima richiesta**: quando il fornitore ha contato i token in ingresso della richiesta, Kira mostra il suo totale con la ripartizione stimata per parte (strumenti, istruzioni, contesto, cronologia, richiesta), i token in cache e, per i modelli Claude, il ricordo chiesto: 5 minuti o 1 ora. Senza quel conteggio resta la stima di Kira. Si vede nel pannello di lavoro (Ctrl+Shift+D), scheda Sessione → «Contesto fornito da Kira», e in Uso e risorse → «Composizione stimata dell'ultima richiesta».
- **Claude su Google Cloud · Vertex AI**: anche il contesto del progetto e la cronologia della chat ricevono i marcatori di cache, così il messaggio dopo li ritrova.
- **Meno dati di servizio a ogni richiesta**: i dati che restano uguali per tutta la chat stanno nella parte stabile; ciò che cambia a ogni richiesta è un blocco più piccolo.
- **Guide aggiornate**: Contesto e memoria spiega l'ordine delle richieste, i marcatori di cache, il ricordo automatico e la composizione dell'ultima richiesta.

---

## What's New in Kira Desktop 0.39.0

- **Requests in a stable order**: with the providers that keep no thread of their own, such as Kira Cloud, Google Cloud and Ollama, Kira puts first what stays the same (tools, instructions, project context, chat history) and at the end what changes on every request. So the provider recognises the part already sent and can read it again from its cache: faster answers and, where cached tokens cost less, cheaper later messages in a chat.
- **Automatic cache time for Claude models**: Kira chooses by itself how long the provider keeps the chat in its cache. 5 minutes if you write without breaks, 1 hour when you come back to a chat after a pause of 5 minutes or more. The first message after the pause costs a little more, the messages that follow within the hour much less; if you write without breaks you pay as before. For example, in one of our tests on Kira Cloud with Claude Sonnet and pauses of 6 and a half minutes, compared with the chat's first message the first message after a pause cost about 55% more and the one after the next pause 84% less, with 89% of the input tokens read from the cache. It is an example, not a guarantee: it depends on the chat and on the pauses.
- **Count of the last request**: when the provider counted the input tokens of the request, Kira shows its total with the estimated split by part (tools, instructions, context, history, request), the cached tokens and, for Claude models, the cache time asked: 5 minutes or 1 hour. Without that count Kira's estimate stays. You can see it in the work panel (Ctrl+Shift+D), Session tab → "Context supplied by Kira", and in Usage and resources → "Estimated make-up of the last request".
- **Claude on Google Cloud · Vertex AI**: the project context and the chat history get cache markers too, so the next message finds them again.
- **Less service data on every request**: the data that stays the same for the whole chat is in the stable part; what changes on every request is a smaller block.
- **Updated guides**: Context and memory explains the order of requests, the cache markers, the automatic cache time and the make-up of the last request.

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
