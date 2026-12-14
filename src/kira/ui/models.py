"""Bounded presentation data; streaming changes update only the affected row."""

import json
import shlex
from bisect import bisect_left
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QByteArray,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    QTimer,
    Signal,
    Slot,
)

from kira.domain.command_description import clean_command_description
from kira.ui.presentation import limit_ui, refresh_ui, tr
from kira.ui.qt_properties import qt_property
from kira.ui.service_errors import tool_error_summary


class DeferredRaw:
    """Defer pretty-printing raw JSON payloads during batch replay until surviving rows are published."""

    __slots__ = ("_formatter", "_parts")

    def __init__(self, formatter: Callable[[Any, int], str], *parts: Any) -> None:
        self._formatter = formatter
        self._parts = list(parts)

    def append(self, part: Any) -> "DeferredRaw":
        return DeferredRaw(self._formatter, *self._parts, part)

    def render(self, limit: int) -> str:
        out = ""
        for index, part in enumerate(self._parts):
            remaining = limit - len(out) - (2 if index else 0)
            if remaining <= 0:
                out = out + "\n\n…" if index else "…"
                break
            text = part if isinstance(part, str) else self._formatter(part, remaining)
            out = text if index == 0 else out + "\n\n" + text
            if len(out) > limit:
                break
        return out

    def __str__(self) -> str:
        return self.render(TranscriptModel.MAX_BODY)


# Rows the chat keeps: about five thousand operations with Kira's words between them. The
# default window of other transcripts (Team views, evidence) stays MAX_ROWS.
CHAT_MAX_ROWS = 10_000


