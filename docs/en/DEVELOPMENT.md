# Developer guide

*[Leggi in italiano](../it/SVILUPPO.md)*

This guide is a map of the repository for people who already know Python, Qt
and agent harnesses: where everything lives, how to work on the code, which
checks must pass and how to add a provider, a language or a preference. The
engineering rules that apply to every change are in
[AGENTS.md](../../AGENTS.md); the behaviour of the features is described in the
rest of this documentation, starting from [Architecture](ARCHITECTURE.md) and
[Contracts](CONTRACTS.md).

## Mental model

Kira is made of three parts that cooperate inside a single user session:

| Part | Folder | Responsibility |
| --- | --- | --- |
| **Interface** (Qt Quick / PySide6) | `src/kira/ui/` | Intentions and presentation: QML in `ui/qml/`, controllers exposed to QML as context properties (`Workspace`, research, web, workbench, attachments…), GUI-only preferences in `config/ui.json`. |
| **Service** (asyncio, SQLite in WAL mode, private IPC over a Unix socket; on Windows authenticated loopback TCP) | `src/kira/service/` | Execution and durability: projects, sessions, runs and their sequenced events, tool execution under the project permission, the browser/Computer actor, Teams, the Research record, questions, attachments. It is the only process that writes to SQLite. |
| **Backends** (provider adapters) | `src/kira/backends/` | One adapter per provider (`ollama`, `codex`, `openai_chatgpt`, `deepseek_account`, `deepseek_web`, `claude_code`, `google_cloud`, `openrouter`, `kira_cloud`). It receives a `RunContext`, sends events back with `ctx.emit` and, depending on the provider, has the service run the base tools through `ctx.execute_tool` and Kira's client tools through `ctx.client_tool_call`, or observes the provider's native tools and offers Kira's through MCP. |

`src/kira/domain/` holds the pure definitions shared by the three parts: tool
specifications, contracts, provider sets per capability (`providers.py`),
questions, web and Computer namespaces, paths. The contracts between the parts
(IPC methods, event envelopes, permissions) are in [Contracts](CONTRACTS.md);
[Architecture](ARCHITECTURE.md) explains the process boundaries and the
recovery model.

## Repository map

```
src/kira/
  cli.py            kira-desktop and kira entry point (GUI, diagnostics, doctor, stop-service, rpc…)
  client.py         IPC client of the terminal commands and service startup (the GUI uses ui/ipc.py)
  backends/         provider adapters, client_tools.py (Kira tool bridge),
                    kira_mcp.py (MCP relay for Codex), deepseek_pow_solver.wasm
  domain/           contracts, provider sets (providers.py), tool specifications,
                    questions, web/computer namespaces, IPC transport and authentication (ipc.py)
  service/          server.py (IPC dispatch), assistant.py, teams.py, web.py (browser actor),
                    research.py, knowledge.py, questions.py, attachment_inputs.py,
                    provider_routing.py, tool_policy.py, storage.py
  local_engine/     llama-server local engine: pinned build, download and installation,
                    process supervisor, GGUF reading, reuse of Ollama's models,
                    hardware profile, load plan and Kira Tune
  tools/            file/command tools, Chromium and Computer workers, browser
                    authentication bridge, project tool worker
  resources/        knowledge resources bundled with the package
  ui/               app.py (engine), controller.py (Workspace), models.py (transcript),
                    *_controller.py, updates.py (updating from Kira), preferences.py,
                    qml/, translations/, assets/
tests/              synthetic pytest suite (pytest-qt, offscreen Qt, mock providers)
scripts/            check_translations.py, check_public_tree.py, build_deb.py, check_deb.py,
                    installed_smoke.py, render_doc_screenshots.py, live_*.py,
                    deepseek_web_smoke.py, gui_evidence.py, request_bench.py,
                    bench_local.py, local_engine_live.py
packaging/          Debian packaging for Ubuntu 24.04 (noble) and 26.04 (resolute):
                    launcher, user unit, .desktop, licence texts, requirements lock,
                    public release signing key
protocol-schema/    generated Codex App Server protocol JSON schemas, used by the tests
docs/
  it/               Italian documentation
  en/               English translation of the documentation (this folder)
  images/           screenshots produced from fixture data
```

## Working environment

Ubuntu 24.04 (Python 3.12) or Ubuntu 26.04 (Python 3.14), native or on
WSL2/WSLg. The isolated browser also needs the `xvfb` and `libxtst6` system
packages.

```sh
git clone https://github.com/antosec00/kira-desktop.git
cd kira-desktop
uv sync --frozen --extra claude-code        # the extra is optional
export KIRA_HOME="$HOME/kira-dev-profile"   # never develop on the real profile
uv run kira-desktop                         # starts the GUI and, if needed, the service
uv run kira-desktop stop-service            # refuses if there is active work
```

