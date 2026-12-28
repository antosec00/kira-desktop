"""The installation commands (packaging/install/, filled by scripts/build_install_scripts.py).

install.sh runs for real with dash, against a server of the test on a fixed port of 127.0.0.1
and with a key made for this test run (never the release's): the packages are small files of
random bytes, and apt, sudo and dpkg-query are stand-ins that write down what they were asked.
The real packages, apt and sudo are in scripts/check_install_script.py (containers). For
install.ps1 the template's rules are checked here and its syntax with pwsh when there is one;
its runs are in Windows Sandbox (see the folder of the installation command's proposal).
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import http.server
import json
import os
import shlex
import pty
import re
import select
import shutil
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_install_scripts  # noqa: E402

VERSION = "0.48.0"
REPOSITORY = "antosec00/kira-desktop"
PORT = 18437  # fixed, on 127.0.0.1 only
SERVER = f"http://127.0.0.1:{PORT}"
NAMES = build_install_scripts.LINUX_FILES + build_install_scripts.WINDOWS_FILES
TOOLS = ("sh", "dash", "awk", "sed", "head", "tail", "tr", "wc", "cut", "grep", "stat", "cat", "chmod",
         "mktemp", "rm", "sleep", "true", "false", "mv", "basename", "sha256sum", "openssl", "curl", "wget", "env", "ls",
         "kill", "dpkg")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")

pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("dash") is None
                                or shutil.which("openssl") is None or shutil.which("curl") is None
                                or shutil.which("dpkg") is None,
                                reason="needs dash, openssl, curl and dpkg")


def run_openssl(*argv: str) -> None:
    subprocess.run(["openssl", *argv], check=True, capture_output=True)


def fixture_deb_guard() -> str:
    """Run the same staging/checksum logic as the current user, using only the fixture APT."""
    return (build_install_scripts.DEB_GUARD.read_text().strip()
            .replace("PATH=/usr/sbin:/usr/bin:/sbin:/bin", 'PATH="$FAKE_BIN"')
            .replace('[ "$(/usr/bin/id -u)" = 0 ] || invalid', ":")
            .replace("for parent in /var /var/cache /var/cache/apt /var/cache/apt/archives",
                     'for parent in "$FAKE_STAGE"')
            .replace('"$(/usr/bin/stat -c %u -- "$parent")" != 0',
                     '"$(/usr/bin/stat -c %u -- "$parent")" != "$(/usr/bin/id -u)"')
            .replace("/var/cache/apt/archives/kira-XXXXXXXX", '"$FAKE_STAGE/kira.XXXXXXXX"')
            .replace("/usr/bin/apt install", '"$FAKE_BIN/apt" install')
            .replace("/usr/bin/apt-get install", '"$FAKE_BIN/apt" install'))


@pytest.fixture(scope="module")
def release(tmp_path_factory) -> Path:
    """A release of the test: packages of random bytes, the scripts, SHA256SUMS signed with a key of this run."""
    base = tmp_path_factory.mktemp("release")
    folder = base / REPOSITORY / "releases/download" / f"v{VERSION}"
    folder.mkdir(parents=True)
    for index, name in enumerate(NAMES):
        (folder / name).write_bytes(os.urandom(200_000 + index * 1000))
    keys = base / "keys"
    keys.mkdir()
    run_openssl("genpkey", "-algorithm", "ed25519", "-out", str(keys / "private.pem"))
    run_openssl("pkey", "-in", str(keys / "private.pem"), "-pubout", "-out", str(keys / "public.pem"))
    run_openssl("genpkey", "-algorithm", "ed25519", "-out", str(keys / "other.pem"))
    build_install_scripts.build(folder, folder, VERSION, REPOSITORY, [keys / "public.pem"])
    shell = folder / "install.sh"
    original = shlex.quote(build_install_scripts.DEB_GUARD.read_text().strip())
    text = shell.read_text()
    assert text.count(original) == 1
    shell.write_text(text.replace(original, shlex.quote(fixture_deb_guard()))
                     .replace("ADMIN_SUDO=/usr/bin/sudo", "ADMIN_SUDO=sudo")
                     .replace("INSTALLED_DEB_GUARD=/usr/libexec/kira/install-deb", 'INSTALLED_DEB_GUARD="$FAKE_GUARD"'))
    sign(folder, keys / "private.pem")
    return base


def sign(folder: Path, key: Path) -> None:
    lines = []
    for name in (*NAMES, "install.sh", "install.ps1"):
        lines.append(f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n")
    (folder / "SHA256SUMS").write_text("".join(lines))
    run_openssl("pkeyutl", "-sign", "-inkey", str(key), "-rawin", "-in", str(folder / "SHA256SUMS"),
                "-out", str(folder / "SHA256SUMS.sig"))


@pytest.fixture(scope="module")
def server(release):
    """The release's files on 127.0.0.1:PORT, with the paths of GitHub's downloads."""
    handler = functools.partial(Quiet, directory=str(release))
    try:
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    except OSError as error:
        pytest.skip(f"port {PORT} of 127.0.0.1 is busy: {error}")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield release
    httpd.shutdown()
    httpd.server_close()


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - the base class's name
        pass


def release_folder(release: Path) -> Path:
    return release / REPOSITORY / "releases/download" / f"v{VERSION}"


FAKE_DPKG_QUERY = r"""#!/bin/sh
# dpkg-query -W -f=FORMAT PACKAGE: the stand-in's state, one line «package version».
for package in "$@"; do :; done
line=$(grep "^$package " "$FAKE_STATE" 2>/dev/null) || exit 1
printf 'installed %s\n' "${line#* }"
"""
FAKE_SUDO = r"""#!/bin/sh
printf 'sudo %s\n' "$*" >> "$FAKE_LOG"
# FAKE_SUDO: ok (NOPASSWD), remembers (a password: -n refuses until -v has taken it, then it is
# remembered), anything else (sudo lets nothing in).
state=${FAKE_SUDO:-ok}
if [ "$state" = remembers ]; then
  if [ "$1" = -v ]; then : > "$FAKE_LOG.remembered"; exit 0; fi
  if [ -e "$FAKE_LOG.remembered" ]; then state=ok; fi
fi
case $1 in
  -n|-v) [ "$state" = ok ] || exit 1; [ "$1" = -v ] && exit 0; shift ;;
  -u) shift 2; export FAKE_AS_PERSON=yes ;;
esac
[ "$state" = ok ] || exit 1
exec "$@"
"""
FAKE_APT = r"""#!/bin/sh
# apt install [-y] [--no-remove] FILE: installs the stand-in package named by FILE.
echo "apt $*" >> "$FAKE_LOG"
for argument in "$@"; do file=$argument; done
case $file in */kira-desktop_*) package=kira-desktop other=kira-terminal ;;
              */kira-terminal_*) package=kira-terminal other=kira-desktop ;; *) exit 100 ;; esac
[ -r "$file" ] || { echo "cannot read $file"; exit 100; }
if grep -q "^$other " "$FAKE_STATE" 2>/dev/null; then
  case " $* " in *" --no-remove "*) echo "E: would remove $other"; exit 100 ;; esac
fi
[ "${FAKE_APT:-ok}" = ok ] || { echo "E: dpkg failed"; exit 100; }
grep -v -e "^$other " -e "^$package " "$FAKE_STATE" > "$FAKE_STATE.new" 2>/dev/null || true
echo "$package $FAKE_VERSION" >> "$FAKE_STATE.new"
mv "$FAKE_STATE.new" "$FAKE_STATE"
"""
FAKE_ID = r"""#!/bin/sh
if [ "$1" = -u ] && [ -n "${FAKE_UID:-}" ]; then echo "$FAKE_UID"; exit 0; fi
exec /usr/bin/id "$@"
"""
FAKE_UNAME = r"""#!/bin/sh
case $1 in -m) echo "${FAKE_ARCH:-x86_64}" ;; -s) echo Linux ;; *) exec /usr/bin/uname "$@" ;; esac
"""
FAKE_KIRA = r"""#!/bin/sh
echo "$(basename "$0") $*" >> "$FAKE_LOG"
# The service of the person who ran sudo ends when they stop it (sudo -u, see FAKE_SUDO).
if [ "$1" = stop-service ] && [ "${FAKE_AS_PERSON:-}" = yes ] && [ -n "${FAKE_SERVICE_PID:-}" ]; then
  kill "$FAKE_SERVICE_PID"
fi
case "$1 ${FAKE_STOP:-}" in
  "stop-service window") echo '{"error": {"code": "WINDOW_OPEN", "message": "open"}}' >&2; exit 1 ;;
  "stop-service busy") echo '{"error": {"code": "BUSY", "message": "busy"}}' >&2; exit 1 ;;
