"""The published files give the project's public address, never a personal one.

Scelta del proprietario (controllo del 17/12/2026): info@kiradesktop.com nel codice
di condotta, nel campo Maintainer dei pacchetti deb e in ogni file pubblicato. The
invented addresses of the tests are not published contacts and stay as they are.
"""

from __future__ import annotations

import runpy
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = "info@kiradesktop.com"
PERSONAL_DOMAINS = ("@" + "gmail.com", "@" + "googlemail.com")


def published_files() -> list[Path]:
    try:
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True,
                               capture_output=True).stdout.decode().split("\0")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available in this checkout")
    return [ROOT / name for name in names if name and not name.startswith("tests/")]


def test_no_personal_mailbox_in_the_published_files():
    found = []
    for path in published_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(domain in text.lower() for domain in PERSONAL_DOMAINS):
            found.append(str(path.relative_to(ROOT)))
    assert found == []


@pytest.mark.parametrize("name", ["CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.it.md"])
def test_the_code_of_conduct_gives_the_public_address(name):
    assert f"<{PUBLIC}>" in (ROOT / name).read_text(encoding="utf-8")


def test_the_deb_packages_name_the_public_address():
    build = runpy.run_path(str(ROOT / "scripts" / "build_deb.py"))
    for edition in build["EDITIONS"].values():
        control = build["control_text"](edition, 1, build["DEPENDS"], "", "x")
        maintainer = [line for line in control.splitlines() if line.startswith("Maintainer: ")]
        assert maintainer and maintainer[0].endswith(f"<{PUBLIC}>")
