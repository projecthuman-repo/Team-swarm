# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Lane B, row B3, `make graph`: a task that is held to names stays whole. Skipped where
langgraph is not installed, as tests/test_r14_graph.py is."""

import pytest

from agent import planner
from agent.gen.swarm.v1 import task_pb2
from tests.test_r14_graph import Message, flow, insert, new_task, pool, run_graph  # noqa: F401


async def test_the_graph_does_not_split_a_task_that_is_held_to_names(pool, flow, monkeypatch):
    """The graph splits a swarm-hard task into others, which name nothing."""
    monkeypatch.setattr(planner, "plan_subtasks", lambda title: pytest.fail("it is split"))
    task = new_task(title="[swarm-hard] add slugify")
    task.pack.CopyFrom(task_pb2.PackPrompt(pack="shop", prompt="2", tests=["test_slugify"]))
    await insert(pool, task)
    assert await run_graph(pool, Message(task)) == "done"
    assert flow.calls == [{}]  # the sandbox, as for any task
