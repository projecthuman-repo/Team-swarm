"""The sealed gate's entry point inside the agent image (review R15).

    python -m agent.gate_entry --repo /workspace --base <commit> [--verify-cmd …]

Started by the escalation lane in a container with no network
(agent/sealed_gate.py). Reads a one-time nonce from stdin first — before
any check runs, so no process the checks start can read it — then runs the
same two-stage gate as everywhere else (sandbox.check_workspace) and prints
one line: `SWARM-GATE-RESULT <nonce> <json>` with green, output and the two
stage timings. With --accept the second line of stdin is JSON: the tests and
gates the change is held to (agent/acceptance.py); the result then says what
became of each. Exit 2 when no nonce was given, 3 when the process cannot be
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
    made available first (agent.sandbox.prepare_dependencies).
    Q16 (C11): after a green gate, pass-to-pass and fail-to-pass as the
    worker runs them (--pass-to-pass, --fail-to-pass enforce|record);
    new_tests_fail_on_base goes into `timings`. Their git calls and scratch
    worktrees come before check_workspace runs any of the patch's code
    (Q16 C07, C08: as in the host lane)."""
    import tempfile

    from agent import acceptance
    from agent.sandbox import (
        DependencyError,
        check_workspace,
        deps_root,
        prepare_after_gate,
        prepare_dependencies,
        run_after_gate,
    )
    from agent.services import ServicesUnavailable

    if deps_root():
        try:
            lockfiles = getattr(args, "lockfiles", None)  # lane C: agent/ci_sandbox.py
            env = await prepare_dependencies(args.repo, env, args.base, deps_root(), lockfiles)
        except DependencyError as err:
            return False, str(err)
    p2p, f2p = getattr(args, "pass_to_pass", False), getattr(args, "fail_to_pass", "off")
    collect = getattr(args, "tests_must_collect", False)  # P3
    accept = getattr(args, "accept", None)  # lane B: B3
    with tempfile.TemporaryDirectory(prefix="after-gate-", ignore_cleanup_errors=True) as workdir:
        plan = None
        if p2p or f2p != "off" or collect:
            plan = await prepare_after_gate(args.repo, env, args.base, workdir, p2p, f2p, collect)
        try:
            held = await acceptance.prepare(args.repo, env, args.base, accept)  # lane B: B3
            green, output = await check_workspace(args.repo, env, args.verify_cmd, timings,
                                                  args.base)  # fmt: skip
            if green and plan is not None:
                reason, timings["new_tests_fail_on_base"] = await run_after_gate(plan, workdir)
                timings["uncounted_tests"] = plan.uncounted
                if reason:
                    return False, reason
            if green and held:  # lane B: B3
                timings["acceptance"], why = await acceptance.judge(held, args.repo, env, workdir)
                if why:
                    return False, why
        except ServicesUnavailable as err:  # lane D: nothing was judged, so nothing is green
            timings["unavailable"] = True
            return False, str(err)
    return green, output


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", default="/workspace")
    p.add_argument("--base", required=True)
    p.add_argument("--verify-cmd", default="")
    p.add_argument("--tests-must-collect", action="store_true")  # P3
    p.add_argument("--pass-to-pass", action="store_true")  # Q16 (C11)
    p.add_argument("--fail-to-pass", choices=("off", "record", "enforce"), default="off")
    p.add_argument("--services-wait", type=int, default=0)  # lane D: seconds; 0 = its own
    p.add_argument("--accept", action="store_true")  # lane B: B3
    args = p.parse_args(argv)
    if args.services_wait:
        from agent import services

        services.budget = args.services_wait
    nonce = sys.stdin.readline().strip()
    args.accept = json.loads(sys.stdin.readline()) if args.accept else None  # lane B: B3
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
        "new_tests_fail_on_base": timings.get("new_tests_fail_on_base"),  # Q16 (C11)
        "uncounted_tests": timings.get("uncounted_tests") or [],  # P3
    }
    if timings.get("unavailable"):  # lane D
        result["unavailable"] = True
    if args.accept is not None:  # lane B: B3
        result["acceptance"] = timings.get("acceptance")
    print(f"{MARKER} {nonce} {json.dumps(result)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
