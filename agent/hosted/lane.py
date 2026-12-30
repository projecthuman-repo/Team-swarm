"""An engine lane: `make engine-lane ENGINE=claude|codex` (scripts/engine_lane.sh).

Runs on the machine whose owner turned the engine on, never in a container of the swarm.
It is an agent worker on its own consumer, engine-<name>: the claim, the heartbeat, the
retries, a lost claim, the pull request and every column of the task's row are
agent/agent_worker.py's, and only the engine step is its own (flow.py).

Before it takes anything it looks at all a task will need and says what is missing. When
the engine cannot work (a rate limit, no network, a sign-in that ran out) the task goes
back as it was, `make status` shows why, and the lane waits before it takes the next.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import logging
import os
import signal
import sys
import time
import uuid

import asyncpg
import nats
import requests
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.errors import NotFoundError

from agent import agent_worker, delivery, repos, sandbox, sealed_gate
from agent.agent_worker import task_pb2
from agent.hosted import crossreview, engines, flow, ledger, prices, probe, session, settings
from agent.hosted.errors import NoMoney, Refused, Trouble
from agent.hosted.status import STALE_S
from agent.openbao import lease_secret
from ingest import engine_route

log = logging.getLogger("engine-lane")

STREAM = "SWARM_TASKS"
WAITS_S = (60, 300, 900, 1800)  # after trouble, longer each time until a task goes through
LOOK_AGAIN_S = 3600  # for tasks whose message is gone
# not claimed, or by a worker that beats no more: the one the next claim takes over.
# $3: only this task; $4: the repository this lane works for, $5: it is the first one, whose
# the tasks without a note of a repository are
_WAITING = """
SELECT task_id, payload FROM tasks
WHERE engine = $1 AND payload IS NOT NULL AND ($3::uuid IS NULL OR task_id = $3)
  AND ($4::text = '' OR lower(repo) = lower($4) OR (repo IS NULL AND $5::bool))
  AND (status = 'pending' OR (status = 'claimed'
       AND COALESCE(heartbeat_at, updated_at) <= now() - make_interval(secs => $2)))
