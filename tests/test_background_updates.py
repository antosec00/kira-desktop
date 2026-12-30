"""Private release feeds, synthetic payloads and offline update state transitions."""

import pytest
from kira.ui import releases
from kira.ui.preferences import valid_preference
from test_updates import flow as flow, newer, release_server, signed, signer as signer


def test_download_is_opt_in_and_does_not_stop_or_back_up(flow):
    updates = flow["updates"]
    assert valid_preference("prefetch_updates", True)
    assert not valid_preference("prefetch_updates", "yes")
    assert not updates.prefetchEnabled
    updates._automatic_check()
    assert updates.available and not flow["edition"]
    updates.setPrefetchEnabled(True)
    assert updates.prefetchEnabled and updates.canInstall and flow["edition"] == ["desktop"]
    assert not flow["requests"] and not flow["exits"] and not flow["launched"]
    updates.setEnabled(False)
    assert not updates.prefetchEnabled
    updates._automatic_check()
    assert len(flow["edition"]) == 1


def test_deferred_release_is_refreshed_and_transient_errors_keep_it(flow, monkeypatch):
    updates = flow["updates"]
    updates.check()
    assert updates.latestVersion == newer()
    def offline(_):
        raise releases.UpdateError("offline")
    monkeypatch.setattr(releases, "latest_release", offline)
    updates._automatic_check()
    assert updates.available and updates.latestVersion == newer()
    monkeypatch.setattr(releases, "latest_release", lambda _: {"version": "8.3.2", "assets": {}})
    updates._automatic_check()
    assert updates.latestVersion == "8.3.2" and not flow["edition"]


def test_skipped_release_cannot_start_background_download(flow):
    updates = flow["updates"]
    updates.check()
    updates.skip()
    updates.setPrefetchEnabled(True)
    updates._automatic_check()
    assert not updates.available and not flow["edition"]


def test_damaged_cached_file_is_replaced_only_after_verification(signer, tmp_path):
    payload = b"synthetic release"
    sums, sig = signed(signer, payload)
    with release_server(payload, sums, sig) as client:
        release = releases.latest_release(client)
        target, _ = releases.prepare_package(client, release, "24.04", tmp_path)
    with release_server(b"invalid", sums, sig) as client:
        # Only the manifest and signature are needed now.
        assert releases.prepare_package(client, release, "24.04", tmp_path).path == target
        target.write_bytes(b"damaged")
        with pytest.raises(releases.UpdateError):
            releases.prepare_package(client, release, "24.04", tmp_path)
    with release_server(payload, sums, sig) as client:
        releases.prepare_package(client, release, "24.04", tmp_path)
        assert target.read_bytes() == payload
    with release_server(payload, sums, b"wrong signature") as client:
        with pytest.raises(releases.UpdateError):
            releases.prepare_package(client, release, "24.04", tmp_path)


def test_automatic_check_can_prepare_but_never_installs_without_user(flow):
    updates = flow["updates"]
    updates.setPrefetchEnabled(True)
    updates._automatic_check()
    assert updates.available and flow["edition"] == ["desktop"]
    assert not flow["held"] and not flow["requests"] and not flow["exits"]
    updates.install()
    assert [r[0] for r in flow["requests"]] == ["database.backup"]


def test_a_background_failure_never_shuts_down_the_service(flow, monkeypatch):
    def offline(*args, **kwargs):
        raise releases.UpdateError("offline")
    monkeypatch.setattr(releases, "prepare_package", offline)
    updates = flow["updates"]
    updates.setPrefetchEnabled(True)
    updates._automatic_check()
    assert updates.available and updates.canInstall and "non riuscito" in updates.message
    assert not flow["requests"] and not flow["held"] and not flow["exits"]


def test_skip_while_downloading_ignores_late_completion(flow, monkeypatch):
    controller = flow["updates"]
    controller.check()
    delayed = []
    monkeypatch.setattr(controller, "_run", lambda kind, work: delayed.append((kind, controller._generation)))
    controller.setPrefetchEnabled(True)
    assert not controller.canInstall
    controller.skip()
    assert controller.downloading
    controller.check()
    assert len(delayed) == 1
    controller._deliver((*delayed[0], (True, None)))
    assert not controller.available and not controller.message
    assert not flow["requests"]


def test_enabling_prefetch_after_manual_check_does_not_download_skipped_release(flow):
    updates = flow["updates"]
    updates.check()
    updates.skip()
    updates.check()
    assert updates.available
    updates.setPrefetchEnabled(True)
    assert not flow["edition"] and not updates.downloading


def test_staged_download_is_promoted_after_rechecking_signed_metadata(signer, tmp_path):
    payload = b"synthetic release"
    sums, sig = signed(signer, payload)
    with release_server(payload, sums, sig) as client:
        release = releases.latest_release(client)
        staged = releases.prepare_package(client, release, "24.04", tmp_path, background=True)
    assert staged.path.parent == tmp_path / "automatic"
    with release_server(b"invalid", sums, b"wrong signature") as client:
        with pytest.raises(releases.UpdateError):
            releases.prepare_package(client, release, "24.04", tmp_path)
    assert staged.path.exists()
    with release_server(b"invalid", sums, sig) as client:
        final = releases.prepare_package(client, release, "24.04", tmp_path)
    assert not staged.path.exists()
    assert final.path.parent == tmp_path and final.path.read_bytes() == payload


def test_automatic_cache_keeps_only_newest_per_platform_and_edition(flow):
    from kira.domain import updating
    paths = flow["workspace"].paths
    folder = paths.data / "updates"
    automatic = folder / "automatic"
    automatic.mkdir(parents=True, exist_ok=True)
    current = automatic / "kira-desktop_2.1.0_windows_amd64_setup.exe"
    older = automatic / "kira-desktop_2.0.0_windows_amd64_setup.exe"
    untouched = [current, folder / older.name, automatic / "notes.txt",
                 automatic / "kira-terminal_2.0.0_windows_amd64_setup.exe",
                 automatic / "kira-desktop_2.0.0_ubuntu24.04_amd64.deb",
                 automatic / "kira-desktop_3.0.0_windows_amd64_setup.exe"]
    for path in [*untouched, older]:
        path.write_bytes(b"fixture")
    assert updating.prune_prefetch(paths, current) == [older.name]
    assert all(path.exists() for path in untouched)
    updating.prune_packages(paths, "2.1.0")
    assert not current.exists() and untouched[-1].exists()
