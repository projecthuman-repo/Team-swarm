# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G7 (D-083) — candidates (Q14) and lessons (Q15).

Scripted engine (Q0) keyed by each candidate's approach hint, real Postgres,
a bare remote, the fake Forgejo 11 API."""

import json
import os
import sys
import time

import pytest

from agent import candidates, context_pack, lessons, pull_requests, review_gate, sandbox
from agent.budget import BudgetExceeded
from tests.swarm_fixtures import forge, git, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, Budget, worker  # noqa: F401
from tests.test_q14_candidates import (
    CANDIDATES,
    HINTS,
    SLUG_JOIN,
    SLUG_LOWER,
    TEST_JOIN,
    TEST_RED,
    play_keyed,
    run,
)
from tests.test_q15_outcome_lessons import GREEN, RED, ROOT, failed_and_triaged
from tests.test_r12_delivery import insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import speculative_patch  # noqa: E402
import triage_lessons  # noqa: E402


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name in ("SPECULATIVE_CANDIDATES", "LESSONS_MAX_PER_TAG", "SWARM_COMMIT_WORK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pull_requests, "BACKOFF_S", 0)
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)
    # nothing serves embeddings here: lessons are stored text-only, at once
    monkeypatch.setattr(lessons, "EMBEDDING_API_BASE", "http://127.0.0.1:9/v1")


class Capped(Budget):
    """ValkeyBudget's rule: the spend is counted, then refused over the limit."""

    def __init__(self, limit):
        super().__init__()
        self.limit = limit

    async def spend(self, n):
        self.used += n
        if self.used > self.limit:
            raise BudgetExceeded(f"spent {self.used} > budget {self.limit} tokens")


def reject_pushes(scripted):
    hook = os.path.join(str(scripted.path), "hooks", "pre-receive")
    with open(hook, "w") as f:
        f.write("#!/bin/sh\necho rejected >&2\nexit 1\n")
    os.chmod(hook, 0o755)


# (a) C36 — a rejected push of the winner fails the task, as the single run's flow
async def test_a_rejected_winner_push_fails_the_task_like_the_single_run(
    pool, scripted, worker, monkeypatch
):
    reject_pushes(scripted)
    scripted.play([{"write": SLUGIFY}])
    _, single_m, single = await run(pool, "[swarm-hard] add slugify")
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "2")
    play_keyed(scripted, CANDIDATES)
    task, m, outcome = await run(pool, "[swarm-hard] add slugify")
    assert (single, [v for v, _ in single_m.calls]) == ("failed", ["term"])
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]  # not retry + nak
    r = await row(pool, task)
    assert r["status"] == "failed" and "git exited" in r["failure_reason"]
    assert r["tokens_spent"] == 1500 * 3  # the refused push still records both candidates


# (b) C37 — a cross-test that does not finish scores 0; the green candidates stand
async def test_a_hanging_cross_test_scores_nothing_and_the_winner_is_pushed(
    pool, scripted, worker, monkeypatch
):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "2")
    monkeypatch.setattr(sandbox, "QUALITY_CHECK_TIMEOUT_S", 4)
    hang = (
        "import time\n\nfrom slug import slugify\n\n\ndef test_hang():\n"
        "    while slugify('A B') != 'a-b':\n        time.sleep(0.1)\n"
    )
    play_keyed(scripted, {
        HINTS[0]: [{"write": {"slug.py": SLUG_JOIN, "tests/test_join.py": TEST_JOIN}}],
        HINTS[1]: [{"write": {"slug.py": SLUG_LOWER, "tests/test_hang.py": hang}}],
    })  # fmt: skip
    task, m, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "done" and [v for v, _ in m.calls] == ["ack"]
    branch = f"feature/{task.task_id}"
    assert scripted.show(branch, "slug.py") == SLUG_LOWER  # passes the other's test; 1 hung on its