`KIRA_HOME` keeps the development profile (database, drafts, preferences,
runtime socket) separate from a package installation. Use the same `KIRA_HOME`
for the GUI, the service and the diagnostic commands: a temporary folder is
fine for a trial, not for data you want to keep. **GUI and service must have
the same version**: a mismatch is rejected at the IPC handshake, so stop the
service with `stop-service` before switching checkout. The `uv.lock` lock is
the authority on dependencies: ordinary work on the interface requires
updating neither the dependencies nor the operating system.

A copy of the sources is Kira Desktop when PySide6 and Playwright are there,
otherwise Kira Terminal alone; `KIRA_EDITION=terminal` (or `desktop`) chooses
it by hand, to try the edition without the window. An installation always
follows the `edition` file next to its launcher. `kira rpc hello` shows the
edition and folder of the running service.

Never copy credentials or personal content into test fixtures.
[Installation](INSTALLATION.md) describes profiles, backups and upgrades.

## Checks

```sh
QT_QPA_PLATFORM=offscreen uv run pytest tests     # whole synthetic suite (about 40–60 minutes)
uv run ruff check src tests scripts packaging
uv run mypy src
python3 scripts/check_translations.py             # English entries complete, consistent and used
python3 scripts/check_public_tree.py              # no personal paths or unreviewed binaries
```

All five must pass before a pull request: run them on your computer, because
CI does not run on pull requests. CI runs them on pushes to `main` and
`release/**` and when the maintainers start it by hand, and also checks that
`uv.lock` and `packaging/requirements.lock.txt` are current (`uv lock --check`
and the comparison with `uv export`). `check_public_tree.py` rejects paths such
as `/home/<name>` and `C:\Users\<name>` in tracked files and compares the hash
of every reviewed binary (for example the DeepSeek Web WebAssembly module) with
the expected value.

### How the tests are built

The tests are synthetic: they use fixture projects, mock providers and
offscreen rendering, and never contact a real provider. A behaviour change
comes with a test that would fail without it.

- **Interface tests.** They create a real `QQmlEngine` with a synthetic
  `Workspace` (see the fixtures in `tests/test_ui_*.py`): they walk
  `childItems()`, click with `QTest.mouseClick`, evaluate QML expressions with
  `QQmlExpression` and verify that the Qt log contains no binding loops,
  `ReferenceError` or `TypeError`.
- **Pinned `objectName`s and geometries.** They are pinned on purpose. The
  `ComboBox` counters in `tests/test_ui_contracts.py` (39 combos, 156
  measurements) and in `tests/test_ui_workspace.py` (45) change every time you
  add a `ComboBox`: update them in the same change.
- **Offscreen rendering.** To look at a layout, create the engine with the
  synthetic workspace, resize the window and save `window.grabWindow()`; the UI
  test fixtures show how. The screenshots in `docs/images/` are produced this
  way, from fixture data only, by `scripts/render_doc_screenshots.py`:
  regenerate them when the interface changes and update their checksums in
  `scripts/check_public_tree.py`.
- **Service tests.** They start a real `Service` on a temporary profile with a
  mock provider (`backend_factory=`) and call the IPC methods directly.
- **Backend tests.** They use mock SDKs or HTTP transports; nothing reaches a
  provider.
- **No network beyond this computer.** `tests/conftest.py`, before loading
  Kira, refuses in the test process every connection and name lookup that is
  not `127.0.0.1`, `::1` or `localhost` (`.invalid` names never resolve). Each
  refused attempt is written down with the test that made it and at the end
  of the session the suite fails with the list: a replacement that does not
  take becomes a visible error. Replace the name the code really uses: the
  network functions of releases, the ping and the reports are always called
  as `kira.ui.releases.<name>`, with no copies in other modules. On Linux, for
  the whole suite, a network where only the loopback interface exists
  (`unshare -rn`) helps too.
- **`KIRA_NETWORK=local`.** `conftest.py` always sets it, whatever the shell
  says, so child processes (the service, `kira` in a terminal) get it too.
  With this value Kira's client for releases, the ping and the reports
  (`releases.http_client()`, the only place that reads it) refuses every host
  that is not this computer, and the window's ping, the automatic update check
  and the terminal's daily notice do not start. A test of those removes the
  variable and uses a server on `127.0.0.1`. `conftest.py` also sets
  `KIRA_CLOUD_PORTAL_URL` and `KIRA_CLOUD_GATEWAY_URL` to a closed local port,
  also when the shell names another host: only a loopback address you chose (a
  local server) is kept. Tests that check the built-in addresses remove them.
  In child processes the clients of external providers do not read
  `KIRA_NETWORK`: a test that turns a provider on in a child service must
  point it at a server on `127.0.0.1`, and on Linux `unshare -rn` covers these
  too.

