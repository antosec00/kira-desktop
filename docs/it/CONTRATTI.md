# Contratti tecnici di Kira Desktop

Questo documento è il riferimento unico per chi sviluppa su Kira o vuole
capirne il funzionamento interno: descrive il protocollo IPC tra interfaccia e
servizio, i metodi disponibili con i loro parametri, gli eventi durevoli, i
permessi, l'interfaccia che un provider deve implementare, gli strumenti esposti
al modello e i limiti numerici. Per la visione d'insieme dei processi leggi
[Architettura](ARCHITETTURA.md); per il significato pratico dei permessi
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md).

## 1. Processi e dati

### Catena dei processi

```
GUI (PySide6/QML)  →  IPC locale (socket Unix privato; su Windows TCP autenticato su 127.0.0.1)  →  servizio asyncio  →  provider
```

- La GUI non esegue mai strumenti e non scrive mai il database: invia
  richieste, riceve risposte ed eventi e li presenta.
- Solo il servizio scrive SQLite. Ogni modifica di stato è registrata nel
  database prima di essere pubblicata ai client.
- I provider (Ollama, Codex, OpenAI diretto, DeepSeek, Claude Code, Google Cloud, Kira Cloud, OpenRouter con chiave propria) ricevono un
  `RunContext` dal servizio e usano le sue callback per emettere eventi,
  eseguire strumenti e chiedere approvazioni. Un provider non ha accesso diretto
  al database né alla GUI.
- Tutti i dizionari che attraversano un confine sono JSON. Gli ID sono stringhe
  UUID opache; i timestamp sono ISO 8601 in UTC.

Il socket vive in `$XDG_RUNTIME_DIR/kira/service.sock` (con `KIRA_HOME` in
`runtime/` sotto quella cartella; senza `XDG_RUNTIME_DIR` in `runtime/` sotto la
cartella di stato): la cartella ha permessi `0700`, il socket `0600`, e un lock
di processo garantisce un solo servizio per profilo dati.

### Finestra unica e arresto

Per ogni profilo c'è una sola finestra. Ascolta con un `QLocalServer` a un
indirizzo legato al profilo: su Linux `window.sock` nella stessa cartella
`runtime` del servizio (permessi `0700`); su Windows una pipe con nome
`kira-desktop-window-<hash>` (le prime 24 cifre esadecimali di uno SHA-256 di
utente e cartella di configurazione). Un secondo avvio vi scrive una riga e
aspetta `ok`, poi termina: `show` mostra la finestra, `spotlight` la mostra con
lo Spotlight aperto, `quit` fa come **Esci da Kira** (con la conferma se Kira
lavora), `ping` non fa nulla e serve al programma di installazione per sapere
quando la finestra non c'è più. Un comando sconosciuto riceve `unknown`; le
righe oltre 64 byte vengono scartate.

