# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G2 follow-up (D-078 (f)) — Q14's refused push keeps its metrics.

When the winning candidate's push is refused (`no change produced`: the branch
equals its base), the failed task's metrics are recorded as in the single-run
path. Scripted engine (Q0) keyed by approach hint, real Postgres, a bare remote.
"""

import pytest

from agent import pull_requests, sandbox
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_q14_candidates import HINTS, SLUG_LOWER, TEST_LOWER, play_keyed, run
from tests.test_r12_delivery import pool, row  # noqa: F401


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name in ("ALLOW_EMPTY_CHANGE", "SWARM_ROUND_METRICS", "SPECULATIVE_CANDIDATES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pull_requests, "BACKOFF_S", 0)
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)


async def test_a_refused_candidate_push_records_the_failed_runs_metrics(
    pool, scripted, worker, monkeypatch
):
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "2")
    monkeypatch.setenv("SWARM_COMMIT_WORK", "0")  # the engine edits and never commits
    edit = [{"write": {"slug.py": SLUG_LOWER, "tests/test_lower.py": TEST_LOWER}}]
    play_keyed(scripted, {h: edit for h in HINTS})
    task, m, outcome = await run(pool, "[swarm-hard] add slugify")
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    r = await row(pool, task)
    assert r["failure_reason"].startswith("no change produced: the branch equals its base")
    assert scripted.branches() == {"integration"}  # nothing pushed
    # as the single-run path: the failed run's metrics, both candidates' tokens
    assert (r["first_pass_green"], r["repair_cycles"]) == (True, 0)
    assert r["tokens_spent"] == 1500 * len(scripted.prompts()) == 3000
