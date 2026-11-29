## Novità in Kira Desktop 0.33.0

- **Installer Windows guidato**:
  - **Procedura in italiano o in inglese**: benvenuto, licenza, privacy con la casella per il conteggio delle installazioni (la scelta diventa l'impostazione di Kira), cartella di installazione solo per il tuo utente e senza diritti di amministratore, collegamenti a scelta sul Desktop e nel menu Start, avanzamento e fine con l'avvio di Kira.
  - **Disinstallazione**: Kira compare in **Impostazioni → App → App installate** e si disinstalla da lì; i tuoi dati restano, a meno che tu non scelga di eliminarli.
  - **Nessun download durante l'installazione**: l'installer contiene Kira, il suo Python 3.12 e tutte le librerie, accettati alla build solo se corrispondono alle impronte SHA-256 fissate nel repository. Pesa circa 110 MB.
  - **Aggiornamento completo**: ogni aggiornamento sostituisce programma, Python e librerie con quelli della nuova versione e conserva cartella, collegamenti, dati e impostazioni. Da questa versione in poi, l'aggiornamento dall'app chiude Kira, l'installer aggiorna i file e la riapre; se qualcosa non riesce, lo dice e lascia la versione installata com'era.
  - **Niente PowerShell né script**: durante l'installazione gira solo il Python incluso.
  - Dopo l'aggiornamento da una versione precedente Kira elimina da sola il vecchio ambiente; il Python scaricato allora da `uv` si può togliere a parte, come spiegato in [Installazione](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/INSTALLAZIONE.md#cosa-resta-dopo-la-disinstallazione).
- **Claude Code non è più nell'installer Windows**: il provider **Claude Code · uso personale** resta non disponibile finché non aggiungi tu la sua libreria con la procedura in [Provider](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/it/PROVIDER.md#claude-code--uso-personale-sperimentale). Ogni aggiornamento reinstalla solo le librerie di Kira: se usavi Claude Code su Windows, ripeti la procedura dopo questo aggiornamento e dopo i prossimi.
- **Browser isolato su Windows**: il motore Chromium non è nell'installer; Kira lo scarica la prima volta che una chat apre il browser e lo tiene solo se la sua impronta SHA-256 corrisponde a quella fissata nel codice.

---

## What's New in Kira Desktop 0.33.0

- **Guided Windows installer**:
  - **Wizard in Italian or English**: welcome, license, privacy page with the installation count checkbox (your choice becomes Kira's setting), installation folder for your user only and without administrator rights, optional shortcuts on the Desktop and in the Start menu, progress, and a finish page that can start Kira.
  - **Uninstalling**: Kira appears in **Settings → Apps → Installed apps** and is uninstalled from there; your data stays unless you choose to delete it.
  - **Nothing downloaded during installation**: the installer carries Kira, its Python 3.12 and all libraries, accepted at build time only if they match the SHA-256 digests pinned in the repository. It is about 110 MB.
  - **Complete updates**: every update replaces program, Python and libraries with those of the new version and keeps folder, shortcuts, data and settings. From this version on, an update from the app closes Kira, the installer updates the files and opens it again; if something fails, it says so and leaves the installed version as it was.
  - **No PowerShell or scripts**: only the bundled Python runs during installation.
  - After an update from an earlier version Kira removes the old environment by itself; the Python that `uv` downloaded back then can be removed separately, as explained in [Installation](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/INSTALLATION.md#what-remains-after-uninstalling).
- **Claude Code is no longer in the Windows installer**: the **Claude Code · personal use** provider stays unavailable until you add its library yourself with the procedure in [Providers](https://github.com/__REPOSITORY__/blob/__COMMIT__/docs/en/PROVIDERS.md#claude-code--personal-use-experimental). Every update reinstalls only Kira's own libraries: if you used Claude Code on Windows, repeat the procedure after this update and after the next ones.
- **Isolated browser on Windows**: the Chromium engine is not in the installer; Kira downloads it the first time a chat opens the browser and keeps it only if its SHA-256 digest matches the one pinned in the code.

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