### Live verification scripts

The `scripts/live_*.py` scripts (Ollama, Codex, assistant, Teams, continuity,
direct context, questions, workbench…) exercise a **real** provider. They are
not part of the suite: they consume your account's resources, may perform
authorized work and must be run only with a throwaway profile under `build/`
(for example `KIRA_HOME=$PWD/build/live-state`). They write their reports to
`build/`, which is ignored by Git: **do not commit the reports**, they may
contain account identifiers and personal paths.

`scripts/request_bench.py` is instead a free test bench: it runs demonstrative
conversations in a throwaway service with stand-in Kira Cloud, Google Cloud,
Ollama and OpenRouter with your own key providers, and shows the estimated make-up of the
requests, how the input grows with the chat and with tool rounds and how much of
each request stays identical to the previous one, between two messages and
between two rounds. It writes to `build/request-bench/`.

`scripts/bench_local.py` instead measures a real local model server, Ollama
(`--server ollama`) or an OpenAI-compatible one such as llama-server
(`--server openai`), with requests like Kira's: time to the first token, reading
and writing speed, load time, peak VRAM (`nvidia-smi`) and RAM of the server
processes. The scenarios range from a short message to Kira's real instructions
and tools (with the share of valid tool calls), long prompts, the prefix cache
and three short agentic tasks on a test project. It writes a JSON report and a
Markdown table to `build/bench-local/` (or `--output`); `--compare A.json
B.json` compares two runs and `--preflight` checks which measurements are
available without contacting the server. It uses the standard library; the
scenarios with Kira's request import `src/kira`. When the server listens on
Windows and you work from WSL, run it with the installed app's Windows Python,
passing paths through `wslpath -w` (the command is in the script's header).

With `--server kira-local --model <Ollama model>` the bench measures Kira Local
as the app would run it (`scripts/bench_kira_local.py`): it picks and installs
the engine with the app's installer, links the model with hard links, computes
Kira Tune's plan for `--num-ctx` (by default the Modelfile's `num_ctx`), starts
llama-server through the supervisor and stops it at the end. The engine goes
into the Kira profile, where the app finds it (the CUDA archives are downloaded
once): an engine already installed is verified and used without writing to it,
and a download starts only when no llama-server started from the profile is
running; the bench never writes `tune.json` and keeps llama-server's log next to
the report. `--n-cpu-moe`, `--ubatch-size`, `--projector plan|gpu|ram|off` (by
default where the plan puts it), `--threads` and `--mtp` change the plan by hand;
`--plan-only` prints the plan, with the projector's real place, and whether it
may start, installing and starting nothing. A plan that says "do
not start" is never forced, and the start is refused while Ollama keeps a model
loaded. The report puts the plan's estimates beside what llama-server logs
(`--log-verbosity 4`: weight, KV-cache and compute buffers per device, layers on
the GPU, the indexer cache, MTP tensors left out, the projector's place and
buffer, the `--fit` projection) and beside the measured VRAM and RAM peaks, with
the driver's overhead (VRAM increase minus the logged buffers) and the VRAM left
free at the peak. For llama-server it also records the private RAM
(`PrivateWorkingSetSize` on Windows, `RssAnon` on Linux) and the commit
(`PrivateUsage` on Windows, VRAM included), right after loading and at the peak,
next to the system's commit: the table compares them with the estimated private
RAM and commit, without and with prompt cache and checkpoints. They calibrate
the constants at the top of `plan.py`. `--compare` still works between Ollama
and Kira Local and reports the median ratio of the writing speed. Recent Ollama versions run models through
their own `llama-server.exe`: the bench counts it among Ollama's processes and
tells it apart from Kira Local by its path.

`src/kira/local_engine/` holds the pieces of the local engine based on
llama-server (llama.cpp). `builds.py` pins the llama.cpp build with the address,
size and SHA-256 of every archive; to change it, update every entry together,
taking the SHA-256 values from the `digest` field of the assets in GitHub's API,
and check in the tag's source that the architecture of the intended models and
the `LLAMA_API_KEY` variable are still there. `hardware.py` chooses the archive
(CUDA, Vulkan or CPU), `install.py` downloads it into the profile and extracts
it safely, `supervisor.py` starts and stops llama-server, `gguf.py` reads only
the header of GGUF files and `ollama_models.py` hard-links the models Ollama has
already downloaded. The tests use a stand-in llama-server
(`tests/fixtures/fake_llama_server.py`) and stand-in archives served locally.
`scripts/local_engine_live.py` is instead a light live check, outside the
automated tests: `linux` installs the Linux CPU build into a disposable profile
and starts llama-server with a tiny GGUF model, while `windows-job`, run with
the Windows Python, only checks the Job Object with stand-in child processes.

