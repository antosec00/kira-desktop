<p align="center">
  <img src="src/kira/ui/assets/kira-mascot.png" alt="Kira, la mascotte" width="140">
</p>

<h1 align="center">Kira Desktop</h1>

<p align="center">
  L'applicazione desktop che amplifica i modelli di IA che già usi.<br>
  Progetti, chat, strumenti, un browser isolato e team di agenti — con i tuoi permessi, i tuoi dati, sul tuo computer.
</p>

<p align="center">
  <a href="README.md">🇬🇧 Read in English</a> ·
  <a href="docs/it/GUIDA_UTENTE.md">Guida utente</a> ·
  <a href="docs/it/README.md">Documentazione</a> ·
  <a href="docs/it/INSTALLAZIONE.md">Installazione</a>
</p>

<p align="center">
  <a href="https://github.com/antosec00/kira-desktop/releases/latest"><img src="https://img.shields.io/github/v/release/antosec00/kira-desktop?label=release&color=E09F67" alt="Ultima release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licenza-MIT-2ea043" alt="Licenza MIT"></a>
  <a href="docs/it/INSTALLAZIONE.md"><img src="https://img.shields.io/badge/Linux-Ubuntu%2024.04%20%7C%2026.04%20(.deb)-3b82f6" alt="Pacchetti Ubuntu 24.04 e 26.04"></a>
  <a href="docs/it/INSTALLAZIONE.md#installazione-nativa-su-windows-10-e-11"><img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20(x64)-0ea5e9" alt="Installer Windows 10 e 11"></a>
  <a href="#provider"><img src="https://img.shields.io/badge/provider-13%20locali%20e%20cloud-8b5cf6" alt="13 provider locali e cloud"></a>
</p>

![Kira Desktop: una chat di progetto con le ricevute degli strumenti, tabelle e il campo di scrittura](docs/images/chat-dark.png)

## Che cos'è Kira

Kira non è un'altra finestra di chat. È uno **spazio di lavoro durevole** che dà
al modello un progetto, una memoria, strumenti ispezionabili e confini chiari,
perché il modello che scegli — locale o in cloud — possa fare di più, in modo
più sicuro, e tu possa sempre vedere che cosa è successo davvero.

- **Il modello ragiona, Kira esegue.** Letture, scritture, comandi, pagine web e
  azioni nel browser passano da un servizio locale indipendente, con il permesso
  che hai scelto per il progetto. Ogni operazione lascia una ricevuta nella chat:
  ciò che il modello racconta non vale mai come prova.
- **Niente esce dal tuo computer senza di te.** Progetti, chat, eventi delle
  esecuzioni, screenshot e allegati stanno in un database SQLite e in cartelle
  private del tuo profilo. Kira non legge cookie né credenziali di altre
  applicazioni; i token e le chiavi degli accessi che gestisce (ChatGPT, OpenAI API, Google
  Cloud, DeepSeek, Claude API, OpenRouter con chiave propria) restano in file privati del profilo (`0600`), fuori da
  database, esportazioni e diagnostica. L'unico segnale esterno è un conteggio
  anonimo e facoltativo delle versioni durante il controllo degli aggiornamenti —
  un UUIDv4 casuale locale, la versione di Kira, il sistema operativo (`windows`,
  `linux`, `wsl2`) e il tipo di installazione, ispezionabile direttamente in
  [`src/kira/ui/updates.py`](src/kira/ui/updates.py) e disattivabile in
  **Impostazioni → Dati locali → Aggiornamenti** — senza mai inviare prompt,
  percorsi o dati personali.
- **Porta il tuo modello.** Ollama sul tuo computer, OpenAI Codex, il tuo piano
  ChatGPT, OpenAI API con chiave personale, Google Cloud · Vertex AI (con i tuoi crediti o saldo GCP e multi-account
  isolato), DeepSeek, la Claude API con la tua chiave di Anthropic, Kira Local (anteprima:
  llama.cpp avviato da Kira con i tuoi modelli Ollama), un server locale
  compatibile OpenAI o OpenRouter con chiave propria (oltre 300 modelli con adattamento
  automatico al contesto e fallback per i modelli `:free`): scegli il provider per ogni chat, abilita o disattiva i servizi che usi in **Modelli** e puoi cambiarlo senza perdere la conversazione.
  In un'installazione nuova sono tutti spenti e Kira non ne contatta nessuno
  finché non li accendi: al primo avvio **Benvenuto in Kira** ti consiglia
  quelli adatti al tuo computer.

