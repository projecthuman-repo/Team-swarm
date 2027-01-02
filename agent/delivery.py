"""A task's JetStream message, from the claim to the outcome (review R12).

JetStream redelivers a message whose ack wait passes without an
acknowledgement. A task runs for minutes, so every consumer that works on
one (agent_worker, escalation_worker, orchestrator_langgraph):

  - claims it by one compare-and-set statement (Hard Rule 3) that also wins
    a `claimed` row whose holder stopped beating (`claim`);
  - beats while it works (`Heartbeat`): `tasks.heartbeat_at = now()`, then
    the message's in-progress acknowledgement (+WPI), then the extension of
    its Valkey lock — every TASK_HEARTBEAT_S;
  - on a lost claim, acks only what is safe to delete (`on_lost_claim`): on
    a work-queue stream an ack removes the message;
  - retries on the ladder by delivery count (`retry_delay`), the consumer
    having no server-side backoff (scripts/bootstrap_jetstream.sh).

Settings, all in seconds:
  TASK_HEARTBEAT_S     20      interval between beats
  TASK_ACK_WAIT_S      90      the consumers' ack wait (bootstrap) — also the
                               delay of a nak that leaves a live holder alone
  TASK_CLAIM_STALE_S   = ack wait   a heartbeat this old lets a claim be taken over
  TASK_RETRY_LADDER_S  1,5,60,300,600   nak delay for delivery 1, 2, 3, ...
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from dataclasses import dataclass

log = logging.getLogger("delivery")


def _seconds(name: str, default: float) -> float:
    return float(os.environ.get(name) or default)


TASK_HEARTBEAT_S = _seconds("TASK_HEARTBEAT_S", 20)
TASK_ACK_WAIT_S = _seconds("TASK_ACK_WAIT_S", 90)
TASK_CLAIM_STALE_S = _seconds("TASK_CLAIM_STALE_S", TASK_ACK_WAIT_S)
MAX_DELIVER = 5  # the consumers' max_deliver (scripts/bootstrap_jetstream.sh)
TASK_RETRY_LADDER_S = [
    float(step) for step in os.environ.get("TASK_RETRY_LADDER_S", "1,5,60,300,600").split(",")
]


def info(m) -> tuple[int | None, int]:
    """(stream sequence, delivery count) of a message; (None, 1) when it
    carries no JetStream metadata (a test double, a core NATS message)."""
    try:
        meta = m.metadata
        return int(meta.sequence.stream), int(meta.num_delivered)
    except Exception:  # noqa: BLE001 - no reply subject, or no metadata at all
        return None, 1


def retry_delay(num_delivered: int) -> float:
    """The nak delay for a transient failure of this delivery: 1 s after the
    first, 5 s after the second, ... the last step after any later one."""
    index = min(max(num_delivered, 1), len(TASK_RETRY_LADDER_S)) - 1
    return TASK_RETRY_LADDER_S[index]


class ClaimLost(Exception):
    """Review R20: this worker no longer holds the task's claim — another worker
    took it over. Its outcome is not written and its message is left alone."""


async def lost_to(pool, task_id: str, worker_id: str) -> str | None:
    """Who holds the task instead of `worker_id` — None while this worker
    still holds it or finished it itself (its own done/failed/escalated or
    retry reset). Another holder, or no row at all, is a lost claim."""
    row = await pool.fetchrow(
        "SELECT status, claimed_by FROM tasks WHERE task_id = $1", uuid.UUID(task_id)
    )
    if row is None:
        return "(no row)"
    if row["claimed_by"] is not None and row["claimed_by"] != worker_id:
        return row["claimed_by"]
    return None


async def holder_instead(pool, task_id: str, worker_id: str) -> str | None:
    """After a statement guarded by this worker's claim changed no row: who has
    the task instead. None only while the row still names this worker — its
    own outcome is there. A row nobody holds was taken over and let go by its
    new holder (R22): lost too, unlike `lost_to`, which a beat racing this
    worker's own retry reset must read as not lost."""
    row = await pool.fetchrow(
        "SELECT status, claimed_by FROM tasks WHERE task_id = $1", uuid.UUID(task_id)
    )
    if row is None:
        return "(no row)"
    if row["claimed_by"] == worker_id:
        return None
    return row["claimed_by"] or f"(nobody: {row['status']})"


@dataclass
class Claim:
    won: bool
    previous_owner: str | None = None  # set on a takeover

    @property
    def took_over(self) -> bool:
        return self.won and self.previous_owner is not None


_CLAIM_SQL = """
UPDATE tasks t
SET status = 'claimed', claimed_by = $2, claim_seq = $3,
    heartbeat_at = now(), updated_at = now(),
    attempt = t.attempt + CASE WHEN t.status = 'claimed' THEN 1 ELSE 0 END
FROM tasks prev
WHERE t.task_id = $1 AND prev.task_id = t.task_id
  AND (t.status = $4
       OR (t.status = 'claimed'
           AND COALESCE(t.heartbeat_at, t.updated_at) <= now() - make_interval(secs => $5)
           {extra}))
RETURNING prev.status AS prev_status, prev.claimed_by AS prev_owner
"""


