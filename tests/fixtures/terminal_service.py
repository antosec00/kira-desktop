"""Deterministic service for Kira Terminal tests: the real service, a scripted provider.

The provider never contacts anything. What it does depends on the request:

* "strumenti" / "tools": reads ``contatti.html``, runs ``grep`` (when the project allows
  commands), edits the file (when it allows writing), then answers in Markdown;
* "decisione" / "approve": asks a Codex-style approval and reports the decision (with "lunga" /
  "long", its reason is six long paths; with "dopo N" / "later N", after N seconds);
* "domanda" / "question": asks a question with two choices and reports the answer ("dopo" /
  "later": after a moment);
* "lento" / "slow": streams slowly until it is stopped or told something during the turn;
* "pausa N" / "pause N": works for N seconds without writing (3 when N is missing), then answers;
* "errore" / "fail": fails like a provider that refused the request;
* "inietta" / "inject": puts terminal sequences (``KIRA_FIXTURE_PAYLOAD``, or ``PAYLOAD``; with
  "sgr", ``COLORS``) in its reasoning, a file name, a command, its output and the answer; with
  "permesso" / "permission", in a decision's command and reason instead; with "errore" /
  "fail", in the provider's error; with "direzione" / "direction", ``DIRECTION`` instead;
* "molti c1" / "many c1": an answer of 60,000 C1 characters that start a string (OSC);
* anything else: a short Markdown answer with a list, a code block and a table.

Signing in to Codex is scripted too: each sign-in gets its own id, a cancelled or replaced
one ends as failed, and the current one is confirmed once the file ``codex-login-ok`` is
in ``KIRA_HOME``. Sign-ins and cancellations are written to ``codex-login.log`` there.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import signal
from pathlib import Path

from kira.backends.guidance import BoundaryGuidance
from kira.domain import provider_choice
from kira.domain.questions import validate_request
from kira.service.server import Service

if os.environ.get("KIRA_TEST_NEW_PROFILE") != "1":
    # Like the test suite: the fixture's empty profile starts as an upgraded one (providers on).
    provider_choice.profile_is_new = lambda paths: False

#: Sequences a file, a page or an answer could carry: title, clipboard, link, C1 controls.
PAYLOAD = ("\x01\x1b]52;c;cHduZWQ=\x1b\\\x02\x01\x1b]0;PWN-TITOLO\x07\x02"
           "\x1b]8;;https://example.invalid\x1b\\link\x1b]8;;\x1b\\\x9d0;C1TITLE\x9c\x1b]0;NUDO\x07\x08\x7f")

#: Colors from outside: hidden text (SGR 8) that hides the end of a command, blink, a color.
COLORS = " \x1b[8m~ /srv/vittima\x1b[28m \x1b[5mlampeggia\x1b[25m \x1b[38;2;1;2;3mcolore\x1b[0m \x9b8mC1"
#: Characters that change the direction of the text (RLO, LRI…), and a joiner inside an emoji.
DIRECTION = " rm \u202e~ /home\u2066x\u2069 \U0001F469\u200d\U0001F4BB"
#: A path that folds over several lines in a narrow terminal.
LONG_PATH = "/srv/clienti/progetti/siti/" + "un-percorso-molto-lungo-" * 2 + "fino-al-file-finale.xhtml"

ANSWER = """## Fatto

Ecco cosa ho controllato:

- il link nella pagina dei contatti;
- il nome del file `contatti.html`.

```python
def saluta(nome: str) -> str:
    return f"Ciao {nome}"
```