## In evidenza

- **Progetti e chat con nome**, con istruzioni, memoria condivisa, provider e
  livello di ragionamento per chat, bozze che sopravvivono ai riavvii, immagini
  allegate con anteprima, `@Mentions` universali (`@file`, `@folder`, `@git`,
  `@terminal`, `@web`, `@soul`, `@team`) e `/Slash Commands` contestuali nel
  campo di scrittura.
- **Editor delle immagini** (Kira Cloud). Sotto un'immagine creata o una tua
  foto, **Modifica** apre una pagina sopra la chat: descrivi la modifica,
  cambia lo stile, colora la zona da cambiare o da cancellare, allarga il
  formato. Ogni modifica diventa una versione nuova, con **Prima/Dopo**, e
  prima di inviare vedi quanto userà della quota del mese.
- **Conservazione dei dati in vista.** Con Kira Cloud ogni modello dice se chi
  lo esegue conserva i dati («Conservazione zero», «Senza conservazione zero»,
  «Non dichiarato») e il filtro **Conservazione zero** mostra solo quelli che
  non li conservano.
- **Kira vicino all'orologio.** Chiusa la finestra, Kira resta accesa con la
  sua icona nell'area di notifica e finisce il lavoro: il pallino arancione
  dice che sta lavorando, un avviso con il nome della chat dice quando una
  risposta è pronta o quando aspetta te. **Esci da Kira** chiude tutto, subito o
  **quando ha finito**; l'avvio all'accensione è spento di serie. Dove non c'è
  l'area di notifica la X chiude Kira del tutto.
- **Strumenti con ricevuta.** Lettura, ricerca, scrittura, comandi, ricerca web,
  navigazione: ogni chiamata mostra il riferimento letterale e l'esito
  registrato, espandibile fino ai dati originali.
- **Un browser isolato e il Computer di Kira.** L'agente naviga in un profilo
  separato accanto alla chat, legge le pagine, scatta screenshot che vede davvero
  e ti restituisce il controllo per accessi e consensi.
- **Team di agenti** organizzati da te o da un coordinatore, con messaggi
  durevoli, pausa e ripresa, e risultati consegnati nella chat di origine.
- **Registro di Ricerca.** Schede attribuite, collegamenti alle prove,
  valutazioni e proposte dell'agente che accetti o rifiuti: conoscenza che
  sopravvive alla singola chat.
- **Anima di Kira.** Identità di tua proprietà, con una filosofia di lavoro,
  preferenze esplicite, creazione e configurazione rapida via chat (`/anima crea`,
  `/anima preferenza`) e lezioni apprese che puoi rivedere, conservare per chat,
  per progetto o in tutti i progetti con la stessa Anima, oppure dimenticare.
- **Omnibox universale (`Ctrl+K`).** Ricerca istantanea tra tutti i progetti,
  chat, messaggi, identità e lezioni dell'Anima, schede di Ricerca, artefatti
  Canvas e azioni native del desktop, senza alcun consumo di token.
- **Obiettivi autonomi, domande persistenti e indicazioni durante il lavoro**,
  più i riepiloghi pubblici del ragionamento dove il provider li offre.
- **Un'interfaccia silenziosa.** Una sola barra in alto, barra laterale a icone
  o nascosta, chip nel campo di scrittura, pannelli con schede, tema chiaro e
  scuro, italiano e inglese.

<p align="center">
  <img src="docs/images/kira-showcase.gif" alt="Panoramica animata di Kira Desktop: ricevute verificate, browser isolato affiancato, hub a 8 provider e Omnibox" width="100%">
</p>
<p align="center">
  <img src="docs/images/model-popover.png" alt="Finestra provider, modello e ragionamento con la barra laterale a icone" width="49%">
  <img src="docs/images/models.png" alt="Hub Provider e Modelli con tutti gli 8 servizi locali e cloud" width="49%">
</p>

## Provider

