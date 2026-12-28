#!/usr/bin/env python3
"""Fill the installation commands' templates from the folder of a release's files.

    python3 scripts/build_install_scripts.py build/release-assets

writes ``install.sh`` (Ubuntu) and ``install.ps1`` (Windows) into that folder, from
``packaging/install/``: the version of pyproject.toml, the repository, each package's SHA-256
and size, and for Linux the public keys that may sign SHA256SUMS
(``packaging/release-signing-key.pub.pem`` and, during a key change, the ``.previous`` one).
Run it after the packages are collected and before SHA256SUMS is written, so that the two
scripts are listed in SHA256SUMS and signed with it.

The published ``install.ps1`` is plain ASCII: the characters of its texts beyond ASCII become
``\\uXXXX`` (the script reads them with ``[regex]::Unescape``), so Windows PowerShell 5.1 reads
it right whatever encoding it assumes. Only the texts' table may hold such characters.

``--public-key`` names other keys and ``--linux-only`` skips the Windows script: both are for
the tests (a key made for one test run, packages served on 127.0.0.1); the release uses neither.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import re
import shlex
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "packaging/install"
DEB_GUARD = ROOT / "src/kira/resources/install/verified-deb.sh"
KEYS = (ROOT / "packaging/release-signing-key.pub.pem", ROOT / "packaging/release-signing-key.previous.pub.pem")
LINUX_FILES = ("kira-desktop_ubuntu24.04_amd64.deb", "kira-desktop_ubuntu26.04_amd64.deb",
               "kira-terminal_ubuntu24.04_amd64.deb", "kira-terminal_ubuntu26.04_amd64.deb")
WINDOWS_FILES = ("kira-desktop_windows_amd64_setup.exe", "kira-terminal_windows_amd64_setup.exe")
# An Ed25519 public key in DER (SubjectPublicKeyInfo): this prefix, then the 32 bytes of the key.
ED25519_PREFIX = bytes.fromhex("302a300506032b6570032100")
PLACEHOLDER = re.compile(r"@[A-Z]+@")
TEXTS_BEGIN = "# ------------------------------------------------------------------------------------ texts"
TEXTS_END = "# ------------------------------------------------------------------------------- end of texts"


def project_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def default_repository() -> str:
    """The repository Kira's own update reads (src/kira/ui/releases.py), one place for it."""
    source = (ROOT / "src/kira/ui/releases.py").read_text(encoding="utf-8")
    found = re.search(r'^REPOSITORY = "([^"]+)"$', source, re.MULTILINE)
    if not found:
        raise SystemExit("REPOSITORY not found in src/kira/ui/releases.py")
    return found.group(1)


def public_key(path: Path) -> str:
    """The PEM text of an Ed25519 public key, checked; anything else stops the build."""
    text = path.read_text(encoding="ascii").strip()
    lines = text.splitlines()
    if len(lines) < 3 or lines[0] != "-----BEGIN PUBLIC KEY-----" or lines[-1] != "-----END PUBLIC KEY-----":
        raise SystemExit(f"{path}: not one PEM public key")
    body = "".join(lines[1:-1])
    if not re.fullmatch(r"[A-Za-z0-9+/=]+", body):
        raise SystemExit(f"{path}: not base64")
    der = base64.b64decode(body, validate=True)
    if len(der) != 44 or not der.startswith(ED25519_PREFIX):
        raise SystemExit(f"{path}: not an Ed25519 public key")
    return "\n".join(lines)


def file_lines(folder: Path, names: tuple[str, ...]) -> str:
    """One line per file: name, SHA-256, size in bytes."""
    lines = []
    for name in names:
        path = folder / name
        if not path.is_file():
            raise SystemExit(f"{path} is missing")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{name} {digest} {path.stat().st_size}")
    return "\n".join(lines)


def fill(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        marker = f"@{key}@"
        if template.count(marker) != 1:
            raise SystemExit(f"{marker} must appear once in the template")
        if "'" in value or "@" in value:
            raise SystemExit(f"{marker}: the value may not hold ' or @")
        template = template.replace(marker, value)
    left = PLACEHOLDER.findall(template)
    if left:
        raise SystemExit(f"Placeholders left unfilled: {sorted(set(left))}")
    return template


def ascii_texts(script: str) -> str:
    """install.ps1 in ASCII: the texts' characters beyond ASCII as \\uXXXX (only in the table)."""
    begin, end = script.index(TEXTS_BEGIN), script.index(TEXTS_END)
    outside = script[:begin] + script[end:]
    if not outside.isascii():
        raise SystemExit("install.ps1: characters beyond ASCII outside the texts' table")
    table = script[begin:end]
    for line in table.splitlines():
        if not line.isascii() and "\\" in line:
            raise SystemExit(f"install.ps1: a text with a backslash cannot carry \\uXXXX: {line.strip()[:60]}")
    escaped = "".join(char if ord(char) < 128 else f"\\u{ord(char):04x}" for char in table)
    if any(ord(char) > 0xFFFF for char in table):
        raise SystemExit("install.ps1: characters beyond the Basic Multilingual Plane")
    return script[:begin] + escaped + script[end:]


def build(folder: Path, output: Path, version: str, repository: str, keys: list[Path],
          linux_only: bool = False) -> list[Path]:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise SystemExit(f"Release versions look like 1.2.3, not {version}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise SystemExit(f"Not a repository: {repository}")
    pems = [public_key(path) for path in keys if path.is_file()]
    if not pems:
        raise SystemExit("No public key to verify SHA256SUMS with")
    output.mkdir(parents=True, exist_ok=True)
    written = []
    template = (TEMPLATES / "install.sh").read_text(encoding="utf-8")
    marker = "{{DEB_INSTALL_GUARD}}"
    if template.count(marker) != 1:
        raise SystemExit("Expected one administrative DEB guard in the installer template")
    template = template.replace(marker, shlex.quote(DEB_GUARD.read_text(encoding="utf-8").strip()))
    shell = fill(template,
                 {"VERSION": version, "REPOSITORY": repository, "FILES": file_lines(folder, LINUX_FILES),
                  "KEYS": "\n".join(pems)})
    target = output / "install.sh"
    target.write_text(shell, encoding="utf-8", newline="\n")
    target.chmod(0o644)
    written.append(target)
    if not linux_only:
        powershell = fill((TEMPLATES / "install.ps1").read_text(encoding="utf-8"),
                          {"VERSION": version, "REPOSITORY": repository,
                           "FILES": file_lines(folder, WINDOWS_FILES)})
        target = output / "install.ps1"
        # CRLF, as Windows expects of a script saved and opened there.
        target.write_bytes(ascii_texts(powershell).replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii"))
        target.chmod(0o644)
        written.append(target)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("assets", type=Path, help="The folder with the release's packages")
    parser.add_argument("--output", type=Path, help="Where to write the scripts (default: the same folder)")
    parser.add_argument("--version", default=None, help="Default: the version in pyproject.toml")
    parser.add_argument("--repository", default=None, help="Default: the repository Kira updates from")
    parser.add_argument("--public-key", type=Path, action="append", default=None,
                        help="For tests: a key in place of packaging/release-signing-key*.pub.pem")
    parser.add_argument("--linux-only", action="store_true", help="For tests: only install.sh")
    args = parser.parse_args(argv)
    written = build(args.assets, args.output or args.assets, args.version or project_version(),
                    args.repository or default_repository(), args.public_key or list(KEYS), args.linux_only)
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
