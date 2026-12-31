# Installazione, dati, backup e aggiornamento

Questa guida spiega come installare Kira Desktop su Ubuntu e su Windows 10/11,
da pacchetto o dal sorgente, dove finiscono i tuoi dati, come farne un backup
completo e come aggiornare o tornare a una versione precedente senza perdere
nulla. È pensata per chi usa Kira e per chi amministra l'installazione; l'uso
quotidiano dell'app è descritto nella [Guida utente](GUIDA_UTENTE.md).

## Installazione con un comando

Il modo più rapido. Su **Ubuntu 24.04 e 26.04** (anche in WSL2), in un terminale:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh
```

Senza `curl` va bene anche `wget -qO- https://kiradesktop.com/install.sh | sh`.

Su **Windows 10 e 11** (64 bit), in PowerShell:

```powershell
irm https://kiradesktop.com/install.ps1 | iex
```

Se su un Windows 10 non aggiornato il comando dà un errore di connessione,
PowerShell non sta offrendo TLS 1.2: questa riga lo accende per la finestra di
PowerShell aperta, e solo per lei, prima del comando:

```powershell
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'; irm https://kiradesktop.com/install.ps1 | iex
```

Se c'è un terminale e Kira non è installata, il comando chiede quale edizione
installare: **Kira Terminal** (solo il terminale, la scelta di serie) o **Kira
Desktop** (la finestra e il terminale). Poi scarica il pacchetto della release,
lo verifica e lo installa; alla fine un riquadro ricorda `kira`, `kira update` e
`kira --help` (con Kira Desktop anche `kira-desktop`).

Le opzioni evitano la domanda:

| Ubuntu | Windows | Cosa fa |
| --- | --- | --- |
| `--terminal` | `-Terminal` | Installa Kira Terminal |
| `--desktop` | `-Desktop` | Installa Kira Desktop |
| `--yes` | `-Yes` | Risponde sì alle domande (per esempio se sostituire Kira Desktop con Kira Terminal); non salta mai la verifica |
| `--help` | `-Help` | Mostra l'aiuto |

Su Ubuntu le opzioni vanno dopo `sh -s --`; su Windows si passano così:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh -s -- --desktop
```

```powershell
& ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) -Desktop
```

Cosa fa, in breve:

- **Controlla prima di scaricare**: il sistema (Ubuntu 24.04 o 26.04 su x86_64,
  Windows 10 o 11 a 64 bit), e su Ubuntu `openssl` (serve alla verifica: se manca
  il comando si ferma e dice come installarlo) e `sudo` (da root si usa `apt`
  direttamente).
- **Scarica dalla release su GitHub** i file della sua versione:
  `kiradesktop.com/install.sh` e `install.ps1` portano agli script dell'ultima
  release, e ogni script scarica i pacchetti della release a cui appartiene.
- **Verifica**: su Ubuntu la firma Ed25519 di `SHA256SUMS` con la chiave di Kira
  scritta nello script e l'impronta SHA-256 del pacchetto; su Windows l'impronta
  SHA-256 dell'installatore, scritta nello script al momento della release. Se
  qualcosa non torna non installa nulla e cancella i file scaricati.
- **Installazione.** Su Ubuntu l'installatore copia il pacchetto in una cartella
  privata dell'amministratore, verifica lì l'impronta firmata e passa quella
  copia ad APT. Durante un normale aggiornamento APT conserva i pacchetti
  installati. Su Windows usa l'installatore per il tuo utente, senza finestre (`/S`) e senza permessi di
  amministratore, in `$env:LOCALAPPDATA\Programs\Kira Terminal` o `…\Kira Desktop`.
  Un Ctrl+C mentre `apt` lavora non lo ferma a metà: il comando aspetta che `apt`
  finisca e poi dice com'è andata.
- **Con Kira già installata** tiene la tua edizione: se è aggiornata lo dice e non
  cambia nulla, altrimenti la aggiorna. In un terminale, e senza `--yes`/`-Yes`,
  può passare a `kira update` quando la versione installata supporta le stesse
  verifiche. Ti viene chiesta conferma. Senza terminale (per esempio
  `ssh server 'curl … | sh'`), con `--yes`/`-Yes` o con una
  versione più vecchia la aggiorna il comando stesso, con le stesse verifiche e
  solo con Kira chiusa. Lo stesso da root (anche con `curl … | sudo sh`): allora
  ferma il servizio di Kira di chi ha lanciato `sudo` come lo fermerebbe quella
  persona, e si ferma se Kira è accesa per un altro utente. Cambia edizione solo
  con `--terminal`/`--desktop`, e chiede prima di togliere Kira Desktop.
  Su Ubuntu, se manca il comando dell’edizione installata e il suo servizio
  è ancora attivo, lo script si ferma prima di APT. Attendi che il lavoro
  finisca, esci da Kira e riprova.
- **Non invia dati**: scarica da GitHub e basta. Kira Desktop, una volta
  installata, quando cerca gli aggiornamenti (all'avvio e ogni giorno) invia
  statistiche anonime di versione, come quando la installi a mano; le spegni in
  **Impostazioni → Dati locali → Aggiornamenti → Statistiche anonime di versione**.
- Scrive in italiano se la lingua del sistema è l'italiano, altrimenti in inglese;
  con `NO_COLOR` non usa colori.

**Leggere lo script prima.** Gli script sono file della release, elencati in
`SHA256SUMS` e quindi firmati come i pacchetti. Puoi scaricarli e leggerli prima
di eseguirli:
[`install.sh`](https://github.com/antosec00/kira-desktop/releases/latest/download/install.sh) e
[`install.ps1`](https://github.com/antosec00/kira-desktop/releases/latest/download/install.ps1).
Su Ubuntu, in una cartella vuota:

```sh
cd "$(mktemp -d)"
curl -fsSLO https://github.com/antosec00/kira-desktop/releases/latest/download/install.sh
less install.sh
sh install.sh
```

Per controllare anche la firma, prima di `sh install.sh` scarica nella stessa
cartella `SHA256SUMS`, la sua firma e la chiave pubblica di Kira, e verifica:

```sh
curl -fsSL --remote-name-all https://github.com/antosec00/kira-desktop/releases/latest/download/{SHA256SUMS,SHA256SUMS.sig} https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
```

`openssl` deve rispondere `Signature Verified Successfully` e `sha256sum`
`install.sh: OK`; altrimenti non eseguirlo.

Su Windows, in PowerShell: scarica lo script e `SHA256SUMS`, leggi lo script,
controllane l'impronta (deve essere uguale a quella della riga di `install.ps1`
in `SHA256SUMS`, che `Select-String` mostra) ed eseguilo come file. La politica
di esecuzione di serie di Windows non lascia partire uno script scaricato:
`-ExecutionPolicy Bypass` vale solo per quel comando.

```powershell
cd $env:TEMP
irm https://github.com/antosec00/kira-desktop/releases/latest/download/install.ps1 -OutFile install.ps1
irm https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS -OutFile SHA256SUMS
notepad install.ps1
(Get-FileHash install.ps1).Hash.ToLower()
Select-String -Path SHA256SUMS -Pattern ' install.ps1$'
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Le opzioni vanno dopo il nome del file (`.\install.ps1 -Desktop`). Lanciato come
file, lo script mette `kira` nelle finestre di PowerShell nuove, non in quella
in cui l'hai lanciato: alla fine apri una nuova finestra di PowerShell. Dopo
averlo letto puoi usare anche il comando di sempre, `irm … | iex`, che scarica
lo stesso file e lascia `kira` anche nella finestra aperta.

Se preferisci fare tutto a mano, i passi sono nelle sezioni che seguono.

## Requisiti e piattaforme supportate

Kira Desktop è un'applicazione desktop a 64 bit (amd64 / x64) disponibile
nativamente sia per **Ubuntu Linux** (pacchetti `.deb`) sia per **Windows 10 e
11** (programma di installazione `.exe`):

| Sistema | Python | File nella pagina Releases | Costruito dal checkout |
| --- | --- | --- | --- |
| Ubuntu 24.04 LTS (noble) | 3.12 (di sistema) | `kira-desktop_ubuntu24.04_amd64.deb` | `dist/kira-desktop_<versione>_amd64.deb` |
| Ubuntu 26.04 LTS (resolute) | 3.14 (di sistema) | `kira-desktop_ubuntu26.04_amd64.deb` | `dist/resolute/kira-desktop_<versione>_amd64.deb` |
| Windows 10 / 11 (64 bit, nativo) | 3.12 (privato, incluso nel programma di installazione) | `kira-desktop_windows_amd64_setup.exe` | `dist/kira-desktop_<versione>_windows_amd64_setup.exe` |

I due pacchetti `.deb` contengono lo stesso codice dell'applicazione e le stesse
librerie Qt/PySide6 6.11.2, ma ognuno è legato all'interprete Python del proprio
sistema: **non sono intercambiabili**. Il pacchetto per Ubuntu 26.04 richiede
Python 3.14 e non si installa su Ubuntu 24.04; quello per Ubuntu 24.04 richiede
Python 3.12. Su Windows 10 e 11 il programma di installazione `.exe` porta con sé
un Python 3.12 privato con tutte le librerie e lo installa sotto
`%LOCALAPPDATA%\Programs\Kira Desktop`, senza richiedere WSL, senza scaricare
nulla e senza toccare eventuali installazioni Python già presenti nel sistema.

Su Windows puoi scegliere tra l'[installazione nativa](#installazione-nativa-su-windows-10-e-11)
e l'esecuzione della versione Linux dentro [WSL2 con WSLg](#su-windows-con-wsl).
Su Linux il desktop di riferimento è KDE Plasma su Wayland; altri ambienti
desktop funzionano, ma è su Plasma/Wayland che l'interfaccia viene controllata
con più attenzione.

I provider di intelligenza artificiale si configurano dopo l'installazione,
dentro l'app, come descritto in [Provider](PROVIDER.md).

## Installazione da pacchetto