Chiudere la finestra non la termina: resta l'icona nell'area di notifica.
**Esci da Kira** chiede `service.shutdown`; con lavoro in corso la risposta
`BUSY` apre la conferma, che può chiedere `{stop_work:true}` oppure
`{when_done:true}`. Poi la GUI tiene fermo il riavvio automatico del servizio,
aspetta fino a 5 secondi che il servizio chiuda la connessione, chiude la
propria e controlla ogni 200 ms il processo indicato da `pid` e
`process_started`; se dopo 35 secondi dalla richiesta il processo vive ancora,
lo termina (su Windows con `TerminateProcess` dopo aver verificato l'ora
d'avvio sullo stesso handle; su Linux con `systemctl --user stop` se il
servizio gira nell'unità systemd, altrimenti `SIGTERM` e poi `SIGKILL`). Dal
lato del servizio la chiusura è limitata: i client rimasti vengono interrotti,
l'attesa della chiusura del server dura al massimo 3 secondi e, se dopo 30
secondi dall'inizio dell'arresto il processo non è ancora uscito, un controllo
indipendente lo termina con codice 0 scrivendo nel log il passo in cui era
fermo.

### Avvio all'accensione

`kira-desktop --background` avvia la GUI con la finestra nascosta e la sola
icona, e aspetta fino a 20 secondi che l'area di notifica compaia; senza area
di notifica mostra la finestra. L'impostazione **Avvia Kira all'accensione**
scrive su Windows il valore `Kira Desktop` di
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` con
`"<cartella>\runtime\Scripts\KiraDesktop.exe" -I "<cartella>\launch_kira.pyw"
--background`, e su Linux `$XDG_CONFIG_HOME/autostart/kira-desktop.desktop`
(`~/.config` se la variabile manca) con `Exec=/usr/bin/kira-desktop
--background`. La voce stessa è l'impostazione: Kira non ne conserva una copia.
Solo un'installazione dal programma di installazione o dal pacchetto `.deb`,
nel profilo predefinito, la offre; la disinstallazione su Windows toglie il
valore.

Su Windows nativo il servizio ascolta invece su `127.0.0.1`, su una porta
effimera assegnata all'avvio. Una porta di loopback non ha un proprietario,
quindi a ogni avvio il servizio genera un segreto casuale di 64 cifre
esadecimali e scrive, con una sostituzione atomica, un file di testo di due
righe nello stesso percorso `runtime\service.sock` (sotto `%LOCALAPPDATA%\Kira`
o `KIRA_HOME`): `127.0.0.1:<porta>` e il segreto. GUI e riga di comando
rileggono quel file a ogni connessione. Su questo trasporto il primo frame di
ogni connessione deve essere

```json
{"version": 1, "id": "a1", "method": "auth", "params": {"token": "<segreto>"}}
```

a cui il servizio risponde `{"version": 1, "id": "a1", "result":
{"authenticated": true}}`. Qualunque altro primo frame, un frame oltre 4096
byte o nessun frame entro 10 secondi ricevono l'errore `UNAUTHENTICATED` e la
connessione viene chiusa senza leggere altro: una connessione non autenticata
non diventa un client e non riceve eventi. Dopo `auth` il protocollo è
identico a quello del socket Unix, che non usa `auth`. La protezione del
segreto è quella del file che lo contiene, cioè della cartella del profilo. Un
file con la sola prima riga appartiene a un servizio precedente
all'autenticazione: i client lo contattano senza `auth`, così un aggiornamento
può chiedergli di fermarsi.

### Entità principali

| Entità | Campi |
| --- | --- |
| Progetto | `id, name, root, instructions, permission, created_at, updated_at, memory` |
| Sessione (chat) | `id, project_id, backend, model, settings, backend_ref, created_at`; il titolo è salvato in `settings.chat_title` e non viene inviato con le richieste della chat (i titoli delle altre chat compaiono negli estratti tra chat); `archived` è un flag derivato |
| Esecuzione (run) | `id, session_id, request_id, prompt, state, created_at, updated_at, error, outcome, last_seq` |

Ogni esecuzione espone anche metadati derivati: `source` (`user`,
`team_followup`, `goal_continuation`), `execution_lane`, `related_team_id` ed
`effective_permission` quando la chat gira in sola lettura accanto a un Team.
`backend_ref` (il riferimento nativo del provider, per esempio un thread Codex)
appartiene esclusivamente al provider che l'ha prodotto: un cambio di provider
ritira la generazione corrente e ne apre una nuova senza riferimento.

Vincoli: una sola esecuzione ordinaria attiva per progetto (con l'unica
eccezione di una chat in sola lettura accanto a un Team attivo); una sessione
appartiene a un progetto, un'esecuzione a una sessione; le sessioni dei membri
di un Team non possono essere avviate con `run.start`.

### Permessi di progetto

| Valore | Etichetta nell'app | Significato |
| --- | --- | --- |
| `read_only` | **Sola lettura** | Solo lettura e ricerca di file dentro il progetto; nessun comando. |
| `project_write` | **Scrittura nel progetto** | Scrittura di file con gli strumenti di Kira, limitata alla radice del progetto; per Codex corrisponde alla sandbox `workspace-write`. Nessun comando arbitrario. |
| `trusted_host` | **Host fidato** | Come `project_write`, più comandi arbitrari eseguiti come l'utente; la cartella di lavoro non è una sandbox. Per i soli comandi lanciati dal servizio (`run_command`, worker degli strumenti di progetto) viene richiesta la modalità `workspace_write`, che su Linux limita le scritture quando Landlock o Bubblewrap sono disponibili (vedi [Confinamento dei comandi](#confinamento-dei-comandi-eseguiti-dal-servizio)). Per Codex corrisponde a `danger-full-access`. |
| `full_access` | **Accesso completo** | Come Host fidato senza alcuna limitazione delle scritture (`unrestricted`), e in più gli strumenti file accettano percorsi fuori dal progetto, nei limiti dei permessi dell'utente di sistema. Nessun privilegio amministrativo automatico. |

Gli insiemi usati dal codice sono: scrittura = `project_write, trusted_host,
full_access`; host = `trusted_host, full_access`. Le modalità **Pianifica**,
**Revisione** e **Riepiloga** riducono il contesto di esecuzione a `read_only`
senza modificare il permesso salvato. Un'approvazione concessa durante una
esecuzione non può mai ampliare il permesso del progetto.

### Stati di un'esecuzione

```
queued → running → [awaiting_input → running]* → completed | failed
running / awaiting_input → cancelling → cancelled | interrupted
qualsiasi stato non terminale trovato al riavvio del servizio → interrupted
```

- Gli stati terminali sono `completed`, `failed`, `cancelled`, `interrupted`.
- `completed` segue solo l'esito terminale positivo del provider: una richiesta
  accettata o uno stream interrotto non lo producono.
- Una richiesta di annullamento (`cancelling`) non è conferma di annullamento;
  la conferma arriva con `cancelled`, oppure con `interrupted` se il provider
  non ha potuto confermare.
- Un'esecuzione lasciata incompleta da un riavvio del servizio diventa
  `interrupted` e **non viene mai ripetuta automaticamente**: ogni effetto
  incerto resta tale finché l'utente non decide di continuare.

### Identità delle richieste e idempotenza

Ogni mutazione che può avere effetti esterni porta un `request_id` scelto dal
client (UUID). Il servizio salva l'identità e un'impronta dell'input prima di
produrre effetti, e segue sempre la stessa regola:

- una ripetizione con **lo stesso** input restituisce il risultato già
  registrato senza ripetere l'operazione;
- un riuso dell'identità con input **diverso** fallisce con `CONFLICT`;
- un'operazione il cui esito è rimasto incerto (per esempio un lancio nativo
  interrotto) resta `unknown` e non viene ripetuta da sola.

Vale per ogni metodo che accetta `request_id` (esecuzioni, coda, indicazioni,
diramazioni, cambi di provider, Team, obiettivi, azioni native, Ricerca,
strumenti di progetto, Anima, note di contesto, assistente). Per le richieste
della chat (esecuzioni, coda, indicazioni, diramazioni, cambi di provider,
obiettivi, compattazioni, note di contesto, assistente) e per le modifiche di
Anima, Ricerca e strumenti di progetto la GUI salva l'identità in sospeso prima
di inviare l'RPC, così un riavvio dell'applicazione può verificarne l'esito
invece di generare un duplicato. Le identità dei comandi dei Team e delle
aperture native restano in memoria finché la finestra è aperta: dopo un riavvio
controlla **Attività** o la vista Team prima di ripeterli.

## 2. Protocollo IPC

### Frame

Il canale trasporta JSON UTF-8 delimitato da newline. Ogni frame (richiesta,
risposta o notifica) deve stare in **1 MiB** compreso il terminatore. Una
richiesta più grande chiude la connessione; una risposta o una notifica che
supererebbe il limite è sostituita da un errore `OUTPUT_LIMIT`, e un frame del
browser troppo grande viene scartato.

```json
{"version": 1, "id": "c1", "method": "run.start", "params": {"...": "..."}}
{"version": 1, "id": "c1", "result": {"...": "..."}}
{"version": 1, "id": "c1", "error": {"code": "INVALID_ARGUMENT", "message": "..."}}
{"version": 1, "event": {"schema_version": 1, "run_id": "...", "seq": 7, "type": "...", "timestamp": "...", "payload": {}}}
{"version": 1, "team_event": {"schema_version": 1, "team_id": "...", "seq": 3, "type": "...", "timestamp": "...", "payload": {}}}
{"version": 1, "browser_event": {"type": "frame", "project_id": "...", "session_id": "...", "browser_id": "...", "generation": 2, "seq": 41, "payload": {}}}
```

- `version` è la versione del protocollo. Un valore diverso da quello del
  servizio è rifiutato con `INCOMPATIBLE_VERSION` **prima** di qualsiasi
  mutazione.
- `id` correla risposta e richiesta ed è scelto dal client; non ha nulla a che
  fare con il `request_id` durevole dei parametri.
- Le notifiche (`event`, `team_event`, `browser_event`) non hanno `id`. `event`
  e `team_event` arrivano solo ai client che si sono iscritti (`run.subscribe`,
  `team.subscribe`); i frame di `browser_event` arrivano solo ai client che
  osservano quel browser (`session.browser.watch`), mentre i cambi di stato del
  browser arrivano a ogni desktop connesso, così può mostrare un browser aperto
  dall'agente.

### Handshake

`hello {}` → `{version, app_version, edition, root, capabilities, pid,
process_started}`. La
GUI lo invia per primo e rifiuta di continuare se `app_version` non coincide
con la propria. `pid` e `process_started` (l'ora d'avvio del processo data dal
sistema, in un formato opaco da confrontare solo per uguaglianza) identificano
il processo del servizio: con la coppia, e mai con il solo `pid`, la GUI
riconosce che quel servizio è ancora vivo anche dopo un riuso del numero.
`edition` è `desktop` (Kira Desktop) o `terminal` (Kira Terminal da sola) e
`root` è la cartella da cui gira il servizio: la cartella dell'installazione,
con il file `edition` accanto al launcher, oppure la cartella `src` di una
copia dei sorgenti. Un client della stessa versione ma di un'altra edizione o
di un'altra cartella tratta il servizio come uno di un'altra versione (vedi
§8).
`restart_notice` (`{reason, stopped_at, run_ids}`) c'è solo quando systemd ha
riavviato il servizio da solo dopo un arresto non chiesto: `reason` vale
`out_of_memory` o `unexpected` e `run_ids` elenca le esecuzioni che quell'arresto
ha interrotto; quelle ancora aperte all'avvio hanno anche
`outcome.service_stop`. Le
`capabilities` sono flag booleani (`durable_runs`, `replay`, `tools`, `memory`,
`workspaces`, `desktop_actions`, `diagnostics`, `teams`, `input_questions`,
`workbench`, `prompt_queue`, `run_modes`, `chat_goals`, `autonomous_goals`,
`provider_continuity`, `image_attachments`, `embedded_browser`,
`image_editor`, `ambient_spotlight`, `interactive_canvas`,
`project_research`, `knowledge`, `project_tools`, `personalized_souls`,
`os_sandbox`, `shadow_checkpoints`, `semantic_code_index`). In Kira Terminal da
sola `embedded_browser`, `image_editor`, `ambient_spotlight` e
`interactive_canvas` sono `false` e i flag di Studio mancano: le richieste che
li usano (browser, Studio, `image_edit.prepare`) rispondono `DESKTOP_ONLY`.
Sul trasporto TCP
di Windows `hello` segue il frame `auth` descritto in §1. `os_sandbox` è
`true` solo quando il sistema può davvero confinare un comando (Landlock
verificato con un processo di prova, oppure Bubblewrap utilizzabile); il
dettaglio è in `system.resources`, campo `sandbox` (`{available,
backend:"landlock"|"bwrap"|"none", landlock_abi, bwrap_available}`).

### Regole di validazione

- Ogni metodo accetta solo i campi elencati: un parametro sconosciuto produce
  `INVALID_ARGUMENT`. I tipi sono verificati nel servizio; i booleani non sono
  accettati dove è atteso un intero.
- Le stringhe non possono contenere `\0`; salvo diverso limite, una stringa è
  accettata fino a 200.000 byte codificati (il prompt usa questo limite).
- Nessun messaggio della GUI contiene stringhe eseguibili: i comandi nativi
  sono identificati da ID fissi, mai da testo di shell.
- Errori ricorrenti: `INVALID_ARGUMENT`, `NOT_FOUND`, `CONFLICT` (identità
  riusata con input diverso), `BUSY` (lavoro attivo o impostazioni in
  aggiornamento), `ARCHIVED`, `MANAGED_RUN` (sessione di un Team),
  `UNSUPPORTED` (funzione non disponibile con quel provider o in quella chat),
  `PERMISSION_DENIED`, `UNAVAILABLE`, `UNSAFE_PATH`, `QUEUE_FULL`,
  `OUTPUT_LIMIT`, `SHUTTING_DOWN`. Il trasporto usa inoltre `INVALID_REQUEST`
  (frame non valido), `METHOD_NOT_FOUND`, `INTERNAL_ERROR` e, sul TCP di
  Windows, `UNAUTHENTICATED`.
- Mentre `settings.update` è in corso, `run.start`, `team.start`,
  `team.resume`, `goal.start`, `goal.resume`, `assistant.resume`,
  `session.switch/configure/fork/compact`, un altro `settings.update` e i
  metodi `backend.*` rispondono `BUSY`. Durante lo spegnimento ogni metodo che
  avvia lavoro, comprese le aperture native (`desktop.launch`,
  `workspace.launch`), risponde `SHUTTING_DOWN`.

### Consumatori lenti

Ogni client ha una coda di uscita di 128 messaggi. Se la coda si riempie, oppure
un frame non può essere scritto entro 5 secondi o codificato, il client viene
scollegato: non può mai bloccare le scritture durevoli del servizio. Al
ricollegamento recupera con `run.subscribe {after_seq}` (e `team.subscribe`),
deduplicando per `(run_id, seq)`. Le immagini del browser (i frame di
`browser_event`) non passano per questa coda: viene conservata solo l'ultima.

## 3. Metodi IPC

Convenzione: `metodo {parametri} → {risultato}`; `?` indica un campo opzionale.

### Progetti

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `project.list` | `{}` → `{projects:[]}` | Ordinati per `updated_at` decrescente. |
| `project.create` | `{name, root, instructions?, permission?}` → `{project}` | `permission` predefinito `read_only`. |
| `project.update` | `{project_id, name?, instructions?, permission?, memory?, share_session_summaries?}` → `{project}` | Il cambio di permesso è rifiutato con lavoro attivo. `share_session_summaries` è un flag atomico nella memoria del progetto. |
| `project.delete` | `{project_id}` → `{deleted, project_id, purged}` | Rimuove il progetto, le sue chat e i dati indicizzati interni di Kira senza toccare la cartella né i file dell'utente su disco (`root`). Rifiutato con `BUSY` se ci sono esecuzioni, Team, strumenti o browser manuali attivi; preserva eventuali memorie Soul con ambito `profile`. |
| `project.snapshot` | `{project_id}` → `{project, sessions:[], runs:[], artifacts:[], messages:[]}` | Ogni run include `last_seq`; i messaggi hanno `run_id, role, content` e, per l'assistente, `item_id` e `complete`. Il payload è limitato a 700 KB con anteprime e omissioni segnalate. |
| `project.context` | `{project_id, session_id?}` → `{content, sources, truncated, enabled, chars}` | Mostra il blocco di estratti da altre chat che Kira fornirà al prossimo turno. |
| `project.files` | `{project_id, query?, limit?}` → `{files:[], truncated, scanned, gitignore, limits:{entries, depth, matches}}` | Ricerca contenuta nella radice per le menzioni `@`; `limit` 1–200 (40), `query` fino a 1.000 byte UTF-8; 10.000 voci e profondità 32 esplorate al massimo. |
| `project.changes` | `{project_id, path?}` → `{diff, truncated, ...}` | Modifiche Git staged/unstaged/untracked come testo inerte; non esegue hook, filtri né driver esterni; risposta limitata a 650 KB. |
| `checkpoint.list` | `{project_id, session_id?}` → `{checkpoints:[]}` | Elenco dei checkpoint Shadow Git del progetto (fino a 50 voci `auto_run`, `manual`, `pre_restore_backup`). |
| `checkpoint.create` | `{project_id, session_id?, label?}` → `{checkpoint}` | Cattura uno snapshot manuale dell'albero di lavoro nel repository Git ombra senza toccare `.git` dell'utente. Richiede progetto inattivo. |
| `checkpoint.diff` | `{project_id, checkpoint_id}` → `{checkpoint, files:[], diff, truncated}` | Diff in sola lettura del checkpoint rispetto a `parent_tree` (o all'albero corrente). |
| `checkpoint.restore` | `{project_id, checkpoint_id, target?:"before"\|"after", session_id?}` → `{ok, checkpoint, target, restored_tree, restored_files, removed_files, backup_checkpoint}` | Ripristina atomicamente i file del progetto usando descrittori `O_NOFOLLOW`, creando prima un `pre_restore_backup` automatico. Richiede progetto inattivo e permesso di scrittura. |
| `codeindex.status` | `{project_id}` → `{status}` | Sincronizza incrementalmente l'indice AST/semantico del progetto e restituisce conteggi di file, simboli, archi del grafo chiamate, import e linguaggi. |
| `codeindex.rebuild` | `{project_id, force?:bool}` → `{status}` | Ricostruisce l'indice semantico e il grafo AST del progetto (`$KIRA_HOME/data/code_index/<project_id>/index.db`). |
| `codeindex.search` | `{project_id, query, path?, kind?, language?, limit?}` → `{ok, query, results:[], total_indexed_symbols, total_indexed_files}` | Ricerca ibrida (simboli AST + SQLite FTS5 BM25 + similarità coseno su vettori semantici a 256 dimensioni); `limit` 1–25 (8). |
| `codeindex.symbols` | `{project_id, query?, path?, kind?, limit?}` → `{ok, symbols:[]}` | Elenca o filtra simboli AST (`function`, `class`, `method`, `component`, `interface`, `struct`, ...); `limit` 1–60 (25). |
| `codeindex.graph` | `{project_id, symbol?, path?, limit?}` → `{ok, definitions:[], callers:[], callees:[], imports:[], importers:[]}` | Restituisce definizioni, chiamanti (`callers`), chiamati (`callees`), importazioni e file importatori per un simbolo o percorso. |
| `project.export` | `{project_id}` → `{text}` oppure `{path, format:"json", bytes}` | Fino a 700 KB il JSON è in linea; oltre, è scritto in `exports/` nella cartella dati e la risposta ne indica il percorso. Nessun troncamento della trascrizione. L'interfaccia non lo offre: si usa con `kira-desktop rpc project.export '{"project_id": "…"}'`. |

### Sessioni e chat

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `session.create` | `{project_id, backend, model, settings?, handoff?, title?, soul_id?}` → `{session}` | `title` fino a 120 caratteri; `soul_id` lega l'Anima prima del primo messaggio. Le impostazioni che il provider non usa non vengono salvate (alcune sono rifiutate con `UNSUPPORTED_SETTING`, per esempio `num_ctx` con DeepSeek o Claude Code); i valori non validi vengono rifiutati. |
| `session.list` | `{project_id, offset?, limit?, archived?}` → `{sessions, has_more, next_offset}` | Solo chat ordinarie, più recenti prima; `limit` ≤ 200, pagina ≤ 700 KB; `archived` predefinito `false`. |
| `session.snapshot` | `{project_id, session_id}` → `{session, runs, artifacts, history_truncated}` | Ultime 60 esecuzioni in ordine cronologico, al massimo 200 artefatti, 700 KB. |
| `session.rename` | `{project_id, session_id, title}` → `{session}` | Solo chat ordinarie possedute; non tocca il thread del provider. |
| `session.archive` | `{project_id, session_id, archived}` → `{session}` | Richiede un progetto senza lavoro attivo e, per archiviare, nessuna richiesta della chat in coda; una chat archiviata non avvia lavoro ma resta leggibile ed esportabile. |
| `session.export` | `{project_id, session_id}` → `{text}` oppure `{path, ...}` | Markdown completo: trascrizione, indicazioni accettate, stream parziali, attività, obiettivo. Le chat dei Team e quelle di altri progetti sono rifiutate. |
| `session.fork` | `{project_id, session_id, request_id, through_run_id?, title?}` → `{session, mode:"native"\|"copied_context", ...}` | `through_run_id` deve essere un turno completato; Codex richiede un confine di turno nativo registrato, altrimenti si dirama solo dalla fine. Il contesto copiato è limitato a 8.000.000 byte UTF-8, l'estratto fornito al modello a 100.000 caratteri. Non annulla modifiche ai file. |
| `session.configure` | `{project_id, session_id, model, reasoning_effort?, num_ctx?, think?}` oppure `{project_id, session_id, model, voice}` → `{session}` | `voice` (solo Kira Cloud, `model` invariato) salva le scelte della chat per un modello vocale, `{model, voice?, voice_b?, language?, speed?, instructions?, dialogue?}`, senza i controlli sulla coda descritti sotto. Altrimenti: stesso provider; richiede un progetto senza lavoro attivo e senza richieste in coda, anche se la coda è in pausa. `reasoning_effort` omesso = invariato, `""` = predefinito (DeepSeek Web non lo usa e non lo salva); `num_ctx` (solo Ollama e Kira Local) ∈ 0, 32.768, 131.072, 262.144, dove 0 rimuove l'override (con Kira Local llama-server riparte con il nuovo contesto); `think` (solo Ollama) accetta `true`, `false`, `low`, `medium`, `high` o `null`. |
| `session.providers` | `{project_id, session_id}` → `{session, current_generation, providers:[{backend, model, reasoning_effort, account_id, used, current}], transitions:[...], transitions_truncated}` | Sola lettura; fino a 100 generazioni recenti. |
| `session.switch` | `{project_id, session_id, request_id, backend, model, reasoning_effort, account_id?}` → `{session, current_generation, replayed, switch:{request_id, generation, backend, model, account_id, changed, transitioned}}` | `reasoning_effort` è obbligatorio anche se vuoto (DeepSeek Web non lo salva); `account_id` solo per OpenAI diretto. Le impostazioni che il nuovo provider non usa non vengono riportate. Richiede chat inattiva senza code, Team o prenotazioni. Una ripetizione restituisce la ricevuta originale più la sessione **corrente**. |
| `session.compact` | `{project_id, session_id, request_id}` → `{operation}` | Compattazione nativa (Codex) di una chat inattiva; il completamento richiede l'esito terminale del provider. |
| `session.context` | `{project_id, session_id}` → `{backend, model, account_id, provider_generation, mode, policy, metrics, memory:{pins, summary, sources}, status, operation, revision, has_state, error}` | Stato pubblico del contesto della chat. Con OpenAI diretto e DeepSeek Account, dove il contesto durevole è gestito da Kira, include capacità, stime, memoria generata e ultima ricevuta; con gli altri provider `mode` è `provider_managed`. Le note importanti sono in `memory.pins`. |
| `session.context.pin` / `.unpin` | `{project_id, session_id, request_id, content}` / `{..., note_id}` | Note importanti dell'utente, fornite letteralmente a ogni turno. Richiedono una chat non archiviata (`ARCHIVED`), nessun lavoro attivo nel progetto o in uno sovrapposto e nessuna richiesta in coda (`BUSY`). |
| `session.context.compact` | `{project_id, session_id, request_id}` → `{context, operation}` | Manutenzione esplicita del contesto con OpenAI diretto e DeepSeek Account (`UNSUPPORTED` con gli altri provider), solo a chat inattiva e senza richieste in coda; prenota la radice del progetto. |
| `session.history.search` | `{project_id, session_id, query, limit?, before_id?}` → `{results, ...}` | Ricerca letterale Unicode nell'archivio originale della chat; pagine limitate. |
| `session.history.read` | `{project_id, session_id, source_id, offset?, limit?}` → `{content, next_offset, ...}` | Lettura paginata di un record originale, fino a 32.000 caratteri per pagina. |
| `session.web.get` | `{project_id, session_id}` → `{settings, browser}` | Preferenze web e stato/anteprima del browser della chat. |
| `session.web.update` | `{project_id, session_id, web_search?, browser_enabled?, browser_persistent?, browser_action_approval?, expected_generation?}` → `{settings, browser}` | `web_search` ∈ `live\|cached\|disabled` (solo OpenAI diretto); il solo `browser_action_approval` (`ask\|always`) è ammesso anche durante un turno e, con `expected_generation`, non può concedere consenso a una generazione ritirata; le altre preferenze richiedono chat inattiva. |
| `session.browser.open` / `.close` | `{project_id, session_id}` | Apre o chiude l'attore browser della chat; la chiusura attende la pulizia verificata del processo. |
| `session.browser.watch` / `.unwatch` | `{project_id, session_id}` → `{input_stream_id, ...}` | Iscrive il client ai frame `browser_event`; lo stream di input è legato a client e attore e muore con la connessione. |
| `session.browser.command` | `{project_id, session_id, stream_id, sequence, request_id, action, arguments}` | Input manuale (mouse, tasti, testo, copia) durante **Prendi il controllo**. `sequence` è monotona; le ultime 128 ricevute più una soglia alta rifiutano input duplicati, vecchi o incerti. Il comando deve riferirsi al `surface_id` mostrato. |

Le soglie facoltative in `session.create.settings` sono `token_budget` (intero da 0 a 100.000.000) e `cost_budget_usd` (numero finito da 0 a 100.000). Zero disattiva la singola soglia. Per aggiornarle, `session.configure` accetta anche `{project_id, session_id, token_budget?, cost_budget_usd?}` con almeno una soglia, separatamente dalla configurazione del modello. Restituisce `{session}` e conserva le chiavi omesse. La pausa automatica si applica ai prossimi avvii. Ogni avvio Cron è identificato dalla pianificazione e dal minuto UTC e viene registrato insieme al contatore nella stessa transazione.

### Esecuzioni

Per Kira Cloud, `run.start` verifica il modello prima di creare il turno.
Se il catalogo aggiornato non contiene l’ID selezionato, restituisce
`MODEL_UNAVAILABLE`. Se il servizio non riesce a leggere il catalogo e
mancano dati precedenti per quel modello, restituisce `PROVIDER_UNAVAILABLE`.
In entrambi i casi la richiesta non avvia un turno. Ripetere una richiesta
già accettata con lo stesso identificativo e gli stessi dati restituisce
l’esecuzione originale anche se il modello è stato rimosso.

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `run.start` | `{session_id, prompt, request_id, mode?, attachments?:[id], image_edit?, surface?}` → `{run}` | `mode` ∈ `execute\|plan\|review\|recap` (predefinito `execute`) e fa parte dell'identità durevole. `surface` ∈ `window\|terminal` (predefinito `window`) dice dove si legge il turno: Kira Terminal manda `terminal`, e in quel turno il modello non riceve il Canvas, riceve una riga che gli dice che è in un terminale e `kira.environment` riporta `interface: "terminal"`. Il prompt può essere vuoto solo con allegati. Rifiutato per chat archiviate, sessioni di Team, progetto già attivo o handoff di Team in preparazione. `image_edit` (vedi «Modifica delle immagini») vale solo in una chat di Kira Cloud. |
| `run.cancel` | `{run_id}` → `{run}` | Richiede l'annullamento; mette in pausa l'obiettivo autonomo della chat e sopprime le risposte automatiche sui risultati del Team in sospeso. Per i membri di un Team usa `team.cancel`. |
| `run.subscribe` | `{run_id, after_seq?}` → `{events:[], last_seq, has_more}` | Replay limitato (250 eventi) **e** registrazione della consegna dal vivo, atomica rispetto all'emissione. Se `has_more` è vero occorre un altro `subscribe`. |
| `run.events` | `{run_id, after_seq?, limit?}` → `{events:[], last_seq, has_more}` | Solo replay; `limit` 1–500 (250). |
| `run.approve` | `{run_id, approval_id, decision}` → `{accepted}` | `decision` ∈ `accept\|accept_always\|decline\|cancel`. `accept_always` vale solo per un'azione browser in sospeso registrata dal servizio con `allow_always:true` e salva `browser_action_approval:always` per quella chat. `accepted:false` significa che non c'era nulla in attesa. |
| `run.steer` | `{run_id, request_id, prompt}` → `{run_id, session_id, project_id, status, request_id, accepted, ...}` | Indicazioni per l'esecuzione ordinaria attiva di quella chat; fino a 32.000 byte; non cambia modello, sforzo, permessi o allegati. La ricevuta ha `accepted:false` finché il provider non conferma; una ripetizione con la stessa identità restituisce lo stato registrato della consegna. |

### Coda

| Metodo | Parametri → risultato |
| --- | --- |
| `queue.list` | `{project_id}` → `{items, paused, limit}` |
| `queue.add` | `{session_id, request_id, prompt, mode?, attachments?, surface?}` → `{item, items, paused, limit}` (`surface` come in `run.start`; il servizio lo ricorda finché resta acceso: dopo un riavvio la richiesta parte come quelle della finestra) |
| `queue.edit` | `{project_id, item_id, prompt}` → `{item, items, paused, limit}` (solo elementi `pending`) |
| `queue.reorder` | `{project_id, item_ids}` → elenco aggiornato (ordine esatto degli elementi in attesa) |
| `queue.remove` | `{project_id, item_id}` → elenco aggiornato (solo elementi in attesa o finiti) |
| `queue.pause` / `queue.resume` | `{project_id}` → elenco aggiornato con `paused` |

Un elemento ha `id` (anche come `item_id`), `project_id, session_id,
request_id, prompt, mode, position, status, run_id, error, created_at,
updated_at, attachments`; gli stati sono `pending, starting, running,
completed, failed, cancelled, interrupted`. L'elenco mostra gli elementi attivi
e gli ultimi 10 conclusi, con prompt ed errore abbreviati. Al massimo 64
elementi non finiti per progetto, ciascuno fino a 8.000 byte UTF-8 (escape JSON
compreso). Un'identità rimossa resta come lapide e non può risorgere. La coda
prosegue dopo un completamento confermato e si ferma da sola dopo un errore, un
annullamento o un riavvio del servizio. Un avvio rifiutato solo per lo stato
corrente (`BUSY`, `ARCHIVED`, `SHUTTING_DOWN`) lascia la richiesta in attesa
nella coda in pausa, con il motivo in `error`. Modificare o rimuovere un
elemento non annulla mai un'operazione già inviata al provider.

### Domande

| Metodo | Parametri → risultato |
| --- | --- |
| `input.list` | `{project_id, offset?, limit?}` → `{requests, has_more, next_offset}` |
| `input.answer` | `{run_id, request_id, answers:{question_id:{answers:[text]}}}` → `{accepted:true, request}` |

Una richiesta contiene `run_id, request_id, questions, blocking, status,
received, delivered` e, se presenti, `answers, reason, delivery_transport`. Le
pagine contengono moduli completi entro 700 KB: tutte le richieste in sospeso e
le ultime 100 concluse, incluse quelle dei membri di un Team. Serve esattamente
una risposta non vuota per domanda; se la domanda non ammette "altro", la
risposta deve essere una delle scelte. Le risposte non cambiano permessi, non
approvano comandi e non avviano esecuzioni. Le domande segrete (`isSecret`)
sono rifiutate: l'accesso passa dal flusso di login del provider.

### Obiettivi

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `goal.get` | `{project_id, session_id}` → `{goal, autonomous?}` | Lettura pura; `autonomous` contiene stato, numero di cicli, riepilogo, prossimo passo, errore, riferimenti e metadati dell'esecuzione corrente. |
| `goal.update` | `{project_id, session_id, objective?, status?}` → `{goal}` | Obiettivo manuale della chat; `status` ∈ `active\|paused\|completed`. L'obiettivo attivo entra nel contesto dei turni successivi; non avvia nulla. |
| `goal.start` | `{project_id, session_id, request_id, objective, max_cycles?}` → `{goal}` | Arma l'obiettivo autonomo; `max_cycles` 0 (predefinito) = nessun tetto. Conserva provider, account, modello, sforzo e permesso. |
| `goal.pause` / `goal.resume` | `{project_id, session_id, request_id}` → `{goal}` | La pausa lascia finire il ciclo in corso; la ripresa è un nuovo controllo di ammissione. Un riavvio del servizio non riprende da solo un ciclo incerto. |

Quando una soglia della chat è raggiunta, lo stato pubblico è `paused` con `pause_reason` e `waiting_reason` pari a `budget_exceeded`. Prima di ogni nuovo ciclo il servizio ricontrolla le soglie.

### Team

```
team.start {project_id, request_id, origin_session_id?, goal,
            mode:"manual"|"automatic", backend:"codex"|"openai_chatgpt"|"openai_api"|"ollama"|"deepseek_account"|"google_cloud"|"openrouter",
            model, settings:{reasoning_effort?, service_tier?, ...},
            members?:[{id, name, role, instructions, access:"read"|"write"}],
            max_agents?:4, concurrency?:2, round_limit?:3}  →  {team}
```

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `team.list` | `{project_id}` → `{teams:[riepiloghi]}` | Più recenti prima, elenco limitato. |
| `team.snapshot` | `{team_id}` → `{team}` | Vedi la shape sotto; ≤ 650 KB con `omitted`. |
| `team.events` | `{team_id, after_seq?, limit?}` → `{events, last_seq, has_more}` | `limit` ≤ 250, pagine limitate anche in byte. |
| `team.subscribe` | `{team_id, after_seq?}` → come `team.events` | Replay più registrazione senza buchi; le notifiche usano `team_event`. |
| `team.send_message` | `{team_id, request_id, recipient_id:"all"\|member_id, content}` → `{message}` | Il mittente `user` è derivato dal servizio. Un messaggio a un Team concluso viene solo registrato. |
| `team.cancel` | `{team_id}` → `{team}` | Ferma la pianificazione e annulla/scarica ogni figlio. |
| `team.resume` | `{team_id, request_id, instruction?, round_limit?, origin_session_id?}` → `{team}` | Nuova continuazione legata da `parent_team_id`; `round_limit` 0–10.000 (0 = nessun tetto; omesso = eredita). Non ripete le assegnazioni vecchie. |
| `team.approve` | `{team_id, run_id, approval_id, decision:"accept"\|"decline"\|"cancel"}` → `{accepted}` | Verifica che il run appartenga al Team; la policy di permesso del provider resta invariata. |

Regole di composizione: in modalità manuale il roster è esattamente quello
fornito, con `coordinator` come primo membro; in automatica `max_agents` è il
tetto totale e il coordinatore genera il roster al primo piano. Gli ID dei
membri rispettano `[a-z][a-z0-9_-]{0,47}`; `all`, `user`, `human` e `system`
sono riservati. `access:"read"` corrisponde a `read_only`; `access:"write"`
eredita il permesso del progetto ed è rifiutato in un progetto in sola lettura.
La pianificazione del coordinatore è sempre in sola lettura. Un turno di
provider completato non certifica che il compito sia riuscito: il membro
successivo verifica gli effetti reali.

Snapshot di un Team:

```
{id, project_id, goal, mode, state, phase, round_index, round_limit, concurrency,
 max_agents, backend, model, settings, parent_team_id, created_at, updated_at, last_seq,
 summary, error, pause_reason, scheduling,
 completion_evidence:{worker_assignments_completed, basis, coordinator_only_conclusion},
 members:[{id, name, role, instructions, access, state, run_id?, last_output?}],
 steps:[{id, member_id, title, instructions, access, depends_on, state, run_id?, round_index, error?}],
 messages:[{id, seq, sender_id, sender_name, recipient_id, content, created_at}],
 approvals:[{run_id, approval_id, member_id, request}], omitted:{...}}
```

Stati di un Team: `planning, running, cancelling, completed, failed,
cancelled, interrupted, paused`. Dopo uno stato terminale o una pausa solo una
continuazione esplicita avvia altro lavoro. Le pagine di approvazione mostrano
al massimo 64 identità alla volta; la GUI può rifiutare o annullare da
un'anteprima troncata, ma non approvare.

Output del coordinatore (un solo oggetto JSON vincolato dallo schema):

```
{decision:"continue"|"completed"|"needs_input", summary:string,
 members:[{id, name, role, instructions, access}],
 tasks:[{id, title, member_id, instructions, access, depends_on:[task_id]}]}
```

Solo il primo piano automatico restituisce `members` (con `coordinator` per
primo); gli altri piani restituiscono `members:[]`. Gli ID dei compiti sono
unici nel round e le dipendenze formano un grafo aciclico nello stesso round.
Con `completed` o `needs_input`, `tasks` è vuoto; un `continue` vuoto non è
un'esecuzione riuscita e registra `team.plan.feedback`, con al massimo un turno
correttivo nel budget di round. Un Team con più membri si completa solo con
ricevute pulite dei lavoratori (del Team corrente o di una catena di
continuazioni dello stesso progetto lunga al più 32 anelli); l'esaurimento del
budget o la mancanza di progresso lo mette in pausa con `no_progress`.

### Assistente (delegazione dalla chat)

| Metodo | Parametri → risultato |
| --- | --- |
| `assistant.snapshot` | `{project_id, session_id}` → `{environment, delegations:[...], followups:[...], omitted_count}` |
| `assistant.cancel` | `{project_id, session_id, delegation_id}` → `{delegation}` |
| `assistant.message` | `{project_id, session_id, delegation_id, request_id, recipient_id, content}` → `{message}` |
| `assistant.resume` | `{project_id, session_id, delegation_id, request_id, round_limit?}` → `{delegation}` |

Ogni identità è verificata contro la chat ordinaria corrente. Lo snapshot
espone capacità e ambito (`environment.capabilities`; `environment.conversation`
spiega l'eventuale corsia in sola lettura accanto a un Team), un elenco limitato
di delegazioni recenti con il loro `round_limit` effettivo e le ricevute di
risposta automatica (`followups`, stati `armed, pending, running, completed,
failed, interrupted, cancelled, suppressed`). Snapshot ≤ 650 KB; la GUI tiene
al massimo 128 intenti in sospeso senza espulsione.

### Ricerca

Tutti i metodi richiedono `project_id`.

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `research.list` | `{project_id, cursor?, limit?, view?, query?}` → `{project_id, records, settings, has_more, next_cursor}` | `view` ∈ `all`, `knowledge` (obiettivi, ipotesi, decisioni), `evidence` (esperimenti e osservazioni), `next` (voci aperte), `proposals` (non accettate); `limit` 20 (max 30). |
| `research.get` | `{project_id, record_id, revision?}` → `{project_id, record}` | |
| `research.history` | `{project_id, record_id, before_revision?, limit?}` → `{project_id, revisions, has_more, next_cursor}` | Revisioni più recenti prima. |
| `research.save` | `{project_id, request_id, record_id?, expected_revision?, reason?, reassess?, record}` → `{project_id, record, operation}` | `record` contiene solo i campi modificabili; la modifica di una scheda esistente richiede `reason`; `reassess` è riservato all'utente. |
| `research.configure` | `{project_id, request_id, expected_revision, enabled}` → `{project_id, settings, operation}` | `settings = {enabled, revision}`; predefinito disabilitato. |
| `research.sources` | `{project_id, run_id?, cursor?, limit?}` → `{project_id, items, has_more, next_cursor}` | Senza `run_id` elenca le esecuzioni; con `run_id` gli eventi e gli artefatti ammissibili. |
| `research.source.read` | `{project_id, source, offset?, limit?}` → `{content, offset, next_offset, has_more, source, provenance, availability, integrity}` | Fino a 16.000 caratteri richiesti per pagina. |
| `research.dependencies.capture` | `{project_id, paths}` → `{dependencies:[{path, sha256}]}` | Letture limitate; non scrive né modifica schede. |
| `research.recheck` | `{project_id, request_id, record_id, expected_revision}` → `{project_id, record, operation}` | L'esito è calcolato dal servizio. |
| `research.context` | `{project_id}` → `{project_id, enabled, content, records:[{id, revision}], truncated}` | Anteprima limitata delle schede accettate che l'assistente può leggere con i suoi strumenti; non viene aggiunta al contesto del modello. |

Una scheda ha `id, project_id, revision, kind` (`objective, hypothesis,
experiment, observation, decision, issue`), `title, body, scope, criteria,
procedure, limitations, status` (`open|closed`), `assessment` (`untested,
supported, contradicted, inconclusive, needs_recheck`), `accepted, sources,
dependencies, links`, più origine (`user` o `assistant` con il run di
provenienza) e tempi. Le fonti sono `{kind:"run", run_id}`, `{kind:"event",
run_id, seq}` o `{kind:"artifact", artifact_id}` dello stesso progetto; le
dipendenze `{path, sha256}`; i collegamenti `{record_id, revision, relation}`
con `relation` ∈ `supports|contradicts|supersedes|relates_to`. `supported` o
`contradicted` richiedono ambito, criteri e almeno una fonte. Le proposte del
modello nascono non accettate e `untested` e non possono accettarsi da sole.

### Conoscenza e strumenti del progetto

| Metodo | Parametri → risultato |
| --- | --- |
| `knowledge.snapshot` | `{project_id, session_id}` → identità, ancora compatta, capacità e riepilogo delle fonti |
| `knowledge.search` | `{project_id, session_id, query, scope?, limit?, cursor?}` → `{items:[{ref, title, kind, summary, revision, provenance}], has_more, next_cursor}`; `scope` ∈ `all\|app\|capabilities\|chat\|project\|tools\|soul` |
| `knowledge.read` | `{project_id, session_id, ref, offset?, limit?}` → `{ref, title, kind, revision, content, offset, next_offset, truncated, provenance}` |
| `project.tools.list` | `{project_id, session_id, query?, limit?, cursor?}` → catalogo paginato |
| `project.tools.get` | `{project_id, session_id, tool_id, revision?}` → revisione con sorgente, schemi, test e limiti |
| `project.tools.history` | `{project_id, session_id, tool_id, cursor?, limit?}` → revisioni |
| `project.tools.configure` | `{project_id, session_id, tool_id, expected_revision, request_id, enabled}` → attivazione o revoca di una revisione |
| `mcp.servers.list` | `{}` → `{servers:[...]}` (senza mai esporre i valori di `env` o `headers`, solo `env_keys` e `header_keys`) |
| `mcp.servers.save` | `{id?, name, transport:"stdio"\|"http", command?, args?, env?, cwd?, url?, headers?, enabled?, read_only?, timeout_seconds?}` → `{server, servers}` |
| `mcp.servers.import` | `{json}` → `{imported, servers}` (formato `{"mcpServers": {...}}` compatibile con Claude Desktop/Cursor) |
| `mcp.servers.toggle` | `{server_id, enabled?, read_only?}` → `{server, servers}` |
| `mcp.servers.delete` | `{server_id}` → `{deleted, servers}` |
| `mcp.servers.test` | `{server_id}` → `{ok, server, tools, error, servers}` (esegue `initialize` e `tools/list` sul server MCP) |


`knowledge.read` accetta solo riferimenti riconosciuti, mai percorsi o URL
arbitrari. Le letture non avviano inferenza né programmi. Uno strumento di
progetto è uno script Python UTF-8 già presente nel progetto, registrato con
l'hash SHA-256 atteso; la revisione è immutabile e include sorgente,
descrizione, schemi di input/output, test dichiarati e limiti. Riceve un oggetto
JSON su stdin (leggibile anche come `sys.stdin.buffer` o descrittore 0) e scrive
su stdout un unico valore JSON conforme a `output_schema`; stderr è limitato;
l'ambiente è la libreria standard con cwd nel progetto, e i file che crea usano
umask 022. Registrare richiede **Esegui** e `project_write` o superiore;
testare ed eseguire richiedono sempre **Esegui** e `trusted_host`/`full_access`.
Un file modificato non sostituisce la revisione registrata.

### Identità (Anima)

Tutte le mutazioni richiedono `request_id`; quelle su un profilo esistente
anche `expected_revision` (confronta-e-scambia).

| Metodo | Parametri |
| --- | --- |
| `soul.list` / `soul.get` | `{offset?, limit?}` / `{soul_id}` |
| `soul.create` | `{request_id, name, core, mode?}` |
| `soul.update` | `{request_id, soul_id, expected_revision, name?, core?, mode?}` |
| `soul.preview` | `{name, core, mode?, preferences?}` → capsula compilata e byte esatti |
| `soul.snapshot` | `{project_id, session_id}` → identità selezionata nella chat |
| `soul.bind` | `{request_id, project_id, session_id, soul_id}`; `null` toglie la selezione |
| `soul.preference` | `{request_id, soul_id, expected_revision, key, value}`; `null` cancella |
| `soul.proposals` | `{soul_id, project_id?, session_id?, offset?, limit?}` |
| `soul.decide` | `{request_id, soul_id, expected_revision, proposal_id, decision, scope?}` (`scope` ∈ `chat\|project\|profile` per le lezioni accettate) |
| `soul.memories` | `{soul_id, project_id?, session_id?, query?, offset?, limit?}` |
| `soul.forget` | `{request_id, soul_id, expected_revision, memory_id}` |
| `soul.feedback` | `{request_id, soul_id, expected_revision, memory_id, helpful}` |
| `soul.history` / `soul.rollback` | `{soul_id, offset?, limit?}` / `{request_id, soul_id, expected_revision, target_revision}` |
| `soul.archive` | `{request_id, soul_id, expected_revision}` |
| `soul.source` | `{soul_id, source_id, project_id, session_id, offset?, limit?}` |
| `soul.export` / `soul.import` | `{soul_id}` / `{request_id, profile}` (formato `kira-soul-v1`: nome, nucleo, modo di apprendimento e preferenze, senza lezioni, fonti né revisioni) |

I modi di apprendimento sono `manual`, `suggest` (predefinito) e `adaptive`.
Cambiare l'identità di una chat richiede progetto inattivo e obiettivo autonomo
in pausa, ritira la generazione del provider mantenendone le impostazioni e
chiude il browser della chat (`BUSY` mentre il browser è sotto controllo
manuale, `BROWSER_CLEANUP` finché la pulizia di un browser precedente non è
confermata). Il servizio congela revisione e hash della capsula all'ammissione
di ogni turno: le modifiche successive valgono dal turno seguente.

### Provider e account

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `backend.discover` | `{backend, account_id?, language?, force?, cursor?}` → `{available, models:[{id, name, capabilities, ...}], capabilities, account?, error?, catalog_stale?, next_cursor?, catalog_updated_at?}` | Per Kira Cloud, `catalog_updated_at` è il tempo Unix in secondi dell’ultimo aggiornamento riuscito del catalogo. Con un servizio senza data indica l’ultima lettura riuscita. Solo per Kira Cloud, `force:true` richiede un aggiornamento e `catalog_stale:true` indica che il servizio mostra gli ultimi dati disponibili dopo un errore. Per continuare una risposta con `next_cursor`, inviare lo stesso backend e il valore ricevuto in `cursor`, senza forzare un nuovo aggiornamento. I client riuniscono le pagine prima di mostrare i modelli. Un cambio di catalogo invalida il cursore. `backend` ∈ `ollama, codex, openai_chatgpt, deepseek_account, deepseek_web, claude_code, google_cloud, openrouter, kira_cloud, openai_compatible, kira_local, claude_api`; `account_id` solo per `openai_chatgpt`; per `claude_api` i modelli vengono da `client.models.list()` dell'API di Anthropic (`context_window` = `max_input_tokens`, `max_output_tokens` = `max_tokens`, livelli di effort dalle `capabilities`, predefinito `medium`), `account` è `{credential, keys_url, library}` e un errore ha `error_code` `CLAUDE_API_*` (per esempio `CLAUDE_API_NO_CREDENTIAL`, `CLAUDE_API_LIBRARY_MISSING`, `CLAUDE_API_KEY_INVALID`, `CLAUDE_API_CREDIT_EXHAUSTED`); per `kira_local` i modelli sono quelli che Ollama ha sul disco (letti dai manifest, senza contattare Ollama), con `context_window` dal Modelfile (`context_window_source: ollama_modelfile`, oppure `kira_local_default` = 16.384) o da llama-server se è in esecuzione (`endpoint_server`), e `available:false` finché `kira_local_enabled` è spento; `language` (`it`/`en`) solo per `kira_cloud`, inviata al servizio come `X-Kira-Lang`. I modelli vocali di Kira Cloud hanno `capabilities.audio_generation` e un blocco `audio` con i controlli dichiarati dal catalogo. Ogni modello di Kira Cloud può avere `usage_estimate` (`level` ∈ `leggero, medio, alto, molto_alto`, `dots` 1–4, `month_new_chat`, `month_ongoing_chat`, `month_images`, `month_audio_hours`, `eco_daily_new_chat`, `eco_daily_ongoing_chat`; versione 1, numeri già arrotondati dal servizio), che l'interfaccia mostra solo agli account a quota. Nessun cambio automatico di modello. |
| `backend.login` | `{backend, account_id?}` → informazioni di accesso | Avvia l'accesso esplicito: Codex (facoltativo), OpenAI diretto (OAuth PKCE con listener locale), DeepSeek Account, Google Cloud (`gcloud auth application-default login`). DeepSeek Web e OpenRouter non hanno un flusso OAuth browser (`INVALID_ARGUMENT`): la credenziale si salva con `backend.account`. |
| `backend.account` | `{backend, action, account_id?, ...}` → stato | OpenAI diretto: `status, login, select, logout, cancel`; OpenAI API (`openai_api`) → `status`, `configure` (`api_key`), `check`, `logout` → `{account:{source, configured, connected, checked, model_count?}}`; DeepSeek Account: `status, login, cancel, logout, configure_proxy` (`url`, `api_key`, `enabled` per DeeperSeeker); DeepSeek Web: `status, login` (con `token`), `logout`, dove `login` e `logout` rispondono `BUSY` mentre c'è lavoro DeepSeek Web attivo o in coda; Google Cloud: `status, login, cancel, logout, configure_auth` (modalità ADC/Vertex, chiave Gemini API, Service Account JSON, `project_id`, `location`, `custom_models`); Kira Cloud: `status, refresh, login, start_browser_login, poll_browser_login` (con `code`), `connect_token` (con `token`), `console_link, logout`, `voice_estimate` (`model`, `text`, `voice`: la stima del servizio per un modello vocale, senza blocchi né addebiti), `eco_overflow` (l'utente sceglie di continuare con Kira Eco sulla quota del mese: da lì le richieste a `kira-eco` portano `X-Kira-Eco-Overflow: 1` fino a `quota.eco.resets_at`; `INVALID_ARGUMENT` senza un orario di ripartenza futuro). Lo stato di Kira Cloud include `payment_required`. Se è vero, l'account resta collegato, `plan_active` è falso, il saldo disponibile è zero e `eco_overflow_until` è vuoto. Il campo `quota` vale `null` per gli account a credito o senza piano attivo (altrimenti `{month:{used_pct, renews_at, exhausted, warn}, eco:{model, used_pct, resets_at, exhausted, daily_new_chat, daily_ongoing_chat}, protection:{enabled, daily_max_pct, today_pct, triggered}, warn_at_pct}`, solo percentuali). Il campo `eco_overflow_until` indica la scadenza del consenso per Kira Eco. Le richieste a registro e gateway portano `X-Kira-Features: image-output, audio-output, quota`; Endpoint compatibile OpenAI (`openai_compatible`): `status, configure, logout`, dove `configure` accetta `url` (`http` solo verso loopback e reti private, altrimenti `https`; niente credenziali, query o frammenti), `api_key` (vuota = mantiene quella salvata) e `context_window` (0 oppure 512–16.777.216 token, usata se il server non dichiara la finestra) e `logout` cancella solo la chiave; lo stato è `{connected, base_url, default_base_url, api_key_configured, context_window}` e non contiene mai la chiave né una sua parte; `login` e `account_id` sono rifiutati (`INVALID_ARGUMENT`). Claude API (`claude_api`): `status, configure, logout`, dove `configure` accetta `api_key` (caratteri ASCII stampabili, al più 512) e `logout` cancella la chiave salvata in Kira; lo stato è `{connected, credential, api_key_configured, library, keys_url}`, con `credential` ∈ `saved_key, environment_key, environment_token, profile, none, invalid_profile` (quale credenziale usano le richieste: la chiave di Kira, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` o l'accesso di `ant auth login`), e non contiene mai la chiave né una sua parte; `login` e `account_id` sono rifiutati (`INVALID_ARGUMENT`). Kira Local (`kira_local`): `status`, `stop` (annulla la prova di Kira Tune in corso e spegne llama-server; `LOCAL_ENGINE_BUSY` se sta rispondendo), `reinstall` (spegne llama-server e cancella il motore: il messaggio successivo lo riscarica; `LOCAL_TUNE_RUNNING` durante la prova), `tune` con `model?` e `num_ctx?` (di serie l'ultimo modello avviato e il suo contesto richiesto: avvia in sottofondo la prova di Kira Tune e risponde subito con lo stato; `LOCAL_TUNE_NO_MODEL` se nessun modello è mai stato avviato, `LOCAL_ENGINE_BUSY` se una chat sta ricevendo una risposta, `LOCAL_TUNE_RUNNING` se una prova è già in corso), `tune_cancel` (annulla la prova; lo stato resta `cancelled`); lo stato è `{enabled, idle_minutes, supported, download:{build, variant, accelerator, bytes}, engine:{build, variant, verified}|null, running:{model, context_window, in_use}|null, engine_dir, models_dir, plan:{model, refused, tuned, plan}|null, tune:{state, model, requested_context, context?, step, total, current, results:[{label, n_cpu_moe, ubatch, ok, generation_tps, prompt_tps, error}], before:{generation_tps, prompt_tps}|null, after:{label, generation_tps, prompt_tps, n_cpu_moe, ubatch}|null, stopped_early?, error, error_code, plan?}|null, last_model:{model, requested_context}|null}`, dove `plan.plan` è il piano di carico (`can_start, requested_context, context, ubatch, gpu_layers, n_cpu_moe, threads, projector_in_ram, cache_ram, checkpoints, vram:{parts, needed, budget}, ram:{parts, needed, resident, cold, private, reserve, available}, commit:{parts, needed, reserve, available, available_max, growth}|null, warnings, blockers, alternatives`, ogni nota `{code, ...valori}` in byte o token; `ubatch` è 512 o 1024, `vram.needed` comprende il sovraccarico del driver (`vram.parts.driver`), `vram.budget` è la VRAM libera all'avvio meno 1 GiB lasciato al desktop; `cache_ram` è il limite della cache dei prompt passato con `--cache-ram` (0: spenta) e `checkpoints` il numero di punti di ripristino passato con `--ctx-checkpoints`, contati in `ram.parts.prompt_cache` e `ram.parts.checkpoints`; `commit` è `null` quando il limite di commit è sconosciuto o non applicato, altrimenti `growth` ∈ `system, limited, none, unknown`) e `tune.state` ∈ `running, done, cancelled, failed`; durante la prova i turni di Kira Local falliscono con `LOCAL_TUNE_RUNNING`. Lo stato non contiene mai la chiave di llama-server; `login` e `account_id` sono rifiutati. OpenRouter con chiave propria (`openrouter`): `status, configure_auth, logout` (`api_key`, `custom_models`, più telemetria `/api/v1/key`). Le credenziali restano nel profilo privato, mai in SQLite, negli eventi o nelle esportazioni. Un archivio di credenziali non sicuro o non valido non impedisce l'avvio del servizio e rende non disponibile solo quel provider; per DeepSeek Web `status` risponde `UNSAFE_PATH` o `CREDENTIAL_STORE` finché il token non viene salvato di nuovo. |
| `backend.usage` | `{backend, account_id?}` → limiti riportati e misurazioni locali | `backend` ∈ `codex, openai_chatgpt, openai_api, ollama, claude_code, google_cloud, deepseek_account, openrouter, kira_cloud`; sola lettura, nessuna inferenza né modifica di fatturazione; al massimo 10.000 eventi di utilizzo recenti esaminati. Se il piano Kira Cloud è sospeso, la risposta conserva il riepilogo locale e restituisce `reason="payment_required"`, `available=false` e `limits=[]`. |
| `settings.get` / `settings.update` | `{}` / `{ollama_url?, codex_binary?, tool_timeout?, max_output_bytes?, max_tool_rounds?, ollama_keep_alive_minutes?, ollama_compact_percent?, <provider>_enabled?, kira_local_idle_minutes?, local_silence_minutes?, local_max_output_tokens?}` → `{settings}` | Rifiutato con `BUSY` finché c'è lavoro attivo o prenotazioni. Fa eccezione una richiesta che accende o spegne solo provider: si spegne un provider solo quando il suo lavoro è finito (altrimenti `BUSY`). `kira_local_enabled:false` ferma subito llama-server; spegnere un provider chiude anche il suo processo di controllo. `settings` contiene `provider_setup` (`new`, `chosen`, `upgrade`), scritto solo dal servizio. Nessun cambio automatico di endpoint o modello. |
| `system.resources` | `{}` → `{memory, gpus:[], platform}` | Valori sconosciuti `null`. |

Stati del login diretto: `idle, awaiting_browser, exchanging, completed,
failed, cancelled`; uno stato in sospeso blocca nuove ammissioni dirette. Ogni
registrazione ha un ID locale stabile legato alle nuove chat in
`settings.openai_account_id`; le chat esistenti continuano a usare il proprio
account.

### Allegati

`attachment.import {path, max_bytes?}` → `{attachment:{id, name, mime, width,
height, bytes, sha256, preview_url, original_width?, original_height?}}`. Il
servizio normalizza l'immagine in un PNG privato sotto
`image-attachments/<id>.png` (orientamento applicato, colori convertiti in
sRGB, metadati rimossi), senza modificare la sorgente e senza contattare alcun
provider. `max_bytes` (da 512 KiB a 8 MiB, predefinito 8 MiB) è il peso massimo
del PNG: l'app lo abbassa per lasciare spazio alle altre immagini del
messaggio. Un PNG che non ci sta viene ridotto alla misura più grande che ci
sta (lato lungo 4096, 3072, 2560, 2048, 1536, 1024, 768 o 512 px), e solo
allora il risultato porta `original_width` e `original_height`, la misura della
sorgente con l'orientamento applicato; le immagini salvate prima non li hanno.
Un JPEG oltre 32 milioni di pixel, fino a 250 milioni, viene decodificato già
ridotto di 2, 4 o 8 volte. I rifiuti sono `INVALID_ATTACHMENT` con un messaggio
stabile per caso (formato, HEIC/HEIF, animazione, file vuoto o oltre 32 MiB,
pixel, immagine danneggiata, riduzione impossibile, file cambiato durante la
lettura), che l'app spiega nella lingua dell'interfaccia. Gli ID ordinati vanno poi in `run.start.attachments`
o `queue.add.attachments`; solo l'invio esplicito trasmette i byte al provider.
Formati: PNG, JPEG, WebP e GIF statica; i file animati sono rifiutati.

### Modifica delle immagini

L'editor delle immagini lavora sulle immagini di una chat di Kira Cloud:
quelle create da una risposta, le foto allegate a un messaggio della chat e,
prima dell'invio, una foto del campo di testo già salvata tra le copie private
e non ancora legata a nessuna chat. Un'immagine preparata dall'editor
(`edit.kind` ∈ `mask|highlight|canvas|reduced`) non è mai un originale.
Nessuno di questi metodi contatta un provider.

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `image_edit.prepare` | `{session_id, source, tool, strokes?\|ratio?}` → `{image_edit, attachments:[scheda]}` | `source` è un originale di quella chat (vedi sopra). Una sorgente più grande di 2048 px sul lato lungo riceve una copia ridotta (`image_edit.reduced`), che va al modello al suo posto, con la selezione disegnata alla stessa misura; una molto dettagliata si riduce ancora (1536, 1024, 768 px) finché le immagini della modifica stanno entro 8 MiB l'una e 12 MiB insieme. `describe` e `style` preparano solo la copia ridotta, e solo per una sorgente grande. `attachments` elenca le immagini preparate nell'ordine in cui le riceve il modello. `select` ed `erase` vogliono `strokes` (`[{mode:paint\|erase, size, points:[[x,y]]}]` nei pixel della sorgente, al massimo 400 tratti e 20.000 punti): il servizio disegna la maschera e la copia evidenziata (magenta al 40% e contorno di 4 px). `format` vuole `ratio` tra i formati di Kira Cloud: il servizio posa la sorgente su una tela di quel formato. Le immagini preparate stanno tra le copie private (`image-attachments/`) e appartengono a quella modifica. |
| `image_edit.versions` | `{session_id, image_id}` → `{root, versions:[{id, parent, name, width, height, bytes, sha256, path, run_id, created_at, tool, outcome, note, ratio, model, origin, cost:{eur, usd}}]}` | L'originale (`root`) e le sue modifiche in quella chat, in ordine di creazione; `origin` ∈ `generated\|photo\|draft` dice da dove viene (una foto del campo di testo non inviata ha una sola versione); `model` è vuoto per le foto; `cost` è l'addebito comunicato dal servizio per il turno. |

In `run.start`, `image_edit` è `{tool, source, mask?, highlight?, canvas?,
ratio?, reduced?, note?}`, con `tool` ∈ `describe|style|select|erase|format`.
Gli allegati iniziano con le immagini della modifica, nell'ordine: la sorgente
(`describe`, `style`), la sorgente e la copia evidenziata (`select`, `erase`),
la tela (`format`); con `reduced` la copia ridotta prende il posto della
sorgente, ed è obbligatoria per una sorgente più grande di 2048 px; seguono le eventuali immagini di riferimento, mai immagini
preparate per un'altra modifica. Il formato di `format` arriva al modello come
scelta esplicita, mai letto dal testo; `note` è la breve descrizione mostrata
tra le versioni. Quando arriva la risposta, per `select`, `erase` e `format` il
servizio rimette i pixel della sorgente fuori dalla zona o nel riquadro della
tela, alla piena risoluzione della sorgente (le zone trasparenti non contano
nel confronto); se il modello ha cambiato l'inquadratura tiene la sua immagine. La scheda
dell'immagine nel messaggio porta `edit:{kind:"result", tool, source,
outcome?}` con `outcome` ∈ `recomposed|model_image`.

### Workspace e azioni native

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `workspace.get` | `{project_id}` → `{project_id, tools, next_step, resume:{last_run, active_count, interrupted_count}, watches, captures}` | `tools` ⊆ `folder, terminal, editor`; una watch ha `path, sha256, current_sha256, state` (`unchanged, changed, missing, unavailable`), `checked_at`. |
| `workspace.update` | `{project_id, tools?, next_step?}` → workspace | Scelte per progetto; `next_step` è mantenuto dall'utente. |
| `workspace.watch` / `.unwatch` | `{project_id, path}` → workspace | Solo file regolari contenuti nel progetto, senza symlink o FIFO; `watch` crea o sostituisce l'hash di riferimento. |
| `desktop.actions` | `{project_id?, query?}` → `{actions:[{id, label, description, available, reason, requires_project}], omnibox:{items, category, query}}` | ID fissi: `project.folder, project.terminal, project.editor, browser.open, browser.search, screenshot.capture, system.settings, system.monitor, system.updates, system.backup`. |
| `omnibox.search` | `{query?, category?, project_id?, limit?}` → `{items, category, query}` | Ricerca cross-progetto locale in sola lettura (`category` ∈ `all, chats, souls, knowledge, actions`); testo sanificato da segreti. |
| `desktop.launch` | `{action_id, project_id?, request_id, query?}` → `{request_id, action_id, status, message, artifact?}` | `status` ∈ `requested, unavailable, failed, completed, unknown`. `requested` non prova che una finestra sia apparsa; `completed` solo per una cattura PNG verificata con hash. |
| `workspace.launch` | `{project_id, request_id}` → `{request_id, results:[...]}` | Apre gli strumenti salvati con le stesse regole di idempotenza. |
| `system.diagnostics` | `{}` → rapporto ristretto | Versione, piattaforma e tipo di sessione, esecuzioni attive, disponibilità delle azioni native; mai contenuti di progetto, credenziali, ID account o dump dell'ambiente. |
| `diagnostics.export` | `{}` → `{path}` | Salva lo stesso rapporto in `diagnostics/`. |

Le applicazioni native ricevono un ambiente ripulito e argv fissi; partono in
uno scope separato dal servizio e restano aperte quando Kira si chiude.

### Manutenzione

| Metodo | Parametri → risultato | Regole |
| --- | --- | --- |
| `database.backup` | `{kind?}` → `{path}` | Copia coerente tramite l'API di backup di SQLite. Senza `kind` (o con `manual`) è una copia fatta a mano, `kira-backup-<id>.sqlite3`, che Kira non cancella mai; con `kind: "update"` è la copia fatta prima di un aggiornamento, `kira-backup-update-<id>.sqlite3`, e ne restano solo le ultime tre. Una seconda copia `update` chiesta allo stesso servizio prende il posto della prima, che viene cancellata dopo che quella nuova è riuscita: un aggiornamento riuscito riavvia il servizio, quindi per lo stesso servizio è un nuovo tentativo dello stesso aggiornamento. |
| `service.shutdown` | `{stop_work?, when_done?, origin?}` → `{stopping:true, pending_cleanup_projects?, message?}`; con `stop_work` → `{stopping:true, stopped_work}`; con `when_done` → `{stopping:false, when_done:true, active}` | Senza parametri solo senza attività in corso (esecuzioni, Team, continuazioni automatiche, manutenzione del contesto, diramazioni o compattazioni) e senza browser sotto controllo manuale; altrimenti `BUSY` con il motivo. Una pulizia non confermata dei processi del provider o del browser non blocca l'arresto: la risposta elenca i progetti interessati in `pending_cleanup_projects` e il successivo avvio li verifica di nuovo. `stop_work:true` salta i controlli `BUSY`: il lavoro in corso viene fermato come in una chiusura del servizio (le esecuzioni in corso finiscono interrotte o annullate, la coda resta salvata e alla riapertura è in pausa) e `stopped_work` dice se c'era. `when_done:true` mette in pausa le code con richieste in attesa e gli obiettivi attivi (in pausa, non cancellati), ferma gli attivatori, rifiuta il lavoro nuovo con `SHUTTING_DOWN` e arresta il servizio da solo appena non resta lavoro attivo; `active` dice se ce n'era. I due parametri insieme danno `INVALID_ARGUMENT`. `origin` dice chi chiede (`shortcut`, `menu`, `tray`, `close_button`, `close_shortcut`, `installer`, `stop_service`, `update`) e serve al log del servizio, che registra ogni richiesta di arresto; un valore diverso o assente vale «un altro programma». Con `origin:"update"` (`kira update` e `kira stop-service --update`) il servizio rifiuta con `WINDOW_OPEN` finché una finestra di Kira Desktop è collegata: è la finestra ad aggiornare Kira. |
| `client.identify` | `{kind}` → `{kind}` | Il client dice che cosa è: `window` (la finestra, subito dopo `hello`) o `terminal` (Kira Terminal). Un altro valore dà `INVALID_ARGUMENT`. Serve solo a contare i client collegati. |
| `service.clients` | `{}` → `{clients:{window, terminal}}` | Quanti altri client collegati hanno detto di essere una finestra o un terminale (chi chiede non è contato). |
| `service.shutdown_cancel` | `{origin?}` → `{cancelled}` | Annulla un `when_done` non ancora concluso: le code e gli obiettivi messi in pausa da lui riprendono, gli attivatori ripartono. `cancelled:false` se non c'era niente da annullare. |
| `service.activity` | `{}` → `{working:[{run_id, session_id, project_id, project_name, title, waiting, waiting_for?}], finished:[{run_id, session_id, project_id, project_name, title, state}], queued, queued_chats:[{session_id, project_id, project_name, title, count}], teams, goals, kira_local:{running}, closing_when_done}` | Cosa sta facendo Kira, per l'icona vicino all'orologio. `working` sono le chat con una risposta in corso (al massimo 20; le chat dei membri dei Team sono escluse); `waiting` vale `true` quando la risposta aspetta l'utente e `waiting_for` dice se un'`approval` o un'`answer`. `finished` sono le ultime 20 risposte concluse, dalla più recente: la GUI confronta due letture per gli avvisi. `title` è il titolo della chat o l'inizio della prima richiesta, mai il testo di una risposta. `teams` e `goals` contano i Team al lavoro e gli obiettivi autonomi attivi. |

## 4. Eventi

### Envelope

```json
{"schema_version": 1, "run_id": "…", "seq": 12, "type": "tool.completed",
 "timestamp": "2026-01-01T12:00:00Z", "payload": {}}
