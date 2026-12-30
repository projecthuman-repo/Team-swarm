"""A stand-in for both makers' services on this machine: it answers what a script says.

The probe (probe.py) lets the real tools talk to it, so that a lane can see at its start,
without a login, a key or a cent, whether their sandbox holds here. The answers have the
form of the Messages API (`POST /v1/messages`) and of the Responses API (`POST
/v1/responses`), as streams of server-sent events: what Claude Code 2.1.358 and Codex
0.167.0 ask for.

A script is a list of steps, one for each request: {"tool": name, "input": {…}} makes the
engine use a tool, {"text": …} is an answer. After the last step it answers "done".
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# what every answer says it used
ANTHROPIC_USAGE = {"input_tokens": 1000, "cache_creation_input_tokens": 200,
                   "cache_read_input_tokens": 300, "output_tokens": 1}  # fmt: skip
OPENAI_USAGE = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 100},
                "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 10},
                "total_tokens": 1050}  # fmt: skip
OUTPUT = 50


def _events(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def anthropic(n: int, step: dict, model: str) -> bytes:
    message: dict = {"id": f"msg_{n}", "type": "message", "role": "assistant", "model": model,
                     "content": [], "stop_reason": None, "stop_sequence": None,
                     "usage": ANTHROPIC_USAGE}  # fmt: skip
    if "tool" in step:
        block = {"type": "tool_use", "id": f"toolu_{n}", "name": step["tool"], "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(step["input"])}
    else:
        block = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": step["text"]}
    why = "tool_use" if "tool" in step else "end_turn"
    return _events([
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": why, "stop_sequence": None},
         "usage": {"output_tokens": OUTPUT}},
        {"type": "message_stop"},
    ])  # fmt: skip


def openai(n: int, step: dict) -> bytes:
    if "tool" in step:
        item = {"type": "function_call", "id": f"fc_{n}", "call_id": f"call_{n}",
                "name": step["tool"], "arguments": json.dumps(step["input"])}  # fmt: skip
    elif "patch" in step:
        item = {"type": "custom_tool_call", "id": f"ct_{n}", "call_id": f"call_{n}",
                "name": "apply_patch", "input": step["patch"]}  # fmt: skip
    else:
        item = {"type": "message", "id": f"msg_{n}", "role": "assistant",
                "content": [{"type": "output_text", "text": step["text"]}]}  # fmt: skip
    return _events(
        [
            {"type": "response.created", "response": {"id": f"resp_{n}"}},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": f"resp_{n}", "usage": OPENAI_USAGE}},
        ]
    )


class StandIn:
    """`with StandIn(steps) as api:` — `api.url`, and `api.requests` afterwards: a list of
    (method, path, headers, body as text). `refuse=(status, body)` answers every call so."""

    def __init__(self, steps: list[dict], refuse: tuple[int, str] | None = None) -> None:
        self.steps, self.refuse = steps, refuse
        self.requests: list[tuple[str, str, dict, str]] = []
        self.answers = 0
        self._lock = threading.Lock()
        api = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args) -> None:
                pass

            def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                api.requests.append(("GET", self.path, dict(self.headers), ""))
                self._send(404, b"{}")

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                text = raw.decode(errors="replace")
                api.requests.append(("POST", self.path, dict(self.headers), text))
                path = self.path.split("?")[0]
                if api.refuse:
                    self._send(api.refuse[0], api.refuse[1].encode())
                elif path.endswith("/messages"):
                    n, step = api.next()
                    self._send(200, anthropic(n, step, json.loads(text).get("model", "")),
                               "text/event-stream")  # fmt: skip
                elif path.endswith("/responses"):
                    self._send(200, openai(*api.next()), "text/event-stream")
                else:
                    self._send(404, b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def next(self) -> tuple[int, dict]:
        with self._lock:
            n = self.answers
            self.answers += 1
        return n, self.steps[n] if n < len(self.steps) else {"text": "done"}

    def __enter__(self) -> StandIn:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self.server.shutdown()
        self.server.server_close()