esac
echo '{"stopping": false, "running": false}'
"""
UBUNTU = 'NAME="Ubuntu"\nVERSION_ID="{v}"\nID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu {v} LTS"\n'


class Machine:
    """A computer of the test: what is installed, which tools exist, what apt and sudo did."""

    def __init__(self, root: Path, *, without: tuple[str, ...] = (), os_release: str = UBUNTU.format(v="24.04"),
                 installed: dict[str, str] | None = None) -> None:
        self.root = root
        self.bin = root / "bin"
        self.bin.mkdir(parents=True)
        for tool in TOOLS:
            found = shutil.which(tool)
            if found and tool not in without:
                (self.bin / tool).symlink_to(found)
        for name, text in (("dpkg-query", FAKE_DPKG_QUERY), ("sudo", FAKE_SUDO), ("apt", FAKE_APT),
                           ("id", FAKE_ID), ("uname", FAKE_UNAME), ("kira", FAKE_KIRA),
                           ("kira-desktop", FAKE_KIRA)):
            if name not in without:
                (self.bin / name).write_text(text)
                (self.bin / name).chmod(0o755)
        self.state = root / "state"
        self.state.write_text("".join(f"{package} {version}\n" for package, version in (installed or {}).items()))
        self.log = root / "log"
        self.log.write_text("")
        self.os_release = root / "os-release"
        self.os_release.write_text(os_release)
        self.tmp = root / "tmp"
        self.tmp.mkdir()
        self.guard = root / "installed-guard"
        self.guard.touch(mode=0o755)

    def env(self, **extra: str) -> dict[str, str]:
        env = {"PATH": str(self.bin), "HOME": str(self.root), "LANG": "it_IT.UTF-8", "NO_COLOR": "1",
               "KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_OS_RELEASE": str(self.os_release),
               "FAKE_STATE": str(self.state), "FAKE_LOG": str(self.log), "FAKE_VERSION": VERSION, "TERM": "xterm",
               "FAKE_BIN": str(self.bin), "FAKE_GUARD": str(self.guard), "FAKE_STAGE": str(self.tmp)}
        env.update(extra)
        return {key: value for key, value in env.items() if value is not None}

    def installed(self) -> dict[str, str]:
        return dict(line.split(" ", 1) for line in self.state.read_text().splitlines() if line)

    def calls(self) -> list[str]:
        return self.log.read_text().replace(fixture_deb_guard(), "<verified-deb-guard>").splitlines()


@pytest.fixture
def machine(tmp_path):
    def make(**kwargs) -> Machine:
        return Machine(tmp_path / f"m{len(list(tmp_path.iterdir()))}", **kwargs)
    return make


def script(release: Path) -> Path:
    return release_folder(release) / "install.sh"


def leftovers() -> set[str]:
    return {path.name for path in Path("/tmp").glob("kira.*")}


def test_administrative_guard_checks_the_staged_stream_and_cleans_up(machine):
    m = machine()
    package = "kira-terminal_example.deb"
    payload = b"ordinary package fixture"
    checksum = hashlib.sha256(payload).hexdigest()
    (m.bin / "apt").write_text(
        '#!/bin/sh\nfor file in "$@"; do :; done\nprintf "%s\\n" "$file" >> "$FAKE_LOG"\n'
        '/usr/bin/sha256sum < "$file" > "$FAKE_STATE"\n')
    argv = ["/bin/sh", "-c", fixture_deb_guard(), "kira-install-deb", "install", package, checksum]
    changed = subprocess.run(argv, input=b"other fixture", env=m.env(), capture_output=True)
    assert changed.returncode and not m.log.read_text() and not list(m.tmp.iterdir())
    ok = subprocess.run(argv, input=payload, env=m.env(), capture_output=True)
    assert ok.returncode == 0, ok.stderr
    stage = Path(m.log.read_text().strip())
    assert stage.parent.parent == m.tmp and stage.name == package
    assert m.state.read_text().split()[0] == checksum and not stage.parent.exists()


def run(release: Path, machine: Machine, *args: str, shell: str = "dash", **env: str) -> subprocess.CompletedProcess:
    """`curl … | sh -s -- ARGS` without a terminal: the script on standard input, no /dev/tty."""
    with script(release).open("rb") as stream:
        return subprocess.run([shutil.which(shell) or shell, "-s", "--", *args], stdin=stream, capture_output=True,
                              text=True, env=machine.env(**env), timeout=60, start_new_session=True,
                              cwd=machine.root)


def run_in_terminal(release: Path, machine: Machine, *args: str, answers: list[str], redirect: str = "",
                    **env: str) -> str:
    """The same in a terminal (a pseudo-terminal that is /dev/tty); ``answers`` are typed in turn.
    With ``redirect`` standard output goes to that file (`curl … | sh > log`)."""
    master, slave = pty.openpty()

    def controlling_terminal() -> None:
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    command = f"cat {script(release)} | dash -s -- {' '.join(args)}" + (f" > {redirect}" if redirect else "")
    process = subprocess.Popen(["/bin/sh", "-c", command], stdin=slave, stdout=slave, stderr=slave,
                               env=machine.env(**env), preexec_fn=controlling_terminal, cwd=machine.root)
    os.close(slave)
    output = b""
    pending = list(answers)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
            text = ANSI.sub("", output.decode("utf-8", "replace"))
            if pending and (text.rstrip().endswith(("[1]:", "[s/N]", "[y/N]"))):
                os.write(master, (pending.pop(0) + "\n").encode())
        elif process.poll() is not None:
            break
    process.wait(timeout=10)
    os.close(master)
    return ANSI.sub("", output.decode("utf-8", "replace")) + f"\n[exit {process.returncode}]"


# ------------------------------------------------------------------------------ the scripts


def test_install_sh_is_posix_sh_for_sh_and_dash(release):
    for shell in ("sh", "dash"):
        subprocess.run([shell, "-n", str(script(release))], check=True)
    subprocess.run(["sh", "-n", str(ROOT / "packaging/install/install.sh")], check=True)
    text = script(release).read_text()
    assert "eval " not in text and "local " not in text and "[[" not in text
    # One block between { and }, run by its last command: a script cut anywhere runs nothing.
    code = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert code[0] == "{" and code[-2:] == ['main "$@"', "}"]


def test_a_script_cut_anywhere_runs_nothing(server, machine):
    data = script(server).read_bytes()
    assert data.endswith(b"\n}\n")
    # Every 401st byte, and each of the last 40 but the final newline (without it the script is whole).
    cuts = sorted(set(range(0, len(data), 401)) | {len(data) - k for k in range(2, 40)})
    m = machine()
    for cut in cuts:
        result = subprocess.run(["dash", "-s", "--", "--desktop"], input=data[:cut], capture_output=True,
                                env=m.env(), timeout=30, start_new_session=True, cwd=m.root)
        assert m.calls() == [] and result.stdout == b"", (len(data) - cut, result.stdout[-200:])
    assert m.installed() == {}


def test_the_template_alone_refuses_to_run(machine, tmp_path):
    m = machine()
    result = subprocess.run(["dash", str(ROOT / "packaging/install/install.sh")], capture_output=True, text=True,
                            env=m.env(), timeout=30, start_new_session=True)
    assert result.returncode == 1 and "stampo" in result.stderr


def test_the_scripts_carry_version_checksums_and_key(release):
    folder = release_folder(release)
    sh, ps1 = (folder / "install.sh").read_text(), (folder / "install.ps1").read_bytes()
    assert f"KIRA_VERSION='{VERSION}'" in sh and f"KIRA_REPOSITORY='{REPOSITORY}'" in sh
    for name in build_install_scripts.LINUX_FILES:
        digest = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        assert f"{name} {digest} {(folder / name).stat().st_size}" in sh
    public = (release / "keys/public.pem").read_text().strip()
    assert public in sh
    assert ps1.isascii() and b"\r\n" in ps1 and b"\n" not in ps1.replace(b"\r\n", b"")
    for name in build_install_scripts.WINDOWS_FILES:
        digest = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        assert f"{name} {digest}".encode() in ps1
    assert not re.search(rb"@[A-Z]+@", ps1) and not re.search(r"@[A-Z]+@", sh)
    # The texts come back whole: «è» travels as \u00e8.
    assert b"\\u00e8 installata" in ps1


def test_the_build_refuses_a_key_that_is_not_ed25519(tmp_path):
    rsa = tmp_path / "rsa.pem"
    run_openssl("genpkey", "-algorithm", "rsa", "-pkeyopt", "rsa_keygen_bits:1024", "-out", str(tmp_path / "r.pem"))
    run_openssl("pkey", "-in", str(tmp_path / "r.pem"), "-pubout", "-out", str(rsa))
    with pytest.raises(SystemExit, match="Ed25519"):
        build_install_scripts.public_key(rsa)


def test_the_build_needs_every_package(tmp_path, release):
    (tmp_path / "assets").mkdir()
    with pytest.raises(SystemExit, match="missing"):
        build_install_scripts.build(tmp_path / "assets", tmp_path / "out", VERSION, REPOSITORY,
                                    [release / "keys/public.pem"])


def test_the_release_key_is_the_one_built_into_kira():
    from kira.ui import releases

    assert build_install_scripts.public_key(build_install_scripts.KEYS[0]) == releases.RELEASE_PUBLIC_KEY.strip()
    assert build_install_scripts.default_repository() == releases.REPOSITORY


def test_install_ps1_keeps_its_rules():
    text = (ROOT / "packaging/install/install.ps1").read_text(encoding="utf-8")
    body = text[:text.index(build_install_scripts.TEXTS_BEGIN)] + text[text.index(build_install_scripts.TEXTS_END):]
    assert body.isascii()
    assert "Invoke-Expression" not in text and "iex " not in body.replace("| iex", "")
    # Never closes the window of `irm | iex`: exit only when run as a file.
    code = [line.split("#")[0] for line in body.splitlines()]
    assert [line for line in code if re.search(r"(^|[;{]\s*)exit\b", line.strip())] \
        == ['if ($Kira.AsFile -and $KiraStatus -ne 0) { exit $KiraStatus }']
    assert "Get-FileHash" in text and "/REPLACEDESKTOP" in text and "'/S'" in text
    assert "$env:USERNAME" not in text and "C:\\Users" not in text


needs_pwsh = pytest.mark.skipif(shutil.which("pwsh") is None, reason="pwsh is not installed")


def pwsh(command: str, *, env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    environment = {**os.environ, "LANG": "en_US.UTF-8", "NO_COLOR": "1", **(env or {})}
    environment.pop("KIRA_INSTALL_TEST_SERVER", None)
    environment.update({key: value for key, value in (env or {}).items()})
    return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True,
                          text=True, timeout=180, env=environment, cwd=cwd)


@needs_pwsh
def test_install_ps1_parses_in_pwsh(release):
    for path in (release_folder(release) / "install.ps1", ROOT / "packaging/install/install.ps1"):
        command = ("$errors = $null; [System.Management.Automation.Language.Parser]::ParseFile("
                   f"'{path}', [ref]$null, [ref]$errors) | Out-Null; if ($errors) {{ $errors; exit 1 }}")
        subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", command], check=True, timeout=120)


# The person's session before and after the script: their variables, the functions, the TLS setting.
SESSION = r"""
$Yes = 42; $Help = 'mine'; $Terminal = 't'; $Desktop = 'd'
Set-StrictMode -Version Latest
[Net.ServicePointManager]::SecurityProtocol = '@PROTOCOL@'
$variables = @(Get-Variable | ForEach-Object Name)
$functions = @(Get-ChildItem function: | ForEach-Object Name)
@RUN@
$after = [ordered]@{
  alive = $true
  variables = @(Get-Variable | ForEach-Object Name | Where-Object { $variables -notcontains $_ -and $_ -ne 'variables' -and $_ -ne 'functions' })
  functions = @(Get-ChildItem function: | ForEach-Object Name | Where-Object { $functions -notcontains $_ })
  mine = @("$Yes", "$Help", "$Terminal", "$Desktop")
  protocol = [string][Net.ServicePointManager]::SecurityProtocol
}
'@@@' + ($after | ConvertTo-Json -Compress)
"""


def session(run: str, protocol: str = "SystemDefault", **env: str) -> dict:
    result = pwsh(SESSION.replace("@RUN@", run).replace("@PROTOCOL@", protocol), env=env)
    found = [line for line in result.stdout.splitlines() if line.startswith("@@@")]
    assert found, result.stdout + result.stderr
    after = json.loads(found[-1][3:])
    after["output"] = result.stdout + result.stderr
    return after


def without_windows_checks(release: Path, tmp_path: Path, *, checksum: str = "",
                           installer: str = "  throw 'Start-Process failed (test)'",
                           more: tuple[tuple[str, str], ...] = ()) -> Path:
    """A copy for tests only: the check of Windows skipped (this is Linux), the installer never
    started (by default Start-Process fails, as an unforeseen error), optionally a wrong checksum
    and ``more`` replacements."""
    text = (release_folder(release) / "install.ps1").read_text()
    for old, new in (("  if ([Environment]::OSVersion.Version.Major -lt 10) {", "  if ($false) {"),
                     ("function Invoke-KiraInstaller([string]$Path, [string[]]$Arguments) {",
                      "function Invoke-KiraInstaller([string]$Path, [string[]]$Arguments) {\r\n" + installer),
                     *more):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    if checksum:
        name = "kira-terminal_windows_amd64_setup.exe"
        line = next(line for line in text.splitlines() if line.startswith(name + " "))
        text = text.replace(line, f"{name} {checksum} {line.split()[2]}")
    path = tmp_path / "install.ps1"
    path.write_text(text, newline="")
    return path


@needs_pwsh
@pytest.mark.parametrize("protocol", ["SystemDefault", "Tls13"])
def test_irm_iex_leaves_the_session_as_it_was(server, tmp_path, protocol):
    # The real script stops at the system check here (this is not Windows): nothing may stay.
    after = session(f"Get-Content -Raw '{release_folder(server) / 'install.ps1'}' | iex", protocol)
    assert after["alive"] and after["variables"] == [] and after["functions"] == [], after
    assert after["mine"] == ["42", "mine", "t", "d"] and after["protocol"] == protocol
    # The same through the download, the checksum and an unforeseen error of Start-Process.
    path = without_windows_checks(server, tmp_path)
    after = session(f"Get-Content -Raw '{path}' | iex", protocol,
                    KIRA_INSTALL_TEST_SERVER=SERVER, KIRA_INSTALL_TEST_ARCH="AMD64")
    assert "Checksum verified" in after["output"], after["output"]
    assert "Unexpected error: Start-Process failed (test)" in after["output"]
    assert "Nothing was changed." in after["output"]
    assert after["alive"] and after["variables"] == [] and after["functions"] == [], after
    assert after["mine"] == ["42", "mine", "t", "d"] and after["protocol"] == protocol


@needs_pwsh
def test_options_reach_the_script_block_as_file_and_as_script_block(server, tmp_path):
    path = release_folder(server) / "install.ps1"
    for arguments, code in ((["-Help"], 0), (["-Terminal", "-Desktop"], 2), (["-Bad"], 2), (["-Destkop"], 2),
                            (["-Desktop:$false"], 2), (["-Desktop", "False"], 2), (["-Yes", "x"], 2)):
        result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(path), *arguments],
                                capture_output=True, text=True, timeout=120, env={**os.environ, "LANG": "en_US.UTF-8"})
        assert result.returncode == code, (arguments, result.stdout, result.stderr)
        if code == 2 and arguments != ["-Terminal", "-Desktop"]:
            assert "Not a valid option" in result.stdout and "Nothing was changed." in result.stdout, result.stdout
    for arguments in ("-Bogus", "-Desktop:$false", "-Terminal:$true"):
        refused = pwsh(f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) {arguments}; 'alive'")
        assert "Not a valid option" in refused.stdout and refused.stdout.rstrip().endswith("alive"), refused.stdout
    help_text = pwsh(f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Help; 'alive'").stdout
    assert "Installs Kira 0.48.0" in help_text and "-Desktop" in help_text and help_text.rstrip().endswith("alive")
    both = pwsh(f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Terminal -Desktop; 'alive'")
    assert "Choose -Terminal or -Desktop" in both.stdout + both.stderr and both.stdout.rstrip().endswith("alive")


@needs_pwsh
def test_a_wrong_checksum_on_windows_installs_nothing_and_deletes_the_file(server, tmp_path):
    path = without_windows_checks(server, tmp_path, checksum="0" * 64)
    before = leftovers()
    result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(path), "-Terminal"],
                            capture_output=True, text=True, timeout=120,
                            env={**os.environ, "LANG": "en_US.UTF-8", "NO_COLOR": "1",
                                 "KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_ARCH": "AMD64"})
    assert result.returncode == 1, result.stdout + result.stderr
    assert "checksum does not match" in result.stdout and "Start-Process failed" not in result.stdout
    assert leftovers() == before


@needs_pwsh
@pytest.mark.parametrize(("left", "right", "expected"), [
    ("0.48.0", "0.48.0", 0), ("0.48.0~rc1", "0.48.0", -1), ("0.48.0-rc1", "0.48.0", -1), ("0.48.0", "0.48.0~rc1", 1),
    ("0.47.0", "0.48.0~rc1", -1), ("0.9.0", "0.10.0", -1), ("0.100.0", "0.48.0", 1), ("0.48", "0.48.0", 0),
    ("0.48.0~rc1", "0.48.0~rc2", -1), ("0.48.0.0", "0.48.0", 0)])
def test_windows_versions_with_a_suffix_are_pre_releases(left, right, expected):
    text = (ROOT / "packaging/install/install.ps1").read_text(encoding="utf-8")
    function = re.search(r"(?ms)^function Compare-KiraVersion\(.*?^}$", text)
    assert function
    result = pwsh(function.group(0) + f"\nCompare-KiraVersion '{left}' '{right}'")
    assert result.stdout.strip() == str(expected), (left, right, result.stdout, result.stderr)


# Kira's processes on Windows, as Win32_Process gives them (Get-CimInstance stands in), and the
# mark of an update in the profile.
KIRA_WINDOWS = r"C:\Utenti\u\AppData\Local\Programs\Kira Desktop"
WIN_PY = KIRA_WINDOWS + r"\runtime\Scripts\python.exe"
WIN_PYW = KIRA_WINDOWS + r"\runtime\Scripts\pythonw.exe"
WIN_KIRA_DESKTOP = KIRA_WINDOWS + r"\runtime\Scripts\KiraDesktop.exe"
WIN_LAUNCHER = f'"{KIRA_WINDOWS}\\launch_kira.pyw"'
FAKE_PROCESSES = r"""
$script:KiraFake = @()
function Get-CimInstance { param($ClassName, $Filter, $ErrorAction)
  # Name LIKE 'python%' as WMI reads it (the filter of the versions before).
  if ($Filter -match "^Name LIKE '([^%']*)%'$") { $start = $Matches[1]; return @($script:KiraFake | Where-Object { $_.Name -like "$start*" }) }
  $script:KiraFake
}
function Set-KiraFake([object[]]$Rows) { $script:KiraFake = @($Rows) }
"""


NOT_KNOWN = None  # a CreationDate that Win32_Process does not give


def ps_rows(rows: list[tuple]) -> str:
    """Win32_Process's rows (identifier, parent, program, command line[, started]) in PowerShell.
    started: seconds from a moment of the test, NOT_KNOWN for none; by default the identifier
    (a process with a greater identifier started later)."""
    def quoted(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    def created(row: tuple) -> str:
        started = row[4] if len(row) > 4 else row[0]
        return "$null" if started is NOT_KNOWN else f"[datetime]::new(2026, 12, 17).AddSeconds({started})"
    return "@(" + ", ".join(
        f"[pscustomobject]@{{ ProcessId = {row[0]}; ParentProcessId = {row[1]}; ExecutablePath = {quoted(row[2])}; "
        f"CommandLine = {quoted(row[3])}; Name = {quoted(row[2].rsplit(chr(92), 1)[-1])}; "
        f"CreationDate = {created(row)} }}"
        for row in rows) + ")"


def ps_functions(*names: str) -> str:
    text = (ROOT / "packaging/install/install.ps1").read_text(encoding="utf-8")
    found = [re.search(rf"(?ms)^function {name}\b.*?^}}$", text) for name in names]
    assert all(found), names
    return "\n".join(match.group(0) for match in found if match)


WINDOW_CASES = {
    "the window from the Start menu (KiraDesktop.exe)": ([(10, 1, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -I {WIN_LAUNCHER}')],
                                                         "window"),
    "the icon by the clock (autostart)": ([(10, 1, WIN_KIRA_DESKTOP,
                                            f'"{WIN_KIRA_DESKTOP}" -I {WIN_LAUNCHER} --background')], "window"),
    "the window from pythonw.exe": ([(10, 1, WIN_PYW, f'"{WIN_PYW}" -I {WIN_LAUNCHER}')], "window"),
    "any other program of Kira's folder": ([(10, 1, KIRA_WINDOWS + r"\runtime\Scripts\other.exe", "other.exe")],
                                           "window"),
    "the service the window started": ([(20, 1, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -P -m kira.service.server')], ""),
    "the service kira started": ([(20, 1, WIN_PY, f'"{WIN_PY}" -P -m kira.service.server')], ""),
    "the service before 0.46 (without -P)": ([(20, 1, WIN_PY, f'"{WIN_PY}" -m kira.service.server')], ""),
    "kira service in the foreground": ([(20, 1, WIN_PY, f'"{WIN_PY}" -I {WIN_LAUNCHER} --kira-entry=terminal service')],
                                       ""),
    "what the service started, and what that started": ([
        (20, 1, WIN_PY, f'"{WIN_PY}" -P -m kira.service.server'),
        (21, 20, WIN_PY, f'"{WIN_PY}" -I -c "import runpy,sys"'), (22, 21, WIN_PY, f'"{WIN_PY}" -I -c x')], ""),
    # The window's parent ended (Kira's installer, the old process of a restart); the service the
    # window started got that parent's identifier, reused by Windows.
    "the window whose parent's identifier went to its service": ([
        (100, 8, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -I {WIN_LAUNCHER}', 1),
        (8, 100, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -P -m kira.service.server', 2)], "window"),
    "a helper of the service whose start is not known": ([
        (20, 1, WIN_PY, f'"{WIN_PY}" -P -m kira.service.server'),
        (21, 20, WIN_PY, f'"{WIN_PY}" -I -c x', NOT_KNOWN)], "window"),
    "kira stop-service": ([(30, 1, WIN_PY, f'"{WIN_PY}" -I {WIN_LAUNCHER} --kira-entry=terminal stop-service')], ""),
    "Kira Terminal": ([(40, 1, WIN_PY, f'"{WIN_PY}" -I {WIN_LAUNCHER} --kira-entry=terminal')], "terminal"),
    "the service and the window": ([(20, 1, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -P -m kira.service.server'),
                                    (10, 1, WIN_KIRA_DESKTOP, f'"{WIN_KIRA_DESKTOP}" -I {WIN_LAUNCHER}')], "window"),
    "Kira Terminal and the window": ([(40, 1, WIN_PY, f'"{WIN_PY}" -I {WIN_LAUNCHER} --kira-entry=terminal'),
                                      (10, 1, WIN_PYW, f'"{WIN_PYW}" -I {WIN_LAUNCHER}')], "window"),
    "a Python elsewhere that names the launcher": ([(50, 1, r"C:\Python312\python.exe",
                                                     f'"C:\\Python312\\python.exe" -I {WIN_LAUNCHER}')], ""),
    "the installer that kira update started": ([(60, 1, r"C:\Utenti\u\AppData\Local\Kira\data\updates"
                                                 r"\kira-terminal_0.48.0_windows_amd64_setup.exe",
                                                 "kira-terminal_0.48.0_windows_amd64_setup.exe /UPDATE /WAITPID=5")],
                                               "updating"),
    "the installer of this script": ([(60, 1, r"C:\Utenti\u\AppData\Local\Temp\kira.0a1b2c"
                                       r"\kira-desktop_windows_amd64_setup.exe", "setup /S")], "updating"),
    "the installer at work in Kira's folder": ([(61, 60, WIN_PYW,
                                                 f'"{WIN_PYW}" -I "{KIRA_WINDOWS}\\app\\kira_setup.py" configure')],
                                               "updating"),
    "nothing": ([], ""),
}


@needs_pwsh
def test_on_windows_the_service_is_never_a_window_and_the_window_always_is(tmp_path):
    # The service stays on after `kira` (Kira Terminal) with nothing open; the window from the
    # Start menu runs as KiraDesktop.exe.
    lines = [ps_functions("Get-KiraStateFolder", "Test-KiraMarkHeld", "Get-KiraOpen"), FAKE_PROCESSES]
    for index, (rows, _) in enumerate(WINDOW_CASES.values()):
        lines.append(f"Set-KiraFake {ps_rows(rows)}; 'case {index}=[' + (Get-KiraOpen '{KIRA_WINDOWS}') + ']'")
    result = pwsh("\n".join(lines), env={"KIRA_HOME": str(tmp_path)})
    for index, (label, (_, expected)) in enumerate(WINDOW_CASES.items()):
        assert f"case {index}=[{expected}]" in result.stdout, (label, result.stdout, result.stderr)


MARK = r"""
$mark = Join-Path $env:KIRA_HOME 'state\updating.json'
$null = New-Item -ItemType Directory -Force -Path (Split-Path $mark)
function Write-Mark($Holder, $Started, $Age) {
  $at = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - $Age
  [IO.File]::WriteAllText($mark, (@{ pid = $Holder; started = [string]$Started; at = $at } | ConvertTo-Json))
}
$mine = [string](Get-Process -Id $PID).StartTime.ToFileTime()
Write-Mark $PID $mine 5; 'held=[' + (Get-KiraOpen 'C:\Kira') + ']'
Write-Mark $PID '123' 5; 'other start=[' + (Get-KiraOpen 'C:\Kira') + ']'
Write-Mark $PID $mine 3600; 'too old=[' + (Get-KiraOpen 'C:\Kira') + ']'
Write-Mark 2147480000 $mine 5; 'ended=[' + (Get-KiraOpen 'C:\Kira') + ']'
[IO.File]::WriteAllText($mark, 'not json'); 'unreadable=[' + (Get-KiraOpen 'C:\Kira') + ']'
"""


@needs_pwsh
def test_on_windows_an_update_that_holds_the_profile_counts_as_updating(tmp_path):
    # kira update and the window mark the profile (kira.domain.updating) and hand over to a
    # detached installer: Kira is closed meanwhile, and only the mark says so.
    script_text = "\n".join([ps_functions("Get-KiraStateFolder", "Test-KiraMarkHeld", "Get-KiraOpen"),
                             FAKE_PROCESSES, MARK.replace("state\\updating.json", "state/updating.json")])
    out = pwsh(script_text, env={"KIRA_HOME": str(tmp_path)}).stdout
    for expected in ("held=[updating]", "other start=[]", "too old=[]", "ended=[]", "unreadable=[]"):
        assert expected in out, (expected, out)


FAKE_INSTALLED = r"""
function Get-ItemProperty { param($Path, $ErrorAction)
  $key = $Path.Substring($Path.LastIndexOf('\') + 1)
  $version = $global:KiraFakeInstalled[$key]
  if ($version) {
    $folder = if ($key -eq 'KiraDesktop') { 'Kira Desktop' } else { 'Kira Terminal' }
    # Without a drive: pwsh on Linux has no C: for Join-Path.
    return [pscustomobject]@{ DisplayVersion = $version; InstallLocation = "\Utenti\u\AppData\Local\Programs\$folder" }
  }
  return $null
}
"""


def installed_windows(edition: str, version: str) -> str:
    key = "KiraDesktop" if edition == "desktop" else "KiraTerminal"
    return f"$global:KiraFakeInstalled = @{{ '{key}' = '{version}' }}\n" + FAKE_INSTALLED


@needs_pwsh
@pytest.mark.parametrize(("edition", "rows", "expected"), [
    # Kira Terminal used with `kira`: its service stays on, nothing is open.
    ("terminal", [(20, 1, r"\Utenti\u\AppData\Local\Programs\Kira Terminal\runtime\Scripts\python.exe",
                   r'"\Utenti\u\AppData\Local\Programs\Kira Terminal\runtime\Scripts\python.exe" -P -m kira.service.server')],
     "updates"),
    ("desktop", [(10, 1, WIN_KIRA_DESKTOP[2:], f'"{WIN_KIRA_DESKTOP[2:]}" -I "{KIRA_WINDOWS[2:]}\\launch_kira.pyw"')],
     "Kira Desktop is open"),
    ("terminal", [(60, 1, r"C:\Utenti\u\AppData\Local\Kira\data\updates\kira-terminal_0.48.0_windows_amd64_setup.exe",
                   "setup /UPDATE /WAITPID=5")], "Kira is updating: try again shortly."),
], ids=["service of kira", "window from the Start menu", "installer of kira update"])
def test_on_windows_the_update_without_a_console_looks_at_what_is_open(server, tmp_path, edition, rows, expected):
    path = without_windows_checks(server, tmp_path)
    command = (installed_windows(edition, "0.47.0") + FAKE_PROCESSES + f"Set-KiraFake {ps_rows(rows)}\n"
               f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Yes")
    out = pwsh(command, env={"KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_ARCH": "AMD64",
                             "KIRA_HOME": str(tmp_path)})
    text = out.stdout + out.stderr
    product = "Kira Desktop" if edition == "desktop" else "Kira Terminal"
    if expected == "updates":
        assert f"{product} 0.47.0 is installed: updating it to 0.48.0." in text, text
        assert "Checksum verified" in text and "Unexpected error: Start-Process failed (test)" in text, text
        assert "is open" not in text
    else:
        assert expected in text and "Nothing was changed." in text and "Downloading" not in text, text


@needs_pwsh
def test_on_windows_the_mark_of_an_update_stops_the_script(server, tmp_path):
    path = without_windows_checks(server, tmp_path)
    mark = tmp_path / "state" / "updating.json"
    mark.parent.mkdir()
    command = (installed_windows("terminal", "0.47.0") + FAKE_PROCESSES +
               f"$at = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0\n"
               f"[IO.File]::WriteAllText('{mark}', (@{{ pid = $PID; at = $at; started = "
               f"[string](Get-Process -Id $PID).StartTime.ToFileTime() }} | ConvertTo-Json))\n"
               f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Yes")
    out = pwsh(command, env={"KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_ARCH": "AMD64",
                             "KIRA_HOME": str(tmp_path)})
    assert "Kira is updating: try again shortly." in out.stdout and "Downloading" not in out.stdout, out.stdout


@needs_pwsh
def test_on_windows_a_missing_mark_leaves_no_error_in_the_transcript(server, tmp_path):
    # Usually there is no updating.json: in a transcript (Start-Transcript, or the ones some
    # companies turn on for everybody) a Get-Item that fails leaves «TerminatingError» even when
    # caught. The script, with Kira installed and nothing open, updates it without such a line.
    path = without_windows_checks(server, tmp_path, installer=(
        "  $global:KiraFakeInstalled = @{ 'KiraTerminal' = '0.48.0' }; return 0"))
    transcript = tmp_path / "transcript.txt"
    for state in ("no folder", "an empty folder"):
        if state == "an empty folder":
            (tmp_path / "state").mkdir()
        transcript.unlink(missing_ok=True)
        command = (installed_windows("terminal", "0.47.0") + FAKE_PROCESSES +
                   f"Start-Transcript -LiteralPath '{transcript}' | Out-Null\n"
                   f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Yes\n"
                   "Stop-Transcript | Out-Null")
        out = pwsh(command, env={"KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_ARCH": "AMD64",
                                 "KIRA_HOME": str(tmp_path)})
        assert "Kira Terminal 0.48.0 is ready." in out.stdout, (state, out.stdout, out.stderr)
        text = transcript.read_text(encoding="utf-8", errors="replace")
        assert "PS>TerminatingError" not in text and "updating.json" not in text, (state, text)
    # The function alone: no mark, no error, $false.
    functions = ps_functions("Get-KiraStateFolder", "Test-KiraMarkHeld")
    command = (functions + f"\nStart-Transcript -LiteralPath '{transcript}' | Out-Null\n"
               "\"held=[$(Test-KiraMarkHeld)] errors=[$($Error.Count)]\"\nStop-Transcript | Out-Null")
    out = pwsh(command, env={"KIRA_HOME": str(tmp_path / "elsewhere")}).stdout
    assert "held=[False] errors=[0]" in out, out
    assert "PS>TerminatingError" not in transcript.read_text(encoding="utf-8", errors="replace")


def run_ps_file(path: Path, *arguments: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(path), *arguments],
                          capture_output=True, text=True, timeout=120,
                          env={**os.environ, "LANG": "en_US.UTF-8", "NO_COLOR": "1", "KIRA_INSTALL_TEST_SERVER": SERVER,
                               "KIRA_INSTALL_TEST_ARCH": "AMD64", **env})


@needs_pwsh
def test_on_windows_without_the_live_line_the_download_is_announced(server, tmp_path):
    out = run_ps_file(without_windows_checks(server, tmp_path), "-Terminal").stdout
    name = "kira-terminal_windows_amd64_setup.exe"
    assert f"Downloading {name}…" in out and out.index(f"Downloading {name}…") < out.index(f"Downloaded {name}"), out


@needs_pwsh
def test_on_windows_a_failed_write_is_not_the_network(server, tmp_path):
    write = "        try { $out.Write($buffer, 0, $read) } catch { $Kira.WriteFailed = $true; throw }"
    path = without_windows_checks(server, tmp_path, more=((
        write, write.replace("$out.Write($buffer, 0, $read)", "$out.Write($buffer, 0, $read); throw 'disk full (test)'")),))
    before = leftovers()
    result = run_ps_file(path, "-Terminal")
    assert result.returncode == 1, result.stdout
    assert ("I cannot write kira-terminal_windows_amd64_setup.exe in $env:TEMP: the disk is probably full."
            in result.stdout), result.stdout
    assert "I deleted the partial file. Free some space and try again." in result.stdout
    assert "network" not in result.stdout and leftovers() == before


@needs_pwsh
def test_on_windows_nothing_deleted_when_nothing_arrived(server, tmp_path):
    result = run_ps_file(without_windows_checks(server, tmp_path), "-Terminal",
                         KIRA_INSTALL_TEST_SERVER=f"http://127.0.0.1:{PORT + 1}")
    assert result.returncode == 1 and "did not arrive." in result.stdout, result.stdout
    assert "Try again when the network works." in result.stdout and "deleted" not in result.stdout


@needs_pwsh
def test_on_windows_an_unexpected_error_does_not_show_the_user_s_folders(server, tmp_path):
    path = without_windows_checks(server, tmp_path, installer='  throw "Start-Process failed: $Path"')
    out = run_ps_file(path, "-Terminal").stdout
    assert "Unexpected error: Start-Process failed: $env:TEMP/kira." in out, out
    assert "/tmp/kira." not in out


@needs_pwsh
def test_on_windows_the_user_s_folder_is_hidden_also_at_the_end_of_a_sentence(tmp_path):
    home = tmp_path / "nome"
    home.mkdir()
    cases = {
        f"in {home}.": "in $env:USERPROFILE.",
        f"in {home}...": "in $env:USERPROFILE...",
        f"({home}), poi": "($env:USERPROFILE), poi",
        f"{home}: no": "$env:USERPROFILE: no",
        f"'{home}'.": "'$env:USERPROFILE'.",
        f"{home}/x": "$env:USERPROFILE/x",
        f"{home}.bak": f"{home}.bak",  # another folder: left as it is
        f"{home}x": f"{home}x",
        f"{home}.x y": f"{home}.x y",
    }
    lines = [ps_functions("Get-KiraShownPath")]
    for index, text in enumerate(cases):
        quoted = text.replace("'", "''")
        lines.append(f"'case {index}=[' + (Get-KiraShownPath '{quoted}') + ']'")
    out = pwsh("\n".join(lines), env={"HOME": str(home), "TMPDIR": str(tmp_path / "temp")}).stdout
    for index, (text, expected) in enumerate(cases.items()):
        assert f"case {index}=[{expected}]" in out, (text, out)


@needs_pwsh
def test_on_windows_run_as_a_file_it_says_to_open_a_new_window(server, tmp_path):
    # The installer puts bin in the PATH of new windows; run as a file, the script's own PATH
    # is the one of that powershell process, gone when it ends.
    path = without_windows_checks(server, tmp_path, installer=(
        "  $global:KiraFakeInstalled = @{ 'KiraTerminal' = '0.48.0' }; return 0"))
    fakes = "$global:KiraFakeInstalled = @{}\n" + FAKE_INSTALLED
    environment = {"KIRA_INSTALL_TEST_SERVER": SERVER, "KIRA_INSTALL_TEST_ARCH": "AMD64"}
    line = "The script ran as a file: kira is not in this window yet. Open a new PowerShell window."
    as_file = pwsh(fakes + f"& '{path}' -Terminal", env=environment).stdout
    assert "Kira Terminal 0.48.0 is ready." in as_file and line in as_file, as_file
    in_session = pwsh(fakes + f"& ([scriptblock]::Create((Get-Content -Raw '{path}'))) -Terminal", env=environment).stdout
    assert "Kira Terminal 0.48.0 is ready." in in_session and line not in in_session, in_session


# ----------------------------------------------------------------------------- the runs


def test_a_new_installation_without_a_terminal_installs_kira_terminal(server, machine):
    m = machine()
    before = leftovers()
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert m.installed() == {"kira-terminal": VERSION}
    apt = [call for call in m.calls() if call.startswith("apt ")]
    assert len(apt) == 1 and apt[0].startswith(f"apt install -y --no-remove {m.tmp}/kira.")
    assert apt[0].endswith("/kira-terminal_ubuntu24.04_amd64.deb")
    assert "sudo -n /usr/bin/true" in m.calls()
    out = result.stdout
    assert "Kira Terminal 0.48.0 · Ubuntu 24.04 LTS · x86_64" in out
    assert "Firma e impronta verificate" in out and "Kira Terminal 0.48.0 è pronta." in out
    assert "kira update" in out and "kira --help" in out and "kira-desktop" not in out
    assert "conteggio" not in out and "\x1b[" not in out  # NO_COLOR
    assert leftovers() == before  # the temporary folder is gone


def test_kira_desktop_with_the_option_says_how_to_turn_off_the_count(server, machine):
    m = machine(os_release=UBUNTU.format(v="26.04"))
    result = run(server, m, "--desktop", LANG="en_US.UTF-8")
    assert result.returncode == 0, result.stderr
    assert m.installed() == {"kira-desktop": VERSION}
    assert [c for c in m.calls() if c.startswith("apt ")][0].endswith("/kira-desktop_ubuntu26.04_amd64.deb")
    out = result.stdout
    assert "Kira Desktop 0.48.0 is ready." in out and "kira-desktop" in out
    # The switch's name and place are the window's (SettingsPane.qml and its translation).
    assert "anonymous version statistics" in out
    assert 'Settings → Local data → Updates → "Anonymous version statistics"' in out


def test_root_installs_without_sudo(server, machine):
    m = machine(without=("sudo",))
    result = run(server, m, FAKE_UID="0")
    assert result.returncode == 0, result.stderr
    assert [c for c in m.calls() if c.startswith(("apt ", "sudo"))][0].startswith("apt install -y --no-remove")


def test_without_sudo_it_stops_before_downloading(server, machine):
    m = machine(without=("sudo",))
    before = leftovers()
    result = run(server, m)
    assert result.returncode == 1
    assert "serve sudo" in result.stderr and "Non ho cambiato nulla." in result.stderr
    assert m.calls() == [] and m.installed() == {} and leftovers() == before
    assert "Scarico" not in result.stdout


def test_sudo_that_needs_a_password_without_a_terminal_stops_first(server, machine):
    m = machine()
    result = run(server, m, FAKE_SUDO="refuse")
    assert result.returncode == 1 and "password" in result.stderr
    assert m.calls() == ["sudo -n /usr/bin/true"] and m.installed() == {}


def test_without_openssl_it_stops_before_downloading(server, machine):
    m = machine(without=("openssl",))
    result = run(server, m)
    assert result.returncode == 1 and "Manca openssl" in result.stderr and "sudo apt install openssl" in result.stderr
    assert m.calls() == []


def test_wget_works_when_curl_is_missing(server, machine):
    if shutil.which("wget") is None:
        pytest.skip("wget is not installed")
    m = machine(without=("curl",))
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert m.installed() == {"kira-terminal": VERSION}


@pytest.mark.parametrize(("os_release", "arch", "expected"), [
    (UBUNTU.format(v="22.04"), "x86_64", "Ubuntu 22.04 non è supportata"),
    (UBUNTU.format(v="24.04"), "aarch64", "questo computer è aarch64 (ARM)"),
    ('NAME="Fedora Linux"\nVERSION_ID=43\nID=fedora\nPRETTY_NAME="Fedora Linux 43 (Workstation Edition)"\n',
     "x86_64", "Su Fedora Linux 43 (Workstation Edition) non c'è un pacchetto di Kira"),
])
def test_unsupported_systems_stop_before_anything(server, machine, os_release, arch, expected):
    m = machine(os_release=os_release)
    result = run(server, m, FAKE_ARCH=arch)
    assert result.returncode == 1 and expected in result.stderr
    assert m.calls() == []


def test_a_system_built_on_ubuntu_gets_the_package_of_its_ubuntu(server, machine):
    m = machine(os_release='NAME="Linux Mint"\nVERSION_ID="22"\nID=linuxmint\nID_LIKE="ubuntu debian"\n'
                           'UBUNTU_CODENAME=noble\nPRETTY_NAME="Linux Mint 22"\n')
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert [c for c in m.calls() if c.startswith("apt ")][0].endswith("/kira-terminal_ubuntu24.04_amd64.deb")


def test_a_wrong_signature_installs_nothing(server, machine):
    folder = release_folder(server)
    saved = (folder / "SHA256SUMS.sig").read_bytes()
    try:
        run_openssl("pkeyutl", "-sign", "-inkey", str(server / "keys/other.pem"), "-rawin",
                    "-in", str(folder / "SHA256SUMS"), "-out", str(folder / "SHA256SUMS.sig"))
        m = machine()
        before = leftovers()
        result = run(server, m)
    finally:
        (folder / "SHA256SUMS.sig").write_bytes(saved)
    assert result.returncode == 1 and "La firma di SHA256SUMS non è valida" in result.stderr
    assert not [c for c in m.calls() if c.startswith("apt ")] and m.installed() == {}
    assert leftovers() == before


def test_a_wrong_checksum_installs_nothing(server, machine):
    folder = release_folder(server)
    package = folder / "kira-terminal_ubuntu24.04_amd64.deb"
    saved = package.read_bytes()
    try:
        package.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        m = machine()
        result = run(server, m)
    finally:
        package.write_bytes(saved)
    assert result.returncode == 1 and "L'impronta del file scaricato non corrisponde" in result.stderr
    assert not [c for c in m.calls() if c.startswith("apt ")]


def test_a_package_signed_but_not_the_one_written_in_the_script_installs_nothing(server, machine, tmp_path):
    # SHA256SUMS signed again for another file: the checksum written in the script still says no.
    folder = release_folder(server)
    package = folder / "kira-terminal_ubuntu24.04_amd64.deb"
    saved = {name: (folder / name).read_bytes() for name in ("SHA256SUMS", "SHA256SUMS.sig", package.name)}
    try:
        package.write_bytes(os.urandom(1000))
        sign(folder, server / "keys/private.pem")
        m = machine()
        result = run(server, m)
    finally:
        for name, data in saved.items():
            (folder / name).write_bytes(data)
    assert result.returncode == 1 and "impronta" in result.stderr
    assert not [c for c in m.calls() if c.startswith("apt ")]


def test_a_missing_file_on_the_server_is_a_failed_download(server, machine):
    m = machine()
    result = run(server, m, KIRA_INSTALL_TEST_SERVER=f"http://127.0.0.1:{PORT + 1}")
    assert result.returncode == 1 and "Scaricamento non riuscito" in result.stderr
    # Nothing arrived: nothing to have deleted.
    assert "Riprova quando la rete funziona." in result.stderr and "cancellato" not in result.stderr


# curl or wget that write a part of the package and stop: CODE (curl 23 and wget 3 are a failed
# write, 18 and 4 a cut connection); each run is written down.
CUT_DOWNLOAD = r"""#!/bin/sh
echo "download $*" >> "$FAKE_LOG"
for argument in "$@"; do url=$argument; done
case $url in *.deb) head -c 1000 /dev/urandom; exit CODE ;; esac
exec REAL "$@"
"""


@pytest.mark.parametrize(("tool", "code", "disk"), [("curl", 23, True), ("curl", 18, False), ("wget", 3, True),
                                                     ("wget", 4, False)])
def test_a_failed_write_is_not_the_network(server, machine, tool, code, disk):
    if shutil.which(tool) is None:
        pytest.skip(f"{tool} is not installed")
    m = machine(without=("curl",) if tool == "wget" else ())
    (m.bin / tool).unlink()
    (m.bin / tool).write_text(CUT_DOWNLOAD.replace("CODE", str(code)).replace("REAL", shutil.which(tool) or tool))
    (m.bin / tool).chmod(0o755)
    (m.bin / "head").exists() or (m.bin / "head").symlink_to(shutil.which("head") or "head")
    before = leftovers()
    result = run(server, m)
    assert result.returncode == 1, result.stderr
    tries = [call for call in m.calls() if call.startswith("download ") and call.endswith(".deb")]
    if disk:
        assert ("Non riesco a scrivere kira-terminal_ubuntu24.04_amd64.deb in /tmp: probabilmente lo spazio sul "
                "disco è finito." in result.stderr), result.stderr
        assert "Ho cancellato i file a metà. Libera spazio e riprova." in result.stderr
        assert len(tries) == 1 and "rete" not in result.stderr  # trying again would not help
    else:
        assert "Scaricamento non riuscito" in result.stderr and "Ho cancellato i file a metà" in result.stderr
        assert len(tries) == 3
    assert not [c for c in m.calls() if c.startswith("apt ")] and leftovers() == before


@pytest.mark.parametrize("address", ["http://localhost:18437", "https://127.0.0.1:18437", "http://127.0.0.1",
                                     "http://127.0.0.1:18437/", "http://127.0.0.1:99999", "http://127.0.0.1:0",
                                     "http://127.0.0.1:18437@example.com", "http://10.0.0.1:18437", ""])
def test_only_the_loopback_server_of_the_tests_is_accepted(server, machine, address):
    m = machine()
    result = run(server, m, KIRA_INSTALL_TEST_SERVER=address)
    assert result.returncode == 1 and "KIRA_INSTALL_TEST_SERVER" in result.stderr
    assert m.calls() == []


def test_the_simulated_system_needs_the_test_server(server, machine):
    # Without the test server the script reads the real /etc/os-release, never another file
    # (and stops at the missing openssl, before it would download anything).
    m = machine(os_release='ID=fedora\nVERSION_ID=43\nPRETTY_NAME="Fedora finta"\n', without=("openssl",))
    env = m.env()
    env.pop("KIRA_INSTALL_TEST_SERVER")
    with script(server).open("rb") as stream:
        result = subprocess.run(["dash", "-s"], stdin=stream, capture_output=True,
                                text=True, env=env, timeout=30, start_new_session=True)
    assert "Fedora finta" not in result.stdout + result.stderr
    if Path("/etc/os-release").read_text().count("ID=ubuntu") and "VERSION_ID=\"24.04\"" in Path(
            "/etc/os-release").read_text():
        assert "Manca openssl" in result.stderr


def test_the_same_version_changes_nothing(server, machine):
    m = machine(installed={"kira-terminal": VERSION})
    result = run(server, m)
    assert result.returncode == 0
    assert "Kira Terminal 0.48.0 è già installata ed è aggiornata." in result.stdout
    assert "Non ho cambiato nulla." in result.stdout and m.calls() == []


def test_a_newer_version_changes_nothing(server, machine):
    m = machine(installed={"kira-desktop": "0.49.1"})
    result = run(server, m)
    assert result.returncode == 0 and "più recente di questa (0.48.0)" in result.stdout and m.calls() == []


def test_without_a_terminal_the_script_updates_a_kira_with_kira_update_itself(server, machine):
    # ssh host 'curl … | sh': `kira update` would only print the commands and end with 0.
    m = machine(installed={"kira-terminal": "0.47.0"})
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert "Kira Terminal 0.47.0 è installata: la aggiorno alla 0.48.0." in result.stdout
    calls = m.calls()
    assert "kira update" not in calls and "kira stop-service" in calls
    assert calls.index("kira stop-service") < [i for i, c in enumerate(calls) if c.startswith("apt ")][0]
    assert m.installed() == {"kira-terminal": VERSION}
    assert "Firma e impronta verificate" in result.stdout and "Kira Terminal 0.48.0 è pronta." in result.stdout


def test_without_a_terminal_kira_desktop_0_47_and_a_0_48_candidate_are_updated(server, machine):
    m = machine(installed={"kira-desktop": "0.47.0"})
    assert run(server, m).returncode == 0
    assert "kira-desktop stop-service" in m.calls() and m.installed() == {"kira-desktop": VERSION}
    # A release candidate comes before its release (dpkg's rules): it is updated, and stopped as
    # the versions before 0.48.0 are (plain stop-service, which every version knows).
    m = machine(installed={"kira-desktop": "0.48.0~rc1"})
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert "Kira Desktop 0.48.0~rc1 è installata: la aggiorno alla 0.48.0." in result.stdout
    assert "kira-desktop stop-service" in m.calls() and m.installed() == {"kira-desktop": VERSION}


@pytest.mark.parametrize(("installed", "expected"), [
    ("0.48.0~rc1", "la aggiorno alla 0.48.0"), ("0.48.0", "è già installata ed è aggiornata"),
    ("0.48.0-1", "più recente di questa"), ("1:0.40.0", "più recente di questa"),
    ("0.9.0", "la aggiorno alla 0.48.0"), ("0.100.0", "più recente di questa"),
    ("0.48.1~rc1", "più recente di questa")])
def test_versions_follow_dpkg(server, machine, installed, expected):
    m = machine(installed={"kira-terminal": installed})
    result = run(server, m, FAKE_APT="fail")
    assert expected in result.stdout + result.stderr, (installed, result.stdout, result.stderr)


def test_an_older_kira_without_kira_update_is_updated_by_the_script(server, machine):
    m = machine(installed={"kira-desktop": "0.46.0"})
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert "Kira Desktop 0.46.0 è installata: la aggiorno alla 0.48.0." in result.stdout
    calls = m.calls()
    assert "kira-desktop stop-service" in calls  # 0.46 has no --update
    assert calls.index("kira-desktop stop-service") < [i for i, c in enumerate(calls) if c.startswith("apt ")][0]
    assert m.installed() == {"kira-desktop": VERSION}


# A process that shows ARGV in /proc/PID/cmdline (written over its own arguments) and sleeps: a
# window, a service or a terminal of Kira as its commands start them, without Kira installed.
AS_PROCESS = r"""
import sys, time
shown = b"\0".join(argument.encode() for argument in sys.argv[1:]) + b"\0"
fields = open("/proc/self/stat").read().rsplit(")", 1)[1].split()
start, end = int(fields[45]), int(fields[46])  # arg_start, arg_end
with open("/proc/self/mem", "r+b", buffering=0) as memory:
    memory.seek(start)
    memory.write(shown.ljust(end - start, b"\0"))
print("ready", flush=True)
time.sleep(60)
"""


@contextlib.contextmanager
def process_as(*argv: str):
    process = subprocess.Popen([sys.executable, "-c", AS_PROCESS, *argv], stdout=subprocess.PIPE, text=True)
    try:
        assert process.stdout is not None and process.stdout.readline().strip() == "ready"
        yield process
    finally:
        process.kill()
        process.wait()


WINDOW_046 = ("/usr/bin/python3", "-I", "/opt/kira-desktop/launcher.py")  # before 0.47.0, without -B
SERVICE = ("/usr/bin/python3", "-I", "-B", "/opt/kira-desktop/launcher.py", "service")


def test_kira_desktop_open_stops_the_update_before_downloading(server, machine):
    m = machine(installed={"kira-desktop": "0.46.0"})
    with process_as(*WINDOW_046):
        result = run(server, m)
    assert result.returncode == 1
    assert "Kira Desktop è aperta (finestra o icona vicino all'orologio): aggiornala dalla finestra" in result.stderr
    assert m.calls() == ["sudo -n /usr/bin/true"] and "Scarico" not in result.stdout


@pytest.mark.parametrize("argv", [
    SERVICE,
    ("/usr/bin/python3", "-I", "/opt/kira-desktop/launcher.py", "service-stopped"),
    # Not Kira: an editor or a pager on the launcher, Python that runs another program.
    ("less", "/opt/kira-desktop/launcher.py"),
    ("vim", "-I", "-B", "/opt/kira-desktop/launcher.py"),
    ("/usr/bin/python3", "-c", "pass", "/opt/kira-desktop/launcher.py"),
    ("/usr/bin/python3", "-I", "-B", "/opt/kira-desktop/launcher.py.bak"),
])
def test_only_kira_s_own_window_or_terminal_counts_as_open(server, machine, argv):
    m = machine(installed={"kira-desktop": "0.46.0"})
    with process_as(*argv):
        result = run(server, m)
    assert result.returncode == 0, (argv, result.stderr)
    assert m.installed() == {"kira-desktop": VERSION}


def test_a_terminal_session_whose_question_is_the_word_service_is_open(server, machine):
    # kira -p service: a session of Kira Terminal, not the service.
    m = machine(installed={"kira-desktop": "0.46.0"})
    with process_as("/usr/bin/python3", "-I", "-B", "/opt/kira-desktop/launcher.py", "--kira-entry=terminal",
                    "-p", "service"):
        result = run(server, m)
    assert result.returncode == 1 and "Kira è aperta in un terminale" in result.stderr
    assert not [c for c in m.calls() if c.startswith("apt ")]


def test_as_root_an_open_window_stops_also_the_way_to_kira_update(server, machine):
    # curl … | sudo sh: `kira update` as root would look at root's Kira only.
    m = machine(installed={"kira-desktop": "0.47.0"}, without=("sudo",))
    with process_as("/usr/bin/python3", "-I", "-B", "/opt/kira-desktop/launcher.py"):
        out = run_in_terminal(server, m, answers=[], FAKE_UID="0")
    assert "[exit 1]" in out and "aggiornala dalla finestra" in out, out
    assert m.calls() == []


def test_sudo_sh_stops_the_service_of_the_person_who_ran_sudo_as_theirs(server, machine):
    # curl … | sudo sh: root's stop-service reaches root's profile only; the person's own service
    # stops as theirs (sudo -u, with the profile of its environment), and ends before apt.
    m = machine(installed={"kira-desktop": "0.47.0"})
    with process_as(*SERVICE) as service:
        result = run(server, m, FAKE_UID="0", SUDO_USER="persona", SUDO_UID=str(os.getuid()),
                     FAKE_SERVICE_PID=str(service.pid))
        assert service.wait(timeout=10) is not None
    assert result.returncode == 0, result.stderr
    calls = m.calls()
    as_person = [i for i, call in enumerate(calls) if call.startswith("sudo -u persona /usr/bin/env ")]
    assert len(as_person) == 1 and f"HOME={os.environ['HOME']}" in calls[as_person[0]], calls
    assert calls[as_person[0]].endswith("/kira-desktop stop-service"), calls
    assert calls.index("kira-desktop stop-service") < as_person[0] < [
        i for i, call in enumerate(calls) if call.startswith("apt ")][0]
    assert m.installed() == {"kira-desktop": VERSION}


@pytest.mark.parametrize("person", [{}, {"SUDO_USER": "altra", "SUDO_UID": "4242"}], ids=["su", "sudo by another"])
def test_as_root_another_user_s_service_stops_the_update_before_downloading(server, machine, person):
    m = machine(installed={"kira-desktop": "0.47.0"})
    with process_as(*SERVICE):
        result = run(server, m, FAKE_UID="0", **person)
    assert result.returncode == 1 and "Kira è accesa per un altro utente di questo computer" in result.stderr
    assert "kira stop-service" in result.stderr and "Scarico" not in result.stdout
    assert not [c for c in m.calls() if c.startswith("apt ")] and m.installed() == {"kira-desktop": "0.47.0"}


def test_as_root_in_a_terminal_the_script_updates_kira_itself(server, machine):
    # `kira update` as root would stop root's service only.
    m = machine(installed={"kira-terminal": "0.47.0"}, without=("sudo",))
    out = run_in_terminal(server, m, answers=[], FAKE_UID="0")
    assert "[exit 0]" in out and "la aggiorno alla 0.48.0" in out and "kira update" not in m.calls(), out
    assert m.installed() == {"kira-terminal": VERSION}


def test_switching_to_kira_desktop_replaces_kira_terminal(server, machine):
    m = machine(installed={"kira-terminal": "0.47.0"})
    result = run(server, m, "--desktop")
    assert result.returncode == 0, result.stderr
    assert "Kira Desktop prende il posto di Kira Terminal" in result.stdout
    calls = m.calls()
    assert "kira stop-service" in calls
    apt = [c for c in calls if c.startswith("apt ")][0]
    assert apt.startswith(f"apt install -y {m.tmp}/kira.") and "--no-remove" not in apt
    assert m.installed() == {"kira-desktop": VERSION}


def test_replacing_kira_desktop_without_a_terminal_needs_yes(server, machine):
    m = machine(installed={"kira-desktop": VERSION})
    result = run(server, m, "--terminal")
    assert result.returncode == 1 and "aggiungi --yes" in result.stderr
    assert m.calls() == ["sudo -n /usr/bin/true"] and m.installed() == {"kira-desktop": VERSION}


def test_replacing_kira_desktop_with_yes(server, machine):
    m = machine(installed={"kira-desktop": VERSION})
    result = run(server, m, "--terminal", "--yes")
    assert result.returncode == 0, result.stderr
    calls = m.calls()
    assert "kira-desktop stop-service --update" in calls
    assert [c for c in calls if c.startswith("apt ")][0].startswith(f"apt install -y {m.tmp}/kira.")
    assert m.installed() == {"kira-terminal": VERSION}
    assert "sudo apt autoremove" in result.stdout


def test_kira_desktop_open_refuses_the_switch_from_its_service(server, machine):
    m = machine(installed={"kira-desktop": VERSION})
    result = run(server, m, "--terminal", "--yes", FAKE_STOP="window")
    assert result.returncode == 1 and "Kira Desktop è aperta" in result.stderr and "chiudila e riprova" in result.stderr
    assert not [c for c in m.calls() if c.startswith("apt ")]


def test_a_busy_kira_is_not_replaced(server, machine):
    m = machine(installed={"kira-terminal": "0.47.0"})
    result = run(server, m, "--desktop", FAKE_STOP="busy")
    assert result.returncode == 1 and "Kira sta lavorando" in result.stderr
    assert m.installed() == {"kira-terminal": "0.47.0"}


def test_a_failed_apt_shows_its_last_lines(server, machine):
    m = machine()
    result = run(server, m, FAKE_APT="fail")
    assert result.returncode == 1 and "E: dpkg failed" in result.stderr and "apt non è riuscita" in result.stderr


def test_options(server, machine):
    m = machine()
    result = run(server, m, "--help")
    assert result.returncode == 0 and "--desktop" in result.stdout and "0.48.0" in result.stdout
    assert run(server, m, "--terminal", "--desktop").returncode == 2
    assert run(server, m, "--fretta").returncode == 2
    assert m.calls() == []


def test_english_outside_italian(server, machine):
    m = machine()
    result = run(server, m, LANG="de_DE.UTF-8")
    assert "Signature and checksum verified" in result.stdout


def test_colours_and_signs_follow_the_terminal(server, machine):
    m = machine()
    result = run(server, m, LANG="C", NO_COLOR=None)
    # Not a terminal: no colours; not UTF-8: plain signs.
    assert "\x1b[" not in result.stdout and "OK Firma" not in result.stdout and "OK Signature" in result.stdout


# ------------------------------------------------------------------------------ in a terminal


def test_the_question_of_variant_c_in_a_terminal(server, machine):
    m = machine()
    out = run_in_terminal(server, m, answers=["2"], FAKE_SUDO="ok")
    assert "[exit 0]" in out, out
    assert "Quale edizione installo?" in out
    assert re.search(r"1\s+Kira Terminal\s+solo il terminale\s+0,2 MB", out), out
    assert re.search(r"2\s+Kira Desktop\s+la finestra e il terminale\s+0,2 MB", out), out
    assert "Scrivi 1 o 2 e premi Invio [1]:" in out
    assert m.installed() == {"kira-desktop": VERSION}
    assert "sudo -n /usr/bin/true" in m.calls() and "sudo -v" not in m.calls()  # NOPASSWD: nothing to ask
    assert "Installo con: APT · kira-desktop_" in out
    assert "╭" in out and "kira-desktop" in out and "statistiche anonime di versione" in out
    assert "Impostazioni → Dati locali → Aggiornamenti → «Statistiche anonime di versione»" in out


def test_enter_chooses_kira_terminal(server, machine):
    m = machine()
    out = run_in_terminal(server, m, answers=[""])
    assert "[exit 0]" in out and m.installed() == {"kira-terminal": VERSION}


def test_no_question_with_an_option(server, machine):
    m = machine()
    out = run_in_terminal(server, m, "--terminal", answers=[])
    assert "[exit 0]" in out and "Quale edizione" not in out


def test_colours_live_lines_in_a_terminal(server, machine):
    m = machine()
    out = run_in_terminal(server, m, "--terminal", answers=[], NO_COLOR=None)
    assert "[exit 0]" in out and "✓ Scaricato kira-terminal_ubuntu24.04_amd64.deb" in out


def test_replacing_kira_desktop_asks_and_lets_apt_ask(server, machine):
    m = machine(installed={"kira-desktop": VERSION})
    # A sudo implementation with a private PTY needs the caller's terminal on stdin
    # to relay APT's second prompt. The package must still reach the guard intact.
    (m.bin / "sudo").write_text(FAKE_SUDO.replace(
        'exec "$@"', 'if [ "$4" = kira-tty ]; then [ -t 0 ] || exit 91; fi\nexec "$@"'))
    out = run_in_terminal(server, m, "--terminal", answers=["s"])
    assert "[exit 0]" in out, out
    assert any("kira-tty" in call for call in m.calls())
    assert "Vuoi sostituire Kira Desktop con la sola Kira Terminal?" in out
    apt = [c for c in m.calls() if c.startswith("apt ")][0]
    assert apt.startswith(f"apt install {m.tmp}/kira.") and " -y " not in apt


def test_no_keeps_kira_desktop(server, machine):
    m = machine(installed={"kira-desktop": VERSION})
    out = run_in_terminal(server, m, "--terminal", answers=["n"])
    assert "[exit 0]" in out and m.installed() == {"kira-desktop": VERSION}
    assert not [c for c in m.calls() if c.startswith("apt ")]


def test_kira_update_gets_the_terminal(server, machine):
    m = machine(installed={"kira-terminal": "0.47.0"})
    out = run_in_terminal(server, m, answers=[])
    assert "[exit 0]" in out and m.calls() == ["kira update"]
    assert "per aggiornarla passo a «kira update»" in out


@pytest.mark.parametrize(("answer", "updated"), [("s", True), ("n", False)])
def test_legacy_updater_keeps_confirmation_and_uses_the_release_guard(server, machine, answer, updated):
    m = machine(installed={"kira-terminal": "0.47.0"})
    m.guard.unlink()
    out = run_in_terminal(server, m, answers=[answer])
    assert "[exit 0]" in out and "Aggiornare Kira Terminal" in out
    assert "kira update" not in m.calls()
    assert any(line.startswith("apt install ") for line in m.calls()) == updated


def test_yes_in_a_terminal_updates_without_kira_update(server, machine):
    # kira update would ask «Procedo?» anyway: --yes means the script does it.
    m = machine(installed={"kira-terminal": "0.47.0"})
    out = run_in_terminal(server, m, "--yes", answers=[])
    assert "[exit 0]" in out, out
    assert "kira update" not in m.calls() and "kira stop-service" in m.calls()
    assert m.installed() == {"kira-terminal": VERSION}


def test_kira_desktop_open_stops_the_way_to_kira_update(server, machine):
    m = machine(installed={"kira-desktop": "0.47.0"})
    with process_as("/usr/bin/python3", "-I", "-B", "/opt/kira-desktop/launcher.py"):
        out = run_in_terminal(server, m, answers=[])
    assert "[exit 1]" in out and "aggiornala dalla finestra" in out and m.calls() == []


def test_the_question_stays_on_the_terminal_when_the_output_goes_to_a_file(server, machine, tmp_path):
    m = machine()
    log = tmp_path / "log"
    out = run_in_terminal(server, m, answers=["2"], redirect=str(log))
    assert "[exit 0]" in out and "Quale edizione installo?" in out and "[1]:" in out, out
    written = log.read_text()
    assert "Quale edizione" not in written and "Kira Desktop 0.48.0 è pronta." in written
    assert m.installed() == {"kira-desktop": VERSION}


# ---------------------------------------------------------------------------- Ctrl+C and apt

SLOW_APT = r"""#!/bin/sh
# apt that takes three seconds and writes down any signal it gets (an ignored one never arrives).
echo "apt $*" >> "$FAKE_LOG"
trap 'echo "apt TERM" >> "$FAKE_LOG"; exit 143' TERM
trap 'echo "apt INT" >> "$FAKE_LOG"' INT
trap 'echo "apt HUP" >> "$FAKE_LOG"' HUP
i=0
while [ $i -lt 30 ]; do sleep 0.1; i=$((i + 1)); done
for argument in "$@"; do file=$argument; done
case $file in */kira-desktop_*) package=kira-desktop other=kira-terminal ;; *) package=kira-terminal other=kira-desktop ;; esac
grep -v -e "^$other " -e "^$package " "$FAKE_STATE" > "$FAKE_STATE.new" 2>/dev/null || true
echo "$package $FAKE_VERSION" >> "$FAKE_STATE.new"
mv "$FAKE_STATE.new" "$FAKE_STATE"
echo "apt finished" >> "$FAKE_LOG"
"""


def ctrl_c_during_apt(release: Path, machine: Machine, *args: str, answers: tuple[str, ...] = (),
                      burst: bool = False, **env: str) -> tuple[str, int]:
    """The script in a terminal as `sh -s` (the terminal's foreground group): Ctrl+C is typed once
    apt has started, as a person would during «Installo…». With ``burst``, from then on every
    10 ms until the script ends (during apt and after it)."""
    master, slave = pty.openpty()
    if burst:
        # A terminal throws away the output not yet read at each Ctrl+C (ISIG without NOFLSH): under
        # load the burst could swallow the script's last lines, which the test reads.
        attributes = termios.tcgetattr(slave)
        attributes[3] |= termios.NOFLSH
        termios.tcsetattr(slave, termios.TCSANOW, attributes)

    def controlling_terminal() -> None:
        os.setsid()
        fcntl.ioctl(1, termios.TIOCSCTTY, 0)

    with script(release).open("rb") as stream:
        process = subprocess.Popen(["dash", "-s", "--", *args], stdin=stream, stdout=slave, stderr=slave,
                                   env=machine.env(**env), preexec_fn=controlling_terminal, cwd=machine.root)
    os.close(slave)
    output = b""
    pending = list(answers)
    sent = False
    last = 0.0
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.002 if burst and sent else 0.1)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
            if pending and ANSI.sub("", output.decode("utf-8", "replace")).rstrip().endswith("[s/N]"):
                os.write(master, (pending.pop(0) + "\n").encode())
        elif process.poll() is not None:
            break
        if burst and sent and time.monotonic() - last >= 0.01:
            os.write(master, b"\x03")
            last = time.monotonic()
        elif not sent and any(call.startswith("apt ") for call in machine.calls()):
            time.sleep(0.5)
            os.write(master, b"\x03")  # Ctrl+C: SIGINT to the terminal's foreground group
            sent = True
    process.wait(timeout=30)
    os.close(master)
    assert sent, output
    return ANSI.sub("", output.decode("utf-8", "replace")), process.returncode


@pytest.mark.parametrize("look", [{"NO_COLOR": None, "TERM": "xterm-256color"}, {"NO_COLOR": "1"}],
                         ids=["live line", "NO_COLOR"])
def test_ctrl_c_during_apt_waits_for_apt_and_says_how_it_went(server, machine, look):
    m = machine()
    (m.bin / "apt").write_text(SLOW_APT)
    before = leftovers()
    out, code = ctrl_c_during_apt(server, m, "--terminal", **look)
    calls = m.calls()
    assert "apt TERM" not in calls and "apt INT" not in calls and "apt HUP" not in calls, calls
    assert "apt finished" in calls and m.installed() == {"kira-terminal": VERSION}
    assert code == 0, out
    assert "Aspetto che apt finisca" in out and "Interrotto" not in out
    assert "Kira Terminal 0.48.0 è installata." in out and "Kira Terminal 0.48.0 è pronta." in out
    assert leftovers() == before


def test_ctrl_c_typed_again_and_again_on_the_live_line_still_says_how_apt_went(server, machine):
    # The live line runs no $(…) while apt works (Ctrl+C would end it, and set -e the script),
    # and after apt Ctrl+C is ignored: the script always says how it went.
    m = machine()
    (m.bin / "apt").write_text(SLOW_APT.replace("[ $i -lt 30 ]", "[ $i -lt 80 ]"))  # eight seconds
    out, code = ctrl_c_during_apt(server, m, "--terminal", burst=True, NO_COLOR=None, TERM="xterm-256color")
    calls = m.calls()
    assert "apt TERM" not in calls and "apt INT" not in calls and "apt finished" in calls, calls
    assert code == 0, out
    assert out.count("Aspetto che apt finisca") == 1 and "Interrotto" not in out, out
    assert "Kira Terminal 0.48.0 è installata." in out and "Kira Terminal 0.48.0 è pronta." in out, out
    # The seconds on the live line count whole sleeps only: the Ctrl+C that end them do not run them on.
    shown = [int(seconds) for seconds in re.findall(r"Installo…\s+(\d+) s", out)]
    assert max(shown, default=0) <= 12, shown
    # The same, read in the script (a Ctrl+C has to land inside a $(…) for the run above to see it):
    # from apt's start to Ctrl+C ignored, in the spinner and in what Ctrl+C runs meanwhile.
    text = script(server).read_text()
    during = text[text.index("  PHASE=apt\n"):text.index("  trap '' INT HUP\n  PHASE=after")]
    spinner = text[text.index("spinner() {"):text.index("apt_install() {")]
    waiting = text[text.index("interrupted() {"):text.index("  cleanup\n  printf '\\n%s\\n' \"$(m interrupted)\"")]
    for part in (during, spinner, waiting):
        assert "$(" not in part.replace("$((", ""), part


def test_ctrl_c_while_apt_asks_says_that_apt_did_not_install(server, machine):
    # Kira Desktop → Kira Terminal in a terminal: apt runs in the foreground to ask, and its own
    # answer to Ctrl+C decides; the script says how it went, never «Interrotto».
    m = machine(installed={"kira-desktop": VERSION})
    (m.bin / "apt").write_text(SLOW_APT.replace("""trap 'echo "apt INT" >> "$FAKE_LOG"' INT""",
                                                """trap 'echo "apt INT" >> "$FAKE_LOG"; echo Abort.; exit 1' INT"""))
    out, code = ctrl_c_during_apt(server, m, "--terminal", answers=("s",))
    assert code == 1, out
    assert "apt INT" in m.calls() and m.installed() == {"kira-desktop": VERSION}
    assert "Interrotto" not in out and "L'installazione con apt non è riuscita" in out


# ---------------------------------------------------------------- sudo that asks for the password


# sudo that does not remember the password (timestamp_timeout=0): -n always refuses; -v and a
# command ask on /dev/tty each time, three tries. Like the real one, Ctrl+C at the question stops
# it also when the script ignores Ctrl+C, and the command gets the signals as they were.
FAKE_SUDO_ASKS = f"""#!{sys.executable}
import os, signal, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write("sudo " + " ".join(args) + "\\n")
# FAKE_SUDO_NOPASSWD=yes: Ubuntu's cloud images (NOPASSWD, and the group sudo): commands need no
# password, but -v asks all the same (verifypw=all), and the password is locked.
nopasswd = os.environ.get("FAKE_SUDO_NOPASSWD") == "yes"
if args[:1] == ["-n"]:
    if not nopasswd:
        sys.stderr.write("sudo: a password is required\\n")
        sys.exit(1)
    args = args[1:]
if nopasswd and args[:1] != ["-v"]:
    os.execvp(args[0], args)
before = signal.getsignal(signal.SIGINT)
signal.signal(signal.SIGINT, lambda *_: os._exit(1))
for attempt in range(3):
    with open("/dev/tty", "r+b", buffering=0) as tty:
        tty.write(b"[sudo] password for persona: ")
        typed = tty.readline().strip()
    if typed == b"segreta":
        break
    with open("/dev/tty", "wb", buffering=0) as tty:
        tty.write(b"Sorry, try again.\\n")
else:
    sys.stderr.write("sudo: 3 incorrect password attempts\\n")
    sys.exit(1)
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write("sudo: password given\\n")
if args[:1] == ["-v"]:
    sys.exit(0)
signal.signal(signal.SIGINT, before)
os.execvp(args[0], args)
"""
PASSWORD_PROMPT = b"[sudo] password for persona: "


def with_password(release: Path, machine: Machine, *args: str, typed: list[str | None],
                  ctrl_c_on_the_live_line: bool = False, **env: str) -> tuple[str, int, list[bool]]:
    """`curl … | sh` in a terminal with a sudo that asks: at each question of sudo, after a
    second, the next of ``typed`` (a password, or None for Ctrl+C). Returns the output without
    colours, the status, and for each question whether something erased it during that second."""
    (machine.bin / "sudo").write_text(FAKE_SUDO_ASKS)
    master, slave = pty.openpty()

    def controlling_terminal() -> None:
        os.setsid()
        fcntl.ioctl(1, termios.TIOCSCTTY, 0)

    with script(release).open("rb") as stream:
        process = subprocess.Popen(["dash", "-s", "--", *args], stdin=stream, stdout=slave, stderr=slave,
                                   env=machine.env(**env), preexec_fn=controlling_terminal, cwd=machine.root)
    os.close(slave)
    output = b""
    pending = list(typed)
    erased: list[bool] = []
    asked = 0
    live_ctrl_c = False
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.1)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        elif process.poll() is not None:
            break
        if output.count(PASSWORD_PROMPT) > asked and pending:
            asked += 1
            shown = len(output)
            waited = time.monotonic() + 1
            while time.monotonic() < waited:
                if select.select([master], [], [], 0.05)[0]:
                    output += os.read(master, 65536)
            erased.append(b"\x1b[2K" in output[shown:] or b"\r" in output[shown:].replace(b"\r\n", b""))
            answer = pending.pop(0)
            os.write(master, b"\x03" if answer is None else answer.encode() + b"\n")
        if (ctrl_c_on_the_live_line and not live_ctrl_c and machine.calls().count("sudo: password given") == 2
                and any(call.startswith("apt ") for call in machine.calls())):
            time.sleep(0.5)
            os.write(master, b"\x03")
            live_ctrl_c = True
    process.wait(timeout=30)
    os.close(master)
    return ANSI.sub("", output.decode("utf-8", "replace")), process.returncode, erased


def test_sudo_that_remembers_the_password_never_asks_in_the_background(server, machine):
    # sudo -v asks before the live line; apt then runs with sudo -n, which never asks.
    m = machine()
    out = run_in_terminal(server, m, "--terminal", answers=[], NO_COLOR=None, TERM="xterm-256color",
                          FAKE_SUDO="remembers")
    assert "[exit 0]" in out, out
    calls = m.calls()
    checks = [index for index, call in enumerate(calls) if call == "sudo -n /usr/bin/true"]
    assert len(checks) == 2 and checks[0] < calls.index("sudo -v") < checks[1], calls
    assert "sudo -n /bin/sh -c <verified-deb-guard> kira-install-deb install" in " | ".join(calls), calls
    assert not [c for c in calls if c.startswith("sudo /bin/sh -c ")], calls
    assert "Installo con: APT · kira-terminal_" in out
    assert "non ricorda la password" not in out


def test_nopasswd_in_the_group_sudo_is_never_asked_a_password(server, machine):
    # Ubuntu's cloud images and Multipass (user ubuntu): sudo -v would ask a password that does not
    # exist, three times, and the installation would fail. sudo -v only when sudo -n /usr/bin/true fails.
    m = machine()
    out, code, erased = with_password(server, m, "--terminal", typed=["no", "no", "no"], FAKE_SUDO_NOPASSWD="yes",
                                      NO_COLOR=None, TERM="xterm-256color")
    assert code == 0, out
    assert "[sudo] password for persona:" not in out and erased == [], out
    assert m.installed() == {"kira-terminal": VERSION} and "Kira Terminal 0.48.0 è pronta." in out
    calls = m.calls()
    assert "sudo -v" not in calls and "sudo: password given" not in calls, calls
    assert "sudo -n /bin/sh -c <verified-deb-guard> kira-install-deb install" in " | ".join(calls), calls
    assert "non ricorda la password" not in out


def test_sudo_that_does_not_remember_the_password_asks_again_in_view(server, machine):
    # timestamp_timeout=0: the background sudo would ask under the live line, unseen. The script
    # says so, sudo asks in view, and the live line starts only once apt has started.
    m = machine()
    before = leftovers()
    out, code, erased = with_password(server, m, "--terminal", typed=["segreta", "segreta"],
                                      NO_COLOR=None, TERM="xterm-256color")
    assert code == 0, out
    assert out.count("[sudo] password for persona:") == 2 and erased == [False, False], (erased, out)
    assert "sudo non ricorda la password tra un comando e l'altro: la chiede di nuovo per apt." in out
    assert m.installed() == {"kira-terminal": VERSION}
    assert "Kira Terminal 0.48.0 è installata." in out and "Kira Terminal 0.48.0 è pronta." in out
    calls = m.calls()
    assert "sudo -n /usr/bin/true" in calls
    apt = [c for c in calls if c.startswith("sudo /bin/sh -c ")]
    assert len(apt) == 1 and "kira-install-deb install kira-terminal_" in apt[0] and apt[0].endswith(" --notify")
    assert leftovers() == before


def test_ctrl_c_at_the_second_question_of_sudo_stops_before_apt(server, machine):
    m = machine()
    before = leftovers()
    out, code, _ = with_password(server, m, "--terminal", typed=["segreta", None], NO_COLOR=None,
                                 TERM="xterm-256color")
    assert code == 130, out
    assert "Interrotto: ho cancellato i file scaricati." in out and "Aspetto che apt finisca" not in out, out
    assert not [c for c in m.calls() if c.startswith("apt ")] and m.installed() == {}
    assert leftovers() == before


def test_a_wrong_password_at_the_second_question_says_sudo_refused(server, machine):
    m = machine()
    out, code, _ = with_password(server, m, "--terminal", typed=["segreta", "no", "no", "no"])
    assert code == 1, out
    assert out.index("sudo non ha dato i permessi per installare.") < out.index("sudo: 3 incorrect password attempts")
    assert "Non ho cambiato nulla." in out
    assert "apt non è riuscita" not in out and m.installed() == {}


def test_ctrl_c_on_the_live_line_after_the_second_question_waits_for_apt(server, machine):
    m = machine()
    (m.bin / "apt").write_text(SLOW_APT)
    out, code, _ = with_password(server, m, "--terminal", typed=["segreta", "segreta"], ctrl_c_on_the_live_line=True,
                                 NO_COLOR=None, TERM="xterm-256color")
    assert code == 0, out
    assert "Aspetto che apt finisca" in out and "Interrotto" not in out
    assert "apt finished" in m.calls() and "apt INT" not in m.calls() and m.installed() == {"kira-terminal": VERSION}


def test_the_password_without_a_terminal_still_stops_first(server, machine):
    m = machine()
    (m.bin / "sudo").write_text(FAKE_SUDO_ASKS)
    result = run(server, m)
    assert result.returncode == 1 and "sudo chiede una password" in result.stderr
    assert m.calls() == ["sudo -n /usr/bin/true"] and m.installed() == {}


def test_ctrl_c_removes_the_temporary_folder(server, machine):
    m = machine()
    folder = release_folder(server)
    big = folder / "kira-terminal_ubuntu24.04_amd64.deb"
    before = leftovers()
    # A slow download: the server of the test answers this file one byte at a time.
    with slow_file(big):
        process = subprocess.Popen(["dash", "-s"], stdin=script(server).open("rb"), env=m.env(),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and leftovers() == before:
            time.sleep(0.05)
        time.sleep(0.3)
        os.killpg(process.pid, 2)
        process.wait(timeout=20)
    assert process.returncode != 0
    assert leftovers() == before


@contextlib.contextmanager
def slow_file(path: Path):
    original = Quiet.copyfile

    def slow(self, source, outputfile):
        if getattr(source, "name", "") == str(path):
            while chunk := source.read(1024):
                outputfile.write(chunk)
                time.sleep(0.05)
        else:
            original(self, source, outputfile)

    Quiet.copyfile = slow
    try:
        yield
    finally:
        Quiet.copyfile = original


# ------------------------------------------------------------------------- downloads and look


SNAP_CURL = r"""#!/bin/sh
# curl as a snap: its /tmp is its own, so it cannot write a file there; standard output works.
for argument in "$@"; do
  case $argument in -o|--output|-O|--remote-name|--output-dir)
    echo "curl: (23) Failure writing output to destination" >&2; exit 23 ;;
  esac
