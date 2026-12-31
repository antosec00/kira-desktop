# Provider e modelli

Kira non è un modello: è l'applicazione che dialoga con il modello che scegli tu.
Questa guida spiega come collegare ogni provider supportato, chi esegue gli
strumenti in ciascun caso, come viene gestito il contesto, quali limiti esistono
e come leggere **Uso e risorse**. È scritta per chi vuole usare Kira con il
proprio account o con un server locale e capire che cosa succede davvero dietro
a ogni risposta.

## Panoramica

| Provider | Come si collega | Chi esegue gli strumenti | Browser isolato e Computer di Kira | Immagini allegate | Team | Obiettivi autonomi | Ricerca (proposte dal modello) | Riepilogo del ragionamento |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Ollama** | Server Ollama già installato; endpoint in **Impostazioni → Connessioni → Endpoint Ollama** | Kira | Sì (strumenti verificati al primo uso; screenshot solo con modello che accetta immagini); no Computer senza visione | No (solo percorsi come testo) | Sì | Sì | Sì | No |
| **Codex** | Codex installato a parte; **Modelli → Codex → Accedi con Codex** | Il provider (strumenti nativi di Codex, osservati da Kira) più gli strumenti Kira via MCP | Sì | Sì (fino a 4 PNG) | Sì | Sì | Sì | Sì |
| **OpenAI diretto · ChatGPT** | **Continua con ChatGPT** in **Modelli → OpenAI · ChatGPT** | Kira | Sì | Sì (fino a 4 PNG/JPEG/WebP/GIF statica) | Sì | Sì | Sì | Sì |
| **OpenAI API** | **Modelli → OpenAI API** con la chiave del progetto o `OPENAI_API_KEY` | Kira | Sì, Computer con visione | Fino a 4 con modelli compatibili | Sì | Sì | Sì | Se il modello lo fornisce |
| **Google Cloud · Vertex AI** | **Modelli → Google Cloud → Aggiungi / Cambia account Google** (OAuth2 PKCE isolato), `gcloud` ADC di sistema in sola lettura o API Key | Kira | Sì | Sì (PNG/JPEG/WebP/GIF) | Sì | Sì | Sì | Sì |
| **Kira Cloud** | **Modelli → Kira Cloud → Accedi o registrati nel browser**: l'accesso si conferma nel browser, senza chiavi API | Kira | Sì (Computer con visione per i modelli che accettano immagini) | Sì, con i modelli che accettano immagini | Sì | Sì | Sì | Sì (per i modelli con ragionamento) |
| **Endpoint compatibile OpenAI** | Server locale già avviato (llama-server, LM Studio, Jan, vLLM); indirizzo e chiave facoltativa in **Impostazioni → Connessioni → Endpoint compatibile OpenAI** | Kira | Sì (strumenti verificati al primo uso; Computer solo se il server dichiara la visione) | No | No | Sì | Sì | Sì (se il server invia `reasoning_content`) |
| **Claude API** | Spento di serie: **Impostazioni → Connessioni → Claude API**. Chiave API salvata in Kira (`0600`), oppure `ANTHROPIC_API_KEY` o `ant auth login` | Kira | Sì (Computer con visione) | Sì, con i modelli che accettano immagini | No | Sì | Sì | Sì |
| **Kira Local** (anteprima) | Spento di serie: **Impostazioni → Connessioni → Kira Local (anteprima)**. Usa i modelli già scaricati con Ollama; il motore llama.cpp lo scarica Kira al primo messaggio | Kira | Sì (strumenti verificati al primo uso) | Solo se il modello ha il proiettore delle immagini | No | Sì | Sì | Sì (se il modello invia `reasoning_content`) |
| **DeepSeek Account** (sperimentale) | **Modelli → DeepSeek API → Accedi con DeepSeek**, oppure **Usa DeeperSeeker** | Kira | Sì | Sì, solo modelli con visione | Sì | Sì | Sì | No |
| **DeepSeek Web** (sperimentale) | `userToken` della sessione web incollato nel pannello **DeepSeek Web · accesso diretto** | Kira (protocollo testuale) | Browser sì, Computer no | Sì (DeepSeek V4 Flash web, DeepSeek Reasoner web) | No | No | Sì | Sì, con DeepSeek Reasoner (web) |
| **Claude Code · uso personale** (sperimentale) | Extra `claude-code` dal sorgente; accesso già fatto in Claude Code | Il provider (strumenti integrati di Claude Code) più gli strumenti Kira via MCP | Sì | Sì (fino a 4 PNG) | No | Sì | Sì | No |
| **OpenRouter con chiave propria** | **Modelli → OpenRouter con chiave propria → Chiave API OpenRouter** (`sk-or-v1-...` nel profilo locale `0600`) o variabile `OPENROUTER_API_KEY` | Kira | Sì (Computer con visione per i modelli multimodali) | Sì, con i modelli che dichiarano input `image` nel catalogo `/api/v1/models` | Sì | Sì | Sì | Sì (per i modelli con `reasoning` / `thinking`) |

La colonna «Chi esegue gli strumenti» è la differenza più importante tra i
provider. Con Ollama, l'endpoint compatibile OpenAI, Kira Local, OpenAI diretto, OpenAI API, Google
Cloud · Vertex AI, Kira Cloud, Claude API, DeepSeek e OpenRouter con chiave propria il modello *chiede* a Kira di
leggere un file, lanciare un comando o aprire una pagina, e Kira esegue
l'operazione applicando permessi, modalità e approvazioni del progetto. Con
Codex e Claude Code le operazioni sui file e i comandi sono eseguiti dal runtime
del provider; Kira li osserva, li registra come ricevute nella chat e li
vincola ai permessi del progetto tramite la sandbox o i filtri del provider.
Con **Host fidato** e **Accesso completo** i comandi di questi due provider non
hanno alcuna sandbox: che cosa viene limitato, e che cosa no, è descritto in
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#che-cosa-limita-davvero-host-fidato).

## Principi comuni a tutti i provider

**Il modello lo scegli tu, per ogni chat.** Apri **Modelli** (*Hub Provider e
Modelli*, raggiungibile anche dal chip del modello sotto il campo di scrittura,
che apre **Provider, modello e ragionamento**). I provider sono una fila di
pulsanti; ogni modello è una scheda con identificativo, strumenti dichiarati,
dimensione o finestra di contesto quando nota e livelli di ragionamento
disponibili. **Usa modello** lo seleziona per la chat corrente.

