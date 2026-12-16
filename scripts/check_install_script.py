#!/usr/bin/env python3
"""Run the installation command for real in disposable Ubuntu containers.

    python3 scripts/check_install_script.py build/release-assets --target noble

The folder holds the release's Ubuntu packages under their published names. The script that
runs is install.sh filled from those packages by scripts/build_install_scripts.py, with one
difference: SHA256SUMS is signed with an Ed25519 key made for this run (the release's own key
signs only in the job that publishes), so the key written in the script is that one. When the
folder already holds the release's install.sh, the two must differ in the key's lines only.

Inside each container a server of the test serves the files on 127.0.0.1 (the only address
KIRA_INSTALL_TEST_SERVER accepts) and the command of the guide runs as a person would type it:
`curl -fsSL …/install.sh | sh`, or with wget. apt downloads Kira's dependencies from Ubuntu's
mirrors; nothing else goes to the network. The cases:

* Ctrl+C typed while dpkg configures the package (a stand-in kira-terminal of this version whose
  postinst lasts 25 seconds, served and signed like the others): with the live line again and
  again (every 10 ms until the script ends), with NO_COLOR once. apt and dpkg finish, the package
  is installed and the script says so;
* a new installation of Kira Terminal by a user with sudo, in a terminal, answering the
  question (variant C); then the same command again («already up to date»); the switch to Kira
  Desktop (--desktop); back to Kira Terminal (refused without --yes and without a terminal, then
  in a terminal with the yes of the script and of apt);
* with --previous (a folder with the Ubuntu packages of the release before, which has `kira
  update`): that release's Kira Desktop with its service on for the user (as `kira` leaves it),
  updated with `curl … | sudo sh` (the service stops as the user's, before apt), and refused when
  root runs the command without sudo (the service is another user's);
* a new installation of Kira Desktop by root without sudo, with wget; with --previous, that
  release put back and updated by the script without a terminal, then in a terminal with --yes;
* openssl missing, a user without sudo, a user that sudo does not let in: each stops before
  downloading the package.

Every container is removed at the end; a report goes to --evidence.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_install_scripts  # noqa: E402
from check_deb import NOBLE_IMAGE  # noqa: E402

PORT = 18438  # fixed, on the container's own 127.0.0.1
USER = "kira-test"
UBUNTU = {"noble": "24.04", "resolute": "26.04"}
# What the command of the guide is, as the person types it (the address is the test's).
RUN = """#!/bin/sh
# run.sh curl|wget [OPTIONS...]: the installation command of the guide, against the test server.
# Like the person's interactive shell, this one waits for the command when Ctrl+C is typed (a
# handler, not an ignored signal: the script gets Ctrl+C as in a terminal and decides).
trap : INT
url="$KIRA_INSTALL_TEST_SERVER/$KIRA_REPOSITORY_PATH/install.sh"
tool=$1
shift
if [ "$tool" = wget ]; then
  wget -qO- "$url" | sh -s -- "$@"
elif [ "$tool" = curl-sudo ]; then
  # curl … | sudo sh, with the test's variables (sudo drops the others).
  curl -fsSL "$url" | sudo --preserve-env=KIRA_INSTALL_TEST_SERVER,KIRA_NETWORK,LANG sh -s -- "$@"
else
  curl -fsSL "$url" | sh -s -- "$@"
fi
"""


# ctrl-c [--burst] COMMAND...: COMMAND in a new terminal, of which it is the session leader; once
# dpkg runs the stand-in package's postinst, Ctrl+C is typed (with --burst, then every 10 ms until
# COMMAND ends); then the whole output and COMMAND's status.
CTRL_C = """#!/usr/bin/python3
import os, pty, select, sys, time
burst = sys.argv[1] == "--burst"
command = sys.argv[2:] if burst else sys.argv[1:]
pid, terminal = pty.fork()
if pid == 0:
    os.execvp(command[0], command)
