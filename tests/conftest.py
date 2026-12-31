"""Shared test configuration: keep the suite independent of the developer's environment."""

import errno
import ipaddress
import os
import re
import socket
import subprocess
import time
import urllib.parse

# ------------------------------------------------------------------------ the network guard
# Before any Kira module is imported: the tests reach 127.0.0.1, ::1 and localhost only.
#
# - In this process every other connection and name lookup is refused and written down with
#   the test that tried it; the session fails at the end if anything was written down. A
#   replacement that «does not take» (a test patching a name the code no longer uses) is then
#   a visible failure, not a report sent to the real service.
# - Child processes (the service, ``kira`` in a terminal) inherit KIRA_NETWORK=local: Kira's
#   own release and report client refuses every other host there, and the update notice and
#   the telemetry ping stay off. Kira Cloud's portal and gateway point at a closed local port,
#   always on this computer: a value from the caller's shell that names another host is
#   replaced (see _KIRA_CLOUD_ADDRESSES below). Tests that check the built-in addresses remove
#   these variables themselves.
os.environ["KIRA_NETWORK"] = "local"

#: Every blocked attempt of this session: (what was tried, the test that tried it).
BLOCKED_NETWORK: list[tuple[str, str]] = []
_LOCAL_NAMES = {"localhost", "localhost.", "ip6-localhost", "ip6-loopback"}


def _local_host(host) -> bool:
    """A loopback address or name; also the unspecified address, which only binds or means this computer."""
    if host is None:
        return True
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    host = str(host).strip().lower()
    if host in _LOCAL_NAMES or host == "":
        return True
    try:
        address = ipaddress.ip_address(host.split("%")[0].strip("[]"))
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    return address.is_loopback or address.is_unspecified or bool(mapped and mapped.is_loopback)


def _loopback_url(value: str) -> bool:
    """A URL whose host is this computer's loopback (an empty or unspecified host is not)."""
    try:
        host = urllib.parse.urlsplit(value).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


#: Kira Cloud's portal and gateway in the tests and their children: a closed local port, or a
#: local server the caller chose (a loopback URL is kept); never another host.
_KIRA_CLOUD_ADDRESSES = ("KIRA_CLOUD_PORTAL_URL", "KIRA_CLOUD_GATEWAY_URL")
for _name in _KIRA_CLOUD_ADDRESSES:
    if not _loopback_url(os.environ.get(_name, "")):
        os.environ[_name] = "http://127.0.0.1:9"


def _numeric(host) -> bool:
    """An address written out: no lookup leaves, the connection itself is checked."""
    try:
        ipaddress.ip_address(str(host.decode() if isinstance(host, (bytes, bytearray)) else host).split("%")[0])
    except (ValueError, UnicodeError):
        return False
    return True


def _never_resolves(host) -> bool:
    """A name under .invalid (RFC 6761) never resolves: answered here, no query leaves."""
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    return isinstance(host, str) and host.strip().lower().rstrip(".").endswith(".invalid")


def _blocked(what: str, *, lookup: bool = False) -> OSError:
    test = os.environ.get("PYTEST_CURRENT_TEST", "(outside a test)")
    BLOCKED_NETWORK.append((what, test))
    message = f"Test blocked: no connection to {what} (only 127.0.0.1, ::1, localhost)"
    return socket.gaierror(socket.EAI_NONAME, message) if lookup else OSError(errno.ENETUNREACH, message)


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_sendto = socket.socket.sendto
_real_getaddrinfo = socket.getaddrinfo


def _check_address(sock, address) -> None:
    if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
        return
    if _never_resolves(address[0]):
        raise socket.gaierror(socket.EAI_NONAME, f"{address[0]} does not resolve")
    if not _local_host(address[0]):
        raise _blocked(f"{address[0]}:{address[1] if len(address) > 1 else '?'}")


def _guarded_connect(self, address):
    _check_address(self, address)
    return _real_connect(self, address)


def _guarded_connect_ex(self, address):
    _check_address(self, address)
    return _real_connect_ex(self, address)


def _guarded_sendto(self, data, *rest):
    if rest:
        _check_address(self, rest[-1])
    return _real_sendto(self, data, *rest)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if _never_resolves(host):
        raise socket.gaierror(socket.EAI_NONAME, f"{host} does not resolve")
    if not _local_host(host) and not _numeric(host):
        raise _blocked(f"name lookup {host}", lookup=True) from None
    return _real_getaddrinfo(host, *args, **kwargs)


socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
socket.socket.sendto = _guarded_sendto  # type: ignore[method-assign]
socket.getaddrinfo = _guarded_getaddrinfo


def _blocked_network_fixture(request):
    """The session's register of refused attempts. A test that is refused on purpose (the guard's
    own tests) reads its entries here; they are taken out when it ends, nobody else's are."""
    yield BLOCKED_NETWORK
    BLOCKED_NETWORK[:] = [entry for entry in BLOCKED_NETWORK if not entry[1].startswith(request.node.nodeid + " ")]


def pytest_sessionfinish(session, exitstatus):
    if BLOCKED_NETWORK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    if not BLOCKED_NETWORK:
        return
    terminalreporter.section("network guard: connections the tests tried and were refused", red=True)
    terminalreporter.write_line("A test reached for an address outside this computer. Point it at a local "
                                "server or a .invalid name; a patch on the wrong name does not stop the call.",
                                red=True)
    for what, test in BLOCKED_NETWORK:
        terminalreporter.write_line(f"  {what}  <-  {test}", red=True)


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
PROVIDERS_OF_041 = {f"{name}_enabled": name not in {"openai_api", "openai_compatible", "claude_api", "kira_local"}
                    for name in ("ollama", "codex", "openai_chatgpt", "openai_api", "deepseek_account", "deepseek_web",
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


blocked_network = pytest.fixture(_blocked_network_fixture)


@pytest.fixture
def builtin_kira_cloud_addresses(monkeypatch):
    """Kira Cloud at its built-in addresses, for tests whose fake transport answers by host name.

    Their requests never leave: the fake transport answers them in this process.
    """
    monkeypatch.delenv("KIRA_CLOUD_PORTAL_URL", raising=False)
    monkeypatch.delenv("KIRA_CLOUD_GATEWAY_URL", raising=False)
