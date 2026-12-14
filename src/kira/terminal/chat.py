"""A chat's turns as terminal blocks: what goes into the history, what stays live.

The service's events of a turn (``run``) become blocks in order. Finished blocks are
*committed*: printed once into the terminal's own history, where they can be read
again and copied. The block still at work stays *live* above the composer.

- Kira's words are committed paragraph by paragraph while they arrive.
- The tools of a turn share one receipt box, as in the window. Kira's sentences between
  two tools become headings inside the box. The box is committed when the turn ends;
  the answer after the last tool follows it.
- The reasoning summary shows in the status line and leaves one line in the history.
- An approval stays live until it is decided.
"""

from __future__ import annotations

import re
import difflib
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rich.console import Group, RenderableType
from rich.text import Text

from kira.domain.contracts import TERMINAL_STATES
from kira.terminal import render as rd
from kira.terminal.texts import backend_label
from kira.ui.local_runs import is_progress as local_progress_event, progress_text as local_progress_text
from kira.ui.notices import is_retry, retry_text, routine_notice
from kira.ui.text import tr
from kira.ui.receipts import Receipts

Json = dict[str, Any]
SUMMARY_EVENTS = {"reasoning.summary.delta", "reasoning.summary.completed", "reasoning.summary.status"}
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_STEP_HEADING = re.compile(r"(?:^|\n)\s*(?:\*\*([^\*\n]{3,80})\*\*|#{1,3}\s+([^\n]{3,80}))")
#: Lines of a replayed request shown in the history (a long request with attached context).
USER_LINES = 24
#: Steps of an open receipt box shown live; the committed box has them all.
LIVE_STEPS = 8


def split_markdown(text: str) -> int:
    """How much of ``text`` is made of finished blocks: the end of the last blank line
    outside a code block. 0 when nothing can be committed yet."""
    position = 0
    finished = 0
    fenced = False
    for line in text.splitlines(keepends=True):
        position += len(line)
        if not line.endswith("\n"):
            break
        if _FENCE.match(line):
            fenced = not fenced
            if not fenced:
                finished = position
            continue
        if not fenced and not line.strip():
            finished = position
    return finished


def file_diff(before: str, after: str) -> str:
    """The lines that changed in a file Kira wrote, in the unified format without file headers."""
    lines = difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=1)
    return "\n".join(line for line in lines if not line.startswith(("---", "+++")))


def open_command(path: str) -> str:
    """How to open a saved file from this terminal."""
    quoted = shlex.quote(path) if sys.platform != "win32" else f'"{path}"'
    if sys.platform == "win32":
        return f"start \"\" {quoted}"
    if sys.platform == "darwin":
        return f"open {quoted}"
    return f"xdg-open {quoted}"


@dataclass
class Step:
    tool_id: str
    name: str
    status: str = "in esecuzione"
    evidence: Json = field(default_factory=dict)
    arguments: Json = field(default_factory=dict)
    result: Json | None = None
    diff: str = ""

    def target(self, root: str = "") -> str:
        """What the step worked on; a path inside the project is shown from the project's folder."""
        target = str(self.receipt().get("receiptTarget") or "")
        base = root.rstrip("/\\")
        if base and target.startswith(base + ("\\" if sys.platform == "win32" else "/")):
            target = target[len(base) + 1:]
        return target

    def receipt(self) -> Json:
        return Receipts._receipt_fields({"kind": "tool", "title": self.name, "status": self.status,
                                         "_receiptEvidence": self.evidence})


@dataclass
class Note:
    """Kira's words inside a receipt box (between two tools) or a notice there."""

    text: str
    level: str = "text"


