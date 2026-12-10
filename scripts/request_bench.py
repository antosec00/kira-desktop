#!/usr/bin/env python3
"""Free test bench: what Kira sends to models without a provider thread, turn after turn.

Runs demonstrative conversations (synthetic text only) through a disposable Kira
service whose providers are stand-ins answering from a script: Kira Cloud,
OpenRouter, Google Cloud (Gemini) and Ollama. Nothing leaves the computer and no
credit is spent. Every request body is captured and the bench reports:

* the estimated breakdown of a request ("ciao ci sei?" after a few turns with tools),
  as recorded by Kira in the usage events;
* how the input grows with the length of the chat and with tool rounds;
* how much of each request is byte-identical to an earlier one: between two
  consecutive messages (what a provider prompt cache could reuse) and between two
  rounds of the same message.

"Identical prefix" compares requests as the provider renders them: tool definitions,
system instructions, then the messages in order, with cache markers removed (they do
not change the text the model reads). The token figures are Kira's estimate (one
token every 3 bytes), not a provider count.

Usage:  python scripts/request_bench.py [--label NAME] [--turns N] [--backends a,b]
Results: build/request-bench/<label>/report.json and report.md (build/ is ignored).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

import httpx  # noqa: E402

from kira.backends import kira_cloud  # noqa: E402
from kira.backends.google_cloud import GoogleCloudAccount, GoogleCloudBackend  # noqa: E402
from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend  # noqa: E402
from kira.backends.ollama import OllamaBackend  # noqa: E402
from kira.backends.openrouter import OpenRouterAccount, OpenRouterBackend  # noqa: E402
from kira.domain.paths import Paths  # noqa: E402
from kira.service.server import Service  # noqa: E402

Json = dict[str, Any]
BACKENDS = ("kira_cloud", "openrouter", "google_cloud", "ollama")
MODELS = {"kira_cloud": "kira-auto", "openrouter": "anthropic/claude-demo",
          "google_cloud": "gemini-3.5-flash", "ollama": "demo-model"}
BYTES_PER_TOKEN = 3
DEMO_TOKEN = "kira_usr_" + "de30" * 9
GATEWAY = "https://cloud.kiradesktop.com/v1"

# Demonstrative project and conversation: invented text, no real content.
PROJECT_FILES = {
    "README.md": "# Orto Demo\n\nApp dimostrativa per pianificare un orto sul balcone.\n\n"
                 + "".join(f"- Funzione {i}: calendario delle semine per la pianta numero {i}.\n" for i in range(60)),
    "src/orto.py": "".join(f"def pianta_{i}(giorni):\n    # TODO: controllare l'annaffiatura {i}\n"
                           f"    return giorni * {i}\n\n" for i in range(40)),
    "docs/note.md": "Note dimostrative.\n" + "Riga di esempio sul terriccio e sui vasi.\n" * 80,
}
PLANS: dict[str, list[tuple[str, Json]]] = {
    "Leggi il README e dimmi di cosa parla il progetto": [("list_files", {"path": "."}),
                                                          ("read_file", {"path": "README.md"})],
    "Cerca i TODO nel codice e riassumili": [("search_files", {"path": ".", "query": "TODO"}),
                                             ("read_file", {"path": "src/orto.py"}),
                                             ("read_file", {"path": "docs/note.md"})],
    "ciao ci sei?": [],
}
SCENARIO = list(PLANS)
LONG_PROMPTS = [("Domanda breve numero {n}: che ore sono a Roma?", []),
                ("Rileggi il README (passaggio {n})", [("read_file", {"path": "README.md"})]),
                ("Controlla di nuovo i TODO (passaggio {n})", [("search_files", {"path": ".", "query": "TODO"}),
                                                               ("read_file", {"path": "src/orto.py"})])]
OTHER_CHAT = "Prepara una scaletta per la presentazione dell'orto"


def answer(prompt: str, rounds: int) -> str:
    return (f"Risposta dimostrativa a «{prompt[:40]}» dopo {rounds} giri di strumenti. "
            + "Ecco un riepilogo sintetico del lavoro svolto. " * 6)


class Recorder:
    """Captures request bodies, labelled with the chat turn being run."""

    def __init__(self) -> None:
        self.requests: list[Json] = []
        self.turn: tuple[str, int] = ("", -1)
        self.plan: list[tuple[str, Json]] = []
        self.prompt = ""

    def start(self, chat: str, index: int, prompt: str, plan: list[tuple[str, Json]]) -> None:
        self.turn, self.prompt, self.plan = (chat, index), prompt, plan

    def capture(self, backend: str, body: Json) -> tuple[int, tuple[str, Json] | None]:
        rounds = sum(1 for item in self.requests if item["turn"] == self.turn)
        self.requests.append({"backend": backend, "turn": self.turn, "round": rounds, "body": body})
        return rounds, self.plan[rounds] if rounds < len(self.plan) else None


# Stand-in providers ---------------------------------------------------------------

def _sse(records: list[Json]) -> httpx.Response:
    text = "".join(f"data: {json.dumps(r)}\n\n" for r in records) + "data: [DONE]\n\n"
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def _chat_reply(rec: Recorder, backend: str, body: Json) -> httpx.Response:
    rounds, call = rec.capture(backend, body)
    usage = {"prompt_tokens": len(json.dumps(body)) // BYTES_PER_TOKEN, "completion_tokens": 40,
             "total_tokens": len(json.dumps(body)) // BYTES_PER_TOKEN + 40}
    if call is not None:
        name, args = call
        delta = {"tool_calls": [{"index": 0, "id": f"call-{rec.turn[1]}-{rounds}", "type": "function",
                                 "function": {"name": name, "arguments": json.dumps(args)}}]}
        return _sse([{"choices": [{"index": 0, "delta": delta, "finish_reason": "tool_calls"}]},
                     {"choices": [], "usage": usage}])
    return _sse([{"choices": [{"index": 0, "delta": {"content": answer(rec.prompt, rounds)},
                               "finish_reason": "stop"}]}, {"choices": [], "usage": usage}])


def kira_cloud_handler(rec: Recorder) -> Callable[[httpx.Request], httpx.Response]:
    config = {"ok": True, "gateway": {"base_url": GATEWAY, "auth": "desktop_token"},
              "user": {"id": 1, "email": "demo@example.com", "name": "Demo"},
              "plan": {"tier": "kira_start", "label": "Kira Start", "active": True},
              "limits": {"max_concurrent": 3, "max_rpm": 40, "max_output_tokens": 16000},
              "balance": {"currency": "EUR", "monthly_limit": 20.0, "monthly_used": 0.0,
                          "monthly_remaining": 20.0, "total_remaining": 20.0}}
    models = {"object": "list", "data": [{
        "id": "kira-auto", "name": "Kira Auto", "family": "Anthropic Claude", "context_length": 200_000,
        "max_output_tokens": 16000,
        "capabilities": {"vision": True, "tools": True, "reasoning": False, "temperature": True,
                         "prompt_cache": True},
        "pricing": {"usd": {"input_per_mtok": 3.0, "output_per_mtok": 15.0, "cached_input_per_mtok": 0.3}}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=config)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=models)
        return _chat_reply(rec, "kira_cloud", json.loads(request.content))
    return handler


def openrouter_handler(rec: Recorder) -> Callable[[httpx.Request], httpx.Response]:
    row = {"id": MODELS["openrouter"], "name": "Claude Demo", "context_length": 200_000,
           "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
           "top_provider": {"context_length": 200_000, "max_completion_tokens": 16_000},
           "supported_parameters": ["tools", "tool_choice", "temperature", "max_tokens"],
           "pricing": {"prompt": "0.000003", "completion": "0.000015", "input_cache_read": "0.0000003"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [row]})
        if request.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"usage": 0.0, "limit": None}})
        return _chat_reply(rec, "openrouter", json.loads(request.content))
    return handler


def google_handler(rec: Recorder) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        rounds, call = rec.capture("google_cloud", body)
        usage = {"promptTokenCount": 1000, "candidatesTokenCount": 40}
        if call is not None:
            part: Json = {"functionCall": {"name": call[0], "args": call[1]}}
        else:
            part = {"text": answer(rec.prompt, rounds)}
        record = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                  "usageMetadata": usage}
        return httpx.Response(200, text=f"data: {json.dumps(record)}\n\n",
                              headers={"content-type": "text/event-stream"})
    return handler


def ollama_handler(rec: Recorder) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools"], "model_info": {},
                                             "details": {}, "modified_at": "2026-01-01T00:00:00Z"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/ps":
            # The model stays loaded after the first request, with the size Ollama chose.
            return httpx.Response(200, json={"models": [{"name": MODELS["ollama"], "context_length": 32_768}]})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"model": MODELS["ollama"], "done": True, "done_reason": "load"})
        body = json.loads(request.content)
        tools = body.get("tools") or []
        if tools and tools[0]["function"]["name"] == "kira_probe":
            token = re.search(r"value (\w+)", body["messages"][0]["content"]).group(1)  # type: ignore[union-attr]
            message: Json = {"role": "assistant", "content": "",
                             "tool_calls": [{"function": {"name": "kira_probe", "arguments": {"value": token}}}]}
        else:
            rounds, call = rec.capture("ollama", body)
            message = {"role": "assistant", "content": ""}
            if call is not None:
                message["tool_calls"] = [{"function": {"name": call[0], "arguments": call[1]}}]
            else:
                message["content"] = answer(rec.prompt, rounds)
        record = {"message": message, "done": True, "done_reason": "stop",
                  "prompt_eval_count": len(request.content) // BYTES_PER_TOKEN, "eval_count": 40}
        return httpx.Response(200, text=json.dumps(record) + "\n",
                              headers={"content-type": "application/x-ndjson"})
    return handler


async def make_factory(backend: str, rec: Recorder, home: Path) -> tuple[Callable[..., Any], list[Any]]:
    """A service backend factory for one stand-in provider, and what to close afterwards."""
    closers: list[Any] = []
    if backend == "kira_cloud":
        handler = kira_cloud_handler(rec)
        account = KiraCloudAccount(home / "kira_cloud", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        await account.connect_with_token(DEMO_TOKEN)
        closers.append(account)
        return (lambda *_: KiraCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                                            backoff_delays=(0.0, 0.0), first_token_timeout=5.0)), closers
    if backend == "openrouter":
        handler = openrouter_handler(rec)
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        router = OpenRouterAccount(home / "openrouter", client=client)
        router.configure(api_key="sk-or-v1-demo", custom_models=[MODELS["openrouter"]])
        return (lambda *_: OpenRouterBackend(router, client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler)))), closers
    if backend == "google_cloud":
        handler = google_handler(rec)
        google = GoogleCloudAccount(home / "google")
        google.configure(auth_mode="api_key", project_id="demo-project", location="global", api_key="demo-key")
        return (lambda *_: GoogleCloudBackend(google, client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler)))), closers
    handler = ollama_handler(rec)

    def ollama(*_: Any) -> OllamaBackend:
        local = OllamaBackend("http://127.0.0.1:11434")
        local.client = httpx.AsyncClient(base_url=local.endpoint, transport=httpx.MockTransport(handler))
        return local
    return ollama, closers


# Running the conversations ----------------------------------------------------------

async def run_turn(service: Service, rec: Recorder, chat: Json, label: str, index: int, prompt: str,
                   plan: list[tuple[str, Json]]) -> Json:
    rec.start(label, index, prompt, plan)
    started = await service.dispatch("run.start", {"session_id": chat["id"], "request_id": f"{label}-{index}",
                                                   "prompt": prompt})
    run_id = started["run"]["id"]
    task = service.tasks.get(run_id)
    if task is not None:
        await asyncio.wait_for(asyncio.shield(task), 60)
    run = service.store.one("runs", run_id)
    if run["state"] != "completed":
        raise RuntimeError(f"{label} turn {index} ended {run['state']}: {run.get('error')}")
    usage = [row["payload"] for row in service.store.all(
        "SELECT payload FROM events WHERE run_id=? AND type='usage' ORDER BY seq", (run_id,))]
    return {"prompt": prompt, "usage": usage}


async def run_backend(backend: str, turns: int) -> Json:
    rec = Recorder()
    with tempfile.TemporaryDirectory(prefix="kira-request-bench-") as directory:
        base = Path(directory)
        root = base / "project"
        for name, text in PROJECT_FILES.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        factory, closers = await make_factory(backend, rec, base / "accounts")
        service = Service(Paths(*(base / name for name in ("config", "data", "state", "runtime"))),
                          backend_factory=factory)
        await service.start()
        try:
            project = (await service.dispatch("project.create", {"name": "Orto Demo", "root": str(root)}))["project"]
            await service.dispatch("project.update", {"project_id": project["id"], "instructions":
                                   "Rispondi in italiano, in modo breve. Usa date in formato ISO."})

            async def new_chat() -> Json:
                return (await service.dispatch("session.create", {
                    "project_id": project["id"], "backend": backend, "model": MODELS[backend],
                    "settings": {"tools": True}}))["session"]

            other = await new_chat()
            await run_turn(service, rec, other, "other", 0, OTHER_CHAT, [])
            scenario_chat, long_chat = await new_chat(), await new_chat()
            scenario = [await run_turn(service, rec, scenario_chat, "scenario", i, prompt, PLANS[prompt])
                        for i, prompt in enumerate(SCENARIO)]
            long_turns = []
            for n in range(turns):
                template, plan = LONG_PROMPTS[n % len(LONG_PROMPTS)]
                long_turns.append(await run_turn(service, rec, long_chat, "long", n, template.format(n=n), plan))
        finally:
            await service.close()
            for item in closers:
                await item.close()
    return {"requests": rec.requests, "scenario": scenario, "long": long_turns}


# Analysis -------------------------------------------------------------------------

def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k != "cache_control"}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _message(message: Any) -> Any:
    # A content made of one text part reads the same as plain text.
    content = message.get("content") if isinstance(message, dict) else None
    if (isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
            and set(content[0]) == {"type", "text"} and content[0]["type"] == "text"):
        return {**message, "content": content[0]["text"]}
    return message


def rendered(backend: str, body: Json) -> list[bytes]:
    """The request as an ordered list of blocks: tools, system, then the conversation."""
    body = _strip(body)
    if backend == "google_cloud":
        blocks = [body.get("tools"), body.get("systemInstruction"), *body.get("contents", [])]
    else:
        blocks = [body.get("tools"), *(_message(m) for m in body.get("messages", []))]
    return [json.dumps(b, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() for b in blocks]


def common_prefix(a: list[bytes], b: list[bytes]) -> int:
    """Bytes the two requests share from the start."""
    total = 0
    for left, right in zip(a, b):
        if left == right:
            total += len(left) + 1
            continue
        same = 0
        for x, y in zip(left, right):
            if x != y:
                break
            same += 1
        return total + same
    return total


def size(blocks: list[bytes]) -> int:
    return sum(len(b) + 1 for b in blocks)


def tokens(value: int) -> int:
    return -(-value // BYTES_PER_TOKEN)


def analyse(backend: str, data: Json) -> Json:
    by_turn: dict[tuple[str, int], list[list[bytes]]] = {}
    for item in data["requests"]:
        by_turn.setdefault(tuple(item["turn"]), []).append(rendered(backend, item["body"]))
    report: Json = {"backend": backend}
    scenario = data["scenario"][-1]["usage"][0]
    report["ciao"] = {"estimate": scenario.get("request_estimate"),
                      "request_bytes": size(by_turn[("scenario", len(SCENARIO) - 1)][0])}
    rows: list[Json] = []
    long_keys = sorted(k for k in by_turn if k[0] == "long")
    for key in long_keys:
        requests = by_turn[key]
        previous = by_turn.get(("long", key[1] - 1), [])
        first = requests[0]
        between_turns = max((common_prefix(first, earlier) for earlier in previous), default=0)
        rounds = [common_prefix(later, earlier) / max(1, size(earlier))
                  for earlier, later in zip(requests, requests[1:])]
        usage = data["long"][key[1]]["usage"]
        estimate = [u.get("request_estimate", {}).get("estimated_tokens") for u in usage]
        rows.append({"turn": key[1], "requests": len(requests), "first_bytes": size(first),
                     "first_tokens": tokens(size(first)), "all_tokens": sum(tokens(size(r)) for r in requests),
                     "estimated_tokens": estimate,
                     "reused_from_previous_message_bytes": between_turns,
                     "reused_from_previous_message_share": round(between_turns / size(first), 3),
                     "rounds_identical_prefix_share": [round(r, 3) for r in rounds]})
    report["long"] = rows
    if rows:
        later = rows[1:]
        report["summary"] = {
            "turns": len(rows),
            "mean_reused_from_previous_message_share": round(
                sum(r["reused_from_previous_message_share"] for r in later) / max(1, len(later)), 3),
            "mean_reused_tokens": round(sum(tokens(r["reused_from_previous_message_bytes"]) for r in later)
                                        / max(1, len(later))),
            "rounds_with_full_prefix": sum(1 for r in rows for share in r["rounds_identical_prefix_share"]
                                           if share >= 0.999),
            "rounds": sum(len(r["rounds_identical_prefix_share"]) for r in rows),
            "input_tokens_all_requests": sum(r["all_tokens"] for r in rows),
        }
    return report


def markdown(label: str, reports: list[Json]) -> str:
    lines = [f"# Banco di prova delle richieste · {label}", "",
             "Conversazioni dimostrative, fornitori simulati. Token stimati (1 ogni 3 byte).", ""]
    for report in reports:
        lines += [f"## {report['backend']}", ""]
        estimate = report["ciao"]["estimate"] or {}
        if estimate:
            lines += ["«ciao ci sei?» dopo due messaggi con strumenti:", "",
                      "| parte | byte | token stimati |", "|---|---:|---:|"]
            for key, value in estimate.get("bytes", {}).items():
                lines.append(f"| {key} | {value} | {estimate['tokens'].get(key, 0)} |")
            lines += [f"| **totale** | | **{estimate.get('estimated_tokens')}** |", ""]
        else:
            lines += [f"«ciao ci sei?»: richiesta di {report['ciao']['request_bytes']} byte "
                      "(nessuna ripartizione registrata in questa versione).", ""]
        summary = report.get("summary", {})
        lines += [f"Chat lunga, {summary.get('turns')} messaggi: in media "
                  f"{summary.get('mean_reused_from_previous_message_share', 0) * 100:.1f}% della prima richiesta "
                  f"di un messaggio è identico a una richiesta del messaggio precedente "
                  f"(~{summary.get('mean_reused_tokens')} token); giri con prefisso identico al giro prima: "
                  f"{summary.get('rounds_with_full_prefix')}/{summary.get('rounds')}; token stimati in ingresso "
                  f"in tutto: {summary.get('input_tokens_all_requests')}.", "",
                  "| msg | richieste | token 1ª richiesta | token tutte | prefisso dal msg prima |",
                  "|---:|---:|---:|---:|---:|"]
        for row in report["long"]:
            lines.append(f"| {row['turn']} | {row['requests']} | {row['first_tokens']} | {row['all_tokens']} | "
                         f"{row['reused_from_previous_message_share'] * 100:.0f}% |")
        lines.append("")
    return "\n".join(lines)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", default="current")
    parser.add_argument("--turns", type=int, default=36)
    parser.add_argument("--backends", default=",".join(BACKENDS))
    args = parser.parse_args(argv)
    os.environ.pop(kira_cloud.PORTAL_ENV, None)
    os.environ.pop(kira_cloud.GATEWAY_ENV, None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    reports = []
    for backend in [b for b in args.backends.split(",") if b]:
        started = time.monotonic()
        report = analyse(backend, await run_backend(backend, args.turns))
        reports.append(report)
        summary = report.get("summary", {})
        print(f"{backend}: {summary.get('turns')} messaggi in {time.monotonic() - started:.1f}s · "
              f"prefisso dal messaggio prima {summary.get('mean_reused_from_previous_message_share', 0) * 100:.1f}% · "
              f"giri con prefisso identico {summary.get('rounds_with_full_prefix')}/{summary.get('rounds')} · "
              f"«ciao ci sei?» ≈ {(report['ciao']['estimate'] or {}).get('estimated_tokens', '–')} token")
    out = _ROOT / "build" / "request-bench" / args.label
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "report.md").write_text(markdown(args.label, reports), encoding="utf-8")
    print(f"Risultati: {out.relative_to(_ROOT)}/report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
