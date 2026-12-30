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
import logging
import os
import sys
import time
import uuid

import asyncpg
import nats
import requests
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.errors import NotFoundError

from agent import agent_worker, delivery, sandbox, sealed_gate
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
        await asyncio.to_thread(lease_secret, "forgejo")
    except (requests.RequestException, KeyError, TypeError) as err:
        raise Refused(
            f"OpenBao gave no Forgejo token ({type(err).__name__}): is the stack up (make "
            "start)? Its development server forgets every secret when it restarts; make start "
            "stores this one again"
        ) from None
    return said


async def _reviewer(engine: str) -> str:
    """The other engine is a second look, not a condition: without it the lane works."""
    other = crossreview.other(engine)
    if not other:
        return "no other engine is turned on: none reviews what this one writes"
    try:
        await probe.held(other, await session.ready(other), write=False)
    except (Refused, Trouble) as err:
        return f"{other} is turned on and cannot review what this one writes: {err}"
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
    durable, subject = engine_route.durable_of(engine), engine_route.subject_of(engine)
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
    unsent = await pool.fetch("SELECT payload FROM outbox WHERE published_at IS NULL AND "
                              "subject = $1", engine_route.subject_of(engine))  # fmt: skip
    found = {task_pb2.Task.FromString(row["payload"]).task_id for row in unsent}
    seq = 1  # the queue after the outbox: what is sent in between is seen here
    while True:
        try:
            msg = await js.get_msg(STREAM, seq=seq, subject=engine_route.subject_of(engine),
                                   next=True)  # fmt: skip
        except NotFoundError:
            return found
        found.add(task_pb2.Task.FromString(msg.data or b"").task_id)
        seq = msg.seq + 1


async def find_lost(pool, js, engine: str) -> int:
    """A new message for every task that waits for this engine without one: the queue drops
    a message after TASKS_MAX_AGE, and nobody may have started a lane for longer."""
    waiting = await pool.fetch(
        "SELECT task_id, payload FROM tasks WHERE engine = $1 AND status = 'pending' "
        "AND payload IS NOT NULL ORDER BY created_at", engine)  # fmt: skip
    if not waiting:
        return 0
    there, n = await _on_their_way(pool, js, engine), 0
    for row in waiting:
        if str(row["task_id"]) in there:
            continue
        async with pool.acquire() as conn, conn.transaction():
            still = await conn.fetchval(
                "SELECT 1 FROM tasks WHERE task_id = $1 AND status = 'pending' FOR UPDATE",
                row["task_id"])  # fmt: skip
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
        self.trouble: flow.GivenBack | None = None

    async def shows(self, waiting: str | None = None) -> None:
        """The lane's row (migration 018), which `make status` reads."""
        await self.pool.execute(
            "INSERT INTO hosted_lanes(lane_id, engine, mode, waiting) VALUES($1, $2, $3, $4) "
            "ON CONFLICT (lane_id) DO UPDATE SET beat_at = now(), waiting = $4",
            self.id, self.engine, settings.auth(self.engine), waiting)  # fmt: skip

    async def _beats(self) -> None:
        while True:
            await asyncio.sleep(STALE_S / 3)
            try:
                await self.pool.execute(
                    "UPDATE hosted_lanes SET beat_at = now() WHERE lane_id = $1", self.id
                )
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
    agent_worker.stop_on_sigterm()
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