```

`seq` parte da 1 ed è crescente per esecuzione. Stato ed evento sono scritti
nella stessa transazione prima della pubblicazione: un client che legge
`run.events` vede esattamente ciò che la GUI ha ricevuto dal vivo. Gli eventi
non scadono mai e non vengono cancellati implicitamente.

### Tipi standard

| Tipo | Payload | Note |
| --- | --- | --- |
| `run.state` | `{state, error?, outcome?}` | L'evento `running` registra anche `backend, model, reasoning_effort` e i metadati derivati dell'esecuzione. Un rifiuto di Kira Cloud porta `outcome:{error_code, provider:"kira_cloud"}`; per la quota `error_code` ∈ `quota_exhausted` (con `renews_at`), `eco_daily_exhausted` (con `resets_at`, `month_available`), `quota_daily_protection` (con `resets_at`), che l'interfaccia mostra con il suo avviso sopra il campo. Un errore di Kira Local porta il suo codice stabile in `outcome.error_code` (per esempio `LOCAL_ENGINE_MODIFIED`), che l'interfaccia spiega in italiano e in inglese; con `LOCAL_PLAN_REFUSED` (il piano di carico dice «non avviare»: la RAM non basta) `outcome.plan` contiene il piano, con i numeri e le alternative. Con i modelli locali `LOCAL_MODEL_SILENT` (stato `interrupted`: il server non ha mandato dati oltre `local_silence_minutes`) porta `silence_seconds, limit_minutes, first_token_received, last_phase, tool_calls_buffered, provider` e `tool?`; `LOCAL_OUTPUT_CAP` (stato `interrupted`: la risposta ha raggiunto `local_max_output_tokens`) porta `done_reason:"length", max_output_tokens, output_tokens, prompt_tokens` e `tool_execution:"not_started"` quando una chiamata a uno strumento è rimasta a metà. |
| `message.user` | `{content, attachments?:[metadati], source?}` | `source:"steer"` per un lotto di indicazioni consumato. |
| `message.delta` | `{content, item_id?}` | Testo incrementale dell'assistente. |
| `message.completed` | `{content?, item_id?, attachments?:[metadati]}` | Messaggio concluso; snapshot ed export mantengono `item_id` e `complete`. `attachments` elenca le immagini prodotte dal modello, come copie private normalizzate di Kira (con il `path` dell'originale salvato). |
| `context.supplied` | `{content}` | Contesto fornito da Kira (memoria, estratti, note, obiettivo), ispezionabile. |
| `context.status` / `context.compaction` | metriche pubbliche e fasi | Solo campi in whitelist; mai lo stato nativo cifrato. |
| `tool.started` | `{tool_id, name, arguments}` | |
| `tool.progress` | `{tool_id, name, phase, reason}` | Usato con `phase:waiting_for_browser_control\|resuming` e `reason:manual_control`; non è un'esecuzione né una domanda. |
| `tool.completed` | `{tool_id, name, result}` | `result` segue `{ok:bool, ...}`. |
| `artifact.created` | `{path, kind, sha256?, tool_id?}` | Output limitati, screenshot, catture. |
| `usage` | `{source, input_tokens?, output_tokens?, ...}` | I campi assenti restano sconosciuti; per gli account Kira Cloud a quota anche `quota_month_pct`, `quota_eco_pct` (la parte di questa richiesta) e `quota_month_used_pct`, `quota_eco_used_pct` (i totali dopo la richiesta), letti da `usage.quota` del servizio o dalle intestazioni `X-Kira-Quota-*`; `scope:"context_compaction"` per la manutenzione del contesto; `measurement:"plan_limits"` per gli avvisi di piano di Claude Code. |
| `session.updated` | `{backend_ref}` | Il provider ha ottenuto un riferimento nativo. |
| `approval.requested` | `{approval_id, ...}` | Per le azioni browser registrate dal servizio include `allow_always:true`. |
| `backend.notice` | `{message, ...}` | Avvisi del servizio o del provider; apre anche le esecuzioni `goal_continuation` e `team_followup`, e registra le decisioni `accept_always`. Kira Local aggiunge `source:"kira_local"` e `phase` ∈ `download, extract, verify, start, ready, refused, cancelled`, con `done`/`total` in byte per lo scaricamento e l'estrazione, `model` e `context_window` per l'avvio; `start` porta anche `plan` (il piano di carico, come in `backend.account`) e `warnings`, `ready` porta `warnings`, `tuned` (in uso la configurazione di Kira Tune) e `tune_hint` (`true` una sola volta per modello, al primo avvio riuscito senza prova), `refused` porta `model` e `plan` quando il piano dice «non avviare». Con Ollama, Kira Local e l'endpoint compatibile OpenAI su questo computer o in rete privata, `source:"local_progress"` descrive una risposta in corso senza aggiungerla alla conversazione: `phase` ∈ `prompt` (nessun token dopo un minuto: `seconds`), `reasoning` (`tokens` contati, `seconds` dall'inizio del ragionamento; il testo non c'è), `tool_input` (`tool`, `path` se gli argomenti lo nominano, `chars`: la chiamata che llama-server trasmette mentre viene scritta), `silent` (`seconds` senza dati dopo l'inizio della risposta, `tool_calls_buffered:true` con Ollama, che invia una chiamata solo quando è finita); tutti portano `provider` e `label`, al più uno ogni 10 secondi per fase e uno al minuto durante il silenzio. |
| `input.requested` / `input.answered` / `input.received` / `input.delivered` / `input.closed` / `input.delivery_failed` | modulo, risposta, recupero, consegna | `input.delivered.transport` ∈ `turn/steer`, `json-rpc-response`, `responses-http`, `ollama-chat`, `claude-code-mcp`; la consegna non prova che il modello abbia usato la risposta. |
| `steering.requested` / `.submitted` / `.accepted` / `.failed` | identità e stato della consegna | Il risultato riporta `queued, submitted, provider_accepted, not_delivered, unknown`. |
| `team.delegation` | `{delegation_id, team_id, goal, state, source:"kira_service", summary?, error?, counts}` | Progresso coalescente della delega sull'esecuzione d'origine. |
| `goal.state` | stato pubblico dell'obiettivo autonomo | Emesso sull'ultima esecuzione dell'obiettivo. |
| `reasoning.summary.delta` / `.completed` / `.status` | `{item_id, provider, source:"provider_summary", content?}` / `{..., status, reason?}` | Riepilogo pubblico offerto dal provider, o il ragionamento che DeepSeek Web mostra sul sito; 64 parti, 65.536 byte e 256 caratteri di ID per esecuzione. |

Regole generali: nessun evento contiene il ragionamento privato del modello; i
blocchi di pensiero interni di DeepSeek Account sono scartati, il ragionamento
che DeepSeek Web mostra sul sito arriva solo nel canale dei riepiloghi e mai
nella risposta, e i riepiloghi pubblici sono un canale separato. Gli eventi `tool.*` provenienti da Codex o Claude Code
sono **osservazioni** dei loro strumenti nativi: Kira non li esegue.

### Eventi dei Team

I Team hanno un flusso indipendente, consegnato come `team_event` con lo stesso
tipo di envelope (`schema_version, team_id, seq, type, timestamp, payload`).
Tipi: `team.state`, `team.plan`, `team.plan.feedback`, `step.state`,
`member.state`, `member.activity` (riferimento al run e alla sequenza, senza
duplicare lo stream), `team.message`, `team.message.supplied` (`member_id,
run_id, message_ids, via:"read_messages"|"assignment_context"`, più il
`call_id` del provider), `team.approval`, `team.result`, `team.followup`
(ricevuta della risposta automatica, per i Team con una chat d'origine). Gli
eventi dettagliati degli strumenti restano nel run ordinario di ciascun membro.

### `browser_event`

Envelope transitorio e non durevole: `{type, project_id, session_id,
browser_id, generation, seq, payload}`. Trasporta lo stato dell'attore e i frame
della vista (`surface_id`, `surface_mode` ∈ `page|native`, dimensioni, stato
dell'autenticazione). I frame sono coalescenti all'ultimo, limitati a 10 fps e
500 KiB codificati, arrivano solo ai client iscritti e non entrano mai in
SQLite, nei log, nella conversazione o nel contesto del modello. Un frame che
supererebbe 1 MiB è scartato.

### Sanitizzazione dello streaming

Prima della pubblicazione durevole, il servizio mantiene uno stato limitato per
esecuzione e per elemento: 64 elementi aperti, identificatori fino a 256
caratteri e 65.536 caratteri aggregati in sospeso. Un nome di credenziale
(`TOKEN`, `GITHUB_TOKEN`, `password`, `api_key`, `secret`, `Authorization`,
`Cookie`) seguito da `:` o `=` viene riconosciuto anche quando il seguito non è
ancora disponibile: un valore tra virgolette viene oscurato a qualsiasi
lunghezza, uno senza virgolette da otto caratteri (`token: 5` resta visibile).
Le credenziali registrate dei provider sono oscurate ovunque compaiano. Un esito
terminale sanifica le code rimaste. Non è un rilevatore universale di segreti
sconosciuti.

## 5. Interfaccia dei provider

Le definizioni condivise sono in `src/kira/domain/contracts.py`. Ogni provider
vive in `src/kira/backends/` (`ollama.py`, `codex.py`, `openai_chatgpt.py`, `openai_api.py`,
`deepseek_account.py`, `deepseek_web.py`, `claude_code.py`, `google_cloud.py`,
`openrouter.py`, `kira_cloud.py`, `openai_endpoint.py`). OpenRouter e l'endpoint
compatibile OpenAI condividono il formato Chat Completions (messaggi, strumenti,
lettura SSE, ragionamento, `tool_calls` a frammenti, `usage`, errori) in
`chat_completions.py`; `OpenAIEndpointBackend` accetta indirizzo, chiave (o una
funzione che la restituisce), identificativo ed etichetta del provider.

### `Backend`

```python
class Backend(Protocol):
    async def discover(self) -> Json: ...
    async def run(self, ctx: RunContext) -> Json: ...
    async def close(self) -> None: ...
    # facoltativo: async def login(self) -> Json
