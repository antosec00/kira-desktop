"""Kira Cloud's monthly quota in the interface.

Only for an account the service counts by quota (a ``quota`` object in its status): the line
under the composer, its popup, the notices over the composer, the model choice with dots, the
Kira Cloud pane and the shares instead of euro. Without the object nothing changes.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject
from PySide6.QtQml import QQmlEngine, QQmlExpression

from kira.backends.kira_cloud import _quota
from kira.domain.paths import Paths
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.external_links import BrowserOpenResult

FUTURE = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
ESTIMATE = {"level": "medio", "dots": 2, "month_new_chat": 300, "month_ongoing_chat": 1100, "month_images": None,
            "month_audio_hours": None, "eco_daily_new_chat": None, "eco_daily_ongoing_chat": None}


def quota(**changes):
    value = {"version": 1,
             "month": {"used_pct": 37.2, "renews_at": "2027-01-20T09:14:00Z", "exhausted": False, "warn": False},
             "eco": {"model": "kira-eco", "used_pct": 12.0, "resets_at": FUTURE, "exhausted": False,
                     "daily_new_chat": 100, "daily_ongoing_chat": 280},
             "protection": {"enabled": True, "daily_max_pct": 20, "today_pct": 3.3, "triggered": False},
             "warn_at_pct": 80}
    for key, part in changes.items():
        value[key] = {**value[key], **part} if isinstance(value.get(key), dict) else part
    return _quota(value)


def row(identity, name, estimate=None, **extra):
    return {"id": identity, "name": name, "family": "Maker", "maker": "Maker",
            "capabilities": {"tools": True, "images": True}, "tools_metadata": True, "tools_verified": True,
            "pricing": {"currency": "EUR", "input_per_1m": 2.0, "output_per_1m": 10.0, "per_image": 0.0},
            **({"usage_estimate": estimate} if estimate else {}), **extra}


MODELS = [
    row("kira-auto", "Kira Auto", ESTIMATE, recommended=True),
    row("kira-eco", "Kira Eco", {**ESTIMATE, "level": "leggero", "dots": 1, "eco_daily_new_chat": 100,
                                 "eco_daily_ongoing_chat": 280}, recommended=True),
    row("big", "Big Model", {**ESTIMATE, "level": "molto_alto", "dots": 4, "month_new_chat": 40,
                             "month_ongoing_chat": 130}),
    {**row("picture", "Picture", {**ESTIMATE, "level": None, "dots": None, "month_new_chat": None,
                                  "month_ongoing_chat": None, "month_images": 220}),
     "capabilities": {"image_generation": True}},
    {**row("voice", "Voice", {**ESTIMATE, "level": None, "dots": None, "month_new_chat": None,
                              "month_ongoing_chat": None, "month_audio_hours": 140}),
     "capabilities": {"audio_generation": True}},
]


def walk(root):
    yield root
    for child in root.childItems():
        yield from walk(child)


def named(root, name):
    start = root.contentItem() if hasattr(root, "contentItem") else root
    return next((obj for obj in walk(start) if obj.objectName() == name), None)


def evaluate(item, source):
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, source)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def set_account(workspace, quota_status=None, **extra):
    workspace.kiraCloudAccount._status = {
        "connected": True, "service_available": True, "plan_active": True, "plan_label": "Kira Start",
        "email": "mario@example.com", "name": "Mario", "currency": "EUR", "total_remaining": 0.0,
        "max_concurrent": 3, "max_rpm": 40, "quota": quota_status, "eco_overflow_until": "", **extra}
    workspace.kiraCloudAccount.changed.emit()
    workspace.changed.emit()


@pytest.fixture
def account(qapp, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._connected_value = True
    calls = []
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: calls.append(args) or True)
    yield workspace, calls
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def ui(qapp, qtbot, qtlog, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    workspace._connected_value = True
    workspace._project = {"id": "p", "name": "Negozio", "root": str(tmp_path / "p"), "permission": "project_write",
                          "memory": {}}
    workspace._projects = [workspace._project]
    workspace._session = {"id": "s", "project_id": "p", "backend": "kira_cloud", "model": "kira-auto",
                          "settings": {}, "title": "Testi"}
    workspace._sessions = [workspace._session]
    workspace._backend, workspace._model = "kira_cloud", "kira-auto"
    workspace._settings["kira_cloud_enabled"] = True
    workspace._catalogs = {"kira_cloud": {"available": True, "models": [dict(item) for item in MODELS]}}
    workspace._preferences["onboarding_complete"] = True
    calls = []
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: calls.append(args) or True)
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    window.resize(1380, 900)
    yield workspace, window, calls
    assert not any("binding loop" in record.message.lower() or "ReferenceError" in record.message
                   or "TypeError:" in record.message for record in qtlog.records)
    window.setProperty("closeConfirmed", True)
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------------------- the account
def test_public_status_is_explicit_localized_and_available_offline(ui, monkeypatch, qtbot):
    workspace, window, calls = ui
    workspace._connected_value = False
    workspace._settings["kira_cloud_enabled"] = False
    attempts = []
    monkeypatch.setattr(workspace.browser, "open", lambda url, callback: attempts.append((url, callback)))
    window.resize(880, 620)
    dialog = window.findChild(QObject, "kiraAccountDialog")
    dialog.setProperty("width", 430)
    evaluate(dialog, "open()")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    pane = dialog.findChild(QObject, "kiraDialogPane")
    button = pane.findChild(QObject, "kiraCloudServiceStatusBtn")
    error = pane.findChild(QObject, "kiraCloudServiceStatusError")
    assert not attempts and not error.isVisible()
    assert button.isVisible() and button.isEnabled() and button.property("text") == "Stato del servizio"
    assert evaluate(button, "Accessible.name") == "Apri lo stato di Kira Cloud nel browser"
    qtbot.waitUntil(lambda: pane.mapRectToScene(pane.boundingRect()).contains(button.mapRectToScene(button.boundingRect())))
    calls.clear()
    assert QMetaObject.invokeMethod(button, "clicked")
    assert not button.isEnabled()
    workspace.kiraCloudAccount.openStatus()
    assert len(attempts) == 1 and attempts[0][0] == "https://status.kiradesktop.com/"
    attempts[0][1](BrowserOpenResult(False, error="browser_unavailable"))
    assert button.isEnabled() and error.isVisible() and attempts[0][0] in error.property("text")
    assert not calls and not workspace.kiraCloudAccount.browserLoginPending
    evaluate(window, "localization.setLanguage('en')")
    qtbot.waitUntil(lambda: button.property("text") == "Service status")
    assert evaluate(button, "Accessible.name") == "Open Kira Cloud status in the browser"
    assert error.property("text").endswith("https://status.kiradesktop.com/en/")
    assert len(attempts) == 1
    calls.clear()
    assert QMetaObject.invokeMethod(button, "clicked")
    assert len(attempts) == 2 and attempts[1][0] == "https://status.kiradesktop.com/en/"
    attempts[1][1](BrowserOpenResult(True, method="native"))
    assert not error.isVisible() and not calls


def test_stale_catalog_keeps_status_access_during_account_refresh(ui, monkeypatch, qtbot):
    workspace, window, calls = ui
    attempts = []
    monkeypatch.setattr(workspace.browser, "open", lambda url, callback: attempts.append((url, callback)))
    set_account(workspace, quota())
    window.setProperty("page", 1)
    evaluate(window, "modelsPage.show('kira_cloud')")
    workspace._catalogs["kira_cloud"]["catalog_stale"] = True
    workspace.changed.emit()
    pane = named(window, "kiraCloudPane")
    warning = named(pane, "kiraCloudStaleCatalog")
    button = named(pane, "kiraCloudServiceStatusBtn")
    qtbot.waitUntil(warning.isVisible)
    workspace.kiraCloudAccount.refresh()
    assert workspace.kiraCloudAccount.busy and not attempts
    assert button.isVisible() and button.isEnabled()
    calls.clear()
    assert QMetaObject.invokeMethod(button, "clicked")
    assert len(attempts) == 1 and attempts[0][0] == "https://status.kiradesktop.com/"
    attempts[0][1](BrowserOpenResult(True, method="native"))
    assert not calls and workspace.kiraCloudAccount.busy and warning.isVisible()


def test_short_account_dialog_scrolls_only_the_pane_and_keeps_actions_in_view(ui, qtbot):
    workspace, window, _ = ui
    window.resize(880, 620)
    set_account(workspace, quota())
    workspace._catalogs["kira_cloud"].update(catalog_stale=True, catalog_updated_at=1800000000)
    workspace.changed.emit()
    dialog = window.findChild(QObject, "kiraAccountDialog")
    evaluate(dialog, "open()")
    qtbot.waitUntil(lambda: dialog.property("opened"))
    scroll = dialog.findChild(QObject, "kiraDialogScroll")
    pane = dialog.findChild(QObject, "kiraDialogPane")

    def rect(item):
        return item.mapRectToScene(item.boundingRect())

    qtbot.waitUntil(lambda: scroll.property("contentHeight") > scroll.height() > 0 and
                   0 < dialog.property("y") < window.height() - dialog.property("height") and
                   rect(scroll).contains(rect(pane.findChild(QObject, "kiraCloudServiceStatusBtn"))) and
                   rect(scroll).contains(rect(pane.findChild(QObject, "kiraCloudStaleCatalog"))))
    controls = [dialog.findChild(QObject, name) for name in ("kiraDialogCloseButton", "kiraDialogUseProviderButton")]
    positions = [rect(item) for item in controls]
    assert all(rect(window.contentItem()).contains(r) for r in positions)
    evaluate(scroll, "contentItem.contentY = contentHeight - availableHeight")
    qtbot.waitUntil(lambda: rect(scroll).contains(rect(pane.findChild(QObject, "kiraCloudLogoutBtn"))))
    assert [rect(item) for item in controls] == positions
    window.resize(1380, 1000)
    qtbot.waitUntil(lambda: scroll.property("contentHeight") <= scroll.height() + 1)
    assert dialog.property("height") < window.height() - 48


def test_without_quota_the_account_stays_in_credit(account):
    workspace, _ = account
    set_account(workspace, None, total_remaining=14.2)
    state = workspace.kiraCloudAccount
    assert not state.quotaActive and state.noticeFor("kira-auto") == "" and state.noticeFor("kira-eco") == ""
    assert state.totalAvailableText == "14,20 €"


def test_the_quota_and_its_notice_follow_the_account(account):
    workspace, _ = account
    state = workspace.kiraCloudAccount
    set_account(workspace, quota())
    assert state.quotaActive and round(state.monthUsedPct, 1) == 37.2 and state.ecoUsedPct == 12.0
    assert state.renewsText == "20 gennaio" and state.ecoNewChats == 100 and state.ecoOngoingChats == 280
    assert state.protectionEnabled and state.protectionPct == 20 and not state.protectionTriggered
    assert state.noticeFor("kira-auto") == "" and state.noticeFor("kira-eco") == ""
    # 80%: a notice the user can close for this month only.
    set_account(workspace, quota(month={"used_pct": 81.0, "warn": True}))
    assert state.monthWarn and state.noticeFor("kira-auto") == "warn"
    state.dismissWarning()
    assert state.noticeFor("kira-auto") == "" and workspace._preferences["quota_warning_dismissed"] == "2027-01-20T09:14:00Z"
    set_account(workspace, quota(month={"used_pct": 85.0, "warn": True, "renews_at": "2027-02-20T09:14:00Z"}))
    assert state.noticeFor("kira-auto") == "warn"
    # The month's quota over: the other models stop, Kira Eco stays within today's free use.
    set_account(workspace, quota(month={"used_pct": 100, "exhausted": True}))
    assert state.noticeFor("kira-auto") == "month" and state.noticeFor("kira-eco") == ""
    # The protection reached today.
    set_account(workspace, quota(protection={"triggered": True, "today_pct": 20}))
    assert state.noticeFor("kira-auto") == "protection" and state.noticeFor("kira-eco") == ""
    # Today's Kira Eco over: Kira asks; waiting rests the question until Kira Eco starts again.
    set_account(workspace, quota(eco={"used_pct": 100, "exhausted": True}))
    assert state.noticeFor("kira-eco") == "eco" and state.noticeFor("kira-auto") == ""
    state.waitForEco()
    assert state.ecoWaitChosen and state.noticeFor("kira-eco") == ""
    workspace._preferences["quota_eco_wait"] = ""
    set_account(workspace, quota(eco={"used_pct": 100, "exhausted": True}), eco_overflow_until=FUTURE)
    assert state.ecoOverflowActive and state.noticeFor("kira-eco") == ""
    set_account(workspace, quota(eco={"used_pct": 100, "exhausted": True},
                                 month={"used_pct": 100, "exhausted": True}))
    assert state.noticeFor("kira-eco") == "eco_month"


def test_refusals_and_reported_totals_update_the_quota_at_once(account):
    workspace, _ = account
    state = workspace.kiraCloudAccount
    set_account(workspace, quota())
    state.observeUsage({"source": "kira_cloud", "quota_month_used_pct": 52.44, "quota_eco_used_pct": 61.0})
    assert state.monthUsedPct == 52.4 and state.ecoUsedPct == 61.0
    state.observeUsage({"quota_month_used_pct": "99", "quota_eco_used_pct": 140})
    assert state.monthUsedPct == 52.4 and state.ecoUsedPct == 61.0
    state.noteRefusal({"error_code": "insufficient_credit", "provider": "kira_cloud"})
    assert state.noticeFor("kira-auto") == ""
    workspace._preferences["quota_eco_wait"] = FUTURE
    state.noteRefusal({"error_code": "eco_daily_exhausted", "provider": "kira_cloud", "month_available": True})
    assert state.ecoExhausted and not state.monthExhausted and state.noticeFor("kira-eco") == "eco"
    state.noteRefusal({"error_code": "quota_daily_protection", "provider": "kira_cloud"})
    assert state.noticeFor("kira-auto") == "protection"
    state.noteRefusal({"error_code": "quota_exhausted", "provider": "kira_cloud", "renews_at": "2027-01-21T00:00:00Z"})
    assert state.monthExhausted and state.renewsAt == "2027-01-21T00:00:00Z"
    assert state.noticeFor("kira-auto") == "month" and state.noticeFor("kira-eco") == "eco_month"


def test_the_notice_buttons_ask_the_service_or_change_the_chat(account, monkeypatch):
    workspace, calls = account
    state = workspace.kiraCloudAccount
    set_account(workspace, quota())
    state.allowEcoOverflow()
    assert calls[-1][:2] == ("backend.account", {"backend": "kira_cloud", "action": "eco_overflow"})
    chosen = []
    monkeypatch.setattr(workspace, "setModel", chosen.append)
    workspace._backend = "kira_cloud"
    state.useEco()
    assert chosen == ["kira-eco"]
    turned = []
    monkeypatch.setattr(workspace, "turn_on_then", lambda backend, then: turned.append(backend))
    state.useKiraLocal()
    assert turned == ["kira_local"]


def test_a_finished_run_refused_by_the_quota_shows_its_notice(account):
    workspace, _ = account
    set_account(workspace, quota())
    workspace._backend = "kira_cloud"
    workspace._runs["r1"] = {"id": "r1", "state": "running"}
    workspace._event({"run_id": "r1", "seq": 1, "type": "run.state", "timestamp": "2026-12-13T10:00:00Z",
                      "payload": {"state": "failed", "error": "Kira Cloud HTTP 402 — La quota del mese è finita.",
                                  "outcome": {"error_code": "quota_exhausted", "provider": "kira_cloud"}}})
    assert workspace.kiraCloudAccount.noticeFor("kira-auto") == "month"


# ---------------------------------------------------------------------------- shares instead of euro
def test_shares_of_the_quota_are_written_in_the_interface_language():
    from kira.ui.metrics import charge_text, quota_text, share_text

    assert [share_text(value) for value in (0, 0.01, 0.412, 2, 12.4, 100)] == ["0%", "< 0,1%", "0,4%", "2,0%", "12%", "100%"]
    assert quota_text(0.412) == "0,4% della quota"
    assert quota_text(0.412, 3) == "0,4% della quota · 3,0% di Kira Eco"
    assert quota_text(0, 3) == "3,0% di Kira Eco"
    assert quota_text(0, 0) == "0% della quota"
    # Counted by quota, the share wins over the euro the service may still report.
    assert charge_text({"quota_month_pct": 0.412, "quota_eco_pct": None, "charged_eur": 0.02,
                        "total_cost_usd": 0.02, "billing_mode": "api"}) == "0,4% della quota"
    assert charge_text({"quota_month_pct": None, "quota_eco_pct": None, "charged_eur": 0.02,
                        "total_cost_usd": 0.02, "billing_mode": "api"}) == "0,02 €"


def test_the_chat_adds_up_its_share_of_the_quota(account):
    workspace, _ = account
    set_account(workspace, quota())
    workspace._backend, workspace._model = "kira_cloud", "kira-auto"
    workspace._runs["r1"] = {"id": "r1", "state": "running"}
    for seq, (month, eco, used) in enumerate(((0.25, 0.0, 37.5), (0.5, 1.0, 38.0)), start=1):
        workspace._event({"run_id": "r1", "seq": seq, "type": "usage", "timestamp": "2026-12-13T10:00:00Z",
                          "payload": {"source": "kira_cloud", "model": "kira-auto", "round": seq,
                                      "input_tokens": 100, "output_tokens": 10, "charged_eur": 0.01,
                                      "quota_month_pct": month, "quota_eco_pct": eco,
                                      "quota_month_used_pct": used, "quota_eco_used_pct": 12.0 + eco}})
    total = workspace._usage["thread_total"]
    assert total["quotaMonthPct"] == 0.75 and total["quotaEcoPct"] == 1.0
    assert workspace.kiraCloudAccount.monthUsedPct == 38.0
    from kira.ui.metrics import present_context_gauge, present_telemetry

    gauge = present_context_gauge(workspace._usage, {}, backend="kira_cloud", model="kira-auto")
    assert gauge["cost_badge"] == "0,8% della quota · 1,0% di Kira Eco" and gauge["cost_kind"] == "quota"
    assert "€" not in gauge["tooltip"]
    rows = present_telemetry(workspace._usage, {}, backend="kira_cloud", model="kira-auto",
                             token_budget=0, cost_budget_usd=0.0, team_telemetry={})["cost_card"]["rows"]
    assert rows[1]["value"] == "0,5% della quota · 1,0% di Kira Eco"


def test_uso_e_costi_shows_the_quota_as_percentages():
    from kira.ui.account_usage import present_account_usage

    snapshot = {"available": True, "source": "kira_cloud", "scope": "provider_account", "quota": True,
                "observed_at": "2026-12-13T10:20:00+00:00",
                "account": {"type": "kira_cloud", "label": "Mario", "plan_type": "Kira Start", "connected": True},
                "limits": [{"id": "kira_cloud_quota", "name": "Kira Cloud", "plan_type": "Kira Start",
                            "status": "allowed", "credits": {},
                            "windows": [{"kind": "kira_quota_month", "used_percent": 37.2, "remaining_percent": 62.8,
                                         "resets_at": 1800000000},
                                        {"kind": "kira_quota_eco", "used_percent": 12, "remaining_percent": 88,
                                         "resets_at": 1800000000}]}]}
    report = present_account_usage(snapshot, "kira_cloud")
    group = report["groups"][0]
    assert [window["title"] for window in group["windows"]] == ["Quota del mese", "Kira Eco oggi"]
    assert group["windows"][0]["value"] == "62,8% disponibile · 37,2% usata"
    assert group["windows"][0]["reset"].startswith("Rinnovo: ")
    assert group["credits_label"] == "" and group["status"] == ""
    assert "Quota del mese e Kira Eco di oggi" in report["note"] and "€" not in str(report)


def test_service_snapshot_of_a_quota_account_has_no_amounts():
    import asyncio

    from kira.service.account_usage import AccountUsage

    class Auth:
        async def refresh(self):
            return {"connected": True, "email": "m@example.com", "name": "M", "plan_label": "Kira Start",
                    "currency": "EUR", "total_remaining": 0.0, "monthly_limit": 0.0, "quota": quota()}

    class Service:
        kira_cloud_accounts = type("Accounts", (), {"auth": Auth()})()

    usage = AccountUsage.__new__(AccountUsage)
    usage.service = Service()
    usage.local = lambda *args: {}
    result = asyncio.run(usage.read("kira_cloud", None))
    assert result["quota"] is True and result["limits"][0]["id"] == "kira_cloud_quota"
    windows = result["limits"][0]["windows"]
    assert [window["kind"] for window in windows] == ["kira_quota_month", "kira_quota_eco"]
    assert windows[0]["used_percent"] == 37.2 and "amount_limit" not in windows[0]


def test_editor_and_voices_say_a_share_of_the_quota(account, monkeypatch):
    from kira.ui.image_editor import ImageEditor
    from kira.ui.voice_controller import VoiceController

    workspace, _ = account
    engine = QQmlEngine()
    editor = ImageEditor(workspace, engine)
    # openImage normally pins the provider of the source photo.
    monkeypatch.setattr(editor, "_backend", "kira_cloud")
    picture = {"id": "picture", "pricing": {"currency": "EUR", "per_image": 0.05},
               "usage_estimate": {"month_images": 220}}
    monkeypatch.setattr(editor, "_row", lambda model=None: picture)
    monkeypatch.setattr(editor, "_estimate", lambda: 0.05)
    set_account(workspace, None)
    assert editor.priceText == "circa 0,050 €"
    set_account(workspace, quota())
    assert editor.priceText == "circa 0,5% della quota"
    monkeypatch.setattr(editor, "_estimate", lambda: 0.10)
    assert editor.priceText == "circa 0,9% della quota"
    monkeypatch.setattr(editor, "_backend", "openai_api")
    assert editor.priceText == ""  # An API-key edit never inherits a Cloud price or quota.
    voice = VoiceController(workspace)
    monkeypatch.setattr(voice, "_row", lambda: {"usage_estimate": {"month_audio_hours": 140}})
    assert round(voice._quota_share(3600.0), 3) == round(100 / 140, 3)
    set_account(workspace, None)
    assert voice._quota_share(3600.0) is None
    engine.deleteLater()


# ---------------------------------------------------------------------------- the interface
def test_the_line_under_the_composer_replaces_the_chats_cost(ui, qtbot):
    workspace, window, _ = ui
    workspace._usage = {"source": "kira_cloud", "model": "kira-auto", "input_tokens": 900, "output_tokens": 50,
                        "charged_eur": 0.0184}
    set_account(workspace, None, total_remaining=14.2)
    qtbot.wait(60)
    line, cost = named(window, "chatQuotaLine"), named(window, "chatCostSummary")
    card = named(window, "accountCardDetail")
    # Credit account: as before.
    assert not line.isVisible() and cost.isVisible() and cost.property("text") == "Questa chat: 0,02 €"
    assert card.property("text") == "Kira Start · 14,20 €"
    workspace._usage = {**workspace._usage, "quota_month_pct": 0.412, "quota_eco_pct": 0.0}
    set_account(workspace, quota())
    qtbot.wait(60)
    assert line.isVisible() and not cost.isVisible()
    assert evaluate(line, "Accessible.name") == "Quota del mese 37% · Kira Eco oggi 12%"
    assert card.property("text") == "Kira Start · quota 37%"
    # No credit warning for a quota account whose balance reads zero.
    assert not named(window, "kiraCloudPlanIndicator").isVisible()
    tip = named(window, "chatQuotaTip") or window.findChild(QObject, "chatQuotaTip")
    assert "si rinnova il 20 gennaio" in tip.property("text") and "Questa chat: 0,4% della quota." in tip.property("text")
    # Amber from 80%, red once over, in words too.
    set_account(workspace, quota(month={"used_pct": 85.0, "warn": True}))
    assert "<b>Quota del mese 85%</b>" in line.property("text")
    set_account(workspace, quota(month={"used_pct": 100.0, "exhausted": True}, eco={"used_pct": 100, "exhausted": True}))
    assert evaluate(line, "Accessible.name") == "Quota del mese finita · Kira Eco oggi finito"
    # A click opens the two bars, with this chat's share.
    set_account(workspace, quota())
    popover = window.findChild(QObject, "quotaPopover")
    evaluate(window, "quotaPopover.open()")
    qtbot.waitUntil(lambda: popover.property("opened"))
    shares = [item for item in window.findChildren(QObject, "quotaChatShare") if item.property("visible")]
    assert [item.property("text") for item in shares] == ["Questa chat: 0,4% della quota"]
    texts = {item.property("text") for item in window.findChildren(QObject, "quotaMeterSummary")}
    assert {"Hai usato il 37% · si rinnova il 20 gennaio", "Hai usato il 12% · riparte domani"} <= texts
    # A payment refusal arrives while the two bars are open.
    workspace.kiraCloudAccount.noteRefusal({"error_code": "payment_required", "provider": "kira_cloud"})
    qtbot.waitUntil(lambda: not popover.property("visible"))
    assert not line.isVisible() and card.property("text") == "Piano sospeso"
    assert named(window, "kiraCloudPlanIndicator").isVisible()
    assert "rinnovo" in named(window, "kiraCloudPlanIndicator").property("text")
    set_account(workspace, quota())
    qtbot.waitUntil(line.isVisible)
    assert not named(window, "kiraCloudPlanIndicator").isVisible()


@pytest.mark.parametrize(("state", "model", "title", "buttons"), [
    ({"month": {"used_pct": 81.0, "warn": True}}, "kira-auto", "Hai usato l'80% della quota del mese", ["eco"]),
    ({"month": {"used_pct": 100.0, "exhausted": True}}, "kira-auto", "La quota del mese è finita", ["eco"]),
    ({"protection": {"triggered": True}}, "kira-auto", "Oggi la protezione della quota ha fermato Kira Cloud",
     ["eco", "console"]),
    ({"eco": {"used_pct": 100.0, "exhausted": True}}, "kira-eco", "Kira Eco di oggi è finito", ["overflow", "wait"]),
    ({"eco": {"used_pct": 100.0, "exhausted": True}, "month": {"used_pct": 100.0, "exhausted": True}}, "kira-eco",
     "Kira Eco di oggi è finito, e anche la quota del mese", []),
])
def test_notices_over_the_composer(ui, qtbot, state, model, title, buttons):
    workspace, window, calls = ui
    workspace._model = model
    workspace._session = {**workspace._session, "model": model}
    notice = named(window, "quotaNotice")
    set_account(workspace, None)
    qtbot.wait(40)
    assert not notice.isVisible()
    set_account(workspace, quota(**state))
    qtbot.wait(60)
    assert notice.isVisible()
    assert named(notice, "quotaNoticeTitle").property("text") == title
    shown = [item.objectName().removeprefix("quotaNoticeButton_") for item in walk(notice)
             if item.objectName().startswith("quotaNoticeButton_") and item.isVisible()]
    assert shown == buttons
    assert "€" not in named(notice, "quotaNoticeBody").property("text")
    if "overflow" in buttons:
        assert QMetaObject.invokeMethod(named(notice, "quotaNoticeButton_overflow"), "clicked")
        assert calls[-1][:2] == ("backend.account", {"backend": "kira_cloud", "action": "eco_overflow"})
        before = len(calls)
        assert QMetaObject.invokeMethod(named(notice, "quotaNoticeButton_wait"), "clicked")
        qtbot.waitUntil(lambda: not notice.isVisible())
        assert len(calls) == before  # «Aspetto domani» sends nothing.
    if title.startswith("Hai usato"):
        assert QMetaObject.invokeMethod(named(notice, "quotaNoticeClose"), "clicked")
        qtbot.waitUntil(lambda: not notice.isVisible())


def test_the_model_choice_shows_dots_and_estimates(ui, qtbot):
    workspace, window, _ = ui
    set_account(workspace, quota())
    kformat = window
    assert evaluate(kformat, "kformat.modelDetail(workspace.organizedModels[0])").endswith(
        "medio · ~300–1.100 messaggi al mese")
    details = {item["id"]: evaluate(kformat, f"kformat.usageDetail(workspace.organizedModels[{index}])")
               for index, item in enumerate(workspace.organizedModels)}
    assert details["kira-eco"] == "uso libero ogni giorno, fino a circa 100 chat nuove"
    assert details["picture"] == "circa 220 immagini al mese"
    assert details["voice"] == "oltre 100 ore al mese"
    dots = {item["id"]: evaluate(kformat, f"kformat.usageDots(workspace.organizedModels[{index}])")
            for index, item in enumerate(workspace.organizedModels)}
    assert dots == {"kira-auto": 2, "kira-eco": 0, "big": 4, "picture": 0, "voice": 0}
    evaluate(kformat, "modelPopover.open()")
    qtbot.waitUntil(lambda: window.findChild(QObject, "modelPopover").property("opened"))
    assert named(window, "modelUsageLegend").isVisible()
    evaluate(kformat, "modelBox.popup.open()")
    qtbot.waitUntil(lambda: evaluate(window, "modelBox.popup.opened"))
    qtbot.wait(100)
    rows = [item for item in walk(evaluate(window, "modelBox.popup.contentItem")) if item.objectName() == "comboRowDots"]
    assert rows
    for row_dots in rows:
        circles = [item for item in walk(row_dots) if item.objectName() == "usageDot"]
        filled = row_dots.property("filled")
        if filled:
            # Empty dots stay rings, on the highlighted row too.
            assert [item.property("full") for item in circles] == [i < filled for i in range(4)]
            assert all(item.property("color").alpha() == 0 for item in circles[filled:])
    # Without the quota: prices again, no dots.
    set_account(workspace, None)
    assert "messaggi al mese" not in evaluate(kformat, "kformat.modelDetail(workspace.organizedModels[0])")
    assert evaluate(kformat, "kformat.usageDots(workspace.organizedModels[0])") == 0


def test_model_cards_and_the_kira_cloud_pane(ui, qtbot):
    workspace, window, _ = ui
    set_account(workspace, quota())
    window.setProperty("page", 1)
    evaluate(window, "modelsPage.show('kira_cloud')")
    workspace.kiraCloudAccount._busy = False
    workspace.kiraCloudAccount.changed.emit()
    qtbot.wait(120)
    usage, price = named(window, "modelUsage_kira-auto"), named(window, "modelPrice_kira-auto")
    assert usage.isVisible() and not price.isVisible()
    assert named(window, "modelUsageText_kira-auto").property("text") == (
        "Con la quota del mese ~300 messaggi in una chat nuova, ~1.100 in una chat che continua")
    assert named(window, "modelUsageDots_kira-auto").property("filled") == 2
    assert named(window, "kiraCloudPaneTitle").property("text") == "Kira Cloud · Account e quota del mese"
    assert named(window, "kiraCloudQuotaCard").isVisible()
    assert named(window, "kiraCloudTotalAvailable").property("text") == "37% usata"
    # Beside «Gestisci il piano» it must not read as "raise the quota".
    assert named(window, "kiraCloudRefreshBtn").property("text") == "Aggiorna i dati"
    assert named(window, "pageModelSort_price_low") is None or \
        named(window, "pageModelSort_price_low").property("text") == "Consumo più leggero"
    set_account(workspace, quota(), plan_active=False, payment_required=True)
    qtbot.wait(60)
    assert not named(window, "kiraCloudQuotaCard").isVisible()
    assert not named(window, "kiraCloudTotalAvailable").isVisible()
    assert workspace.kiraCloudAccount.planName == "Piano sospeso"
    assert "rinnovo" in workspace.kiraCloudAccount.chatFooterText
    set_account(workspace, quota())
    qtbot.wait(60)
    assert named(window, "kiraCloudQuotaCard").isVisible()
    set_account(workspace, None, total_remaining=14.2)
    qtbot.wait(60)
    assert not usage.isVisible() and price.isVisible()
    assert named(window, "kiraCloudPaneTitle").property("text") == "Kira Cloud · Account e credito AI"
    assert not named(window, "kiraCloudQuotaCard").isVisible()
    assert named(window, "kiraCloudTotalAvailable").property("text") == "14,20 €"


def test_quota_texts_in_english(ui, qtbot):
    workspace, window, _ = ui
    set_account(workspace, quota())
    evaluate(window, "localization.setLanguage('en')")
    qtbot.wait(80)
    line = named(window, "chatQuotaLine")
    assert evaluate(line, "Accessible.name") == "Monthly quota 37% · Kira Eco today 12%"
    assert workspace.kiraCloudAccount.renewsText == "20 January"
    assert evaluate(window, "kformat.modelDetail(workspace.organizedModels[0])").endswith(
        "medium · ~300–1,100 messages a month")
    from kira.ui.metrics import quota_text

    assert quota_text(0.412, 3) == "0.4% of the quota · 3.0% of Kira Eco"
    set_account(workspace, quota(eco={"used_pct": 100.0, "exhausted": True}))
    workspace._model = "kira-eco"
    workspace.changed.emit()
    qtbot.wait(60)
    notice = named(window, "quotaNotice")
    assert named(notice, "quotaNoticeTitle").property("text") == "Today's Kira Eco is used up"
    assert named(notice, "quotaNoticeButton_overflow").property("text") == "Continue with the monthly quota"
    set_account(workspace, quota(), payment_required=True, plan_active=False)
    assert workspace.kiraCloudAccount.planName == "Plan suspended"
    assert "renewal" in workspace.kiraCloudAccount.chatFooterText


def test_estimates_keep_their_decimals_and_kira_eco_without_numbers(ui, qtbot):
    workspace, window, _ = ui
    set_account(workspace, quota())
    assert evaluate(window, "kformat.usageHours(0.84)") == "circa 0,84 ore al mese"
    assert evaluate(window, "kformat.usageHours(5.3)") == "circa 5,3 ore al mese"
    assert evaluate(window, "kformat.usageHours(160)") == "oltre 100 ore al mese"
    assert evaluate(window, "kformat.usageCount(1100)") == "1.100"
    # Kira Eco's daily estimate may still be missing: no numbers, and nothing breaks.
    eco = {"id": "kira-eco", "usage_estimate": {**ESTIMATE, "level": "leggero", "dots": 1}}
    literal = json.dumps(eco)
    assert evaluate(window, f"kformat.usageIsEco({literal})") is True
    assert evaluate(window, f"kformat.usageDetail({literal})") == "uso libero ogni giorno"
    assert evaluate(window, f"kformat.usageCardText({literal})") == (
        "Uso libero ogni giorno, fino a un limite. Poi, se lo scegli, continua con la quota del mese.")


@pytest.mark.parametrize(("state", "buttons"), [
    # Kira Eco going on with the month: the protection can stop it too, and no "Passa a Kira Eco".
    ({"eco": {"used_pct": 100.0, "exhausted": True}, "protection": {"triggered": True}}, ["console"]),
    ({"eco": {"used_pct": 100.0, "exhausted": True}, "month": {"used_pct": 85.0, "warn": True}}, []),
])
def test_kira_eco_on_the_month_gets_the_months_notices(ui, qtbot, state, buttons):
    workspace, window, _ = ui
    workspace._model = "kira-eco"
    workspace._session = {**workspace._session, "model": "kira-eco"}
    set_account(workspace, quota(**state), eco_overflow_until=FUTURE)
    qtbot.wait(60)
    notice = named(window, "quotaNotice")
    assert notice.isVisible()
    shown = [item.objectName().removeprefix("quotaNoticeButton_") for item in walk(notice)
             if item.objectName().startswith("quotaNoticeButton_") and item.isVisible()]
    assert shown == buttons


@pytest.mark.parametrize("ready", [False, True])
def test_kira_local_is_offered_only_when_it_can_answer_here(ui, qtbot, ready):
    workspace, window, calls = ui
    if ready:
        workspace._settings["kira_local_enabled"] = True
        workspace._catalogs["kira_local"] = {"available": True, "models": [{"id": "qwen", "name": "qwen"}]}
    notice = named(window, "quotaNotice")
    for model, state in (("kira-auto", {"month": {"used_pct": 100.0, "exhausted": True}}),
                         ("kira-eco", {"month": {"used_pct": 100.0, "exhausted": True},
                                       "eco": {"used_pct": 100.0, "exhausted": True}})):
        workspace._model = model
        workspace._session = {**workspace._session, "model": model}
        set_account(workspace, quota(**state))
        qtbot.wait(60)
        assert notice.isVisible()
        shown = [item.objectName() for item in walk(notice)
                 if item.objectName().startswith("quotaNoticeButton_") and item.isVisible()]
        body = named(notice, "quotaNoticeBody").property("text")
        assert ("quotaNoticeButton_local" in shown) is ready
        assert ("Kira Local" in body) is ready, body
    if not ready:
        # Kira Local off: nothing to read. A Kira Local turned on but never read is read once.
        assert not [call for call in calls if call[:1] == ("backend.discover",)]
        assert not workspace.kiraLocalReady


def test_kira_local_on_but_not_read_yet_is_read_once(account):
    workspace, calls = account
    workspace._settings["kira_local_enabled"] = True
    workspace.checkKiraLocal()
    workspace.checkKiraLocal()
    assert [call[1].get("backend") for call in calls if "discover" in str(call[0])] == ["kira_local"]
    assert not workspace.kiraLocalReady
    workspace._catalogs["kira_local"] = {"available": True, "models": []}
    assert not workspace.kiraLocalReady  # on, but no model on disk
    workspace._catalogs["kira_local"] = {"available": True, "models": [{"id": "qwen"}]}
    assert workspace.kiraLocalReady
