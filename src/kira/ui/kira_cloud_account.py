"""Kira Cloud account in the interface: browser sign-in, plan and remaining credit or quota.

An account the service counts by quota has a ``quota`` object in its status: the share of the
month used, today's free use of Kira Eco, the quota's protection. Then the interface shows those
percentages and never an amount. Without the object everything stays in credit, as before.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QDateTime, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from kira.backends.kira_cloud import BACKEND, ECO_MODEL, QUOTA_ERRORS
from kira.domain.cloud_catalog import status_url
from kira.domain.contracts import Json
from kira.ui.external_links import BrowserOpenResult
from kira.ui.i18n import current_language, locale
from kira.ui.metrics import money_text
from kira.ui.presentation import refresh_ui, tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace


def _passed(moment: str) -> bool:
    """True once an ISO time is in the past; a value that is not a time counts as past."""
    try:
        when = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when <= datetime.now(timezone.utc)


class KiraCloudAccountController(QObject):
    """Expose the Kira Cloud account kept by the service. The token never reaches the interface."""

    changed = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._status: Json = {}
        self._busy = False
        self._error = ""
        self._status_opening = False
        self._status_open_failed = False
        self._generation = 0
        self._login_code = ""
        # The sign-in page, kept to be copied when the browser does not open.
        # It carries only this sign-in's short-lived code, never a password.
        self._login_url = ""
        self._browser_open_failed = False
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(2000)
        self._poll_timer.timeout.connect(self._poll_browser_login)
        # Collapse bursts of finished runs into one balance refresh.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(2500)
        self._refresh_timer.timeout.connect(self.refresh)
        workspace.client.disconnected.connect(self.close)

    # ------------------------------------------------------------------ state
    def _number(self, key: str) -> float:
        value = self._status.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0

    def _money(self, value: float) -> str:
        # The interface language decides the decimal mark, as for the model prices.
        return money_text(value, "USD" if self._status.get("currency") == "USD" else "EUR")

    @staticmethod
    def _percent(remaining: float, limit: float) -> float:
        return max(0.0, min(100.0, remaining / limit * 100.0)) if limit > 0 else 0.0

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @qt_property(str, notify=changed)
    def error(self) -> str:
        return str(refresh_ui(self._error))

    @qt_property(bool, notify=changed)
    def connected(self) -> bool:
        return self._status.get("connected") is True

    @qt_property(bool, notify=changed)
    def sessionExpired(self) -> bool:
        return self._status.get("session_expired") is True

    @qt_property(bool, notify=changed)
    def serviceAvailable(self) -> bool:
        return self._status.get("service_available") is True

    @qt_property(str, notify=changed)
    def userEmail(self) -> str:
        return str(self._status.get("email") or "")

    @qt_property(str, notify=changed)
    def userName(self) -> str:
        return str(self._status.get("name") or "")

    @qt_property(bool, notify=changed)
    def planActive(self) -> bool:
        return self._status.get("plan_active") is True and not self.paymentRequired

    @qt_property(bool, notify=changed)
    def paymentRequired(self) -> bool:
        return self.connected and self._status.get("payment_required") is True

    @qt_property(str, notify=changed)
    def planName(self) -> str:
        if self.paymentRequired:
            return tr("Piano sospeso")
        label = str(self._status.get("plan_label") or "").strip()
        return label if label and self.planActive else tr("Nessun piano attivo")

    @qt_property(float, notify=changed)
    def monthlyLimit(self) -> float:
        return self._number("monthly_limit")

    @qt_property(float, notify=changed)
    def monthlyRemainingPct(self) -> float:
        return self._percent(self._number("monthly_remaining"), self.monthlyLimit)

    @qt_property(str, notify=changed)
    def monthlyText(self) -> str:
        if self.monthlyLimit <= 0:
            return tr("Nessun credito mensile attivo")
        return tr("{remaining} disponibili su {limit}",
                  remaining=self._money(self._number("monthly_remaining")), limit=self._money(self.monthlyLimit))

    @qt_property(str, notify=changed)
    def monthlyMetaText(self) -> str:
        if self.monthlyLimit <= 0:
            return tr("Attiva un piano dalla Console per avere il credito AI mensile incluso.")
        used = tr("Utilizzati {used}", used=self._money(self._number("monthly_used")))
        renewal = str(self._status.get("monthly_period_ends_at") or "")[:10]
        return str(used + " · " + tr("Rinnovo: {date}", date=renewal)) if renewal else str(used)

    @qt_property(bool, notify=changed)
    def hasExtraCredits(self) -> bool:
        return self._number("credits_limit") > 0

    @qt_property(float, notify=changed)
    def creditsRemainingPct(self) -> float:
        return self._percent(self._number("credits_remaining"), self._number("credits_limit"))

    @qt_property(str, notify=changed)
    def creditsText(self) -> str:
        return tr("{remaining} disponibili su {limit}",
                  remaining=self._money(max(0.0, self._number("credits_remaining"))),
                  limit=self._money(self._number("credits_limit")))

    @qt_property(float, notify=changed)
    def totalAvailable(self) -> float:
        return 0.0 if self.paymentRequired else self._number("total_remaining")

    @qt_property(str, notify=changed)
    def totalAvailableText(self) -> str:
        return self._money(max(0.0, self.totalAvailable))

    @qt_property(str, notify=changed)
    def limitsText(self) -> str:
        concurrent = int(self._number("max_concurrent"))
        per_minute = int(self._number("max_rpm"))
        if concurrent <= 0:
            return ""
        return tr("Fino a {concurrent} richieste in parallelo · {rpm} al minuto",
                  concurrent=concurrent, rpm=per_minute)

    @qt_property(str, notify=changed)
    def chatFooterText(self) -> str:
        if not self.connected:
            return tr("Kira Cloud: non collegato")
        if self.paymentRequired:
            return tr("Kira Cloud è sospeso. Controlla lo stato del rinnovo nella Console.")
        if self.totalAvailable <= 0:
            return tr("{plan} · credito esaurito", plan=self.planName)
        return tr("{plan} · {amount} disponibili", plan=self.planName, amount=self.totalAvailableText)

    # ------------------------------------------------------------------ quota
    def _quota(self) -> Json:
        quota = self._status.get("quota")
        return quota if isinstance(quota, dict) and self.connected and self.planActive else {}

    def _part(self, key: str) -> Json:
        part = self._quota().get(key)
        return part if isinstance(part, dict) else {}

    @staticmethod
    def _share(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            return 0.0
        return max(0.0, min(100.0, float(value)))

    @qt_property(bool, notify=changed)
    def quotaActive(self) -> bool:
        """The service counts this account by quota: percentages instead of credit."""
        return bool(self._quota())

    @qt_property(float, notify=changed)
    def monthUsedPct(self) -> float:
        return self._share(self._part("month").get("used_pct"))

    @qt_property(float, notify=changed)
    def ecoUsedPct(self) -> float:
        return self._share(self._part("eco").get("used_pct"))

    @qt_property(bool, notify=changed)
    def monthExhausted(self) -> bool:
        return self.quotaActive and (self._part("month").get("exhausted") is True or self.monthUsedPct >= 100)

    @qt_property(bool, notify=changed)
    def ecoExhausted(self) -> bool:
        return self.quotaActive and (self._part("eco").get("exhausted") is True or self.ecoUsedPct >= 100)

    @qt_property(float, notify=changed)
    def warnAtPct(self) -> float:
        value = self._share(self._quota().get("warn_at_pct"))
        return value if value > 0 else 80.0

    @qt_property(bool, notify=changed)
    def monthWarn(self) -> bool:
        """At the warning threshold (80%) and not yet over."""
        return (self.quotaActive and not self.monthExhausted
                and (self._part("month").get("warn") is True or self.monthUsedPct >= self.warnAtPct))

    @qt_property(str, notify=changed)
    def ecoModel(self) -> str:
        model = self._part("eco").get("model")
        return model if isinstance(model, str) and model else ECO_MODEL

    @qt_property(int, notify=changed)
    def ecoNewChats(self) -> int:
        value = self._part("eco").get("daily_new_chat")
        return value if type(value) is int and value > 0 else 0

    @qt_property(int, notify=changed)
    def ecoOngoingChats(self) -> int:
        value = self._part("eco").get("daily_ongoing_chat")
        return value if type(value) is int and value > 0 else 0

    @staticmethod
    def _day(moment: str) -> str:
        """A day as the interface writes it, in the computer's time zone: "20 gennaio"."""
        try:
            parsed = datetime.fromisoformat(moment.replace("Z", "+00:00"))
        except ValueError:
            return ""
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        when = QDateTime.fromSecsSinceEpoch(int(parsed.timestamp())).toLocalTime()
        return str(locale().toString(when.date(), "d MMMM"))

    @qt_property(str, notify=changed)
    def renewsText(self) -> str:
        """When the month's quota renews: "20 gennaio"; "" when the service does not say."""
        return self._day(str(self._part("month").get("renews_at") or ""))

    @qt_property(str, notify=changed)
    def renewsAt(self) -> str:
        return str(self._part("month").get("renews_at") or "")

    @qt_property(bool, notify=changed)
    def protectionEnabled(self) -> bool:
        return self._part("protection").get("enabled") is True

    @qt_property(int, notify=changed)
    def protectionPct(self) -> int:
        return round(self._share(self._part("protection").get("daily_max_pct")))

    @qt_property(bool, notify=changed)
    def protectionTriggered(self) -> bool:
        return self.protectionEnabled and self._part("protection").get("triggered") is True

    @qt_property(bool, notify=changed)
    def ecoOverflowActive(self) -> bool:
        """The user agreed that Kira Eco goes on with the month's quota until it starts again."""
        until = str(self._status.get("eco_overflow_until") or "")
        return self.planActive and bool(until) and not _passed(until)

    def _preference(self, key: str) -> str:
        value = self.workspace._preferences.get(key)
        return value if isinstance(value, str) else ""

    @qt_property(bool, notify=changed)
    def warningDismissed(self) -> bool:
        """The 80% notice was closed for this month (until the quota renews)."""
        renews = self.renewsAt or "-"
        return self._preference("quota_warning_dismissed") == renews

    @qt_property(bool, notify=changed)
    def ecoWaitChosen(self) -> bool:
        """«Aspetto domani»: today's Kira Eco is over and the user waits for it to start again."""
        until = self._preference("quota_eco_wait")
        return bool(until) and not _passed(until)

    @qt_property(int, notify=changed)
    def quotaRevision(self) -> int:
        """Changes with the account: bindings that ask ``noticeFor`` read it to follow the quota."""
        return self._generation

    @Slot(str, result=str)
    def noticeFor(self, model: str) -> str:
        """The quota's notice over the composer for a chat with ``model``, or "".

        ``warn`` (80% of the month), ``month`` (the month's quota is over), ``protection``
        (today's share of the month reached the protection), ``eco`` (today's Kira Eco is over
        and the month's quota is left: Kira asks), ``eco_month`` (both over).
        """
        if not self.quotaActive:
            return ""
        if model == self.ecoModel:
            if self.ecoExhausted and self.monthExhausted:
                return "eco_month"
            if self.ecoExhausted and not self.ecoOverflowActive:
                return "" if self.ecoWaitChosen else "eco"
            if not self.ecoExhausted:
                return ""
            # Going on with the month's quota: its own notices apply.
        if self.monthExhausted:
            return "month"
        if self.protectionTriggered:
            return "protection"
        if self.monthWarn and not self.warningDismissed:
            return "warn"
        return ""

    @Slot()
    def dismissWarning(self) -> None:
        """Close the 80% notice for this month: it comes back with the next month's quota."""
        self.workspace._save_preferences({"quota_warning_dismissed": self.renewsAt or "-"}, emit=False)
        self.changed.emit()

    @Slot()
    def waitForEco(self) -> None:
        """«Aspetto domani»: nothing is sent; the notice rests until Kira Eco starts again."""
        until = str(self._part("eco").get("resets_at") or "")
        if until:
            self.workspace._save_preferences({"quota_eco_wait": until}, emit=False)
        self.changed.emit()

    @Slot()
    def allowEcoOverflow(self) -> None:
        """«Continua con la quota del mese»: Kira Eco requests use the month's quota until it starts again."""
        self._run("eco_overflow")

    @Slot()
    def useEco(self) -> None:
        """Move this chat to Kira Eco."""
        if self.workspace.backend == BACKEND:
            self.workspace.setModel(self.ecoModel)

    @Slot()
    def useKiraLocal(self) -> None:
        """Move to Kira Local, which works on this computer; turned on first when it is off."""
        self.workspace.turn_on_then("kira_local", lambda: self.workspace.setBackend("kira_local"))

    @Slot("QVariantMap")
    def noteRefusal(self, outcome: Json) -> None:
        """Show a payment or quota refusal immediately, before the account is read again."""
        code = outcome.get("error_code") if isinstance(outcome, dict) else None
        if code == "payment_required" and self.connected:
            self._status = {**self._status, "payment_required": True, "plan_active": False,
                            "quota": None, "eco_overflow_until": ""}
            self.changed.emit()
            return
        if code not in QUOTA_ERRORS or not self.quotaActive:
            return
        quota = {key: dict(value) if isinstance(value, dict) else value for key, value in self._quota().items()}
        month, eco, protection = quota.setdefault("month", {}), quota.setdefault("eco", {}), quota.setdefault("protection", {})
        if code == "quota_exhausted":
            month.update(exhausted=True, used_pct=100.0)
            if isinstance(outcome.get("renews_at"), str):
                month["renews_at"] = outcome["renews_at"]
        elif code == "eco_daily_exhausted":
            eco.update(exhausted=True, used_pct=100.0)
            if isinstance(outcome.get("resets_at"), str):
                eco["resets_at"] = outcome["resets_at"]
            if outcome.get("month_available") is False:
                month.update(exhausted=True, used_pct=100.0)
            # Asked again: a choice to wait made earlier gives way to the question.
            if self._preference("quota_eco_wait"):
                self.workspace._save_preferences({"quota_eco_wait": ""}, emit=False)
        else:
            protection.update(enabled=True, triggered=True)
        self._status = {**self._status, "quota": quota}
        self.changed.emit()

    @Slot("QVariantMap")
    def observeUsage(self, usage: Json) -> None:
        """Follow the quota's totals a request reports, until the account is read again."""
        if not self.quotaActive or not isinstance(usage, dict):
            return
        quota = {key: dict(value) if isinstance(value, dict) else value for key, value in self._quota().items()}
        changed = False
        for field, part in (("quota_month_used_pct", "month"), ("quota_eco_used_pct", "eco")):
            value = usage.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100:
                quota.setdefault(part, {})["used_pct"] = round(float(value), 1)
                changed = True
        if changed:
            self._status = {**self._status, "quota": quota}
            self.changed.emit()

    @qt_property(bool, notify=changed)
    def browserLoginPending(self) -> bool:
        return bool(self._login_code)

    @qt_property(str, notify=changed)
    def browserLoginUrl(self) -> str:
        return self._login_url if self._login_code else ""

    @qt_property(bool, notify=changed)
    def browserOpenFailed(self) -> bool:
        return bool(self._login_code) and self._browser_open_failed

    def _clear_login(self) -> None:
        self._login_code = ""
        self._login_url = ""
        self._browser_open_failed = False

    # ------------------------------------------------------------------ actions
    @Slot()
    def clearMessages(self) -> None:
        if self._error or self._status_open_failed:
            self._error = ""
            self._status_open_failed = False
            self.changed.emit()

    @Slot()
    def retranslate(self) -> None:
        self.changed.emit()

    @Slot()
    def refresh(self) -> None:
        self._run("refresh")

    @Slot()
    def refreshSoon(self) -> None:
        if self.connected:
            self._refresh_timer.start()

    @Slot()
    def startBrowserLogin(self) -> None:
        """Sign in on the Kira site: the password is typed only in the browser.

        Signing in is the wish to use Kira Cloud: when it is off, it is turned on first.
        """
        self.workspace.turn_on_then(BACKEND, self._start_browser_login)

    def _start_browser_login(self) -> None:
        def started(result: Json) -> None:
            self._clear_login()
            code = str(result.get("code") or "")
            url = str(result.get("auth_url") or "")
            if code and url:
                self._login_code = code
                self._login_url = url if url.startswith(("https://", "http://")) else ""
                # If no browser opens, the link to copy is highlighted at once.
                self._browser_open_failed = not QDesktopServices.openUrl(QUrl(url))
                self._poll_timer.start()

        self._run("start_browser_login", apply_status=False, on_done=started)

    @Slot()
    def copyBrowserLoginUrl(self) -> None:
        if self.browserLoginUrl:
            self.workspace.copy(self.browserLoginUrl)

    @Slot()
    def cancelBrowserLogin(self) -> None:
        self._poll_timer.stop()
        self._clear_login()
        self.changed.emit()

    @Slot()
    def _poll_browser_login(self) -> None:
        if not self._login_code or not self.workspace.connected:
            self._poll_timer.stop()
            return

        def done(result: Json) -> None:
            state = str(result.get("poll_status") or "")
            if state == "pending" or not self._login_code:
                return
            self._poll_timer.stop()
            self._clear_login()
            if state == "approved":
                self._status = dict(result)
                self._error = ""
            else:
                self._error = tr("Accesso dal browser scaduto. Riprova.")
            self.changed.emit()
            self.workspace.changed.emit()
            if state == "approved":
                # The workspace must invalidate the previous account's requests first.
                self.workspace.discover(BACKEND)
                self.workspace.accountUsage.refresh()

        self.workspace.client.request(
            "backend.account", {"backend": BACKEND, "action": "poll_browser_login", "code": self._login_code},
            done, lambda _error: None)

    @Slot(str)
    def connectWithToken(self, token: str) -> None:
        """Connect with a token from the Console; like signing in, it turns Kira Cloud on first."""
        self.cancelBrowserLogin()
        value = token.strip()
        self.workspace.turn_on_then(
            BACKEND, lambda: self._run("connect_token", {"token": value}, refresh_models=True))

    @Slot()
    def logout(self) -> None:
        self.cancelBrowserLogin()
        self._run("logout", refresh_models=True)

    @qt_property(bool, notify=changed)
    def statusOpening(self) -> bool:
        return self._status_opening

    @qt_property(str, notify=changed)
    def statusLinkError(self) -> str:
        if not self._status_open_failed:
            return ""
        return tr("Il browser non si è aperto. Controlla lo stato di Kira Cloud su {url}",
                  url=status_url(current_language()))

    @Slot()
    def openStatus(self) -> None:
        """Open the public status page only on request, even without a session."""
        if self._status_opening:
            return
        self._status_opening = True
        self.changed.emit()

        def opened(result: BrowserOpenResult) -> None:
            self._status_opening = False
            self._status_open_failed = not result.opened
            self.changed.emit()

        self.workspace.browser.open(status_url(current_language()), opened)

    @Slot()
    def openConsole(self) -> None:
        """Open the web Console through a short-lived, single-use link."""
        if not self.workspace.connected:
            return

        def done(result: Json) -> None:
            url = str(result.get("url") or "")
            if url:
                QDesktopServices.openUrl(QUrl(url))

        def failed(error: Json) -> None:
            self._error = str(error.get("message", tr("Operazione non riuscita.")))
            self.changed.emit()

        self.workspace.client.request("backend.account", {"backend": BACKEND, "action": "console_link"}, done, failed)

    @Slot()
    def close(self) -> None:
        self._generation += 1
        self._poll_timer.stop()
        self._refresh_timer.stop()
        self._clear_login()
        self._busy = False
        self.changed.emit()

    def _run(self, action: str, params: Json | None = None, *, refresh_models: bool = False,
             apply_status: bool = True, on_done=None) -> None:
        if not self.workspace.connected:
            return
        self._generation += 1
        generation = self._generation
        self._busy = True
        self._error = ""
        self.changed.emit()

        def done(result: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            if isinstance(result, dict):
                if apply_status:
                    self._status = dict(result)
                if on_done is not None:
                    on_done(result)
            self.changed.emit()
            self.workspace.changed.emit()
            if refresh_models:
                if self.connected:
                    self.workspace.discover(BACKEND)
                self.workspace.accountUsage.refresh()

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            self._error = str(error.get("message", tr("Operazione non riuscita.")))
            self.changed.emit()
            self.workspace.changed.emit()

        self.workspace.client.request("backend.account", {"backend": BACKEND, "action": action, **(params or {})},
                                      done, failed)