```

Costruttori di riferimento: `OllamaBackend(endpoint="http://127.0.0.1:11434")`
(il predefinito è `ollama_url` delle impostazioni) e
`CodexBackend(binary="codex")`. OpenAI diretto, DeepSeek, Google Cloud,
Kira Cloud e OpenRouter con chiave propria ricevono il gestore account del servizio; Claude Code riceve la
cartella runtime privata, dove scrive il proprio launcher, e riceve gli
strumenti di Kira da un server MCP interno al processo del servizio.

### `RunContext`

| Campo | Tipo | Uso |
| --- | --- | --- |
| `run_id`, `project`, `session`, `prompt` | dati | Identità e input del turno; `ctx.root`, `ctx.model`, `ctx.settings`, `ctx.permission` sono proprietà di comodo. |
| `supplied_context` | `str` | Memoria, istruzioni, estratti e note che Kira fornisce; Codex lo aggiunge a ogni turno come contesto di Kira. |
| `assistant_instructions` | `str` | Identità comune di Kira, presente anche con strumenti disattivati. |
| `history` | `list[Json]` | Messaggi portabili con ruolo e contenuto; Ollama può conservare i campi completi di messaggi e strumenti nel payload `completed`. |
| `image_inputs` | `dict` | Immagini allegate per turno utente, per i provider che le accettano. |
| `mode` | `str` | `execute`, `plan`, `review`, `recap`. |
| `emit(type, payload)` | callback | Pubblica un evento durevole. |
| `execute_tool(name, args)` | callback | Esegue uno strumento base: il servizio gestisce permessi, eventi, ID e artefatti. |
| `approve(request)` | callback | Salva la richiesta e attende la decisione correlata della GUI. |
| `cancel` | `asyncio.Event` | Richiesta di annullamento; dopo un periodo di grazia il runtime annulla il task. |
| `request_input(form)` / `read_input(request_id, wait)` | callback | Domande persistenti all'utente (vedi `questions.*` in §6). |
| `client_tools` / `client_tool_call(call_id, name, args)` | lista e callback | Strumenti di Kira esposti al modello nel formato dinamico del provider; l'identità del chiamante è legata al contesto, mai agli argomenti. |
| `output_schema` | `Json \| None` | Output strutturato (coordinatore di un Team): il testo finale torna in `outcome.final_text`. |
| `disable_native_agents` | `bool` | Spegne i subagenti nativi quando Kira fornisce i propri strumenti. |
| `provider_started(pid)` | callback | Registra il processo figlio prima dell'inferenza, per pulizia e recupero. |
| `register_control(handler)` | callback | Registra operazioni di controllo native (steering Codex, compattazione). |
| `guidance(kind, payload)` | callback | Confine per le indicazioni dell'utente nei provider con inbox gestita dal servizio. |
| `context_state`, `context_save`, `context_page`, `context_catalog` | stato e callback | Contesto durevole gestito da Kira (OpenAI diretto, DeepSeek Account). |
| `tool_image(ref)` | callback | Recupera i pixel di uno screenshot posseduto dal servizio. |
| `save_generated_image(bytes, tipo, tool_id)` | callback | Salva un'immagine prodotta dal modello: l'originale in `generated_images/` quando il turno può scrivere nel progetto, altrimenti nei dati privati di Kira; restituisce la sua scheda e la copia privata normalizzata. |
| `generated_image_inputs()` | callback | Le immagini dell'ultima risposta di questa chat che ne ha prodotte, come parti immagine per una modifica successiva. |
| `image_edit` | `Json \| None` | La modifica dell'editor delle immagini, `{tool, aspect_ratio?}`: Kira Cloud la accetta solo con uno strumento che il catalogo concede al modello e con le immagini allegate dall'editor; `aspect_ratio` è il formato scelto. |

### Risultato di `run`

`{state:"completed"|"cancelled"|"failed"|"interrupted", outcome?:object,
error?:string}`. Un'eccezione è un fallimento; la perdita della conferma
terminale è `interrupted`. Il provider emette `session.updated` quando ottiene
un riferimento nativo e non deve mai cambiare modello o account da solo.

### Discovery e capability

`discover()` restituisce `{available, models:[{id, name, capabilities, ...}],
capabilities, account?, error?}`. Le chiavi di capability sono `streaming,
tools, cancellation, resume, usage, images, context_controls`, più `steering,
planning, native_fork, native_compaction` dove rilevanti. Una capacità non
verificata è `false` o chiaramente marcata come metadato. Il catalogo conserva
`context_window`, `max_context_window` e `max_output_tokens` separati; un modello
elencato non prova che l'account abbia diritto a usarlo. Con Ollama e DeepSeek
Account gli strumenti di Kira sono offerti solo se il modello supera una
verifica senza effetti collaterali al primo uso, il cui esito vale per quel
modello su quell'endpoint finché il servizio resta in esecuzione; screenshot e
Computer solo se il modello dichiara input immagini (con Ollama tramite
`/api/show`).

### Strumenti base

| Strumento | Argomenti | Regole |
| --- | --- | --- |
| `list_files` | `{path?:"."}` | Contenuto nella radice (o fuori, con Accesso completo). Tipi `file`, `directory`, `symlink`, `special`; un nome non UTF-8 valido è mostrato con escape `\xNN` e `undecodable:true` e non è raggiungibile dagli strumenti di file. |
| `search_files` | `{query, path?:"."}` | Riporta i propri limiti: 1.000 voci, 100 corrispondenze, profondità 32, 16 MiB esaminati; non entra in `.git`, `.venv` e `node_modules`. I file oltre il limite di dimensione e i file o le cartelle illeggibili o scomparsi vengono saltati, contati (`skipped_large`, `skipped_unreadable`, i primi 20 in `skipped`) e impostano `truncated`. |
| `read_file` | `{path}` | Restituisce contenuto e `sha256`. Un file non UTF-8 valido è restituito con caratteri sostitutivi e `lossy:true` (`encoding:"non_utf8"`); dispositivi, FIFO e socket sono rifiutati senza essere aperti. |
| `write_file` | `{path, content, expected_sha256?:string\|null}` | Richiede l'hash atteso del contenuto esistente; `null` significa "solo creazione" e crea anche le cartelle superiori mancanti (elencate in `created_directories`). Rifiuta con `UNSUPPORTED` di sostituire un file non UTF-8 valido. File nuovi 0644, cartelle nuove 0755. Richiede un permesso di scrittura; i percorsi dentro `.git` richiedono **Accesso completo**. |
| `run_command` | `{argv:string[], timeout?:number, description?:string}` | `argv` esplicito, cwd nella radice, nessuna shell implicita; richiede `trusted_host` o `full_access`. `timeout` può solo ridurre **Timeout strumenti (secondi)**. `description` è facoltativa: una breve etichetta del comando per chi legge la chat, che lo schema chiede nella lingua dell'utente. Il servizio la pulisce prima di registrare `tool.started` (considera i primi 4.096 caratteri, trasforma a capo, tabulazioni e altri caratteri di controllo o di formato in spazi, comprime gli spazi e oltre 80 caratteri la tronca a 79 più `…`), la toglie se resta vuota, la maschera come ogni testo registrato e rifiuta con `INVALID_ARGUMENT` un valore che non è testo. Non arriva mai al comando eseguito: serve solo a mostrarlo e non prova che cosa fa. Il comando riceve solo `PATH`, `HOME`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`, `TMPDIR`, `USER`, `LOGNAME` (più `PYTHONUNBUFFERED=1`) e umask 022. I gruppi di processi appartengono a Kira: timeout e annullamento terminano i discendenti con escalation limitata; un processo che esce dal gruppo tenendo aperto l'output è segnalato con `detached_pipe_holder:true`. Su Linux il comando e i programmi che avvia hanno `oom_score_adj` di 300 sopra quello del servizio (al massimo 1000), così quando la memoria finisce il kernel chiude loro e non il servizio; se il kernel chiude il comando (o il programma che il comando aspettava) mentre gira, il risultato ha `out_of_memory: {code:"command_out_of_memory", message}`. Il risultato riporta in `write_confinement` il confinamento con cui il comando è stato eseguito (vedi [Confinamento dei comandi](#confinamento-dei-comandi-eseguiti-dal-servizio)). |

