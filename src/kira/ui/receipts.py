"""What a tool receipt shows, without Qt: the window's transcript and Kira Terminal share it.

Only the small fields a receipt displays are derived from a recorded tool call: the
operation's label, its target (path, command, query), its state and a known error
explained in the interface language. Recorded data stays as the service wrote it.
"""

import json
import shlex
from typing import Any

from kira.domain.command_description import clean_command_description
from kira.ui.presentation import tr
from kira.ui.service_errors import tool_error_summary


class Receipts:
    """Receipt fields of a transcript row; the window's TranscriptModel inherits them."""

    RECEIPT_DEFAULTS: dict[str, Any] = {
        "receiptLabel": "", "receiptTarget": "", "receiptError": "", "receiptState": "",
        # What the operation did, for compact summaries: read, write, search, command, web or other.
        "receiptKind": "",
        # The label is the command itself (shown in the code font), not a name for the operation.
        "receiptCode": False,
    }
    # Claude Code and Codex report native tools under their provider prefixes;
    # backends record these literal summary keys beside the provider input.
    CLAUDE_CODE_PREFIX = "claude_code."
    CODEX_PREFIX = "codex."
    CLAUDE_CODE_TARGETS = {"Read": "path", "Write": "path", "Edit": "path", "MultiEdit": "path",
                           "NotebookEdit": "path", "NotebookRead": "path", "LS": "path",
                           "Bash": "command", "Glob": "pattern", "Grep": "pattern",
                           "WebFetch": "url", "WebSearch": "query"}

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
        elif name in {"kira_cloud.image_generation", "kira_cloud.audio_generation",
                      "openai_api.image_generation", "openai_api.audio_generation"}:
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
        "openai_api.image_generation": lambda: tr("Generazione dell’immagine"),
        "openai_api.audio_generation": lambda: tr("Lettura ad alta voce"),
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
