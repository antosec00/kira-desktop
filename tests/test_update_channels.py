"""Public prerelease metadata and signed synthetic packages, with isolated profiles."""
from types import SimpleNamespace

import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.terminal import update
from kira.ui import releases, updates as module
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.preferences import read_preferences, valid_preference, write_preferences
from test_ui_workbench import evaluate
from test_updates import DEB, flow as flow, signed, signer as signer


def row(version, *, beta=True, draft=False, name=DEB):
    return {"tag_name": "v" + version, "prerelease": beta, "draft": draft,
            "assets": [{"name": asset, "size": 20,
                        "browser_download_url": f"https://example.invalid/{version}/{asset}"}
                       for asset in (name, "SHA256SUMS", "SHA256SUMS.sig")]}


@pytest.fixture
def feed(monkeypatch, signer):
    monkeypatch.delenv("KIRA_UPDATE_RELEASE_URL", raising=False)
    monkeypatch.setattr(releases, "__version__", "1.0.0")
    manifest, signature = signed(signer, b"synthetic")
    stable = row("2.0.0", beta=False)
    rows = [stable, row("2.1.0"), row("2.10.0")]
    requests = []
    bad = set()

    def respond(request):
        path = request.url.path
        requests.append(path)
        if path.endswith("/latest"):
            return httpx.Response(200, json=stable)
        if path.endswith("/releases"):
            assert request.url.params["per_page"] == "100"
            return httpx.Response(200, json=rows)
        assert request.url.host == "example.invalid"
        if path.endswith("/SHA256SUMS"):
            return httpx.Response(200, content=manifest)
        if path.endswith("/SHA256SUMS.sig"):
            return httpx.Response(200, content=b"bad" if path.split("/")[1] in bad else signature)
        if path.endswith(DEB):
            return httpx.Response(200, content=b"synthetic")
        pytest.fail(f"unexpected request {path}")

    def client(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(releases, "http_client", client)
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "24.04")
    return SimpleNamespace(rows=rows, requests=requests, bad=bad, client=client, stable=stable)


def test_stable_is_the_only_default_and_never_uses_the_preview_feed(feed):
    assert not valid_preference("update_channel", True)
    assert not valid_preference("update_channel", "preview")
    with feed.client() as client:
        for channel in ("stable", "unknown"):
            assert releases.channel_release(client, channel, "desktop", "24.04")["version"] == "2.0.0"
        assert len(feed.requests) == 2 and all(path.endswith("/latest") for path in feed.requests)
        feed.stable["prerelease"] = True
        with pytest.raises(releases.UpdateError):
            releases.latest_release(client)


def test_beta_selects_highest_compatible_signed_numeric_version_and_rechecks_at_install(feed, tmp_path, monkeypatch):
    feed.rows.extend([row("3.0.0", draft=True), row("3.0.1-alpha"), row("3.0.2", name="kira-terminal_ubuntu24.04_amd64.deb"),
                      row("3.0.3", name="kira-desktop_windows_amd64_setup.exe"), None])
    monkeypatch.setattr(releases, "package_identity", lambda *a, **k: ("kira-desktop", "2.10.0"))
    with feed.client() as client:
        offer = releases.channel_release(client, "beta", "desktop", "24.04")
        assert offer["version"] == "2.10.0" and offer["prerelease"]
        assert not any(path.endswith(DEB) for path in feed.requests)
        assert not any(path.startswith("/3.") for path in feed.requests)
        package = releases.prepare_package(client, offer, "24.04", tmp_path, background=True)
        assert package.path.read_bytes() == b"synthetic"
        assert feed.requests.count("/2.10.0/SHA256SUMS.sig") == 2
        feed.bad.add("2.10.0")
        with pytest.raises(releases.UpdateError):
            releases.prepare_package(client, offer, "24.04", tmp_path)


def test_bad_or_unsigned_preview_cannot_displace_stable(feed):
    feed.bad.add("2.10.0")
    feed.rows[1]["assets"].pop()
    with feed.client() as client:
        offer = releases.channel_release(client, "beta", "desktop", "24.04")
    assert offer["version"] == "2.0.0" and not offer["prerelease"]


