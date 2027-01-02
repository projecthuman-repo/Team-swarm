"""Forgejo issues -> tasks (the PRIMARY task entry point, runbook §11A).

Runs on a schedule (Forgejo Actions cron or host cron). Lists open issues
labeled `swarm-ready`; for each new one, inserts a tasks row PLUS an outbox
row in ONE transaction — nothing reaches JetStream except via the relay
(Hard Rule 2). Role comes from a `role:<name>` label (default `triage`);
dedupe is on ext_id (the repository and the issue number: P1), so re-runs are
idempotent. `make task` (ingest/new_task.py) opens the issue and runs one pass.
With several repositories (lane C: SWARM_REPOS) one pass reads each of them, and a
task goes to the queue of its own.

Usage:  python -m ingest.forgejo_issue_sync
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import uuid

import asyncpg
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "gen"))

from swarm.v1 import task_pb2  # noqa: E402

from agent import repos  # noqa: E402
from ingest import engine_route  # noqa: E402

log = logging.getLogger("issue-sync")

FORGEJO = os.environ.get("FORGEJO_URL", "http://forgejo:3000")
OWNER = os.environ.get("FORGEJO_OWNER", "swarm")
REPO = os.environ.get("FORGEJO_REPO", "sandbox-repo")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
DEFAULT_BUDGET = int(os.environ.get("DEFAULT_BUDGET_TOKENS", "200000"))
PAGE = 50
ROLES = {"backend", "frontend", "review", "triage"}


def fetch_swarm_ready_issues(token: str) -> list[dict]:
    """Every open issue labelled `swarm-ready`, page by page. The label is looked
    at here too: Forgejo ignores a label name the repository does not have, and
    then answers with every open issue and pull request (P1)."""
    issues, page = [], 1
    while True:
        resp = requests.get(
            f"{FORGEJO}/api/v1/repos/{OWNER}/{REPO}/issues",
            params={"labels": "swarm-ready", "state": "open", "type": "issues",
                    "limit": PAGE, "page": page},
            headers={"Authorization": f"token {token}"},
            timeout=30,
        )  # fmt: skip
        resp.raise_for_status()
        found = resp.json()
        issues += [it for it in found
                   if "swarm-ready" in labels_of(it) and not it.get("pull_request")]  # fmt: skip
        if len(found) < PAGE:
            return issues
        page += 1


def ext_id_of(issue: dict) -> str:
    """The dedupe key: issue 1 of a second repository is another issue (P1). One from
    another server brings its own (lane C: ingest/github_issues.py)."""
    return issue.get("ext_id") or f"forgejo:{OWNER}/{REPO}#{issue['number']}"


async def known(conn, issue: dict) -> bool:
    """Ingested before — or before P1, whose key was the bare `forgejo#<number>`
    and named no repository: then the title tells whether it is this issue. So it does
    where the home on another server was renamed since (lane C). A repository's name does
    not differ by case, there and here."""
    if "ext_id" in issue:
        return bool(await conn.fetchval(
            "SELECT 1 FROM tasks WHERE lower(ext_id)=lower($1) "
            "OR (lower(repo)=lower($2) AND title=$3 "
            "AND split_part(ext_id, ':', 1)=split_part($1, ':', 1) "
            "AND split_part(ext_id, '#', 2)=split_part($1, '#', 2))",
            issue["ext_id"], f"{OWNER}/{REPO}", issue["title"]))  # fmt: skip
    return bool(await conn.fetchval(
        "SELECT 1 FROM tasks WHERE lower(ext_id)=lower($1) "
        "OR (ext_id=$2 AND repo IS NULL AND title=$3)",
        ext_id_of(issue), f"forgejo#{issue['number']}", issue["title"]))  # fmt: skip


def role_of(issue: dict) -> str:
    role = next(
        (
            label["name"].split(":", 1)[1]
            for label in issue.get("labels", [])
            if label["name"].startswith("role:")
        ),
        "triage",
    )
    return role if role in ROLES else "triage"


def tier_of(issue: dict) -> str:
    """v4.1 T4.2 — a tier:<name> label routes to swarm.tasks.<role>.<tier>;
    no label keeps the backward-compatible default subject. Nor does one that is no part of
    a subject (lane C): the relay could not publish it, nor any row after it."""
    return next(
        (
            label["name"].split(":", 1)[1]
            for label in issue.get("labels", [])
            if re.fullmatch(r"tier:[\w-]+", label["name"], re.ASCII)
        ),
        "",
    )


def labels_of(issue: dict) -> list[str]:
    """Label names as stored on the task row (review R11): the worker reads
    `swarm-hard` from there when an opt-in v4.2 flag is set."""
    return [label["name"] for label in issue.get("labels", [])]


def subject_for(role: str, tier: str) -> str:
    return f"swarm.tasks.{role}.{tier}" if tier else f"swarm.tasks.{role}"


async def ingest(issues: list[dict], repo: str = "") -> int:
    """`repo` (lane C): <owner>/<name> in the swarm, whose these are. Another source than
    this Forgejo has to say it, or the work would go to the first one."""
    global OWNER, REPO
    if repo:
        OWNER, _, REPO = repo.partition("/")
    elif strange := next((it["ext_id"] for it in issues if it.get("ext_id")), ""):
        raise ValueError(f"whose is {strange}? ingest(issues, '<owner>/<name>')")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    try:
        return await _ingest(pool, issues)
    finally:
        await pool.close()


async def _ingest(pool, issues: list[dict]) -> int:
    created = 0
    from ingest.compress_util import prepare_spec

    for it in issues:
        ext_id = ext_id_of(it)
        role = role_of(it)
        tier = tier_of(it)
        if not tier:  # optional RouteLLM proposal (T4.4; off by default)
            from agent.router import propose_tier

            tier = propose_tier(it["title"])
        async with pool.acquire() as conn:
            async with conn.transaction():
                if await known(conn, it):
                    continue  # already ingested (idempotent re-run)
                tid = str(uuid.uuid4())
                # v4.1 T1.8: oversized bodies are compressed; the original
                # is offloaded to SeaweedFS and referenced via spec_ref.
                spec_text, spec_ref = prepare_spec(tid, it.get("body") or "")
                title = it["title"]
                if spec_text:
                    title = f"{title}\n\n{spec_text}"
                task = task_pb2.Task(
                    task_id=tid,
                    role=role,
                    title=title,
                    spec_ref=spec_ref,
                    branch=f"feature/{tid}",
                    budget_tokens=DEFAULT_BUDGET,
                    tier=tier,
                    engine=engine_route.of_labels(labels_of(it)),  # lane B: "" as before
                )
                repos.stamp(task, f"{OWNER}/{REPO}")  # lane C
                # R13: the message as published, for `make dlq-replay TASK=`
                inserted = await conn.execute(
                    "INSERT INTO tasks(task_id, role, status, ext_id, title, "
                    "spec_ref, branch, payload, budget_tokens, labels) "
                    "VALUES($1, $2, 'pending', $3, $4, $5, $6, $7, $8, $9) "
                    "ON CONFLICT (ext_id) DO NOTHING",
                    uuid.UUID(tid),
                    role,
                    ext_id,
                    it["title"],
                    spec_ref or None,
                    f"feature/{tid}",
                    task.SerializeToString(),
                    DEFAULT_BUDGET,
                    labels_of(it),
                )
                if inserted == "INSERT 0 0":
                    continue  # another pass, at this moment, was first
                await conn.execute("UPDATE tasks SET repo=$2 WHERE task_id=$1",
                                   uuid.UUID(tid), f"{OWNER}/{REPO}")  # fmt: skip
                if task.engine:  # lane B: waits for its engine lane (docs/HOSTED_ENGINES.md)
                    await conn.execute("UPDATE tasks SET engine=$2 WHERE task_id=$1",
                                       uuid.UUID(tid), task.engine)  # fmt: skip
                await conn.execute(
                    "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                    # lane C: its repository's own; lane B: an engine lane's
                    engine_route.routed(repos.subject(role, tier, task.queue), task),
                    tid,
                    task.SerializeToString(),
                )
                created += 1
                log.info(
                    "ingested %s as %s task %s (tier=%s)", ext_id, role, tid, tier or "default"
                )
    return created


def main() -> None:
    logging.basicConfig(level="INFO", format="%(name)s %(levelname)s %(message)s")
    from agent.openbao import lease_secret

    global OWNER, REPO
    token = lease_secret("forgejo")
    seen = created = 0
    failed = []
    for repo in repos.served() or [f"{OWNER}/{REPO}"]:  # lane C: each one served
        OWNER, _, REPO = repo.partition("/")
        try:
            issues = fetch_swarm_ready_issues(token)
        except requests.RequestException as err:  # the others are read all the same
            log.error("the issues of %s could not be read: %s", repo, err)
            failed.append(repo)
            continue
        seen += len(issues)
        created += asyncio.run(ingest(issues))
    log.info("sync complete: %d issue(s) seen, %d task(s) created", seen, created)
    if failed:
        raise SystemExit(f"issue-sync: not read: {', '.join(failed)}")


if __name__ == "__main__":
    main()