I risultati sono `{ok:bool, ...}`; un input rifiutato produce `{ok:false,
error:{code, message}}` strutturato. Un errore imprevisto è `TOOL_ERROR`, un
limite di tempo `TIMEOUT`; ogni `tool.started` è seguito da `tool.completed`.

### Limiti predefiniti

| Impostazione | Valore predefinito |
| --- | --- |
| `tool_timeout` | 120 secondi |
| `max_output_bytes` | 1 MiB catturato per comando |
| `max_tool_rounds` | 0 = illimitato |
| `ollama_keep_alive_minutes` | 10 minuti; 0 = impostazione del server Ollama |
| `ollama_compact_percent` | 75% della finestra effettiva; 50–95, 0 = Kira non compatta le chat dei modelli locali (Ollama: finestra recente). Vale per Ollama, l'endpoint compatibile OpenAI e Kira Local |
| `<provider>_enabled` | Uno per provider (`ollama_enabled`, `codex_enabled`, `openai_chatgpt_enabled`, `openai_api_enabled`, `deepseek_account_enabled`, `deepseek_web_enabled`, `claude_code_enabled`, `google_cloud_enabled`, `openrouter_enabled`, `kira_cloud_enabled`, `openai_compatible_enabled`, `kira_local_enabled`, `claude_api_enabled`). `false` in un profilo nuovo; in un profilo aggiornato i provider accesi nella versione precedente sono `true`. Spento: `backend.discover` risponde `{available:false, disabled:true, error_code:"PROVIDER_DISABLED"}` senza contattare niente; `backend.login`, `backend.account` e `backend.usage`, `session.create`, il cambio di provider, Team, nuovi turni e compattazioni rispondono `PROVIDER_DISABLED`; Attività e trigger su quel provider vanno in pausa. Solo `status`, `configure` e `logout` dell'endpoint compatibile e di Claude API, che toccano solo file del profilo, restano disponibili da spenti |
| `provider_setup` | Scritto dal servizio al primo avvio di questa versione su un profilo: `new` (profilo nuovo, nessun provider acceso: si apre la scelta), `chosen` (profilo nuovo dove è stato acceso un provider), `upgrade` (profilo con tracce di una versione precedente). Un valore sconosciuto vale `upgrade`. Non sono tracce i file che un comando può scrivere prima del primo avvio del servizio, ciascuno solo con il suo nome e al suo posto: `data/kira.lock`, `data/installation_id`, `state/service.log`, `state/service.previous.log`, `state/service-stop.json`, `state/update-check.json` e `state/updating.json` (scritti anche da `kira update` prima di ogni avvio), i pacchetti e i file `.part` in una cartella vera `data/updates`, il `config/ui.json` dell'installatore di Windows e il socket `window.sock` della finestra quando la cartella runtime è dentro quella di stato. Collegamenti, file illeggibili e profili molto grandi sono tracce |
| `kira_local_enabled` | `false`: Kira Local (anteprima) è spento e non compare nel selettore; `session.create` e i nuovi turni rispondono `PROVIDER_DISABLED` |
| `openai_compatible_enabled` | `false`: l'endpoint compatibile OpenAI è spento (vedi `<provider>_enabled`). Acceso, un server che non risponde dà `error_code:"ENDPOINT_UNREACHABLE"` con un messaggio fisso, senza il testo dell'eccezione |
| `claude_api_enabled` | `false`: Claude API è spento (vedi `<provider>_enabled`). Le chat Claude API rifiutano `temperature`, `seed`, `num_ctx`, `think` e `service_tier` (`UNSUPPORTED_SETTING`) |
| `kira_local_idle_minutes` | 10 minuti senza richieste, poi Kira spegne llama-server; 1–1.440 |
| `local_silence_minutes` | 30 minuti senza dati da un modello locale, poi la richiesta si chiude con `LOCAL_MODEL_SILENT`; 0–1.440, 0 = nessun limite. Vale per Ollama, Kira Local e l'endpoint compatibile OpenAI su loopback o rete privata; gli altri provider mantengono i propri tempi (600 secondi per un endpoint remoto) |
| `local_max_output_tokens` | 32.768 token per risposta di un modello locale, ragionamento compreso (`num_predict` per Ollama, `max_tokens` per llama-server; con l'endpoint compatibile al più un quarto della finestra dichiarata); 1.024–1.048.576 |
| Ricerca file | 1.000 voci, 100 corrispondenze, profondità 32, 16 MiB |

Troncamenti e arresti per mancanza di progresso producono eventi visibili.

### Permessi → policy per provider

**Codex** (sandbox dell'App Server, `approvalPolicy:"never"`,
`approvalsReviewer:"user"`; il servizio verifica che la sandbox restituita
coincida con quella richiesta):

| Permesso | Sandbox | Dettagli |
| --- | --- | --- |
| `read_only` | `read-only` | `networkAccess:false` |
| `project_write` | `workspace-write` | `writableRoots:[radice]`, `networkAccess:false`, `/tmp` e `$TMPDIR` esclusi |
| `trusted_host` | `danger-full-access` | nessuna sandbox |
| `full_access` | `danger-full-access` | nessuna sandbox |

Pianifica, Revisione e Riepiloga richiedono sempre `read-only`. I comandi di
Codex sono eseguiti dal suo runtime: il confinamento descritto più sotto non li
riguarda.

**OpenAI diretto, Ollama, DeepSeek Account, DeepSeek Web, Google Cloud,
Kira Cloud, OpenRouter con chiave propria**: gli strumenti sono eseguiti dal servizio tramite `execute_tool`,
quindi la policy è una allowlist. In sola lettura il modello riceve
`list_files`, `search_files`, `read_file`; con un permesso di scrittura si
aggiunge `write_file`; con `trusted_host` o `full_access` si aggiunge
`run_command`. Il servizio ricontrolla il permesso a ogni chiamata: un nome
fuori allowlist è rifiutato anche se il modello lo invoca. Le azioni del browser
e di Computer che modificano una pagina richiedono inoltre **Esegui**, un
progetto scrivibile e il consenso dell'utente (singola azione o policy `always`
della chat); DeepSeek Web non riceve Computer.

