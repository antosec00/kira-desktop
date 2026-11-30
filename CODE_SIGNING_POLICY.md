# Code signing policy

*[🇮🇹 Leggi in italiano](CODE_SIGNING_POLICY.it.md)*

This policy covers the Authenticode signature of the Windows programs of Kira
Desktop. It applies to every signed release.

**Status.** Today the installers are not signed: our application to the SignPath
Foundation has not been accepted for now. We will apply again.

## What is signed

- The Windows installer `kira-desktop_windows_amd64_setup.exe` published on the
  [Releases](https://github.com/antosec00/kira-desktop/releases) page.
- The uninstaller it installs, `Uninstall Kira Desktop.exe`.

Nothing else is signed with the project's signing identity. The installer also
contains third-party components (CPython, Qt and PySide6, the Python libraries
listed in its `requirements.lock.txt`, uv): they are not signed by Kira
Desktop. The build accepts each of them only when its SHA-256 matches the value
pinned in the repository.

## How the signed files are built

- Only the [release workflow](.github/workflows/release.yml) of this public
  repository builds the files that are signed, from the commit it is started
  on, on runners hosted by GitHub. A file built anywhere else is never signed.
- The workflow is started by hand and signs only on the `main` branch.
- The Windows installer is built with NSIS from
  [`packaging/windows/kira-desktop.nsi`](packaging/windows/kira-desktop.nsi) by
  [`scripts/build_windows.py`](scripts/build_windows.py). The uninstaller is
  signed first and put back into the installer; then the installer is signed;
  the `SHA256SUMS` checksums of the release are computed on the signed file.
- The signature is applied by SignPath, through its official GitHub action.
  The signing step stays switched off until the project has a certificate; an
  unsigned installer shows "Unknown publisher" in Windows.

## Roles

| Role | Who |
|---|---|
| Author (commits to the repository) | The maintainer who owns the repository |
| Reviewer (reviews every change that reaches `main`) | The maintainer who owns the repository |
| Approver (approves every signing request) | The maintainer who owns the repository |

Contributions from other people reach `main` only through a pull request
reviewed by the maintainer.

## Release approval

Every signing request is approved by hand, one release at a time: SignPath
signs nothing without that approval. Before approving, the approver checks that
the request comes from the release workflow of this repository, on `main`, for
the expected version. The draft release is then checked and published by hand.

## Account security

Everyone with one of the roles above uses two-factor authentication on GitHub
and on SignPath.

## Privacy

Kira Desktop sends nothing to other networked systems unless the user asks for
it, with one exception that the user controls: at startup and once a day, while
checking for updates, it sends an installation count (a random identifier created
on the computer, the Kira version, the operating system and the installation
type). The installer shows this on its privacy page with a checkbox to turn it
off; it can also be turned off at any time in **Settings → Local data →
Updates**, together with the update check itself. Requests to AI models go only
to the providers the user chooses. The privacy policy is at
[kiradesktop.com/en/privacy](https://kiradesktop.com/en/privacy).

## Checking a file

- In Windows: right-click the file → **Properties** → **Digital Signatures**.
- On every system: compare the file with `SHA256SUMS` from the same release and
  verify `SHA256SUMS.sig` as described in
  [Installation](docs/en/INSTALLATION.md#native-installation-on-windows-10-and-11).

To report a signed file that should not exist, or any misuse, follow the
[security policy](SECURITY.md) or write to info@kiradesktop.com.