class Turn:
    """One run of the chat, from the request to its end."""

    def __init__(self, run: Json, renderer: rd.Renderer, commit: Callable[[RenderableType], None], *,
                 own_prompt: str = "", replay: bool = False):
        self.run = dict(run)
        self.id = str(run.get("id", ""))
        self.renderer = renderer
        self.commit = commit
        self.own_prompt = own_prompt
        self.replay = replay
        self.state = str(run.get("state", "running"))
        self.cursor = 0
        self.pending: dict[int, Json] = {}
        self.user_shown = False
        # Kira's words: item id -> accumulated text and how much of it is committed.
        self.texts: dict[str, Json] = {}
        self.text_order: list[str] = []
        self.steps: list[Step] = []
        self.box_items: list[Step | Note] = []
        self.box_open = False
        self.reasoning: Json = {}
        self.approval: Json = {}
        self.question: Json = {}
        self.progress = ""
        #: The progress line is a provider retrying its connection (see _notice).
        self.retrying = False
        self.final_text = ""
        self.attachments: list[Json] = []
        self.usage: Json = {}
        #: Files read during the turn, so that a later write shows what changed.
        self.read_contents: dict[str, str] = {}
        #: The project's folder: paths inside it are shown relative to it.
        self.root = ""
        self.ended = self.state in TERMINAL_STATES

    # -- events -------------------------------------------------------------------------
    def receive(self, event: Json) -> bool:
        """Apply an event in order; False when an earlier event is still missing."""
        seq = event.get("seq")
        if not isinstance(seq, int) or seq <= self.cursor:
            return True
        self.pending[seq] = event
        while self.cursor + 1 in self.pending:
            self.cursor += 1
            self._apply(self.pending.pop(self.cursor))
        return not self.pending

    def _apply(self, event: Json) -> None:
        kind = str(event.get("type", ""))
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        assert isinstance(payload, dict)
        if self.retrying and not (kind == "backend.notice" and is_retry(payload)) and kind != "usage":
            # The turn goes on (or ends): the retry line goes away.
            self.retrying = False
            self.progress = ""
        if kind in SUMMARY_EVENTS:
            self._reasoning(kind, payload)
        elif kind == "message.user":
            self._user(payload)
        elif kind == "message.delta":
            self.progress = ""
            self._text(str(payload.get("item_id") or ""), str(payload.get("content", "")), done=False)
        elif kind == "message.completed":
            self.progress = ""
            content = payload.get("content")
            produced = payload.get("attachments")
            if isinstance(produced, list):
                self.attachments.extend(item for item in produced[:4] if isinstance(item, dict))
            self._text(str(payload.get("item_id") or ""), content if isinstance(content, str) else None,
                       done=True)
        elif kind == "tool.started":
            self._tool_started(payload)
        elif kind == "tool.completed":
            self._tool_completed(payload)
        elif kind == "tool.progress":
            step = self._step(str(payload.get("tool_id", "")))
            if step is not None and payload.get("phase") == "waiting_for_browser_control":
                step.status = "in attesa del browser"
        elif kind == "approval.requested":
            self.approval = dict(payload)
        elif kind == "input.requested":
            self.question = dict(payload)
        elif kind in {"input.answered", "input.closed", "input.delivered"}:
            if str(payload.get("request_id", "")) == str(self.question.get("request_id", "")):
                self.question = {}
        elif kind == "run.state":
            self._state(payload)
        elif kind == "usage":
            self.usage = dict(payload)
        elif kind == "backend.notice":
            self._notice(payload)
        elif kind.startswith("steering.") or kind == "team.delegation":
            pass

    # -- pieces -------------------------------------------------------------------------
    def _user(self, payload: Json) -> None:
        if payload.get("source") == "steer":
            content = str(payload.get("content", ""))
            if content:
                if self.box_open:
                    self._flush_texts_into_box()
                else:
                    self._flush_texts()
                self._emit(Group(rd.Renderer.dim(tr("Indicazioni durante il turno")),
                                 self.renderer.user(content)))
            return
        if self.user_shown:
            return
        self.user_shown = True
        text = self.own_prompt or str(payload.get("content", ""))
        lines = text.splitlines()
        if len(lines) > USER_LINES:
            text = "\n".join(lines[:USER_LINES]) + "\n" + tr("… altre {count} righe", count=len(lines) - USER_LINES)
        self.commit(self.renderer.user(text))
        names = [str(item.get("name") or item.get("path") or "") for item in payload.get("attachments") or []
                 if isinstance(item, dict)]
        if names:
            self.commit(rd.Renderer.dim(tr("Immagini allegate: {names}", names=", ".join(n for n in names if n))))

    def _emit(self, renderable: RenderableType) -> None:
        """Into the box while it is open, else straight into the history."""
        if self.box_open:
            self.box_items.append(Note(rd.strip_ansi(self.renderer.ansi(renderable)).strip(), "notice"))
        else:
            self.commit(renderable)

    def _text(self, item_id: str, content: str | None, *, done: bool) -> None:
        entry = self.texts.get(item_id)
        if entry is None:
            # A new message: the reasoning and what earlier messages still hold go first.
            if not self.box_open:
                self._commit_reasoning()
                self._flush_texts()
            entry = self.texts[item_id] = {"text": "", "committed": 0, "done": False}
            self.text_order.append(item_id)
        if done:
            if content is not None:
                streamed = entry["text"]
                entry["text"] = content if content.startswith(streamed[:entry["committed"]]) else streamed + content
            entry["done"] = True
            if entry["text"].strip():
                self.final_text = entry["text"]
        else:
            entry["text"] += content or ""
        if not self.box_open:
            self._commit_text(entry, everything=done)

    def _commit_text(self, entry: Json, *, everything: bool) -> None:
        text = entry["text"]
        upto = len(text) if everything else entry["committed"] + split_markdown(text[entry["committed"]:])
        chunk = text[entry["committed"]:upto]
        if chunk.strip():
            # Each piece ends at a blank line between two Markdown blocks: keep that line.
            block = self.renderer.markdown(chunk)
            self.commit(Group(Text(""), block) if entry.get("pieces") else block)
            entry["pieces"] = int(entry.get("pieces") or 0) + 1
        entry["committed"] = max(entry["committed"], upto)

    def _flush_texts_into_box(self) -> None:
        for item_id in self.text_order:
            entry = self.texts[item_id]
            rest = entry["text"][entry["committed"]:].strip()
            if rest:
                self.box_items.append(Note(rest))
            entry["committed"] = len(entry["text"])

    def _flush_texts(self) -> None:
        for item_id in self.text_order:
            self._commit_text(self.texts[item_id], everything=True)

    def _step(self, tool_id: str) -> Step | None:
        return next((step for step in self.steps if step.tool_id == tool_id), None)

    def _tool_started(self, payload: Json) -> None:
        name = str(payload.get("name") or tr("Strumento"))
        tool_id = str(payload.get("tool_id", ""))
        arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
        assert isinstance(arguments, dict)
        if self.box_open:
            self._flush_texts_into_box()
        else:
            # Words before the first tool stay above the box, in order.
            self._flush_texts()
            self._commit_reasoning()
            self.box_open = True
        step = Step(tool_id, name, arguments=arguments,
                    evidence=Receipts._receipt_evidence(name, arguments, result=False))
        self.steps.append(step)
        self.box_items.append(step)

    def _tool_completed(self, payload: Json) -> None:
        tool_id = str(payload.get("tool_id", ""))
        name = str(payload.get("name") or tr("Strumento"))
        result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
        assert isinstance(result, dict)
        step = self._step(tool_id)
        if step is None:
            if not self.box_open:
                self._flush_texts()
                self.box_open = True
            step = Step(tool_id, name)
            self.steps.append(step)
            self.box_items.append(step)
        step.result = result
        step.status = "confermato" if result.get("ok", True) else "errore"
        if step.name in {"read_file", "kira.read_file"} and isinstance(result.get("content"), str):
            self.read_contents[str(step.arguments.get("path") or "")] = str(result["content"])
        elif step.name in {"write_file", "kira.write_file"} and isinstance(step.arguments.get("content"), str):
            before = self.read_contents.get(str(step.arguments.get("path") or ""))
            if before is not None and result.get("ok", True):
                step.diff = file_diff(before, step.arguments["content"])
                self.read_contents[str(step.arguments.get("path") or "")] = step.arguments["content"]
        step.evidence = {**step.evidence, **Receipts._receipt_evidence(step.name, result, result=True)}

    def _reasoning(self, kind: str, payload: Json) -> None:
        """The provider's reasoning summary, item by item, as the window keeps it."""
        content = payload.get("content")
        if kind == "reasoning.summary.status" or not isinstance(content, str):
            return
        items = self.reasoning.setdefault("items", {})
        item = items.setdefault(str(payload.get("item_id") or ""), {"text": "", "done": False})
        if kind.endswith(".delta") and not item["done"]:
            item["text"] += content
        elif kind.endswith(".completed"):
            item["text"], item["done"] = content, True
        self.reasoning["text"] = "\n\n".join(entry["text"] for entry in items.values())
        self.reasoning["done"] = all(entry["done"] for entry in items.values())

    def reasoning_title(self) -> str:
        text = str(self.reasoning.get("text", ""))
        matches = _STEP_HEADING.findall(text)
        if not matches:
            return ""
        bold, heading = matches[-1]
        title = (bold or heading).strip().rstrip(":")
        return title[:72] + ("…" if len(title) > 72 else "")

    def _commit_reasoning(self) -> None:
        if not self.reasoning.get("text") or self.reasoning.get("committed"):
            return
        self.reasoning["committed"] = True
        title = self.reasoning_title()
        self._emit(rd.Renderer.dim(tr("Ragionamento") + (" · " + title if title else "")))

    def _notice(self, payload: Json) -> None:
        if payload.get("approval_id") and payload.get("decision"):
            if payload["approval_id"] == self.approval.get("approval_id"):
                self.approval = {}
            decision = str(payload["decision"])
            label = {"accept": tr("Consenti una volta"), "accept_always": tr("Consenti sempre in questa chat"),
                     "decline": tr("Rifiuta"), "cancel": tr("Annullato")}.get(decision, decision)
            self._emit(rd.Renderer.dim(tr("Decisione: {choice}", choice=label)))
            return
        if is_retry(payload):
            # One status line that updates while the provider retries, not a notice per attempt.
            self.progress = retry_text(payload, backend_label(str(self.run.get("backend") or "codex")))
            self.retrying = True
            return
        if local_progress_event(payload):
            self.progress = local_progress_text(payload)
            return
        if payload.get("source") == "kira_local" and payload.get("phase"):
            self.progress = str(payload.get("message") or "")
            return
        warning = (payload.get("level") in {"warning", "error"} or payload.get("severity") in {"warning", "error"}
                   or payload.get("error"))
        if routine_notice(payload.get("message")) and not warning:
            return
        if payload.get("source") == "goal_continuation":
            text = tr("Kira continua autonomamente verso l’obiettivo")
        elif (payload.get("code") == "native_compaction_response_unusable"
              and payload.get("fallback") == "structured"):
            text = tr("Recupero del contesto: preparo un riepilogo mantenendo cronologia e operazioni già registrate.")
        else:
            text = str(payload.get("message", ""))
        if text:
            self._emit(self.renderer.notice(text, "warning" if warning else "info"))

    def _state(self, payload: Json) -> None:
        state = str(payload.get("state", ""))
        if self.state in TERMINAL_STATES and state not in TERMINAL_STATES:
            return
        self.run.update(payload)
        self.state = state or self.state
        if self.state in TERMINAL_STATES:
            self.end()

    def end(self) -> None:
        """Commit what is left of the turn, in order."""
        if self.ended:
            return
        self.ended = True
        self.approval = {}
        self.question = {}
        self.progress = ""
        for step in self.steps:
            if step.status in {"in esecuzione", "in attesa del browser"}:
                step.status = "esito non confermato"
        self._commit_reasoning()
        if self.box_open:
            self.commit(self.box(closed=True))
            self.box_open = False
        self._flush_texts()
        for item in self.attachments:
            path = str(item.get("path") or "")
            if path:
                self.commit(rd.Renderer.dim(tr("Immagine salvata in {path} · aprila con: {command}",
                                               path=path, command=open_command(path))))
            else:
                self.commit(rd.Renderer.dim(tr("Kira ha prodotto un’immagine: la vedi nella finestra (kira-desktop).")))

    # -- presentation -------------------------------------------------------------------
    def box(self, *, closed: bool, live_steps: int | None = None) -> RenderableType:
        count = len(self.steps)
        title = tr("Strumenti · 1 passo") if count == 1 else tr("Strumenti · {count} passi", count=count)
        items = list(self.box_items)
        hidden = 0
        if live_steps is not None and len(items) > live_steps:
            hidden = len(items) - live_steps
            items = items[-live_steps:]
        rows: list[RenderableType] = []
        if hidden:
            rows.append(rd.Renderer.dim(tr("… {count} righe precedenti", count=hidden)))
        for item in items:
            rows.append(self._note_row(item) if isinstance(item, Note) else self._step_row(item))
        return self.renderer.tool_box(title, rows, closed=closed)

    @staticmethod
    def _note_row(note: Note) -> RenderableType:
        if note.level == "notice":
            return rd.Renderer.dim(note.text)
        return Text("▸ " + note.text, style="italic")

    def _step_row(self, step: Step) -> RenderableType:
        fields = step.receipt()
        state = str(fields.get("receiptState") or "")
        icon, style = {"completed": ("✓", rd.SUCCESS), "error": ("✗", rd.ERROR),
                       "unconfirmed": ("?", rd.WARNING), "running": ("●", rd.ACCENT),
                       "waiting": ("…", rd.ACCENT), "cancelled": ("■", rd.MUTED),
                       "queued": ("·", rd.MUTED)}.get(state, ("·", rd.MUTED))
        detail: list[RenderableType] = []
        error = str(fields.get("receiptError") or "")
        if error:
            detail.append(Text(error, style=rd.ERROR if state in {"error", "unconfirmed"} else rd.WARNING))
        result = step.result or {}
        for change in result.get("changes", []) if isinstance(result.get("changes"), list) else []:
            if isinstance(change, dict) and isinstance(change.get("diff"), str) and change["diff"].strip():
                detail.append(self.renderer.diff(change["diff"]))
        if step.diff:
            detail.append(self.renderer.diff(step.diff))
        elif step.name in {"write_file", "kira.write_file"} and isinstance(step.arguments.get("content"), str):
            lines = step.arguments["content"].count("\n") + (0 if step.arguments["content"].endswith("\n") else 1)
            detail.append(rd.Renderer.dim(tr("{count} righe scritte", count=lines)))
        saved = result.get("path") if step.name in {"kira_cloud.image_generation", "kira_cloud.audio_generation"} else None
        if isinstance(saved, str) and saved:
            detail.append(rd.Renderer.dim(tr("Aprilo con: {command}", command=open_command(saved))))
        target = step.target(self.root)
        if step.diff:
            added = sum(1 for line in step.diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
            removed = sum(1 for line in step.diff.splitlines() if line.startswith("-") and not line.startswith("---"))
            target = f"{target}  (+{added} −{removed})".strip()
        return self.renderer.step(icon, style, str(fields.get("receiptLabel") or step.name), target,
                                  code=bool(fields.get("receiptCode")), detail=detail)

    def live(self) -> list[RenderableType]:
        """What is still at work in this turn, for the live area."""
        if self.ended:
            return []
        parts: list[RenderableType] = []
        if self.box_open:
            parts.append(self.box(closed=False, live_steps=LIVE_STEPS))
        for item_id in self.text_order:
            entry = self.texts[item_id]
            rest = entry["text"][entry["committed"]:]
            if rest.strip():
                parts.append(self.renderer.markdown(rest))
        return parts

    def activity(self) -> str:
        """The status line while the turn works (the window's activity label)."""
        if self.ended:
            return ""
        if self.approval:
            return tr("In attesa di autorizzazione")
        if self.question:
            return tr("Serve una decisione")
        if self.state == "cancelling":
            return tr("Arresto richiesto")
        if self.progress:
            return self.progress
        running = [step for step in self.steps if step.status in {"in esecuzione", "in attesa del browser"}]
        if running:
            fields = running[-1].receipt()
            action = (str(fields.get("receiptLabel") or "") if fields.get("receiptCode")
                      else str(fields.get("receiptTarget") or fields.get("receiptLabel") or ""))
            kind = str(fields.get("receiptKind") or "")
            if kind == "command":
                return tr("Sta eseguendo: {action}", action=action)
            if kind == "read":
                return tr("Sta leggendo: {action}", action=action)
            if kind == "write":
                return tr("Sta scrivendo: {action}", action=action)
            if kind == "search":
                return tr("Sta cercando: {action}", action=action)
            return tr("In corso: {action}", action=action)
        if any(not entry["done"] and entry["text"] for entry in self.texts.values()):
            return tr("Sto rispondendo…")
        if self.reasoning.get("text") and not self.reasoning.get("done"):
            title = self.reasoning_title()
            return tr("Ragionamento") + (" · " + title if title else "")
        return tr("Sto pensando…")
