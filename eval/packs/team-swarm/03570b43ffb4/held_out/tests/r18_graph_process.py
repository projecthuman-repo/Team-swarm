"""The second process of the review-R18 checkpoint test (tests/test_r18_checkpoints.py).

Opens `make graph`'s durable checkpointer (GRAPH_CHECKPOINT=postgres, the
real langgraph-checkpoint-postgres) on the database the first process used,
prints the checkpoint it finds for the task, then handles the task's
redelivery through the graph and prints the outcome — as a restarted
`make graph` would. The engine step is stubbed (it succeeds).

    R18_SCHEMA, R18_TASK (serialized Task, hex), DATABASE_URL, R18_SAVER_DSN
"""

import asyncio
import contextlib
import json
import os
import sys
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import asyncpg  # noqa: E402

from agent import agent_worker, delivery  # noqa: E402
from agent import orchestrator_langgraph as graph_mod  # noqa: E402
from agent.sandbox import RunResult  # noqa: E402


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


class Message:
    def __init__(self, data):
        self.data = data
        self.metadata = types.SimpleNamespace(
            sequence=types.SimpleNamespace(stream=12), num_delivered=2
        )
        self.calls = []

    async def ack(self):
        self.calls.append("ack")

    async def nak(self, delay=None):
        self.calls.append("nak")

    async def term(self):
        self.calls.append("term")

    async def in_progress(self):
        pass


async def run_step(task, secret, budget, **kw):
    return RunResult(branch=task.branch)


async def main() -> None:
    agent_worker.valkey_lock = no_lock
    agent_worker.ValkeyBudget = Budget
    agent_worker.CircuitBreaker = Breaker
    agent_worker.lease_secret = lambda name: "stub"
    agent_worker.run_sandboxed_aider = run_step
    agent_worker.emit_trace = lambda *a, **k: None
    delivery.TASK_HEARTBEAT_S = 0.05
    graph_mod.DATABASE_URL = os.environ["R18_SAVER_DSN"]
    data = bytes.fromhex(os.environ["R18_TASK"])
    task = agent_worker.task_pb2.Task.FromString(data)
    pool = await asyncpg.create_pool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=4,
        server_settings={"search_path": f"{os.environ['R18_SCHEMA']}, public"},
    )
    async with contextlib.AsyncExitStack() as stack:
        saver = await graph_mod.open_checkpointer(stack)
        graph = graph_mod.build_graph(pool, saver)
        found = await graph.aget_state({"configurable": {"thread_id": task.task_id}})
        m = Message(data)
        outcome = await graph_mod.consume(pool, graph, m)
    await pool.close()
    print(json.dumps({
        "saver": type(saver).__name__,
        "found_outcome": found.values.get("outcome"),
        "found_delivered": found.values.get("delivered"),
        "outcome": outcome,
        "calls": m.calls,
    }))  # fmt: skip


if __name__ == "__main__":
    asyncio.run(main())
