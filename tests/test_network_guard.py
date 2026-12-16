"""The tests' network guard: nothing leaves this computer, and an attempt fails the session.

Addresses are from the documentation ranges (RFC 5737), which belong to nobody.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from kira.ui import releases

OUTSIDE = "203.0.113.7"
CONFTEST = Path(__file__).with_name("conftest.py")


def mine(register, request):
    return [what for what, test in register if test.startswith(request.node.nodeid + " ")]


def test_a_connection_outside_is_refused_and_written_down(blocked_network, request):
    with pytest.raises(OSError, match="Test blocked"):
        socket.create_connection((OUTSIDE, 443), timeout=1)
    with pytest.raises(OSError, match="Test blocked"):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"https://{OUTSIDE}/v1/diagnostics", timeout=1)
    assert mine(blocked_network, request) == [f"{OUTSIDE}:443", "name lookup example.com", f"{OUTSIDE}:443"]
    # This computer and the names that never resolve are not written down.
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("telemetry.invalid", 443)
    assert socket.getaddrinfo("localhost", 80) and socket.getaddrinfo("127.0.0.1", 80)
    assert len(mine(blocked_network, request)) == 3


def test_the_tests_and_their_children_run_with_kira_network_local():
    assert os.environ["KIRA_NETWORK"] == "local" and releases.local_network_only()
    assert os.environ["KIRA_CLOUD_PORTAL_URL"] == os.environ["KIRA_CLOUD_GATEWAY_URL"] == "http://127.0.0.1:9"


def test_kira_cloud_stays_on_this_computer_whatever_the_shell_says(tmp_path):
    """A KIRA_CLOUD_*_URL (or KIRA_NETWORK) left in the caller's shell never reaches the tests."""
    shutil.copy(CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "test_addresses.py").write_text(
        "import os\n\n"
        "import conftest\n\n"
        "def test_addresses():\n"
        "    assert os.environ['KIRA_NETWORK'] == 'local'\n"
        "    assert os.environ['KIRA_CLOUD_PORTAL_URL'] == 'http://127.0.0.1:9'\n"
        "    assert os.environ['KIRA_CLOUD_GATEWAY_URL'] == 'http://127.0.0.1:8123/v1'\n"
        "    for value, local in (('http://127.0.0.1:9', True), ('http://[::1]:8080/', True),\n"
        "                         ('http://localhost/', True), ('https://cloud.example.com', False),\n"
        "                         ('http://0.0.0.0:9', False), ('', False), ('http://203.0.113.7/', False),\n"
        "                         ('http://127.0.0.1.example.com/', False)):\n"
        "        assert conftest._loopback_url(value) is local, value\n",
        encoding="utf-8")
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "KIRA_NETWORK": "",
                   "KIRA_CLOUD_PORTAL_URL": "https://cloud.example.com",  # another host: replaced
                   "KIRA_CLOUD_GATEWAY_URL": "http://127.0.0.1:8123/v1"}  # a local server: kept
    completed = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)],
                               cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=180,
                               check=False)
    output = completed.stdout + completed.stderr
    assert completed.returncode == 0 and "1 passed" in output, output


class _Hello(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


def test_kira_network_local_keeps_kiras_client_on_this_computer(blocked_network, request, monkeypatch):
    # Refused by Kira's own client, before any lookup or connection: the guard sees nothing.
    with releases.http_client() as client, pytest.raises(httpx.ConnectError, match="KIRA_NETWORK=local"):
        client.get(f"https://{OUTSIDE}/v1/diagnostics")
    with releases.http_client(timeout=2) as client, pytest.raises(httpx.ConnectError, match="KIRA_NETWORK=local"):
        client.get("https://api.github.com/repos/x/y/releases/latest")
    assert mine(blocked_network, request) == []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Hello)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with releases.http_client() as client:
            assert client.get(f"http://127.0.0.1:{server.server_address[1]}/").text == "ok"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
    # Without the variable the client is the ordinary one; here the guard still refuses.
    monkeypatch.delenv("KIRA_NETWORK")
    assert not releases.local_network_only()
    with releases.http_client() as client, pytest.raises(httpx.ConnectError):
        client.get(f"https://{OUTSIDE}/")
    assert mine(blocked_network, request) == [f"{OUTSIDE}:443"]


def test_a_session_with_an_attempt_outside_fails_and_names_the_test(tmp_path):
    shutil.copy(CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "test_leak.py").write_text(
        "import socket\n\n"
        "def test_patch_that_did_not_take():\n"
        "    try:\n"
        f"        socket.create_connection(('{OUTSIDE}', 443), timeout=1)\n"
        "    except OSError:\n"
        "        pass  # the code under test swallowed the error: the test itself passes\n",
        encoding="utf-8")
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)],
                               cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=180,
                               check=False)
    output = completed.stdout + completed.stderr
    assert "1 passed" in output, output
    assert completed.returncode == pytest.ExitCode.TESTS_FAILED, output
    assert f"{OUTSIDE}:443" in output and "test_leak.py::test_patch_that_did_not_take" in output
