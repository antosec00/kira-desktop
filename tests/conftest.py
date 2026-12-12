"""Shared test configuration: keep the suite independent of the developer's environment."""

import os
import re
import subprocess
import time

# Qt reads the platform when the first application object is created. Without
# this, a test run from a desktop session opens real windows and uses the
# real clipboard. An explicit choice by the caller still wins.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

_SENSITIVE_ENVIRONMENT = re.compile(r"(?:token|password|secret|api[_-]?key|authorization|cookie)", re.I)
_XDG_DIRECTORIES = {"XDG_CONFIG_HOME": "config", "XDG_DATA_HOME": "data", "XDG_STATE_HOME": "state",
                    "XDG_CACHE_HOME": "cache", "XDG_RUNTIME_DIR": "run"}


@pytest.fixture(scope="session", autouse=True)
def _scrub_sensitive_environment():
    """The service redactor protects credential-like environment values.

    A developer's or CI runner's own tokens would otherwise be redacted out of
    synthetic fixtures and make assertions depend on the machine. Tests that
    exercise the redactor set their own values explicitly.
    """
    removed = {key: os.environ.pop(key) for key in list(os.environ) if _SENSITIVE_ENVIRONMENT.search(key)}
    try:
        yield
    finally:
        os.environ.update(removed)


@pytest.fixture(scope="session", autouse=True)
def _isolated_user_environment(tmp_path_factory):
    """Point per-user locations, the session bus and the time zone at test values.

    Kira, Qt and the translation compiler keep caches and state below the XDG
    directories, shared with an installed Kira. Tests use private temporary
    ones, an unreachable D-Bus session and UTC. KIRA_HOME and HOME are left as
    the caller set them; short names keep Unix socket paths within their limit.
    """
    root = tmp_path_factory.mktemp("env")
    with pytest.MonkeyPatch.context() as patch:
        for name, folder in _XDG_DIRECTORIES.items():
            directory = root / folder
            directory.mkdir()
            directory.chmod(0o700)
            patch.setenv(name, str(directory))
        patch.setenv("DBUS_SESSION_BUS_ADDRESS", f"unix:path={root / 'no-session-bus'}")
        patch.setenv("TZ", "UTC")
        _tzset()
        try:
            yield root
        finally:
            patch.undo()
            _tzset()


def _tzset() -> None:
    """Apply TZ to the time functions. ``time.tzset`` exists only on Unix: on Windows the C
    runtime reads TZ once at start, so the suite keeps the PC's own time zone there (the
    child processes it starts still inherit TZ=UTC)."""
    tzset = getattr(time, "tzset", None)
    if tzset is not None:
        tzset()


class _NoDetachedService:
    """kira.client's view of subprocess, without the detached service start.

    ensure_service() starts a background `kira.service.server` when nothing
    answers on the socket. That service picks its profile from the inherited
    environment, not from the test's Paths, and outlives the test. Connecting to
    a running fixture service never reaches this call.
    """

    def __getattr__(self, name):
        return getattr(subprocess, name)

    @staticmethod
    def Popen(*args, **kwargs):
        raise RuntimeError("Tests must not start a detached Kira service; "
                           "connect to a fixture service or patch ensure_service")


@pytest.fixture(scope="session", autouse=True)
def _no_detached_service():
    import kira.client

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(kira.client, "subprocess", _NoDetachedService())
        yield


@pytest.fixture(autouse=True)
def _restore_application_font():
    """create_engine() sets the application font; later tests must not inherit it."""
    from PySide6.QtGui import QFont, QGuiApplication

    application = QGuiApplication.instance()
    saved = QFont(application.font()) if isinstance(application, QGuiApplication) else None
    yield
    if saved is not None and isinstance(QGuiApplication.instance(), QGuiApplication):
        QGuiApplication.setFont(saved)


def pytest_configure(config):
    config.addinivalue_line("markers", "fresh_profile: decide new profiles as Kira does "
                            "(every provider off and the first-start choice)")


@pytest.fixture(scope="session", autouse=True)
def _profiles_start_as_upgrades():
    """A test's empty profile keeps the providers of Kira 0.41 on, as an upgraded profile does.

    Most tests use a provider right away and were written when providers started on.
    Tests of the first start, of providers that are off and of the profile check itself
    use ``@pytest.mark.fresh_profile`` and see what a new installation sees. Session
    scoped, so services started by module fixtures see it too.
    """
    import kira.domain.provider_choice as choice

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(choice, "kira_real_profile_is_new", choice.profile_is_new, raising=False)
        patch.setattr(choice, "profile_is_new", lambda paths: False)
        yield


@pytest.fixture(autouse=True)
def _fresh_profiles(request, monkeypatch):
    if request.node.get_closest_marker("fresh_profile") is not None:
        import kira.domain.provider_choice as choice

        monkeypatch.setattr(choice, "profile_is_new", choice.kira_real_profile_is_new)


#: The providers Kira 0.41 had on in a profile without choices: every regular one.
PROVIDERS_OF_041 = {f"{name}_enabled": name not in {"openai_compatible", "claude_api", "kira_local"}
                    for name in ("ollama", "codex", "openai_chatgpt", "deepseek_account", "deepseek_web",
                                 "claude_code", "google_cloud", "openrouter", "kira_cloud",
                                 "openai_compatible", "kira_local", "claude_api")}


@pytest.fixture(autouse=True)
def _workspaces_know_the_providers_of_041(request, monkeypatch):
    """An interface without a service knows which providers are on only from settings.get.

    Interface tests that never answer it see the providers an upgraded profile has on,
    as they did when the interface kept that choice itself. Tests marked
    ``fresh_profile`` start with nothing known, as a real start does.
    """
    if request.node.get_closest_marker("fresh_profile") is not None:
        return
    from kira.ui import controller

    original = controller.Workspace.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._settings = {**PROVIDERS_OF_041, **self._settings}

    monkeypatch.setattr(controller.Workspace, "__init__", init)
