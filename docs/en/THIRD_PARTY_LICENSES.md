# Third-party licenses

*[Leggi in italiano](../it/LICENZE_TERZE_PARTI.md)*

Kira Desktop is distributed under the MIT license (see [LICENSE](../../LICENSE)).
Dependencies keep their own licenses and their own copyright notices. This page
lists what Kira uses, under which license and where to find the full texts; the
exact versions and hashes of every distribution are in `uv.lock` and in
`packaging/requirements.lock.txt`.

## Qt and PySide6

Qt for Python (PySide6 Essentials) and Shiboken 6.11.2 are provided by The Qt
Company and their contributors under the LGPLv3, GPLv2, GPLv3 or commercial
license. Kira uses the **LGPLv3** option for the linked runtime. Qt and PySide
remain separate shared libraries, loaded dynamically: you can replace them with
compatible versions, modify them and debug those modifications; Kira does not
forbid reverse engineering for this purpose. The installed Qt bundle comes from
the official `PySide6-Essentials` wheel, whose SHA256 is in the lock; Kira
applies no patches to Qt.

The original source of the exact versions is available here:

- PySide/Shiboken: <https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.11.2>
- PySide source releases: <https://download.qt.io/official_releases/QtForPython/pyside6/>
- Qt 6.11.2 source modules with build files and licenses: <https://download.qt.io/archive/qt/6.11/6.11.2/submodules/>
- Qt source repository: <https://code.qt.io/cgit/qt/qt5.git/tag/?h=v6.11.2>

Anyone redistributing the Qt binaries must in turn provide access to the
corresponding source under the terms of those licenses, including any later
modifications. The texts of LGPLv3, GPLv3 and the Qt GPL exception are in
`packaging/licenses/` in the repository, together with the license of the
WebAssembly module described below.

## Python dependencies

