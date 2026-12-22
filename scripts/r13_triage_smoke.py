"""Review R13 smoke on the running spine (a `make verify-integration` step).

A task whose verify command is `false` can only fail: the gate's stage 2 is
red after every repair cycle, the worker records the reason and terminates
the message. Then:

  1. the task row is `failed` with a reason;
  2. the MSG_TERMINATED advisory for its message is published — what
     `nats sub '$JS.EVENT.ADVISORY.CONSUMER.>'` shows — and its stream
     sequence is the one the claim was made from;
  3. `make dlq` (scripts/dlq_triage.py) opens a Forgejo issue for it,
     labelled `needs-human`, and marks the row triaged.

Needs the spine and a backend worker (`make up`, `make bootstrap`,
`make swarm`), the Forgejo bot token at OpenBao, and the published loopback
ports. SMOKE_TIMEOUT_S (default 1800) bounds the wait for the failure.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "gen"))

import asyncpg  # noqa: E402
import nats  # noqa: E402
import requests  # noqa: E402

NATS_URL = os.environ.get("NATS_URL", "nats://localhost:4222")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
TIMEOUT_S = int(os.environ.get("SMOKE_TIMEOUT_S", "1800"))
HERE = os.path.dirname(os.path.abspath(__file__))


async def main() -> int:
    from agent.openbao import lease_secret
    from scripts.inject_task import inject

    nc = await nats.connect(NATS_URL)
    advisories: list[dict] = []

    async def seen(msg):
        advisories.append(json.loads(msg.data))

    await nc.subscribe("$JS.EVENT.ADVISORY.CONSUMER.MSG_TERMINATED.>", cb=seen)

    # a task that asks for nothing sends the model wandering for an hour (D-101)
    title = ("Add squares.py with a function square(n: int) -> int, and tests/test_squares.py "
             "testing it for 0, 3 and -2. Change nothing else.")  # fmt: skip
    (task_id,) = await inject("backend", title, 1, verify_cmd="false")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    deadline = time.monotonic() + TIMEOUT_S
    row = None
    while time.monotonic() < deadline:
        row = await pool.fetchrow(
            "SELECT status, failure_reason, claim_seq FROM tasks WHERE task_id=$1",
            uuid.UUID(task_id),
        )
        if row and row["status"] in ("failed", "done"):
            break
        await asyncio.sleep(5)
    if not row or row["status"] != "failed" or not row["failure_reason"]:
        print(f"FAIL: task {task_id} did not end failed with a reason: {dict(row or {})}")
        return 1
    print(f"task {task_id}: failed — {row['failure_reason'][:120]}")

    await asyncio.sleep(2)
    mine = [a for a in advisories if a.get("stream") == "SWARM_TASKS"
            and a.get("stream_seq") == row["claim_seq"]]  # fmt: skip
    if not mine:
        print(f"FAIL: no MSG_TERMINATED advisory for SWARM_TASKS seq {row['claim_seq']}")
        return 1
    print(f"MSG_TERMINATED advisory for seq {row['claim_seq']} (consumer {mine[0]['consumer']})")

    subprocess.run([sys.executable, os.path.join(HERE, "dlq_triage.py")], check=True)
    row = await pool.fetchrow(
        "SELECT triaged_at, triage_issue FROM tasks WHERE task_id=$1", uuid.UUID(task_id)
    )
    if not row["triaged_at"] or not row["triage_issue"]:
        print("FAIL: make dlq did not triage the task")
        return 1
    token = lease_secret("forgejo")
    base = os.environ.get("FORGEJO_URL", "http://localhost:3000").rstrip("/")
    owner = os.environ.get("FORGEJO_OWNER", "swarm")
    repo = os.environ.get("FORGEJO_REPO", "sandbox-repo")
    issue = requests.get(
        f"{base}/api/v1/repos/{owner}/{repo}/issues/{row['triage_issue']}",
        headers={"Authorization": f"token {token}"},
        timeout=30,
    ).json()
    labels = [label["name"] for label in issue.get("labels", [])]
    if "needs-human" not in labels or task_id not in issue.get("title", ""):
        print(f"FAIL: issue #{row['triage_issue']} is not the labelled triage issue: {labels}")
        return 1
    print(f"issue #{row['triage_issue']} labelled needs-human")
    await pool.close()
    await nc.drain()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
