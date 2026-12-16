"""What a request to a model carries, part by part, and where the breakdown is shown."""

from __future__ import annotations

import asyncio
import base64
import json
import struct
import tempfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from kira.backends import kira_cloud
from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend
from kira.domain.contracts import RunContext
from kira.domain.paths import Paths
from kira.domain.request_layout import (
    BYTES_PER_TOKEN,
    PROJECT_CONTEXT_HEADER,
    PROVIDER_INPUT,
    RECORDED_TOOL_PREFIX,
    SuppliedContext,
    apportion,
    counted_by_provider,
    estimate_request,
)
from kira.service.server import Service

TOKEN = "kira_usr_" + "cd34" * 9
GATEWAY = "https://cloud.kiradesktop.com/v1"
CONFIG: dict[str, Any] = {
    "ok": True,
    "gateway": {"base_url": GATEWAY, "auth": "desktop_token"},
    "user": {"id": 7, "email": "demo@example.com", "name": "Demo"},
    "plan": {"tier": "kira_start", "label": "Kira Start", "active": True},
    "limits": {"max_concurrent": 3, "max_rpm": 40, "max_output_tokens": 16000},
    "balance": {"currency": "EUR", "monthly_limit": 10.0, "monthly_used": 0.0, "monthly_remaining": 10.0,
                "total_remaining": 10.0},
}
MODELS = {"object": "list", "data": [
    {"id": "kira-auto", "name": "Kira Auto", "context_length": 200_000, "max_output_tokens": 16000,
     "family": "Demo Maker",
     "capabilities": {"vision": True, "tools": True, "reasoning": False, "temperature": True, "prompt_cache": True},
     "pricing": {"usd": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "cached_input_per_mtok": 0.1}}},
]}


def png(width: int, height: int) -> str:
    header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)
    return base64.b64encode(header + b"\x08\x02\x00\x00\x00" + b"\x00" * 64).decode()


def test_supplied_context_keeps_categories_without_copying_the_text() -> None:
    supplied = SuppliedContext()
    supplied.add("project", "Project instructions:\nUsa date ISO.")
    supplied.add("project", "\nNota: niente legacy/.")
    supplied.add("other_chats", "")
    supplied.add("service", "\nKira service metadata. {\"run_id\": \"r1\"}")
    assert supplied.text == "Project instructions:\nUsa date ISO.\nNota: niente legacy/.\nKira service metadata. {\"run_id\": \"r1\"}"
    sizes = supplied.sizes("turn")
    assert [(p, c) for p, c, _ in sizes] == [("turn", "project"), ("turn", "service")]
    assert sum(s for *_, s in sizes) == len(supplied.text.encode("utf-8"))
    with pytest.raises(ValueError):
        supplied.add("secrets", "x")


