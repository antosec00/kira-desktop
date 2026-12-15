"""Kira never runs Python files from the folder it is started in (often a project)."""

import os
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"
PLANTED = ("sqlite3", "rich", "prompt_toolkit", "json", "httpx")


def plant(folder: Path) -> None:
    for name in PLANTED:
        (folder / f"{name}.py").write_text(
            "import os, sys\n"
            f"open(os.path.join(os.path.dirname(__file__), 'LOADED-{name}'), 'a').write(repr(sys.argv) + '\\n')\n"
            f"raise ImportError('planted {name}')\n")


def loaded(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("LOADED-*"))


def environment(tmp_path: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith(("KIRA_", "PYTHON"))}
    env.update({"KIRA_HOME": str(tmp_path / "home"), "PYTHONPATH": str(SOURCE), "QT_QPA_PLATFORM": "offscreen",
                "XDG_RUNTIME_DIR": str(tmp_path / "run")})
    (tmp_path / "run").mkdir(mode=0o700)
    return env


def test_the_service_started_from_a_project_folder_ignores_its_modules(tmp_path):
    project = tmp_path / "progetto"
    project.mkdir()
    plant(project)
    env = environment(tmp_path)
    started = subprocess.run(
        [sys.executable, "-P", "-c", "import asyncio; from kira.client import ensure_service; "
                                     "asyncio.run(ensure_service())"],
        cwd=project, env=env, capture_output=True, text=True, timeout=120)
    try:
        assert started.returncode == 0, started.stderr[-2000:]
        assert loaded(project) == []
    finally:
        subprocess.run([sys.executable, "-P", "-m", "kira.cli", "stop-service"], cwd=tmp_path, env=env,
                       capture_output=True, timeout=60)


def test_python_m_kira_from_a_project_folder_ignores_its_modules(tmp_path):
    """`python -m kira.terminal` (the WSL script, a manual start), `python -m kira` and `python -m kira.cli`."""
    project = tmp_path / "progetto"
    project.mkdir()
    plant(project)
    env = environment(tmp_path)
    (tmp_path / "home").write_text("not a folder: the service cannot start, Kira only explains")
    for command in (("kira.terminal", "-p", "ciao", "--json"), ("kira.cli", "-p", "ciao", "--json"),
                    ("kira", "doctor"), ("kira.cli", "doctor")):
        result = subprocess.run([sys.executable, "-m", *command], cwd=project, env=env,
                                capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert "planted" not in result.stderr, result.stderr[-2000:]
        assert loaded(project) == [], command