| Provider | Come si collega | Chi esegue gli strumenti |
| --- | --- | --- |
| **Ollama** | API HTTP locale (`http://127.0.0.1:11434` come predefinito) | Kira; strumenti verificati al primo uso, nessun download automatico di modelli |
| **Kira Local (anteprima)** | `llama-server` di llama.cpp, scaricato una volta nel tuo profilo e avviato da Kira su `127.0.0.1` quando serve, con i modelli che Ollama ha già scaricato (collegamenti fisici, nessuna copia); spento di serie | Kira; Kira Tune divide il modello tra GPU e RAM, lascia circa 1 GB libero sulla scheda video, limita la RAM della cache delle chat e controlla la memoria prima di avviarlo |
| **Endpoint compatibile OpenAI** | Un server locale che avvii tu e che parla le Chat Completions di OpenAI (`llama-server` di llama.cpp, LM Studio, Jan, vLLM…); spento di serie | Kira |
| **Codex** | OpenAI Codex App Server, con l'accesso ufficiale | Codex, con le sue sandbox; Kira osserva ogni operazione ed espone browser isolato, Computer e strumenti di progetto via MCP |
| **OpenAI · ChatGPT** | Il tuo piano ChatGPT, con l'accesso ufficiale | Kira; immagini in ingresso, ricerca web ospitata, contesto gestito automaticamente |
| **OpenAI API** | [Chiave del tuo progetto OpenAI](docs/it/PROVIDER.md#openai-api) o `OPENAI_API_KEY`, con fatturazione API separata | Kira · Responses, strumenti, immagini in ingresso, ricerca web facoltativa e Team |
| **Google Cloud · Vertex AI** | Multi-account OAuth2 PKCE isolato in Kira, `gcloud` ADC di sistema (in sola lettura) o API Key | Kira; modelli nativi Google (`gemini-4-argon`, `gemini-3.8-flash`, `gemini-3.1-pro-preview`) e modelli Partner Claude su Vertex AI, visione e riepiloghi del ragionamento |
| **Claude API** | La tua chiave API di Anthropic (nel profilo locale `0600`), `ANTHROPIC_API_KEY` o `ant auth login`; a consumo con i crediti API della Console; spento di serie | Kira; ragionamento adattivo con riassunti, cache dei prompt, storia solo in coda, immagini |
| **Kira Cloud** | Account Kira con un piano attivo; accesso confermato nel browser, senza chiavi API | Kira; modelli già pronti, creazione e modifica di immagini (anche delle tue foto) con l'editor, conservazione dei dati indicata per ogni modello |
| **DeepSeek API** | Accesso account DeepSeek o proxy DeeperSeeker | Kira |
| **DeepSeek Web** | Token di sessione del sito | Kira, con un protocollo testuale per gli strumenti |
| **OpenRouter con chiave propria** | Chiave API OpenRouter (`sk-or-v1-...` nel profilo locale `0600` o variabile `OPENROUTER_API_KEY`) | Kira; catalogo dinamico (`/api/v1/models`), adattamento automatico a contesto, `max_tokens`, `reasoning`/`thinking`, prompt caching (Claude/Gemini), visione multimodale e fallback anti-stallo per modelli `:free` |

Il provider si sceglie per ogni chat in **Modelli** (*Hub Provider e Modelli*), dove puoi anche abilitare o disattivare ciascun servizio per snellire i selettori rapidi. [Provider](docs/it/PROVIDER.md)
descrive ogni collegamento, le sue capacità e i limiti noti.


## Avvio rapido

Kira è disponibile in modo **nativo su Linux** (Ubuntu 24.04 LTS con Python 3.12 e
Ubuntu 26.04 LTS con Python 3.14) e **nativo su Windows 10 e 11 (64 bit)**, oltre
che in WSL2 con WSLg.

**Su Windows 10 / 11 (nativo):**

Scarica ed esegui l'installer [`kira-desktop_windows_amd64_setup.exe`](https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_windows_amd64_setup.exe) dalla pagina [Releases](https://github.com/antosec00/kira-desktop/releases), oppure da PowerShell:

```powershell
Invoke-WebRequest -Uri "https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_windows_amd64_setup.exe" -OutFile "$env:TEMP\kira-desktop_setup.exe"
Start-Process -FilePath "$env:TEMP\kira-desktop_setup.exe" -Wait
```

Una procedura guidata (in italiano o in inglese) installa Kira con il suo Python in `%LOCALAPPDATA%\Programs\Kira Desktop`, solo per il tuo utente e senza privilegi di amministratore; non scarica nulla, ti fa scegliere i collegamenti e il conteggio anonimo delle installazioni e aggiunge Kira a **Impostazioni → App → App installate**, da dove puoi disinstallarla ([Installazione → Installazione nativa su Windows 10 e 11](docs/it/INSTALLAZIONE.md#installazione-nativa-su-windows-10-e-11)).

**Dal pacchetto su Linux (Ubuntu 24.04):**

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_ubuntu24.04_amd64.deb
sudo apt install --no-remove ./kira-desktop_ubuntu24.04_amd64.deb
kira-desktop
```

Per Ubuntu 26.04 usa `kira-desktop_ubuntu26.04_amd64.deb`. Tutte le versioni,
con le impronte `SHA256SUMS` e la loro firma `SHA256SUMS.sig` per controllare i
file, sono nella pagina
[Releases](https://github.com/antosec00/kira-desktop/releases). Una volta
installata, Kira cerca da sola le nuove versioni e le installa quando glielo
chiedi, dopo averne verificato la firma
([Installazione → Aggiornare da Kira](docs/it/INSTALLAZIONE.md#aggiornare-da-kira)). Se preferisci
usare WSL2 su Windows, i passi sono in
[Installazione → Su Windows con WSL](docs/it/INSTALLAZIONE.md#su-windows-con-wsl).

**Solo Kira Terminal (senza la finestra).** Kira Terminal è la stessa Kira nel
terminale, con il comando `kira`. Kira Desktop la comprende già; se ti basta il
terminale puoi installare da sola Kira Terminal, un pacchetto più piccolo che
non porta con sé le librerie grafiche. Su Ubuntu 24.04:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-terminal_ubuntu24.04_amd64.deb
sudo apt install ./kira-terminal_ubuntu24.04_amd64.deb
kira
```

Per Ubuntu 26.04 usa `kira-terminal_ubuntu26.04_amd64.deb`. Su Windows scarica
ed esegui [`kira-terminal_windows_amd64_setup.exe`](https://github.com/antosec00/kira-desktop/releases/latest/download/kira-terminal_windows_amd64_setup.exe)
dalla pagina [Releases](https://github.com/antosec00/kira-desktop/releases): si installa in
`%LOCALAPPDATA%\Programs\Kira Terminal`, mette nel PATH solo `kira` e aggiunge
«Kira Terminal» al menu Start.

Le due edizioni non stanno insieme: installarne una toglie l'altra, mentre
progetti, chat, impostazioni e accessi restano dove sono. **Prima di cambiare
edizione chiudi Kira, la finestra e i terminali.** Su Ubuntu apt chiede prima
di togliere l'altra edizione. Per passare all'edizione completa:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_ubuntu24.04_amd64.deb \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS.sig \
     https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./kira-desktop_ubuntu24.04_amd64.deb
```

`openssl` deve rispondere `Signature Verified Successfully` e `sha256sum` `OK`;
altrimenti non installare nulla. Qui senza `--no-remove`, che fermerebbe la
sostituzione. Per tornare alla sola Kira Terminal installa il suo pacchetto allo
stesso modo, poi togli le librerie grafiche che non servono più:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-terminal_ubuntu24.04_amd64.deb \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS.sig \
     https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./kira-terminal_ubuntu24.04_amd64.deb
sudo apt autoremove
```

Su Windows l'installer di Kira Desktop prende il posto di Kira Terminal da
solo; quello di Kira Terminal, sopra Kira Desktop, chiede prima di sostituirla.

**Dal sorgente (Linux o Windows):**

```sh
# 1. Installa uv (https://docs.astral.sh/uv/) e clona il repository
git clone https://github.com/antosec00/kira-desktop.git
cd kira-desktop

# 2. Installa le dipendenze bloccate
uv sync --frozen

# 3. Avvia
uv run kira-desktop
```

Su Linux dal sorgente servono anche le librerie di sistema elencate in
[Installazione → Avvio dal sorgente con `uv`](docs/it/INSTALLAZIONE.md#avvio-dal-sorgente-con-uv);
il pacchetto `.deb` le installa da solo.

Al primo avvio **Benvenuto in Kira** ti fa scegliere i provider da accendere
(si riapre da **Aiuto → Scegli i provider…**); poi la schermata iniziale offre
**Come funziona Kira**, che apre la **Guida iniziale**. Crea un progetto
scegliendo una cartella, seleziona provider e modello in **Modelli** e scrivi
la prima richiesta. La
[guida utente](docs/it/GUIDA_UTENTE.md) spiega ogni pannello.

**Costruire i pacchetti.** `python3 scripts/build_deb.py` costruisce il
pacchetto `.deb` per Ubuntu 24.04 (`--target resolute` per la 26.04);
`python3 scripts/build_windows.py --package` costruisce l'installer nativo per
Windows (`dist/kira-desktop_<versione>_windows_amd64_setup.exe`). Con
`--edition terminal` gli stessi comandi costruiscono Kira Terminal da sola.
[Installazione](docs/it/INSTALLAZIONE.md) copre requisiti, controllo delle
impronte, percorsi dei dati, profili separati, backup e aggiornamenti.

## Sicurezza e dati

- **I permessi sono per progetto:** sola lettura, scrittura nel progetto, host
  fidato (comandi come il tuo utente) o accesso completo. Nulla sale di livello
  in silenzio. [Permessi e sicurezza](docs/it/PERMESSI_E_SICUREZZA.md) definisce
  il confine.
- **L'esecuzione è registrata.** Gli eventi durevoli stabiliscono che cosa è
  successo; strumenti falliti o non confermati restano visibili.
- **Browser isolato.** Le pagine pubbliche sono dati non fidati, mai istruzioni.
  Accessi e consensi richiedono te; ogni chat ha il proprio profilo, temporaneo
  salvo che tu scelga di conservarlo. [Browser e Computer](docs/it/BROWSER_E_COMPUTER.md).
- **Privato per impostazione.** Percorsi XDG su Linux, `%LOCALAPPDATA%\Kira` su
  Windows o un `KIRA_HOME` esplicito, file riservati al tuo utente, canale IPC
  locale privato fra interfaccia e servizio.

[SECURITY.it.md](SECURITY.it.md) spiega come segnalare un problema di sicurezza.

## Documentazione

| Se vuoi… | Leggi |
| --- | --- |
| Usare Kira ogni giorno | [Guida utente](docs/it/GUIDA_UTENTE.md) |
| Installare, salvare, aggiornare, scegliere un profilo | [Installazione](docs/it/INSTALLAZIONE.md) |
| Collegare un provider | [Provider](docs/it/PROVIDER.md) |
| Capire permessi e confini | [Permessi e sicurezza](docs/it/PERMESSI_E_SICUREZZA.md) |
| Usare browser, Team, Ricerca, Anima | [Browser e Computer](docs/it/BROWSER_E_COMPUTER.md), [Team](docs/it/TEAM.md), [Ricerca](docs/it/RICERCA.md), [Anima e Conoscenza](docs/it/ANIMA_E_CONOSCENZA.md) |
| Lavorare sul codice | [Sviluppo](docs/it/SVILUPPO.md), [Architettura](docs/it/ARCHITETTURA.md), [Contratti](docs/it/CONTRATTI.md) |
| Sfogliare tutto | [Indice della documentazione](docs/it/README.md) · [Documentation in English](docs/en/README.md) |

La documentazione è scritta in italiano e tradotta in inglese in `docs/en/`.

## Sviluppo

```sh
uv sync --frozen --all-extras
QT_QPA_PLATFORM=offscreen uv run pytest tests      # suite sintetica completa
uv run ruff check src tests scripts packaging
uv run mypy src
python3 scripts/check_translations.py
python3 scripts/check_public_tree.py
```

[CONTRIBUTING.it.md](CONTRIBUTING.it.md) descrive rami, commit, lingue della
documentazione e la lista di controllo per una pull request.

## Licenza

Kira Desktop è rilasciato con [licenza MIT](LICENSE). I componenti di terze
parti inclusi o collegati mantengono le proprie licenze; vedi
[Licenze di terze parti](docs/it/LICENZE_TERZE_PARTI.md).
