"""Portable checks on the macOS preview builder; no downloads or signing."""

import os
from pathlib import Path
import plistlib
import re
import sys
import tomllib

import pytest

from scripts import build_macos as build
from scripts.check_macos import fingerprint, isolated_environment

ROOT = Path(__file__).resolve().parents[1]


def test_preview_is_a_versioned_native_desktop():
    info = plistlib.loads(plistlib.dumps(build.info_plist()))
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert info["CFBundleExecutable"] == "Kira Desktop"
    assert info["CFBundlePackageType"] == "APPL"
    assert info["CFBundleShortVersionString"] == version
    assert info["LSMinimumSystemVersion"] == "15.0"
    assert build.DMG_NAME == f"kira-desktop_{version}_macos_arm64_preview.dmg"
    assert "aarch64-apple-darwin" in build.ARCHIVE
    assert re.fullmatch("[0-9a-f]{64}", build.SHA256)
    assert build.LOCK == ROOT / "packaging/requirements.lock.txt"


def test_invalid_python_archive_never_unpacked(tmp_path):
    archive = tmp_path / build.ARCHIVE
    archive.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="cache"):
        build.runtime_archive(tmp_path)
    with pytest.raises(ValueError, match="unverified"):
        build.unpack_runtime(archive, tmp_path, tmp_path / "Contents")
    assert not (tmp_path / "Contents").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="macOS uses POSIX framework symlinks")
def test_flattened_qt_framework_is_restored_inside_the_bundle(tmp_path):
    frame = tmp_path / "PySide6/Qt/lib/QtCore.framework"
    version = frame / "Versions/A"
    (version / "Resources").mkdir(parents=True)
    (version / "QtCore").write_bytes(b"fixture")
    with pytest.raises(ValueError, match="Incomplete"):
        build.normalize_frameworks(tmp_path)
    (version / "Resources/Info.plist").write_bytes(b"fixture")
    (frame / "Resources").mkdir()
    (frame / "Resources/extra").write_text("extra")
    assert build.normalize_frameworks(tmp_path) == [frame]
    assert (frame / "QtCore").samefile(version / "QtCore")
    assert (frame / "Resources/extra").read_text() == "extra"
    assert (frame / "Versions/Current").readlink() == Path("A")
    assert all(f.resolve().is_relative_to(frame) for f in frame.rglob("*"))
    original = fingerprint(tmp_path)
    (version / "QtCore").write_bytes(b"changed")
    assert fingerprint(tmp_path) != original


def test_installed_probe_has_no_user_profile_or_cloud_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("KIRA_HOME", "outside")
    monkeypatch.setenv("KIRA_CLOUD_TOKEN", "unused")
    env = isolated_environment(tmp_path)
    assert "KIRA_CLOUD_TOKEN" not in env and env["KIRA_NETWORK"] == "local"
    for key in ("KIRA_HOME", "HOME", "CLOUDSDK_CONFIG", "CODEX_HOME", "PYTHONPATH", "PYTHONHOME"):
        assert Path(env[key]).parent == tmp_path
    assert "site-packages" not in env["PATH"]
    assert os.environ["KIRA_HOME"] == "outside"


def test_preview_action_is_manual_and_exports_only_ciphertext():
    content = (ROOT / ".github/workflows/macos-package.yml").read_text()
    assert "  workflow_dispatch:" in content and "  push:" not in content
    assert "contents: read" in content and "contents: write" not in content
    assert "os: [macos-15, macos-26]" in content
    assert "scripts/check_macos.py" in content
    assert "cms -encrypt" in content and "path: dist/preview.cms" in content
    assert "secrets." not in content
    assert "gh release" not in content


def test_finder_flags_do_not_change_the_signed_bundle():
    # dmgbuild applies these flags with SetFile after the bundle is signed.
    builder = (ROOT / "scripts/build_macos.py").read_text()
    assert '"hide_extensions"' not in builder and '"hide"' not in builder


def test_packaging_removes_other_interpreters_bytecode_and_preserves_sources(tmp_path):
    module = tmp_path / "shiboken6"
    cache = module / "__pycache__"
    cache.mkdir(parents=True)
    (module / "_config.py").write_text("value = 1")
    (cache / "_config.cpython-313.pyc").write_bytes(b"fixture")
    (tmp_path / ".lock").touch()
    build.prune_wheels(tmp_path)
    assert not list(tmp_path.rglob("__pycache__"))
    assert not (tmp_path / ".lock").exists()
    assert (module / "_config.py").read_text() == "value = 1"


def test_folder_usage_reasons_are_localized_and_limited(tmp_path):
    build.localize_prompts(tmp_path)
    info = build.info_plist()
    allowed = {"NSDesktopFolderUsageDescription", "NSDocumentsFolderUsageDescription",
               "NSDownloadsFolderUsageDescription", "NSNetworkVolumesUsageDescription",
               "NSRemovableVolumesUsageDescription"}
    assert {key for key in info if key.endswith("UsageDescription")} == allowed
    it, en = (plistlib.loads((tmp_path / f"{lang}.lproj/InfoPlist.strings").read_bytes())
              for lang in ("it", "en"))
    assert set(it) == set(en) == allowed
    assert all(it[key] == info[key] and en[key] and it[key] != en[key] for key in allowed)
