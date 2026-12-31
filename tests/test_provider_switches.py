"""Every provider off on a new profile, unchanged on an upgrade, never contacted while off."""

import json
import os
import shutil
import socket
import sqlite3
import tempfile
from pathlib import Path

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.provider_choice import (installer_preferences, legacy_disabled_backends, profile_is_new,
                                         setup_state)
from kira.domain.providers import OPT_IN_PROVIDERS, PROVIDER_SWITCHES, PROVIDERS
from kira.service.server import Service
from kira.ui.preferences import DEFAULTS, KNOWN_BACKENDS

pytestmark = pytest.mark.fresh_profile


def profile(root: Path) -> Paths:
    return Paths(*(root / part for part in ("config", "data", "state", "runtime")))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# -- the profile check ------------------------------------------------------------------------
def test_the_interface_and_the_service_know_the_same_providers():
    assert KNOWN_BACKENDS == PROVIDERS and len(PROVIDERS) == 13
    assert set(OPT_IN_PROVIDERS) == {"openai_api", "openai_compatible", "claude_api", "kira_local"}
    assert all(PROVIDER_SWITCHES[name] == f"{name}_enabled" for name in PROVIDERS)


def test_an_empty_or_missing_profile_is_new(tmp_path):
    assert profile_is_new(profile(tmp_path / "missing"))
    paths = profile(tmp_path / "empty")
    paths.ensure()
    assert profile_is_new(paths)


def test_what_is_written_before_the_first_start_is_not_a_trace(tmp_path):
    paths = profile(tmp_path)
    paths.ensure()
    write(paths.data / "kira.lock", "")
    write(paths.data / "installation_id", "2f1d1f3e-6d0b-4c47-9b39-1c63c4b5f1a2\n")
    write(paths.state / "service.log", "started\n")
    write(paths.state / "service.previous.log", "started\n")
    (paths.data / "artifacts").mkdir(exist_ok=True)
    # The Windows installer's privacy page: every preference at its default but this one.
    write(paths.config / "ui.json", json.dumps({**DEFAULTS, "anonymous_telemetry": False}))
    assert profile_is_new(paths)
    write(paths.config / "ui.json", json.dumps({"anonymous_telemetry": True}))
    assert profile_is_new(paths)


def test_what_kira_update_writes_before_the_first_start_is_not_a_trace(tmp_path):
    # «kira update» (or its notice) as the very first command: the last check, the «updating»
    # mark, the downloaded package and a download left half way; systemd's stop record.
    paths = profile(tmp_path)
    paths.ensure()
    write(paths.state / "update-check.json", '{"checked_at": 1, "version": "0.48.0", "url": ""}')
    write(paths.state / "updating.json", '{"pid": 1, "started": "", "at": 1}')
    write(paths.state / "service-stop.json", '{"result": "exit-code"}')
    write(paths.data / "updates" / "kira-terminal_0.48.0_ubuntu24.04_amd64.deb", "package")
    write(paths.data / "updates" / ".kira-terminal_0.48.0_ubuntu24.04_amd64.deb.0123abcd.part", "half")
    write(paths.data / "updates" / "kira-desktop_0.48.0_windows_amd64_setup.exe", "installer")
    assert profile_is_new(paths)


@pytest.mark.parametrize("trace", [
    "data/update-check.json", "state/updates/update-check.json", "config/updating.json",
    "state/.update-check.json.4242", "data/updates/notes.txt", "data/updates/kira-terminal_0.48.0.deb.sig",
    "data/updates/folder/kira-terminal_0.48.0_ubuntu24.04_amd64.deb", "data/service-stop.json",
])
def test_the_same_names_elsewhere_are_traces(tmp_path, trace):
    paths = profile(tmp_path)
    paths.ensure()
    write(tmp_path / trace, "x")
    assert not profile_is_new(paths)


def test_the_downloads_folder_counts_only_as_a_real_folder(tmp_path):
    paths = profile(tmp_path / "link")
    paths.ensure()
    (tmp_path / "elsewhere").mkdir()
    (paths.data / "updates").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert not profile_is_new(paths)

    paths = profile(tmp_path / "file-link")
    paths.ensure()
    (paths.data / "updates").mkdir()
    (paths.data / "updates" / "kira-terminal_0.48.0_ubuntu24.04_amd64.deb").symlink_to(tmp_path / "x.deb")
    assert not profile_is_new(paths)

    paths = profile(tmp_path / "many")
    paths.ensure()
    (paths.data / "updates").mkdir()
    for number in range(5001):
        (paths.data / "updates" / f"kira-terminal_0.{number}.0_ubuntu24.04_amd64.deb").touch()
    assert not profile_is_new(paths)