I pacchetti pronti sono allegati a ogni versione nella pagina
[Releases](https://github.com/antosec00/kira-desktop/releases) del repository, insieme al file
`SHA256SUMS` con le loro impronte. Scarica il pacchetto del tuo sistema in una
cartella vuota, controllane l'impronta e installalo con `apt`, che risolve da solo
le librerie di sistema necessarie. Per Ubuntu 24.04:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_ubuntu24.04_amd64.deb \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install --no-remove ./kira-desktop_ubuntu24.04_amd64.deb
```

Per Ubuntu 26.04 sostituisci `ubuntu24.04` con `ubuntu26.04` nelle righe `wget`
e `apt`. I collegamenti `latest/download` puntano sempre all'ultima versione
pubblicata; le versioni precedenti restano nella pagina Releases. `sha256sum`
deve rispondere `OK`: se segnala un errore, non installare il file e scaricalo di
nuovo.

Ogni versione ha anche `SHA256SUMS.sig`, la firma Ed25519 di `SHA256SUMS` fatta
con la chiave di pubblicazione di Kira. Per controllare che le impronte siano
proprio quelle pubblicate, scarica nella stessa cartella la firma e la chiave
pubblica `packaging/release-signing-key.pub.pem` del repository e verifica la
firma prima di `sha256sum`:

```sh
wget https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS.sig \
     https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
```

`openssl` deve rispondere `Signature Verified Successfully`; altrimenti non
installare nulla. L'[aggiornamento da Kira](#aggiornare-da-kira) fa la stessa
verifica con la chiave integrata nell'app.

Il prefisso `./` è necessario perché `apt` riconosca un file locale; con
`--no-remove`, `apt` si ferma invece di rimuovere altri pacchetti. Se `apt`
avvisa che il download avviene «unsandboxed as root» perché l'utente `_apt` non
può leggere il file, l'avviso è innocuo: dipende solo dai permessi della cartella
in cui hai scaricato il pacchetto (quella creata da `mktemp -d` è leggibile solo
da te). Se Kira è già installata, segui invece la
[procedura di aggiornamento](#aggiornamento).

Se hai costruito tu il pacchetto (vedi
[Costruire i pacchetti](#costruire-i-pacchetti)), installa il file prodotto nel
checkout:

```sh
sudo apt install --no-remove ./dist/kira-desktop_<versione>_amd64.deb            # Ubuntu 24.04
sudo apt install --no-remove ./dist/resolute/kira-desktop_<versione>_amd64.deb   # Ubuntu 26.04
```

Dopo l'installazione avvia Kira dal menu delle applicazioni oppure con
`kira-desktop`; `kira` apre invece Kira Terminal, Kira nel terminale.

Il pacchetto installa il comando `/usr/bin/kira-desktop` (la finestra) e
`/usr/bin/kira` (Kira Terminal), il codice dell'applicazione con tutte le dipendenze Python (Qt
compreso) in `/opt/kira-desktop/`, le voci **Kira Desktop** (la finestra) e
**Kira Terminal** (apre `kira` in un terminale) del menu delle
applicazioni con la loro icona (nel tema `hicolor`, da 16 a 512 pixel), il
servizio utente systemd
`/usr/lib/systemd/user/kira-desktop.service` e, in
`/usr/share/doc/kira-desktop/`, la documentazione con la stessa struttura del
repository (`README.md`, `docs/it/`, `docs/en/`, `docs/images/`), le licenze e
l'elenco delle dipendenze.

Il pacchetto è volutamente conservativo. Non esegue `pip` come root e non tocca il
Python di sistema: tutte le librerie sono dentro `/opt/kira-desktop/lib`. Non
scarica modelli né motori del browser, non attiva il `linger` di systemd per il tuo
utente e non modifica la configurazione o le credenziali di Codex, che restano di
proprietà del provider. I suoi script di installazione e rimozione tolgono solo
il bytecode Python che il pacchetto non ha installato (per esempio quello scritto
da una Kira 0.46 o precedente avviata come root) e le cartelle rimaste vuote in
`/opt`: installare, aggiornare o rimuovere il pacchetto non ferma né riavvia il
servizio e non cancella i tuoi dati (vedi
[Cosa resta dopo la disinstallazione](#cosa-resta-dopo-la-disinstallazione)).
Proprio per questo, se Kira è già installata, aggiorna o rimuovi il pacchetto
solo dopo aver fermato il servizio come nella
[procedura di aggiornamento](#aggiornamento): un servizio lasciato in esecuzione
resta sul codice precedente e la nuova interfaccia lo segnala come versione
diversa.

## Installazione nativa su Windows 10 e 11

Su Windows 10 e Windows 11 a 64 bit puoi installare ed eseguire Kira Desktop
direttamente sul sistema, senza bisogno di WSL:

1. Scarica `kira-desktop_windows_amd64_setup.exe` e `SHA256SUMS` dalla pagina
   [Releases](https://github.com/antosec00/kira-desktop/releases) e verifica
   l'impronta SHA-256 in PowerShell:

   ```powershell
   (Get-FileHash .\kira-desktop_windows_amd64_setup.exe -Algorithm SHA256).Hash.ToLower()
   Get-Content .\SHA256SUMS
   ```

2. Avvia `kira-desktop_windows_amd64_setup.exe`. La procedura guidata, in
   italiano o in inglese secondo la lingua di Windows, ha queste pagine:
   - **Benvenuto**, con la versione che stai installando; se Kira è già
     installata, la pagina dice da quale versione la aggiorna;
   - **Licenza**: la licenza MIT di Kira e dove trovare le licenze dei
     componenti di terze parti;
   - **Privacy**: che cosa resta sul computer e la casella **Invia il conteggio
     delle installazioni**. La casella parte dall'impostazione attuale di
     Kira (attiva in una nuova installazione) e la tua scelta diventa
     l'impostazione **Statistiche anonime di versione** in
     **Impostazioni → Dati locali → Aggiornamenti**;
   - **Cartella di installazione**: `%LOCALAPPDATA%\Programs\Kira Desktop` se
     non ne scegli un'altra; l'installazione vale solo per il tuo utente e non
     chiede diritti di amministratore. Il percorso della cartella non può
     superare circa 110 caratteri, perché i file di Kira restino entro il limite
     di Windows. In un aggiornamento la pagina non compare e resta la cartella di
     prima;
   - **Collegamenti**: sul Desktop e nel menu Start, ciascuno a scelta;
   - **Installazione**, con la barra di avanzamento;
   - **Fine**, con la casella **Avvia Kira Desktop**.

   Tutto ciò che serve è dentro il programma di installazione, che non scarica
   nulla: Kira, il suo Python 3.12 (CPython di python-build-standalone in una
   versione fissata) e le librerie elencate con le loro impronte in
   `requirements.lock.txt`. La build accetta Python e librerie solo se
   corrispondono alle impronte SHA-256 fissate nel repository. Il programma di
   installazione pesa circa 110 MB e l'installazione occupa circa 470 MB.
3. Avvia **Kira Desktop** dal menu Start o dal Desktop. Nel menu Start c'è
   anche **Kira Terminal**, che apre Kira nel terminale: in Windows Terminal, se
   è installato, altrimenti in una console. In un terminale aperto dopo
   l'installazione funzionano anche i comandi `kira` (Kira Terminal) e
   `kira-desktop` (la finestra).

Nella cartella di installazione trovi:

| Percorso | Contenuto |
| --- | --- |
| `runtime\` | Il Python privato di Kira con le sue librerie, organizzato come un ambiente virtuale. In `runtime\Scripts\`, `KiraDesktop.exe` è il programma della finestra di Kira (`pythonw.exe` con il nome e l'icona di Kira). |
| `app\` | Il codice di Kira. |
| `launch_kira.pyw`, `kira.cmd`, `kira-desktop.cmd`, `Kira Desktop (Console).cmd` | L'avvio dell'interfaccia, i comandi da terminale (`kira.cmd` apre Kira Terminal, `kira-desktop.cmd` la finestra) e l'avvio con una console per la diagnostica. |
| `bin\` | Solo `kira.cmd` e `kira-desktop.cmd`: è la cartella che l'installazione aggiunge al tuo `PATH`. |
| `tools\uv.exe` | `uv` in una versione fissata: lo usa solo la procedura facoltativa per Claude Code descritta in [Provider](PROVIDER.md#claude-code--uso-personale-sperimentale). |
| `licenses\`, `requirements.lock.txt` | Le licenze dei componenti di terze parti e l'elenco delle librerie con le impronte. |
| `Uninstall Kira Desktop.exe` | La disinstallazione. |

Il Python di Kira è privato: non vede i pacchetti installati per il tuo utente
(`pip install --user`) né altri ambienti Python del sistema, e non li modifica.

**Installazione senza finestre.** Per gli script il programma di installazione
accetta `/S` (silenziosa: cartella predefinita, collegamento nel menu Start),
`/D=<cartella>` (come ultimo argomento, senza virgolette) per un'altra cartella e
`/TELEMETRY=off` oppure `/TELEMETRY=on` per la scelta della pagina **Privacy**;
senza quest'ultima opzione l'impostazione di Kira resta com'è. Sono accettati
anche `/VERYSILENT` e `/DIR=<cartella>`. Il codice di uscita è 0 se
l'installazione è riuscita, 1 se è stata annullata, 2 se non è riuscita (per
esempio perché Kira è ancora in esecuzione): in quel caso la versione installata
resta com'era. Per esempio, da PowerShell:

```powershell
Start-Process .\kira-desktop_windows_amd64_setup.exe -ArgumentList '/S','/TELEMETRY=off' -Wait
```

Rispetto a Ubuntu, sull'installazione nativa di Windows cambia questo:

- **Comandi da terminale.** L'installazione aggiunge la cartella `bin\` al
  `PATH` del tuo utente (solo quella voce, mai al `PATH` di sistema) e la
  disinstallazione la toglie. In un Prompt dei comandi, in PowerShell o in
  Windows Terminal aperti **dopo** l'installazione o l'aggiornamento, `kira`
  apre Kira Terminal nella cartella corrente e `kira-desktop` apre la finestra,
  come su Ubuntu; tutti e due accettano gli stessi argomenti descritti in questa
  guida, per esempio `kira doctor`. Un terminale già aperto prima non li trova
  finché non lo riapri: se `kira` non si trova, apri un terminale nuovo o
  controlla che nel `PATH` del tuo utente ci sia la cartella `bin\` di Kira.
  Gli stessi comandi sono anche nella cartella di
  installazione: `& "$env:LOCALAPPDATA\Programs\Kira Desktop\kira.cmd" doctor`
  da PowerShell funziona sempre.
- **Servizio.** Non c'è systemd: l'interfaccia avvia il servizio come processo
  in background senza finestra, che continua a lavorare dopo la chiusura della
  finestra. Il suo log è `%LOCALAPPDATA%\Kira\state\service.log` e si ferma
  con `kira stop-service`.
- **Dati.** Il profilo sta in `%LOCALAPPDATA%\Kira` (vedi
  [Dove stanno i dati](#dove-stanno-i-dati)); `KIRA_HOME` vale anche su
  Windows.
- **Browser isolato.** Il motore Chromium non è nel programma di installazione:
  Kira lo scarica la prima volta che una chat apre il browser e lo tiene solo se
  la sua impronta SHA-256 corrisponde a quella fissata nel codice. Gira senza
  finestra: non serve `browser-install` e non esiste lo schermo virtuale usato
  su Linux (vedi [Browser isolato](#browser-isolato)).
- **Comandi dell'agente.** Con **Host fidato** i comandi non hanno alcun blocco
  delle scritture, che esiste solo su Linux: vedi
  [Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#che-cosa-limita-davvero-host-fidato).
- **Claude Code.** L'installazione non comprende la libreria richiesta dal
  provider **Claude Code · uso personale**, che resta quindi non disponibile.
  Per il tuo solo uso puoi aggiungerla tu con la procedura per Windows in
  [Provider](PROVIDER.md#claude-code--uso-personale-sperimentale). Ogni
  aggiornamento di Kira installa di nuovo il suo Python con le sole librerie
  dell'elenco: dopo un aggiornamento la procedura va ripetuta.
- **Aggiornamento e rimozione.** Vedi [Aggiornare da Kira](#aggiornare-da-kira)
  e [Cosa resta dopo la disinstallazione](#cosa-resta-dopo-la-disinstallazione).
  Kira compare in **Impostazioni → App → App installate** di Windows, con la sua
  icona, la versione e l'editore «Kira Desktop».

Se lavori dal sorgente (su Windows oppure da WSL2 su Windows), puoi anche
costruire o aggiornare direttamente l'installazione locale di Windows con:

```sh
python3 scripts/build_windows.py
```

Su Windows nativo il servizio in background e tutti i sottoprocessi (controlli
di stato, Git, ripgrep, Codex e Claude Code) girano senza aprire finestre di
terminale (`CREATE_NO_WINDOW`).

## Kira Terminal da sola

Kira Terminal è la stessa Kira nel terminale, con il comando `kira`. Kira Desktop
la comprende già. Se ti basta il terminale, per esempio su un server, via SSH, in
WSL o in un container, puoi installare **Kira Terminal da sola**: un pacchetto
più piccolo, senza la finestra e senza librerie grafiche. Usa lo stesso profilo
di Kira Desktop (vedi [Dove stanno i dati](#dove-stanno-i-dati)).

Le due edizioni non stanno insieme: installarne una toglie l'altra, e progetti,
chat, impostazioni e accessi restano dove sono. **Prima di cambiare edizione
chiudi Kira, la finestra e i terminali.**

### Su Ubuntu

I pacchetti sono `kira-terminal_ubuntu24.04_amd64.deb` e
`kira-terminal_ubuntu26.04_amd64.deb`, nella stessa pagina
[Releases](https://github.com/antosec00/kira-desktop/releases) e nelle stesse
`SHA256SUMS` firmate di Kira Desktop. Per Ubuntu 24.04, con la verifica della
firma e dell'impronta:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-terminal_ubuntu24.04_amd64.deb \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS.sig \
     https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./kira-terminal_ubuntu24.04_amd64.deb
kira
```

`openssl` deve rispondere `Signature Verified Successfully` e `sha256sum` `OK`;
altrimenti non installare nulla. Per Ubuntu 26.04 sostituisci `ubuntu24.04` con
`ubuntu26.04`.

Il pacchetto `kira-terminal` installa:

| Percorso | Contenuto |
| --- | --- |
| `/usr/bin/kira` | Il comando di Kira Terminal (non c'è `kira-desktop`). |
| `/opt/kira-terminal/` | Il codice di Kira con le sue librerie Python, senza PySide6, shiboken6 e playwright, e il file `edition` con la parola `terminal`. |
| `/usr/share/applications/kira-terminal.desktop` | La voce **Kira Terminal** del menu delle applicazioni, se il sistema ne ha uno: apre `kira` in un terminale. |
| `/usr/lib/systemd/user/kira-desktop.service` | Il servizio utente, con lo stesso nome nelle due edizioni: cambiando edizione resta un servizio solo. |
| `/usr/share/doc/kira-terminal/` | La documentazione, le licenze dei componenti che contiene e l'elenco delle dipendenze. |

Dipende solo da Python 3, dalle librerie di base del sistema (`libc6`,
`libgcc-s1`, `libstdc++6`, `zlib1g`) e da `ca-certificates`. Consiglia
`bubblewrap`, che chiude i comandi dell'agente dove Landlock non c'è, e suggerisce
`git`. Non porta niente di grafico.

**Passare all'edizione completa.** Scarica Kira Desktop, verificane firma e
impronta e installala senza `--no-remove`, che fermerebbe la sostituzione: `apt`
chiede prima di togliere Kira Terminal da sola.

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

**Tornare alla sola Kira Terminal.** Installa `kira-terminal` allo stesso modo,
poi togli le librerie grafiche che non servono più con `sudo apt autoremove`:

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

**Togliere Kira Terminal.** `sudo apt remove kira-terminal` toglie il programma
e la cartella `/opt/kira-terminal`; il tuo profilo resta, come per Kira Desktop
(vedi [Cosa resta dopo la disinstallazione](#cosa-resta-dopo-la-disinstallazione)).

### Su Windows 10 e 11

1. Scarica `kira-terminal_windows_amd64_setup.exe` e `SHA256SUMS` dalla pagina
   [Releases](https://github.com/antosec00/kira-desktop/releases) e controlla
   l'impronta in PowerShell:

   ```powershell
   (Get-FileHash .\kira-terminal_windows_amd64_setup.exe -Algorithm SHA256).Hash.ToLower()
   Get-Content .\SHA256SUMS
   ```

   Le due impronte devono coincidere. Per controllare anche la firma di
   `SHA256SUMS` usa i comandi `openssl` della sezione su Ubuntu, per esempio in
   WSL.
2. Avvia `kira-terminal_windows_amd64_setup.exe`. Le pagine sono quelle di Kira
   Desktop, senza il collegamento sul Desktop: Kira Terminal ha solo la voce del
   menu Start.

L'installazione va in `%LOCALAPPDATA%\Programs\Kira Terminal`, solo per il tuo
utente e senza diritti di amministratore. Nella cartella c'è il file `edition`
con la parola `terminal`, la cartella `bin\` con il solo `kira.cmd` (è l'unica
voce che si aggiunge al `PATH` del tuo utente) e il disinstallatore
`Uninstall Kira Terminal.exe`. Nel menu Start c'è **Kira Terminal**, che apre
Kira in Windows Terminal, se è installato, altrimenti in una console. Il Python
di Kira non contiene PySide6, shiboken6 e playwright.

Se Kira Desktop è già installata, l'installer di Kira Terminal dice che Kira
Desktop la comprende già e chiede se sostituirla con la sola Kira Terminal: la
risposta predefinita è **No**, che non cambia nulla. In modalità silenziosa
(`/S`) si ferma con il codice di uscita 3; con `/S /REPLACEDESKTOP` sostituisce
Kira Desktop. L'installer di Kira Desktop, invece, toglie Kira Terminal da sola
senza chiedere: è il passaggio all'edizione completa. In tutti e due i casi
l'altra edizione si toglie con il suo disinstallatore, conservando i tuoi dati.

Kira Terminal si toglie da **Impostazioni → App → App installate → Kira
Terminal → Disinstalla**, oppure con `Uninstall Kira Terminal.exe`: valgono le
stesse scelte sui dati di Kira Desktop (`/S` conserva i dati, `/S /PURGE` li
elimina).

## Su Windows con WSL

In alternativa all'installazione nativa, su Windows puoi usare la versione
Linux di Kira dentro WSL2, in una distribuzione Ubuntu, che mostra le sue
finestre con WSLg. In questo caso valgono le istruzioni per Ubuntu, compreso il
blocco delle scritture dei comandi con **Host fidato** quando il kernel di WSL
offre Landlock. WSLg è incluso in Windows 11 e, su Windows 10 (build 19044 o
successiva), nella versione di WSL distribuita dal Microsoft Store.

1. Apri PowerShell come amministratore. Se WSL era già installato, esegui prima
   `wsl --update`, che lo porta all'ultima versione. Poi installa Ubuntu 24.04
   (serve una volta sola; Windows può chiedere un riavvio):

   ```powershell
   wsl --install -d Ubuntu-24.04
   ```

   Al primo avvio Ubuntu ti chiede di creare un utente Linux. Controlla con
   `wsl --list --verbose` che la distribuzione usi la versione 2 di WSL: WSLg
   non funziona con la versione 1, e `wsl --set-version Ubuntu-24.04 2` la
   converte.
2. Apri il terminale di Ubuntu 24.04 dal menu Start e installa il pacchetto per
   Ubuntu 24.04 come descritto in
   [Installazione da pacchetto](#installazione-da-pacchetto).
3. Avvia Kira con `kira-desktop` dal terminale di Ubuntu. Con WSLg la voce
   **Kira Desktop** compare anche nel menu Start di Windows, da cui puoi aprirla
   come le altre applicazioni.

Se `wsl --list --online` elenca anche Ubuntu 26.04, puoi usare quella
distribuzione con il pacchetto per Ubuntu 26.04. Gli avvisi e i limiti tipici di
WSLg sono descritti in [Risoluzione dei problemi](#risoluzione-dei-problemi).

## Avvio dal sorgente con `uv`

Se vuoi usare l'ultima versione del codice o contribuire allo sviluppo, puoi
avviare Kira direttamente dal checkout. Serve [`uv`](https://docs.astral.sh/uv/),
che scarica da solo l'interprete Python adatto e crea un ambiente virtuale
isolato nella cartella del progetto.

```sh
git clone https://github.com/antosec00/kira-desktop.git
cd kira-desktop
uv sync --frozen
uv run kira-desktop
```

`uv sync --frozen` installa esattamente le versioni registrate in `uv.lock`, le
stesse dei pacchetti. Il provider **Claude Code · uso personale** (sperimentale)
richiede una dipendenza aggiuntiva che non è inclusa nei pacchetti `.deb` né
nel programma di installazione per Windows; dal sorgente la attivi con l'extra
`claude-code`:

```sh
uv sync --frozen --extra claude-code
```

`uv` gestisce solo le librerie Python. Le librerie di sistema che il pacchetto
`.deb` dichiara come dipendenze vanno installate a parte: quelle di Qt per la
finestra, quelle di Chromium e quelle dello schermo virtuale del browser isolato
(`xvfb`, `libxtst6`, `libxdamage1`). Su un Ubuntu desktop molte sono già presenti;
in WSL o su un'installazione minima installale tutte:

```sh
sudo apt install libglib2.0-0t64 libegl1 libgl1 libopengl0 libfontconfig1 \
  libdbus-1-3 libgssapi-krb5-2 libharfbuzz0b libxkbcommon0 libxkbcommon-x11-0 \
  libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 \
  libxcb-xinerama0 libxcb-xkb1 libxcb-shape0 libxcb-randr0 libxcb-sync1 \
  libxcb-render0 libxcb-shm0 libx11-xcb1 libxcb1 libx11-6 libxext6 \
  libwayland-client0 libwayland-cursor0 libwayland-egl1 xdg-utils libnss3 \
  libnspr4 libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64 libcups2t64 \
  libdrm2 libgbm1 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
  libasound2t64 libcairo2 libpango-1.0-0 xvfb libxtst6
```

Il pacchetto `.deb` le installa da solo tramite `apt`; dal sorgente devi pensarci
tu, altrimenti l'interfaccia o il browser isolato non si aprono.

Tutti i comandi di questa guida valgono anche dal sorgente: sostituisci
`kira-desktop` con `uv run kira-desktop` (oppure `uv run kira`), eseguito dalla
radice del checkout. Un checkout dei sorgenti non usa mai l'unità systemd del
pacchetto: quando serve, avvia un proprio servizio in background. Senza
`KIRA_HOME`, però, checkout e pacchetto usano lo stesso profilo e quindi un solo
servizio: se è già in esecuzione quello del pacchetto, il checkout si collega a
quello oppure segnala una versione diversa. Per provare il codice del checkout
accanto a un'installazione in uso, usa un profilo separato con `KIRA_HOME`.

Ricorda che dal sorgente l'interfaccia e il servizio caricano il codice del
checkout: non modificare i file mentre Kira è in uso, prepara le modifiche a parte
e attivale con la [procedura di aggiornamento](#aggiornamento).

## Primo avvio e comandi utili

Avvia Kira dal menu delle applicazioni o con `kira-desktop`; su Windows nativo dal collegamento **Kira
Desktop**. L'interfaccia cerca il servizio di Kira (il processo che possiede il
database e dialoga con i provider): se non è in esecuzione lo avvia, tramite
systemd nell'installazione da pacchetto oppure come processo in background dal
sorgente, su Windows nativo o quando usi un profilo separato con `KIRA_HOME`. Il servizio continua a lavorare anche quando chiudi la finestra,
finché la tua sessione utente resta aperta: Kira resta con la sua icona vicino
all'orologio e si chiude del tutto con **Esci da Kira** (vedi la [Guida
utente](GUIDA_UTENTE.md#kira-vicino-allorologio)). Per ogni profilo c'è una sola
finestra: un secondo avvio mostra quella già aperta. `kira-desktop
--background` avvia Kira con la finestra nascosta, come fa l'avvio
all'accensione.

In un profilo nuovo tutti i provider sono spenti: al primo avvio Kira apre
**Benvenuto in Kira** per sceglierli (vedi la [Guida
utente](GUIDA_UTENTE.md#scegliere-i-provider-al-primo-avvio)). Un profilo è
nuovo solo se non contiene niente di una Kira precedente: né preferenze scelte,
né database, chat, impostazioni o chiavi. L'installatore di Windows scrive solo
la scelta della pagina sulla privacy, che non conta. Ogni altro file, o un file
illeggibile, fa trattare il profilo come aggiornato: i provider restano come
erano e la finestra non compare. La decisione si prende una volta sola e resta
scritta nelle impostazioni del servizio (`provider_setup`). Vale anche per un
profilo separato con `KIRA_HOME`.

La cartella da cui lanci `kira-desktop` non ha alcun effetto sulla finestra: non
seleziona né crea un progetto. Scegli progetto e chat dall'interfaccia. `kira`
invece apre Kira Terminal sul progetto della cartella in cui ti trovi. Dopo un riavvio del sistema o
di WSL, avvia di nuovo l'app: il servizio riparte e il lavoro interrotto viene
mostrato con il suo stato registrato, senza ripetere operazioni dall'esito
incerto.

Questi comandi funzionano da qualsiasi cartella. `kira` accetta gli stessi
argomenti di `kira-desktop`, per esempio `kira doctor`; senza argomenti apre
Kira Terminal invece della finestra (vedi [Guida utente](GUIDA_UTENTE.md#kira-terminal)).

| Comando | Cosa fa |
| --- | --- |
| `kira-desktop` | Apre l'interfaccia e, se serve, avvia il servizio |
| `kira-desktop --version` | Mostra la versione installata |
| `kira-desktop diagnostics` | Stampa un rapporto locale sullo stato dell'installazione, con i dati privati filtrati; `--export` lo salva come file JSON in `diagnostics/` dentro la cartella dati |
| `kira-desktop doctor` | Interroga il servizio e riporta lo stato reale delle risorse (compreso il confinamento dei comandi disponibile, in `resources.sandbox`) e di tutti i provider; uno spento risponde `PROVIDER_DISABLED` senza essere contattato e uno non disponibile non nasconde gli altri |
| `kira-desktop service` | Esegue il servizio in primo piano nel terminale, utile per vedere i log mentre provi qualcosa |
| `kira-desktop stop-service` | Arresta il servizio in esecuzione, ma solo se è inattivo, anche se appartiene a un'altra versione di Kira; se nessun servizio è attivo non ne avvia uno e lo segnala |
| `kira-desktop stop-service --update` | Come sopra, ma rifiuta (`WINDOW_OPEN`) finché Kira Desktop è aperta, come `kira update`; lo usa il comando di installazione prima di sostituire Kira |
| `kira-desktop browser-install` | Scarica il motore Chromium del browser isolato per il profilo selezionato |
| `kira-desktop rpc database.backup` | Crea una copia coerente del database e ne stampa il percorso |

Altri comandi (`rpc project.list`, `rpc project.export`, `actions --project ID`,
`workspace ID --open`) sono descritti in
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md).

I comandi che parlano con il servizio (`doctor`, `diagnostics`, `stop-service`,
`rpc`, `actions`, `workspace`) devono essere eseguiti con lo stesso ambiente
dell'interfaccia: stesso utente, stesso `KIRA_HOME` o stesse variabili XDG.
Altrimenti si rivolgono a un profilo diverso da quello che stai usando. Tranne
`stop-service`, avviano il servizio se non è in esecuzione. In caso di errore
stampano `{"error": {"code", "message"}}` sullo standard error ed escono con uno
stato diverso da zero; gli argomenti non validi sono rifiutati prima di avviare
il servizio.

## Dove stanno i dati

Kira separa nettamente tre cose: il codice dell'applicazione (il pacchetto o il
checkout), i file dei tuoi progetti (nelle cartelle che scegli tu) e i dati
dell'app (database, allegati, preferenze). Spostare o clonare il sorgente non
sposta i dati; reinstallare il pacchetto non li tocca.

### Percorsi predefiniti

Senza un `KIRA_HOME` impostato, Kira segue le variabili XDG del tuo ambiente e, se
mancano, i percorsi standard sotto la tua cartella personale:

| Contenuto | Con la variabile XDG impostata | Percorso predefinito |
| --- | --- | --- |
| Database `kira.sqlite3`, allegati, artefatti, catture, browser | `$XDG_DATA_HOME/kira/` | `$HOME/.local/share/kira/` |
| Preferenze dell'interfaccia | `$XDG_CONFIG_HOME/kira/ui.json` | `$HOME/.config/kira/ui.json` |
| Bozze della chat e cronologia riutilizzabile | `$XDG_CONFIG_HOME/kira/composer.json` | `$HOME/.config/kira/composer.json` |
| Accessi ai provider gestiti da Kira (OpenAI diretto, Google Cloud, Kira Cloud, DeepSeek Account, DeepSeek Web, OpenRouter con chiave propria) | `$XDG_CONFIG_HOME/kira/` (`openai-chatgpt/`, `google-cloud/`, `kira_cloud/`, `deepseek-account/`, `deepseek-web/`, `openrouter/`) | `$HOME/.config/kira/` (stesse cartelle) |
| Bozze e identità in sospeso di Anima, Ricerca e strumenti di progetto | `$XDG_STATE_HOME/kira/` (`souls-ui/`, `research-ui/`, `knowledge-ui/`, ognuna con `composer.json`) | `$HOME/.local/state/kira/` (stesse cartelle) |
| Stato e log del servizio avviato in background | `$XDG_STATE_HOME/kira/` | `$HOME/.local/state/kira/` |
| Socket di comunicazione fra interfaccia e servizio | `$XDG_RUNTIME_DIR/kira/service.sock` | `runtime/service.sock` dentro la cartella di stato |

Dentro la cartella dati, accanto al database, ci sono `artifacts/` (file prodotti
dalle esecuzioni), `attachments/` (allegati e file incollati),
`image-attachments/` (copie immutabili delle immagini allegate), `captures/`
(catture di schermo), `diagnostics/` (rapporti esportati), `exports/`
(esportazioni di chat e progetti), `updates/` (pacchetti scaricati
dall'aggiornamento da Kira) e le tre cartelle del browser isolato
`browser-engine/`, `browser-profiles/` e `browser-temporary/`. Le variabili XDG,
se le imposti, devono contenere percorsi assoluti; una variabile impostata a un
valore vuoto vale come non impostata.

Su **Windows 10 e 11 nativo**, quando `KIRA_HOME` e le variabili XDG non sono
impostate, Kira raccoglie tutti i dati del profilo sotto `%LOCALAPPDATA%\Kira`:
`%LOCALAPPDATA%\Kira\data` (database e file), `%LOCALAPPDATA%\Kira\config`
(preferenze e accessi ai provider), `%LOCALAPPDATA%\Kira\state` (stato e log
del servizio) e `%LOCALAPPDATA%\Kira\runtime` (il file `service.sock`, che su
Windows contiene l'indirizzo locale `127.0.0.1:<porta>` su cui ascolta il
servizio e il segreto, rinnovato a ogni avvio, che interfaccia e riga di
comando devono presentare per collegarsi; vedi
[Permessi e sicurezza](PERMESSI_E_SICUREZZA.md#riga-di-comando-e-ipc-locale)).
Tieni questa cartella riservata al tuo utente, com'è per impostazione
predefinita.

### Profili separati con `KIRA_HOME`

Un **profilo** è un insieme completo di dati di Kira. Per avere più profili
indipendenti (per esempio uno di lavoro e uno di prova) imposta `KIRA_HOME` a un
percorso assoluto fuori dal checkout. Quando è impostato e non vuoto, prevale su
tutte le variabili XDG e raggruppa tutto in quattro sottocartelle: `config/`
(`ui.json`, `composer.json` e gli accessi ai provider gestiti da Kira), `data/`
(database, allegati, artefatti, browser), `state/` (log e stato del servizio,
bozze di Anima, Ricerca e strumenti di progetto) e `runtime/` (socket e altri
file temporanei del servizio).

```sh
export KIRA_HOME="$HOME/kira-lavoro"
kira-desktop
```

Usa lo stesso valore di `KIRA_HOME` per l'interfaccia, il servizio e ogni comando
che agisce su quel profilo. Tieni il percorso ragionevolmente corto: il socket
Unix in `runtime/` ha un limite di lunghezza. Non avviare mai due servizi sullo
stesso profilo.

### Profilo temporaneo per le prove

Per provare qualcosa senza toccare i tuoi dati, apri un profilo usa e getta in una
cartella temporanea:

```sh
export KIRA_HOME="$(mktemp -d -t kira-prova.XXXXXXXX)"
uv run kira-desktop
```

Il valore resta impostato in quel terminale. Per vedere i log in diretta, avvia
`uv run kira-desktop service` in un terminale e l'interfaccia in un secondo
terminale con lo stesso `KIRA_HOME`. Prima di cancellare la cartella, chiudi la
finestra e poi arresta il servizio con `uv run kira-desktop stop-service`: con la
finestra aperta l'interfaccia lo riavvierebbe subito. Le cartelle temporanee non
sono adatte ai dati che vuoi conservare.

### Servizio systemd utente e variabili d'ambiente

Nell'installazione da pacchetto, senza `KIRA_HOME`, l'interfaccia avvia il servizio
con `systemctl --user start kira-desktop.service`. Lo fa solo il codice
installato: un checkout dei sorgenti non avvia mai l'unità del pacchetto. Il
servizio gira quindi sotto il gestore utente di systemd, con l'ambiente di quel
gestore e non con quello del terminale da cui hai lanciato `kira-desktop`. Se
personalizzi le variabili XDG solo nella shell, l'interfaccia e il servizio
userebbero percorsi diversi: in questo caso rendi le variabili note anche a
systemd (per esempio con `systemctl --user set-environment`) oppure, più
semplicemente, usa `KIRA_HOME`. Con `KIRA_HOME` impostato, o se l'avvio tramite
systemd non riesce, Kira avvia il servizio direttamente in background, con lo
stesso ambiente dell'interfaccia; il suo log finisce in `service.log` nella
cartella di stato. È ciò che avviene sempre su Windows nativo, dove systemd non
esiste.

I comandi che Kira esegue per il modello girano nel gruppo di processi
dell'unità. Se un comando esaurisce la memoria del computer, il kernel chiude
quel comando e Kira continua (`OOMPolicy=continue`): la ricevuta del comando
dice che è stato chiuso dal sistema per memoria esaurita. I comandi hanno un
punteggio di memoria (`oom_score_adj`) più alto di quello del servizio, così il
kernel sceglie loro e non il servizio. Se il servizio si ferma lo stesso senza
che nessuno l'abbia chiesto e systemd lo riavvia, la chat lo dice sulla richiesta
interrotta. Dopo un aggiornamento del pacchetto l'interfaccia chiede a systemd
di rileggere l'unità (`systemctl --user daemon-reload`) solo quando systemd
segnala che è cambiata; il lavoro in corso non si ferma.

### Cosa resta dopo la disinstallazione

`sudo apt remove kira-desktop` (o `sudo apt remove kira-terminal` per Kira
Terminal da sola) cancella solo i file installati dal pacchetto e la sua cartella
in `/opt`, niente di tuo: restano il database, gli allegati, le preferenze, le bozze, i
profili del browser, gli accessi ai provider gestiti da Kira e naturalmente le
cartelle dei progetti. Se vuoi davvero eliminare tutto, prima di disinstallare
scollega dall'app gli account collegati, così Kira chiede anche la revoca remota
dove è prevista (vedi [Provider](PROVIDER.md)); poi usa **Esci da Kira** e, se
il servizio gira ancora, arrestalo con `kira-desktop stop-service`, perché dopo
la rimozione il comando non esiste più. Se avevi attivato l'avvio
all'accensione, toglilo prima da Kira o cancella
`~/.config/autostart/kira-desktop.desktop`. Infine rimuovi a mano le cartelle
elencate sopra. Codex e Claude
Code conservano invece i propri accessi nelle loro configurazioni, che Kira non
tocca.

Su Windows nativo disinstalli Kira da **Impostazioni → App → App installate →
Kira Desktop → Disinstalla** (oppure con `Uninstall Kira Desktop.exe` nella
cartella di installazione). La disinstallazione chiude Kira (anche quando è
solo vicino all'orologio) e il servizio, toglie il programma, i collegamenti,
la voce di Windows, quella dell'avvio all'accensione e la cartella `bin\` dal
`PATH` del tuo utente, e chiede che cosa fare
dei dati:
**Conserva i miei dati** (la scelta predefinita) lascia `%LOCALAPPDATA%\Kira`
com'è, **Elimina anche i miei dati** lo cancella. Se avevi impostato `KIRA_HOME`,
quella cartella non viene mai toccata. Se nella cartella di installazione hai
messo file tuoi, la cartella resta con quei file. Senza finestre:
`"Uninstall Kira Desktop.exe" /S` conserva i dati, `/S /PURGE` li elimina.
Le versioni precedenti, installate senza questa procedura, usavano un Python
scaricato da `uv` in `%APPDATA%\uv\python` con la cache in
`%LOCALAPPDATA%\uv\cache`: Kira non li usa più e, se non usi `uv` per altro,
puoi rimuoverli a parte.

Attenzione a un dettaglio: i riferimenti ai file salvati nel database possono
contenere percorsi assoluti. Se sposti un profilo in un'altra cartella o su
un'altra macchina, Kira non riscrive quei riferimenti: verifica che i file
indicati restino raggiungibili.

## Browser isolato

Per la ricerca web e per il **Browser** della chat Kira non usa il browser del
sistema: scarica un proprio motore Chromium, isolato dal resto del computer e
avviato su uno schermo virtuale (Xvfb). Su Linux il motore non è incluso nel
pacchetto né viene scaricato automaticamente al primo avvio: lo installi tu, una
volta per profilo. Su Windows nativo il motore viene scaricato da solo la prima
volta che una chat apre il browser, nella stessa cartella `browser-engine`, e
gira senza finestra, perché lo schermo virtuale non esiste: il comando qui sotto
non serve. Su Windows Kira scarica l'archivio di Chrome for Testing pubblicato da
Google per la versione di Playwright che usa (in alternativa la sua copia sul
server di Playwright) e lo tiene solo se l'impronta SHA-256 corrisponde a quella
fissata nel codice di Kira; altrimenti non installa nulla. Il motore resta nel
profilo, quindi un aggiornamento di Kira lo scarica di nuovo solo quando cambia
la versione di Playwright. Non è nel programma di installazione perché pesa
circa 200 MB e serve solo a chi usa il browser.

```sh
kira-desktop browser-install
```

Il comando scarica la versione di Chromium prevista da Kira dentro
`browser-engine/` nella cartella dati del profilo selezionato (rispetta
`KIRA_HOME` e le variabili XDG, quindi eseguilo con lo stesso ambiente
dell'app). Non modifica il browser di sistema e non cancella versioni del motore
scaricate in precedenza. Dal sorgente servono anche le librerie di sistema
elencate in [Avvio dal sorgente con `uv`](#avvio-dal-sorgente-con-uv).

I dati di navigazione stanno in due cartelle distinte:

- `browser-profiles/` contiene i profili conservati, che attivi per una chat con
  **Conserva il profilo del browser per questa chat**: uno per chat, provider e
  account. Conservano i login ai siti: trattali come dati riservati e includili
  nel backup.
- `browser-temporary/` contiene i profili usa e getta, cancellati quando il
  browser che li usava è stato chiuso e ripulito.

Le catture di schermo finiscono in `captures/`, con copie immutabili fra gli
artefatti. Quando chiudi l'ultima finestra di Kira, il servizio chiude subito i
browser inattivi, anche quelli sotto controllo manuale, e gli altri appena termina
il turno in corso: i profili temporanei vengono cancellati, quelli conservati
restano. Il funzionamento del browser, del controllo manuale e dell'accesso con
passkey è descritto in [Browser e Computer](BROWSER_E_COMPUTER.md).

## Backup completo e ripristino

### Backup coerente del database

Il database `kira.sqlite3` è in uso continuo dal servizio e parte dei dati
confermati può trovarsi ancora nel file WAL accanto a esso. Copiare il solo file
mentre Kira è attiva può produrre un backup incompleto. Usa invece la copia
coerente, che passa dall'API di backup di SQLite:

- dall'app, con **Impostazioni → Dati locali → Backup del database**;
- dal terminale, con `kira-desktop rpc database.backup`.

In entrambi i casi la copia viene scritta accanto al database, con nome
`kira-backup-<identificativo>.sqlite3`, e il percorso ti viene mostrato. Spostala
poi in un luogo sicuro fuori dalla cartella dati e fuori dal checkout. Kira non
cancella mai queste copie fatte da te.

Prima di ogni aggiornamento dalla finestra, dopo aver scaricato e verificato il
pacchetto (o controllato i sorgenti), Kira fa da sola una copia con nome
`kira-backup-update-<identificativo>.sqlite3` e tiene solo le ultime tre: un
download non riuscito non crea copie e non fa sparire quelle vecchie. Se riprovi
lo stesso aggiornamento (per esempio perché il servizio aveva lavoro in corso),
la copia nuova prende il posto di quella del tentativo prima, così restano le
copie degli aggiornamenti precedenti. Anche `kira update` fa questa copia, ma
solo se il servizio di Kira è acceso e della stessa versione del comando `kira`:
a servizio spento, o acceso ma di un'altra versione (per esempio dopo un
aggiornamento del pacchetto fatto a mano), aggiorna senza. In ogni caso, se la versione nuova cambia la struttura del database, al primo avvio
Kira ne fa prima una copia accanto al database
(`kira.sqlite3.pre-v<N>-<identificativo>.bak`). Quando la versione nuova è partita, toglie da `updates/` nella
cartella dati i pacchetti scaricati di quella versione e delle precedenti.

### Perché il database da solo non basta

Il backup del database contiene chat, progetti, coda, obiettivi, Team, domande,
ricevute degli strumenti, consenso del browser e impostazioni delle chat. Non
contiene però:

- gli allegati in `attachments/` e le immagini in `image-attachments/`;
- gli artefatti in `artifacts/` e le catture in `captures/`;
- le preferenze in `ui.json` e le bozze non inviate con la cronologia in
  `composer.json`;
- gli accessi ai provider gestiti da Kira, nella cartella di configurazione;
- le bozze di Anima, Ricerca e strumenti di progetto, nella cartella di stato;
- i profili persistenti del browser in `browser-profiles/`;
- le cartelle dei progetti, che sono tue e vanno salvate a parte.

Per un backup completo del profilo:

1. Finisci il lavoro in corso, chiudi la finestra e arresta il servizio con
   `kira-desktop stop-service`, come nella
   [procedura di aggiornamento](#aggiornamento): con la finestra aperta
   l'interfaccia riavvierebbe il servizio.
2. Copia per intero le cartelle di configurazione, dati e stato del profilo (con
   `KIRA_HOME`: `config/`, `data/` e `state/`). I file temporanei in `runtime/`
   non servono.
3. Salva a parte le cartelle dei progetti.

Conserva i backup fuori dal repository dei sorgenti. Contengono conversazioni,
percorsi assoluti, login ai siti e i token degli accessi ai provider: tienili
privati.

### Ripristino

Prova sempre il ripristino su un profilo isolato prima di toccare quello attivo:

```sh
export KIRA_HOME="$HOME/kira-ripristino"
mkdir -p "$KIRA_HOME"
# copia qui config/, data/ e state/ dal backup
kira-desktop
```

Controlla che progetti, chat, allegati e preferenze siano quelli attesi. Solo a
quel punto, a servizio fermo, sostituisci il profilo attivo con la copia. Non
fondere due profili divergenti sovrascrivendo singoli file del database: o l'uno
o l'altro, per intero.

## Aggiornamento

Kira installata dal pacchetto o avviata da un checkout dei sorgenti si aggiorna
quando glielo chiedi, come descritto in [Aggiornare da Kira](#aggiornare-da-kira).
La [procedura manuale](#procedura-manuale) vale per ogni installazione ed è
quella da seguire quando Kira non può aggiornarsi da sé. Entrambe servono a non
perdere il lavoro in corso: un'esecuzione interrotta a metà da un cambio di
codice non viene ripetuta automaticamente alla riapertura.

Quando una versione più nuova apre un database esistente, lo aggiorna da sola
dopo aver creato una copia coerente di sicurezza accanto al database
(`kira.sqlite3.pre-*.bak`): conversazioni, progetti, permessi e riferimenti ai
provider restano intatti. Il contrario non vale: **una versione più vecchia non
apre un database più nuovo**. Per questo il backup va fatto prima di aggiornare,
non dopo.

Aggiornare il codice non cambia account, modelli, permessi dei progetti né il
consenso del browser: quelli restano nel profilo. Dalla versione in cui i
provider partono spenti, chi aggiorna trova accesi gli stessi provider di prima
(quelli spenti in **Modelli** restano spenti) e non vede la scelta del primo
avvio.

Dalla 0.46.0 `kira` apre Kira Terminal e la finestra si apre con
`kira-desktop`, dall'icona o dal menu: se avevi uno script o un collegamento che
usava `kira` per aprire la finestra, cambialo in `kira-desktop`. Chi aggiorna
trova i nuovi comandi e la voce **Kira Terminal** nel menu senza fare niente; su
Windows `kira` e `kira-desktop` funzionano nei terminali aperti dopo
l'aggiornamento.

### Aggiornare da Kira

Per impostazione predefinita Kira Desktop controlla gli aggiornamenti 8 secondi
dopo l'avvio e poi ogni 24 ore finché resta aperta. In **Impostazioni → Dati
locali → Aggiornamenti** puoi disattivare i controlli automatici. Per un controllo
manuale usa **Cerca aggiornamenti** o **Aiuto → Controlla aggiornamenti**.

Se hai installato il pacchetto ufficiale per Windows o Ubuntu, Kira propone
direttamente l'ultima versione stabile della stessa edizione per il tuo sistema.
Puoi saltare le versioni intermedie. Se manca il pacchetto adatto o la verifica
fallisce, l'installazione si ferma.

**Scarica gli aggiornamenti in background** è
disattivato in partenza, anche quando aggiorni una vecchia installazione. Per
usarlo lascia attivi i controlli automatici. Quando uno di questi controlli trova
un aggiornamento, Kira può scaricarlo e verificarlo mentre lavori. Attivare
l'opzione quando una versione è già disponibile può avviare subito il download.
Disattivarla evita nuovi download automatici. Un trasferimento in corso può
terminare. Durante la preparazione Kira lascia attivo il servizio e non crea
backup.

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

Kira verifica la firma di `SHA256SUMS` e l’impronta del file differenziale
prima di leggerne le istruzioni. Il nome firmato identifica l’edizione,
la versione, le dipendenze e l’impronta attesa dell’intero installer
ricostruito. Kira controlla anche il prodotto e la versione nell’eseguibile.
La ricostruzione non modifica i file installati. Se lo spazio è insufficiente,
manca un file locale o la ricostruzione non supera i controlli, Kira prova
il pacchetto completo verificato separatamente. Una firma dell’elenco non
valida blocca entrambi. All’uscita Kira rimanda invece di scaricare file.

Su Windows puoi anche attivare **Installa all’uscita se Kira non sta lavorando,
senza riaprirla**. È una scelta separata, disattivata in partenza. Richiede
i controlli automatici e il download in background. Disattivare una delle
due opzioni disattiva anche l’installazione all’uscita.

Quando esci da Kira Desktop, Kira considera solo un pacchetto già scaricato
e verificato. Nascondere la finestra accanto all’orologio lascia Kira aperta.
**Più tardi** rimanda l’installazione di quella versione al prossimo avvio.
Se il servizio è occupato, il controllo online fallisce, il pacchetto cambia
o il backup non riesce, Kira rimanda l’aggiornamento. All’uscita non scarica
un altro installer. Dopo la verifica e il backup, il servizio deve confermare
l’arresto. L’installer aspetta che Kira si chiuda e lavora senza riaprirla.

Al prossimo avvio puoi verificare l’esito in **Impostazioni → Dati locali →
Aggiornamenti**. Se è rimasta la versione precedente, usa **Aggiorna ora**.
Kira evita altri tentativi automatici per la stessa versione.

Per leggere le novità premi **Aggiorna a <versione>** nella barra laterale.
Per installare subito premi **Aggiorna ora**. Anche con il pacchetto già pronto,
serve la rete per ricontrollare il file delle impronte e la sua firma. Kira
riusa la copia locale se corrispondono anche impronta, versione ed edizione.
Se il controllo delle novità non riesce, la finestra può mostrare l'ultima
versione rilevata con un avviso. Riprova quando torna la connessione.

Che cosa controlla e come aggiorna dipende dall'installazione:

- **Pacchetto** (codice in `/opt/kira-desktop/`): Kira chiede a GitHub l'ultima
  release pubblicata e la confronta con la versione installata. Per aggiornare
  scarica il pacchetto della tua versione di Ubuntu (24.04 o 26.04; sugli altri
  sistemi basati su Debian quello costruito per il Python di sistema, 3.12 o
  3.14) nella cartella `updates/` dei dati del profilo, con permessi 0600, verifica la firma
  Ed25519 `SHA256SUMS.sig` del file `SHA256SUMS` con la chiave pubblica
  integrata in Kira e poi l'impronta SHA-256 del pacchetto. Una release senza
  firma, con una firma non valida o con un'impronta diversa viene rifiutata e non
  si installa nulla. Il pacchetto scaricato resta in `updates/` finché la
  versione nuova non è partita: poi Kira lo toglie da sola.
- **Installazione Windows** (codice nella cartella di installazione, di solito
  `%LOCALAPPDATA%\Programs\Kira Desktop`): stesso controllo e stessa verifica
  della firma e dell'impronta. Kira scarica `kira-desktop_windows_amd64_setup.exe`
  in `updates\`. Con **Aggiorna ora** avvia il programma di installazione in modalità aggiornamento e
  si chiude, perché i file in uso non si possono sostituire. Il programma di
  installazione aspetta che Kira sia chiusa, mostra solo la finestra di
  avanzamento, sostituisce programma, Python e librerie con quelli della nuova
  versione, conserva cartella, collegamenti, dati e la scelta sul conteggio
  anonimo, e riapre Kira. Se la sostituzione delle cartelle `runtime` e
  `app` fallisce, il programma di installazione prova a ripristinare insieme
  quelle precedenti. In caso di [ripristino incompleto](#ripristino-incompleto-su-windows)
  interrompe il riavvio automatico.
- **Checkout dei sorgenti** (un clone git con il `pyproject.toml` di Kira): Kira
  esegue `git fetch` e mostra gli oggetti dei nuovi commit del ramo remoto che il
  checkout segue. Aggiorna con `git merge --ff-only` e `uv sync --frozen`,
  conservando l'extra `claude-code` se è installato; se la sincronizzazione delle
  dipendenze non riesce, torna al commit precedente con `git reset --keep`.
  Modifiche non salvate ai file tracciati, un ramo locale che si è separato da
  quello remoto o un checkout che non segue un ramo remoto bloccano
  l'aggiornamento: in quei casi aggiorna con git seguendo la procedura manuale.
- **Altre installazioni**: Kira segnala le nuove versioni e rimanda alla pagina
  [Releases](https://github.com/antosec00/kira-desktop/releases); aggiorna con la
  procedura manuale.

**Aggiorna ora** esegue questi passi e li mostra nella finestra:

1. **Download e verifica della firma** per il pacchetto, con controllo
   dell'impronta, dell'edizione e della versione, oppure **Controllo dei
   sorgenti** per il checkout. Se non riesce, Kira si ferma qui e non fa
   nessun backup.
2. **Backup del database**: salva le bozze e crea una copia coerente, come
   l'omonimo pulsante (vedi
   [Backup coerente del database](#backup-coerente-del-database)).
3. **Arresto del servizio quando è inattivo**: Kira chiede al servizio di
   fermarsi e non lo riavvia finché l'aggiornamento è in corso. Se c'è lavoro
   attivo (esecuzioni, Team, continuazioni automatiche, manutenzione del
   contesto, diramazioni o compattazioni, un browser sotto controllo manuale) il
   servizio rifiuta, nulla cambia e puoi riprovare quando ha finito.
4. **Installazione.** Su Ubuntu il sistema chiede la password di amministratore.
   L'installatore verifica la copia privata e la passa ad APT con `--no-remove`.
   Su Windows l'installer scaricato continua dopo la chiusura di Kira. Per i
   sorgenti vengono eseguiti l'avanzamento del ramo e la sincronizzazione
   descritti sopra.
5. **Riavvio di Kira** sulla nuova versione, con lo stesso profilo (su Windows
   la riapre il programma di installazione).

Se `pkexec` manca, o la richiesta della password viene chiusa o non può
comparire (come di solito in WSL), Kira mostra un comando che include l'impronta
attesa e avvia lo stesso installatore con `sudo`. Copia tutto il comando,
eseguilo in un terminale e poi premi **Riavvia Kira**. **Annulla**
rinuncia per ora e fa ripartire il servizio della versione installata. Se
l'installazione non riesce resta la versione precedente, il suo servizio
riparte e **Riprova** ripete l'aggiornamento.

**Salta questa versione** (solo per il pacchetto) esclude questa versione dai
controlli e dai download automatici. Un controllo manuale la mostra comunque.
**Più tardi** chiude il pannello e lascia attivi i controlli programmati se li
hai abilitati. Prima di installare, termina il lavoro, metti in pausa la coda
e chiudi il browser. Su Windows, se scegli **Aggiorna ora**, attendi che il programma di installazione
sostituisca i file e riapra Kira. Anche un pacchetto già scaricato richiede
tempo per l'estrazione e la sostituzione.

Kira consulta GitHub per le release e i relativi file. Per i sorgenti consulta
il remoto Git. L'opzione **Statistiche anonime di versione** è separata dai
download in background.

### Procedura manuale

Questa procedura vale sia per il pacchetto sia per il sorgente.

1. **Finisci il lavoro.** Lascia terminare le richieste attive, i Team e gli
   obiettivi autonomi (o mettili in pausa con `/obiettivo pausa`).
2. **Metti in pausa la coda** di ogni progetto con **Coda → Pausa coda**, così
   nessuna richiesta in attesa parte mentre aggiorni.
3. **Chiudi il browser.** Completa o annulla eventuali accessi in corso, premi
   **Restituisci a Kira** se avevi preso il controllo, poi **Chiudi browser** dal
   suo pannello. Il servizio rifiuta di fermarsi finché un browser è sotto
   controllo manuale.
4. **Fai il backup** del database con **Impostazioni → Dati locali → Backup del
   database**. Se vuoi anche una copia completa del profilo, falla dopo il passo
   6, a servizio fermo, come descritto in
   [Backup completo e ripristino](#backup-completo-e-ripristino).
5. **Chiudi la finestra** normalmente, in modo che le bozze non inviate vengano
   salvate. Se compare un errore di salvataggio delle bozze, copia il testo
   altrove prima di chiudere.
6. **Arresta il servizio**:

   ```sh
   kira-desktop stop-service
   ```

   Su Windows nativo:
   `"%LOCALAPPDATA%\Programs\Kira Desktop\kira.cmd" stop-service`. Il comando
   rifiuta l'arresto se c'è ancora lavoro attivo (esecuzioni, Team,
   continuazioni automatiche, manutenzione del contesto, diramazioni o
   compattazioni, un browser sotto controllo manuale) e ti dice perché. In quel
   caso torna ai passi precedenti; non uccidere il processo e non cancellare
   socket o database per forzare la mano. Se la pulizia di un provider o di un
   browser non è stata confermata, il servizio si arresta comunque ed elenca i
   progetti interessati (`pending_cleanup_projects`); il successivo avvio li
   verifica di nuovo, e una pulizia senza un processo registrato viene rilasciata
   dopo il riavvio del computer. Il comando ferma anche un servizio di un'altra
   versione di Kira; se nessun servizio è in esecuzione, lo segnala senza
   avviarne uno.
7. **Aggiorna il codice**: scarica e installa il nuovo pacchetto come in
   [Installazione da pacchetto](#installazione-da-pacchetto) (su Windows esegui
   il nuovo programma di installazione: ferma il servizio, sostituisce
   programma, Python e librerie e conserva cartella, collegamenti, dati e
   impostazioni), oppure aggiorna il
   checkout e ripeti `uv sync --frozen`, con `--extra claude-code` se usi
   Claude Code: senza l'extra il comando ne rimuove il supporto.
8. **Riavvia con lo stesso profilo** (stesso `KIRA_HOME` o stesse variabili
   XDG) e verifica progetto e chat selezionati, provider, modello, sforzo di
   ragionamento, preferenze e bozze.
9. **Riprendi la coda** con **Coda → Riprendi coda** dopo aver controllato il
   lavoro interrotto. La coda resta in pausa finché non lo fai tu.

### Controllo di avvio durante un aggiornamento Windows

Prima di eliminare le cartelle precedenti di un’installazione completa,
l’installer avvia la nuova versione in un profilo temporaneo isolato. Controlla
la versione, il collegamento al servizio e il caricamento di Terminal. Per
Desktop carica anche la finestra principale fuori schermo. Il controllo non
apre il database personale e non esegue richieste ai provider. Se il processo
di prova si interrompe, non conferma l’avvio o supera 60 secondi, l’installer
tenta di ripristinare insieme `app` e `runtime` prima di aggiornare
collegamenti e registro. La verifica riguarda l’avvio in un profilo vuoto.
Errori successivi, inclusi quelli specifici di un progetto o del profilo
personale, richiedono una diagnosi separata. Il database dell’utente non
viene mai sostituito automaticamente con una copia precedente.

### Ripristino incompleto su Windows

Se compare **Ripristino incompleto**, chiudi Kira e attendi la fine del
programma di installazione. Conserva una copia della cartella di installazione
indicata nel messaggio, comprese `runtime.old` e `app.old` se presenti. Dopo
aver verificato che il servizio è fermo, conserva anche una copia del profilo.
Le cartelle del programma non contengono il backup delle chat.

Con Kira chiusa, sposta le cartelle `.old` fuori dalla cartella di installazione
e conservale insieme alla copia. Se Windows segnala file in uso, riavvia il PC
e chiudi Kira prima di riprovare. Esegui di nuovo il programma di installazione
verificato della stessa edizione per completare la sostituzione. Evita di
avviare manualmente file da cartelle appartenenti a versioni diverse.

### Tornare a una versione precedente

Per fare rollback ti servono due cose: il pacchetto (o il checkout) della versione
precedente e un backup del profilo fatto con quella versione, prima
dell'aggiornamento. Il database aggiornato non si può "riportare indietro". Se
quel backup manca, la copia di sicurezza automatica `kira.sqlite3.pre-*.bak`
contiene il database com'era prima dell'aggiornamento, ma non gli altri file del
profilo.

1. Segui i passi 1-6 della [procedura manuale](#procedura-manuale) con la
   versione attuale.
2. Metti da parte, intatto, il profilo attuale: contiene il lavoro fatto dopo
   l'aggiornamento, che il rollback non conserva.
3. Ripristina il backup compatibile, inclusi i file a cui fa riferimento
   (allegati, artefatti, profili del browser, `composer.json`), preferibilmente
   su un profilo isolato per verificarlo.
4. Installa la versione precedente e avviala sullo stesso profilo.

## Costruire i pacchetti

I pacchetti si costruiscono dal checkout, senza privilegi di root e senza toccare
il Python di sistema. Le dipendenze Python vengono installate in una cartella di
lavoro a partire dal lock con verifica degli hash, l'applicazione viene impacchettata
come wheel e il tutto finisce in `/opt/kira-desktop` dentro il `.deb`.

### Pacchetto per Ubuntu 24.04

Requisiti: Ubuntu 24.04 con il `python3` di sistema (3.12), `uv` e `dpkg-deb`
(pacchetto `dpkg`, già presente). Lo script si rifiuta di girare con un altro
interprete, perché le librerie compilate devono corrispondere al Python di
sistema di chi installerà il pacchetto.

```sh
python3 scripts/build_deb.py
```

Il risultato è `dist/kira-desktop_<versione>_amd64.deb` con accanto
`dist/SHA256SUMS`. La cartella di lavoro è `build/deb/`.

### Pacchetto per Ubuntu 26.04

Il pacchetto per Ubuntu 26.04 si costruisce in un container Docker, così non
serve avere Ubuntu 26.04 né Python 3.14 sulla macchina che costruisce:

```sh
python3 scripts/build_deb.py --target resolute
```

Lo script usa le immagini di Ubuntu e di `uv` indicate per digest in
`packaging/resolute/source.json`. Il checkout è montato in sola lettura; le uniche
cartelle scrivibili sono `build/targets/resolute/` e `dist/resolute/`, i cui file
appartengono al tuo utente. Sul computer che costruisce non viene installato nulla
fuori da Docker, dove restano le immagini scaricate e l'immagine del costruttore
`kira-app-builder:resolute-0.1`. Il risultato è
`dist/resolute/kira-desktop_<versione>_amd64.deb`, con `SHA256SUMS` e un file
JSON che registra immagine, interprete, versione di Qt e hash dei lock usati.

Tieni separate le cartelle di costruzione e di uscita dei due pacchetti: non
rinominare un pacchetto per installarlo sull'altro sistema. I pacchetti della
pagina Releases sono costruiti e controllati con questi stessi script, e
pubblicati con i nomi stabili della tabella iniziale insieme al loro
`SHA256SUMS` (vedi [Sviluppo](SVILUPPO.md#pubblicare-una-versione)).

### Programma di installazione per Windows 10 e 11

Il programma di installazione per Windows 10 e 11 a 64 bit si costruisce su
Ubuntu Linux (o in WSL2) con NSIS 3 (`sudo apt install nsis`), `uv` e Python 3.12:

```sh
python3 scripts/build_windows.py --package
```

Lo script scarica, una volta sola e in `build/downloads/`, il Python per Windows
e `uv` nelle versioni fissate, e li usa solo se l'impronta SHA-256 corrisponde a
quella scritta nello script; installa le librerie per Windows dal blocco di
`uv.lock` con `--require-hashes`; compila il programma di installazione da
`packaging/windows/kira-desktop.nsi`. Il risultato è
`dist/kira-desktop_<versione>_windows_amd64_setup.exe`, pubblicato nella pagina
Releases con il nome stabile `kira-desktop_windows_amd64_setup.exe`. Il programma
di disinstallazione generato resta anche in
`build/windows-installer/uninstaller/`, per la firma; con
`--signed-uninstaller <file>` lo script ricompila il programma di installazione
attorno al programma di disinstallazione firmato. La firma del codice segue la
[politica di firma](../../CODE_SIGNING_POLICY.it.md). Le immagini della procedura
guidata e l'icona (`kira.ico`, 15 misure ricavate da `src/kira/ui/assets/kira-icon.png`,
la stessa di `KiraDesktop.exe`, dei collegamenti e del programma di installazione)
si rigenerano con `uv run python scripts/render_installer_images.py`.

### Controllare un pacchetto

Prima di distribuire un pacchetto puoi provarlo in un container Ubuntu usa e
getta, anche qui con Docker:

```sh
python3 scripts/check_deb.py --target noble
python3 scripts/check_deb.py --target resolute
```

Lo script installa il pacchetto nel container, avvia interfaccia e servizio come
utente non privilegiato fuori dal checkout e prova salvataggio dei dati, backup
ed esportazione, appunti, rendering offscreen e su Xvfb, e infine aggiornamento,
rimozione e reinstallazione del pacchetto con conservazione dei dati. I rapporti
finiscono sotto `build/`. Il container non ha un desktop Plasma/Wayland né
provider configurati: la prova finale su un sistema reale resta a te. Struttura
del codice, test e personalizzazione sono in [Sviluppo](SVILUPPO.md).

## Risoluzione dei problemi

| Sintomo | Cosa fare |
| --- | --- |
| Progetti sbagliati o cronologia vuota | Stai aprendo un altro profilo: controlla `KIRA_HOME` e le variabili XDG dell'interfaccia e del servizio. Non creare un nuovo database sopra quello vecchio |
| L'interfaccia segnala una versione diversa dal servizio | Un servizio inattivo di un'altra versione viene sostituito automaticamente all'avvio; se il messaggio compare significa che il vecchio servizio ha ancora lavoro attivo: attendi che finisca, ferma il servizio con `stop-service` e riapri Kira |
| Avvisi EGL/Zink in WSLg | Sono innocui: Kira usa il rendering software per l'interfaccia. Se hai impostato a mano un renderer, la tua scelta prevale |
| Provider non disponibile | Verifica eseguibile o endpoint configurati e lo stato dell'account presso il provider. Un modello elencato nel catalogo non garantisce che il tuo account possa usarlo |
| Trascinare un file da Windows non funziona | Usa incolla o **Allega**: in WSLg l'evento di trascinamento non sempre arriva a Kira |
| Un'azione nativa non è disponibile | Le azioni native usano applicazioni fisse (Dolphin, Konsole, Kate, Firefox, Spectacle, le impostazioni e il monitor di sistema di Plasma, Discover, Déjà Dup; su Windows nativo Esplora file, Windows Terminal o PowerShell, Visual Studio Code o Blocco note, il browser predefinito e le impostazioni di Windows): installa quella richiesta, oppure usa le azioni disponibili. Una richiesta di avvio accettata non significa che la finestra si sia aperta: controlla |
| Il servizio non parte | Leggi i log (sotto) oppure avvia `kira-desktop service` in primo piano per vedere l'errore nel terminale: `diagnostics` e `doctor` hanno bisogno di un servizio in esecuzione. Non cancellare socket o database e non ripetere un'operazione incerta come "riparazione" |
| Le richieste in coda non partono dopo un riavvio | È normale: la coda resta in pausa. Controlla la coda e l'esito delle operazioni interrotte, poi premi **Coda → Riprendi coda** |
| Bozza non salvata | Copia subito il testo fuori dall'app, poi leggi l'errore riportato su `composer.json` prima di chiudere |
| Il browser mostra un'attesa di controllo | Premi **Restituisci a Kira** dopo il lavoro manuale, oppure **Ferma** per annullare la richiesta del modello. Nessuno dei due avviene da solo |
| Accesso con passkey in sospeso | Completa o annulla la finestra di Windows: finché l'accesso è in corso, **Restituisci a Kira** e **Ho finito** restano disabilitati. Su Linux nativo i selettori di autenticazione compaiono direttamente nel browser |
| La vista del browser non si apre | Conserva il lavoro manuale e leggi l'errore mostrato nel pannello. Dal sorgente, controlla di avere installato le librerie di sistema elencate in [Avvio dal sorgente con `uv`](#avvio-dal-sorgente-con-uv) |
| Il browser non si avvia e segnala un errore della sandbox, oppure il Canvas mostra un mockup HTML solo come anteprima statica con lo stesso messaggio | Su Ubuntu 24.04 e successive AppArmor può negare i namespace utente non privilegiati ai programmi senza profilo (`kernel.apparmor_restrict_unprivileged_userns = 1`) e la sandbox di Chromium ne ha bisogno. Kira non disattiva mai la sandbox, né nel browser né nel Canvas: chiedi a chi amministra il computer di consentire i namespace utente all'eseguibile di Chromium in `browser-engine/` nella cartella dei dati di Kira con un profilo AppArmor, poi riapri il browser o riavvia Kira per l'anteprima del Canvas |
| Metodo passkey non disponibile | Dipende dagli autenticatori raggiungibili dal browser isolato e, in WSL, dal ponte con Windows. Senza quel ponte, Windows Hello non è disponibile da Linux; l'accesso a un sito richiede comunque la verifica dell'utente |
| Operazione nativa del provider (nuovo thread, compattazione) incerta | Guarda il risultato riportato dal provider: una richiesta accettata non prova che l'operazione sia avvenuta |

### Log e diagnostica

Quando l'interfaccia avvia il servizio tramite systemd (pacchetto installato,
senza `KIRA_HOME`) il servizio scrive nel journal di systemd:

```sh
journalctl --user -u kira-desktop.service
```

Con `KIRA_HOME`, dal sorgente, su Windows nativo o quando systemd non è
disponibile, il servizio avviato in background scrive in `service.log` nella
cartella di stato del profilo (`$HOME/.local/state/kira/service.log` per
impostazione predefinita, `%LOCALAPPDATA%\Kira\state\service.log` su Windows; se
all'avvio successivo supera i 2 MB, viene spostato in `service.previous.log`). Un
checkout dei sorgenti non passa mai da systemd: il servizio che avvia scrive
sempre in `service.log`, anche se il pacchetto è installato. Con
`kira-desktop service` in primo piano i log compaiono direttamente nel terminale.

`kira-desktop doctor` chiede al servizio lo stato reale delle risorse e di
ciascun provider. `kira-desktop diagnostics` produce un rapporto locale in cui i
dati privati (percorsi personali, identificativi, contenuti delle chat) vengono
filtrati; `kira-desktop diagnostics --export` lo salva come JSON in
`diagnostics/` nella cartella dati. Il filtro è prudente ma non infallibile:
rileggi il rapporto prima di condividerlo con qualcuno.

Ricorda infine che chiudere la finestra non è uscire: Kira resta vicino
all'orologio, il servizio continua e la coda continua a lavorare, mentre i
browser inattivi vengono chiusi. Per uscire usa **Esci da Kira**. Arrestare
WSL, spegnere il computer o un crash del servizio lasciano invece le attività in
corso come interrotte, da riprendere dopo averne controllato l'esito; la
[Guida utente](GUIDA_UTENTE.md) descrive cosa succede alla riapertura.
