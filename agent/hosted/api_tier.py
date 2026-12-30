"""The agent of the `api` tier (lane B, row B6): `make api-tier` runs one per role.

It is the swarm's own worker with WORKER_TIERS=api and the engine's model set to the
gateway's `swarm-api` (deploy/compose.api-tier.yaml). The engine runs code the model
wrote, so it gets no key: it talks to a small server in this process, on this container's
own loopback, which passes a chat on to the gateway and adds the agents' key. What the
engine can do that way is what the task is for — ask `swarm-api`, under the caps.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import requests

from agent import gateway

log = logging.getLogger("api_tier")
MOST_BYTES = 16 * 2**20  # a request; far above what a route takes


class Desk(BaseHTTPRequestHandler):
    """POST …/chat/completions -> the gateway, with the key. Nothing else."""

    def log_message(self, *_) -> None:
        pass

    def _answer(self, status: int, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Connection", "close")
        self.end_headers()

    def _error(self, status: int, text: str) -> None:
        self._answer(status, "application/json")
        body = json.dumps({"error": {"message": text, "code": str(status)}})
        self.wfile.write(body.encode())

    def do_POST(self) -> None:
        size = self.headers.get("Content-Length", "")
        if not self.path.endswith("/chat/completions"):
            return self._error(404, "only /v1/chat/completions is here")
        if not size.isdigit() or int(size) > MOST_BYTES:
            return self._error(413, f"a request has a Content-Length of at most {MOST_BYTES}")
        body = self.rfile.read(int(size))
        try:
            resp = requests.post(
                f"{gateway.url()}/chat/completions", data=body, stream=True,
                headers={"Authorization": f"Bearer {gateway.key()}",
                         "Content-Type": "application/json"},
                timeout=(10, gateway.TIMEOUT_S),
            )  # fmt: skip
        except requests.RequestException as err:
            return self._error(502, f"the model gateway does not answer: {err}")
        with resp:
            self._answer(resp.status_code, resp.headers.get("Content-Type", "application/json"))
            for piece in resp.iter_content(chunk_size=None):  # as it comes: an answer is streamed
                self.wfile.write(piece)
                self.wfile.flush()
        return None


def desk(address: tuple[str, int]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(address, Desk)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="desk", daemon=True).start()
    return server


def main() -> None:
    base = urlsplit(os.environ.get("OPENAI_API_BASE", ""))
    if base.hostname != "127.0.0.1" or not base.port:
        sys.exit(
            "api tier: OPENAI_API_BASE must be this container's own http://127.0.0.1:<port>/v1"
        )
    desk((base.hostname, base.port))
    from agent import agent_worker

    try:
        asyncio.run(agent_worker.main())
    except asyncio.CancelledError:
        log.info("api tier: stopped")


if __name__ == "__main__":
    main()
