"""Review R13 on a real JetStream server: a task a worker terminates.

term() removes the message from the work queue and publishes the
MSG_TERMINATED advisory — it never reaches SWARM_DLQ — and the triage pass
still opens its one `needs-human` issue, from the `failed` row. Same
throwaway-server rules as tests/test_r12_nats.py, whose fixtures it uses.
"""

import json
import uuid

from tests.test_r12_nats import inject, js_server, status, wait_for, workers  # noqa: F401
from tests.test_r13_triage import dlq, forge, pool  # noqa: F401


async def test_a_terminated_task_is_not_in_the_dlq_and_is_triaged(
    pg,
    pool,  # noqa: F811
    js_server,  # noqa: F811
    workers,  # noqa: F811
    forge,  # noqa: F811
):
    nc = js_server._nc
    advisories = []

    async def seen(msg):
        advisories.append((msg.subject, json.loads(msg.data)))

    await nc.subscribe("$JS.EVENT.ADVISORY.CONSUMER.>", cb=seen)
    workers.start("w1", "poison")
    task, seq = await inject(pg, js_server)

    async def failed():
        row = await status(pg, task)
        return row if row and row["status"] == "failed" else None

    assert await wait_for(failed, 10)
    assert await wait_for(lambda: _terminated(advisories, seq), 5)
    (subject, body) = next(a for a in advisories if "MSG_TERMINATED" in a[0])
    assert subject == "$JS.EVENT.ADVISORY.CONSUMER.MSG_TERMINATED.SWARM_TASKS.backend"
    assert (body["stream_seq"], body["deliveries"]) == (seq, 1)
    assert workers.deliveries() == 1  # not redelivered
    assert (await js_server.stream_info("SWARM_DLQ")).state.messages == 0
    assert (await js_server.stream_info("SWARM_TASKS")).state.messages == 0  # removed
    reason = await pg.fetchval(
        "SELECT failure_reason FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id)
    )
    assert reason.startswith("scripted: red after 2")
    assert await dlq.triage_failed(pool, "tok") == 1
    (issue,) = forge.issues
    assert task.task_id in issue["title"] and issue["labels"] == [7]


async def _terminated(advisories, seq):
    return any("MSG_TERMINATED" in s and b.get("stream_seq") == seq for s, b in advisories)
