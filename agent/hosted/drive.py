"""One run of a tool: started, fed, read, held to its limits, and ended with everything
it started — by guard.py, when this process is killed first. Knows nothing of money, tasks
or the database (session.py does)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
import time
import types

from agent.hosted import adapter, guard
from agent.hosted.adapter import Plan, Seen
from agent.hosted.settings import Allowance

log = logging.getLogger("hosted")

LOOK_S = 1.0  # how often the limits and the tool's own record are looked at
GRACE_S = 10.0  # between asking a tool to end and ending it
LINE_MAX = 64 * 1024 * 1024  # one event can carry a whole file


def _signal(proc: asyncio.subprocess.Process, sig: int) -> bool:
    """To the tool and all it started: it runs in a process group of its own."""
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


async def _gone(proc: asyncio.subprocess.Process) -> None:
    """Until the tool itself has ended. proc.wait() waits for its output to be closed too,
    which a process it left behind can hold open."""
    while proc.returncode is None:
        await asyncio.sleep(0.05)


async def _end(proc: asyncio.subprocess.Process) -> None:
    """Asked first, as Ctrl-C does: the tool then ends the commands it runs in groups of
    their own, and Claude Code still says what the run cost."""
    if proc.returncode is None and _signal(proc, signal.SIGINT):
        try:
            await asyncio.wait_for(_gone(proc), GRACE_S)
        except TimeoutError:
            log.warning("the tool did not end when asked: killed")
    _signal(proc, signal.SIGKILL)
    await _gone(proc)


@contextlib.asynccontextmanager
async def _guarded():
    """-> a function that names the tool's process group to a guard. The guard is there
    before the tool is, and only this process has the other end of its pipe."""
    it = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-S", guard.__file__, str(GRACE_S), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, env={}, cwd="/",
        start_new_session=True)  # fmt: skip
    assert it.stdin  # nosec B101 - for the type checker
    pipe = it.stdin
    try:
        yield lambda group: pipe.write(f"{group}\n".encode())
    finally:
        pipe.write(b"done\n")
        pipe.close()
        await asyncio.shield(it.wait())


async def _feed(stream: asyncio.StreamWriter, prompt: str) -> None:
    try:
        stream.write(prompt.encode())
        await stream.drain()
        stream.close()
    except (BrokenPipeError, ConnectionResetError):
        pass  # it ended before it read the task; its exit says why


async def _tail(stream: asyncio.StreamReader, kept: list[bytes]) -> None:
    while chunk := await stream.read(65536):
        kept[:] = [b"".join(kept)[-4000:] + chunk[-4000:]]


def spent(allow: Allowance) -> str:
    """The limit that leaves nothing for another run, or nothing."""
    left = {adapter.TURNS: allow.turns, adapter.MINUTES: allow.seconds,
            adapter.TOKENS: allow.tokens}  # fmt: skip
    return next((name for name, rest in left.items() if rest <= 0), "")


def _over(seen: Seen, allow: Allowance, started: float) -> str:
    """The limit this run is past, or nothing."""
    if time.monotonic() - started > allow.seconds:
        return adapter.MINUTES
    if seen.tokens > allow.tokens:
        return adapter.TOKENS
    return adapter.TURNS if seen.turns > allow.turns else ""


async def run(tool: types.ModuleType, plan: Plan, prompt: str, allow: Allowance,
              seen: Seen | None = None) -> Seen:  # fmt: skip
    """The run from its start to its end, whatever ends it. `allow` is what is left to the
    task, and is taken down by what this run used. A caller that is cancelled gets no
    return value: it finds what the run did in the `seen` it gave."""
    seen = Seen() if seen is None else seen
    async with _guarded() as guards:
        await _run(tool, plan, prompt, allow, seen, guards)
    return seen


async def _run(tool: types.ModuleType, plan: Plan, prompt: str, allow: Allowance, seen: Seen,
               guards) -> None:  # fmt: skip
    start, started = tool.launch(plan), time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *start.argv, cwd=plan.cwd, env=start.env, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True, limit=LINE_MAX)  # fmt: skip
    guards(proc.pid)  # before it gets its task: until then it has nothing to do
    assert proc.stdin and proc.stdout and proc.stderr  # nosec B101 - for the type checker
    out, errors = proc.stdout, [b""]
    stopped = broken = ""

    async def read() -> None:
        async for line in out:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # a word outside the stream's format
            if isinstance(event, dict):
                tool.read(event, seen)

    async def watch() -> None:
        """Ends the run at a limit. A watch that cannot see ends it too: a run nobody holds
        to its limits is none."""
        nonlocal stopped, broken
        left = GRACE_S  # for a tool that said its last word and does not go
        try:
            while left > 0 and seen.ended != "failed":
                await asyncio.sleep(LOOK_S)
                if seen.ended:
                    left -= LOOK_S
                    continue
                if reading.done():
                    reading.result()  # what went wrong there is a reason to end it
                tool.look(plan, seen)
                over = _over(seen, allow, started)
                stopped = adapter.STOPPED + over if over else ""
                if over or seen.ended:
                    break
        except Exception as err:  # noqa: BLE001 - said below
            broken = f"what it does could not be followed ({type(err).__name__}: {err})"
        await _end(proc)

    reading = asyncio.create_task(read())
    rest = [asyncio.create_task(c) for c in
            (_feed(proc.stdin, prompt), _tail(proc.stderr, errors))]  # fmt: skip
    watching = asyncio.create_task(watch())
    try:
        await _gone(proc)
    finally:
        watching.cancel()
        await asyncio.shield(_end(proc))
        # a process that outlived the tool may hold its output open: not waited for
        _, late = await asyncio.wait([reading, *rest], timeout=GRACE_S)
        for task in late:
            task.cancel()
        allow.seconds -= time.monotonic() - started
        if broken:
            seen.ended, seen.error, seen.cost = "failed", broken, None
        else:
            tool.settle(plan, seen)
    allow.turns -= seen.turns
    allow.tokens -= seen.tokens
    if stopped:
        seen.ended = stopped
    if not seen.ended:
        seen.ended = "failed"
        said = b"".join(errors).decode(errors="replace").strip()
        seen.error = said[-1500:] or f"{tool.TITLE} ended without a result ({proc.returncode})"
    seen.error, seen.text = plan.hides(seen.error), plan.hides(seen.text)
