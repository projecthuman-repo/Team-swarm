"""Stand-ins for the tests of the hosted routes (tests/test_lane_b_gateway.py): a provider
that speaks Anthropic's Messages API and OpenAI's chat completions, and an OpenBao.

Standard library only, so that it runs on the host and inside the LiteLLM image:

    python tests/hosted_route_standins.py <port>

`answers` says what each provider does; every request that reaches one is written down
with the key it came with. A request with the key `unused` is the local model's.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT = "hello from the other side"


def pieces(text: str) -> list[str]:
    """What a stream sends one by one: together they are the text."""
    return re.findall(r"\S+\s*", text)


class StandIn(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, host: str = "127.0.0.1"):
        super().__init__((host, port), Handler)
        self.calls: list[dict] = []  # what reached a provider
        self.secrets: dict[str, dict] = {}  # name -> fields, OpenBao's
        self.token = "bao-token"  # nosec B105
        self.keys = {"anthropic": "key-of-anthropic", "openai": "key-of-openai"}
        # provider -> ok | <status> | cut (closes in the middle) | slow (never answers) |
        # refusal | quiet (a stream that stops without its end) | quote (400 with the prompt)
        # and HTTP 200 without what belongs to it: garbage (a JSON that breaks off) | empty |
        # start (a stream that begins, says nothing and ends) | nousage (OpenAI) | endcut
        # (OpenAI: a stream cut between its end and its usage)
        self.answers = {"anthropic": "ok", "openai": "ok"}
        self.text = TEXT
        self.usage = (1200, 340)
        self.delay = 0.0

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class Handler(BaseHTTPRequestHandler):
    server: StandIn

    def log_message(self, *_):
        pass

    def _json(self, status: int, body: dict) -> None:
        self._raw(status, json.dumps(body).encode())

    def _raw(self, status: int, data: bytes) -> None:
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        return json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")

    def do_GET(self):
        if self.path == "/calls":  # for a stand-in in another process
            return self._json(200, {"calls": self.server.calls})
        if self.path.startswith("/v1/secret/data/swarm/"):
            return self._bao(None)
        return self._json(404, {"error": self.path})

    def do_POST(self):
        body = self._body()
        if self.path == "/set":
            for name, value in body.items():
                setattr(self.server, name, value)
            return self._json(200, {})
        if self.path.startswith("/v1/secret/data/swarm/"):
            return self._bao(body)
        provider = "anthropic" if self.path.endswith("/messages") else "openai"
        given = self.headers.get("x-api-key") or (self.headers.get("authorization") or "")[7:]
        if given == "unused":  # deploy/litellm/config.yaml's local model
            self.server.calls.append({"provider": "local", "path": self.path, "body": body,
                                      "key": given})  # fmt: skip
            return self._openai(body, "ok")
        self.server.calls.append({"provider": provider, "path": self.path, "body": body,
                                  "key": given})  # fmt: skip
        time.sleep(self.server.delay)
        if given != self.server.keys[provider]:
            return self._json(401, {"error": {"type": "authentication_error",
                                              "message": f"invalid key {given}"}})  # fmt: skip
        how = self.server.answers[provider]
        if how == "cut" and not body.get("stream"):
            self.connection.close()
            return None
        if how == "slow":
            time.sleep(30)
        if how.isdigit() or how == "quote":
            words = f"{provider} says {how}" if how.isdigit() else json.dumps(body["messages"])
            return self._json(int(how) if how.isdigit() else 400, {"type": "error", "error": {
                "type": "stand_in_error", "message": words}})  # fmt: skip
        if how == "garbage":  # words LiteLLM reads as a refusal of the provider's
            return self._raw(200, b'{"id": "1", "content": [{"text": "the prompt is too long')
        if how == "empty":
            return self._events([], False, how) if body.get("stream") else self._raw(200, b"")
        return getattr(self, f"_{provider}")(body, how)

    def _bao(self, body: dict | None) -> None:
        name = self.path.rsplit("/", 1)[1]
        if self.headers.get("x-vault-token") != self.server.token:
            return self._json(403, {"errors": ["permission denied"]})
        if body is not None:
            self.server.secrets[name] = body["data"]
            return self._json(200, {"data": {"version": 1}})
        if name not in self.server.secrets:
            return self._json(404, {"errors": []})
        return self._json(200, {"data": {"data": self.server.secrets[name]}})

    def _events(self, events: list[tuple[str, dict]], done: bool, how: str) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        if how in ("cut", "endcut"):
            self.send_header("content-length", "100000")  # more than ever comes
        self.end_headers()
        for name, data in events:
            head = f"event: {name}\n" if name else ""
            self.wfile.write(f"{head}data: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()
        if done:
            self.wfile.write(b"data: [DONE]\n\n")

    def _anthropic(self, body: dict, how: str) -> None:
        tokens_in, tokens_out = self.server.usage
        stop = "refusal" if how == "refusal" else "end_turn"
        text = "" if how == "refusal" else self.server.text
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                   "content": [{"type": "text", "text": text}] if text else [],
                   "stop_reason": stop, "stop_sequence": None,
                   "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out}}  # fmt: skip
        if not body.get("stream"):
            return self._json(200, message)
        events: list[tuple[str, dict]] = [
            ("message_start", {"type": "message_start", "message": message | {
                "content": [], "stop_reason": None,
                "usage": {"input_tokens": tokens_in, "output_tokens": 1}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": {"type": "text", "text": ""}}),
            *(("content_block_delta", {"type": "content_block_delta", "index": 0,
                                       "delta": {"type": "text_delta", "text": piece}})
              for piece in pieces(text)),
        ]  # fmt: skip
        if how == "start":
            events = events[:1]
        elif how not in ("cut", "quiet"):
            events += [
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("message_delta", {"type": "message_delta", "delta": {
                    "stop_reason": stop, "stop_sequence": None},
                    "usage": {"output_tokens": tokens_out}}),
                ("message_stop", {"type": "message_stop"}),
            ]  # fmt: skip
        return self._events(events, False, how)

    def _openai(self, body: dict, how: str) -> None:
        tokens_in, tokens_out = self.server.usage
        usage = {"prompt_tokens": tokens_in, "completion_tokens": tokens_out,
                 "total_tokens": tokens_in + tokens_out}  # fmt: skip
        head = {"id": "chatcmpl-1", "created": 1, "model": body["model"]}
        if not body.get("stream"):
            message = {"role": "assistant", "content": self.server.text}
            choice = {"index": 0, "finish_reason": "stop", "message": message}
            count = {} if how == "nousage" else {"usage": usage}
            return self._json(200, head | {"object": "chat.completion", "choices": [choice]}
                              | count)  # fmt: skip

        def chunk(delta: dict, finish: str | None) -> tuple[str, dict]:
            return "", head | {"object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": delta, "finish_reason": finish}]}  # fmt: skip

        events = [
            chunk({"role": "assistant", "content": p}, None) for p in pieces(self.server.text)
        ]
        if how == "start":
            return self._events([chunk({"role": "assistant", "content": ""}, None)], True, how)
        whole = how not in ("cut", "quiet", "endcut")
        if whole or how == "endcut":
            events.append(chunk({}, "stop"))
            asked = (body.get("stream_options") or {}).get("include_usage")
            if asked and how not in ("nousage", "endcut"):
                events.append(("", head | {"object": "chat.completion.chunk", "choices": [],
                                           "usage": usage}))  # fmt: skip
        return self._events(events, whole, how)


if __name__ == "__main__":
    StandIn(int(sys.argv[1]), "0.0.0.0").serve_forever()  # noqa: S104  # nosec B104
