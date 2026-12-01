"""The sealed gate's entry point inside the agent image (review R15).

    python -m agent.gate_entry --repo /workspace --base <commit> [--verify-cmd …]

Started by the escalation lane in a container with no network
(agent/sealed_gate.py). Reads a one-time nonce from stdin first — before
any check runs, so no process the checks start can read it — then runs the
same two-stage gate as everywhere else (sandbox.check_workspace) and prints
one line: `SWARM-GATE-RESULT <nonce> <json>` with green, output and the two
stage timings. Exit 2 when no nonce was given, 3 when the process cannot be
made non-dumpable (the nonce could not be protected); nothing runs then.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

MAX_OUTPUT = 20_000


PR_SET_DUMPABLE = 4  # <linux/prctl.h>


def not_dumpable() -> None:
    """Review R17 (second reader): the checks run model-written code as this
    process's children, with the same uid. While this process is dumpable they
    can read the nonce from /proc/<ppid>/mem and write a forged result line to
    /proc/<ppid>/fd/1. prctl(PR_SET_DUMPABLE, 0) makes both owned by root and
    closed to a same-uid process without CAP_SYS_PTRACE — the container has
    no capabilities. A child's own execve makes it dumpable again; this
    process stays protected."""
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, f"prctl(PR_SET_DUMPABLE, 0): {os.strerror(errno)}")


async def _gate(args, env: dict, timings: dict) -> tuple[bool, str]:
    """Q8: in a target image the caches for the lockfiles at the base are
    made available first (agent.sandbox.prepare_dependencies)."""
    from agent.sandbox import DependencyError, check_workspace, deps_root, prepare_dependencies

    if deps_root():
        try:
            env = await prepare_dependencies(args.repo, env, args.base, deps_root())
        except DependencyError as err:
            return False, str(err)
    return await check_workspace(args.repo, env, args.verify_cmd, timings, args.base)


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
    try:
        not_dumpable()
    except OSError as err:
        print(f"gate_entry: cannot protect the nonce ({err}); nothing run", file=sys.stderr)
        return 3

    from agent.sealed_gate import MARKER

    # PYTHONPATH points at the image's code only so that this entry point is
    # found; the repository's checks must import the repository's code.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    timings: dict = {}
    green, output = asyncio.run(_gate(args, env, timings))
    result = {
        "green": green,
        "output": output[-MAX_OUTPUT:],
        "stage1_ms": timings.get("stage1_ms"),
        "stage2_ms": timings.get("stage2_ms"),
        "types_ms": timings.get("types_ms"),  # Q5: a profile's types stage
    }
    print(f"{MARKER} {nonce} {json.dumps(result)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