done
exec REAL_CURL "$@"
"""


def test_a_curl_that_cannot_write_under_tmp_still_downloads(server, machine):
    m = machine()
    (m.bin / "curl").unlink()
    (m.bin / "curl").write_text(SNAP_CURL.replace("REAL_CURL", shutil.which("curl") or "curl"))
    (m.bin / "curl").chmod(0o755)
    result = run(server, m)
    assert result.returncode == 0, result.stderr
    assert m.installed() == {"kira-terminal": VERSION}


def test_without_the_live_line_each_download_is_announced(server, machine):
    m = machine()
    result = run(server, m)
    assert "Scarico kira-terminal_ubuntu24.04_amd64.deb…" in result.stdout
    assert result.stdout.index("Scarico kira-terminal") < result.stdout.index("Scaricato kira-terminal")


def test_the_signs_follow_the_same_variable_as_the_language(server, machine):
    m = machine()
    # LC_ALL wins over LANG for both: English, and plain signs.
    result = run(server, m, LANG="it_IT.UTF-8", LC_ALL="C")
    assert "OK Signature and checksum verified" in result.stdout and "✓" not in result.stdout
    # Italian outside UTF-8: no UTF-8 sign or accented letter.
    m = machine()
    result = run(server, m, LANG="it_IT", LC_ALL=None)
    assert "OK Firma e impronta verificate" in result.stdout and result.stdout.isascii(), result.stdout
    assert "e' installata" in result.stdout


def test_the_downloaded_files_are_not_writable_by_others(server, machine, tmp_path):
    m = machine()
    download_modes = tmp_path / "download-modes"
    staged_modes = tmp_path / "staged-modes"
    # Observe the caller's original package and manifest while verifying the download.
    checksum_tool = m.bin / "sha256sum"
    checksum_tool.unlink()
    checksum_tool.write_text(
        '#!/bin/sh\n'
        'if [ "$#" = 1 ] && [ -f "${1%/*}/SHA256SUMS" ]; then\n'
        '    stat -c %a "$1" "${1%/*}" "${1%/*}/SHA256SUMS" > "$DOWNLOAD_MODES"\n'
        'fi\n'
        'exec /usr/bin/sha256sum "$@"\n')
    checksum_tool.chmod(0o755)
    # APT receives its own verified copy in a separate directory.
    (m.bin / "apt").write_text(FAKE_APT.replace('echo "apt $*" >> "$FAKE_LOG"',
                                                'echo "apt $*" >> "$FAKE_LOG"\n'
                                                'for a in "$@"; do f=$a; done\n'
                                                'stat -c %a "$f" "${f%/*}" > "$STAGED_MODES"'))
    env = m.env(DOWNLOAD_MODES=str(download_modes), STAGED_MODES=str(staged_modes))
    result = subprocess.run(["sh", "-c", f"umask 000; exec dash -s < {script(server)}"], capture_output=True,
                            text=True, env=env, timeout=60, cwd=m.root)
    assert result.returncode == 0, result.stderr
    assert download_modes.read_text().split() == ["600", "700", "600"]
    assert staged_modes.read_text().split() == ["644", "755"]


def test_the_release_builds_the_scripts_before_signing_and_runs_them():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    order = [workflow.index(marker) for marker in (
        "name: Collect the release assets", "python3 scripts/build_install_scripts.py build/release-assets",
        "sha256sum -- *.deb *.exe install.sh install.ps1 > SHA256SUMS",
        "python3 scripts/check_install_script.py build/release-assets", "name: Sign the checksums")]
    assert order == sorted(order)
    assert 'for target in noble resolute; do' in workflow


@pytest.mark.parametrize("dot", ["-", "·"])
@pytest.mark.parametrize("bold", [False, True])
def test_release_check_matches_exact_apt_package_across_terminal_styles(dot, bold):
    from check_install_script import InstallCheckFailed, expect_apt_package

    name = "kira-terminal_ubuntu24.04_amd64.deb"
    label = f"APT {dot} {name}"
    if bold:
        label = f"\x1b[1m{label}\x1b[0m"
    output = f"Installing with: {label}\r\n"
    expect_apt_package(output, name)
    with pytest.raises(InstallCheckFailed):
        expect_apt_package(output, name.replace("terminal", "desktop"))
    with pytest.raises(InstallCheckFailed):
        expect_apt_package(output.replace(name, name + ".old"), name)
