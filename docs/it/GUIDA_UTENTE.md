# Guida utente di Kira Desktop

Kira Desktop è un'applicazione nativa per lavorare con un modello di linguaggio
sui tuoi progetti: leggere e modificare file, eseguire comandi, consultare il
web, coordinare un team di agenti e conservare memoria e risultati sul tuo
computer. Questa guida spiega come è organizzata, come si usa giorno per giorno
e quali sono i suoi limiti reali. Le guide tematiche collegate approfondiscono
ogni argomento.

## Indice

1. [Che cos'è Kira e come è organizzata](#che-cosè-kira-e-come-è-organizzata)
2. [Primi passi](#primi-passi)
3. [L'interfaccia](#linterfaccia)
4. [Scrivere richieste](#scrivere-richieste)
5. [Leggere i risultati](#leggere-i-risultati)
6. [Gestire le chat](#gestire-le-chat)
7. [Contesto e memoria](#contesto-e-memoria)
8. [Provider in breve](#provider-in-breve)
9. [Browser integrato e Computer di Kira](#browser-integrato-e-computer-di-kira)
10. [Team di agenti](#team-di-agenti)
11. [Ricerca del progetto](#ricerca-del-progetto)
12. [Anima di Kira e Conoscenza e strumenti](#anima-di-kira-e-conoscenza-e-strumenti)
13. [Spazio di lavoro e azioni native](#spazio-di-lavoro-e-azioni-native)
14. [Impostazioni](#impostazioni)
15. [Chiusura, riavvio, dati e backup](#chiusura-riavvio-dati-e-backup)
16. [Scorciatoie da tastiera](#scorciatoie-da-tastiera)
17. [Domande frequenti e problemi comuni](#domande-frequenti-e-problemi-comuni)

## Che cos'è Kira e come è organizzata

### Progetti, chat e servizio locale

Kira organizza il lavoro in **progetti**. Un progetto è una cartella del tuo
computer con un nome, istruzioni facoltative e un livello di permessi. Dentro a
un progetto apri una o più **chat**: ogni chat ha la propria conversazione, la
propria bozza, i propri strumenti e risultati. Nella barra laterale scegli prima
il progetto e poi la chat; ogni chat mostra soltanto la propria cronologia.

Dietro la finestra lavora un **servizio locale**, un processo separato che
esegue le richieste, parla con i provider, registra ogni operazione e conserva
la cronologia in un database sul tuo computer. La finestra è solo la vista su
quel servizio: puoi chiuderla e riaprirla mentre il lavoro continua, e il punto
colorato in basso nella barra laterale ti dice se la finestra è collegata al
servizio. Il servizio esegue un lavoro autonomo alla volta per ciascun progetto.

### Il modello ragiona, Kira esegue

Il modello (quello che scegli tra i **provider** collegati: Ollama, Codex,
OpenAI diretto, OpenAI API, Google Cloud, Kira Cloud, DeepSeek, Claude Code, OpenRouter con chiave propria)
decide che cosa
fare e scrive le risposte. Kira mette a disposizione gli strumenti — lettura e
scrittura di file, comandi, browser, memoria, team — e li esegue entro i
permessi che hai dato al progetto. La scelta del modello è tua, chat per chat.

### Le ricevute degli strumenti sono la prova di ciò che è successo

Ogni operazione eseguita da Kira lascia una **ricevuta**: una riga nella
conversazione con il nome dell'operazione, il percorso o il comando, l'esito
registrato dal servizio e i dati originali. Le ricevute sono la fonte da
consultare per sapere che cosa è stato davvero fatto. Il testo del modello che
dice «ho eseguito il comando» è una narrazione: va confrontato con le ricevute.
Allo stesso modo lo stato **Completato** di una richiesta conferma che il turno
si è concluso, non che il risultato sia corretto: per quello restano risposte,
ricevute, artefatti e la tua verifica.

![La finestra di Kira con la conversazione al centro e la barra laterale](../images/chat-dark.png)

## Primi passi

### Avviare Kira

Se hai installato Kira su Windows con il programma di installazione, aprila
dal collegamento **Kira Desktop** sul Desktop o nel menu Start. Se hai
installato il pacchetto per Ubuntu, apri **Kira Desktop** dal menu delle
applicazioni (con WSL compare anche nel menu Start di Windows) oppure esegui
da qualsiasi cartella:

```sh
kira-desktop
```

`kira-desktop --version` stampa la versione installata. Il comando breve `kira`
apre invece [Kira Terminal](#kira-terminal). In WSL serve una sessione
grafica funzionante, per esempio WSLg. Le differenze tra l'installazione nativa
su Windows e quella in WSL sono in
[Installazione](INSTALLAZIONE.md#installazione-nativa-su-windows-10-e-11).

Per avviare dal codice sorgente, apri il terminale nella radice del repository
(dove si trova `pyproject.toml`):

```sh
uv sync --frozen
uv run kira-desktop
```

Questa modalità richiede `uv` e un ambiente Python supportato. La cartella da
cui lanci il comando non diventa automaticamente un progetto: lo scegli
nell'interfaccia. Requisiti, pacchetti, profili e percorsi dei dati sono in
[Installazione](INSTALLAZIONE.md).

All'avvio compare subito una piccola finestra con Kira; quando l'interfaccia è
pronta, una schermata di caricamento con la mascotte mostra i passi reali:
avvio del servizio locale, caricamento di progetti e chat, modelli del provider
selezionato. Scompare da sola quando Kira è pronta e comunque non oltre pochi
secondi dal collegamento al servizio; se l'attesa si allunga, **Continua senza
attendere** ti fa entrare mentre il resto finisce di caricare. Con **Riduci le
animazioni** la schermata resta ferma.

### Kira Terminal

`kira` apre Kira nel terminale, nella cartella in cui ti trovi: gli stessi
progetti, chat, account e permessi della finestra, perché parlano con lo stesso
servizio. Se la cartella (o una cartella che la contiene) è già un progetto,
Kira Terminal lo apre e, se è quello di una cartella superiore, lo dice; un
progetto sulla cartella personale o sulla radice del disco vale solo per quella
cartella. Altrimenti chiede una volta se crearlo: un progetto creato dal
terminale parte sempre in **Sola lettura**, e si cambia con `/permessi`. Nella
cartella personale o nella radice del disco chiede una conferma esplicita.

`kira` funziona in qualsiasi terminale, su Ubuntu e su Windows (in un terminale
aperto dopo l'installazione). Kira Terminal si apre anche dalla voce **Kira
Terminal** del menu: su Windows nel menu Start, dove parte in Windows Terminal
se è installato, altrimenti in una console; su Linux nel menu delle
applicazioni. Dal menu parte dalla tua cartella personale, e Kira ti propone i
progetti che hai già. Fino alla 0.45 `kira` apriva la finestra: ora la finestra
si apre con `kira-desktop`, dall'icona o dal menu.

La conversazione resta nella cronologia del terminale; sotto ci sono il campo di
scrittura e una riga di stato. **Invio** invia, **Alt+Invio** o **Ctrl+J** (oppure
`\` e **Invio**) va a capo, **Esc** ferma Kira, **/** apre i comandi (`/chat`,
`/nuova`, `/progetti`, `/modello`, `/quota`, `/permessi`, `/provider`, `/suono`,
`/animazioni`, `/mouse`, `/aiuto`, `/esci`) e **@** suggerisce file e cartelle del
progetto. `kira -c` riprende l'ultima chat del progetto, anche se iniziata nella
finestra: all'avvio, in un progetto che ha già delle chat, Kira Terminal ricorda
l'ultima e quando l'hai usata. All'avvio Kira Terminal parte a schermo pulito:
quello che c'era sale nella cronologia del terminale, senza cancellare niente
(non con `kira -p` né con `TERM=dumb`).

Il campo di scrittura funziona come un normale campo di testo. **Maiusc+frecce**
selezionano, con **Ctrl+Maiusc+←/→** per parole e **Maiusc+Home/Fine** fino al
bordo; col mouse un clic sposta il cursore, trascinare seleziona e un doppio
clic seleziona una parola. Con del testo selezionato, scrivere o incollare
(**Ctrl+V** del terminale) lo sostituisce, **Backspace** e **Canc** lo
cancellano, **Ctrl+C** lo copia e la selezione resta (un secondo **Ctrl+C**
copia di nuovo), **Ctrl+X** lo taglia (**Ctrl+Y** lo rimette). Senza selezione
**Ctrl+C** svuota il campo, e **Ctrl+Z** lo rimette com'era; a campo vuoto,
mentre Kira lavora, la ferma, e due volte di fila esce. Quando Kira aspetta una
tua decisione o una risposta a una sua domanda, **Ctrl+C** fa come **Esc**: la
ferma (la decisione risulta annullata) e non tocca quello che hai scritto nel
campo. **Ctrl+Z** annulla
l'ultima modifica nel campo, anche più volte; non tocca le decisioni né i
messaggi già mandati (per quelli c'è **↑**). **Esc** toglie la selezione e,
mentre Kira lavora, la ferma: per fermarla c'è sempre **Esc**. La copia va negli
appunti con OSC 52, che Windows Terminal capisce; su un desktop Linux anche con
`wl-copy`, `xclip` o `xsel`, se ci sono. Kira dice «Copiato» solo quando lo sa
(Windows Terminal, o lo strumento del sistema riuscito); altrimenti dice che il
testo è negli appunti solo se il terminale li gestisce.

La rotellina scorre la cronologia del terminale, ma la prima tacca non scorre:
serve a lasciare il mouse al terminale, e le tacche dopo scorrono. Lo stesso fa
un clic sulla conversazione, così la selezioni e la copi trascinando come al
solito; il primo tasto che premi riporta il mouse al campo.
**Maiusc+trascina** e **Maiusc+rotellina** di Windows Terminal funzionano
sempre. Il primo clic destro (che in Windows Terminal incolla) lascia anch'esso
il mouse al terminale e non incolla: ne serve un secondo, oppure **Ctrl+V**, che
incolla sempre. `/mouse no` lascia il mouse sempre al terminale (nel campo
restano le **Maiusc+frecce**); `/mouse sì` lo riaccende, ed è acceso di serie.
Via `ssh` su una rete lenta un trascinamento può arrivare spezzato: se succede,
`/mouse no`. Se Kira Terminal viene chiusa con la forza (`kill -9`) e il
terminale resta con il mouse acceso (i clic scrivono caratteri strani), il
comando `reset` lo sistema.

Il campo resta utilizzabile fino a 20 colonne; in un terminale più stretto una
riga chiede di allargarlo.

Mentre Kira lavora, la riga di stato dice cosa sta facendo (legge, esegue,
scrive), da quanti secondi e, con Kira Cloud, la quota del mese. A riposo mostra
il permesso del progetto con un pallino: verde **Sola lettura**, giallo
**Scrittura nel progetto**, arancione **Host fidato**, rosso **Accesso
completo**. Gli
strumenti di un turno hanno una riga ciascuno, con il risultato in breve; le
modifiche ai file mostrano le prime righe cambiate, con i numeri di riga.
**Ctrl+O** apre i dettagli: durante una decisione quelli della decisione, negli
altri casi gli strumenti dell'ultimo turno, con i comandi interi, la loro uscita
e tutte le modifiche.

Kira sa di essere nel terminale. Il Canvas e le anteprime ci sono solo nella
finestra: nel terminale Kira non li usa, e mette i contenuti nella risposta o,
se il permesso lo consente, nei file del progetto. Le immagini non si vedono
nel terminale: Kira Terminal dice come aprirle.

La scheda del terminale segue Kira: «Kira · lavora», «Kira · aspetta te»,
«Kira · finito»; in Windows Terminal gira anche il cerchio di avanzamento.
Quando chiudi Kira Terminal, anche dall'esterno, la scheda riprende il titolo di
prima, dove il terminale lo permette; altrimenti resta senza titolo. Dopo più di
30 secondi di lavoro il terminale suona quando Kira finisce o si ferma ad
aspettare una tua decisione; non suona se l'hai fermata tu (Esc, Ctrl+C).
`/suono` spegne o riaccende il suono. `/animazioni` spegne o
riaccende le animazioni; restano spente anche con **Riduci le animazioni**
della finestra o avviando Kira Terminal con `KIRA_TERMINAL_ANIMATIONS=0`. Le
scelte di `/suono`, `/animazioni` e `/mouse` restano per i prossimi avvii. Con `NO_COLOR` Kira Terminal non usa
colori; con meno colori (256 o 16) usa quelli che il terminale mostra. Nella
vecchia console di Windows (fuori da Windows Terminal) usa solo simboli che il
suo carattere ha: per esempio `›` invece di `❯`.

In `/provider`, **Ctrl+A** apre l'account del provider scelto. Kira Cloud e
Codex si collegano dal browser; per Codex c'è anche l'accesso con un codice da
scrivere su qualsiasi dispositivo, utile via SSH. Se l'accesso a Codex non vale
più, Kira lo dice e indica come rifarlo.

Per **OpenAI API** usa `/provider` e **Ctrl+A** per inserire la chiave nel
campo nascosto e verificare la connessione. Scegli un modello con `/modello`.
Nello stesso pannello puoi impostare il cambio manuale **Euro per 1 USD**.
Alla fine del turno Kira mostra i token comunicati da OpenAI e, se conosce le
tariffe, il costo stimato dei token.

Quando Kira chiede una decisione, niente di quello che scrivi la prende: le
scelte si attivano dopo un secondo senza scrivere, e serve la lettera (**s**
consenti una volta, **a** sempre, dove la finestra lo offre, **n** rifiuta) o
**↑↓**, poi **Invio**; una lettera seguita da altro testo resta nel campo. Il
riquadro della decisione riassume la richiesta (comando, perché, cartella): un
percorso lungo va a capo; il comando ha al massimo tre righe, il perché quattro
e la cartella due, e il riquadro dice quante ne mancano. In un terminale basso
le righe si accorciano ancora, così le scelte, come scegliere e il bordo
restano sempre visibili: sotto le 12 righe le note diventano di una riga sola
e, se serve, il perché e la cartella lasciano il posto (contati tra le righe
che mancano); **Ctrl+O** mostra tutti i dettagli.

I colori li mette solo Kira. Le sequenze di controllo che arrivano da fuori (da
un modello, dall'uscita di un comando, da un file o da un titolo) vengono tolte
prima di mostrarle, così non possono cambiare il titolo o gli appunti né
nascondere una parte di un comando. Se il riquadro di una decisione ne toglie
qualcuna, lo dice: **Ctrl+O** mostra la richiesta com'è. Anche i caratteri che
cambiano la direzione del testo (che in alcuni terminali potrebbero mostrare
una parte di un comando in un altro ordine) vengono tolti. Nel riquadro di una
decisione, invece, ogni carattere invisibile (direzione del testo, larghezza
zero e simili) si vede come un segno giallo, per esempio `‹U+202E›`, con un
avviso: quello che vedi è esattamente quello che verrà eseguito.

`kira -p "richiesta"` manda una sola richiesta e stampa la risposta, per gli
script; con `--json` stampa un oggetto JSON. In questa modalità le decisioni
che Kira chiede vengono rifiutate, a meno di `--consenti`. Quando l'uscita va
in una pipe o in un file, la risposta arriva identica, byte per byte; quando va
direttamente al terminale, Kira toglie le sequenze di controllo e i caratteri
di controllo (tranne a capo e tabulazione), e lo stesso fa con i messaggi
d'errore (e i caratteri che cambiano la direzione del testo). Per avere i byte
esatti a schermo passa da una pipe, per esempio
`kira -p "richiesta" | cat`. Con `--json` i caratteri di controllo sono
scritti come `\u…`: chi legge il JSON riceve gli stessi caratteri. In una
pipe o in un file Kira scrive sempre in UTF-8, anche su Windows (dove la
codifica di sistema spesso è cp1252), e il JSON (`--json`, `kira rpc`,
`kira doctor` e gli errori) è solo ASCII, con `\u…` per ogni altro carattere:
arriva giusto qualunque codifica usi chi lo legge. Un carattere che la console
non sa mostrare diventa «?», mai un errore.

### Kira Terminal da sola

Kira Terminal si installa anche da sola, senza la finestra: per esempio su un
server, in WSL senza sessione grafica o su un computer che usi via SSH. Su
Ubuntu 24.04 e 26.04 è il pacchetto `kira-terminal`
(`kira-terminal_ubuntu24.04_amd64.deb` o `kira-terminal_ubuntu26.04_amd64.deb`),
su Windows il programma di installazione
`kira-terminal_windows_amd64_setup.exe`, per il tuo utente, con la
voce **Kira Terminal** nel menu Start. Si apre con `kira`; il comando
`kira-desktop` non c'è.

Ci sono lo stesso servizio, gli stessi progetti, chat, permessi e strumenti di
Kira sui file e sui comandi, le immagini allegate e i provider: Kira Cloud,
Kira Local (anteprima), Codex, Claude Code, i provider con una chiave e gli
altri. Kira Cloud si collega dal browser, anche di un altro dispositivo
(l'indirizzo compare nel terminale, utile via SSH), oppure con **Usa un token
della Console**; Codex anche con un codice. Le chiavi restano in file leggibili
solo dal tuo utente. Ci sono anche `kira -p`, `kira doctor` (servizio e
provider), `kira rpc` e `kira stop-service`.

Non ci sono la finestra e quello che vive nella finestra: l'icona vicino
all'orologio e l'avvio con il computer, Kira Spotlight, il browser di Kira e
Computer, Studio, il Canvas con le anteprime e la modifica delle immagini. Kira
lo sa e non li propone; se li chiedi (per esempio `kira --finestra`,
`kira spotlight`, `/spotlight` o `/editor`) risponde con una riga che dice che
ci sono solo in Kira Desktop.

Kira Desktop comprende anche Kira Terminal. Chiudi Kira (finestra e terminali)
prima di cambiare edizione. Per passare da un'edizione
all'altra installa l'altra: su Ubuntu i due pacchetti si escludono, quindi `apt`
propone di togliere quello installato; su Windows usa il programma di
installazione dell'altra edizione. Profilo, progetti, chat e accessi restano,
perché stanno nella tua cartella dei dati e non in quella del programma. Se il
servizio dell'edizione di prima è ancora acceso e non lavora, Kira lo ferma e
avvia il suo; se sta lavorando, Kira lo dice: quando ha finito, fermalo con
`kira stop-service`. Su Ubuntu, se in Kira Desktop era acceso **Avvia Kira
all'accensione, vicino all'orologio**, al primo avvio Kira Terminal toglie la voce rimasta
(`~/.config/autostart/kira-desktop.desktop`), che non avvierebbe più nulla;
una voce scritta da te resta. Per toglierla a mano:
`rm ~/.config/autostart/kira-desktop.desktop`.

**Aggiornare.** All'avvio Kira Terminal controlla, al massimo una volta al
giorno, se c'è una versione nuova e lo dice con una riga; segue l'impostazione
**Cerca aggiornamenti all'avvio e ogni giorno** della finestra, e una versione
saltata nella finestra non viene annunciata. `/aggiorna` controlla subito;
`/aggiorna spento` e `/aggiorna acceso` spengono o riaccendono il controllo.
Kira Terminal scarica il pacchetto soltanto su richiesta. `kira update` scarica o
riusa il pacchetto della stessa edizione e del tuo sistema, verificando firma,
impronta, edizione e versione. Su Ubuntu mostra il comando di
installazione e lo esegue dopo la tua conferma e l'arresto del servizio
inattivo. L'installatore verifica di nuovo l'impronta sulla propria copia
privata prima di passare il pacchetto ad APT con `--no-remove`. Senza un terminale
interattivo o senza `sudo` stampa solo i comandi da eseguire. Su Windows, dopo
la conferma, avvia il programma di installazione verificato. Mentre `apt` o il
programma di installazione lavorano, nessuna finestra e nessun `kira` riaccende
il servizio: rispondono «Kira si sta aggiornando: riprova tra poco.».
`kira update` vale anche per Kira Desktop; se Kira Desktop è aperta (la
finestra, o solo l'icona vicino all'orologio) non installa e ti chiede di
aggiornare dalla finestra (**Impostazioni → Dati locali → Aggiornamenti**)
oppure di chiuderla e riprovare.

### Scegliere i provider al primo avvio

In un'installazione nuova tutti i provider sono spenti e Kira non ne contatta
nessuno. Al primo avvio si apre **Benvenuto in Kira**:

- **Cosa ha trovato Kira**: scheda video (nome e memoria), RAM e Ollama
  (installato e quanti modelli ha sul disco, oppure «non trovato»). Il
  controllo è solo locale e in sola lettura: legge i file dei modelli di Ollama
  senza avviarlo, usa `nvidia-smi` come fa Kira Local e guarda se i programmi di
  Codex e Claude Code esistono senza eseguirli. Questi dati non escono dal PC.
  Se un dato non si ricava, la riga dice «Non rilevata».
- **Consigliati per te**: fino a tre provider adatti a quel computer, ciascuno
  con **Accendi** (diventa **Acceso ✓**; un altro clic lo spegne). Kira Local è
  consigliato quando il suo controllo sceglierebbe il motore per la scheda video
  e Ollama ha almeno un modello sul disco; la scheda indica quanto pesa il motore
  che scarica al primo uso (accenderlo non scarica niente). Ollama è consigliato
  quando è installato; altrimenti, su un PC adatto ai modelli locali, compare
  **Scarica Ollama**, che apre solo `https://ollama.com/download`. Kira Cloud è
  sempre tra i consigliati; i posti rimasti vanno a Codex o Claude Code se i
  loro programmi sono sul PC, altrimenti a OpenAI · ChatGPT.
- **Tutti gli altri provider**: gli altri, ciascuno con un interruttore e quello
  che serve per usarlo (account, chiave, un server tuo…).
- **Inizia** (attivo con almeno un provider acceso): se un provider acceso
  chiede accesso, chiave o indirizzo, si apre **Modelli** su quel provider per
  completarlo. Altrimenti si va alla chat. **Salta per ora** (o Esc) chiude
  la finestra e mantiene le tue scelte. Se non hai mai acceso un
  provider, la finestra si riapre al prossimo avvio.

Con **Tab** e **Maiusc+Tab** puoi scorrere i comandi in entrambe le direzioni.
Anche su uno schermo piccolo, la finestra porta in vista il controllo selezionato.
Premi **Invio** o **Spazio** sull’interruttore per cambiare la scelta.

Puoi riaprirla quando vuoi da **Aiuto → Scegli i provider…** o dal pulsante
**Scegli i provider** che il campo di scrittura mostra quando nessun provider è
acceso. Chi aggiorna da una versione precedente non vede questa finestra.

### La guida iniziale

Al primo avvio la schermata iniziale offre **Come funziona Kira**, che apre la
**Guida iniziale**: cartella e permessi del progetto, provider e modello,
ripresa del lavoro. Puoi aprirla in qualsiasi momento da **Aiuto → Guida
iniziale**. Il suggerimento **Il prossimo passo** sopra la
conversazione si chiude con **Nascondi**; Kira ricorda la scelta e puoi
mostrarlo di nuovo da **Impostazioni → Lavoro**.

### Creare il primo progetto

1. Premi **Nuovo progetto** (**Ctrl+N**), assegna un nome e scegli una cartella
   esistente con **Sfoglia…** (vedi
   [Il selettore di cartelle e file](#il-selettore-di-cartelle-e-file)). Puoi
   aggiungere istruzioni specifiche per il
   progetto: il modello le riceve a ogni turno.
2. Scegli i permessi dalla tabella qui sotto e premi **Crea progetto**. Potrai
   cambiarli in seguito da **Azioni → Permessi del progetto**, quando nel
   progetto non c'è lavoro attivo.

| Permesso | Che cosa consente |
| --- | --- |
| **Sola lettura** | Lettura e ricerca nei file del progetto. Modifiche e comandi vengono rifiutati dal servizio. Con Codex i comandi girano comunque, nella sandbox di sola lettura di Codex ([che cosa garantisce](PERMESSI_E_SICUREZZA.md#codex-con-i-permessi-più-bassi)). |
| **Scrittura nel progetto** | Lettura e scrittura dei file del progetto. I comandi eseguiti da Kira non sono autorizzati; con Codex i comandi girano nella sandbox di Codex, che scrive solo nel progetto ([che cosa garantisce](PERMESSI_E_SICUREZZA.md#codex-con-i-permessi-più-bassi)). |
| **Host fidato** | Come sopra, più comandi eseguiti con i permessi del tuo utente sul sistema dove gira Kira. Gli strumenti di file restano nel progetto, ma la cartella di lavoro non è una sandbox: un comando può leggere il resto del sistema e usare la rete. Su Linux, quando il sistema lo permette, Kira blocca le scritture fuori dal progetto per i comandi che esegue lei; non lo fa su Windows né per i comandi di Codex e Claude Code. |
| **Accesso completo** | Come Host fidato, più lettura, ricerca e scrittura anche fuori dal progetto, nelle cartelle accessibili al tuo utente. Valgono i permessi del sistema operativo, senza privilegi amministrativi automatici. |

«Host» indica il sistema dove gira l'app: Linux, l'ambiente Linux di WSL oppure
Windows con l'installazione nativa. Scegli **Host fidato** solo per progetti e
modelli di cui ti fidi: che cosa viene davvero limitato, caso per caso, è
spiegato in
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#che-cosa-limita-davvero-host-fidato).
Con **Accesso completo** la cartella del progetto resta il punto di partenza dei
percorsi relativi (puoi indicare `../cartella-vicina/file.txt` o un percorso
assoluto). Gli strumenti di file chiedono il contenuto attuale prima di
sovrascrivere e non seguono i collegamenti simbolici. In **Impostazioni →
Lavoro → Permessi dei nuovi progetti** scegli la preselezione per i progetti
futuri; quelli esistenti non cambiano. Tutti i dettagli sono in
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md).

Per rimuovere un progetto dall'elenco di Kira senza toccare la cartella né i
tuoi file su disco, apri il menu contestuale del progetto nella barra laterale
(clic destro o pulsante **⋮**), oppure **File → Elimina progetto…**, oppure
**Memoria e istruzioni del progetto → Elimina progetto…** e conferma nella
finestra di riepilogo. L'eliminazione richiede che nel progetto non ci siano
esecuzioni, Team o browser manuali attivi.

### Collegare un provider

Apri **Modelli** nella barra laterale. I provider sono una fila di pulsanti:
**Kira Cloud**, **Ollama**, **Codex**, **OpenAI · ChatGPT**, **OpenAI API**, **DeepSeek API**,
**DeepSeek Web**, **Claude Code**, **Google Cloud · Vertex AI**, **Kira Local
(anteprima)**, **Endpoint compatibile OpenAI**, **Claude API** e
**OpenRouter con chiave propria**. I pulsanti usano nomi brevi: nel resto dell'app e in questa
guida gli stessi provider si chiamano **OpenAI diretto · ChatGPT**, **DeepSeek
Account**, **DeepSeek Web · sperimentale** e **Claude Code · uso personale**.
Sotto, una riga riporta lo stato del provider con un
punto colorato (verde collegato, ambra da collegare o senza modelli, rosso non
disponibile, grigio disattivato), il pulsante **Disattiva provider** / **Attiva
provider** (un provider spento non viene contattato né usato; accessi e chiavi
salvati restano) e l'eventuale azione da
compiere, per esempio **Accedi a Kira Account**, **Accedi con Codex**,
**Continua con ChatGPT** o **Configura OpenRouter**. Premi **Aggiorna** per
rileggere il catalogo, poi
scegli un modello con **Usa modello** e, quando il modello lo dichiara, un
livello di ragionamento.

Con **Kira Cloud** attivo e l’account collegato, Kira controlla il catalogo
ogni 15 minuti e alla ripresa dalla sospensione. Nel pannello **Kira Cloud**
puoi vedere quando è riuscito l’ultimo aggiornamento. In Kira Terminal usa
`/modello` per vedere l’orario locale. Se il selettore era già aperto,
riaprilo per vedere il nuovo elenco.

Se il modello di una chat non è più nel catalogo di Kira Cloud, premi
**Scegli un altro modello**. La conversazione e la bozza rimangono nella
stessa chat. Dopo la scelta, rileggi il messaggio e invialo quando vuoi.
In Kira Terminal apri `/modello` per scegliere il sostituto e ritrovare
il testo nel campo di scrittura.

Se il catalogo non si carica, puoi controllare chat, immagini e voce
con **Stato del servizio** nel pannello **Kira Cloud**.

![La pagina Modelli con i provider e le schede dei modelli](../images/models.png)

Un modello elencato nel catalogo non prova che tu abbia diritto a usarlo: lo
conferma la prima risposta riuscita. Kira non cambia il modello da sola: se una
richiesta viene rifiutata, l'errore resta visibile e la chat mantiene il modello
scelto. Ci sono due eccezioni, che valgono per la singola richiesta, sono
segnalate da un avviso nella chat e non cambiano il modello selezionato:

- con i modelli gratuiti di **OpenRouter** (`:free` e `openrouter/free`),
  quando quello scelto è saturo o non risponde Kira completa la richiesta con
  un altro modello gratuito;
- con **Google Cloud · Vertex AI**, quando la quota è esaurita o il modello non
  risponde Kira può completare la richiesta con un modello Gemini inferiore,
  finché in **Modelli → Google Cloud** resta attiva l'opzione predefinita
  **Scala automaticamente a Gemini 3.1 Pro / Flash**; se hai collegato più
  account Google, Kira li alterna.

I dettagli sono in
[Provider](PROVIDER.md#principi-comuni-a-tutti-i-provider).
Il collegamento di ciascun provider è descritto in [Provider](PROVIDER.md) e
riassunto più avanti in [Provider in breve](#provider-in-breve).

### La prima richiesta

Torna al progetto, scrivi una richiesta concreta — per esempio «leggi
`README.md`, correggi i refusi e mostrami le differenze» — lascia la modalità
**Esegui** e premi **Invia** o **Ctrl+Invio**. Nella conversazione compaiono la
risposta del modello e le ricevute degli strumenti; sotto la conversazione la
riga di attività mostra che cosa sta facendo Kira e da quanto tempo. **Ferma**
chiede l'interruzione del turno in corso. Il primo invio salva la chat e le dà
un titolo derivato dalla richiesta.

## L'interfaccia

### La barra in alto

Sopra la conversazione c'è una sola barra. A sinistra trovi il pulsante della
barra laterale e il percorso **progetto › chat**. A destra ci sono solo icone:
fermati sopra con il puntatore per leggerne il nome.

| Icona | Che cosa apre |
| --- | --- |
| **Ricerca** | Il registro di [Ricerca del progetto](#ricerca-del-progetto). Porta il numero delle proposte da esaminare. |
| **Riprendi** | **Riprendi lavoro**: ultimo esito, attività interrotte, prossimo passo e strumenti salvati (**Ctrl+Shift+R**). |
| **Azioni** | **Azioni rapide**, l'elenco cercabile di tutte le funzioni (**Ctrl+Shift+P**). |
| **⋯** (**Altro**) | I comandi usati di rado: **Esporta chat in Markdown…**, **Esporta memoria del progetto…**, **Apri cartella del progetto**, **Nuovo progetto…** (**Ctrl+N**), l'account Kira e **Impostazioni**. |
| **Pannello di lavoro** | Il [pannello di lavoro](#il-pannello-di-lavoro) accanto alla chat, con le schede **Sessione**, **File** e **Attività** (**Ctrl+Shift+D**); Kira ricorda se lo tieni aperto. |
| Interruttore del tema | Passa tra tema chiaro e scuro. |

Quando la finestra è stretta il nome del progetto lascia spazio al titolo della
chat.

### La barra laterale

In alto ci sono il logo e il pulsante che riduce la barra a icone. Subito sotto
**Nuova chat** (**Ctrl+Shift+N**), evidenziata con il colore d'accento, poi
**Cerca** (**Ctrl+K**), **Attività**, **Team**, **Conoscenza e strumenti** e
**Modelli**. Segue la sezione **Progetti**: il titolo apre la panoramica di
tutti i progetti, l'imbuto filtra le chat (**Tutte**, **Fissate**, **Non
lette**, **Archiviate**) e **+** crea un nuovo progetto (**Ctrl+N**, anche da
**File → Nuovo progetto…**).

In fondo c'è la **scheda dell'account**: iniziale del nome, nome, piano e
quota del mese usata di Kira Cloud (per esempio **Kira Start · quota 37%**;
con un servizio che conta ancora a credito, il credito disponibile). Il punto sull'iniziale indica il
collegamento al servizio locale di Kira (verde collegato, ambra no; il
suggerimento ne riporta lo stato, e se il collegamento manca compare anche una
riga di avviso sopra la scheda). Un clic sulla scheda apre il pannello
dell'account con la quota del mese e Kira Eco di oggi; senza un account Kira
Cloud la scheda dice **Accedi a Kira**. L'ingranaggio accanto apre
**Impostazioni**. Nelle chat di Kira Cloud la riga sotto il campo riporta
**Quota del mese X% · Kira Eco oggi Y%**; un clic apre il riquadro con le due
barre e la parte usata da questa chat (vedi **Kira Cloud** nella guida
Provider). Con un servizio che conta ancora a credito il credito compare solo
nella scheda.

La barra laterale ha tre stati: **Intera**, **Solo icone** (restano le stesse
voci, con il nome al passaggio del puntatore, più l'iniziale dell'account e
l'ingranaggio) e **Nascosta**. Il pulsante accanto al logo, quello in alto a
sinistra della barra superiore e **Ctrl+B** passano da uno stato all'altro; la
scelta si salva in **Impostazioni → Lavoro → Barra laterale**. Quando c'è una
versione più nuova di Kira, nella barra laterale compare **Aggiorna a
<versione>**, che apre la finestra dell'aggiornamento (vedi [Aggiornamenti in
breve](#aggiornamenti-in-breve)).

Nell'elenco **Progetti** una piccola marca indica la chat corrente;
accanto alle chat del progetto aperto compaiono segnali di attività o di
attenzione (una domanda in attesa, un errore). I segnali riguardano solo le
chat già caricate del progetto aperto: l'assenza di segnale non dice nulla
sulle chat di altri progetti.

### Il campo di scrittura e i chip

Il campo di scrittura è largo quanto la colonna dei messaggi, parte compatto e
cresce con il testo; il testo lungo scorre mantenendo selezione e cursore.
Sotto il testo, nella stessa scheda, c'è una sola fila di comandi:

- **+** apre il menu degli strumenti (vedi sotto);
- il chip della **modalità** (**Esegui**, **Pianifica**, **Revisione**,
  **Riepiloga**);
- il chip del **modello**, che riassume provider, modello e ragionamento
  (il nome lungo si accorcia; passa il mouse per leggerlo intero) e apre la
  finestra **Provider, modello e ragionamento**.

A destra trovi il **cerchio del contesto**, che si riempie man mano che la
chat occupa la finestra di contesto del modello: il colore passa all'arancio e
al rosso vicino al limite, il suggerimento riporta contesto usato, token e
costo, e un clic apre **Uso**. Poi il **microfono** per la dettatura e
**Invia** (**Ctrl+Invio**). La dettatura c'è solo su Linux, quando sul computer
ci sono un registratore audio (`pw-record`, `parecord`, `arecord` o `ffmpeg`) e
un motore di trascrizione (il programma Whisper, oppure whisper.cpp con
`whisper-cli`): trascrive nella lingua dell'interfaccia e l'audio non esce dal
computer. whisper.cpp non ha un modello suo: scaricane uno (per esempio
`ggml-base.bin`, che capisce anche l'italiano) e indica il percorso del file
nella variabile `KIRA_WHISPER_MODEL`, per esempio con
`export KIRA_WHISPER_MODEL="$HOME/whisper/ggml-base.bin"` in `~/.profile`,
poi esci dalla sessione e rientra. I modelli con `.en` nel nome e i modelli
distil (per esempio `ggml-distil-large-v3.bin`) capiscono solo l'inglese: Kira
li usa solo con l'interfaccia in inglese. Se manca qualcosa, o se Kira non
riesce a leggere il modello, al posto del microfono compare **Dettatura non
disponibile**, con cosa fare quando ci passi sopra.

Se cambi chat o progetto durante la dettatura o la trascrizione, Kira conserva
il testo nella bozza della chat di partenza e sospende l’invio automatico per
quella dettatura. Se elimini la chat o il progetto, la dettatura viene annullata.

Mentre c'è lavoro in corso compare **Accoda**, che
aggiunge una richiesta separata, e **Invia** diventa **Invia indicazioni**.

Alcuni chip compaiono accanto al modello solo quando chiedono attenzione:
**Domande** con il numero delle risposte attese (rosso se c'è un errore),
**Team** quando un team è in pausa, ha un incarico o è al lavoro, il riepilogo
delle **automazioni** quando ce ne sono di attive e **Coda N** quando ci sono
richieste in attesa. Se la colonna è stretta i chip mostrano solo l'icona e i
due gruppi si dispongono su due righe.

### La finestra Provider, modello e ragionamento

Premi il chip del modello: sopra il campo si apre una finestra con provider,
modello, livello di ragionamento (per i provider che lo offrono), sessione, il
testo di stato del provider e **Aggiorna modelli**. Con Ollama c'è anche
**Strumenti**, che si sceglie per le nuove chat (è attivo quando il modello
dichiara il supporto agli strumenti): in una chat già salvata resta
bloccato. La conversazione non si sposta. **Esc** o un clic fuori la
richiudono. Puoi aprirla anche mentre l'agente lavora per controllare le
scelte, ma provider, modello e ragionamento si cambiano solo quando nel
progetto non c'è lavoro in corso; il turno in corso mantiene modello, sessione
e permessi scelti alla partenza. Con **Apri le opzioni del modello con la
chat** (in **Impostazioni → Lavoro**) la finestra compare da sola ogni volta
che entri in una chat.

Quando un provider offre molti modelli, sotto i selettori compaiono gli aiuti
per trovarne uno, gli stessi della pagina **Modelli**:

- **Cerca un modello**: scrivi parte del nome o della casa produttrice;
  **Invio** apre l'elenco dei risultati.
- **Tutti · Testo · Immagini · Audio**: mostra solo i modelli che scrivono,
  quelli che creano immagini oppure quelli che leggono il testo ad alta voce.
  Compaiono solo i tipi che il provider offre.
- **Conservazione zero**: con Kira Cloud mostra solo i modelli che non
  conservano i dati dopo la risposta; il numero conta quelli del tipo scelto.
  Compare quando nell'elenco ci sono modelli di entrambi i tipi.
- **Ordina**: **Consigliati** segue l'ordine proposto dal provider; **Più
  economici** e **Più costosi** ordinano per prezzo (per il testo il costo di
  tre parti lette e una scritta, per le immagini il costo di un'immagine, per
  le voci il costo di 1.000 caratteri letti);
  **Più capaci** compare quando il provider comunica un indice di capacità
  misurato da test indipendenti. L'ordine scelto viene ricordato.
- **Casa produttrice**: un pulsante per ogni casa, con il numero dei suoi
  modelli; **Scelte rapide** raccoglie le scelte pronte del provider.
- **Mostra tutti** toglie i filtri.

Nell'elenco ogni modello riporta la casa e il prezzo accanto al nome; con Kira
Cloud anche per quanto tempo chi lo esegue può conservare i dati, con le parole
del catalogo («Conservazione zero», «Senza conservazione zero (fino a 30
giorni)», «Non dichiarato»). Le stesse parole sono sulle schede della pagina
**Modelli**, con la loro spiegazione sotto i filtri, e nella riga sotto il
campo di scrittura per il modello in uso: passandoci sopra con il mouse
compare la spiegazione. Il modello in uso resta sempre in elenco, anche quando
i filtri lo nasconderebbero. Nella pagina **Modelli** le schede sono raggruppate per casa
produttrice, oppure in un'unica classifica quando scegli un ordine per prezzo
o capacità. Gli aiuti non compaiono per gli elenchi corti.

La pagina mostra fino a 40 schede per volta. Con **Mostra altri modelli**
puoi aggiungere le successive. La ricerca e i filtri agiscono subito su
tutto il catalogo disponibile, anche sulle schede che non hai ancora aperto.

![La finestra Provider, modello e ragionamento aperta sopra il campo di scrittura](../images/model-popover.png)

![La pagina Modelli con la ricerca, i filtri per tipo e casa produttrice e le schede raggruppate; account, modelli e prezzi sono di esempio](../images/model-filters.png)

### Il menu + del campo di scrittura

**+** apre un menu sopra il campo. In alto, **Aggiungi al messaggio**:
**Allega file o immagini**, **File del progetto** (come digitare `@`) e
**Cattura finestra attiva**. Poi **Strumenti**: **Browser integrato**,
**Canvas**, **Studio** (quando è installato), **Memoria del progetto**,
**Domande** (con il numero delle risposte attese), **Conoscenza e strumenti**
e **Team**. **Altro** apre una seconda pagina con **Uso e costi**, **Contesto e
memoria**, **Artefatti del progetto**, **Coda del progetto**, **Automazioni e
trigger**, **Anima** (o il nome dell'identità in uso), **Impostazioni web**,
**Kira Spotlight**, **Altre azioni della chat…** (le **Azioni rapide**,
**Ctrl+Shift+P**) ed **Etichette accanto alle icone**, che mostra i nomi
accanto alle icone del campo e ricorda la scelta (anche in
**Impostazioni → Lavoro** e nel menu **Visualizza**). **Esc** o un clic fuori
chiudono il menu; **Indietro** torna alla prima pagina. Gli strumenti restano
raggiungibili anche con il browser affiancato alla chat.

### I pannelli a destra

Conoscenza, Contesto, Memoria, Uso, Ricerca, File, Riprendi, Anima e i dettagli
del Team si aprono in un pannello a destra della conversazione. In cima al
pannello una fila di schede — **Ricerca**, **Anima**, **Contesto**, **Memoria**,
**Conoscenza**, **Uso**, **File**, **Riprendi** — permette di passare da un
pannello all'altro senza tornare alla chat. Nelle finestre ampie la chat si
restringe; in quelle strette il pannello si sovrappone. Nel titolo del pannello
trovi **Espandi pannello**, **Affianca alla chat** e **Chiudi pannello**;
**Esc** chiude. Un clic sulla chat non chiude il pannello.

La bozza del messaggio, gli allegati e il browser restano intatti mentre
consulti i pannelli: cambiare pannello non chiude le pagine aperte né
restituisce automaticamente il controllo del browser. I pannelli Conoscenza,
Ricerca e Contesto conservano selezione e bozze per lo stesso progetto o la
stessa chat; un altro progetto mostra dati separati.

### La pagina Modelli

In **Modelli** ogni modello è una scheda con l'identificativo letterale, la
dichiarazione sugli strumenti, la dimensione quando il provider la comunica e i
livelli di ragionamento dichiarati; la scheda selezionata è bordata con il
colore d'accento. I dati grezzi restituiti dal provider restano sotto **Dati
del provider**, chiusi finché non li apri. Nessun valore viene inventato: ciò
che il provider non dice resta sconosciuto.

### Il selettore di cartelle e file

**Sfoglia…** nel nuovo progetto, **Allega** nel campo di scrittura ed
**Esporta** per chat e memoria aprono lo stesso selettore di Kira, con tema e
caratteri dell'interfaccia.

- **Percorso**: indietro e avanti (**Alt+←** e **Alt+→**), cartella superiore
  (**Backspace**) e il percorso a segmenti, che puoi cliccare. Con **Ctrl+L** o
  la matita scrivi o incolli un percorso, anche Windows (`C:\…`) o di rete WSL
  (`\\wsl.localhost\…`); il percorso di un file apre la sua cartella con il
  file selezionato.
- **Luoghi**: Home e, quando esistono, Scrivania, Documenti e Scaricati; le
  cartelle dei progetti di Kira; le cartelle usate di recente; su WSL i dischi
  di Windows; la radice. Ogni selettore riparte dall'ultima cartella confermata
  per lo stesso uso.
- **Elenco**: cartelle prima, ordinabile per nome, data o dimensione con un clic
  sull'intestazione. **Cerca in questa cartella** filtra per nome, **Ctrl+H**
  mostra i file nascosti e digitando le prime lettere di un nome lo selezioni.
  Doppio clic o **Invio** aprono una cartella o scelgono un file; con **Allega**,
  **Ctrl** e **Shift** estendono la selezione e **Ctrl+A** seleziona tutti i file.
- **Dettagli**: tipo, dimensione o numero di elementi, data, permessi e percorso,
  con la miniatura delle immagini e le prime righe dei file di testo. Il
  pannello si nasconde con il pulsante dei dettagli e non compare nelle finestre
  strette.
- **Azioni**, anche dal menu del tasto destro: **Nuova cartella**
  (**Ctrl+Shift+N**), **Rinomina** (**F2**), **Copia percorso** (**Ctrl+C**),
  **Apri nel gestore file** o con l'app predefinita (secondo **Apri i file
  con**) e **Aggiorna** (**F5**). La rinomina non sostituisce mai un elemento
  esistente e il selettore non elimina file.
- **Salvataggio**: scegli la cartella e il nome; l'estensione si aggiunge se
  manca e Kira chiede conferma prima di sostituire un file esistente.

Puoi trascinare una cartella o un file nella finestra per aprirne la posizione.
Le cartelle lente, come i dischi di Windows sotto WSL, si caricano senza
bloccare l'interfaccia; ne vengono mostrati al massimo 5.000 elementi.

### Tema e colonna di lettura

Il tema Kira è una grafite calda con accento ambra nella modalità scura e un
fondo avorio in quella chiara; sono disponibili anche i preset Neutro e Caldo,
colori personalizzati e caratteri a scelta. La conversazione usa per default
una colonna di lettura centrata: per occupare tutta la larghezza attiva la
larghezza piena in **Impostazioni → Aspetto**. I messaggi tuoi sono allineati a
destra con larghezza limitata; le risposte di Kira mostrano la mascotte. Tutte
le opzioni sono in [Aspetto e lingua](ASPETTO_E_LINGUA.md).

### Indicatori di stato

Pallini e simboli accompagnano ogni operazione e ogni richiesta:

| Colore | Significato |
| --- | --- |
| Colore d'accento del tema che pulsa (ambra nel tema Kira) | Attività in corso |
| Verde con spunta | Operazione confermata dal servizio |
| Rosso | Errore registrato |
| Ambra | Attesa, pausa o esito incerto |
| Grigio | In coda, annullata o stato sconosciuto |

Le etichette restano leggibili anche senza distinguere i colori. Nel tema Kira
attività in corso e attesa hanno tinte simili: le distinguono la pulsazione, il
simbolo e l'etichetta. Il verde riguarda l'esito registrato dell'operazione:
non certifica il raggiungimento dell'obiettivo. Se una richiesta termina ma uno
strumento ha fallito, Kira mostra **Richiesta terminata** e il numero di
operazioni non riuscite. Il Team ha un proprio stato (per esempio **In pausa**
in ambra) indipendente da quello della chat. Pulsa solo un'attività davvero in
corso; la pulsazione si ferma quando la finestra è nascosta, quando le
animazioni sono ridotte (**Riduci le animazioni** in **Impostazioni →
Aspetto**) o quando la riga esce dalla vista.

### La riga di attività e il tempo trascorso

Mentre Kira lavora, tra la conversazione e il campo di scrittura una riga
mostra la mascotte, lo stato del lavoro (**Sto pensando…**, **Sto
rispondendo…**, **Eseguo strumenti…**, **Compattazione…**), il tempo trascorso,
**Dettagli** e **Ferma**. Mentre un'operazione è in corso la riga la nomina
come la mostra la chat: «Sta eseguendo: pytest -q», «Sta leggendo: …», «Sta
scrivendo: …», «Sta cercando: …» o «In corso: …»; **Eseguo strumenti…** resta
per le operazioni senza un comando o un oggetto da nominare. La riga resta
anche quando qualcosa chiede attenzione (un'attesa, un errore, operazioni non
riuscite) e sparisce a lavoro concluso: lo stato finale e la durata restano
nell'intestazione della risposta di Kira («Kira · 00:04 · completo»), e l'icona
**Dettagli** fra le azioni della risposta, o un clic sullo stato, apre i dati
registrati di quell'esecuzione. **Sto pensando…** è un'etichetta convenzionale
di attesa, non una traccia del ragionamento. Il tempo decorre dalla
registrazione della richiesta e non è una stima del tempo necessario a finirla;
il contatore si ferma quando la finestra è nascosta o minimizzata.

### Il pannello di lavoro

L'ultima icona della barra in alto apre accanto alla chat il **pannello di
lavoro**; lo aprono e chiudono anche **Ctrl+Shift+D** e **Visualizza → Mostra
pannello di lavoro**. Parte chiuso e Kira ricorda se lo tieni aperto (la stessa
scelta è in **Impostazioni → Lavoro → Mostra il pannello di lavoro**). Quando la
finestra è stretta il pannello si apre sopra la chat invece che accanto. **Esc**
o la **×** in alto lo chiudono; con la tastiera **Tab** e le frecce passano da
una scheda all'altra.

- **Sessione**: provider, modello e livello di ragionamento, con **Cambia
  modello o livello** e le **Capacità del modello**; con Ollama anche
  **Contesto richiesto** e **Ragionamento interno del modello**. Poi il
  **Contesto usato** (con **Contesto e memoria** e **Contesto fornito da
  Kira**), i **Costi** di questa chat e, con Kira Cloud, la quota del mese e
  Kira Eco di oggi (oppure il saldo, con un servizio che conta ancora a
  credito; con **Uso e costi**), le **Richieste in coda** e i **Permessi** della chat
  (con **Coda del progetto** e **Memoria e permessi del progetto**), infine la
  cartella del progetto con **Apri cartella**.
- **File**: i file che Kira ha letto o modificato in questa chat. Un clic
  mostra l'operazione nella conversazione, l'icona accanto apre il file. Sotto
  trovi gli artefatti del progetto e **Tutti gli artefatti del progetto**.
- **Attività**: il riepilogo e le ultime azioni di Kira in questa chat, ognuna
  con il suo esito; i comandi si vedono come nella chat, il comando vero con
  sopra la descrizione del modello quando c'è. Un clic mostra l'operazione
  nella conversazione con i dettagli aperti; **Attività registrate del
  progetto** apre la pagina [Attività](#attività).

Il pannello mostra solo ciò che Kira ha registrato: chiuderlo non interrompe
nulla e non cambia la chat.

## Scrivere richieste

Questa sezione e la successiva descrivono il ciclo quotidiano: scrivere,
inviare, leggere. I dettagli su ogni comando della chat sono in [Chat e
strumenti](CHAT_E_STRUMENTI.md).

### Le quattro modalità

Il chip della modalità riguarda la prossima richiesta:

| Modalità | Che cosa fa |
| --- | --- |
| **Esegui** | Svolge la richiesta con i permessi del progetto. |
| **Pianifica** | Analizza e propone un piano, in sola lettura. |
| **Revisione** | Cerca problemi concreti nel progetto, in sola lettura, senza modificare file. |
| **Riepiloga** | Produce un riassunto leggibile della conversazione, in sola lettura. |

Le modalità di sola lettura non cambiano i permessi salvati del progetto. Per
applicare un piano scegli **Esegui** e invia una nuova richiesta esplicita. Il
piano finale di Codex compare nella conversazione come risposta formattata anche
quando arriva come piano nativo. **Riepiloga** produce una risposta leggibile:
non sostituisce la compattazione del contesto (vedi [Contesto e
memoria](#contesto-e-memoria)).

### Invia, Accoda, Invia indicazioni e Ferma

- **Invia** (**Ctrl+Invio**) avvia una richiesta nella chat selezionata quando
  non c'è lavoro in corso.
- Mentre nella stessa chat un turno è attivo, il pulsante diventa **Invia
  indicazioni**: il testo viene aggiunto al lavoro in corso senza fermare lo
  strumento già avviato. Le indicazioni sono solo testo, fino a 32.000 byte; gli
  allegati richiedono una richiesta separata. Con OpenAI diretto, OpenAI API, Google Cloud,
  Kira Cloud, DeepSeek Account, Ollama e OpenRouter con chiave propria le indicazioni entrano nella prossima
  chiamata al modello, dopo la risposta o lo strumento in corso; con Codex Kira
  usa il suo invio al turno attivo, quando disponibile. Con DeepSeek Web e
  Claude Code le indicazioni non sono disponibili: usa **Accoda**. Le operazioni
  di un gruppo non ancora iniziate possono essere rinviate per recepire la
  correzione. La chat distingue attesa, invio, ricezione confermata ed esito da
  verificare: la conferma del provider non prova che il modello abbia già
  applicato le indicazioni, quindi controlla la risposta e le ricevute. Modello,
  ragionamento e permessi del turno restano quelli scelti alla partenza.
- **Accoda** compare mentre c'è lavoro in corso e salva una richiesta separata
  per un turno successivo. Se sta lavorando un'altra chat, il messaggio resta
  destinato alla chat selezionata e non modifica il lavoro dell'altra.
- **Ferma** chiede al servizio di cancellare il turno in corso della chat
  selezionata e attende l'esito; il lavoro di un'altra chat si ferma aprendo
  quella chat. Chiedere l'interruzione non è una prova che sia avvenuta:
  osserva lo stato. **Ferma** mette in pausa anche le continuazioni di un
  obiettivo autonomo e annulla le risposte automatiche sui risultati dei Team
  ancora in attesa per quella chat.

Prima dell'invio Kira conserva privatamente l'identità delle richieste della
chat (invii, coda, indicazioni, diramazioni, cambi di provider, obiettivi,
compattazioni, note del contesto, messaggi e riprese del Team dalla chat) e
delle modifiche ad Anima, Ricerca e strumenti del progetto: riaprire la
finestra o cambiare chat non le trasforma in nuove operazioni e un esito
incerto non viene ripetuto automaticamente. Le identità dei comandi dei Team e
delle aperture native restano in memoria finché la finestra è aperta: dopo un
riavvio controlla **Attività** o la vista Team prima di ripeterli. Se vuoi
davvero procedere con una richiesta distinta dopo un esito incerto, controlla
prima chat, coda e **Attività**; **Gestisci chat → Consenti nuove richieste
separate…** chiede conferma, non invia nulla e abilita una nuova richiesta che
potrebbe duplicare un effetto precedente.

### Far leggere un testo ad alta voce

Con **Kira Cloud** puoi scegliere nella chat un **modello vocale** (filtro
**Audio**, icona a onda): il messaggio che scrivi viene letto ad alta voce e la
risposta è un audio con un lettore. Sotto il messaggio compare la barra **Voce**
con i controlli del modello (voce, lingua, velocità, indicazioni di stile,
**Espressioni**, **Dialogo**), il numero di caratteri, la quota del mese
stimata e la durata; per un audio lungo Kira chiede conferma (con un servizio
che conta ancora a credito la stima è in euro e la conferma arriva sopra 0,10
€ a messaggio). Nel lettore puoi
riprodurre, mettere in pausa, riprendere e **Salvare con nome**; se il progetto
consente la scrittura il file va anche in `generated_audio/`. Tutti i dettagli
sono in [Provider](PROVIDER.md#voce-testo-letto-ad-alta-voce).

### Allegare file e immagini

Premi **Allega** nel campo di scrittura e scegli i file. Per le immagini puoi
anche incollarle dagli appunti con **Ctrl+V**, **Shift+Ins** o **Incolla**,
oppure trascinarle nella finestra quando il sistema inoltra il trascinamento.
Ogni immagine compare con anteprima, nome e dimensioni e puoi rimuoverla prima
di premere **Invia**. La preparazione è locale: il contenuto viene trasmesso al
provider solo insieme al messaggio. Puoi inviare anche solo immagini, o
accodarle con il testo.

Le immagini arrivano al modello come **contenuto visivo** con **Codex** (fino a
quattro PNG), **OpenAI diretto · ChatGPT**, **OpenAI API** (con modelli compatibili), **Google Cloud · Vertex AI**,
**Kira Cloud** (solo con i modelli che nel catalogo dichiarano di accettare immagini),
**DeepSeek Account** (solo con i modelli che nel catalogo dichiarano
il supporto alle immagini), **DeepSeek Web** (con entrambi i suoi modelli),
**Claude Code · uso personale** (fino a quattro PNG) e **OpenRouter con chiave propria** (solo con i modelli che nel catalogo dichiarano di accettare immagini). Con
**Ollama**, **Allega** e incolla inseriscono nel messaggio il percorso locale
del file, anche per le immagini: il modello riceve testo, non pixel.

Limiti per le immagini come contenuto visivo:

| Limite | Valore |
| --- | --- |
| Immagini per messaggio | 4 |
| Formati accettati | PNG, JPEG, WebP, GIF statica (le animazioni sono rifiutate) |
| File sorgente | al massimo 32 MiB; 32 milioni di pixel, 250 milioni per una foto JPEG |
| Dopo la conversione in PNG | 8 MiB per immagine, 16 MiB per messaggio |

Una foto del telefono convertita in PNG supera spesso gli 8 MiB: Kira la riduce
solo quanto serve per stare nel limite, e la sua scheda lo dice, per esempio
«2560 × 1920 · ridotta da 4032 × 3024». Il file sul computer non cambia mai.
Con più foto nello stesso messaggio la prima può arrivare a 8 MiB, e ognuna
lascia almeno 2 MiB a ciascuna di quelle che si possono ancora aggiungere:
così quattro foto stanno sempre nei 16 MiB del messaggio. Quando un'immagine
non si può allegare, sotto il campo di testo Kira dice perché e cosa fare. Le
foto HEIC dell'iPhone non si leggono: esportale in JPEG, oppure sull'iPhone
scegli **Impostazioni → Fotocamera → Formati → Più compatibile**.

Le immagini nella bozza vengono salvate per chat e ritrovate dopo un riavvio. Se
passi a un modello senza visione tenendo immagini nella bozza, Kira lo segnala:
scegli un modello compatibile o rimuovi quegli allegati. Un rifiuto del provider
viene mostrato senza sostituire il modello. Scrivere o incollare solo un
percorso resta testo: non allega i byte e non permette al modello di vedere
l'immagine. I file diversi dalle immagini vengono inseriti come riferimenti
modificabili; leggerli richiede strumenti e permessi disponibili, e un
riferimento non garantisce che il modello capisca quel tipo di file.

Kira conserva copie PNG private delle immagini inviate nella cartella
`image-attachments/` dei propri dati; gli altri allegati possono usare
`attachments/`. Gli originali restano invariati. Rimuovere un allegato dalla
bozza non cancella i file già importati né le immagini dei messaggi inviati.

**Da Windows (WSL):** in Esplora file copia i file con Ctrl+C e incollali in Kira
con Ctrl+V; Kira riconosce i percorsi accessibili in WSL. Il trasferimento può
richiedere un momento: aspetta l'anteprima o il riferimento prima di inviare.
Il trascinamento diretto verso la finestra Linux dipende da WSLg: quando non
arriva, usa copia/incolla o **Allega**. Nel selettore i dischi di Windows sono
tra i luoghi (il disco C: è `/mnt/c`).

### Riferimenti ai file con `@`

Digita `@` nel messaggio (o scegli **+ → File del progetto**) e cerca un nome: Kira inserisce un
riferimento modificabile senza inviare nulla. La ricerca copre la cartella del
progetto ed esclude collegamenti simbolici, cartelle generate, nomi sensibili e
file ignorati da Git quando disponibile; se raggiunge un limite, affina il
termine. Un riferimento non cambia i permessi e non garantisce che il modello
possa leggere quel tipo di file. **Allega** resta disponibile per scegliere
esplicitamente altri file.

### Azioni rapide

**Azioni** nella barra in alto, **Altre azioni della chat…** nel menu **+**,
**Ctrl+Shift+P** o il carattere `/` all'inizio del messaggio (o dopo uno spazio)
aprono **Azioni rapide**: cerca una funzione per nome o descrizione (anche con
termini come `model`, `plan`, `diff`, `queue`) e selezionala. Le azioni aprono
il pannello corrispondente o preparano una richiesta nella bozza: non serve
imparare comandi. **Ctrl+C** continua a copiare il testo e Tab mantiene la
normale navigazione tra i controlli.

### Bozze e cronologia dei messaggi inviati

La bozza di ogni chat si salva privatamente e torna disponibile dopo una
normale chiusura e riapertura; ogni chat conserva il proprio testo e i propri
allegati. Il file delle bozze ha un limite complessivo di 2 MiB, al massimo 100
bozze e 262.144 byte per testo. Se una bozza non entra, compare l'avviso
**Bozza non salvata**: conserva il testo prima di uscire, perché Kira non
elimina silenziosamente altre bozze per fare spazio. Il recupero riguarda il
campo della chat, non gli altri editor temporanei dell'app.

**Cronologia dei messaggi inviati** (da **Azioni rapide**) cerca tra gli ultimi
200 messaggi confermati dal servizio, in tutti i progetti, e mostra quelli del
progetto corrente. **Riutilizza nella bozza** inserisce il testo senza inviarlo.
**Svuota cronologia locale del progetto** cancella solo questo elenco
riutilizzabile: conversazioni e bozze restano. Per fare spazio alle bozze Kira
può rimuovere prima le voci più vecchie di questo elenco; la cronologia delle
conversazioni resta nel database.

## Leggere i risultati

### Risposte formattate

Le risposte mostrano grassetto, corsivo, titoli, elenchi, tabelle e blocchi di
codice, anche nelle conversazioni già salvate. Per copiare un comando senza i
delimitatori Markdown, selezionalo e premi **Ctrl+C**; **Copia comando** nel
blocco fa lo stesso. Le azioni di un messaggio sono icone che compaiono quando
ci passi sopra col mouse o le raggiungi con **Tab**; sull'ultima risposta di
Kira restano visibili. **Copia** copia l'intera risposta nel suo Markdown
originale; **Testo** mostra la sorgente e **Formattato** ripristina la vista
formattata.

I link si aprono solo al clic: pagine HTTP/HTTPS nel browser di sistema, oppure
documenti presenti nel progetto con l'applicazione scelta in **Impostazioni →
Lavoro → Apri i file con**. Script ed eseguibili vanno aperti nel tuo editor.
Le immagini nel Markdown sono mostrate come descrizioni, senza scaricare nulla.
I risultati degli strumenti restano testo letterale. Con **Punteggiatura
tipografica** (in Aspetto) cambia solo la visualizzazione della prosa: il testo
copiato con **Copia**, la vista sorgente e l'esportazione restano originali.

### Ricevute e riquadro del turno

Le operazioni compaiono come righe collegate da un filo colorato. Ogni riga
mostra il nome (**Lettura del file**, **Scrittura del file**, **Ricerca nel
testo**…) con il percorso o l'oggetto, l'esito registrato e un'anteprima
limitata di un eventuale errore; un'operazione confermata mostra solo il segno
di spunta. Un comando si vede com'è davvero, in carattere a spaziatura fissa:
la sua prima riga, senza l'involucro della shell (`bash -lc`, `sh -c`,
`cmd /c`, `powershell -Command`), e per uno script su più righe «(+N righe)».
Vale per i comandi di Kira, di Codex e di Claude Code. Quando il modello scrive
una breve descrizione del comando (per esempio «Esegue i test»), la riga la
mostra come titolo, con il comando vero sempre sotto: la descrizione è scritta
dal modello e non prova che cosa fa il comando. Il comando completo, involucro
compreso, resta nell'output, in **Copia comando** e in **Dati**. Una riga
riuscita può portare anche un avviso: per esempio, con **Host fidato**,
**Eseguito senza blocco delle scritture: questo sistema non lo offre.** quando
il comando è partito senza alcuna limitazione (vedi
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#che-cosa-limita-davvero-host-fidato)).
Gli strumenti sconosciuti mantengono il loro nome letterale. Premi la riga per
aprire l'output originale, **Copia** e **Dati**.

Le parti che il servizio ha già nascosto per sicurezza, per esempio una chiave
dentro un comando, si vedono come «••••» nella riga, nell'anteprima
dell'errore, nel pannello di lavoro e nella riga di attività. Cambia solo la
visualizzazione: **Dati**, **Copia comando**, l'output, l'esportazione e la
cronologia salvata riportano il segno del servizio (`[REDACTED]`).

Il lavoro di Kira in un turno sta in un solo **riquadro**, sopra la risposta.
Mentre Kira lavora, la riga del riquadro dice da quanto tempo e che cosa ha
fatto finora, per esempio «Al lavoro da 12 min · 32 comandi · 3 file letti · in
corso»; sotto compaiono l'operazione in corso («Sta eseguendo: pytest -q») e,
in corsivo, l'ultima frase che Kira ha scritto. A fine turno la riga dice
quanto ha lavorato, per esempio «Ha lavorato 15 min · 37 comandi · 5 file letti
· 2 file scritti». Le frasi che Kira scrive tra un'operazione e l'altra non
diventano messaggi a parte: dentro il riquadro sono titoletti, prima dei passi
a cui portano. La risposta finale resta fuori, sotto il riquadro, e così le
immagini e l'audio. Le tue indicazioni durante il turno, le voci del Team, gli
avvisi e le approvazioni restano dove sono arrivati e dividono il riquadro: le
parti precedenti dicono solo che cosa ha fatto Kira, per esempio «Ha letto 2
file · eseguito 1 comando». Una risposta di Kira senza testo, immagini né
audio non lascia righe vuote, nemmeno nelle chat riaperte o nei Team.

Un errore non apre il riquadro: la riga lo conta in rosso («1 errore», «2
errori», «1 esito non confermato») e un clic apre il riquadro al primo passo
non riuscito. **Dettagli** a destra apre il riquadro, **Nascondi** lo richiude.
Dentro una riga, un output lungo mostra prima poche righe: **Mostra tutto**
apre il testo disponibile e **Riduci** lo richiude; **Copia** copia sempre il
contenuto completo. Per gli output molto grandi usa **Esporta** o gli
artefatti. **Dati** apre i dettagli dell'evento; i file registrati come
risultati sono in **File** (**Artefatti del progetto**). Non tutti i file
creati da comandi Codex diventano automaticamente un artefatto: puoi anche
ispezionare la cartella con **Apri cartella** nella scheda **Sessione** del
pannello di lavoro.

Aprire una riga mantiene la posizione di lettura e sospende lo scorrimento
automatico; **Ultimi aggiornamenti** torna in fondo e lo riattiva. Mentre leggi
messaggi precedenti, i nuovi risultati non spostano la vista. La vista della
chat è limitata alle ultime 60 esecuzioni e 600 righe (l'avviso **Cronologia
limitata alle ultime 60 esecuzioni** riguarda solo la porzione mostrata, non
una cancellazione): **Esporta chat in Markdown** salva tutto. I conteggi del
riquadro comprendono anche le operazioni del turno già uscite dalla vista, che
lì non si possono più aprire. Quando apri una chat, Kira mostra «Caricamento
della chat…» e poi presenta direttamente gli ultimi messaggi.

### Attività

**Attività** nella barra laterale raccoglie le esecuzioni del progetto aperto
(fino alle 500 più recenti, escluse quelle dei membri dei Team): per ciascuna
lo stato, l'ora di avvio nel fuso orario del computer, un estratto della
richiesta, l'eventuale errore, **Dettagli** (identificativi, richiesta, orari
in UTC e informazioni dell'evento) e **Apri chat**. Ogni esecuzione ha il
proprio stato finale: più righe **Completato** si riferiscono a richieste
diverse, non a lavoro ripetuto.

### Il riquadro di errore

Se l'ultima richiesta della chat non riesce o viene interrotta, vicino al campo
di scrittura compare un riquadro con il motivo disponibile e un riferimento
alla richiesta; **Dettagli** mostra l'errore completo e, se il provider li
fornisce, codice HTTP e identificativo della chiamata. Il riquadro riappare
quando riapri la chat e viene sostituito dalla richiesta successiva; gli esiti
precedenti restano in **Attività**.

Un messaggio già presente nella conversazione è stato salvato da Kira anche se
la chiamata al provider fallisce. Per esempio **HTTP 503** indica che il
provider non era disponibile per quella richiesta; il solo codice non dice la
causa precisa. Kira mostra l'errore senza reinviare la richiesta né cambiare
modello: prima di riprovare, controlla le azioni già eseguite.

**Invia report** apre il testo esatto della segnalazione (senza il testo della
tua richiesta) e lo invia solo dopo **Conferma e invia**. Il codice ricevuta
`KIRA-…` compare solo quando il servizio conferma di averla salvata.

### Inviare un feedback

**Aiuto → Invia feedback…** (oppure **Azioni**, Ctrl+Shift+P, «feedback»)
apre una finestra in due passi per mandare a chi sviluppa Kira Desktop
un'idea, un problema o altro.

1. **Scrivi.** Scegli **Idea**, **Problema** o **Altro** e scrivi il messaggio
   (da 10 a 4.000 caratteri). L'**email per la risposta** è facoltativa: la
   usiamo solo per risponderti da info@kiradesktop.com; senza email il
   feedback resta anonimo. **Allega dettagli tecnici**, spenta in partenza,
   aggiunge la diagnostica di Kira, provider e modello in uso e l'ultimo
   errore della chat (senza il testo della richiesta). Partono sempre la
   versione di Kira, il sistema operativo e l'ID installazione: senza dettagli
   tecnici il servizio ne conserva solo un'impronta contro gli abusi.
2. **Controlla cosa parte.** Vedi il testo esatto che verrà inviato, con
   percorsi personali, token e chiavi già tolti (`[USER]`, `[REDACTED]`) e,
   nei dettagli tecnici, le email (`[EMAIL]`). Niente parte finché non premi
   **Conferma e invia**. Dopo l'invio compare il codice `FB-…`: conservalo se
   vuoi chiederne la cancellazione.

Se l'invio non riesce (rete, troppi invii in poco tempo, servizio chiuso o non
raggiungibile) il testo resta nella finestra e **Riprova** lo invia di nuovo.
Il testo resta anche se chiudi la finestra per sbaglio, finché l'app è aperta;
non viene salvato su disco. Il feedback funziona anche con le **Statistiche
anonime di versione** spente e non conta l'installazione. Il servizio lo
conserva 90 giorni; i dettagli sono nell'[informativa
privacy](https://kiradesktop.com/privacy#feedback-app).

### Il riepilogo del ragionamento

Quando il provider lo fornisce (Codex, OpenAI diretto, OpenAI API, Google Cloud · Vertex AI,
Kira Cloud con i modelli di ragionamento, DeepSeek Web con DeepSeek Reasoner
e i modelli di ragionamento di OpenRouter con chiave propria),
nella risposta di Kira, sotto l'intestazione, compare la riga chiusa
**› Ragionamento** con il titolo del passaggio o lo stato; un clic la apre e
mostra il riepilogo da selezionare, con l'indicazione del provider e di
eventuali parti incomplete, oppure la nota che il provider non ha fornito un
riepilogo. Ogni risposta porta il ragionamento della propria esecuzione;
finché Kira non ha ancora scritto la risposta, il riepilogo in arrivo compare
sopra il campo di scrittura. È il riepilogo pubblico del provider: non certifica che un'operazione sia
stata eseguita, e **Sto pensando…** continua a indicare elaborazione. **Mostra
riepiloghi del ragionamento** in **Impostazioni → Lavoro** (o **Nascondi** nella
riga aperta) nasconde o mostra i riepiloghi senza interrompere il lavoro. Se il provider non invia un riepilogo,
Kira lo indica e prosegue; con Ollama, DeepSeek Account e Claude Code il
riepilogo non è disponibile. Per DeepSeek Web è il ragionamento che il sito
stesso mostra.

## Gestire le chat

### Nuova chat, rinomina, archivio

**+ Nuova chat** (**Ctrl+Shift+N**) apre una conversazione vuota nel progetto,
conservando modello e livello di ragionamento scelti. La chat viene salvata al
primo invio e prende il titolo dalla prima richiesta; **⋯** accanto al nome
permette di rinominarla. Kira ricorda l'ultima chat aperta per ogni progetto.

**Gestisci chat → Archivia chat** nasconde dall'elenco principale una chat
inattiva e senza richieste in coda, conservando cronologia e riferimenti. In
**Chat archiviate** puoi aprirla o ripristinarla; una chat aperta da lì si può
esportare, ma va ripristinata prima di inviare nuovi messaggi. Le chat
archiviate non alimentano nuovi estratti di memoria condivisa.

### Continua da qui

**Continua da qui** crea una nuova chat che parte dalla fine della conversazione
o da una richiesta completata scelta nell'elenco; l'originale resta disponibile.
Il nuovo ramo non annulla le modifiche già fatte ai file. Con Codex la
diramazione è nativa: i punti intermedi richiedono un confine registrato dal
provider e per chat meno recenti può essere disponibile solo la fine; il
contesto precedente resta nel provider e la cronologia locale del ramo parte
dalle nuove richieste, con **Apri chat originale** nel banner per rileggere i
messaggi precedenti. Con gli altri provider Kira copia esplicitamente il
contesto testuale registrato, entro i limiti dichiarati.

### Esportare e copiare

**Esporta chat in Markdown** (anche da **⋯** nella barra in alto) salva
l'intera conversazione persistita con le sue ricevute, anche quando la vista ne
mostra solo una parte: include le indicazioni aggiunte durante il lavoro e gli
output parziali conservati. I percorsi degli artefatti restano riferimenti, i
file non vengono incorporati. L'esportazione di un ramo contiene ciò che Kira ha
registrato in quel ramo: per la cronologia originale esporta anche la chat di
partenza. La redazione automatica riconosce solo alcune forme di dati sensibili:
controlla sempre un'esportazione prima di condividerla. **Copia ultima
risposta** copia il testo dell'ultima risposta completata visibile;
**Ctrl+Shift+C** copia la conversazione. La memoria del progetto si salva in
JSON con **Esporta JSON** in **Memoria e istruzioni del progetto**.

### La coda

**Coda** mostra le richieste in attesa con chat di destinazione, modalità e
stato. Prima dell'avvio puoi modificarne il testo, spostarle con le frecce o
rimuoverle. La coda ammette fino a 64 richieste per progetto, ciascuna di
massimo 8.000 byte di testo.

La coda prosegue da sola dopo un lavoro completato. Dopo un errore, una
cancellazione o un riavvio del servizio resta in pausa: controlla l'esito e
premi **Riprendi coda**. **Pausa coda** impedisce nuove partenze e lascia
terminare il turno corrente. Chiudere la finestra non ferma il servizio e non
cancella la coda.

### Obiettivo della chat e obiettivo autonomo

**Obiettivo della chat** (da **Azioni rapide**) permette di descrivere il
risultato desiderato e salvarlo. Finché è attivo, Kira lo include nel contesto
dei nuovi turni e lo mostra in un riquadro sopra la conversazione, con **Apri**
per i controlli; vederlo non avvia nulla. **Continua con un passo** avvia una
sola richiesta esplicita; **Pausa obiettivo**, **Riprendi obiettivo** e **Segna
completato** regolano il suo stato senza sostituire **Ferma** per un turno già
avviato.

Per lasciare che Kira porti avanti l'obiettivo da sola, scrivi `/obiettivo`
seguito dal risultato desiderato (valgono anche `/obbiettivo` e `/goal`) oppure
scegli **Avvia autonomamente** nel pannello. Kira prosegue a cicli, conserva un
riepilogo dei progressi, attende i risultati dei Team e consulta la cronologia
quando le servono dettagli. Nel pannello puoi impostare **Cicli massimi**
prima dell'avvio. Il comando testuale non imposta un limite. `/obiettivo stato`,
`/obiettivo pausa` e `/obiettivo riprendi` mostrano l'avanzamento, fermano i
cicli successivi e riattivano un obiettivo fermo; valgono anche le forme inglesi
`status`, `pause` e `resume` con ciascuno dei tre comandi, per esempio
`/goal pause`. Il comando senza testo apre i controlli. Dopo un riavvio o un
esito incerto Kira conserva i progressi e chiede una ripresa esplicita. Il
completamento è una valutazione del modello, motivata da risultati registrati o
da un elaborato: può essere sbagliata. Tutto il resto è in
[Obiettivi autonomi](OBIETTIVI_AUTONOMI.md).

### Domande persistenti

Quando il modello pone una scelta con una domanda strutturata, Kira apre un
riquadro dedicato: scegli una risposta oppure **Altro** e scrivila, poi premi
**Invia risposta** quando hai completato tutte le domande. Nessuna opzione viene
inviata da sola. Puoi chiudere il riquadro e riaprirlo con **Domande** o
**Ctrl+Shift+Q**: la domanda resta disponibile anche se scorrono nuovi messaggi.
Le domande asincrone lasciano l'agente continuare; quelle bloccanti attendono.

Kira distingue risposta **salvata**, **in inoltro** e **inoltrata al provider**;
quest'ultimo stato non garantisce che il modello l'abbia già usata. Se il turno
termina o l'invio fallisce, la domanda viene chiusa: copia domanda e risposta in
un nuovo turno. Domande e risposte inviate sopravvivono alla riconnessione; le
risposte libere non ancora inviate restano solo in memoria e si perdono uscendo
dall'app o cambiando progetto. Una domanda scritta nel testo di una risposta non
diventa un modulo.

## Contesto e memoria

### Memoria del progetto

**Memoria del progetto** nel menu **+** mostra gli estratti che Kira prende dalle
altre chat del progetto, con l'interruttore **Usa estratti delle altre chat di
questo progetto**. **Modifica note del progetto** apre **Memoria e istruzioni
del progetto** (anche da **Azioni → Permessi del progetto**): istruzioni,
permesso del progetto (modificabile quando nel progetto non c'è lavoro attivo)
e un JSON modificabile con obiettivo, decisioni, domande e prossimo passo,
condiviso da tutte le chat del progetto; **Salva** registra le modifiche. Il
modello consulta la memoria con i suoi strumenti quando gli serve: non viene
allegata a ogni richiesta, mentre i membri dei Team la ricevono per intero.
Tieni separate ipotesi e conclusioni e indica file, eventi o altre prove: il
testo che scrivi non diventa automaticamente una conclusione verificata.
**Esporta JSON** salva la memoria.

### Estratti dalle altre chat

A ogni richiesta Kira aggiunge brevi estratti dalle altre chat dello stesso
progetto, con riferimenti: al massimo cinque chat e 6.000 caratteri aggiuntivi.
Le risposte precedenti sono contesto, non fatti verificati. Non vengono
recuperate chat di altri progetti né nuovi estratti dalle chat archiviate, e
gli estratti non attraversano identità (Anima) diverse. Puoi disattivare i
nuovi invii; quelli già ricevuti dal provider possono restare nella
conversazione. I permessi sui file non cambiano.

### Note importanti della chat

In **Contesto e memoria** trovi **Note importanti della chat**: scrivi un
vincolo o un dettaglio e premi **Conserva nota**. Le note sono separate dalla
sintesi del modello, restano nel contesto iniziale di ogni turno e
sopravvivono alla compattazione; **Rimuovi** elimina la nota senza toccare i
messaggi. Puoi aggiungere o rimuovere note quando nel progetto non c'è lavoro
in corso né richieste in coda. Sono disponibili con tutti i provider e non
sostituiscono le istruzioni del progetto né la memoria condivisa.

### Contesto e memoria: compattazione

**Contesto e memoria** (da **+ → Altro**, da **Gestisci chat** o dal pannello
**Uso**) mostra come Kira prepara il contesto per il modello.

Con **OpenAI diretto** la modalità è **Automatico — massimo disponibile**: Kira
usa il massimo dichiarato dal catalogo e riserva spazio per risposta e
strumenti. Il riquadro distingue **Finestra predefinita dichiarata** e **Massimo
dichiarato dal catalogo** (valori del provider), **Finestra usata da Kira**,
**Spazio riservato a risposta e strumenti** e **Soglia di compattazione**
(valori usati da Kira), **Ingresso dell'ultima richiesta misurata** (riportato
dal provider), **Ultima stima del contesto** e, se disponibile, **Ultimo
conteggio preliminare del provider**. Stima e conteggio descrivono l'ultimo
calcolo disponibile, non il prossimo invio. I token in cache occupano comunque
contesto; i totali cumulativi non indicano lo spazio libero.

Con **DeepSeek Account** la modalità è **Automatico — compattazione Kira**:
Kira stima la pressione prima dell'invio in base alla finestra di contesto del
modello scelto, la calibra con i token riportati dal provider, mantiene gli
scambi recenti e usa il modello selezionato per sintetizzare quelli precedenti,
senza strumenti. La sintesi consuma quota dell'account.

Con **Google Cloud · Vertex AI**, **Kira Cloud** e **OpenRouter con chiave propria** non c'è un
contesto salvato tra una richiesta e l'altra: a ogni richiesta Kira ricostruisce
la conversazione recente dalla cronologia registrata e, se non entra nella
finestra del modello, accorcia i risultati degli strumenti e i messaggi più
vecchi, lasciando intatti gli ultimi. Non viene prodotta alcuna sintesi e il
pannello **Contesto e memoria** mostra soltanto **Note e fonti della chat**.

Prima di esaurire il budget, anche durante un lavoro con strumenti, Kira prepara
un contesto più compatto: preferisce la compattazione nativa quando il provider
la supporta, altrimenti una sintesi strutturata con il modello selezionato. La
riga di attività mostra **Compattazione…**. Dopo una compattazione nativa parte
del contesto può restare in uno stato interno leggibile solo dal provider: in
quel caso **Ultima stima del contesto** resta **Non disponibile** e compare
**Ultima stima della parte visibile**. Se la risposta della compattazione nativa
non è utilizzabile, Kira mostra **Recupero del contesto** e tenta un riepilogo
con lo stesso modello; se fallisce anche quello, il contesto precedente resta
disponibile e l'errore viene segnalato. Nessun comando viene ripetuto per
ricostruire il risultato.

Con OpenAI diretto, OpenAI API e DeepSeek Account, **Compatta ora** avvia una
compattazione esplicita a chat inattiva (termina il lavoro e completa o
rimuovi le richieste in coda); con gli altri provider il pulsante non compare. Può usare risorse del piano e
aggiungere attesa; non modifica file. Chiudere il pannello non annulla
l'operazione. Per **Codex**, **Gestisci chat → Riduci il contesto** chiede al
provider di compattare la sua conversazione, con conferma e chat inattiva; Kira
conserva la propria cronologia. Se Codex segnala un proprio obiettivo nativo
ancora aperto, Kira può rifiutare ripresa o compattazione. Nessuna di queste
operazioni promette una quantità di token risparmiati.

**Memoria generata automaticamente** elenca decisioni, vincoli, risultati e
questioni aperte conservati dalla compattazione; ogni voce è un'affermazione
del modello. **Leggi fonte** apre il passaggio originale, pagina per pagina.
Durante una richiesta l'assistente può cercare e rileggere fonti della stessa
chat; non è garantito che richiami ogni dato da solo, quindi puoi indicargli
quale decisione controllare o salvare un vincolo nelle note. La cronologia
originale resta sempre esportabile. Approfondimenti in [Contesto e
memoria](CONTESTO_E_MEMORIA.md).

### Contesto fornito da Kira

**Contesto fornito da Kira** (nel pannello di lavoro, scheda **Sessione**,
oppure **Contesto inviato** in
**Memoria e istruzioni del progetto**) mostra ciò che Kira ha effettivamente
aggiunto all'ultima esecuzione: istruzioni del progetto, Anima, note, estratti,
obiettivo e l'elenco delle fonti che il modello può consultare, come la memoria
del progetto. Il provider può usare altro contesto interno non visibile; questa
vista non espone il ragionamento privato del modello.

### Ollama: contesto richiesto e ragionamento interno

Ollama riceve una finestra recente e limitata della chat, con l'indicazione dei
contenuti omessi; un modello con strumenti verificati può recuperare il resto.
Nel pannello di lavoro, scheda **Sessione**, in **Contesto richiesto** scegli
per questa chat **Predefinito Ollama** oppure **32K**, **128K** o **256K**:
finestre maggiori consumano più memoria e possono rallentare il modello, e la
RAM/VRAM disponibile può impedire di caricare i valori più alti. Nella stessa
scheda scegli anche il **Ragionamento interno del modello** (predefinito,
disattivato o attivato); Kira non mostra il testo interno del modello. Con il
ragionamento interno attivo e una cronologia lunga Ollama può impiegare alcuni
minuti prima di inviare dati: Kira attende fino a dieci minuti tra un
aggiornamento e l'altro prima di interrompere, un limite sull'attesa, non sulla
durata totale.

## Provider in breve

| Provider | Browser e Computer di Kira | Immagini allegate | Team | Obiettivi autonomi | Riepilogo del ragionamento |
| --- | --- | --- | --- | --- | --- |
| **Ollama** | Sì (strumenti verificati al primo uso; screenshot e Computer solo con un modello che accetta immagini) | No (percorsi come testo) | Sì | Sì | No |
| **Kira Local** (anteprima) | Sì (strumenti verificati al primo uso) | Solo modelli con proiettore delle immagini | No | Sì | Sì, se il modello lo invia |
| **Codex** | Sì | Sì (fino a 4 PNG) | Sì | Sì | Sì |
| **OpenAI diretto · ChatGPT** | Sì | Sì (fino a 4) | Sì | Sì | Sì |
| **OpenAI API** | Sì, Computer con visione | Fino a 4 con modelli compatibili | Sì | Sì | Se il modello lo fornisce |
| **Google Cloud · Vertex AI** | Sì | Sì (fino a 4) | Sì | Sì | Sì |
| **Kira Cloud** | Sì (screenshot e Computer con modelli che accettano immagini) | Sì, solo modelli che accettano immagini (fino a 4) | Sì | Sì | Sì, con i modelli che espongono il ragionamento |
| **DeepSeek Account** (sperimentale) | Sì | Sì, solo modelli con visione | Sì | Sì | No |
| **DeepSeek Web** (sperimentale) | Browser sì, Computer no | Sì | No | No | Sì, con DeepSeek Reasoner |
| **Claude Code · uso personale** (sperimentale) | Sì | Sì (fino a 4 PNG) | No | Sì | No |
| **OpenRouter con chiave propria** | Sì (screenshot e Computer con modelli che accettano immagini) | Sì, solo modelli con visione (fino a 4) | Sì | Sì | Sì, con i modelli che espongono il ragionamento |

Le proposte di schede per il registro Ricerca sono disponibili con tutti i
provider, con gli strumenti attivi. I dettagli completi sono in
[Provider](PROVIDER.md).

**Ollama.** Serve un server già configurato con un modello installato. Il
valore predefinito è `http://127.0.0.1:11434`, riferito al sistema dove gira
Kira; un endpoint remoto va scelto esplicitamente in **Impostazioni →
Connessioni → Endpoint Ollama** e riceverà il contesto inviato. Kira non scarica
pesi. Gli strumenti vengono verificati al primo uso: i modelli che non li
dichiarano restano disponibili per la sola conversazione. Quando gli strumenti
sono attivi, Ollama riceve file, comandi secondo i permessi, domande,
cronologia, conoscenza, ricerca di progetto, obiettivi, browser e team; Kira lo
istruisce a eseguire il passo successivo con uno strumento invece di
annunciarlo, ma la chiamata resta una decisione del modello.

**Kira Local (anteprima).** Spento di serie: lo accendi in **Impostazioni →
Connessioni → Kira Local (anteprima)**, e solo allora compare nel selettore dei
modelli. Usa i modelli che Ollama ha già scaricato, senza copiarli e anche con
Ollama spento, e li fa girare con llama-server sulla GPU. Al primo messaggio
scarica il motore llama.cpp da GitHub nel profilo di Kira (circa 770 MB con una
GPU NVIDIA, 40 MB con Vulkan, 25 MB senza GPU) e la chat mostra l'avanzamento:
**Ferma** annulla. llama-server si spegne dopo 10 minuti senza richieste (si
cambia nello stesso pannello), con **Spegni ora** e alla chiusura di Kira. Tutto
resta su questo computer; l'unico accesso a internet è lo scaricamento del
motore. I dettagli, compreso lo spazio su disco dei collegamenti ai modelli,
sono in [Provider](PROVIDER.md#kira-local-anteprima).

**Codex.** In **Modelli → Codex → Accedi con Codex** completa il login nel
browser, poi **Aggiorna**. Codex va installato separatamente: il pacchetto non
include il runtime né un account, e Kira non importa i suoi file di
autenticazione. Se il comando non viene trovato, imposta il percorso assoluto in
**Impostazioni → Connessioni → Eseguibile Codex**. Codex usa i propri strumenti
nativi, la propria sandbox e la propria compattazione; le sue politiche limitano
scritture e rete secondo il runtime e non promettono che solo la cartella del
progetto sia leggibile. L'avviso di configurazione della sessione e le altre
conferme di routine del provider non compaiono nella chat; restano tra gli
eventi registrati dell'esecuzione.

**OpenAI API.** Apri **Modelli → OpenAI API → Attiva provider**. Incolla
la chiave del progetto in **Chiave API OpenAI**, scegli **Salva chiave** e
poi **Verifica connessione**. Con **Aggiorna** rileggi il catalogo. Se il
progetto include **GPT-6.3 Astra**, selezionalo con **Usa modello**.
OpenAI fattura separatamente le richieste API. Vedi [OpenAI API](PROVIDER.md#openai-api)
per connetterti con una variabile d'ambiente e controllare i consumi.

Con un modello OpenAI API dedicato alle immagini puoi creare un PNG o
modificare fino a quattro riferimenti. Senza allegati Kira può rimandare
a OpenAI l'ultima immagine generata con quel modello nella chat. Per un
lavoro indipendente usa una chat nuova senza allegati. Con un modello vocale
puoi far leggere fino a 4.096 caratteri e ottenere un WAV con voce generata
con IA. Ogni invio può comportare un costo. Vedi [immagini e voce con OpenAI
API](PROVIDER.md#immagini-e-voce-con-openai-api) per i controlli, il salvataggio
e la disponibilità limitata dei modelli vocali.

**OpenAI diretto · ChatGPT.** In **Modelli → OpenAI · ChatGPT** premi
**Continua con ChatGPT**, autorizza Kira nel browser e
scegli un modello del catalogo del tuo account. Kira comunica direttamente con
OpenAI e gestisce il ciclo degli strumenti, le domande e i Team. L'utilizzo
condivide i limiti del piano ChatGPT e quelli assegnati all'app; Kira non passa
mai a una chiave API a pagamento. Puoi aggiungere, selezionare e disconnettere
più account: ogni chat resta legata all'account scelto per essa. Prima di
cambiare accesso termina il lavoro e svuota la coda; se revochi l'accesso nel
browser, annullalo anche nel pannello account. Puoi sempre disconnettere Kira
dalle impostazioni di ChatGPT.

**Google Cloud · Vertex AI.** In **Modelli → Google Cloud · Vertex AI**
collega un account Google (OAuth con Application
Default Credentials) o una chiave API Google Cloud / Vertex AI, scegli il
progetto Google Cloud, la regione e un modello Gemini o partner del catalogo.
Kira gestisce l'intero ciclo degli strumenti, le immagini allegate, il
ragionamento, il browser, gli obiettivi autonomi e i Team.

**Kira Cloud.** È il modo più semplice per avere i modelli già pronti: in
**Modelli → Kira Cloud** premi **Accedi o registrati nel browser**, conferma
nel browser e scegli un modello. Se il browser non si apre, sotto il pulsante
c'è il link dell'accesso con **Copia link**: incollalo nel browser e Kira
Desktop si collega da solo. Non servono chiavi API; serve un account su
kiradesktop.com con un piano attivo. Il pannello mostra piano, quota del mese
in percentuale, **Kira Eco oggi** (Kira Eco ha un uso libero ogni giorno, fino
a un limite) e limiti; nella scelta del modello i pallini dicono quanto
consuma ciascun modello. I modelli indicati come **Crea e modifica immagini**
generano immagini dalla chat: descrivi l'immagine, oppure allegane una da
modificare; il risultato compare nella risposta e, se il progetto consente la
scrittura, viene salvato in `generated_images/`. **Modifica**, sotto
un'immagine creata o sotto una tua foto (nel campo di testo o in un messaggio
inviato), apre l'editor delle immagini: descrivi la modifica, cambia
lo stile, cambia o cancella una zona colorata con il pennello, allarga il
formato; ogni modifica è un messaggio della chat e diventa una versione nuova.
Se Kira ha ridotto la foto per allegarla, l'editor parte dalla foto ridotta:
le modifiche, la «piena risoluzione» e **Salva una copia…** hanno quella
misura, non quella del file sul computer.
Dettagli in [Provider](PROVIDER.md#kira-cloud) e
[L'editor delle immagini](PROVIDER.md#leditor-delle-immagini).

**OpenRouter con chiave propria.** In **Modelli → OpenRouter con chiave propria**
incolla la tua chiave API OpenRouter (`sk-or-v1-...`, oppure imposta
`OPENROUTER_API_KEY`). Kira la salva privatamente in
`$XDG_CONFIG_HOME/kira/openrouter/account.json` (permessi `0600`), verifica lo
stato e il consumo della chiave tramite `/api/v1/key` e scarica il catalogo
dinamico da `/api/v1/models` (puoi aggiungere anche ID personalizzati o
varianti come `:free`, `:nitro`, `:online`). Per ogni modello Kira adatta
automaticamente finestra di contesto (`context_length`), budget di completamento
(`max_completion_tokens`), chiamata nativa a tutti gli strumenti di Kira,
visione multimodale, ragionamento esteso (`reasoning`) e prompt caching
automatico per i modelli supportati. Con i modelli gratuiti (`:free`) applica un
timeout anti-stallo quando l'upstream invia solo keep-alive senza token e passa
in automatico a `openrouter/free` o a un modello gratuito alternativo per non
lasciare il turno bloccato.

**DeepSeek Account (sperimentale).** In **Modelli → DeepSeek Account** premi
**Accedi con DeepSeek**: Kira apre il browser di sistema e conserva il grant nel
profilo locale. Leggi l'avviso nel pannello: il flusso può creare sulla
piattaforma una chiave gestita che il logout locale potrebbe non revocare.
**Disconnetti da Kira** elimina il grant locale e chiede alla piattaforma di
chiudere la sessione senza attenderne la conferma; non apre il logout del sito,
quindi esci anche dal sito se serve. In alternativa **Usa DeeperSeeker**
collega un'istanza proxy DeeperSeeker (indirizzo HTTPS, oppure HTTP solo su
questo computer, per esempio `http://127.0.0.1:4000`, e chiave API, salvata e
non più mostrata); il proxy deve essere già avviato. Per tornare all'account
togli la spunta da **Usa DeeperSeeker** e premi **Disattiva DeeperSeeker**; la
chiave salvata resta nel profilo. Il provider usa gli strumenti di Kira con le
stesse verifiche di permessi e approvazione.

**DeepSeek Web (sperimentale).** In **Modelli** incolla il `userToken` nel
pannello **DeepSeek Web · accesso diretto**: Kira lo conserva nel profilo
privato e verifica la sessione con `chat.deepseek.com`. Poi scegli **DeepSeek
Web** come provider e uno dei modelli **DeepSeek V4 Flash (web)** o **DeepSeek
Reasoner (web)**. Kira media strumenti testuali per browser e ricerca web,
progetto, file e comandi; ogni chiamata rispetta modalità, permessi e
approvazioni. La stessa sessione remota viene riutilizzata tra i messaggi della
chat; se il servizio si era interrotto durante un turno, alla continuazione
Kira riparte dall'ultimo messaggio confermato e passa al modello un estratto di
richiesta e risultati, senza ripetere gli strumenti. **Rimuovi token web** lo
scollega. Quando DeepSeek non accetta più il token, Kira lo dimentica e mostra
«Token web DeepSeek scaduto: ricollegalo»: incolla un `userToken` nuovo.

**Claude Code · uso personale (sperimentale).** Non è compreso in nessun
pacchetto di Kira: dal sorgente lo attivi con
`uv sync --frozen --extra claude-code` (un `uv sync` senza l'extra lo rimuove),
sull'installazione nativa di Windows con la procedura in
[Provider](PROVIDER.md#claude-code--uso-personale-sperimentale). Kira usa
l'accesso già fatto in Claude Code: non legge né conserva le credenziali e non
ha un proprio pulsante di accesso. Se l'elenco dei modelli segnala che Claude
Code non è collegato, esegui `claude` in un terminale, usa `/login` e poi
**Aggiorna**. Usalo solo per il tuo lavoro. I permessi del
progetto decidono gli strumenti; Kira blocca i percorsi fuori dal progetto
(salvo **Accesso completo**) e mostra le azioni di Claude Code con le stesse
etichette degli altri provider, con il nome nativo nei dati originali. I
comandi in background non sono disponibili: Claude Code si chiude alla fine di
ogni esecuzione, quindi un comando deve finire entro il suo limite di tempo. La
memoria automatica di Claude Code è disattivata: la memoria la gestisce Kira.

### Cambiare provider o modello nella stessa chat

Dal chip del modello puoi cambiare modello e livello di ragionamento senza
creare un'altra chat, quando nel progetto non c'è lavoro in corso: vale dalla
richiesta successiva; cronologia, bozza e riferimento della conversazione del
provider restano (DeepSeek Web apre però una nuova chat remota quando cambia il
modello). Il ragionamento viene conservato se il nuovo modello lo supporta,
altrimenti torna al valore predefinito del provider.

Per cambiare provider, scegli quello nuovo nella stessa finestra: Kira mostra
modello, ragionamento e, per OpenAI diretto, l'account, e chiede **Continua in
questa chat**. Ripropone le ultime scelte salvate per quel provider; la prima
volta devi scegliere un modello e nessun modello viene sostituito se quello
salvato non è disponibile. Il cambio conserva titolo, cronologia, testo e
immagini della bozza e non avvia nulla. Kira prepara per il nuovo provider il
contesto portabile entro limiti dichiarati, senza trasferire lo stato interno
nascosto del modello precedente; tornando a Codex il passaggio viene preparato
di nuovo. Attendi che il lavoro finisca e completa o rimuovi le richieste in
coda prima di cambiare.

### Uso e risorse

Il cerchio del contesto (o **+ → Altro → Uso e costi**) apre **Uso e risorse**: ultima richiesta, totali della
conversazione, capacità del contesto e risorse RAM/GPU osservate. L'uso
mostrato è l'ultimo rapporto del provider, non un totale inventato fra
sessioni; un dato assente resta **Non disponibile** e zero compare solo quando è
riportato. La capacità del contesto non è una misura dei token rimasti e le
risorse del computer non indicano il consumo di un modello remoto. **Dati
originali** mostra il JSON.

**Soglie della chat.** Puoi scegliere una soglia di token e una di costo in USD.
Kira le salva con la chat e le mantiene se cambi provider. I nuovi Team creati
dal modulo di configurazione copiano le soglie della chat al momento dell’avvio.
Ogni Team conta i propri consumi separatamente. Una modifica successiva nella
chat lascia invariati i Team già avviati.

Prima di avviare un’automazione, Kira controlla i consumi registrati della chat.
Quando raggiungi una delle due soglie, l’automazione passa in pausa. Aumenta la
soglia o seleziona **Illimitato**, poi riattiva l’automazione. I Team controllano
il proprio budget tra i cicli. Gli invii manuali restano possibili e il lavoro
in corso può superare la soglia. Il calcolo usa gli importi in USD comunicati
per richiesta oppure stime da listino quando mancano. I consumi assenti dai
resoconti possono rendere il totale incompleto.

Le pianificazioni Cron usano UTC. Un riavvio del servizio nello stesso minuto
mantiene la registrazione di un avvio già effettuato per quella scadenza.

**Utilizzo dell'account** (da **Uso** o **Gestisci utilizzo**) mostra i dati del
provider selezionato; il selettore serve a consultare e non cambia il provider
della chat. Per **Codex**: percentuali residue, periodo, data di ripristino e
crediti, con la data della lettura e **Aggiorna**. Per **OpenAI diretto**:
l'account della chat e i token registrati localmente; il collegamento non
espone quote, quindi **Apri ChatGPT** porta alla pagina del piano e
**Copia collegamento** ne copia l'indirizzo (verifica che il browser sia
collegato allo stesso account). Per **OpenAI API** vedi il consumo locale e, se
disponibile, la stima del costo dei token. Per gli addebiti del progetto scegli
**Consumi OpenAI**. Per **Google Cloud** e **OpenRouter con chiave
propria**: i token
registrati per ingresso, uscita, cache e ragionamento con la stima di costo in
USD (per OpenRouter ricavata anche dalle tariffe dinamiche del modello e dal
riepilogo crediti/consumo restituito da `/api/v1/key` nel pannello di
configurazione). Per **Kira Cloud**: il piano, la **Quota del mese** e **Kira
Eco oggi** in percentuale, con la data di rinnovo, letti dal tuo account Kira
(con un servizio che conta ancora a credito, il credito mensile e i crediti
extra con gli importi residui);
da una chat Kira Cloud il pannello si apre già su questa voce. Per **Claude Code**: la finestra di sessione
(5 ore) e quella settimanale con percentuale disponibile, ora del ripristino e
uso extra, come le comunica Claude Code durante le esecuzioni; senza un turno
recente la misura resta quella dell'ultima esecuzione. Sotto la chat una riga
riassume la quota già usata, **Piano Claude · sessione X% · settimana Y%**, con
**Dettagli**; **Apri claude.ai** porta alla pagina di utilizzo.

## Browser integrato e Computer di Kira

Kira include un browser isolato che il modello può usare per ricerca web,
lettura di pagine e, con **Computer di Kira**, controllo visivo con mouse e
tastiera. Il browser è disponibile con tutti i provider, Codex compreso; con
DeepSeek Web manca solo il Computer. La guida completa, inclusi passkey e WSL,
è in [Browser e Computer](BROWSER_E_COMPUTER.md).

### Preparazione

Esegui una volta, con lo stesso profilo dell'app:

```sh
kira-desktop browser-install
```

(dal sorgente `uv run kira-desktop browser-install`). Kira scarica un motore
Chromium dedicato; dal sorgente servono anche i pacchetti Linux `xvfb` e
`libxtst6`, che i pacchetti nativi dichiarano tra le dipendenze. Sull'installazione
nativa di Windows questo passo non serve: il motore viene scaricato da solo la
prima volta che una chat apre il browser.

### Aprire il browser

Scegli **+ → Browser integrato**: il browser si affianca alla conversazione, con
schede, barra dell'indirizzo, indietro, avanti e ricarica. Scrivi un indirizzo
completo o un dominio come `google.com` e premi Invio (senza protocollo viene
usato HTTPS). Puoi allargare il pannello trascinando il divisore o con **Espandi
browser**; nelle finestre strette alterni browser e chat senza perdere la bozza.
L'icona **⚙** apre le opzioni web della chat. L'agente può aprire il browser da
solo quando serve: basta una richiesta come «leggi questo link». Un divieto di
rete nelle istruzioni del progetto continua a valere.

Con OpenAI diretto e OpenAI API gli strumenti della chat devono essere attivi e nelle opzioni
web scegli la ricerca ospitata da OpenAI tra **Accesso live**, **Contenuti
indicizzati** e **Ricerca disattivata** (dipende dal modello e dall'account; un
rifiuto viene mostrato senza cambiare modello). Con OpenAI API la ricerca ospitata è
disattivata in partenza e può comportare costi aggiuntivi. Con gli altri provider la ricerca
usa `browser.search`, che apre i risultati di Google nel browser isolato di
Kira. Le fonti compaiono come link nelle risposte e le operazioni in
**Attività**; se il provider conferma un'operazione web senza riportarne i
dettagli, Kira li lascia non disponibili. Le fonti non vengono inventate.

### Consenso alle azioni

L'agente può leggere testo e struttura, cercare nella pagina, scorrere e
acquisire un'immagine da solo. Clic e digitazione richiedono **Esegui**, un
progetto con scrittura consentita e il tuo consenso: **Consenti una volta**
autorizza la singola azione, **Consenti sempre in questa chat** tutte quelle
della chat. La stessa scelta è in **⚙ → Consenti sempre le azioni dell'agente in
questa chat**, si salva subito anche durante il lavoro, comprende browser e
Computer di Kira e la barra del browser mostra **azioni consentite**. Il
consenso resta dopo un riavvio e non si estende alle altre chat; se cambi
provider o account o crei una diramazione, Kira torna a chiederlo per ogni
azione. Disattivarlo non annulla azioni già eseguite. Login manuale, passkey e
comandi del progetto mantengono le proprie conferme.

### Prendi il controllo e login manuale

**Prendi il controllo** ti dà mouse e tastiera nella vista **Browser completo**
(che include anche i dialoghi di Chromium); le azioni dell'agente attendono con
**In attesa del browser · controllo tuo**. **Restituisci a Kira** lo fa
proseguire; **Ferma** interrompe la richiesta. Kira non si riprende il browser
né ripete operazioni da sola. Ciò che digiti nel browser non entra nella bozza.

Il profilo predefinito è temporaneo e separato dal tuo browser personale; pagina
e schede restano aperte tra i messaggi della stessa chat. Per accedere a un
sito, chiedi a Kira un **login manuale**: inserisci password e codici
direttamente nel sito dentro il pannello e premi **Ho finito**; **Mantieni il
controllo** lascia il browser a te. Non scrivere credenziali nella chat. Per
conservare l'accesso anche dopo aver chiuso il browser, attiva prima **Conserva
il profilo del browser per questa chat** nelle opzioni web: il profilo è
distinto per chat, account e provider, e la chat lo riusa ogni volta che torna
a quel provider e a quell'account. Disattivare la conservazione non cancella il
profilo già salvato: resta disponibile se la riattivi. I cookie di sola
sessione possono comunque sparire alla chiusura.

### Chiusura e limiti

La fine di un turno lascia il browser aperto. Nascondere il pannello o
minimizzare Kira sospende solo l'aggiornamento della vista; **×** e **Chiudi
browser** terminano davvero la sessione Chromium e invalidano le azioni in
attesa. Puoi anche chiedere a Kira di chiuderlo (`browser.close`, limitato al
browser di questa chat). Quando l'ultima finestra di Kira si scollega, il
servizio chiude i browser inattivi.

Le pagine devono essere raggiungibili via HTTP/HTTPS: indirizzi locali,
caricamento di file e download automatici non sono disponibili. Alcuni siti
richiedono intervento manuale o bloccano l'automazione: Kira non può garantire
che un sito accetti l'automazione e deve indicare l'ostacolo osservato. I campi
dei moduli vengono esclusi dalle letture e mascherati negli screenshot destinati
al modello; gli aggiornamenti continui della vista non vengono inviati al
modello né salvati. Profili con login e screenshot vanno inclusi nel backup dei
dati. Prima di un aggiornamento chiudi il browser.

### Computer di Kira

Con **Computer di Kira** il modello osserva una schermata del browser, decide
dove agire (clic, doppio clic, trascinamento, scorrimento, tastiera) e controlla
il risultato con una nuova schermata. Richiede gli strumenti attivi, il browser
della chat, **Esegui**, scrittura consentita e il consenso sopra descritto. Se la
pagina cambia mentre il modello decide, l'azione sulla vecchia schermata viene
rifiutata e il modello deve osservare di nuovo; le operazioni non confermate non
vengono ripetute. Ogni richiesta dispone di al massimo 32 cicli visuali; le
immagini originali restano negli artefatti privati e il modello mantiene le due
più recenti. Con Kira Cloud, OpenAI API, Ollama e OpenRouter con chiave propria serve un modello che accetti
immagini; con DeepSeek Web il Computer non è disponibile.

## Team di agenti

In **Collaborazioni**, seleziona un agente per filtrare gli incarichi.
Le frecce collegano gli agenti che hanno incarichi dipendenti nello stesso
ciclo. **Tutti gli agenti** rimuove il filtro. **Scrivi a** apre una bozza
indirizzata all’agente e lascia a te la conferma dell’invio.

Un **Team** fa lavorare insieme più agenti su un obiettivo: un coordinatore
assegna incarichi, i membri li eseguono e si scrivono tramite una casella di
messaggi gestita da Kira. Le analisi indipendenti procedono in parallelo; le
modifiche ai file le fa un membro alla volta. I ruoli indicano responsabilità,
ma i permessi effettivi restano quelli del progetto e un lettore usa sempre la
sola lettura. Funziona con Codex, OpenAI diretto, OpenAI API, Google Cloud, Kira Cloud,
Ollama, DeepSeek Account e OpenRouter con chiave propria; i dettagli sono in [Team](TEAM.md).

### Dalla vista Team

Apri un progetto e passa a **Team** nella barra laterale. Scrivi l'obiettivo e
scegli: **Configuro io** (numero totale, con nome, specializzazione, istruzioni e
accesso di ogni membro; il coordinatore è incluso) oppure **Kira organizza**
(numero massimo; il coordinatore esamina il progetto, propone gli incarichi e
avvia il team). Tutti i membri usano modello e ragionamento scelti per il team.
Il totale va da 1 a 12 membri con al massimo 8 incarichi contemporanei; il
limite di coordinamento predefinito è 3 cicli (0 = nessun limite) e
raggiungerlo mette il team in pausa conservando gli esiti. **Avvia team** fa
partire il team: una configurazione non avviata non viene salvata.

Il coordinatore deve assegnare incarichi concreti prima che i membri partano; un
messaggio nella casella da solo non avvia lavoro. Kira non conclude un Team di
più membri senza esiti registrati dei collaboratori: se il coordinatore chiude
troppo presto, Kira chiede una correzione del piano entro il limite di cicli e,
se non basta, mette il Team in pausa con una motivazione. Un Team concluso
senza esiti registrati dei membri è segnato **Conclusione da verificare**.

### Dalla chat

Con Codex, OpenAI diretto, OpenAI API, Google Cloud, Kira Cloud, Ollama, DeepSeek Account
o OpenRouter con chiave propria e gli strumenti attivi puoi chiedere un Team direttamente
nella chat (con Kira Cloud, OpenAI API, Ollama e OpenRouter con chiave propria il modello deve supportare gli
strumenti), per esempio:
«Organizza un team di tre membri: un coordinatore, un analista dei test e un
revisore indipendente, in sola lettura». Claude Code e DeepSeek Web non eseguono
Team, quindi le loro chat non possono richiederne uno. Il team eredita modello,
ragionamento e permessi della chat e riceve obiettivo, consegna, decisioni e
riferimenti alle prove, non l'intera cronologia. L'assistente registra la
delega, il turno termina, il team parte e la chat mostra l'avanzamento con una
scheda **TEAM**. Al termine, per i Team avviati o ripresi dalla chat, Kira
risponde da sola nella conversazione distinguendo gli incarichi completati dalla
verifica dell'obiettivo; non avvia altri Team e le richieste in coda hanno
precedenza. **Pianifica**, **Revisione** e **Riepiloga** non avviano deleghe.

### Conversare durante il Team

Mentre il Team lavora puoi parlare con Kira nella chat: compare **Conversazione
in sola lettura**. Le modifiche ai file restano al Team e le azioni del browser
sono sospese; usa **Accoda** per un nuovo compito che richiede modifiche. Puoi
inviare indicazioni al coordinatore dalla vista Team. Un messaggio registrato
non prova che un agente lo abbia letto. In **Team → Dettagli esecuzione** leggi
gli eventi in ordine con **Vista leggibile** e **JSON originale**, **Copia
JSON**, **A− / A+** per il testo e **− / +** per espandere un evento.

### Fermare, riprendere e limite di cicli

**Ferma team** chiede l'arresto di tutti gli incarichi: attendi la conferma.
Chiudere la finestra lascia lavorare il servizio; arrestare WSL o il sistema può
interromperlo. Dopo un'interruzione Kira mostra lo stato conservato e chiede una
continuazione esplicita: **Riprendi** nella vista Team, **Riprendi team** o
**Continua team** nel pannello **Team** della chat, oppure la frase «Riprendi il
Team usando i risultati precedenti». La ripresa mantiene modello, ragionamento,
account, vincoli e risultati e non ripete operazioni dall'esito incerto; le
richieste duplicate non creano copie. Cambio di modello, account, permessi o
chat archiviata impediscono una ripresa automatica. Il campo **Round alla
ripresa · 0 = illimitati** permette di cambiare il limite di cicli per la
continuazione (anche con «Riprendi questo Team con limite di cicli 0»); con zero
restano attive le protezioni contro mancanza di avanzamento ed esiti incerti.

## Ricerca del progetto

**Ricerca** nella barra in alto apre un registro per obiettivi, ipotesi,
esperimenti, osservazioni, decisioni e questioni aperte del progetto. Non esegue
esperimenti: aiuta a conservare e valutare ciò che sai. Le viste **Cosa
sappiamo**, **Prove e tentativi** e **Prossimo passo** organizzano le schede;
**Proposte** raccoglie quelle suggerite dall'assistente (**Accetta** le
accetta così come sono, **Apri scheda** le apre per modificarle). Puoi cercare
una parola nel registro senza avviare un modello.

Con **Nuova scheda di ricerca** scegli tipo, titolo e contenuto; **Collega una
fonte** aggancia un'esecuzione, un evento, un risultato o un artefatto
registrato (**Leggi originale** mostra il contenuto letterale); in **Ambito,
criteri e dipendenze** indichi condizioni e criterio di valutazione;
**Supportato dalle fonti** e **Contraddetto dalle fonti** sono valutazioni umane
che richiedono ambito, criterio e almeno una fonte. **Salva scheda** crea una
revisione; le precedenti restano consultabili. Le dipendenze dai file si
registrano con **Registra le impronte dei file** e si controllano con
**Ricontrolla i file registrati**.

La condivisione con le chat è disattivata all'inizio: **Condividi il registro
con le chat del progetto** autorizza l'assistente a consultare con i suoi
strumenti le schede accettate e le fonti collegate, e **Leggi il contesto
condiviso** ne mostra un riepilogo; le schede non vengono aggiunte a ogni
richiesta. Con gli strumenti attivi l'assistente può consultare il registro e
proporre schede, ma non accettare le proprie proposte. Le bozze del registro
sono separate dalla bozza della chat e sopravvivono al riavvio. Tutto il resto è
in [Ricerca](RICERCA.md).

## Anima di Kira e Conoscenza e strumenti

### Anima di Kira

Scegli **+ → Altro → Anima** o apri **Impostazioni → Lavoro → Le mie Kira**.
Descrivi un'identità con nome, filosofia e modo di collaborare, premi **Crea
identità** (poi **Salva identità** per le modifiche) e **Usa in questa chat**.
Puoi avere più Kira, per esempio una per lo studio e una per la progettazione;
in una chat nuova scegli l'identità con **Usa nella nuova chat** prima del primo
messaggio, e la scelta resta anche se chiudi e riapri la finestra. Il nucleo
breve (fino a 1.200 byte UTF-8) viene dato al modello a ogni turno, anche dopo
la compattazione; i ricordi più estesi vengono cercati quando servono. Una
richiesta specifica prevale sempre sulle preferenze generali.

Scegli come deve evolvere: **Manuale** (modifichi tu identità e preferenze),
**Suggerimenti** (Kira propone lezioni che leggi in **Cosa ha imparato** e
decidi con **Conserva**, **Conserva in tutti i progetti** o **Scarta**) o
**Adattiva** (applica da sola le preferenze esplicite). In modalità Adattiva un
messaggio composto solo da

```text
/anima preferenza tono=naturale e diretto dettaglio=sintetico
```

aggiorna una o più preferenze contemporaneamente (e associa automaticamente
l'Anima attiva se la chat non ne ha ancora una); le chiavi sono `tono`,
`dettaglio`, `collaborazione` e `lingua` (valgono anche i nomi inglesi `tone`,
`detail`, `collaboration` e `language`). Puoi anche creare e associare subito una
nuova identità dalla chat con `/anima crea nome=... nucleo=... modalita=adattiva
tono=...` oppure chiedendo al modello di crearla per te. In Suggerimenti
`/anima preferenza` produce una proposta; in Manuale non fa nulla. Il testo
libero non diventa mai una regola da solo. **Utile / Non utile**
influenza l'ordine dei ricordi; **Dimentica** esclude una lezione; **Evoluzione**
mostra le revisioni e permette di ripristinarne una. **Copia profilo**,
**Importa profilo** e **Duplica** trasferiscono nucleo e preferenze senza
ricordi; **Archivia** disattiva una Kira conservandone i dati. Per cambiare
identità in una chat esistente, termina il lavoro e metti in pausa l'eventuale
obiettivo; il cambio chiude anche il browser della chat, mantenendo un profilo
conservato. Dettagli in [Anima e Conoscenza](ANIMA_E_CONOSCENZA.md).

### Conoscenza e strumenti

**Conoscenza e strumenti** nella barra laterale (o **+ → Conoscenza e strumenti**)
mostra ciò che Kira sa del proprio ambiente: progetto e chat selezionati,
modello, ragionamento, modalità, permessi effettivi, lavori attivi, strumenti
disponibili, obiettivo salvato e richiesta attuale. La ricerca trova guide,
fonti originali della chat, memoria del progetto e strumenti registrati;
consultarli non avvia il modello. Le istruzioni del progetto e le note
importanti restano nel contesto iniziale; guide, memoria di riferimento e
cataloghi si leggono a richiesta, a pagine limitate.

Nella scheda **Strumenti** vedi gli strumenti del progetto con revisioni,
contratti e prove registrate. Puoi disattivarne uno o aggiungere alla bozza una
richiesta per usarlo o provarlo (il pulsante non invia). Quando manca una
capacità, puoi chiedere a Kira di preparare uno strumento riutilizzabile: uno
script Python che riceve e restituisce JSON. La registrazione conserva una copia
esatta del codice; modifiche successive richiedono una nuova revisione e nuove
prove. Creare e registrare richiede **Esegui** e scrittura nel progetto; provare
ed eseguire richiede **Esegui** e **Host fidato** o **Accesso completo**, perché
il codice agisce come il tuo utente. Le prove verificano i casi dichiarati, non
ogni effetto esterno. Non vengono installate dipendenze né importate
credenziali.

## Spazio di lavoro e azioni native

### Riprendi lavoro

**Riprendi** nella barra in alto (**Ctrl+Shift+R**) apre **Riprendi lavoro**:
l'ultimo esito registrato, le attività interrotte e una nota **Prossimo passo**
modificabile. Scegli **Cartella**, **Terminale** ed **Editor**, premi **Salva
modifiche** e poi **Apri strumenti salvati**: Dolphin apre la cartella del
progetto, Konsole parte in quella cartella e Kate apre una sessione nuova con la
stessa cartella di lavoro. Questa azione apre applicazioni senza ripetere i
comandi delle vecchie esecuzioni. Le operazioni interrotte non vengono mai
ripetute automaticamente.

### Ctrl+K (Omnibox universale)

**Ctrl+K** apre l'Omnibox universale con filtri rapidi per categoria (**Tutto**,
**Chat**, **Anime**, **Conoscenza**, **Azioni**): cerca istantaneamente tra tutti
i progetti, le chat e i messaggi salvati, le identità e le lezioni accettate
dell'Anima, le schede del Registro di Ricerca, gli artefatti del Canvas e le
azioni native del desktop, permettendoti di saltare direttamente a una chat, a
un'Anima o a un artefatto anche di un altro progetto senza alcun consumo di
token.

Le azioni disponibili dipendono dal sistema e dalle applicazioni installate.

- **Windows** apre la cartella in Esplora file, il terminale del progetto in
  Windows Terminal o PowerShell e l’editor in Visual Studio Code o Blocco
  note. Per il web usa il browser predefinito. Puoi anche aprire Gestione
  attività, Impostazioni, Windows Update e le impostazioni di backup, oppure
  acquisire lo schermo principale e associare la schermata al progetto.
- **Linux** usa Dolphin, Konsole e Kate per il progetto, Firefox per il web,
  Spectacle per le schermate, le impostazioni di KDE Plasma, Monitor di
  sistema, Discover e Déjà Dup.
- **macOS** offre Finder e Terminale per il progetto, il browser predefinito,
  Impostazioni di Sistema e Monitoraggio Attività.

La ricerca sul web apre Google nel browser indicato. Kira segnala se manca
un’applicazione o una sessione grafica. «Apertura richiesta» indica che Kira
ha trasmesso la richiesta all’applicazione. Per i limiti delle azioni native
vedi [Permessi e sicurezza](PERMESSI_E_SICUREZZA.md).

### File di riferimento e Schermate

In **File di riferimento** colleghi un percorso relativo al progetto a una
conclusione e premi **Ricontrolla**: Kira dice se il file è invariato,
modificato, mancante o non leggibile. **Aggiorna riferimento** accetta la nuova
versione; **Scollega** rimuove il riferimento senza toccare il file. Il
confronto segnala quando rivedere una conclusione, non certifica che sia
corretta.

**Schermate** acquisisce esplicitamente lo schermo completo e conserva il file
tra le prove del progetto (nella cartella `captures/` dei dati); l'elenco mostra
le 100 schermate più recenti e puoi aprirle per controllarle.

### Aprire file

I link ai file del progetto e gli artefatti si aprono con l'applicazione
predefinita del sistema oppure con **Visual Studio Code**, secondo
**Impostazioni → Lavoro → Apri i file con**. Per VS Code deve essere disponibile
il comando `code`; se manca, Kira lo segnala invece di tentare alternative.

## Impostazioni

Con un account collegato, la barra laterale estesa in modalità comoda mostra
i consumi mensili e giornalieri Eco oppure i crediti residui, secondo il piano.
Seleziona la scheda Kira Cloud per aprire i dettagli dell’account. Nelle finestre
basse e nella modalità compatta usa il pulsante dell’account.

Le **Impostazioni** sono divise in quattro sezioni; passando da una all'altra i
campi non salvati restano presenti.

![La pagina Impostazioni](../images/settings.png)

### Aspetto

Modalità **Chiara**, **Scura** o **Segui il sistema**; tema Aurora, Kira, Neutro o
Caldo; colori personalizzati di accento, sfondo e testo (codice esadecimale,
**Auto** ripristina il colore del tema); carattere e stile tra quelli installati
con dimensioni separate per interfaccia (12–18 px), conversazione (12–20 px) e
codice (10–20 px); **Personalizza chiaro e scuro separatamente**; animazioni
(**Segui il sistema**, **Sempre**, **Mai**), traslucenza della barra laterale,
contrasto, larghezza della conversazione, cursore a mano, **Punteggiatura
tipografica**; **Copia tema**, **Esporta tema**, **Importa tema** e **Ripristina
aspetto**; **Lingua dell'interfaccia**. Le modifiche si applicano subito, anche
durante il lavoro. Dettagli in [Aspetto e lingua](ASPETTO_E_LINGUA.md).

### Lavoro

- **Le mie Kira**: le identità dell'Anima.
- **Conversazione**: densità **Comoda** o **Compatta**; **Barra laterale**
  (**Intera**, **Solo icone**, **Nascosta**); **Etichette accanto alle icone
  degli strumenti**; **Apri le opzioni del modello con la chat**; **Mostra
  riepiloghi del ragionamento**; **Mostra il pannello di lavoro**; **Mostra il
  suggerimento «Il prossimo passo»**.
- **Finestra e file**: **Quando chiudi la finestra** (**Kira resta vicino
  all'orologio** o **Kira si chiude del tutto**); **Avvisami a finestra chiusa**; **Avvia
  Kira all'accensione, vicino all'orologio** (spenta di serie); **Apri i file
  con** (applicazione di sistema, Visual Studio Code o editor integrato). Le
  prime tre righe ci sono solo dove c'è l'area di notifica: vedi
  [Kira vicino all'orologio](#kira-vicino-allorologio).
- **Permessi dei nuovi progetti**: la preselezione per i progetti futuri.

### Connessioni

**Endpoint Ollama**, **Eseguibile Codex**, **Timeout strumenti
(secondi)**, **Limite turni strumenti (0 = illimitati)**, **Output massimo per
esecuzione (byte, fino a 16 MiB)**, **Modello Ollama in memoria dopo l'uso
(minuti, 0 = impostazione di Ollama)**, **Compatta le chat Ollama prima di
riempire il contesto** (attivo di serie) e **Soglia di compattazione Ollama (%
della finestra di contesto)** (75 di serie, da 50 a 95; vedi
[Provider → Ollama](PROVIDER.md#contesto-finestra-e-ragionamento-interno)),
**Attesa massima senza dati da un modello locale (minuti, 0 = nessun limite)**
(30 di serie) e **Lunghezza massima di una risposta di un modello locale
(token, ragionamento compreso)** (32.768 di serie; vedi
[Provider → Risposte lunghe](PROVIDER.md#risposte-lunghe-attesa-avanzamento-e-tetto)).
Queste impostazioni si applicano solo con
**Salva impostazioni** e, mentre c'è lavoro in corso, restano in sola lettura
fino al termine. Le troncature dell'output vengono segnalate nelle ricevute. Gli
account e le chiavi dei provider cloud si configurano nella pagina **Modelli**.

Sotto le impostazioni dei provider trovi **Server MCP esterni**, dove puoi
aggiungere server Model Context Protocol tramite **`stdio`** o **`HTTP / SSE`**,
importare direttamente un JSON `mcpServers` (compatibile con Claude Desktop o
Cursor), verificare la connessione con rilevamento degli strumenti e attivare o
disattivare ciascun server per tutte le chat (`kira.mcp_tools`; vedi [Anima e
conoscenza](ANIMA_E_CONOSCENZA.md#server-mcp-esterni)).


### Dati locali

**Backup del database**, **Aggiorna risorse** (rilegge RAM/GPU osservate),
**Aggiornamenti** (l'interruttore **Cerca aggiornamenti all'avvio e ogni
giorno**, attivo in partenza, il pulsante **Cerca aggiornamenti** e l'esito
dell'ultimo controllo), l'elenco delle **Scorciatoie** e la versione installata. Il pulsante
**Diagnostica locale**, in cima alla pagina delle Impostazioni, mostra il
rapporto diagnostico filtrato e permette di esportarlo dopo averlo letto. Per
mandarci un'idea o un problema usa **Aiuto → Invia feedback…** (vedi [Inviare
un feedback](#inviare-un-feedback)).

### Lingua dell'interfaccia

In **Impostazioni → Aspetto → Lingua dell'interfaccia** scegli **Italiano** o
**English**: il cambio è immediato e viene ricordato. Si traducono comandi,
finestre, stati e messaggi dell'app; nomi di progetti e chat, bozze, istruzioni,
codice, percorsi e risposte dei modelli restano originali, e la scelta non cambia
la lingua delle risposte del modello. I nuovi team ricevono nomi e ruoli
iniziali nella lingua scelta; quelli esistenti conservano il proprio testo.

## Chiusura, riavvio, dati e backup

### Kira vicino all'orologio

Quando chiudi la finestra con la X, Kira resta accesa con la sua icona
nell'area di notifica, vicino all'orologio: finisce le risposte, porta avanti
la coda, i Team e gli obiettivi. Su Windows, se l'icona non si vede, è nella
freccia **^** accanto all'orologio: puoi trascinarla sulla barra.

- **La prima volta** che chiudi la finestra, Kira te lo chiede dentro la
  finestra: **Resta vicino all'orologio** o **Esci da Kira**. La domanda compare
  una volta sola; poi la scelta si cambia in **Impostazioni → Finestra e file →
  Quando chiudi la finestra**.
- **Un clic sull'icona** riapre la finestra. Riaprire Kira dal menu Start, dal
  collegamento o con `kira-desktop` mostra la stessa finestra: per ogni profilo
  c'è una sola Kira aperta.
- **Il menu dell'icona** (clic destro) dice in una riga grigia cosa sta facendo
  Kira: **Pronta**, oppure per esempio **Al lavoro in 2 chat · 3 in coda** o
  **Aspetta te in 1 chat**. Seguono **Apri Kira**, **Spegni Kira Local (anteprima)** (solo
  mentre Kira Local, in anteprima, è acceso: libera la scheda video) ed **Esci
  da Kira**. Il testo sopra l'icona dice lo stesso.
- **Il pallino arancione** sull'icona vuol dire che Kira sta lavorando: una
  risposta, una richiesta in coda, un Team o un obiettivo.
- **Gli avvisi.** A finestra chiusa Kira ti avvisa quando una risposta è pronta
  (**Risposta pronta**) e quando aspetta una tua approvazione o una tua
  risposta (**Kira aspetta te**). L'avviso dice il nome della chat, mai il testo
  della risposta; un clic apre Kira su quella chat. Si spengono con **Avvisami a
  finestra chiusa**. Su Windows non compaiono se è attivo **Non disturbare**.
- **Senza area di notifica** (alcune scrivanie Linux, compreso WSLg) la X chiude
  Kira del tutto, come **Esci da Kira**, con la stessa conferma se sta
  lavorando. In **Impostazioni** la riga **Quando chiudi la finestra** lo
  spiega.

### Uscire da Kira

**Esci da Kira** è nel menu dell'icona e nel menu **File** (**Ctrl+Q**);
**Chiudi finestra** (**Ctrl+W**) fa come la X. Esci da Kira chiude tutto: la
finestra, il servizio, Kira Local (anteprima), il browser di Kira e gli
strumenti collegati.

Se Kira sta lavorando, prima te lo chiede:

- **Esci quando ha finito** mette in pausa la coda e gli obiettivi, non
  accetta lavoro nuovo, aspetta la fine della risposta e poi chiude tutto.
  Intanto Kira resta vicino all'orologio e il menu dell'icona dice **Si chiude
  appena finisce**, con **Annulla** per ripensarci.
- **Ferma ed esci** interrompe subito: la risposta si ferma a metà. Le
  richieste in coda restano salvate e alla prossima apertura le ritrovi in
  pausa.
- **Annulla** lascia tutto com'è.

L'uscita non resta mai appesa: se il servizio non si chiude da solo entro
pochi secondi, Kira lo chiude comunque.

Arrestare WSL, spegnere il computer o un crash del servizio sono eventi
diversi: alla riapertura le attività senza esito certo diventano
**interrotte** e non vengono ripetute; la coda si mette in pausa e un obiettivo
salvato non riparte da solo. Controlla file e risultati prima di continuare.

### Avviare Kira con il computer

**Impostazioni → Finestra e file → Avvia Kira all'accensione, vicino
all'orologio** (spenta di serie) fa partire Kira quando entri nel computer, con
la finestra chiusa: vedi solo l'icona. Su Windows Kira scrive la voce **Kira
Desktop** nell'avvio automatico del tuo utente, senza permessi di
amministratore, e la disinstallazione la toglie; su Linux scrive
`~/.config/autostart/kira-desktop.desktop`. Puoi spegnerla anche dalle
impostazioni di sistema (su Windows **Impostazioni → App → Avvio**). La riga
c'è solo dove c'è l'area di notifica e si attiva con Kira installata dal
programma di installazione o dal pacchetto `.deb`, non avviata dal sorgente o
con un profilo `KIRA_HOME`.

### Dove stanno i dati

I file dei progetti restano nelle cartelle che hai scelto. Tutto il resto vive
nei percorsi del tuo utente, separato dai sorgenti dell'app. Senza `KIRA_HOME`
Kira usa le variabili XDG del tuo ambiente e, se mancano o sono vuote, questi
percorsi:

| Contenuto | Percorso predefinito |
| --- | --- |
| Database `kira.sqlite3`, `artifacts/`, `attachments/`, `image-attachments/`, `captures/`, `diagnostics/`, `exports/`, `updates/`, `browser-engine/`, `browser-profiles/`, `browser-temporary/` | `$HOME/.local/share/kira/` |
| Preferenze dell'interfaccia | `$HOME/.config/kira/ui.json` |
| Bozze della chat e cronologia riutilizzabile | `$HOME/.config/kira/composer.json` |
| Bozze e identità in sospeso di Anima, Ricerca e strumenti del progetto | `composer.json` in `$HOME/.local/state/kira/souls-ui/`, `research-ui/` e `knowledge-ui/` |
| Stato e log del servizio | `$HOME/.local/state/kira/` |
| Comunicazione privata con il servizio | `$XDG_RUNTIME_DIR/kira/service.sock` (senza `XDG_RUNTIME_DIR`: `$HOME/.local/state/kira/runtime/service.sock`) |

Impostando `KIRA_HOME` a un percorso assoluto fuori dai sorgenti, Kira raggruppa
tutto in `config/`, `data/`, `state/` e `runtime/` dentro quella cartella; il
valore deve essere lo stesso per interfaccia, servizio e comandi. Disinstallare
il pacchetto non elimina questi dati né le cartelle dei progetti. I riferimenti
a file salvati possono contenere percorsi assoluti: se sposti cartelle o cambi
computer, verifica che restino accessibili. Profili e percorsi sono in
[Installazione](INSTALLAZIONE.md).

### Backup del database

**Impostazioni → Dati locali → Backup del database** (o `kira-desktop rpc
database.backup`) crea una copia coerente del database SQLite. Non include
allegati, artefatti, preferenze, bozze, profili del browser né le cartelle dei
progetti: per conservare tutto serve anche una copia delle cartelle di dati,
configurazione e stato del profilo, a servizio fermo. Non copiare il solo file
SQLite mentre il servizio è attivo: dati confermati possono trovarsi ancora nel
WAL. Prova il ripristino su una copia separata prima di sostituire i dati
correnti.

### Aggiornamenti in breve

In **Impostazioni → Dati locali → Aggiornamenti** puoi scegliere se controllare
le novità all'avvio e ogni giorno. I controlli sono attivi in partenza. Con il
pacchetto Windows o Ubuntu puoi anche attivare **Scarica gli aggiornamenti in
background**. Questa seconda opzione è disattivata
in partenza e richiede i controlli automatici. Kira prepara direttamente
l'ultima versione stabile della tua edizione mentre lavori.

**Includi le versioni beta** è disattivato in partenza. Il canale stabile
propone solo nuove versioni stabili. Il canale beta include anche le versioni
di prova compatibili e usa lo stesso controllo della firma. Una beta può avere
errori. Per installarla scegli **Installa beta**. Anche se hai attivato il
download in background e l’installazione all’uscita, le beta richiedono
conferma. Tornando al canale stabile mantieni la versione installata finché
non esce una stabile più recente. Il cambio di canale non installa nulla.

In Terminal usa `/aggiorna canale` per vedere la scelta, `/aggiorna canale beta`
per includere le versioni di prova e `/aggiorna canale stabile` per escluderle.
Il canale è condiviso con Desktop nello stesso profilo.

**Conserva la cronologia degli aggiornamenti su questo computer** è
disattivato in partenza. Attivalo per registrare le ultime 20 installazioni
avviate da Kira in questo profilo. Apri **Cronologia aggiornamenti** per
vedere le versioni, la data, il tipo di pacchetto e la sua dimensione. La
differenza rispetto al pacchetto completo confronta i file pubblicati.
Il traffico effettivo dipende anche dalla cache e dai tentativi ripetuti.
L’avvio è confermato solo quando parte il servizio della versione attesa.
Disattivare la cronologia interrompe la registrazione di nuove installazioni
e conserva quelle precedenti. In Terminal usa `/aggiorna cronologia on`,
`/aggiorna cronologia off` e `/aggiorna cronologia` per consultarla.

**Usa aggiornamenti differenziali per ridurre il download** è facoltativo e
disattivato in partenza sui pacchetti Windows. In Kira Terminal usa
`/aggiorna delta on` o `/aggiorna delta off`. La scelta vale per lo stesso
profilo e non attiva né il download automatico né l’installazione all’uscita.

Quando la release offre un file `.kdelta` compatibile e più piccolo, Kira
riutilizza parti dell’installazione locale per ricostruire un installer
temporaneo. Puoi saltare le versioni intermedie. Risparmi traffico, ma la
preparazione può richiedere più tempo e spazio su disco. Per l’aggiornamento
manuale dal sito scarica sempre il normale file `.exe`.

Su Windows puoi anche attivare **Installa all’uscita se Kira non sta lavorando,
senza riaprirla**. È una scelta separata, disattivata in partenza. Richiede
i controlli automatici e il download in background. Disattivare una delle
due opzioni disattiva anche l’installazione all’uscita.

Quando esci da Kira Desktop, Kira considera solo un pacchetto già scaricato
e verificato. Nascondere la finestra accanto all’orologio lascia Kira aperta.
**Più tardi** rimanda l’installazione di quella versione al prossimo avvio.

**Aggiorna a <versione>** mostra le novità. **Più tardi** rimanda la decisione.
**Salta questa versione** esclude solo quella versione dai controlli automatici.
Puoi ritrovarla tramite **Aiuto → Controlla aggiornamenti**.

Quando scegli **Aggiorna ora**, Kira ricontrolla online la firma delle impronte
e verifica il pacchetto, anche se già scaricato. Salva le bozze, crea un backup
del database e chiede al servizio di fermarsi quando è inattivo. Su Ubuntu può
servire la password di amministratore. Su Windows il programma di installazione
mostra l'avanzamento e riapre Kira. Per i sorgenti e le altre modalità vedi
[Installazione → Aggiornare da Kira](INSTALLAZIONE.md#aggiornare-da-kira).

Per aggiornare a mano: finisci il lavoro, metti in pausa la coda, chiudi il
browser, fai il backup, chiudi la finestra ed esegui `kira-desktop stop-service`
(dal sorgente `uv run kira-desktop stop-service`), che rifiuta l'arresto finché
c'è lavoro in corso o un browser sotto il tuo controllo e ne indica il motivo.
Dopo l'aggiornamento Kira aggiorna da sola il database dopo un backup coerente;
una versione più vecchia non apre un database più nuovo, quindi per tornare
indietro serve il backup fatto prima. La procedura completa è in
[Installazione](INSTALLAZIONE.md).

## Scorciatoie da tastiera

| Scorciatoia | Azione |
| --- | --- |
| **Ctrl+Invio** | Invia il messaggio, oppure invia indicazioni al turno attivo |
| **Ctrl+B** | Cambia lo stato della barra laterale (Intera, Solo icone, Nascosta) |
| **Ctrl+K** | Omnibox universale: cerca progetti, chat, messaggi, Anime, Ricerca, Canvas e azioni native |
| **Ctrl+N** | Nuovo progetto |
| **Ctrl+L** | Porta il cursore nel campo di scrittura |
| **Ctrl+Shift+N** | Nuova chat nel progetto |
| **Ctrl+Shift+P** | Azioni rapide (anche `/` all'inizio del messaggio o dopo uno spazio) |
| **Ctrl+Shift+R** | Riprendi lavoro |
| **Ctrl+Shift+Q** | Apri le domande in attesa |
| **Ctrl+Shift+C** | Copia la conversazione |
| **Ctrl+Shift+D** | Apre o chiude il pannello di lavoro |
| **Ctrl+W** | Chiude la finestra (Kira resta vicino all'orologio, se c'è l'area di notifica) |
| **Ctrl+Q** | Esci da Kira |
| **Ctrl+C** | Copia il testo selezionato (nei blocchi di codice senza i delimitatori) |
| **Ctrl+V** / **Shift+Ins** | Incolla testo, percorsi o immagini dagli appunti |
| **Esc** | Chiude la finestra del modello, il pannello a destra o un riquadro |
| `@` | Cerca un file del progetto da inserire nel messaggio |

Le scorciatoie del selettore di cartelle e file sono descritte in
[Il selettore di cartelle e file](#il-selettore-di-cartelle-e-file).

## Domande frequenti e problemi comuni

**Ho chiuso la finestra: il lavoro continua?**
Sì. Il servizio locale continua finché la tua sessione utente resta attiva; la
finestra è solo la vista. Per interrompere un turno serve **Ferma**. Arrestare
WSL o spegnere il computer invece ferma anche il servizio.

**Perché «Completato» non significa che il risultato è giusto?**
«Completato» conferma che il provider ha chiuso il turno. Per sapere che cosa è
stato fatto leggi le ricevute degli strumenti, gli artefatti e i file; se uno
strumento ha fallito, la riga di attività lo dice (**Richiesta terminata** con il
numero di operazioni non riuscite).

**Il modello dice di aver eseguito un comando ma non vedo la ricevuta.** Le
ricevute di un turno stanno nel suo riquadro, sopra la risposta: aprilo con un
clic. Se lì non c'è, non l'ha eseguito tramite Kira: il testo è una narrazione.
Controlla **Attività** e le righe degli strumenti; se mancano, chiedi
esplicitamente di eseguire l'operazione o verifica tu stesso.

**La richiesta è fallita con HTTP 503 (o un altro errore). Devo rimandarla?**
Il riquadro di errore mostra ciò che il provider ha riportato; Kira non reinvia
nulla da sola. Prima di riprovare, controlla in **Attività** e nelle ricevute
quali azioni erano già state eseguite, per non duplicarle.

**La bozza non si salva.**
L'avviso **Bozza non salvata** indica che il file delle bozze ha raggiunto un
limite (2 MiB complessivi, 100 bozze, 262.144 byte per testo) o non è
scrivibile. Copia il testo fuori da Kira prima di chiudere, poi accorcia o
elimina le altre bozze e rimuovi le immagini che non servono; cancellare la
cronologia dei messaggi inviati non aiuta, perché Kira la scarta già da sola per
fare spazio.

**Il browser chiede un consenso a ogni clic.**
È il comportamento predefinito. Apri **⚙** nel browser e attiva **Consenti sempre
le azioni dell'agente in questa chat**, oppure scegli **Consenti sempre in questa
chat** nel popup. Vale solo per quella chat; se cambi provider o account o crei
una diramazione, Kira torna a chiederlo per ogni azione.

**Il trascinamento da Windows non funziona.**
Dipende da WSLg. Copia i file in Esplora file con Ctrl+C e incollali in Kira con
Ctrl+V, oppure usa **Allega** (il disco C: è `/mnt/c`). Aspetta l'anteprima
prima di inviare.

**Ho allegato un'immagine ma il modello non la vede.**
Con Ollama le immagini arrivano come percorso testuale. Le immagini come
contenuto visivo richiedono Codex, OpenAI diretto, OpenAI API, Google Cloud · Vertex AI,
Kira Cloud (modelli che accettano immagini), DeepSeek Account (modelli con
visione), DeepSeek Web, Claude Code o OpenRouter con chiave propria (modelli che accettano immagini), e un modello che le
supporti: Kira avvisa se il modello selezionato non supporta immagini.

**Il pulsante Invia è diventato «Invia indicazioni».**
Nella chat c'è un turno attivo: il testo si aggiunge al lavoro in corso. Per
una richiesta separata usa **Accoda**; per fermare il turno usa **Ferma**.

**La coda non riparte.**
Dopo un errore, una cancellazione o un riavvio del servizio la coda resta in
pausa di proposito. Controlla l'esito dell'ultima richiesta e premi **Riprendi
coda**.

**Non trovo più l'inizio della conversazione.**
La vista mostra le ultime 60 esecuzioni e 600 righe. Nulla è stato cancellato:
**Esporta chat in Markdown** salva l'intera conversazione, e il modello può
rileggere i passaggi precedenti tramite **Leggi fonte** e la ricerca nella
cronologia della chat.

**Il modello non è nell'elenco, o c'è ma la richiesta fallisce.**
Premi **Aggiorna** in **Modelli** e controlla lo stato del provider (punto ambra
o rosso). Un modello nel catalogo non prova che il tuo account possa usarlo: lo
conferma solo una risposta riuscita. Per Codex verifica anche **Eseguibile
Codex** in **Impostazioni → Connessioni**.

**Ollama è lentissimo o non risponde.**
Con il ragionamento interno attivo e una cronologia lunga può impiegare minuti
prima di inviare dati; Kira attende fino a dieci minuti tra un aggiornamento e
l'altro. Riduci **Contesto richiesto** nel pannello di lavoro (scheda
**Sessione**) o disattiva il
ragionamento interno; verifica in Ollama che il modello e il contesto scelti
entrino in memoria.

**Voglio cambiare permessi al progetto ma il campo è bloccato.**
I permessi si modificano in **Azioni → Permessi del progetto** solo quando nel
progetto non c'è lavoro attivo: attendi la fine del turno o usa **Ferma**, poi
**Salva**.

**Dove finiscono gli screenshot e gli allegati? Il backup li include?**
In `$HOME/.local/share/kira/` (`captures/`, `attachments/`,
`image-attachments/`, `artifacts/`). **Backup del database** copia solo il
database: per un backup completo copia anche quella cartella e le cartelle di
configurazione e stato, a servizio fermo.

**Kira si è riavviata e un Team o un obiettivo sono fermi.**
È voluto: dopo un'interruzione Kira non ripete operazioni dall'esito incerto.
Controlla lo stato conservato e riprendi esplicitamente con **Riprendi team**,
**Continua team** o `/obiettivo riprendi`.

**Posso usare Kira in inglese?**
Sì: **Impostazioni → Aspetto → Lingua dell'interfaccia → English**. Cambia solo
l'interfaccia, non la lingua con cui il modello risponde.
