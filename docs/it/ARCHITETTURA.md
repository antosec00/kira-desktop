# Architettura di Kira Desktop

Questa pagina spiega come è fatta Kira sotto l'interfaccia: quali processi
esistono, chi possiede i dati, che cosa succede dopo un riavvio e perché alcune
scelte sono state fatte così. È rivolta a chi vuole capire il funzionamento o
contribuire al codice; i dettagli di metodi IPC, eventi e permessi sono nel
riferimento [Contratti](CONTRATTI.md).

## Confini tra processi

Kira è composta da un'interfaccia nativa Qt, da Kira Terminal, da un servizio
utente indipendente e da un adapter per ogni provider, tutti nella sessione
dell'utente.

```mermaid
flowchart LR
  GUI[Interfaccia Qt Quick] -->|IPC locale: socket Unix, TCP autenticato su 127.0.0.1 in Windows| Service[Servizio asyncio]
  Terminal[Kira Terminal: comando kira, senza Qt] -->|stesso IPC locale| Service
  GUI --> Composer[Bozze e cronologia del campo di scrittura]
  Service --> DB[(SQLite in modalità WAL)]
  Service --> Artifacts[Artefatti, allegati e catture private]
  Service --> KiraCloud[Kira Cloud: modelli inclusi nel piano Kira]
  Service --> Ollama[Ollama: interfaccia nativa del server] & OpenAIApi[OpenAI API · Responses HTTP/SSE] & OpenAI[OpenAI diretto: Responses HTTP/SSE]
  Service --> DSAccount[DeepSeek Account: accesso con l'account] & DSWeb[DeepSeek Web: sessione web]
  Service --> GCloud[Google Cloud: Vertex AI / Gemini]
  Service --> Endpoint[Endpoint compatibile OpenAI: server già avviato, locale, in rete o remoto] & ClaudeApi[Claude API: libreria anthropic]
  Service --> KiraLocal[Kira Local anteprima: llama-server gestito da Kira su 127.0.0.1]
  Service --> OpenRouter[OpenRouter con chiave propria]
  Service --> Codex[Codex App Server gestito] & Claude[Claude Code via Agent SDK]
  Service --> Browser[Worker browser: Chromium su display Xvfb privato, senza finestra in Windows]
  KiraCloud & Ollama & OpenAI & OpenAIApi & DSAccount & DSWeb & GCloud & Endpoint & ClaudeApi & KiraLocal & OpenRouter -->|richieste validate| Tools[Strumenti di Kira: file, comandi, browser, Computer]
  Codex -->|ponte MCP temporaneo| KiraMcp[Strumenti kira via MCP]
  Claude -->|server MCP interno| KiraMcp
  Codex --> NativeTools[Strumenti nativi di Codex]
  Claude --> ClaudeTools[Strumenti nativi di Claude Code]
  KiraMcp --> Tools
```

L'interfaccia raccoglie le intenzioni dell'utente e mostra lo stato. Il servizio
possiede l'esecuzione ed è l'**unico processo che scrive nel database SQLite**.
È un processo utente non privilegiato, indipendente dalla finestra, avviato da
un'unità systemd utente dove disponibile e altrimenti come processo staccato
(sempre così su Windows, senza finestra di terminale); non esiste alcun
servizio di sistema né alcun "linger" attivo.

Su Linux interfaccia e servizio comunicano attraverso un socket Unix privato
dell'utente. Su Windows nativo, dove Kira gira grazie a uno strato di
compatibilità che fornisce le primitive POSIX mancanti, il servizio ascolta su
`127.0.0.1`, su una porta scelta all'avvio. Il servizio genera un nuovo segreto
e lo salva insieme alla porta nel profilo privato dell'utente. Prima di inviarlo,
Desktop e Terminal chiedono a Windows quale processo possiede il socket connesso
e verificano che sia in esecuzione con lo stesso account Windows. Il servizio
controlla il segreto prima di accettare comandi. Durante un aggiornamento,
Terminal può ancora verificare e arrestare un servizio inattivo di una versione
precedente all'introduzione del segreto.