def test_stable_wins_equal_version_and_a_newer_installed_version_is_never_downgraded(feed, monkeypatch):
    feed.stable.update(row("2.10.0", beta=False))
    with feed.client() as client:
        assert not releases.channel_release(client, "beta", "desktop", "24.04")["prerelease"]
    monkeypatch.setattr(update, "__version__", "2.10.0")
    assert not update.newer("2.10.0") and not update.newer("2.9.9")
    assert not any(path.endswith(".sig") for path in feed.requests)


def test_beta_requires_explicit_install_and_switching_cancels_the_offer(flow, monkeypatch):
    ctl = flow["updates"]
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(releases, "channel_release", lambda *_: {"prerelease": True, "version": "8.0.0"})
    ctl.setBetaEnabled(True)
    ctl.setPrefetchEnabled(True)
    ctl.setInstallOnExit(True)
    ctl._automatic_check()
    assert ctl.available and ctl.betaOffer and ctl.installOnExit and ctl.canInstall
    assert not ctl.readyOnExit and not ctl.before_quit(lambda: None)
    ctl.setBetaEnabled(False)
    assert not ctl.betaOffer and not ctl.available and not ctl.canInstall
    ctl.install()
    assert not flow["requests"] and not flow["launched"]


def test_manual_install_cannot_proceed_after_withdrawal_or_consent_change(flow, monkeypatch):
    ctl = flow["updates"]
    ctl.setBetaEnabled(True)
    offer = {"prerelease": True, "version": "8.0.0"}
    monkeypatch.setattr(releases, "channel_release", lambda *_: dict(offer))
    ctl.check()
    offer["version"] = "9.0.0"
    ctl.install()
    assert ctl.state == "failed" and not flow["requests"]
    ctl.check()
    ctl.install()
    assert [r[0] for r in flow["requests"]] == ["database.backup"]
    config = flow["workspace"].paths.config
    write_preferences(config, {**read_preferences(config), "update_channel": "stable"})
    flow["requests"][0][1]({})
    assert ctl.state == "failed" and not flow["held"] and not flow["launched"]


@pytest.mark.parametrize("stage", ["auto", "prefetch"])
def test_delayed_callbacks_from_previous_channel_cannot_reoffer_beta(flow, monkeypatch, stage):
    ctl = flow["updates"]
    ctl.setBetaEnabled(True)
    ctl.setPrefetchEnabled(True)
    monkeypatch.setattr(ctl, "_run", lambda *args: None)
    ctl._automatic_check()
    old = ctl._generation
    offer = {"prerelease": True, "version": "8.0.0"}
    if stage == "prefetch":
        ctl._deliver(("auto", old, (True, offer)))
        assert ctl.downloading and ctl.betaOffer
    ctl.setBetaEnabled(False)
    ctl._deliver((stage, old, (True, offer)))
    assert not ctl.available and not ctl.downloading and not ctl.latestVersion


def test_skip_is_specific_to_beta_and_a_promotion_stays_visible(flow, monkeypatch):
    ctl = flow["updates"]
    ctl.setBetaEnabled(True)
    offer = {"prerelease": True, "version": "8.0.0"}
    monkeypatch.setattr(releases, "channel_release", lambda *_: dict(offer))
    ctl._automatic_check()
    ctl.skip()
    ctl._automatic_check()
    assert not ctl.available
    offer["prerelease"] = False
    ctl._automatic_check()
    assert ctl.available and not ctl.betaOffer


