"""An installed Kira writes no bytecode into its own folder (a stale file could stand in for an update)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(sys.platform == "win32", reason="the Linux package's launcher")
def test_the_linux_launcher_writes_no_bytecode_even_when_it_could(tmp_path):
    """Laid out as /opt/kira-desktop: launcher.py and lib/kira, the folder writable as for root."""
    install = tmp_path / "opt-kira"
    shutil.copytree(ROOT / "src" / "kira", install / "lib" / "kira",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(ROOT / "packaging" / "launcher.py", install / "launcher.py")
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"}}
    environment.update(HOME=str(tmp_path / "home"), KIRA_HOME=str(tmp_path / "profile"))
    # The service's way in too (the systemd unit and the detached start use the same launcher).
    for arguments in (["--version"], ["--kira-entry=terminal", "--version"], ["rpc", "--help"]):
        result = subprocess.run([sys.executable, "-I", str(install / "launcher.py"), *arguments],
                                env=environment, cwd=tmp_path, capture_output=True, text=True, timeout=120,
                                stdin=subprocess.DEVNULL)
        assert result.returncode == 0, result.stderr
    written = [str(path.relative_to(install)) for path in install.rglob("*.pyc")]
    assert written == []
    assert not list(install.rglob("__pycache__"))
    # Without the line, Python would have written them: the folder was writable.
    probe = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                                         "import kira.domain.paths", str(install / "lib")],
                           env=environment, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert probe.returncode == 0, probe.stderr
    assert list(install.rglob("__pycache__"))


def test_the_windows_launcher_turns_bytecode_off_before_importing_kira(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("kira_build_windows", ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    install = tmp_path / "Kira Terminal"
    install.mkdir()
    module._write_launchers(install, "")
    text = (install / "launch_kira.pyw").read_text(encoding="utf-8")
    body = text[text.index("def main()"):]
    assert "sys.dont_write_bytecode = True" in body
    assert body.index("sys.dont_write_bytecode = True") < body.index("from kira")
