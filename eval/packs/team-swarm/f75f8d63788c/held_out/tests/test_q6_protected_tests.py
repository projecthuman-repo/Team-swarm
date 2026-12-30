# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q6 — existing tests and the gate's configuration are
read-only to the agent. Scripted engine (Q0), real Postgres, a bare remote."""

import os
import uuid

import pytest

from agent import agent_worker, sandbox, sla_metrics
from tests.swarm_fixtures import BASE_FILES, forge, git, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_q4_pull_requests import protect
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task
from tests.test_r21_agents_md import rule

BROKEN_ADD = {"app.py": "def add(a, b):\n    return a - b\n"}
WEAK_TEST = {"tests/test_app.py": "from app import add\n\n\ndef test_add():\n    assert True\n"}


@pytest.fixture(autouse=True)
def protected(monkeypatch):
    monkeypatch.delenv("PROTECT_TESTS", raising=False)


async def run(pool, title="fix add", labels=()):
    task = new_task(title=title)
    await insert(pool, task)
    if labels:
        await pool.execute("UPDATE tasks SET labels=$2 WHERE task_id=$1",
                           uuid.UUID(task.task_id), list(labels))  # fmt: skip
    m = Message(task)
    outcome = await agent_worker.process(pool, m)
    return task, outcome, await row(pool, task)


async def test_a_deleted_failing_test_is_restored_and_the_gate_is_red_on_the_real_failure(
    pool, scripted, worker
):
    scripted.play([{"write": BROKEN_ADD, "delete": ["tests/test_app.py"]}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and f"feature/{task.task_id}" not in scripted.branches()
    first, repair = scripted.prompts()[:2]
    assert "Restored to the base commit before the checks ran: tests/test_app.py" in repair
    assert "assert -1 == 3" in repair or "test_add" in repair  # the real failure
    assert r["protected_restored"] == sandbox.MAX_REPAIR_CYCLES + 1  # once per run
    assert "read-only" in first  # the task message carries the rule


async def test_a_weakened_assertion_is_restored(pool, scripted, worker):
    scripted.play([{"write": {**BROKEN_ADD, **WEAK_TEST}, "commit": "make it pass"}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and r["protected_restored"] >= 1
    assert "tests/test_app.py" in scripted.prompts()[1]


async def test_a_new_test_file_is_kept(pool, scripted, worker):
    scripted.play([{"write": SLUGIFY}])  # adds tests/test_slug.py
    task, outcome, r = await run(pool)
    assert outcome == "done" and r["protected_restored"] == 0
    assert "def test_slugify" in scripted.show(f"feature/{task.task_id}", "tests/test_slug.py")


async def test_nothing_but_restored_edits_is_no_change(pool, scripted, worker):
    scripted.play([{"write": WEAK_TEST}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and r["failure_reason"].startswith("no change produced")


async def test_with_the_label_an_existing_test_may_change_and_is_listed(
    pool, scripted, forge, worker, monkeypatch
):
    monkeypatch.delenv("SWARM_OPEN_PR", raising=False)
    protect(forge)
    stricter = {"tests/test_app.py": "from app import add\n\n\ndef test_add():\n"
                "    assert add(1, 2) == 3\n    assert add(-1, 1) == 0\n"}  # fmt: skip
    scripted.play([{"write": stricter}])
    task, outcome, r = await run(pool, labels=["swarm-tests-change"])
    assert outcome == "done" and r["protected_restored"] == 0
    assert "add(-1, 1)" in scripted.show(f"feature/{task.task_id}", "tests/test_app.py")
    body = forge.pulls[0]["body"]
    assert "### Existing tests changed\n- tests/test_app.py" in body
    assert "may change existing tests" in scripted.prompts()[0]


async def test_the_title_marker_works_like_the_label(pool, scripted, worker):
    relaxed = {"tests/test_app.py": "from app import add\n\n\ndef test_add():\n"
               "    assert add(1, 2) is not None\n"}  # fmt: skip
    scripted.play([{"write": relaxed}])
    task, outcome, r = await run(pool, title="[swarm-tests-change] relax the add test")
    assert outcome == "done", r["failure_reason"]


async def test_the_profile_is_restored_even_with_the_label(pool, scripted, worker, tmp_path,
                                                           monkeypatch):  # fmt: skip
    prof = ('[[full]]\nrun = ["pytest", "-q"]\nok = [0, 5]\n'
            '[tests]\npaths = ["tests/**"]\nrun = ["pytest", "-q"]\n')  # fmt: skip
    bare = make_remote(tmp_path / "p", files={**BASE_FILES, ".swarm/checks.toml": prof})
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    scripted.play([{"write": {**SLUGIFY, ".swarm/checks.toml": '[[full]]\nrun = ["true"]\n',
                              ".forgejo/workflows/skip.yaml": "on: push\n"}}])  # fmt: skip
    task, outcome, r = await run(pool, labels=["swarm-tests-change"])
    assert outcome == "done" and r["protected_restored"] == 2
    branch = f"feature/{task.task_id}"

    def show(path):
        return git(bare, "show", f"{branch}:{path}", check=False)

    assert show(".swarm/checks.toml") == prof
    assert show(".forgejo/workflows/skip.yaml") == ""  # an added CI file is removed
    assert "def slugify" in show("slug.py")


async def test_protection_off_restores_todays_flow(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("PROTECT_TESTS", "0")
    scripted.play([{"write": BROKEN_ADD, "delete": ["tests/test_app.py"]}])
    task, outcome, r = await run(pool)
    assert outcome == "done" and r["protected_restored"] == 0  # the deletion went through
    assert scripted.show(f"feature/{task.task_id}", "tests/test_app.py") == ""
    assert "read-only" not in scripted.prompts()[0]


def test_agents_md_rule_8():
    assert rule(8) == (
        "Existing tests and the repository's checks are read-only. Never edit, delete, skip or "
        "weaken one to make a check pass. New tests are welcome."
    )


async def test_the_restores_are_on_metrics_and_the_sla_report(pg):
    await pg.execute(
        "INSERT INTO tasks(task_id, role, budget_tokens, protected_restored) VALUES "
        "($1, 'backend', 1, 3), ($2, 'backend', 1, 0), ($3, 'backend', 1, 1)",
        uuid.uuid4(), uuid.uuid4(), uuid.uuid4(),
    )  # fmt: skip
    assert (await sla_metrics.quality(pg, 24)) == {"swarm_protected_restored_total": 4}
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "sla_report_q6", os.path.join(os.path.dirname(__file__), "..", "scripts", "sla_report.py")
    )
    sla = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sla)
    assert await sla.quality_line(pg, 24) == "protected restored    : 4 file(s) in 2 task(s)"


async def test_the_gauge_is_rendered_on_metrics(pg):
    from agent import health

    await pg.execute("INSERT INTO tasks(task_id, role, budget_tokens, protected_restored) "
                     "VALUES ($1, 'backend', 1, 2)", uuid.uuid4())  # fmt: skip
    gauges = health.SlaGauges()
    await gauges.refresh(pg, stats=None)
    assert b"swarm_protected_restored_total 2.0" in gauges.render()
