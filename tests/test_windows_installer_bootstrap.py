"""The Windows installer runs no shell or downloaded script and installs only verified files."""

from __future__ import annotations

import hashlib
import importlib.util
import re
import shutil
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = ("powershell", "invoke-expression", "invoke-restmethod", "invoke-webrequest",
             "executionpolicy", "bypass", "downloadstring", "downloadfile", "webclient",
             "httpclient", "webrequest", "bitsadmin", "certutil", "cmd.exe", "http://", "https://")


@pytest.fixture(scope="module")
def build_windows():
    spec = importlib.util.spec_from_file_location("kira_build_windows_bootstrap",
                                                  ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def installed_sources(build_windows, tmp_path):
    """Everything the installer itself runs: its C# and the Python files it places."""
    build_windows._write_launchers(tmp_path, "")
    build_windows._write_post_install_script(tmp_path)
    sources = {"KiraSetup.cs": build_windows.installer_source("1.2.3")}
    for path in sorted(tmp_path.iterdir()):
        if path.is_file():
            sources[path.name] = path.read_text(encoding="utf-8", errors="replace")
    return sources


def test_installer_runs_no_shell_and_no_downloaded_script(installed_sources):
    assert {"KiraSetup.cs", "setup_windows_env.py", "launch_kira.pyw"} <= set(installed_sources)
    for name, text in installed_sources.items():
        lowered = text.lower()
        for word in FORBIDDEN:
            assert word not in lowered, (name, word)
        assert not re.search(r"\biex\b|\birm\b|\biwr\b", lowered), name


def test_first_install_uses_the_bundled_uv_and_hash_locked_wheels(build_windows):
    source = build_windows.installer_source("1.2.3")
    calls = re.findall(r'RunTool\(uv, "([^"]*)"', source)
    assert calls == [f"venv --managed-python --python {build_windows.WINDOWS_PYTHON} --clear venv",
                     "pip install --python venv\\\\Scripts\\\\python.exe --require-hashes "
                     "--only-binary :all: -r requirements.lock.txt"]
    assert re.fullmatch(r"3\.12\.\d+", build_windows.WINDOWS_PYTHON)
    assert 'Path.Combine(installDir, @"tools\\uv.exe")' in source
    # A failed step removes the incomplete environment, so the next run starts again.
    assert 'Directory.Delete(Path.Combine(installDir, "venv"), true);' in source
    assert "p.ExitCode != 0" in source and "UseShellExecute = false" in source
    assert "UseShellExecute = true" not in source
    assert "1.2.3 è stato installato con successo" in source
    # mcs binds Trim('x') to an overload .NET Framework lacks: the installer would not start.
    assert not re.search(r"\.(Trim|TrimStart|TrimEnd|Split)\('.'\)", source)


def test_build_script_downloads_only_the_pinned_uv_archive(build_windows):
    script = (ROOT / "scripts/build_windows.py").read_text()
    urls = set(re.findall(r"https?://[^\s\"')]+", script))
    assert urls == {"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/"}
    assert build_windows.UV_WINDOWS_ARCHIVE_URL == (
        f"https://github.com/astral-sh/uv/releases/download/{build_windows.UV_VERSION}/"
        "uv-x86_64-pc-windows-msvc.zip")
    assert re.fullmatch(r"[0-9a-f]{64}", build_windows.UV_WINDOWS_ARCHIVE_SHA256)
    assert build_windows.UV_LICENSE.is_file()
    assert "Astral Software Inc." in build_windows.UV_LICENSE.read_text()


def fake_archive(path: Path) -> str:
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("uv.exe", b"MZ synthetic uv")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_uv_archive_is_refused_unless_its_digest_matches(build_windows, tmp_path):
    source = tmp_path / "source.zip"
    digest = fake_archive(source)
    with pytest.raises(RuntimeError, match="does not match the pinned"):
        build_windows.fetch_uv_archive(tmp_path / "cache", source.as_uri(), "0" * 64)
    assert not list((tmp_path / "cache").iterdir())
    fetched = build_windows.fetch_uv_archive(tmp_path / "cache", source.as_uri(), digest)
    assert fetched.read_bytes() == source.read_bytes()
    # A cached copy is checked again before use; a different file is never staged.
    with pytest.raises(RuntimeError, match="not the pinned uv archive"):
        build_windows._stage_uv(tmp_path / "stage", fetched)


def test_staged_uv_comes_from_the_verified_archive(build_windows, tmp_path, monkeypatch):
    archive = tmp_path / "uv.zip"
    monkeypatch.setattr(build_windows, "UV_WINDOWS_ARCHIVE_SHA256", fake_archive(archive))
    build_windows._stage_uv(tmp_path / "stage", archive)
    assert (tmp_path / "stage/tools/uv.exe").read_bytes() == b"MZ synthetic uv"
    assert (tmp_path / "stage/tools/uv-LICENSE.txt").read_text() == build_windows.UV_LICENSE.read_text()


@pytest.mark.skipif(shutil.which("uv") is None, reason="exports from uv.lock with uv")
def test_exported_requirements_are_hash_locked_runtime_dependencies_only(build_windows, tmp_path):
    target = tmp_path / "requirements.lock.txt"
    build_windows._export_requirements(target)
    text = target.read_text()
    names = set(re.findall(r"^([a-z0-9][a-z0-9_.-]*)==", text, re.M))
    assert {"pyside6-essentials", "playwright", "wasmtime", "pydantic"} <= names
    for name in ("claude-agent-sdk", "mcp", "opentelemetry-api"):
        assert name not in names
    # No header: it would carry the build machine's path into the installer.
    assert not text.startswith("#")
    entries = re.split(r"\n(?=[a-z0-9])", text.strip())
    assert entries and all("--hash=sha256:" in entry for entry in entries)
    committed = (ROOT / "packaging/requirements.lock.txt").read_text().splitlines()
    assert text.splitlines() == committed[2:]
