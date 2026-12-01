"""Lessons from outcomes (code-quality round Q15) — off by default.

`LESSONS_FROM_OUTCOMES=1`:

- a task that went red and then green writes one lesson, tagged with its
  role, from a fixed template: the check that failed first, its first error
  lines (this run's paths and timings removed), and the files the repair
  changed (agent/sandbox.py records them);
- the morning routine writes the closing comment of each closed
  `needs-human` issue as a lesson tagged `human-triage:<role>` — the
  human-triage family, for the task's role (scripts/triage_lessons.py).

A lesson whose text already exists for its tag is not written again, and
these lessons are capped per tag (`LESSONS_MAX_PER_TAG`, default 50; the
oldest dropped) — the cap counts only this module's lessons (`source`
`outcome` / `human-triage`), never another kind under the same tag. They
reach an engine only through the context pack (agent/context_pack.py,
CONTEXT_PACK=1), which searches the role's tag and, with the flag on, its
human-triage tag.
"""

from __future__ import annotations

import os
import uuid

from agent import lessons

OUTCOME, HUMAN_TRIAGE = "outcome", "human-triage"


def enabled() -> bool:
    return os.environ.get("LESSONS_FROM_OUTCOMES", "0") == "1"


def max_per_tag() -> int:
    return max(int(os.environ.get("LESSONS_MAX_PER_TAG", "50") or 50), 1)


def triage_tag(role: str) -> str:
    return f"{HUMAN_TRIAGE}:{role or 'backend'}"


def render(role: str, check: str, lines: list[str], changed: list[str]) -> str:
    """The fixed template of a red-then-green lesson."""
    errors = "\n".join(f"    {line}" for line in lines) or "    (no error lines)"
    files = ", ".join(changed) or "(nothing — the check passed on a rerun)"
    return (
        f"Red, then green ({role or 'backend'}): `{check}` failed first.\n"
        f"First error lines:\n{errors}\n"
        f"The repair changed: {files}"
    )


def render_triage(role: str, title: str, closing: str) -> str:
    first = ((title or "").strip().splitlines() or ["(untitled)"])[0][:200]
    return (
        f'Human triage ({role or "backend"}): a task like "{first}" failed; '
        f"the closing comment: {closing.strip()[:2000]}"
    )


async def write(pool, task_id: str, text: str, tag: str, source: str, agent: str) -> str | None:
    """Write the lesson unless its text exists for the tag; then hold the cap.
    -> the lesson id, or None when it was already there."""
    exists = await pool.fetchval(
        "SELECT 1 FROM lessons WHERE tag = $1 AND text = $2 LIMIT 1", tag, text
    )
    if exists:
        return None
    lesson_id = await lessons.write_lesson(pool, task_id, text, agent, tag=tag)
    await pool.execute(
        "UPDATE lessons SET source = $2 WHERE lesson_id = $1", uuid.UUID(lesson_id), source
    )
    await pool.execute(
        "DELETE FROM lessons WHERE lesson_id IN (SELECT lesson_id FROM lessons "
        "WHERE tag = $1 AND source = $2 ORDER BY created_at DESC, lesson_id OFFSET $3)",
        tag,
        source,
        max_per_tag(),
    )
    return lesson_id


async def from_run(pool, task, result, agent: str) -> str | None:
    """The red-then-green lesson of a finished green run, if it was red first."""
    if not enabled():
        return None
    first = (getattr(result, "extra", None) or {}).get("first_red")
    if not first or "repair_changed" not in result.extra:
        return None
    role = task.role or "backend"
    text = render(role, first["check"], first["lines"], result.extra["repair_changed"])
    return await write(pool, task.task_id, text, role, OUTCOME, agent)
