# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G8 (D-084 (b)) — a fan-out measures its
candidates' change whatever SPECULATIVE_CANDIDATES says.

C48 follow-up: sandbox.change_measured() inferred Q14's selection from
SPECULATIVE_CANDIDATES (default 1), but `make speculative` passes its own
n (3 when the variable is unset) to candidates.run. With
SWARM_ROUND_METRICS=0 and SWARM_OPEN_PR=0 no candidate was measured, so the
selection lost "the smaller change" and the pull request listed "None
changed line(s)". candidates.run now sets sandbox.FAN_OUT for its runs.
"""

import pytest

from agent import candidates, sandbox
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_q14_candidates import HINTS, SLUG_LOWER, TEST_LOWER, Budget, play_keyed
from tests.test_r20_claim_lost import new_task

# both green, each passes the other's test; the first is the larger change
EXTRA = "\n\ndef unused(text):\n    words = text.split()\n    return words\n"
FAN = {
    HINTS[0]: [{"write": {"slug.py": SLUG_LOWER + EXTRA, "tests/test_lower.py": TEST_LOWER}}],
    HINTS[1]: [{"write": {"slug.py": SLUG_LOWER, "tests/test_lower2.py": TEST_LOWER}}],
}


@pytest.fixture(autouse=True)
def restored(monkeypatch):
    monkeypatch.delenv("SPECULATIVE_CANDIDATES", raising=False)  # make speculative's case
    monkeypatch.setenv("SWARM_ROUND_METRICS", "0")
    monkeypatch.setenv("SWARM_OPEN_PR", "0")
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)


async def test_an_explicit_fan_out_measures_and_selects_the_smaller_change(scripted):
    play_keyed(scripted, FAN)
    seen = {}

    async def grade(repo, env, base, result):
        with open(f"{repo}/slug.py") as f:
            seen["slug"] = f.read()

    assert not sandbox.change_measured()  # one candidate, no reader: as feature/lean-precise
    token = sandbox.DELIVERY.set(grade)
    try:
        task = new_task(title="[swarm-hard] add slugify")
        result = await candidates.run(task, "t", budget=Budget(0), hard=True, n=2)
    finally:
        sandbox.DELIVERY.reset(token)
    lines = result.extra["pr_sections"]["Candidates"]
    assert not any("None changed" in line for line in lines), lines
    assert seen["slug"] == SLUG_LOWER  # the smaller change, not the first candidate
    assert "**selected**" in lines[1]
    assert not sandbox.change_measured()  # the flag ends with the fan-out


async def test_a_single_run_through_candidates_is_not_measured(scripted):
    seen = []

    async def runner(task, secret, budget, **flow):
        seen.append(sandbox.change_measured())
        return object()

    await candidates.run(new_task(title="add slugify"), "t", budget=Budget(0), n=1,
                         runner=runner)  # fmt: skip
    await candidates.run(new_task(title="[swarm-hard] x"), "t", budget=Budget(0), hard=False,
                         n=3, runner=runner)  # fmt: skip
    assert seen == [False, False]
