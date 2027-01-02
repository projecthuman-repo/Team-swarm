# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q14 — candidates in the flow.

Scripted engine (Q0) keyed by each candidate's approach hint, real Postgres,
a bare remote, the fake Forgejo 11 API."""

import asyncio
import json

import pytest

from agent import agent_worker, candidates, pull_requests, sandbox
from tests.swarm_fixtures import forge, git, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_q4_pull_requests import protect
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

SLUG_LOWER = (
    'def slugify(text):\n    """Lower-case words joined by hyphens."""\n'
    "    words = text.lower().split()\n    return '-'.join(words)\n"
)
SLUG_JOIN = "def slugify(text):\n    return '-'.join(text.split())\n"  # smaller, no lower-casing
TEST_LOWER = (
    "from slug import slugify\n\n\ndef test_lower():\n"
    "    assert slugify('Hello World') == 'hello-world'\n"
)
TEST_JOIN = "from slug import slugify\n\n\ndef test_join():\n    assert slugify('a b') == 'a-b'\n"
TEST_RED = "from slug import slugify\n\n\ndef test_red():\n    assert slugify('a b') == 'nope'\n"
HINTS = candidates.APPROACH_HINTS
CANDIDATES = {
    HINTS[0]: [{"write": {"slug.py": SLUG_JOIN, "tests/test_red.py": TEST_RED}}],  # red
    HINTS[1]: [{"write": {"slug.py": SLUG_LOWER, "tests/test_lower.py": TEST_LOWER}}],
    HINTS[2]: [{"write": {"slug.py": SLUG_JOIN, "tests/test_join.py": TEST_JOIN}}],
}


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.delenv("SPECULATIVE_CANDIDATES", raising=False)
    monkeypatch.setattr(pull_requests, "BACKOFF_S", 0)
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)


def play_keyed(scripted, entries):
    scripted.script.write_text(json.dumps(entries))


async def run(pool, title, **kw):
    task = new_task(title=title, **kw)
    await insert(pool, task)
    m = Message(task)
    return task, m, await agent_worker.process(pool, m)


async def test_the_candidate_that_passes_the_others_tests_wins_and_only_it_is_pushed(
    pool, scripted, forge, worker, monkeypatch
):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "3")
    for name in ("SWARM_OPEN_PR", "SWARM_AUTO_MERGE", "FORGEJO_BASE_BRANCH"):
        monkeypatch.delenv(name, raising=False)  # the pull request flow on (conftest: off)
    protect(forge)
    play_keyed(scripted, CANDIDATES)
    task, m, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "done" and [v for v, _ in m.calls] == ["ack"]
    branch = f"feature/{task.task_id}"
    assert scripted.branches() == {"integration", branch}  # one branch: the task's own
    assert scripted.show(branch, "slug.py") == SLUG_LOWER  # candidate 2, the larger change
    assert scripted.show(branch, "tests/test_lower.py") == TEST_LOWER
    assert scripted.show(branch, "tests/test_join.py") == ""  # no other candidate's file
    assert scripted.log(branch) == ["[swarm-hard] add slugify", "base"]  # the task's title
    (pr,) = forge.pulls
    body = pr["body"]
    assert "### Candidates" in body
    assert "- candidate 1: red — red after 1 repair cycle(s)" in body
    assert ("- candidate 2: green, passes 1 of the others' 1 new test file(s), 9 changed line(s), "
            "1500 tokens — **selected**") in body  # fmt: skip
    assert (
        "- candidate 3: green, passes 0 of the others' 1 new test file(s), 7 changed line(s), "
        "1500 tokens"
    ) in body.splitlines()  # the smaller change, and it lost on the tests
    assert "- Tokens: 6000" in body  # the task's tokens are all four runs
    r = await row(pool, task)
    assert r["tokens_spent"] == 1500 * len(scripted.prompts())  # every candidate's run counts
    assert len(scripted.prompts()) == 4  # candidate 1 ran twice (one repair), 2 and 3 once


async def test_a_value_of_one_is_todays_path(pool, scripted, worker, monkeypatch):
    scripted.play([{"write": SLUGIFY}])
    first, _, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "done"
    unset = scripted.prompts()
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "1")
    scripted.play([{"write": SLUGIFY}])
    second, _, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "done"
    assert scripted.prompts() == unset and len(unset) == 1  # one run, the same prompt
    assert "Approach:" not in unset[0]
    for task in (first, second):
        assert "def slugify" in scripted.show(f"feature/{task.task_id}", "slug.py")


async def test_a_task_that_is_not_swarm_hard_is_never_fanned_out(pool, scripted, worker,
                                                                monkeypatch):  # fmt: skip
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "3")
    scripted.play([{"write": SLUGIFY}])
    _, _, outcome = await run(pool, "add slugify")
    assert outcome == "done" and len(scripted.prompts()) == 1


async def test_no_green_candidate_fails_the_task_as_today(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "2")
    play_keyed(scripted, {h: [{"write": {"slug.py": SLUG_JOIN, "tests/test_red.py": TEST_RED}}]
                          for h in HINTS})  # fmt: skip
    task, m, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    assert scripted.branches() == {"integration"}
    assert (await row(pool, task))["failure_reason"].startswith("red after 1 repair cycle(s)")


class Budget:
    def __init__(self, spent):
        self.used = spent

    async def spend(self, n):
        self.used += n

    async def spent(self):
        return self.used


def test_a_budget_too_small_gives_one_candidate():
    calls = []

    async def runner(task, secret, budget, **flow):
        calls.append(task.title)
        return "the one run"

    task = new_task(title="[swarm-hard] x", budget_tokens=10_000)
    small = asyncio.run(candidates.run(task, "s", budget=Budget(9_000), hard=True, n=3,
                                       runner=runner))  # fmt: skip
    assert small == "the one run" and calls == ["[swarm-hard] x"]  # the task as it is
    assert candidates.budget_allows(9_000, 10_000, 3) is False
    assert candidates.budget_allows(0, 100_000, 3) is True
    assert candidates.budget_allows(50_000, 0, 3) is True  # no cap


def test_the_selection_order():
    def cand(i, score, lines, tokens):
        result = type("R", (), {"changed_lines": lines, "tokens_spent": tokens})()
        return candidates.Candidate(i, True, result, score=score)

    assert candidates.select([cand(0, 0, 2, 10), cand(1, 1, 90, 900)]).index == 1  # tests first
    assert candidates.select([cand(0, 1, 9, 10), cand(1, 1, 3, 900)]).index == 1  # then size
    assert candidates.select([cand(0, 1, 3, 900), cand(1, 1, 3, 10)]).index == 1  # then tokens
    assert candidates.select([cand(0, 1, 3, 10), cand(1, 1, 3, 10)]).index == 0  # then order


async def test_an_evaluation_receives_the_winner_and_nothing_is_pushed(scripted, monkeypatch):
    play_keyed(scripted, CANDIDATES)
    seen = {}

    async def grade(repo, env, base, result):
        with open(f"{repo}/slug.py") as f:
            seen["slug"] = f.read()

    token = sandbox.DELIVERY.set(grade)
    try:
        task = new_task(title="[swarm-hard] add slugify")
        result = await candidates.run(task, "t", budget=Budget(0), hard=True, n=3)
    finally:
        sandbox.DELIVERY.reset(token)
    assert seen["slug"] == SLUG_LOWER and "Candidates" in result.extra["pr_sections"]
    assert scripted.branches() == {"integration"}


def test_the_script_and_the_make_target_call_the_same_function():
    import os
    import subprocess

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "scripts", "speculative_patch.py")) as f:
        assert "await candidates.run(task, secret, budget=budget, hard=True" in f.read()
    out = subprocess.run(["make", "-n", "speculative", "TASK=t1"], cwd=root, capture_output=True,
                         text=True, check=True).stdout  # fmt: skip
    assert "scripts/speculative_patch.py t1" in out
    assert git  # the fixture helpers stay importable