def test_the_window_socket_counts_only_where_the_window_listens():
    # No XDG_RUNTIME_DIR and no KIRA_HOME: the runtime folder is inside the state folder, and
    # the window listens there before it starts the service.
    root = Path(tempfile.mkdtemp(prefix="kps-"))
    try:
        paths = Paths(root / "c", root / "d", root / "s", root / "s" / "runtime")
        paths.ensure()
        listening = socket.socket(socket.AF_UNIX)
        try:
            listening.bind(str(paths.runtime / "window.sock"))
            assert profile_is_new(paths)
            other = socket.socket(socket.AF_UNIX)
            try:
                other.bind(str(paths.state / "window.sock"))  # not the runtime folder
                assert not profile_is_new(paths)
            finally:
                other.close()
                (paths.state / "window.sock").unlink()
        finally:
            listening.close()
        (paths.runtime / "window.sock").unlink()
        write(paths.runtime / "window.sock", "not a socket")
        assert not profile_is_new(paths)
    finally:
        shutil.rmtree(root)


@pytest.mark.parametrize("trace", [
    "data/kira.sqlite3", "data/kira.sqlite3-wal", "config/openrouter/account.json",
    "config/kira_cloud/account.json", "config/claude-api/account.json", "config/drafts.json",
    "data/projects/one/file.txt", "state/local-engine/llama-server.log", "data/artifacts/a.png",
    "state/reported_errors.json",
])
def test_any_trace_of_an_earlier_kira_is_an_upgrade(tmp_path, trace):
    paths = profile(tmp_path)
    paths.ensure()
    write(tmp_path / trace, "x")
    assert not profile_is_new(paths)


@pytest.mark.parametrize("content", [
    json.dumps({**DEFAULTS, "language": "en"}),           # a choice made in Kira
    json.dumps({**DEFAULTS, "onboarding_complete": True}),
    json.dumps({**DEFAULTS, "disabled_backends": ["codex"]}),
    json.dumps({**DEFAULTS, "something_new": 1}),        # a key of another version
    "{not json", "[]", "", json.dumps({"anonymous_telemetry": "no"}),
])
def test_preferences_of_a_person_or_that_cannot_be_read_are_an_upgrade(tmp_path, content):
    paths = profile(tmp_path)
    paths.ensure()
    write(paths.config / "ui.json", content)
    assert not profile_is_new(paths)


def test_links_large_and_unreadable_profiles_are_upgrades(tmp_path):
    paths = profile(tmp_path / "link")
    paths.ensure()
    (paths.config / "ui.json").symlink_to(tmp_path / "elsewhere.json")
    assert not profile_is_new(paths)

    paths = profile(tmp_path / "big")
    paths.ensure()
    write(paths.config / "ui.json", json.dumps({**DEFAULTS, "anonymous_telemetry": False}) + " " * 20000)
    assert not profile_is_new(paths)

    paths = profile(tmp_path / "folder-link")
    paths.ensure()
    (paths.state / "local-engine").symlink_to(tmp_path, target_is_directory=True)
    assert not profile_is_new(paths)

    paths = profile(tmp_path / "file-instead-of-folder")
    paths.config.parent.mkdir(parents=True)
    paths.config.write_text("x")
    assert not profile_is_new(paths)

    if os.geteuid() != 0:
        paths = profile(tmp_path / "closed")
        paths.ensure()
        (paths.state / "closed").mkdir()
        (paths.state / "closed").chmod(0)
        try:
            assert not profile_is_new(paths)
        finally:
            (paths.state / "closed").chmod(0o700)


def test_installer_preferences_follow_the_interface_defaults():
    assert installer_preferences(dict(DEFAULTS))
    assert installer_preferences({**DEFAULTS, "anonymous_telemetry": False})
    assert not installer_preferences({**DEFAULTS, "default_permission": "full_access"})


def test_the_legacy_hub_choice_is_read_as_kira_041_read_it(tmp_path):
    write(tmp_path / "ui.json", json.dumps({"disabled_backends": ["codex", "deepseek_web"]}))
    assert legacy_disabled_backends(tmp_path) == ["codex", "deepseek_web"]
    # 0.41 refused a list with every provider (and duplicates or unknown names): none off.
    for value in (list(PROVIDERS), ["codex", "codex"], ["nope"], "codex", None):
        write(tmp_path / "ui.json", json.dumps({"disabled_backends": value}))
        assert legacy_disabled_backends(tmp_path) == []
    write(tmp_path / "ui.json", "{broken")
    assert legacy_disabled_backends(tmp_path) == []


