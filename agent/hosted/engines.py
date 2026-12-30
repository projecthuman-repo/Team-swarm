"""The hosted engines, and what has to be so before one is started.

To add one: a module with the names agent/hosted/adapter.py lists, a line in ENGINES, its
name in ingest/engine_route.py and a `hosted-engine` table in conventions/extensions.d.
"""

from __future__ import annotations

import shutil
import subprocess
import types

from agent.hosted import claude, codex, settings
from agent.hosted.adapter import passed_env
from agent.hosted.errors import Refused

ENGINES = {"claude": claude, "codex": codex}


def adapter(engine: str) -> types.ModuleType:
    if engine not in ENGINES:
        raise Refused(f"there is no hosted engine {engine!r}: it is {' or '.join(ENGINES)}")
    return ENGINES[engine]


def turned_on(engine: str) -> None:
    adapter(engine)
    if engine not in settings.turned_on():
        names = ",".join([*settings.turned_on(), engine])
        raise Refused(
            f"{engine} is not turned on for this machine: what it reads leaves the machine, so "
            f"it is off until you put HOSTED_ENGINES={names} in deploy/.env"
        )


def installed(engine: str) -> str:
    """The tool's path, if it is there and not older than the version checked here."""
    it = adapter(engine)
    program = shutil.which(it.PROGRAM)
    if program is None:
        raise Refused(f"`{it.PROGRAM}` ({it.TITLE}) is not installed on this machine: {it.GET}")
    said = subprocess.run([program, "--version"], env=passed_env(), capture_output=True,
                          text=True, timeout=60, stdin=subprocess.DEVNULL).stdout  # fmt: skip
    have, want = it.version(said), it.TESTED
    if not have or have < want:
        raise Refused(
            f"{it.TITLE} here is {'.'.join(map(str, have)) or 'of an unknown version'}; the "
            f"lane's flags are known to work from {'.'.join(map(str, want))} on: update it"
        )
    return program


def usable(engine: str) -> tuple[str, str]:
    """(the tool's path, how it is paid), or Refused with what to do."""
    turned_on(engine)
    program = installed(engine)
    if settings.auth(engine) == settings.KEY:
        for name, amount in (("HOSTED_BUDGET_USD", settings.budget_usd()),
                             ("HOSTED_TASK_USD", settings.task_usd())):  # fmt: skip
            if amount <= 0:
                raise Refused(
                    f"{name} is 0, so {engine} may spend nothing by API key: put the most it "
                    "may cost, in US dollars, in deploy/.env"
                )
        return program, "paid by API key"
    ok, said = adapter(engine).signed_in(program)
    if not ok:
        raise Refused(said)
    return program, said
