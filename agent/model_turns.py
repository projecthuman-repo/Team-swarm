"""One engine run at a time on a model server that answers one request at a time
(product round P1; MODEL_TURNS, default 0 = off, as before).

Four roles share one Ollama. Without turns their engines all start, their
requests wait inside the server, and TASK_TIMEOUT_S runs out for a task that was
only queueing. With MODEL_TURNS=<n>, at most n engine runs of the whole swarm go
on at once, first come first served:

  - an engine starts, and its time limit with it, when its turn comes;
  - the time a task spent waiting does not count towards MAX_TASK_WALL_S, which
    then limits the time worked on it, not its age (agent.budget.CircuitBreaker);
  - the last delivery that fails ends the task as failed, with the reason,
    instead of leaving it `pending` until `make dlq` (agent_worker.retry).

The queue is a Valkey list of tickets; each waiting or running worker keeps its
ticket alive, and a ticket nobody keeps alive is dropped by the next in line. After
Valkey lost the list, or the machine slept, whoever is at work comes back to the front
before anybody else moves up.
`make start` sets MODEL_TURNS=1 for the model server it starts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from agent import budget

log = logging.getLogger("model-turns")

QUEUE = "model-turns"
ALIVE_S = 60  # a ticket without its worker is dropped after this long
GRACE_S = ALIVE_S / 2  # time for a holder to show itself again: two of its beats
POLL_S = 2.0
WORKED_TTL_S = 30 * 24 * 3600

# seconds this process's tasks spent waiting for a turn, by task
_waited: dict[str, float] = {}


def turns() -> int:
    return int(os.environ.get("MODEL_TURNS") or 0)


def _alive(ticket: str) -> str:
    return f"{QUEUE}:alive:{ticket}"


async def _drop_the_dead(db, silent: dict[str, float]) -> None:
    """`silent`: when this waiter first found a ticket without a sign of life."""
    now = time.monotonic()
    for ticket in await db.lrange(QUEUE, 0, -1):
        ticket = ticket.decode()
        if await db.exists(_alive(ticket)):
            silent.pop(ticket, None)
        elif now - silent.setdefault(ticket, now) >= GRACE_S:
            await db.lrem(QUEUE, 1, ticket)
            log.warning("dropped the turn of %s: its worker is gone", ticket)


async def _keep_alive(db, ticket: str, held: asyncio.Event) -> None:
    while True:
        await asyncio.sleep(ALIVE_S / 4)
        try:
            await db.set(_alive(ticket), 1, ex=ALIVE_S)
            if held.is_set() and ticket.encode() not in await db.lrange(QUEUE, 0, -1):
                await db.lpush(QUEUE, ticket)  # at work, and lost from the list
        except Exception as err:  # noqa: BLE001 - tried again; the run goes on
            log.warning("turn %s: not kept alive: %s", ticket, err)


@asynccontextmanager
async def turn(task_id: str, waiting=lambda: None):
    """Wait for this task's turn, hold it, give it up. No-op with MODEL_TURNS=0.
    `waiting` is called at every look at the queue."""
    slots = turns()
    if slots <= 0:
        yield
        return
    db = budget.client()
    ticket = f"{task_id}:{uuid.uuid4().hex[:8]}"
    # alive before it is in the queue: nobody drops it as dead
    await db.set(_alive(ticket), 1, ex=ALIVE_S)
    held = asyncio.Event()
    keeper = asyncio.create_task(_keep_alive(db, ticket, held))
    try:
        start = time.monotonic()
        await db.rpush(QUEUE, ticket)
        said, silent = False, {}
        while ticket.encode() not in await db.lrange(QUEUE, 0, slots - 1):
            if not said:
                log.info("task %s waits for its turn at the model", task_id)
                said = True
            await _drop_the_dead(db, silent)
            waiting()
            if ticket.encode() not in await db.lrange(QUEUE, 0, -1):
                # Valkey was restarted: queue again, behind whoever is at work
                await asyncio.sleep(GRACE_S)
                await db.rpush(QUEUE, ticket)
            await asyncio.sleep(POLL_S)
        held.set()
        _waited[task_id] = _waited.get(task_id, 0.0) + time.monotonic() - start
        yield
    finally:
        keeper.cancel()
        try:
            await db.lrem(QUEUE, 1, ticket)
            await db.delete(_alive(ticket))
        except Exception as err:  # noqa: BLE001 - never the loss of a finished run
            log.warning("turn %s: not given up, it expires: %s", ticket, err)


async def worked(task_id: str) -> float:
    """Seconds worked on the task by all its attempts so far, without its waits."""
    return float(await budget.client().get(f"worked:{task_id}") or 0)


async def add_worked(task_id: str, elapsed: float) -> None:
    seconds = max(0.0, elapsed - _waited.pop(task_id, 0.0))
    db = budget.client()
    await db.incrbyfloat(f"worked:{task_id}", seconds)
    await db.expire(f"worked:{task_id}", WORKED_TTL_S)
