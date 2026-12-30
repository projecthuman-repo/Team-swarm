"""What the pull request of a pack's prompt is held to (lane B, row B3).

A prompt names the tests and the CI gates its pull request must bring
(conventions/packs.md). They travel with the task, as `Task.pack`, and are looked at
after the repository's own checks are green. SWARM_ACCEPTANCE=0: the names are part of
the task's text only.
"""

from __future__ import annotations

import os


def enabled() -> bool:
    return os.environ.get("SWARM_ACCEPTANCE", "1") != "0"


def wanted(task) -> dict | None:
    """What `task` is held to — {"tests", "gates", "allow_missing_gates"} —, or None: it
    comes from no pack, its prompt names nothing, or the switch is off."""
    pack = getattr(task, "pack", None)
    if pack is None or not enabled() or not (pack.tests or pack.gates):
        return None
    return {"tests": list(pack.tests), "gates": list(pack.gates),
            "allow_missing_gates": list(pack.allow_missing_gates)}  # fmt: skip


class Unavailable(Exception):
    """The local check is off, or does not answer."""


def ask(names: dict, since: str | None, say=print) -> dict:
    """The names judged on the tip of `integration` (row B3)."""
    raise Unavailable("the local check does not judge names yet")