Kira Tune decides how to split a model between GPU and RAM before llama-server
starts, without reading the weights. `machine.py` measures total and free VRAM,
total and available RAM, the commit limit and the commit in use, physical cores
and the disk type (one `nvidia-smi` query, `/proc` and `/sys` files, Win32 calls
and the registry; never PowerShell). On Windows the commit limit comes from
`GlobalMemoryStatusEx`, and the registry's `PagingFiles` says whether Windows
may enlarge the page file; on Linux it is read from `/proc/meminfo` only with
`vm.overcommit_memory = 2`, the only mode in which the kernel enforces it. `plan.py` reads
the tensor sizes from the GGUF header and splits the weights per layer into
experts and the rest; the q8_0 KV cache is counted only for the layers that keep
one (when in doubt, everything is counted). Only the layers the engine loads are
counted: the MTP head (the last `nextn_predict_layers` blocks, `blk.N.nextn.*`
tensors) is ignored by llama.cpp and takes neither VRAM nor KV cache. The VRAM
estimate adds the weights on the GPU, the KV cache, the compute buffer, the
projector and the driver's overhead (`DRIVER_OVERHEAD`); it must stay below the
free VRAM at start minus 1 GiB (`DESKTOP_MARGIN`) for the desktop, the browser
and Kira's window. When the free VRAM cannot be read, the plan assumes 1 GiB
already in use (`VRAM_IN_USE_UNKNOWN`). The space left takes as many expert
layers as possible (`--n-cpu-moe` keeps the others in RAM). If it does not fit,
the context steps down to 32K. The micro-batch is 1024 when that keeps the
context and costs at most two expert layers against 512, else 512. Look-up tables such as
`per_layer_token_embd` stay in RAM through `--override-tensor`. Weights in RAM are
mapped from the files: the plan counts as resident the allocated memory (KV and
buffers in RAM, projector) and the weights read at every token (experts, layers,
output), not the tables read by rows (`COLD_RAM_PARTS`: look-up tables and the
input embedding). If the available RAM cannot hold the resident part plus the
reserve (the larger of 4 GB and 15%), the plan says "do not start" and proposes
alternatives; if only the tables do not fit, it warns with
`lookup_tables_from_disk`. The resident part also counts what grows with use, at
its largest size, and the engine's own memory (`ENGINE_RAM`). A context
checkpoint (`--ctx-checkpoints`) is the recurrent state plus the KV cache of the
sliding windows (`checkpoint_bytes`); as many are kept as fit in
`CHECKPOINTS_BUDGET` (1 GiB), between 4 and 32. The prompt cache
(`--cache-ram`) takes the RAM left above the reserve, and the commit left above
its reserve, minus one entry of the whole context (`cache_entry_bytes`: KV
cache, recurrent state and checkpoints), which llama-server allocates before it
drops old entries; at most 8 GiB in steps of 256 MiB, 0 when it cannot hold one
entry, because llama-server would keep the last one beyond the limit anyway.
llama-server's commit is the VRAM without the driver's overhead (Windows only),
plus the private RAM, plus what the engine reserves without using it
(`ENGINE_COMMIT`); mapped weights do not count. When, with its reserve
(`COMMIT_RESERVE`), it exceeds the available commit, the plan warns
(`commit_page_file_grows` when Windows manages the page file or may enlarge it
enough, `commit_over_limit` when that is unknown) or says "do not start"
(`commit_insufficient`, with `page_file_larger` and `free_commit` among the
alternatives). Warnings and reasons are stable codes: the interface writes the
text. `launch.py` (`launch_for`)
chooses the context, asks for the plan with the hardware measured while Kira's
llama-server is stopped and applies the configuration Kira Tune remembered when
it still passes the RAM and commit checks; `ModelLaunch` carries the
micro-batch, the batch, the projector's place, `--cache-ram`,
`--ctx-checkpoints` and `--fit off`. `tune.py` prepares 3-4
configurations near the plan, measures them with `trial.py` and remembers the
fastest in `local-engine/tune.json` per model, computer, build and context (the
configurations it tries never exceed the plan's usable VRAM: `TUNE_SLACK` is
0); it
changes configuration only when another one writes more than 3% faster, or
writes as fast and reads more than 3% faster.
`trial.py` starts llama-server with each configuration, sends one fixed request
(about 900 tokens to read, 128 to write), reads the speeds from the server's
`timings` and stops it; its log goes to `kira-tune.log`. The trial starts from
Settings ("Optimize for this PC") through `backends/kira_local.py`. The
estimate constants (driver overhead, margin, compute buffer) are calibrated on
llama-server's logs and must be checked again with real measurements when the
build changes: they are at the top of `plan.py`, with the table of the measured
points. `tests/test_local_engine_calibration.py` recomputes the measured runs
from the model's real header (`tests/fixtures/qwen4-35b-iq2s-header.json`, only
tensor names, shapes and types): the estimate must stay above the logged buffers
plus the measured overhead and exceed them by at most 6%. The same file checks
the checkpoints and the prompt cache entries against the log, the private RAM
estimated after loading against the measured one (1.0 to 1.3 times) and the
estimated commit against the measured one (1.0 to 1.15 times).

