#!/usr/bin/env python3
"""D-100's failed task again: real aider, the real gate, the recorded replies (P3).

    python scripts/noop_repair_proof.py          no model needed, about a minute
    python scripts/noop_repair_proof.py --live   the second repair asks the model at
                                                 OLLAMA_API_BASE (about ten minutes on 4 CPUs)

The model's replies are those of D-100: a test with an unused import, then a
repair that lists the file twice, as it was and as it should be. The replies are
played by a stand-in for Ollama, the last one again for every later repair:

    REPAIR_NOOP_FALLBACK=0   red after 2 repairs, as on 2026-12-22
    REPAIR_NOOP_FALLBACK=1   the second repair applies the same reply: pushed

Exit 0 when both end so (and, with --live, the live second repair is pushed too).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODEL_SERVER = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")
TITLE = ("Lite smoke: add smoke_check.py with a function is_even(n: int) -> bool, true for even "
         "integers, and tests/test_smoke_check.py testing it for 0, 1, 2 and -3. "
         "Change nothing else.")  # fmt: skip
CODE = '"""Smoke check."""\n\n\ndef is_even(n: int) -> bool:\n    return n % 2 == 0\n'
TEST = """from smoke_check import is_even


def test_is_even():
    assert is_even(0) and is_even(2)
    assert not is_even(1) and not is_even(-3)
"""
UNUSED = "import sys\n\n" + TEST


def listing(path: str, text: str) -> str:
    # aider asks for four backticks: the swarm's guidance files contain ``` themselves
    return f"{path}\n````\n{text}````\n"


REPLIES = [  # architect, editor; architect, editor
    "Add smoke_check.py and tests/test_smoke_check.py.",
    listing("smoke_check.py", CODE) + "\n" + listing("tests/test_smoke_check.py", UNUSED),
    "Remove the unused import `sys` from `tests/test_smoke_check.py`. That's the only fix needed.",
    "I only need to edit that one file.\n\n"
    + listing("tests/test_smoke_check.py", UNUSED)
    + "\nI made the change as requested. The file now reads:\n\n"
    + listing("tests/test_smoke_check.py", TEST)
    + "\nThe unused import has been removed.\n",
]


def model_server(live: bool) -> tuple[ThreadingHTTPServer, list[str]]:
    """Ollama's /api/generate: REPLIES in order, then the last two again — or, live,
    the real server. -> (the server, who answered each request)."""
    answered: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            if self.path != "/api/generate":  # litellm asks /api/show for the model's limits
                self.wfile.write(b"{}")
                return
            n = len(answered)
            done = {"done": True, "prompt_eval_count": 1, "eval_count": 1}
            if not json.loads(body)["stream"]:  # aider asks for a commit message
                parts = [{"response": "fix: a change", **done}]
            elif live and n >= len(REPLIES):
                answered.append("model")
                request = urllib.request.Request(f"{MODEL_SERVER}{self.path}", body)
                with urllib.request.urlopen(request) as reply:  # nosec B310 - OLLAMA_API_BASE
                    for line in reply:
                        self.wfile.write(line)
                        self.wfile.flush()
                return
            else:
                answered.append("recorded")
                text = REPLIES[n if n < len(REPLIES) else 2 + n % 2]
                parts = [{"response": text, "done": False}, {"response": "", **done}]
            for part in parts:
                self.wfile.write(json.dumps({"model": "recorded", **part}).encode() + b"\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, answered


def git(cwd: str, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.run(["git", *who, *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout  # fmt: skip


async def one_run(fallback: str, live: bool) -> str:
    """The task through run_sandboxed_aider -> "pushed" or why not; prints what was seen."""
    from agent import sandbox

    async def spend(tokens):
        pass

    server, answered = model_server(live)
    os.environ["REPAIR_NOOP_FALLBACK"] = fallback
    branch = "feature/noop-repair"
    task = types.SimpleNamespace(task_id="noop-repair", role="backend", title=TITLE, branch=branch,
                                 spec_ref="", verify_cmd="", budget_tokens=0)  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="noop-repair-") as work:
        seed, bare = os.path.join(work, "seed"), os.path.join(work, "remote.git")
        os.makedirs(seed)
        with open(os.path.join(seed, "pyproject.toml"), "w") as f:
            f.write('[tool.pytest.ini_options]\npythonpath = ["."]\n')
        git(seed, "init", "-q", "-b", "integration")
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "base")
        git(work, "clone", "-q", "--bare", seed, bare)
        sandbox._remote = lambda secret: f"file://{bare}"
        sandbox.SANDBOX_WORKDIR = os.path.join(work, "sandbox")
        sandbox.OLLAMA_API_BASE = f"http://127.0.0.1:{server.server_port}"
        try:
            result = await sandbox.run_sandboxed_aider(task, "", types.SimpleNamespace(spend=spend))
            outcome = f"pushed after {result.repair_cycles} repairs"
            seen = git(bare, "log", "--stat", "--format=%an <%ae>: %s", f"integration..{branch}")
        except sandbox.PoisonError as err:
            outcome, seen = str(err).splitlines()[0], str(err)
        finally:
            server.shutdown()
    print(f"== REPAIR_NOOP_FALLBACK={fallback}{' live' if live else ''}: {outcome}\n"
          f"replies: {' '.join(answered)}\n{seen}", flush=True)  # fmt: skip
    return outcome


def main() -> int:
    live = "--live" in sys.argv[1:]
    sys.path[:0] = [ROOT, os.path.join(ROOT, "agent", "gen")]
    os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
    os.environ.update(NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # nothing from the network
    ok = asyncio.run(one_run("0", False)).startswith("red after 2 repair")
    ok &= asyncio.run(one_run("1", False)) == "pushed after 2 repairs"
    if live:
        ok &= asyncio.run(one_run("1", True)) == "pushed after 2 repairs"
    print("the recorded no-op repair changes something" if ok else "NOT PROVEN")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
