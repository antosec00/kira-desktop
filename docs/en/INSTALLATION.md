# Installation, data, backup and upgrade

*[Leggi in italiano](../it/INSTALLAZIONE.md)*

This guide explains how to install Kira Desktop on Ubuntu and on Windows 10/11,
from the package or from source, where your data ends up, how to make a full
backup of it and how to upgrade or roll back to a previous version without
losing anything. It is meant for people who use Kira and for those who
administer the installation; the everyday use of the app is described in the
[User guide](USER_GUIDE.md).

## Installing with one command

The quickest way. On **Ubuntu 24.04 and 26.04** (also in WSL2), in a terminal:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh
```

Without `curl`, `wget -qO- https://kiradesktop.com/install.sh | sh` works too.

On **Windows 10 and 11** (64-bit), in PowerShell:

```powershell
irm https://kiradesktop.com/install.ps1 | iex
```

If on a Windows 10 without updates the command gives a connection error,
PowerShell is not offering TLS 1.2: this line turns it on for the open
PowerShell window, and only for it, before the command:

```powershell
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'; irm https://kiradesktop.com/install.ps1 | iex
```

When there is a terminal and Kira is not installed, the command asks which
edition to install: **Kira Terminal** (the terminal only, the default) or **Kira
Desktop** (the window and the terminal). Then it downloads the release's
package, verifies it and installs it; at the end a box recalls `kira`,
`kira update` and `kira --help` (with Kira Desktop also `kira-desktop`).

The options skip the question:

| Ubuntu | Windows | What it does |
| --- | --- | --- |
| `--terminal` | `-Terminal` | Installs Kira Terminal |
| `--desktop` | `-Desktop` | Installs Kira Desktop |
| `--yes` | `-Yes` | Answers yes to the questions (for example whether to replace Kira Desktop with Kira Terminal); never skips the verification |
| `--help` | `-Help` | Shows the help |

On Ubuntu the options go after `sh -s --`; on Windows you pass them like this:

```sh
curl -fsSL https://kiradesktop.com/install.sh | sh -s -- --desktop
```

```powershell
& ([scriptblock]::Create((irm https://kiradesktop.com/install.ps1))) -Desktop
```

What it does, in short:

- **It checks before downloading**: the system (Ubuntu 24.04 or 26.04 on x86_64,
  64-bit Windows 10 or 11) and, on Ubuntu, `openssl` (needed for the
  verification: if it is missing the command stops and says how to install it)
  and `sudo` (as root it uses `apt` directly).
- **It downloads from the GitHub release** the files of its own version:
  `kiradesktop.com/install.sh` and `install.ps1` lead to the scripts of the
  latest release, and each script downloads the packages of the release it
  belongs to.
- **It verifies**: on Ubuntu the Ed25519 signature of `SHA256SUMS` with Kira's
  key written in the script, and the package's SHA-256 checksum; on Windows the
  installer's SHA-256 checksum, written in the script when the release is built.
  If anything does not match it installs nothing and deletes the downloaded files.
- **Installation.** On Ubuntu the installer copies the package to private
  administrative storage, verifies the signed checksum there and hands that
  copy to APT. For a normal update APT preserves installed packages. On
  Windows the installer runs silently (`/S`) under your account and installs
  to `$env:LOCALAPPDATA\Programs\Kira Terminal` or `…\Kira Desktop`.
  A Ctrl+C while `apt` works does not stop it halfway: the
  command waits for `apt` to finish and then says how it went.
- **With Kira already installed** it keeps your edition: if it is up to date it
  says so and changes nothing, otherwise it updates it. In a terminal, and without
  `--yes`/`-Yes`, it can pass to `kira update` when the installed updater
  supports the same verification. You are asked to confirm. Without a terminal
  (for example `ssh server 'curl … | sh'`), with
  `--yes`/`-Yes` or with an older version the command updates it itself, with the
  same verification and only with Kira closed. The same as root (also with
  `curl … | sudo sh`): then it stops the Kira service of whoever ran `sudo` as
  that person would, and stops if Kira is on for another user. It switches
  edition only with `--terminal`/`--desktop`, and asks before removing Kira
  Desktop. On Ubuntu, if the installed edition's command is missing and its
  service is still running, the script stops before invoking APT. Wait for
  work to finish, quit Kira and try again.
- **It sends no data**: it only downloads from GitHub. Kira Desktop, once
  installed, sends anonymous version statistics when it checks for updates (at
  start and every day), as when you install it by hand; turn them off in
  **Settings → Local data → Updates → Anonymous version statistics**.
- It writes in Italian when the system's language is Italian, otherwise in
  English; with `NO_COLOR` it uses no colours.