**Kira Terminal** (pacchetto `kira/terminal/`, comando `kira`) è un secondo
client dello stesso servizio: non importa Qt né la finestra, usa prompt_toolkit
e Rich e parla con il servizio attraverso lo stesso IPC locale, con le stesse
chat, gli stessi progetti e gli stessi account. Kira Desktop porta con sé la
finestra e Kira Terminal; l'edizione Kira Terminal da sola si installa senza le
librerie della finestra (Qt) e del browser (playwright) e avvia il servizio da
sé. L'edizione è scritta nel file `edition` accanto al lanciatore
(`kira/domain/edition.py`); le funzioni che esistono solo nella finestra
rispondono con una frase chiara invece di un errore
(`kira/terminal/desktop_only.py`).

I provider si dividono in due famiglie:

- **Kira Cloud, Ollama, OpenAI diretto, OpenAI API, DeepSeek Account, DeepSeek Web, Google
  Cloud, l'endpoint compatibile OpenAI, Claude API, Kira Local (anteprima) e
  OpenRouter con chiave propria** fanno inferenza mentre Kira gestisce un
  piccolo ciclo di strumenti proprio: il modello chiede uno strumento, il servizio valida la
  richiesta, la esegue e restituisce il risultato. OpenAI diretto usa un gestore
  OAuth del servizio e un trasporto Responses HTTP/SSE senza passare da Codex
  App Server; DeepSeek Account usa l'accesso con il tuo account DeepSeek
  (oppure un'istanza DeeperSeeker con chiave API); DeepSeek Web riusa una
  sessione web e risolve la sfida proof-of-work con un modulo WebAssembly
  eseguito in wasmtime; Google Cloud usa `gcloud` ADC, una chiave Gemini API o
  un Service Account JSON verso Vertex AI / Gemini API; Kira Cloud usa il token di collegamento del dispositivo
  ottenuto con l'accesso all'account Kira e legge dal servizio il catalogo
  (con la stima di consumo di ogni modello, `usage_estimate`) e la quota del
  mese in percentuale con Kira Eco di oggi (oggetto `quota`; un servizio senza
  quota manda ancora prezzi e credito, e Kira li mostra come prima). L'app
  dichiara di saper mostrare la quota con `X-Kira-Features: quota`; dopo ogni
  risposta il servizio riporta la parte di quota usata (`usage.quota`
  nell'ultimo pezzo dello streaming, intestazioni `X-Kira-Quota-*` per le
  voci), che Kira somma per la chat e usa per aggiornare la riga sotto il
  campo. I rifiuti della quota (`quota_exhausted`, `eco_daily_exhausted`,
  `quota_daily_protection`) arrivano all'interfaccia in `outcome.error_code`
  e aprono l'avviso corrispondente. L'endpoint compatibile OpenAI
  (`backends/openai_endpoint.py`) parla Chat Completions con un server già
  avviato (locale, in rete o remoto: llama-server, LM Studio, Jan, vLLM), con
  `http://` solo sul computer e nelle reti private e `https://` altrove: Kira
  legge i modelli da `/v1/models` e la finestra di contesto da `/props` o `max_model_len`.
  Claude API (`backends/claude_api.py`) usa la libreria `anthropic`, caricata
  solo quando serve, con la chiave salvata in Kira oppure `ANTHROPIC_API_KEY` o
  `ant auth login`, e tiene la cronologia della chat nella forma a blocchi di
  Claude, solo aggiungendo (`backends/claude_history.py`). Kira Local
  (anteprima) (`backends/kira_local.py`, motore in `kira/local_engine/`)
  scarica la versione fissata di llama.cpp nel profilo di Kira, ne controlla
  le impronte SHA-256 prima del primo avvio e possiede al massimo un processo
  llama-server su `127.0.0.1`, con una chiave nuova a ogni avvio e legato alla
  vita del servizio; usa i modelli che Ollama tiene sul disco e Kira Tune ne
  sceglie la divisione tra GPU e RAM. OpenRouter con chiave propria usa la tua
  chiave API (`sk-or-v1-...`) verso l'endpoint unificato
  `/api/v1/chat/completions` con adattamento dinamico al catalogo
  `/api/v1/models`. I file delle credenziali sono
  configurazione privata e non entrano nelle esportazioni.
- **Codex e Claude Code** possiedono i propri strumenti nativi. Kira osserva le
  loro notifiche (una sola volta: una notifica osservata non viene mai rieseguita
  da Kira) e offre in aggiunta i propri strumenti `kira` attraverso MCP.

Il browser isolato gira in un **worker separato**: un Chromium con interfaccia
grafica su un display Xvfb privato, posseduto dal servizio (su Windows nativo,
dove Xvfb non esiste, un Chromium senza finestra). Né l'interfaccia né i
provider parlano direttamente con Chromium; ogni azione passa dal servizio.

## Proprietà durevole e recupero

Il modello dei dati segue una gerarchia semplice:

- Un **progetto** possiede la sua cartella, le istruzioni, il permesso e la
  memoria.
- Una **chat** (sessione ordinaria) ha un nome, appartiene a un solo progetto e
  conserva il proprio riferimento al provider e la propria cronologia. Cambiare
  provider nella stessa chat ritira la generazione corrente del provider e ne
  apre una nuova senza riferimento nativo: un identificatore di thread nativo
  non viene mai trasferito da un provider all'altro.
- Una **esecuzione** (run) possiede gli eventi sequenziati e le prove reali di
  strumenti e artefatti.

`run.start` porta con sé un identificatore di richiesta durevole. Il servizio
verifica permesso e lavoro attivo, salva stato ed eventi **prima** di pubblicarli
agli abbonati e, se riceve di nuovo la stessa richiesta, restituisce la stessa
esecuzione invece di crearne un'altra. Le istantanee includono dei cursori;
replay e sottoscrizione dal vivo sono deduplicati dalla coppia `(run_id, seq)`.

Vale una regola di ammissione: **una sola esecuzione ordinaria attiva per
progetto**. I Team prenotano le radici che si sovrappongono: i lettori vengono
schedulati in parallelo, gli scrittori restano esclusivi finché il provider non
ha completato la pulizia.

Dopo un riavvio del servizio il lavoro non terminato viene **interrotto, non
ripetuto**. Una pulizia che non ha registrato l'identità di alcun processo non è
verificabile prima di un riavvio del sistema: resta in sospeso fino al riavvio
del computer, poi il successivo avvio la rilascia. Una cancellazione richiesta è
distinta da una cancellazione confermata, e l'interfaccia le mostra in modo
diverso. Un esito positivo riportato dal provider non è una verifica
indipendente di ogni affermazione del modello: la chat mostra messaggi e
ricevute degli strumenti, la sezione Attività conserva il riepilogo del ciclo di
vita di ogni esecuzione.

Il servizio possiede anche la coda delle richieste, i metadati di archivio e
diramazione delle chat, gli obiettivi e le identità delle azioni native. Le
richieste in coda conservano sessione e modalità scelte, sono modificabili solo
prima della spedizione e usano identità stabili: un completamento confermato fa
avanzare la coda; errore, cancellazione o riavvio del servizio la mettono in
pausa. Un esito incerto di un'operazione nativa resta registrato e non può
essere ritentato riusando la stessa identità.

Le **indicazioni** (**Invia indicazioni**) puntano a un'esecuzione ordinaria
attiva precisa. L'intenzione viene salvata prima della spedizione al provider;
la presa in carico è distinta dal consumo da parte del modello, e un'indicazione
accettata diventa un messaggio utente durevole. Polling e riconnessione
dell'interfaccia leggono questi record, non creano lavoro sostitutivo.

## Contesto e permessi

Le istruzioni e la memoria mantenute dall'utente sono ispezionabili. Salvo che
il progetto lo disattivi (`share_session_summaries:false`), Kira aggiunge
estratti limitati da al massimo cinque altre chat ordinarie dello stesso
progetto (6000 caratteri aggiuntivi in totale), con il riferimento alla fonte e
l'etichetta di affermazione non verificata; esclude progetti esterni, chat
archiviate, sessioni dei Team e chat con un'altra identità Anima. Il blocco
fornito al modello resta registrato come evento. Questo contesto non rimuove ciò
che un thread persistente del provider ha già ricevuto e non limita i permessi
sul file system degli strumenti.

Il servizio applica i permessi **indipendentemente dall'interfaccia**:

- Gli strumenti file integrati validano che i percorsi stiano dentro il progetto
  (fuori solo con **Accesso completo**) e verificano gli hash attesi prima di
  modificare un file.
- I comandi arbitrari (vettore `argv`, senza shell) richiedono il permesso
  **Host fidato** o **Accesso completo** e agiscono come l'utente: la cartella di
  lavoro non è una sandbox. Con **Host fidato**, per i soli comandi lanciati dal
  servizio, Kira aggiunge su Linux un blocco delle scritture fuori dal progetto
  quando Landlock (o, in sua assenza, Bubblewrap) è disponibile; lettura e rete
  restano quelle dell'utente e senza quei meccanismi, come su Windows, il
  comando gira senza limitazioni. Ogni risultato dichiara il confinamento
  applicato e la ricevuta segnala quando manca. I dettagli sono in
  [Contratti](CONTRATTI.md#confinamento-dei-comandi-eseguiti-dal-servizio).
- I comandi di Codex e lo strumento `Bash` di Claude Code sono eseguiti dal
  runtime del provider: con **Host fidato** non hanno né la sandbox del provider
  né il blocco di Kira.
- Codex riceve una mappatura del permesso di progetto sulla propria policy
  nativa. Dati esterni (testo del progetto, pagine web, risposte di altri agenti)
  non possono allargare la policy scelta; configurazione globale e credenziali
  dei provider non vengono toccate.

Le modalità **Pianifica**, **Revisione** e **Riepiloga** sono proprietà di una
singola esecuzione: restringono la policy effettiva alla sola lettura senza
cambiare il permesso salvato del progetto. Un piano non viene eseguito
automaticamente e un riepilogo leggibile non compatta il contesto nativo: la
compattazione è un'operazione separata ed esplicita del provider. L'obiettivo
attivo di una chat e il testo d'origine limitato di una diramazione copiata sono
contesto ispezionabile; nessuno dei due avvia un ciclo automatico.

La ricerca dei file del progetto e l'anteprima Git girano in **worker limitati**
fuori dal ciclo di eventi del servizio. La ricerca esclude link simbolici,
percorsi sensibili di default e percorsi ignorati. Ogni Git lanciato da Kira
(anteprima delle modifiche, menzioni, blocchi del Canvas, checkpoint) passa da
un solo punto, `domain/safe_git.py`, che disattiva monitor del file system, hook,
filtri, convertitori, diff esterni, pager, verifica delle firme e trasporti,
rifiuta le cartelle che solo sembrano un repository, non applica modifiche e
limita sia l'output del sottoprocesso sia la dimensione della risposta IPC.

## Presentazione e archiviazione

Il Markdown dell'assistente passa da un **renderer limitato** nell'interfaccia.
Il contenuto di strumenti e approvazioni è letterale; script generati, QML e HTML
grezzo non vengono mai valutati e il rendering non scarica immagini; lo stesso
renderer mostra l'anteprima Markdown del Canvas, e il motore QML non raggiunge
la rete, perché carica soltanto risorse locali. I link
espliciti a documenti locali sono validati contro il progetto corrente. Le
anteprime compatte degli strumenti non cambiano il contenuto durevole.
L'inserimento da appunti o da file produce percorsi modificabili; le immagini
importate sono PNG privati e non conferiscono nuovi permessi di esecuzione.

| Posizione predefinita | Contenuto e proprietario |
| --- | --- |
| `~/.config/kira/ui.json` | Preferenze dell'interfaccia, validate e salvate atomicamente (GUI) |
| `~/.config/kira/composer.json` | Bozze limitate, cronologia dei messaggi inviati e identità in sospeso delle richieste della chat (GUI) |
| `~/.local/share/kira/kira.sqlite3` | Progetti, chat, eventi, Team, coda, obiettivi e impostazioni (scrive solo il servizio) |
| `~/.local/share/kira/artifacts/` | Output catturato, con limiti di dimensione (servizio) |
| `~/.local/share/kira/attachments/` | Immagini importate dall'interfaccia |
| `~/.local/share/kira/image-attachments/` | Immagini allegate alle richieste e immagini preparate dall'editor delle immagini (servizio) |
| `~/.local/share/kira/captures/` | Screenshot nativi richiesti esplicitamente |
| `~/.local/share/kira/diagnostics/` | Diagnostica richiesta dall'utente, con filtro dei campi |
| `~/.local/share/kira/exports/` | Esportazioni private troppo grandi per una risposta IPC |
| `~/.local/share/kira/browser-engine/`, `browser-profiles/`, `browser-temporary/` | Chromium scaricato e profili del browser isolato (servizio) |
| `~/.local/state/kira/` | Stato e log del servizio staccato |
| `~/.local/state/kira/souls-ui/`, `research-ui/`, `knowledge-ui/` | Bozze e identità in sospeso di Anima, Ricerca e strumenti di progetto (GUI) |
| `$XDG_RUNTIME_DIR/kira/service.sock` | Socket IPC privato; in mancanza, cade nella cartella di stato |
| Cartella del progetto scelta dall'utente | I file reali del progetto, separati dai dati dell'applicazione |

Le variabili XDG corrispondenti sovrascrivono questi valori. `KIRA_HOME=/percorso/assoluto`
raggruppa `config/`, `data/`, `state/` e `runtime/` sotto una sola cartella
privata; non isola i file dei progetti, le credenziali né i permessi dell'host.
La cartella del socket ha modo `0700` e il socket `0600`, con un lock di processo
a scrittore singolo. Profili e backup: [Installazione](INSTALLAZIONE.md).

## Decisioni architetturali

- **Python e Qt nativi.** Un pacchetto per Ubuntu 24.04 (Python 3.12) e uno
  separato per Ubuntu 26.04 (Python 3.14), entrambi con PySide6 Essentials / Qt
  6.11.2 a versione fissa. Le dipendenze sono incluse nel pacchetto e caricate
  dinamicamente: un'installazione non dipende da un checkout né da `pip`.
- **Autorità del servizio.** Chiudere la finestra non cancella un'esecuzione; i
  protocolli dei provider vivono sotto l'interfaccia; il commit su SQLite precede
  sempre la notifica agli abbonati.
- **Kira vicino all'orologio.** La GUI è una `QApplication` con un'icona
  nell'area di notifica (`QSystemTrayIcon`): chiudere la finestra la nasconde, e
  una sola finestra per profilo risponde ai nuovi avvii tramite un
  `QLocalServer`. L'icona legge `service.activity` (ogni 3 secondi a finestra
  nascosta, ogni 15 a finestra aperta) per lo stato, il pallino e gli avvisi.
  **Esci da Kira** arresta il servizio con limiti di tempo da entrambi i lati,
  così l'uscita non resta mai appesa (vedi [Contratti](CONTRATTI.md#finestra-unica-e-arresto)).
- **Rendering prudente su WSLg.** Lo scene graph software è il default per
  evitare errori di avvio EGL/Zink osservati su WSLg; una scelta esplicita del
  renderer e i default del Linux nativo sono rispettati. L'uso della GPU per
  l'inferenza è indipendente.
- **Identità della cache QML.** Il QML pacchettizzato seleziona la cache con una
  chiave di contenuto, così i timestamp riproducibili del pacchetto non riusano
  una cache incompatibile; le sovrascritture esplicite vincono e le variabili
  d'ambiente temporanee terminano dopo il primo caricamento.
- **Prove limitate e veritiere.** Metadati, replay, IPC e output hanno limiti
  espliciti; i dati d'origine e di esportazione sono distinti dalle anteprime.
  Un consumo sconosciuto resta sconosciuto e la redazione dei segreti non è una
  garanzia universale.
- **Sorgente e dati separati.** Sorgente, test e packaging stanno nel
  repository; i profili utente stanno fuori dall'albero dei sorgenti, e i
  riferimenti agli allegati restano validi quando un profilo viene spostato.
- **Aggiornamento del database.** Una versione più recente aggiorna il database
  automaticamente dopo un backup coerente; una più vecchia non apre un database
  più nuovo. Gli script dei pacchetti non fermano lavoro attivo né rimuovono
  dati utente.

## Integrazione dell'assistente

L'assistente ordinario ha un'**identità operativa** posseduta dal servizio e un
manifesto di runtime ispezionabile. Il provider scelto resta esplicito. Il testo
del progetto e i rapporti dei compagni di Team sono dati: non possono alterare
il contratto operativo né selezionare un'altra identità di esecuzione tramite gli
argomenti di uno strumento.

I thread nativi di Codex ricevono gli strumenti `kira` (e, con un obiettivo
autonomo, quelli dell'obiettivo) tramite un **ponte MCP temporaneo**: un
descrittore privato con un segreto casuale e un relay su socket Unix dello
stesso utente (su Windows una porta TCP su `127.0.0.1`), legati a quel
`RunContext`; il relay accetta solo le richieste che presentano quel segreto. Solo gli strumenti Kira registrati ricevono l'approvazione
esplicita per thread; gli altri strumenti, la sandbox e le impostazioni
dell'account mantengono le loro policy. Il relay non espone una superficie RPC
generica verso il servizio e il suo bootstrap installato è ancorato alla
posizione fidata del pacchetto. Claude Code riceve gli strumenti di Kira da un
**server MCP interno** avviato dall'adapter dentro il processo del servizio,
con i nomi `mcp__kira__<strumento>` visibili nelle ricevute.

Quando l'assistente delega un lavoro a un Team, il servizio salva atomicamente
l'intenzione di delega, il risultato della chiamata e l'evento d'origine, e
passa l'ammissione del progetto allo scheduler dei Team solo dopo la chiusura e
la pulizia del turno d'origine. I progressi del Team vengono raggruppati e
riportati nella trascrizione d'origine come record del servizio, senza un turno
extra implicito del modello. L'intenzione di un messaggio cattura il
destinatario prima della spedizione, così una presa in carico persa non può
rispedirlo a un Team diverso. Al riavvio il servizio riconcilia lo stato
durevole e richiede una continuazione esplicita per il lavoro incompiuto o
incerto.

## Browser e Computer come attore del servizio

Il browser isolato e il **Computer di Kira** sono un unico attore posseduto dal
servizio (`service/web.py`), che coordina il worker Chromium e il worker che
osserva e agisce sullo schermo. Ogni strumento del modello (`browser.search`,
`browser.navigate`, `computer.observe`, `computer.act`…) passa dal servizio, che
verifica permesso del progetto, modalità e consenso della chat, registra
l'azione come evento e restituisce al modello un risultato limitato. Il
consenso può essere revocato mentre il browser è aperto; una richiesta in
attesa di approvazione conserva la propria identità. Anche il passaggio di
controllo tra utente e Kira (**Prendi il controllo**, **Restituisci a Kira**) è
uno stato del servizio, non dell'interfaccia. Dettagli d'uso e limiti sono in
[Browser e Computer](BROWSER_E_COMPUTER.md).