`backends/local_progress.py` handles the long answers of local models (Ollama,
Kira Local and the OpenAI-compatible endpoint on this computer or a private
network): it watches the connection's silence, including the headers that
local servers send with the first token, emits the `local_progress` events and
builds the `LOCAL_MODEL_SILENT` and `LOCAL_OUTPUT_CAP` outcomes. The texts for
the user are in `ui/local_runs.py`. Tests shorten the minute through
`local_progress.MINUTE`.

`scripts/installed_smoke.py` instead runs inside a throwaway container with the
package installed, without a checkout and with synthetic data; `check_deb.py`
uses it.

## Adding a provider

1. **Adapter.** Implement `src/kira/backends/<name>.py` with `discover()`,
   `run(ctx)` and `close()`. Emit `message.delta` / `message.completed`,
   `tool.started` / `tool.completed`, `usage` and `session.updated` through
   `ctx.emit`. `claude_code.py` is a compact example of an adapter that
   observes the provider's native tools and offers Kira's through an internal
   MCP server; `ollama.py` shows the tool loop managed by Kira.
2. **Registration in the service.** Add it to the `_backend()` factory in
   `service/server.py`, to the account check in `prepare_provider()` if it has
   an account, and to `service/provider_routing.py` (`BACKENDS` and the allowed
   settings in `_OWN_SETTINGS`): the providers accepted by `session.create` and
   by the `backend.*` methods derive from it. Then decide the shared
   capabilities in the sets of `domain/providers.py`: `IN_PROCESS_BACKENDS`
   (HTTP inference inside the service, with no provider process),
   `WEB_BACKENDS` (Kira's browser and Computer) and `TEAM_BACKENDS` (Teams and
   delegation from the chat). The other capabilities have their own allowlists
   in `service/assistant.py` (assistant tools), `conversation_controls.py`
   (guidance), `project_tools.py`, `research.py`, `knowledge.py`,
   `autonomous_goals.py`, `reasoning_summaries.py`, `attachment_inputs.py`
   (images) and `tool_policy.py`. Leaving the provider
   out of a set is a legitimate choice, not an oversight, but it must be
   consistent with the capability table in [Providers](PROVIDERS.md). The
   exception is `DOCTOR_BACKENDS` in `cli.py`: `doctor` queries every provider
   and a test compares it with `BACKENDS`.
3. **Interface.** Expose it in `ui/controller.py` (`setBackend`, labels,
   capabilities), in the shared labels of `qml/KFormat.qml` (`providerLabel`),
   in the models page and in the composer popover in `qml/Main.qml`, in the
   provider switch dialog (`ProviderSwitchDialog.qml` and
   `ui/provider_switch.py`) and in the translation catalogs.
4. **Documentation.** Describe connection, tools, context and limits in
   `docs/it/PROVIDER.md` and update the translation in `docs/en/`. If the
   provider is an experimental integration, say so with that word, once.

## Adding interface text or a preference

- Mark strings with `qsTr()` (QML) or `tr()` (Python) and add the English
  translation in `src/kira/ui/translations/en/*.json`.
  `check_translations.py` fails on missing entries, on entries the source does
  not use and on conflicts between catalogs.
- Interface preferences live in `ui/preferences.py` (`DEFAULTS` plus the
  validation in `valid_preference`) and are exposed as properties and slots of
  `Workspace`; they never call the IPC. They are saved atomically in `ui.json`.
- User, provider and tool text stays literal: it does not go through the
  catalogs and is never formatted a second time.

## Adding a language

All language data lives in `src/kira/ui/translations/`:

- `languages.json`: registry of the language codes and the native names shown
  in the selector.
- `it/qt.json`: Italian labels of the standard Qt buttons; the rest of the
  Italian text is in the source, because Italian is the source language.
- `en/core.json`, `en/qml.json`, `en/python.json` and the other `en/*.json`
  files: English translations grouped by ownership. Each file is a flat JSON
  object mapping the source text to the translation.