output, typed, last, deadline = b"", 0, 0.0, time.monotonic() + 600
while time.monotonic() < deadline:
    ready, _, _ = select.select([terminal], [], [], 0.002 if burst and typed else 0.2)
    if ready:
        try:
            chunk = os.read(terminal, 65536)
        except OSError:
            break
        if not chunk:
            break
        output += chunk
    if not typed and os.path.exists("/var/tmp/kira-postinst.log"):
        time.sleep(2)
        os.write(terminal, b"\\x03")
        typed, last = 1, time.monotonic()
    elif burst and typed and time.monotonic() - last >= 0.01:
        try:
            os.write(terminal, b"\\x03")
        except OSError:
            break
        typed, last = typed + 1, time.monotonic()
_, status = os.waitpid(pid, 0)
sys.stdout.write(output.decode("utf-8", "replace") + f"\\n[Ctrl+C typed: {bool(typed)}, {typed} times]\\n")
sys.exit(os.waitstatus_to_exitcode(status))
"""
# The stand-in package's postinst: it says when it starts and lasts long enough for Ctrl+C.
POSTINST = """#!/bin/sh
set -e
echo start > /var/tmp/kira-postinst.log
chmod 0644 /var/tmp/kira-postinst.log
sleep 25
echo end >> /var/tmp/kira-postinst.log
"""


class InstallCheckFailed(Exception):
    """A case that did not go as it should."""


def expect(condition: object, *why: object) -> None:
    """A check that holds also under python -O (where assert is skipped)."""
    if not condition:
        raise InstallCheckFailed(" ".join(str(part) for part in why) or "check failed")


class InstallCheck:
    def __init__(self, assets: Path, target: str, evidence: Path, keep: bool = False,
                 previous: Path | None = None) -> None:
        self.assets = assets.resolve(strict=True)
        self.target = target
        self.ubuntu = UBUNTU[target]
        self.evidence = evidence.resolve()
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.keep = keep
        self.previous = previous.resolve(strict=True) if previous else None
        self.version = build_install_scripts.project_version()
        self.repository = build_install_scripts.default_repository()
        self.image = (json.loads((ROOT / "packaging/resolute/source.json").read_text())["base_image"]
                      if target == "resolute" else NOBLE_IMAGE)
        self.containers: list[str] = []
        self.container = ""
        self.log_path = self.evidence / "install-script.log"
        self.log_path.write_text("")
        self.report: dict[str, Any] = {"status": "RUNNING", "target": target, "image": self.image,
                                       "version": self.version, "started_at": datetime.now(UTC).isoformat(),
                                       "cases": []}
        self.work = Path(tempfile.mkdtemp(prefix="kira-install-check-"))
        self.served = self.work / "srv" / self.repository / "releases/download" / f"v{self.version}"

    # ---------------------------------------------------------------------------- plumbing

    def command(self, argv: list[str], *, timeout: int = 900, check: bool = True,
                stdin: str | None = None, answers: list[tuple[str, str]] | None = None,
                ) -> subprocess.CompletedProcess:
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write("$ " + shlex.join(argv) + "\n")
        if answers is None:
            result = subprocess.run(argv, input=stdin, text=True, capture_output=True, timeout=timeout,
                                    check=False)
        else:
            result = self.typed(argv, answers, timeout)
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(result.stdout + result.stderr + f"[exit {result.returncode}]\n")
        if check and result.returncode != 0:
            raise RuntimeError(f"Command failed ({result.returncode}): {shlex.join(argv)}\n"
                               f"{(result.stdout + result.stderr)[-4000:]}")
        return result

    @staticmethod
    def typed(argv: list[str], answers: list[tuple[str, str]], timeout: int) -> subprocess.CompletedProcess:
        """Runs argv and types each answer only once its prompt is on screen: apt 3 throws away what
        was typed before it asks, so answers sent all at once would leave apt waiting."""
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert process.stdin is not None and process.stdout is not None and process.stderr is not None
        chunks: list[bytes] = []
        errors: list[bytes] = []
        out, err = process.stdout, process.stderr
        readers = [threading.Thread(target=lambda: chunks.extend(iter(lambda: os.read(out.fileno(), 4096), b""))),
                   threading.Thread(target=lambda: errors.append(err.read()))]
        for reader in readers:
            reader.start()
        deadline = time.monotonic() + timeout
        pending = list(answers)
        seen = 0
        while process.poll() is None and time.monotonic() < deadline:
            if pending:
                screen = b"".join(chunks).decode("utf-8", "replace")
                prompt, answer = pending[0]
                where = screen.find(prompt, seen)
                if where >= 0:
                    time.sleep(0.5)
                    process.stdin.write(answer.encode())
                    process.stdin.flush()
                    seen = where + len(prompt)
                    pending.pop(0)
                    continue
            time.sleep(0.2)
        if process.poll() is None:
            process.kill()
        process.wait()
        for reader in readers:
            reader.join(timeout=30)
        process.stdin.close()
        stdout = b"".join(chunks).decode("utf-8", "replace")
        if pending:
            stdout += f"\n[check_install_script: still waiting for {pending[0][0]!r}]\n"
        return subprocess.CompletedProcess(argv, process.returncode, stdout,
                                           b"".join(errors).decode("utf-8", "replace"))

    def inside(self, *argv: str, user: str = "root", timeout: int = 900, check: bool = True,
               env: dict[str, str] | None = None, stdin: str | None = None,
               answers: list[tuple[str, str]] | None = None) -> subprocess.CompletedProcess:
        prefix = ["docker", "exec"]
        if stdin is not None or answers is not None:
            prefix.append("--interactive")
        prefix += ["--user", user, "--workdir", "/tmp" if user == "root" else f"/home/{user}"]
        for key, value in (env or {}).items():
            prefix += ["--env", f"{key}={value}"]
        return self.command(prefix + [self.container, *argv], timeout=timeout, check=check, stdin=stdin,
                            answers=answers)

    def apt_get(self, *argv: str) -> None:
        """apt-get in the container; a mirror caught mid-sync (404) gets two more tries."""
        for attempt in range(3):
            result = self.inside("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", *argv, check=attempt == 2)
            if result.returncode == 0:
                return
            time.sleep(20)
            self.inside("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "update", check=False)

    def installed(self) -> dict[str, str]:
        listing = self.inside("dpkg-query", "--show", "--showformat=${Package}\t${Version}\t${db:Status-Status}\n",
                              "kira-desktop", "kira-terminal", check=False).stdout
        return {name: version for name, version, status in
                (line.split("\t") for line in listing.splitlines() if line.count("\t") == 2)
                if status == "installed"}

    def record(self, case: str, result: subprocess.CompletedProcess, **facts: Any) -> None:
        self.report["cases"].append({"case": case, "status": "PASS", "exit": result.returncode,
                                     "output": (result.stdout + result.stderr)[-3000:], **facts})
        self.save()

    def save(self) -> None:
        (self.evidence / "install-script.json").write_text(json.dumps(self.report, indent=2, ensure_ascii=False)
                                                           + "\n", encoding="utf-8")

    # ------------------------------------------------------------------------ the release

    def prepare_release(self) -> None:
        """The packages, install.sh filled from them with a key of this run, SHA256SUMS signed with it."""
        self.served.mkdir(parents=True)
        for name in build_install_scripts.LINUX_FILES:
            source = self.assets / name
            if not source.is_file():
                raise SystemExit(f"{source} is missing")
            shutil.copyfile(source, self.served / name)
        keys = self.work / "keys"
        keys.mkdir()
        self.command(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(keys / "private.pem")])
        self.command(["openssl", "pkey", "-in", str(keys / "private.pem"), "-pubout", "-out",
                      str(keys / "public.pem")])
        build_install_scripts.build(self.served, self.served, self.version, self.repository,
                                    [keys / "public.pem"], linux_only=True)
        released = self.assets / "install.sh"
        if released.is_file():
            def without_keys(text: str) -> str:
                return re.sub(r"^KIRA_KEYS='[^']*'$", "KIRA_KEYS=''", text, count=1, flags=re.MULTILINE)
            ours = (self.served / "install.sh").read_text()
            # An explicit check, not assert: python -O must not skip it.
            if ours == released.read_text() or without_keys(ours) != without_keys(released.read_text()):
                raise InstallCheckFailed("install.sh differs from the release's beyond the keys")
            self.report["same_as_release_but_key"] = True
        self.sign(self.served, keys / "private.pem")
        (self.work / "run.sh").write_text(RUN)
        (self.work / "ctrl-c.py").write_text(CTRL_C)
        self.prepare_stand_in(keys)

    def sign(self, folder: Path, key: Path) -> None:
        names = [*build_install_scripts.LINUX_FILES, "install.sh"]
        sums = subprocess.run(["sha256sum", "--", *names], cwd=folder, check=True, capture_output=True,
                              text=True).stdout
        (folder / "SHA256SUMS").write_text(sums)
        self.command(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                      "-in", str(folder / "SHA256SUMS"), "-out", str(folder / "SHA256SUMS.sig")])

    def prepare_stand_in(self, keys: Path) -> None:
        """A release of the test with a stand-in kira-terminal of this version whose postinst lasts
        25 seconds, in its own folder (served on PORT + 1), with its own install.sh."""
        package = self.work / "stand-in"
        (package / "DEBIAN").mkdir(parents=True)
        (package / "DEBIAN/control").write_text(
            f"Package: kira-terminal\nVersion: {self.version}\nArchitecture: amd64\n"
            "Maintainer: Kira tests <tests@kiradesktop.invalid>\n"
            "Description: stand-in for the Ctrl+C test of the installation command\n")
        (package / "DEBIAN/postinst").write_text(POSTINST)
        (package / "DEBIAN/postinst").chmod(0o755)
        folder = self.work / "srv-ctrl-c" / self.repository / "releases/download" / f"v{self.version}"
        folder.mkdir(parents=True)
        deb = self.work / "stand-in.deb"
        self.command(["dpkg-deb", "--root-owner-group", "--build", str(package), str(deb)])
        for name in build_install_scripts.LINUX_FILES:
            shutil.copyfile(deb, folder / name)
        build_install_scripts.build(folder, folder, self.version, self.repository, [keys / "public.pem"],
                                    linux_only=True)
        self.sign(folder, keys / "private.pem")

    # ------------------------------------------------------------------------ a container

    def start(self, label: str, packages: list[str], *, recommends: bool = True) -> None:
        """A new container with `packages` (from Ubuntu's mirrors), the test user and the test server."""
        self.container = f"kira-install-check-{uuid.uuid4().hex[:10]}"
        self.command(["docker", "run", "--detach", "--name", self.container, "--label",
                      "org.kira.test=install-script", self.image, "sleep", "infinity"], timeout=600)
        self.containers.append(self.container)
        self.report.setdefault("containers", {})[label] = self.container
        self.apt_get("update")
        # python3 serves the files (Ubuntu desktops and servers have it); the rest is the case's.
        self.apt_get("install", "--yes", *([] if recommends else ["--no-install-recommends"]),
                     "python3", *packages)
        self.inside("useradd", "--create-home", "--uid", "1001", "--shell", "/bin/bash", USER)
        self.inside("mkdir", "-p", "/srv")
        self.command(["docker", "cp", str(self.work / "srv") + "/.", f"{self.container}:/srv/"], timeout=600)
        self.command(["docker", "cp", str(self.work / "run.sh"), f"{self.container}:/usr/local/bin/run-install"])
        self.command(["docker", "cp", str(self.work / "ctrl-c.py"), f"{self.container}:/usr/local/bin/ctrl-c"])
        self.inside("chmod", "-R", "a+rX", "/srv")
        self.inside("chmod", "0755", "/usr/local/bin/run-install", "/usr/local/bin/ctrl-c")
        self.serve("/srv", PORT, "/tmp/server.log")

    def serve(self, folder: str, port: int, log: str) -> None:
        self.command(["docker", "exec", "--detach", self.container, "sh", "-c",
                      f"exec python3 -m http.server {port} --bind 127.0.0.1 --directory {folder} >{log} 2>&1"])
        for _ in range(100):
            if self.inside("python3", "-c", f"import urllib.request; urllib.request.urlopen("
                           f"'http://127.0.0.1:{port}/{self.repository}/releases/download/v{self.version}/"
                           f"SHA256SUMS', timeout=2)", check=False).returncode == 0:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("The test server did not start")

    def env(self, **extra: str) -> dict[str, str]:
        return {"KIRA_INSTALL_TEST_SERVER": f"http://127.0.0.1:{PORT}",
                "KIRA_REPOSITORY_PATH": f"{self.repository}/releases/download/v{self.version}",
                "HOME": "/root", "KIRA_NETWORK": "local", **extra}

    def run(self, tool: str, *options: str, user: str = USER, answers: list[tuple[str, str]] | None = None,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """The command of the guide; with ``answers`` (prompt, what to type) in a terminal (util-linux
        script) where each answer is typed once its prompt shows."""
        variables = self.env(HOME=f"/home/{user}" if user != "root" else "/root", **(env or {}))
        command = ["/usr/local/bin/run-install", tool, *options]
        if answers is None:
            return self.inside(*command, user=user, env=variables, check=False)
        return self.inside("script", "--quiet", "--return", "--command", shlex.join(command), "/dev/null",
                           user=user, env={**variables, "TERM": "xterm-256color"}, check=False, answers=answers)

    def kira_version(self, command: str) -> str:
        return self.inside(command, "--version", user=USER, env={"KIRA_NETWORK": "local"}).stdout.strip()

    # ----------------------------------------------------------------------------- the cases

    def ctrl_c_during_apt(self) -> None:
        """Ctrl+C while dpkg configures the stand-in package: nothing stops halfway."""
        self.inside("mkdir", "-p", "/srv-ctrl-c")
        self.command(["docker", "cp", str(self.work / "srv-ctrl-c") + "/.", f"{self.container}:/srv-ctrl-c/"])
        self.inside("chmod", "-R", "a+rX", "/srv-ctrl-c")
        self.serve("/srv-ctrl-c", PORT + 1, "/tmp/server-ctrl-c.log")
        stand_in = {"KIRA_INSTALL_TEST_SERVER": f"http://127.0.0.1:{PORT + 1}"}
        # The live line with Ctrl+C typed again and again (it must run nothing that Ctrl+C ends),
        # NO_COLOR with one.
        for label, look, burst in (("the live line, Ctrl+C again and again", {"TERM": "xterm-256color"}, ["--burst"]),
                                   ("NO_COLOR", {"NO_COLOR": "1"}, [])):
            variables = self.env(HOME=f"/home/{USER}", **stand_in, **look)
            result = self.inside("/usr/local/bin/ctrl-c", *burst, "/usr/local/bin/run-install", "curl", "--terminal",
                                 user=USER, env=variables, check=False)
            out = result.stdout + result.stderr
            expect("[Ctrl+C typed: True," in out, "Ctrl+C was never typed:", out[-3000:])
            expect(result.returncode == 0, label, out[-3000:])
            for text in ("Waiting for apt to finish", f"Kira Terminal {self.version} is installed.",
                         f"Kira Terminal {self.version} is ready."):
                expect(text in out, label, repr(text), out[-3000:])
            expect("Interrupted" not in out, label, out[-3000:])
            status = self.inside("dpkg-query", "--show", "--showformat=${Status} ${Version}", "kira-terminal",
                                 check=False).stdout.strip()
            expect(status == f"install ok installed {self.version}", label, status)
            expect(self.inside("dpkg", "--audit").stdout.strip() == "", label, "dpkg --audit is not empty")
            expect(self.inside("cat", "/var/tmp/kira-postinst.log").stdout.split() == ["start", "end"], label,
                   "the postinst did not finish")
            expect(not self.inside("sh", "-c", "ls -d /tmp/kira.* 2>/dev/null", check=False).stdout.strip(), label)
            self.record(f"Ctrl+C while dpkg configures the package, with {label}: apt finishes, installed",
                        result, status=status)
            self.inside("dpkg", "--purge", "kira-terminal")
            self.inside("rm", "-f", "/var/tmp/kira-postinst.log")

    def user_with_sudo(self) -> None:
        self.start("user-with-sudo", ["curl", "openssl", "sudo"])
        self.inside("sh", "-c", f"echo '{USER} ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/{USER} && "
                                f"chmod 0440 /etc/sudoers.d/{USER}")
        self.ctrl_c_during_apt()
        terminal = f"kira-terminal_ubuntu{self.ubuntu}_amd64.deb"
        desktop = f"kira-desktop_ubuntu{self.ubuntu}_amd64.deb"

        result = self.run("curl", answers=[("[1]:", "1\n")])
        out = result.stdout + result.stderr
        expect(result.returncode == 0, out[-3000:])
        for text in ("Which edition should I install?", "Kira Terminal", "Type 1 or 2 and press Enter [1]:",
                     "Signature and checksum verified",
                     "sudo env DEBIAN_FRONTEND=noninteractive apt install -y --no-remove /tmp/kira.",
                     f"Kira Terminal {self.version} is ready.", "kira update", "kira --help"):
            expect(text in out, (text, out[-3000:]))
        expect(self.installed() == {"kira-terminal": self.version})
        expect(self.kira_version("kira") == f"Kira Terminal {self.version}")
        expect(not self.inside("sh", "-c", "ls -d /tmp/kira.* 2>/dev/null", check=False).stdout.strip())
        self.record("new Kira Terminal, user with sudo, the question answered in a terminal", result,
                    installed=self.installed())

        result = self.run("curl")
        expect(result.returncode == 0 and "is already installed and up to date" in result.stdout, result.stdout)
        expect("Downloading" not in result.stdout and "Downloaded" not in result.stdout)
        self.record("the same command again: already up to date", result)

        result = self.run("curl", "--desktop")
        out = result.stdout + result.stderr
        expect(result.returncode == 0, out[-3000:])
        expect("Kira Desktop takes the place of Kira Terminal" in out and desktop in out)
        expect(self.installed() == {"kira-desktop": self.version})
        expect(self.kira_version("kira-desktop") == f"Kira Desktop {self.version}")
        expect("anonymous version statistics" in out)
        self.record("switch to Kira Desktop with --desktop, without a terminal", result, installed=self.installed())

        result = self.run("curl", "--terminal")
        expect(result.returncode == 1 and "add --yes" in result.stderr, result.stdout + result.stderr)
        expect(self.installed() == {"kira-desktop": self.version})
        self.record("back to Kira Terminal without a terminal and without --yes: refused", result)

        result = self.run("curl", "--terminal", answers=[("[y/N]", "y\n"), ("[Y/n]", "y\n")])
        out = result.stdout + result.stderr
        expect(result.returncode == 0, out[-3000:])
        expect("Do you want to replace Kira Desktop with Kira Terminal alone?" in out)
        # apt 2.7 (24.04) and apt 3 (26.04) word the removal differently.
        expect(("The following packages will be REMOVED" in out or "REMOVING:" in out) and "kira-desktop" in out)
        expect("sudo apt install /tmp/kira." in out and terminal in out and "sudo apt autoremove" in out)
        expect(self.installed() == {"kira-terminal": self.version})
        self.record("back to Kira Terminal in a terminal: the yes of the script, then apt's", result,
                    installed=self.installed())
        if self.previous is not None:
            self.sudo_sh_and_the_user_s_service()

    def services(self) -> list[str]:
        """The command lines of the Kira services running in the container."""
        listing = self.inside("sh", "-c", "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline 2>/dev/null; echo; done",
                              check=False).stdout
        return [line for line in listing.splitlines() if "/launcher.py service" in line]

    def start_user_service(self) -> None:
        """The release before's service for the test user, on with nothing open (as `kira` leaves it)."""
        self.command(["docker", "exec", "--detach", "--user", USER, "--workdir", f"/home/{USER}",
                      "--env", f"HOME=/home/{USER}", "--env", "KIRA_NETWORK=local", self.container,
                      "sh", "-c", "exec kira-desktop service >/tmp/kira-test-service.log 2>&1"])
        socket = f"/home/{USER}/.local/state/kira/runtime/service.sock"
        for _ in range(150):
            if self.services() and self.inside("test", "-S", socket, check=False).returncode == 0:
                return
            time.sleep(0.2)
        raise InstallCheckFailed("the service of the release before did not start: "
                                 + self.inside("cat", "/tmp/kira-test-service.log", check=False).stdout[-2000:])

    def sudo_sh_and_the_user_s_service(self) -> None:
        """curl … | sudo sh stops the service of the person who ran sudo as theirs; root without
        sudo leaves another user's service alone and refuses."""
        assert self.previous is not None
        name = f"kira-desktop_ubuntu{self.ubuntu}_amd64.deb"
        self.command(["docker", "cp", str(self.previous / name), f"{self.container}:/tmp/previous.deb"])
        self.inside("chmod", "0644", "/tmp/previous.deb")
        self.apt_get("install", "--yes", "--allow-downgrades", "/tmp/previous.deb")
        before = self.installed().get("kira-desktop", "")
        expect(before and before != self.version, "the release before is not installed:", before)
        self.start_user_service()
        result = self.run("curl-sudo")
        out = result.stdout + result.stderr
        expect(result.returncode == 0, out[-3000:])
        expect(f"Kira Desktop {before} is installed: updating it to {self.version}." in out, out[-3000:])
        expect(self.installed() == {"kira-desktop": self.version}, self.installed())
        expect(not self.services(), "the user's service is still on:", self.services())
        self.record(f"curl | sudo sh with Kira Desktop {before} and the user's service on: stopped as theirs, "
                    "updated", result, installed=self.installed())

        self.apt_get("install", "--yes", "--allow-downgrades", "/tmp/previous.deb")
        self.start_user_service()
        result = self.run("curl", user="root")
        out = result.stdout + result.stderr
        expect(result.returncode == 1 and "Kira is on for another user of this computer" in out, out[-3000:])
        expect("Downloading" not in out and self.installed() == {"kira-desktop": before}, out[-3000:])
        expect(len(self.services()) == 1, "the user's service did not stay on:", self.services())
        self.record("root without sudo and another user's service on: refused before downloading", result)
        self.inside("kira-desktop", "stop-service", user=USER, env={"HOME": f"/home/{USER}", "KIRA_NETWORK": "local"},
                    check=False)

    def root_without_sudo(self) -> None:
        self.start("root-without-sudo", ["wget", "openssl"])
        expect(self.inside("sh", "-c", "command -v sudo", check=False).returncode != 0)
        result = self.run("wget", "--desktop", user="root")
        out = result.stdout + result.stderr
        expect(result.returncode == 0, out[-3000:])
        expect("Installing with: env DEBIAN_FRONTEND=noninteractive apt install -y --no-remove /tmp/kira." in out)
        expect(self.installed() == {"kira-desktop": self.version})
        self.record("new Kira Desktop as root without sudo, with wget", result, installed=self.installed())
        if self.previous is not None:
            self.previous_release()

    def previous_release(self) -> None:
        """The release before (with `kira update`) put back, then updated by the script itself:
        without a terminal (ssh host 'curl … | sh'), and in a terminal with --yes."""
        assert self.previous is not None
        name = f"kira-desktop_ubuntu{self.ubuntu}_amd64.deb"
        self.command(["docker", "cp", str(self.previous / name), f"{self.container}:/tmp/previous.deb"])
        for label, answers, options in (("without a terminal", None, ()), ("in a terminal with --yes", [], ("--yes",))):
            self.apt_get("install", "--yes", "--allow-downgrades", "/tmp/previous.deb")
            before = self.installed().get("kira-desktop", "")
            expect(before and before != self.version, "the release before is not installed:", before)
            result = self.run("wget", *options, user="root", answers=answers)
            out = result.stdout + result.stderr
            expect(result.returncode == 0, label, out[-3000:])
            expect(f"Kira Desktop {before} is installed: updating it to {self.version}." in out, label, out[-3000:])
            expect('"kira update"' not in out, label, out[-3000:])
            expect(self.installed() == {"kira-desktop": self.version}, label, self.installed())
            self.record(f"Kira Desktop {before} updated by the script {label}", result, installed=self.installed())

    def stops_before_downloading(self) -> None:
        self.start("stops-before-downloading", ["curl"], recommends=False)
        server_log_before = self.requests()
        expect(self.inside("sh", "-c", "command -v openssl", check=False).returncode != 0)
        result = self.run("curl")
        expect(result.returncode == 1 and "openssl is missing" in result.stderr, result.stderr)
        self.record("openssl missing: stops before downloading", result)

        self.apt_get("install", "--yes", "--no-install-recommends", "openssl")
        result = self.run("curl")
        expect(result.returncode == 1 and "needs sudo, which this system does not have" in result.stderr, result.stderr)
        self.record("a user on a system without sudo: stops before downloading", result)

        self.apt_get("install", "--yes", "--no-install-recommends", "sudo")
        result = self.run("curl")
        expect(result.returncode == 1 and "sudo asks for a password" in result.stderr, result.stderr)
        self.record("a user sudo does not let in, without a terminal: stops before downloading", result)

        # Only install.sh itself was asked of the server: no package, no SHA256SUMS.
        asked = self.requests()[len(server_log_before):]
        expect(len([line for line in asked if "/install.sh " in line]) == 3, asked)
        expect(self.installed() == {})
        expect(not [line for line in asked if ".deb" in line or "SHA256SUMS" in line], asked)

    def requests(self) -> list[str]:
        """What the test server was asked, in order."""
        log = self.inside("cat", "/tmp/server.log", check=False).stdout
        return [line for line in log.splitlines() if '"GET ' in line]

    # --------------------------------------------------------------------------------- all

    def verify(self) -> None:
        self.prepare_release()
        self.user_with_sudo()
        self.root_without_sudo()
        self.stops_before_downloading()
        self.report["status"] = "PASS"

    def finish(self) -> None:
        removed = True
        for container in self.containers:
            if self.keep:
                removed = False
                continue
            try:
                self.command(["docker", "rm", "--force", container], check=False, timeout=120)
            except subprocess.TimeoutExpired:
                removed = False
        shutil.rmtree(self.work, ignore_errors=True)
        self.report["containers_removed"] = removed
        self.report["finished_at"] = datetime.now(UTC).isoformat()
        self.save()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("assets", type=Path, help="The folder with the release's Ubuntu packages")
    parser.add_argument("--target", choices=tuple(UBUNTU), default="noble")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--keep-container", action="store_true")
    parser.add_argument("--previous", type=Path,
                        help="A folder with the Ubuntu packages of the release before (from 0.47.0)")
    args = parser.parse_args()
    if shutil.which("docker") is None:
        parser.error("Docker is required")
    evidence = args.evidence or ROOT / "build/releases/install-script" / args.target
    check = InstallCheck(args.assets, args.target, evidence, args.keep_container, args.previous)
    start = time.monotonic()
    try:
        check.verify()
        print(f"PASS: {check.evidence / 'install-script.json'}", flush=True)
        return 0
    except Exception as exc:  # any failure ends in a FAIL report
        check.report["status"] = "FAIL"
        check.report["error"] = str(exc) or repr(exc)
        print(f"FAIL: {exc!r}\nEvidence: {check.evidence}", file=sys.stderr, flush=True)
        return 1
    finally:
        check.report["duration_seconds"] = round(time.monotonic() - start, 3)
        check.finish()


if __name__ == "__main__":
    sys.exit(main())
