"""The published files give the project's public address, never a personal one.

Scelta del proprietario (controllo del 17/12/2026): info@kiradesktop.com nel codice
di condotta, nel campo Maintainer dei pacchetti deb e in ogni file pubblicato. The
tests are published too: their addresses are invented ones (example.com, .test and
the like), never a mailbox that could belong to a real person.
"""

from __future__ import annotations

import re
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
# A whole address (RFC 5321 lengths), not glued to a longer name before it.
ADDRESS = re.compile(r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]{1,64})@"
                     r"([A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63})*\.[A-Za-z]{2,63})")
# Domains that cannot be anybody's mailbox (RFC 2606 and 6761, mDNS for .local).
INVENTED = re.compile(r"(?:^|\.)(?:example\.(?:com|org|net)|[a-z0-9\-]+\.(?:test|invalid|example|localhost|local)"
                      r"|localhost)$")
# The user part of a URL right before the «@»: «://user» or «://user:password», without
# the quotes, commas, semicolons, brackets and spaces that end a URL in JSON, TOML or text
# («"url":"https://…","email":"…@…"» is an address after a URL, not a URL).
URL_USER = re.compile(r"://[^\s/@:\"'<>,;()\[\]]*(?::[^\s/@:\"'<>,;()\[\]]*)?$")
# Shapes written on purpose to test the address check of the feedback form.
INVENTED_SHAPES = {"tests/test_feedback.py": {"b.it", "c.it"}}
# Files that are not text: checked by extension, so no text file is skipped in silence.
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".icns", ".webp", ".svgz", ".wasm", ".woff",
          ".woff2", ".ttf", ".otf", ".pdf", ".zip", ".gz", ".qm", ".mo", ".exe", ".dll", ".so"}


def unexpected_addresses(name: str, text: str) -> list[str]:
    """The domains of the addresses that are neither invented nor the project's public one."""
    found = []
    for match in ADDRESS.finditer(text):
        local, domain = match.group(1).lower(), match.group(2).lower()
        before = text[max(0, match.start() - 80):match.start()]
        if URL_USER.search(before):
            continue  # the user part of a URL («https://user:pw@host»), not a mailbox
        if local == "git" and text[match.end():match.end() + 1] == ":":
            continue  # an SSH address of a git server («git@host:owner/repo»)
        if INVENTED.search(domain) or domain in INVENTED_SHAPES.get(name, set()):
            continue
        if f"{local}@{domain}" == PUBLIC:
            continue
        found.append(domain)
    return found


def published_files(*, with_tests: bool = False) -> list[Path]:
    try:
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True,
                               capture_output=True).stdout.decode().split("\0")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available in this checkout")
    return [ROOT / name for name in names
            if name and (with_tests or not name.startswith("tests/")) and not name.startswith(THIRD_PARTY)]


def personal_domain_hits(text: str) -> int:
    """How many times a personal mail domain appears as a whole domain (not «@me.community»)."""
    lowered = text.lower()
    return sum(len(re.findall(re.escape(domain) + r"(?![A-Za-z0-9\-]|\.[A-Za-z0-9])", lowered))
               for domain in PERSONAL_DOMAINS)


def published_texts(*, with_tests: bool) -> list[tuple[str, str]]:
    """(name, text) of every published text file; a file that is not UTF-8 must be a binary one."""
    texts, unreadable = [], []
    for path in published_files(with_tests=with_tests):
        name = path.relative_to(ROOT).as_posix()
        try:
            texts.append((name, path.read_text(encoding="utf-8")))
        except UnicodeDecodeError:
            if path.suffix.lower() not in BINARY:
                unreadable.append(name)
        except OSError:
            continue
    assert unreadable == [], "text files that are not UTF-8: check them by hand"
    return texts


def test_no_personal_mailbox_in_the_published_files():
    found = [name for name, text in published_texts(with_tests=False) if personal_domain_hits(text)]
    assert found == []


def test_every_address_in_the_published_files_is_invented_or_the_public_one():
    """Seconda revisione, minore 7: a list of allowed domains, not of forbidden ones.

    Only the domains are reported, never the whole address.
    """
    found = {}
    for name, text in published_texts(with_tests=True):
        domains = unexpected_addresses(name, text)
        if domains:
            found[name] = sorted(set(domains))
    assert found == {}


# The samples are built with AT, so this file holds no address of its own to check.
AT = "@"


@pytest.mark.parametrize(("text", "expected"), [
    (f"scrivi a mario.rossi{AT}azienda-vera.it", ["azienda-vera.it"]),
    (f"Maintainer: Kira <altro{AT}kiradesktop.com>", ["kiradesktop.com"]),
    (f"Maintainer: Kira <info{AT}kiradesktop.com>", []),
    (f"utente{AT}example.com, a{AT}posta.example.org, x{AT}me.community.test, y{AT}host.invalid", []),
    (f"checkpoints{AT}kira.local", []),
    (f"https://user:pw{AT}kiradesktop.com e https://user{AT}auth.openai.com/authorize", []),
    (f"git clone git{AT}github.com:owner/repo.git", []),
    (f"git{AT}github.com scrive", ["github.com"]),
    # Terza revisione, minore 3: an address right after a URL, without spaces, is an address.
    (f'{{"url":"https://kiradesktop.com","email":"mario.rossi{AT}azienda-vera.it"}}', ["azienda-vera.it"]),
    (f'homepage="https://kiradesktop.com";maintainer="mario{AT}azienda-vera.it"', ["azienda-vera.it"]),
    (f"<https://kiradesktop.com>,mario{AT}azienda-vera.it", ["azienda-vera.it"]),
    (f"[sito](https://kiradesktop.com),mario{AT}azienda-vera.it", ["azienda-vera.it"]),
    (f"https://kiradesktop.com:8080,mario{AT}azienda-vera.it", ["azienda-vera.it"]),
    (f"ssh://deploy{AT}server.example.org:22/x, sftp://anna:segreta{AT}nas.azienda-vera.it/", []),
])
def test_the_address_check_allows_only_invented_and_public_addresses(text, expected):
    assert unexpected_addresses("docs/x.md", text) == expected


def test_a_personal_domain_is_found_only_as_a_whole_domain():
    assert personal_domain_hits(f"a{AT}me.community.test, b{AT}live.company.example") == 0
    assert personal_domain_hits(f"scrivi a x{AT}me.com.") == 1
    assert personal_domain_hits(f"X{AT}GMAIL.COM") == 1


@pytest.mark.parametrize("name", ["CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.it.md"])
def test_the_code_of_conduct_gives_the_public_address(name):
    assert f"<{PUBLIC}>" in (ROOT / name).read_text(encoding="utf-8")


def test_the_deb_packages_name_the_public_address():
    build = runpy.run_path(str(ROOT / "scripts" / "build_deb.py"))
    for edition in build["EDITIONS"].values():
        control = build["control_text"](edition, 1, build["DEPENDS"], "", "x")
        maintainer = [line for line in control.splitlines() if line.startswith("Maintainer: ")]
        assert maintainer and maintainer[0].endswith(f"<{PUBLIC}>")
