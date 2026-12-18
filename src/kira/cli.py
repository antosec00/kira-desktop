"""Stable GUI and diagnostic command entry point."""

import argparse
import asyncio
import json
import sys
import uuid
from typing import Any

from kira import __version__
from kira.console import json_ascii, prepare_output
from kira.domain.contracts import KiraError

# Every provider the service routes (service/provider_routing.py BACKENDS); a test
# keeps the two lists equal, so a new provider cannot be left out of the report.
# OpenRouter (with your own key) comes last, never next to Kira Cloud.
DOCTOR_BACKENDS = ("ollama", "codex", "openai_chatgpt", "deepseek_account", "deepseek_web",
                   "claude_code", "google_cloud", "kira_cloud", "openai_compatible", "kira_local",
                   "claude_api", "openrouter")


def error_report(exc: BaseException) -> dict[str, Any]:
    """A stable machine-readable error; an exception without text still says what failed."""
    if isinstance(exc, KiraError):
        code, fallback = exc.code, "The Kira service rejected the request"
    elif isinstance(exc, TimeoutError):
        code, fallback = "TIMEOUT", "The Kira service did not answer in time"
    elif isinstance(exc, (ConnectionError, FileNotFoundError)):
        code, fallback = "UNAVAILABLE", "The Kira service is not reachable"
    elif isinstance(exc, PermissionError):
        code, fallback = "PERMISSION_DENIED", "Permission denied"
    elif isinstance(exc, (ValueError, TypeError)):
        code, fallback = "INVALID_ARGUMENT", "Invalid value"
    else:
        code, fallback = "FAILED", "The command failed"
    return {"code": code, "message": str(exc) or fallback}


def print_error(exc: BaseException) -> int:
    print(json.dumps({"error": error_report(exc)}, ensure_ascii=json_ascii(sys.stderr)), file=sys.stderr)
    return 1


#: ``kira stop-service --update`` while a window of Kira Desktop uses the service (as kira update).
WINDOW_OPEN_MESSAGE = "Kira Desktop is open: update it from its window, or close it and try again"


async def _windows_connected(client: Any) -> int:
    """The windows of Kira Desktop a service of another version counts (0 if it cannot say)."""
    try:
        counts = (await client.request("service.clients", {}, timeout=10)).get("clients", {})
    except (KiraError, OSError, TimeoutError, AttributeError):
        return 0
    windows = counts.get("window") if isinstance(counts, dict) else 0
    return windows if type(windows) is int and windows > 0 else 0


async def stop_service(for_update: bool = False) -> dict[str, Any]:
    """Ask a running service of any version to stop; never start one to stop it.

    ``for_update`` stops it as ``kira update`` does (the installation command uses it before
    it replaces Kira): refused with ``WINDOW_OPEN`` while a window of Kira Desktop is connected.
    """
    from kira.client import Client

    client = Client()
    try:
        hello = await client.connect(same_version=False)
    except (FileNotFoundError, ConnectionRefusedError):
        return {"stopping": False, "running": False, "message": "Kira service is not running"}
    same = hello.get("app_version") == __version__
    # The service's log names who asked; a service of another version may not know the field.
    params = {"origin": "update" if for_update else "stop_service"} if same else {}
    try:
        if for_update and not same and await _windows_connected(client):
            # The service of this version refuses by itself (origin "update"); another one is asked.
            raise KiraError("WINDOW_OPEN", WINDOW_OPEN_MESSAGE)
        result = dict(await client.request("service.shutdown", params))
    finally:
        await client.close()
    if hello.get("app_version") != __version__:
        result["service_version"] = hello.get("app_version")
    return result


#: The first argument the `kira` wrappers (Linux package, Windows kira.cmd) put before the
#: person's own: the same program, started as Kira Terminal.
TERMINAL_ENTRY = "--kira-entry=terminal"
#: The Windows Start menu's «Kira Terminal»: Kira Terminal in a terminal window of its own.
TERMINAL_WINDOW_ENTRY = "--kira-entry=terminal-window"


def terminal_main(argv: list[str] | None = None) -> int:
    """The `kira` command: Kira Terminal, with every subcommand of `kira-desktop`."""
    return main(argv, entry="terminal")