**Reading the script first.** The scripts are release files, listed in
`SHA256SUMS` and so signed like the packages. You can download and read them
before running them:
[`install.sh`](https://github.com/antosec00/kira-desktop/releases/latest/download/install.sh) and
[`install.ps1`](https://github.com/antosec00/kira-desktop/releases/latest/download/install.ps1).
On Ubuntu, in an empty folder:

```sh
cd "$(mktemp -d)"
curl -fsSLO https://github.com/antosec00/kira-desktop/releases/latest/download/install.sh
less install.sh
sh install.sh
```

To check the signature too, before `sh install.sh` download into the same folder
`SHA256SUMS`, its signature and Kira's public key, and verify:

```sh
curl -fsSL --remote-name-all https://github.com/antosec00/kira-desktop/releases/latest/download/{SHA256SUMS,SHA256SUMS.sig} https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
```

`openssl` must answer `Signature Verified Successfully` and `sha256sum`
`install.sh: OK`; otherwise do not run it.

On Windows, in PowerShell: download the script and `SHA256SUMS`, read the
script, check its checksum (it must equal the one on the `install.ps1` line of
`SHA256SUMS`, which `Select-String` shows) and run it as a file. Windows'
default execution policy does not let a downloaded script start:
`-ExecutionPolicy Bypass` holds only for that command.

```powershell
cd $env:TEMP
irm https://github.com/antosec00/kira-desktop/releases/latest/download/install.ps1 -OutFile install.ps1
irm https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS -OutFile SHA256SUMS
notepad install.ps1
(Get-FileHash install.ps1).Hash.ToLower()
Select-String -Path SHA256SUMS -Pattern ' install.ps1$'
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The options go after the file's name (`.\install.ps1 -Desktop`). Run as a file,
the script puts `kira` in new PowerShell windows, not in the one you ran it from:
at the end open a new PowerShell window. Once you have read it you can also use
the usual command, `irm … | iex`, which downloads the same file and leaves
`kira` in the open window too.

If you prefer to do everything by hand, the steps are in the sections below.

## Requirements and supported platforms

Kira Desktop is a 64-bit (amd64 / x64) desktop application natively available
both for **Ubuntu Linux** (`.deb` packages) and for **Windows 10 and 11**
(`.exe` installer):

| System | Python | File on the Releases page | Built from the checkout |
| --- | --- | --- | --- |
| Ubuntu 24.04 LTS (noble) | 3.12 (system) | `kira-desktop_ubuntu24.04_amd64.deb` | `dist/kira-desktop_<version>_amd64.deb` |
| Ubuntu 26.04 LTS (resolute) | 3.14 (system) | `kira-desktop_ubuntu26.04_amd64.deb` | `dist/resolute/kira-desktop_<version>_amd64.deb` |
| Windows 10 / 11 (64-bit, native) | 3.12 (private, included in the installer) | `kira-desktop_windows_amd64_setup.exe` | `dist/kira-desktop_<version>_windows_amd64_setup.exe` |

The two `.deb` packages contain the same application code and the same
Qt/PySide6 6.11.2 libraries, but each is bound to the Python interpreter of its
own system: **they are not interchangeable**. The package for Ubuntu 26.04
requires Python 3.14 and does not install on Ubuntu 24.04; the one for Ubuntu
24.04 requires Python 3.12. On Windows 10 and 11 the `.exe` installer carries a
private Python 3.12 with all the libraries and installs it under
`%LOCALAPPDATA%\Programs\Kira Desktop`, without requiring WSL, without
downloading anything and without touching any Python installations already
present on the system.

On Windows you can choose between [native installation](#native-installation-on-windows-10-and-11)
and running the Linux build inside [WSL2 with WSLg](#on-windows-with-wsl). On
Linux the reference desktop is KDE Plasma on Wayland; other desktop
environments work, but it is on Plasma/Wayland that the interface is checked
most carefully.

The AI providers are configured after installation, inside the app, as
described in [Providers](PROVIDERS.md).

## Installing from the package

Ready-made packages are attached to every version on the repository's
[Releases](https://github.com/antosec00/kira-desktop/releases) page, together with a `SHA256SUMS`
file with their checksums. Download the package for your system into an empty
folder, check its checksum and install it with `apt`, which resolves the
required system libraries on its own. For Ubuntu 24.04:

```sh
cd "$(mktemp -d)"
wget https://github.com/antosec00/kira-desktop/releases/latest/download/kira-desktop_ubuntu24.04_amd64.deb \
     https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install --no-remove ./kira-desktop_ubuntu24.04_amd64.deb
```

For Ubuntu 26.04 replace `ubuntu24.04` with `ubuntu26.04` in the `wget` and
`apt` lines. The `latest/download` links always point to the most recent
published version; earlier versions remain on the Releases page. `sha256sum`
must answer `OK`: if it reports an error, do not install the file; download it
again.

Every version also has `SHA256SUMS.sig`, the Ed25519 signature of `SHA256SUMS`
made with Kira's release key. To check that the checksums are the published
ones, download the signature and the repository's public key
`packaging/release-signing-key.pub.pem` into the same folder and verify the
signature before `sha256sum`:

```sh
wget https://github.com/antosec00/kira-desktop/releases/latest/download/SHA256SUMS.sig \
     https://raw.githubusercontent.com/antosec00/kira-desktop/main/packaging/release-signing-key.pub.pem
openssl pkeyutl -verify -pubin -inkey release-signing-key.pub.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum --check --ignore-missing SHA256SUMS
```

`openssl` must answer `Signature Verified Successfully`; otherwise do not
install anything. [Updating from Kira](#updating-from-kira) makes the same check
with the key built into the app.

The `./` prefix is required for `apt` to recognize a local file; with
`--no-remove`, `apt` stops instead of removing other packages. If `apt` warns
that the download is performed "unsandboxed as root" because the `_apt` user
cannot read the file, the warning is harmless: it only depends on the
permissions of the folder where you downloaded the package (the one created by
`mktemp -d` is readable only by you). If Kira is already installed, follow the
[upgrade procedure](#upgrading) instead.

If you built the package yourself (see
[Building the packages](#building-the-packages)), install the file produced in
the checkout:

```sh
sudo apt install --no-remove ./dist/kira-desktop_<version>_amd64.deb            # Ubuntu 24.04
sudo apt install --no-remove ./dist/resolute/kira-desktop_<version>_amd64.deb   # Ubuntu 26.04
```

After installation start Kira from the application menu or with
`kira-desktop`; `kira` opens Kira Terminal instead, Kira in the terminal.

The package installs the `/usr/bin/kira-desktop` command (the window) and
`/usr/bin/kira` (Kira Terminal), the application code with all its Python dependencies (Qt
included) in `/opt/kira-desktop/`, the **Kira Desktop** (the window) and
**Kira Terminal** (`kira` in a terminal) entries of the application
menu with their icon (in the `hicolor` theme, 16 to 512 pixels), the systemd
user service
`/usr/lib/systemd/user/kira-desktop.service` and, in
`/usr/share/doc/kira-desktop/`, the documentation with the same layout as the
repository (`README.md`, `docs/it/`, `docs/en/`, `docs/images/`), the licenses
and the list of dependencies.

The package is deliberately conservative. It does not run `pip` as root and
does not touch the system Python: all the libraries are inside
`/opt/kira-desktop/lib`. It does not download models or browser engines, does
not enable systemd `linger` for your user and does not modify Codex's
configuration or credentials, which remain the provider's property. Its
installation and removal scripts only remove the Python bytecode the package did
not install (for example the one written by a Kira 0.46 or earlier started as
root) and the folders left empty in `/opt`: installing, upgrading or removing the
package neither stops nor restarts the service and never deletes your data (see
[What remains after uninstalling](#what-remains-after-uninstalling)). For this
very reason, if Kira is already installed, upgrade or remove the package only
after stopping the service as in the [upgrade procedure](#upgrading): a service
left running stays on the previous code and the new interface reports it as a
different version.

## Native installation on Windows 10 and 11

On 64-bit Windows 10 and Windows 11 you can install and run Kira Desktop
directly on the system, without needing WSL:

1. Download `kira-desktop_windows_amd64_setup.exe` and `SHA256SUMS` from the
   [Releases](https://github.com/antosec00/kira-desktop/releases) page and
   verify the SHA-256 checksum in PowerShell:

   ```powershell
   (Get-FileHash .\kira-desktop_windows_amd64_setup.exe -Algorithm SHA256).Hash.ToLower()
   Get-Content .\SHA256SUMS
   ```

2. Run `kira-desktop_windows_amd64_setup.exe`. The wizard, in Italian or in
   English depending on the Windows language, has these pages:
   - **Welcome**, with the version you are installing; if Kira is already
     installed, the page says which version it updates;
   - **License**: Kira's MIT License and where to find the licenses of the
     third-party components;
   - **Privacy**: what stays on the computer and the **Send the installation
     count** checkbox. The checkbox starts from Kira's current
     setting (on for a new installation) and your choice becomes the
     **Anonymous version statistics** setting in
     **Settings → Local data → Updates**;
   - **Installation folder**: `%LOCALAPPDATA%\Programs\Kira Desktop` unless you
     choose another; the installation is for your user only and asks for no
     administrator rights. The folder path cannot exceed about 110
     characters, so that Kira's files stay within the Windows limit. On an
     update the page does not appear and the earlier folder is kept;
   - **Shortcuts**: on the Desktop and in the Start menu, each one optional;
   - **Installation**, with the progress bar;
   - **Finish**, with the **Start Kira Desktop** checkbox.

   Everything needed is inside the installer, which downloads nothing: Kira,
   its Python 3.12 (CPython from python-build-standalone at a pinned version)
   and the libraries listed with their digests in `requirements.lock.txt`. The
   build accepts Python and libraries only when they match the SHA-256 digests
   pinned in the repository. The installer is about 110 MB and the
   installation takes about 470 MB.
3. Launch **Kira Desktop** from the Start menu or the Desktop. The Start menu
   also has **Kira Terminal**, which opens Kira in the terminal: in Windows
   Terminal if it is installed, otherwise in a console. In a terminal opened
   after the installation the `kira` (Kira Terminal) and `kira-desktop` (the
   window) commands work too.

The installation folder contains:

| Path | Contents |
| --- | --- |
| `runtime\` | Kira's private Python with its libraries, laid out as a virtual environment. In `runtime\Scripts\`, `KiraDesktop.exe` is the program of Kira's window (`pythonw.exe` with Kira's name and icon). |
| `app\` | Kira's code. |
| `launch_kira.pyw`, `kira.cmd`, `kira-desktop.cmd`, `Kira Desktop (Console).cmd` | Starting the interface, the terminal commands (`kira.cmd` opens Kira Terminal, `kira-desktop.cmd` the window) and a start with a console for diagnostics. |
| `bin\` | Only `kira.cmd` and `kira-desktop.cmd`: the folder the installation adds to your `PATH`. |
| `tools\uv.exe` | `uv` at a pinned version: only the optional Claude Code procedure in [Providers](PROVIDERS.md#claude-code--personal-use-experimental) uses it. |
| `licenses\`, `requirements.lock.txt` | The licenses of the third-party components and the list of libraries with their digests. |
| `Uninstall Kira Desktop.exe` | The uninstaller. |

Kira's Python is private: it does not see the packages installed for your user
(`pip install --user`) or other Python environments on the system, and does not
change them.

**Installing without windows.** For scripts the installer accepts `/S`
(silent: default folder, Start menu shortcut), `/D=<folder>` (as the last
argument, without quotes) for another folder and `/TELEMETRY=off` or
`/TELEMETRY=on` for the choice of the **Privacy** page; without that option
Kira's setting stays as it is. `/VERYSILENT` and `/DIR=<folder>` are accepted
too. The exit code is 0 when the installation succeeded, 1 when it was
cancelled, 2 when it failed (for example because Kira is still running): the
installed version then stays as it was. For example, from PowerShell:

```powershell
Start-Process .\kira-desktop_windows_amd64_setup.exe -ArgumentList '/S','/TELEMETRY=off' -Wait
```

Compared with Ubuntu, this is what changes on the native Windows installation:

- **Terminal commands.** The installation adds the `bin\` folder to your
  user's `PATH` (only that entry, never the system `PATH`) and uninstalling
  removes it. In a Command Prompt, PowerShell or Windows Terminal opened
  **after** installing or updating, `kira` opens Kira Terminal in the current
  folder and `kira-desktop` opens the window, as on Ubuntu; both take the
  arguments described in this guide, for example `kira doctor`. A terminal
  that was already open does not find them until you open it again: if `kira`
  is not found, open a new terminal or check that Kira's `bin\` folder is in
  your user's `PATH`. The same commands are also in the installation folder:
  `& "$env:LOCALAPPDATA\Programs\Kira Desktop\kira.cmd" doctor` from
  PowerShell always works.
- **Service.** There is no systemd: the interface starts the service as a
  windowless background process, which keeps working after the window is
  closed. Its log is `%LOCALAPPDATA%\Kira\state\service.log` and it is
  stopped with `kira stop-service`.
- **Data.** The profile lives in `%LOCALAPPDATA%\Kira` (see
  [Where the data lives](#where-the-data-lives)); `KIRA_HOME` works on Windows
  too.
- **Isolated browser.** The Chromium engine is not in the installer: Kira
  downloads it the first time a chat opens the browser and keeps it only if its
  SHA-256 digest matches the one pinned in the code. It runs without a window:
  `browser-install` is not needed and the virtual screen used on Linux does not
  exist (see [Isolated browser](#isolated-browser)).
- **Agent commands.** With **Trusted host** commands have no write block at
  all, which exists on Linux only: see
  [Permissions and security](PERMISSIONS_AND_SECURITY.md#what-trusted-host-really-restricts).
- **Claude Code.** The installation does not include the library required by
  the **Claude Code · personal use** provider, which therefore stays
  unavailable. For your own use only, you can add it yourself with the Windows
  procedure in [Providers](PROVIDERS.md#claude-code--personal-use-experimental).
  Every Kira update installs its Python again with only the listed libraries:
  after an update, repeat the procedure.
- **Updating and removing.** See [Updating from Kira](#updating-from-kira) and
  [What remains after uninstalling](#what-remains-after-uninstalling). Kira
  appears in Windows **Settings → Apps → Installed apps** with its icon, version
  and the publisher "Kira Desktop".

If you work from source (on Windows or from WSL2 on Windows), you can also
build or update the local Windows installation directly with:

```sh
python3 scripts/build_windows.py
```

On native Windows the background service and all subprocesses (status probes,
Git, ripgrep, Codex and Claude Code) run without flashing console windows
(`CREATE_NO_WINDOW`).

## Kira Terminal alone

Kira Terminal is the same Kira in the terminal, with the `kira` command. Kira
Desktop already comprises it. If the terminal is all you need, for example on a
server, over SSH, in WSL or in a container, you can install **Kira Terminal
alone**: a smaller package, without the window and without graphical libraries.
It uses the same profile as Kira Desktop (see [Where the data lives](#where-the-data-lives)).

The two editions do not live together: installing one removes the other, and
projects, chats, settings and sign-ins stay where they are. **Before switching
edition, close Kira: the window and the terminals.**

### On Ubuntu

The packages are `kira-terminal_ubuntu24.04_amd64.deb` and
`kira-terminal_ubuntu26.04_amd64.deb`, on the same
[Releases](https://github.com/antosec00/kira-desktop/releases) page and in the
same signed `SHA256SUMS` as Kira Desktop. For Ubuntu 24.04, checking the
signature and the checksum:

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

`openssl` must answer `Signature Verified Successfully` and `sha256sum` `OK`;
otherwise install nothing. For Ubuntu 26.04 replace `ubuntu24.04` with
`ubuntu26.04`.

The `kira-terminal` package installs:

| Path | Contents |
| --- | --- |
| `/usr/bin/kira` | The Kira Terminal command (there is no `kira-desktop`). |
| `/opt/kira-terminal/` | Kira's code with its Python libraries, without PySide6, shiboken6 and playwright, and the `edition` file with the word `terminal`. |
| `/usr/share/applications/kira-terminal.desktop` | The **Kira Terminal** entry of the applications menu, if the system has one: it opens `kira` in a terminal. |
| `/usr/lib/systemd/user/kira-desktop.service` | The user service, with the same name in both editions: switching edition leaves one service. |
| `/usr/share/doc/kira-terminal/` | The documentation, the licenses of the components it contains and the list of dependencies. |

It depends only on Python 3, the system's base libraries (`libc6`, `libgcc-s1`,
`libstdc++6`, `zlib1g`) and `ca-certificates`. It recommends `bubblewrap`, which
confines the agent's commands where Landlock is not available, and suggests
`git`. It brings nothing graphical.

**Moving to the complete edition.** Download Kira Desktop, verify its signature and
checksum, and install it without `--no-remove`, which would stop the replacement:
`apt` asks before it removes Kira Terminal alone.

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

**Going back to Kira Terminal alone.** Install `kira-terminal` the same way, then
remove the graphical libraries that are no longer needed with
`sudo apt autoremove`:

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

**Removing Kira Terminal.** `sudo apt remove kira-terminal` removes the program
and the `/opt/kira-terminal` folder; your profile stays, as for Kira Desktop (see
[What remains after uninstalling](#what-remains-after-uninstalling)).

### On Windows 10 and 11

1. Download `kira-terminal_windows_amd64_setup.exe` and `SHA256SUMS` from the
   [Releases](https://github.com/antosec00/kira-desktop/releases) page and check
   the checksum in PowerShell:

   ```powershell
   (Get-FileHash .\kira-terminal_windows_amd64_setup.exe -Algorithm SHA256).Hash.ToLower()
   Get-Content .\SHA256SUMS
   ```

   The two values must match. To check the signature of `SHA256SUMS` too, use the
   `openssl` commands of the Ubuntu section, for example in WSL.
2. Run `kira-terminal_windows_amd64_setup.exe`. Its pages are those of Kira
   Desktop, without the Desktop shortcut: Kira Terminal has only its Start menu
   entry.

It installs in `%LOCALAPPDATA%\Programs\Kira Terminal`, for your user only and
without administrator rights. The folder holds the `edition` file with the word
`terminal`, the `bin\` folder with only `kira.cmd` (the only entry added to your
user's `PATH`) and the uninstaller `Uninstall Kira Terminal.exe`. The Start menu
has **Kira Terminal**, which opens Kira in Windows Terminal, if it is installed,
otherwise in a console. Kira's Python holds no PySide6, shiboken6 or playwright.

If Kira Desktop is already installed, the Kira Terminal installer says that Kira
Desktop already comprises it and asks whether to replace it with Kira Terminal
alone: the default answer is **No**, which changes nothing. When silent (`/S`) it
stops with exit code 3; with `/S /REPLACEDESKTOP` it replaces Kira Desktop. The
Kira Desktop installer, instead, removes Kira Terminal alone without asking: it
is the move to the complete edition. Either way the other edition is removed with
its own uninstaller, keeping your data.

Remove Kira Terminal from **Settings → Apps → Installed apps → Kira Terminal →
Uninstall**, or with `Uninstall Kira Terminal.exe`: the choices about the data
are the same as for Kira Desktop (`/S` keeps the data, `/S /PURGE` deletes it).

## On Windows with WSL

As an alternative to the native installation, on Windows you can use the
Linux version of Kira inside WSL2, in an Ubuntu distribution, which shows its
windows through WSLg. In this case the Ubuntu instructions apply, including the
write block on **Trusted host** commands when the WSL kernel offers Landlock.
WSLg is included in Windows 11 and, on Windows 10 (build 19044 or later), in
the version of WSL distributed through the Microsoft Store.

1. Open PowerShell as administrator. If WSL was already installed, first run
   `wsl --update`, which brings it to the latest version. Then install Ubuntu
   24.04 (needed only once; Windows may ask for a restart):

   ```powershell
   wsl --install -d Ubuntu-24.04
   ```

   On first start Ubuntu asks you to create a Linux user. Check with
   `wsl --list --verbose` that the distribution uses version 2 of WSL: WSLg does
   not work with version 1, and `wsl --set-version Ubuntu-24.04 2` converts it.
2. Open the Ubuntu 24.04 terminal from the Start menu and install the package
   for Ubuntu 24.04 as described in
   [Installing from the package](#installing-from-the-package).
3. Start Kira with `kira-desktop` from the Ubuntu terminal. With WSLg the **Kira
   Desktop** entry also appears in the Windows Start menu, where you can open it
   like any other application.

If `wsl --list --online` also lists Ubuntu 26.04, you can use that distribution
with the package for Ubuntu 26.04. Typical WSLg warnings and limits are
described in [Troubleshooting](#troubleshooting).

## Running from source with `uv`

If you want to use the latest version of the code or contribute to development,
you can run Kira directly from the checkout. You need
[`uv`](https://docs.astral.sh/uv/), which downloads the suitable Python
interpreter on its own and creates an isolated virtual environment in the
project folder.

```sh
git clone https://github.com/antosec00/kira-desktop.git
cd kira-desktop
uv sync --frozen
uv run kira-desktop
```

`uv sync --frozen` installs exactly the versions recorded in `uv.lock`, the
same as the packages. The **Claude Code · personal use** (experimental)
provider requires an additional dependency that is not included in the `.deb`
packages or in the Windows installer; from source you enable it with the
`claude-code` extra:

```sh
uv sync --frozen --extra claude-code
```

`uv` manages only the Python libraries. The system libraries that the `.deb`
package declares as dependencies must be installed separately: Qt's for the
window, Chromium's and those of the isolated browser's virtual display (`xvfb`,
`libxtst6`, `libxdamage1`). On an Ubuntu desktop many are already present; in
WSL or on a minimal installation install them all:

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

The `.deb` package installs them on its own through `apt`; from source you have
to take care of it yourself, otherwise the interface or the isolated browser
does not open.

All the commands in this guide also apply from source: replace `kira-desktop`
with `uv run kira-desktop` (or `uv run kira`), run from the root of the
checkout. A source checkout never uses the package's systemd unit: when needed,
it starts its own background service. Without `KIRA_HOME`, however, the
checkout and the package use the same profile and therefore a single service:
if the package's service is already running, the checkout connects to it or
reports a different version. To try the checkout's code next to an installation
in use, use a separate profile with `KIRA_HOME`.

Remember that from source the interface and the service load the checkout's
code: do not modify the files while Kira is in use; prepare the changes
separately and activate them with the [upgrade procedure](#upgrading).

## First launch and useful commands

Start Kira from the application menu or with `kira-desktop`; on native Windows from the **Kira Desktop**
shortcut. The interface looks for the Kira service (the process that owns the
database and talks to the providers): if it is not running, it starts it,
through systemd in the package installation or as a background process from
source, on native Windows or when you use a separate profile with
`KIRA_HOME`. The service keeps working even when you close the window, as long
as your user session stays open: Kira stays with its icon by the clock and
closes completely with **Quit Kira** (see the [User
guide](USER_GUIDE.md#kira-by-the-clock)). There is one window per profile:
a second start shows the one already open. `kira-desktop --background` starts
Kira with the window hidden, as starting with the computer does.

In a new profile every provider is off: at the first start Kira opens
**Welcome to Kira** to choose them (see the [User
guide](USER_GUIDE.md#choosing-providers-at-the-first-start)). A profile is new
only when it holds nothing of an earlier Kira: no chosen preferences, database,
chats, settings or keys. The Windows installer writes only the privacy page's
choice, which does not count. Any other file, or a file that cannot be read,
makes Kira treat the profile as upgraded: providers stay as they were and the
window does not appear. The decision is taken once and recorded in the service
settings (`provider_setup`). The same holds for a separate profile with
`KIRA_HOME`.

The folder from which you launch `kira-desktop` has no effect on the window: it
neither selects nor creates a project. Choose the project and the chat from the
interface. `kira` instead opens Kira Terminal on the project of the folder you
are in. After
a restart of the system or of WSL, start the app again: the service restarts
and the interrupted work is shown with its recorded state, without repeating
operations with an uncertain outcome.

These commands work from any folder. `kira` takes the same arguments as
`kira-desktop`, for example `kira doctor`; without arguments it opens Kira
Terminal instead of the window (see [User guide](USER_GUIDE.md#kira-terminal)).

| Command | What it does |
| --- | --- |
| `kira-desktop` | Opens the interface and, if needed, starts the service |
| `kira-desktop --version` | Shows the installed version |
| `kira-desktop diagnostics` | Prints a local report on the state of the installation, with private data filtered out; `--export` saves it as a JSON file in `diagnostics/` inside the data folder |
| `kira-desktop doctor` | Queries the service and reports the real state of the resources (including the command confinement available, in `resources.sandbox`) and of every provider; one that is off answers `PROVIDER_DISABLED` without being contacted, and an unavailable one does not hide the others |
| `kira-desktop service` | Runs the service in the foreground in the terminal, useful to see the logs while you try something |
| `kira-desktop stop-service` | Stops the running service, but only if it is idle, even when it belongs to another version of Kira; if no service is running it starts none and says so |
| `kira-desktop stop-service --update` | The same, but refused (`WINDOW_OPEN`) while Kira Desktop is open, as `kira update` is; the installation command uses it before it replaces Kira |
| `kira-desktop browser-install` | Downloads the Chromium engine of the isolated browser for the selected profile |
| `kira-desktop rpc database.backup` | Creates a consistent copy of the database and prints its path |

Other commands (`rpc project.list`, `rpc project.export`, `actions --project ID`,
`workspace ID --open`) are described in
[Permissions and security](PERMISSIONS_AND_SECURITY.md).

The commands that talk to the service (`doctor`, `diagnostics`, `stop-service`,
`rpc`, `actions`, `workspace`) must be run with the same environment as the
interface: same user, same `KIRA_HOME` or same XDG variables. Otherwise they
address a profile different from the one you are using. Except `stop-service`,
they start the service if it is not running. On failure they print
`{"error": {"code", "message"}}` on standard error and exit with a non-zero
status; invalid arguments are rejected before any service is started.

## Where the data lives

Kira keeps three things clearly separate: the application code (the package or
the checkout), the files of your projects (in the folders you choose) and the
app's data (database, attachments, preferences). Moving or cloning the source
does not move the data; reinstalling the package does not touch it.

### Default paths

Without a `KIRA_HOME` set, Kira follows the XDG variables of your environment
and, if they are missing, the standard paths under your home folder:

| Content | With the XDG variable set | Default path |
| --- | --- | --- |
| Database `kira.sqlite3`, attachments, artifacts, captures, browser | `$XDG_DATA_HOME/kira/` | `$HOME/.local/share/kira/` |
| Interface preferences | `$XDG_CONFIG_HOME/kira/ui.json` | `$HOME/.config/kira/ui.json` |
| Chat drafts and reusable history | `$XDG_CONFIG_HOME/kira/composer.json` | `$HOME/.config/kira/composer.json` |
| Provider sign-ins managed by Kira (Direct OpenAI, Google Cloud, Kira Cloud, DeepSeek Account, DeepSeek Web, OpenRouter with your own key) | `$XDG_CONFIG_HOME/kira/` (`openai-chatgpt/`, `google-cloud/`, `kira_cloud/`, `deepseek-account/`, `deepseek-web/`, `openrouter/`) | `$HOME/.config/kira/` (same folders) |
| Drafts and pending identities of Soul, Research and project tools | `$XDG_STATE_HOME/kira/` (`souls-ui/`, `research-ui/`, `knowledge-ui/`, each with `composer.json`) | `$HOME/.local/state/kira/` (same folders) |
| State and log of the service started in the background | `$XDG_STATE_HOME/kira/` | `$HOME/.local/state/kira/` |
| Communication socket between interface and service | `$XDG_RUNTIME_DIR/kira/service.sock` | `runtime/service.sock` inside the state folder |

Inside the data folder, next to the database, there are `artifacts/` (files
produced by runs), `attachments/` (attachments and pasted files),
`image-attachments/` (immutable copies of attached images), `captures/`
(screen captures), `diagnostics/` (exported reports), `exports/` (chat and
project exports), `updates/` (packages downloaded by updating from Kira) and
the three folders of the isolated browser `browser-engine/`,
`browser-profiles/` and `browser-temporary/`. The XDG
variables, if you set them, must contain absolute paths; a variable set to an
empty value counts as unset.

On **native Windows 10 and 11**, when `KIRA_HOME` and the XDG variables are
not set, Kira stores all profile data under `%LOCALAPPDATA%\Kira`:
`%LOCALAPPDATA%\Kira\data` (database and files), `%LOCALAPPDATA%\Kira\config`
(preferences and provider sign-ins), `%LOCALAPPDATA%\Kira\state` (service
state and logs) and `%LOCALAPPDATA%\Kira\runtime` (the `service.sock` file,
which on Windows holds the local address `127.0.0.1:<port>` the service listens
on and the secret, renewed at every start, that the interface and the command
line must present to connect; see
[Permissions and security](PERMISSIONS_AND_SECURITY.md#command-line-and-local-ipc)).
Keep this folder reserved to your user, as it is by default.

### Separate profiles with `KIRA_HOME`

A **profile** is a complete set of Kira data. To have several independent
profiles (for example one for work and one for testing), set `KIRA_HOME` to an
absolute path outside the checkout. When it is set and not empty, it takes
precedence over all the XDG variables and groups everything into four
subfolders: `config/` (`ui.json`, `composer.json` and the provider sign-ins
managed by Kira), `data/` (database, attachments, artifacts, browser), `state/`
(service logs and state, drafts of Soul, Research and project tools) and
`runtime/` (socket and other temporary files of the service).

```sh
export KIRA_HOME="$HOME/kira-work"
kira-desktop
```

Use the same value of `KIRA_HOME` for the interface, the service and every
command that acts on that profile. Keep the path reasonably short: the Unix
socket in `runtime/` has a length limit. Never start two services on the same
profile.

### Temporary profile for testing

To try something without touching your data, open a throwaway profile in a
temporary folder:

```sh
export KIRA_HOME="$(mktemp -d -t kira-test.XXXXXXXX)"
uv run kira-desktop
```

The value stays set in that terminal. To see the logs live, run
`uv run kira-desktop service` in one terminal and the interface in a second
terminal with the same `KIRA_HOME`. Before deleting the folder, close the
window and then stop the service with `uv run kira-desktop stop-service`: with
the window open the interface would restart it right away. Temporary folders
are not suited to data you want to keep.

### User systemd service and environment variables

In the package installation, without `KIRA_HOME`, the interface starts the
service with `systemctl --user start kira-desktop.service`. Only the installed
code does this: a source checkout never starts the packaged unit. The service
therefore runs under the systemd user manager, with that manager's environment
and not with that of the terminal from which you launched `kira-desktop`. If
you customize the XDG variables only in the shell, the interface and the
service would use different paths: in that case make the variables known to
systemd as well (for example with `systemctl --user set-environment`) or, more
simply, use `KIRA_HOME`. With `KIRA_HOME` set, or if starting through systemd
fails, Kira starts the service directly in the background, with the same
environment as the interface; its log ends up in `service.log` in the state
folder. This is what always happens on native Windows, where systemd does not
exist.

The commands that Kira runs for the model run in the unit's process group. If a
command runs the computer out of memory, the kernel ends that command and Kira
goes on (`OOMPolicy=continue`): the command's receipt says that the system ended
it because memory ran out. The commands have a higher memory score
(`oom_score_adj`) than the service, so the kernel picks them and not the
service. If the service still stops without anyone asking and systemd restarts
it, the chat says so on the interrupted request. After a package update the
interface asks systemd to read the unit again (`systemctl --user daemon-reload`)
only when systemd reports that it changed; work in progress does not stop.

### What remains after uninstalling

`sudo apt remove kira-desktop` (or `sudo apt remove kira-terminal` for Kira
Terminal alone) deletes only the files installed by the package and its folder in
`/opt`, nothing of yours: the database, the attachments, the preferences, the drafts,
the browser profiles, the provider sign-ins managed by Kira and of course the
project folders remain. If you really want to delete everything, before
uninstalling disconnect the connected accounts in the app, so that Kira also
requests remote revocation where it exists (see [Providers](PROVIDERS.md)); then
use **Quit Kira** and, if the service still runs, stop it with `kira-desktop
stop-service`, because the command no longer exists after the removal. If you
had turned on starting with the computer, turn it off in Kira first or delete
`~/.config/autostart/kira-desktop.desktop`. Finally remove by hand the folders
listed above. Codex and Claude Code, instead, keep their own sign-ins in
their own configuration, which Kira does not touch.

On native Windows you uninstall Kira from **Settings → Apps → Installed apps →
Kira Desktop → Uninstall** (or with `Uninstall Kira Desktop.exe` in the
installation folder). Uninstalling closes Kira (also when it is only by
the clock) and the service, removes the program, the shortcuts, the Windows
entry, the start-with-the-computer entry and the `bin\` folder from your
user's `PATH`, and asks what to do with the
data: **Keep my
data** (the default) leaves `%LOCALAPPDATA%\Kira` as it is, **Also delete my
data** deletes it. If you had set `KIRA_HOME`, that folder is never touched. If
you put files of your own into the installation folder, the folder stays with
those files. Without windows: `"Uninstall Kira Desktop.exe" /S` keeps the data,
`/S /PURGE` deletes it. Earlier versions, installed without this wizard, used a
Python downloaded by `uv` into `%APPDATA%\uv\python` with its cache in
`%LOCALAPPDATA%\uv\cache`: Kira no longer uses them and, if you do not use `uv`
for anything else, you can remove them separately.

Mind one detail: the file references saved in the database may contain
absolute paths. If you move a profile to another folder or another machine,
Kira does not rewrite those references: check that the referenced files remain
reachable.

## Isolated browser

For web search and for the chat's **Browser** Kira does not use the system
browser: it downloads its own Chromium engine, isolated from the rest of the
computer and started on a virtual display (Xvfb). On Linux the engine is
neither included in the package nor downloaded automatically on first launch:
you install it, once per profile. On native Windows the engine is downloaded by
itself the first time a chat opens the browser, into the same `browser-engine`
folder, and runs without a window, because the virtual display does not exist:
the command below is not needed. On Windows Kira downloads the Chrome for
Testing archive that Google publishes for the Playwright version it uses
(otherwise its copy on Playwright's server) and keeps it only if its SHA-256
digest matches the one pinned in Kira's code; otherwise it installs nothing.
The engine stays in the profile, so a Kira update downloads it again only when
the Playwright version changes. It is not in the installer because it weighs
about 200 MB and only those who use the browser need it.

```sh
kira-desktop browser-install
```

The command downloads the Chromium version expected by Kira into
`browser-engine/` in the data folder of the selected profile (it respects
`KIRA_HOME` and the XDG variables, so run it with the same environment as the
app). It does not modify the system browser and does not delete engine versions
downloaded earlier. From source you also need the system libraries listed in
[Running from source with `uv`](#running-from-source-with-uv).

Browsing data lives in two distinct folders:

- `browser-profiles/` contains the retained profiles, which you enable for a
  chat with **Keep the browser profile for this chat**: one per chat, provider
  and account. They keep the logins to sites: treat them as confidential data
  and include them in the backup.
- `browser-temporary/` contains the throwaway profiles, deleted when the
  browser that used them has been closed and cleaned up.

Screen captures end up in `captures/`, with immutable copies among the
artifacts. When you close the last Kira window, the service closes idle
browsers right away, including those under manual control, and the others as
soon as the current turn ends: temporary profiles are deleted, retained ones
stay. How the browser, manual control and passkey sign-in work is described in
[Browser and Computer](BROWSER_AND_COMPUTER.md).

## Full backup and restore

### Consistent database backup

The `kira.sqlite3` database is in continuous use by the service and part of
the committed data may still be in the WAL file next to it. Copying only the
file while Kira is running can produce an incomplete backup. Use the consistent
copy instead, which goes through SQLite's backup API:

- from the app, with **Settings → Local data → Back up database**;
- from the terminal, with `kira-desktop rpc database.backup`.

In both cases the copy is written next to the database, with the name
`kira-backup-<identifier>.sqlite3`, and the path is shown to you. Then move
it to a safe place outside the data folder and outside the checkout. Kira never
deletes these copies you make.

Before every update from the window, after the package has been downloaded and
verified (or the sources checked), Kira makes a copy of its own named
`kira-backup-update-<identifier>.sqlite3` and keeps only the last three: a
failed download makes no copy and removes none of the old ones. If you retry
the same update (for example because the service had work in progress), the
new copy takes the place of the previous try's, so the copies of the earlier
updates stay. `kira update` makes this copy too, but only when Kira's service
is running and of the same version as the `kira` command: with the service
stopped, or running but of another version (for example after updating the
package by hand), it updates without it. In any case, if the
new version changes the structure of the database, at its first start Kira
first makes a copy next to the database
(`kira.sqlite3.pre-v<N>-<identifier>.bak`). Once the new version has started, it removes from `updates/` in the
data folder the downloaded packages of that version and of the earlier ones.

### Why the database alone is not enough

The database backup contains chats, projects, queue, goals, Teams, questions,
tool receipts, browser consent and chat settings. It does not contain, however:

- the attachments in `attachments/` and the images in `image-attachments/`;
- the artifacts in `artifacts/` and the captures in `captures/`;
- the preferences in `ui.json` and the unsent drafts with the history in
  `composer.json`;
- the provider sign-ins managed by Kira, in the configuration folder;
- the drafts of Soul, Research and project tools, in the state folder;
- the persistent browser profiles in `browser-profiles/`;
- the project folders, which are yours and must be saved separately.

For a full backup of the profile:

1. Finish the work in progress, close the window and stop the service with
   `kira-desktop stop-service`, as in the [upgrade procedure](#upgrading): with
   the window open the interface would restart the service.
2. Copy in full the profile's configuration, data and state folders (with
   `KIRA_HOME`: `config/`, `data/` and `state/`). The temporary files in
   `runtime/` are not needed.
3. Save the project folders separately.

Keep the backups outside the source repository. They contain conversations,
absolute paths, site logins and the tokens of the provider sign-ins: keep them
private.

### Restore

Always test the restore on an isolated profile before touching the active one:

```sh
export KIRA_HOME="$HOME/kira-restore"
mkdir -p "$KIRA_HOME"
# copy config/, data/ and state/ from the backup here
kira-desktop
```

Check that projects, chats, attachments and preferences are the expected ones.
Only then, with the service stopped, replace the active profile with the copy.
Do not merge two divergent profiles by overwriting individual database files:
one or the other, in full.

## Upgrading

Kira installed from the package or started from a source checkout updates
itself when you ask it to, as described in
[Updating from Kira](#updating-from-kira). The
[manual procedure](#manual-procedure) applies to every installation and is the
one to follow when Kira cannot update itself. Both are meant not to lose the
work in progress: a run interrupted halfway by a code change is not repeated
automatically when you reopen.

When a newer version opens an existing database, it upgrades it on its own
after creating a consistent safety copy next to the database
(`kira.sqlite3.pre-*.bak`): conversations, projects, permissions and provider
references stay intact. The reverse does not hold: **an older version does not
open a newer database**. This is why the backup must be made before upgrading,
not after.

Updating the code does not change accounts, models, project permissions or the
browser consent: those stay in the profile. From the version where providers
start off, an upgrade keeps the same providers on as before (those turned off in
**Models** stay off) and shows no first-start choice.

From 0.46.0 `kira` opens Kira Terminal and the window opens with
`kira-desktop`, from the icon or from the menu: if you had a script or a
shortcut that used `kira` to open the window, change it to `kira-desktop`. An
upgrade gets the new commands and the **Kira Terminal** menu entry with nothing
to do; on Windows `kira` and `kira-desktop` work in terminals opened after the
upgrade.

### Updating from Kira

By default, Kira Desktop checks for updates 8 seconds after launch and then
every 24 hours while it stays open. Turn off automatic checks in **Settings →
Local data → Updates**. For a manual check, use **Check for updates** or
**Help → Check for updates**.

With an official Windows or Ubuntu package, Kira offers the latest stable
release of the same edition for your system directly. You can skip intermediate
releases. If the matching package is missing or verification fails, installation
stops.

**Download updates in the background** is off by
default, including when you upgrade an older installation. Keep automatic checks
on to use it. When an automatic check finds an update, Kira can download and
verify it while you work. Turning on this option when an update is already
available can start the download immediately. Turning it off prevents new
automatic downloads. A transfer in progress may finish. Preparation leaves the
service running and creates no backups.

**Include beta releases** is off by default. The stable channel only offers
new stable releases. The beta channel also includes compatible prereleases
and uses the same signature checks. A beta may contain errors. Choose
**Install beta** to install it. Even if you turned on background downloads
and installation on exit, beta releases require confirmation. Switching back
to stable leaves the installed version in place until a newer stable release
is available. Changing channels does not install anything.

In Terminal use `/update channel` to see your choice, `/update channel beta`
to include prereleases and `/update channel stable` to exclude them. Desktop
and Terminal share the channel in the same profile.

**Keep update history on this computer** is off by default. Turn it on to
record the last 20 installations initiated by Kira in this profile. Open
**Update history** to see versions, dates, package types and sizes. The
difference from the full download compares published file sizes. Actual
traffic also depends on caching and retries. Launch is confirmed only when
the service starts on the expected version. Turning off history stops new
entries and keeps previous records. In Terminal use `/update history on`,
`/update history off` and `/update history` to review the entries.

**Use differential updates to reduce download size** is optional and off by
default for Windows packages. In Kira Terminal use `/update delta on` or
`/update delta off`. This setting applies to the same profile and does not
enable automatic downloads or installation on exit.

When a release offers a smaller compatible `.kdelta` file, Kira reuses parts of
the local installation to rebuild a temporary installer. You can skip
intermediate releases. This saves bandwidth but preparation may need more
time and disk space. For manual downloads from the website always use the
regular `.exe` file.

Kira verifies the signature of `SHA256SUMS` and the differential file’s
checksum before reading its instructions. Its signed name identifies the
edition, version, dependencies and expected digest of the entire rebuilt
installer. Kira also checks product and version in the executable. Rebuilding
leaves the installed files untouched. If space is low, a local file is missing
or reconstruction fails verification, Kira tries the independently verified
full package. An invalid signature on the list blocks both. On exit, Kira
defers the update instead of downloading files.

On Windows you can also turn on **Install on exit when Kira is idle, without
reopening it**. This separate option is off by default. It requires automatic
checks and background downloads. Turning off either also turns off installation
on exit.

When you quit Kira Desktop, Kira only considers a package it has already
downloaded and verified. Hiding the window in the system tray keeps Kira open.
**Later** defers that version until the next launch. If the service is busy,
the online check fails, the package changes or the backup fails, Kira defers
the update. It never downloads another installer on exit. After verification
and backup, the service must confirm shutdown. The installer waits for Kira
to close and runs without reopening it.

At the next launch, check **Settings → Local data → Updates** for the result.
If you are still on the previous version, choose **Update now**. Kira avoids
further automatic attempts for the same version.

Choose **Update to <version>** in the sidebar to read the release notes.
To install immediately, choose **Update now**. Even with a package ready, Kira
needs a connection to recheck the checksum file and its signature. Kira reuses
the local copy if its checksum, version and edition also match. If the check
for new releases fails, the window may show the last known release with a
warning. Try again when your connection returns.

What is checked and how the update works depends on the installation:

- **Package** (code in `/opt/kira-desktop/`): Kira asks GitHub for the latest
  published release and compares it with the installed version. To update, it
  downloads the package for your Ubuntu version (24.04 or 26.04; on other
  Debian-based systems the one built for the system Python, 3.12 or 3.14) into
  the `updates/` folder of the profile's data, with 0600 permissions, verifies the
  Ed25519 signature `SHA256SUMS.sig` of the `SHA256SUMS` file with the public
  key built into Kira, then the SHA-256 checksum of the package. A release
  without a signature, with an invalid signature or with a different checksum is
  refused and nothing is installed. The downloaded package stays in `updates/`
  until the new version has started: then Kira removes it by itself.
- **Windows installation** (code in the installation folder, usually
  `%LOCALAPPDATA%\Programs\Kira Desktop`): the same check and the same
  signature and checksum verification. Kira downloads
  `kira-desktop_windows_amd64_setup.exe` into `updates\`. With **Update now**, Kira starts the installer
  in update mode and closes, because files in use cannot be replaced. The
  installer waits for Kira to close, shows only its progress window, replaces
  program, Python and libraries with those of the new version, keeps folder,
  shortcuts, data and the choice about the installation count, and opens Kira
  again. If replacing the `runtime` and `app` folders fails, the installer tries
  to restore both previous folders together. It suppresses automatic relaunch
  if [recovery is incomplete](#incomplete-recovery-on-windows).
- **Source checkout** (a git clone with Kira's `pyproject.toml`): Kira runs
  `git fetch` and shows the subjects of the new commits on the remote branch the
  checkout tracks. It updates with `git merge --ff-only` and `uv sync --frozen`,
  keeping the `claude-code` extra if it is installed; if the dependency sync
  fails, it goes back to the previous commit with `git reset --keep`.
  Uncommitted changes to tracked files, a local branch that has diverged from
  the remote one or a checkout that tracks no remote branch block the update: in
  those cases update with git following the manual procedure.
- **Other installations**: Kira reports new versions and points to the
  [Releases](https://github.com/antosec00/kira-desktop/releases) page; update
  with the manual procedure.

**Update now** runs these steps and shows them in the window:

1. **Download and signature check** for the package, including its checksum,
   edition and version, or **Checking the sources**
   for the checkout. If it fails, Kira stops here and makes no backup.
2. **Back up database**: saves the drafts and creates a consistent copy, as
   the button of the same name does (see
   [Consistent database backup](#consistent-database-backup)).
3. **Stopping the service once it is idle**: Kira asks the service to stop and does not
   restart it while the update is in progress. If there is active work (runs,
   Teams, automatic continuations, context maintenance, branches or
   compactions, a browser under manual control) the service refuses, nothing
   changes and you can try again when it has finished.
4. **Installation.** On Ubuntu the system asks for the administrator password.
   The installer checks the private administrative copy and passes it to APT
   with `--no-remove`. On Windows the downloaded installer continues after
   Kira closes. A source checkout uses the branch fast-forward and sync
   described above.
5. **Restarting Kira** on the new version, with the same profile (on Windows
   the installer opens it again).

If `pkexec` is missing, or the password prompt is dismissed or cannot appear
(as usually in WSL), Kira shows a command that carries the expected checksum
and runs the same installer with `sudo`. Copy the whole command, run it
in a terminal, then press **Restart Kira**. **Cancel** gives up for now and
starts the service of the installed version again. If the installation fails
the previous version stays, its service starts again and **Try again** repeats
the update.

**Skip this version** (package only) excludes this release from automatic
checks and downloads. A manual check still shows it. **Later** closes the panel
and keeps scheduled checks active if enabled. Before installing, finish your
work, pause the queue and close the browser. On Windows, if you choose **Update now**, wait for the installer
to replace files and reopen Kira. Even a package already downloaded takes
time to unpack and install.

Kira contacts GitHub for releases and their files. Source checkouts use the Git
remote. **Anonymous version statistics** is separate from background downloads.

### Manual procedure

This procedure applies to both the package and the source.

1. **Finish the work.** Let the active requests, the Teams and the autonomous
   goals finish (or pause them with `/goal pause`).
2. **Pause the queue** of every project with **Queue → Pause queue**, so that
   no pending request starts while you upgrade.
3. **Close the browser.** Complete or cancel any sign-in in progress, press
   **Return to Kira** if you had taken control, then **Close browser** from its
   panel. The service refuses to stop while a browser is under manual control.
4. **Back up the database** with **Settings → Local data → Back up database**.
   If you also want a full copy of the profile, make it after step 6, with the
   service stopped, as described in
   [Full backup and restore](#full-backup-and-restore).
5. **Close the window** normally, so that the unsent drafts are saved. If a
   draft saving error appears, copy the text elsewhere before closing.
6. **Stop the service**:

   ```sh
   kira-desktop stop-service
   ```

   On native Windows:
   `"%LOCALAPPDATA%\Programs\Kira Desktop\kira.cmd" stop-service`. The command
   refuses to stop if there is still active work (runs, Teams,
   automatic continuations, context maintenance, branches or compactions, a
   browser under manual control) and tells you why. In that case go back to the
   previous steps; do not kill the process and do not delete the socket or the
   database to force it. If a provider or browser cleanup could not be
   confirmed, the service stops anyway and lists the affected projects
   (`pending_cleanup_projects`); the next start checks them again, and a cleanup
   without a recorded process is released after the computer restarts. The
   command also stops a service of another version of Kira; if no service is
   running, it says so without starting one.
7. **Update the code**: download and install the new package as in
   [Installing from the package](#installing-from-the-package) (on Windows run
   the new installer: it stops the service, replaces program, Python and
   libraries and keeps folder, shortcuts, data and settings), or
   update the
   checkout and repeat `uv sync --frozen`, with `--extra claude-code` if you
   use Claude Code: without the extra the command removes its support.
8. **Restart with the same profile** (same `KIRA_HOME` or same XDG variables)
   and check the selected project and chat, provider, model, reasoning effort,
   preferences and drafts.
9. **Resume the queue** with **Queue → Resume queue** after checking the
   interrupted work. The queue stays paused until you do it.

### Startup check during a Windows update

Before removing both previous folders of a complete installation, the
installer starts the new version in an isolated temporary profile. It checks
the version, the service connection and the Terminal import. For Desktop it
also loads the main window off screen. The check does not open the personal
database or make provider requests. If the test process crashes, fails to
confirm startup or takes more than 60 seconds, the installer attempts to
restore `app` and `runtime` together before updating shortcuts and the registry.
The check covers startup with an empty profile. Later problems, including
ones specific to a project or personal profile, need separate diagnosis.
The installer never automatically replaces the user's database with an older copy.

### Incomplete recovery on Windows

If you see **Recovery incomplete**, close Kira and wait for the installer to
exit. Keep a copy of the installation folder indicated in the message,
including `runtime.old` and `app.old` if present. After verifying the service
has stopped, keep a separate copy of the profile as well. The program folders
do not contain a backup of your chats.

With Kira closed, move the `.old` folders outside the installation folder and
keep them with the copy. If Windows reports files in use, restart the computer
and quit Kira before retrying. Run the verified installer for the same edition
again to complete the replacement. Avoid starting files manually from folders
belonging to different versions.

### Rolling back to a previous version

To roll back you need two things: the package (or the checkout) of the previous
version and a backup of the profile made with that version, before the
upgrade. The upgraded database cannot be "taken back". If that backup is
missing, the automatic safety copy `kira.sqlite3.pre-*.bak` contains the
database as it was before the upgrade, but not the other files of the profile.

1. Follow steps 1-6 of the [manual procedure](#manual-procedure) with the
   current version.
2. Set aside, intact, the current profile: it contains the work done after the
   upgrade, which the rollback does not keep.
3. Restore the compatible backup, including the files it references
   (attachments, artifacts, browser profiles, `composer.json`), preferably on
   an isolated profile to verify it.
4. Install the previous version and start it on the same profile.

## Building the packages

The packages are built from the checkout, without root privileges and without
touching the system Python. The Python dependencies are installed into a
working folder from the lock with hash verification, the application is
packaged as a wheel and everything ends up in `/opt/kira-desktop` inside the
`.deb`.

### Package for Ubuntu 24.04

Requirements: Ubuntu 24.04 with the system `python3` (3.12), `uv` and
`dpkg-deb` (`dpkg` package, already present). The script refuses to run with a
different interpreter, because the compiled libraries must match the system
Python of whoever will install the package.

```sh
python3 scripts/build_deb.py
```

The result is `dist/kira-desktop_<version>_amd64.deb` with `dist/SHA256SUMS`
next to it. The working folder is `build/deb/`.

### Package for Ubuntu 26.04

The package for Ubuntu 26.04 is built in a Docker container, so you do not need
Ubuntu 26.04 or Python 3.14 on the building machine:

```sh
python3 scripts/build_deb.py --target resolute
```

The script uses the Ubuntu and `uv` images pinned by digest in
`packaging/resolute/source.json`. The checkout is mounted read-only; the only
writable folders are `build/targets/resolute/` and `dist/resolute/`, whose files
belong to your user. Nothing is installed on the building computer outside
Docker, where the downloaded images and the builder image
`kira-app-builder:resolute-0.1` remain. The result is
`dist/resolute/kira-desktop_<version>_amd64.deb`, with `SHA256SUMS` and a JSON
file that records the image, the interpreter, the Qt version and the hashes of
the locks used.

Keep the build and output folders of the two packages separate: do not rename a
package to install it on the other system. The packages on the Releases page are
built and checked with these same scripts, and published under the stable names
of the table at the top together with their `SHA256SUMS` (see
[Development](DEVELOPMENT.md#publishing-a-version)).

### Installer for Windows 10 and 11

The installer for 64-bit Windows 10 and 11 is built on Ubuntu Linux (or in
WSL2) with NSIS 3 (`sudo apt install nsis`), `uv` and Python 3.12:

```sh
python3 scripts/build_windows.py --package
```

The script downloads, once and into `build/downloads/`, the Python for Windows
and `uv` at their pinned versions, and uses them only if their SHA-256 digest
matches the one written in the script; it installs the Windows libraries from
the `uv.lock` lock with `--require-hashes`; it compiles the installer from
`packaging/windows/kira-desktop.nsi`. The result is
`dist/kira-desktop_<version>_windows_amd64_setup.exe`, published on the Releases
page under the stable name `kira-desktop_windows_amd64_setup.exe`. The generated
uninstaller is also left in `build/windows-installer/uninstaller/`, for signing;
with `--signed-uninstaller <file>` the script compiles the installer again
around the signed uninstaller. Code signing follows the
[code signing policy](../../CODE_SIGNING_POLICY.md). The wizard images and the
icon (`kira.ico`, 15 sizes drawn from `src/kira/ui/assets/kira-icon.png`, the
same for `KiraDesktop.exe`, the shortcuts and the installer) are rendered with
`uv run python scripts/render_installer_images.py`.

### Checking a package

Before distributing a package you can test it in a throwaway Ubuntu container,
again with Docker:

```sh
python3 scripts/check_deb.py --target noble
python3 scripts/check_deb.py --target resolute
```

The script installs the package in the container, starts the interface and the
service as an unprivileged user outside the checkout and tests data saving,
backup and export, clipboard, offscreen and Xvfb rendering, and finally
upgrade, removal and reinstallation of the package with data preservation. The
reports end up under `build/`. The container has neither a Plasma/Wayland
desktop nor configured providers: the final test on a real system is up to you.
Code structure, tests and customization are in [Development](DEVELOPMENT.md).

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Wrong projects or empty history | You are opening another profile: check `KIRA_HOME` and the XDG variables of the interface and of the service. Do not create a new database over the old one |
| The interface reports a version different from the service | An idle service from another version is replaced automatically on startup; if this notice appears, the old service still has active work: wait for it to finish, stop the service with `stop-service` and reopen Kira |
| EGL/Zink warnings in WSLg | They are harmless: Kira uses software rendering for the interface. If you set a renderer by hand, your choice prevails |
| Provider unavailable | Check the configured executable or endpoint and the account status at the provider. A model listed in the catalog does not guarantee that your account can use it |
| Dragging a file from Windows does not work | Use paste or **Attach**: in WSLg the drag event does not always reach Kira |
| A native action is unavailable | Native actions use fixed applications (Dolphin, Konsole, Kate, Firefox, Spectacle, Plasma's system settings and system monitor, Discover, Déjà Dup; on native Windows File Explorer, Windows Terminal or PowerShell, Visual Studio Code or Notepad, the default browser and Windows Settings): install the required one, or use the available actions. An accepted launch request does not mean that the window opened: check |
| The service does not start | Read the logs (below) or start `kira-desktop service` in the foreground to see the error in the terminal: `diagnostics` and `doctor` need a running service. Do not delete the socket or the database and do not repeat an uncertain operation as a "repair" |
| Queued requests do not start after a restart | It is normal: the queue stays paused. Check the queue and the outcome of the interrupted operations, then press **Queue → Resume queue** |
| Draft not saved | Copy the text out of the app right away, then read the error reported on `composer.json` before closing |
| The browser shows a control wait | Press **Return to Kira** after the manual work, or **Stop** to cancel the model's request. Neither happens on its own |
| Passkey sign-in pending | Complete or cancel the Windows window: while the sign-in is in progress, **Return to Kira** and **Done** stay disabled. On native Linux the authentication pickers appear directly in the browser |
| The browser view does not open | Keep the manual work and read the error shown in the panel. From source, check that you have installed the system libraries listed in [Running from source with `uv`](#running-from-source-with-uv) |
| The browser does not start and reports a sandbox error, or the Canvas shows an HTML mockup only as a static preview with the same message | On Ubuntu 24.04 and later AppArmor can deny unprivileged user namespaces to programs without a profile (`kernel.apparmor_restrict_unprivileged_userns = 1`), and Chromium's sandbox needs them. Kira never disables the sandbox, neither in the browser nor in the Canvas: ask whoever administers the computer to allow user namespaces for the Chromium executable in `browser-engine/` of Kira's data folder with an AppArmor profile, then open the browser again or restart Kira for the Canvas preview |
| Passkey method unavailable | It depends on the authenticators reachable from the isolated browser and, in WSL, on the bridge with Windows. Without that bridge, Windows Hello is not available from Linux; signing in to a site still requires user verification |
| Native provider operation (new thread, compaction) uncertain | Look at the result reported by the provider: an accepted request does not prove that the operation took place |

### Logs and diagnostics

When the interface starts the service through systemd (installed package,
without `KIRA_HOME`) the service writes to the systemd journal:

```sh
journalctl --user -u kira-desktop.service
```

With `KIRA_HOME`, from source, on native Windows or when systemd is not
available, the service started in the background writes to `service.log` in the
profile's state folder (`$HOME/.local/state/kira/service.log` by default,
`%LOCALAPPDATA%\Kira\state\service.log` on Windows; if it exceeds 2 MB at the
next start, it is moved to `service.previous.log`). A source checkout never
goes through systemd: the service it starts always writes to `service.log`,
even when the package is installed. With `kira-desktop service` in the
foreground the logs appear directly in the terminal.

`kira-desktop doctor` asks the service for the real state of the resources and
of each provider. `kira-desktop diagnostics` produces a local report in which
private data (personal paths, identifiers, chat contents) is filtered out;
`kira-desktop diagnostics --export` saves it as JSON in `diagnostics/` in the
data folder. The filter is cautious but not infallible: reread the report
before sharing it with anyone.

Finally, remember that closing the window is not quitting: Kira stays by
the clock, the service keeps going and the queue keeps working, while idle
browsers are closed. To quit use **Quit Kira**. Shutting
down WSL, turning off the computer or a service crash instead leave the ongoing
activities as interrupted, to be resumed after checking their outcome; the
[User guide](USER_GUIDE.md) describes what happens when you reopen.
