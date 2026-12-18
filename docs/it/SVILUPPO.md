# Guida per sviluppatori

Questa guida è una mappa del repository per chi conosce già Python, Qt e gli
harness per agenti: dove sta ogni cosa, come si lavora sul codice, quali
controlli devono passare e come si aggiunge un provider, una lingua o una
preferenza. Le regole di ingegneria valide per ogni modifica sono in
[AGENTS.md](../../AGENTS.md); il comportamento delle funzioni è descritto nel
resto di questa documentazione, a partire da [Architettura](ARCHITETTURA.md) e
[Contratti](CONTRATTI.md).

## Modello mentale

Kira è fatta di tre parti che cooperano dentro una sola sessione utente:

| Parte | Cartella | Responsabilità |
| --- | --- | --- |
| **Interfaccia** (Qt Quick / PySide6) | `src/kira/ui/` | Intenzioni e presentazione: QML in `ui/qml/`, controller esposti al QML come proprietà di contesto (`Workspace`, ricerca, web, workbench, allegati…), preferenze solo-GUI in `config/ui.json`. |
| **Servizio** (asyncio, SQLite in WAL, IPC privata su socket Unix; su Windows TCP di loopback autenticato) | `src/kira/service/` | Esecuzione e durabilità: progetti, sessioni, esecuzioni e i loro eventi sequenziati, esecuzione degli strumenti con il permesso del progetto, l'attore browser/Computer, Team, registro di Ricerca, domande, allegati. È l'unico processo che scrive su SQLite. |
| **Backend** (adapter dei provider) | `src/kira/backends/` | Un adapter per provider (`ollama`, `codex`, `openai_chatgpt`, `deepseek_account`, `deepseek_web`, `claude_code`, `google_cloud`, `openrouter`, `kira_cloud`). Riceve un `RunContext`, rimanda gli eventi con `ctx.emit` e, a seconda del provider, fa eseguire al servizio gli strumenti di base con `ctx.execute_tool` e quelli client di Kira con `ctx.client_tool_call`, oppure osserva gli strumenti nativi del provider e offre quelli di Kira via MCP. |

`src/kira/domain/` contiene le definizioni pure condivise dalle tre parti:
specifiche degli strumenti, contratti, insiemi di provider per capacità
(`providers.py`), domande, namespace di web e Computer, percorsi. I contratti
tra le parti (metodi IPC, buste degli eventi, permessi) sono in
[Contratti](CONTRATTI.md); [Architettura](ARCHITETTURA.md) spiega i confini tra
processi e il modello di recupero.

## Mappa del repository

```
src/kira/
  cli.py            punto d'ingresso kira-desktop e kira (GUI, diagnostics, doctor, stop-service, rpc…)
  client.py         client IPC dei comandi da terminale e avvio del servizio (la GUI usa ui/ipc.py)
  backends/         adapter dei provider, client_tools.py (ponte degli strumenti Kira),
                    kira_mcp.py (relay MCP per Codex), deepseek_pow_solver.wasm
  domain/           contratti, insiemi di provider (providers.py), specifiche degli strumenti,
                    domande, namespace web/computer, trasporto e autenticazione dell'IPC (ipc.py)
  service/          server.py (dispatch IPC), assistant.py, teams.py, web.py (attore browser),
                    research.py, knowledge.py, questions.py, attachment_inputs.py,
                    provider_routing.py, tool_policy.py, storage.py
  local_engine/     motore locale llama-server: build fissata, download e installazione,
                    supervisore del processo, lettura dei GGUF, riuso dei modelli di Ollama,
                    profilo dell'hardware, piano di carico e Kira Tune
  tools/            strumenti file/comandi, worker Chromium e Computer, ponte di
                    autenticazione del browser, worker degli strumenti di progetto
  resources/        risorse di conoscenza incluse nel pacchetto
  ui/               app.py (motore), controller.py (Workspace), models.py (trascrizione),
                    *_controller.py, updates.py (aggiornamento da Kira), preferences.py,
                    qml/, translations/, assets/
tests/              suite pytest sintetica (pytest-qt, Qt offscreen, provider finti)
scripts/            check_translations.py, check_public_tree.py, build_deb.py, check_deb.py,
                    installed_smoke.py, render_doc_screenshots.py, live_*.py,
                    deepseek_web_smoke.py, gui_evidence.py, request_bench.py,
                    bench_local.py, local_engine_live.py
packaging/          packaging Debian per Ubuntu 24.04 (noble) e 26.04 (resolute):
                    launcher, unità utente, .desktop, testi delle licenze, lock dei requisiti,
                    chiave pubblica di firma delle release
protocol-schema/    schemi JSON generati del protocollo Codex App Server, usati dai test
docs/
  it/               documentazione in italiano (questa cartella)
  en/               traduzione inglese della documentazione
  images/           schermate prodotte da dati di fixture
```

## Ambiente di lavoro

Ubuntu 24.04 (Python 3.12) o Ubuntu 26.04 (Python 3.14), nativo oppure su
WSL2/WSLg. Per il browser isolato servono anche i pacchetti di sistema `xvfb` e
`libxtst6`.

```sh
git clone https://github.com/antosec00/kira-desktop.git
cd kira-desktop
uv sync --frozen --extra claude-code        # l'extra è facoltativo
export KIRA_HOME="$HOME/kira-dev-profile"   # mai sviluppare sul profilo reale
uv run kira-desktop                         # avvia la GUI e, se serve, il servizio
uv run kira-desktop stop-service            # rifiuta se c'è lavoro attivo
```