The catalogs are package data, not downloaded content or executable templates.
The loader validates codes, shape, size limits per entry, per file and in
total, and conflicting duplicates. An unsupported preference falls back to
Italian; a missing entry falls back to the source text.

At startup the GUI compiles the validated messages with `lrelease`, the only
executable used, taken from the pinned PySide6 distribution, and loads native
Qt catalogs. The generated QM files live in a private content-addressed cache
whose key includes the source messages, the QML contexts and the Qt version;
reuse verifies integrity and publication is atomic. No binary catalog is
committed.

To add a language:

1. Add the code and native name to `languages.json`, keeping Italian.
2. Create the language folder using the complete keys of the English catalogs
   as the message inventory and translate the JSON files. Keep the Python
   `{name}` and Qt `%1` placeholders and the extensions in file filters intact.
   Translate the standard Qt button labels too.
3. Run `python3 scripts/check_translations.py`: it checks coverage of the
   marked messages, conflicting duplicates, placeholders and entries the source
   does not use. Labels generated from static tables also need catalog entries.
4. Run the localization and interface tests and verify layouts at the
   supported sizes, font fallback, text direction where needed, persistence of
   the choice, literal user data and every dialog in the new language.

A registered catalog appears in the selector without touching any logic; the
review of translation and layout remains the responsibility of whoever adds the
language.

## Building the packages

```sh
python3 scripts/build_deb.py                      # Ubuntu 24.04 (noble), host Python 3.12
python3 scripts/check_deb.py --target noble
python3 scripts/build_deb.py --target resolute    # Ubuntu 26.04, Python 3.14 in a container
python3 scripts/check_deb.py --target resolute
python3 scripts/build_windows.py --package        # Windows 10/11 (64-bit), .exe installer
```

The noble build requires `/usr/bin/python3` 3.12 and `dpkg-deb` on the host;
resolute uses the separate recipe in `packaging/resolute/` (Dockerfile, build
requirements lock); the Windows installer uses NSIS 3 (`nsis` on Ubuntu), `uv`
and a host Python 3.12 to precompile the modules. The `check_deb.py` checks run in throwaway containers,
launch the application from outside the checkout and exercise the package
lifecycle and data preservation. Docker is needed for these checks and for the
resolute build, not for using Kira. Outputs go to `dist/`
(`kira-desktop_<version>_amd64.deb`, `kira-desktop_<version>_windows_amd64_setup.exe` and `SHA256SUMS`) and `dist/resolute/`.

What the package contains:

- the **immutable** Python dependencies under `/opt/kira-desktop/lib/`,
  installed from the `packaging/requirements.lock.txt` lock without privileged
  `pip`;
- a launcher that uses the system Python and prepends that folder to the import
  path, installed as `/usr/bin/kira-desktop` and under the short name
  `/usr/bin/kira`;
- the systemd user unit, the `.desktop` file and Kira's icon in the `hicolor`
  theme (`/usr/share/icons/hicolor/<N>x<N>/apps/kira-desktop.png`, 16 to 512
  pixels) and in `/usr/share/pixmaps/kira-desktop.png`;
- in `/usr/share/doc/kira-desktop/`: Kira's licence (`copyright`), the
  third-party licences in `licenses/` (Qt and the DeepSeek Web WebAssembly
  module), `dependencies.json` with the name, version and licence of every
  bundled dependency, the requirements lock and the documentation (README,
  `docs/` and the community documents) with the repository layout, so relative
  links keep working;
- the declared native dependencies, including `xvfb` and `libxtst6` for the
  isolated browser.

The package does **not** contain model weights, Codex binaries or credentials,
Chromium (the user downloads it with `kira-desktop browser-install`) or the
Claude Code extra. Keep the two targets separate: their ABI outputs are not
interchangeable. After changing a dependency, rebuild and recheck both
artifacts; to identify a package compare its SHA256 and its Python/QML/asset
content with the source, not just the file name.

