# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q7 — a bug fix proves its test (fail-to-pass on the
base), and an impossible task can say so (SWARM_BLOCKED.md). Scripted
engine (Q0), real Postgres, a bare remote."""

import uuid

import pytest

from agent import agent_worker, sandbox
from tests.swarm_fixtures import BASE_FILES, forge, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r13_triage import dlq
from tests.test_r20_claim_lost import new_task

CALC = {"calc.py": "def sub(a, b):\n    return a + b\n"}  # the bug: sub adds
FIX = {"calc.py": "def sub(a, b):\n    return a - b\n"}
REPRO = {"tests/test_calc.py": "from calc import sub\n\n\ndef test_sub():\n"
         "    assert sub(3, 1) == 2\n"}  # fmt: skip
PASSES_ON_BASE = {"tests/test_calc.py": "from calc import sub\n\n\ndef test_sub_zero():\n"
                  "    assert sub(0, 0) == 0\n"}  # fmt: skip


@pytest.fixture(autouse=True)
def switches(monkeypatch, scripted, tmp_path):
    for name in ("REPRO_ENFORCE", "BLOCKED_EXIT"):
        monkeypatch.delenv(name, raising=False)
    bare = make_remote(tmp_path / "calc", files={**BASE_FILES, **CALC})
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    scripted.bare = bare


async def run(pool, title, labels=()):
    task = new_task(title=title)
    await insert(pool, task)
    if labels:
        await pool.execute("UPDATE tasks SET labels=$2 WHERE task_id=$1",
                           uuid.UUID(task.task_id), list(labels))  # fmt: skip
    outcome = await agent_worker.process(pool, Message(task))
    return task, outcome, await row(pool, task)


async def test_a_bug_fix_whose_new_test_passes_on_the_base_is_red(pool, scripted, worker):
    scripted.play([{"write": {**FIX, **PASSES_ON_BASE}}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "failed" and r["new_tests_fail_on_base"] is False
    repair = scripted.prompts()[1]
    assert "do not reproduce the bug: tests/test_calc.py" in repair
    assert r["first_pass_green"] is False


async def test_a_bug_fix_whose_new_test_fails_on_the_base_is_green(pool, scripted, worker):
    scripted.play([{"write": {**FIX, **REPRO}}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "done" and r["new_tests_fail_on_base"] is True
    assert r["first_pass_green"] is True
    assert "This is a bug fix" in scripted.prompts()[0]


async def test_a_bug_fix_without_a_test_is_red(pool, scripted, worker):
    scripted.play([{"write": FIX}])
    task, outcome, r = await run(pool, "fix sub", labels=["bug"])  # the label, not the title
    assert outcome == "failed"
    assert "adds no test file" in scripted.prompts()[1]
    assert r["new_tests_fail_on_base"] is None


async def test_another_task_is_recorded_not_enforced(pool, scripted, worker):
    scripted.play([{"write": {**FIX, **PASSES_ON_BASE}}])
    task, outcome, r = await run(pool, "tidy sub")
    assert outcome == "done" and r["new_tests_fail_on_base"] is False


async def test_the_switch_restores_todays_flow(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("REPRO_ENFORCE", "0")
    scripted.play([{"write": {**FIX, **PASSES_ON_BASE}}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "done" and r["new_tests_fail_on_base"] is None
    assert "This is a bug fix" not in scripted.prompts()[0]


async def test_a_blocked_task_runs_no_gate_pushes_nothing_and_reaches_triage(
    pool, scripted, worker, forge
):
    reason = "The task asks for sub to add, but tests/test_app.py requires add to add.\nDetails."
    scripted.play([{"write": {"SWARM_BLOCKED.md": reason}}])
    task, outcome, r = await run(pool, "make sub add")
    assert outcome == "failed" and r["blocked"] is True
    assert r["failure_reason"] == f"blocked: {reason}"
    assert len(scripted.prompts()) == 1  # no repair cycle
    assert r["repair_cycles"] == 0 and r["first_pass_green"] is False
    from tests.swarm_fixtures import git

    assert f"feature/{task.task_id}" not in git(scripted.bare, "branch", "--list",
                                                "--format=%(refname:short)").split()  # fmt: skip
    assert await dlq.triage_failed(pool, "tok") == 1
    (issue,) = forge.issues
    assert reason in issue["body"]
    assert "SWARM_BLOCKED.md" in scripted.prompts()[0]  # the message says how


async def test_a_blocked_task_is_never_handed_off(scripted):
    from tests.test_q3_commit_and_no_change import Budget

    scripted.play([{"write": {"SWARM_BLOCKED.md": "impossible"}}])
    with pytest.raises(sandbox.BlockedError) as err:
        await sandbox.run_sandboxed_aider(new_task(title="[swarm-hard] x"), "t", budget=Budget(),
                                          escalate=True)  # fmt: skip
    assert type(err.value) is sandbox.BlockedError and str(err.value) == "blocked: impossible"


async def test_blocked_exit_off_makes_it_an_ordinary_file(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("BLOCKED_EXIT", "0")
    scripted.play([{"write": {"SWARM_BLOCKED.md": "impossible"}}])
    task, outcome, r = await run(pool, "anything")
    assert outcome == "done" and r["blocked"] is False
    assert "SWARM_BLOCKED.md" not in scripted.prompts()[0]


async def test_blocked_is_counted_on_metrics(pg):
    from agent import sla_metrics

    await pg.execute("INSERT INTO tasks(task_id, role, budget_tokens, blocked) VALUES "
                     "($1, 'backend', 1, true), ($2, 'backend', 1, false)",
                     uuid.uuid4(), uuid.uuid4())  # fmt: skip
    assert (await sla_metrics.quality(pg, 24))["swarm_blocked_total"] == 1