`KIRA_HOME` tiene il profilo di sviluppo (database, bozze, preferenze, socket di
runtime) separato da un'installazione del pacchetto. Usa lo stesso `KIRA_HOME`
per GUI, servizio e comandi diagnostici: una cartella temporanea va bene per una
prova, non per dati che vuoi conservare. **GUI e servizio devono avere la stessa
versione**: una differenza viene rifiutata alla stretta di mano IPC, quindi ferma
il servizio con `stop-service` prima di cambiare checkout. Il lock `uv.lock` è
l'autorità sulle dipendenze: il lavoro ordinario sull'interfaccia non richiede
di aggiornare né le dipendenze né il sistema operativo.

Una copia dei sorgenti è Kira Desktop quando ci sono PySide6 e Playwright,
altrimenti Kira Terminal da sola; `KIRA_EDITION=terminal` (o `desktop`) la
sceglie a mano, per provare l'edizione senza finestra. Un'installazione segue
sempre il file `edition` accanto al suo launcher. `kira rpc hello` mostra
edizione e cartella del servizio acceso.

Non copiare mai credenziali o contenuti personali nei fixture dei test.
[Installazione](INSTALLAZIONE.md) descrive profili, backup e aggiornamento.

## Controlli

```sh
QT_QPA_PLATFORM=offscreen uv run pytest tests     # intera suite sintetica (circa 40–60 minuti)
uv run ruff check src tests scripts packaging
uv run mypy src
python3 scripts/check_translations.py             # voci inglesi complete, coerenti e usate
python3 scripts/check_public_tree.py              # niente percorsi personali né binari non revisionati
```

Tutti e cinque devono passare prima di una pull request: lanciali sul tuo
computer, perché la CI non parte sulle pull request. La CI li esegue sui push a
`main` e `release/**` e quando chi mantiene il progetto la avvia a mano, e
verifica anche che `uv.lock` e `packaging/requirements.lock.txt` siano
aggiornati (`uv lock --check` e il confronto con `uv export`).
`check_public_tree.py` rifiuta percorsi come `/home/<nome>` e `C:\Users\<nome>`
nei file tracciati e confronta l'hash di ogni binario revisionato (per esempio
il modulo WebAssembly di DeepSeek Web) con il valore atteso.

### Come sono fatti i test

I test sono sintetici: usano progetti di fixture, provider finti e rendering
offscreen, e non contattano mai un provider reale. Una modifica di comportamento
arriva con un test che fallirebbe senza di essa.

- **Test dell'interfaccia.** Creano un `QQmlEngine` reale con un `Workspace`
  sintetico (vedi i fixture in `tests/test_ui_*.py`): percorrono `childItems()`,
  cliccano con `QTest.mouseClick`, valutano espressioni QML con `QQmlExpression`
  e verificano che nel log di Qt non compaiano binding loop, `ReferenceError` o
  `TypeError`.
- **`objectName` e geometrie fissate.** Sono fissati apposta. I contatori di
  `ComboBox` in `tests/test_ui_contracts.py` (39 combo, 156 misurazioni) e in
  `tests/test_ui_workspace.py` (45) cambiano ogni volta che aggiungi una
  `ComboBox`: aggiornali nella stessa modifica.
- **Render offscreen.** Per guardare un layout crea il motore con il workspace
  sintetico, ridimensiona la finestra e salva `window.grabWindow()`; i fixture
  dei test UI mostrano come. Le schermate in `docs/images/` sono prodotte così,
  solo da dati di fixture, da `scripts/render_doc_screenshots.py`: rigenerale
  quando l'interfaccia cambia e aggiorna le loro impronte in
  `scripts/check_public_tree.py`.
- **Test del servizio.** Avviano un `Service` reale su un profilo temporaneo con
  un provider finto (`backend_factory=`) e chiamano i metodi IPC direttamente.
- **Test dei backend.** Usano SDK o trasporti HTTP finti; niente raggiunge un
  provider.
- **Nessuna rete fuori dal computer.** `tests/conftest.py`, prima di caricare
  Kira, rifiuta nel processo dei test ogni connessione e ogni risoluzione di
  nomi che non sia `127.0.0.1`, `::1` o `localhost` (i nomi `.invalid` non
  risolvono mai). Ogni tentativo rifiutato viene annotato con il test che l'ha
  fatto e a fine sessione la suite fallisce con l'elenco: una sostituzione che
  non prende diventa un errore visibile. Una sostituzione va fatta sul nome che
  il codice usa davvero: le funzioni di rete dei rilasci, del ping e delle
  segnalazioni si chiamano sempre `kira.ui.releases.<nome>`, senza copie in
  altri moduli. Su Linux, per la suite intera, è utile anche una rete in cui
  esiste solo l'interfaccia locale (`unshare -rn`).