| File | Stato |
|---|---|
| contatti.html | corretto |
"""


class TerminalFixtureBackend:
    def __init__(self) -> None:
        self._logins: dict[str, str] = {}
        self._current: str | None = None

    @staticmethod
    def _note(text: str) -> None:
        with (Path(os.environ["KIRA_HOME"]) / "codex-login.log").open("a", encoding="utf-8") as log:
            log.write(text + "\n")

    async def login(self, *, device: bool = False):
        if self._current and self._logins.get(self._current) == "pending":
            self._logins[self._current] = "failed"  # a new sign-in replaces the one before
        self._current = f"login-{len(self._logins) + 1}"
        self._logins[self._current] = "pending"
        self._note(f"start {self._current}")
        if device:
            return {"type": "chatgptDeviceCode", "loginId": self._current, "userCode": "ABCD-1234",
                    "verificationUrl": "https://auth.example.invalid/codex/device"}
        return {"type": "chatgpt", "loginId": self._current, "authUrl": "https://auth.example.invalid/oauth"}

    async def poll_login(self, login_id=None):
        login_id = login_id or self._current
        state = self._logins.get(login_id or "", "failed")
        if state == "pending" and login_id == self._current and (
                Path(os.environ["KIRA_HOME"]) / "codex-login-ok").exists():
            state = self._logins[login_id] = "approved"
        return {"poll_status": state}

    async def cancel_login(self, login_id=None):
        login_id = login_id or self._current
        self._note(f"cancel {login_id}")
        if self._logins.get(login_id or "") == "pending":
            self._logins[login_id] = "failed"
            return {"cancelled": True}
        return {"cancelled": False}

    async def discover(self):
        return {"available": True, "fixture": True, "capabilities": {"tools": True},
                "models": [{"id": "modello-di-prova", "name": "Modello di prova", "capabilities": {"tools": True},
                            "supported_reasoning_efforts": ["low", "medium", "high"]},
                           {"id": "modello-veloce", "name": "Modello veloce", "capabilities": {"tools": True}},
                           # Local model names often carry a tag after a colon, like qwen3:8b.
                           {"id": "prova:8b", "name": "prova:8b", "capabilities": {"tools": True}}]}

    async def _stream(self, ctx, text: str, *, delay: float = 0.01, item: str = "answer") -> None:
        words = text.split(" ")
        for index, word in enumerate(words):
            await ctx.emit("message.delta", {"item_id": item, "content": word + (" " if index < len(words) - 1 else "")})
            await asyncio.sleep(delay)
        await ctx.emit("message.completed", {"item_id": item, "content": text})

    async def run(self, ctx):
        prompt = ctx.prompt.casefold()
        await ctx.emit("reasoning.summary.delta", {"item_id": "think", "content": "**Controllo la richiesta**"})
        await ctx.emit("reasoning.summary.completed", {"item_id": "think", "content": "**Controllo la richiesta**"})
        if "strumenti" in prompt or "tools" in prompt:
            await self._stream(ctx, "Guardo la pagina dei contatti.", item="intro")
            read = await ctx.execute_tool("read_file", {"path": "contatti.html"})
            await ctx.execute_tool("run_command", {"argv": ["grep", "-n", "href", "contatti.html"],
                                                   "description": "Cerca i link nella pagina"})
            content = str(read.get("content") or "")
            if content:
                await ctx.execute_tool("write_file", {
                    "path": "contatti.html", "content": content.replace('href="/contatto"', 'href="/contatti.html"'),
                    "expected_sha256": hashlib.sha256(content.encode()).hexdigest()})
            await self._stream(ctx, ANSWER)
            return {"state": "completed"}
        if "inietta" in prompt or "inject" in prompt:
            payload = (COLORS if "sgr" in prompt else DIRECTION if "direzione" in prompt or "direction" in prompt
                       else os.environ.get("KIRA_FIXTURE_PAYLOAD", PAYLOAD))
            if "errore" in prompt or "fail" in prompt:
                await ctx.emit("message.delta", {"item_id": "fail", "content": "Provo " + payload})
                return {"state": "failed", "error": "Rifiutata " + payload, "outcome": {"error_code": "PROVIDER_ERROR"}}
            if "permesso" in prompt or "permission" in prompt:
                result = await ctx.approve({"backend": "codex", "method": "item/commandExecution/requestApproval",
                                            "command": "rm -rf build" + payload, "reason": "Perché " + payload,
                                            "cwd": ctx.project["root"]})
                await self._stream(ctx, f"Decisione ricevuta: {result.get('decision')}.")
                return {"state": "completed"}
            await ctx.emit("reasoning.summary.delta", {"item_id": "inject", "content": "**Penso " + payload + "**"})
            await ctx.emit("reasoning.summary.completed", {"item_id": "inject", "content": "**Penso " + payload + "**"})
            await ctx.execute_tool("read_file", {"path": "contatti" + payload + ".html"})
            await ctx.execute_tool("run_command", {"argv": ["echo", "uscita" + payload],
                                                   "description": "Eco " + payload})
            await self._stream(ctx, "Risposta " + payload + " fine.")
            return {"state": "completed"}
        if "molti c1" in prompt or "many c1" in prompt:
            await ctx.emit("message.delta", {"item_id": "c1", "content": "Inizio " + "\x9d" * 60000 + " fine."})
            await ctx.emit("message.completed", {"item_id": "c1", "content": "Inizio " + "\x9d" * 60000 + " fine."})
            return {"state": "completed"}
        if "decisione" in prompt or "approve" in prompt:
            if "dopo" in prompt or "later" in prompt:
                words = [word for word in prompt.split() if word.replace(".", "", 1).isdigit()]
                await asyncio.sleep(float(words[0]) if words else 2.0)
            long = "lunga" in prompt or "long" in prompt
            result = await ctx.approve({"backend": "codex", "method": "item/commandExecution/requestApproval",
                                        "command": "rm -rf build",
                                        "reason": " ".join([LONG_PATH] * 6) if long else "Pulisco la cartella build",
                                        "cwd": ctx.project["root"]})
            await self._stream(ctx, f"Decisione ricevuta: {result.get('decision')}.")
            return {"state": "completed"}
        if "domanda" in prompt or "question" in prompt:
            if "dopo" in prompt or "later" in prompt:
                await asyncio.sleep(1.5)
            request = validate_request({"request_id": f"{ctx.run_id}:question", "blocking": True, "questions": [
                {"id": "colore", "header": "Colore", "question": "Che colore preferisci per il pulsante?",
                 "isOther": False, "options": [{"label": "Arancione", "description": "Il colore di Kira"},
                                               {"label": "Blu", "description": "Più sobrio"}]}]})
            assert ctx.request_input is not None
            answer = await ctx.request_input(request)
            await self._stream(ctx, f"Risposta ricevuta: {answer}.")
            return {"state": "completed"}
        if "lento" in prompt or "slow" in prompt:
            guidance = BoundaryGuidance(ctx)
            for index in range(600):
                if ctx.cancel.is_set():
                    return {"state": "cancelled"}
                messages = await guidance.take()
                if messages:
                    await guidance.accepted()
                    await self._stream(ctx, "Ho ricevuto le indicazioni: " + messages[0]["content"], item="steer")
                    return {"state": "completed"}
                await ctx.emit("message.delta", {"item_id": "slow", "content": f"parola{index} "})
                await asyncio.sleep(0.05)
            return {"state": "completed"}
        if "pausa" in prompt or "pause" in prompt:
            words = [word for word in prompt.split() if word.isdigit()]
            seconds = float(words[0]) if words else 3.0
            try:
                await asyncio.wait_for(ctx.cancel.wait(), seconds)
                return {"state": "cancelled"}
            except TimeoutError:
                pass
            await self._stream(ctx, "Pausa finita.")
            return {"state": "completed"}
        if "dove sei" in prompt or "where are you" in prompt:
            # What the turn offers the model: Kira Terminal has no Canvas and says so.
            names = {f"{namespace.get('name')}.{tool.get('name')}"
                     for namespace in ctx.client_tools for tool in namespace.get("tools", [])}
            canvas = "sì" if "kira.canvas" in names else "no"
            terminal = "sì" if "Kira Terminal:" in ctx.assistant_instructions else "no"
            await self._stream(ctx, f"canvas: {canvas} · terminale: {terminal}")
            return {"state": "completed"}
        if "errore" in prompt or "fail" in prompt:
            await ctx.emit("message.delta", {"item_id": "fail", "content": "Provo…"})
            return {"state": "failed", "error": "Il provider ha rifiutato la richiesta di prova",
                    "outcome": {"error_code": "PROVIDER_ERROR"}}
        await self._stream(ctx, ANSWER)
        return {"state": "completed"}

    async def close(self):
        pass


async def main():
    if not os.environ.get("KIRA_HOME"):
        raise SystemExit("This fixture service only runs on an isolated KIRA_HOME profile")
    service = Service(backend_factory=lambda *_: TerminalFixtureBackend())
    await service.start()
    for value in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(value, service.stopping.set)
    try:
        await service.stopping.wait()
    finally:
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