**Nelle installazioni nuove tutti i provider partono spenti.** Al primo avvio
Kira apre **Benvenuto in Kira**: un controllo solo locale del computer (scheda
video, memoria, modelli di Ollama sul disco), tre provider consigliati da
accendere con un clic e tutti gli altri con un interruttore (vedi la [Guida
utente](GUIDA_UTENTE.md#scegliere-i-provider-al-primo-avvio)). Finché non ne
accendi uno, Kira non contatta nessun provider. Chi aggiorna da una versione
precedente non vede questa finestra e trova accesi gli stessi provider di prima.
La finestra si riapre in ogni momento da **Aiuto → Scegli i provider…**.

**Accendere o spegnere i singoli provider.** Nella barra di stato di ciascun
provider in **Modelli** è presente il pulsante **Disattiva provider** / **Attiva
provider**: è il posto dove accendere o spegnere qualunque provider, anche dopo
il primo avvio. Per l'endpoint compatibile OpenAI, Claude API e Kira Local lo
stesso interruttore è anche in **Impostazioni → Connessioni**. Quando spegni un
provider:
- Kira non lo contatta più: niente catalogo, stato, account, saldo, server
  locali o programmi (Codex, Claude Code, llama-server), né all'avvio né in
  sottofondo;
- il servizio rifiuta di usarlo (`PROVIDER_DISABLED`) da chat, Team, Attività,
  pianificazioni, cambio di provider in una chat, MCP e riga di comando;
- il suo pulsante in **Modelli** mostra `· Off` in semitrasparenza e nasconde i
  pannelli di configurazione e le schede dei modelli;
- scompare dai selettori del compositore e dell'editor Team;
- accessi e chiavi salvati restano dove sono: riaccendendolo ritrovi tutto.

Puoi spegnere anche l'ultimo provider acceso: il campo di scrittura allora non
invia e mostra **Scegli i provider**. Un provider con un lavoro in corso si
spegne quando quel lavoro finisce. La scelta è un'impostazione del servizio
(`<provider>_enabled`), non dell'interfaccia.

**Lo stato del provider è un punto colorato** sotto la fila dei pulsanti:

| Colore | Significato |
| --- | --- |
| Verde | Collegato, catalogo disponibile |
| Ambra | Da collegare, oppure collegato ma senza modelli |
| Rosso | Non disponibile (server non raggiungibile, eseguibile mancante, accesso scaduto) |
| Grigio | Provider disattivato dall'utente o verifica iniziale in corso |

**Un modello elencato non è un diritto d'uso.** Il catalogo dice che cosa il
provider espone al tuo account o al tuo server; solo una risposta completata
conferma che quel modello è davvero utilizzabile con i tuoi permessi e il tuo
piano. Vale per i programmi di accesso speciali, per i modelli con visione e
per i livelli di ragionamento.

**Kira non cambia modello, account o provider da sola, con due eccezioni
dichiarate.** Se una richiesta viene rifiutata per autenticazione, quota,
politica dell'account o modello non disponibile, l'errore resta visibile e la
chat mantiene la configurazione che hai scelto: non viene selezionato un
modello alternativo, non viene usata una chiave API a pagamento, non viene
cambiato il livello di fatturazione. Le due eccezioni valgono per la singola
richiesta, sono segnalate da un **AVVISO** nella chat e non modificano il
modello selezionato per la chat:

- **OpenRouter, modelli gratuiti** (`:free` e `openrouter/free`): quando il
  modello gratuito scelto è saturo o non risponde, Kira completa la richiesta
  con un altro modello gratuito (vedi
  [Protezione anti-stallo e fallback automatico](#protezione-anti-stallo-e-fallback-automatico-per-i-modelli-free)).
- **Google Cloud · Vertex AI**: Kira alterna gli account Google collegati che
  non hai escluso e, con l'impostazione predefinita, quando la quota è esaurita
  o il modello non risponde può completare la richiesta con un modello Gemini
  inferiore, che Google fattura con le proprie tariffe. Il cambio di modello si
  disattiva dal pannello del provider (vedi
  [Pool di account e continuità del modello](#pool-di-account-e-continuità-del-modello)).

**Le credenziali restano nel flusso ufficiale del provider.** Kira non legge
cookie del browser, non importa file di autenticazione di altre applicazioni e
non copia token nel database, negli eventi, negli export o nella diagnostica.
Quando esiste un accesso gestito da Kira (ChatGPT, OpenAI API, Google Cloud, Kira Cloud,
DeepSeek Account, DeepSeek Web, la chiave facoltativa dell'endpoint compatibile
OpenAI, OpenRouter con chiave propria), le credenziali vivono in file privati del profilo Kira
(`0600`), separati dai dati della conversazione.


**Dati del provider** mostra il JSON grezzo restituito dal catalogo, chiuso
finché non lo apri. Nessun valore viene inventato: ciò che il provider non
dichiara (dimensione, finestra di contesto, supporto immagini) resta
sconosciuto anche nella scheda del modello.

**Le impostazioni condivise** si trovano in **Impostazioni → Connessioni**:
**Timeout strumenti (secondi)**, **Limite turni strumenti (0 = illimitati)** e
**Output massimo per esecuzione** valgono per tutti i provider e si applicano con
**Salva impostazioni**. Mentre c'è lavoro in corso, connessioni e limiti non sono
modificabili; le preferenze dell'interfaccia sì.

## Ollama

Ollama è il provider per i modelli locali (o su un server tuo). Kira si collega
all'API nativa di Ollama e gestisce in proprio l'intero ciclo degli strumenti.

### Collegamento

Serve un server Ollama già avviato con almeno un modello installato. Kira non
installa Ollama, non scarica modelli e non scarica pesi: se il catalogo è vuoto,
il punto resta ambra finché non installi un modello con gli strumenti di Ollama.

L'endpoint predefinito è `http://127.0.0.1:11434` e si riferisce al sistema in
cui gira il servizio Kira. Per usare un server su un'altra macchina scrivi
l'indirizzo completo (HTTP o HTTPS) in **Impostazioni → Connessioni → Endpoint
Ollama** e premi **Salva impostazioni**. Tieni presente che un endpoint remoto
riceve tutto il contesto della chat (file letti, memoria del progetto,
screenshot). Un indirizzo con credenziali incorporate (`http://utente:password@…`)
viene rifiutato. Kira non cambia mai endpoint da sola.

Dopo ogni richiesta Kira chiede a Ollama di tenere il modello in memoria per 10
minuti, così una pausa tra un messaggio e l'altro non costringe a ricaricarlo.
Per tutto quel tempo il modello occupa RAM e memoria della scheda video: su un
computer con poca memoria conviene un valore più basso.
Il valore si cambia in **Impostazioni → Connessioni → Modello Ollama in memoria
dopo l'uso**; con 0 Kira non lo invia e vale l'impostazione del server Ollama
(`OLLAMA_KEEP_ALIVE`).

Se il server Ollama non riconosce il formato di un modello (tokenizer o
architettura sconosciuti), l'errore della chat indica la versione di Ollama
installata e chiede di aggiornarla: i modelli più recenti richiedono spesso una
versione di Ollama altrettanto recente.

Per usare il browser isolato di Kira anche con Ollama, installa una volta il
motore con:

```sh
kira-desktop browser-install
```

### Strumenti: verifica al primo uso

Il catalogo di Ollama dichiara se un modello «supporta gli strumenti», ma la
dichiarazione non basta. La prima volta che una chat chiede strumenti a un
modello, Kira esegue una breve verifica senza effetti: chiede al modello di
restituire un valore casuale tramite una chiamata di funzione e controlla che
la risposta sia una chiamata valida con quel valore esatto. L'esito vale per
quel modello su quell'endpoint finché il servizio resta in esecuzione; la
verifica si ripete se il modello viene aggiornato o cambia l'impostazione di
ragionamento della chat. Se riesce, gli strumenti vengono attivati; se il
modello risponde senza la chiamata attesa, resta disponibile per la sola
conversazione e la chat lo segnala con l'avviso
`Chat-only mode: tool capability was not verified`. Un errore di connessione
durante la verifica interrompe il turno con il suo messaggio, e la verifica si
ripete al turno successivo. L'esito resta tra gli eventi registrati
dell'esecuzione.

Nella pagina **Modelli** la scheda del modello mostra **Strumenti verificati**
quando la verifica è già riuscita per quel modello su quell'endpoint da quando
il servizio è in esecuzione; un modello aggiornato torna a **Supporto strumenti
dichiarato · verifica al primo uso** finché non viene verificato di nuovo. La
pagina legge solo gli esiti registrati e non esegue verifiche. Verifica e
scheda funzionano allo stesso modo con DeepSeek Account, che usa questo ciclo di
strumenti.

In una nuova chat **Strumenti** è attivo quando il modello dichiara il supporto
agli strumenti; puoi spegnerlo prima di inviare il primo messaggio.

Con gli strumenti verificati e **Strumenti** attivo nella chat, il modello riceve
gli strumenti Kira consentiti dal contesto: file e comandi secondo i permessi del
progetto, cronologia e domande persistenti, operazioni dell'assistente e del
Team, Ricerca, Conoscenza, strumenti del progetto, obiettivi, browser e Computer.
Ogni chiamata passa comunque dalle verifiche di permesso, modalità e approvazione
del servizio Kira; una scrittura richiede l'hash del file atteso e i comandi
usano argomenti espliciti, senza interpretazione da shell.

Con **Strumenti** disattivato, Ollama riceve soltanto gli strumenti del browser e
del Computer, se abilitati per la chat. I tool testuali del browser richiedono la
verifica appena descritta; screenshot, **Computer di Kira** e il controllo visivo
richiedono inoltre che il modello dichiari il supporto alle immagini. Le
schermate vengono inviate nel messaggio al modello e non vengono salvate negli
eventi della chat. Un modello senza visione non ha accesso al Computer di Kira.

Le immagini allegate dall'utente non vengono inviate a Ollama: il modello riceve
solo il percorso come testo.

### Come Kira istruisce il modello

Quando gli strumenti sono disponibili, Kira aggiunge istruzioni specifiche per
Ollama: eseguire il passo successivo con uno strumento invece di limitarsi ad
annunciarlo, e continuare dopo i risultati fino al completamento o a un blocco
concreto. Questo migliora il comportamento dei modelli locali ma non può
forzarli: la chiamata resta una decisione del modello. Un testo che dice «ho
eseguito il comando» senza una ricevuta corrispondente non è un'esecuzione.

Se il modello può scrivere file, Kira gli chiede anche di scrivere i contenuti
lunghi **a pezzi**: `write_file` sostituisce un file intero, quindi ogni chiamata
deve restare breve (circa 300 righe al massimo) e un programma grande va
diviso in più file, prima uno scheletro (per esempio `index.html` che carica
`style.css` e `game.js`) e poi ogni parte con la sua chiamata. Vale anche per
Kira Local e per l'endpoint compatibile OpenAI. Se un modello scrive comunque
un file enorme in una chiamata sola, conviene chiederglielo esplicitamente:
«scrivi il gioco in più file, uno alla volta».

### Contesto, finestra e ragionamento interno

Una chat con Ollama ha un contesto gestito da Kira, come DeepSeek Account. Senza
di esso Ollama riceverebbe tutta la cronologia e, oltre la finestra del modello,
taglierebbe l'inizio della richiesta senza avvisare. Kira invece prepara ogni
richiesta sotto una soglia della finestra effettiva e, quando la richiesta
successiva la supererebbe, compatta **prima** di inviarla, mai durante una
risposta. La soglia si sceglie in **Impostazioni → Connessioni → Soglia di
compattazione dei modelli locali**: di serie è il **75%** della finestra (si può
scegliere dal 50% al 95%); il resto lascia spazio alla risposta e al risultato
di uno strumento, e copre l'errore della stima prima della prima misura. La
stessa soglia vale per l'[endpoint compatibile OpenAI](#endpoint-compatibile-openai).
L'interruttore **Compatta le chat dei modelli locali prima di riempire il
contesto** spegne la compattazione: una chat Ollama riceve allora una finestra
recente e limitata della cronologia.

La finestra effettiva è, nell'ordine:

1. il **Contesto richiesto** della chat (`num_ctx`), limitato alla lunghezza per
   cui il modello è addestrato;
2. con il valore predefinito, il contesto con cui Ollama ha caricato il modello
   (`/api/ps`);
3. il parametro `num_ctx` del modello (Modelfile);
4. se il modello non è caricato, Kira lo fa caricare a Ollama (lo farebbe
   comunque la richiesta) e legge di nuovo il contesto caricato;
5. se nessuna di queste fonti risponde, **4.096 token**, il valore di serie di
   Ollama sulle GPU sotto i 24 GiB, dichiarato come «presunto» nel pannello
   **Contesto e memoria**.

La compattazione procede a livelli, dal meno costoso:

1. accorcia i vecchi risultati degli strumenti (inizio e fine restano), sia nei
   turni precedenti sia nei giri di strumenti della richiesta in corso, tranne i
   più recenti;
2. sostituisce i turni più vecchi con un riassunto strutturato scritto dal
   modello locale, con memoria e fonti (`h:…`) controllate; se un modello
   piccolo non restituisce un JSON valido, Kira ripiega su un riassunto
   senza modello che conserva le richieste e le correzioni dell'utente e lo
   segnala nella chat;
3. se ancora non basta, i giri di strumenti più vecchi della richiesta in corso
   diventano una riga ciascuno, e alla fine solo l'ultimo risultato resta
   intero.

Le istruzioni, il contesto del progetto, le **Note importanti della chat**,
l'obiettivo e l'ultimo turno completo non vengono mai compattati. La cronologia
originale resta sempre nell'archivio della chat: un modello con strumenti
verificati la recupera con gli strumenti di cronologia e Conoscenza. Se una
richiesta non entra nella soglia nemmeno dopo la compattazione, o se Ollama
conta un prompt al limite della finestra, la chat lo dice invece di lasciare
che Ollama tagli in silenzio. Per tarare la stima Kira usa il conteggio dei
token restituito da Ollama (`prompt_eval_count`), ignorando i conteggi ridotti
dalla cache di Ollama. Il pannello **Contesto e memoria** mostra finestra,
soglia, fonte della finestra, numero e metodo delle compattazioni, e offre
**Compatta ora**. Quando una chat lunga passa al contesto gestito da Kira (per
esempio riattivando la compattazione), i turni vecchi vengono accorciati senza
chiamare il modello, per non rallentare l'avvio.

Nel pannello di lavoro, scheda **Sessione**, trovi due opzioni che si salvano
nella chat:

- **Contesto richiesto**: il valore predefinito del modello oppure **32K**,
  **128K** e **256K**. È una richiesta, non una garanzia: finestre maggiori
  consumano più memoria e possono rallentare o impedire il caricamento del
  modello. Dopo averla cambiata, controlla in **Uso e risorse** il contesto
  effettivamente caricato e la memoria usata da Ollama.
- **Ragionamento interno del modello**: predefinito, disattivato o attivato.
  Con Ollama 0.34.3 o successivo, quando il modello elenca i propri controlli in
  `/api/show` (per esempio `low`, `high`, `max`), il menu offre esattamente
  quelli. Kira non mostra né salva il testo del ragionamento interno; resta nello scambio
  in memoria del turno e viene rimosso dai messaggi conservati.

### Risposte lunghe: attesa, avanzamento e tetto

Un modello locale può lavorare a lungo su una sola risposta: leggere una
cronologia lunga, ragionare per migliaia di token e poi scrivere una chiamata a
uno strumento lunga quanto un file intero. Ollama trasmette il ragionamento
mentre il modello lo scrive, ma una chiamata a uno strumento **solo quando è
finita**: intanto la connessione resta muta anche per molti minuti, con il
modello al lavoro. Per Ollama, Kira Local e l'endpoint compatibile OpenAI su
questo computer o in rete privata:

- **Attesa massima senza dati**: in **Impostazioni → Connessioni e limiti degli
  strumenti → Attesa massima senza dati da un modello locale** (di serie **30
  minuti**, da 0 a 1440; **0 = nessun limite**). Conta il tempo tra un dato e il
  successivo, non la durata del turno, e comprende la lettura del prompt prima
  del primo token. **Ferma** resta sempre disponibile.
- **Avanzamento nella riga di stato** della chat, sopra il campo di scrittura:
  «Il modello sta leggendo la richiesta · 2 min» prima del primo token;
  «Il modello sta ragionando · 12.034 token · 11 min» mentre ragiona (il testo
  del ragionamento resta nascosto, si contano solo i pezzi che arrivano);
  con llama-server, che trasmette le chiamate mentre vengono scritte, «Il
  modello sta scrivendo con write_file (index.html) · 12.345 caratteri»; dopo un
  minuto senza dati, «Il modello sta scrivendo senza mandare testo · 3 min (con
  Ollama succede mentre prepara una chiamata a uno strumento)». L'avanzamento
  non aggiunge righe alla conversazione.
- **Lunghezza massima di una risposta**: in **Impostazioni → Connessioni e
  limiti degli strumenti** (di serie **32.768 token**, ragionamento compreso, da
  1.024 a 1.048.576). Kira la invia come `num_predict` a Ollama e come
  `max_tokens` a llama-server. Con l'endpoint compatibile vale il più piccolo tra
  il tetto e un quarto della finestra dichiarata dal server, perché alcuni server
  rifiutano richieste che non ci starebbero; llama-server di Kira Local riceve il
  tetto intero e, se il contesto si riempie prima, si ferma da solo. Non fa
  ricaricare il modello e non tocca la cache del prompt né la compattazione.

Se l'attesa supera il limite, il turno si interrompe con `LOCAL_MODEL_SILENT` e
la scheda dell'errore spiega il caso probabile: se nessun token era ancora
arrivato, una lettura del prompt troppo lunga (alza il limite, scegli un
contesto più piccolo o inizia una nuova chat); se il modello aveva già
cominciato a rispondere con Ollama, una chiamata a uno strumento molto lunga,
che Ollama trasmette solo alla fine (chiedi di scrivere i file a pezzi, usa
[Kira Local](#kira-local-anteprima) o alza il limite). Se la risposta raggiunge
il tetto, il turno si interrompe con `LOCAL_OUTPUT_CAP` invece di troncare in
silenzio: la chat lo dice, e una chiamata a uno strumento rimasta a metà non
viene eseguita. Conviene chiedere il lavoro in passi più piccoli o alzare il
tetto.

### Recupero dall'errore «No user query found in messages»

Alcuni template di modelli locali rifiutano una richiesta in cui l'ultimo
messaggio è un risultato di strumento, rispondendo con l'errore
`No user query found in messages`. Quando Kira riconosce esattamente questo
errore dopo un risultato di strumento, ripete una volta la richiesta come
continuazione esplicita, mantenendo nel contesto i risultati già ottenuti senza
rieseguire nulla. Il recupero vale per un solo tentativo per esecuzione e non si
applica ad altri errori del server.

### Limiti e protezioni

- Tre richieste di strumento identiche consecutive, con lo stesso risultato,
  fermano il turno con un motivo esplicito di mancato progresso. Il confronto
  ignora gli identificativi che Ollama assegna a ogni chiamata.
- **Limite turni strumenti** in **Impostazioni → Connessioni** (`max_tool_rounds`)
  fissa il numero massimo di cicli strumento per richiesta; 0 significa
  illimitati.
- Le dimensioni dell'output di comandi e file seguono **Output massimo per
  esecuzione**; i comandi seguono **Timeout strumenti**.
- Se una cronologia interrotta contiene una richiesta di strumento senza
  risultato registrato, il turno successivo riceve un esito `UNKNOWN_OUTCOME` e
  l'istruzione di ispezionare lo stato attuale: Kira non ripete mai un effetto
  incerto.
- I cataloghi molto grandi o i proxy che comprimono le risposte possono essere
  rifiutati (Kira richiede risposte non compresse e limita la dimensione dei
  metadati); l'errore è visibile e nessun endpoint viene cambiato.
- Un errore restituito da Ollama riporta, insieme al codice HTTP, il testo del
  server, per esempio quando il modello richiede più memoria di sistema di quella
  disponibile.

**Ferma** chiude il flusso verso Ollama e cancella il lavoro locale avviato da
Kira; non garantisce che il server smetta subito di generare.

### Diramazione, coda e modalità

Ollama usa la stessa coda, lo stesso archivio e gli stessi obiettivi di chat
degli altri provider. **Pianifica**, **Revisione** e **Riepiloga** riducono i
permessi locali alla sola lettura per quella richiesta; non esiste una modalità
nativa del provider. **Continua da qui** crea un nuovo ramo copiando il contesto
testuale leggibile entro limiti dichiarati; non clona un processo Ollama e non
annulla modifiche già fatte ai file. Le indicazioni inviate durante il lavoro
vengono aggiunte alla prossima richiesta al modello, dopo la risposta o lo
strumento già in corso.

Ollama non fornisce un riepilogo pubblico del ragionamento: il pannello
**Riepilogo del ragionamento** lo indica e non mostra il ragionamento interno
grezzo.

## Codex

Codex è l'agente di OpenAI che gira come runtime sul tuo computer. Con questo
provider Kira non esegue gli strumenti: avvia il server applicativo di Codex,
gli passa la richiesta e il contesto del progetto, e osserva ciò che Codex fa.

### Installazione e accesso

Codex va installato separatamente: il pacchetto di Kira non include il runtime
né un account. Per impostazione predefinita Kira cerca il comando `codex` nel
`PATH`. Se non viene trovato (tipico quando Codex è installato con npm o nvm e
l'app viene avviata dal menu o da systemd), scrivi il percorso assoluto
dell'eseguibile in **Impostazioni → Connessioni → Eseguibile Codex**. Per un
percorso assoluto, Kira aggiunge la sua cartella al `PATH` del processo figlio,
così gli involucri npm trovano il proprio interprete Node. Kira non aggiorna e
non sostituisce l'installazione di Codex e non modifica la sua configurazione
globale.

In **Modelli → Codex** premi **Accedi con Codex**: Kira chiede a Codex di avviare
il login ufficiale con l'account ChatGPT e apre il browser. Il processo di
servizio di Codex resta attivo finché il browser completa l'accesso; Kira
riceve solo l'esito (riuscito o fallito) e non legge né conserva i token.
Dopo l'accesso premi **Aggiorna** per caricare il catalogo. La riga dello stato
mostra tipo, piano e, se riportato, il nome del workspace dell'account senza
indirizzo e-mail.

### Strumenti nativi, immagini allegate e ricevute

Codex usa i propri strumenti per leggere e scrivere file ed eseguire comandi.
Kira riceve gli eventi di avvio e completamento di ogni operazione e li mostra
come ricevute nella chat; non li esegue una seconda volta. Un file scritto da
Codex diventa un artefatto solo se Kira riesce a risolverlo dentro il progetto e
a calcolarne l'hash; un file prodotto da un comando nativo può non comparire tra
gli artefatti e va ispezionato con **Apri cartella**. Quando Codex genera
un'immagine con il proprio strumento nativo (`imageGeneration`) e il progetto
consente la scrittura, Kira copia l'immagine generata in `generated_images/`
nella radice del progetto e la registra tra gli artefatti. Le immagini allegate
al messaggio (fino a quattro immagini per richiesta, normalizzate da Kira in PNG
privati) vengono inviate direttamente con il turno corrente a Codex; i turni
precedenti restano gestiti nel thread nativo del provider. Il ragionamento
privato di Codex non entra nella conversazione.

### Permessi: da Kira alla sandbox di Codex

Il permesso del progetto scelto in Kira viene tradotto nella sandbox di Codex a
ogni richiesta:

| Permesso Kira | Sandbox Codex | Effetto |
| --- | --- | --- |
| **Sola lettura** | Profilo di permessi di sola lettura (su Windows e con Codex precedente alla 0.162.1: `read-only`) | Nessuna scrittura, rete disattivata; su Linux con Codex 0.162.1 o successivo i comandi leggono solo il progetto |
| **Scrittura nel progetto** | Profilo di permessi con scrittura nel progetto (su Windows e con Codex precedente alla 0.162.1: `workspace-write`) | Scrittura solo nella radice del progetto, mai in `.git` né `.codex`, rete disattivata, cartelle temporanee escluse; su Linux con Codex 0.162.1 o successivo i comandi leggono solo il progetto |
| **Host fidato** / **Accesso completo** | `danger-full-access` | Comandi eseguiti come il tuo utente, senza contenimento del file system |

Anche con i permessi più bassi Codex esegue comandi: su Windows, e con versioni
di Codex precedenti alla 0.162.1, quei comandi possono leggere tutti i file del
tuo utente. Sotto la chat Kira lo ricorda; i dettagli sono in
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#codex-con-i-permessi-più-bassi).
Con host fidato non c'è alcun contenimento.

Modello, livello di ragionamento, cartella, sandbox e profilo di permessi vengono
controllati prima di ogni turno; non esiste un modello di riserva né un livello di servizio scelto
da Kira. L'ambiente del processo figlio è limitato all'insieme di base previsto
da Codex.

### Approvazioni

Le operazioni ordinarie autorizzate dal permesso del progetto procedono senza
conferme ripetute. Una richiesta di approvazione inattesa non può allargare un
permesso di sola lettura o di scrittura nel progetto. Con host fidato, Kira può
mostrarti le richieste di Codex e accetta solo decisioni su una singola
operazione (accetta, rifiuta, annulla): non installa mai modifiche permanenti
alla politica di comandi o di rete, e rifiuta le richieste di permessi
aggiuntivi. Le domande strutturate di Codex arrivano come **Domande** persistenti
di Kira e non diventano mai un'approvazione né un consenso implicito.

### Pianificazione, indicazioni e diramazione native

- **Pianifica** usa la modalità di collaborazione nativa di Codex, quando il
  runtime la espone; le richieste ordinarie selezionano esplicitamente la
  modalità predefinita, così un piano precedente non resta «appiccicato». Il
  piano finale compare nella chat come risposta formattata. Applicarlo richiede
  una nuova richiesta in **Esegui**.
- **Invia indicazioni** durante un turno usa l'invio nativo al turno attivo.
  Kira registra l'indicazione come messaggio solo dopo la conferma di Codex; la
  conferma significa che il testo è stato consegnato, non che il modello lo ha
  già applicato. Un invio con esito incerto non viene ripetuto e non viene mai
  dirottato a un turno diverso.
- **Continua da qui** crea una diramazione nativa del thread di Codex: il nuovo
  ramo eredita il contesto interno del provider, mentre la cronologia locale di
  Kira riparte dalle nuove richieste (**Apri chat originale** nel banner mostra
  i messaggi precedenti). I punti intermedi richiedono un confine di turno
  registrato dal provider; per chat meno recenti può essere disponibile solo la
  fine. Un obiettivo nativo copiato nel ramo non riparte da solo.

### Riduci il contesto

**Gestisci chat → Riduci il contesto** chiede a Codex di compattare il proprio
thread. Richiede una chat inattiva e una conferma; Kira attende la conferma
effettiva del provider (non basta che la richiesta sia accettata) e conserva
intera la propria cronologia locale. Non viene promessa una quantità di token
risparmiati. Al termine il server applicativo usato per l'operazione viene
chiuso; configurazione e credenziali di Codex non cambiano.

### Obiettivi nativi di Codex

Codex può avere propri obiettivi interni, distinti dagli obiettivi di chat e
dagli obiettivi autonomi di Kira. Se un obiettivo nativo risulta ancora aperto,
Kira può rifiutare la ripresa del thread o **Riduci il contesto**, per evitare
che Codex continui da solo un lavoro non gestito. Kira non mette in pausa, non
completa e non riscrive quell'obiettivo: va risolto in Codex.

### Team e domande

I membri di un Team usano thread Codex indipendenti con lo stesso modello,
ragionamento e permesso del progetto; la delega interna di Codex a sub-agenti è
disattivata, così l'elenco dei membri che vedi in Kira è quello reale. Le
domande strutturate (al massimo tre per richiesta, sei opzioni ciascuna) sono
**Domande** persistenti di Kira: nessun timeout fornisce una risposta
predefinita e una risposta inviata in ritardo non avvia un nuovo turno.

### Interruzione

**Ferma** chiede a Codex di interrompere il turno. Se la conferma non arriva
entro 15 secondi, il turno resta registrato come interrotto con esito
sconosciuto. Riprendere significa inviare un nuovo turno esplicito sul thread
salvato, non ripetere il lavoro interrotto.

### Utilizzo dell'account

In **Uso** o **Gestisci utilizzo**, il pannello **Utilizzo dell'account** legge i
limiti dell'account autenticato in Codex: per ogni gruppo di quota, le finestre
riportate (la durata ne determina il nome), la percentuale usata e residua, la
data di ripristino e, se presente, il saldo crediti come stringa del provider,
senza valuta inferita. **Aggiorna** esegue una nuova lettura; non crea turni,
non riscatta ripristini e non acquista crediti. Un valore assente resta
**Non disponibile**: non significa zero né illimitato. L'account Codex può
essere diverso da quello collegato a OpenAI diretto e Kira non li considera lo
stesso account per e-mail o piano.

### Riepilogo del ragionamento

Codex fornisce il riepilogo pubblico del ragionamento; vedi la sezione finale.

## OpenAI diretto · ChatGPT

Questo provider parla direttamente con l'API di OpenAI usando il tuo piano
ChatGPT, tramite l'accesso ufficiale **Sign in with ChatGPT**. Non coinvolge
Codex: il ciclo degli strumenti, i permessi, le domande e il Team sono gestiti
da Kira.

### Collegamento

In **Modelli → OpenAI · ChatGPT** premi
**Continua con ChatGPT**. Si apre il browser con l'accesso ufficiale: autorizza
Kira e attiva l'uso del tuo piano ChatGPT. Un'identità valida senza quel
permesso non può eseguire inferenza. Torna in Kira, premi **Aggiorna stato** e
scegli un modello dal catalogo del tuo account.

Il flusso usa un client pubblico con PKCE, un ascoltatore temporaneo su
`127.0.0.1` e la verifica del token di identità; solo il pulsante di accesso apre
il browser. Se interrompi l'accesso nel browser, premi **Annulla accesso** nel
pannello. I token vengono rinnovati e sostituiti insieme; restano in una cartella
privata del profilo Kira e sono esclusi da database, eventi, contesto del
progetto, esportazioni e diagnostica. Kira registra inoltre i valori correnti e
precedenti con il proprio filtro di redazione, in modo che un'eco accidentale in
un output di strumento non li mostri in chiaro.

### Piano condiviso e limiti dell'app

L'utilizzo condivide la disponibilità del tuo piano e i limiti specifici
assegnati all'app Kira. Si gestiscono su
[ChatGPT → Impostazioni → Utilizzo](https://chatgpt.com/settings/usage); in Kira
**Utilizzo del piano ↗** e **Copia collegamento** portano alla stessa pagina.
L'integrazione non espone quote settimanali o crediti: Kira non li deduce dai
token delle risposte e non li sostituisce con i dati dell'account Codex. Un
errore di limite dell'app (`subscription_sharing_usage_limit_exceeded`) viene
mostrato con evidenza e non significa che l'intero piano sia esaurito né indica
un orario di ripristino. Kira non passa mai a una chiave API a pagamento.

Al primo uso compare un avviso che puoi chiudere; la scelta viene ricordata nelle
preferenze private dell'interfaccia.

### Più account e account legato alla chat

Puoi collegare più account con **Aggiungi account**, scegliere l'**Account per
le nuove chat** nel menu del pannello e scollegarne uno con **Disconnetti
account**. Ogni chat diretta resta legata all'account con cui è iniziata, anche
se nel frattempo scegli un altro account per le nuove chat; i cambi di modello e
le continuazioni del Team conservano il legame. Per cambiare l'account di una
conversazione esistente usa la scelta del provider nella chat (vedi più avanti).

Il cambio dell'account attivo è bloccato finché ci sono lavoro diretto, code o
prenotazioni in sospeso; un accesso in corso blocca le nuove richieste dirette.
Il logout tenta la revoca remota e cancella i token locali: se la revoca remota
non viene confermata, Kira lo segnala e puoi sempre scollegare Kira dalle
impostazioni di ChatGPT.

### Strumenti e immagini

Il modello chiama funzioni con nome e Kira le esegue: lettura e scrittura file
(con hash di controllo), comandi con host fidato, domande strutturate,
operazioni Kira e del Team, Ricerca, browser e Computer. Solo una risposta
completata con successo autorizza l'esecuzione delle chiamate contenute; una
risposta incompleta, fallita o interrotta non esegue nulla. I risultati tornano
al modello con l'identità della chiamata e un effetto già completato non viene
mai ripetuto.

Le immagini aggiunte con **Allega** o incollate (fino a quattro per richiesta,
PNG, JPEG, WebP o GIF statica) vengono inviate come contenuto visivo, con
anteprima prima dell'invio; un semplice percorso incollato resta testo. Il
supporto effettivo dipende dal modello e dall'account. Gli originali restano
separati dal contesto attivo: i limiti degli allegati possono impedire di
reinviare immagini più vecchie, e Kira lo segnala.

### Ricerca web ospitata e browser

Nelle impostazioni web della chat (icona **⚙** nella barra del browser) scegli
la **Modalità della ricerca web** (**Accesso live**, **Contenuti indicizzati** o
**Ricerca disattivata**) e abiliti il browser.
La ricerca web ospitata da OpenAI dipende dal modello e dalle autorizzazioni
dell'account; un rifiuto viene mostrato senza cambiare modello o fatturazione.
Le fonti compaiono come collegamenti nelle risposte e non vengono inventate.

Il browser isolato di Kira e il **Computer di Kira** funzionano con questo
provider: le pagine si aprono nel pannello **Browser** accanto alla chat, Kira
esegue in locale i tool del browser e passa gli screenshot al modello come
immagini. Il controllo visivo usa strumenti personalizzati di Kira, non lo
strumento «computer» nativo di OpenAI, che non è disponibile su questa via e
che Kira non richiede. Dettagli e consensi in
[Browser e Computer](BROWSER_E_COMPUTER.md).

### Contesto persistente e compattazione

Il diretto non ha un thread salvato sul server: Kira invia la cronologia a ogni
richiesta e conserva uno stato tipizzato tra i turni e i riavvii, legato a chat,
account e modello. Legge tutta la cronologia originale in ordine e la compatta
automaticamente vicino al limite di lavoro del modello selezionato, senza un
taglio fisso di richieste. Puoi forzare una compattazione con **Compatta ora**
in **Contesto e memoria**. Capacità predefinita e massima del catalogo restano
distinte e le stime sono indicate separatamente dalle misure del provider. Come
funziona in dettaglio: [Contesto e memoria](CONTESTO_E_MEMORIA.md).

### Riepilogo del ragionamento

Le richieste ordinarie chiedono a OpenAI il riepilogo pubblico del ragionamento,
senza cambiare modello, livello o account. Se un modello rifiuta esplicitamente
l'opzione, Kira ripete una volta la richiesta senza di essa; un riepilogo
mancante non interrompe il lavoro. Le richieste ausiliarie di compattazione non
chiedono riepiloghi.

### Che cosa non c'è

Connettori, generazione di immagini, audio e video, caricamento di file
sull'API, guida nativa del turno e diramazione nativa non fanno parte di questo
provider. Le diramazioni portabili (**Continua da qui**) funzionano.

### Scollegare

**Disconnetti account** nel pannello rimuove i token locali e chiede la revoca
remota. In alternativa revoca l'autorizzazione dalle impostazioni di ChatGPT.
Termina prima il lavoro diretto e svuota o completa la coda.

## OpenAI API

Scegli **OpenAI API** per usare la chiave del tuo progetto OpenAI. Le
chat di testo usano la Responses API. [OpenAI fattura l'uso delle API
separatamente dal piano ChatGPT](https://help.openai.com/en/articles/9039756).
Il credito di Kira Cloud resta separato. Per usare il piano ChatGPT scegli
[OpenAI diretto · ChatGPT](#openai-diretto--chatgpt).

### Collegare la chiave in Kira Desktop

1. Apri **Modelli → OpenAI API** e premi **Attiva provider** se è spento.
2. Usa **Gestisci chiavi** per aprire il [pannello delle chiavi
   OpenAI](https://platform.openai.com/api-keys). Incolla la chiave solo nel
   campo **Chiave API OpenAI** e premi **Salva chiave**.
3. Premi **Verifica connessione**. Kira legge il [catalogo del
   progetto](https://developers.openai.com/api/reference/resources/models/methods/list)
   senza inviare messaggi. Questo controllo non verifica credito, limiti o
   accesso a ogni funzione del modello.
4. Se necessario premi **Aggiorna**. Scegli il modello con **Usa modello**,
   poi il livello di ragionamento se disponibile. Per la prima prova apri
   una chat in sola lettura e invia una breve domanda. La richiesta usa il
   tuo progetto API.

La chiave salvata ha la precedenza su `OPENAI_API_KEY`. Kira la conserva
nel file privato `openai-api/account.json` della configurazione del profilo.
**Rimuovi chiave salvata** elimina la copia locale. Se il servizio vede la
variabile d'ambiente, la usa da quel momento. Dopo aver modificato la
variabile, esci da Kira e riavvia il servizio con il nuovo ambiente. Per
revocare una chiave usa il pannello delle chiavi di OpenAI.

### Scegliere il modello e controllare i consumi

Il selettore filtra il catalogo per le famiglie di chat, immagini e sintesi
vocale riconosciute da Kira. Restano esclusi trascrizione, embeddings e
modelli Realtime. Se manca un modello controlla il progetto
associato alla chiave e i suoi permessi. L'elenco dei modelli non certifica
il supporto a ogni funzione. Immagini in ingresso, strumenti, riepiloghi
del ragionamento e ricerca web dipendono anche dal modello e dall'account.

Se è disponibile, [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
ha ID `gpt-6.3-astra`. Kira propone i livelli `low`, `medium`, `high`,
`xhigh` e `max`. Con gli strumenti attivi valgono i permessi del progetto.
Kira gestisce il contesto, la compattazione e le indicazioni durante il
lavoro. In Desktop puoi usare anche Team, obiettivi e Ricerca.
La ricerca web ospitata da OpenAI è inizialmente disattivata e può avere un
costo aggiuntivo. Puoi scegliere la modalità nelle opzioni web della chat.

Le stime dei token dipendono dai dati ricevuti e dai prezzi disponibili per
il modello. Per una stima in euro inserisci **Euro per 1 USD**. Il cambio è
manuale e i budget restano in USD. Le stime possono escludere costi di
strumenti ospitati o condizioni particolari del progetto. Per gli importi
registrati da OpenAI apri **Consumi OpenAI**. Se hai impostato un budget
in USD e il prezzo è sconosciuto, Kira sospende obiettivi automatici,
pianificazioni e Team soggetti a quel budget. Puoi inviare richieste
manuali, che OpenAI può addebitare anche in assenza di una stima.

### Immagini e voce con OpenAI API

Scegli un modello dedicato in **Modelli → OpenAI API** oppure in
`/modello` nel terminale. Le richieste sono manuali, una alla volta.
Le funzioni di chat della tabella, come Team, obiettivi, coda, ricerca web
e strumenti degli agenti, richiedono un modello di testo. Kira evita di
trasferire la cronologia della conversazione a questi modelli. OpenAI può
addebitare ogni invio, compresi i tentativi ripetuti. Per controllare gli
importi apri **Consumi OpenAI**.

- **Immagini.** Con un modello `gpt-image-*` compatibile descrivi l'immagine
  da generare oppure allega fino a quattro immagini e descrivi la modifica.
  Il risultato è un PNG. Nel terminale usa `/allega percorso` per ogni
  riferimento e `/allega --clear` per togliere gli allegati in attesa.
  **Se non alleghi immagini**, Kira può inviare di nuovo a OpenAI l'ultima
  immagine generata con lo stesso modello nella stessa chat, come riferimento
  per la modifica. Per partire senza riferimenti apri una chat nuova e
  verifica che non ci siano allegati.
- **Voce.** Con `gpt-4o-mini-tts`, `tts-1` o `tts-1-hd` invia il testo
  da leggere, fino a 4.096 caratteri, senza allegati. Kira genera un WAV.
  In Desktop usa la barra **Voce**. In Terminal apri `/provider`, evidenzia
  **OpenAI API**, premi **Ctrl+A** e scegli **Voce**. Puoi regolare la
  velocità e, con `gpt-4o-mini-tts`, lo stile. Avvisa chi ascolta che la
  voce è generata con IA. [OpenAI ha annunciato la disattivazione di questi
  tre modelli il 6 gennaio 2027](https://developers.openai.com/api/docs/guides/text-to-speech).
  La disponibilità dipende dal servizio e dal progetto API.

In modalità **Esegui**, se il progetto consente la scrittura, i file vanno
in `generated_images/` o `generated_audio/`. Se Kira non può scriverli nel
progetto li conserva nel profilo privato. Kira Terminal indica come aprire
il file salvato. Con `--json` il percorso del progetto è nella destinazione
dello strumento e i percorsi interni del profilo restano oscurati.

### Collegare la chiave in Kira Terminal

Apri `/provider`, seleziona **OpenAI API** e attivalo con **Invio** se
necessario. Con **Ctrl+A** apri l'account. Scegli **Inserisci chiave API
OpenAI** e incolla la chiave nel campo nascosto. Per controllarla riapri
l'account e scegli **Verifica connessione**. Scegli il modello e il livello
di ragionamento con `/modello`. Su una chat OpenAI API trovi **Ricerca web
di questa chat** nel pannello dell'account. La scelta vale per quella chat.

Con la chiave già configurata puoi inviare una richiesta dalla cartella di
un progetto Kira. Passa solo l'identificatore del modello sulla riga di comando.

```sh
kira -p "Rispondi solo con OK" --modello openai_api:gpt-6.3-astra
```

## DeepSeek Account (sperimentale)

DeepSeek Account usa l'accesso con il tuo account DeepSeek, con il flusso del
DeepSeek Harness come riferimento di protocollo: non devi inserire una chiave
API, tranne in modalità DeeperSeeker (vedi più avanti). L'inferenza avviene su
`api.deepseek.com`; gli strumenti sono di Kira. È un'integrazione sperimentale
che segue un progetto in rapida evoluzione.

### Accesso

In **Modelli → DeepSeek Account** premi **Accedi con DeepSeek**. Kira apre il
browser di sistema con un flusso PKCE, una risposta su indirizzo locale esatto e
controllo dello stato; il grant viene salvato privatamente nel profilo Kira
selezionato. Kira non legge cookie e non importa codice del Harness. Dopo
l'accesso premi **Aggiorna stato**, aggiorna il catalogo (che proviene
dall'elenco modelli dell'account) e scegli il modello. **Annulla accesso**
interrompe un accesso in corso.

Leggi l'avviso nel pannello prima di accedere: lo scambio dell'account può
creare sulla piattaforma DeepSeek una chiave gestita che il logout locale
potrebbe non revocare. **Disconnetti da Kira** elimina il grant locale e chiede
a DeepSeek di chiudere la sessione dell'account senza verificarne l'esito; non
apre il logout del sito e non può garantire la revoca di quella chiave:
controllala nel tuo account DeepSeek.

### Strumenti, immagini e contesto

Il provider usa lo stesso ciclo di strumenti di Kira descritto per Ollama,
compresa la verifica al primo uso: file, comandi, browser, Computer di Kira,
domande, Team, Ricerca e obiettivi, con le verifiche di permesso e approvazione
del servizio. Con DeepSeek gli strumenti di Kira restano sempre attivi:
l'opzione **Strumenti** disattivata in una chat non li spegne. Il ragionamento
interno del modello viene scartato e non mostrato.

Le immagini allegate vengono inviate solo se il modello selezionato nel catalogo
dichiara la visione; i modelli solo testo rifiutano le immagini.

La compattazione del contesto è gestita da Kira: stima la pressione dal catalogo
del modello, calibra il rapporto byte/token con l'uso effettivo riportato da
DeepSeek, e prima di una richiesta troppo grande produce una sintesi con una
chiamata senza strumenti, conservando intatta la coda più recente e la
cronologia originale. La sintesi consuma utilizzo dell'account. Un errore
esplicito di contesto troppo grande consente una compattazione e un nuovo
tentativo; le richieste con esito incerto non vengono ripetute. Puoi anche
compattare a mano da **Contesto e memoria**.

### Interruzione per JSON incompleto

Se DeepSeek termina una risposta con il JSON di una chiamata di strumento
incompleto, Kira scarta tutte le chiamate di quella risposta, segna il turno
come interrotto e registra che l'esecuzione non è iniziata. Non ritenta
automaticamente: controlla gli strumenti già completati nello stesso turno e
continua con una richiesta esplicita. Gli errori di autenticazione, quota,
limite di frequenza e server fermano il turno con il loro messaggio.

### Modalità Usa DeeperSeeker

Nel pannello DeepSeek attiva **Usa DeeperSeeker** per usare un'istanza
DeeperSeeker invece dell'account. Inserisci l'**Indirizzo DeeperSeeker** (per
esempio `http://127.0.0.1:4000`) e la **Chiave API DeeperSeeker**, poi premi
**Salva connessione DeeperSeeker**. La chiave viene salvata in un file privato
del profilo, con permessi riservati al tuo utente, e non viene più mostrata né
inclusa nello stato o nelle impostazioni esportate. L'indirizzo deve usare
HTTPS, oppure HTTP semplice solo su questo computer (`127.0.0.1`, `::1` o
`localhost`), senza credenziali, query o frammenti: l'istanza riceve la chiave e
tutto il contesto della chat. Se cambi protocollo, host o porta, inserisci la
chiave del nuovo server per attivare il proxy. Il proxy deve essere già avviato
e raggiungibile dal servizio Kira.

Kira legge il catalogo dal proxy e invia le richieste al suo endpoint
messaggi. Strumenti, permessi e contesto restano gestiti da Kira; il supporto
alle immagini e le capacità di contesto vengono presi dal catalogo del proxy
quando presenti. Per tornare all'account togli la spunta da **Usa DeeperSeeker**
e premi **Disattiva DeeperSeeker**; la chiave salvata resta nel profilo.

## DeepSeek Web (sperimentale)

DeepSeek Web usa la sessione del sito `chat.deepseek.com` invece dell'API.
È un percorso ricavato dal client web, quindi sperimentale e soggetto a
cambiamenti del sito.

### Collegamento

Nel pannello **DeepSeek Web · accesso diretto** incolla il valore di
`userToken` nel campo **Token web DeepSeek (userToken)**. Per ottenerlo, apri
`chat.deepseek.com` nel tuo browser e cerca `userToken` in Application → Local
Storage degli strumenti per sviluppatori. Premi **Verifica e collega token**:
Kira lo salva in un file privato del profilo, lo verifica con
`chat.deepseek.com` e mostra l'esito. Il token viene inviato solo a quell'origine.

Poi scegli il provider **DeepSeek Web · sperimentale** e uno dei due modelli
esposti: **DeepSeek V4 Flash (web)** oppure **DeepSeek Reasoner (web)**.
**DeepSeek Reasoner (web)** attiva la modalità di ragionamento del sito
(DeepThink); **DeepSeek V4 Flash (web)** no. Il ragionamento che il sito mostra
compare nel pannello [Riepilogo del ragionamento](#riepilogo-del-ragionamento)
mentre il modello lavora, sempre separato dalla risposta. Il catalogo è
definito in Kira perché il sito non offre un elenco modelli interrogabile.

Questo provider non usa l'accesso PKCE di DeepSeek Account, non usa
DeeperSeeker e non chiama l'API dell'account: le due integrazioni sono
indipendenti e si scollegano separatamente.

### Strumenti con protocollo testuale

Il sito non offre il function calling nativo, quindi Kira media gli strumenti
con un protocollo testuale: il modello scrive una chiamata JSON in un formato
rigido, una per messaggio, e Kira la analizza prima di eseguire qualsiasi cosa.
Sono accettati anche gli involucri DSML di DeepSeek, un singolo blocco di codice
Markdown corrispondente e i tag `<tool_call>`; gli a capo scritti direttamente
nei testi lunghi valgono come tali, mentre la prosa attorno alla chiamata viene
rifiutata. Gli avvisi che il sito aggiunge sotto le risposte (come «This
response is AI-generated, for reference only.») non fanno parte né della
risposta né della chiamata. Se la chiamata è malformata o indica uno strumento
non registrato, Kira chiede una correzione indicando dove la chiamata si
interrompe, fino a due volte di seguito; una chiamata valida azzera il contatore.
Se resta non valida dopo due correzioni, il turno termina come interrotto senza
eseguire strumenti di quella risposta e la chat remota viene conservata. Ogni
esecuzione passa da permessi, modalità e approvazioni di Kira.

Sono disponibili browser (screenshot compresi) e ricerca web, strumenti del
progetto, file, comandi e domande. Il **Computer di Kira** non è disponibile.
Team e obiettivi autonomi non sono supportati con questo provider.

### Immagini

DeepSeek V4 Flash e DeepSeek Reasoner accettano immagini su questa via: Kira
normalizza gli allegati dell'utente e gli screenshot del browser richiesti dal
modello, li carica sull'endpoint file del sito, attende l'elaborazione e passa i
riferimenti in modalità visione. Le immagini vengono inviate a DeepSeek
sotto l'account web collegato.

### Sessione remota e ripresa

Kira riutilizza la stessa chat remota per tutti i messaggi della stessa chat
Kira, con lo stesso account e modello, e salva l'identificativo del messaggio
padre quando il sito lo restituisce. All'avvio della sessione remota invia per
intero le proprie istruzioni, il contesto del progetto e il catalogo degli
strumenti; nei turni successivi invia una richiesta compatta con lo stato
corrente, e rinnova l'avvio completo se cambiano istruzioni, memoria del
progetto, modalità, permessi, impostazioni o strumenti disponibili. Le
continuazioni del ciclo strumenti inviano solo i nuovi risultati.

Se il sito chiude una richiesta senza produrre né ragionamento né risposta (per
esempio perché è occupato o limita la frequenza, anche con HTTP 429 o 5xx),
Kira invia di nuovo la stessa richiesta dopo 5, 15 e 30 secondi e lo segnala
nell'attività: nessuno strumento è partito e la chat remota non è cambiata.
L'errore finale riporta solo il tipo e i codici di quanto segnalato dal sito,
mai il suo testo. Se invece il sito termina la risposta prima che sia completa,
o non risponde nemmeno dopo i tre nuovi tentativi, il turno termina come
interrotto (la coda va in pausa), nessuno strumento di quella risposta viene
eseguito e la chat remota viene conservata. Alla richiesta successiva, come dopo
un arresto del servizio Kira durante un turno, la continuazione riparte
dall'ultimo messaggio confermato nella stessa chat remota: il modello riceve un
estratto della richiesta interrotta e degli strumenti già completati, con
l'istruzione di non ripeterli. Se il riferimento remoto manca o non corrisponde
ad account e modello, Kira apre una nuova chat remota, senza indovinare quale
thread usare. Parte dalle istruzioni di Kira, dal contesto del progetto e dalla
richiesta corrente; i messaggi precedenti restano nella cronologia di Kira.

**Ferma** annulla subito la richiesta in corso e il turno viene registrato come
annullato.

### Scollegare

**Rimuovi token web** cancella il token dal profilo. Non chiude la sessione sul
sito: per quello esci da `chat.deepseek.com` nel tuo browser.

## Claude Code · uso personale (sperimentale)

Questo provider usa il Claude Code installato con l'estensione opzionale di Kira
e l'accesso che hai già fatto in Claude Code. È pensato solo per il tuo lavoro
sul tuo computer.

### Installazione e accesso

L'estensione non fa parte di nessun pacchetto di Kira: né dei `.deb` né del
programma di installazione per Windows. La sua libreria, `claude-agent-sdk`,
contiene anche l'eseguibile di Claude Code, che Kira usa per primo; se la
libreria non lo contiene, usa `claude` nel `PATH`. Senza la libreria il provider
resta non disponibile anche se `claude` è nel `PATH`: lo stato in **Modelli**
lo dice e rimanda a questa sezione.

**Dal sorgente:**

```sh
uv sync --frozen --extra claude-code
uv run kira-desktop
```

Un `uv sync` senza `--extra claude-code` rimuove di nuovo il supporto.

**Sulla tua installazione nativa di Windows:**

1. Chiudi Kira e ferma il servizio in background da PowerShell:

   ```powershell
   & "$env:LOCALAPPDATA\Programs\Kira Desktop\kira.cmd" stop-service
   ```

2. Nella stessa finestra installa la libreria nell'ambiente Python di Kira con
   il `uv` che l'installazione tiene in `tools\uv.exe`:

   ```powershell
   $kira = "$env:LOCALAPPDATA\Programs\Kira Desktop"
   & "$kira\tools\uv.exe" pip install --python "$kira\runtime\Scripts\python.exe" "claude-agent-sdk==0.2.182" "opentelemetry-api>=1.45.2"
   ```

   Le versioni sono quelle dell'extra `claude-code` in `app\pyproject.toml`,
   dentro la cartella di installazione. Ogni aggiornamento di Kira installa di
   nuovo il suo Python con le sole librerie del pacchetto, quindi toglie anche
   questa: dopo un aggiornamento ripeti i passi da 1 a 3, con le versioni
   scritte nel nuovo `app\pyproject.toml`.

3. Verifica che la libreria sia presente:

   ```powershell
   & "$kira\runtime\Scripts\python.exe" -c "import claude_agent_sdk; print(claude_agent_sdk.__version__)"
   ```

   Il comando stampa la versione installata. Avvia Kira, apri **Modelli**,
   scegli **Claude Code · uso personale** e premi **Aggiorna**: compare
   l'elenco dei modelli, oppure l'invito ad accedere descritto qui sotto.
   Anche `& "$kira\kira.cmd" doctor` riporta lo stato del provider nella voce
   `claude_code`.

Per togliere il supporto chiudi Kira, ferma il servizio come al passo 1 e, nella
stessa finestra, rimuovi la libreria:

```powershell
$kira = "$env:LOCALAPPDATA\Programs\Kira Desktop"
& "$kira\tools\uv.exe" pip uninstall --python "$kira\runtime\Scripts\python.exe" "claude-agent-sdk"
```

Con la libreria se ne va anche l'eseguibile di Claude Code che contiene, e il
provider torna non disponibile. Le librerie installate insieme a lei (come
`mcp`) restano nell'ambiente, ma Kira non le usa.

Kira non ha un pulsante di accesso per Claude Code e non legge, salva o
inoltra le sue credenziali. Se l'elenco dei modelli segnala che Claude Code non è
collegato, apri un terminale, esegui `claude` (Claude Code installato a parte,
che condivide lo stesso accesso), usa `/login`, poi premi **Aggiorna** in
**Modelli**. Il catalogo e i livelli di sforzo vengono letti da Claude Code
senza inviare alcun prompt; lo stato mostra solo il nome del piano.

**Non distribuire una build di Kira con questo provider attivo.** I termini di
Anthropic chiedono a chi costruisce prodotti sull'Agent SDK di usare
l'autenticazione con chiave API; l'accesso personale di Claude Code è
accettabile solo per il tuo uso.

### Strumenti scelti dal permesso

Kira avvia Claude Code tramite un lanciatore privato, senza impostazioni utente
o di progetto, senza i server MCP configurati in Claude Code e senza
`CLAUDE.md`: istruzioni e contesto li fornisce Kira. I server MCP esterni che
colleghi in Kira arrivano invece anche a Claude Code, attraverso lo strumento
`kira.mcp_tools` (vedi
[Anima e conoscenza](ANIMA_E_CONOSCENZA.md#server-mcp-esterni)). Il permesso
del progetto decide quali strumenti
integrati vengono offerti:

| Permesso Kira | Strumenti integrati di Claude Code |
| --- | --- |
| **Sola lettura** | `Read`, `Glob`, `Grep` |
| **Scrittura nel progetto** | i precedenti più `Edit`, `Write`, `NotebookEdit` |
| **Host fidato** / **Accesso completo** | i precedenti più `Bash`, `WebFetch`, `WebSearch` |

Sub-agenti e altri strumenti integrati non vengono offerti. Tutto ciò che non è
nell'elenco viene negato, e un controllo prima di ogni strumento blocca i
percorsi di file e i pattern che escono dal progetto, salvo **Accesso completo**;
con **Scrittura nel progetto** blocca anche le scritture nei metadati Git (`.git`,
un file `HEAD` o una cartella che lo contiene), come lo strumento di scrittura di
Kira. Questo controllo riguarda gli strumenti di file: un comando lanciato con `Bash`
gira con il tuo utente e può raggiungere il resto del sistema, senza il blocco
delle scritture che Kira applica ai propri comandi.

Le operazioni di Claude Code compaiono nella chat come ricevute con le stesse
etichette italiane degli altri provider (**Lettura del file**, **Scrittura del
file**, **Ricerca nel testo**…) con il percorso, il pattern, l'URL o la
ricerca; uno strumento nativo sconosciuto resta letterale come **Claude Code ·
<Tool>** e il nome nativo è sempre nei dati originali della riga. Un comando di
`Bash` si vede com'è davvero, senza l'involucro della shell, come per gli altri
provider. Quando Claude Code scrive la breve `description` del comando, Kira la
conserva accanto al comando (fino a 512 caratteri) e la ricevuta la mostra come
etichetta, ridotta a una riga di al massimo 80 caratteri, con il comando vero
sempre sotto; vale anche per le chat registrate prima, dove la descrizione è
nei dati originali dello strumento. Kira registra le operazioni e gli artefatti
dei file scritti, senza rieseguire nulla. I dettagli sono in [Chat e
strumenti](CHAT_E_STRUMENTI.md#comandi).

I comandi in background non sono disponibili: Claude Code termina con
l'esecuzione di Kira, quindi un comando deve finire entro il tempo limite di
`Bash`. La memoria automatica per cartella di Claude Code è disattivata: la
memoria la gestisce Kira con **Memoria del progetto**, le note della chat, gli
estratti tra chat e il registro **Ricerca**, dove il modello può proporre schede
che decidi tu se accettare.

### Strumenti Kira, browser e immagini

Gli strumenti di Kira (assistente, cronologia, Conoscenza, Ricerca, strumenti
del progetto, obiettivi, browser, Computer e domande) arrivano a Claude Code
attraverso un server MCP interno chiamato `kira`; se Claude Code segnala quel
server come non connesso, il turno si ferma. Browser e Computer di Kira sono
offerti alle stesse condizioni degli altri provider: browser abilitato nella
chat, strumenti Kira attivi, chat non membro di un Team. Uno screenshot o
un'osservazione del Computer riuscita torna a Claude Code come immagine PNG (al
massimo 2 MiB); se la consegna dell'immagine fallisce, l'operazione riporta un
errore e lo screenshot resta negli artefatti privati. Claude Code conserva quelle
immagini nella propria trascrizione di sessione.

Puoi allegare fino a quattro immagini PNG alla richiesta: vengono inviate con il
messaggio del turno corrente. Le immagini di turni precedenti non vengono
reinviate dopo un cambio di provider e la cronologia portabile resta testuale.

Team non è supportato con questo provider.

### Sessione, interruzione e risultati

La sessione di Claude Code è il riferimento nativo della chat e viene ripresa a
ogni turno; dopo un cambio di provider il primo turno riceve la cronologia
portabile di Kira. Se una sessione ripresa riporta prima un evento separato
(per esempio l'avviso di un comando in background fermato con un'esecuzione
precedente), Kira registra un avviso e continua ad attendere la risposta vera e
propria. **Ferma** invia un'interruzione e attende fino a 15 secondi il
risultato terminale di Claude Code.

### Uso e risorse con Claude Code

Per ogni turno, **Uso e risorse** mostra i token del turno, quelli dell'ultima
richiesta (cioè l'occupazione corrente del contesto) e la finestra di contesto
del modello riportata da Claude Code. L'input comprende i token letti e scritti
nella cache del prompt, con la quota non in cache visibile a parte. La stima di
costo che Claude Code calcola per sé non viene mostrata.

Il pannello **Utilizzo dell'account** mostra i limiti del piano che Claude Code
stesso comunica durante le esecuzioni: la finestra di sessione di 5 ore e quella
settimanale, con la percentuale disponibile, l'ora del ripristino e il tempo che
manca, più lo stato dell'uso extra. Sono gli stessi valori dell'indicatore di
utilizzo di Claude Code. Kira non interroga alcun servizio per conto tuo e non
esegue inferenza per aggiornare la vista: senza un turno recente la misura resta
quella dell'ultima esecuzione (la data è sempre indicata) e una finestra già
ripristinata viene mostrata come azzerata. Indirizzo, organizzazione e piano non
fanno parte della misura e non vengono mostrati.

Mentre è selezionato Claude Code, sotto la chat una riga riassume l'ultima
misura ricevuta in questa sessione di Kira (**Piano Claude · sessione X% ·
settimana Y%**) con il pulsante **Dettagli**; compare dopo il primo turno o dopo
un **Aggiorna** del pannello. **Apri claude.ai** porta alla pagina di utilizzo
del tuo account nel browser.

Claude Code non fornisce a Kira un riepilogo pubblico del ragionamento.

## Google Cloud · Vertex AI

Il provider **Google Cloud · Vertex AI** (`google_cloud`) permette di utilizzare
i modelli nativi di Google e i modelli Partner di Vertex AI usando i crediti o
il saldo di fatturazione del tuo progetto Google Cloud, con esecuzione completa
degli strumenti da parte di Kira, supporto visione e riepiloghi pubblici del
ragionamento.

### Collegamento e Multi-Account isolato

In **Modelli → Google Cloud** puoi scegliere tra due modalità di autenticazione:

1. **Google Cloud CLI (ADC / OAuth2) + Multi-Account isolato**:
   - **Account di sistema WSL2 / Linux in sola lettura (`id: "system"`)**: se sul
     sistema host è già presente una configurazione `gcloud`
     (`~/.config/gcloud/application_default_credentials.json`), Kira la rileva
     in **sola lettura** (mostrando email e `project_id` con il badge **Sistema
     WSL2**), senza mai modificarla o scollegare altri strumenti collegati a
     `gcloud`.
   - **Aggiungi / Cambia account Google (isolato in Kira)**: premendo **Aggiungi
     / Cambia account Google**, Kira avvia un flusso locale **OAuth2 PKCE
     loopback** (`prompt=select_account consent`) che apre il selettore account
     di Google nel browser. Il token viene salvato esclusivamente in
     `~/.config/kira/google-cloud/account.json` (permessi `0600`).
   - **Rilevamento progetto e abilitazione automatica API**: al completamento
     del login OAuth, Kira interroga `cloudresourcemanager.googleapis.com` per
     individuare il `project_id` attivo dell'account e abilita automaticamente
     l'API **Vertex AI (`aiplatform.googleapis.com`)** tramite
     `serviceusage.googleapis.com`.
   - **Cambio account con un clic**: i chip degli account salvati nel pannello
     permettono di passare istantaneamente da un account Google all'altro (o di
     tornare all'account di sistema WSL2), aggiornando automaticamente il
     `project_id` associato.

2. **API Key (Google Cloud / Gemini API)**:
   - Puoi inserire una chiave API (`AIza...`) salvata in modo protetto (`0600`)
     e sottoposta a redazione automatica nei log e nelle esportazioni.

### Modelli supportati e region (`global`)

Nel campo **Regione Vertex AI (Location)** inserisci `global` o una regione
Google Cloud come `europe-west1`. Kira usa questo nome per scegliere l'endpoint
di Google. Se la regione salvata non è valida, scegli una regione e salvala
prima di avviare una chat.

Il catalogo integrato espone:

- **Modelli nativi Google su Vertex AI** (attivi da subito con crediti Google
  Cloud, Free Trial o fatturazione a consumo sull'endpoint `locations/global`):
  - `gemini-4-carbon`, `gemini-4-argon`, `gemini-4-neon`, `gemini-4-hydrogen`
    (**Gemini 4**; `argon` è un alias di `gemini-4-argon`). Su Vertex AI Carbon e
    Neon sono offerti solo ai clienti enterprise verificati: se il progetto non
    ha accesso (`403`), Kira prosegue con Argon o Hydrogen. Sull'API Gemini
    `gemini-4-argon` è servito da `gemini-4-carbon` dal 15 dicembre 2026.
  - `gemini-3.1-pro-preview` (**Gemini 3.1 Pro · Preview**)
  - `gemini-3.8-flash` (**Gemini 3.8 Flash**)
  - `gemini-3.5-flash` (**Gemini 3.5 Flash**)
  - `gemini-3.5-flash-lite` (**Gemini 3.5 Flash-Lite**)
  - `gemini-3-flash-preview` (**Gemini 3 Flash · Preview**)
  - Per i modelli Gemini 3.x e 4, Kira configura automaticamente
    `thinkingConfig.thinkingLevel` (`LOW`, `MEDIUM`, `HIGH`, e `XHIGH` su
    Gemini 4 Neon e Hydrogen) e riceve i riepiloghi pubblici del ragionamento
    (`includeThoughts: true`). Su Gemini 4 il ragionamento non si spegne, quindi
    **spento** non è proposto. Se una
    region regionale (`us-central1`, `europe-west1`) restituisce `404`, Kira
    effettua automaticamente il fallback sull'endpoint `global`.
- **Modelli Partner Anthropic Claude su Vertex AI** (`claude-opus-5-5`,
  `claude-sonnet-5-5`, `claude-opus-4-6`, `claude-sonnet-4-6` tramite
  `:streamRawPredict`; contesto di 1M token e fino a 128K token in uscita):
  - Il livello di ragionamento viene inviato come ragionamento adattivo con
    `output_config.effort` (da `low` a `max`, `xhigh` sui modelli 5.x); Claude
    4.7 e successivi non ricevono `temperature`. Claude Opus 5.5 non può spegnere
    il ragionamento: **spento** non è proposto e uno **spento** salvato lavora a
    `low`; su Claude Sonnet 5.5 **spento** lascia il ragionamento solo tra una
    chiamata di strumento e l'altra. I modelli precedenti usano ancora il budget
    di ragionamento.
  - A differenza dei modelli nativi Google, su Google Cloud i modelli di terze
    parti del **Vertex AI Model Garden** hanno per impostazione predefinita una
    quota pari a `0` (`global_online_prediction_requests_per_base_model`).
  - Per utilizzarli sul tuo progetto Google Cloud devi:
    1. Aprire **Google Cloud Console → Vertex AI → Model Garden**, cercare la
       scheda del modello Claude e premere **Enable / Request Access**
       accettando i termini del Partner Marketplace Anthropic;
    2. Disporre di un account di fatturazione Google Cloud completo (i crediti
       promozionali *Free Trial* iniziali non coprono modelli Marketplace di
       terze parti) e verificare che la quota
       `aiplatform.googleapis.com/global_online_prediction_requests_per_base_model`
       sia maggiore di zero in **IAM e amministrazione → Quote**.
- **Modelli personalizzati**: nel campo **Modelli personalizzati** puoi
  aggiungere qualsiasi ulteriore ID modello del Model Garden separato da
  virgola.

### Pool di account e continuità del modello

Gli account Google collegati che non hai escluso formano un **pool**: Kira li
alterna da una richiesta all'altra e, quando uno esaurisce temporaneamente la
quota del modello (HTTP `429`), prosegue con un altro. Ogni account usa il
proprio progetto Google Cloud e la propria fatturazione. **Escludi account
selezionato dal pool di Kira** toglie un account dalla rotazione.

**Continuità modello in caso di quota 429**, nello stesso pannello, decide che
cosa succede quando la quota resta esaurita su tutti gli account:

- **Passa automaticamente a un altro modello Gemini (3.1 Pro, 3.8 Flash)**
  (predefinito): Kira può completare la richiesta con un altro modello, da
  `gemini-4-carbon` a `gemini-4-argon`, da `gemini-4-argon` a
  `gemini-3.1-pro-preview` e poi a `gemini-3.8-flash`, da `gemini-4-neon` a
  `gemini-4-hydrogen`. Lo stesso
  passaggio avviene dopo un timeout di lettura e dopo una risposta vuota o
  bloccata dai filtri del provider.
- **Attendi sempre il modello selezionato (es. Gemini 4 Argon)**: Kira non
  cambia modello; attende il ripristino della quota e riprova a rotazione sugli
  account del pool.

Ogni passaggio di account o di modello è segnalato da un **AVVISO** nella chat
e vale per quella richiesta: il modello selezionato per la chat non cambia. Un
identificativo ritirato (`gemini-3-pro-preview`, `gemini-2.5-*`, ritirati su
Vertex AI il 20 ottobre 2026) viene inoltre servito dal modello che lo
sostituisce quando Google risponde `404`.

## Kira Cloud

**Kira Cloud** (`kira_cloud`) è il servizio facoltativo di Kira Desktop che
mette a disposizione i modelli AI già pronti dentro l'applicazione: non devi
creare account presso altri fornitori né gestire chiavi API. Richiede un
account su [kiradesktop.com](https://kiradesktop.com) con un piano attivo.
Tutto il resto di Kira Desktop resta gratuito e utilizzabile con gli altri
provider descritti in questa guida.

### Accesso

In **Modelli → Kira Cloud** premi **Accedi o registrati nel browser**: si apre
il browser sulla pagina di accesso di kiradesktop.com, confermi il collegamento
del dispositivo e l'applicazione risulta collegata. **La password non viene mai
digitata dentro l'applicazione.** In alternativa premi **Accedi con un token**,
incolla il token di collegamento che trovi nella Console del tuo account e
premi **Collega**. Lo stesso pannello si apre anche dalla scheda **Accedi a
Kira** in fondo alla barra laterale e da **Accedi a Kira Account** nella riga di
stato del provider.

Sul computer Kira conserva solo il token di collegamento del dispositivo, in
un file del profilo locale leggibile solo dal tuo utente (`0600`). Puoi
scollegare il dispositivo dall'applicazione (**Esci dall'account**) o dalla Console, che
permette anche di rigenerare il token: in quel caso l'applicazione segnala la
sessione scaduta e chiede un nuovo accesso.

### Piano, quota del mese e limiti

Con un abbonamento Kira Cloud hai una **quota del mese**, indicata in
percentuale: vale per tutti i modelli di Kira Cloud e ogni modello ne consuma
una parte diversa. In più **Kira Eco** ha un **uso libero ogni giorno**, fino
a un limite, che non tocca la quota del mese e riparte a mezzanotte (ora
italiana). Non ci sono importi in euro né prezzi per token: vedi solo quanto
hai usato.

Il pannello **Kira Cloud** (**Kira Cloud · Account e quota del mese**) mostra
il piano attivo, la **quota del mese** (quanto ne hai usato e la data di
rinnovo), **Kira Eco oggi** e i limiti del piano, cioè quante richieste puoi
avere in corso contemporaneamente e quante al minuto. **Aggiorna i dati**
aggiorna l'account, i consumi e il catalogo dei modelli. Se il catalogo non
risponde, un avviso indica che vedi ancora gli ultimi dati disponibili.
**Gestisci il piano nella Console** porta alla pagina del
tuo account con un collegamento monouso, senza chiederti di nuovo la password.
La scheda dell'account in fondo alla barra laterale riporta piano e quota (per
esempio **Kira Start · quota 37%**); un clic sulla scheda apre questo pannello.

Se compare **Piano sospeso**, l’account resta collegato. La quota e il
credito sono nascosti finché il piano è sospeso. Apri **Gestisci il piano
nella Console** per verificare il rinnovo. In Kira Terminal puoi aprire la
Console con **C** da `/quota`. Quando il piano torna attivo, premi **Aggiorna
i dati** nel pannello Kira Cloud o riapri `/quota` nel terminale.

Con Kira Cloud attivo e l’account collegato, Kira Desktop e Kira Terminal
controllano il catalogo ogni 15 minuti e alla ripresa dalla sospensione.
L’orario locale dell’ultimo aggiornamento è nel pannello Kira Cloud e in
`/modello` nel terminale. Se una lettura fallisce, l’orario resta quello
dell’ultima lettura riuscita. Riapri il selettore del terminale per vedere
i dati aggiornati senza interrompere una scelta in corso.

Se il primo caricamento non riesce, nel terminale premi **Esc** e riprova
con `/modello`. Se Kira ha già letto il catalogo, puoi ancora consultare
l’ultimo elenco disponibile. Per verificare eventuali interruzioni apri
[Stato del servizio](https://status.kiradesktop.com/) dal pannello Kira Cloud.
Il collegamento funziona anche senza accedere all’account.

Quando il catalogo aggiornato non comprende più il modello della chat, Kira
ti invita a sceglierne un altro prima di inviare il messaggio. Con i comandi
da script, `MODEL_UNAVAILABLE` indica che devi scegliere un altro modello
con `--modello`.

Sotto il campo di scrittura, a destra della riga dei permessi, una riga
riporta **Quota del mese 37% · Kira Eco oggi 12%**: diventa ambra dall'80% e
rossa quando la quota è finita. Il suggerimento spiega che cosa consuma di più
(testi lunghi, file, immagini e agente); un clic apre un riquadro con le due
barre, la data di rinnovo, la parte usata da **Questa chat** (per esempio
**Questa chat: 0,4% della quota**) e la protezione della quota. Anche **Uso**
riporta la parte di quota di questa chat e dell'ultima richiesta.

Sopra il campo compare un avviso quando serve:

- **Hai usato l'80% della quota del mese**: propone **Passa a Kira Eco** per
  le richieste semplici; si chiude con la **×** fino al mese successivo.
- **La quota del mese è finita**: gli altri modelli di Kira Cloud si fermano
  fino al rinnovo, senza addebiti automatici. Resta Kira Eco con il suo uso
  libero di oggi; se Kira Local (anteprima) è acceso e ha almeno un modello
  sul disco, l'avviso propone anche **Usa Kira Local (anteprima)**.
- **Kira Eco di oggi è finito**: Kira chiede se **Continua con la quota del
  mese** (Kira Eco continua consumando la quota, fino a quando il suo uso
  libero riparte) oppure **Aspetto domani** (non viene inviato nulla).
- **Oggi la protezione della quota ha fermato Kira Cloud**: la protezione,
  attiva di serie, limita quanta quota del mese si può usare in un giorno; gli
  altri modelli riprendono il giorno dopo. Si disattiva dalla Console
  (**Apri la Console**).

Nel frattempo puoi continuare a lavorare con qualsiasi altro provider.

Un'app collegata a un servizio che non conta ancora per quota continua a
vedere il **credito** come prima: credito AI del mese disponibile e usato
nella valuta dell'account, **Questa chat: 0,02 €** sotto il campo (sotto il
centesimo **< 0,01 €**), e le richieste che si fermano quando il credito
finisce.

### Modelli

Il catalogo viene letto dal servizio e può cambiare nel tempo. Per ogni modello
l'applicazione mostra la finestra di contesto, le capacità (strumenti,
immagini, ragionamento, creazione di immagini, voce) e **quanto consuma della
quota del mese**: da uno a quattro pallini (**leggero**, **medio**, **alto**,
**molto alto**) e i messaggi stimati in un mese, da una chat nuova a una chat
che continua (per esempio **~300–1.100 messaggi al mese**); per i modelli che
creano immagini **circa N immagini al mese**, per i modelli vocali **circa N
ore al mese**. Kira Eco è indicato in verde con il suo uso libero ogni giorno.
Sono stime del servizio con una richiesta tipica: testi lunghi, file, immagini
e agente consumano di più. L'ordinamento **Consumo più leggero** e **Consumo
più alto** segue la stessa misura. Con un servizio che conta ancora a credito
compare invece il prezzo: per milione di token, indicativo per immagine,
oppure al minuto o per 1.000 caratteri per i modelli vocali. Le descrizioni
seguono la lingua dell'interfaccia. Puoi
scegliere un modello diverso per ogni chat, cambiarlo a metà conversazione e usare più
modelli in parallelo in chat diverse, entro il limite di richieste
contemporanee del piano. `kira-auto` e `kira-eco` sono due scelte rapide: un
modello equilibrato per il lavoro di tutti i giorni e uno leggero, con l'uso
libero ogni giorno.

Per ogni modello il catalogo dice anche se chi lo esegue può conservare i dati
dopo la risposta: **Conservazione zero** (Kira Cloud manda le richieste solo a
server che non conservano testi, immagini e audio dopo la risposta), **Senza
conservazione zero**, con il periodo tra parentesi quando è dichiarato, oppure
**Non dichiarato**. Kira mostra le parole del catalogo nell'elenco dei modelli,
sulle schede e nella riga sotto il campo di scrittura; il filtro
**Conservazione zero** lascia solo i modelli che non conservano i dati. Se il
catalogo non lo dice, Kira non mostra niente.

### Strumenti, contesto e ragionamento

Gli strumenti sono eseguiti da Kira con i permessi, la modalità e le
approvazioni del progetto, come per gli altri provider gestiti da Kira. Il
contesto della chat è mantenuto e compattato da Kira in base alla finestra del
modello scelto. Con i modelli che lo prevedono, il riepilogo del ragionamento
compare nella chat. I livelli di ragionamento sono quelli che Kira Cloud indica
per ciascun modello: **spento** compare solo dove il ragionamento si può
spegnere, e un livello salvato che il modello non accetta lavora al più vicino
che accetta.

### Immagini: creazione e modifica

Alcuni modelli del catalogo creano e modificano immagini. Nelle schede sono
indicati come **Crea e modifica immagini** (oppure **Crea immagini da una
descrizione**, se il modello non accetta immagini in ingresso) e mostrano
quante immagini si possono creare circa con la quota del mese. Si usano come gli altri modelli: scegli il
modello nella chat e descrivi l'immagine che vuoi.

- **Creare.** Scrivi la descrizione e invia. Se nella richiesta indichi un
  formato standard (per esempio `16:9`, `1:1`, `9:16`, `4:3`), Kira lo
  comunica al modello come proporzione dell'immagine; se il modello non lo
  prevede, viene usato il formato più vicino.
- **Modificare un'immagine tua.** Allega l'immagine (fino a quattro, o meno
  se il modello ne accetta meno: in quel caso Kira te lo dice prima di
  inviare) e scrivi che cosa cambiare: le immagini allegate sono il
  riferimento della richiesta.
- **Continuare a modificare.** Senza nuovi allegati, la richiesta successiva
  nella stessa chat parte dall'ultima immagine generata: puoi scrivere
  «rendila più luminosa» o «aggiungi il logo in alto». Per ripartire da zero
  apri una nuova chat.

Ogni richiesta deve dire per intero che cosa vuoi: il modello vede le immagini
di riferimento, non i messaggi precedenti della chat. Con i modelli che non
accettano immagini in ingresso ogni richiesta è quindi indipendente dalle
altre.

L'immagine compare nella risposta, con il pulsante **Apri**. Quando il
progetto consente la scrittura e la richiesta è in modalità **Esegui**, il
file originale viene salvato in `generated_images/` nella cartella del
progetto e registrato tra gli artefatti. Negli altri casi (progetto in sola
lettura, modalità **Pianifica** o **Revisione**) resta nei dati privati di
Kira e si apre comunque dalla chat. L'anteprima mostrata e l'immagine riusata
come riferimento sono una copia PNG privata, ridotta se necessario a 2048
pixel sul lato lungo.

Un modello per immagini riceve solo la richiesta che hai appena scritto e le
immagini di riferimento: non riceve i messaggi precedenti della chat, le
istruzioni dell'agente, il contesto del progetto né gli strumenti, e non legge
o modifica i file. Ogni immagine usa una parte della quota del mese; quella
indicata è la parte comunicata dal servizio a fine risposta. La generazione
può richiedere anche qualche minuto. Quando il servizio segnala che
l'immagine non è stata creata, la quota non viene toccata. Kira ripete da sola
soltanto le richieste che il servizio dichiara non riuscite per sovraccarico;
in ogni altro caso **non ripete la richiesta**, per non usare la quota due
volte: decidi tu se inviarla di nuovo.

### L'editor delle immagini

Sotto ogni immagine creata da Kira Cloud, accanto ad **Apri**, c'è
**Modifica**. In una chat di Kira Cloud c'è anche sulle tue foto: su quella
allegata nel campo di testo, prima di inviare (accanto a **Rimuovi**), e su
quelle dei messaggi già inviati. Apre l'editor al posto della chat (la barra
laterale resta, ridotta alle icone); **Torna alla chat** o **Esc** lo chiudono.
Se hai colorato una zona che non hai ancora inviato, Kira chiede prima di
lasciarla.

- **In alto**: il modello che farà la modifica, con l'etichetta della
  conservazione dei dati che il catalogo indica per quel modello: al passaggio
  del mouse compare la spiegazione, come sotto il campo di testo, e in una
  finestra molto stretta resta lo scudo, con le parole e la spiegazione al
  passaggio del mouse. Nella tendina dei modelli ogni modello ha lo scudo e le
  parole in colonna, come nella tendina della chat; **Prima** e
  **Dopo** per confrontare la versione scelta con quella da cui è partita;
  **Salva una copia…** per salvarla in PNG dove scegli tu.
- **A sinistra, gli strumenti**:
  - **Descrivi**: scrivi che cosa cambiare; il modello rifà l'immagine partendo
    da questa.
  - **Stile**: scegli uno stile (Acquerello, Fumetto, Pittura a olio, Matita,
    Neon, Pixel art, Argilla 3D, Foto realistica) o scrivine uno tuo;
    **Mantieni la composizione** chiede di non spostare gli elementi.
  - **Seleziona**: colora con il pennello la zona da cambiare e scrivi che cosa
    metterci. **Gomma** toglie parti della selezione, **Annulla tratto**
    l'ultimo tratto, **Annulla selezione** tutta la zona.
  - **Cancella**: passa il pennello su ciò che vuoi togliere; il testo è
    facoltativo.
  - **Formato**: scegli il formato nuovo; l'anteprima mostra le zone che il
    modello riempie.
- **In basso**: **+** aggiunge immagini di riferimento, poi il campo di testo e
  **Modifica · circa X% della quota** con la stima della quota che userà.
- **A destra, Versioni**: l'originale e ogni modifica, con lo strumento e la
  parte di quota usata davvero. La versione scelta è il punto di partenza della modifica
  successiva.

Gli strumenti che un modello non ha restano visibili ma spenti, con il motivo:
**Non ancora provato con questo modello**, **Questo modello non accetta
immagini** o **Questo modello accetta una sola immagine**. Kira propone il
modello che ha creato l'immagine se sa modificarla, altrimenti Nano Banana 3
(anche per le tue foto). Il modello scelto nell'editor diventa il modello della
chat.

Con una foto del campo di testo, la prima modifica la manda con il suo messaggio
e la toglie dal campo di testo, così non parte due volte. In una chat nuova,
non ancora salvata, la prima modifica salva anche la chat, come il primo
messaggio, con il modello scelto nell'editor; se la chat non si salva la
modifica non parte e la foto resta nel campo di testo. Nelle versioni
l'originale è **Originale · la tua foto**. Una foto più grande di 2048 pixel
sul lato lungo arriva al modello ridotta, insieme alla zona colorata, e una
riga lo dice: con **Descrivi**, **Stile** e **Formato** l'immagine nuova ha la
risoluzione del modello, più bassa; con **Seleziona** e **Cancella** il resto
della foto resta a piena risoluzione e solo la zona cambiata ha quella del
modello. Una foto molto dettagliata si riduce ancora finché le immagini della
modifica stanno nei limiti. Dove la foto è trasparente, la trasparenza resta.
Se Kira ha ridotto la foto per allegarla (la scheda dice «ridotta da …»),
l'originale delle modifiche è la foto come Kira l'ha salvata: «piena
risoluzione» e **Salva una copia…** hanno quella misura, non quella del file
sul computer, che non cambia mai. Le immagini di riferimento aggiunte con **+**
si riducono allo stesso modo, quanto serve per stare nei 16 MiB della
modifica.

Ogni modifica è un messaggio normale della stessa chat: il testo è il nome
dello strumento e la sua frase fissa con le tue parole, nella lingua
dell'interfaccia, e le immagini sono allegati espliciti (al massimo quattro e
16 MiB in tutto). **Descrivi** e **Stile** inviano la versione scelta;
**Seleziona** e **Cancella** anche una sua copia con la zona evidenziata in
magenta, che vede solo il modello; **Formato** invia la versione posata su una
tela del formato nuovo, e il formato viaggia come scelta esplicita, mai letto
dal testo. Selezioni, copie evidenziate, copie ridotte e tele sono preparate
sul computer, tra le copie private di Kira in `image-attachments/`, e non si
possono modificare a loro volta. Quando la risposta
arriva, Kira rimette i pixel originali fuori dalla zona (o nel riquadro della
tela): cambia solo ciò che hai indicato. Se il modello ha ridisegnato anche il
resto, Kira tiene la sua immagine e lo scrive: «Il modello ha cambiato anche il
resto: ho tenuto la sua immagine». L'originale non viene mai modificato.

La stima prima dell'invio («circa») tiene conto dell'immagine e di ogni
immagine inviata; la parte vera è quella comunicata dal servizio a fine
risposta e compare nelle versioni. Se il modello rifiuta la richiesta per le
sue regole sui contenuti, se la quota del mese è finita, se la protezione
della quota l'ha fermata per oggi o se il modello non è disponibile, l'editor
lo dice a parole. Se il modello non consegna l'immagine la quota non viene
toccata e Kira non riprova da sola: **Riprova** è una richiesta nuova e usa di
nuovo la quota. Con un servizio che conta ancora a credito l'editor mostra gli
importi in euro al posto della quota.

Con Kira Cloud spento l'editor si apre lo stesso, ma non parte niente: la riga
**Kira Cloud è spento** offre **Accendi Kira Cloud**.

Con la tastiera, **Tab** passa da un controllo all'altro, **Invio** e
**Spazio** li premono ed **Esc** torna alla chat. **Descrivi**, **Stile** e
**Formato** si usano per intero da tastiera; il pennello di **Seleziona** e
**Cancella** si usa con il mouse, la penna o il tocco.

### Voce: testo letto ad alta voce

Alcuni modelli del catalogo sono **modelli vocali**: leggono ad alta voce il
testo che scrivi e rispondono con un audio. In **Modelli** li trovi con il
filtro **Audio**; nel selettore della chat hanno l'icona a onda. Si usano come
gli altri modelli: scegli il modello nella chat e scrivi il testo da leggere.

Con un modello vocale sotto il messaggio compare la barra **Voce**. Mostra solo
i controlli che quel modello offre, come li dichiara il catalogo:

- **Voce**: l'elenco delle voci, con lingua e genere dove sono noti. Alcune
  voci leggono qualunque lingua, altre solo la propria: con molte voci puoi
  filtrarle per lingua. Alcuni modelli hanno una sola voce, quella predefinita.
- **Lingua**: per i modelli che permettono di indicarla; **Automatica** la
  lascia decidere al modello.
- **Velocità**: un cursore entro i limiti del modello.
- **Indicazioni di stile**: una frase come «tono calmo e caldo, ritmo lento».
- **Espressioni**: una tavolozza di pause, suoni, emozioni e modi di dire, che
  Kira inserisce nel testo **nella sintassi di quel modello** (per esempio
  `[pause]`, `<laugh>` o `<whisper>…</whisper>`), nel punto del cursore o
  attorno al testo selezionato. Alcuni modelli accettano anche indicazioni
  scritte con parole tue.
- **Dialogo**, solo per i modelli che lo prevedono: due voci, A e B, che si
  alternano. Scrivi una battuta per riga, «A: …» e «B: …»; un'indicazione per
  la singola battuta va tra parentesi, per esempio «B (sorpreso): Sei tu?».

Sotto la barra vedi i caratteri usati sul massimo del modello, la **quota
stimata** (per esempio **circa 0,3% della quota**) e la durata indicativa. La
stima compare subito; dopo una breve pausa nella scrittura Kira chiede a Kira
Cloud la sua stima, che non blocca né usa la quota. Per i modelli il cui
consumo dipende dalla durata dell'audio la stima è indicativa («circa»).
Espressioni e indicazioni di stile **contano come testo**. Per un audio lungo
Kira chiede conferma prima di inviare («Questo audio userà circa … della quota
del mese»). Con un servizio che conta ancora a credito la stima e la conferma
sono in euro (conferma sopra 0,10 € a messaggio).
Un testo più lungo del massimo del modello non viene inviato: Kira ti chiede di
dividerlo in messaggi più brevi.

La risposta è un **lettore** nella chat: riproduci, metti in pausa e riprendi,
**Salva con nome…** per tenerne una copia dove vuoi. Sotto il lettore ci sono la
ricevuta (voce, caratteri, parte della quota usata davvero, comunicata dal
servizio) e la dicitura **Voce sintetica
generata con AI**. Quando il progetto consente la scrittura e la richiesta è in
modalità **Esegui**, il file viene salvato in `generated_audio/` nella cartella
del progetto e registrato tra gli artefatti, come le immagini in
`generated_images/`. Negli altri casi (progetto in sola lettura, modalità
**Pianifica** o **Revisione**) resta nei dati privati di Kira e si ascolta
comunque dalla chat. Il file WAV contiene nei metadati la marcatura «voce
sintetica generata con intelligenza artificiale»: si perde se converti il file
in un altro formato.

La riproduzione non richiede componenti aggiuntivi: su Windows usa il modulo
`winsound` di Python, su Linux il primo programma disponibile tra `pw-play`
(PipeWire), `paplay` (PulseAudio) e `aplay` (alsa-utils). Se nessuno è
presente, Kira lo dice: salva il file e aprilo con un altro lettore.

Un modello vocale legge e basta: riceve solo il testo del messaggio e le scelte
della barra **Voce**, non i messaggi precedenti, le istruzioni dell'agente, il
contesto del progetto né gli strumenti. Puoi alternarlo ai modelli di testo
nella stessa chat: un modello di testo scelto dopo sa che quel testo è stato
letto ad alta voce. Non sono disponibili la clonazione della voce né l'uso di
audio di riferimento. Se il catalogo indica per un modello una **corsia
gratuita**, quando è disponibile l'audio non usa la quota e la ricevuta lo
dice; la stima mostra sempre il consumo pieno. Come per le immagini, Kira ripete da sola soltanto le
richieste che il servizio dichiara non riuscite per sovraccarico.

### Che cosa viene inviato

Kira Cloud riceve il contenuto delle richieste che invii (testo, file e
immagini che scegli di allegare, immagini generate riusate come riferimento,
risultati degli strumenti, testo da leggere e scelte della barra **Voce**) per
generare la risposta, e la lingua dell'interfaccia. I file dei tuoi progetti, la memoria e le impostazioni restano sul
tuo computer. L'informativa completa è su
[kiradesktop.com/privacy](https://kiradesktop.com/privacy).

## Endpoint compatibile OpenAI

Il provider **Endpoint compatibile OpenAI** (`openai_compatible`) collega Kira a
un server di modelli locale che parla le Chat Completions di OpenAI:
**llama-server** (llama.cpp), **LM Studio**, **Jan**, **vLLM** e simili. Kira non
avvia né scarica il server: lo avvii tu, con il modello che vuoi.

### Collegamento

Il provider è **spento di serie**: nell'Hub compare come «Endpoint compatibile
OpenAI · Off» e Kira non contatta nessun server finché non lo accendi con
l'interruttore in **Impostazioni → Connessioni → Endpoint compatibile OpenAI**
o con **Attiva provider** nell'Hub. Se è acceso e all'indirizzo non risponde
nessun server, Kira lo dice con un messaggio tradotto («Nessun server risponde
a …»): avvia il server o cambia indirizzo.

In **Impostazioni → Connessioni → Endpoint compatibile OpenAI**:

- **Indirizzo base**: di serie `http://127.0.0.1:8080/v1`, l'indirizzo di
  llama-server. LM Studio di solito usa `http://127.0.0.1:1234/v1`. `http://`
  è accettato solo verso questo computer (`127.0.0.1`, `::1`, `localhost`) e le
  reti private (`10.x`, `172.16-31.x`, `192.168.x`); per ogni altro server serve
  `https://`. L'indirizzo non può contenere credenziali né parametri.
- **Chiave (facoltativa)**: solo se il server la richiede (per esempio
  `llama-server --api-key`). È salvata nel profilo privato di Kira
  (`$XDG_CONFIG_HOME/kira/openai-compatible/account.json`, permessi `0600`),
  oscurata nei log e mai mostrata: il pannello dice solo se c'è. Il campo vuoto
  mantiene la chiave se protocollo, host e porta restano gli stessi. Se cambi
  uno di questi valori, Kira rimuove la vecchia chiave. Inserisci quella del
  nuovo server se la richiede. **Rimuovi chiave** cancella la chiave salvata.
- **Finestra di contesto se il server non la dichiara**: vedi sotto.

**Salva endpoint** applica le modifiche; poi aggiorna il catalogo in **Modelli →
Endpoint compatibile OpenAI**.

### Modelli e finestra di contesto

I modelli vengono da `GET /v1/models`. La finestra di contesto è, nell'ordine:

1. quella che il server dichiara: per llama-server
   `default_generation_settings.n_ctx` di `/props` (cioè il contesto di ogni
   slot, scelto con `-c` e `--parallel`), per vLLM `max_model_len` di
   `/v1/models`;
2. la **Finestra di contesto** indicata nelle impostazioni;
3. altrimenti **4.096 token**, dichiarati come «presunti» nel pannello
   **Contesto e memoria**.

Se il tuo server ha una finestra più grande e non la dichiara (LM Studio, Jan),
indicala nelle impostazioni: con 4.096 token presunti Kira compatta molto
presto.

### Contesto e compattazione

Come per Ollama, la chat ha un contesto gestito da Kira, compattato **prima** di
riempire la finestra: stessi livelli, stesse garanzie e stesso pannello
**Contesto e memoria** (vedi [Contesto, finestra e ragionamento
interno](#contesto-finestra-e-ragionamento-interno)). La soglia è la stessa
impostazione, **Soglia di compattazione dei modelli locali**, e vale per
Ollama e per questo provider; l'interruttore **Compatta le chat dei modelli
locali** la spegne per entrambi. Per tarare la stima Kira usa
`usage.prompt_tokens` della risposta. Se il server rifiuta comunque una
richiesta perché il contesto è pieno (llama-server: `exceed_context_size_error`),
Kira compatta e la invia di nuovo una volta. Con la compattazione spenta, i
vecchi risultati degli strumenti vengono accorciati come con OpenRouter.

### Strumenti

Gli strumenti di Kira vanno nel campo `tools` della richiesta e vengono
verificati al primo uso con la stessa prova senza effetti di Ollama
(`kira_probe`). Se il server rifiuta il campo `tools`, la chat mostra un
**AVVISO** che lo dice e continua senza strumenti. Il caso più comune è
**llama-server avviato senza `--jinja`**: gli strumenti funzionano solo con
`--jinja` e un modello il cui modello di chat supporta le chiamate agli
strumenti. Le immagini allegate non sono supportate; gli screenshot del Browser
vanno al modello solo se `/props` di llama-server dichiara la visione.

### Ragionamento, impostazioni e limiti

- Il ragionamento che il server invia (`reasoning_content`, per esempio con
  `--reasoning-format`) compare nel **Riepilogo del ragionamento**. Kira non
  offre livelli di ragionamento: dipendono da come hai avviato il server.
- La chat può salvare **temperatura** e **seed**; il **Contesto richiesto**
  (`num_ctx`) non c'è, perché la finestra la decide il server.
- Kira chiede `stream_options.include_usage` per avere i conteggi dei token; se
  il server rifiuta un campo facoltativo (`stream_options`, `temperature`,
  `seed`, `response_format`) la richiesta viene ripetuta una volta senza.
- Un server che sta ancora caricando il modello (HTTP `503`) viene riprovato
  dopo 1,5, 3,5 e 7 secondi.
- Con un server su questo computer o in rete privata valgono l'**attesa massima
  senza dati** e la **lunghezza massima di una risposta** dei modelli locali,
  con l'avanzamento nella riga di stato (vedi
  [Risposte lunghe](#risposte-lunghe-attesa-avanzamento-e-tetto)); con un server
  remoto in `https://` Kira attende 600 secondi senza dati e chiede al massimo
  16.384 token per risposta.
- Team e immagini allegate non sono ancora disponibili con questo provider.

## Claude API

Il provider **Claude API** (`claude_api`) usa i modelli Claude direttamente
dall'API di Anthropic, con la libreria ufficiale di Anthropic per Python
(`anthropic`), sempre in streaming. Si paga a consumo con i crediti API della
Console di Anthropic; funzionano anche i crediti API inclusi nei piani Claude
Max, Ultra e Team.

### Collegamento

Il provider è **spento di serie**: nell'Hub compare come «Claude API · Off» e
Kira non contatta Anthropic finché non lo accendi con l'interruttore in
**Impostazioni → Connessioni → Claude API** o con **Attiva provider** nell'Hub.

Le credenziali, nell'ordine:

1. la **chiave salvata in Kira** nel campo **Chiave API di Anthropic**
   (**Salva** / **Rimuovi**). È nel profilo privato di Kira
   (`claude-api/account.json`, permessi `0600`), oscurata nei log e mai
   mostrata;
2. altrimenti quello che trova la libreria di Anthropic: la variabile
   `ANTHROPIC_API_KEY` (o `ANTHROPIC_AUTH_TOKEN`) dell'ambiente del servizio,
   oppure l'accesso fatto con `ant auth login`.

La riga di stato del pannello dice **quale** credenziale usano le richieste
(mai il suo valore), quanti modelli ha trovato o l'errore, tradotto. Senza
nessuna credenziale dice «Non configurato», senza avviso giallo. Il pulsante
**Crea una chiave nella Console** apre
`https://platform.claude.com/keys/api-keys`.

Se in un'installazione manca la libreria di Anthropic, il provider dice
«Manca la libreria di Anthropic: aggiorna Kira» e il servizio parte comunque.

### Modelli

I modelli vengono da `client.models.list()`: il nome è `display_name`, la
finestra di contesto `max_input_tokens`, l'uscita massima `max_tokens`; il modo
di ragionare, i livelli di effort e le immagini vengono dalle `capabilities` del
modello e, se mancano, dalle stesse regole di Claude su Vertex AI. Nel
selettore un modello compare come «Claude API · Claude Opus 5.5». Il modello
predefinito è `claude-opus-5-5`.

### Ragionamento ed effort

- **Opus 5.5** (e Fable): il ragionamento è sempre acceso. Scegli l'effort
  (`low` … `max`); di serie è `medium`. Se la chat aveva «off», Kira usa `low`.
- **Sonnet 5.5**: «off» diventa `thinking: between_tools` (il modello ragiona
  solo tra una chiamata di strumento e l'altra); l'effort arriva al massimo a
  `high`.
- **Haiku 5.5** e gli altri modelli: come Claude su Vertex AI (con «off» il
  ragionamento è spento).
- Il riassunto del ragionamento (`display: "summarized"`) compare nel
  **Riepilogo del ragionamento**.
- Kira non invia mai `temperature`, `top_p` o `top_k` (la versione dell'API
  2026-10-21 li rifiuta: la chat non può salvarli) e lascia `tool_choice` su
  `auto`.

### Lunghezza delle risposte

Ogni risposta può arrivare all'uscita massima del modello, **al più 64.000
token**, ridotta dal limite di Kira sulla lunghezza dell'uscita (circa 4 byte
per token). Con lo streaming le risposte lunghe non scadono; 64.000 token sono
il punto di partenza che Anthropic indica per i turni lunghi con strumenti e
bastano per scrivere un file grande con `write_file`.

### Strumenti

Gli strumenti li esegue Kira, con i permessi e le approvazioni del progetto.
Ogni strumento ha `eager_input_streaming`: l'input arriva mentre il modello lo
scrive e la riga di stato mostra «Il modello sta scrivendo con write_file
(percorso) · N caratteri». Kira legge l'input come JSON rigoroso e lo confronta
con lo schema dello strumento **prima** di eseguirlo: un input incompleto o non
valido non viene eseguito, e Claude riceve un risultato con `is_error` e
`INVALID_JSON` per riprovare. Se la risposta si ferma per `max_tokens` o per un
rifiuto, nessuno strumento di quella risposta viene eseguito.

### Storia, cache e compattazione

Opus 5.5, Sonnet 5.5 e Fable legano ogni blocco di ragionamento alla
conversazione che l'ha prodotto: `system`, strumenti e messaggi precedenti
devono tornare identici, byte per byte. Per questo la chat ha una **storia
propria che cresce solo in coda** («append-only»):

- ogni messaggio va all'API una volta e poi resta com'era; i blocchi di
  ragionamento tornano identici, con la loro firma, nei giri di strumenti e
  nei turni successivi;
- la storia è salvata con lo stato del contesto della chat (pannello
  **Contesto e memoria**), in un formato proprio (`claude_messages_v1`);
- il contesto stabile (istruzioni del progetto, note) apre la storia; se cambia,
  la nuova versione viene aggiunta al turno dopo invece di riscrivere
  l'inizio; il contesto del turno resta nella storia, com'è stato inviato;
- ogni richiesta chiede `thinking.block_binding.prefix_mismatch_behavior =
  "drop_block"` (beta `thinking-binding-controls-2026-08-01`): se qualcosa
  cambia lo stesso, l'API scarta quel ragionamento invece di rifiutare la
  richiesta, e ogni scarto (`input_transformations`) finisce nel log del
  servizio.

La cache usa al massimo quattro punti (system, ultimo strumento, fine della
risposta precedente, fine della richiesta), con durata di 5 minuti o di 1 ora
secondo la pausa, come Claude su Vertex AI e OpenRouter.

La **compattazione** ha la stessa soglia di Claude su OpenRouter: 1,8 volte la
finestra in caratteri, al più 360.000, cioè **120.000 token** per Opus 5.5
(finestra di 1M), mai più di metà della finestra. Avviene solo tra un turno e
l'altro, mai a metà di un giro di strumenti: Claude riassume la storia
(leggendola dalla cache) e la storia riparte dal contesto stabile più il
riassunto. Con Opus 5.5 una richiesta di 120.000 token costa circa 0,024 $ se
letta dalla cache, 0,48 $ senza cache, 0,60 $ se scritta nella cache di 5
minuti (0,96 $ in quella di 1 ora), più l'uscita a 20 $ per milione di token.
**Compatta ora** in **Contesto e memoria** la avvia a mano.

### Errori e rifiuti

Gli errori dell'API diventano messaggi tradotti, mai il testo inglese della
libreria: chiave non valida (401), **«Credito API esaurito: si rinnova con il
piano o si ricarica nella Console»**, limite di spesa dell'organizzazione,
troppe richieste (429, con l'attesa indicata da `retry-after`), crescita
dell'uso troppo rapida (ramp limit), server sovraccarichi (529), modello non
trovato (404). La libreria riprova da sola al massimo due volte; Kira non
aggiunge altri tentativi.

Se Claude rifiuta di continuare (`stop_reason: "refusal"`), la chat lo dice con
la categoria e la spiegazione di `stop_details`, e nessuno strumento di quella
risposta viene eseguito. Il **fallback lato server** (il passaggio automatico a
un altro modello quando uno rifiuta) **non è attivo**: cambierebbe modello a metà
chat, il ragionamento di Opus 5.5 verrebbe scartato, la storia «append-only»
diventerebbe più fragile, la richiesta sarebbe pagata al prezzo dell'altro
modello e Haiku 5.5 non lo prevede.

### Costi

Kira calcola il costo di ogni richiesta dall'`usage` di Claude, in dollari per
milione di token:

| Modello | Ingresso | Scrittura cache 5 min | Scrittura cache 1 ora | Lettura cache | Uscita |
| --- | --- | --- | --- | --- | --- |
| Opus 5.5 | 4 | 5 | 8 | 0,20 | 20 |
| Sonnet 5.5 | 2 | 2,50 | 4 | 0,10 | 10 |
| Haiku 5.5 (fino a 100K di ingresso) | 0,10 | 0,125 | 0,20 | 0,01 | 0,50 |
| Haiku 5.5 (oltre 100K) | 0,50 | 0,625 | 1 | 0,05 | 2,50 |
| Fable 5.2 | 8 | 10 | 16 | 0,20 | 40 |

### Limiti

- Team non è ancora disponibile con questo provider.
- Le immagini allegate vanno a Claude come blocchi immagine; gli screenshot del
  Browser restano nella storia della chat.

## Kira Local (anteprima)

Il provider **Kira Local (anteprima)** (`kira_local`) fa girare su questo
computer i modelli che **Ollama** ha già scaricato, con **llama-server** di
[llama.cpp](https://github.com/ggml-org/llama.cpp). A differenza
dell'endpoint compatibile OpenAI non devi avviare niente: Kira scarica il
motore, avvia llama-server quando serve e lo spegne. È un'anteprima ed è
**spento di serie**.

### Accenderlo

In **Impostazioni → Connessioni → Kira Local (anteprima)** attiva **Mostra Kira
Local (anteprima) nel selettore dei modelli**. Da quel momento «Kira Local
(anteprima)» compare nel selettore dei modelli e in **Modelli**; finché è spento
non compare e una chat non può usarlo. Spegnendolo, llama-server si ferma subito;
le chat restano e tornano utilizzabili quando lo riaccendi.

Il pannello mostra anche quale motore serve a questo computer e quanti MB pesa,
se è già installato, quale modello è in esecuzione e con quale contesto, l'ultimo
piano di carico con i suoi avvisi, i pulsanti **Spegni ora** e **Reinstalla il
motore** e la prova **Ottimizza per questo PC** (vedi [Kira Tune](#kira-tune-il-modello-diviso-bene-tra-gpu-e-ram)).

### Che cosa scarica, da dove e dove lo mette

- Al primo messaggio Kira scarica, **una sola volta**, la build di llama.cpp
  fissata per questa versione di Kira (oggi `b13120`) dalle release ufficiali di
  `ggml-org/llama.cpp` su GitHub. La scelta è automatica: **CUDA 12.4** con una
  GPU NVIDIA e un driver abbastanza recente (Windows, circa 770 MB con le
  librerie CUDA), **Vulkan** con le altre GPU e con NVIDIA su Linux (circa 40
  MB), **solo processore** come ultima risorsa (circa 25 MB).
- La chat mostra l'avanzamento in una riga **KIRA LOCAL (ANTEPRIMA)** (MB scaricati, poi
  estrazione, controllo, avvio). **Ferma** annulla lo scaricamento senza
  lasciare file a metà; il messaggio successivo riparte da capo.
- Prima di estrarre, Kira controlla dimensione e SHA-256 di ogni archivio, che
  sono scritti nel codice di Kira; poi estrae solo file normali dentro la
  cartella del motore, e scrive a velocità moderata per non bloccare i dischi
  lenti.
- Il motore va nel profilo di Kira: `%LOCALAPPDATA%\Kira\data\local-engine\engine\`
  su Windows, `~/.local/share/kira/local-engine/engine/` su Linux. Il registro di
  llama-server è in `…\state\local-engine\llama-server.log` (al massimo 2 MB,
  più la versione precedente; la chiave non vi compare mai).
- **Controllo d'integrità.** All'installazione Kira salva lo SHA-256 di ogni
  file estratto. Prima del primo avvio di ogni sessione di Kira li ricontrolla:
  se un file è cambiato, è stato aggiunto o manca, Kira non avvia il motore e lo
  dice. **Reinstalla il motore** lo cancella, e il messaggio successivo lo
  scarica di nuovo.

### I modelli: quelli di Ollama, senza copiarli

- L'elenco mostra i modelli che Ollama ha sul disco, letti dai suoi file anche
  con Ollama spento: Kira non chiama mai Ollama. Li cerca nella cartella di
  `OLLAMA_MODELS`, se impostata, altrimenti in `%USERPROFILE%\.ollama\models`
  (Windows) o `~/.ollama/models` (Linux). Compaiono solo i modelli GGUF che
  llama-server può caricare.
- Kira legge solo l'intestazione dei file GGUF e crea dei **collegamenti
  fisici** (hard link) ai file di Ollama in `…\data\local-engine\models\<modello>\`,
  con i nomi che llama.cpp vuole per i modelli divisi in più parti. Nessuna
  copia: il modello non occupa altro spazio. Per questo il modello e il profilo
  di Kira devono stare sullo stesso disco; se non è così Kira lo dice e non
  copia nulla.
- **Spazio su disco.** Un file resta sul disco finché esiste almeno un
  collegamento che lo indica. Se togli un modello da Ollama (`ollama rm`), i suoi
  GB **restano occupati** finché esiste il collegamento di Kira. Per liberarli,
  con Kira Local spento, cancella la cartella del modello in
  `local-engine\models\`: i file di Ollama non vengono mai toccati.
- Il contesto è quello del Modelfile di Ollama (`num_ctx`), oppure 16.384 token
  se manca, mai oltre quello con cui il modello è stato addestrato. Per una chat
  si può cambiare con **Contesto richiesto** nel pannello di lavoro (32K, 128K,
  256K), come con Ollama: llama-server riparte con il nuovo contesto.

### Come Kira avvia llama-server

- Un server alla volta, solo su `127.0.0.1`, su una porta libera scelta a caso,
  con una chiave nuova a ogni avvio (passata nell'ambiente, mai sulla riga di
  comando), senza interfaccia web e con `--offline`. Kira aspetta che sia pronto
  e verifica che rifiuti le richieste senza chiave.
- I parametri vengono dal **piano di carico di Kira Tune**, calcolato a ogni
  avvio con la memoria libera in quel momento (vedi sotto): strati sulla GPU,
  esperti in RAM (`--n-cpu-moe`), contesto, micro-batch (`--ubatch-size`,
  `--batch-size`), thread pari ai core fisici, cache KV in `q8_0` e flash
  attention, un solo slot. La tabella `per_layer_token_embd`, se il modello ce
  l'ha, resta in RAM; il proiettore delle immagini, se c'è, viene caricato con
  `--mmproj`.
- llama.cpp `b13120` ha una sua regolazione automatica, `--fit`, attiva di
  serie: prima di caricare il modello rimisura la memoria e cambia i valori non
  impostati. Kira li imposta tutti e la spegne (`--fit off`), così gira proprio
  il piano che Kira ha calcolato e mostrato.
- Lo stesso server risponde ai messaggi successivi finché modello e contesto
  richiesto restano uguali; con un altro modello o un altro contesto Kira lo
  riavvia. Se un'altra chat sta ancora ricevendo una risposta da un modello
  diverso, Kira lo dice e non la interrompe.

### Kira Tune: il modello diviso bene tra GPU e RAM

Molti modelli non entrano tutti nella memoria della GPU (per esempio un MoE da
35B su una RTX 3060 da 12 GB). Kira Tune decide come dividerli prima di ogni
avvio, leggendo solo l'intestazione del file GGUF:

- **Misura il PC a server fermo.** Prima di avviare (o riavviare) un modello,
  Kira ferma il suo llama-server e poi misura VRAM libera, RAM disponibile, core
  fisici e tipo di disco. Così la memoria occupata dal vecchio server non
  sembra usata da altri programmi.
- **Calcola il piano.** Sulla GPU vanno la cache KV, il buffer di calcolo,
  attenzione e parti condivise di ogni strato e l'output, più la memoria che usa
  il driver stesso (circa 256 MB); nello spazio che resta, quanti più strati di
  esperti possibile, gli altri in RAM. Kira lascia sempre libero almeno **1 GB
  della GPU** per il desktop, il browser e la sua finestra; se non sa quanta
  memoria della GPU è libera, considera già occupato 1 GB. La testa per la
  previsione di più token (MTP), che llama.cpp non carica, non viene contata.
  Se la VRAM non basta il contesto scende, fino a 32K. Se la VRAM è stretta, il
  **proiettore delle immagini resta in RAM** (`--no-mmproj-offload`): la visione
  funziona, più lentamente, e la GPU tiene qualche strato di esperti in più.
- **Micro-batch.** Kira usa 1024 invece di 512 se entra con lo stesso contesto e
  costa al massimo due strati di esperti in RAM: la lettura dei testi lunghi è
  più veloce del 30-50%.
- **Avvisi.** Contesto ridotto, proiettore in RAM, modello solo in parte sulla
  GPU, RAM al limite, cache delle chat ridotta o spenta, file di paging da
  allargare, GPU già occupata da altri programmi, configurazione di Kira Tune in
  uso: compaiono nella riga **KIRA LOCAL (ANTEPRIMA)** della chat all'avvio e in
  **Impostazioni → Connessioni → Kira Local (anteprima)**, con l'ultimo piano (contesto, GB
  di GPU e di RAM, esperti in RAM).

### La memoria che cresce con l'uso

Mentre lavora, llama-server tiene in RAM due cose che all'avvio sono vuote e poi
crescono. Kira le conta entrambe e le limita, passando sempre i valori a
llama-server:

- **La cache delle chat** (`--cache-ram`). Quando arriva un'altra chat, quella
  che llama-server ha in lavorazione viene copiata in RAM; se torna, viene
  ripresa da lì invece di essere riletta da capo: su una chat lunga si
  risparmiano da decine di secondi a qualche minuto. llama.cpp le dà fino a
  8 GB. Kira le lascia ciò che resta della RAM dopo tutto il resto e dopo la
  riserva per il sistema, al massimo 8 GB, tenendo conto che llama-server copia
  una chat intera prima di togliere le più vecchie. Se non c'è posto nemmeno per una chat del contesto
  scelto, la cache è spenta: tutto funziona, ma tornare a una chat lunga
  richiede di rileggerla. Su un PC con 40 GB di RAM resta di 8 GB.
- **I punti di ripristino** (`--ctx-checkpoints`). Alcuni modelli (con uno stato
  ricorrente, come i Qwen ibridi, o con una finestra scorrevole) non possono
  tornare indietro nella loro memoria: llama-server ne salva una copia in alcuni
  punti di ogni richiesta e riparte da lì quando la richiesta successiva comincia
  allo stesso modo, come nei giri da agente. Ogni punto pesa quanto quello stato
  (circa 64 MB per Qwen4 35B); Kira ne tiene al massimo per 1 GB, cioè 16 per
  quel modello, abbastanza per i giri da agente misurati.

### Il limite di commit di Windows

Windows tiene il conto della memoria che i programmi si riservano (il
**commit**): non può superare la RAM più il file di paging. Conta anche la
memoria che un programma usa sulla scheda video: llama-server se ne riserva
quindi circa quanto la sua VRAM più la sua RAM, anche se in RAM ne occupa poca
(a 64K su una scheda da 12 GB: circa 12,7 GB riservati, 1,4 GB davvero in RAM).
I pesi letti dai file del modello non contano.

Kira legge il limite e quanto è già riservato, e stima quanto si riserverà
llama-server, cache e punti di ripristino compresi, più un margine di 2 GB per
gli altri programmi. La cache delle chat si riduce per prima. Se non basta
ancora:

- se Windows gestisce da solo il file di paging, Kira avvia il modello e avvisa:
  Windows lo allargherà;
- se Kira non sa se il file di paging può crescere, avvia e avvisa;
- se il file di paging ha una dimensione fissa e non basta, **Kira non avvia il
  modello**: llama-server o altri programmi fallirebbero mentre si riservano
  memoria. La riga **KIRA LOCAL (ANTEPRIMA)** dice quanti GB mancano e propone di lasciare a
  Windows la gestione del file di paging (o di allargarlo) o di chiudere
  programmi.

Su Linux il limite conta solo con l'overcommit rigoroso
(`vm.overcommit_memory = 2`), e la memoria della scheda video non ne fa parte.

### La protezione dai blocchi

I pesi che restano in RAM sono letti direttamente dai file del modello (mappati
in memoria): Windows può liberare quelle pagine e rileggerle quando servono, ma
non le scrive mai sul disco. Kira distingue quindi due parti:

- **ciò che deve restare in RAM**: la memoria che llama-server alloca (cache KV
  e buffer in RAM, proiettore delle immagini, la memoria del motore stesso,
  circa 0,5 GB, e la cache delle chat e i punti di ripristino alla loro
  dimensione massima) e i pesi letti a ogni token (esperti, strati e output in
  RAM);
- **le tabelle consultate poche righe alla volta**, come la tabella ngram di
  alcuni modelli e l'embedding di ingresso, che possono restare in parte sul
  disco.

Se la prima parte, più una riserva per il sistema (il più grande tra 4 GB e il
15% della RAM), supera la RAM disponibile in quel momento, **Kira non avvia il
modello**: Windows dovrebbe spostare memoria sul disco, e su un SSD economico
(QLC senza DRAM) il disco si satura e l'intero PC si blocca. Se invece non
entrano anche le tabelle, Kira avvia il modello e lo dice: le righe che servono
vengono rilette dal disco, più lentamente, senza scritture e senza blocchi.

La riga **KIRA LOCAL (ANTEPRIMA)** e la scheda dell'errore (`LOCAL_PLAN_REFUSED`) dicono, in
italiano e in inglese, quanta RAM servirebbe e quanta è disponibile, quanta VRAM
userebbe il piano, e che cosa si può fare (per il limite di commit, vedi sopra):

- scegliere un contesto più piccolo in **Contesto richiesto** (Kira indica il
  primo che entra, mai sotto 32K);
- chiudere programmi per liberare almeno i GB che mancano;
- usare una quantizzazione più piccola dello stesso modello, con pesi sotto la
  dimensione indicata.

Il vecchio llama-server viene comunque fermato: senza, la misura non sarebbe
affidabile.

### Ottimizza per questo PC (la prova di Kira Tune)

Il piano è una stima. In **Impostazioni → Connessioni → Kira Local (anteprima)**, il
pulsante **Ottimizza per questo PC (circa 2 minuti)** misura davvero l'ultimo
modello avviato da Kira Local, con il suo contesto. Dopo il primo avvio riuscito
di un modello, la riga **KIRA LOCAL (ANTEPRIMA)** lo suggerisce una volta.

- Kira prova 3-4 configurazioni vicine al piano: il piano stesso, due strati di
  esperti in più o in meno sulla GPU, un altro micro-batch (512 o 1024, poi 256).
  Ognuna deve passare il controllo della RAM e del commit e lasciare libero
  sulla GPU lo stesso margine di 1 GB del piano.
- Per ognuna avvia llama-server, manda una richiesta fissa (circa 900 token da
  leggere, 128 da scrivere), legge le velocità che llama-server stesso riporta
  (`timings`: token al secondo letti e scritti) e lo ferma. Una configurazione
  che finisce la memoria viene segnata e la prova continua.
- Il piano resta, a meno che un'altra configurazione sia davvero più veloce:
  più del 3% più veloce a scrivere, oppure veloce uguale a scrivere (entro il
  3%) e più del 3% più veloce a leggere. Differenze più piccole sono rumore
  della misura. Kira ricorda la scelta per quel modello, quel PC, quella build
  del motore e quel contesto (`local-engine\tune.json` nel profilo) e la usa a
  ogni avvio, finché passa il controllo della RAM con la memoria libera di quel
  momento.
- Il pannello mostra l'avanzamento («configurazione 2 di 4») e alla fine le
  velocità **prima** (il piano calcolato) e **dopo** (la scelta di Kira Tune).
  Se la prova supererebbe i 2 minuti, Kira si ferma alle configurazioni già
  misurate e lo dice.
- **Limiti.** La prova parte solo se nessuna chat sta ricevendo una risposta da
  Kira Local; mentre gira, le chat di Kira Local rispondono «Kira Tune sta
  misurando questo PC» (`LOCAL_TUNE_RUNNING`) e vanno rimandate dopo.
  **Annulla la prova** la ferma subito, senza lasciare processi e senza
  cambiare la configurazione ricordata; anche **Spegni ora**, spegnere Kira
  Local o chiudere Kira la annullano. Il registro della prova è in
  `…\state\local-engine\kira-tune.log`.

### Come si spegne

- Dopo i minuti di **Spegni llama-server dopo (minuti senza richieste)**: 10 di
  serie, come il keep-alive di Ollama.
- Subito, con **Spegni ora** o spegnendo l'interruttore.
- Alla chiusura di Kira. Il processo è anche legato al servizio di Kira (Job
  Object su Windows, segnale alla chiusura del processo padre su Linux): se Kira
  si chiude male, llama-server si chiude con lui. Chiusa Kira, non resta nessun
  processo.

### Chat, strumenti e contesto

Funzionano come con l'[endpoint compatibile OpenAI](#endpoint-compatibile-openai):
gli strumenti sono verificati al primo uso con `kira_probe`; la chat ha il
contesto gestito e compattato da Kira, con la stessa **Soglia di compattazione
dei modelli locali**; la finestra è quella che llama-server dichiara in `/props`
(**Contesto dichiarato dal server** in **Contesto e memoria**) e **Compatta ora**
avvia il modello se è spento. La chat può salvare temperatura, seed e contesto
richiesto. Team non ancora disponibili. Attesa massima senza dati, avanzamento
e lunghezza massima di una risposta sono quelli dei modelli locali (vedi
[Risposte lunghe](#risposte-lunghe-attesa-avanzamento-e-tetto)): llama-server
trasmette le chiamate agli strumenti mentre il modello le scrive, quindi la
riga di stato mostra strumento, file e caratteri e la connessione non resta
muta come con Ollama.

### Privacy

Modelli, richieste e risposte restano su questo computer. L'unico accesso a
internet di Kira Local è lo scaricamento del motore da GitHub, una volta per
versione di Kira o dopo **Reinstalla il motore**.

### Errori

Ogni errore di Kira Local ha un codice stabile (`LOCAL_ENGINE_MODIFIED`,
`LOCAL_ENGINE_DOWNLOAD`, `LOCAL_MODEL_OTHER_VOLUME`, `OLLAMA_MODEL_NOT_FOUND`,
`LOCAL_PLAN_REFUSED`, `LOCAL_TUNE_RUNNING`, `LOCAL_MODEL_SILENT`,
`LOCAL_OUTPUT_CAP`…) spiegato in italiano e in inglese
nella scheda dell'errore, con accanto il messaggio del servizio. Con
`LOCAL_PLAN_REFUSED` la scheda riporta i numeri e le alternative. Se
llama-server non parte, il messaggio riporta le ultime righe del suo registro:
spesso il modello non entra nella memoria, e conviene scegliere un contesto più
piccolo.

## OpenRouter con chiave propria

Il provider **OpenRouter** (`openrouter`) collega Kira all'API unificata di
[OpenRouter](https://openrouter.ai) (`https://openrouter.ai/api/v1`),
consentendoti di utilizzare con una sola chiave API oltre 450 modelli (Anthropic
Claude, OpenAI GPT e o-series, Google Gemini, DeepSeek V4, Qwen, Meta Llama,
Moonshot Kimi, Mistral, xAI Grok).
Kira mostra fino a 128 modelli OpenRouter, dando priorità ai tuoi preferiti.
Il supporto degli strumenti dipende dal modello. Se il catalogo restituisce
un elenco di parametri vuoto, Kira propone la sola conversazione.

### Configurazione e chiave API

In **Modelli → OpenRouter con chiave propria** inserisci la tua chiave API OpenRouter
(`sk-or-v1-...`) e premi **Salva configurazione OpenRouter**:
- La chiave viene verificata tramite `GET /api/v1/key` e salvata nel profilo
  locale privato di Kira (`$XDG_CONFIG_HOME/kira/openrouter/account.json`) con
  permessi `0600`, oscurata nei log e mai esposta in chiaro.
- In alternativa, puoi esportare nell'ambiente la variabile `OPENROUTER_API_KEY`:
  Kira la rileva automaticamente senza scriverla su disco.
- Il pannello mostra in tempo reale l'etichetta della chiave, l'utilizzo totale
  e giornaliero, il budget residuo (se configurato sulla chiave) e lo stato
  *Free tier*.
- Nel campo **Modelli OpenRouter preferiti o personalizzati** puoi indicare una
  lista di ID separati da virgola (es. `anthropic/claude-sonnet-5.5,
  deepseek/deepseek-v4.1-flash, openai/gpt-5.4`) da mettere sempre in evidenza in cima
  al catalogo.

### Catalogo dinamico e adattamento automatico al modello

Kira interroga `GET /api/v1/models` e adatta automaticamente ogni richiesta
`POST /api/v1/chat/completions` alle capacità reali dichiarate da OpenRouter per
il modello selezionato:
- **Finestra di contesto e `max_tokens`**: legge `context_length` e
  `top_provider.max_completion_tokens`, dimensionando automaticamente il budget
  della cronologia portabile e il limite di token in uscita.
- **Strumenti nativi di Kira**: tutti gli strumenti del progetto (`fs.*`,
  `shell.run`, `kira_browser__*`, `kira_computer__*`, `kira.team_*`,
  `kira.research_*`, `kira.help_*`, `kira_studio__*`, `canvas.*`) sono esposti
  in formato OpenAI function-calling (`tools`) ed eseguiti localmente da Kira
  secondo i permessi del progetto. Se un singolo modello o endpoint upstream
  rifiuta il parametro `tools`, Kira ritenta automaticamente il turno senza
  interrompere la conversazione.
- **Visione e Computer isolato**: per tutti i modelli che dichiarano `"image"` in
  `architecture.input_modalities`, Kira abilita l'invio di immagini allegate e
  gli screenshot visivi del Browser e del Computer isolato (`data:image/png;base64,...`).
- **Ragionamento esteso (`reasoning` / `thinking`)**: per i modelli che
  supportano `reasoning` o `include_reasoning` in `supported_parameters`, Kira
  espone i livelli di sforzo che l'oggetto `reasoning` del catalogo indica per
  il modello (`supported_efforts`; **spento** solo se il ragionamento non è
  `mandatory`, un livello salvato che il modello non accetta lavora al più
  vicino), invia il parametro
  unificato `reasoning: {"effort": ...}` e raccoglie in streaming i delta di
  ragionamento (`delta.reasoning` / `delta.reasoning_details`) mostrandoli nel
  pannello **Riepilogo del ragionamento**.
- **Prompt caching automatico**: quando il modello appartiene alle famiglie
  Anthropic Claude (`anthropic/*`) o Google Gemini (`google/*`), Kira applica
  automaticamente `cache_control: {"type": "ephemeral"}` al messaggio di sistema
  e agli ultimi messaggi utente lunghi per ridurre latenza e consumo di token.
- **Telemetria dei costi e modelli `:free`**: i prezzi per milione di token di
  input, output e cache vengono letti direttamente dall'oggetto `pricing` del
  catalogo OpenRouter (inclusi i modelli con suffisso `:free` a costo `$0`).

### Protezione anti-stallo e fallback automatico per i modelli `:free`

I modelli gratuiti di OpenRouter (`...:free` e `openrouter/free`) condividono
code pubbliche sui provider a monte che talvolta inviano commenti keep-alive SSE
(`: OPENROUTER PROCESSING`) senza mai iniziare a generare token:
- Kira distingue i commenti keep-alive SSE dai veri chunk `data:` e applica ai
  modelli `:free` un timeout dedicato sul primo evento utile (15 secondi),
  evitando attese infinite quando un'istanza gratuita a monte è bloccata in coda.
- Se il modello selezionato è un modello gratuito e l'upstream va in stallo
  prima del primo token oppure restituisce `404`, `408`, `429`, `500`, `502`,
  `503` o `504`, Kira prova automaticamente una catena di altri modelli
  gratuiti, a partire da `openrouter/free`. Con immagini allegate la catena
  comprende solo i modelli gratuiti che le accettano. Un **AVVISO** nella chat
  indica quale modello gratuito ha preso in carico la richiesta.
- Il cambio vale per quella richiesta: la chat mantiene il modello che hai
  selezionato e la richiesta successiva riparte da quello. È una delle due
  eccezioni alla regola per cui Kira non cambia modello da sola; i modelli a
  pagamento di OpenRouter non vengono mai sostituiti.

## Cambiare provider o modello nella stessa chat

Puoi cambiare modello e livello di ragionamento dal chip del modello senza
creare un'altra chat; la modifica vale dalla richiesta successiva. Per cambiare
provider, scegli il provider nella finestra del chip: una finestra ti permette
di controllare modello, ragionamento e, per il diretto, account, prima di
premere **Continua in questa chat**. Kira ripropone le ultime scelte salvate per
quel provider; la prima volta devi scegliere un modello. Se il modello salvato
non è più disponibile, non viene sostituito con un altro. Puoi annullare
conservando la configurazione attuale.

**Che cosa si conserva:** chat, progetto, titolo, cronologia registrata, bozza
(testo e immagini), obiettivo della chat e tutti gli eventi precedenti. Una bozza
con immagini resta, ma potrai inviarla solo a un modello che supporta la
visione.

**Che cosa non si trasferisce:** lo stato interno del provider, il ragionamento
privato, lo stato nativo cifrato e le capacità specifiche. Kira passa al nuovo
provider un contesto portabile entro limiti dichiarati: con Codex, Ollama,
Google Cloud, Kira Cloud, DeepSeek Web, Claude Code e OpenRouter con chiave propria un estratto
della conversazione e degli esiti degli strumenti; con OpenAI diretto, OpenAI API e
DeepSeek Account l'intero archivio paginato nel loro contesto persistente. Istruzioni del progetto, note importanti e obiettivo vengono
forniti a parte. Le chiamate di strumenti precedenti sono dati storici: non
vengono mai rieseguite durante un passaggio.

**Quando è possibile:** solo in una chat ordinaria, non archiviata, con il
lavoro fermo e la coda vuota (una coda in pausa con richieste in attesa blocca
il cambio). Lo bloccano anche prenotazioni del progetto, operazioni native in
corso, pulizie non completate e Team o deleghe attivi. Le chat dei membri di un
Team non si cambiano singolarmente. Il cambio non invia un prompt e non avvia
alcun modello; Kira attende la conferma del servizio prima di abilitare il
nuovo turno. Se qualcosa fallisce, la chat resta sulla configurazione
precedente e utilizzabile.

**Tornare a Codex** apre un nuovo thread nativo con il contesto portabile della
stessa chat Kira. Il thread Codex precedente resta registrato ma non viene
ripreso come se i turni intermedi fossero avvenuti al suo interno. Per lo stesso
motivo, una diramazione nativa a un punto intermedio è possibile solo per le
richieste della generazione Codex attiva; alla fine della chat la diramazione è
sempre disponibile e le diramazioni portabili copiano il dialogo anche oltre i
confini di provider.

**Cambio di account nel diretto:** la prima transizione al diretto lega l'account
selezionato o attivo; le transizioni successive mantengono quel legame anche se
hai cambiato l'account per le nuove chat. Per usare un altro account scegli di
nuovo il diretto nella finestra del chip e seleziona l'account. Kira verifica
accesso e permesso del piano prima di confermare.

**Solo modello o ragionamento:** cambiare modello o livello di ragionamento
all'interno dello stesso provider e account è una modifica di configurazione:
il riferimento nativo (thread Codex, sessione Claude Code) resta lo stesso.
DeepSeek Web mantiene la chat remota quando cambia solo il livello di
ragionamento e ne apre una nuova quando cambia il modello, perché ogni chat
remota è legata al proprio modello. Il ragionamento viene conservato se il nuovo
modello lo supporta, altrimenti torna al valore predefinito del provider. Le
opzioni specifiche di un provider (livello di servizio Codex, **Contesto
richiesto** di Ollama) restano con quel provider e tornano quando lo
riselezioni; le impostazioni condivise degli strumenti valgono per tutti.

Dopo un cambio di provider o account, il consenso **Consenti sempre le azioni
dell'agente in questa chat** torna alla conferma per azione.

## Uso e risorse

Il cerchio del contesto nel campo di scrittura, **+ → Altro → Uso e costi** e
**Gestisci utilizzo** aprono lo stesso
pannello. Il selettore del provider al suo interno sceglie solo quale fonte
stai consultando: non cambia il provider della chat.

### Che cosa mostra per ogni provider

| Provider | Dati dell'account | Misure locali |
| --- | --- | --- |
| Codex | Finestre di quota, percentuali, ripristino, crediti letti dall'account Codex (**Aggiorna**) | Token dell'ultimo rapporto del provider |
| OpenAI diretto | Account della chat e link **Utilizzo del piano ↗**; nessuna quota esposta | Token registrati negli ultimi sette giorni per questo profilo |
| OpenAI API | Origine della chiave e **Consumi OpenAI** | Token e stima dei costi quando il prezzo del modello è noto |
| Google Cloud · Vertex AI | Account attivo (isolato o sistema WSL2), `project_id` e region (`global`) | Token di input/cache/output e telemetria di costo API stimata sulle tariffe Vertex AI |
| Kira Cloud | Account e piano, **Quota del mese** (percentuale disponibile e usata, data di rinnovo) e **Kira Eco oggi**, letti dal tuo account Kira (**Aggiorna**); con un servizio che conta ancora a credito, **Credito mensile del piano** e **Crediti extra** con gli importi residuo e totale e la data di rinnovo. I limiti di richieste del piano sono in **Modelli → Kira Cloud** | Token registrati negli ultimi sette giorni per questo profilo; nessun costo ricavato dai prezzi di listino, perché ciò che conta è la quota del mese (o il credito) |
| Ollama | Nessun account | Token, durate e contesto caricato dall'ultima risposta; RAM/VRAM del modello se Ollama le riporta |
| Kira Local | Nessun account | Token riportati da llama-server nelle risposte |
| DeepSeek Account | Nessuna quota esposta | Token riportati dalle risposte |
| DeepSeek Web | Nessuna quota esposta | Nessuna: il sito non riporta conteggi di token |
| Claude Code | Finestre di 5 ore e settimanale comunicate da Claude Code, uso extra | Token del turno e dell'ultima richiesta, finestra del modello |
| OpenRouter con chiave propria | Etichetta chiave API, utilizzo totale/giornaliero, budget residuo e stato *Free tier* da `/api/v1/key` | Token di input/cache/output e costo reale o stimato dai prezzi dinamici del catalogo OpenRouter |

Il riepilogo distingue sempre **ultima richiesta**, **totali della
conversazione** e **capacità del contesto**. La capacità è la finestra del
modello (dal catalogo o dal provider), non una misura dei token rimasti; nel
diretto può comparire prima della prima risposta perché viene letta dal
catalogo dell'account. Per Ollama la vista separa dimensione del modello
installato, contesto dichiarato dal modello, contesto richiesto, contesto
caricato e memoria allocata: la memoria totale del dispositivo non viene
dedotta dall'allocazione del modello.

Le misure locali degli ultimi sette giorni contano esecuzioni e cicli di
generazione distinti; le richieste aggiuntive di compattazione sono conteggiate
a parte e incluse nei totali. L'input in cache fa parte dell'input e non viene
sommato due volte. La vista dichiara periodo, data dell'osservazione e account
selezionato, e segnala quando la copertura è incompleta. Le misure escludono
l'attività di altre applicazioni.

**Dati originali** mostra il JSON dei dati di utilizzo e delle risorse così come
sono stati ricevuti, senza gli stati interni della compattazione. Un dato
assente resta **Non disponibile**; zero compare solo quando il provider lo
riporta davvero.

### Che cosa Kira non inventa

Nessun prezzo, nessuna percentuale di risparmio, nessun saldo dedotto dai token,
nessun orario di ripristino stimato. I token di una richiesta non dicono quanto
resta del tuo piano; le risorse del computer non indicano il consumo di un
modello remoto; una percentuale o una data di ripristino non garantiscono che la
prossima richiesta venga accettata.

**Apri ChatGPT**, **Utilizzo del piano ↗** e **Apri claude.ai** aprono il browser
di sistema con la pagina ufficiale; il browser può essere collegato a un account
diverso da quello selezionato in Kira, quindi verifica l'account mostrato dalla
pagina. Su WSL, se il browser nativo non parte, Kira prova il browser predefinito
di Windows.

## Riepilogo del ragionamento

Quando il provider lo fornisce, la risposta di Kira mostra sotto l'intestazione
la riga chiusa **› Ragionamento** con il titolo del passaggio o lo stato
(disponibile, parziale, troncato, nessun riepilogo); un clic la apre con il
provider e il testo da selezionare. Ogni risposta porta il riepilogo della
propria esecuzione: il testo di un'esecuzione vecchia non viene mai presentato
come quello corrente. Finché la risposta non è iniziata, il riepilogo in arrivo
compare nel pannello **Riepilogo del ragionamento** sopra il campo di
scrittura, che consente anche di consultare le esecuzioni precedenti della
stessa chat.

| Provider | Riepilogo pubblico |
| --- | --- |
| Codex | Sì |
| OpenAI diretto · ChatGPT | Sì |
| OpenAI API | Sì, se disponibile per il modello |
| Google Cloud · Vertex AI | Sì (`includeThoughts` su Gemini 3.x / 4 e blocchi `thinking` su Claude Vertex) |
| Kira Cloud | Sì, con i modelli che espongono il ragionamento |
| Ollama | No (il ragionamento interno grezzo resta escluso) |
| DeepSeek Account | No |
| DeepSeek Web | Sì, con DeepSeek Reasoner (web): il ragionamento che il sito mostra |
| Claude Code · uso personale | No |
| OpenRouter con chiave propria | Sì (delta `reasoning` / `reasoning_details` sui modelli con ragionamento esteso) |

Il riepilogo è il testo pubblico che il provider decide di condividere (per
DeepSeek Web, il ragionamento che `chat.deepseek.com` mostra nella propria
pagina); non è il ragionamento privato e non certifica che un'operazione sia
stata eseguita o un obiettivo raggiunto: per quello valgono le ricevute degli
strumenti e gli esiti registrati. **Sto pensando…** continua a indicare
elaborazione; un riepilogo non è una risposta finale. I riepiloghi non entrano
nel contesto portabile, nelle diramazioni, nella ricerca della cronologia né tra
le prove di un obiettivo; nelle esportazioni Markdown e JSON compaiono
etichettati a parte.

Per esecuzione vengono conservate al massimo 64 parti e 64 KiB di testo; le
parti omesse sono segnalate. In **Impostazioni**, **Mostra riepiloghi del
ragionamento** nasconde o mostra il pannello senza interrompere il lavoro e senza
cambiare modello. Se il provider non invia un riepilogo o non supporta la
funzione, Kira lo indica e prosegue; le esecuzioni passate non vengono ripetute
per generarne uno.

## Riferimenti

- OpenAI, Sign in with ChatGPT: [registrazione e accesso](https://developers.openai.com/siwc/token-sharing-open-source/sign-in),
  [account e sessioni](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions),
  [modelli e inferenza](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference),
  [limitazioni dell'anteprima](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations),
  [errori e recupero](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery),
  [input immagini](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses).
- OpenAI, [Codex App Server](https://developers.openai.com/codex/app-server/).
- OpenRouter: [API Reference](https://openrouter.ai/docs/api-reference/overview), [Models API](https://openrouter.ai/docs/api-reference/models/get-models), [Tool Calling](https://openrouter.ai/docs/features/tool-calling), [Reasoning Tokens](https://openrouter.ai/docs/use-cases/reasoning-tokens), [Prompt Caching](https://openrouter.ai/docs/features/prompt-caching).
- Ollama: [chat](https://docs.ollama.com/api/chat), [tool calling](https://docs.ollama.com/capabilities/tool-calling), [modelli caricati](https://docs.ollama.com/api/ps).
- DeepSeek Harness: [accesso con account](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/credentials/deepseek-account-platform), [provider Messages dell'account](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/llm/llm-deepseek-account), [discussione sulla chiave gestita dopo il logout](https://github.com/deepseek-ai/deepseek-harness/discussions/9472).
- [Playwright](https://playwright.dev/python/), il motore del browser isolato di Kira.

Documenti correlati: [Guida utente](GUIDA_UTENTE.md),
[Browser e Computer](BROWSER_E_COMPUTER.md),
[Contesto e memoria](CONTESTO_E_MEMORIA.md),
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md), [Team](TEAM.md),
[Obiettivi autonomi](OBIETTIVI_AUTONOMI.md), [Ricerca](RICERCA.md),
[Installazione](INSTALLAZIONE.md).