- **`KIRA_NETWORK=local`.** `conftest.py` la imposta sempre, qualunque valore
  abbia nella shell, così la ricevono anche i processi figli (il servizio,
  `kira` in un terminale). Con questo valore il client di Kira per rilasci,
  ping e segnalazioni (`releases.http_client()`, l'unico punto che la legge)
  rifiuta ogni host che non sia questo computer, e il ping della finestra, il
  controllo automatico degli aggiornamenti e l'avviso giornaliero del
  terminale non partono. Un test che li prova toglie la variabile e usa un
  server su `127.0.0.1`. `conftest.py` imposta anche `KIRA_CLOUD_PORTAL_URL` e
  `KIRA_CLOUD_GATEWAY_URL` su una porta locale chiusa, anche se la shell ne
  indica un altro host: resta solo un indirizzo di loopback scelto da te (un
  server locale). I test che controllano gli indirizzi di serie le tolgono.
  Nei processi figli i client dei provider esterni non leggono `KIRA_NETWORK`:
  un test che accende un provider in un servizio figlio deve puntarlo a un
  server su `127.0.0.1`, e su Linux `unshare -rn` copre anche questi.

### Script di verifica dal vivo

Gli script `scripts/live_*.py` (Ollama, Codex, assistente, Team, continuità,
contesto diretto, domande, workbench…) esercitano un provider **reale**. Non
fanno parte della suite: consumano risorse del tuo account, possono eseguire
lavoro autorizzato e vanno lanciati solo con un profilo usa-e-getta sotto
`build/` (per esempio `KIRA_HOME=$PWD/build/live-state`). Scrivono i loro
rapporti in `build/`, che è ignorato da Git: **non committare i rapporti**,
possono contenere identificatori dell'account e percorsi personali.

`scripts/request_bench.py` è invece un banco di prova senza spese: fa girare
conversazioni dimostrative in un servizio usa-e-getta con Kira Cloud,
Google Cloud, Ollama e OpenRouter con chiave propria simulati, e mostra la composizione stimata
delle richieste, come cresce l'ingresso con la chat e con i giri di strumenti e
quanta parte di ogni richiesta resta identica alla precedente, tra due messaggi
e tra due giri. Scrive in `build/request-bench/`.

`scripts/bench_local.py` misura invece un server di modelli locale vero, Ollama
(`--server ollama`) o compatibile OpenAI come llama-server (`--server openai`),
con richieste come quelle di Kira: tempo al primo token, velocità di lettura e
di scrittura, caricamento, picco di VRAM (`nvidia-smi`) e RAM dei processi del
server. Gli scenari vanno da un messaggio breve alle istruzioni e agli strumenti
veri di Kira (con la percentuale di chiamate valide), ai prompt lunghi, alla
cache del prefisso e a tre brevi compiti agentici su un progetto di prova.
Scrive un JSON e una tabella Markdown in `build/bench-local/` (o in
`--output`); `--compare A.json B.json` confronta due esecuzioni e `--preflight`
controlla le misure disponibili senza contattare il server. Usa la libreria
standard; gli scenari con la richiesta di Kira importano `src/kira`. Se il
server ascolta su Windows e si lavora da WSL, lo si lancia con il Python di
Windows dell'app installata, passando i percorsi con `wslpath -w` (il comando è
nell'intestazione dello script).

Con `--server kira-local --model <modello di Ollama>` il banco misura Kira Local
come la userebbe l'app (`scripts/bench_kira_local.py`): sceglie e installa il
motore con l'installatore dell'app, collega il modello con hard link, calcola il
piano di Kira Tune per `--num-ctx` (di serie il `num_ctx` del Modelfile), avvia
llama-server con il supervisore e lo ferma alla fine. Il motore va nel profilo di
Kira, dove l'app lo ritrova (il CUDA si scarica una volta sola): un motore già
installato si verifica e si usa senza scriverci, e il download parte solo se
nessun llama-server partito dal profilo è acceso; il banco non scrive
`tune.json` e tiene il log di llama-server accanto al rapporto. Le opzioni
`--n-cpu-moe`, `--ubatch-size`, `--projector plan|gpu|ram|off` (di serie dove lo
mette il piano), `--threads` e `--mtp` cambiano il piano a mano; `--plan-only`
stampa il piano, con il posto vero del proiettore, e dice se si può avviare,
senza installare né avviare nulla. Un piano che dice «non avviare» non si forza,
e l'avvio viene rifiutato se Ollama tiene un modello in memoria. Il rapporto
mette le stime del piano accanto a ciò che llama-server scrive nel log
(`--log-verbosity 4`: buffer dei pesi, della cache KV e di calcolo per
dispositivo, strati sulla GPU, cache dell'indicizzatore, tensori MTP ignorati,
posto e buffer del proiettore, stima di `--fit`) e ai picchi misurati di VRAM e
RAM, con il sovraccarico del driver (aumento della VRAM meno i buffer del log) e
la VRAM rimasta libera al picco. Per llama-server registra anche la RAM privata
(su Windows `PrivateWorkingSetSize`, su Linux `RssAnon`) e il commit (su Windows
`PrivateUsage`, VRAM compresa), subito dopo il caricamento e al picco, accanto
al commit del sistema: la tabella li confronta con la stima della RAM privata e
del commit, senza e con cache dei prompt e punti di ripristino. Servono a tarare
le costanti in cima a `plan.py`. `--compare` resta valido tra Ollama e Kira Local e
riporta il rapporto mediano della velocità di scrittura. Le versioni recenti di
Ollama eseguono i modelli con un proprio `llama-server.exe`: il banco lo conta
tra i processi di Ollama e lo distingue da Kira Local per percorso.

`src/kira/local_engine/` contiene i pezzi del motore locale basato su
llama-server (llama.cpp). `builds.py` fissa la build di llama.cpp con indirizzo,
dimensione e SHA-256 di ogni archivio; per cambiarla si aggiornano tutte le
voci insieme, prendendo gli SHA-256 dal campo `digest` degli asset nell'API di
GitHub, e si verifica nel sorgente del tag che l'architettura dei modelli
previsti e la variabile `LLAMA_API_KEY` ci siano ancora. `hardware.py` sceglie
l'archivio (CUDA, Vulkan o CPU), `install.py` lo scarica nel profilo e lo
estrae in modo sicuro, `supervisor.py` avvia e ferma llama-server, `gguf.py`
legge solo l'intestazione dei GGUF e `ollama_models.py` collega con hard link
i modelli già scaricati da Ollama. I test usano un llama-server finto
(`tests/fixtures/fake_llama_server.py`) e archivi finti serviti in locale.
`scripts/local_engine_live.py` è invece una prova dal vivo leggera, fuori dai
test automatici: `linux` installa la build CPU per Linux in un profilo
usa-e-getta e avvia llama-server con un modello GGUF minuscolo, mentre
`windows-job`, lanciato con il Python di Windows, prova solo il Job Object con
processi figli finti.

Kira Tune decide come dividere un modello tra GPU e RAM prima di avviare
llama-server, senza leggere i pesi. `machine.py` misura VRAM totale e libera,
RAM totale e disponibile, limite di commit e commit in uso, core fisici e tipo
di disco (una query a `nvidia-smi`, file di `/proc` e `/sys`, chiamate Win32 e
il registro; mai PowerShell). Il limite di commit su Windows viene da
`GlobalMemoryStatusEx`, e `PagingFiles` del registro dice se Windows può
allargare il file di paging; su Linux si legge da `/proc/meminfo` solo con
`vm.overcommit_memory = 2`, l'unico modo in cui il kernel lo applica.
`plan.py` legge dall'intestazione GGUF le dimensioni dei tensori e divide i pesi
per strato in esperti e resto; cache KV q8_0 solo per gli strati che la tengono
(nei dubbi conta tutto). Conta solo gli strati che il motore carica: la testa MTP
(gli ultimi `nextn_predict_layers` blocchi, tensori `blk.N.nextn.*`) è ignorata
da llama.cpp e non occupa né VRAM né cache KV. La stima della VRAM somma pesi
sulla GPU, cache KV, buffer di calcolo, proiettore e il sovraccarico del driver
(`DRIVER_OVERHEAD`); deve restare sotto la VRAM libera all'avvio meno 1 GiB
(`DESKTOP_MARGIN`) per il desktop, il browser e la finestra di Kira. Se la VRAM
libera non si legge, il piano considera già occupato 1 GiB
(`VRAM_IN_USE_UNKNOWN`). Nello spazio che resta vanno quanti più strati di
esperti possibile (`--n-cpu-moe` lascia in RAM gli altri). Se non entra, il
contesto scende fino a 32K. Il micro-batch è 1024 se entra con lo stesso
contesto e costa al massimo due strati di esperti rispetto a 512, altrimenti
512. Le tabelle di consultazione come
`per_layer_token_embd` restano in RAM con `--override-tensor`. I pesi in RAM
sono mappati dai file: il piano conta come residenti la memoria allocata (KV e
buffer in RAM, proiettore) e i pesi letti a ogni token (esperti, strati, output),
non le tabelle lette a righe (`COLD_RAM_PARTS`: tabelle di consultazione ed
embedding di ingresso). Se la RAM disponibile non basta per la parte residente
più il margine (il più grande tra 4 GB e il 15%), il piano dice «non avviare» e
propone alternative; se mancano solo le tabelle, avvisa con
`lookup_tables_from_disk`. La parte residente conta anche ciò che cresce con
l'uso, alla dimensione massima, e la memoria del motore (`ENGINE_RAM`). I punti
di ripristino (`--ctx-checkpoints`) valgono lo stato ricorrente più la cache KV
delle finestre scorrevoli (`checkpoint_bytes`); se ne tengono quanti stanno in
`CHECKPOINTS_BUDGET` (1 GiB), tra 4 e 32. La cache dei prompt (`--cache-ram`)
prende la RAM che resta sopra la riserva, e il commit che resta sopra la sua
riserva, meno una voce del contesto intero (`cache_entry_bytes`: cache KV, stato
ricorrente e punti di ripristino), che llama-server alloca prima di togliere le
voci vecchie; al massimo 8 GiB a passi di 256 MiB, 0 se non regge almeno una
voce, perché llama-server terrebbe comunque l'ultima oltre il limite. Il commit
di llama-server è la VRAM senza il sovraccarico del driver (solo su Windows),
più la RAM privata, più quello che il motore riserva senza usarlo
(`ENGINE_COMMIT`); i pesi mappati non contano. Se con la riserva
(`COMMIT_RESERVE`) supera il commit disponibile il piano avvisa
(`commit_page_file_grows` se Windows gestisce il file di paging o può
allargarlo abbastanza, `commit_over_limit` se non si sa) o dice «non avviare»
(`commit_insufficient`, con `page_file_larger` e `free_commit` tra le
alternative). Avvisi e motivi sono codici stabili: i testi li scrive
l'interfaccia. `launch.py`
(`launch_for`) sceglie il contesto, chiede il piano con l'hardware misurato a
llama-server di Kira fermo e applica la configurazione ricordata da Kira Tune
se passa ancora il controllo della RAM e del commit; `ModelLaunch` porta
micro-batch, batch, posto del proiettore, `--cache-ram`, `--ctx-checkpoints` e
`--fit off`. `tune.py` prepara 3-4 configurazioni vicine
al piano, le misura con `trial.py` e ricorda la più veloce in
`local-engine/tune.json` per modello, PC, build e contesto (le configurazioni
provate non superano la VRAM utilizzabile del piano: `TUNE_SLACK` è 0); cambia
configurazione solo se scrive più veloce di oltre il 3%, o se a parità di
scrittura legge più veloce di oltre il 3%. `trial.py` avvia
llama-server con ogni configurazione, manda una richiesta fissa (circa 900 token
da leggere, 128 da scrivere), legge le velocità dai `timings` del server e lo
ferma; il log va in `kira-tune.log`. La prova parte dalle Impostazioni
(«Ottimizza per questo PC») tramite `backends/kira_local.py`. Le costanti delle
stime (sovraccarico del driver, margine, buffer di calcolo) sono tarate sui log
di llama-server e vanno ricontrollate con le misure vere quando cambia la build:
stanno in cima a `plan.py`, con la tabella dei punti misurati.
`tests/test_local_engine_calibration.py` ricalcola le corse misurate
dall'intestazione vera del modello (`tests/fixtures/qwen4-35b-iq2s-header.json`,
solo nomi, forme e tipi dei tensori): la stima deve restare sopra i buffer del
log più il sovraccarico misurato e superarli al massimo del 6%. Lo stesso file
confronta i punti di ripristino e le voci della cache dei prompt con il log, la
RAM privata stimata dopo il caricamento con quella misurata (tra 1,0 e 1,3
volte) e il commit stimato con quello misurato (tra 1,0 e 1,15 volte).

