"""The sealed gate's entry point inside the agent image (review R15).

    python -m agent.gate_entry --repo /workspace --base <commit> [--verify-cmd …]

Started by the escalation lane in a container with no network
(agent/sealed_gate.py). Reads a one-time nonce from stdin first — before
any check runs, so no process the checks start can read it — then runs the
same two-stage gate as everywhere else (sandbox.check_workspace) and prints
one line: `SWARM-GATE-RESULT <nonce> <json>` with green, output and the two
stage timings. Exit 2 when no nonce was given.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

MAX_OUTPUT = 20_000


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", default="/workspace")
    p.add_argument("--base", required=True)
    p.add_argument("--verify-cmd", default="")
    args = p.parse_args(argv)
    nonce = sys.stdin.readline().strip()
    if not nonce:
        print("gate_entry: no nonce on stdin; nothing run", file=sys.stderr)
        return 2

    from agent.sandbox import check_workspace
    from agent.sealed_gate import MARKER

    # PYTHONPATH points at the image's code only so that this entry point is
    # found; the repository's checks must import the repository's code.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    timings: dict = {}
    green, output = asyncio.run(
        check_workspace(args.repo, env, args.verify_cmd, timings, args.base)
    )
    result = {
        "green": green,
        "output": output[-MAX_OUTPUT:],
        "stage1_ms": timings.get("stage1_ms"),
        "stage2_ms": timings.get("stage2_ms"),
    }
    print(f"{MARKER} {nonce} {json.dumps(result)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
