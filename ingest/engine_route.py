"""Which engine a task is written by, and where its message goes (lane B, B1/B5).

`local` is what the agent containers run — any engine of AGENT_ENGINE, on the
self-hosted model. `claude` and `codex` are the hosted engines of an engine lane
(docs/HOSTED_ENGINES.md): off until the machine's owner starts one, never in an
image. Imported by the ingest image too, so nothing here imports `agent`.
"""

from __future__ import annotations

import os
from collections.abc import Iterable

LOCAL = "local"
HOSTED = ("claude", "codex")
ENGINES = (LOCAL, *HOSTED)
# how people write them in a pack's header
_NAMES = {
    "local": LOCAL, "swarm": LOCAL, "aider": LOCAL, "ornith": LOCAL,
    "claude": "claude", "claude code": "claude", "claude-code": "claude",
    "codex": "codex", "openai codex": "codex", "codex cli": "codex", "codex-cli": "codex",
}  # fmt: skip


def engine_named(text: str) -> str | None:
    """`local`, `claude` or `codex` for what a header, a label or a command says."""
    return _NAMES.get(" ".join(text.lower().split()))


def model_fits(engine: str, model: str) -> bool:
    """False for a model the engine surely cannot run: another maker's."""
    name = model.lower()
    if not name:
        return True
    if engine == "claude":
        return name.startswith(("claude", "opus", "sonnet", "haiku", "fable", "best", "default"))
    if engine == "codex":
        return not name.startswith(("claude", "opus", "sonnet", "haiku", "fable"))
    return True


# --- which engine a task goes to, and where its message is published -------------------

LABEL = "engine:"  # engine:claude, engine:codex, on an issue
HARD_LABEL = "swarm-hard"  # agent.planner.should_decompose reads the same label


def of_labels(labels: Iterable[str]) -> str:
    """The hosted engine an issue asks for: its `engine:<name>` label, else for a
    `swarm-hard` one the engine SWARM_HARD_ENGINE names. "": the agents' own."""
    names = list(labels)
    asked = next((n for n in names if n.startswith(LABEL)), "")
    if not asked and HARD_LABEL in names:
        asked = LABEL + os.environ.get("SWARM_HARD_ENGINE", "")
    engine = engine_named(asked.removeprefix(LABEL))
    return engine if engine in HOSTED else ""


def subject_of(engine: str) -> str:
    return f"swarm.tasks.engine.{engine}"


def durable_of(engine: str) -> str:
    return f"engine-{engine}"


def routed(subject: str, task) -> str:
    """`subject`, unless the task belongs to an engine lane: then the lane's. Every place
    that publishes a task goes through here, so a retry never lands on a role's agent."""
    engine = getattr(task, "engine", "")
    return subject_of(engine) if engine in HOSTED else subject