`backends/local_progress.py` gestisce le risposte lunghe dei modelli locali
(Ollama, Kira Local e l'endpoint compatibile OpenAI su questo computer o in rete
privata): sorveglia il silenzio della connessione, comprese le intestazioni
che i server locali mandano con il primo token, emette gli eventi di
avanzamento `local_progress` e costruisce gli esiti `LOCAL_MODEL_SILENT` e
`LOCAL_OUTPUT_CAP`. I testi per l'utente stanno in `ui/local_runs.py`. Nei test
il minuto si accorcia con `local_progress.MINUTE`.

`scripts/installed_smoke.py` gira invece dentro un contenitore usa-e-getta con il
pacchetto installato, senza checkout e con dati sintetici; lo usa `check_deb.py`.

## Aggiungere un provider

1. **Adapter.** Implementa `src/kira/backends/<nome>.py` con `discover()`,
   `run(ctx)` e `close()`. Emetti `message.delta` / `message.completed`,
   `tool.started` / `tool.completed`, `usage` e `session.updated` tramite
   `ctx.emit`. `claude_code.py` è un esempio compatto di adapter che osserva gli
   strumenti nativi del provider e offre quelli di Kira attraverso un server MCP
   interno; `ollama.py` mostra il ciclo di strumenti gestito da Kira.