The Windows installer is an NSIS project (`packaging/windows/kira-desktop.nsi`,
with the images and the icon next to it) and contains everything it installs:
the source; in `runtime\` the python-build-standalone CPython of the version
pinned in `scripts/build_windows.py` (archive accepted only with the SHA-256
digest written there, without Tk, tests and pip) with the `win_amd64` wheels of
`requirements.lock.txt`, exported from `uv.lock` as for the `.deb` and
installed at build time with `--require-hashes --only-binary :all:`, so with no
extras and no Claude Code; `KiraDesktop.exe`, a copy of `pythonw.exe` to which
the build adds an icon and version information; `uv.exe` of the pinned version,
only for the manual Claude Code procedure. Nothing is downloaded and no shell
runs during the installation: the installer runs only the bundled Python, with
`packaging/windows/kira_setup.py`, to stop the service and record the choice of
the privacy page. An update unpacks program and Python next to the installed
ones and swaps them only after Kira has stopped, so the libraries always follow
the new version's lock. `tests/test_windows_installer_bootstrap.py` fails if
downloads, PowerShell or `.vbs` scripts come back into the project, or if the
uninstaller, the privacy page or another wizard page goes missing. Authenticode
signing follows the [code signing policy](../../CODE_SIGNING_POLICY.md).

The package's reproducible timestamps rely on the content-keyed QML cache: a
new package must never reactivate an old cache, explicit cache overrides must
be respected and temporary environment variables must be restored after the
first load. An upgrade is not fixed by clearing unrelated caches or data.

## Publishing a version

1. On the `dev/<version>` line update the version in `pyproject.toml` and in
   `src/kira/__init__.py`, then run `uv lock` (it only changes the project
   line) and update the version placeholder in
   `.github/ISSUE_TEMPLATE/bug_report.yml`.
2. Run all the [checks](#checks), regenerate the screenshots if the interface
   changed, build and check both packages as described above, then move `main`
   to the same commit.
3. In **Actions → Release packages → Run workflow**, choose `main`. The
   `.github/workflows/release.yml` workflow builds the packages with the
   same scripts and checks them with `check_deb.py` in containers; you can also
   run it from `dev/<version>` to try the build and checks without publishing
   anything. Only on `main` does a second job, the only one with write access,
   attach them to a **draft** release `v<version>` under stable names
   (`kira-desktop_ubuntu24.04_amd64.deb`, `kira-desktop_ubuntu26.04_amd64.deb`,
   `kira-desktop_windows_amd64_setup.exe`)
   together with `SHA256SUMS` and its signature `SHA256SUMS.sig` (see
   [Release signing](#release-signing)). The draft's notes start from
   `.github/release-notes.md` and link the documentation of the built commit,
   so the links already work in the draft; if the draft already exists, the
   workflow only refreshes its commit and files and leaves the notes
   untouched.
4. Review the draft, complete the notes and publish it: publishing creates the
   tag. The workflow refuses to replace the files of an already published
   version, so any later fix requires a new version.
5. Keep an exact copy of the published version as `release/<version>`.

The stable names keep the `releases/latest/download/...` links used in the
README and in [Installation](INSTALLATION.md#installing-from-the-package) valid,
as well as updating from Kira, which looks for the packages under those names in
the latest release.

### Release signing

Updating from Kira installs a package only when `SHA256SUMS.sig` verifies
`SHA256SUMS` with the Ed25519 public key built into `src/kira/ui/updates.py`;
`packaging/release-signing-key.pub.pem` holds the same key and a test checks
that they match. The publish job signs `SHA256SUMS` with the repository secret
`KIRA_RELEASE_SIGNING_KEY` (the Ed25519 private key in PEM format) through
`openssl pkeyutl -sign -rawin`, verifies the signature with
`packaging/release-signing-key.pub.pem` and attaches `SHA256SUMS.sig` to the
draft. Without the secret the job stops: an unsigned release is not published.

To try an update without GitHub, `KIRA_UPDATE_RELEASE_URL` points Kira at
another address with the same JSON format as `releases/latest`, for example a
local server in a test container. The signature stays mandatory and is always
verified with the built-in key.

To create a key pair, from the root of the checkout and with the private key in
a private folder outside it:

```sh
(umask 077 && openssl genpkey -algorithm ed25519 -out <private folder>/release-signing-key.pem)
openssl pkey -in <private folder>/release-signing-key.pem -pubout -out packaging/release-signing-key.pub.pem
```

Copy the content of the private key into the
`KIRA_RELEASE_SIGNING_KEY` secret (**Settings → Secrets and variables →
Actions**) and keep a private backup of it: it never goes into the repository. A
new public key must also be copied into `RELEASE_PUBLIC_KEY` in
`src/kira/ui/updates.py`.

Existing installations know only the key built into their version. To replace
the key, first publish a version that contains the new public key but is still
signed with the old one; only the later versions can be signed with the new
key. In the intermediate version the old public key stays in
`packaging/release-signing-key.previous.pub.pem` and the secret still holds the
old private key: the job accepts a signature that verifies with either public
key. Once it is published, replace the secret with the new private key and
remove the old public key file. Kira
always asks for the latest release: an installation that has not
received the intermediate version before the one signed with the new key
refuses it and must be updated with the
[manual procedure](INSTALLATION.md#manual-procedure).

## Customizing the interface

The mascot is `src/kira/ui/assets/kira-mascot.png` (PNG with transparency):
it is Kira's picture inside the app (loading, avatar, provider choice). The
application icon is `src/kira/ui/assets/kira-icon.png`, 512×512 with
transparent rounded corners; `src/kira/ui/icon.py` draws every size from it the
same way for the window, for Windows and for Linux: it halves the picture while
it can, scales smoothly only in the last step and gives the outlines of the
sizes up to 96 pixels a light contrast. The same PNG always gives the same
bytes. `uv run python scripts/render_installer_images.py` rewrites from the
icon `packaging/windows/kira.ico` (15 sizes from 16 to 256 pixels, PNG frames)
and the `hicolor` theme icons in `packaging/icons/hicolor/` (16 to 256 pixels;
the 512-pixel one is the picture itself); the generated files are in the
repository, so the package builds need no image library. The theme, presets, colours and fonts the user can change are described in
[Appearance and language](APPEARANCE_AND_LANGUAGE.md); window decorations
remain the window manager's.

The shared QML components define buttons, the composer, menus, scroll bars and
dialogs; the Python models and controllers provide bounded data and commands.
The work areas use `KiraPanel` and `KiraPanelHost` for panels, `ToolReceipt`
for tool receipts, `KButton` (with optional discreet selection), `KIcon`,
`KComboBox`, `KScrollBar` and `KToolTip`. The style reads the appearance
palette in `ui/appearance.py`; these files must stay in the wheel and in the
native packages.

When you touch a shared control, preserve:

- text selection and copying, including in receipts and code blocks;
- keyboard focus and the navigation order;
- font scaling and high resolution;
- the layouts in small windows and with the browser docked alongside;
- a stable scroll position during streaming;
- literal external text: only the assistant's Markdown renderer interprets
  formatting.

Check the control's real implicit sizes and the contrast of popups in the
light, dark and custom themes. The content-keyed QML cache guarantees that the
change is loaded even in a package with fixed timestamps.

## Output to a console, a pipe and a file

The rule lives in `kira.console`, called at the start of every command
(`kira.cli.main`): no character makes Kira fail.

- In a pipe or a file Kira writes and reads UTF-8, whatever the system's
  encoding (cp1252 on many Windows machines). The launchers use `python -I`,
  which ignores `PYTHONUTF8` and `PYTHONIOENCODING`: that is why the code does
  it.
- On a console the console's encoding stays; a character it has not got becomes
  «?».
- JSON in a pipe or a file (`-p --json`, `rpc`, `doctor`, errors) is plain
  ASCII (`ensure_ascii`); on the console it keeps its letters.
- On Windows colors need `ENABLE_VIRTUAL_TERMINAL_PROCESSING`: Kira turns it on
  with `SetConsoleMode`; if the console refuses, Kira Terminal writes no colors.
- Text files are always opened with an explicit `encoding=`.
- The installed launchers (`packaging/launcher.py`, `launch_kira.pyw`) set
  `sys.dont_write_bytecode = True` before importing Kira: no `__pycache__` in
  the program's folder.

## Source/profile discipline

Source code and user data have separate lifecycles. Persistent profiles live
outside the checkout, in the standard XDG paths or in an explicitly chosen
absolute `KIRA_HOME`. Credentials, chats, backups, local reports, screenshots
of personal sessions and paths with real user names do not enter the
repository: `check_public_tree.py` intercepts some of them, the rest is the
responsibility of review. `KIRA_HOME` does not isolate Codex credentials or the
quotas of a shared account: that is why tests use mock providers and isolated
profiles by default.

## Branches and commits

- `main` holds the latest published version, a single reviewed snapshot per
  release, and is the only branch of the public repository: open pull requests
  against `main`.
- The maintainer develops the next version on a `dev/<version>` branch and keeps
  exact copies of the published versions as `release/<version>`; these branches
  are not published.

Commit messages follow the form `type(scope): summary`, for example
`fix(ollama): report stream inactivity as a timeout` or
`docs(guide): describe sidebar modes`. Types: `feat`, `fix`, `docs`, `test`,
`refactor`, `security`, `ci`, `i18n`, `style`, `chore`. Code, comments and
commits are in English; the source documentation is in `docs/it/`.

## What a pull request must contain

1. The description of the behaviour change and of the document it touches.
2. The list of checks run; if you did a verification with a real provider, say
   so and state its scope, without attaching the report.
3. A test that would fail without the change.
4. The documentation update in `docs/it/` for every change visible to the user
   or relevant to developers, and of the corresponding translation in
   `docs/en/`.
5. The catalog entries for every new interface string and, if you added a
   `ComboBox`, the updated counters in the tests.

For security issues follow [SECURITY.md](../../SECURITY.md) instead of
opening a public issue; the community rules are in the
[Code of conduct](../../CODE_OF_CONDUCT.md).
