"""Ends a hosted engine whose lane is gone.

A lane ends the tool it started (drive.py) at a limit, at a signal, at an error. Killed
outright it can do nothing, and the tool, which runs in a session of its own, would go on
working and spending with nobody to hold it to its limits. So this small process runs beside
every tool, in a session of its own too, and reads a pipe whose other end only the lane has:

    <process group>     the tool that was started
    done                it has ended: nothing to do

When the pipe closes without `done`, the lane is gone, and the group is ended as the lane
would have done it: asked first, then killed.

    python -I -S guard.py <seconds between asking and killing>

It is given nothing but that number: no key, no task, no environment.
"""

from __future__ import annotations

import os
import signal
import sys
import time


def _reached(group: int, sig: int) -> bool:
    try:
        os.killpg(group, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def main(grace: float) -> None:
    group = sys.stdin.readline().strip()
    if not group.isdigit() or sys.stdin.read().strip() == "done":
        return
    until = time.monotonic() + grace
    asked = _reached(int(group), signal.SIGINT)
    while asked and time.monotonic() < until and _reached(int(group), 0):
        time.sleep(0.1)
    _reached(int(group), signal.SIGKILL)


if __name__ == "__main__":
    main(float(sys.argv[1]))
