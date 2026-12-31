"""Small synthetic signed releases, without running a native installer."""
import hashlib
import lzma
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from kira.domain import windows_delta as delta
from kira.domain.paths import Paths
from kira.terminal import update
from kira.ui import releases
from kira.ui.preferences import read_preferences, valid_preference
from test_updates import signer as signer


def sha(data):
    return hashlib.sha256(data).hexdigest()


def recipe(file, payload, tail=b"new contents"):
    ref = file.encode()
    return lzma.compress(delta.MAGIC + delta.RECORD.pack(len(payload), len(ref)) + ref
                         + delta.RECORD.pack(len(tail), 0) + tail + delta.RECORD.pack(0, 0), preset=0)


@pytest.fixture
def feed(tmp_path, signer, monkeypatch):
    root = tmp_path / "Kira"
    (root / "runtime").mkdir(parents=True)
    (root / "requirements.lock.txt").write_bytes(b"same")
    local = b"existing bytes"
    (root / "runtime/python.dll").write_bytes(local)
    image = local + b"new contents"
    patch = recipe("runtime/python.dll", local)
    name = delta.prefix("desktop", "1.2.3", root) + sha(image) + ".kdelta"
    full = "kira-desktop_windows_amd64_setup.exe"
    files = {full: b"full" * 256, name: patch}
    sums = "".join(f"{sha(data)}  {key}\n" for key, data in files.items()).encode()
    files.update({"SHA256SUMS": sums, "SHA256SUMS.sig": signer.sign(sums)})
    assets = {k: {"size": len(v), "url": "https://example.invalid/" + k} for k, v in files.items()}
    release = {"assets": assets, "version": "1.2.3"}
    calls = []

    def respond(request):
        key = request.url.path[1:]
        calls.append(key)
        return httpx.Response(200, content=files[key]) if key in files else httpx.Response(404)

    monkeypatch.setattr(releases, "package_identity", lambda *a, **k: ("Kira Desktop", "1.2.3"))
    monkeypatch.setattr(releases.shutil, "disk_usage", lambda _: SimpleNamespace(free=4 * delta.MAX_IMAGE))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        def prepare(enabled=True, **kwargs):
            return releases.prepare_package(client, release, "windows", tmp_path / "cache",
                                            delta_root=root if enabled else None, **kwargs)
        yield SimpleNamespace(**locals())


def test_rebuild_once_then_reauthenticate_without_redownloading(feed):
    first = feed.prepare(background=True)
    assert first.path.read_bytes() == feed.image
    assert feed.prepare(background=True, cached_only=True) == first
    manual = feed.prepare()
    assert manual.digest == sha(feed.image) and manual.path.read_bytes() == feed.image
    assert not first.path.exists()
    assert feed.calls.count(feed.name) == 1 and feed.full not in feed.calls
    assert feed.calls.count("SHA256SUMS.sig") == 3
    assert not list(feed.tmp_path.rglob("*.part"))


@pytest.mark.parametrize("reason", ["disabled", "lock", "missing", "corrupt", "wrong_hash", "offline",
                                    "space", "larger", "wrong_identity", "unsigned", "changed"])
