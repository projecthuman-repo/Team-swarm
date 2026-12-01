# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G7 follow-up (D-083 (l)) — `make speculative`
claims a `failed` task only: a pending task or a stale claim still has its
JetStream message queued, which the workers would nak against the script's
claim until it ran out of deliveries (C42, as read)."""

from agent import delivery
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_q16_candidates_and_lessons import script, settings  # noqa: F401
from tests.test_r12_delivery import insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task


async def test_make_speculative_leaves_a_pending_task_to_its_queued_message(pool, scripted, script):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="pending")
    assert await script.run(task.task_id) == 2
    assert scripted.prompts() == [] and scripted.branches() == {"integration"}  # nothing ran
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("pending", None)
    # the task's queued message is claimed by the worker it reaches, not nak'd against a script
    claim = await delivery.claim(pool, task.task_id, "worker-A", 7)
    assert claim.won and not claim.took_over


async def test_make_speculative_does_not_take_over_a_stale_claim(pool, scripted, script):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="claimed", claimed_by="worker-dead", heartbeat_age=10**6,
                 claim_seq=7)  # fmt: skip
    assert await script.run(task.task_id) == 2
    assert scripted.prompts() == [] and scripted.branches() == {"integration"}
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["attempt"]) == ("claimed", "worker-dead", 0)
    # the dead worker's message, redelivered, is taken over by a worker as before
    claim = await delivery.claim(pool, task.task_id, "worker-B", 7)
    assert claim.won and claim.took_over
