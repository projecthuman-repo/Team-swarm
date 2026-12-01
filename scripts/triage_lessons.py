#!/usr/bin/env python3
"""Humans' triage resolutions become lessons (code-quality round Q15).

Run by the morning routine after the DLQ triage. With
LESSONS_FROM_OUTCOMES=1, each closed `needs-human` issue the triage opened
for a failed task (tasks.triage_issue) gives one lesson: the issue's closing
comment — its last comment — tagged `human-triage:<the task's role>`
(agent/outcome_lessons.py: written once per text and tag, capped per tag).
Off (the default): it does nothing.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent import outcome_lessons  # noqa: E402

log = logging.getLogger("triage-lessons")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
RECENT = 200  # the most recently triaged tasks looked at per pass


def fetch(token: str, path: str):
    """GET a Forgejo 11 API path of the swarm's repository."""
    import requests

    from agent.forgejo_issues import _headers, _repo

    base, owner, repo = _repo()
    resp = requests.get(
        f"{base}/api/v1/repos/{owner}/{repo}{path}", headers=_headers(token), timeout=30
    )
    resp.raise_for_status()
    return resp.json()


async def learn(pool, token: str, get=fetch) -> int:
    """One lesson per closed triage issue with a closing comment; returns how many were new."""
    if not outcome_lessons.enabled():
        return 0
    rows = await pool.fetch(
        "SELECT task_id, role, title, triage_issue FROM tasks WHERE triage_issue IS NOT NULL "
        "ORDER BY triaged_at DESC NULLS LAST LIMIT $1",
        RECENT,
    )
    written = 0
    for row in rows:
        number = row["triage_issue"]
        issue = await asyncio.to_thread(get, token, f"/issues/{number}")
        if issue.get("state") != "closed":
            continue
        comments = await asyncio.to_thread(get, token, f"/issues/{number}/comments")
        closing = (comments[-1].get("body") or "").strip() if comments else ""
        if not closing:
            continue
        role = row["role"] or "backend"
        text = outcome_lessons.render_triage(role, row["title"], closing)
        lesson = await outcome_lessons.write(
            pool,
            str(row["task_id"]),
            text,
            outcome_lessons.triage_tag(role),
            outcome_lessons.HUMAN_TRIAGE,
            "morning",
        )
        written += lesson is not None
    return written


async def main() -> int:
    logging.basicConfig(level="INFO")
    if not outcome_lessons.enabled():
        print("triage lessons: off (LESSONS_FROM_OUTCOMES=1 turns them on)")
        return 0
    import asyncpg

    from agent.openbao import lease_secret

    try:
        token = lease_secret("forgejo")
    except Exception as err:  # noqa: BLE001 - reported; the morning routine carries on
        print(f"triage lessons: no Forgejo token ({err}); skipped")
        return 0
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    try:
        written = await learn(pool, token)
    finally:
        await pool.close()
    print(f"triage lessons: {written} new lesson(s) from closed needs-human issues")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