def desktop_only(feature: str) -> int:
    """A feature of the window asked for in Kira Terminal alone: one sentence, no trace."""
    from kira.terminal.desktop_only import desktop_only_text
    from kira.terminal.text_language import apply_language

    apply_language()
    print(desktop_only_text(feature), file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, entry: str = "desktop") -> int:
    from kira.domain.edition import is_terminal, window_available

    prepare_output()  # never a crash for a character; the Windows console's colors (kira.console)

    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == [TERMINAL_WINDOW_ENTRY]:
        if sys.platform == "win32":
            from kira.terminal.window import open_terminal_window

            return open_terminal_window()
        arguments = [TERMINAL_ENTRY, *arguments[1:]]  # elsewhere the menu opens the terminal itself
    if arguments[:1] == [TERMINAL_ENTRY]:
        arguments, entry = arguments[1:], "terminal"
    # Kira Terminal alone has no window: whatever the entry, the terminal is what opens.
    window = window_available()
    terminal = entry == "terminal" or not window
    parser = argparse.ArgumentParser(
        prog="kira" if terminal else "kira-desktop",
        description=("Kira Terminal: Kira in this terminal." if not window else
                     "Kira Terminal: Kira in this terminal. The window is kira-desktop." if terminal else
                     "Kira Desktop: the window. Kira in the terminal is kira."))
    parser.add_argument("--version", action="version",
                        version=f"Kira Terminal {__version__}" if terminal else f"Kira Desktop {__version__}")
    talk = parser.add_argument_group("Kira Terminal")
    talk.add_argument("-c", "--continue", "--continua", dest="continue_last", action="store_true",
                      help="Continue the latest chat of this folder's project")
    talk.add_argument("-p", "--prompt", dest="prompt", nargs="?", const="-", default=None, metavar="TEXT",
                      help="Send one request and print Kira's answer (also reads standard input)")
    talk.add_argument("--json", dest="as_json", action="store_true", help="With -p: print one JSON object")
    talk.add_argument("--consenti", "--allow", dest="allow", action="store_true",
                      help="With -p: allow the decisions Kira asks for (refused otherwise)")
    talk.add_argument("--modello", "--model", dest="model", default="", metavar="MODEL",
                      help="With -p: the model to use, or provider:model")
    talk.add_argument("--terminale", "--terminal", dest="terminal", action="store_true",
                      help="Open Kira Terminal (the default of kira)")
    talk.add_argument("--finestra", "--window", dest="window", action="store_true",
                      help="Open the window (the default of kira-desktop)")
    parser.add_argument(
        "--spotlight",
        action="store_true",
        help="Toggle or open the Ambient Spotlight overlay over the active desktop window",
    )
    parser.add_argument(
        "--background",
        action="store_true",
        help="Start next to the clock with the window hidden (used when Kira starts with the computer)",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("service", help="Run the authoritative service in the foreground")
    sub.add_parser("spotlight", help="Toggle or open the Ambient Spotlight overlay")
    rpc = sub.add_parser("rpc", help="Send a v1 IPC request (JSON output)")
    rpc.add_argument("method")
    rpc.add_argument("params", nargs="?", default="{}")
    sub.add_parser("doctor", help="Report real service, provider and resource status")
    diagnostics = sub.add_parser("diagnostics", help="Show privacy-filtered local diagnostics")
    diagnostics.add_argument("--export", action="store_true", help="Save a private JSON report")
    actions = sub.add_parser("actions", help="List explicit native desktop actions")
    actions.add_argument("query", nargs="?", default="")
    actions.add_argument("--project", help="Project identifier for project-specific actions")
    workspace = sub.add_parser("workspace", help="Inspect or explicitly open a saved project workspace")
    workspace.add_argument("project_id")
    workspace.add_argument("--open", action="store_true", help="Request the saved native tools")
    workspace.add_argument("--request-id", help="Reuse an explicit ID to reconcile a prior open request")
    stop = sub.add_parser("stop-service", help="Stop an idle service safely before an upgrade, "
                          "including a service of another version")
    stop.add_argument("--update", dest="for_update", action="store_true",
                      help="Stop it as kira update does: refused (WINDOW_OPEN) while Kira Desktop is open")
    sub.add_parser("browser-install", help="Download Kira's isolated Chromium engine for the selected profile")
    sub.add_parser("update", aliases=["aggiorna"],
                   help="Download and verify the new version of this Kira, then install it after a confirmation")
    sub.add_parser("service-stopped", help="Record why the service stopped (run by the systemd unit after a stop)")
    args = parser.parse_args(arguments)
    if (args.as_json or args.allow or args.model) and args.prompt is None:
        # Script options never open a window or a terminal by themselves, with either name.
        parser.error("--json, --consenti and --modello work with -p")
    if not window:
        # The window's own ways in: a clear sentence instead of a failure to load Qt.
        for asked, feature in ((args.window, "window"), (args.spotlight or args.command == "spotlight", "spotlight"),
                               (args.background, "background")):
            if asked:
                return desktop_only(feature)
    if args.command == "browser-install" and is_terminal():
        return desktop_only("browser_install")
    if args.command in {"update", "aggiorna"}:
        from kira.terminal.text_language import apply_language
        from kira.terminal.update import main as update_main

        apply_language()
        return update_main()
    if args.command is None and not args.spotlight and not args.background and not args.window and (
            terminal or args.terminal or args.continue_last or args.prompt is not None):
        from kira.terminal import libraries_missing, main as terminal_run

        missing = libraries_missing()
        if missing:
            print(missing, file=sys.stderr)
            return 1
        return terminal_run(continue_last=args.continue_last, prompt=args.prompt, as_json=args.as_json,
                            allow=args.allow, model=args.model)
    if args.command == "service-stopped":
        from kira.domain.paths import Paths
        from kira.domain.service_stop import save_stop_record
        try:
            save_stop_record(Paths.from_env().state)
        except (OSError, ValueError, KiraError) as exc:
            return print_error(exc)
        return 0
    if args.command == "browser-install":
        from kira.tools.browser_install import install_browser
        try:
            return install_browser()
        except (KiraError, OSError, RuntimeError, ValueError) as exc:
            return print_error(exc)
    if args.command == "service":
        from kira.service.server import main as service_main
        service_main()
        return 0
    if args.spotlight or args.command == "spotlight":
        from kira.client import Client
        from kira.domain.ambient import inspect_active_window, read_os_primary_selection

        win_info = inspect_active_window()
        sel_text = read_os_primary_selection()

        async def _try_toggle_running_ui() -> int:
            client = Client()
            try:
                await client.connect()
            except (FileNotFoundError, ConnectionRefusedError, KiraError, OSError):
                return 0
            try:
                res = await client.request(
                    "ambient.toggle",
                    {
                        "app_name": win_info.get("app_name", ""),
                        "window_title": win_info.get("window_title", ""),
                        "selection": sel_text,
                    },
                )
                return int(res.get("delivered") or 0)
            except Exception:
                return 0
            finally:
                await client.close()

        delivered = asyncio.run(_try_toggle_running_ui())
        if delivered > 0:
            return 0
        from kira.ui.app import main as ui_main
        return ui_main(spotlight=True) or 0
    # Reject malformed arguments before any service is started.
    params: dict[str, Any] = {}
    if args.command == "rpc":
        try:
            params = json.loads(args.params)
        except json.JSONDecodeError as exc:
            rpc.error(f"params must be a JSON object: {exc.msg}")
        if not isinstance(params, dict):
            rpc.error("params must be a JSON object")
    if args.command == "workspace" and args.request_id and not args.open:
        workspace.error("--request-id requires --open")
    if args.command in {"rpc", "doctor", "stop-service", "diagnostics", "actions", "workspace"}:
        from kira.client import Client, ensure_service

        async def invoke() -> dict:
            if args.command == "stop-service":
                return await stop_service(args.for_update)
            # An update that is ending is waited for, a few seconds; said on stderr (stdout is JSON).
            from kira.domain.paths import Paths
            from kira.domain.updating import after_update

            await after_update(Paths.from_env(), ensure_service,
                               say=lambda text: print(text, file=sys.stderr, flush=True))
            async with Client() as client:
                if args.command == "doctor":
                    report = {"service": await client.request("hello"),
                              "resources": await client.request("system.resources")}
                    for backend in DOCTOR_BACKENDS:
                        # One unavailable provider must not hide the others.
                        try:
                            report[backend] = await client.request("backend.discover",
                                                                   {"backend": backend})
                        except (KiraError, OSError) as exc:
                            report[backend] = {"available": False, "error": error_report(exc)}
                    return report
                if args.command == "diagnostics":
                    return await client.request("diagnostics.export" if args.export
                                                else "system.diagnostics")
                if args.command == "actions":
                    parameters = {"query": args.query}
                    if args.project:
                        parameters["project_id"] = args.project
                    return await client.request("desktop.actions", parameters)
                if args.command == "workspace":
                    parameters = {"project_id": args.project_id}
                    if args.open:
                        parameters["request_id"] = args.request_id or str(uuid.uuid4())
                    return await client.request("workspace.launch" if args.open else "workspace.get",
                                                parameters)
                return await client.request(args.method, params)

        try:
            print(json.dumps(asyncio.run(invoke()), indent=2, ensure_ascii=json_ascii()))
        except Exception as exc:
            return print_error(exc)
        return 0
    from kira.ui.app import main as ui_main
    return ui_main(background=args.background) or 0


if __name__ == "__main__":
    raise SystemExit(main())
