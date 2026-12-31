"""A task that goes back to the queue as it was: what it needs is not there now, and the task
is not at fault. The worker's settle step (agent/agent_worker.py) calls `put_back`.

Used by the engine lanes (agent/hosted/flow.py: a rate limit, a sign-in that ran out) and by
an agent whose model server is away (agent/model_there.py).
"""

from __future__ import annotations

import logging
import uuid

from agent import delivery, repos
from agent.budget import client
from ingest import engine_route

log = logging.getLogger("put-back")


def storable(text: str) -> str:
    """What a program or an engine said, as a row of the database can hold it. A text it
    refuses would leave the task without an end."""
    return text.encode(errors="replace").decode().replace("\0", "")


async def queue_again(conn, task, payload: bytes) -> None:
    """A new message for a task that waits, by way of the outbox, where it was."""
    await conn.execute(
        "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
        engine_route.routed(repos.subject_of(task), task),
        f"again-{task.task_id}-{uuid.uuid4().hex[:8]}", payload)  # fmt: skip


class PutBack(Exception):
    def __init__(self, why: str) -> None:
        super().__init__(storable(why))

    async def put_back(self, pool, m, task, heartbeat) -> str:
        """The row back to `pending` and a new message for it, in one transaction, while
        this worker holds it; the old message goes. So a task that waits for days uses up
        neither its deliveries nor its attempts."""
        from agent import agent_worker

        async with pool.acquire() as conn, conn.transaction():
            mine = await conn.fetchval(
                "UPDATE tasks SET status='pending', claimed_by=NULL, heartbeat_at=NULL, "
                "last_error=$3, updated_at=now() WHERE task_id=$1 AND status='claimed' "
                "AND claimed_by=$2 RETURNING 1",
                uuid.UUID(task.task_id), agent_worker.WORKER_ID, str(self)[-1500:])  # fmt: skip
            if mine is None:
                raise delivery.ClaimLost(f"task {task.task_id}: taken over before it was put back")
            await queue_again(conn, task, m.data)  # as it came: retrieval may have added text
        if heartbeat is not None:
            await heartbeat.stop()
        await m.ack()
        try:  # this delivery was no attempt at the task (agent.budget.CircuitBreaker)
            await client().decr(f"attempts:{task.task_id}")
        except Exception as err:  # noqa: BLE001 - one attempt more on the count
            log.warning("task %s: its attempt still counts: %s", task.task_id, err)
        log.warning("task %s given back: %s", task.task_id, self)
        await agent_worker.trace("given-back", task.task_id, agent_worker.ROLE, detail=str(self))
        return "given-back"