class TranscriptModel(QAbstractListModel):
    RECEIPT_DEFAULTS: dict[str, Any] = {
        "receiptLabel": "", "receiptTarget": "", "receiptError": "", "receiptState": "",
        # What the operation did, for compact summaries: read, write, search, command, web or other.
        "receiptKind": "",
        # The label is the command itself (shown in the code font), not a name for the operation.
        "receiptCode": False,
    }
    GROUP_DEFAULTS: dict[str, Any] = {
        "toolGroupStart": False,
        "toolGroupCount": 0,
        "toolGroupExpanded": False,
        "toolGroupHidden": False,
        "toolGroupAttention": False,
        "toolGroupStatus": "",
        # The following are set on the block's first row only (its header).
        # How many of the block's operations are of each kind (see receiptKind), counting
        # those of the turn that already left the bounded window.
        "toolGroupKinds": {},
        # The operation in progress: its command, path or label, kind and state.
        "toolGroupCurrent": "",
        "toolGroupCurrentKind": "",
        "toolGroupCurrentState": "",
        # Kira's latest sentence inside the block, shown under the closed header.
        "toolGroupNote": "",
        # Operations that failed or whose outcome is unconfirmed: {"error": n, "unconfirmed": n}.
        "toolGroupIssues": {},
        # Rows from the header to the first failed or unconfirmed operation, or -1.
        "toolGroupIssueOffset": -1,
        # The run's latest block: it is the one still at work while the run is active.
        "toolGroupLatest": False,
        # Set on every row: Kira's sentence inside a block, shown there as a heading.
        "stepHeading": False,
    }
    # Fields only the header row of a block carries; the other rows keep the defaults.
    HEADER_FIELDS = ("toolGroupKinds", "toolGroupCurrent", "toolGroupCurrentKind", "toolGroupCurrentState", "toolGroupNote",
                     "toolGroupIssues", "toolGroupIssueOffset", "toolGroupLatest")
    # Claude Code and Codex report native tools under their provider prefixes;
    # backends record these literal summary keys beside the provider input.
    CLAUDE_CODE_PREFIX = "claude_code."
    CODEX_PREFIX = "codex."
    CLAUDE_CODE_TARGETS = {"Read": "path", "Write": "path", "Edit": "path", "MultiEdit": "path",
                           "NotebookEdit": "path", "NotebookRead": "path", "LS": "path",
                           "Bash": "command", "Glob": "pattern", "Grep": "pattern",
                           "WebFetch": "url", "WebSearch": "query"}
    FIELDS: tuple[str, ...] = ("kind", "title", "body", "status", "runId", "toolId", "command", "raw",
              "previewBody", "previewTruncated", "outputExpanded", "attachments", "audio", *GROUP_DEFAULTS,
              *RECEIPT_DEFAULTS, "receiptExpanded")
    MAX_ROWS = 600
    MAX_BODY = 131_072
    PREVIEW_LINES = 12
    PREVIEW_CHARS = 1600
    # Operation kinds in the order summaries name them.
    TOOL_KIND_ORDER = ("read", "write", "search", "command", "web", "other")
    # The work log keeps the latest operations and files of the visible chat.
    MAX_WORK_ACTIONS = 40
    MAX_WORK_FILES = 60
    latestAssistantChanged = Signal()
    replyRowsChanged = Signal()
    workLogChanged = Signal()

    def __init__(self, parent: QObject | None = None, *, max_rows: int | None = None,
                 chunked_eviction: bool = False):
        super().__init__(parent)
        # The bounded window: the class default unless this view keeps more (the chat does).
        if max_rows:
            self.MAX_ROWS = max_rows
        # A live chat at its limit lets a twentieth of its oldest rows go at once.
        self._chunked_eviction = chunked_eviction
        # Row of Kira's most recent reply: its message actions stay visible.
        self._latest_assistant = -1
        # Row of Kira's first reply to each run: it carries the run's reasoning.
        self._first_replies: dict[str, int] = {}
        for change in (self.rowsInserted, self.rowsRemoved, self.modelReset):
            change.connect(self._refresh_latest_assistant)
        for change in (self.rowsInserted, self.rowsRemoved, self.modelReset):
            change.connect(self._refresh_first_replies)
        # A block's refresh can change hundreds of rows; only a change of what a row is (or a
        # sentence becoming a heading inside a block) moves Kira's latest or first reply.
        self.dataChanged.connect(self._rows_changed)
        self.rows: list[dict[str, Any]] = []
        # The rows the view shows, in order: a closed block's hidden steps are not part of the
        # Qt model at all, so a block of thousands of steps costs the view one row. Every row
        # carries an increasing serial number ("_serial"), which locates it here by bisection.
        self._view_rows: list[dict[str, Any]] = []
        self._serial = 0
        self.omitted = 0
        self._batch_depth = 0
        self._published_rows: list[dict[str, Any]] | None = None
        self._published_omitted = 0
        self._rebuilding_batch = False
        # A retained tool keeps its choice when earlier rows are removed. Tokens
        # are a fallback only for tools without a durable tool identifier.
        self._tool_group_token = 0
        # Operations of each run that left the bounded window: their kinds and issues still
        # count in the run's block ({run: {kind or "issue:error": count}}).
        self._evicted_work: dict[str, dict[str, int]] = {}
        self._published_evicted_work: dict[str, dict[str, int]] | None = None
        self._tool_group_states: dict[tuple[str, str] | int, tuple[bool, str]] = {}
        self._published_tool_group_states: dict[
            tuple[str, str] | int, tuple[bool, str]
        ] | None = None
        self._find_index: dict[tuple[str, str, str], int] = {}
        # Each run's block that is still at work (toolGroupLatest), to clear it when a newer one starts.
        self._latest_headers: dict[str, dict[str, Any]] = {}
        # The work log is derived only while a view shows it (the work panel);
        # otherwise nothing is computed. Changes are coalesced, never polled.
        self._work_log_users = 0
        self._work_actions: list[dict[str, Any]] = []
        self._work_files: list[dict[str, Any]] = []
        self._work_counts: dict[str, int] = {}
        self._work_log_timer = QTimer(self)
        self._work_log_timer.setSingleShot(True)
        self._work_log_timer.setInterval(120)
        self._work_log_timer.timeout.connect(self._publish_work_log)
        for change in (self.rowsInserted, self.rowsRemoved, self.modelReset, self.dataChanged):
            change.connect(self._schedule_work_log)

    def _rebuild_find_index(self) -> None:
        self._find_index = {
            (str(row.get("runId", "")), str(row.get("kind", "")), str(row.get("toolId", ""))): self.omitted + idx
            for idx, row in enumerate(self.rows)
        }

    def snapshot_state(self) -> dict[str, Any]:
        rows = self.rows if self._published_rows is None else self._published_rows
        omitted = self.omitted if self._published_rows is None else self._published_omitted
        states = (self._tool_group_states if self._published_tool_group_states is None
                  else self._published_tool_group_states)
        evicted = (self._evicted_work if self._published_evicted_work is None
                   else self._published_evicted_work)
        return {
            "rows": [dict(row) for row in rows],
            "omitted": omitted,
            "tool_group_states": dict(states),
            "tool_group_token": self._tool_group_token,
            "evicted_work": {run: dict(counts) for run, counts in evicted.items()},
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        self.abort_batch()
        self.beginResetModel()
        # Rows kept by an earlier version lack the newer derived fields: they get the
        # defaults, then the blocks are derived again.
        self.rows = [{**self.RECEIPT_DEFAULTS, **self.GROUP_DEFAULTS, **dict(row)}
                     for row in state.get("rows", [])]
        self.omitted = int(state.get("omitted", 0))
        self._tool_group_states = dict(state.get("tool_group_states", {}))
        self._tool_group_token = max(self._tool_group_token, int(state.get("tool_group_token", 0)))
        self._evicted_work = {str(run): dict(counts) for run, counts in state.get("evicted_work", {}).items()}
        for row in self.rows:
            if row["kind"] == "tool" and "_toolGroupToken" not in row:
                self._tool_group_token += 1
                row["_toolGroupToken"] = self._tool_group_token
            self._serial += 1
            row["_serial"] = self._serial
            row.update(self._receipt_fields(row))
        self._refresh_tool_groups()
        self._rebuild_find_index()
        self._view_rows = self._visible_rows()
        self.endResetModel()

    @Slot()
    def _refresh_latest_assistant(self) -> None:
        # A row of the view, as the delegates' index counts it.
        rows = self._view_rows
        latest = next((row for row in range(len(rows) - 1, -1, -1)
                       if rows[row].get("kind") == "assistant"), -1)
        if latest != self._latest_assistant:
            self._latest_assistant = latest
            self.latestAssistantChanged.emit()

    REPLY_ROLES = frozenset({"kind", "runId", "stepHeading"})

    @Slot(QModelIndex, QModelIndex, "QList<int>")
    def _rows_changed(self, _first: QModelIndex, _last: QModelIndex, roles: list[int]) -> None:
        user = int(Qt.ItemDataRole.UserRole)
        if not roles or any(0 <= role - user < len(self.FIELDS) and self.FIELDS[role - user] in self.REPLY_ROLES
                            for role in roles):
            self._refresh_latest_assistant()
            self._refresh_first_replies()

    @qt_property(int, notify=latestAssistantChanged)
    def latestAssistantRow(self) -> int:
        return self._latest_assistant

    @Slot()
    def _refresh_first_replies(self) -> None:
        rows = self._view_rows
        first: dict[str, int] = {}
        for row, value in enumerate(rows):
            run_id = value.get("runId")
            # A sentence inside the turn's block is a heading there: the reasoning goes
            # with the first reply shown outside it.
            if (value.get("kind") == "assistant" and run_id and run_id not in first
                    and not value.get("stepHeading")):
                first[str(run_id)] = row
        if first != self._first_replies:
            self._first_replies = first
            self.replyRowsChanged.emit()

    @qt_property("QVariantMap", notify=replyRowsChanged)
    def firstReplyRows(self) -> dict[str, int]:
        return dict(self._first_replies)

    @Slot()
    def acquireWorkLog(self) -> None:
        """A view starts showing the work log: derive it now and on later changes."""
        self._work_log_users += 1
        if self._work_log_users == 1:
            self._publish_work_log()

    @Slot()
    def releaseWorkLog(self) -> None:
        self._work_log_users = max(0, self._work_log_users - 1)
        if not self._work_log_users:
            self._work_log_timer.stop()

    @Slot()
    def _schedule_work_log(self) -> None:
        if self._work_log_users and not self._work_log_timer.isActive():
            self._work_log_timer.start()

    @Slot()
    def _publish_work_log(self) -> None:
        if not self._work_log_users:
            return
        actions, files, counts = self._derive_work_log()
        if (actions, files, counts) != (self._work_actions, self._work_files, self._work_counts):
            self._work_actions, self._work_files, self._work_counts = actions, files, counts
            self.workLogChanged.emit()

    def _derive_work_log(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
        """Kira's operations in the visible chat, newest first, and the files they read or changed."""
        rows = self.rows if self._published_rows is None else self._published_rows
        actions: list[dict[str, Any]] = []
        files: dict[str, dict[str, Any]] = {}
        counts: dict[str, int] = {}
        for index, row in enumerate(rows):
            if row.get("kind") != "tool":
                continue
            kind = str(row.get("receiptKind") or "other")
            state = str(row.get("receiptState") or "unknown")
            counts[kind] = counts.get(kind, 0) + 1
            actions.append({"row": index, "kind": kind, "state": state,
                            "label": str(row.get("receiptLabel") or row.get("title") or ""),
                            "target": str(row.get("receiptTarget") or ""),
                            "code": bool(row.get("receiptCode")),
                            "error": str(row.get("receiptError") or "")})
            evidence = row.get("_receiptEvidence") or {}
            path = evidence.get("file", "") if isinstance(evidence, dict) else ""
            if path and kind in {"read", "write"}:
                entry = files.pop(path, None) or {"path": path, "reads": 0, "writes": 0}
                entry["reads" if kind == "read" else "writes"] += 1
                entry["row"] = index
                entry["state"] = state
                files[path] = entry
        ordered = {kind: counts[kind] for kind in self.TOOL_KIND_ORDER if kind in counts}
        latest_files = list(files.values())[-self.MAX_WORK_FILES:]
        return actions[-self.MAX_WORK_ACTIONS:][::-1], latest_files[::-1], ordered

    @qt_property("QVariantList", notify=workLogChanged)
    def workActions(self) -> list[dict[str, Any]]:
        return [dict(action) for action in self._work_actions]

    @qt_property("QVariantList", notify=workLogChanged)
    def workFiles(self) -> list[dict[str, Any]]:
        return [dict(entry) for entry in self._work_files]

    @qt_property("QVariantMap", notify=workLogChanged)
    def workCounts(self) -> dict[str, int]:
        return dict(self._work_counts)

    def roleNames(self) -> dict[int, QByteArray]:
        return {int(Qt.ItemDataRole.UserRole) + i: QByteArray(name.encode())
                for i, name in enumerate(self.FIELDS)}

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._view_rows)

    def data(self, index: QModelIndex | QPersistentModelIndex,
             role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:
        field = role - int(Qt.ItemDataRole.UserRole)
        rows = self._view_rows
        if not index.isValid() or not 0 <= index.row() < len(rows):
            return None
        if 0 <= field < len(self.FIELDS):
            return rows[index.row()].get(self.FIELDS[field], "")
        return None

    def begin_batch(self) -> None:
        """Stage history changes without exposing partial rows to the Qt view."""
        if not self._batch_depth:
            self._published_rows = self.rows
            self._published_omitted = self.omitted
            self._published_tool_group_states = dict(self._tool_group_states)
            self._published_evicted_work = {run: dict(counts) for run, counts in self._evicted_work.items()}
            self.rows = [dict(row) for row in self.rows]
            self._rebuild_find_index()
        self._batch_depth += 1

    def _finalize_batch_rows(self) -> None:
        for row in self.rows:
            if isinstance(row["raw"], DeferredRaw):
                row["raw"] = self.bounded(str(row["raw"]))
            row.update(self._preview_fields(row))
            row.update(self._receipt_fields(row))

    def end_batch(self) -> None:
        """Publish the outermost batch with one reset, including empty history."""
        if not self._batch_depth:
            return
        self._batch_depth -= 1
        if self._batch_depth:
            return
        self._finalize_batch_rows()
        self._refresh_tool_groups()
        self.beginResetModel()
        self._published_rows = None
        self._published_tool_group_states = None
        self._published_evicted_work = None
        self._rebuilding_batch = False
        self._prune_tool_group_states()
        self._view_rows = self._visible_rows()
        self.endResetModel()

    def abort_batch(self) -> None:
        """Discard unfinished history without changing the published model."""
        if not self._batch_depth:
            return
        assert self._published_rows is not None
        self.rows = self._published_rows
        self.omitted = self._published_omitted
        assert self._published_tool_group_states is not None
        self._tool_group_states = self._published_tool_group_states
        self._published_tool_group_states = None
        if self._published_evicted_work is not None:
            self._evicted_work = self._published_evicted_work
        self._published_evicted_work = None
        self._published_rows = None
        self._batch_depth = 0
        self._rebuilding_batch = False
        self._rebuild_find_index()

    def clear(self) -> None:
        self._evicted_work = {}
        if self._batch_depth:
            self.rows.clear()
            self.omitted = 0
            self._find_index.clear()
            self._rebuilding_batch = True
            self._prune_tool_group_states()
            return
        self.beginResetModel()
        self.rows.clear()
        self._view_rows = []
        self.omitted = 0
        self._find_index.clear()
        self._tool_group_states.clear()
        self.endResetModel()

    def retranslate(self) -> None:
        for index, row in enumerate(self.rows):
            if isinstance(row["raw"], DeferredRaw):
                row["raw"] = self.bounded(str(row["raw"]))
            fields = {key: refresh_ui(row[key]) for key in ("title", "body", "raw", "status")}
            self.update(index, **{key: value for key, value in fields.items() if value != row[key]})

    @classmethod
    def bounded(cls, text: str) -> str:
        return limit_ui(text, cls.MAX_BODY)

    @classmethod
    def _preview_fields(cls, row: dict[str, Any]) -> dict[str, Any]:
        body = row["body"]
        preview = body
        if row["kind"] == "tool":
            preview = "".join(body.splitlines(keepends=True)[:cls.PREVIEW_LINES])
            preview = preview[:cls.PREVIEW_CHARS]
            # Keep a CRLF pair intact when the character bound falls between it.
            if preview.endswith("\r") and body[len(preview):len(preview) + 1] == "\n":
                preview = preview[:-1]
        return {"previewBody": preview, "previewTruncated": len(preview) < len(body)}

    @staticmethod
    def _receipt_literal(value: Any, limit: int = 240) -> str:
        """A bounded literal preview; the original recorded output stays intact."""
        if not isinstance(value, str):
            return ""
        preview = value[:limit + 1].replace("\r", " ").replace("\n", " ")
        return preview[:limit] + ("…" if len(preview) > limit else "")

    # How the service writes a secret it masked, and how the views show it. Only the
    # presentation changes: recorded data and copied commands keep the service's marker.
    MASKED = "[REDACTED]"
    MASKED_SHOWN = "••••"

    @classmethod
    def _shown(cls, value: str) -> str:
        return value.replace(cls.MASKED, cls.MASKED_SHOWN) if cls.MASKED in value else value

    # Shells whose script is the command a person would read; the wrapper is left out.
    POSIX_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "ash", "fish"})
    # Shell options that take a value ("bash -o pipefail -c …").
    POSIX_VALUE_OPTIONS = frozenset({"-o", "+o", "-O", "+O"})
    POWERSHELL_VALUE_OPTIONS = frozenset({
        "-executionpolicy", "-ep", "-ex", "-windowstyle", "-w", "-version", "-v", "-inputformat",
        "-if", "-outputformat", "-of", "-o", "-workingdirectory", "-wd", "-configurationname", "-psconsolefile"})

    @classmethod
    def _shell_script(cls, argv: list[str]) -> str | None:
        """The script a shell wrapper runs (bash -lc, sh -c, cmd /c, powershell -Command), or None."""
        base = argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
        base = base[:-4] if base.endswith(".exe") else base
        index = 1
        if base in cls.POSIX_SHELLS:
            while index < len(argv):
                option = argv[index]
                if option in cls.POSIX_VALUE_OPTIONS:
                    index += 2
                    continue
                if option.startswith("--"):
                    index += 1
                    continue
                if option[:1] in {"-", "+"} and len(option) > 1:
                    if option[0] == "-" and "c" in option[1:]:
                        return argv[index + 1] if index + 1 < len(argv) else None
                    index += 1
                    continue
                return None
        elif base == "cmd":
            while index < len(argv):
                option = argv[index].lower()
                if option in {"/c", "/k"}:
                    return " ".join(argv[index + 1:]) or None
                if not option.startswith("/"):
                    return None
                index += 1
        elif base in {"powershell", "pwsh"}:
            while index < len(argv):
                option = argv[index].lower()
                if option in {"-command", "-c", "/command", "/c"}:
                    return " ".join(argv[index + 1:]) or None
                if option in cls.POWERSHELL_VALUE_OPTIONS:
                    index += 2
                    continue
                if not option.startswith(("-", "/")) or option in {"-file", "-f", "-encodedcommand", "-ec", "-e"}:
                    return None
                index += 1
        return None

    @classmethod
    def _readable_command(cls, value: Any) -> tuple[str, int]:
        """The command as a person would type it, and how many more lines its script has.

        Only the shell wrapper is removed: the script is shown literally, never described.
        """
        argv: list[str] = []
        literal = ""
        if isinstance(value, list) and value and all(isinstance(part, str) for part in value):
            argv = list(value)
            literal = shlex.join(argv)
        elif isinstance(value, str):
            literal = value
            try:
                argv = shlex.split(value)
            except ValueError:
                argv = []
            if "\\" in value and not (argv and cls._shell_script(argv) is not None):
                # A Windows path keeps its backslashes only outside POSIX quoting rules.
                try:
                    argv = [part[1:-1] if len(part) > 1 and part[0] == part[-1] and part[0] in "\"'" else part
                            for part in shlex.split(value, posix=False)]
                except ValueError:
                    argv = []
        script = (cls._shell_script(argv) if argv and argv[0] else None)
        if script is None or not script.strip():
            script = literal
        lines = [line.strip() for line in script.strip().splitlines() if line.strip()]
        if not lines:
            return "", 0
        return cls._receipt_literal(lines[0], 160), len(lines) - 1

    @classmethod
    def _command_evidence(cls, evidence: dict[str, str], command: Any, description: Any) -> None:
        first, more = cls._readable_command(command)
        if first:
            evidence["command"] = first
            if more:
                evidence["more_lines"] = str(more)
        if text := clean_command_description(description):
            evidence["description"] = text

    @classmethod
    def _receipt_evidence(cls, name: str, values: Any, *, result: bool) -> dict[str, str]:
        # Retain only the small fields actually displayed, never a second copy
        # of file contents, screenshots or large tool-result objects.
        if not isinstance(values, dict):
            return {}
        target: Any = None
        evidence: dict[str, str] = {}
        if name in {"list_files", "search_files", "read_file", "write_file"}:
            target = values.get("path")
            if name in {"read_file", "write_file"} and (file := cls._receipt_literal(target, 400)):
                evidence["file"] = file
        elif name == "run_command":
            argv = values.get("argv")
            cls._command_evidence(evidence, argv if isinstance(argv, list) else values.get("command"),
                                  values.get("description"))
        elif name == "browser.search":
            target = values.get("query") or values.get("url")
        elif name == "browser.find":
            target = values.get("text") or values.get("url")
        elif name.startswith("browser.") or name == "computer.observe":
            target = values.get("url")
        elif name == "computer.act":
            target = values.get("action")
        elif name == "web_search":
            target = values.get("query")
        elif name in {"kira_cloud.image_generation", "kira_cloud.audio_generation"}:
            # The saved file once the picture or audio exists; the model while it is being made.
            target = values.get("path") or values.get("model")
        elif name.startswith(cls.CLAUDE_CODE_PREFIX):
            tool = name[len(cls.CLAUDE_CODE_PREFIX):]
            if "." in tool:
                # A Kira tool mediated by Claude Code keeps the evidence of the direct call.
                return cls._receipt_evidence(tool, values, result=result)
            # The backend already records the literal path, command, pattern,
            # URL or query beside the provider input; commands stay bounded.
            key = cls.CLAUDE_CODE_TARGETS.get(tool)
            target = values.get(key) if key else None
            if tool in cls.NATIVE_FILE_TOOLS and (file := cls._receipt_literal(target, 400)):
                evidence["file"] = file
            if key == "command":
                description = values.get("description")
                if description is None and isinstance(values.get("input"), str) and '"description"' in values["input"]:
                    # Chats recorded before the description was kept beside the command.
                    try:
                        native = json.loads(values["input"])
                    except ValueError:
                        native = None
                    description = native.get("description") if isinstance(native, dict) else None
                cls._command_evidence(evidence, target, description)
                target = None
        elif name.startswith(cls.CODEX_PREFIX):
            tool = name[len(cls.CODEX_PREFIX):]
            if tool == "commandExecution":
                cls._command_evidence(evidence, values.get("command"), None)
            elif tool == "fileChange":
                changes = values.get("changes")
                if isinstance(changes, list) and changes and isinstance(changes[0], dict):
                    first = cls._receipt_literal(changes[0].get("path"), 200)
                    if first:
                        evidence["file"] = first
                    target = f"{first} (+{len(changes) - 1})" if first and len(changes) > 1 else first
            elif tool == "webSearch":
                target = values.get("query")
            elif tool == "imageView":
                target = values.get("path")
                if file := cls._receipt_literal(target, 400):
                    evidence["file"] = file
            elif tool == "mcpToolCall":
                server, mcp_tool = values.get("server"), values.get("tool")
                if server == "kira" and isinstance(mcp_tool, str) and mcp_tool:
                    kira_name = mcp_tool.replace("__", ".", 1) if "__" in mcp_tool else f"kira.{mcp_tool}"
                    evidence["kira_tool"] = cls._receipt_literal(kira_name, 160)
                    nested = cls._receipt_evidence(kira_name, values.get("arguments"), result=False)
                    if nested.get("target"):
                        target = nested["target"]
                elif isinstance(server, str) and server and isinstance(mcp_tool, str) and mcp_tool:
                    evidence["mcp_tool"] = cls._receipt_literal(f"{server}.{mcp_tool}", 160)
            elif tool == "dynamicToolCall":
                ns, dt = values.get("namespace"), values.get("tool")
                kira_name = (f"{ns}.{dt}" if isinstance(ns, str) and ns and isinstance(dt, str) and dt
                             else dt if isinstance(dt, str) else "")
                if kira_name:
                    evidence["kira_tool"] = cls._receipt_literal(kira_name, 160)
                    nested = cls._receipt_evidence(kira_name, values.get("arguments"), result=False)
                    if nested.get("target"):
                        target = nested["target"]
        if literal := cls._receipt_literal(target):
            evidence["target"] = literal
        if result:
            error = values.get("error")
            if isinstance(error, dict):
                code = cls._receipt_literal(error.get("code"), 80)
                message = cls._receipt_literal(error.get("message"), 320)
                evidence["error"] = (code + ": " if code and message else code) + message
                # Known codes are explained when shown, in the current language.
                if tool_error_summary(name, code) is not None:
                    evidence["error_code"] = code
            else:
                evidence["error"] = cls._receipt_literal(error, 400)
                # Codex reports exitCode; Kira's own commands report exit_code.
                exit_code = values.get("exitCode", values.get("exit_code"))
                if not evidence["error"] and type(exit_code) is int and exit_code != 0:
                    evidence["error"] = f"exit {exit_code}"
                memory = values.get("out_of_memory")
                if isinstance(memory, dict) and memory.get("code") == "command_out_of_memory":
                    # The system ended the command for lack of memory: said as such, not as a bare exit code.
                    evidence["error_code"] = "command_out_of_memory"
                    evidence["error"] = evidence["error"] or "command_out_of_memory"
            # A completed call can still report a page that did not load, a
            # network budget that ran out or a command that nothing confined;
            # each keeps its literal details.
            for key in ("page_error", "network_budget", "write_confinement"):
                notice = values.get(key)
                notice_code = notice.get("code") if isinstance(notice, dict) else None
                if isinstance(notice_code, str) and tool_error_summary(name, notice_code) is not None:
                    evidence["notice_code"] = notice_code
                    break
        return evidence

    TOOL_LABELS = {
        "list_files": lambda: tr("Elenco dei file"),
        "search_files": lambda: tr("Ricerca nei file"),
        "read_file": lambda: tr("Lettura del file"),
        "write_file": lambda: tr("Scrittura del file"),
        "run_command": lambda: tr("Esecuzione del comando"),
        "web_search": lambda: tr("Ricerca web"),
        "browser.search": lambda: tr("Ricerca nel browser"),
        "browser.navigate": lambda: tr("Apertura della pagina"),
        "browser.snapshot": lambda: tr("Lettura della pagina"),
        "browser.find": lambda: tr("Ricerca nella pagina"),
        "browser.click": lambda: tr("Clic nella pagina"),
        "browser.type": lambda: tr("Inserimento testo"),
        "browser.press": lambda: tr("Pressione tasto"),
        "browser.scroll": lambda: tr("Scorrimento della pagina"),
        "browser.screenshot": lambda: tr("Acquisizione della pagina"),
        "browser.tabs": lambda: tr("Schede del browser"),
        "browser.select_tab": lambda: tr("Cambio scheda del browser"),
        "browser.close_tab": lambda: tr("Chiusura scheda del browser"),
        "browser.back": lambda: tr("Pagina precedente"),
        "browser.close": lambda: tr("Chiusura del browser"),
        "browser.manual_login": lambda: tr("Accesso manuale al sito"),
        "computer.observe": lambda: tr("Osservazione del browser"),
        "computer.act": lambda: tr("Interazione con il browser"),
        "kira_cloud.image_generation": lambda: tr("Generazione dell’immagine"),
        "kira_cloud.audio_generation": lambda: tr("Lettura ad alta voce"),
    }
    CODEX_TOOL_LABELS = {
        "commandExecution": lambda: tr("Esecuzione del comando"),
        "fileChange": lambda: tr("Modifica del file"),
        "webSearch": lambda: tr("Ricerca web"),
        "imageView": lambda: tr("Lettura dell’immagine"),
        "mcpToolCall": lambda: tr("Strumento MCP"),
        "dynamicToolCall": lambda: tr("Strumento di Kira"),
        "collabAgentToolCall": lambda: tr("Sottoagente"),
        "functionCallOutput": lambda: tr("Output del comando"),
    }
    NATIVE_TOOL_LABELS = {
        "Read": lambda: tr("Lettura del file"),
        "Write": lambda: tr("Scrittura del file"),
        "Edit": lambda: tr("Modifica del file"),
        "MultiEdit": lambda: tr("Modifiche al file"),
        "NotebookEdit": lambda: tr("Modifica del notebook"),
        "NotebookRead": lambda: tr("Lettura del notebook"),
        "Bash": lambda: tr("Esecuzione del comando"),
        "BashOutput": lambda: tr("Output del comando"),
        "KillShell": lambda: tr("Arresto del comando"),
        "Glob": lambda: tr("Ricerca dei file"),
        "Grep": lambda: tr("Ricerca nel testo"),
        "LS": lambda: tr("Elenco dei file"),
        "WebSearch": lambda: tr("Ricerca web"),
        "WebFetch": lambda: tr("Lettura della pagina"),
        "Task": lambda: tr("Sottoagente"),
        "Agent": lambda: tr("Sottoagente"),
        "TodoWrite": lambda: tr("Elenco delle attività"),
        "AskUserQuestion": lambda: tr("Domanda all’utente"),
        "Skill": lambda: tr("Competenza"),
        "ToolSearch": lambda: tr("Ricerca degli strumenti"),
        "EnterPlanMode": lambda: tr("Inizio della pianificazione"),
        "ExitPlanMode": lambda: tr("Fine della pianificazione"),
    }

    # What each operation does, for summaries such as "Read 2 files · ran 1 command".
    TOOL_KINDS = {"read_file": "read", "write_file": "write", "list_files": "search",
                  "search_files": "search", "run_command": "command", "web_search": "web"}
    NATIVE_TOOL_KINDS = {"Read": "read", "NotebookRead": "read", "Write": "write", "Edit": "write",
                         "MultiEdit": "write", "NotebookEdit": "write", "Glob": "search", "Grep": "search",
                         "LS": "search", "Bash": "command", "BashOutput": "command", "KillShell": "command",
                         "WebSearch": "web", "WebFetch": "web"}
    NATIVE_FILE_TOOLS = frozenset({"Read", "NotebookRead", "Write", "Edit", "MultiEdit", "NotebookEdit"})
    CODEX_TOOL_KINDS = {"commandExecution": "command", "fileChange": "write", "webSearch": "web",
                        "imageView": "read"}

    @classmethod
    def _kira_tool_kind(cls, tool: str) -> str:
        if tool.startswith("kira.") and tool[5:] in cls.TOOL_KINDS:
            tool = tool[5:]
        if tool in cls.TOOL_KINDS:
            return cls.TOOL_KINDS[tool]
        if tool.startswith(("browser.", "computer.")):
            return "web"
        return "other"

    @classmethod
    def _tool_kind(cls, name: str, evidence: dict[str, Any]) -> str:
        if name.startswith(cls.CLAUDE_CODE_PREFIX):
            tool = name[len(cls.CLAUDE_CODE_PREFIX):]
            return cls.NATIVE_TOOL_KINDS.get(tool) or cls._kira_tool_kind(tool)
        if name.startswith(cls.CODEX_PREFIX):
            if kira_tool := evidence.get("kira_tool", ""):
                return cls._kira_tool_kind(kira_tool)
            return cls.CODEX_TOOL_KINDS.get(name[len(cls.CODEX_PREFIX):], "other")
        return cls._kira_tool_kind(name)

    @classmethod
    def _receipt_fields(cls, row: dict[str, Any]) -> dict[str, Any]:
        if row["kind"] != "tool":
            return dict(cls.RECEIPT_DEFAULTS)
        name = str(row["title"])
        # Known tool identities are labels, not inferred descriptions of shell
        # commands or natural-language output. Unknown identities stay literal.
        # A command is shown literally instead of "Esecuzione del comando": only the
        # shell wrapper (bash -lc, sh -c, cmd /c, powershell -Command) is left out and a
        # longer script shows its first line. Nothing is inferred from the command; the
        # full argv stays in the details and in "Copia comando". A description the model
        # wrote becomes the label only with the literal command beneath it.
        labels = cls.TOOL_LABELS
        # Claude Code's native tools keep their recorded identity in the row
        # title and original data; the receipt shows the same operation labels
        # as Kira's own tools. Kira tools mediated by Claude Code keep their
        # Kira names; any other native tool stays literal with its source.
        native = cls.NATIVE_TOOL_LABELS
        evidence = row.get("_receiptEvidence", {})
        label: Any
        if name in labels:
            label = labels[name]()
        elif name.startswith(cls.CLAUDE_CODE_PREFIX):
            tool = name[len(cls.CLAUDE_CODE_PREFIX):]
            if tool in native:
                label = native[tool]()
            elif tool in labels:
                label = labels[tool]()
            elif "." in tool:
                label = cls._receipt_literal(tool, 160)
            else:
                label = tr("Claude Code · {tool}", tool=cls._receipt_literal(tool, 120))
        elif name.startswith(cls.CODEX_PREFIX):
            tool = name[len(cls.CODEX_PREFIX):]
            kira_tool = evidence.get("kira_tool", "")
            mcp_tool = evidence.get("mcp_tool", "")
            if kira_tool:
                label = labels[kira_tool]() if kira_tool in labels else cls._receipt_literal(kira_tool, 160)
            elif mcp_tool:
                label = tr("Codex · {tool}", tool=cls._receipt_literal(mcp_tool, 120))
            elif tool in cls.CODEX_TOOL_LABELS:
                label = cls.CODEX_TOOL_LABELS[tool]()
            else:
                label = tr("Codex · {tool}", tool=cls._receipt_literal(tool, 120))
        else:
            label = cls._receipt_literal(name, 160)
        state = cls._tool_group_status(row["status"])
        if state in {"error", "unconfirmed"}:
            preview = tool_error_summary(name, evidence.get("error_code")) or evidence.get("error", "")
        else:
            preview = tool_error_summary(name, evidence.get("notice_code")) or ""
        target = cls._shown(evidence.get("target", ""))
        code = False
        if command := evidence.get("command", ""):
            command = cls._shown(command)
            more = int(evidence.get("more_lines") or 0)
            if more == 1:
                command = tr("{command} (+1 riga)", command=command)
            elif more > 1:
                command = tr("{command} (+{count} righe)", command=command, count=more)
            if description := evidence.get("description", ""):
                label, target = cls._shown(description), command
            else:
                label, target, code = command, "", True
        return {"receiptLabel": label, "receiptTarget": target, "receiptCode": code,
                "receiptError": cls._shown(preview) if isinstance(preview, str) else preview,
                "receiptState": state, "receiptKind": cls._tool_kind(name, evidence)}

    @staticmethod
    def receipt_action(row: dict[str, Any]) -> str:
        """What an operation acts on, as its receipt shows it: the command, the path or the label."""
        if row.get("receiptCode"):
            return str(row.get("receiptLabel") or "")
        return str(row.get("receiptTarget") or row.get("receiptLabel") or "")

    @staticmethod
    def _tool_group_run(row: dict[str, Any]) -> str:
        run_id = row["runId"]
        return run_id if row["kind"] == "tool" and isinstance(run_id, str) else ""

    @staticmethod
    def _tool_group_key(row: dict[str, Any]) -> tuple[str, str] | int:
        tool_id = row["toolId"]
        if isinstance(tool_id, str) and tool_id:
            return row["runId"], tool_id
        return int(row["_toolGroupToken"])

    @staticmethod
    def _tool_group_status(value: Any) -> str:
        status = value.casefold() if isinstance(value, str) else ""
        if status in {"errore", "error", "failed", "failure"}:
            return "error"
        if status in {"esito non confermato", "unconfirmed", "unknown", "interrupted",
                      "incompleto", "incomplete"}:
            return "unconfirmed"
        if status in {"in esecuzione", "running", "started", "streaming"}:
            return "running"
        if status in {"in coda", "pending", "queued"}:
            return "queued"
        if status in {"annullato", "cancelled", "canceled"}:
            return "cancelled"
        if status in {"in pausa", "paused"}:
            return "paused"
        if status in {"in attesa del browser", "waiting"}:
            return "waiting"
        if status in {"confermato", "confirmed", "completed", "complete", "success", "succeeded"}:
            return "completed"
        return "unknown"

    def _prune_tool_group_states(self) -> None:
        # During replay, retain at most the published and staged windows. This
        # preserves choices for a clear/rebuild batch without retaining history.
        retained = {self._tool_group_key(row)
                    for rows in (self.rows, self._published_rows or []) for row in rows
                    if self._tool_group_run(row)}
        self._tool_group_states = {key: value for key, value in self._tool_group_states.items()
                                   if key in retained}

    def _count_evicted(self, row: dict[str, Any]) -> None:
        """An operation leaving the bounded window still counts in its run's block."""
        run_id = self._tool_group_run(row)
        if not run_id:
            return
        counts = self._evicted_work.setdefault(run_id, {})
        kind = row.get("receiptKind") or self._tool_kind(str(row["title"]), row.get("_receiptEvidence") or {})
        counts[kind] = counts.get(kind, 0) + 1
        status = self._tool_group_status(row["status"])
        if status in {"error", "unconfirmed"}:
            counts["issue:" + status] = counts.get("issue:" + status, 0) + 1

    def _block_sentence(self, row: dict[str, Any], run_id: str) -> bool:
        """Kira's text in the turn: it joins the turn's block when an operation follows it.

        Pictures, audio and anything else stay outside, where they are always seen.
        """
        return (row["kind"] == "assistant" and row["runId"] == run_id
                and not row.get("attachments") and not row.get("audio"))

    def _block_run(self, row: dict[str, Any]) -> str:
        """The run whose block this row can belong to (an operation or Kira's sentence), or ""."""
        run_id = row["runId"] if isinstance(row["runId"], str) else ""
        if run_id and (row["kind"] == "tool" or self._block_sentence(row, run_id)):
            return run_id
        return ""

    def _block_floor(self, position: int) -> int:
        """The first row whose block can change when rows from position on change.

        Blocks only span consecutive rows of one run that can belong to a block, and such a
        stretch holds at most one block, which starts where the stretch starts: the scan
        starts again there (found through the block's header), and nothing before it changes.
        """
        rows = self.rows
        index = min(position, len(rows))
        target = self._block_run(rows[index]) if index < len(rows) else ""
        while index > 0:
            previous = rows[index - 1]
            run_id = self._block_run(previous)
            if not run_id or (target and run_id != target):
                return index
            target = run_id
            if previous["toolGroupCount"]:
                header = self._serial_position(previous.get("_blockStart"))
                return header if header is not None else 0
            index -= 1
        return 0

    def _serial_position(self, serial: Any) -> int | None:
        if not isinstance(serial, int):
            return None
        position = bisect_left(self.rows, serial, key=self._serial_of)
        return position if position < len(self.rows) and self.rows[position].get("_serial") == serial else None

    def _blocks(self, first: int = 0) -> list[tuple[int, int, str]]:
        """One block per stretch of a turn's work: (first row, end, run).

        A block holds the run's operations and Kira's sentences between them. Anything
        else (the user's guidance during the turn, Team cards, notices, approvals) ends
        it, so it stays visible where it arrived. Sentences after the last operation stay
        outside: one of them is the final answer.
        """
        blocks: list[tuple[int, int, str]] = []
        index = first
        count = len(self.rows)
        while index < count:
            run_id = self._block_run(self.rows[index])
            if not run_id:
                index += 1
                continue
            end = index
            last_tool = -1
            while end < count and self._block_run(self.rows[end]) == run_id:
                if self.rows[end]["kind"] == "tool":
                    last_tool = end
                end += 1
            if last_tool >= 0:
                blocks.append((index, last_tool + 1, run_id))
                # Sentences after the last operation may still open the next block.
                index = last_tool + 1
            else:
                index = end
        return blocks

    # What a block's rows other than its header carry; a row that is not a header keeps the
    # header-only fields at their defaults, so only these can differ.
    MEMBER_FIELDS = ("toolGroupStart", "toolGroupCount", "toolGroupExpanded", "toolGroupHidden",
                     "toolGroupAttention", "toolGroupStatus", "stepHeading")
    STATUS_ORDER = ("error", "unconfirmed", "waiting", "running", "paused", "queued",
                    "unknown", "cancelled", "completed")

    def _refresh_tool_groups(self, first: int = 0) -> dict[int, list[str]]:
        """Derive one block per turn without replacing source rows or emitting model resets.

        Rows before ``first`` did not change: blocks are derived again from the start of the
        stretch that row belongs to, so a live turn of thousands of steps costs only its own
        block, not the whole chat.
        """
        changes: dict[int, list[str]] = {}
        floor = self._block_floor(first) if first else 0
        rows = self.rows
        blocks = self._blocks(floor)
        latest = {run_id: start for start, _end, run_id in blocks}
        counted: set[str] = set()
        if floor:
            # The run's operations that left the window belong to its first block shown,
            # which may come before the rows derived again.
            for run_id in {run_id for _start, _end, run_id in blocks if self._evicted_work.get(run_id)}:
                if any(row["toolGroupStart"] and row["runId"] == run_id for row in rows[:floor]):
                    counted.add(run_id)
        derived_rows: list[tuple[tuple[dict[str, Any], ...], int] | None] = [None] * (len(rows) - floor)
        for start, end, run_id in blocks:
            statuses: set[str] = set()
            kinds: dict[str, int] = {}
            issues: dict[str, int] = {}
            issue_offset = -1
            keys: list[tuple[tuple[str, str] | int, str]] = []
            expanded = False
            current = current_kind = current_state = ""
            for offset in range(end - start):
                member = rows[start + offset]
                if member["kind"] != "tool":
                    continue
                key = self._tool_group_key(member)
                member_status = self._tool_group_status(member["status"])
                keys.append((key, member_status))
                statuses.add(member_status)
                # An explicit choice survives later output deltas and unchanged statuses.
                expanded = expanded or self._tool_group_states.get(key, (False, ""))[0]
                if kind := member.get("receiptKind"):
                    kinds[kind] = kinds.get(kind, 0) + 1
                if member_status in {"error", "unconfirmed"}:
                    # A failed operation does not open the block (it may hold thousands of
                    # steps): the header counts it and a click opens the block at that step.
                    issues[member_status] = issues.get(member_status, 0) + 1
                    if issue_offset < 0:
                        issue_offset = offset
                if member_status in {"running", "waiting"}:
                    current = self.receipt_action(member)
                    current_kind = str(member.get("receiptKind") or "other")
                    current_state = member_status
            for key, member_status in keys:
                self._tool_group_states[key] = expanded, member_status
            attention = bool(statuses & {"error", "unconfirmed"})
            status = next(candidate for candidate in self.STATUS_ORDER if candidate in statuses)
            if run_id not in counted:
                counted.add(run_id)
                for entry, value in self._evicted_work.get(run_id, {}).items():
                    if entry.startswith("issue:"):
                        issues[entry[6:]] = issues.get(entry[6:], 0) + value
                    else:
                        kinds[entry] = kinds.get(entry, 0) + value
            note = next((str(rows[position]["body"]).strip() for position in range(end - 1, start - 1, -1)
                         if rows[position]["kind"] == "assistant"), None)
            shared = dict(self.GROUP_DEFAULTS)
            shared.update(toolGroupCount=end - start, toolGroupExpanded=expanded,
                          toolGroupAttention=attention, toolGroupStatus=status)
            header = dict(shared)
            # The counts change with every operation: only the header shows them, so only it changes.
            header.update(toolGroupStart=True, toolGroupKinds={kind: kinds[kind] for kind in self.TOOL_KIND_ORDER
                                                               if kind in kinds},
                          toolGroupCurrent=current, toolGroupCurrentKind=current_kind,
                          toolGroupCurrentState=current_state,
                          toolGroupNote=self._receipt_literal(note, 400) if note is not None else "",
                          toolGroupIssues={key: issues[key] for key in ("error", "unconfirmed") if key in issues},
                          toolGroupIssueOffset=issue_offset, toolGroupLatest=latest[run_id] == start)
            member = dict(shared, toolGroupHidden=not expanded)
            # A sentence inside a block is a heading there (stepHeading), on every row.
            variants = (dict(header, stepHeading=False), dict(header, stepHeading=True),
                        dict(member, stepHeading=False), dict(member, stepHeading=True))
            derived_rows[start - floor] = (variants, 0)
            for position in range(start + 1, end):
                derived_rows[position - floor] = (variants, 2)
            header_serial = rows[start].get("_serial")
            for position in range(start, end):
                rows[position]["_blockStart"] = header_serial
        if floor:
            # An earlier block of a run with a newer block here is no longer the run's latest.
            for run_id in latest:
                previous = self._latest_headers.get(run_id)
                at = self._source_at(previous) if previous is not None else None
                if at is not None and at < floor and previous is not None and previous["toolGroupLatest"]:
                    previous["toolGroupLatest"] = False
                    changes[at] = ["toolGroupLatest"]
        else:
            self._latest_headers = {}
        defaults = self.GROUP_DEFAULTS
        for position in range(floor, len(rows)):
            row = rows[position]
            choice = derived_rows[position - floor]
            if choice is None:
                if floor and not row["toolGroupCount"] and not row["toolGroupStart"]:
                    # Outside every block before and after: already at the defaults.
                    continue
                derived = defaults
            else:
                derived = choice[0][choice[1] + (row["kind"] == "assistant")]
            if not floor or row["toolGroupStart"] or derived["toolGroupStart"]:
                changed = [key for key, value in derived.items() if value != row.get(key)]
            else:
                # Neither was a header: the header-only fields are at their defaults on both.
                changed = [key for key in self.MEMBER_FIELDS if derived[key] != row.get(key)]
            if changed:
                row.update({key: derived[key] for key in changed})
                changes[position] = changed
            if derived["toolGroupLatest"]:
                self._latest_headers[str(row["runId"])] = row
        if not floor:
            self._prune_tool_group_states()
        return changes

    def _source_at(self, row: dict[str, Any]) -> int | None:
        """The position of a row in rows, or None once it left them."""
        position = bisect_left(self.rows, self._serial_of(row), key=self._serial_of)
        return position if position < len(self.rows) and self.rows[position] is row else None

    def _visible_rows(self) -> list[dict[str, Any]]:
        return [row for row in self.rows if not row.get("toolGroupHidden")]

    @staticmethod
    def _serial_of(row: dict[str, Any]) -> int:
        return int(row.get("_serial", -1))

    def _shown_at(self, row: dict[str, Any]) -> int | None:
        """The view's row showing this source row, or None while it is hidden."""
        position = bisect_left(self._view_rows, self._serial_of(row), key=self._serial_of)
        return position if position < len(self._view_rows) and self._view_rows[position] is row else None

    def _hide_shown(self, rows: list[dict[str, Any]]) -> None:
        positions = sorted(position for row in rows if (position := self._shown_at(row)) is not None)
        # Contiguous stretches leave the view together, the last one first.
        stretches: list[list[int]] = []
        for position in positions:
            if stretches and stretches[-1][1] == position - 1:
                stretches[-1][1] = position
            else:
                stretches.append([position, position])
        for first, last in reversed(stretches):
            self.beginRemoveRows(QModelIndex(), first, last)
            del self._view_rows[first:last + 1]
            self.endRemoveRows()

    def _show_rows(self, rows: list[dict[str, Any]], inserted: set[int]) -> None:
        """Insert source rows that follow one another (no row between them) into the view."""
        rows = [row for row in rows if self._shown_at(row) is None]
        if not rows:
            return
        position = bisect_left(self._view_rows, self._serial_of(rows[0]), key=self._serial_of)
        self.beginInsertRows(QModelIndex(), position, position + len(rows) - 1)
        self._view_rows[position:position] = rows
        self.endInsertRows()
        inserted.update(id(row) for row in rows)

    def _emit_role_changes(self, changes: dict[int, list[str]], *,
                           appended: dict[str, Any] | None = None) -> None:
        """Publish source-row changes to the view: steps shown or hidden, then changed roles."""
        if self._batch_depth:
            return
        inserted: set[int] = set()
        toggled = sorted(position for position, fields in changes.items()
                         if "toolGroupHidden" in fields and self.rows[position] is not appended)
        index = 0
        while index < len(toggled):
            end = index + 1
            hide = bool(self.rows[toggled[index]]["toolGroupHidden"])
            while (end < len(toggled) and toggled[end] == toggled[end - 1] + 1
                   and bool(self.rows[toggled[end]]["toolGroupHidden"]) == hide):
                end += 1
            stretch = [self.rows[position] for position in toggled[index:end]]
            if hide:
                self._hide_shown(stretch)
            else:
                self._show_rows(stretch, inserted)
            index = end
        if appended is not None and not appended.get("toolGroupHidden"):
            self._show_rows([appended], inserted)
        for position, fields in sorted(changes.items()):
            row = self.rows[position]
            if row is appended or id(row) in inserted:
                continue
            shown = self._shown_at(row)
            if shown is None:
                continue
            roles = [int(Qt.ItemDataRole.UserRole) + self.FIELDS.index(key)
                     for key in dict.fromkeys(fields)]
            self.dataChanged.emit(self.index(shown), self.index(shown), roles)

    @Slot(int, result=int)
    def sourceRow(self, shown: int) -> int:
        """The source row (as in rows) of a row of the view, or -1."""
        if not 0 <= shown < len(self._view_rows):
            return -1
        serial = self._serial_of(self._view_rows[shown])
        position = bisect_left(self.rows, serial, key=self._serial_of)
        return position if position < len(self.rows) and self.rows[position] is self._view_rows[shown] else -1

    @Slot(int, result=int)
    def shownRow(self, index: int) -> int:
        """The view's row of a source row, or -1 while it is hidden in a closed block."""
        if self._batch_depth or not 0 <= index < len(self.rows):
            return -1
        shown = self._shown_at(self.rows[index])
        return -1 if shown is None else shown

    def append(self, **fields: Any) -> int:
        evicting = len(self.rows) >= self.MAX_ROWS
        if evicting:
            # A live chat at the limit lets a stretch of its oldest rows go at once, so the
            # view is not reshaped (and the oldest block re-derived) for every new row.
            chunk = max(1, self.MAX_ROWS // 20) if self._chunked_eviction else 1
            count = 1 if self._batch_depth else min(len(self.rows), chunk)
            evicted = self.rows[:count]
            del self.rows[:count]
            if not self._batch_depth:
                self._hide_shown(evicted)
            for row in evicted:
                self._count_evicted(row)
            self.omitted += count
        position = len(self.rows)
        row = {field: fields.get(field, "") for field in self.FIELDS}
        row["attachments"] = [dict(item) for item in fields.get("attachments", [])[:4]
                              if isinstance(item, dict)]
        # Audio a voice model read aloud: the saved file and its receipt, played in the conversation.
        row["audio"] = dict(fields["audio"]) if isinstance(fields.get("audio"), dict) else {}
        row["body"] = self.bounded(str(row["body"]))
        if not (self._batch_depth and isinstance(row["raw"], DeferredRaw)):
            row["raw"] = self.bounded(str(row["raw"]))
        row["outputExpanded"] = False
        row["receiptExpanded"] = False
        row.update(self.GROUP_DEFAULTS)
        row["_receiptEvidence"] = {
            **self._receipt_evidence(str(row["title"]), fields.get("toolArguments"), result=False),
            **self._receipt_evidence(str(row["title"]), fields.get("toolResult"), result=True),
        }
        if self._batch_depth:
            row["previewBody"] = ""
            row["previewTruncated"] = False
            row.update(self.RECEIPT_DEFAULTS)
        else:
            row.update(self._preview_fields(row))
            row.update(self._receipt_fields(row))
        self._tool_group_token += 1
        row["_toolGroupToken"] = self._tool_group_token
        self._serial += 1
        row["_serial"] = self._serial
        self.rows.append(row)
        self._find_index[(str(row["runId"]), str(row["kind"]), str(row["toolId"]))] = self.omitted + position
        if self._batch_depth:
            changes: dict[int, list[str]] = {}
        elif evicting:
            changes = self._refresh_tool_groups()
        elif row["kind"] == "tool":
            changes = self._refresh_tool_groups(position)
        else:
            # Anything but an operation ends up outside every block, and blocks before it keep
            # their rows: an operation after it is what can open or extend one.
            changes = {}
        self._emit_role_changes(changes, appended=row)
        return position

    def find(self, run_id: str, kind: str, tool_id: str = "") -> int | None:
        abs_index = self._find_index.get((run_id, kind, tool_id))
        if abs_index is not None:
            index = abs_index - self.omitted
            if 0 <= index < len(self.rows):
                row = self.rows[index]
                if row["runId"] == run_id and row["kind"] == kind and row["toolId"] == tool_id:
                    return index
        return None

    def update(self, index: int, **fields: Any) -> None:
        if not 0 <= index < len(self.rows):
            return
        name = str(fields.get("title", self.rows[index]["title"]))
        previous_evidence = (self.rows[index].get("_receiptEvidence", {})
                             if name == self.rows[index]["title"]
                             and fields.get("kind", self.rows[index]["kind"]) == "tool" else {})
        evidence = {
            **previous_evidence,
            **self._receipt_evidence(name, fields.get("toolArguments"), result=False),
            **self._receipt_evidence(name, fields.get("toolResult"), result=True),
        }
        # Presentation state belongs to this model, not incoming event payloads.
        fields = {key: value for key, value in fields.items()
                  if key in self.FIELDS and key not in {
                      "previewBody", "previewTruncated", "outputExpanded", *self.GROUP_DEFAULTS,
                      *self.RECEIPT_DEFAULTS, "receiptExpanded"}}
        if "body" in fields:
            fields["body"] = self.bounded(str(fields["body"]))
        if "raw" in fields and not (self._batch_depth and isinstance(fields["raw"], DeferredRaw)):
            fields["raw"] = self.bounded(str(fields["raw"]))
        group_changed = (not self._batch_depth
                         and (self.rows[index]["kind"] == "tool" or fields.get("kind") == "tool")
                         and any(key in fields and fields[key] != self.rows[index][key]
                                 for key in ("kind", "runId", "toolId", "status")))
        identity_changed = any(key in fields for key in ("runId", "kind", "toolId"))
        self.rows[index].update(fields)
        if identity_changed:
            row = self.rows[index]
            self._find_index[(str(row["runId"]), str(row["kind"]), str(row["toolId"]))] = self.omitted + index
        self.rows[index]["_receiptEvidence"] = evidence
        if not self._batch_depth:
            receipt = self._receipt_fields(self.rows[index])
            # A tool identified later (a Codex call naming a Kira tool) changes its group's summary.
            group_changed = group_changed or (self.rows[index]["kind"] == "tool"
                                              and receipt["receiptKind"] != self.rows[index]["receiptKind"])
            # What the block shows as in progress follows the operation's own receipt.
            group_changed = group_changed or (self.rows[index]["kind"] == "tool"
                                              and self.rows[index]["toolGroupCount"] > 0
                                              and any(receipt[key] != self.rows[index][key]
                                                      for key in ("receiptLabel", "receiptTarget", "receiptCode")))
            fields.update({key: value for key, value in receipt.items()
                           if value != self.rows[index][key]})
            self.rows[index].update(receipt)
            if "body" in fields or "kind" in fields:
                preview = self._preview_fields(self.rows[index])
                fields.update({key: value for key, value in preview.items()
                               if value != self.rows[index][key]})
                self.rows[index].update(preview)
        # A sentence inside a block is its note; pictures or audio take it out of the block.
        group_changed = group_changed or (not self._batch_depth and self.rows[index]["kind"] == "assistant"
                                          and (self.rows[index]["toolGroupCount"] > 0
                                               and "body" in fields
                                               or "attachments" in fields or "audio" in fields))
        changes = self._refresh_tool_groups(index) if group_changed else {}
        if fields and not self._batch_depth:
            changes[index] = [*fields, *changes.get(index, [])]
        self._emit_role_changes(changes)

    def remove(self, index: int) -> None:
        """Drop one row that turned out to show nothing (a reply with no text at all)."""
        if not 0 <= index < len(self.rows):
            return
        removed = self.rows.pop(index)
        if not self._batch_depth:
            self._hide_shown([removed])
        self._rebuild_find_index()
        changes = {} if self._batch_depth else self._refresh_tool_groups()
        self._emit_role_changes(changes)

    @Slot(int, bool)
    def setToolGroupExpanded(self, index: int, expanded: bool) -> None:
        if self._batch_depth:
            self._refresh_tool_groups()
        if not 0 <= index < len(self.rows) or not self.rows[index]["toolGroupCount"]:
            return
        if self.rows[index]["toolGroupExpanded"] == expanded:
            return
        start = index
        while not self.rows[start]["toolGroupStart"]:
            start -= 1
        for row in self.rows[start:start + self.rows[start]["toolGroupCount"]]:
            if row["kind"] == "tool":
                self._tool_group_states[self._tool_group_key(row)] = (
                    expanded, self._tool_group_status(row["status"]))
        self._emit_role_changes(self._refresh_tool_groups(start))

    @Slot(int, bool)
    def setReceiptExpanded(self, index: int, expanded: bool) -> None:
        if not 0 <= index < len(self.rows) or self.rows[index]["kind"] != "tool":
            return
        if self.rows[index]["receiptExpanded"] == expanded:
            return
        self.rows[index]["receiptExpanded"] = expanded
        self._emit_role_changes({index: ["receiptExpanded"]})

    @Slot(int, bool)
    def setOutputExpanded(self, index: int, expanded: bool) -> None:
        if not 0 <= index < len(self.rows) or self.rows[index]["kind"] != "tool":
            return
        if self.rows[index]["outputExpanded"] == expanded:
            return
        self.rows[index]["outputExpanded"] = expanded
        self._emit_role_changes({index: ["outputExpanded"]})

    def plain_text(self) -> str:
        return "\n\n".join(f"{row['title']}\n{row['body']}" for row in self.rows)
