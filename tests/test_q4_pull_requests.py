# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q4 — the branch becomes a pull request.

Scripted engine (Q0), real Postgres, a bare remote and the fake Forgejo 11
API (tests/swarm_fixtures.py)."""

import uuid

import pytest

from agent import agent_worker, escalation_worker, pull_requests, sandbox
from tests.swarm_fixtures import forge, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r13_triage import dlq
from tests.test_r20_claim_lost import new_task


@pytest.fixture(autouse=True)
def pr_settings(monkeypatch):
    for name in ("SWARM_OPEN_PR", "SWARM_AUTO_MERGE", "FORGEJO_BASE_BRANCH"):
        monkeypatch.delenv(name, raising=False)  # the defaults: the flow on (conftest sets it off)
    monkeypatch.setattr(pull_requests, "BACKOFF_S", 0)


def protect(forge, contexts=("gates",), branch="integration"):
    forge.protections[branch] = {"enable_status_check": bool(contexts),
                                 "status_check_contexts": list(contexts)}  # fmt: skip


async def run(pool, task=None, title="add slugify"):
    task = task or new_task(title=title)
    await insert(pool, task)
    m = Message(task)
    outcome = await agent_worker.process(pool, m)
    return task, m, outcome


async def pr_events(pool, task):
    rows = await pool.fetch("SELECT payload FROM outbox WHERE subject='swarm.events.agent'")
    parsed = [agent_worker.event_pb2.AgentEvent.FromString(r["payload"]) for r in rows]
    return [e for e in parsed if e.task_id == task.task_id and e.kind == e.PR_OPENED]


async def test_a_green_task_becomes_one_armed_pull_request_into_integration(
    pool, scripted, forge, worker
):
    protect(forge)
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, m, outcome = await run(pool, title="add slugify\n\ndetails")
    assert outcome == "done" and [v for v, _ in m.calls] == ["ack"]
    (pr,) = forge.pulls
    branch = f"feature/{task.task_id}"
    assert (pr["head"]["ref"], pr["base"]["ref"], pr["title"]) == (branch, "integration",
                                                                     "add slugify")  # fmt: skip
    assert task.task_id in pr["body"] and "Repair cycles: 0" in pr["body"]
    assert "Gate: green" in pr["body"] and "2 file(s), 7 line(s)" in pr["body"]
    assert forge.merges == [{"number": pr["number"], "Do": "merge",
                             "merge_when_checks_succeed": True}]  # fmt: skip
    r = await row(pool, task)
    assert r["pr_number"] == pr["number"]
    (event,) = await pr_events(pool, task)
    assert event.pr_number == pr["number"] and f"pr=#{pr['number']}" in event.detail
    # the token travels in the header, never in a URL
    assert set(forge.tokens) == {"token leased-token"}


async def test_a_redelivered_task_reuses_its_open_pull_request(pool, scripted, forge, worker):
    protect(forge)
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, _, _ = await run(pool)
    # the worker died after the pull request, before `done`: the task runs again
    await pool.execute("UPDATE tasks SET status='pending', claimed_by=NULL WHERE task_id=$1",
                       uuid.UUID(task.task_id))  # fmt: skip
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    assert len(forge.pulls) == 1
    assert (await row(pool, task))["pr_number"] == forge.pulls[0]["number"]


async def test_the_source_issue_is_named(pool, scripted, forge, worker):
    protect(forge)
    scripted.play([{"write": SLUGIFY}])
    task = new_task()
    await insert(pool, task)
    await pool.execute("UPDATE tasks SET ext_id='forgejo#42' WHERE task_id=$1",
                       uuid.UUID(task.task_id))  # fmt: skip
    assert await agent_worker.process(pool, Message(task)) == "done"
    assert "Source issue: #42." in forge.pulls[0]["body"]


async def test_without_a_required_check_it_is_opened_not_armed(pool, scripted, forge, worker):
    protect(forge, contexts=())  # protected, but no status check required
    scripted.play([{"write": SLUGIFY}])
    task, _, outcome = await run(pool)
    assert outcome == "done" and len(forge.pulls) == 1 and forge.merges == []
    assert "requires no status check" in forge.pulls[0]["body"]


async def test_no_protection_at_all_is_not_armed(pool, scripted, forge, worker):
    scripted.play([{"write": SLUGIFY}])
    await run(pool)
    assert forge.merges == [] and "no branch protection" in forge.pulls[0]["body"]


async def test_another_base_is_never_armed(pool, tmp_path, forge, worker, monkeypatch):
    from tests.swarm_fixtures import FAKE_ENGINE, make_remote

    bare = make_remote(tmp_path / "f2", branch="main")
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "w2"))
    script = tmp_path / "s.json"
    script.write_text('[{"write": {"x.py": "x = 1\\n"}}]')
    monkeypatch.setenv("FAKE_ENGINE_SCRIPT", str(script))
    import sys

    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{sys.executable} {FAKE_ENGINE} {{message}}")
    monkeypatch.setenv("FORGEJO_BASE_BRANCH", "main")
    protect(forge, branch="main")  # even a protected main with a check: never auto-merged
    task, _, outcome = await run(pool)
    assert outcome == "done"
    (pr,) = forge.pulls
    assert pr["base"]["ref"] == "main" and forge.merges == []
    assert "auto-merges into `integration` only" in pr["body"]


async def test_the_forgejo_api_down_fails_the_task_and_triage_opens_one_issue(
    pool, scripted, forge, worker
):
    scripted.play([{"write": SLUGIFY}])
    forge.down = True
    task, m, outcome = await run(pool)
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    r = await row(pool, task)
    assert r["failure_reason"].startswith(f"pr-not-opened: feature/{task.task_id}")
    assert r["first_pass_green"] is True  # the run itself was recorded
    forge.down = False
    assert await dlq.triage_failed(pool, "tok") == 1
    (issue,) = forge.issues
    assert "pr-not-opened" in issue["body"] and issue["labels"] == [7]


async def test_a_transient_api_error_is_retried(pool, scripted, forge, worker):
    protect(forge)
    forge.fail_next = 2  # within the bounded retries
    scripted.play([{"write": SLUGIFY}])
    _, _, outcome = await run(pool)
    assert outcome == "done" and len(forge.pulls) == 1


async def test_switches_restore_push_only_and_open_without_arming(
    pool, scripted, forge, worker, monkeypatch
):
    protect(forge)
    monkeypatch.setenv("SWARM_AUTO_MERGE", "0")
    scripted.play([{"write": SLUGIFY}])
    await run(pool)
    assert len(forge.pulls) == 1 and forge.merges == []
    assert "SWARM_AUTO_MERGE=0" in forge.pulls[0]["body"]
    monkeypatch.setenv("SWARM_OPEN_PR", "0")
    calls = len(forge.tokens)
    scripted.play([{"write": SLUGIFY}])
    task, _, outcome = await run(pool)
    assert outcome == "done" and len(forge.pulls) == 1 and len(forge.tokens) == calls
    r = await row(pool, task)
    assert r["pr_number"] is None and f"feature/{task.task_id}" in scripted.branches()
    (event,) = await pr_events(pool, task)
    assert event.pr_number == 0 and event.detail == f"branch=feature/{task.task_id}"


async def test_the_escalation_lane_opens_its_pull_request(pool, forge, monkeypatch, tmp_path):
    from tests.test_r11_flow import GOOD_PATCH
    from tests.test_r20_claim_lost import staged

    protect(forge)
    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    seed_remote(tmp_path, monkeypatch)
    task = await staged(pool)

    async def escalate(spec, diff, out):
        return GOOD_PATCH

    assert await escalation_worker.process(pool, Message(task), escalate, lambda n: "lane-tok")
    (pr,) = forge.pulls
    assert pr["head"]["ref"] == task.branch and forge.merges[0]["number"] == pr["number"]
    assert (await row(pool, task))["pr_number"] == pr["number"]


def seed_remote(tmp_path, monkeypatch):
    from tests.swarm_fixtures import GIT_IDENTITY, make_remote

    bare = make_remote(tmp_path / "lane", files={
        "app.py": "def add(a, b):\n    return a + b\n",
        "test_app.py": "from app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    })  # fmt: skip
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "lw"))
    for k, v in GIT_IDENTITY.items():
        monkeypatch.setenv(k, v)
