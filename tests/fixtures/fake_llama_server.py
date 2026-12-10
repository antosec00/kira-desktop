"""A stand-in for llama-server: same options, the endpoints Kira uses, key checks.

Behaviour for tests comes from FAKE_LLAMA_* variables (the supervisor removes LLAMA_*
variables but keeps these):

* FAKE_LLAMA_LOAD_SECONDS: answer /health with 503 for this long ("inf": forever);
* FAKE_LLAMA_MODE: ``crash`` (exit while loading), ``bind_fail`` (port error; with
  FAKE_LLAMA_MARKER only the first time), ``ignore_term`` (ignore SIGTERM), ``leak`` (print
  the key), ``chatty`` (print many log lines), ``no_auth`` (accept requests without a key);
* FAKE_LLAMA_RECORD: write the argv, the environment's LLAMA_* names and the pid as JSON;
* FAKE_LLAMA_REQUESTS: append one JSON line per chat request (stream flag, tool names);
* FAKE_LLAMA_LAUNCHES: append one JSON line per start with the options Kira chose;
* FAKE_LLAMA_SPEEDS: JSON ``{"<n_cpu_moe>/<ubatch>": [prompt_tps, generation_tps], ...}``: the
  ``timings`` a non-streamed chat request reports for that launch (``"*"``: any other launch;
  a missing entry is derived from the options, fewer RAM experts and a bigger micro-batch being
  faster); a launch mapped to ``"oom"`` exits while loading with an out-of-memory error;
* FAKE_LLAMA_ANSWER_SECONDS: wait this long before answering a non-streamed chat request.

Streamed chat requests are answered as llama-server does (SSE, usage in the last chunk);
a request whose tools include Kira's ``kira_probe`` gets the exact probe call back.
Non-streamed ones carry ``timings`` like llama-server's (``prompt_per_second``,
``predicted_per_second``).
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import sys
import time

parser = argparse.ArgumentParser()
for option in ("--model", "--host", "--port", "--parallel", "--cache-type-k", "--cache-type-v", "--flash-attn",
               "--ctx-size", "--n-gpu-layers", "--n-cpu-moe", "--threads", "--override-tensor", "--mmproj",
               "--alias", "--fit", "--batch-size", "--ubatch-size"):
    parser.add_argument(option)
for flag in ("--no-webui", "--jinja", "--offline", "--no-mmproj-offload"):
    parser.add_argument(flag, action="store_true")
args, unknown = parser.parse_known_args()
key = os.environ.get("LLAMA_API_KEY", "")
mode = os.environ.get("FAKE_LLAMA_MODE", "")
load = os.environ.get("FAKE_LLAMA_LOAD_SECONDS", "0")
ready_at = float("inf") if load == "inf" else time.monotonic() + float(load)
record = os.environ.get("FAKE_LLAMA_RECORD")
if record:
    Path(record).write_text(json.dumps({"argv": sys.argv[1:], "unknown": unknown, "pid": os.getpid(),
                                        "llama_env": sorted(k for k in os.environ if k.startswith("LLAMA_"))}))

print(f"main: loading model '{args.model}'", flush=True)
launches = os.environ.get("FAKE_LLAMA_LAUNCHES")
if launches:
    with open(launches, "a", encoding="utf-8") as stream:
        stream.write(json.dumps({"n_cpu_moe": args.n_cpu_moe, "ubatch": args.ubatch_size, "batch": args.batch_size,
                                 "ctx": args.ctx_size, "fit": args.fit, "threads": args.threads,
                                 "n_gpu_layers": args.n_gpu_layers, "mmproj": args.mmproj,
                                 "no_mmproj_offload": args.no_mmproj_offload, "pid": os.getpid()}) + "\n")
speeds = json.loads(os.environ.get("FAKE_LLAMA_SPEEDS") or "{}")
launch_key = f"{args.n_cpu_moe}/{args.ubatch_size}"
speed = speeds.get(launch_key, speeds.get("*"))
if speed == "oom":
    print("ggml_backend_cuda_buffer_type_alloc_buffer: allocating 9000.00 MiB on device 0: "
          "cudaMalloc failed: out of memory", flush=True)
    sys.exit(1)
if not isinstance(speed, list):
    moe, ubatch = int(args.n_cpu_moe or 0), int(args.ubatch_size or 512)
    speed = [100.0 + ubatch / 8, 30.0 - moe]
if mode == "leak":
    print(f"debug: api key is {key}", flush=True)
if mode == "chatty":
    for index in range(3000):
        print(f"load_tensors: synthetic line {index:05d} " + "x" * 60, flush=True)
if mode == "crash":
    print("llama_model_load: error loading model: synthetic failure", flush=True)
    sys.exit(3)
if mode == "bind_fail":
    marker = os.environ.get("FAKE_LLAMA_MARKER")
    if not marker or not Path(marker).exists():
        if marker:
            Path(marker).write_text("1")
        print(f"start: couldn't bind HTTP server socket, hostname: {args.host}, port: {args.port}", flush=True)
        sys.exit(1)
signal.signal(signal.SIGTERM, signal.SIG_IGN if mode == "ignore_term" else (lambda *_: os._exit(0)))


class Handler(BaseHTTPRequestHandler):
    def _json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _guard(self):
        if time.monotonic() < ready_at:
            self._json(503, {"error": {"message": "Loading model", "code": 503}})
            return False
        if self.path in ("/health", "/v1/health"):
            return True
        if mode != "no_auth" and self.headers.get("Authorization") != f"Bearer {key}":
            self._json(401, {"error": {"message": "Invalid API Key", "code": 401}})
            return False
        return True

    def do_GET(self):  # noqa: N802 - http.server API
        if not self._guard():
            return
        if self.path in ("/health", "/v1/health"):
            self._json(200, {"status": "ok"})
        elif self.path == "/props":
            self._json(200, {"default_generation_settings": {"n_ctx": int(args.ctx_size or 4096)},
                             "total_slots": int(args.parallel or 1), "model_path": args.model})
        elif self.path == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": args.alias or "model", "object": "model"}]})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802 - http.server API
        if not self._guard():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/v1/chat/completions" and body.get("stream"):
            self._stream(body)
        elif self.path == "/v1/chat/completions":
            time.sleep(float(os.environ.get("FAKE_LLAMA_ANSWER_SECONDS") or 0))
            text = "ok: " + str(body.get("messages", [{}])[-1].get("content", ""))[:40]
            predicted = int(body.get("max_tokens") or 2)
            self._json(200, {"object": "chat.completion", "choices": [
                {"index": 0, "finish_reason": "length", "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": predicted},
                "timings": {"prompt_n": 900, "prompt_per_second": float(speed[0]), "predicted_n": predicted,
                            "predicted_per_second": float(speed[1])}})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def _stream(self, body):
        tools = [tool["function"]["name"] for tool in body.get("tools", [])]
        requests = os.environ.get("FAKE_LLAMA_REQUESTS")
        if requests:
            with open(requests, "a", encoding="utf-8") as stream:
                stream.write(json.dumps({"stream": True, "tools": tools, "model": body.get("model")}) + "\n")
        last = str(body.get("messages", [{}])[-1].get("content", ""))
        if "kira_probe" in tools:
            value = re.search(r"value ([0-9a-f]{32})", last).group(1)
            deltas = [{"tool_calls": [{"index": 0, "id": "call_probe", "type": "function", "function": {
                "name": "kira_probe", "arguments": json.dumps({"value": value})}}]}]
            reason = "tool_calls"
        else:
            deltas = [{"content": "Hello from "}, {"content": str(args.alias or "model")}]
            reason = "stop"
        chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas]
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
                       "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}})
        data = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        encoded = data.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer((args.host, int(args.port)), Handler)
print(f"main: server is listening on http://{args.host}:{args.port}", flush=True)
server.serve_forever(poll_interval=0.05)
