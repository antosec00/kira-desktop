## Novità in Kira Desktop 0.44.0

- **Quota del mese di Kira Cloud**: al posto del credito in euro, Kira Cloud mostra la **quota del mese in percentuale**. Vale per tutti i modelli di Kira Cloud e ogni modello ne usa una parte diversa: non ci sono importi in euro né prezzi per token, vedi solo quanto hai usato.
  - Sotto il campo di testo una riga riporta, per esempio, **Quota del mese 37% · Kira Eco oggi 12%**: diventa ambra dall'80% e rossa quando la quota è finita.
  - Un clic sulla riga apre il riquadro con le due barre, la data del rinnovo, la parte usata da questa chat e la protezione della quota.
  - La scheda dell'account in fondo alla barra laterale e il pannello **Kira Cloud** mostrano piano e quota; **Aggiorna i dati** rilegge l'account.
- **Kira Eco, uso libero ogni giorno**: Kira Eco ha un uso libero ogni giorno, fino a un limite, che non tocca la quota del mese e riparte a mezzanotte, ora italiana. Quando quello di oggi finisce, Kira ti chiede se **Continua con la quota del mese** oppure **Aspetto domani**, e in questo caso non invia nulla.
- **Scelta del modello e schede**: per ogni modello di Kira Cloud vedi quanto consuma della quota, da uno a quattro pallini (**leggero**, **medio**, **alto**, **molto alto**), e circa quanti messaggi al mese per i testi, quante immagini per i modelli che le creano e quante ore per le voci. Sono stime con una richiesta tipica: testi lunghi, file, immagini e agente consumano di più. Gli ordinamenti **Consumo più leggero** e **Consumo più alto** seguono la stessa misura.
- **Avvisi chiari** sopra il campo di testo:
  - quando hai usato l'**80%** della quota del mese, con **Passa a Kira Eco** per le richieste semplici;
  - quando la **quota del mese è finita**: gli altri modelli di Kira Cloud si fermano fino al rinnovo, senza addebiti automatici, e resta Kira Eco;
  - quando **Kira Eco di oggi è finito**;
  - quando scatta la **protezione della quota**, attiva di serie: al massimo il 20% della quota del mese in un giorno. Gli altri modelli riprendono il giorno dopo; la protezione si disattiva dalla Console.
- **Consumo in quota, non in euro**: **Questa chat: 0,4% della quota** al posto degli euro, anche in **Uso**, nell'editor delle immagini (la stima prima della modifica e la parte usata davvero in ogni versione) e nelle voci (la stima sotto il testo e la conferma per un audio lungo).
- **Kira Local (anteprima)**: gli avvisi di quota finita lo propongono, con **Usa Kira Local (anteprima)**, solo se è già pronto sul PC, cioè acceso e con almeno un modello sul disco.
- **Guide aggiornate**: Guida utente, Provider, Contratti e Architettura descrivono la quota del mese e Kira Eco.

---

## What's New in Kira Desktop 0.44.0

- **Kira Cloud monthly quota**: instead of credit in euro, Kira Cloud shows the **monthly quota as a percentage**. It covers all Kira Cloud models and each model uses a different part of it: there are no euro amounts or per-token prices, you only see how much you have used.
  - Under the text field a line reads, for example, **Monthly quota 37% · Kira Eco today 12%**: it turns amber from 80% and red when the quota is used up.
  - A click on the line opens the panel with the two bars, the renewal date, the part used by this chat and the quota protection.
  - The account card at the bottom of the sidebar and the **Kira Cloud** panel show plan and quota; **Refresh** reads the account again.
- **Kira Eco, free use every day**: Kira Eco has free use every day, up to a limit, which does not touch the monthly quota and starts again at midnight, Italian time. When today's is used up, Kira asks whether to **Continue with the monthly quota** or **I'll wait until tomorrow**, and in that case it sends nothing.
- **Model choice and cards**: for every Kira Cloud model you see how much of the quota it uses, one to four dots (**light**, **medium**, **high**, **very high**), and about how many messages a month for text, how many images for the models that create them and how many hours for voices. These are estimates with a typical request: long texts, files, images and the agent use more. The **Lightest usage** and **Highest usage** sort orders follow the same measure.
- **Clear notices** above the text field:
  - when you have used **80%** of the monthly quota, with **Switch to Kira Eco** for simple requests;
  - when the **monthly quota is used up**: the other Kira Cloud models stop until renewal, with no automatic charges, and Kira Eco remains;
  - when **today's Kira Eco is used up**;
  - when the **quota protection** steps in, on by default: at most 20% of the monthly quota in one day. The other models resume the next day; the protection can be turned off in the Console.
- **Usage in quota, not in euro**: **This chat: 0.4% of the quota** instead of euro, also in **Usage**, in the picture editor (the estimate before the edit and the part actually used in each version) and for voices (the estimate under the text and the confirmation for a long audio).
- **Kira Local (preview)**: the quota notices offer it, with **Use Kira Local (preview)**, only when it is already ready on the computer, that is on and with at least one model on disk.
- **Updated guides**: User guide, Providers, Contracts and Architecture describe the monthly quota and Kira Eco.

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
