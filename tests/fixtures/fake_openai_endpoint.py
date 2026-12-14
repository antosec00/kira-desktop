"""A scripted OpenAI-compatible server for Kira Terminal tests (the "Endpoint compatibile OpenAI").

usage: fake_openai_endpoint.py PORT

* GET /v1/models lists one model, ``modello-finto``;
* Kira's tool probe (``kira_probe``) gets the exact echo back;
* a request that mentions "strumenti" reads ``contatti.html``, writes the corrected file
  (with the SHA-256 of the read), runs ``grep``, then answers;
* anything else gets a Markdown answer, streamed in small pieces.

FAKE_ENDPOINT_REQUESTS names a file that receives one JSON line per chat request.
Nothing leaves this computer: it listens on 127.0.0.1 only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "modello-finto"
ANSWER = ("## Fatto\n\nHo corretto il link:\n\n- prima: `/contatto`\n- dopo: `/contatti.html`\n\n"
          "| File | Stato |\n|---|---|\n| contatti.html | corretto |\n")


def tool_call(name: str, arguments: dict) -> list[dict]:
    return [{"tool_calls": [{"index": 0, "id": f"call_{name}_{int(time.time() * 1000)}", "type": "function",
                             "function": {"name": name, "arguments": json.dumps(arguments)}}]}]


def tool_results(messages: list[dict]) -> list[dict]:
    """The results Kira sent back, in order, each as an object when it is JSON."""
    out = []
    for message in messages:
        if message.get("role") == "tool":
            content = message.get("content")
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            try:
                value = json.loads(content)
            except (TypeError, ValueError):
                value = None
            if not isinstance(value, dict):
                # Kira may wrap the result in a note; the read's fields are still in it.
                text = str(content)
                value = {"text": text}
                found = re.search(r'"content":\s*("(?:[^"\\]|\\.)*")', text)
                if found:
                    value["content"] = json.loads(found.group(1))
                digest = re.search(r'"sha256":\s*"([0-9a-f]{64})"', text)
                if digest:
                    value["sha256"] = digest.group(1)
            out.append(value)
    return out


def plan(body: dict) -> tuple[list[dict], str]:
    tools = [tool["function"]["name"] for tool in body.get("tools", []) if isinstance(tool, dict)]
    messages = body.get("messages", [])
    users = [m for m in messages if m.get("role") == "user"]
    last_user = str(users[-1].get("content", "")) if users else ""
    if "kira_probe" in tools:
        value = re.search(r"value ([0-9a-f]{32})", last_user)
        if value:
            return tool_call("kira_probe", {"value": value.group(1)}), "tool_calls"
    request = max((index for index, message in enumerate(messages) if message.get("role") == "user"
                   and "strumenti" in str(message.get("content", "")).casefold()
                   and not str(message.get("content", "")).startswith(("[", "Kira context"))), default=None)
    if request is not None and "read_file" in tools:
        # Kira condenses earlier tool rounds into a note: count the calls in both forms.
        after = messages[request + 1:]
        done = " ".join(str(message.get("content", "")) for message in after if message.get("role") == "user")
        done += " ".join(call["function"]["name"] for message in after for call in message.get("tool_calls") or [])
        if "read_file" not in done:
            return tool_call("read_file", {"path": "contatti.html"}), "tool_calls"
        if "write_file" not in done:
            read = tool_results(after)[-1] if tool_results(after) else {}
            content = read.get("content") if isinstance(read, dict) else None
            if isinstance(content, str) and '"/contatto"' in content and read.get("sha256"):
                return tool_call("write_file", {"path": "contatti.html",
                                                "content": content.replace('"/contatto"', '"/contatti.html"'),
                                                "expected_sha256": read["sha256"]}), "tool_calls"
        if "run_command" not in done and "run_command" in tools:
            search = ["findstr", "/n", "href", "contatti.html"] if os.name == "nt" else [
                "grep", "-n", "href", "contatti.html"]
            return tool_call("run_command", {"argv": search,
                                             "description": "Cerca i link nella pagina"}), "tool_calls"
    words = re.findall(r"\S+\s*|\n", ANSWER)
    return [{"content": "".join(words[index:index + 3])} for index in range(0, len(words), 3)], "stop"


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.rstrip("/") == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802 - http.server API
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path.rstrip("/") != "/v1/chat/completions":
            self._json(404, {"error": {"message": "not found"}})
            return
        record = os.environ.get("FAKE_ENDPOINT_REQUESTS")
        if record:
            with open(record, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(body) + "\n")
        deltas, reason = plan(body)
        if not body.get("stream"):
            text = "".join(str(delta.get("content", "")) for delta in deltas)
            self._json(200, {"object": "chat.completion", "choices": [
                {"index": 0, "finish_reason": reason, "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta in deltas:
            chunk = {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
            time.sleep(0.02)
        final = {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
                 "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}}
        self.wfile.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode())
        self.wfile.flush()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler)
    print(f"listening on 127.0.0.1:{server.server_address[1]}", flush=True)
    server.serve_forever(poll_interval=0.05)