2. **Registrazione nel servizio.** Aggiungilo alla fabbrica `_backend()` di
   `service/server.py`, al controllo dell'account in `prepare_provider()` se ne
   ha uno, e a `service/provider_routing.py` (`BACKENDS` e impostazioni ammesse
   in `_OWN_SETTINGS`): da lì derivano anche i provider accettati da
   `session.create` e dai metodi `backend.*`. Poi decidi le capacità condivise
   negli insiemi di `domain/providers.py`: `IN_PROCESS_BACKENDS` (inferenza HTTP
   dentro il servizio, senza un processo del provider), `WEB_BACKENDS` (browser
   e Computer di Kira) e `TEAM_BACKENDS` (Team e delega dalla chat). Le altre
   capacità hanno allowlist proprie in `service/assistant.py` (strumenti
   dell'assistente), `conversation_controls.py` (indicazioni), `project_tools.py`,
   `research.py`, `knowledge.py`, `autonomous_goals.py`, `reasoning_summaries.py`,
   `attachment_inputs.py` (immagini) e `tool_policy.py`.
   Lasciare fuori il provider da un insieme è una scelta legittima, non una
   dimenticanza, ma deve essere coerente con la tabella delle capacità in
   [Provider](PROVIDER.md). Fa eccezione `DOCTOR_BACKENDS` in `cli.py`: `doctor`
   interroga tutti i provider e un test lo confronta con `BACKENDS`.
3. **Interfaccia.** Esponilo in `ui/controller.py` (`setBackend`, etichette,
   capacità), nelle etichette condivise di `qml/KFormat.qml` (`providerLabel`),
   nella pagina dei modelli e nel popover del campo di scrittura in
   `qml/Main.qml`, nel dialogo di cambio provider (`ProviderSwitchDialog.qml` e
   `ui/provider_switch.py`) e nei cataloghi di traduzione.
4. **Documentazione.** Descrivi collegamento, strumenti, contesto e limiti in
   `docs/it/PROVIDER.md` e aggiorna la traduzione in `docs/en/`. Se il provider è
   un'integrazione sperimentale, dillo con quella parola, una volta.

## Aggiungere testo dell'interfaccia o una preferenza

- Marca le stringhe con `qsTr()` (QML) o `tr()` (Python) e aggiungi la
  traduzione inglese in `src/kira/ui/translations/en/*.json`.
  `check_translations.py` fallisce su voci mancanti, su voci che il sorgente
  non usa e su conflitti tra cataloghi.
- Le preferenze dell'interfaccia vivono in `ui/preferences.py` (`DEFAULTS` più
  la validazione in `valid_preference`) e sono esposte come proprietà e slot di
  `Workspace`; non chiamano mai l'IPC. Vengono salvate atomicamente in `ui.json`.
- Il testo di utente, provider e strumenti resta letterale: non passa dai
  cataloghi e non viene mai formattato una seconda volta.

## Aggiungere una lingua

Tutti i dati linguistici stanno in `src/kira/ui/translations/`:

- `languages.json`: registro dei codici lingua e dei nomi nativi mostrati nel
  selettore.
- `it/qt.json`: etichette italiane dei pulsanti standard di Qt; il resto del
  testo italiano è nel sorgente, perché l'italiano è la lingua d'origine.
- `en/core.json`, `en/qml.json`, `en/python.json` e gli altri file `en/*.json`:
  traduzioni inglesi raggruppate per proprietà. Ogni file è un oggetto JSON
  piatto che mappa il testo sorgente alla traduzione.

I cataloghi sono dati del pacchetto, non contenuti scaricati né template
eseguibili. Il loader valida codici, forma, limiti di dimensione per voce, file e
totale, e duplicati in conflitto. Una preferenza non supportata ricade
sull'italiano; una voce mancante ricade sul testo sorgente.

All'avvio la GUI compila i messaggi validati con `lrelease`, l'unico eseguibile
usato, preso dalla distribuzione PySide6 fissata, e carica cataloghi Qt nativi. I
file QM generati vivono in una cache privata indirizzata per contenuto, la cui
chiave include i messaggi sorgente, i contesti QML e la versione di Qt; il
riuso verifica l'integrità e la pubblicazione è atomica. Nessun catalogo binario
è committato.

