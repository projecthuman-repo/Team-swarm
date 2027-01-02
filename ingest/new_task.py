"""`make task` (product round P1): one issue on the active repository, and the
ingest pass that turns it into a task.

    … | python -m ingest.new_task       the body on standard input
        TASK_TITLE, TASK_ROLE (default backend), TASK_LABELS (space separated)

The issue gets `swarm-ready` and `role:<role>`; the pass is the one of
ingest/forgejo_issue_sync.py, which reads every open issue labelled so. Prints
the task's id and the issue's address. Refuses, before it opens anything, what
could not become a task that ends: a repository or a role without a worker, a label
the repository does not have, a `tier:` label no worker of this machine listens to
(the one there can be is `tier:api`, whose label comes with its agents).
"""

from __future__ import annotations

import asyncio
import os
import sys

import asyncpg
import requests

from agent import repos
from ingest import forgejo_issue_sync as sync
from ingest.compress_util import COMPRESS_THRESHOLD_CHARS


class Refused(SystemExit):
    def __init__(self, why: str) -> None:
        super().__init__(f"task: {why}")


def _call(method: str, path: str, token: str, **kw):
    resp = requests.request(
        method, f"{sync.FORGEJO}/api/v1/repos/{sync.OWNER}/{sync.REPO}{path}",
        headers={"Authorization": f"token {token}"}, timeout=30, **kw)  # fmt: skip
    if resp.status_code == 404:
        raise Refused(
            f"Forgejo has no {sync.OWNER}/{sync.REPO} the bot may use: make add-repo SRC=…"
        )
    resp.raise_for_status()
    return resp.json()


def label_ids(token: str, names: list[str]) -> list[int]:
    """CreateIssueOption.labels takes ids; a label is never made here."""
    ids: dict[str, int] = {}
    page = 1
    while found := _call("GET", "/labels", token, params={"page": page, "limit": sync.PAGE}):
        ids |= {label["name"]: int(label["id"]) for label in found}
        if len(found) < sync.PAGE:
            break
        page += 1
    absent = [n for n in names if n not in ids]
    if absent:
        raise Refused(
            f"{sync.OWNER}/{sync.REPO} has no label {', '.join(absent)}; it has "
            f"{', '.join(sorted(ids)) or 'none'} (make add-repo makes the swarm's own"
            f"{', make api-tier makes tier:api' if 'tier:api' in absent else ''})"
        )
    return [ids[n] for n in names]


def request() -> tuple[str, str, list[str]]:
    title = os.environ.get("TASK_TITLE", "").strip()
    role = os.environ.get("TASK_ROLE", "").strip() or "backend"
    extra = os.environ.get("TASK_LABELS", "").replace(",", " ").split()
    if not title or "\n" in title:
        raise Refused('give a one-line title: make task TITLE="…" [BODY=<file>]')
    if len(title) > 255:
        raise Refused(f"the title has {len(title)} characters, Forgejo takes 255: use BODY=<file>")
    if role not in sync.ROLES:
        raise Refused(f"no role {role}: {', '.join(sorted(sync.ROLES))}")
    for label in extra:
        if label.startswith("role:"):
            raise Refused(f"{label}: the role is ROLE=")
        if label.startswith("tier:") and label != "tier:api":  # lane B: `make api-tier`
            raise Refused(
                f"{label}: no worker here listens to a tier; the task would wait for ever"
            )
    return title, sys.stdin.read(), list(dict.fromkeys(["swarm-ready", f"role:{role}", *extra]))


async def task_of(issue: dict) -> str | None:
    conn = await asyncpg.connect(sync.DATABASE_URL)
    try:
        found = await conn.fetchval("SELECT task_id FROM tasks WHERE ext_id=$1",
                                    sync.ext_id_of(issue))  # fmt: skip
    finally:
        await conn.close()
    return str(found) if found else None


def main() -> None:
    from agent.openbao import lease_secret

    title, body, labels = request()
    try:  # lane C: before an issue is opened that could become no task
        key = repos.key_of(f"{sync.OWNER}/{sync.REPO}")
    except repos.UnknownRepository as err:
        raise Refused(str(err)) from err
    if key and "tier:api" in labels:  # lane B: those agents work on the first one's image
        raise Refused(f"tier:api: the hosted routes serve the first repository, not {sync.REPO}")
    try:
        token = lease_secret("forgejo")
    except requests.RequestException as err:  # its development server forgets on a restart
        raise Refused(f"no token of the bot in OpenBao ({err}): make start puts it back") from err
    ids = label_ids(token, labels)
    issue = _call("POST", "/issues", token, json={"title": title, "body": body, "labels": ids})
    asyncio.run(sync.ingest(sync.fetch_swarm_ready_issues(token)))
    task_id = asyncio.run(task_of(issue))
    if task_id is None:  # the listing may trail the new issue: this one by itself
        asyncio.run(sync.ingest([issue]))
        task_id = asyncio.run(task_of(issue))
    if task_id is None:
        raise SystemExit(f"task: issue #{issue['number']} was opened but became no task: "
                         "make ingest-container tries again")  # fmt: skip
    print(f"task {task_id}")
    print(f"issue {issue['html_url']}")
    if len(body) > COMPRESS_THRESHOLD_CHARS:
        print(f"note: the text has {len(body)} characters; above {COMPRESS_THRESHOLD_CHARS} the "
              "worker reads a shortened version. Smaller tasks end better.")  # fmt: skip


if __name__ == "__main__":
    main()