def test_fallback_is_the_independently_verified_full_installer(feed, reason, monkeypatch):
    if reason == "lock":
        (feed.root / "requirements.lock.txt").write_bytes(b"other")
    elif reason == "missing":
        (feed.root / "runtime/python.dll").unlink()
    elif reason == "corrupt":
        feed.files[feed.name] = b"broken"
    elif reason == "wrong_hash":
        (feed.root / "runtime/python.dll").write_bytes(b"x" * len(feed.local))
    elif reason == "changed":
        (feed.root / "runtime/python.dll").write_bytes(b"more")
    elif reason == "offline":
        del feed.files[feed.name]
    elif reason == "space":
        monkeypatch.setattr(releases.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    elif reason == "larger":
        feed.assets[feed.name]["size"] = len(feed.files[feed.full])
    elif reason == "wrong_identity":
        monkeypatch.setattr(releases, "package_identity", lambda p, **kw: (
            "Kira Terminal" if p.read_bytes() == feed.image else "Kira Desktop", "1.2.3"))
    elif reason == "unsigned":
        sums = feed.sums.splitlines(keepends=True)[0]
        feed.files.update({"SHA256SUMS": sums, "SHA256SUMS.sig": feed.signer.sign(sums)})
    result = feed.prepare(enabled=reason != "disabled")
    assert result.path.read_bytes() == feed.files[feed.full]
    assert result.digest == sha(feed.files[feed.full])
    assert feed.calls.count(feed.full) == 1
    assert (feed.name in feed.calls) == (reason in {"missing", "corrupt", "wrong_hash", "offline",
                                                   "wrong_identity", "changed"})
    assert not list(feed.tmp_path.rglob("*.part"))


def test_bad_signature_or_damaged_fallback_does_not_replace_cache(feed):
    result = feed.prepare()
    feed.files["SHA256SUMS.sig"] = b"bad"
    with pytest.raises(releases.UpdateError):
        feed.prepare()
    feed.files["SHA256SUMS.sig"] = feed.signer.sign(feed.sums)
    result.path.write_bytes(b"damaged")
    feed.files[feed.name] = b"changed"
    feed.files[feed.full] = b"not authenticated"
    with pytest.raises(releases.UpdateError):
        feed.prepare()
    assert result.path.read_bytes() == b"damaged"


def test_exit_never_fetches_patch_or_fallback(feed):
    with pytest.raises(releases.UpdateError):
        feed.prepare(cached_only=True, background=True)
    assert feed.calls == ["SHA256SUMS", "SHA256SUMS.sig"]


@pytest.mark.parametrize("path", ["../a", "runtime/../../file", "tools/C:bad", "runtime/CON",
                                  "runtime/a\\b", "app/src", "runtime/.", "/runtime/a"])
def test_invalid_sources_do_not_escape_or_leave_partial_files(feed, path):
    raw = recipe(path, feed.local)
    patch = feed.tmp_path / "delta"
    patch.write_bytes(raw)
    target = feed.tmp_path / "out"
    with pytest.raises((ValueError, OSError)):
        delta.rebuild(patch, feed.root, target, sha(raw), sha(feed.image))
    assert not target.exists()


def test_terminal_opt_in_is_shared_but_does_not_enable_automatic_installation(tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "run")))
    monkeypatch.setattr(update, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    assert not read_preferences(paths.config)["delta_updates"]
    assert not valid_preference("delta_updates", 1)
    for word, value in (("on", True), ("off", False)):
        assert update.command_text(paths, "delta " + word)[1] == "info"
        prefs = read_preferences(paths.config)
        assert prefs["delta_updates"] is value and not prefs["install_on_exit"]


def test_workflow_signs_deltas_only_after_verifying_both_images():
    text = (Path(__file__).resolve().parents[1] / ".github/workflows/release.yml").read_text()
    assert text.index("scripts.build_windows_delta") < text.index('sha256sum -- "$patch" >> SHA256SUMS') < text.index("name: Sign the checksums")
    assert "if: env.SIGN_WINDOWS != 'true'" in text


def test_builder_round_trip_and_corrupt_local_source(tmp_path):
    import struct

    from scripts import build_windows_delta as builder

    root = tmp_path / "stage"
    (root / "runtime").mkdir(parents=True)
    lib = root / "runtime/runtime.dll"
    lib.write_bytes(b"synthetic-library" * 2048)
    block = struct.pack("<I", lib.stat().st_size) + lib.read_bytes()
    literal = struct.pack("<I", 3) + b"new"
    payload = block + literal + b"crc!"
    image = tmp_path / "setup.exe"
    image.write_bytes(b"MZ" + struct.pack("<II", 8, 0xDEADBEEF) + b"NullsoftInst"
                      + struct.pack("<II", 0, len(payload) + 28) + payload)
    patch = tmp_path / "release.kdelta"
    builder.pack(image, root, patch)
    target = tmp_path / "candidate.exe"
    delta.rebuild(patch, root, target, builder.digest(patch), builder.digest(image))
    assert target.read_bytes() == image.read_bytes()
    target.unlink()
    lib.write_bytes(b"x" * lib.stat().st_size)
    with pytest.raises(ValueError):
        delta.rebuild(patch, root, target, builder.digest(patch), builder.digest(image))
    assert not target.exists()


def test_only_authenticated_recipes_can_be_parsed(feed, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No parsing before authentication")
    monkeypatch.setattr(delta.lzma, "LZMADecompressor", forbidden)
    feed.files[feed.name] = b"corrupt"
    assert feed.prepare().digest == sha(feed.files[feed.full])


def test_truncated_or_oversized_recipe_keeps_output_absent(feed, monkeypatch):
    patch = feed.tmp_path / "delta"
    target = feed.tmp_path / "out"
    monkeypatch.setattr(delta, "MAX_IMAGE", 64)
    for recipe_data in (feed.patch[:-15], lzma.compress(delta.MAGIC + delta.RECORD.pack(100, 0))):
        patch.write_bytes(recipe_data)
        with pytest.raises((EOFError, ValueError, lzma.LZMAError)):
            delta.rebuild(patch, feed.root, target, sha(recipe_data), sha(feed.image))
        assert not target.exists()


def test_terminal_downloads_only_the_delta_and_still_requires_confirmation(tmp_path, monkeypatch, signer):
    from test_terminal_update import ReleaseServer, signed_files
    monkeypatch.setattr(update, "_say", lambda *args, **kwargs: None)
    root = tmp_path / "Kira"
    (root / "tools").mkdir(parents=True)
    (root / "requirements.lock.txt").write_text("installed")
    content = b"existing tool"
    (root / "tools/uv.exe").write_bytes(content)
    version = "9.1.0"
    image = content + b"new contents"
    patch = delta.prefix("terminal", version, root) + sha(image) + ".kdelta"
    full = "kira-terminal_windows_amd64_setup.exe"
    files = signed_files(signer, {patch: recipe("tools/uv.exe", content), full: b"large" * 1000})
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "run")))
    paths.ensure()
    monkeypatch.setattr(update, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(update, "edition", lambda: "terminal")
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", root))
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(releases, "package_identity", lambda *a, **k: ("Kira Terminal", version))
    monkeypatch.setattr(releases.shutil, "disk_usage", lambda _: SimpleNamespace(free=4 * delta.MAX_IMAGE))
    assert update.command_text(paths, "delta on")[1] == "info"
    started = []
    with ReleaseServer(files, version=version) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(paths=paths, ask=lambda _: "n", start_installer=started.append, stop=lambda _: "") == 0
        assert not started
        assert update.main(paths=paths, ask=lambda _: "y", start_installer=started.append, stop=lambda _: "") == 0
        assert len(started) == 1 and started[0].read_bytes() == image
        assert sum(url.endswith(patch) for url in server.requests) == 1
        assert not any(url.endswith(full) for url in server.requests)


def test_reconstruction_reuses_the_clients_whole_file_verifier(feed, monkeypatch):
    # The verified executable is read once before promotion. It is still
    # rechecked with the same digest on every reuse and before installation.
    checks = []
    original = releases.file_sha256
    def verify(path):
        checks.append(path)
        return original(path)
    monkeypatch.setattr(releases, "file_sha256", verify)
    result = feed.prepare()
    assert result.digest == sha(feed.image) and len(checks) == 1
    assert feed.prepare() == result and len(checks) == 2
    releases.still_verified(*result)
    assert len(checks) == 3


def test_reconstruction_requires_the_exact_digest_returned_by_the_verifier(feed):
    patch, target = feed.tmp_path / "patch", feed.tmp_path / "out"
    patch.write_bytes(feed.patch)
    verified = []

    def mismatch(path):
        verified.append(path.read_bytes())
        return sha(b"wrong")

    with pytest.raises(ValueError, match="does not match"):
        delta.rebuild(patch, feed.root, target, sha(feed.patch), sha(feed.image), verify_image=mismatch)
    assert verified == [feed.image] and not target.exists()


def test_reconstruction_never_cleans_an_unowned_output(feed):
    patch, target = feed.tmp_path / "patch", feed.tmp_path / "out"
    patch.write_bytes(feed.patch)
    target.write_bytes(b"busy")
    with pytest.raises(FileExistsError):
        delta.rebuild(patch, feed.root, target, sha(feed.patch), sha(feed.image))
    assert target.read_bytes() == b"busy"


def test_reconstruction_refuses_trailing_bytes_and_large_dictionaries(feed, monkeypatch):
    patch, target = feed.tmp_path / "patch", feed.tmp_path / "out"
    for extra in (b"garbage", lzma.compress(b"another stream", preset=0)):
        patch.write_bytes(feed.patch + extra)
        with pytest.raises(ValueError, match="Trailing"):
            delta.rebuild(patch, feed.root, target, sha(feed.patch + extra), sha(feed.image))
        assert not target.exists()
    # Test the decoder limit without allocating a large dictionary.
    patch.write_bytes(feed.patch)
    monkeypatch.setattr(delta, "MAX_DECODER_MEMORY", 1024)
    with pytest.raises(lzma.LZMAError):
        delta.rebuild(patch, feed.root, target, sha(feed.patch), sha(feed.image))
    assert not target.exists()


def test_truncated_reference_cannot_resolve_a_shorter_path(feed, monkeypatch):
    relative = b"runtime/python.dll"
    raw = lzma.compress(delta.MAGIC + delta.RECORD.pack(len(feed.local), len(relative) + 1) + relative)
    patch, target = feed.tmp_path / "patch", feed.tmp_path / "out"
    patch.write_bytes(raw)
    monkeypatch.setattr(delta, "source", lambda *_: pytest.fail("truncated path passed to filesystem"))
    with pytest.raises(ValueError, match="Truncated reference"):
        delta.rebuild(patch, feed.root, target, sha(raw), sha(feed.image))
    assert not target.exists()


def test_publisher_does_not_make_an_unusable_oversize_recipe(feed, monkeypatch, capsys):
    from scripts import build_windows_delta as builder

    image = feed.tmp_path / "image.exe"
    image.write_bytes(feed.image)
    monkeypatch.setattr(delta, "MAX_IMAGE", len(feed.image) - 1)
    builder.publishable(image, feed.root, "desktop", "1.2.3", feed.tmp_path)
    assert "full package only" in capsys.readouterr().out
    assert not list(feed.tmp_path.glob("*.kdelta"))
