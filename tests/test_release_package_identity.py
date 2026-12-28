"""Verify that the authenticated package itself carries the requested release identity."""

import hashlib
from pathlib import Path
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import httpx
import pytest

from kira.domain.package_identity import package_identity
from kira.ui import releases


@pytest.mark.skipif(not Path("/usr/bin/dpkg-deb").is_file(), reason="requires Debian package tools")
@pytest.mark.parametrize(("package", "version", "matches"), [
    ("kira-desktop", "1.2.3", True),
    ("kira-desktop", "1.2.2", False),
    ("kira-terminal", "1.2.3", False),
])
def test_release_compares_the_authenticated_debian_control_fields(tmp_path, monkeypatch, package, version, matches):
    root = tmp_path / "source"
    control = root / "DEBIAN"
    control.mkdir(parents=True)
    (control / "control").write_text(
        f"Package: {package}\nVersion: {version}\nArchitecture: amd64\n"
        "Maintainer: Test <maintainer@example.invalid>\nDescription: Synthetic package\n", encoding="utf-8"
    )
    archive = tmp_path / "fixture.deb"
    subprocess.run(["/usr/bin/dpkg-deb", "--build", str(root), str(archive)], check=True, stdout=subprocess.DEVNULL)
    assert package_identity(archive, windows=False) == (package, version)

    name = "kira-desktop_ubuntu24.04_amd64.deb"
    contents = archive.read_bytes()
    sums = f"{hashlib.sha256(contents).hexdigest()}  {name}\n".encode()
    signer = Ed25519PrivateKey.generate()
    monkeypatch.setattr(releases, "RELEASE_PUBLIC_KEY",
                        signer.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode())
    files = {name: contents, "SHA256SUMS": sums, "SHA256SUMS.sig": signer.sign(sums)}
    release = {"version": "1.2.3", "assets": {file: {"url": f"https://releases.example/{file}"} for file in files}}
    cache = tmp_path / "updates"
    cache.mkdir()
    cached = cache / "kira-desktop_1.2.3_ubuntu24.04_amd64.deb"
    cached.write_bytes(b"previous")
    with httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=files[request.url.path[1:]]))) as client:
        if matches:
            result = releases.prepare_package(client, release, "24.04", cache)
            assert result.path == cached and cached.read_bytes() == contents
        else:
            with pytest.raises(releases.UpdateError, match="edizione"):
                releases.prepare_package(client, release, "24.04", cache)
            assert cached.read_bytes() == b"previous"
    assert list(cache.iterdir()) == [cached]


@pytest.mark.skipif(sys.platform != "win32", reason="requires the Windows version-resource API")
def test_windows_identity_reads_the_native_interpreters_embedded_resource():
    path = Path(sys.base_prefix) / "python.exe"
    product, version = package_identity(path, windows=True)
    assert product == "Python"
    assert version.startswith(f"{sys.version_info.major}.{sys.version_info.minor}.")
