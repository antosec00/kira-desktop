"""The published files give the project's public address, never a personal one.

Scelta del proprietario (controllo del 17/12/2026): info@kiradesktop.com nel codice
di condotta, nel campo Maintainer dei pacchetti deb e in ogni file pubblicato. The
tests are published too: their addresses are invented ones (example.com, .test and
the like), never a mailbox that could belong to a real person.
"""

from __future__ import annotations

import runpy
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = "info@kiradesktop.com"
PERSONAL_DOMAINS = tuple("@" + domain for domain in (
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "hotmail.it", "live.com", "live.it",
    "yahoo.com", "yahoo.it", "icloud.com", "me.com", "proton.me", "protonmail.com", "libero.it",
    "virgilio.it", "tiscali.it", "alice.it", "tim.it", "fastwebnet.it", "aol.com", "gmx.com", "gmx.net",
))
# Licences of other projects, copied as they are: their authors' addresses are theirs.
THIRD_PARTY = ("packaging/licenses/", "packaging/windows/python-licenses/")


def published_files(*, with_tests: bool = False) -> list[Path]:
    try:
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True,
                               capture_output=True).stdout.decode().split("\0")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available in this checkout")
    return [ROOT / name for name in names
            if name and (with_tests or not name.startswith("tests/")) and not name.startswith(THIRD_PARTY)]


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


def test_the_published_tests_use_invented_addresses_only():
    """tests/ is published too (check_public_tree): no real-looking mailbox in it."""
    found = []
    for path in published_files(with_tests=True):
        if not path.name.startswith("test_") and "tests" not in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8").lower()
        except (OSError, UnicodeDecodeError):
            continue
        hits = sum(text.count(domain) for domain in PERSONAL_DOMAINS)
        if hits:
            found.append(f"{path.relative_to(ROOT)}: {hits}")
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
