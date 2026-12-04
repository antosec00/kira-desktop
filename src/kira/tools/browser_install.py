"""Explicit, profile-local Chromium setup; never installs into a personal browser."""

import fcntl
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths

# On Windows Kira downloads the Chrome for Testing build that the locked Playwright
# drives and accepts it only with this SHA-256 (Playwright itself checks no digest).
# The archive is the one Google publishes; Playwright's CDN serves the same bytes.
# The previous entry stays for installations whose Playwright is still the older one.
WINDOWS_CHROMIUM_SHA256 = {
    "156.0.8078.4": "220021ecfdad08c116fc71a153e65e3861ba841c531afc4f7acc7bd5d44b41db",  # Playwright 1.64.0
    "159.0.8154.6": "3e2514fddb71f6727e2079369e03a6a4e105adcb28f05a6bfd875b782bddc431",  # Playwright 1.65.3
}
WINDOWS_CHROMIUM_URLS = (
    "https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip",
    "https://cdn.playwright.dev/builds/cft/{version}/win64/chrome-win64.zip",
)
MAX_CHROMIUM_ARCHIVE_BYTES = 400 * 1024 * 1024


def install_browser(paths: Paths | None = None) -> int:
    paths = paths or Paths.from_env()
    paths.ensure()
    destination = paths.data / "browser-engine"
    if destination.is_symlink():
        raise ValueError("Browser engine storage must not be a symlink")
    destination.mkdir(mode=0o700, exist_ok=True)
    destination.chmod(0o700)
    spec = importlib.util.find_spec("playwright")
    if spec is None or spec.origin is None:
        raise RuntimeError("This Kira installation is missing its Playwright dependency")
    package_root = str(Path(spec.origin).parent.parent)
    fd = os.open(destination / ".install.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise KiraError("BUSY", "Another browser engine installation is running for this "
                            "profile; wait for it to finish") from None
        if sys.platform == "win32":
            return install_windows_chromium(destination, Path(spec.origin).parent)
        # Keep previously installed revisions for running browsers and rollback.
        # The child gets no provider credentials or inherited HTTP proxy settings.
        allowed = {"HOME", "PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR"}
        environment = {key: value for key, value in os.environ.items() if key in allowed}
        environment.update({"PLAYWRIGHT_BROWSERS_PATH": str(destination), "PLAYWRIGHT_SKIP_BROWSER_GC": "1"})
        bootstrap = "import sys;sys.path.insert(0,sys.argv.pop(1));from playwright.__main__ import main;main()"
        return subprocess.run([sys.executable, "-I", "-c", bootstrap, package_root,
                               "install", "chromium", "--no-shell"], env=environment, check=False).returncode
    finally:
        os.close(fd)


def pinned_chromium(playwright_dir: Path) -> tuple[str, str, str]:
    """(revision, browser version, SHA-256) of the Chromium this Playwright drives on Windows."""
    manifest = json.loads((playwright_dir / "driver" / "package" / "browsers.json").read_text(encoding="utf-8"))
    entry = next(item for item in manifest["browsers"] if item["name"] == "chromium")
    revision, version = str(entry["revision"]), str(entry["browserVersion"])
    digest = WINDOWS_CHROMIUM_SHA256.get(version)
    if digest is None:
        raise KiraError("BROWSER_ENGINE_UNVERIFIED", f"No verified digest for Chromium {version}: "
                        "this Kira build cannot download its browser engine")
    return revision, version, digest


def install_windows_chromium(destination: Path, playwright_dir: Path, *,
                             urls: tuple[str, ...] = WINDOWS_CHROMIUM_URLS) -> int:
    """Download, verify and unpack Chromium next to earlier revisions; 0 when it is ready."""
    revision, version, digest = pinned_chromium(playwright_dir)
    target = destination / f"chromium-{revision}"
    if (target / "INSTALLATION_COMPLETE").is_file() and (target / "chrome-win64" / "chrome.exe").is_file():
        return 0
    archive = destination / f".chromium-{revision}.zip.part"
    unpacked = destination / f".chromium-{revision}.partial"
    failures: list[str] = []
    try:
        for template in urls:
            url = template.format(version=version)
            try:
                _download_verified(url, archive, digest)
                break
            except (OSError, ValueError, httpx.HTTPError) as error:
                failures.append(f"{url.split('/')[2]}: {error}")
                archive.unlink(missing_ok=True)
        else:
            raise KiraError("BROWSER_DOWNLOAD", "Chromium was not downloaded: " + "; ".join(failures))
        shutil.rmtree(unpacked, ignore_errors=True)
        unpacked.mkdir(mode=0o700)
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                name = Path(member.filename)
                if name.is_absolute() or ".." in name.parts or name.parts[:1] != ("chrome-win64",):
                    raise KiraError("BROWSER_DOWNLOAD", f"Unexpected file in the Chromium archive: {member.filename}")
            bundle.extractall(unpacked)
        if not (unpacked / "chrome-win64" / "chrome.exe").is_file():
            raise KiraError("BROWSER_DOWNLOAD", "The Chromium archive has no chrome.exe")
        # Playwright's own markers: installed, and its dependency check already satisfied.
        (unpacked / "DEPENDENCIES_VALIDATED").touch()
        (unpacked / "INSTALLATION_COMPLETE").touch()
        shutil.rmtree(target, ignore_errors=True)
        os.replace(unpacked, target)
        return 0
    finally:
        archive.unlink(missing_ok=True)
        shutil.rmtree(unpacked, ignore_errors=True)


def _download_verified(url: str, archive: Path, digest: str) -> None:
    hasher = hashlib.sha256()
    received = 0
    # No credentials, cookies or proxy settings from the environment are used.
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0), follow_redirects=True,
                             trust_env=False) as client, client.stream("GET", url) as response:
        response.raise_for_status()
        with archive.open("wb") as stream:
            for chunk in response.iter_bytes(1 << 20):
                received += len(chunk)
                if received > MAX_CHROMIUM_ARCHIVE_BYTES:
                    raise ValueError("archive larger than expected")
                hasher.update(chunk)
                stream.write(chunk)
    if hasher.hexdigest() != digest:
        raise ValueError(f"SHA-256 {hasher.hexdigest()} does not match the pinned {digest}")