# (c) C38 — a later candidate over the budget ends the fan-out; the green one is delivered
async def test_a_budget_overrun_in_a_later_candidate_keeps_the_green_one(scripted):
    play_keyed(scripted, {"add slugify": [{"write": SLUGIFY}]})
    delivered = []

    async def grade(repo, env, base, result):
        with open(f"{repo}/slug.py") as f:
            delivered.append(f.read())

    token = sandbox.DELIVERY.set(grade)
    try:
        task = new_task(title="[swarm-hard] add slugify", budget_tokens=2000)
        budget = Capped(2000)
        result = await candidates.run(task, "t", budget=budget, hard=True, n=3)
    finally:
        sandbox.DELIVERY.reset(token)
    assert delivered == [SLUGIFY["slug.py"]] and len(scripted.prompts()) == 2  # no third one
    lines = result.extra["pr_sections"]["Candidates"]
    assert lines[0].startswith("candidate 1: green") and lines[0].endswith("**selected**")
    assert lines[1] == "candidate 2: red — spent 3000 > budget 2000 tokens"
    assert len(lines) == 2 and result.tokens_spent == budget.used == 3000


async def test_a_budget_overrun_in_the_first_candidate_is_the_single_runs(scripted):
    play_keyed(scripted, {"add slugify": [{"write": SLUGIFY}]})
    task = new_task(title="[swarm-hard] add slugify", budget_tokens=1000)
    with pytest.raises(BudgetExceeded):
        await candidates.run(task, "t", budget=Capped(1000), hard=True, n=3)


# (d) C39 — with no green candidate the task's tokens are every candidate's
async def test_with_no_green_candidate_the_row_has_every_candidates_tokens(
    pool, scripted, worker, monkeypatch
):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "3")
    play_keyed(scripted, {h: [{"write": {"slug.py": SLUG_JOIN, "tests/test_red.py": TEST_RED}}]
                          for h in HINTS})  # fmt: skip
    task, _, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "failed" and len(scripted.prompts()) == 6  # 3 candidates, one repair each
    assert (await row(pool, task))["tokens_spent"] == 1500 * 6


# (e) C40 — each candidate gets its own forced rubric revision; the counter keeps R22's guard
async def test_each_candidate_gets_its_own_rubric_revision(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "2")
    monkeypatch.setattr(review_gate, "RUBRIC_ENABLED", True)
    calls = []

    def fake_review(bundle, hard, base, cwd):
        calls.append(1)
        miss = len(calls) in (1, 3)  # each candidate's first judgement MISSes
        rubric = {"verdict": "MISS" if miss else "PASS", "score": 0.1, "notes": "n"}
        return {"findings": [], "blocking": [], "verdict": "PASS", "rubric": rubric}

    monkeypatch.setattr(review_gate, "review", fake_review)
    play_keyed(scripted, {HINTS[0]: [{"write": SLUGIFY}], HINTS[1]: [{"write": SLUGIFY}]})
    task, _, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "done"
    assert len(calls) == 4 and len(scripted.prompts()) == 4  # each candidate revised once
    assert (await row(pool, task))["rubric_misses"] == 2  # the task's counter, under the claim


# (f) C41 — the candidates' scratch directory is one reap_orphans removes after a crash
async def test_the_candidates_scratch_is_reaped_like_a_task_workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path))
    reaped = []

    async def runner(task, secret, budget, **flow):
        # a worker killed now, then restarted an hour later: the boot's reaper
        reaped.extend(sandbox.reap_orphans(str(tmp_path), 60, now=time.time() + 3600))
        raise sandbox.PoisonError("red")

    task = new_task(title="[swarm-hard] x")
    with pytest.raises(sandbox.PoisonError):
        await candidates.run(task, "s", budget=Budget(), hard=True, n=2, runner=runner)
    assert [os.path.basename(p) for p in reaped] and all(
        os.path.basename(p).startswith(f"task-{task.task_id[:8]}-cands-") for p in reaped
    )
    assert os.listdir(tmp_path) == []  # and the run itself leaves nothing behind


# (g) C42 — make speculative works only under the task's claim
@pytest.fixture
def script(pool, scripted, monkeypatch):
    async def create_pool(*a, **k):
        return pool

    monkeypatch.setattr(speculative_patch.asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(speculative_patch, "ValkeyBudget", lambda *a, **k: Budget())
    monkeypatch.setattr(speculative_patch, "lease_secret", lambda name: "leased")
    scripted.script.write_text(json.dumps(CANDIDATES))
    return speculative_patch


async def test_make_speculative_refuses_a_task_a_live_worker_holds(pool, scripted, script):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="claimed", claimed_by="worker-W", heartbeat_age=1)
    branch = f"feature/{task.task_id}"
    clone = scripted.tmp / "w"
    git(scripted.tmp, "clone", "-q", "-b", "integration", str(scripted.path), str(clone))
    git(clone, "checkout", "-q", "-b", branch)
    (clone / "w.py").write_text("WORKER_W = 1\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-qm", "W's work")
    git(clone, "push", "-q", "origin", branch)
    before = scripted.rev(branch)
    assert await script.run(task.task_id) == 2
    assert scripted.rev(branch) == before and scripted.prompts() == []  # nothing ran or pushed
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("claimed", "worker-W")


