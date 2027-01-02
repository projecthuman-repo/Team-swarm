"""Morning triage: every failed task -> one `needs-human` issue (runbook §17,
Stage 4 requirement; review R13).

One pass does two things:

  1. drains SWARM_DLQ — the MAX_DELIVERIES advisories of tasks that failed
     transiently five times: each resolves to its task (the message in
     SWARM_TASKS by sequence, else the row whose claim was made from that
     sequence), whose row becomes `failed` with the reason
     `max-deliveries after <n>` unless it already has one (a `done` row is
     left as it is);
  2. opens one Forgejo issue, labelled `needs-human`, for every task with
     status `failed` and no `triaged_at` — whichever path failed it: the
     advisory above, or a worker that ended it with term() (poison, the
     snowball breaker, the review step, the escalation lane). A terminated
     message leaves the work queue and never reaches SWARM_DLQ; its reason
     is on the row (`failure_reason`). The issue carries the task id, title,
     role, reason, repair cycles, branch and whether it was escalated;
     `triaged_at` and `triage_issue` are set with it. Without a Forgejo
     token nothing is marked triaged: the rows wait for the next pass.

A person then re-scopes the rule/guardrail/skill (teacher, not doer). Any
task failing for a non-transient reason is a pause-autonomy signal.

Usage:  python scripts/dlq_triage.py                      # one pass, exit
        python scripts/dlq_triage.py --watch              # keep consuming
        python scripts/dlq_triage.py --replay <stream_seq> # re-inject a fixed
            task from the MAX_DELIVERIES advisory's sequence (v4.1 T5.1):
            resets it to pending and writes a fresh outbox row — the relay
            republishes it (Hard Rule 2 preserved).
        python scripts/dlq_triage.py --replay-task <task_id> # the same, by
            task id, from the payload stored at ingest (R13) — for any
            failed task, terminated or not.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import uuid

import asyncpg
import nats
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.api import ConsumerConfig

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "gen"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from swarm.v1 import task_pb2  # noqa: E402

from agent import repos  # noqa: E402
from agent.packs.release import gone_on  # noqa: E402
from ingest import engine_route  # noqa: E402

log = logging.getLogger("dlq-triage")

NATS_URL = os.environ.get("NATS_URL", "nats://localhost:4222")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
FORGEJO = os.environ.get("FORGEJO_URL", "http://localhost:3000")
OWNER = os.environ.get("FORGEJO_OWNER", "swarm")
REPO = os.environ.get("FORGEJO_REPO", "sandbox-repo")


def open_forgejo_issue(token: str, task: task_pb2.Task, deliveries: int) -> int:
    """A needs-human issue for a task that exhausted its deliveries (kept for
    callers of the v4.1 helper; the triage pass uses issue_body)."""
    from agent.forgejo_issues import open_needs_human_issue

    return open_needs_human_issue(
        token,
        f"[DLQ] task {task.task_id}: {task.title}",
        f"Task `{task.task_id}` (role `{task.role}`) exhausted {deliveries} deliveries "
        "and reached SWARM_DLQ.\n\n" + ADVICE,
    )


ADVICE = (
    "Per the autonomy rules: fix the rule/guardrail/skill that let this happen — "
    "not the code. Pause overnight runs if the cause is non-transient."
)


async def record_max_deliveries(pool, task_id: str, deliveries: int = 0) -> bool:
    """The advisory's task is `failed`, with the reason `max-deliveries after
    <n>` when it has none yet — unless it is already `done` (review R12: a
    task that finished while its message ran out of deliveries keeps its
    outcome). True when the row was changed."""
    result = await pool.execute(
        "UPDATE tasks SET status='failed', updated_at=now(), "
        "failure_reason=COALESCE(failure_reason, $2) "
        "WHERE task_id=$1 AND status <> 'done'",
        uuid.UUID(task_id),
        f"max-deliveries after {deliveries}",
    )
    return result != "UPDATE 0"


async def advisory_task_id(pool, js, stream_seq: int) -> str | None:
    """The task an advisory is about: its message in SWARM_TASKS, or — once
    that is gone (max age 24 h) — the row whose claim was made from it."""
    try:
        raw = await js.get_msg("SWARM_TASKS", stream_seq)
        return task_pb2.Task.FromString(raw.data).task_id
    except Exception as err:  # noqa: BLE001 - the message expired or was removed
        log.warning("SWARM_TASKS seq %s not readable (%s); looking it up by claim", stream_seq, err)
    task_id = await pool.fetchval("SELECT task_id FROM tasks WHERE claim_seq=$1", stream_seq)
    return str(task_id) if task_id else None


def issue_body(row) -> tuple[str, str]:
    """(title, body) of the triage issue for one failed task row."""
    escalated = "yes" if row["escalated_at"] else "no"
    first_line = ((row["title"] or "").strip().splitlines() or ["(untitled)"])[0][:120]
    title = f"[failed] task {row['task_id']}: {first_line}"
    body = (
        f"Task `{row['task_id']}` ended `failed`.\n\n"
        f"- title: {(row['title'] or '')[:500]}\n"
        f"- role: `{row['role']}`\n"
        f"- reason: {row['failure_reason'] or '(none recorded)'}\n"
        f"- repair cycles: {row['repair_cycles']}\n"
        f"- branch: `{row['branch'] or ''}`\n"
        f"- escalated: {escalated}\n\n"
        f"Replay once fixed: `make dlq-replay TASK={row['task_id']}`.\n\n" + ADVICE
    )
    return title, body


def issue_at(repo: str | None, token: str, title: str, body: str) -> int:
    """Lane C: opened in `repo`, "owner/name". One that Forgejo does not have, or does not
    show the bot, keeps no other task waiting: the issue goes where all of them went before
    there were several, and says whose it is."""
    import requests

    from agent.forgejo_issues import open_needs_human_issue

    try:
        return open_needs_human_issue(token, title, body, repo)
    except requests.HTTPError as err:
        if not repo or err.response is None or err.response.status_code not in (403, 404):
            raise
        log.warning("%s takes no issue (%s)", repo, err)
        body += f"\n\nThe task was for `{repo}`, which is not in Forgejo any more."
        return open_needs_human_issue(token, title, body)


async def triage_failed(pool, token: str | None, open_issue=None) -> int:
    """One needs-human issue per failed, untriaged task; returns how many.

    Each row is locked (FOR UPDATE SKIP LOCKED) while its issue is opened and
    marked in the same transaction, so two passes at once never open two
    issues for one task, and a row is marked triaged only with its issue.
    """
    if not token:
        waiting = await pool.fetchval(
            "SELECT count(*) FROM tasks WHERE status='failed' AND triaged_at IS NULL"
        )
        log.warning("no Forgejo token: %d failed task(s) left untriaged for the next pass", waiting)
        return 0
    opened = 0
    while True:
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT task_id, title, role, failure_reason, repair_cycles, branch, "
                    "escalated_at, repo FROM tasks WHERE status='failed' AND triaged_at IS NULL "
                    "ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED"
                )
                if row is None:
                    return opened
                title, body = issue_body(row)
                if open_issue is not None:
                    number = await asyncio.to_thread(open_issue, token, title, body)
                else:  # lane C: in the task's own repository
                    number = await asyncio.to_thread(issue_at, row["repo"], token, title, body)
                await conn.execute(
                    "UPDATE tasks SET triaged_at=now(), triage_issue=$2 WHERE task_id=$1",
                    row["task_id"],
                    number,
                )
        opened += 1
        log.warning("task %s -> needs-human issue #%s", row["task_id"], number)


async def drain_dlq(pool, js, watch: bool) -> int:
    """Step 1: every MAX_DELIVERIES advisory in SWARM_DLQ -> a failed row."""
    sub = await js.pull_subscribe(
        "",
        durable="dlq-triage",
        stream="SWARM_DLQ",
        config=ConsumerConfig(durable_name="dlq-triage"),
    )
    seen = 0
    while True:
        try:
            msgs = await sub.fetch(10, timeout=5)
        except NatsTimeoutError:
            if watch:
                return seen  # the caller triages, then drains again
            log.info("DLQ drained")
            return seen
        for m in msgs:
            advisory = json.loads(m.data)
            seq = advisory.get("stream_seq")
            deliveries = advisory.get("deliveries", 0)
            task_id = await advisory_task_id(pool, js, seq)
            if task_id is None:
                log.error("DLQ advisory for SWARM_TASKS seq %s: no task found; dropped", seq)
            else:
                log.warning("DLQ task %s after %d deliveries", task_id, deliveries)
                await record_max_deliveries(pool, task_id, deliveries)
            await m.ack()
            seen += 1


async def triage(watch: bool) -> None:
    from agent.openbao import lease_secret

    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()
    try:
        token = lease_secret("forgejo")
    except Exception as err:  # still record failures without Forgejo
        log.warning("no Forgejo token available (%s); issues will be skipped", err)
        token = None

    while True:
        await drain_dlq(pool, js, watch)
        opened = await triage_failed(pool, token)
        log.info("triage: %d needs-human issue(s) opened", opened)
        if not watch:
            break
    await nc.drain()


def replay_subject(subject: str, role: str) -> str:
    """Where a replayed task is re-injected: its own subject, except that a
    message from the escalation lane's subject goes back to the task's role.
    The lane claims only tasks in status `escalated`, and a task is escalated
    at most once (review R11) — a replay is a normal attempt.
    """
    return repos.back_to_role(subject, role)  # lane C: each repository has such a lane


async def replay(stream_seq: int) -> None:
    """v4.1 T5.1 — DLQ replay drill: re-inject a fixed task by sequence."""
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()
    raw = await js.get_msg("SWARM_TASKS", stream_seq)
    task = task_pb2.Task.FromString(raw.data)
    task.attempt += 1
    async with pool.acquire() as conn:
        async with conn.transaction():
            # lane B: a prompt of a pack; `make pack-continue` waits for this row, or this for it
            await conn.execute("SELECT 1 FROM tasks WHERE task_id=$1 FOR UPDATE",
                               uuid.UUID(task.task_id))  # fmt: skip
            moved = ""  # lane C: its repository may have changed places, or left, since
            noted = await conn.fetchval("SELECT repo FROM tasks WHERE task_id=$1",
                                        uuid.UUID(task.task_id))  # fmt: skip
            try:
                if repos.again(task, noted).repo and os.environ.get("SWARM_REPOS"):
                    # lane B: an engine lane's task stays there
                    moved = engine_route.routed(repos.subject_of(task), task)
            except repos.UnknownRepository as err:
                raise ReplayRefused(f"seq {stream_seq}: {err}") from err
            if why := await gone_on(conn, task):
                raise ReplayRefused(why)
            # R17: as a replay by id — the reason and the triage mark are
            # cleared, so a replayed task that fails again is triaged again
            await conn.execute(
                "UPDATE tasks SET status='pending', claimed_by=NULL, heartbeat_at=NULL, "
                "attempt=attempt+1, failure_reason=NULL, triaged_at=NULL, updated_at=now() "
                "WHERE task_id=$1",
                uuid.UUID(task.task_id),
            )
            await engine_route.counts_anew(conn, task.task_id)  # lane B: a hosted engine's task
            await conn.execute(
                "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                moved or replay_subject(raw.subject, task.role),
                f"replay-{stream_seq}-{uuid.uuid4().hex[:8]}",  # fresh dedupe key
                task.SerializeToString(),
            )
    log.info("replayed task %s (seq %d) via the outbox", task.task_id, stream_seq)
    await nc.drain()
    await pool.close()


class ReplayRefused(Exception):
    """The task cannot be replayed by id; the message says why."""


async def replay_task_by_id(pool, task_id: str) -> str:
    """R13 — re-inject a failed task from the payload stored at ingest: the row
    back to `pending` (reason and triage cleared), one fresh outbox row on the
    role's subject (its tier's, when the task has one). Returns the subject."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT status, role, payload, repo FROM tasks WHERE task_id=$1 FOR UPDATE",
                uuid.UUID(task_id),
            )
            if row is None:
                raise ReplayRefused(f"task {task_id}: no such task")
            if row["status"] != "failed":
                raise ReplayRefused(f"task {task_id} is `{row['status']}`, not `failed`")
            if row["payload"] is None:
                raise ReplayRefused(
                    f"task {task_id} was ingested before migration 013 and has no stored "
                    "payload: re-inject it from its source (the Forgejo issue, or "
                    "scripts/inject_task.py)"
                )
            task = task_pb2.Task.FromString(row["payload"])
            if why := await gone_on(conn, task):  # lane B: a prompt of a pack
                raise ReplayRefused(why)
            task.attempt += 1
            role = task.role or row["role"]
            try:  # lane C: the queue its repository has today
                subject = repos.subject(role, task.tier, repos.again(task, row["repo"]).queue)
            except repos.UnknownRepository as err:
                raise ReplayRefused(f"task {task_id}: {err}") from err
            subject = engine_route.routed(subject, task)  # lane B: stays with its engine lane
            await conn.execute(
                "UPDATE tasks SET status='pending', claimed_by=NULL, heartbeat_at=NULL, "
                "attempt=attempt+1, failure_reason=NULL, triaged_at=NULL, updated_at=now() "
                "WHERE task_id=$1",
                uuid.UUID(task_id),
            )
            await engine_route.counts_anew(conn, task_id)  # lane B: a hosted engine's task
            await conn.execute(
                "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                subject,
                f"replay-{task_id}-{uuid.uuid4().hex[:8]}",  # fresh dedupe key
                task.SerializeToString(),
            )
    return subject


async def replay_task(task_id: str) -> int:
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    try:
        subject = await replay_task_by_id(pool, task_id)
    except ReplayRefused as err:
        log.error("replay refused: %s", err)
        return 1
    finally:
        await pool.close()
    log.info("replayed task %s on %s via the outbox", task_id, subject)
    return 0


def main() -> None:
    logging.basicConfig(level="INFO", format="%(name)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--watch", action="store_true", help="keep consuming")
    p.add_argument(
        "--replay",
        type=int,
        metavar="STREAM_SEQ",
        help="re-inject a fixed task from SWARM_TASKS by sequence",
    )
    p.add_argument(
        "--replay-task",
        metavar="TASK_ID",
        help="re-inject a failed task by id, from its stored payload",
    )
    args = p.parse_args()
    if args.replay_task:
        sys.exit(asyncio.run(replay_task(args.replay_task)))
    if args.replay:
        try:
            asyncio.run(replay(args.replay))
        except ReplayRefused as err:  # lane B: its prompt has gone on
            log.error("replay refused: %s", err)
            sys.exit(1)
    else:
        asyncio.run(triage(args.watch))


if __name__ == "__main__":
    main()
