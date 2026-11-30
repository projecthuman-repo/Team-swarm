"""One worker process for the review-R12 real-server scenarios
(tests/test_r12_nats.py): agent_worker.consume on the real `backend`
durable of a real JetStream server and a real Postgres, with the engine
step scripted and Valkey / OpenBao stubbed — what is under test is the
claim, the heartbeat and the ack / nak / term.

    R12_WORKER_ID  the worker's id (claimed_by)
    R12_MODE       slow:<seconds> | fail-once:<marker dir> | fail-always | poison
    R12_SCHEMA     the Postgres schema the test created
    NATS_URL, DATABASE_URL, TASK_* settings as for a real worker

Prints `ready`, then one line per delivery and per outcome.
"""

import asyncio
import contextlib
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import asyncpg  # noqa: E402
import nats  # noqa: E402
from nats.errors import TimeoutError as NatsTimeoutError  # noqa: E402

from agent import agent_worker, delivery  # noqa: E402
from agent.budget import BudgetExceeded  # noqa: E402
from agent.sandbox import PoisonError, RunResult  # noqa: E402

MODE = os.environ["R12_MODE"]


async def step(task, secret, budget, **kw):
    kind, _, arg = MODE.partition(":")
    if kind == "slow":
        await asyncio.sleep(float(arg))
    elif kind == "fail-once":
        marker = os.path.join(arg, task.task_id)
        if not os.path.exists(marker):
            open(marker, "w").close()
            raise BudgetExceeded("scripted transient failure")
    elif kind == "fail-always":
        raise BudgetExceeded("scripted transient failure")
    elif kind == "poison":  # review R13: terminated, not redelivered
        raise PoisonError("scripted: red after 2 repair cycle(s); not pushing.")
    return RunResult(branch=task.branch)


@contextlib.asynccontextmanager
async def no_lock(key, ttl):
    yield None


class Budget:
    def __init__(self, **kw):
        pass

    async def spent(self):
        return 0


class Breaker:
    def __init__(self, *a):
        pass

    async def check(self, now):
        return None


async def main() -> None:
    agent_worker.WORKER_ID = os.environ["R12_WORKER_ID"]
    agent_worker.run_sandboxed_aider = step
    agent_worker.valkey_lock = no_lock
    agent_worker.ValkeyBudget = Budget
    agent_worker.CircuitBreaker = Breaker
    agent_worker.lease_secret = lambda name: "stub-token"
    agent_worker.emit_trace = lambda *a, **k: None

    pool = await asyncpg.create_pool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=4,
        server_settings={"search_path": f"{os.environ['R12_SCHEMA']}, public"},
    )
    nc = await nats.connect(os.environ["NATS_URL"])
    sub = await nc.jetstream().pull_subscribe("swarm.tasks.backend", durable="backend")
    print("ready", flush=True)
    while True:
        try:
            msgs = await sub.fetch(1, timeout=1)
        except NatsTimeoutError:
            continue
        for m in msgs:
            seq, delivered = delivery.info(m)
            print(f"delivered seq={seq} n={delivered}", flush=True)
            outcome = await agent_worker.consume(pool, m)
            print(f"outcome {outcome}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