async def test_make_speculative_claims_a_failed_task_then_releases_it(
    pool, scripted, script, monkeypatch
):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="failed")
    seen = []
    real = candidates.run

    async def watched(*a, **kw):
        r = await row(pool, task)
        seen.append((r["status"], r["claimed_by"]))
        return await real(*a, **kw)

    monkeypatch.setattr(script.candidates, "run", watched)
    assert await script.run(task.task_id) == 0
    assert seen[0][0] == "claimed" and seen[0][1].startswith("speculative-")
    assert scripted.show(f"feature/{task.task_id}", "slug.py") == SLUG_LOWER
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("failed", None)  # released as it was


async def test_make_speculative_refuses_a_done_task(pool, scripted, script):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="done")
    assert await script.run(task.task_id) == 2
    assert scripted.branches() == {"integration"}
    assert (await row(pool, task))["status"] == "done"


# (h) C43 — the morning step is idempotent once a role has more closed issues than the cap
async def test_the_morning_step_writes_nothing_twice_past_the_cap(pool, forge, monkeypatch):
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    monkeypatch.setenv("LESSONS_MAX_PER_TAG", "3")
    for n in range(1, 6):
        await failed_and_triaged(pool, n, title=f"task {n}")
        forge.issues.append({"number": n, "title": "x", "state": "closed", "labels": [],
                             "comments": [{"body": f"fix {n}"}]})  # fmt: skip
    mornings = [await triage_lessons.learn(pool, "tok") for _ in range(3)]
    assert mornings == [3, 0, 0]
    kept = await pool.fetch(
        "SELECT text FROM lessons WHERE tag='human-triage:frontend' ORDER BY created_at"
    )
    assert [r["text"][-5:] for r in kept] == ["fix 3", "fix 4", "fix 5"]  # the newest three
    await failed_and_triaged(pool, 6, title="task 6")
    forge.issues.append({"number": 6, "title": "x", "state": "closed", "labels": [],
                         "comments": [{"body": "fix 6"}]})  # fmt: skip
    assert await triage_lessons.learn(pool, "tok") == 1  # only the new one
    assert await triage_lessons.learn(pool, "tok") == 0


# (i) C44 — an issue that cannot be read skips its own row only
async def test_a_missing_issue_does_not_stop_the_others(pool, forge, monkeypatch):
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    await failed_and_triaged(pool, 1, title="older")
    forge.issues.append({"number": 1, "title": "x", "state": "closed", "labels": [],
                         "comments": [{"body": "the fix"}]})  # fmt: skip
    await failed_and_triaged(pool, 99, title="newer, issue deleted")
    assert await triage_lessons.learn(pool, "tok") == 1


# (j) C45 — the repair's files never include the gate's caches, whatever SWARM_COMMIT_WORK says
@pytest.mark.parametrize("commit_work", ["1", "0"])
async def test_the_repair_changed_list_leaves_out_the_gates_caches(
    pool, scripted, worker, monkeypatch, commit_work
):
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    monkeypatch.setenv("SWARM_COMMIT_WORK", commit_work)
    scripted.play([{"write": RED, "commit": True}, {"write": GREEN, "commit": True}])
    _, _, outcome = await run(pool, "add slugify")
    assert outcome == "done"
    (lesson,) = await pool.fetch("SELECT text FROM lessons WHERE tag='backend'")
    assert lesson["text"].endswith("The repair changed: slug.py")


# (k) C51 — LESSONS_FROM_OUTCOMES=0: the context pack adds no human-triage lesson
async def test_the_flag_off_keeps_stored_triage_lessons_out_of_the_pack(pool, monkeypatch):
    task = new_task()
    await insert(pool, task)
    text = "Human triage: the toggle endpoint needs the migration first"
    await lessons.write_lesson(pool, task.task_id, text, "triage", tag="human-triage:backend")
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "0")
    assert await context_pack.build_context(pool, "toggle endpoint migration", "backend") == ""
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    assert text in await context_pack.build_context(pool, "toggle endpoint migration", "backend")
