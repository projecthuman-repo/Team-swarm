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
import functools
import logging
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent import outcome_lessons  # noqa: E402

log = logging.getLogger("triage-lessons")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
RECENT = 200  # the most recently triaged tasks looked at per pass


def fetch(token: str, path: str, of: str | None = None):
    """GET a Forgejo 11 API path of the repository `of`, "owner/name", or of the swarm's."""
    import requests

    from agent.forgejo_issues import _headers, _repo

    base, owner, repo = _repo(of)
    resp = requests.get(
        f"{base}/api/v1/repos/{owner}/{repo}{path}", headers=_headers(token), timeout=30
    )
    resp.raise_for_status()
    return resp.json()


async def issue_of(get, token: str, row) -> tuple[dict, object]:
    """Lane C: (the triage issue of a task, what reads the rest of it). The triage opens it
    in the task's own repository, or, where Forgejo has that no more, in the swarm's
    (scripts/dlq_triage.py), as 4.4 always did. Its title and its text name the task; the
    number alone is another issue, or a pull request, everywhere else."""
    path, task = f"/issues/{row['triage_issue']}", str(row["task_id"])
    if get is not fetch or not row["repo"]:
        places = [get]
    else:
        places = [functools.partial(get, of=row["repo"]), get]
    for read in places:
        try:
            issue = await asyncio.to_thread(read, token, path)
        except Exception as err:  # noqa: BLE001 - told apart by its status
            status = getattr(getattr(err, "response", None), "status_code", None)
            if read is places[-1] or status not in (403, 404):
                raise
            continue
        named = re.match(r"\[failed\] task ([0-9a-f-]{36}):", issue.get("title") or "")
        # the task's own pull request begins with the same words, and is an issue here too
        told = f"Task `{task}` ended `failed`" in (issue.get("body") or "")
        if issue.get("pull_request"):
            named = told = None
        if named[1] == task if named else told or len(places) == 1:
            return issue, read
    raise LookupError(f"none of {row['repo']} is about task {task}")


async def learn(pool, token: str, get=fetch) -> int:
    """One lesson per closed triage issue with a closing comment; returns how many were new.

    Q16 (C43): per role, only the newest LESSONS_MAX_PER_TAG closed issues, written
    oldest first — the set the cap keeps is the set written, so the next morning
    writes none. Q16 (C44): an issue that cannot be read is skipped, not the pass."""
    if not outcome_lessons.enabled():
        return 0
    rows = await pool.fetch(
        "SELECT task_id, role, title, triage_issue, repo FROM tasks WHERE triage_issue IS NOT NULL "
        "ORDER BY triaged_at DESC NULLS LAST LIMIT $1",
        RECENT,
    )
    cap = outcome_lessons.max_per_tag()
    closed: dict[str, list] = {}  # role -> [(row, closing comment)], newest first
    for row in rows:
        role = row["role"] or "backend"
        if len(closed.setdefault(role, [])) >= cap:
            continue
        number = row["triage_issue"]
        try:
            issue, read = await issue_of(get, token, row)
            if issue.get("state") != "closed":
                continue
            comments = await asyncio.to_thread(read, token, f"/issues/{number}/comments")
        except Exception as err:  # noqa: BLE001 - a deleted issue, a 5xx: this row only
            log.warning("triage issue #%s not read: %s", number, err)
            continue
        closing = (comments[-1].get("body") or "").strip() if comments else ""
        if closing:
            closed[role].append((row, closing))
    written = 0
    for role, found in closed.items():
        for row, closing in reversed(found):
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