**Claude Code · uso personale**: Kira avvia il binario Claude Code non
modificato con `permission_mode:"dontAsk"` e un elenco `allowed_tools` derivato
dal permesso: `Read, Glob, Grep` in sola lettura; `Edit, Write, NotebookEdit`
con un permesso di scrittura; `Bash, WebFetch, WebSearch` con `trusted_host` o
`full_access`; più gli strumenti MCP di Kira (`mcp__kira__*`). Un hook
`PreToolUse` nega ogni altro strumento e ogni percorso fuori dal progetto prima
dell'esecuzione (salvo Accesso completo). Il controllo dei percorsi riguarda
gli strumenti di file (`Read`, `Edit`, `Write`, `NotebookEdit`, `Glob`,
`Grep`): `Bash` non ha un campo di percorso e gira come l'utente, senza il
confinamento descritto qui sotto. L'esecuzione dei built-in appartiene a
Claude Code ed è solo osservata; Kira non legge né conserva le sue credenziali.

### Confinamento dei comandi eseguiti dal servizio

`run_command` e i worker degli strumenti di progetto sono lanciati dal servizio
con una modalità derivata dal permesso: `workspace_write` per `trusted_host`,
`unrestricted` per `full_access` (`src/kira/tools/sandbox.py`). Con
`workspace_write`:

