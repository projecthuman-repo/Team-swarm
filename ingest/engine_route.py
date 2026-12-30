"""Which engine a task is written by, and where its message goes (lane B, B1/B5).

`local` is what the agent containers run — any engine of AGENT_ENGINE, on the
self-hosted model. `claude` and `codex` are the hosted engines of an engine lane
(docs/HOSTED_ENGINES.md): off until the machine's owner starts one, never in an
image. Imported by the ingest image too, so nothing here imports `agent`.
"""

from __future__ import annotations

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
