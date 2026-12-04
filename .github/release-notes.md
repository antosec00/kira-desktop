## Novità in Kira Desktop 0.36.0

- **Claude su Google Cloud · Vertex AI**: Claude Opus 5.5 e Sonnet 5.5 con un livello di ragionamento non danno più errore.
  - Opus 5.5 non può spegnere il ragionamento: «spento» non c'è, e uno «spento» salvato lavora al livello più basso.
  - Su Sonnet 5.5 «spento» lascia il ragionamento solo tra uno strumento e l'altro.
  - Contesto di 1 milione di token e risposte fino a 128.000 token, livelli fino a «max».
- **Gemini 4**: oltre ad Argon ci sono Carbon, Neon e Hydrogen. Su Vertex AI Carbon e Neon sono solo per i clienti enterprise verificati: senza accesso Kira passa ad Argon o a Hydrogen.
- **Gemini ritirati**: Gemini 3 Pro preview e Gemini 2.5 non sono più in elenco. Le chat che li usavano continuano con il modello che li sostituisce.
- **Livelli di ragionamento del modello**: con Kira Cloud e con Ollama 0.34.3 o successivo il menu mostra solo i livelli che il modello accetta. «Spento» compare solo dove il ragionamento si spegne. Un livello salvato che il modello non accetta lavora al più vicino.
- **Prezzi di riserva aggiornati**: costi stimati e budget di Team e Trigger usano i listini di dicembre 2026. DeepSeek risponde fino a 384.000 token.
- **OpenRouter con la tua chiave**: il menu mostra solo i livelli di ragionamento che il modello accetta, senza «spento» dove il ragionamento è obbligatorio. Elenco di riserva aggiornato (470 modelli), tolto un modello gratuito che non esiste più.
- **Sicurezza e componenti**: uv 0.13.13 (certificati radice corretti), Python 3.12.16 nell'installer Windows, Chromium 159 (Playwright 1.65.3), Qt 6.11.3, wasmtime 51, certificati e librerie aggiornati.
- **Codex**: Kira spegne gli agenti nativi anche con l'impostazione delle versioni recenti della CLI.

---

## What's New in Kira Desktop 0.36.0

- **Claude on Google Cloud · Vertex AI**: Claude Opus 5.5 and Sonnet 5.5 with a reasoning level no longer fail.
  - Opus 5.5 cannot turn reasoning off: "off" is not offered, and a saved "off" runs at the lowest level.
  - On Sonnet 5.5, "off" keeps reasoning only between tool calls.
  - 1-million-token context and answers up to 128,000 tokens, levels up to "max".
- **Gemini 4**: besides Argon there are Carbon, Neon and Hydrogen. On Vertex AI, Carbon and Neon are for verified enterprise customers only: without access Kira moves to Argon or Hydrogen.
- **Retired Gemini models**: Gemini 3 Pro preview and Gemini 2.5 are no longer listed. Chats that used them carry on with the model that replaces them.
- **The model's reasoning levels**: with Kira Cloud and with Ollama 0.34.3 or later the menu shows only the levels the model accepts. "Off" appears only where reasoning can be turned off. A saved level the model does not accept runs at the nearest one.
- **Updated fallback prices**: estimated costs and Team and Trigger budgets use the December 2026 price lists. DeepSeek answers up to 384,000 tokens.
- **OpenRouter with your own key**: the menu shows only the reasoning levels the model accepts, with no "off" where reasoning is mandatory. Updated fallback list (470 models); a free model that no longer exists is gone.
- **Security and components**: uv 0.13.13 (fixed root certificates), Python 3.12.16 in the Windows installer, Chromium 159 (Playwright 1.65.3), Qt 6.11.3, wasmtime 51, updated certificates and libraries.
- **Codex**: Kira turns native agents off also with the setting of recent CLI versions.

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