| Condizione | Effetto |
| --- | --- |
| Linux (x86_64, aarch64, riscv64) con Landlock ABI 3 o successiva utilizzabile | Prima dell'`exec` il figlio imposta `no_new_privs` e concede lettura ed esecuzione su `/`. Sono consentite scritture sulla cartella aperta del progetto, su `TMPDIR`, su `/dev/shm` e sui dispositivi standard `/dev/null`, `/dev/zero`, `/dev/full`, `/dev/random` e `/dev/urandom`. `TMPDIR` è `/tmp`, oppure `/tmp/kira-sandbox-<uid>` per un progetto sotto `/tmp`. In quest'ultimo caso Kira verifica proprietario e permessi (`0700`) sul descrittore della cartella usato per concedere la scrittura. La rete resta disponibile. |
| Linux senza Landlock utilizzabile e con `bwrap` utilizzabile | Per `run_command`, Bubblewrap monta il file system in sola lettura, prepara `/dev`, `/proc` e una `/tmp` privata, e monta la cartella già aperta del progetto con `--bind-fd <fd> <radice>`. La rete resta condivisa. I worker degli strumenti di progetto usano i permessi dell'utente. |
| Nessuno dei due meccanismi, macOS o Windows nativo | Il processo usa i permessi dell'utente. |

Kira verifica Landlock con un processo di prova e controlla che Bubblewrap possa
montare una cartella aperta e chiuderne il descrittore prima di eseguire il
comando. Ogni risultato di `run_command` e di un worker avviato
dichiara ciò che è stato applicato a quel processo:

```json
"write_confinement": {"mode": "workspace_write", "applied": "landlock"}
```

`applied` vale `landlock`, `bwrap` o `none`; `mode` è `workspace_write` o
`unrestricted`. Quando il confinamento era richiesto e il sistema non lo offre
(`mode:"workspace_write"`, `applied:"none"`), il comando viene eseguito
comunque e il record porta anche `code:"write_confinement_unavailable"` e un
`message`: la ricevuta nell'interfaccia lo mostra. Se invece Landlock è
utilizzabile ma le regole non si attivano per quel processo, il processo non
viene avviato e lo strumento risponde con l'errore `SANDBOX_FAILED`: un comando
non parte mai senza confinamento dietro un risultato che dichiara il contrario.

## 6. Namespace degli strumenti esposti al modello

Gli strumenti di Kira sono "client tools": il modello li chiama, il servizio li
esegue con l'identità del run (progetto, chat, permesso, provider, account) che
nessun argomento può cambiare. Namespace riconosciuti: `team`, `kira`,
`kira_history`, `browser`, `computer`, `goal`, più `questions` per le domande.