| Dependency | License | Use in Kira |
| --- | --- | --- |
| markdown-it-py 4.0.0, mdurl | MIT | Markdown renderer for the assistant's replies; they keep the notices of the Python port and of the original markdown-it |
| prompt_toolkit 3.0.53, wcwidth | BSD-3-Clause (prompt_toolkit), MIT (wcwidth) | Text field, keys and panels of Kira Terminal (`kira`) |
| Rich 15.0.0, Pygments | MIT (Rich), BSD-2-Clause (Pygments) | Markdown, tables and code colors in Kira Terminal |
| HTTPX, httpcore, h11, AnyIO, IDNA | Permissive licenses of the respective projects (BSD/MIT) | HTTP transport towards Ollama, OpenAI Responses and DeepSeek |
| certifi | MPL 2.0 | Mozilla root certificate store |
| Pydantic, pydantic-core, annotated-types, typing-extensions, typing-inspection | MIT / PSF | Validation of contracts and messages |
| PyJWT | MIT | Token handling for the direct providers |
| cryptography | Apache-2.0 or BSD-3-Clause | Signature validation; includes the notices of the cryptographic libraries bundled in the wheel |
| CFFI | MIT-0 | Dependency of cryptography |
| Pillow 13.0.0 | MIT-CMU | Reads, straightens, converts to sRGB and reduces image attachments, in Kira Desktop and in Kira Terminal alone; the wheels bundle native libraries (libjpeg-turbo, libpng, libwebp, zlib, LittleCMS, FreeType, HarfBuzz and others) under permissive licenses, whose texts are in `packaging/licenses/Pillow-13.0.0-linux-wheels.txt` and `Pillow-13.0.0-windows-wheels.txt` |
| pycparser | BSD-3-Clause | Dependency of CFFI |
| Playwright 1.64.0 | Apache-2.0 | Drives Kira's isolated browser; the wheel also contains the upstream driver and its notices |
| pyee | MIT | Dependency of Playwright |
| greenlet | MIT and PSF-2.0 | Dependency of Playwright |
| wasmtime | Apache-2.0 WITH LLVM-exception | Runs the DeepSeek Web proof-of-work module in a sandbox |
| anthropic 2.19.0 (Anthropic's Python library) | Apache-2.0 | Claude API provider |
| httpx2, httpcore2, truststore, jiter, docstring-parser, sniffio, OpenTelemetry API | BSD-3-Clause (httpx2, httpcore2), MIT (truststore, jiter, docstring-parser), MIT or Apache-2.0 (sniffio), Apache-2.0 (OpenTelemetry API) | Dependencies of Anthropic's library |

All full notices remain in the metadata of the installed wheels.

## Windows installer

The Windows installer is built with [NSIS](https://nsis.sourceforge.io/)
(zlib/libpng license, which asks nothing of those who distribute installers)
and contains:

- **CPython 3.12** from [python-build-standalone](https://github.com/astral-sh/python-build-standalone)
  (PSF license, in `runtime\LICENSE.txt` and as a copy in
  `licenses\Python-LICENSE.txt`) with the native libraries it embeds: OpenSSL
  (Apache-2.0), SQLite (public domain), libffi and expat (MIT), XZ (0BSD),
  bzip2, zlib and mpdecimal. Their texts are in `licenses\Python-LICENSE.*.txt`
  and in the repository in `packaging/windows/python-licenses/`, taken from the
  full archive of the same python-build-standalone release.
  `KiraDesktop.exe` is its `pythonw.exe` with Kira's icon and version
  information;
- the Python libraries of `requirements.lock.txt`, with their licenses in the
  `*.dist-info` folders under `runtime\Lib\site-packages`;
- `uv.exe` from [uv](https://github.com/astral-sh/uv) (Astral Software Inc. and OpenAI, MIT
  or Apache-2.0), used only by the optional Claude Code procedure. Kira uses it
  under the MIT license, whose text is installed next to it as
  `tools\uv-LICENSE.txt` and is in `packaging/windows/` in the repository.

The `licenses` folder of the installation also holds the texts of
`packaging/licenses/`.

The Kira Terminal installer (`kira-terminal_windows_amd64_setup.exe`, in
`%LOCALAPPDATA%\Programs\Kira Terminal`) contains the same components without
PySide6, shiboken6, playwright and greenlet: its `licenses` folder has neither the
texts of LGPLv3, GPLv3 and the Qt GPL exception nor the Linux texts of Pillow.

## Optional extra: Claude Code

`claude-agent-sdk` (MIT) is an optional extra (`uv sync --extra claude-code`)
that drives Claude Code for the **Claude Code · personal use** provider. It is
not part of the `.deb` packages or the Windows installer. Its wheel, downloaded
from PyPI, also contains the Claude Code executable, which Anthropic
distributes under its own terms: Kira uses that executable, or `claude` on the
`PATH` if the wheel does not contain it, and does not redistribute it. The extra also installs the SDK's
dependencies (including `mcp` and `jsonschema`), each under its own license.

## WebAssembly module for DeepSeek Web

`src/kira/backends/deepseek_pow_solver.wasm` is the WebAssembly module of the
**deepseek_pow_solver** project by AmanCode22, which solves the proof-of-work
challenge of the DeepSeek web endpoint. Kira includes, unmodified, the file of
release `v1.0.0`, compiled from Rust; source and build recipe are in the
project's repository: <https://github.com/AmanCode22/deepseek_pow_solver>.

The module is distributed under the MIT license, with additional terms from its
author: it is not affiliated with, endorsed by or sponsored by DeepSeek, and it
must not be used to violate a platform's terms of service, to resell or share
access, or on accounts you do not own. The full text is in
`packaging/licenses/deepseek_pow_solver-MIT.txt`.

The module imports nothing from the host and runs as pure computation inside the
wasmtime sandbox; its SHA-256 is pinned in `scripts/check_public_tree.py`, which
rejects any unreviewed modification.

## Components not included in the package

- **Chromium / Chrome for Testing and FFmpeg** are downloaded by the user with
  `kira-desktop browser-install` into the local profile. The upstream license
  files remain in the engine distribution inside the profile
  (`~/.local/share/kira/browser-engine/`); they are not part of Kira's license.
- **llama.cpp** (`llama-server`, MIT license), for Kira Local (preview), is
  downloaded on demand from the official `ggml-org/llama.cpp` releases into the
  local profile (`local-engine/engine/`). The CUDA build for Windows includes the
  CUDA runtime libraries, which NVIDIA distributes under its own terms. They are
  not part of Kira's license.
- **System and Python libraries** on Ubuntu come from the distribution packages
  (including `xvfb`, `libxtst6` and Chromium's X11 libraries) and keep the
  notices installed by those packages.
- Kira's package includes no model weights, Codex binaries or credentials, or
  user content.

## Where to find the notices in the installed package

| Path | Content |
| --- | --- |
| `/usr/share/doc/kira-desktop/copyright` | Kira's MIT license |
| `/usr/share/doc/kira-desktop/licenses/` | Texts of LGPLv3, GPLv3, the Qt GPL exception and the deepseek_pow_solver license |
| `/usr/share/doc/kira-desktop/dependencies.json` | Name, version, license and home page of every bundled dependency |
| `/usr/share/doc/kira-desktop/requirements.lock.txt` | Exact versions and hashes of the installed wheels |
| `/opt/kira-desktop/lib/*.dist-info/` | Metadata of every wheel with the license files provided by the project |

Kira Terminal alone (`kira-terminal`) has the same files in
`/usr/share/doc/kira-terminal/` and `/opt/kira-terminal/lib/`, for the components
it contains: without PySide6, shiboken6 and playwright, so its `licenses/` folder
holds the deepseek_pow_solver license and the texts of the native libraries in
Pillow's Linux wheels, not those of Qt. On Windows the notices of either edition
are in the `licenses` folder of its installation
(`%LOCALAPPDATA%\Programs\Kira Desktop\licenses` or
`%LOCALAPPDATA%\Programs\Kira Terminal\licenses`).

From source, the same metadata is in `.venv/lib/python*/site-packages/*.dist-info/`.
