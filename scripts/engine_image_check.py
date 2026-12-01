#!/usr/bin/env python3
"""Inside the engine image (code-quality round Q12; scripts/engine_image_smoke.sh).

Run with `--network none`: the image is sealed (its marker, so a sealed
engine starts without ENGINE_ON_HOST), the locked mini-swe-agent is in its
own environment, and the swarm's invocation of it completes a task in a
scratch clone against a scripted chat-completions server on loopback — the
engine's commands run in process, with no container runtime and no route out.
"""

from __future__ import annotations

import http.server
import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agent import engines  # noqa: E402

COMMANDS = ["printf 'hello\\n' > hello.txt", "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"]


class Scripted(http.server.BaseHTTPRequestHandler):
    counter = itertools.count()

    def do_POST(self):  # noqa: N802 - the http.server interface
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        n = next(self.counter)
        call = {"name": "bash", "arguments": json.dumps({"command": COMMANDS[min(n, 1)]})}
        message = {
            "role": "assistant",
            "content": "working",
            "tool_calls": [{"id": f"call_{n}", "type": "function", "function": call}],
        }
        out = json.dumps(
            {
                "id": f"c{n}",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


def main() -> int:
    assert os.path.exists(engines.SEALED_MARKER), "the image carries no seal"
    assert os.environ.get("ENGINE_ON_HOST", "0") != "1", "run the check without ENGINE_ON_HOST"
    engines.check_host(engines.MINI)  # sealed here: no refusal
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Scripted)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        repo, scratch = os.path.join(tmp, "repo"), os.path.join(tmp, "scratch")
        os.makedirs(repo)
        os.makedirs(scratch)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        with open(os.path.join(repo, "mini.yaml"), "w") as f:  # Q16 (C32): a target's own
            f.write("agent: {instance_template: 'DECOY {{task}}'}\n")
        extra = engines.setup(engines.MINI, scratch, "Be careful.", 200_000, 300, "openai/scripted")
        env = {
            **os.environ,
            **engines.mini_env(scratch),
            **engines.NO_EGRESS_ENV,  # as the sandbox (Q16, C49)
            "OPENAI_API_KEY": "none",
            "OPENAI_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
        }
        proc = subprocess.run(
            engines.command(engines.MINI, "Write hello.txt", extra),
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        server.shutdown()
        if proc.returncode != 0:
            print((proc.stdout + proc.stderr)[-3000:], file=sys.stderr)
            return 1
        with open(os.path.join(repo, "hello.txt")) as f:
            assert f.read() == "hello\n", "the engine did not do the task"
        spent = engines.tokens(engines.MINI, proc.stdout, extra)
        assert spent == 240, f"tokens: {spent}"
        with open(extra[extra.index("-o") + 1]) as f:
            assert "DECOY" not in f.read(), "the clone's mini.yaml replaced mini's own"
    print("engine-image: sealed; mini-swe-agent ran the swarm's invocation offline (240 tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