ORDER BY created_at
"""


async def check(engine: str) -> list[str]:
    """Everything a task needs, looked at before one is taken. -> what to say at the start;
    Refused or Trouble with what to do."""
    engines.turned_on(engine)
    settings.allowance(), settings.read_paths()
    program, paid = await asyncio.to_thread(engines.usable, engine)
    if settings.auth(engine) == settings.KEY:
        if engines.adapter(engine).PRICED:
            prices.of(settings.model(engine))
        await asyncio.to_thread(session.lease_key, engine)
    said = [f"{engines.adapter(engine).TITLE} at {program}, {paid}"]
    if await probe.held(engine, program, write=True):
        said.append("its sandbox holds here: tried with the settings a task gets")
    else:
        said.append("HOSTED_SANDBOX=off: NOTHING HOLDS THE ENGINE IN THE CLONE; its commands "
                    "may read, change and send away whatever you can")  # fmt: skip
    said.append(await _reviewer(engine))
    said.append(await _gate())
    try:
        if not await asyncio.to_thread(lease_secret, "forgejo"):
            raise KeyError("token")
    except (requests.RequestException, KeyError, TypeError) as err:
        raise Refused(
            f"OpenBao gave no Forgejo token ({type(err).__name__}): is the stack up (make "
            "start)? Its development server forgets every secret when it restarts; make start "
            "stores this one again"
        ) from None
    return said


async def _reviewer(engine: str) -> str:
    """The other engine is a second look, not a condition: without it the lane works —
    unless CODEX_REVIEW_REQUIRED=1 makes it one."""
    other = crossreview.other(engine)
    if not other:
        return "no other engine is turned on: none reviews what this one writes"
    try:
        await probe.held(other, await session.ready(other), write=False)
    except (Refused, Trouble) as err:
        why = f"{other} is turned on and cannot review what this one writes: {err}"
        if crossreview.required():
            raise Refused(f"CODEX_REVIEW_REQUIRED=1, but {why}") from err
        return why
    return f"{other} reviews what this one writes"


async def _gate() -> str:
    try:
        if sealed_gate.mode() == "container":
            why = await sealed_gate.ready(sandbox._run)
            if why:
                raise sealed_gate.GateUnavailable(why)
            return f"the gate runs sealed in a container ({sealed_gate.image()})"
    except sealed_gate.GateUnavailable as err:
        raise Refused(f"the sealed gate cannot run: {err}; make start builds its image") from err
    agent_worker.require_gate_tools()
    return ("ESCALATION_GATE=host: the gate is NOT sealed; what the engine wrote runs on this "
            "machine as you, with its network")  # fmt: skip


async def consumer(js, engine: str):
    """The lane's subscription; its consumer as scripts/bootstrap_jetstream.sh makes it,
    for a swarm that was started before the lane existed."""
    own = repos.key()
    durable, subject = engine_route.durable_of(engine, own), engine_route.subject_of(engine, own)
    try:
        await js.consumer_info(STREAM, durable)
    except NotFoundError:
        await js.add_consumer(STREAM, ConsumerConfig(
            name=durable, durable_name=durable, filter_subject=subject,
            ack_policy=AckPolicy.EXPLICIT, ack_wait=delivery.TASK_ACK_WAIT_S,
            max_deliver=delivery.MAX_DELIVER, max_ack_pending=8, max_waiting=512,
            metadata={}))  # fmt: skip
        log.info("made the consumer %s", durable)
    return await js.pull_subscribe(subject, durable=durable, stream=STREAM)


async def _on_their_way(pool, js, engine: str) -> set[str]:
    """The tasks that have a message, not yet sent or in the queue."""
    subject = engine_route.subject_of(engine, repos.key())
    unsent = await pool.fetch(
        "SELECT payload FROM outbox WHERE published_at IS NULL AND subject = $1", subject
    )
    found = {task_pb2.Task.FromString(row["payload"]).task_id for row in unsent}
    seq = 1  # the queue after the outbox: what is sent in between is seen here
    while True:
        try:
            msg = await js.get_msg(STREAM, seq=seq, subject=subject, next=True)
        except NotFoundError:
            return found
        found.add(task_pb2.Task.FromString(msg.data or b"").task_id)
        seq = msg.seq + 1


async def find_lost(pool, js, engine: str) -> int:
    """A new message for every task that waits for this engine without one: the queue drops
    a message after TASKS_MAX_AGE, and nobody may have started a lane for longer. A task of
    a lane that was killed waits too: its row stays as it is until the next claim takes it
    over (agent/delivery.py)."""
    stale = float(delivery.TASK_CLAIM_STALE_S)
    whose = repos.mine(), not repos.key()
    waiting = await pool.fetch(_WAITING, engine, stale, None, *whose)
    if not waiting:
        return 0
    there, n = await _on_their_way(pool, js, engine), 0
    for row in waiting:
        if str(row["task_id"]) in there:
            continue
        async with pool.acquire() as conn, conn.transaction():
            still = await conn.fetchrow(_WAITING + " FOR UPDATE", engine, stale, row["task_id"],
                                        *whose)  # fmt: skip
            if still:
                task = task_pb2.Task.FromString(row["payload"])
                await flow.queue_again(conn, task, row["payload"])
                n += 1
    if n:
        log.warning("%d task(s) had lost their message while no lane ran: queued again", n)
    return n


class Lane:
    def __init__(self, engine: str, pool) -> None:
        self.engine, self.pool = engine, pool
        self.id = agent_worker.WORKER_ID
        self.since = datetime.datetime.now(datetime.UTC)
        self.waiting: str | None = None
        self.trouble: flow.GivenBack | None = None

    async def shows(self, waiting: str | None = None) -> None:
        """The lane's row says why it takes no task, or nothing."""
        self.waiting = waiting
        await self._beat()

    async def _beat(self) -> None:
        """The lane's row (migration 018), which `make status` reads: written whole each
        time. It may be gone — while this machine slept, another lane took it for dead."""
        await self.pool.execute(
            "INSERT INTO hosted_lanes(lane_id, engine, mode, waiting, started_at, repo) "
            "VALUES($1, $2, $3, $4, $5, $6) "
            "ON CONFLICT (lane_id) DO UPDATE SET beat_at = now(), waiting = $4",
            self.id, self.engine, settings.auth(self.engine), self.waiting, self.since,
            repos.mine())  # fmt: skip

    async def _beats(self) -> None:
        while True:
            await asyncio.sleep(STALE_S / 3)
            try:
                await self._beat()
            except Exception as err:  # noqa: BLE001 - tried again; the work goes on
                log.warning("the lane's row was not renewed: %s", err)

    @contextlib.asynccontextmanager
    async def alive(self):
        await self.pool.execute(
            "DELETE FROM hosted_lanes WHERE beat_at < now() - make_interval(secs => $1)",
            float(STALE_S))  # fmt: skip
        await self.shows()
        beats = asyncio.create_task(self._beats())
        try:
            yield
        finally:
            beats.cancel()
            await asyncio.wait([beats])  # a last beat would write the row again
            gone = self.pool.execute("DELETE FROM hosted_lanes WHERE lane_id = $1", self.id)
            await asyncio.shield(gone)

    async def runner(self, task, secret, **flow_args):
        """flow.run, and what gave a task back is kept for the loop."""
        try:
            return await flow.run(task, secret, **flow_args)
        except flow.GivenBack as err:
            self.trouble = err
            raise

    async def _money(self) -> None:
        if settings.auth(self.engine) != settings.KEY:
            return
        async with self.pool.acquire() as conn:
            try:
                await ledger.check(conn)
            except NoMoney as err:
                self.trouble = flow.GivenBack(str(err), err.lasting)

    async def work(self, js) -> int:
        """Until the lane is stopped, or the budget is."""
        sub = await consumer(js, self.engine)
        looked, pause = -float("inf"), 0
        while True:
            if time.monotonic() - looked > LOOK_AGAIN_S:
                await find_lost(self.pool, js, self.engine)
                looked = time.monotonic()
            self.trouble = None
            await self._money()
            if self.trouble is None:
                try:
                    msgs = await sub.fetch(1, timeout=agent_worker.FETCH_TIMEOUT_S)
                except NatsTimeoutError:
                    continue
                for m in msgs:
                    await agent_worker.consume(self.pool, m)
            if self.trouble is None:
                pause = 0
                continue
            why = " ".join(str(self.trouble).split())
            if self.trouble.lasting:
                log.error("%s. The lane ends; tasks wait for the next one", why)
                return 1
            wait = WAITS_S[min(pause, len(WAITS_S) - 1)]
            pause += 1
            log.warning("%s takes no task for %d minutes: %s", self.engine, wait // 60, why)
            await self.shows(why)
            await asyncio.sleep(wait)
            await self.shows()


async def main(engine: str) -> int:
    # a closed terminal ends the lane as Ctrl-C does — unless it was started with nohup
    closed = [] if signal.getsignal(signal.SIGHUP) == signal.SIG_IGN else [signal.SIGHUP]
    agent_worker.stop_on_sigterm(*closed)
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        for line in await check(engine):
            log.info(line)
    except (Refused, Trouble, settings.SettingError) as err:
        raise SystemExit(f"engine-lane: {err}. Nothing was taken from the queue.") from err
    agent_worker.ROLE = f"engine-{engine}"
    agent_worker.WORKER_ID = f"{agent_worker.ROLE}-{uuid.uuid4().hex[:8]}"
    os.environ["SPECULATIVE_CANDIDATES"] = "1"  # one paid run for a task, not several
    # a task's time is the time worked on it, not its wait for a lane (agent/model_turns.py)
    os.environ["MODEL_TURNS"] = "1"
    sandbox.reap_orphans()

    pool = await asyncpg.create_pool(agent_worker.DATABASE_URL, min_size=1, max_size=4)
    nc = await nats.connect(agent_worker.NATS_URL)
    lane = Lane(engine, pool)
    agent_worker.RUNNER = lane.runner  # type: ignore[assignment]
    log.info("%s is ready", lane.id)
    try:
        async with lane.alive():
            return await lane.work(nc.jetstream())
    finally:
        await asyncio.shield(nc.close())
        await asyncio.shield(pool.close())


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
    except (asyncio.CancelledError, KeyboardInterrupt):
        log.info("the lane was stopped; a task it held is given back")