async def claim(
    pool,
    task_id: str,
    worker_id: str,
    seq: int | None,
    claimable: str = "pending",
    extra: str = "",
) -> Claim:
    """One compare-and-set statement: wins a row in status `claimable`, or a
    `claimed` row whose heartbeat (else updated_at) is TASK_CLAIM_STALE_S
    old. A takeover adds an attempt; the claim stores the stream sequence.
    `extra` narrows the takeover (the escalation lane: escalated tasks only)."""
    row = await pool.fetchrow(
        _CLAIM_SQL.format(extra=extra),
        uuid.UUID(task_id),
        worker_id,
        seq,
        claimable,
        TASK_CLAIM_STALE_S,
    )
    if row is None:
        return Claim(False)
    if row["prev_status"] == "claimed":
        return Claim(True, row["prev_owner"] or "(unknown)")
    return Claim(True)


async def on_lost_claim(pool, m, task_id: str, seq: int | None, finished: set[str]) -> str:
    """The ack or nak for a message whose claim was lost. Never deletes the
    message of a task a live worker holds.

      row in `finished`                           ack  (a duplicate)
      `claimed`, heartbeat fresh, other sequence  ack  (a duplicate message;
                                                        the holder's own is intact)
      `claimed`, heartbeat fresh, same sequence   nak, one ack wait (the holder
                                                        is alive; this is its message)
      anything else — the row became claimable,   nak, one second (claim again)
      or went stale, since our claim
    Returns what was done, for the caller's log and the tests.
    """
    row = await pool.fetchrow(
        "SELECT status, claim_seq, "
        "COALESCE(heartbeat_at, updated_at) > now() - make_interval(secs => $2) AS fresh "
        "FROM tasks WHERE task_id = $1",
        uuid.UUID(task_id),
        TASK_CLAIM_STALE_S,
    )
    if row is None:
        log.error("task %s: no task row; dropping the message", task_id)
        await m.ack()
        return "ack:no-row"
    if row["status"] in finished:
        await m.ack()
        return "ack:finished"
    if row["status"] == "claimed" and row["fresh"]:
        held = row["claim_seq"]
        if seq is not None and held is not None and held != seq:
            await m.ack()
            return "ack:duplicate-message"
        await m.nak(delay=TASK_ACK_WAIT_S)
        return "nak:holder-alive"
    await m.nak(delay=1)
    return "nak:claim-again"


class Heartbeat:
    """Beats for one claimed task until stopped.

    Each beat: the row's heartbeat (only while this worker holds the claim),
    then the message's in-progress acknowledgement, then the Valkey lock's
    extension. The database comes first so that the ack wait, restarted by
    the +WPI, never outlasts the staleness the next claimer measures. A beat
    that fails is logged and the next one tried; the work goes on.
    """

    def __init__(self, pool, m, task_id: str, worker_id: str, interval: float | None = None):
        self.pool = pool
        self.m = m
        self.task_id = task_id
        self.worker_id = worker_id
        self.interval = TASK_HEARTBEAT_S if interval is None else interval
        self.lock = None
        self.beats = 0
        self._task: asyncio.Task | None = None
        # R20: set when a beat finds another worker holds the claim; then
        # on_lost (the consumer's "cancel the step") is called once, and the
        # heartbeat stops: no +WPI, no lock extension, no row update after.
        self.lost_to: str | None = None
        self._on_lost = None

    @property
    def lost(self) -> bool:
        return self.lost_to is not None

    @property
    def on_lost(self):
        return self._on_lost

    @on_lost.setter
    def on_lost(self, callback) -> None:
        """R22: a callback set after a beat already found the claim lost (the
        loss came while the claim's traces or the HIL approval ran) is called
        at once — the step it cancels never runs unwatched."""
        self._on_lost = callback
        if callback is not None and self.lost:
            callback()

    def hold(self, lock) -> None:
        """Extend this Valkey lock with every beat (agent.budget.valkey_lock)."""
        self.lock = lock

    async def _progress(self) -> None:
        try:
            await self.m.in_progress()
        except Exception as err:  # noqa: BLE001 - a double without +WPI, a closed connection
            log.debug("task %s: in-progress ack not sent: %s", self.task_id, err)

    async def beat(self) -> None:
        if self.lost:
            return
        held = await self.pool.execute(
            "UPDATE tasks SET heartbeat_at = now() "
            "WHERE task_id = $1 AND status = 'claimed' AND claimed_by = $2",
            uuid.UUID(self.task_id),
            self.worker_id,
        )
        if held == "UPDATE 0":
            holder = await lost_to(self.pool, self.task_id, self.worker_id)
            if holder is not None:
                self.lost_to = holder
                log.error("task %s: claim lost to %s; stopping", self.task_id, holder)
                if self.on_lost is not None:
                    self.on_lost()
                return
        await self._progress()
        if self.lock is not None and not await self.lock.extend():
            log.error("task %s: the task lock expired or changed owner", self.task_id)
        self.beats += 1

    async def _loop(self) -> None:
        while not self.lost:
            await asyncio.sleep(self.interval)
            try:
                await self.beat()
            except Exception as err:  # noqa: BLE001 - keep beating; the work goes on
                log.warning("task %s: heartbeat failed: %s", self.task_id, err)

    async def start(self) -> Heartbeat:
        # The claim set heartbeat_at; restart the ack wait now, after it.
        await self._progress()
        self._task = asyncio.create_task(self._loop())
        return self

    async def stop(self) -> None:
        if self._task is None:
            return
        beating, self._task = self._task, None
        me = asyncio.current_task()
        before = me.cancelling() if me else 0
        beating.cancel()
        try:
            await beating
        except asyncio.CancelledError:
            if me and me.cancelling() > before:  # not the beat's: the worker's own, a shutdown
                raise

    async def __aenter__(self) -> Heartbeat:
        return await self.start()

    async def __aexit__(self, *exc) -> None:
        await self.stop()
