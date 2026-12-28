"""The public repository's CI stands on its own (A1 and A7, controllo del 17/12/2026).

It runs on GitHub's Ubuntu 24.04 machines, never on a runner on someone's computer; it
installs uv only with its checksum and always installs the libraries offscreen Qt needs;
the suite has time enough. The guides give the suite's real duration.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
UV_LINUX_WHEEL_SHA256 = "282acd989aab172885143c209d8ecf3b5cce1d38a8756f243567853039f26dde"


def jobs(text: str) -> dict[str, str]:
    """Each job's block of ci.yml, by name (two-space indented keys under ``jobs:``)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_every_job_runs_on_github_ubuntu_24_04():
    found = jobs(CI.read_text(encoding="utf-8"))
    assert set(found) == {"static", "tests"}
    for name, block in found.items():
        assert re.search(r"(?m)^    runs-on: ubuntu-24\.04$", block), name
        assert "self-hosted" not in block and "kira-wsl2" not in block, name


def test_uv_comes_only_with_its_checksum():
    text = CI.read_text(encoding="utf-8")
    assert "$HOME/.local/bin" not in text
    assert f"  UV_LINUX_WHEEL_SHA256: {UV_LINUX_WHEEL_SHA256}\n" in text
    for name, block in jobs(text).items():
        assert "--require-hashes" in block, name
        # pip takes a hash only in a requirements file, never on its command line.
        assert 'echo "uv==0.13.13 --hash=sha256:${UV_LINUX_WHEEL_SHA256}" > "$RUNNER_TEMP/uv-requirements.txt"' in block, name
        assert '-r "$RUNNER_TEMP/uv-requirements.txt"' in block, name
        assert not re.search(r"pip\" install uv==0\.13\.13\s*$", block, re.M), name


def test_release_runner_uses_the_same_pinned_uv_wheel():
    release = (CI.parent / "release.yml").read_text(encoding="utf-8")
    build = jobs(release)["packages"]
    assert f"UV_LINUX_WHEEL_SHA256: {UV_LINUX_WHEEL_SHA256}" in build
    assert 'uv==0.13.13 --hash=sha256:${UV_LINUX_WHEEL_SHA256}' in build
    assert 'install --require-hashes --only-binary :all: --no-deps' in build


def test_the_suite_always_installs_the_offscreen_qt_libraries_and_has_time():
    block = jobs(CI.read_text(encoding="utf-8"))["tests"]
    assert "dpkg -s" not in block
    install = next(line for line in block.splitlines() if "apt-get install" in line)
    for library in ("libegl1", "libgl1", "libxkbcommon0", "libdbus-1-3", "libfontconfig1", "fonts-noto-core"):
        assert library in install, library
    assert re.search(r"(?m)^    timeout-minutes: 90$", block)


def test_the_guides_give_the_real_duration():
    for path, phrase in ((ROOT / "CONTRIBUTING.md", "about 40–60 minutes"),
                         (ROOT / "CONTRIBUTING.it.md", "circa 40–60 minuti"),
                         (ROOT / "docs/en/DEVELOPMENT.md", "about 40–60 minutes"),
                         (ROOT / "docs/it/SVILUPPO.md", "circa 40–60 minuti")):
        text = path.read_text(encoding="utf-8")
        assert phrase in text, path
        assert "~20 min" not in text, path
