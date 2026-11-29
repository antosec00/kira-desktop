"""Claude Code when its optional extra is absent, as in the packages and the Windows installer.

Unlike the other Claude Code tests these run whether or not ``claude_agent_sdk``
is installed: the import is made to fail.
"""

import sys

import pytest

from kira.backends import claude_code
from kira.backends.claude_code import ClaudeCodeBackend
from kira.domain.contracts import KiraError


@pytest.fixture
def without_extra(monkeypatch):
    # A None entry makes "import claude_agent_sdk" raise ImportError.
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)


@pytest.mark.parametrize("platform", ["win32", "linux"])
async def test_missing_extra_is_reported_even_with_claude_on_path(tmp_path, monkeypatch, without_extra,
                                                                   platform):
    monkeypatch.setattr(claude_code.sys, "platform", platform)
    monkeypatch.setattr(claude_code.shutil, "which",
                        lambda name, *args, **kwargs: str(tmp_path / "claude.exe") if name == "claude" else None)
    started = []
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    backend = ClaudeCodeBackend(runtime, client_factory=lambda **kwargs: started.append(kwargs))

    discovered = await backend.discover()

    assert discovered["available"] is False and discovered["models"] == []
    assert discovered["error_code"] == "CLAUDE_CODE_MISSING"
    assert "uv sync" not in discovered["error"] and "Providers guide" in discovered["error"]
    assert not started and not list(runtime.iterdir())


def test_missing_extra_refuses_admission_as_unavailable(without_extra):
    with pytest.raises(KiraError) as error:
        claude_code.require_sdk()
    assert error.value.code == "UNAVAILABLE"
