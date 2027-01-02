"""Code-quality round Q16, §7: with every switch of the round at its restoring
value, the scripted-engine flow for an engine that commits its own work is the
flow of feature/lean-precise.

Both trees run the same scenarios (tests/equivalence_driver.py) in their own
process: the round's tree, and feature/lean-precise's head exported with `git
archive`. Everything observable must be equal — the outcome, the counters
both trees have, the prompts the engine received, and the remote afterwards;
Q16 (D-084): also aider's whole argv and every command the sandbox runs (the
worker level is tests/test_q16_equivalence_seen.py).
"""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LEAN_PRECISE = "fb32d6a"  # feature/lean-precise's head, the round's base
FAKE_ENGINE = os.path.join(ROOT, "tests", "fake_engine.py")
DRIVER = os.path.join(ROOT, "tests", "equivalence_driver.py")
# every switch of the round at the value that restores feature/lean-precise
RESTORING = {
    "SWARM_GUIDANCE_FILES": "",  # Q2
    "SWARM_MODEL_SETTINGS": "0",  # Q2
    "SWARM_COMMIT_WORK": "0",  # Q3
    "ALLOW_EMPTY_CHANGE": "1",  # Q3
    "SWARM_OPEN_PR": "0",  # Q4
    "SWARM_AUTO_MERGE": "0",  # Q4
    "PROTECT_TESTS": "0",  # Q6
    "REPRO_ENFORCE": "0",  # Q7
    "BLOCKED_EXIT": "0",  # Q7
    "SPECULATIVE_CANDIDATES": "1",  # Q14
    "LESSONS_FROM_OUTCOMES": "0",  # Q15
    "SWARM_ARCHITECT": "1",  # Q13 (aider only)
    # Q16 (D-084): every switch the review's groups added (D-077..D-083)
    "SWARM_CHECKS_PROFILE": "0",  # Q5 (C12)
    "SWARM_PUSH_FORCE": "0",  # Q4 (C46)
    "SWARM_ROUND_METRICS": "0",  # Q3 (C47)
    "SWARM_DEPS_Q16": "0",  # Q8, in a target image
    "TARGET_NODE_Q16": "0",  # Q8, make profile-init / target-image
    "MINE_PACK_Q16": "0",  # Q9
    "EVAL_Q16": "0",  # Q10-Q13
    "ENGINE_TIME_MARGIN_S": "0",  # Q12 (sealed engines only)
    "REPAIR_NOOP_FALLBACK": "0",  # P3
    "TESTS_MUST_COLLECT": "0",  # P3
    "SWARM_ENGINE_IDENTITY": "0",  # P3
    "AIDER_PATHS_INSIDE": "0",  # PHC-fit round, A5c
}
CLEARED = ("SWARM_DEPS_ROOT", "AGENT_ENGINE_CMD", "FORGEJO_BASE_BRANCH", "ENGINE_ON_HOST",
           "EQUIVALENCE_DATABASE_URL", "EQUIVALENCE_SCENARIOS")  # fmt: skip


def run_tree(tree: str, env: dict) -> dict:
    out = subprocess.run(
        [sys.executable, DRIVER, tree, FAKE_ENGINE],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout)


def test_the_restoring_switches_give_the_flow_of_lean_precise(tmp_path):
    if (
        subprocess.run(
            ["git", "cat-file", "-e", f"{LEAN_PRECISE}^{{commit}}"], cwd=ROOT, capture_output=True
        ).returncode
        != 0
    ):
        pytest.skip(f"{LEAN_PRECISE} (feature/lean-precise) is not in this clone's history")
    lean = tmp_path / "lean-precise"
    lean.mkdir()
    archive = subprocess.run(
        ["git", "archive", LEAN_PRECISE], cwd=ROOT, capture_output=True, check=True
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(lean)], input=archive, check=True)
    env = {k: v for k, v in os.environ.items() if k not in CLEARED}
    env.update(RESTORING)
    env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
    env["AGENT_ENGINE"] = "aider"
    ours, theirs = run_tree(ROOT, env), run_tree(str(lean), env)
    assert set(ours) == {"commits-its-work", "red-then-repaired", "red-to-the-end"}
    assert ours["commits-its-work"]["outcome"] == "pushed"  # the scenarios do what they say
    assert ours["red-then-repaired"]["counters"]["repair_cycles"] == 1
    assert ours["red-to-the-end"]["outcome"].startswith("PoisonError: red after")
    assert ours == theirs