def test_terminal_opt_in_localized_notice_and_channel_specific_cache(feed, tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    monkeypatch.setattr(update, "edition", lambda: "desktop")
    monkeypatch.setattr(update, "__version__", "1.0.0")
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    assert "stabile" in update.command_text(paths, "canale")[0]
    assert update.command_text(paths, "channel nightly")[1] == "error"
    assert update.check(paths, now=1)["version"] == "2.0.0"
    assert "beta" in update.command_text(paths, "canale beta")[0]
    beta = update.check(paths, now=2)
    assert beta["version"] == "2.10.0" and "beta" in update.notice_text(beta)
    total = len(feed.requests)
    assert update.check(paths, now=3) == beta and len(feed.requests) == total
    assert update.command_text(paths, "channel stable")[1] == "info"
    assert update.check(paths, now=4)["version"] == "2.0.0"
    assert feed.requests[-1].endswith("/latest")


def test_choice_in_the_packaged_desktop_is_persisted_without_a_request(tmp_path, qapp, qtbot, monkeypatch):
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime")))
    workspace = Workspace(paths)
    workspace._preferences.update(language="it", onboarding_complete=True)
    workspace._connected_value = True
    monkeypatch.setattr(workspace.client, "request", lambda *a: True)
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    monkeypatch.setattr(releases, "http_client", lambda *a, **kw: pytest.fail("unexpected network"))
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    try:
        window.setProperty("page", 3)
        qtbot.wait(150)
        evaluate(window.findChild(QObject, "settingsPane"), "showSection(3)")
        qtbot.wait(100)
        control = window.findChild(QObject, "updateBetaChoice")
        assert control.isVisible() and not control.property("checked")
        control.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        qtbot.waitUntil(lambda: read_preferences(paths.config)["update_channel"] == "beta")
        assert control.property("checked")
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        workspace.close()


def test_skip_on_beta_channel_does_not_hide_the_new_stable(feed):
    feed.rows.pop(1)
    with feed.client() as client:
        found = releases.channel_release(client, "beta", "desktop", "24.04", "2.10.0")
        assert found["version"] == "2.0.0" and not found["prerelease"]
        assert not any(path.endswith(".sig") for path in feed.requests)


@pytest.mark.parametrize("reason", ["missing", "partial", "wrong_manifest"])
def test_a_broken_preview_cannot_shadow_stable(feed, reason):
    beta = row("9.0.0")
    feed.rows[:] = [beta]
    if reason == "missing":
        del beta["assets"][0]["browser_download_url"]
    elif reason == "partial":
        beta["assets"][0]["state"] = "new"
    else:
        beta["assets"][0]["name"] = "kira-terminal_ubuntu24.04_amd64.deb"
        feed.stable["assets"][0]["name"] = beta["assets"][0]["name"]
    with feed.client() as client:
        edition = "terminal" if reason == "wrong_manifest" else "desktop"
        found = releases.channel_release(client, "beta", edition, "24.04")
        assert found["version"] == "2.0.0" and not found["prerelease"]


def test_a_mirror_with_only_the_installed_beta_reports_current(monkeypatch):
    monkeypatch.setattr(releases, "__version__", "2.1.1")
    monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", "https://example.invalid/releases/latest")
    def reply(request):
        if request.url.path == "/releases/latest":
            return httpx.Response(404)
        assert request.url.path == "/releases"
        return httpx.Response(200, json=[row("2.1.1")])
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        found = releases.channel_release(client, "beta", "desktop", "24.04")
        assert found["version"] == releases.__version__


def test_terminal_change_survives_an_unrelated_window_save(flow, monkeypatch):
    ctl, workspace = flow["updates"], flow["workspace"]
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", flow["tmp"]))
    assert update.command_text(workspace.paths, "canale beta")[1] == "info"
    assert update.command_text(workspace.paths, "cronologia on")[1] == "info"
    monkeypatch.setattr(update, "sys", SimpleNamespace(platform="win32"))
    assert update.command_text(workspace.paths, "delta on")[1] == "info"
    workspace.setUiPreference("chat_font_size", 17)
    assert ctl.betaEnabled
    prefs = read_preferences(workspace.paths.config)
    assert prefs["update_channel"] == "beta" and prefs["update_history"] and prefs["delta_updates"]
    workspace.setUiPreference("update_history", False)
    assert not read_preferences(workspace.paths.config)["update_history"]
    assert update.command_text(workspace.paths, "channel stable")[1] == "info"
    ctl.check()
    assert not ctl.betaEnabled and ctl.available


def test_terminal_rechecks_channel_after_confirmation(tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime")))
    paths.ensure()
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(update, "edition", lambda: "terminal")
    monkeypatch.setattr(update, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(update, "_say", lambda *args, **kwargs: None)
    update.command_text(paths, "channel beta")
    def ask(_question):
        update.command_text(paths, "canale stabile")
        return "y"
    def forbidden(*args):
        pytest.fail("unexpected shutdown or launch")
    result = update.main(paths=paths, ask=ask, fetch=lambda: {"version": "8.0.0", "prerelease": True},
                         prepare=lambda *args: (tmp_path / "synthetic.exe", "abc"),
                         stop=forbidden, start_installer=forbidden)
    assert result == 1
