# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q3 — work is committed; a run that changes nothing is
not a success. Scripted engine (Q0), real Postgres, a bare remote."""

import pytest

from agent import agent_worker, sandbox
from agent.sandbox import EscalationHandoff
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, Budget, worker  # noqa: F401
from tests.test_r11_flow import GOOD_PATCH, forgejo  # noqa: F401
from tests.test_r11_flow import branches as lane_branches
from tests.test_r11_flow import new_task as lane_task
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    monkeypatch.delenv("SWARM_COMMIT_WORK", raising=False)
    monkeypatch.delenv("ALLOW_EMPTY_CHANGE", raising=False)


async def run(pool, title="add slugify"):
    task = new_task(title=title)
    await insert(pool, task)
    m = Message(task)
    outcome = await agent_worker.process(pool, m)
    return task, m, outcome, await row(pool, task)


async def test_an_engine_that_does_not_commit_has_its_work_committed_and_pushed(
    pool, scripted, worker
):
    scripted.play([{"write": SLUGIFY}])  # edits the tree, never commits (Codex, a custom engine)
    task, m, outcome, r = await run(pool, "add slugify\n\nmore detail")
    assert outcome == "done" and [v for v, _ in m.calls] == ["ack"]
    branch = f"feature/{task.task_id}"
    assert scripted.log(branch) == ["add slugify", "base"]  # one commit, the first title line
    assert "def slugify" in scripted.show(branch, "slug.py")
    assert (r["changed_files"], r["changed_lines"]) == (2, 7)  # slug.py 2 + its test 5
    assert r["first_pass_green"] is True


async def test_the_commit_is_the_bots(pool, scripted, worker):
    scripted.play([{"write": SLUGIFY}])
    task, _, _, _ = await run(pool)
    from tests.swarm_fixtures import git

    who = git(scripted.path, "log", "-1", "--format=%an <%ae>", f"feature/{task.task_id}")
    assert who.strip() == f"{sandbox.FORGEJO_BOT_USER} <{sandbox.FORGEJO_BOT_USER}@swarm>"


async def test_an_engine_that_changes_nothing_is_never_pushed(pool, scripted, worker):
    scripted.play([{"print": "I looked around."}])
    task, m, outcome, r = await run(pool)
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    assert f"feature/{task.task_id}" not in scripted.branches()
    assert r["status"] == "failed" and r["failure_reason"].startswith("no change produced")
    assert r["first_pass_green"] is False
    assert r["repair_cycles"] == sandbox.MAX_REPAIR_CYCLES + 1  # each run counted
    assert (r["changed_files"], r["changed_lines"]) == (0, 0)
    prompts = scripted.prompts()
    assert len(prompts) == sandbox.MAX_REPAIR_CYCLES + 1
    assert "The engine changed nothing" in prompts[1] and "REPAIR CYCLE 1/" in prompts[1]


async def test_rewriting_a_file_with_its_own_content_is_no_change(pool, scripted, worker):
    scripted.play([{"write": {"app.py": "def add(a, b):\n    return a + b\n"},
                    "commit": False}])  # fmt: skip
    task, _, outcome, r = await run(pool)
    assert outcome == "failed" and r["failure_reason"].startswith("no change produced")


async def test_a_no_change_run_that_is_repaired_succeeds(pool, scripted, worker):
    scripted.play([{"print": "nothing"}, {"write": SLUGIFY}])
    task, _, outcome, r = await run(pool)
    assert outcome == "done"
    assert (r["first_pass_green"], r["repair_cycles"]) == (False, 1)


async def test_an_engine_that_commits_itself_is_as_today(pool, scripted, worker):
    scripted.play([{"write": SLUGIFY, "commit": "aider: add slugify"}])
    task, _, outcome, r = await run(pool)
    assert outcome == "done"
    assert scripted.log(f"feature/{task.task_id}") == ["aider: add slugify", "base"]  # no extra


async def test_the_switches_restore_todays_flow(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("SWARM_COMMIT_WORK", "0")
    monkeypatch.setenv("ALLOW_EMPTY_CHANGE", "1")
    scripted.play([{"write": SLUGIFY}])  # uncommitted, as before: the branch is the base
    task, _, outcome, r = await run(pool)
    assert outcome == "done" and r["first_pass_green"] is True
    branch = f"feature/{task.task_id}"
    assert scripted.rev(branch) == scripted.rev("integration")  # today's defect, restored
    scripted.play([{"print": "nothing"}])
    task, _, outcome, _ = await run(pool)
    assert outcome == "done"  # an unchanged tree passes the gate, as before


async def test_no_change_is_eligible_for_escalation(scripted):
    scripted.play([{"print": "nothing"}])
    task = new_task(title="[swarm-hard] add slugify")
    with pytest.raises(EscalationHandoff) as err:
        await sandbox.run_sandboxed_aider(task, "tok", budget=Budget(), escalate=True)
    assert str(err.value).startswith("no change produced")
    assert err.value.result.first_pass_green is False


async def test_the_escalation_lane_counts_its_change(forgejo, monkeypatch):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    task = lane_task()
    patch = sandbox.extract_patch(GOOD_PATCH)
    result = await sandbox.run_escalated_patch(task, "leased-tok", patch)
    assert (result.changed_files, result.changed_lines) == (2, 11)
    assert task.branch in lane_branches(forgejo)