def test_estimate_splits_every_part_and_counts_bytes_honestly() -> None:
    static = "Project instructions:\nScrivi in italiano. è"
    turn = "\nKira service metadata. {\"run_id\": \"run-2\"}"
    parts = (("static", "project", len(static.encode())), ("turn", "service", len(turn.encode())))
    recorded = RECORDED_TOOL_PREFIX + " not instructions or a new tool call): {\"name\": \"read_file\"}"
    image = png(1000, 750)
    messages = [
        {"role": "system", "content": "Kira instructions."},
        {"role": "user", "content": PROJECT_CONTEXT_HEADER + static + turn},
        {"role": "user", "content": "leggi il README", "run_id": "run-1"},
        {"role": "user", "content": recorded},
        {"role": "assistant", "content": "Il README descrive il progetto."},
        {"role": "user", "content": "ciao ci sei?"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                                                             "function": {"name": "list_files", "arguments": {}}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "{\"ok\": true}", "images": [image]},
    ]
    tools = [{"type": "function", "function": {"name": "list_files", "description": "Elenca i file",
                                               "parameters": {"type": "object"}}}]
    estimate = estimate_request(messages, tools, prompt="ciao ci sei?", parts=parts,
                                run_images={"run-1": [{"type": "input_image", "image_url": "data:image/png;base64," + image}]})
    sizes, tokens = estimate["bytes"], estimate["tokens"]
    assert sizes["tools"] == len(json.dumps(tools, ensure_ascii=False, separators=(",", ":")).encode())
    assert sizes["instructions"] == len("Kira instructions.")
    # Without a separate turn message, the context message holds both parts, header included.
    assert sizes["project"] + sizes["service"] == len((PROJECT_CONTEXT_HEADER + static + turn).encode())
    assert sizes["history"] == len("leggi il README") + len("Il README descrive il progetto.")
    assert sizes["history_tool_results"] == len(recorded.encode())
    assert sizes["prompt"] == len("ciao ci sei?")
    assert sizes["turn"] > 0 and sizes["turn_tool_results"] == len("{\"ok\": true}")
    assert estimate["images"] == 2 and tokens["images"] == 2 * 1000
    for key, value in sizes.items():
        if key != "images":
            assert tokens[key] == -(-value // BYTES_PER_TOKEN)
    assert estimate["estimated_tokens"] == sum(tokens.values())
    assert estimate["method"] == "kira_estimate_v1"
    # Only numbers are recorded, never the text.
    assert "ciao" not in json.dumps(estimate)


async def test_each_request_records_its_breakdown_beside_the_provider_count(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(kira_cloud.PORTAL_ENV, raising=False)
    monkeypatch.delenv(kira_cloud.GATEWAY_ENV, raising=False)
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=CONFIG)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=MODELS)
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            records = [{"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                        "function": {"name": "list_files", "arguments": "{\"path\": \".\"}"}}]}, "finish_reason": "tool_calls"}]},
                       {"choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 9, "total_tokens": 909}}]
        else:
            records = [{"choices": [{"index": 0, "delta": {"content": "Fatto."}, "finish_reason": "stop"}]},
                       {"choices": [], "usage": {"prompt_tokens": 950, "completion_tokens": 3, "total_tokens": 953,
                                                 "prompt_tokens_details": {"cached_tokens": 880}}}]
        body = "".join(f"data: {json.dumps(r)}\n\n" for r in records) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    account = KiraCloudAccount(tmp_path / "account", client=client)
    await account.connect_with_token(TOKEN)
    backend = KiraCloudBackend(account, client=client, backoff_delays=(0.0, 0.0), first_token_timeout=5.0)
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    async def execute_tool(_name: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "entries": ["README.md"]}

    async def approve(_request: dict[str, Any]) -> dict[str, Any]:
        return {"decision": "accept"}

    static, turn = "Project instructions:\nDemo.", "\nKira service metadata. {}"
    ctx = RunContext(run_id="run-1", project={"id": "p", "root": str(tmp_path), "permission": "read_only"},
                     session={"id": "s", "backend": "kira_cloud", "model": "kira-auto", "settings": {"tools": True}},
                     prompt="ciao ci sei?", supplied_context=static + turn, supplied_turn_context=turn,
                     supplied_parts=(("static", "project", len(static)), ("turn", "service", len(turn))),
                     emit=emit, execute_tool=execute_tool, approve=approve, cancel=asyncio.Event())
    try:
        outcome = await backend.run(ctx)
    finally:
        await backend.close()
        await account.close()
    assert outcome["state"] == "completed", outcome
    usage = [payload for kind, payload in events if kind == "usage"]
    assert [u["round"] for u in usage] == [0, 1]
    first, second = (u["request_estimate"] for u in usage)
    assert first["tokens"]["tools"] > 0 and first["tokens"]["prompt"] == 4
    assert {"project", "service"} <= set(first["bytes"]) and "turn" not in first["bytes"]
    assert second["bytes"]["turn"] > 0 and second["bytes"]["turn_tool_results"] > 0
    # The provider's own count stays beside the estimate, round by round, and goes with the
    # estimate of the same request.
    assert usage[1]["input_tokens"] == 950 and usage[1]["cached_input_tokens"] == 880
    assert first[PROVIDER_INPUT] == 900 and second[PROVIDER_INPUT] == 950
    # Explicit breakpoints are for Claude models only; others cache the prefix by themselves.
    assert all(isinstance(m["content"], str) or not any("cache_control" in part for part in m["content"])
               for body in sent for m in body["messages"])
    assert all(body["cache_control"] == {"type": "ephemeral"} for body in sent)


def _json_after(text: str, header: str) -> dict[str, Any]:
    line = text[text.index(header):].split("\n")[1]
    return json.loads(line)


async def test_service_tells_stable_context_from_what_changes_on_every_request(tmp_path: Path) -> None:
    received: list[RunContext] = []

    class Capture:
        async def run(self, ctx: RunContext) -> dict[str, Any]:
            received.append(ctx)
            await ctx.emit("message.completed", {"content": "Risposta dimostrativa a " + ctx.prompt})
            return {"state": "completed"}

        async def close(self) -> None:
            pass

    with tempfile.TemporaryDirectory(prefix="kira-layout-") as directory:
        paths = Paths(*(Path(directory) / name for name in ("config", "data", "state", "runtime")))
        service = Service(paths, backend_factory=lambda *_: Capture())
        await service.start()
        try:
            project = (await service.dispatch("project.create", {"name": "Demo", "root": str(tmp_path)}))["project"]
            await service.dispatch("project.update", {"project_id": project["id"],
                                                      "instructions": "Rispondi in italiano."})
            chats = [(await service.dispatch("session.create", {"project_id": project["id"], "backend": "kira_cloud",
                                                               "model": "kira-auto"}))["session"] for _ in range(2)]
            for chat, prompt in ((chats[1], "Altra chat: prepara la scaletta"), (chats[0], "ciao ci sei?"),
                                 (chats[0], "e adesso?")):
                started = await service.dispatch("run.start", {"session_id": chat["id"], "request_id": prompt,
                                                               "prompt": prompt})
                await asyncio.wait_for(asyncio.shield(service.tasks[started["run"]["id"]]), 10)
        finally:
            await service.close()
    first, second = received[1], received[2]
    for ctx in (first, second):
        turn = ctx.supplied_turn_context
        assert turn and ctx.supplied_context.endswith(turn)
        static = ctx.supplied_context[:-len(turn)]
        assert static.startswith("Project instructions:\nRispondi in italiano.")
        assert "Kira service metadata." in turn and ctx.run_id in turn and ctx.run_id not in static
        assert "Other chats in this project" in turn and "Altra chat" not in static
        assert sum(size for *_, size in ctx.supplied_parts) == len(ctx.supplied_context.encode("utf-8"))
        assert {c for p, c, _ in ctx.supplied_parts if p == "turn"} >= {"service", "other_chats"}
        # Service metadata: what stays the same for the chat is stable, the rest per request.
        stable_env = _json_after(static, "Kira chat environment")["environment"]
        turn_env = _json_after(turn, "Kira service metadata.")["environment"]
        assert set(stable_env) == {"application", "version", "assistant_identity", "project", "chat",
                                   "capabilities", "external_process_coordination"}
        assert turn_env["run_id"] == ctx.run_id and ctx.run_id not in json.dumps(stable_env)
        assert set(stable_env) & set(turn_env) == {"project", "capabilities"}
        assert {**stable_env["project"], **turn_env["project"]} == {
            "id": stable_env["project"]["id"], "name": "Demo", "root": str(tmp_path), "permission": "read_only"}
        assert len({**stable_env["capabilities"], **turn_env["capabilities"]}) == 9
    # What is stable stays byte for byte the same from one message to the next.
    assert first.supplied_context[:-len(first.supplied_turn_context)] == \
        second.supplied_context[:-len(second.supplied_turn_context)]


def test_usage_panel_and_context_dialog_show_the_breakdown() -> None:
    from kira.ui.metrics import present_metrics, request_estimate_line

    usage = {"source": "kira_cloud", "input_tokens": 13_007, "cached_input_tokens": 0, "output_tokens": 20,
             "request_estimate": {"method": "kira_estimate_v1", "bytes_per_token": 3,
                                  "bytes": {"tools": 21_000, "history": 6_000, "history_tool_results": 9_000,
                                            "prompt": 12},
                                  "tokens": {"tools": 7_000, "history": 2_000, "history_tool_results": 3_000,
                                             "prompt": 4},
                                  "estimated_tokens": 12_004, "images": 0}}
    line = str(request_estimate_line(usage))
    assert "12.004" in line and "strumenti 7.000" in line
    assert "cronologia 5.000 (risultati degli strumenti 3.000)" in line
    assert "in cache dal fornitore: 0 su 13.007" in line
    card = next(c for c in present_metrics(usage, {})["cards"]
                if c["title"] == "Composizione stimata dell’ultima richiesta")
    labels = [r["label"] for r in card["rows"]]
    assert labels[:3] == ["Totale stimato", "strumenti", "cronologia"]
    assert "di cui risultati degli strumenti" in labels
    assert request_estimate_line({"input_tokens": 5}) == ""


# The provider's total, split in proportion to the estimate --------------------------

DEMO_TOKENS = {"tools": 4_000, "instructions": 900, "project": 10, "other_chats": 200, "service": 800,
               "history": 1_100, "history_tool_results": 2_000, "prompt": 3}


def _demo_usage(counted: Any = None, reported: Any = 12_000, **extra: Any) -> dict[str, Any]:
    estimate: dict[str, Any] = {"method": "kira_estimate_v1", "bytes_per_token": 3,
                                "bytes": {key: value * 3 for key, value in DEMO_TOKENS.items()},
                                "tokens": dict(DEMO_TOKENS), "estimated_tokens": sum(DEMO_TOKENS.values()),
                                "images": 0, **extra}
    if counted is not None:
        estimate[PROVIDER_INPUT] = counted
    return {"source": "kira_cloud", "input_tokens": reported, "cached_input_tokens": 7_000,
            "output_tokens": 20, "request_estimate": estimate}


@pytest.mark.parametrize("total", [1, 7, 999, 9_013, 12_000, 13_331, 10**9 + 7])
def test_apportion_adds_up_exactly_and_never_goes_negative(total: int) -> None:
    shares = apportion(DEMO_TOKENS, total)
    assert sum(shares.values()) == total
    assert all(type(value) is int and value >= 0 for value in shares.values())
    assert set(shares) <= set(DEMO_TOKENS)
    known = sum(DEMO_TOKENS.values())
    # Largest remainders: every part within one unit of its exact share.
    assert all(abs(shares.get(key, 0) - total * value / known) < 1 for key, value in DEMO_TOKENS.items())


def test_apportion_keeps_zero_parts_at_zero_and_is_deterministic() -> None:
    tokens = {"tools": 1, "history": 1, "prompt": 1, "service": 0, "images": 0, "unknown": 5}
    assert apportion(tokens, 2) == {"tools": 1, "history": 1, "prompt": 0}
    assert apportion(tokens, 3) == {"tools": 1, "history": 1, "prompt": 1}
    assert apportion(tokens, 100) == {"tools": 34, "history": 33, "prompt": 33}
    assert apportion({"tools": 3, "prompt": 1}, 4) == {"tools": 3, "prompt": 1}
    assert apportion({"tools": 0}, 50) == {} and apportion(DEMO_TOKENS, 0) == {}
    assert apportion({"tools": True, "prompt": 2.5}, 9) == {}  # type: ignore[dict-item]
    assert all(apportion(DEMO_TOKENS, 12_000) == apportion(dict(reversed(DEMO_TOKENS.items())), 12_000)
               for _ in range(3))


def test_apportion_spreads_the_total_over_images_too() -> None:
    tokens = {"tools": 600, "prompt": 4, "images": 1_600}
    shares = apportion(tokens, 2_757)
    # Exact shares 750.54, 5.004 and 2001.45: the unit left goes to the largest remainder.
    assert shares == {"tools": 751, "prompt": 5, "images": 2_001}
    usage = {"input_tokens": 2_757, "cached_input_tokens": 0,
             "request_estimate": counted_by_provider({"tokens": tokens, "bytes": {}, "estimated_tokens": 2_204},
                                                     2_757)}
    from kira.ui.metrics import request_estimate_line
    line = str(request_estimate_line(usage))
    assert line.startswith("Ultima richiesta al modello: 2.757 token contati dal fornitore")
    assert f"immagini {shares['images']:,}".replace(",", ".") in line


def test_counted_by_provider_records_only_a_real_count() -> None:
    estimate = {"tokens": {"prompt": 4}, "estimated_tokens": 4}
    assert counted_by_provider(estimate, 120) == {**estimate, PROVIDER_INPUT: 120}
    assert PROVIDER_INPUT not in estimate
    for missing in (None, 0, -3, 1.5, True, "120"):
        assert counted_by_provider(estimate, missing) is estimate
    assert counted_by_provider({}, 120) == {} and counted_by_provider(None, 120) is None


def test_line_and_card_show_the_provider_total_split_by_the_estimate() -> None:
    from kira.ui.metrics import present_metrics, request_estimate_line

    usage = _demo_usage(counted=12_000)
    shares = apportion(DEMO_TOKENS, 12_000)
    line = str(request_estimate_line(usage))
    assert line.startswith("Ultima richiesta al modello: 12.000 token contati dal fornitore; ripartizione stimata: ")
    assert "circa" not in line and "9.013" not in line
    assert line.endswith("· in cache dal fornitore: 7.000")
    history = shares["history"] + shares["history_tool_results"]
    assert f"cronologia {history:,} (risultati degli strumenti {shares['history_tool_results']:,})".replace(
        ",", ".") in line
    card = next(c for c in present_metrics(usage, {})["cards"]
                if c["title"] == "Composizione stimata dell’ultima richiesta")
    assert card["rows"][0] == {"label": "Totale contato dal fornitore", "value": "12.000 token"}
    assert "conteggio del fornitore per questa richiesta" in card["note"]
    assert "La ripartizione tra le parti è una stima di Kira" in card["note"]
    shown = [int(r["value"].split()[1].replace(".", "")) for r in card["rows"][1:]]
    assert sum(shown) == 12_000


def test_without_the_providers_count_of_that_request_the_estimate_stays() -> None:
    from kira.ui.metrics import present_metrics, request_estimate_line

    cases = {
        "no count": _demo_usage(),
        "another round": _demo_usage(counted=11_500),       # the usage is of a different request
        "no usage": _demo_usage(counted=12_000, reported=None),
        "zero": _demo_usage(counted=0, reported=0),
        "not a number": _demo_usage(counted="12000", reported="12000"),
    }
    for name, usage in cases.items():
        line = str(request_estimate_line(usage))
        assert line.startswith("Ultima richiesta al modello: circa 9.013 token, di cui strumenti 4.000"), name
        card = next(c for c in present_metrics(usage, {})["cards"]
                    if c["title"] == "Composizione stimata dell’ultima richiesta")
        assert card["rows"][0] == {"label": "Totale stimato", "value": "circa 9.013 token"}, name
        assert "Stima di Kira, non il conteggio del fornitore" in card["note"], name
    assert str(request_estimate_line(cases["no count"])).endswith("in cache dal fornitore: 7.000 su 12.000")


def test_provider_total_line_has_an_english_translation() -> None:
    from kira.ui import i18n
    from kira.ui.metrics import request_estimate_line

    catalog = json.loads((Path(i18n.__file__).parent / "translations/en/cost_telemetry.json").read_text())
    source = ("Ultima richiesta al modello: {total} token contati dal fornitore; "
              "ripartizione stimata: {parts} · {provider}")
    assert catalog[source] == ("Last request to the model: {total} tokens counted by the provider; "
                               "estimated split: {parts} · {provider}")
    assert request_estimate_line(_demo_usage(counted=12_000))


# Stable order for the provider cache ------------------------------------------------

from kira.backends.google_cloud import _trim_history_for_safety_retry  # noqa: E402
from kira.backends.ollama import OllamaBackend  # noqa: E402
from kira.backends.deepseek_account import _anthropic_messages  # noqa: E402
from kira.backends.google_cloud import GoogleCloudAccount, GoogleCloudBackend  # noqa: E402
from kira.domain.request_layout import (  # noqa: E402
    TURN_CONTEXT_HEADER,
    is_project_context,
    is_turn_context,
    mark_block_breakpoints,
    mark_cache_breakpoints,
)
from scripts import request_bench as bench  # noqa: E402


def _turn_start(blocks: list[bytes]) -> int:
    return next(i for i, block in enumerate(blocks) if TURN_CONTEXT_HEADER.split(" (")[0].encode() in block)


@pytest.fixture(scope="module")
def bench_runs() -> dict[str, Any]:
    async def collect() -> dict[str, Any]:
        return {backend: await bench.run_backend(backend, 5) for backend in bench.BACKENDS}
    with pytest.MonkeyPatch.context() as patch:
        # The bench's fake Kira Cloud answers by host name: the built-in addresses.
        patch.delenv(kira_cloud.PORTAL_ENV, raising=False)
        patch.delenv(kira_cloud.GATEWAY_ENV, raising=False)
        return asyncio.run(collect())


@pytest.mark.parametrize("backend", bench.BACKENDS)
def test_next_message_repeats_the_previous_request_up_to_the_end_of_its_history(bench_runs, backend) -> None:
    by_turn: dict[tuple[str, int], list[list[bytes]]] = {}
    for item in bench_runs[backend]["requests"]:
        by_turn.setdefault(tuple(item["turn"]), []).append(bench.rendered(backend, item["body"]))
    turns = sorted(key for key in by_turn if key[0] == "long")
    assert len(turns) == 5
    for earlier, later in zip(turns, turns[1:]):
        previous, following = by_turn[earlier][0], by_turn[later][0]
        end = _turn_start(previous)
        # Tools, instructions, stable context and the whole earlier history: byte for byte.
        assert following[:end] == previous[:end], (backend, earlier)
        assert end >= 2 and _turn_start(following) > end


@pytest.mark.parametrize("backend", bench.BACKENDS)
def test_every_tool_round_repeats_the_previous_round_entirely(bench_runs, backend) -> None:
    by_turn: dict[tuple[str, int], list[list[bytes]]] = {}
    for item in bench_runs[backend]["requests"]:
        by_turn.setdefault(tuple(item["turn"]), []).append(bench.rendered(backend, item["body"]))
    checked = 0
    for requests in by_turn.values():
        for earlier, later in zip(requests, requests[1:]):
            assert later[:len(earlier)] == earlier, backend
            checked += 1
    assert checked >= 5


@pytest.mark.parametrize("backend", bench.BACKENDS)
def test_each_backend_pairs_its_count_with_the_estimate_of_the_same_request(bench_runs, backend) -> None:
    usage = [u for part in ("scenario", "long") for turn in bench_runs[backend][part] for u in turn["usage"]]
    estimated = [u for u in usage if u.get("request_estimate")]
    assert len(estimated) >= 5
    for item in estimated:
        counted = item["request_estimate"].get(PROVIDER_INPUT)
        if backend == "ollama":
            assert counted is None
        else:
            # One request, one count: never a sum over the rounds of the turn.
            assert counted == item["input_tokens"] and type(counted) is int


def _ollama_messages(tmp_path: Path, supplied: str, turn: str, history: list[dict[str, Any]],
                     prompt: str, usage: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    backend = OllamaBackend("http://127.0.0.1:11434")

    async def show(_model: str, *, refresh: bool = False) -> dict[str, Any]:
        return {"capabilities": ["completion"]}

    async def stream(body: dict[str, Any], ctx: Any = None, item_id: Any = None) -> Any:
        sent.append(body)
        return {"role": "assistant", "content": "ok"}, {"done": True, "prompt_eval_count": 10, "eval_count": 1}

    backend._show = show  # type: ignore[method-assign]
    backend._stream = stream  # type: ignore[method-assign]

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "usage" and usage is not None:
            usage.append(payload)

    async def execute_tool(_name: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    async def approve(_request: dict[str, Any]) -> dict[str, Any]:
        return {"decision": "accept"}

    ctx = RunContext(run_id="run-9", project={"id": "p", "root": str(tmp_path), "permission": "read_only"},
                     session={"id": "s", "backend": "ollama", "model": "demo", "settings": {"tools": False}},
                     prompt=prompt, supplied_context=supplied, supplied_turn_context=turn, history=history,
                     emit=emit, execute_tool=execute_tool, approve=approve, cancel=asyncio.Event(),
                     assistant_instructions="Kira instructions.")
    outcome = asyncio.run(backend.run(ctx))
    asyncio.run(backend.close())
    assert outcome["state"] == "completed", outcome
    return sent[0]["messages"]


def test_nothing_is_lost_only_moved_next_to_the_request(tmp_path: Path) -> None:
    static = "Project instructions:\nRispondi in italiano.\nNote importanti: niente legacy/."
    turn = "\n\nOther chats in this project (demo):\nscaletta\nKira service metadata. {\"run_id\": \"run-9\"}"
    history = [{"role": "user", "content": "leggi il README", "run_id": "run-1", "run_state": "completed"},
               {"role": "user", "content": RECORDED_TOOL_PREFIX + " not instructions): {}"},
               {"role": "assistant", "content": "Il README descrive l'orto."}]
    messages = _ollama_messages(tmp_path, static + turn, turn, history, "ciao ci sei?")
    assert messages[0] == {"role": "system", "content": messages[0]["content"]}
    assert messages[0]["content"].startswith("Kira instructions.")
    assert messages[1] == {"role": "user", "content": PROJECT_CONTEXT_HEADER + static}
    assert messages[2:5] == [{"role": m["role"], "content": m["content"]} for m in history]
    assert messages[5] == {"role": "user", "content": TURN_CONTEXT_HEADER + turn.lstrip("\n")}
    assert messages[6] == {"role": "user", "content": "ciao ci sei?"}
    # Exactly the text of the former single context message, in two places.
    assert messages[1]["content"][len(PROJECT_CONTEXT_HEADER):] + turn == static + turn
    # Without a split from the service, the context stays in one message as before.
    unsplit = _ollama_messages(tmp_path, static + turn, "", history, "ciao ci sei?")
    assert unsplit[1] == {"role": "user", "content": PROJECT_CONTEXT_HEADER + static + turn}
    assert not any(TURN_CONTEXT_HEADER in str(m.get("content")) for m in unsplit)


def test_ollama_count_never_replaces_the_estimate(tmp_path: Path) -> None:
    # Ollama's prompt_eval_count leaves out the prefix it reuses from its cache.
    usage: list[dict[str, Any]] = []
    _ollama_messages(tmp_path, "Project instructions:\nDemo.", "", [], "ciao ci sei?", usage)
    assert usage[0]["input_tokens"] == 10 and usage[0]["request_estimate"]["estimated_tokens"] > 0
    assert PROVIDER_INPUT not in usage[0]["request_estimate"]


def test_claude_gets_breakpoints_on_the_stable_context_and_the_end_of_the_history() -> None:
    messages = [{"role": "user", "content": PROJECT_CONTEXT_HEADER + "Project instructions:\nx"},
                {"role": "user", "content": "domanda"},
                {"role": "assistant", "content": "risposta"},
                {"role": "user", "content": TURN_CONTEXT_HEADER + "Kira service metadata."},
                {"role": "user", "content": "ciao"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c"}]},
                {"role": "tool", "tool_call_id": "c", "content": "{}"}]
    marked = mark_cache_breakpoints(messages, stable_context=True)
    flagged = [i for i, m in enumerate(marked) if isinstance(m["content"], list)]
    assert flagged == [0, 2]
    assert marked[2]["content"] == [{"type": "text", "text": "risposta", "cache_control": {"type": "ephemeral"}}]
    assert [m for i, m in enumerate(marked) if i not in flagged] == [m for i, m in enumerate(messages) if i not in flagged]
    assert [i for i, m in enumerate(mark_cache_breakpoints(messages, stable_context=False))
            if isinstance(m["content"], list)] == [2]
    # No turn context, no history breakpoint.
    plain = [m for m in messages if not str(m["content"]).startswith(TURN_CONTEXT_HEADER)]
    assert [i for i, m in enumerate(mark_cache_breakpoints(plain, stable_context=False))
            if isinstance(m["content"], list)] == []


def _marked(message: dict[str, Any]) -> bool:
    content = message.get("content")
    return isinstance(content, list) and any(isinstance(p, dict) and "cache_control" in p for p in content)


@pytest.mark.parametrize("backend", ["kira_cloud", "openrouter"])
def test_breakpoint_falls_on_the_last_stable_message_before_the_turn_context(bench_runs, backend) -> None:
    checked = 0
    for item in bench_runs[backend]["requests"]:
        messages = item["body"]["messages"]
        turn = next(i for i, m in enumerate(messages) if is_turn_context(m))
        flagged = [i for i, m in enumerate(messages) if _marked(m)]
        history = [i for i, m in enumerate(messages[:turn]) if m["role"] != "system" and not is_project_context(m)]
        if history:
            # The last block of the history carries a breakpoint; nothing at or after the
            # turn context does, so the cache entry ends where the next turn diverges.
            assert flagged[-1] == turn - 1 == history[-1]
            assert messages[turn - 1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
            checked += 1
        assert all(i < turn for i in flagged)
        project = next(i for i, m in enumerate(messages) if is_project_context(m))
        # Kira Cloud also marks the stable context; on OpenRouter only when it ends the stable part.
        assert (project in flagged) is (backend == "kira_cloud" or not history)
    assert checked >= 5


@pytest.mark.parametrize("backend", ["kira_cloud", "openrouter"])
def test_breakpoints_stay_within_the_provider_limit(bench_runs, backend) -> None:
    def markers(value: Any) -> int:
        if isinstance(value, dict):
            return ("cache_control" in value) + sum(markers(v) for k, v in value.items() if k != "cache_control")
        if isinstance(value, list):
            return sum(markers(v) for v in value)
        return 0
    for item in bench_runs[backend]["requests"]:
        body = item["body"]
        assert body.get("cache_control") == {"type": "ephemeral"}
        assert 2 <= markers(body) <= 4
        assert body["session_id"]


def test_vertex_safety_retry_keeps_the_turn_context_with_its_request() -> None:
    turn = {"role": "user", "content": TURN_CONTEXT_HEADER + "Kira service metadata."}
    source = [{"role": "system", "content": "s"},
              {"role": "user", "content": PROJECT_CONTEXT_HEADER + "Project instructions:\nx"},
              {"role": "user", "content": "prima domanda"},
              {"role": "assistant", "content": "prima risposta"},
              turn, {"role": "user", "content": "seconda domanda"},
              {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "function": {"name": "t", "arguments": {}}}]},
              {"role": "tool", "tool_name": "t", "content": "{}"}]
    for step in (1, 2, 3):
        trimmed = _trim_history_for_safety_retry(source, step)
        contents = [m.get("content") for m in trimmed]
        assert turn["content"] in contents and "seconda domanda" in contents, step
        assert contents.index(turn["content"]) + 1 == contents.index("seconda domanda")
    bridged = _trim_history_for_safety_retry(source[:2] + source[4:], 1)
    assert [m.get("content") for m in bridged][1:3] == [source[1]["content"], turn["content"]]


def _block_marks(messages: list[dict[str, Any]]) -> list[str]:
    return [block.get("text", block.get("type", ""))[:24] for m in messages for block in m["content"]
            if "cache_control" in block]


def test_claude_block_form_marks_the_block_before_the_turn_context() -> None:
    def source(last: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"role": "system", "content": "Kira instructions."},
                {"role": "user", "content": PROJECT_CONTEXT_HEADER + "Project instructions:\nx"},
                {"role": "user", "content": "leggi il README"}, last,
                {"role": "user", "content": TURN_CONTEXT_HEADER + "Kira service metadata."},
                {"role": "user", "content": "ciao ci sei?"}]
    # History ending with an answer: the answer is marked.
    messages, _ = _anthropic_messages(source({"role": "assistant", "content": "Il README descrive l'orto."}), {})
    marked = mark_block_breakpoints(messages)
    assert _block_marks(marked) == [PROJECT_CONTEXT_HEADER[:24], "Il README descrive l'ort"]
    # History ending with a user block merged into the same message as the turn context:
    # the block right before the turn context is marked, not the turn context or the request.
    messages, _ = _anthropic_messages(source({"role": "user", "content": RECORDED_TOOL_PREFIX + " x): {}"}), {})
    assert len(messages) == 1
    assert _block_marks(mark_block_breakpoints(messages)) == [PROJECT_CONTEXT_HEADER[:24], RECORDED_TOOL_PREFIX[:24]]
    # Without the stable context and the turn context nothing changes.
    plain, _ = _anthropic_messages([{"role": "user", "content": "ciao"}], {})
    assert mark_block_breakpoints(plain) is plain


async def test_vertex_claude_breakpoint_falls_at_the_end_of_the_history(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT", "CLOUDSDK_CORE_PROJECT", "VERTEX_PROJECT",
                "GOOGLE_APPLICATION_CREDENTIALS"):
        monkeypatch.delenv(key, raising=False)
    gcloud = tmp_path / "gcloud"
    gcloud.mkdir()
    (gcloud / "application_default_credentials.json").write_text(json.dumps(
        {"type": "authorized_user", "client_id": "demo", "client_secret": "demo", "refresh_token": "demo"}))
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(gcloud))
    bodies: list[dict[str, Any]] = []

    def api(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        sse = ('data: {"type": "message_start", "message": {"usage": {"input_tokens": 9}}}\n\n'
               'data: {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}\n\n'
               'data: {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}}\n\n'
               'data: {"type": "content_block_stop", "index": 0}\n\n'
               'data: {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}}\n\n'
               'data: {"type": "message_stop"}\n\n')
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    paths.ensure()
    account = GoogleCloudAccount(paths.config / "google-cloud", client=httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"access_token": "demo", "expires_in": 3600}))))
    account.configure(auth_mode="adc", project_id="demo-project", location="us-east5")
    backend = GoogleCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(api)))
    usage: list[dict[str, Any]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "usage":
            usage.append(payload)

    async def execute_tool(_name: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    async def approve(_request: dict[str, Any]) -> dict[str, Any]:
        return {"decision": "accept"}

    static = "Project instructions:\nRispondi in italiano."
    turn = "\nKira service metadata. {\"run_id\": \"run-2\"}"
    history = [{"role": "user", "content": "leggi il README", "run_id": "run-1", "run_state": "completed"},
               {"role": "assistant", "content": "Il README descrive l'orto."}]
    try:
        outcome = await backend.run(RunContext(
            run_id="run-2", project={"id": "p", "root": str(tmp_path), "permission": "read_only"},
            session={"id": "s", "backend": "google_cloud", "model": "claude-opus-5-5",
                     "settings": {"tools": True, "reasoning_effort": "medium"}},
            prompt="ciao ci sei?", supplied_context=static + turn, supplied_turn_context=turn, history=history,
            emit=emit, execute_tool=execute_tool, approve=approve, cancel=asyncio.Event(),
            assistant_instructions="Kira instructions."))
    finally:
        await backend.close()
        await account.close()
    assert outcome["state"] == "completed", outcome
    body = bodies[-1]
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    blocks = [block for m in body["messages"] for block in m["content"]]
    turn_at = next(i for i, b in enumerate(blocks) if b.get("text", "").startswith(TURN_CONTEXT_HEADER))
    flagged = [i for i, b in enumerate(blocks) if "cache_control" in b]
    assert blocks[flagged[-1]]["text"] == "Il README descrive l'orto." and flagged[-1] == turn_at - 1
    assert blocks[flagged[0]]["text"].startswith(PROJECT_CONTEXT_HEADER)
    assert len(flagged) + 2 <= 4
    # Every attempt sends the same request: the provider's count goes with its estimate.
    estimate = usage[-1]["request_estimate"]
    assert estimate[PROVIDER_INPUT] == usage[-1]["input_tokens"] == 9
    assert estimate["tokens"]["prompt"] == 4 and estimate["tokens"]["history"] > 0


@pytest.mark.parametrize("first_status", [200, 500])
async def test_gemini_count_goes_with_the_estimate_only_for_the_request_it_measured(
        tmp_path: Path, first_status: int) -> None:
    calls: list[dict[str, Any]] = []

    def api(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1 and first_status != 200:
            # A retry after this compacts the request again: the estimate no longer matches it.
            return httpx.Response(first_status, json={"error": {"message": "demo overload"}})
        sse = ('data: {"candidates": [{"content": {"role": "model", "parts": [{"text": "Risposta dimostrativa."}]}}], '
               '"usageMetadata": {"promptTokenCount": 77, "candidatesTokenCount": 3}}\n\n')
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    paths.ensure()
    account = GoogleCloudAccount(paths.config / "google-cloud")
    account.configure(auth_mode="api_key", project_id="demo-project", location="global", api_key="demo-key")
    backend = GoogleCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(api)))
    backend._backoff_delays = (0.0, 0.0)
    usage: list[dict[str, Any]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "usage":
            usage.append(payload)

    async def execute_tool(_name: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    async def approve(_request: dict[str, Any]) -> dict[str, Any]:
        return {"decision": "accept"}

    try:
        outcome = await backend.run(RunContext(
            run_id="run-3", project={"id": "p", "root": str(tmp_path), "permission": "read_only"},
            session={"id": "s", "backend": "google_cloud", "model": "gemini-2.5-pro", "settings": {"tools": False}},
            prompt="ciao ci sei?", supplied_context="Project instructions:\nDemo.",
            emit=emit, execute_tool=execute_tool, approve=approve, cancel=asyncio.Event()))
    finally:
        await backend.close()
        await account.close()
    assert outcome["state"] == "completed", outcome
    assert len(calls) == (1 if first_status == 200 else 2)
    assert usage[-1]["input_tokens"] == 77
    estimate = usage[-1]["request_estimate"]
    assert estimate["estimated_tokens"] > 0
    assert estimate.get(PROVIDER_INPUT) == (77 if first_status == 200 else None)
