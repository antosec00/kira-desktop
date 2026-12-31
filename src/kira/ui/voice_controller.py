"""The «Voce» bar of the composer, shown when the chat's model is a voice model.

The bar offers only the controls the catalog declares for the selected model, keeps the
choices made for each model, estimates the cost of the message before it is sent and asks
for a confirmation above a threshold. The choices travel to the service as the chat's
``voice`` setting; the message text is the text that is read aloud.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from kira.domain import voice
from kira.ui.i18n import current_language
from kira.ui.presentation import tr
from kira.ui.metrics import count, decimal, share_text
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
LANGUAGE_NAMES = {
    "auto": "Automatica", "multi": "Multilingue", "it": "Italiano", "en": "Inglese", "de": "Tedesco",
    "fr": "Francese", "es": "Spagnolo", "pt": "Portoghese", "nl": "Olandese", "pl": "Polacco",
    "ru": "Russo", "zh": "Cinese", "ja": "Giapponese", "ko": "Coreano", "ar": "Arabo", "hi": "Hindi",
    "tr": "Turco", "sv": "Svedese", "da": "Danese", "fi": "Finlandese", "nb": "Norvegese",
    "cs": "Ceco", "ro": "Rumeno", "hu": "Ungherese", "el": "Greco", "uk": "Ucraino",
}
#: Pause in typing after which the service is asked for its estimate (it holds and charges nothing).
ESTIMATE_DELAY_MS = 700
MAX_REMOTE_ESTIMATES = 64
ESTIMATE_WAIT_S = 20.0
GENDER_NAMES = {"female": "femminile", "male": "maschile", "neutral": "neutra"}
CATEGORY_NAMES = {"emotion": "Emozioni", "delivery": "Modo di dire", "sound": "Suoni", "pause": "Pause",
                  "other": "Altro"}


def language_name(code: str) -> str:
    base = code.split("-", 1)[0].lower()
    name = LANGUAGE_NAMES.get(code) or LANGUAGE_NAMES.get(base)
    if name:
        label = tr(name)
        return label if code == base or code in LANGUAGE_NAMES else f"{label} ({code})"
    return code


def duration_label(seconds: float) -> str:
    seconds = max(0, round(seconds))
    if seconds < 60:
        return tr("{seconds} s", seconds=seconds)
    minutes, rest = divmod(seconds, 60)
    return tr("{minutes} min {seconds} s", minutes=minutes, seconds=rest) if rest else tr(
        "{minutes} min", minutes=minutes)


class VoiceController(QObject):
    changed = Signal()
    #: Asks the interface to confirm an expensive message: the text says what it will cost.
    confirmationRequested = Signal(str)

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        #: The choices made for each voice model during this run of the app.
        self._choices: dict[tuple[str, str], Json] = {}
        self._voice_filter = ""
        self._seen_sessions: set[tuple[str, str, str]] = set()
        self._confirmed: tuple[str, str, str] | None = None
        self._pending: tuple[str, str] | None = None
        #: The service's own estimates (estimate_only), by model, text and choices.
        self._remote: dict[str, Json] = {}
        self._wanted: tuple[str, str, str] | None = None
        self._asking = ""
        self._asked_at = 0.0
        self._estimate_error = ""
        self._failed_at: dict[str, float] = {}
        self._estimate_timer = QTimer(self)
        self._estimate_timer.setSingleShot(True)
        self._estimate_timer.setInterval(ESTIMATE_DELAY_MS)
        self._estimate_timer.timeout.connect(self._ask_service)
        workspace.changed.connect(self.changed)

    # ------------------------------------------------------------------ the selected model
    def _row(self) -> Json:
        if self.workspace.backend not in {"kira_cloud", "openai_api"}:
            return {}
        model = self.workspace.selectedModel
        row = next((item for item in self.workspace.models if item.get("id") == model), {})
        capabilities = row.get("capabilities")
        if not isinstance(capabilities, dict) or capabilities.get("audio_generation") is not True:
            return {}
        return row if isinstance(row.get("audio"), dict) else {}

    def spec(self) -> Json:
        row = self._row()
        return row.get("audio") or {} if row else {}

    def options(self) -> Json:
        """The choices for the selected voice model; a chat opened with saved choices brings them back."""
        model = self.workspace.selectedModel
        session = getattr(self.workspace, "_session", {}) or {}
        key = (self.workspace.backend, model)
        identity = str(session.get("id") or "")
        if identity and (*key, identity) not in self._seen_sessions:
            self._seen_sessions.add((*key, identity))
            saved = (session.get("settings") or {}).get("voice")
            restored = voice.options_for(model, saved)
            if restored:
                self._choices[key] = restored
        return dict(self._choices.get(key, {}))

    def saved_setting(self) -> Json:
        """The chat setting that carries the choices to the service (with the model they belong to)."""
        return {"model": self.workspace.selectedModel, **self.options()} if self._row() else {}

    def _set(self, key: str, value: Any) -> None:
        model = self.workspace.selectedModel
        if not model:
            return
        choices = self.options()
        if choices.get(key) == value:
            return
        choices[key] = value
        self._choices[self.workspace.backend, model] = choices
        self._confirmed = None
        self.changed.emit()

    # ------------------------------------------------------------------ properties
    @qt_property(bool, notify=changed)
    def active(self) -> bool:
        return bool(self._row())

    @qt_property(str, notify=changed)
    def modelName(self) -> str:
        row = self._row()
        return str(row.get("name") or row.get("id") or "") if row else ""

    @qt_property(bool, notify=changed)
    def showVoice(self) -> bool:
        return bool(self.spec().get("show_voice"))

    def _voice_label(self, item: Json) -> str:
        parts = [str(item.get("name") or item.get("id"))]
        lang = str(item.get("lang") or "")
        if lang:
            parts.append(language_name(lang))
        gender = GENDER_NAMES.get(str(item.get("gender") or ""))
        if gender:
            parts.append(tr(gender))
        traits = item.get("traits") or {}
        trait = traits.get(current_language()) or traits.get("en") or traits.get("it") if isinstance(traits, dict) else ""
        if trait:
            parts.append(str(trait))
        return " · ".join(parts)

    @qt_property("QVariantList", notify=changed)
    def voiceFilters(self) -> list[Json]:
        """Languages to narrow a long list of voices; empty when every voice speaks every language."""
        languages: list[str] = []
        for item in self.spec().get("voices") or []:
            lang = str(item.get("lang") or "")
            if lang and lang != "multi" and lang not in languages:
                languages.append(lang)
        if len(languages) < 2:
            return []
        return [{"code": "", "label": tr("Tutte le lingue")},
                *({"code": code, "label": language_name(code)} for code in sorted(languages))]

    @qt_property(str, notify=changed)
    def voiceFilter(self) -> str:
        return self._voice_filter

    @Slot(str)
    def setVoiceFilter(self, code: str) -> None:
        if code != self._voice_filter:
            self._voice_filter = code[:12]
            self.changed.emit()

    @qt_property("QVariantList", notify=changed)
    def voices(self) -> list[Json]:
        selected = {self.selectedVoice, self.selectedVoiceB}
        rows = []
        for item in self.spec().get("voices") or []:
            lang = str(item.get("lang") or "")
            if self._voice_filter and lang not in {self._voice_filter, "multi"} and item["id"] not in selected:
                continue
            rows.append({"id": item["id"], "label": self._voice_label(item), "lang": lang})
        return rows

    def _default_voice(self) -> str:
        spec = self.spec()
        identities = [item["id"] for item in spec.get("voices") or []]
        defaults = spec.get("default_voice") or {}
        language = current_language()
        return defaults.get(language) or defaults.get("it") or defaults.get("en") or (identities[0] if identities else "")

    @qt_property(str, notify=changed)
    def selectedVoice(self) -> str:
        chosen = self.options().get("voice")
        identities = {item["id"] for item in self.spec().get("voices") or []}
        return chosen if isinstance(chosen, str) and chosen in identities else self._default_voice()

    @qt_property(str, notify=changed)
    def selectedVoiceB(self) -> str:
        chosen = self.options().get("voice_b")
        identities = [item["id"] for item in self.spec().get("voices") or []]
        first = self.selectedVoice
        if isinstance(chosen, str) and chosen in identities and chosen != first:
            return chosen
        return next((item for item in identities if item != first), "")

    @Slot(str)
    def setVoice(self, identity: str) -> None:
        self._set("voice", identity)

    @Slot(str)
    def setVoiceB(self, identity: str) -> None:
        self._set("voice_b", identity)

    @qt_property("QVariantList", notify=changed)
    def languages(self) -> list[Json]:
        codes = self.spec().get("languages") or []
        if not codes:
            return []
        rows = [{"code": "auto", "label": tr("Automatica")}]
        rows += [{"code": code, "label": language_name(code)} for code in codes if code != "auto"]
        return rows

    @qt_property(str, notify=changed)
    def language(self) -> str:
        chosen = self.options().get("language")
        return chosen if isinstance(chosen, str) and chosen in (self.spec().get("languages") or []) else "auto"

    @Slot(str)
    def setLanguage(self, code: str) -> None:
        self._set("language", code)

    @qt_property(bool, notify=changed)
    def speedAvailable(self) -> bool:
        return isinstance(self.spec().get("speed"), dict)

    @qt_property(float, notify=changed)
    def speedMin(self) -> float:
        return float((self.spec().get("speed") or {}).get("min") or 1.0)

    @qt_property(float, notify=changed)
    def speedMax(self) -> float:
        return float((self.spec().get("speed") or {}).get("max") or 1.0)

    @qt_property(float, notify=changed)
    def speed(self) -> float:
        chosen = self.options().get("speed")
        if not self.speedAvailable or not isinstance(chosen, (int, float)) or isinstance(chosen, bool):
            return 1.0
        return min(self.speedMax, max(self.speedMin, float(chosen)))

    @Slot(float)
    def setSpeed(self, value: float) -> None:
        self._set("speed", round(float(value), 2))

    @qt_property(str, notify=changed)
    def speedLabel(self) -> str:
        return "× " + decimal(self.speed, 2)

    @qt_property(int, notify=changed)
    def instructionsLimit(self) -> int:
        return int(self.spec().get("instructions") or 0)

    @qt_property(str, notify=changed)
    def instructions(self) -> str:
        chosen = self.options().get("instructions")
        return chosen if isinstance(chosen, str) else ""

    @Slot(str)
    def setInstructions(self, text: str) -> None:
        self._set("instructions", text[:2000])

    @qt_property(bool, notify=changed)
    def dialogueAvailable(self) -> bool:
        return isinstance(self.spec().get("dialogue"), dict)

    @qt_property(bool, notify=changed)
    def dialogue(self) -> bool:
        return self.dialogueAvailable and self.options().get("dialogue") is True

    @Slot(bool)
    def setDialogue(self, enabled: bool) -> None:
        self._set("dialogue", bool(enabled))

    @qt_property("QVariantList", notify=changed)
    def tagGroups(self) -> list[Json]:
        """The expression tags of the model by category, each with the literal text to insert."""
        tags = self.spec().get("tags") or {}
        language = current_language()
        groups: dict[str, list[Json]] = {}
        for item in tags.get("items") or []:
            labels = item.get("labels") or {}
            label = labels.get(language) or labels.get("it") or labels.get("en") or item.get("insert") or item.get("open")
            entry = {"label": str(label), "insert": str(item.get("insert") or ""),
                     "open": str(item.get("open") or ""), "close": str(item.get("close") or "")}
            entry["sample"] = entry["insert"] or entry["open"] + "…" + entry["close"]
            groups.setdefault(str(item.get("category") or "other"), []).append(entry)
        free = tags.get("free")
        if isinstance(free, dict):
            # The model also takes directions in its own words, between these marks.
            groups.setdefault("other", []).insert(0, {
                "label": tr("Indicazione libera"), "insert": "", "open": free["open"] + tr("indicazione") + free["close"] + " ",
                "close": "", "sample": free["open"] + "…" + free["close"]})
        return [{"category": key, "label": tr(CATEGORY_NAMES[key]), "items": groups[key]}
                for key in voice.TAG_CATEGORIES if key in groups]

    @qt_property(bool, notify=changed)
    def tagsAvailable(self) -> bool:
        return bool(self.spec().get("tags"))

    @qt_property(str, notify=changed)
    def tagsNote(self) -> str:
        tags = self.spec().get("tags") or {}
        note = tags.get("note") or {}
        text = note.get(current_language()) or note.get("it") or note.get("en") or ""
        marks = tags.get("free") if isinstance(tags.get("free"), dict) else None
        free = tr("Puoi anche scrivere indicazioni con parole tue tra {open} e {close}.",
                  open=marks["open"], close=marks["close"]) if marks else ""
        return " ".join(part for part in (str(text), free) if part)

    @qt_property(bool, notify=changed)
    def premium(self) -> bool:
        return self._row().get("premium") is True

    @qt_property(str, notify=changed)
    def pricingNotice(self) -> str:
        if self.workspace.backend == "openai_api" and self.active:
            return tr("OpenAI API · costo non disponibile")
        notice = self._row().get("pricing_notice") or {}
        return str(notice.get(current_language()) or notice.get("it") or notice.get("en") or "")

    @qt_property(bool, notify=changed)
    def freeLane(self) -> bool:
        return bool(self.spec().get("free_lane"))

    @qt_property(bool, notify=changed)
    def promptMode(self) -> bool:
        """The text describes the sound to make instead of being read aloud."""
        return bool(self.spec().get("prompt_mode"))

    @qt_property(str, notify=changed)
    def description(self) -> str:
        row = self._row()
        return str(row.get("description") or "") if row else ""

    # ------------------------------------------------------------------ estimate and checks
    def _currency(self) -> tuple[str, str]:
        pricing = self._row().get("pricing") or {}
        return ("USD", "$") if pricing.get("currency") == "USD" else ("EUR", "€")

    def plan(self, text: str) -> Json:
        spec = self.spec()
        if not spec:
            return {}
        pricing = self._row().get("pricing") or {}
        prices = {"per_kchar": pricing.get("per_kchar") or 0.0, "per_second": pricing.get("per_second") or 0.0}
        lang = current_language() if current_language() in {"it", "en"} else "it"
        return voice.plan(spec, text.strip(), self.options(), lang=lang, prices=prices)

    def _key(self, text: str) -> str:
        return json.dumps([self.workspace.selectedModel, text.strip(), sorted(self.options().items())],
                          ensure_ascii=False, default=str)

    def remote(self, text: str) -> Json:
        """The service's estimate for exactly this text and these choices, if it has arrived."""
        return self._remote.get(self._key(text), {}) if self.workspace.backend == "kira_cloud" else {}

    @Slot()
    def _ask_service(self) -> None:
        wanted, self._wanted = self._wanted, None
        if self.workspace.backend != "kira_cloud" or not self.active:
            return
        if wanted and wanted[0] != self._key(wanted[2]):
            return
        if wanted is None or wanted[0] in self._remote or wanted[0] == self._asking or not self.workspace.connected:
            return
        if self._asking:
            # One estimate at a time: the latest text is asked once the previous answer is in.
            self._wanted = wanted
            self._estimate_timer.start()
            return
        key, model, text = wanted
        self._asking, self._asked_at = key, time.monotonic()

        def done(result: Json) -> None:
            if self._asking == key:
                self._asking = ""
            if isinstance(result, dict) and "cost_eur_est" in result:
                while len(self._remote) >= MAX_REMOTE_ESTIMATES:
                    self._remote.pop(next(iter(self._remote)))
                self._remote[key] = dict(result)
                self.changed.emit()

        def failed(error: Json) -> None:
            # The local estimate stays on screen; the service is asked again after the next change.
            if self._asking == key:
                self._asking = ""
            self._estimate_error = str(error.get("code") or "") if isinstance(error, dict) else ""
            self._failed_at = {item: when for item, when in self._failed_at.items()
                               if time.monotonic() - when < ESTIMATE_WAIT_S}
            self._failed_at[key] = time.monotonic()

        self.workspace.client.request("backend.account", {
            "backend": "kira_cloud", "action": "voice_estimate", "model": model, "text": text,
            "voice": self.saved_setting()}, done, failed)

    def _amount(self, planned: Json, remote: Json) -> float:
        if remote:
            usd = self._currency()[0] == "USD"
            if planned["upper_bound"]:
                # Charged by the seconds produced: what can be charged at most.
                return float(remote.get("max_cost_usd" if usd else "max_cost_eur") or 0.0)
            return float(remote.get("cost_usd_est" if usd else "cost_eur_est") or 0.0)
        return float(planned["estimate"])

    def _quota_share(self, seconds: float) -> float | None:
        """Counted by quota: about how much of the month this audio uses, from the catalog's
        estimate of hours of audio per month."""
        if not self.workspace.kiraCloudAccount.quotaActive:
            return None
        usage = self._row().get("usage_estimate")
        hours = usage.get("month_audio_hours") if isinstance(usage, dict) else None
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0 or seconds <= 0:
            return None
        return seconds / (hours * 3600.0) * 100.0

    def money(self, value: float) -> str:
        digits = 3 if value < 0.1 else 2
        return decimal(value, digits) + " " + self._currency()[1]

    def problem_text(self, planned: Json) -> str:
        problem = planned.get("problem")
        if problem == "too_long":
            return tr("Testo troppo lungo: {chars} caratteri, questo modello ne legge al massimo {limit} per "
                      "messaggio. Dividilo in messaggi più brevi.",
                      chars=count(planned["chars"]), limit=count(planned["limit"]))
        if problem == "dialogue_turns":
            return tr("Il dialogo ha più di {limit} battute: dividilo in più messaggi.", limit=planned["limit"])
        if problem == "dialogue_voices":
            return tr("Per il dialogo servono due voci diverse.")
        if problem == "instructions_too_long":
            return tr("Le indicazioni di stile superano i {limit} caratteri.", limit=planned["limit"])
        return ""

    @Slot(str, result="QVariantMap")
    def estimate(self, text: str) -> Json:
        """What the bar shows under the text: characters, cost, duration, and what blocks sending."""
        planned = self.plan(text)
        if not planned:
            return {}
        counter = tr("{chars} / {limit} caratteri", chars=count(planned["chars"]),
                     limit=count(self.spec()["max_input_chars"]))
        result: Json = {"counter": counter, "blocked": bool(planned["problem"]), "warning": self.problem_text(planned),
                        "confirm": bool(planned["confirm"]), "cost": "", "duration": ""}
        if planned["problem"] == "empty" or planned["body"] is None:
            return result
        if self.workspace.backend == "openai_api":
            result["confirm"] = False
            result["source"] = "local"
            return result
        key = self._key(text)
        remote = self._remote.get(key, {})
        if self._asking and time.monotonic() - self._asked_at > ESTIMATE_WAIT_S:
            self._asking = ""  # no answer came back: ask again
        recently_failed = time.monotonic() - self._failed_at.get(key, -ESTIMATE_WAIT_S) < ESTIMATE_WAIT_S
        if not remote and key != self._asking and not recently_failed and not (
                self._wanted and self._wanted[0] == key and self._estimate_timer.isActive()):
            # The local estimate shows at once; the service's own follows after a pause in typing
            # (a new text restarts the wait, the same text asked again does not).
            self._wanted = (key, self.workspace.selectedModel, text.strip())
            self._estimate_timer.start()
        value = self._amount(planned, remote)
        result["confirm"] = value > voice.CONFIRM_ABOVE
        result["source"] = "service" if remote else "local"
        if remote.get("over_request_cap"):
            result["warning"] = tr("Questo testo supera il tetto per singola richiesta della protezione del credito: "
                                   "accorcialo o dividilo in più messaggi.")
        seconds = float(remote.get("seconds_est") or 0.0) or planned["seconds"]
        share = self._quota_share(seconds)
        if self.workspace.kiraCloudAccount.quotaActive:
            # Counted by quota: a share of the month, never an amount.
            if share is None:
                result["cost"] = ""
            elif planned["upper_bound"]:
                result["cost"] = tr("fino a {share} della quota", share=share_text(share))
            else:
                result["cost"] = tr("circa {share} della quota", share=share_text(share))
        else:
            amount = self.money(value)
            if planned["upper_bound"]:
                result["cost"] = tr("fino a {amount}", amount=amount)
            elif planned["approximate"]:
                result["cost"] = tr("circa {amount}", amount=amount)
            else:
                result["cost"] = amount
        if self.freeLane and planned["estimate"] > 0 and result["cost"]:
            result["cost"] += " · " + tr("gratis quando disponibile")
        result["duration"] = tr("circa {duration}", duration=duration_label(seconds))
        return result

    def check_send(self, prompt: str, mode: str) -> bool:
        """True when the message may go: within the model's limits, and confirmed if expensive."""
        if not self.active:
            return True
        planned = self.plan(prompt)
        if planned.get("problem") == "empty":
            self.workspace._problem(tr("Scrivi il testo da leggere ad alta voce."))
            return False
        if planned.get("problem"):
            self.workspace._problem(self.problem_text(planned))
            return False
        if self.workspace.backend == "openai_api":
            return True
        key = (prompt, self.workspace.selectedModel, repr(sorted(self.options().items())))
        # The service's estimate decides when it has arrived; the app's own otherwise.
        value = self._amount(planned, self.remote(prompt))
        if value > voice.CONFIRM_ABOVE and self._confirmed != key:
            self._pending = (prompt, mode)
            remote = self.remote(prompt)
            share = self._quota_share(float(remote.get("seconds_est") or 0.0) or planned["seconds"])
            if self.workspace.kiraCloudAccount.quotaActive:
                # Counted by quota: a share of the month, never an amount, even without an estimate.
                self.confirmationRequested.emit(
                    tr("Questo audio è lungo e userà una parte della quota del mese. Vuoi inviarlo?") if share is None
                    else tr("Questo audio userà fino a {share} della quota del mese. Vuoi inviarlo?", share=share_text(share))
                    if planned["upper_bound"]
                    else tr("Questo audio userà circa {share} della quota del mese. Vuoi inviarlo?",
                            share=share_text(share)))
                return False
            amount = self.money(value)
            self.confirmationRequested.emit(
                tr("Questo audio costerà fino a {amount}. Vuoi inviarlo?", amount=amount) if planned["upper_bound"]
                else tr("Questo audio costerà circa {amount}. Vuoi inviarlo?", amount=amount))
            return False
        return True

    def started(self) -> None:
        """The message was accepted: the next one is confirmed on its own."""
        self._confirmed = None

    @Slot()
    def confirmSend(self) -> None:
        pending, self._pending = self._pending, None
        if pending is None or self.workspace.backend != "kira_cloud":
            return
        prompt, mode = pending
        self._confirmed = (prompt, self.workspace.selectedModel, repr(sorted(self.options().items())))
        self.workspace.sendMode(prompt, mode)

    @Slot()
    def cancelSend(self) -> None:
        self._pending = None
