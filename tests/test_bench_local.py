"""bench_local against a fake local server (Ollama and OpenAI-compatible): no model involved."""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from scripts import bench_local as bench

MIB = 1024 * 1024
MODEL = "fake-model"
def _tool(name: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": name, "parameters": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}}


SMALL_TOOLS = [
    _tool("read_file", {"path": {"type": "string"}}, ["path"]),
    _tool("search_files", {"path": {"type": "string"}, "query": {"type": "string"}}, ["query"]),
    _tool("write_file", {"path": {"type": "string"}, "content": {"type": "string"},
                         "expected_sha256": {"type": ["string", "null"]}}, ["path", "content", "expected_sha256"]),
    _tool("browser__navigate", {"url": {"type": "string"}}, ["url"]),
]
SMALL_KIRA = {"messages": [{"role": "system", "content": "You are Kira."},
                           {"role": "user", "content": "Kira context: request " + bench.KIRA_TOOL_PROMPT}],
              "tools": SMALL_TOOLS, "kira_version": "test",
              "permission": "trusted_host", "vision": True, "tool_names": [t["function"]["name"] for t in SMALL_TOOLS],
              "system_chars": 13, "bytes": 1000, "stable_sha256": "0" * 64}


# A scripted model ------------------------------------------------------------------------

def _decide(messages: list[dict[str, Any]], tools: list[Any], bad_calls: bool) -> tuple[str, Any]:
    """('text', str) or ('call', (name, arguments)) for the conversation so far."""
    last = messages[-1]
    if last["role"] == "tool":
        result = json.loads(last["content"])
        if result.get("ok") and "matches" in result:
            return "text", "I TODO sono 3, tutti in src/orto.py."
        if result.get("ok") and str(result.get("path", "")).endswith("note.txt") and "content" in result:
            return "call", ("write_file", {"path": "note.txt",
                                           "content": result["content"].replace("versione 1", "versione 2"),
                                           "expected_sha256": result["sha256"]})
        if result.get("ok") and "content" in result:
            code = re.search(r"ORTO-\d+", result["content"])
            return "text", f"Il codice del progetto è {code.group(0) if code else '?'}."
        return "text", "Fatto." if result.get("ok") else "Errore."
    text = last["content"]
    needle = re.search(r"nella riga (\d+)\?", text)
    if needle:
        return "text", str(int(needle.group(1)) * 37 % 1000)
    if tools and "README" in text:
        return "call", ("read_file", {"file": "README.md"} if bad_calls else {"path": "README.md"})
    if tools and "TODO" in text:
        return "call", ("search_files", {"query": "TODO", "path": "."})
    if tools and "note.txt" in text:
        return "call", ("read_file", {"path": "note.txt"})
    return "text", "pronto"


class FakeServer:
    """Ollama's native API and an OpenAI-compatible API on one local port."""

    def __init__(self, bad_calls: bool = False, timings: bool = True) -> None:
        self.bad_calls, self.timings = bad_calls, timings
        self.last_prompt = ""
        self.loaded = False
        self.unloads = 0
        self.bodies: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def _json(self, payload: Any, status: int = 200) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/version":
                    return self._json({"version": "0.99.0-fake"})
                if self.path == "/api/ps":
                    return self._json({"models": [{"name": MODEL + ":latest", "model": MODEL + ":latest",
                                                   "size": 2000 * MIB, "size_vram": 1000 * MIB,
                                                   "context_length": 65536}] if outer.loaded else []})
                if self.path == "/v1/models":
                    return self._json({"data": [{"id": MODEL, "meta": {"n_ctx_train": 262144}}]})
                if self.path == "/props":
                    return self._json({"build_info": "b13098-fake",
                                       "default_generation_settings": {"n_ctx": 65536}})
                self._json({"error": "not found"}, 404)

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                if self.path == "/api/show":
                    if body["model"] != MODEL:
                        return self._json({"error": f"model '{body['model']}' not found"}, 404)
                    return self._json({"details": {"family": "qwen4", "quantization_level": "IQ2_S"},
                                       "model_info": {"qwen4.context_length": 262144},
                                       "parameters": "num_ctx                        65536\n",
                                       "capabilities": ["completion", "tools", "vision"]})
                if self.path == "/api/generate":
                    outer.loaded = False
                    outer.unloads += 1
                    return self._json({"done": True, "done_reason": "unload"})
                outer.bodies.append(body)
                if self.path == "/api/chat":
                    return self._ollama(body)
                if self.path == "/v1/chat/completions":
                    return self._openai(body)
                self._json({"error": "not found"}, 404)

            def _tokens(self, body: dict[str, Any]) -> tuple[int, int, bool]:
                prompt = json.dumps([body.get("tools"), body["messages"]])
                common = 0
                for x, y in zip(prompt, outer.last_prompt):
                    if x != y:
                        break
                    common += 1
                outer.last_prompt = prompt
                was_loaded, outer.loaded = outer.loaded, True
                total = len(prompt) // 4
                return total, total - common // 4, not was_loaded

            def _stream(self, kind: str, chunks: list[str]) -> None:
                self.send_response(200)
                self.send_header("content-type", kind)
                self.end_headers()
                for chunk in chunks:
                    time.sleep(0.005)
                    self.wfile.write(chunk.encode())
                    self.wfile.flush()

            def _ollama(self, body: dict[str, Any]) -> None:
                total, processed, loading = self._tokens(body)
                kind, value = _decide(body["messages"], body.get("tools") or [], outer.bad_calls)
                if kind == "call":
                    parts = [{"message": {"role": "assistant", "content": "", "tool_calls": [
                        {"function": {"name": value[0], "arguments": value[1]}}]}, "done": False}]
                else:
                    parts = [{"message": {"role": "assistant", "thinking": "hmm"}, "done": False},
                             {"message": {"role": "assistant", "content": value[:4]}, "done": False},
                             {"message": {"role": "assistant", "content": value[4:]}, "done": False}]
                parts.append({"message": {"role": "assistant", "content": ""}, "done": True,
                              "done_reason": "stop", "total_duration": 2_000_000_000,
                              "load_duration": 250_000_000 if loading else 1_000_000,
                              "prompt_eval_count": processed, "prompt_eval_duration": processed * 1_000_000,
                              "eval_count": 10, "eval_duration": 500_000_000})
                self._stream("application/x-ndjson", [json.dumps(p) + "\n" for p in parts])

            def _openai(self, body: dict[str, Any]) -> None:
                total, processed, _ = self._tokens(body)
                messages = [dict(m, content=m.get("content") or "") for m in body["messages"]]
                kind, value = _decide(messages, body.get("tools") or [], outer.bad_calls)
                if kind == "call":
                    arguments = json.dumps(value[1])
                    deltas = [{"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                               "function": {"name": value[0], "arguments": arguments[:5]}}]},
                              {"tool_calls": [{"index": 0, "function": {"arguments": arguments[5:]}}]}]
                    finish = "tool_calls"
                else:
                    deltas = [{"reasoning_content": "hmm"}, {"content": value[:4]}, {"content": value[4:]}]
                    finish = "stop"
                records: list[dict[str, Any]] = [{"choices": [{"index": 0, "delta": d}]} for d in deltas]
                records.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
                final: dict[str, Any] = {"choices": [], "usage": {
                    "prompt_tokens": total, "completion_tokens": 10, "total_tokens": total + 10,
                    "prompt_tokens_details": {"cached_tokens": total - processed}}}
                if outer.timings:
                    final["timings"] = {"prompt_n": processed, "prompt_ms": processed * 1.0,
                                        "predicted_n": 10, "predicted_ms": 500.0, "cache_n": total - processed}
                records.append(final)
                self._stream("text/event-stream",
                             [f"data: {json.dumps(r)}\n\n" for r in records] + ["data: [DONE]\n\n"])

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> FakeServer:
        self.thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class FakeProbes(bench.Probes):
    def __init__(self) -> None:
        self.names, self.nvidia, self.psutil, self.ram_method = {"ollama"}, "nvidia-smi", None, "fake"
        self.count = 0

    def gpus(self) -> list[dict[str, Any]]:
        return [{"name": "Fake RTX", "memory_total_mib": 12288.0, "driver": "1.0"}]

    def system_ram_mib(self) -> tuple[float | None, float | None]:
        return 20000.0, 40960.0

    def sample(self) -> dict[str, Any]:
        self.count += 1
        return {"vram_mib": 1000.0 + self.count, "ram_server_mib": 500.0, "ram_system_mib": 20000.0}


@pytest.fixture
def small_kira(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "capture_kira_request", lambda *_: SMALL_KIRA)


def _args(server: FakeServer, kind: str, tmp_path: Path, *extra: str) -> Any:
    return bench.parse_args(["--server", kind, "--url", server.url, "--model", MODEL, "--reps", "2",
                             "--long-sizes", "400,800", "--sample-interval", "0.01",
                             "--output", str(tmp_path / f"{kind}.json"), *extra])


# Pure parts -----------------------------------------------------------------------------

def test_tool_calls_are_checked_against_the_offered_schemas() -> None:
    assert bench.call_problem("read_file", {"path": "README.md"}, SMALL_TOOLS) is None
    assert bench.call_problem("read_file", {"file": "x"}, SMALL_TOOLS) == "arguments: missing path"
    assert bench.call_problem("read_file", {"path": "x", "extra": 1}, SMALL_TOOLS) == "arguments: unexpected extra"
    assert bench.call_problem("read_file", {"path": 3}, SMALL_TOOLS) == "arguments.path: expected string"
    assert bench.call_problem("read_file", '{"path": "x"', SMALL_TOOLS) == "arguments are not an object"
    assert bench.call_problem("delete_all", {}, SMALL_TOOLS) == "unknown tool"
    nullable = {"path": "a", "content": "b", "expected_sha256": None}
    assert bench.call_problem("write_file", nullable, SMALL_TOOLS) is None
    schema = {"type": "object", "properties": {"n": {"type": "integer"}, "tags": {
        "type": "array", "items": {"type": "string"}, "minItems": 1}, "mode": {"enum": ["a", "b"]}}}
    assert bench.schema_problem({"n": True}, schema) == "arguments.n: expected integer"
    assert bench.schema_problem({"tags": []}, schema) == "arguments.tags: too few items"
    assert bench.schema_problem({"tags": ["x", 1]}, schema) == "arguments.tags[1]: expected string"
    assert bench.schema_problem({"mode": "c"}, schema) == "arguments.mode: not one of the allowed values"
    assert bench.schema_problem({"n": 2, "tags": ["x"], "mode": "a"}, schema) is None


def test_metrics_come_from_the_server_counters() -> None:
    ollama = bench.OllamaServer.metrics({"ttft_s": 1.5, "first_content_s": 2.0, "total_s": 4.0, "final": {
        "load_duration": 3e9, "prompt_eval_count": 2000, "prompt_eval_duration": 1e9,
        "eval_count": 50, "eval_duration": 2.5e9, "total_duration": 4e9, "done_reason": "stop"}})
    assert (ollama["load_s"], ollama["prompt_tps"], ollama["gen_tps"]) == (3.0, 2000.0, 20.0)
    assert ollama["finish"] == "stop" and ollama["estimated"] == []
    openai = bench.OpenAIServer.metrics({"ttft_s": 1.0, "total_s": 3.0, "final": {
        "finish_reason": "stop", "usage": {"prompt_tokens": 1200, "completion_tokens": 40},
        "timings": {"prompt_n": 200, "prompt_ms": 400.0, "predicted_n": 40, "predicted_ms": 1600.0,
                    "cache_n": 1000}}})
    assert (openai["prompt_tokens"], openai["prompt_processed_tokens"], openai["cached_tokens"]) == (1200, 200, 1000)
    assert (openai["prompt_tps"], openai["gen_tps"], openai["load_s"]) == (500.0, 25.0, None)
    # Without llama-server's timings the speeds are estimated from the client clock.
    plain = bench.OpenAIServer.metrics({"ttft_s": 2.0, "total_s": 4.0, "final": {"usage": {
        "prompt_tokens": 1000, "completion_tokens": 40, "prompt_tokens_details": {"cached_tokens": 600}}}})
    assert (plain["prompt_processed_tokens"], plain["prompt_tps"], plain["gen_tps"]) == (400, 200.0, 20.0)
    assert plain["estimated"] == ["prompt_s", "gen_s"]


def test_memory_readings_are_parsed_and_sampled() -> None:
    assert bench.parse_nvidia_used("1024\n2048\n") == 3072
    assert bench.parse_nvidia_used("[N/A]\n") is None
    tasklist = ('"ollama.exe","100","Console","1","1.048.576 K"\n'
                '"ollama app.exe","101","Console","1","20,480 K"\n"python.exe","7","Console","1","9 K"\n')
    assert bench.parse_tasklist(tasklist, {"ollama", "ollama app"}) == 1044.0
    assert bench.parse_tasklist(tasklist, {"llama-server"}) is None
    with bench.Sampler(FakeProbes(), 0.01) as sampler:
        time.sleep(0.1)
    result = sampler.result()
    assert result["vram_before_mib"] == 1001.0 and result["vram_peak_mib"] > 1001.0
    assert result["ram_server_peak_mib"] == 500.0 and result["samples"] >= 2


def test_long_prompt_has_about_the_requested_size_and_one_answer() -> None:
    text, answer = bench.long_prompt(16000, "abc")
    assert 15000 <= len(text) / bench.CHARS_PER_TOKEN <= 16200
    needle = int(re.search(r"nella riga (\d+)\?", text).group(1))  # type: ignore[union-attr]
    assert answer == str(needle * 37 % 1000) and text.startswith("Sessione di misura abc.")


# Kira's real request -----------------------------------------------------------------------

def test_kira_request_is_captured_from_the_app_code(tmp_path: Path) -> None:
    root = tmp_path / "progetto"
    bench.reset_project(root)
    kira = bench.capture_kira_request(root, MODEL, "trusted_host", True)
    names = kira["tool_names"]
    assert {"list_files", "search_files", "read_file", "write_file", "run_command"} <= set(names)
    assert any(n.startswith("browser__") for n in names) and any(n.startswith("computer__") for n in names)
    assert kira["messages"][0]["role"] == "system" and "Kira" in kira["messages"][0]["content"]
    assert kira["messages"][-1]["role"] == "user" and bench.KIRA_TOOL_PROMPT not in [
        m["content"] for m in kira["messages"]]
    assert kira["bytes"] > 15000 and len(kira["stable_sha256"]) == 64
    read_only = bench.capture_kira_request(root, MODEL, "read_only", False)
    assert "write_file" not in read_only["tool_names"]
    assert not any(n.startswith("computer__") for n in read_only["tool_names"])
    messages = bench.kira_messages(kira, "Altra domanda", "n0")
    assert messages[0]["content"].startswith("Sessione di misura n0.")
    assert messages[-1] == {"role": "user", "content": "Altra domanda"}
    assert not any(bench.KIRA_TOOL_PROMPT in m["content"] for m in messages)


# Whole runs against the fake server -------------------------------------------------------

def test_ollama_run_with_kira_request(tmp_path: Path) -> None:
    with FakeServer() as server:
        args = _args(server, "ollama", tmp_path, "--num-ctx", "65536")
        report = bench.run(args, probes=FakeProbes(), log=lambda _: None)
    scenarios = report["scenarios"]
    assert list(scenarios) == ["short", "kira_tool", "long_400", "long_800", "prefix_cache", "agentic"]
    meta = report["meta"]
    assert meta["server"]["version"] == "0.99.0-fake" and meta["server"]["context_length"] == 65536
    assert meta["server"]["num_ctx_model_default"] == 65536
    assert meta["server"]["loaded"] == {"size_mib": 2000, "size_vram_mib": 1000, "vram_share_pct": 50.0,
                                        "context_length": 65536}
    assert meta["host"]["gpus"][0]["name"] == "Fake RTX" and meta["kira_request"]["vision"] is True
    short = scenarios["short"]["summary"]
    assert short["requests"] == 2 and short["errors"] == 0 and short["load_s"] == 0.25
    assert short["prompt_tps"] == 1000.0 and short["gen_tps"] == 20.0 and short["vram_peak_mib"] > 1000
    first = scenarios["short"]["requests"][0]["metrics"]
    assert 0 < first["ttft_s"] <= first["first_content_s"] <= first["total_s"]
    assert scenarios["kira_tool"]["summary"]["valid_rate"] == 100.0
    assert scenarios["kira_tool"]["summary"]["expected_rate"] == 100.0
    assert scenarios["kira_tool"]["summary"]["prompt_tokens_max"] > 3000
    assert scenarios["long_800"]["summary"]["answer_found_rate"] == 100.0
    prefix = scenarios["prefix_cache"]["summary"]
    assert prefix["processed_saved_pct"] > 90 and len(scenarios["prefix_cache"]["pairs"]) == 2
    agentic = scenarios["agentic"]["summary"]
    assert agentic["success_rate"] == 100.0 and agentic["valid_call_rate"] == 100.0
    assert agentic["tasks"]["edit"] == {"success_rate": 100.0, "rounds": 3, "total_s": agentic["tasks"]["edit"]["total_s"]}
    # What went over the wire is what Kira sends to Ollama.
    chat = next(b for b in server.bodies if b.get("tools"))
    assert chat["options"] == {"num_predict": 2048, "num_ctx": 65536} and chat["keep_alive"] == "10m"
    tool_turn = next(b for b in server.bodies if b["messages"][-1]["role"] == "tool")
    assert set(tool_turn["messages"][-1]) == {"role", "tool_name", "content"}
    assert set(tool_turn["messages"][-2]["tool_calls"][0]) == {"function"}
    saved = json.loads((tmp_path / "ollama.json").read_text(encoding="utf-8"))
    assert saved["scenarios"]["agentic"]["summary"]["success_rate"] == 100.0 and saved["meta"]["complete"]
    table = (tmp_path / "ollama.md").read_text(encoding="utf-8")
    assert "| kira_tool | 2 | 0 |" in table and "chiamate valide 100.0%" in table
    assert "| edit | 100.0% |" in table and "Fake RTX" in table


def test_openai_run_assembles_streamed_tool_calls(tmp_path: Path, small_kira: None) -> None:
    with FakeServer() as server:
        args = _args(server, "openai", tmp_path, "--think", "off", "--temperature", "0.2")
        report = bench.run(args, probes=FakeProbes(), log=lambda _: None)
    scenarios = report["scenarios"]
    assert report["meta"]["server"]["version"] == "b13098-fake"
    assert report["meta"]["server"]["context_length"] == 65536
    assert scenarios["kira_tool"]["summary"]["valid_rate"] == 100.0
    assert scenarios["agentic"]["summary"]["success_rate"] == 100.0
    pair = scenarios["prefix_cache"]["pairs"][0]
    assert pair["second_cached_tokens"] > 0 and pair["processed_saved_pct"] > 50
    assert scenarios["short"]["summary"]["estimated"] == []
    body = next(b for b in server.bodies if b.get("tools"))
    assert body["stream_options"] == {"include_usage": True} and body["temperature"] == 0.2
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    tool_turn = next(b for b in server.bodies if b["messages"][-1]["role"] == "tool")
    call = tool_turn["messages"][-2]["tool_calls"][0]
    assert call["type"] == "function" and isinstance(call["function"]["arguments"], str)
    assert tool_turn["messages"][-1]["tool_call_id"] == call["id"]


def test_invalid_tool_calls_are_counted(tmp_path: Path, small_kira: None) -> None:
    with FakeServer(bad_calls=True, timings=False) as server:
        args = _args(server, "openai", tmp_path, "--scenarios", "kira_tool")
        report = bench.run(args, probes=FakeProbes(), log=lambda _: None)
    summary = report["scenarios"]["kira_tool"]["summary"]
    assert summary["valid_rate"] == 0.0 and summary["expected_rate"] == 0.0
    assert report["scenarios"]["kira_tool"]["requests"][0]["tool_calls"][0]["problem"] == "arguments: missing path"
    assert summary["estimated"] == ["gen_s", "prompt_s"]


def test_long_prompts_beyond_the_context_are_skipped_and_cold_load_unloads(tmp_path: Path) -> None:
    with FakeServer() as server:
        args = _args(server, "ollama", tmp_path, "--scenarios", "short,cold_load,long", "--num-ctx", "1000",
                     "--long-sizes", "200,4000", "--reps", "1")
        report = bench.run(args, probes=FakeProbes(), log=lambda _: None)
        assert server.unloads == 1
    scenarios = report["scenarios"]
    assert scenarios["cold_load"]["summary"]["load_s"] == 0.25
    assert scenarios["long_200"]["summary"]["requests"] == 1
    assert "non entrano nel contesto" in scenarios["long_4k"]["summary"]["skipped"]
    assert "saltato" in bench.markdown(report)


def test_compare_two_reports(tmp_path: Path, small_kira: None, capsys: pytest.CaptureFixture[str]) -> None:
    with FakeServer() as server:
        for kind in ("ollama", "openai"):
            bench.run(_args(server, kind, tmp_path, "--scenarios", "short,kira_tool", "--reps", "1"),
                      probes=FakeProbes(), log=lambda _: None)
    out = tmp_path / "confronto.md"
    code = bench.main(["--compare", str(tmp_path / "ollama.json"), str(tmp_path / "openai.json"),
                       "--output", str(out)])
    text = capsys.readouterr().out
    assert code == 0 and out.read_text(encoding="utf-8") == text
    assert "**A**: ollama 0.99.0-fake" in text and "**B**: openai b13098-fake" in text
    assert "| kira_tool | Chiamate valide (%) | 100.0 | 100.0 | 1.00× |" in text
    assert re.search(r"\| short \| Lettura \(tok/s\) \| \d+ \| \d+ \| [\d.]+× \|", text)
    with pytest.raises(SystemExit):
        bench.compare({"schema": 0}, {"schema": 1})


def test_main_reports_an_unreachable_server(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with FakeServer() as server:
        url = server.url
        assert bench.main(["--url", url, "--model", "missing", "--no-memory", "--output",
                           str(tmp_path / "x.json")]) == 2
    assert "missing" in capsys.readouterr().err
    assert bench.main(["--url", url, "--no-memory", "--output", str(tmp_path / "y.json")]) == 2
    assert not (tmp_path / "x.json").exists() and not (tmp_path / "y.json").exists()
    with pytest.raises(SystemExit):
        bench.parse_args(["--scenarios", "short", "--reps", "0"])
    with pytest.raises(SystemExit):
        bench.scenario_list("short,unknown")
