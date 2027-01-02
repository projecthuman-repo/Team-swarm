"""Where a pull request's code runs on this machine (product round P2).

    python -P -m agent.ci_sandbox        process 1 of the service `gate-sandbox`

The container has the active repository's target image, no network at all, no
secret, no capability, a read-only root and fresh tmpfs mounts. It serves one
check and exits; its restart policy starts the next one, so nothing a pull
request leaves behind — a file, a process, an environment — meets the next.

One connection on a unix socket, from agent/ci_checker.py:
    in   one JSON line {"base": <commit>, "head": <commit>, "size": <bytes>},
         then a git bundle of that size; "human": true for a pull request that the
         swarm did not open, whose lockfiles count (lane C); with "accept"
         (agent/acceptance.py) the tests and gates the change is held to, after its
         own checks (lane B)
    out  one JSON line {"green", "stage", "output", "stages": {…}}, sent only when
         every process the checks started is dead; with "accept" also "acceptance",
         what became of each name, or null
The gate is the agents' own (agent/gate_entry.py: the profile read from the base
commit, its stages in order). The result leaves on this process's connection,
which no check can reach: the process is not dumpable and the descriptor is
closed in every child. As process 1 it cannot be killed from inside.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading

MAX_OUTPUT = 20_000
MAX_BUNDLE = 2**31
MAX_REQUEST = 2**20
GATE_TIMEOUT_S = int(os.environ.get("GATE_TIMEOUT_S") or 7200) - 60  # the checker's, less a minute
SOCKET = "/run/gates/sandbox.sock"
REPO = "/tmp/repo"  # nosec B108 - the container's own tmpfs, new for every check


def read_exactly(conn: socket.socket, size: int, path: str) -> None:
    with open(path, "wb") as f:
        while size:
            data = conn.recv(min(size, 1 << 20))
            if not data:
                raise ConnectionError("the bundle ended early")
            f.write(data)
            size -= len(data)


def read_line(conn: socket.socket, limit: int = 4096) -> bytes:
    line = b""
    while not line.endswith(b"\n"):
        data = conn.recv(1)
        if not data or len(line) >= limit:
            raise ConnectionError("no request")
        line += data
    return line


def kill_everything() -> None:
    """Every process but this one (a no-op outside a container: only process 1
    may), then reap them until none is left."""
    if os.getpid() != 1:
        return
    while True:
        try:
            os.kill(-1, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            return


def stage_of(green: bool, timings: dict) -> str:
    """Which stage was red, from what ran."""
    if green:
        return ""
    if timings.get("acceptance") is not None:  # lane B: B3, looked at after all others
        return "acceptance"
    if timings.get("stage2_ms") is not None:
        return "full"
    if timings.get("types_ms") is not None:
        return "types"
    if timings.get("stage1_ms") is not None:
        return "fast"
    if timings.get("canon_red"):  # lane D: the stage before them (agent/canon.py)
        return "canon"
    return "setup"


async def gate(base: str, env: dict, accept: dict | None = None, human_head: str = "") -> dict:
    from agent import sandbox, services
    from agent.gate_entry import _gate
    from agent.merged_lockfiles import after_the_merge

    args = argparse.Namespace(repo=REPO, base=base, verify_cmd="", accept=accept)
    timings: dict = {}
    failed: list[str] = []
    sandbox._FAILED_CHECKS.set(failed)
    try:
        if human_head and sandbox.deps_root():  # lane C
            args.lockfiles = await after_the_merge(REPO, env, base, human_head, sandbox.deps_root())
        green, output = await asyncio.wait_for(_gate(args, env, timings), GATE_TIMEOUT_S)
    except TimeoutError as err:
        green, output = False, f"{err or f'{GATE_TIMEOUT_S} s are over'} (a time limit)"
        if services.waited > 60:  # lane D: time other runs took says nothing about this one
            timings["unavailable"] = True
            output += f"; {services.waited:.0f} s of it waiting for services other runs had"
    except Exception as err:  # noqa: BLE001 - whatever it is, it is not green
        green, output = False, f"{type(err).__name__}: {err}"
    return {
        "green": green is True,
        "stage": stage_of(green, timings),
        "failed": failed[:5],
        "output": output[-MAX_OUTPUT:],
        "not_checked": bool(timings.get("unavailable")),  # lane D: agent/services.py
        "stages": {"fast": timings.get("stage1_ms"), "types": timings.get("types_ms"),
                   "full": timings.get("stage2_ms")},
        **({"acceptance": timings.get("acceptance")} if accept else {}),  # lane B: B3
    }  # fmt: skip


def leave_with(conn: socket.socket) -> None:
    """End when the checker does: nobody waits for this check any more, and the next one
    needs a new sandbox."""

    def wait() -> None:
        try:
            conn.recv(1)  # it sends nothing after the bundle
        except OSError:
            pass
        os._exit(1)

    threading.Thread(target=wait, daemon=True).start()


def serve(conn: socket.socket) -> None:
    request = json.loads(read_line(conn, MAX_REQUEST))
    size = int(request["size"])
    if not 0 < size <= MAX_BUNDLE:
        raise ValueError(f"a bundle of {size} bytes")
    read_exactly(conn, size, "/tmp/bundle")  # nosec B108
    if os.getpid() == 1:
        leave_with(conn)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    try:
        for cmd in (["git", "clone", "-q", "--no-checkout", "/tmp/bundle", REPO],  # nosec B108
                    ["git", "-C", REPO, "checkout", "-q", "--detach", request["head"]],
                    ["git", "-C", REPO, "remote", "remove", "origin"]):  # fmt: skip
            subprocess.run(cmd, check=True, env=env, stdin=subprocess.DEVNULL, timeout=600,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)  # fmt: skip
        os.unlink("/tmp/bundle")  # nosec B108
        human = {"human_head": request["head"]} if request.get("human") else {}
        held = {"accept": request["accept"]} if request.get("accept") else {}
        result = asyncio.run(gate(request["base"], env, **human, **held))
    except (subprocess.SubprocessError, OSError) as err:
        said = getattr(err, "output", None) or err
        result = {"green": False, "stage": "setup", "failed": [], "stages": {}, "output": f"{said}"}
    kill_everything()
    conn.sendall(json.dumps(result).encode() + b"\n")


def empty(directory: str) -> None:
    """The socket's directory is the one place that outlives this container (the
    checker has it too), and the checks may write to it: nothing of the last one stays,
    whatever modes it left."""
    os.chmod(directory, 0o700)  # the checker has the same uid
    for top, dirs, _ in os.walk(directory):
        for name in dirs:
            path = os.path.join(top, name)
            if not os.path.islink(path):
                os.chmod(path, 0o700)
    for entry in os.scandir(directory):
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.unlink(entry.path)


def main() -> int:
    from agent.gate_entry import not_dumpable

    not_dumpable()  # before anything of a pull request can run beside this process
    # process 1 gets only the signals it has a handler for: Python's own for SIGINT
    # would let a check interrupt it; SIG_IGN would be inherited by the checks
    signal.signal(signal.SIGINT, lambda *_: None)
    empty(os.path.dirname(SOCKET))
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(SOCKET)
        server.listen(1)
        conn, _ = server.accept()
    os.unlink(SOCKET)  # one check, one connection
    with conn:
        serve(conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
