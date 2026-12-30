"""Programs a command left running (PHC-fit round, lane D, D2).

agent.sandbox._run ends a command's process group (R15), but a program can leave its group
and live on in the agent's container, where it could hold the services of a later run
(agent/services.py) or write to them. After `adopt` such a program becomes a child of this
process, not of the container's process 1, so it is found and ended: after every command, and
before and after a run with services. Nobody but this process's own descendants is ever
looked at. Linux only, and only where there are services: elsewhere nothing changes.
"""

import asyncio
import contextlib
import contextvars
import ctypes
import functools
import os
import signal
import sys
from collections.abc import Awaitable, Callable
from typing import Any

_ADOPTS = False
_COMMANDS: dict[object, int | None] = {}  # those _run waits for: its pid, None = being started
_THIS: contextvars.ContextVar[object] = contextvars.ContextVar("this_command", default=None)
REAP_S = 0.5


def adopt(directory: str) -> None:
    """From here on what loses its parent below this process is this one's child."""
    global _ADOPTS
    if not _ADOPTS and sys.platform == "linux" and os.path.isdir(directory):
        _ADOPTS = ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER


def began(pid: int) -> None:
    if _THIS.get() in _COMMANDS:
        _COMMANDS[_THIS.get()] = pid


def counted(run: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Around _run: while it is under way its command is no stray; after it, strays end."""

    @functools.wraps(run)
    async def counting(*args: Any, **kwargs: Any) -> Any:
        this = object()
        _COMMANDS[this] = None
        mark = _THIS.set(this)
        reaper = asyncio.create_task(_reaping()) if _ADOPTS else None
        try:
            return await run(*args, **kwargs)
        finally:
            if reaper:
                reaper.cancel()
            _THIS.reset(mark)
            del _COMMANDS[this]
            if _ADOPTS and not _COMMANDS:
                _end()

    return counting


async def _reaping() -> None:
    """An adopted program that ended counts against the container's limit until it is reaped,
    and one command may leave hundreds."""
    while True:
        await asyncio.sleep(REAP_S)
        if None not in _COMMANDS.values():
            for pid, (child, over) in _strays().items():
                if child and over:
                    _reap(pid)


def _reap(pid: int) -> None:
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)


def _strays() -> dict[int, tuple[bool, bool]]:
    """pid -> (a child of this process, already over), for what nobody waits for: a child
    that is no command and in another session than this process, and everything below it."""
    parents, sessions, over = {}, {}, {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            with contextlib.suppress(OSError, ValueError, IndexError):
                with open(f"/proc/{entry}/stat", encoding="utf-8", errors="replace") as f:
                    said = f.read().rpartition(")")[2].split()
                pid = int(entry)
                over[pid], parents[pid], sessions[pid] = said[0] == "Z", int(said[1]), int(said[3])
    me, mine, ours = os.getpid(), os.getsid(0), set(_COMMANDS.values())
    found = {p for p, parent in parents.items()
             if parent == me and sessions[p] != mine and p not in ours}  # fmt: skip
    while more := {p for p, parent in parents.items() if parent in found and p not in found}:
        found |= more
    return {p: (parents[p] == me, over[p]) for p in found}


def _end() -> dict:
    strays = _strays()
    for pid, (_, over) in strays.items():
        if not over:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
    return strays


async def sweep() -> bool:
    """End them all; False when some do not end within some seconds."""
    if not _ADOPTS:
        return True
    for _ in range(200):
        if None not in _COMMANDS.values():
            strays = _end()
            if not strays:
                return True
            for pid, (child, over) in strays.items():
                if child and over:
                    _reap(pid)
        await asyncio.sleep(0.02)
    return False