Per aggiungere una lingua:

1. Aggiungi codice e nome nativo a `languages.json`, lasciando l'italiano.
2. Crea la cartella della lingua usando le chiavi complete dei cataloghi inglesi
   come inventario dei messaggi e traduci i JSON. Mantieni intatti i placeholder
   Python `{nome}` e Qt `%1`, e le estensioni nei filtri dei file. Traduci anche
   le etichette dei pulsanti standard di Qt.
3. Esegui `python3 scripts/check_translations.py`: controlla copertura dei
   messaggi marcati, duplicati in conflitto, placeholder e voci che il sorgente
   non usa. Le etichette generate da tabelle statiche hanno bisogno anch'esse di
   voci nel catalogo.
4. Esegui i test di localizzazione e dell'interfaccia e verifica layout alle
   dimensioni supportate, fallback dei caratteri, direzione del testo dove
   serve, persistenza della scelta, dati utente letterali e ogni dialogo nella
   nuova lingua.

Un catalogo registrato compare nel selettore senza toccare la logica; la
revisione di traduzione e layout resta a carico di chi aggiunge la lingua.

## Costruzione dei pacchetti

```sh
python3 scripts/build_deb.py                      # Ubuntu 24.04 (noble), Python 3.12 dell'host
python3 scripts/check_deb.py --target noble
python3 scripts/build_deb.py --target resolute    # Ubuntu 26.04, Python 3.14 in contenitore
python3 scripts/check_deb.py --target resolute
python3 scripts/build_windows.py --package        # Windows 10/11 (64 bit), programma di installazione .exe
```

Il build noble richiede `/usr/bin/python3` 3.12 e `dpkg-deb` sull'host; resolute
usa la ricetta separata in `packaging/resolute/` (Dockerfile, lock dei requisiti
di build); il programma di installazione Windows usa NSIS 3 (`nsis` su Ubuntu),
`uv` e un Python 3.12 dell'host per precompilare i moduli. I controlli con `check_deb.py` girano in contenitori usa-e-getta,
lanciano l'applicazione da fuori del checkout ed esercitano ciclo di vita del
pacchetto e conservazione dei dati. Docker serve per questi controlli e per il
build resolute, non per usare Kira. Gli output vanno in `dist/`
(`kira-desktop_<versione>_amd64.deb`, `kira-desktop_<versione>_windows_amd64_setup.exe` e `SHA256SUMS`) e `dist/resolute/`.

Che cosa contiene il pacchetto:

- le dipendenze Python **immutabili** sotto `/opt/kira-desktop/lib/`, installate
  dal lock `packaging/requirements.lock.txt` senza `pip` privilegiato;
- un launcher che usa il Python di sistema e antepone quella cartella al
  percorso di importazione, installato come `/usr/bin/kira-desktop` e con il
  nome breve `/usr/bin/kira`;
- l'unità systemd utente, il file `.desktop` e l'icona di Kira nel tema
  `hicolor` (`/usr/share/icons/hicolor/<N>x<N>/apps/kira-desktop.png`, da 16 a
  512 pixel) e in `/usr/share/pixmaps/kira-desktop.png`;
- in `/usr/share/doc/kira-desktop/`: la licenza di Kira (`copyright`), le licenze
  di terze parti in `licenses/` (Qt e il modulo WebAssembly di DeepSeek Web),
  `dependencies.json` con nome, versione e licenza di ogni dipendenza inclusa, il
  lock dei requisiti e la documentazione (README, `docs/` e i documenti della
  comunità) con la struttura del repository, così i collegamenti relativi
  funzionano;
- le dipendenze native dichiarate, tra cui `xvfb` e `libxtst6` per il browser
  isolato.