| Namespace e strumento | Argomenti | Note |
| --- | --- | --- |
| `kira.environment` | `{}` | Capacità, ambito e stato correnti riportati dal servizio. |
| `kira.team_delegate` | `{goal, brief, mode, members?, max_agents?, concurrency?, round_limit?}` | Solo in **Esegui** con strumenti attivi e un provider che esegue Team (`codex`, `openai_chatgpt`, `openai_api`, `ollama`, `deepseek_account`, `google_cloud`, `openrouter`, `kira_cloud`); una delega accettata per run d'origine; il Team parte dopo il completamento e la pulizia del turno. |
| `kira.team_status` | `{delegation_id?}` | Senza ID: riepilogo recente leggero. |
| `kira.team_message` | `{delegation_id, recipient_id, content}` | Mittente `assistant`; non riavvia un Team concluso. |
| `kira.team_resume` | `{delegation_id, instruction?, round_limit?}` | Stessi provider di `kira.team_delegate`; continuazione in coda dopo il turno; Team sorgente concluso e pulito. |
| `kira.help_search` | `{query, scope?, limit?, cursor?}` | `scope` ∈ `all\|app\|capabilities\|chat\|project\|tools\|soul`. |
| `kira.help_read` | `{ref, offset?, limit?}` | Solo riferimenti riconosciuti. |
| `kira.project_tools` | `{action, payload}` | `action` ∈ `describe\|search\|read\|register\|test\|run`. |
| `kira.code_index` | `{action, payload}` | `action` ∈ `status\|search\|symbols\|graph\|rebuild`. Ricerca semantica + BM25 + AST, esplorazione simboli e grafo delle chiamate/dipendenze del progetto corrente; consentito anche in sola lettura. |
| `kira.canvas` | `{action, payload}` | `action` ∈ `list\|get\|create\|update\|patch_lines\|diff`. Crea e aggiorna artefatti interattivi nel Canvas affiancato (`mermaid`, `html`, `svg`, `markdown`, `code`), applica patch chirurgiche su intervalli di righe (`patch_lines`) e calcola diff a blocchi. |
| `kira.mcp_tools` | `{action, payload}` | `action` ∈ `list_servers\|list_tools\|describe\|call`. Collegato quando almeno un server MCP esterno è attivo; `stdio` richiede `trusted_host`/`full_access`, gli strumenti non `read_only` richiedono **Esegui**. |
| `kira.research_list` / `research_read` / `research_propose` | elenco, `{record_id, source_index?, offset?, limit?}`, contenuto della scheda | Solo con condivisione della Ricerca attiva; solo schede accettate; una proposta non può accettarsi né valutare. |
| `kira.soul_propose` | `{statement, applicability, source_run_id, source_seq, kind?, scope?, key?, value?, name?, core?, mode?, preferences?}` | Con `kind="lesson"\|"preference"` richiede un'Anima in modo `suggest` o `adaptive` (`scope` ∈ `chat\|project\|profile`); con `kind="create"` crea una nuova Anima nel catalogo globale e la associa alla chat se non ne ha ancora una. |
| `goal.status` | `{}` | Obiettivo autonomo, checkpoint e riferimenti recenti. |
| `goal.checkpoint` | `{status:"continue"\|"completed"\|"blocked", summary, next_step, deliverable?}` e `evidence:[{run_id, seq}]` (obbligatorio) | Solo con corsia scrivibile; `summary` ≤ 6.000, `next_step` ≤ 3.000, `deliverable` ≤ 12.000 caratteri, al massimo 24 riferimenti a eventi registrati (presi da `goal.status`); il completamento si applica dopo il turno riuscito. |
| `team.send_message` | `{recipient_id, content}` | Membri di un Team; ≤ 8.000 byte; non avvia nessuno. |
| `team.read_messages` | `{after_seq?:0, limit?:20}` | Pagine fino a 50 messaggi entro 48.000 byte (il primo messaggio è sempre consegnato); include i fatti di scheduling. |
| `kira_history.search` / `kira_history.read` | `{query, limit?, before_id?}` / `{source_id, offset?, limit?}` | Archivio originale della chat corrente; risultati ≤ 32.000 byte, letture ≤ 32.000 caratteri. |
| `questions.request_input` / `questions.read_input` | `{blocking, questions:[1–3]}` / `{request_id, wait}` | Domande persistenti; una risposta in attesa non è un'approvazione. |
| `browser.search`, `navigate`, `snapshot`, `find`, `click`, `type`, `press`, `scroll`, `screenshot`, `tabs`, `select_tab`, `close_tab`, `back`, `close`, `manual_login` | vedi `src/kira/domain/web.py` | Solo l'attore browser del run; `click/type/press` richiedono consenso; nessun JavaScript o selettore arbitrario. |
| `computer.observe` / `computer.act` | `{}` / `{observation_id, action, ...}` | `action` ∈ `click, double_click, move, scroll, type, key, drag, wait`; ogni azione consuma l'osservazione e ne restituisce una nuova; 32 cicli per run. |

Nomi sul filo: OpenAI diretto usa `kira_browser.*` e `kira_computer.*` (perché
`browser` e `computer` sono namespace riservati del provider); Ollama, DeepSeek
Account, DeepSeek Web, Google Cloud, Kira Cloud e OpenRouter con chiave propria ricevono funzioni piatte
`<namespace>__<strumento>`, come `browser__navigate` e `computer__act`
(DeepSeek Web senza Computer); Claude Code
vede `mcp__kira__browser__*` e `mcp__kira__computer__*`; Codex riceve sul server
MCP `kira` gli strumenti `kira.*` con il loro nome (per esempio `help_search`) e
gli strumenti dell'obiettivo come `goal__status` e `goal__checkpoint`. Gli eventi
durevoli usano sempre `browser.*` e `computer.*`. Solo le definizioni tipizzate
e i campi di identità delle chiamate sono tradotti; testo dell'utente, risultati
e stato opaco del provider restano invariati. Poiché DeepSeek Web riceve il
catalogo come testo, la sua intestazione dichiara una sola volta la
corrispondenza tra i nomi canonici delle istruzioni di Kira e le funzioni
registrate (per esempio `browser.close` → `browser__close`) e l'ambito dei
percorsi degli strumenti sui file; ogni voce usa la forma
`{"type":"function","function":{...}}`.

Limiti comuni: 64 KiB per definizione, argomenti e risultato di ogni chiamata;
cache di deduplicazione da 2.048 chiamate e 8 MiB per run; timeout di 60 s per
chiamata, tranne browser, Computer e strumenti di progetto, che usano le proprie
scadenze. Codex riceve questi strumenti attraverso un relay MCP privato per run
(cartella `0700`, descrittore e socket `0600`, capability opaca fuori da
prompt, configurazione ed eventi, verifica dell'UID del peer).

## 7. Limiti numerici

| Area | Limite |
| --- | --- |
| Frame IPC | 1 MiB; coda di uscita 128 messaggi per client |
| Prompt e stringhe generiche | 200.000 byte codificati |
| Snapshot di progetto, sessione, pagine di `session.list` e `input.list` | 700 KB |
| `project.changes`, snapshot di Team e assistente | 650 KB |
| Replay eventi | `run.events` 250 (max 500); `team.events` max 250 |
| Coda | 64 elementi non finiti per progetto, 8.000 byte ciascuno |
| Indicazioni (`run.steer`) | 32.000 byte per messaggio; 128 per run; lotto consumato ≤ 32 messaggi / 256 KiB |
| Domande | 16 richieste per run, 1–3 domande, 6 scelte, 64 KiB per modulo, 16 KiB di risposte, ID `[A-Za-z0-9_.:-]{1,128}` |
| Team | 1–12 membri, concorrenza 1–8, round 0–10.000 (3), 24 compiti per piano, obiettivo 64.000 byte, nome 100, ruolo 400, istruzioni 8.000, messaggio 8.000 byte, 50 messaggi e 48.000 byte per pagina, 64 approvazioni per pagina, 32 anelli di continuazione |
| Obiettivi autonomi | `max_cycles` 0 = illimitato; checkpoint 6.000/3.000/12.000 caratteri, 24 riferimenti |
| Ricerca | titolo 200, corpo 8.000, ambito/criteri/limiti 2.000, procedura 4.000 caratteri; 8 fonti, 8 dipendenze, 8 collegamenti; 48 KiB per scheda; elenco 20 (max 30); pagine di fonte 16.000 caratteri; dipendenze lette fino a 4 MiB |
| Anima | nome 96 byte, nucleo 1.200, preferenza 160, capsula 3.072; 512 lezioni attive e 512 proposte per identità; punteggio −2…2 |
| Conoscenza e cronologia | risultati `kira_history` 32.000 byte, letture 32.000 caratteri, pagina interna 8 MiB |
| Strumenti client | 64 KiB per definizione/argomenti/risultato; 2.048 chiamate e 8 MiB di cache; 60 s (esclusi browser, Computer e strumenti di progetto) |
| Browser | 2 worker, 4 schede per worker, 8 frame incorporati, 80 riferimenti a elementi; screenshot fino a 1600×1200, 2 MiB, 16 per run; 2 immagini recenti nel contesto; frame vista 10 fps / 500 KiB; 128 ricevute di input; 32 cicli Computer per run, drag 2–32 punti, attesa ≤ 1.500 ms; HTTP/HTTPS solo su 80/443 tramite proxy locale; 32 connessioni simultanee e 32 MiB per connessione; 3.000 richieste e 128 MiB per budget, che riparte a ogni navigazione richiesta e altrimenti ogni cinque minuti; connessioni chiuse dopo 60 s senza traffico |
| Immagini | 4 per messaggio, 32 MiB e 32 milioni di pixel per sorgente (250 milioni per un JPEG, decodificato ridotto), 8 MiB per PNG (ridotto quanto serve), 16 MiB per messaggio; richiesta diretta ≤ 32 MiB |
| Riferimenti a file | 64 file e 16.384 caratteri di percorso per importazione |
| Bozze GUI (`composer.json`) | 2 MiB, 100 bozze, 262.144 byte per voce, 200 messaggi inviati in cronologia; `ui.json` 16 KiB, 32 progetti con ultima chat |
| Contesto tra chat | 5 chat, 400 caratteri di richiesta e 800 di risposta per fonte, 6.000 totali |
| Contesto Ollama | 8 run recenti, 32.000 byte; con `num_ctx` esplicito 2× il valore entro 4.096–64.000 byte |
| Contesto diretto | riserva max(18 % della finestra, `max_output_tokens` + 3 % della finestra) quando `max_output_tokens` è riportato e minore della finestra, altrimenti 18 %; DeepSeek: soglia min(80 % finestra, finestra − min(output + 65.536, 50 % finestra)), 16 % più recente verbatim, output fino a 65.536 token e al massimo metà della finestra, riepiloghi 8.192 |
| Riepiloghi del ragionamento | 64 parti, 65.536 byte, ID 256 caratteri |
| Sanitizzazione stream | 64 elementi aperti, ID 256 caratteri, 65.536 caratteri in sospeso |
| Markdown dell'assistente | trasformato solo nella GUI; nessuna risorsa remota caricata dal rendering; link locali solo con clic esplicito e verifica del progetto corrente |

## 8. Compatibilità

- **GUI e servizio devono avere la stessa versione.** `hello` restituisce
  `app_version`; la GUI rifiuta un servizio diverso prima di inviare comandi
  operativi. All'avvio, se è rimasto in ascolto un servizio di un'altra versione
  con lo stesso protocollo IPC, l'avvio gli chiede `service.shutdown` e, se il
  servizio è inattivo, lo sostituisce con quello della versione corrente; se il
  servizio risponde `BUSY` perché c'è lavoro in corso, il lavoro viene
  preservato e l'avvio segnala l'incompatibilità. Lo stesso vale per un
  servizio della stessa versione ma di un'altra edizione o di un'altra cartella
  (`edition` o `root` diversi in `hello`), per esempio dopo il passaggio da Kira
  Desktop a Kira Terminal da sola: anche quando la cartella di prima non c'è
  più. Un servizio che non dichiara `edition` e `root` è di una versione
  precedente e si riconosce dalla versione. Per aggiornare a mano segui
  [Installazione](INSTALLAZIONE.md#aggiornamento): finisci il lavoro, metti in
  pausa la coda, chiudi il browser, fai il backup, chiudi la GUI, ferma il
  servizio con `kira-desktop stop-service`, aggiorna e riavvia. L'aggiornamento
  da Kira chiama `database.backup`, poi `service.shutdown` dopo aver smesso di
  riavviare il servizio; un `BUSY` lascia tutto com'era e il servizio resta
  attivo. Dopo l'installazione riavvia l'interfaccia, che avvia il servizio
  della nuova versione.
- **Aggiornamento in corso.** Chi aggiorna (la finestra o `kira update`)
  scrive `updating.json` nella cartella di stato del profilo prima di fermare
  il servizio e lo toglie alla fine di `apt` o del programma di installazione,
  riuscita o no. Nel frattempo nessun client riavvia il servizio: la finestra
  e `kira` rispondono «Kira si sta aggiornando: riprova tra poco.» (codice
  `UPDATING`) e la finestra riprova da sola; all'avvio Kira Terminal,
  `kira -p` e `kira rpc` aspettano prima fino a 15 secondi. Un aggiornamento
  alla volta: chi trova il file tenuto da un altro processo non fa nulla, e
  ognuno toglie solo il file che tiene lui. Il file nomina il processo che lo
  tiene (identificatore e momento di avvio): vale come tolto quando quel
  processo non c'è più, e comunque dopo 30 minuti. Su Windows lo tiene il
  programma di installazione. Nella Kira Desktop, con una finestra (o la sola
  icona vicino all'orologio) collegata, `kira update` non installa e dice di
  aggiornare dalla finestra (**Impostazioni → Dati locali → Aggiornamenti**)
  oppure di chiuderla.
- **Il database si aggiorna da solo.** All'avvio su un database più vecchio il
  servizio crea prima un backup privato coerente e poi applica le modifiche in
  una transazione, senza riscrivere né cancellare le righe esistenti: progetti,
  chat, esecuzioni, eventi, artefatti e impostazioni restano intatti.
- **Una versione più vecchia rifiuta un database più nuovo.** Il servizio non
  apre un database aggiornato da una versione successiva: per tornare indietro
  serve il backup compatibile fatto prima dell'aggiornamento.
- Gli script dei pacchetti non terminano mai il lavoro in corso e non toccano i
  dati dell'utente; l'aggiornamento attende lo stato inattivo verificato.
- Le preferenze della GUI (`ui.json`, `composer.json`) sono configurazione
  privata separata dal database autorevole; cambiarle non invia richieste IPC
  né modifica permessi o impostazioni dei provider.