def test_an_unknown_recorded_decision_never_opens_the_first_start():
    assert setup_state("new") == "new"
    assert setup_state("chosen") == "chosen"
    for value in ("NEW", None, 1, "", ["new"]):
        assert setup_state(value) == "upgrade"


# -- the service --------------------------------------------------------------------------------
class Recorder:
    """A backend factory that records every provider the service tries to build."""

    def __init__(self) -> None:
        self.built: list[str] = []

    def __call__(self, name, config):
        self.built.append(name)
        raise AssertionError(f"provider {name} must not be built")


async def started(paths: Paths, factory=None) -> Service:
    service = Service(paths, backend_factory=factory)
    await service.start()
    return service


@pytest.fixture
def folder():
    # Short paths: the service socket has a length limit.
    with tempfile.TemporaryDirectory(prefix="kps-") as directory:
        yield Path(directory)


async def test_a_new_profile_starts_with_every_provider_off_and_contacts_none(folder):
    recorder = Recorder()
    service = await started(profile(folder), recorder)
    try:
        settings = service.settings()
        assert settings["provider_setup"] == "new"
        assert all(settings[flag] is False for flag in PROVIDER_SWITCHES.values())
        for name in PROVIDERS:
            catalog = await service.dispatch("backend.discover", {"backend": name})
            assert catalog["available"] is False and catalog["error_code"] == "PROVIDER_DISABLED"
            assert catalog["disabled"] is True
            with pytest.raises(KiraError) as refused:
                await service.dispatch("backend.login", {"backend": name})
            assert refused.value.code in {"PROVIDER_DISABLED", "INVALID_ARGUMENT"}
            with pytest.raises(KiraError) as refused:
                service._backend(name)
            assert refused.value.code == "PROVIDER_DISABLED"
            with pytest.raises(KiraError) as refused:
                await service.prepare_provider(name, {})
            assert refused.value.code == "PROVIDER_DISABLED"
        for name in ("codex", "openai_chatgpt", "openai_api", "ollama", "claude_code", "google_cloud",
                     "deepseek_account", "openrouter", "kira_cloud"):
            with pytest.raises(KiraError, match="off") as refused:
                await service.dispatch("backend.usage", {"backend": name})
            assert refused.value.code == "PROVIDER_DISABLED"
        for name in ("kira_cloud", "openrouter", "deepseek_account", "google_cloud", "kira_local"):
            with pytest.raises(KiraError) as refused:
                await service.dispatch("backend.account", {"backend": name, "action": "status"})
            assert refused.value.code == "PROVIDER_DISABLED"
        # The API providers can prepare their local files while they are off.
        status = await service.dispatch("backend.account", {"backend": "claude_api", "action": "status"})
        assert status["api_key_configured"] is False
        project = (await service.dispatch("project.create", {"name": "P", "root": str(folder),
                                                             "permission": "read_only"}))["project"]
        with pytest.raises(KiraError) as refused:
            await service.dispatch("session.create", {"project_id": project["id"], "backend": "ollama",
                                                      "model": "m", "settings": {}})
        assert refused.value.code == "PROVIDER_DISABLED"
        assert recorder.built == []
    finally:
        await service.close()


async def test_the_decision_is_taken_once_and_a_choice_is_kept(folder):
    paths = profile(folder)
    service = await started(paths)
    try:
        result = await service.dispatch("settings.update", {"ollama_enabled": True})
        assert result["settings"]["ollama_enabled"] is True
        assert result["settings"]["provider_setup"] == "chosen"
        await service.dispatch("settings.update", {"ollama_enabled": False, "kira_cloud_enabled": True})
    finally:
        await service.close()
    # Not a new profile any more, and nothing is reset or turned on again.
    assert not profile_is_new(paths)
    service = await started(paths)
    try:
        settings = service.settings()
        assert settings["provider_setup"] == "chosen"
        assert settings["ollama_enabled"] is False and settings["kira_cloud_enabled"] is True
        assert [name for name in PROVIDERS if settings[PROVIDER_SWITCHES[name]]] == ["kira_cloud"]
    finally:
        await service.close()