Il pacchetto **non** contiene pesi di modelli, binari o credenziali di Codex,
Chromium (lo scarica l'utente con `kira-desktop browser-install`) né l'extra
Claude Code. Tieni i due target separati: i loro output ABI non sono
intercambiabili. Dopo aver cambiato una dipendenza ricostruisci e ricontrolla
entrambi gli artefatti; per identificare un pacchetto confronta il suo SHA256 e
il contenuto Python/QML/asset con il sorgente, non il solo nome del file.

Il programma di installazione Windows è un progetto NSIS
(`packaging/windows/kira-desktop.nsi`, con le immagini e l'icona accanto) e
contiene tutto ciò che installa: il sorgente; in `runtime\` il CPython di
python-build-standalone della versione fissata in `scripts/build_windows.py`
(archivio accettato solo con l'impronta SHA-256 scritta lì, senza Tk, test e
pip) con le wheel `win_amd64` di `requirements.lock.txt`, esportato da `uv.lock`
come per il `.deb` e installato al build con `--require-hashes --only-binary
:all:`, quindi senza extra né Claude Code; `KiraDesktop.exe`, copia di
`pythonw.exe` a cui il build aggiunge icona e informazioni di versione; `uv.exe`
della versione fissata, solo per la procedura manuale di Claude Code. Durante
l'installazione non si scarica nulla e non parte nessuna shell: il programma di
installazione esegue solo il Python incluso, con `packaging/windows/kira_setup.py`,
per fermare il servizio e registrare la scelta della pagina sulla privacy. Un
aggiornamento estrae programma e Python accanto a quelli installati e li scambia
solo dopo aver fermato Kira, quindi le librerie seguono sempre il blocco della
nuova versione. `tests/test_windows_installer_bootstrap.py` fallisce se nel
progetto tornano download, PowerShell, script `.vbs` o se mancano la
disinstallazione, la pagina sulla privacy o un'altra pagina della procedura.
La firma Authenticode segue la [politica di firma](../../CODE_SIGNING_POLICY.it.md).

I timestamp riproducibili del pacchetto si appoggiano alla cache QML con chiave
di contenuto: un pacchetto nuovo non deve mai riattivare una cache vecchia, le
sovrascritture esplicite della cache vanno rispettate e le variabili d'ambiente
temporanee vanno ripristinate dopo il primo caricamento. Un aggiornamento non si
risolve cancellando cache o dati non correlati.

## Pubblicare una versione

1. Sulla linea `dev/<versione>` aggiorna la versione in `pyproject.toml` e in
   `src/kira/__init__.py`, poi esegui `uv lock` (cambia solo la riga del
   progetto) e aggiorna il segnaposto della versione in
   `.github/ISSUE_TEMPLATE/bug_report.yml`.
2. Esegui tutti i [controlli](#controlli), rigenera le schermate se
   l'interfaccia è cambiata, costruisci e controlla entrambi i pacchetti come
   descritto sopra, poi porta `main` allo stesso commit.
3. In **Actions → Release packages → Run workflow**, scegli `main`. Il workflow
   `.github/workflows/release.yml` costruisce i pacchetti con gli stessi
   script e li controlla con `check_deb.py` nei contenitori; puoi lanciarlo anche
   da `dev/<versione>` per provare costruzione e controlli senza pubblicare nulla.
   Solo su `main` un secondo job, l'unico con permesso di scrittura, allega i
   pacchetti a una **bozza** di release `v<versione>` con nomi stabili
   (`kira-desktop_ubuntu24.04_amd64.deb`, `kira-desktop_ubuntu26.04_amd64.deb`,
   `kira-desktop_windows_amd64_setup.exe`)
   con `SHA256SUMS` e la sua firma `SHA256SUMS.sig` (vedi
   [Firma delle release](#firma-delle-release)). Le note della bozza partono da
   `.github/release-notes.md` e collegano la documentazione del commit
   costruito, così i collegamenti funzionano già nella bozza; se la bozza
   esiste già, il workflow ne aggiorna solo il commit e i file, senza toccare
   le note.
4. Controlla la bozza, completa le note e pubblicala: la pubblicazione crea il
   tag. Il workflow si rifiuta di sostituire i file di una versione già
   pubblicata, quindi ogni correzione successiva richiede una nuova versione.
5. Conserva una copia esatta della versione pubblicata come
   `release/<versione>`.

I nomi stabili mantengono validi i collegamenti `releases/latest/download/...`
usati nel README e in [Installazione](INSTALLAZIONE.md#installazione-da-pacchetto)
e dall'aggiornamento da Kira, che cerca i pacchetti con quei nomi nell'ultima
release.

### Firma delle release

L'aggiornamento da Kira installa un pacchetto solo se `SHA256SUMS.sig` verifica
`SHA256SUMS` con la chiave pubblica Ed25519 integrata in `src/kira/ui/updates.py`;
`packaging/release-signing-key.pub.pem` contiene la stessa chiave e un test
controlla che coincidano. Il job di pubblicazione firma `SHA256SUMS` con il
segreto del repository `KIRA_RELEASE_SIGNING_KEY` (la chiave privata Ed25519 in
formato PEM) tramite `openssl pkeyutl -sign -rawin`, verifica la firma con
`packaging/release-signing-key.pub.pem` e allega `SHA256SUMS.sig` alla bozza.
Senza il segreto il job si ferma: una release non firmata non viene pubblicata.

Per provare l'aggiornamento senza GitHub, `KIRA_UPDATE_RELEASE_URL` indica a Kira
un altro indirizzo con lo stesso formato JSON di `releases/latest`, per esempio
un server locale in un container di prova. La firma resta obbligatoria e viene
sempre verificata con la chiave integrata.

Per creare una coppia di chiavi, dalla radice del checkout e con la chiave
privata in una cartella privata fuori da esso:

```sh
(umask 077 && openssl genpkey -algorithm ed25519 -out <cartella privata>/release-signing-key.pem)
openssl pkey -in <cartella privata>/release-signing-key.pem -pubout -out packaging/release-signing-key.pub.pem
```

Copia il contenuto della chiave privata nel segreto
`KIRA_RELEASE_SIGNING_KEY` (**Settings → Secrets and variables → Actions**) e
conservane un backup privato: non va mai nel repository. Una chiave pubblica
nuova va anche copiata in `RELEASE_PUBLIC_KEY` in `src/kira/ui/updates.py`.

Le installazioni esistenti conoscono solo la chiave integrata nella loro
versione. Per sostituire la chiave, pubblica prima una versione che contiene la
nuova chiave pubblica ma è ancora firmata con la vecchia; solo le versioni
successive possono essere firmate con la nuova chiave. Nella versione intermedia
la vecchia chiave pubblica resta in `packaging/release-signing-key.previous.pub.pem`
e il segreto contiene ancora la vecchia chiave privata: il job accetta una firma
che verifica con una delle due chiavi pubbliche. Dopo la sua pubblicazione
sostituisci il segreto con la nuova chiave privata e rimuovi il file della
vecchia chiave pubblica. Kira chiede sempre
l'ultima release: un'installazione che non ha ricevuto la versione intermedia
prima di quella firmata con la nuova chiave la rifiuta e va aggiornata con la
[procedura manuale](INSTALLAZIONE.md#procedura-manuale).

## Personalizzazione dell'interfaccia

La mascotte è `src/kira/ui/assets/kira-mascot.png` (PNG con trasparenza): è
l'immagine di Kira dentro l'app (caricamento, avatar, scelta del provider).
L'icona dell'applicazione è `src/kira/ui/assets/kira-icon.png`, 512×512 con gli
angoli arrotondati trasparenti; `src/kira/ui/icon.py` ne ricava ogni misura allo
stesso modo per la finestra, per Windows e per Linux: dimezza l'immagine finché
può, la scala in modo morbido solo nell'ultimo passo e dà un leggero contrasto ai
contorni delle misure fino a 96 pixel. Lo stesso PNG dà sempre gli stessi byte.
`uv run python scripts/render_installer_images.py` riscrive dall'icona
`packaging/windows/kira.ico` (15 misure da 16 a 256 pixel, fotogrammi PNG) e le
icone del tema `hicolor` in `packaging/icons/hicolor/` (da 16 a 256 pixel; quella
da 512 è l'immagine stessa); i file generati sono nel repository, così i build
dei pacchetti non hanno bisogno di una libreria di immagini. Tema,
preset, colori e caratteri che l'utente può cambiare sono descritti in
[Aspetto e lingua](ASPETTO_E_LINGUA.md); le decorazioni della finestra restano
del window manager.

I componenti QML condivisi definiscono pulsanti, campo di scrittura, menu, barre
di scorrimento e dialoghi; i modelli e i controller Python forniscono dati
limitati e comandi. Le aree di lavoro usano `KiraPanel` e `KiraPanelHost` per i
pannelli, `ToolReceipt` per le ricevute degli strumenti, `KButton` (con
selezione discreta opzionale), `KIcon`, `KComboBox`, `KScrollBar` e `KToolTip`.
Lo stile legge la palette dell'aspetto in `ui/appearance.py`; questi file
devono stare nel wheel e nei pacchetti nativi.

Quando tocchi un controllo condiviso, mantieni:

- selezione e copia del testo, anche nelle ricevute e nei blocchi di codice;
- il focus da tastiera e l'ordine di navigazione;
- lo scaling dei caratteri e la risoluzione alta;
- i layout nelle finestre piccole e con il browser affiancato;
- la posizione di scorrimento stabile durante lo streaming;
- il testo esterno letterale: solo il renderer Markdown dell'assistente
  interpreta formattazione.

Controlla le dimensioni implicite reali del controllo e il contrasto dei popup
in tema chiaro, scuro e personalizzato. La cache QML con chiave di contenuto
garantisce che la modifica venga caricata anche in un pacchetto con timestamp
fissi.

## Uscita su console, pipe e file

La regola sta in `kira.console`, chiamata all'inizio di ogni comando
(`kira.cli.main`): nessun carattere manda Kira in errore.

- In una pipe o in un file Kira scrive e legge UTF-8, qualunque sia la codifica
  di sistema (cp1252 su molti Windows). I launcher usano `python -I`, che ignora
  `PYTHONUTF8` e `PYTHONIOENCODING`: per questo lo fa il codice.
- Su una console resta la codifica della console; un carattere che non c'è
  diventa «?».
- Il JSON in una pipe o in un file (`-p --json`, `rpc`, `doctor`, errori) è
  solo ASCII (`ensure_ascii`); sulla console mantiene le lettere.
- Su Windows i colori richiedono `ENABLE_VIRTUAL_TERMINAL_PROCESSING`: Kira lo
  accende con `SetConsoleMode`; se la console lo rifiuta, Kira Terminal non
  scrive colori.
- I file di testo si aprono sempre con `encoding=` esplicito.
- I launcher installati (`packaging/launcher.py`, `launch_kira.pyw`) mettono
  `sys.dont_write_bytecode = True` prima di importare Kira: nessun
  `__pycache__` nella cartella del programma.

## Disciplina sorgente/profilo

Codice sorgente e dati utente hanno cicli di vita separati. I profili
persistenti stanno fuori dal checkout, nei percorsi XDG standard o in un
`KIRA_HOME` assoluto scelto esplicitamente. Nel repository non entrano
credenziali, chat, backup, rapporti locali, schermate di sessioni personali né
percorsi con nomi utente reali: `check_public_tree.py` ne intercetta una parte,
il resto è responsabilità della revisione. `KIRA_HOME` non isola le credenziali
di Codex né le quote di un account condiviso: per questo i test usano provider
finti e profili isolati per default.

## Rami e commit

- `main` contiene l'ultima versione pubblicata, una sola istantanea revisionata
  per rilascio, ed è l'unico ramo del repository pubblico: apri le pull request
  contro `main`.
- Il manutentore sviluppa la versione successiva su un ramo `dev/<versione>` e
  conserva copie esatte delle versioni pubblicate come `release/<versione>`;
  questi rami non sono pubblicati.

I messaggi di commit seguono la forma `type(scope): summary`, per esempio
`fix(ollama): report stream inactivity as a timeout` oppure
`docs(guide): describe sidebar modes`. Tipi: `feat`, `fix`, `docs`, `test`,
`refactor`, `security`, `ci`, `i18n`, `style`, `chore`. Il codice, i commenti e
i commit sono in inglese; la documentazione d'origine è in `docs/it/`.

## Che cosa deve contenere una pull request

1. La descrizione della modifica di comportamento e del documento che tocca.
2. L'elenco dei controlli eseguiti; se hai fatto una verifica con un provider
   reale, dillo e indicane la portata, senza allegare il rapporto.
3. Un test che fallirebbe senza la modifica.
4. L'aggiornamento della documentazione in `docs/it/` per ogni cambiamento
   visibile all'utente o rilevante per gli sviluppatori, e della corrispondente
   traduzione in `docs/en/`.
5. Le voci di catalogo per ogni nuova stringa dell'interfaccia e, se hai aggiunto
   una `ComboBox`, i contatori aggiornati nei test.

Per i problemi di sicurezza segui [SECURITY.it.md](../../SECURITY.it.md) invece di
aprire una issue pubblica; le regole di convivenza sono nel
[Codice di condotta](../../CODE_OF_CONDUCT.it.md).
