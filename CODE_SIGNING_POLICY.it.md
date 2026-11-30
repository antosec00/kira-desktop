# Politica di firma del codice

*[🇬🇧 Read in English](CODE_SIGNING_POLICY.md)*

Questa politica riguarda la firma Authenticode dei programmi Windows di Kira
Desktop e vale per ogni release firmata.

**Stato.** Oggi gli installer non sono firmati: la domanda a SignPath Foundation
non è stata accolta, per ora. La ripresenteremo.

## Cosa si firma

- Il programma di installazione per Windows `kira-desktop_windows_amd64_setup.exe`
  pubblicato nella pagina
  [Releases](https://github.com/antosec00/kira-desktop/releases).
- Il programma di disinstallazione che installa, `Uninstall Kira Desktop.exe`.

Nient'altro viene firmato con l'identità di firma del progetto. Il programma di
installazione contiene anche componenti di terze parti (CPython, Qt e PySide6,
le librerie Python elencate nel suo `requirements.lock.txt`, uv): Kira Desktop
non li firma. La build accetta ciascuno di essi solo se il suo SHA-256
corrisponde al valore fissato nel repository.

## Come si costruiscono i file firmati

- Solo il [workflow di rilascio](.github/workflows/release.yml) di questo
  repository pubblico costruisce i file da firmare, dal commit su cui viene
  avviato e su runner ospitati da GitHub. Un file costruito altrove non viene
  mai firmato.
- Il workflow si avvia a mano e firma solo sul ramo `main`.
- Il programma di installazione per Windows si costruisce con NSIS da
  [`packaging/windows/kira-desktop.nsi`](packaging/windows/kira-desktop.nsi)
  tramite [`scripts/build_windows.py`](scripts/build_windows.py). Prima si
  firma il programma di disinstallazione, che viene rimesso nel programma di
  installazione; poi si firma il programma di installazione; le impronte
  `SHA256SUMS` della release si calcolano sul file firmato.
- La firma la applica SignPath, con la sua azione ufficiale per GitHub. Il passo
  di firma resta spento finché il progetto non ha un certificato; un programma
  di installazione senza firma mostra «Autore sconosciuto» in Windows.

## Ruoli

| Ruolo | Chi |
|---|---|
| Autore (scrive nel repository) | Il maintainer che possiede il repository |
| Revisore (rivede ogni modifica che arriva su `main`) | Il maintainer che possiede il repository |
| Approvatore (approva ogni richiesta di firma) | Il maintainer che possiede il repository |

I contributi di altre persone arrivano su `main` solo con una pull request
rivista dal maintainer.

## Approvazione dei rilasci

Ogni richiesta di firma si approva a mano, una release alla volta: senza quella
approvazione SignPath non firma nulla. Prima di approvare, l'approvatore
controlla che la richiesta venga dal workflow di rilascio di questo repository,
dal ramo `main` e per la versione attesa. La bozza della release si controlla e
si pubblica poi a mano.

## Sicurezza degli account

Chi ha uno dei ruoli qui sopra usa l'autenticazione a due fattori su GitHub e
su SignPath.

## Privacy

Kira Desktop non invia nulla ad altri sistemi in rete se non lo chiede chi la
usa, con un'eccezione che resta nelle sue mani: all'avvio e una volta al giorno,
durante il controllo degli aggiornamenti, invia un conteggio delle installazioni
(un identificativo casuale creato sul computer, la versione di Kira, il sistema
operativo e il tipo di installazione). Il programma di installazione lo mostra
nella sua pagina sulla privacy, con una casella per spegnerlo; si può spegnere
in qualsiasi momento anche in **Impostazioni → Dati locali → Aggiornamenti**,
insieme al controllo degli aggiornamenti. Le richieste ai modelli AI vanno solo
ai provider scelti da chi usa Kira. L'informativa sulla privacy è su
[kiradesktop.com/privacy](https://kiradesktop.com/privacy).

## Controllare un file

- In Windows: clic destro sul file → **Proprietà** → **Firme digitali**.
- Su qualunque sistema: confronta il file con `SHA256SUMS` della stessa release
  e verifica `SHA256SUMS.sig` come descritto in
  [Installazione](docs/it/INSTALLAZIONE.md#installazione-nativa-su-windows-10-e-11).

Per segnalare un file firmato che non dovrebbe esistere, o qualsiasi abuso,
segui la [politica di sicurezza](SECURITY.it.md) o scrivi a
info@kiradesktop.com.
