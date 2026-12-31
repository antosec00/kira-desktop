"""Exercise the private first boot and the boundaries of its installer supervisor."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

from kira import __version__

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "packaging/windows/kira_setup.py"


@pytest.fixture
def helper():
    spec = importlib.util.spec_from_file_location("setup_under_test", HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("reason", ["crash", "timeout", "missing", "no_ack", "ready"])
def test_probe_is_bounded_and_does_not_inherit_the_profile(helper, monkeypatch, tmp_path, reason):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "existing"))
    monkeypatch.setenv("QT_PLUGIN_PATH", "synthetic")
    inspected = []

    def supervise(argv, **kwargs):
        env = kwargs["env"]
        scratch = Path(kwargs["cwd"])
        assert "OPENAI_API_KEY" not in env and "QT_PLUGIN_PATH" not in env
        assert env["KIRA_HOME"] == str(scratch / "profile")
        assert env["KIRA_NETWORK"] == "local" and env["QT_QPA_PLATFORM"] == "offscreen"
        assert not kwargs.get("shell") and kwargs["timeout"] == 60
        assert argv[1:3] == ["-I", "-B"] and argv[-2:] == [__version__, "desktop"]
        inspected.append(scratch)
        if reason == "timeout":
            raise subprocess.TimeoutExpired(argv, 60)
        if reason == "missing":
            raise FileNotFoundError
        if reason in {"ready", "crash"}:
            (scratch / "ready").touch()
        return subprocess.CompletedProcess(argv, 1 if reason == "crash" else 0)

    monkeypatch.setattr(subprocess, "run", supervise)
    result = helper.main(["verify-start", str(ROOT / "src"), __version__, "desktop"])
    assert (result == 0) == (reason == "ready")
    assert len(inspected) == 1 and not inspected[0].exists()
    assert not (tmp_path / "existing").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a POSIX build interpreter and its isolated environment")
@pytest.mark.parametrize("edition", ["desktop", "terminal"])
def test_real_startup_rejects_mismatched_version_without_touching_user_data(helper, tmp_path, monkeypatch, edition):
    if edition == "desktop":
        pytest.importorskip("PySide6")
    profile = tmp_path / "profile"
    monkeypatch.setenv("KIRA_HOME", str(profile))
    assert helper.verify_start(str(ROOT / "src"), __version__, edition) == 0
    assert helper.verify_start(str(ROOT / "src"), "0.0.0", edition) != 0
    assert os.environ["KIRA_HOME"] == str(profile) and not profile.exists()


def test_draft_channel_is_explicit_and_unpublished():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert "default: stable" in workflow
    assert "beta)" in workflow and "preview=true" in workflow
    assert '--draft --prerelease="$preview"' in workflow
    assert "--draft=false" not in workflow
    assert "isPrerelease" in workflow and "isDraft" in workflow
    assert "releases/download/$TAG/install." in workflow
