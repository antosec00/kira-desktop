"""Bounded presentation of the reasoning text a provider shows its users, never hidden state."""

import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from kira.domain.contracts import TERMINAL_STATES
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
MAX_SUMMARY_BYTES = 65_536
MAX_SUMMARY_ITEMS = 64
MAX_SUMMARY_RUNS = 60
PROVIDERS = frozenset({"openai_chatgpt", "openai_api", "codex", "ollama", "deepseek_account", "deepseek_web", "google_cloud", "openrouter", "kira_cloud", "openai_compatible", "claude_api", "kira_local"})
SUMMARY_EVENTS = {"reasoning.summary.delta", "reasoning.summary.completed", "reasoning.summary.status"}
_STEP_HEADING_RE = re.compile(r"(?:^|\n)\s*(?:\*\*([^\*\n]{3,80})\*\*|#{1,3}\s+([^\n]{3,80}))")


def _extract_thought_metadata(items: list[Json], text: str) -> tuple[str, int, str]:
    """Extract the latest thought step title, step count, and a clean live preview."""
    if not text:
        return "", 0, ""
    matches = _STEP_HEADING_RE.findall(text)
    step_title = ""
    if matches:
        last_bold, last_hash = matches[-1]
        raw_title = (last_bold or last_hash).strip().rstrip(":")
        step_title = raw_title[:72] + ("…" if len(raw_title) > 72 else "")
    non_empty_items = sum(1 for item in items if item.get("content"))
    step_count = max(non_empty_items, len(matches))
    tail = text[-600:]
    cleaned = re.sub(r"\*\*([^\*\n]+)\*\*", r"\1", tail)
    cleaned = re.sub(r"(?:^|\n)\s*#{1,3}\s+", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    return step_title, step_count, cleaned[-400:]


def provider_label(provider: str) -> str:
    """The provider name used by the rest of the interface, in the current language."""
    return {"openai_chatgpt": tr("OpenAI diretto · ChatGPT"), "openai_api": "OpenAI API", "codex": "Codex", "ollama": "Ollama",
            "deepseek_account": tr("DeepSeek Account"),
            "deepseek_web": tr("DeepSeek Web · sperimentale"),
            "google_cloud": tr("Google Cloud · Vertex AI"),
            "openrouter": tr("OpenRouter"),
            "openai_compatible": tr("Endpoint compatibile OpenAI"),
            "claude_api": "Claude API",
            "kira_local": tr("Kira Local (anteprima)"),
        "kira_cloud": tr("Kira Cloud")}.get(provider, provider)


def bounded_text(value: str, limit: int) -> tuple[str, bool]:
    encoded = value.encode("utf-8", errors="replace")
    return encoded[:limit].decode("utf-8", errors="ignore"), len(encoded) > limit


def _item_bytes(item: Json) -> int:
    """The UTF-8 size of a summary item's text, kept with it once measured."""
    size = item.get("bytes")
    if not isinstance(size, int):
        size = item["bytes"] = len(item["content"].encode("utf-8", errors="replace"))
    return size


class ReasoningController(QObject):
    """Separate notification stream keeps summary deltas out of transcript/layout work."""

    changed = Signal()

    def __init__(self, workspace: "Workspace"):
        super().__init__(workspace)
        self.workspace = workspace
        self._runs: dict[str, Json] = {}
        self._selected = ""
        self._revision = 0
        self._identity: tuple[str, str, str] = ("", "", "")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.changed.emit)
        self.changed.connect(self._bump_revision)
        workspace.changed.connect(self.sync)

    def reset(self) -> None:
        self._timer.stop()
        self._runs.clear()
        self._selected = ""
        self._identity = ("", "", "")
        self.changed.emit()

    @Slot()
    def sync(self) -> None:
        run = self.workspace._selected_activity_run()
        identity = (self.workspace.sessionId, str(run.get("id", "")), str(run.get("state", "")))
        if identity != self._identity:
            if identity[:2] != self._identity[:2]:
                self._selected = ""
            self._identity = identity
            self.changed.emit()

    def receive(self, run_id: str, kind: str, payload: Json) -> None:
        if (kind not in SUMMARY_EVENTS or payload.get("source") != "provider_summary"
                or not isinstance(payload.get("provider"), str)
                or payload["provider"] not in PROVIDERS):
            return
        run = self.workspace._runs.get(run_id, {})
        if not self.workspace._is_selected_run(run) or run.get("team_id"):
            return
        provider = payload["provider"]
        entry = self._runs.get(run_id)
        if entry is not None and entry["provider"] != provider:
            return
        if kind == "reasoning.summary.status":
            status = payload.get("status")
            if status not in ("requested", "unavailable", "unsupported"):
                return
            if entry is None:
                entry = {"provider": provider, "items": {}, "status": status, "truncated": False}
            entry["status"] = status
            if payload.get("reason") in ("summary_item_limit", "summary_byte_limit", "summary_event_limit"):
                entry["truncated"] = True
        else:
            item_id, content = payload.get("item_id"), payload.get("content")
            if not isinstance(item_id, str) or not 1 <= len(item_id) <= 256 or not isinstance(content, str):
                return
            if entry is None:
                entry = {"provider": provider, "items": {}, "status": "requested", "truncated": False}
            items: dict[str, Json] = entry["items"]
            if item_id not in items and len(items) >= MAX_SUMMARY_ITEMS:
                entry["truncated"] = True
            else:
                item = items.setdefault(item_id, {"content": "", "complete": False, "closed": False})
                # A completed source item is immutable against delayed delta replay.
                if kind == "reasoning.summary.delta" and item["closed"]:
                    return
                limit = max(0, MAX_SUMMARY_BYTES - sum(_item_bytes(row) for key, row in items.items()
                                                       if key != item_id))
                text = clipped = None
                if kind.endswith(".delta"):
                    # Thousands of deltas: only the new text is measured while it fits.
                    try:
                        added = len(content.encode("utf-8"))
                    except UnicodeEncodeError:
                        added = -1
                    if 0 <= added and _item_bytes(item) + added <= limit:
                        text, clipped, size = item["content"] + content, False, _item_bytes(item) + added
                if text is None:
                    proposed = item["content"] + content if kind.endswith(".delta") else content
                    text, clipped = bounded_text(proposed, limit)
                    size = len(text.encode("utf-8", errors="replace"))
                item.update(content=text, closed=kind.endswith(".completed"), bytes=size,
                            complete=kind.endswith(".completed") and payload.get("complete") is True)
                entry["truncated"] = entry["truncated"] or clipped or payload.get("truncated") is True
        self._runs[run_id] = entry
        while len(self._runs) > MAX_SUMMARY_RUNS:
            self._runs.pop(next(iter(self._runs)))
        if not self._timer.isActive():
            self._timer.start()

    def _run_ids(self) -> list[str]:
        return sorted((run_id for run_id in self._runs
                       if self.workspace._is_selected_run(self.workspace._runs.get(run_id, {}))),
                      key=lambda run_id: (str(self.workspace._runs[run_id].get("created_at", "")), run_id), reverse=True)

    @qt_property("QVariantList", notify=changed)
    def history(self) -> list[Json]:
        result = []
        for run_id in self._run_ids():
            run = self.workspace._runs[run_id]
            prompt = " ".join(str(run.get("prompt", "")).split())[:100]
            result.append({"id": run_id, "label": tr("Esecuzione {id}", id=run_id[:8]) + (" · " + prompt if prompt else "")})
        return result

    @qt_property("QVariantMap", notify=changed)
    def current(self) -> Json:
        # Never show the prior run as if it belonged to a newly started request.
        latest = self.workspace._selected_activity_run()
        if not latest:
            return {}
        run_id = self._selected or str(latest.get("id", ""))
        if run_id not in self._runs:
            return {"runId": run_id, "available": False}
        return self._present(run_id, str(latest.get("id", "")))

    @qt_property(int, notify=changed)
    def revision(self) -> int:
        """Bindings that call summaryFor() read this to update with the stream."""
        return self._revision

    @Slot()
    def _bump_revision(self) -> None:
        self._revision += 1

    @Slot(str, result="QVariantMap")
    def summaryFor(self, run_id: str) -> Json:
        """The summary of one run of the visible chat, shown inside Kira's reply to it."""
        if not run_id or run_id not in self._runs:
            return {"runId": run_id, "available": False}
        latest = self.workspace._selected_activity_run()
        return self._present(run_id, str(latest.get("id", run_id)))

    def _present(self, run_id: str, latest_id: str) -> Json:
        entry = self._runs[run_id]
        run = self.workspace._runs.get(run_id, {})
        if not self.workspace._is_selected_run(run):
            return {}
        items = list(entry["items"].values())
        text, display_clipped = bounded_text("\n\n".join(
            item["content"] for item in items if item["content"]), MAX_SUMMARY_BYTES)
        terminal = run.get("state") in TERMINAL_STATES
        partial = bool(items and any(not item["complete"] for item in items))
        status = (tr("Riepilogo parziale") if partial and terminal else tr("In aggiornamento") if partial
                  else tr("Ricevuto dal provider") if text else tr("Il provider non ha fornito un riepilogo")
                  if terminal or entry["status"] == "unavailable" else tr("Riepilogo non supportato dal provider")
                  if entry["status"] == "unsupported" else tr("In attesa del riepilogo del provider"))
        step_title, step_count, preview = _extract_thought_metadata(items, text)
        return {"available": True, "runId": run_id, "text": text, "status": status,
                "provider": provider_label(entry["provider"]), "partial": partial,
                "truncated": entry["truncated"] or display_clipped, "historical": run_id != latest_id,
                "terminal": terminal,
                "stepTitle": step_title, "stepCount": step_count, "preview": preview}

    @Slot(str)
    def selectRun(self, run_id: str) -> None:
        if run_id in self._run_ids() or not run_id:
            self._selected = run_id
            self.changed.emit()
