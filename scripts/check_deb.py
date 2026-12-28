#!/usr/bin/env python3
"""Verify an installed .deb in an owned disposable Ubuntu target container.

Runs real installed QML/service smoke checks as an unprivileged user outside the
checkout. Providers are intentionally absent. A synthetic package revision tests
package-manager upgrade/removal behavior; it does not claim a schema migration.
No host installation, privileged container, or host data mount is used.

``--edition terminal`` checks Kira Terminal alone: nothing graphical comes with it,
`kira` works, a real turn reaches a scripted OpenAI-compatible server through the
installed service, and switching to Kira Desktop and back keeps the profile and one
service. ``--upgrade-from`` also installs a published package first (kira-desktop, or
kira-terminal from 0.47), runs it once as root, makes a profile with it, then installs this
package over it. Both checks also run Kira as root, then a version identical but for its
number: the person must see the new version, and removal must leave nothing in /opt.
The container is offline except while apt-get runs.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
# Noble validation image, pinned by digest like the resolute recipe's images.
NOBLE_IMAGE = "ubuntu:24.04@sha256:68ee22004a9109b44973313b02ff7b1de250f1de0f5ecb628d73f579aaff33ac"
TEST_USER = "kira-test"
TEST_HOME = f"/home/{TEST_USER}"
TEST_RUNTIME = f"{TEST_HOME}/runtime"
PACKAGES = {"desktop": "kira-desktop", "terminal": "kira-terminal"}
# The scripted OpenAI-compatible server of the turn (tests/fixtures), on a fixed port of the
# container's own loopback.
ENDPOINT = ROOT / "tests/fixtures/fake_openai_endpoint.py"
ENDPOINT_PORT = 18431
ENDPOINT_MODEL = "openai_compatible:modello-finto"
# Nothing of a display or a graphical toolkit may come with Kira Terminal.
GRAPHICAL_PACKAGES = re.compile(
    r"^(libx|libgl|libegl|libopengl|libwayland|libnss3|libnspr4|libdrm|libgbm|libvulkan|mesa-|libgtk|"
    r"libatk|libatspi|libcairo|libpango|libharfbuzz|libfontconfig|libfreetype|fontconfig|fonts-|"
    r"x11-|xvfb|xauth|xkb-data|libcups|libasound|libdbus|dbus|.*qt[56]|libqt|python3-pyside|"
    r"libpython3.*-tk|tk8|libtk)")


def root_of(package: str) -> str:
    return f"/opt/{package}"


class PackageCheck:
    def __init__(self, artifact: Path, evidence: Path, keep: bool = False,
                 target: str = "noble", edition: str = "desktop", other: Path | None = None,
                 upgrade_from: Path | None = None, service: bool = True, only_upgrade: bool = False) -> None:
        self.artifact = artifact.resolve(strict=True)
        self.other = other.resolve(strict=True) if other else None
        self.upgrade_from = upgrade_from.resolve(strict=True) if upgrade_from else None
        self.evidence = evidence.resolve()
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.edition = edition
        self.package = PACKAGES[edition]
        self.root = root_of(self.package)
        self.service = service
        self.only_upgrade = only_upgrade
        self.container = f"kira-package-validation-{uuid.uuid4().hex[:10]}"
        self.containers: list[str] = []
        self.keep = keep
        self.target = target
        self.image = (json.loads((ROOT / "packaging/resolute/source.json").read_text())["base_image"]
                      if target == "resolute" else NOBLE_IMAGE)
        self.log_path = self.evidence / "package-validation.log"
        self.report_path = self.evidence / "package-validation.json"
        with self.artifact.open("rb") as package:
            artifact_sha256 = hashlib.file_digest(package, "sha256").hexdigest()
        limitations = ["Container has no running systemd user manager or KDE/Wayland desktop",
                       "The container is offline (only loopback) except while apt-get runs; Kira runs "
                       "with KIRA_NETWORK=local",
                       "External providers are absent; these checks do not verify live inference",
                       "Synthetic upgrade changes Debian version metadata only, not application schema"]
        if not service:
            limitations.append("Run without the steps that start Kira's service (--without-service)")
        self.report: dict[str, Any] = {
            "status": "RUNNING", "test_kind": "real installed package in disposable container",
            "started_at": datetime.now(UTC).isoformat(), "image": self.image, "target": target,
            "edition": edition, "package": self.package,
            "artifact": str(self.artifact),
            "artifact_sha256": artifact_sha256,
            "container": self.container, "steps": [], "smoke_reports": {},
            "limitations": limitations,
        }

    def command(self, argv: list[str], *, timeout: int = 180, quiet: bool = False) -> str:
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(argv) + "\n")
        try:
            completed = subprocess.run(argv, text=True, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            partial = exc.stdout or ""
            if isinstance(partial, bytes):
                partial = partial.decode("utf-8", "replace")
            with self.log_path.open("a", encoding="utf-8") as log:
                log.write(partial + "\nCOMMAND TIMED OUT\n")
            raise
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(completed.stdout + "\n")
        if not quiet:
            print(f"[{completed.returncode}] {' '.join(argv[:5])}", flush=True)
        if completed.returncode != 0:
            raise RuntimeError(f"Command failed ({completed.returncode}): {argv!r}\n"
                               f"{completed.stdout[-6000:]}")
        return completed.stdout

    def inside(self, *argv: str, user: bool = False, timeout: int = 180,
               quiet: bool = False, workdir: str = "/tmp") -> str:
        prefix = ["docker", "exec", "--workdir", workdir, self.container]
        if user:
            prefix += ["runuser", "--user", TEST_USER, "--", "env",
                       f"XDG_RUNTIME_DIR={TEST_RUNTIME}", "KIRA_NETWORK=local"]
        return self.command(prefix + list(argv), timeout=timeout, quiet=quiet)

    def record(self, step: str, **evidence: Any) -> None:
        self.report["steps"].append({"step": step, "status": "PASS", **evidence})
        self.save()

    def save(self) -> None:
        self.report_path.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")

    def copy_out(self, source: str, destination: Path) -> None:
        self.command(["docker", "cp", f"{self.container}:{source}", str(destination)], quiet=True)

    # ---------------------------------------------------------------- one container

    def start_container(self, label: str) -> None:
        """A new disposable container of the target image, with the test user; becomes self.container."""
        self.container = f"kira-package-validation-{uuid.uuid4().hex[:10]}"
        self.command(["docker", "run", "--detach", "--name", self.container,
                      "--label", "org.kira.test=package-validation", self.image,
                      "sleep", "infinity"], timeout=300)
        self.containers.append(self.container)
        self.network(False)
        self.report.setdefault("containers", {})[label] = self.container
        self.report["image_id"] = self.command(
            ["docker", "inspect", "--format", "{{.Image}}", self.container], quiet=True).strip()
        # Ubuntu's minimal Docker image excludes /usr/share/doc by default.
        # Include the packages' notices explicitly, matching a normal desktop install.
        self.inside("sh", "-c", "printf '%s\\n' "
                    "'path-include=/usr/share/doc/kira-desktop' "
                    "'path-include=/usr/share/doc/kira-desktop/*' "
                    "'path-include=/usr/share/doc/kira-terminal' "
                    "'path-include=/usr/share/doc/kira-terminal/*' "
                    "> /etc/dpkg/dpkg.cfg.d/zz-kira-package-test")
        self.report["container_documentation_override"] = (
            "Explicit dpkg path-include for /usr/share/doc/kira-desktop/* and /usr/share/doc/kira-terminal/*")
        self.inside("useradd", "--create-home", "--uid", "1001", "--shell", "/bin/bash", TEST_USER)
        self.inside("install", "--directory", "--mode", "0700", "--owner", TEST_USER,
                    "--group", TEST_USER, TEST_RUNTIME)
        self.apt("update", timeout=300)

    def network(self, online: bool) -> None:
        """Kira never reaches the network in the container: only apt does, while it installs."""
        self.command(["docker", "network", "connect" if online else "disconnect", "bridge", self.container],
                     quiet=True)

    def apt(self, *argv: str, timeout: int = 300) -> str:
        self.network(True)
        try:
            return self.inside("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", *argv, timeout=timeout)
        finally:
            self.network(False)

    def copy_in(self, source: Path, target: str) -> None:
        self.command(["docker", "cp", str(source), f"{self.container}:{target}"])
        with source.open("rb") as stream:
            expected = hashlib.file_digest(stream, "sha256").hexdigest()
        copied = self.inside("sha256sum", target, quiet=True).split()[0]
        assert copied == expected, f"{source.name} changed while copying"

    def installed_packages(self) -> dict[str, str]:
        listing = self.inside("dpkg-query", "--show", "--showformat=${Package}\t${Version}\t${Status}\n",
                              quiet=True)
        return {name: version for name, version, status in
                (line.split("\t") for line in listing.splitlines() if line.count("\t") == 2)
                if status == "install ok installed"}

    def apt_install(self, deb: str, removes: str | None = None, recommends: bool = True) -> dict[str, Any]:
        """apt installs ``deb``; apt says first that it removes ``removes`` (the other edition)."""
        options = [] if recommends else ["--no-install-recommends"]
        simulated = self.inside("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install",
                                "--simulate", *options, deb, timeout=300, quiet=True)
        removed = sorted(set(re.findall(r"^Remv (\S+)", simulated, re.MULTILINE)))
        assert removed == ([removes] if removes else []), (
            f"apt would remove {removed}, expected {[removes] if removes else []}")
        if removes:
            # Interactive apt asks before it removes a package: the list says which.
            listed = simulated.split("The following packages will be REMOVED:", 1)
            assert len(listed) == 2 and removes in listed[1].split("\n", 2)[1], simulated[-2000:]
        before = self.installed_packages()
        self.apt("install", "-y",
                    *options, deb, timeout=900)
        after = self.installed_packages()
        return {"removed": removed, "added": sorted(set(after) - set(before)),
                "gone": sorted(set(before) - set(after))}

    def require_files(self, present: list[str], absent: list[str]) -> None:
        self.inside("python3", "-c", "import pathlib,sys; i=sys.argv.index('--'); "
                    "missing=[p for p in sys.argv[1:i] if not pathlib.Path(p).is_file()]; "
                    "left=[p for p in sys.argv[i+1:] if pathlib.Path(p).exists()]; "
                    "assert not missing and not left, (missing, left)", *present, "--", *absent)

    def edition_files(self, package: str) -> tuple[list[str], list[str]]:
        """What an installed edition has and does not have (the other edition's files)."""
        other = PACKAGES["terminal" if package == "kira-desktop" else "desktop"]
        common = ["/usr/bin/kira", "/usr/libexec/kira/install-deb", "/usr/share/applications/kira-terminal.desktop",
                  "/usr/lib/systemd/user/kira-desktop.service", f"{root_of(package)}/launcher.py",
                  f"{root_of(package)}/edition", f"{root_of(package)}/lib/kira/__init__.py",
                  f"/usr/share/doc/{package}/requirements.lock.txt"]
        if package == "kira-desktop":
            return ([*common, "/usr/bin/kira-desktop", "/usr/share/applications/kira-desktop.desktop"],
                    [f"{root_of(other)}/launcher.py"])
        return (common, ["/usr/bin/kira-desktop", "/usr/share/applications/kira-desktop.desktop",
                         f"{root_of(other)}/launcher.py", f"{root_of(package)}/lib/PySide6",
                         f"{root_of(package)}/lib/playwright"])

    def check_edition_installed(self, package: str) -> dict[str, Any]:
        """One edition in place: its files, its edition word and a unit that starts its own root."""
        present, absent = self.edition_files(package)
        self.require_files(present, absent)
        edition = self.inside("cat", f"{root_of(package)}/edition", quiet=True)
        assert edition == ("desktop" if package == "kira-desktop" else "terminal"), edition
        installed = self.installed_packages()
        assert package in installed and not ({"kira-desktop", "kira-terminal"} - {package}) & set(installed), installed
        units = self.inside("sh", "-c", "ls /usr/lib/systemd/user /etc/systemd/user 2>/dev/null | grep -i kira || true",
                            quiet=True).split()
        assert units == ["kira-desktop.service"], units
        unit = self.inside("cat", "/usr/lib/systemd/user/kira-desktop.service", quiet=True).splitlines()
        root = root_of(package)
        for line in ("OOMPolicy=continue", "KillMode=control-group",
                     f"ExecStart=/usr/bin/python3 -I -B {root}/launcher.py service",
                     f"ExecStopPost=-/usr/bin/python3 -I -B {root}/launcher.py service-stopped"):
            assert line in unit, f"kira-desktop.service lacks {line}"
        launcher = self.inside("sha256sum", f"{root}/launcher.py", quiet=True).split()[0]
        assert launcher == hashlib.sha256((ROOT / "packaging/launcher.py").read_bytes()).hexdigest()
        return {"package": package, "version": installed[package], "edition": edition, "units": units}

    def ownership(self, root: str | None = None) -> dict[str, Any]:
        launcher = f"{root or self.root}/launcher.py"
        code = """
import json, os, sys
from pathlib import Path
matches=[]; others=[]
for entry in Path('/proc').iterdir():
    if not entry.name.isdigit(): continue
    try:
        args=(entry/'cmdline').read_bytes().split(b'\\0')
        state=(entry/'stat').read_text().rsplit(')',1)[1].split()[0]
        if state=='Z' or b'service' not in args: continue
        if sys.argv[1].encode() in args:
            matches.append({'pid':int(entry.name),'uid':entry.stat().st_uid})
        elif any(arg.startswith(b'/opt/kira-') and arg.endswith(b'/launcher.py') for arg in args):
            others.append(int(entry.name))
    except (OSError,PermissionError,IndexError): pass
assert matches and all(p['uid']==os.getuid() for p in matches), matches
assert not others, ('service of another edition still running', others)
print(json.dumps({'service_processes':matches,'expected_uid':os.getuid()}))
"""
        return dict(json.loads(self.inside("python3", "-c", code, launcher, user=True, quiet=True)))

    def smoke(self, phase: str, platform: str = "offscreen") -> dict[str, Any]:
        command = ["env", f"QT_QPA_PLATFORM={platform}", "QT_QUICK_BACKEND=software",
                   "QT_LOGGING_RULES=qt.qpa.*=false", "/usr/bin/python3", "-I",
                   "/tmp/installed_smoke.py"]
        if platform == "xcb":
            command = ["dbus-run-session", "--", "xvfb-run", "--auto-servernum", *command]
        try:
            self.inside(*command, user=True, timeout=75)
        except (RuntimeError, subprocess.TimeoutExpired):
            # The service's own log says why it did not answer: keep it with the evidence.
            with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
                self.copy_out(f"{TEST_HOME}/.local/state/kira/service.log",
                              self.evidence / f"service-{phase}.log")
            raise
        destination = self.evidence / f"package-{phase}.json"
        self.copy_out(f"{TEST_HOME}/installed-report.json", destination)
        self.copy_out(f"{TEST_HOME}/installed-kira.png", self.evidence / f"package-{phase}.png")
        report = json.loads(destination.read_text())
        assert report["uid"] != 0 and report["cwd"] == "/tmp"
        assert report["qml_root"] and report["memory_persisted"] and report["clipboard"]
        assert report["platform"] == platform
        ownership = self.ownership()
        self.report["smoke_reports"][phase] = {**report, **ownership}
        self.record(phase, platform=platform, project_id=report["project_id"], **ownership)
        return dict(report)

    def stop_service(self, command: str = "") -> None:
        self.inside(command or ("/usr/bin/kira-desktop" if self.package == "kira-desktop" else "/usr/bin/kira"),
                    "stop-service", user=True, timeout=30)
        code = """
import fcntl,os,time
from pathlib import Path
socket=Path('""" + TEST_RUNTIME + """/kira/service.sock')
lock=Path.home()/'.local/share/kira/kira.lock'
def service_alive():
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit(): continue
        try:
            args=(entry/'cmdline').read_bytes().split(b'\\0')
            state=(entry/'stat').read_text().rsplit(')',1)[1].split()[0]
            if (entry.stat().st_uid==os.getuid() and state!='Z' and b'service' in args and
                any(arg.startswith(b'/opt/kira-') and arg.endswith(b'/launcher.py') for arg in args)):
                return True
        except (OSError,PermissionError,IndexError): pass
    return False
# Python >=3.13 may unlink the socket as soon as Server.close() begins.
# Quiescence requires the process and persistent-store lock to be released too.
for _ in range(600):
    if not socket.exists() and not service_alive():
        if not lock.exists():
            break
        with lock.open('rb') as descriptor:
            try:
                fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                break
    time.sleep(0.05)
else:
    raise AssertionError('Service process or data-store lock still active after shutdown')
"""
        self.inside("python3", "-c", code, user=True, quiet=True)

    def user_files(self) -> dict[str, str]:
        code = """
import contextlib,fcntl,hashlib,json,sqlite3
from pathlib import Path
home=Path.home()
paths={'database':home/'.local/share/kira/kira.sqlite3',
       'project_file':home/'kira-install-project/preserve-me.txt'}
with paths['database'].with_suffix('.lock').open('rb') as descriptor:
    fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with contextlib.closing(sqlite3.connect(paths['database'].as_uri()+'?mode=ro',uri=True)) as database:
        project_id=database.execute('SELECT id FROM projects').fetchone()[0]
        memory=database.execute('SELECT memory FROM projects').fetchone()[0]
    result={name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in paths.items()}
    result.update(project_id=project_id,memory=memory)
print(json.dumps(result))
"""
        return dict(json.loads(self.inside("python3", "-c", code, user=True, quiet=True)))

    def profile(self) -> dict[str, str]:
        """SHA-256 of every file of the profile (data, settings, state) and of the project folder."""
        code = """
import hashlib,json
from pathlib import Path
home=Path.home()
found={}
for top in ('.local/share/kira','.config/kira','.local/state/kira','progetto','kira-install-project'):
    for path in sorted((home/top).rglob('*')):
        if path.is_file() and not path.is_symlink():
            found[str(path.relative_to(home))]=hashlib.sha256(path.read_bytes()).hexdigest()
print(json.dumps(found))
"""
        files = dict(json.loads(self.inside("python3", "-c", code, user=True, quiet=True)))
        assert files, "The profile is empty"
        return files

    # ---------------------------------------------------------------- the Desktop

    def verify(self) -> None:
        self.log_path.write_text("Kira installed package validation\n", encoding="utf-8")
        self.save()
        if self.only_upgrade:
            if self.upgrade_from is None:
                raise RuntimeError("--only-upgrade needs --upgrade-from")
        elif self.edition == "terminal":
            self.verify_terminal()
        else:
            self.verify_desktop()
        if self.upgrade_from is not None:
            self.verify_upgrade()
        self.report["status"] = "PASS"

    def verify_desktop(self) -> None:
        self.start_container("desktop")
        self.copy_in(self.artifact, "/tmp/kira-original.deb")
        self.command(["docker", "cp", str(ROOT / "scripts/installed_smoke.py"),
                      f"{self.container}:/tmp/installed_smoke.py"])
        self.apt("install", "-y",
                    "--no-install-recommends", "/tmp/kira-original.deb", "xvfb", "xauth",
                    "dbus-x11", "fonts-dejavu-core", timeout=600)
        version = self.inside("dpkg-query", "--show", "--showformat=${Version}",
                              "kira-desktop", quiet=True).strip()
        self.report["version"] = version
        self.report["os_release"] = self.inside("cat", "/etc/os-release", quiet=True)
        self.report["python"] = self.inside("python3", "--version", quiet=True).strip()
        expected_python = "Python 3.14." if self.target == "resolute" else "Python 3.12."
        assert self.report["python"].startswith(expected_python), self.report["python"]
        fields = self.inside("dpkg-query", "--show", "--showformat=${Conflicts}|${Replaces}",
                             "kira-desktop", quiet=True)
        assert fields == "kira-terminal|kira-terminal", fields
        files = ["/usr/bin/kira-desktop", "/usr/bin/kira",
                 "/usr/share/applications/kira-desktop.desktop",
                 "/usr/share/applications/kira-terminal.desktop",
                 "/usr/lib/systemd/user/kira-desktop.service",
                 "/usr/share/pixmaps/kira-desktop.png",
                 *(f"/usr/share/icons/hicolor/{size}x{size}/apps/kira-desktop.png"
                   for size in (16, 24, 32, 48, 64, 128, 256, 512)),
                 "/opt/kira-desktop/lib/kira/ui/qml/Main.qml",
                 "/usr/share/doc/kira-desktop/requirements.lock.txt"]
        self.inside("python3", "-c", "import pathlib,sys; missing=[p for p in sys.argv[1:] "
                    "if not pathlib.Path(p).is_file()]; assert not missing, missing; "
                    "print('All installed resources present')", *files)
        self.report["installed_files"] = files
        self.report["edition_files"] = self.check_edition_installed("kira-desktop")
        # The unit keeps the service when the kernel ends a command for lack of memory, and
        # records why it stopped; the record command works from the installed package.
        self.service_stopped_record("/usr/bin/kira-desktop")
        self.report["launcher_version"] = self.inside("/usr/bin/kira-desktop", "--version",
                                                     user=True, quiet=True).strip()
        # `kira` is Kira Terminal: the same program and version, started in the terminal.
        short_version = self.inside("/usr/bin/kira", "--version", user=True, quiet=True).strip()
        assert short_version == f"Kira Terminal {VERSION}", short_version
        # The package version (pyproject) and the application version (kira.__version__) agree.
        assert self.report["launcher_version"] == f"Kira Desktop {VERSION}", self.report["launcher_version"]
        self.record("fresh_install", debian_version=version)
        original = self.smoke("installed-offscreen")
        self.smoke("installed-xcb", "xcb")
        self.stop_service()
        preserved = self.user_files()
        self.inside("dpkg-deb", "--raw-extract", "/tmp/kira-original.deb", "/tmp/kira-upgrade")
        upgrade_version = version + "+packagetest1"
        self.inside("python3", "-c",
                    "from pathlib import Path; import sys; p=Path('/tmp/kira-upgrade/DEBIAN/control'); "
                    "lines=p.read_text().splitlines(); p.write_text('\\n'.join('Version: '+sys.argv[1] "
                    "if line.startswith('Version: ') else line for line in lines)+'\\n')",
                    upgrade_version)
        self.inside("dpkg-deb", "--root-owner-group", "-Zgzip", "-z1", "--build",
                    "/tmp/kira-upgrade", "/tmp/kira-upgrade.deb", timeout=180)
        self.apt("install", "-y",
                    "/tmp/kira-upgrade.deb", timeout=300)
        installed_version = self.inside("dpkg-query", "--show", "--showformat=${Version}",
                                        "kira-desktop", quiet=True).strip()
        assert installed_version == upgrade_version
        assert self.user_files() == preserved
        self.record("package_upgrade_preserves_user_files", from_version=version,
                    to_version=upgrade_version, hashes=preserved)
        upgraded = self.smoke("upgraded-offscreen")
        assert upgraded["project_id"] == original["project_id"]
        self.stop_service()
        before_removal = self.user_files()
        self.apt("remove", "-y",
                    "kira-desktop", timeout=300)
        self.inside("python3", "-c", "from pathlib import Path; "
                    "assert not Path('/usr/bin/kira-desktop').exists(); "
                    "assert not Path('/usr/bin/kira').exists(); "
                    "assert not Path('/usr/share/applications/kira-desktop.desktop').exists(); "
                    "assert not Path('/usr/share/applications/kira-terminal.desktop').exists(); "
                    "assert not Path('/usr/lib/systemd/user/kira-desktop.service').exists(); "
                    "assert not Path('/opt/kira-desktop').exists(), 'apt remove left /opt/kira-desktop'")
        assert self.user_files() == before_removal
        self.record("package_removal_preserves_user_files", hashes=before_removal)
        self.apt("install", "-y",
                    "/tmp/kira-original.deb", timeout=300)
        assert self.user_files() == before_removal
        reinstalled = self.smoke("reinstalled-offscreen")
        assert reinstalled["project_id"] == original["project_id"]
        self.stop_service()
        self.record("reinstall_preserves_project_and_launches", project_id=original["project_id"])
        self.verify_bytecode("/tmp/kira-original.deb")

    def service_stopped_record(self, command: str) -> None:
        self.inside("env", "SERVICE_RESULT=oom-kill", "EXIT_CODE=killed", "EXIT_STATUS=KILL",
                    command, "service-stopped", user=True)
        record = json.loads(self.inside("python3", "-c", "from pathlib import Path; p=Path.home()/"
                                        "'.local/state/kira/service-stop.json'; print(p.read_text()); "
                                        "p.unlink()", user=True, quiet=True))
        assert record["result"] == "oom-kill" and record["exit_status"] == "KILL", record
        self.record("systemd_unit_keeps_service_on_command_oom", stop_record=record)

    # ---------------------------------------------------------------- Kira Terminal alone

    def verify_terminal(self) -> None:
        if self.other is None:
            raise RuntimeError("The Terminal check needs the Desktop package of the same build (--desktop-deb)")
        self.start_container("terminal")
        self.copy_in(self.artifact, "/tmp/kira-terminal.deb")
        self.copy_in(self.other, "/tmp/kira-desktop.deb")
        base = self.installed_packages()
        # 1. As a person installs it (with the recommended packages): nothing graphical comes along.
        install = self.apt_install("/tmp/kira-terminal.deb")
        graphical = [name for name in install["added"] if GRAPHICAL_PACKAGES.match(name)]
        assert not graphical, f"Kira Terminal brought graphical packages: {graphical}"
        self.report["version"] = self.inside("dpkg-query", "--show", "--showformat=${Version}",
                                             "kira-terminal", quiet=True).strip()
        self.report["os_release"] = self.inside("cat", "/etc/os-release", quiet=True)
        self.report["python"] = self.inside("python3", "--version", quiet=True).strip()
        expected_python = "Python 3.14." if self.target == "resolute" else "Python 3.12."
        assert self.report["python"].startswith(expected_python), self.report["python"]
        fields = self.inside("dpkg-query", "--show",
                             "--showformat=${Depends}|${Recommends}|${Suggests}|${Conflicts}|${Replaces}",
                             "kira-terminal", quiet=True)
        depends, recommends, suggests, conflicts, replaces = fields.split("|")
        assert (conflicts, replaces) == ("kira-desktop", "kira-desktop"), fields
        self.record("fresh_install_without_graphics", debian_version=self.report["version"],
                    added_packages=install["added"], depends=depends, recommends=recommends, suggests=suggests,
                    base_packages=len(base))
        self.report["edition_files"] = self.check_edition_installed("kira-terminal")
        self.terminal_contents()
        self.terminal_commands()
        self.service_stopped_record("/usr/bin/kira")
        # 2. A profile with a chat: a real turn through the installed service.
        if self.service:
            chat = self.provider_turn("/usr/bin/kira", "terminal")
            self.stop_service("/usr/bin/kira")
        else:
            chat = self.synthetic_profile()
        profile = self.profile()
        # 3. Kira Desktop over Kira Terminal, then Kira Terminal again: one edition, one unit,
        # the same profile, and each edition's service finds the chat.
        for package, deb, command, removes in (
                ("kira-desktop", "/tmp/kira-desktop.deb", "/usr/bin/kira-desktop", "kira-terminal"),
                ("kira-terminal", "/tmp/kira-terminal.deb", "/usr/bin/kira", "kira-desktop")):
            switch = self.apt_install(deb, removes=removes)
            installed = self.check_edition_installed(package)
            assert self.profile() == profile, f"Switching to {package} changed the profile"
            found = None
            if self.service:
                found = self.find_chat(command, chat)
                self.ownership(root_of(package))
                self.stop_service(command)
                profile = self.profile()
            self.record(f"switch_to_{package}_keeps_profile_and_one_service", removed=switch["removed"],
                        added_packages=switch["added"], installed=installed, chat=found,
                        profile_files=len(profile))
        # 4. Removal and purge keep the person's profile, as for Kira Desktop.
        self.apt("remove", "-y", "kira-terminal",
                    timeout=300)
        gone = ["/usr/bin/kira", "/usr/share/applications/kira-terminal.desktop",
                "/usr/lib/systemd/user/kira-desktop.service", "/opt/kira-terminal"]
        self.require_files([], gone)
        assert self.profile() == profile
        self.record("package_removal_preserves_profile", profile_files=len(profile))
        self.apt_install("/tmp/kira-terminal.deb")
        self.apt("purge", "-y", "kira-terminal",
                    timeout=300)
        self.require_files([], gone)
        status = self.inside("sh", "-c", "dpkg-query --show --showformat='${Status}' kira-terminal 2>&1 || true",
                             quiet=True)
        assert "installed" not in status or "not-installed" in status or "no packages found" in status, status
        assert self.profile() == profile
        self.record("package_purge_preserves_profile", dpkg_status=status.strip(), profile_files=len(profile))
        # 5. Bytecode written as root by an earlier Kira never outlives an upgrade.
        self.apt_install("/tmp/kira-terminal.deb")
        self.verify_bytecode("/tmp/kira-terminal.deb")

    def terminal_contents(self) -> None:
        """No window libraries, no Qt licenses, the dependency list without PySide6 and playwright."""
        code = """
import json, sys
from pathlib import Path
root=Path('/opt/kira-terminal/lib'); doc=Path('/usr/share/doc/kira-terminal')
names={entry['name'].lower() for entry in json.loads((doc/'dependencies.json').read_text())}
window={'pyside6-essentials','pyside6_essentials','shiboken6','playwright','greenlet'}
assert not names & window, names & window
assert not [p for p in ('PySide6','shiboken6','playwright','greenlet') if (root/p).exists()]
licenses=sorted(p.name for p in (doc/'licenses').iterdir())
assert not {'LGPL-3.0-only.txt','GPL-3.0-only.txt','Qt-GPL-exception-1.0.txt'} & set(licenses), licenses
# Pillow's wheels bring their native libraries: the Linux texts, not the Windows ones.
assert [n for n in licenses if n.startswith('Pillow-')] == ['Pillow-13.0.0-linux-wheels.txt'], licenses
assert (root/'PIL').is_dir() and (root/'pillow.libs').is_dir()
lock=(doc/'requirements.lock.txt').read_text().lower()
assert 'pyside6' not in lock.split('# kira terminal',1)[-1].split('\\n',1)[-1] and 'playwright==' not in lock
entry=dict(l.split('=',1) for l in Path('/usr/share/applications/kira-terminal.desktop').read_text().splitlines() if '=' in l)
assert (entry['Name'], entry['Exec'], entry['Terminal']) == ('Kira Terminal', 'kira', 'true'), entry
size=sum(p.stat().st_size for p in Path('/opt/kira-terminal').rglob('*') if p.is_file())
print(json.dumps({'dependencies':len(names),'licenses':licenses,'opt_bytes':size}))
"""
        contents = json.loads(self.inside("python3", "-c", code, quiet=True))
        self.record("terminal_contents_without_window_libraries", **contents)

    def terminal_commands(self) -> None:
        version = self.inside("/usr/bin/kira", "--version", user=True, quiet=True).strip()
        assert version == f"Kira Terminal {VERSION}", version
        # Without a terminal, `kira` says how to use -p and ends.
        code = ("import subprocess; r=subprocess.run(['/usr/bin/kira'], stdin=subprocess.DEVNULL, "
                "capture_output=True, text=True, timeout=60); "
                "assert r.returncode == 2 and 'kira -p' in r.stderr, (r.returncode, r.stderr[-800:]); print(r.returncode)")
        self.inside("python3", "-c", code, user=True, quiet=True)
        # The window's functions say they are only in Kira Desktop, without a trace.
        refused = {}
        for argv in (["--finestra"], ["spotlight"], ["browser-install"]):
            code = ("import subprocess, sys; r=subprocess.run(['/usr/bin/kira', *sys.argv[1:]], stdin=subprocess.DEVNULL, "
                    "capture_output=True, text=True, timeout=60); "
                    "assert r.returncode == 2, (r.returncode, r.stdout[-400:], r.stderr[-800:]); "
                    "assert 'Kira Desktop' in r.stderr and 'Traceback' not in r.stderr, r.stderr[-800:]; "
                    "print(r.stderr.strip().splitlines()[0])")
            refused[" ".join(argv)] = self.inside("python3", "-c", code, *argv, user=True, quiet=True).strip()
        self.record("kira_command", version=version, desktop_only=refused)

    def start_endpoint(self) -> None:
        self.command(["docker", "cp", str(ENDPOINT), f"{self.container}:/tmp/fake_openai_endpoint.py"])
        self.command(["docker", "exec", "--detach", "--workdir", "/tmp", self.container, "runuser", "--user",
                      TEST_USER, "--", "python3", "-I", "/tmp/fake_openai_endpoint.py", str(ENDPOINT_PORT)])
        code = ("import time, urllib.request\n"
                "for _ in range(100):\n"
                "    try:\n"
                f"        urllib.request.urlopen('http://127.0.0.1:{ENDPOINT_PORT}/v1/models', timeout=2).read(); break\n"
                "    except OSError: time.sleep(0.1)\n"
                "else: raise SystemExit('The scripted server did not start')\n")
        self.inside("python3", "-c", code, quiet=True)

    def rpc(self, command: str, method: str, params: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
        output = self.inside("env", "QT_QPA_PLATFORM=offscreen", command, "rpc", method, json.dumps(params),
                             user=True, timeout=timeout, quiet=True)
        return dict(json.loads(output))

    def provider_turn(self, command: str, label: str) -> dict[str, Any]:
        """A real turn: `kira -p` through the installed service to the scripted server."""
        self.start_endpoint()
        try:
            doctor = json.loads(self.inside("env", "QT_QPA_PLATFORM=offscreen", command, "doctor",
                                            user=True, timeout=180, quiet=True))
        except RuntimeError as exc:
            # Why the service did not start, in the evidence.
            log = self.inside("sh", "-c", f"tail -n 30 {TEST_HOME}/.local/state/kira/service.log 2>&1 || true",
                              quiet=True)
            raise RuntimeError(f"{exc}\nservice.log:\n{log}") from exc
        assert doctor["service"]["app_version"] == VERSION, doctor["service"]
        self.rpc(command, "settings.update", {"openai_compatible_enabled": True})
        self.rpc(command, "backend.account", {"backend": "openai_compatible", "action": "configure",
                                              "url": f"http://127.0.0.1:{ENDPOINT_PORT}/v1", "api_key": ""})
        self.inside("install", "--directory", "--owner", TEST_USER, "--group", TEST_USER, f"{TEST_HOME}/progetto")
        project = self.rpc(command, "project.create", {"name": "Prova del pacchetto", "root": f"{TEST_HOME}/progetto",
                                                      "instructions": "", "permission": "trusted_host"})["project"]
        output = self.inside("env", "QT_QPA_PLATFORM=offscreen", command, "-p", "Ciao, sei installata?", "--json",
                             "--modello", ENDPOINT_MODEL, user=True, timeout=300, quiet=True,
                             workdir=f"{TEST_HOME}/progetto")
        result = json.loads(output)
        assert result["ok"] and result["state"] == "completed", result
        assert "Ho corretto il link" in result["reply"], result["reply"]
        assert result["provider"] == "Endpoint compatibile OpenAI", result
        sessions = self.rpc(command, "session.list", {"project_id": project["id"]})["sessions"]
        assert len(sessions) == 1, sessions
        ownership = self.ownership(self.root if command == "/usr/bin/kira" or self.package == "kira-desktop"
                                   else root_of("kira-desktop"))
        chat = {"project_id": project["id"], "session_id": sessions[0]["id"], "title": sessions[0].get("title")}
        self.record(f"real_turn_with_scripted_provider_{label}", doctor_service=doctor["service"],
                    providers_reported=sorted(key for key in doctor if key not in {"service", "resources"}),
                    reply=result["reply"][:80], **chat, **ownership)
        return chat

    def find_chat(self, command: str, chat: dict[str, Any]) -> dict[str, Any]:
        sessions = self.rpc(command, "session.list", {"project_id": chat["project_id"]})["sessions"]
        assert [session["id"] for session in sessions] == [chat["session_id"]], sessions
        hello = self.rpc(command, "hello", {})
        return {"session_id": chat["session_id"], "service_version": hello.get("app_version")}

    def synthetic_profile(self) -> dict[str, Any]:
        """Without the service: profile files as Kira writes them, for the package operations only."""
        code = """
import sqlite3
from pathlib import Path
home=Path.home()
data=home/'.local/share/kira'; data.mkdir(parents=True, exist_ok=True, mode=0o700)
with sqlite3.connect(data/'kira.sqlite3') as database:
    database.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, title TEXT)')
    database.execute("INSERT OR REPLACE INTO sessions VALUES ('chat-1', 'Prova del pacchetto')")
config=home/'.config/kira'; config.mkdir(parents=True, exist_ok=True, mode=0o700)
(config/'ui.json').write_text('{"anonymous_telemetry": false}')
project=home/'progetto'; project.mkdir(exist_ok=True)
(project/'appunti.txt').write_text('Il pacchetto non deve toccare questo file.')
"""
        self.inside("python3", "-c", code, user=True, quiet=True)
        self.record("synthetic_profile_without_service")
        return {"session_id": "chat-1"}

    # ---------------------------------------------------------------- bytecode

    def foreign_bytecode(self, root: str, package: str) -> list[str]:
        """The .pyc files under ``root`` that ``package`` did not install."""
        code = ("import json, pathlib, subprocess, sys\n"
                "owned = set(subprocess.run(['dpkg-query', '--listfiles', sys.argv[2]], capture_output=True,\n"
                "                           text=True).stdout.splitlines())\n"
                "found = {str(p) for p in pathlib.Path(sys.argv[1]).rglob('*.pyc')} if pathlib.Path(sys.argv[1]).exists() else set()\n"
                "print(json.dumps(sorted(found - owned)))\n")
        return list(json.loads(self.inside("python3", "-c", code, root, package, quiet=True)))

    def write_bytecode_as_root(self, root: str) -> int:
        """What Kira 0.46 and earlier did when run as root (no -B): bytecode with the sources' times.
        Imports Kira from the package's lib/ directly, also with -O; returns how many files it wrote."""
        self.inside("sh", "-c", f"find {root}/lib/kira -depth -type d -name __pycache__ -exec rm -rf {{}} +")
        self.inside("touch", "/tmp/bytecode-mark")
        for options in ([], ["-O"]):
            self.inside("python3", "-I", *options, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                        "import kira.cli; print(kira.__version__)", f"{root}/lib", quiet=True)
        return int(self.inside("sh", "-c", f"find {root} -name '*.pyc' -newer /tmp/bytecode-mark | wc -l",
                               quiet=True).strip())

    def verify_bytecode(self, deb: str) -> None:
        """Kira run as root, then a version identical but for its number, with modules of the same size
        and time: the person sees the new version, and removal leaves no folder in /opt."""
        root, package = self.root, self.package
        command = "/usr/bin/kira-desktop" if package == "kira-desktop" else "/usr/bin/kira"
        # 1. The package's commands, run as root, write nothing in /opt (-B).
        self.inside("touch", "/tmp/bytecode-mark")
        self.inside(command, "--version", quiet=True)
        self.inside("/usr/bin/kira", "--version", quiet=True)
        written = self.inside("sh", "-c", f"find {root} -newer /tmp/bytecode-mark | head", quiet=True).split()
        assert not written, f"Running as root wrote in {root}: {written}"
        assert not self.foreign_bytecode(root, package), "The package does not own all its bytecode"
        # 2. An earlier Kira run as root leaves bytecode by time and size.
        stale = self.write_bytecode_as_root(root)
        assert stale > 0, "The stale bytecode of the test was not written"
        # 3. The same package with another version number of the same length, same file times.
        new_version = VERSION[:-1] + ("8" if VERSION.endswith("9") else "9")
        module = f"{root}/lib/kira/__init__.py"
        script = (f"set -e; rm -rf /tmp/bytecode-variant; dpkg-deb --raw-extract {deb} /tmp/bytecode-variant; "
                  f"m=/tmp/bytecode-variant{module}; cp -p \"$m\" /tmp/bytecode-time; "
                  f"sed -i 's/^__version__ = \"{VERSION}\"$/__version__ = \"{new_version}\"/' \"$m\"; "
                  f"grep -qx '__version__ = \"{new_version}\"' \"$m\"; touch -r /tmp/bytecode-time \"$m\"; "
                  f"[ $(stat -c %s \"$m\") = $(stat -c %s /tmp/bytecode-time) ]; "
                  f"sed -i 's/^Version: .*/Version: {new_version}/' /tmp/bytecode-variant/DEBIAN/control; "
                  "dpkg-deb --root-owner-group -Zgzip -z1 --build /tmp/bytecode-variant /tmp/bytecode-variant.deb "
                  ">/dev/null; rm -rf /tmp/bytecode-variant")
        self.inside("sh", "-c", script, timeout=600)
        self.inside("env", "DEBIAN_FRONTEND=noninteractive", "dpkg", "-i", "/tmp/bytecode-variant.deb", timeout=600)
        seen = self.inside(command, "--version", user=True, quiet=True).strip()
        product = "Kira Desktop" if package == "kira-desktop" else "Kira Terminal"
        assert seen == f"{product} {new_version}", f"After the upgrade the person runs {seen!r}, not {new_version}"
        assert not self.foreign_bytecode(root, package), "Bytecode written as root outlived the upgrade"
        # 4. Bytecode written as root again, then removal: nothing of the folder is left.
        self.write_bytecode_as_root(root)
        self.apt("remove", "-y", package, timeout=300)
        self.require_files([], [root])
        self.record("bytecode_written_as_root_never_outlives_an_upgrade", stale_files=stale,
                    new_version=new_version, seen=seen, removed_folder=root)

    # ---------------------------------------------------------------- from a published release

    def verify_upgrade(self) -> None:
        """A published package (kira-desktop, or kira-terminal from 0.47) with a profile, run once as root
        as people do on servers, then this package over it."""
        assert self.upgrade_from is not None
        self.start_container("upgrade")
        self.copy_in(self.upgrade_from, "/tmp/kira-published.deb")
        self.copy_in(self.artifact, "/tmp/kira-new.deb")
        published = self.inside("dpkg-deb", "--field", "/tmp/kira-published.deb", "Package", quiet=True).strip()
        assert published in PACKAGES.values(), published
        self.apt_install("/tmp/kira-published.deb", recommends=False)
        old_version = self.installed_packages()[published]
        command = "/usr/bin/kira-desktop" if published == "kira-desktop" else "/usr/bin/kira"
        # Kira 0.46 and earlier write bytecode in /opt when run as root.
        self.inside("touch", "/tmp/bytecode-mark")
        self.inside(command, "--version", quiet=True)
        stale = int(self.inside("sh", "-c", f"find {root_of(published)} -name '*.pyc' -newer /tmp/bytecode-mark | wc -l",
                                quiet=True).strip())
        self.inside("install", "--directory", "--owner", TEST_USER, "--group", TEST_USER, f"{TEST_HOME}/progetto")
        # A new profile starts with every provider off; the chat's provider is turned on, never used.
        self.rpc(command, "settings.update", {"codex_enabled": True})
        project = self.rpc(command, "project.create", {"name": "Prova del pacchetto", "root": f"{TEST_HOME}/progetto",
                                                      "instructions": "", "permission": "read_only"})["project"]
        session = self.rpc(command, "session.create", {"project_id": project["id"], "backend": "codex",
                                                       "model": "package-fixture-no-inference",
                                                       "title": "Chat della versione pubblicata"})["session"]
        self.stop_service(command)
        profile = self.profile()
        upgrade = self.apt_install("/tmp/kira-new.deb", removes=published if published != self.package else None)
        installed = self.check_edition_installed(self.package)
        assert self.profile() == profile, "The upgrade changed the profile"
        # Nothing of the published package's bytecode is left: its folder is gone, or holds only
        # the new package's files.
        if published != self.package:
            self.require_files([], [root_of(published)])
        assert not self.foreign_bytecode(self.root, self.package), "Bytecode of the published version is left"
        new_command = "/usr/bin/kira" if self.package == "kira-terminal" else "/usr/bin/kira-desktop"
        seen = self.inside(new_command, "--version", user=True, quiet=True).strip()
        assert seen.endswith(f" {VERSION}"), seen
        found = None
        if self.service:
            found = self.find_chat(new_command, {"project_id": project["id"], "session_id": session["id"]})
            self.ownership(self.root)
            self.stop_service(new_command)
        self.record(f"upgrade_from_published_{published.replace('-', '_')}_{old_version}", from_package=published,
                    from_version=old_version, to_package=self.package, removed=upgrade["removed"],
                    installed=installed, chat=found, profile_files=len(profile), stale_bytecode_as_root=stale,
                    version_seen=seen)

    def finish(self) -> None:
        # The container names are unique to this run, so removing them is safe even
        # when `docker run` timed out after a container was created.
        removed = True
        for container in self.containers:
            if self.keep:
                removed = False
                continue
            try:
                self.command(["docker", "rm", "--force", container], quiet=True)
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                removed = False
                self.report["cleanup_error"] = str(exc)
        self.report["container_removed"] = removed
        self.report["finished_at"] = datetime.now(UTC).isoformat()
        self.save()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deb", nargs="?", type=Path)
    parser.add_argument("--target", choices=("noble", "resolute"), default="noble")
    parser.add_argument("--edition", choices=tuple(PACKAGES), default="desktop")
    parser.add_argument("--desktop-deb", type=Path,
                        help="With --edition terminal: the Desktop package of the same build, for the switches")
    parser.add_argument("--upgrade-from", type=Path,
                        help="A published package (kira-desktop or kira-terminal) to install first, with a profile")
    parser.add_argument("--only-upgrade", action="store_true",
                        help="With --upgrade-from: check only the upgrade from that package")
    parser.add_argument("--without-service", action="store_true",
                        help="Skip the steps that start Kira's service (doctor, the turn, the chat after a switch)")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--keep-container", action="store_true",
                        help="Keep only this driver's owned container for debugging")
    args = parser.parse_args()
    if shutil.which("docker") is None:
        parser.error("Docker is required; no host installation will be attempted")
    target_directory = ROOT / "dist/resolute" if args.target == "resolute" else ROOT / "dist"
    artifact = args.deb or target_directory / f"{PACKAGES[args.edition]}_{VERSION}_amd64.deb"
    desktop = args.desktop_deb or (target_directory / f"kira-desktop_{VERSION}_amd64.deb"
                                   if args.edition == "terminal" and not args.only_upgrade else None)
    evidence = args.evidence or ROOT / "build/releases" / VERSION / args.target / (
        "package" if args.edition == "desktop" else f"package-{args.edition}")
    check = PackageCheck(artifact, evidence, args.keep_container, args.target, args.edition,
                         desktop, args.upgrade_from, not args.without_service, args.only_upgrade)
    start = time.monotonic()
    try:
        check.verify()
        print(f"PASS: {check.report_path}", flush=True)
        return 0
    except Exception as exc:  # Any failure must still end in a FAIL report.
        check.report["status"] = "FAIL"
        check.report["error"] = str(exc)
        print(f"FAIL: {exc}\nEvidence: {check.report_path}", file=sys.stderr, flush=True)
        return 1
    finally:
        check.report["duration_seconds"] = round(time.monotonic() - start, 3)
        check.finish()


if __name__ == "__main__":
    raise SystemExit(main())