async def test_every_provider_can_be_turned_off_again(folder):
    service = await started(profile(folder))
    try:
        await service.dispatch("settings.update", {"codex_enabled": True})
        result = await service.dispatch("settings.update", {"codex_enabled": False})
        assert not any(result["settings"][flag] for flag in PROVIDER_SWITCHES.values())
        with pytest.raises(KiraError) as refused:
            await service.dispatch("settings.update", {"codex_enabled": "yes"})
        assert refused.value.code == "INVALID_ARGUMENT"
        # The decision itself is the service's: no client writes it.
        with pytest.raises(KiraError):
            await service.dispatch("settings.update", {"provider_setup": "upgrade"})
    finally:
        await service.close()


async def earlier_database(paths: Paths, settings: dict[str, object]) -> None:
    """A database of Kira 0.41: full schema, its own settings, no decision and no new switches."""
    service = await started(paths)
    await service.close()
    db = sqlite3.connect(paths.db)
    db.execute("DELETE FROM settings")
    for key, value in settings.items():
        db.execute("INSERT INTO settings VALUES (?,?)", (key, json.dumps(value)))
    db.commit()
    db.close()


async def test_an_upgrade_keeps_what_kira_041_showed_as_on(folder):
    paths = profile(folder)
    await earlier_database(paths, {"claude_api_enabled": True, "kira_local_enabled": True,
                             "ollama_url": "http://127.0.0.1:11434"})
    write(paths.config / "ui.json", json.dumps({**DEFAULTS, "disabled_backends": ["codex", "kira_local"]}))
    service = await started(paths)
    try:
        settings = service.settings()
        assert settings["provider_setup"] == "upgrade"
        on = [name for name in PROVIDERS if settings[PROVIDER_SWITCHES[name]] is True]
        # Regular providers on except the one hidden in the Hub; optional ones as their settings,
        # except Kira Local, which the Hub showed as off.
        assert on == ["ollama", "openai_chatgpt", "deepseek_account", "deepseek_web", "claude_code",
                      "google_cloud", "kira_cloud", "claude_api", "openrouter"]
    finally:
        await service.close()


async def test_an_upgrade_without_preferences_has_the_regular_providers_on(folder):
    paths = profile(folder)
    await earlier_database(paths, {})
    service = await started(paths)
    try:
        settings = service.settings()
        assert settings["provider_setup"] == "upgrade"
        assert [name for name in PROVIDERS if not settings[PROVIDER_SWITCHES[name]]] == [
            "openai_api", "openai_compatible", "kira_local", "claude_api"]
    finally:
        await service.close()


async def test_a_profile_with_only_a_saved_key_is_an_upgrade(folder):
    paths = profile(folder)
    paths.ensure()
    write(paths.config / "openrouter" / "account.json", "{}")
    service = await started(paths)
    try:
        assert service.settings()["provider_setup"] == "upgrade"
        assert service.settings()["openrouter_enabled"] is True
    finally:
        await service.close()


async def test_a_damaged_decision_is_an_upgrade_that_keeps_the_switches(folder):
    paths = profile(folder)
    await earlier_database(paths, {"provider_setup": "maybe", "ollama_enabled": False, "codex_enabled": True})
    service = await started(paths)
    try:
        settings = service.settings()
        assert settings["provider_setup"] == "upgrade"
        assert settings["ollama_enabled"] is False and settings["codex_enabled"] is True
        assert settings["kira_cloud_enabled"] is True
    finally:
        await service.close()


async def test_turning_providers_on_and_off_waits_only_for_that_providers_work(folder):
    service = await started(profile(folder))
    try:
        await service.dispatch("settings.update", {"codex_enabled": True, "ollama_enabled": True})
        project = (await service.dispatch("project.create", {"name": "P", "root": str(folder),
                                                             "permission": "read_only"}))["project"]
        db = service.store.db
        db.execute("INSERT INTO sessions VALUES ('s1',?, 'codex','m','{}',NULL,'2026-01-01')", (project["id"],))
        db.execute("INSERT INTO runs (id, session_id, request_id, prompt, state, created_at, updated_at) "
                   "VALUES ('r1','s1','q1','p','running','2026-01-01','2026-01-01')")
        # Another provider can change while Codex works; Codex itself cannot be turned off.
        result = await service.dispatch("settings.update", {"ollama_enabled": False, "kira_cloud_enabled": True})
        assert result["settings"]["ollama_enabled"] is False
        with pytest.raises(KiraError) as refused:
            await service.dispatch("settings.update", {"codex_enabled": False})
        assert refused.value.code == "BUSY"
        db.execute("UPDATE runs SET state='completed' WHERE id='r1'")
        result = await service.dispatch("settings.update", {"codex_enabled": False})
        assert result["settings"]["codex_enabled"] is False
    finally:
        await service.close()
