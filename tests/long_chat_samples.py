"""Invented long chats with the shapes of real ones, and a fake service that replays them.

Nothing here comes from a real conversation: the texts are made up. The shapes are those of
long chats recorded by Kira: thousands of tool rounds with Kira's sentences between them,
failed commands, replies without text, guidance during the turn, Team cards, a picture, an
interrupted turn and a turn closed while the service was shutting down, and a long request
written by the user right before the end.
"""

from __future__ import annotations

from typing import Any

Json = dict[str, Any]

PROJECT = "long-project"
SESSION = "long-session"
LONG_REQUEST = "\n".join(
    f"Punto {number}: controlla la cartella dei risultati e annota cosa manca, con un esempio per ogni caso."
    for number in range(60))


def picture(view: Any) -> Json:
    """A small picture in the profile's private cache, as the service leaves it."""
    import hashlib

    from PySide6.QtGui import QImage

    directory = view.paths.data / "image-attachments"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "00000000-0000-4000-8000-000000000001.png"
    if not path.exists():
        image = QImage(64, 36, QImage.Format.Format_RGB32)
        image.fill(0xff225588)
        image.save(str(path), "PNG")
        path.chmod(0o400)
    return {"id": path.stem, "name": "grafico.png", "mime": "image/png", "width": 64, "height": 36,
            "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


class Run:
    def __init__(self, run_id: str, created: str) -> None:
        self.row: Json = {"id": run_id, "session_id": SESSION, "project_id": PROJECT, "request_id": run_id,
                          "prompt": "", "state": "completed", "created_at": created, "updated_at": created,
                          "last_seq": 0, "error": None, "outcome": None}
        self.events: list[Json] = []

    def add(self, kind: str, payload: Json) -> None:
        self.row["last_seq"] += 1
        self.events.append({"run_id": self.row["id"], "seq": self.row["last_seq"], "type": kind,
                            "timestamp": self.row["created_at"], "payload": payload})

    def tool_round(self, number: int, *, sentence: str = "", failed: bool = False,
                   tool_id: str | None = None) -> None:
        """One request of Kira's tool loop: optional words, one command, its result, usage."""
        item = f"{self.row['id']}:{number}"
        if sentence:
            half = len(sentence) // 2
            self.add("message.delta", {"content": sentence[:half], "item_id": item})
            self.add("message.delta", {"content": sentence[half:], "item_id": item})
            self.add("message.completed", {"content": sentence, "item_id": item})
        else:
            # A request that only asked for a tool: an empty reply, sometimes a blank delta.
            if number % 7 == 0:
                self.add("message.delta", {"content": "\n", "item_id": item})
            self.add("message.completed", {"content": "", "item_id": item})
        tool = tool_id or f"{self.row['id']}-t{number}"
        argv = ["bash", "-lc", f"python3 analizza.py dati/parte-{number:04d}.csv --riepilogo"]
        self.add("tool.started", {"tool_id": tool, "name": "run_command",
                                  "arguments": {"argv": argv, "description": f"Analizza la parte {number}"}})
        result: Json = {"ok": not failed, "exit_code": 1 if failed else 0, "argv": argv,
                        "stdout": "" if failed else f"righe: {number * 3}\nfatto\n",
                        "stderr": "Errore: valore mancante\n" if failed else ""}
        self.add("tool.completed", {"tool_id": tool, "name": "run_command", "result": result})
        self.add("backend.notice", {"message": "claude_api tool results returned to model"})
        self.add("usage", {"input_tokens": 20_000 + number, "output_tokens": 120, "cached_input_tokens": 18_000,
                           "round": number})
        self.add("context.status", {"used_tokens": 20_000 + number, "context_window": 1_000_000})


def long_chat(*, turns: int = 4, rounds: int = 1500, view: Any = None,
              failures: bool = True) -> tuple[Json, list[Json]]:
    """A session and its runs, each run with its events (about 9 events per tool round)."""
    session: Json = {"id": SESSION, "project_id": PROJECT, "backend": "claude_api", "model": "claude-opus-5-5",
                     "title": "Analisi lunga", "settings": {"tools": True}, "created_at": "2026-12-01T09:00:00Z"}
    runs: list[Run] = []
    for turn in range(turns):
        run = Run(f"run-{turn:02d}", f"2026-12-0{1 + turn % 9}T{9 + turn % 12:02d}:00:00Z")
        last = turn == turns - 1
        run.add("run.state", {"state": "running"})
        run.add("message.user", {"content": LONG_REQUEST if last else f"Continua con il lotto {turn}."})
        run.add("context.supplied", {"content": "Contesto inventato"})
        for number in range(rounds):
            sentence = f"Passo {number}: guardo la parte {number} e confronto i risultati." if number % 9 == 0 else ""
            run.tool_round(number, sentence=sentence, failed=failures and number % 41 == 5)
            for _ in range(3):
                run.add("reasoning.summary.delta", {"source": "provider_summary", "provider": "claude_api",
                                                    "item_id": f"r{number}", "content": "Ragiono sul passo. "})
            if number == rounds // 3:
                run.add("message.user", {"content": "Salta la parte 7, per favore.", "source": "steer",
                                         "request_id": f"g{turn}", "delivery_state": "provider_accepted"})
            if number == rounds // 2 and turn == 1:
                run.add("team.delegation", {"team_id": "team-1", "delegation_id": f"d{turn}", "state": "completed",
                                            "goal": "Verifica i dati", "summary": "Tutto in ordine."})
        attachments = [picture(view)] if view is not None and turn == 0 else []
        run.add("message.completed", {"content": f"Ho finito il lotto {turn}: tutto annotato in `note.md`.",
                                      "item_id": f"{run.row['id']}:fine", "attachments": attachments})
        if turn == 1:
            # Stopped by the user in the middle of a command.
            run.add("tool.started", {"tool_id": "interrupted", "name": "run_command",
                                     "arguments": {"argv": ["sleep", "600"]}})
            run.add("run.state", {"state": "interrupted", "error": "Interrotto dall'utente"})
            run.row["state"] = "interrupted"
        elif turn == turns - 2:
            # Closed by "Quit when it has finished" while the service was draining.
            run.add("backend.notice", {"message": "Service is draining; the turn ends after this step.",
                                       "level": "warning"})
            run.add("run.state", {"state": "completed"})
        else:
            run.add("run.state", {"state": "completed"})
        runs.append(run)
    rows = []
    for run in runs:
        run.row["events"] = run.events
        rows.append(run.row)
    return session, rows


def serve(view: Any, session: Json, runs: list[Json], *, page: int = 1000) -> list[str]:
    """Answer the chat's requests as the service does, from the invented runs; nothing else."""
    by_id = {run["id"]: run for run in runs}
    calls: list[str] = []

    def request(method: str, params: Json | None = None, done: Any = None, failed: Any = None,
                **_kwargs: Any) -> bool:
        calls.append(method)
        params = params or {}
        if method == "session.snapshot" and done:
            done({"session": dict(session), "runs": [{k: v for k, v in run.items() if k != "events"}
                                                     for run in runs], "artifacts": []})
        elif method == "run.subscribe" and done:
            events = [event for event in by_id[params["run_id"]]["events"] if event["seq"] > params["after_seq"]]
            done({"events": events[:page], "has_more": len(events) > page})
        return True

    view.client.request = request
    return calls


def open_long_chat(view: Any, session: Json, runs: list[Json]) -> None:
    """Show the project and open the chat the way a click on it does."""
    view._project = {"id": PROJECT, "name": "Progetto lungo", "root": str(view.paths.data),
                     "permission": "read_only", "memory": {}}
    view._projects = [view._project]
    view._sessions = [dict(session)]
    view._connected_value = True
    serve(view, session, runs)
    view.selectSession(SESSION)
