# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G8 (D-084) — the equivalence test sees what
§7 claims.

C48: tests/equivalence_driver.py ran a custom engine command (so engine_setup
gave nothing and aider's argv was never built), kept only each call's prompt,
and ran only the sandbox: SWARM_GUIDANCE_FILES, SWARM_MODEL_SETTINGS,
SWARM_ARCHITECT, the push's flags and the worker's database writes were never
compared. Now the driver runs the real aider path (an `aider` on PATH runs the
scripted engine), records every command the sandbox runs, and with a database
runs each scenario through agent_worker.process too. With every switch of the
round restored the two trees are equal at both levels; the one difference the
driver found — Q3's `git diff --numstat` with nothing to read it — is gone
with SWARM_ROUND_METRICS=0, SWARM_OPEN_PR=0 and one candidate.
"""

import os
import subprocess
import sys

import pytest

from agent import escalation_worker, sandbox
from tests.conftest import DATABASE_URL
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY
from tests.test_q16_equivalence import CLEARED, LEAN_PRECISE, RESTORING, ROOT, run_tree
from tests.test_r11_flow import GOOD_PATCH
from tests.test_r12_delivery import Message, new_task, pool, row  # noqa: F401

GUIDANCE = "AGENTS.md,identity.md,user.md,guardrails.md,karpathy-guidelines.md"
# the switches the old driver could not tell apart, at their round values
ROUND = {
    "SWARM_GUIDANCE_FILES": GUIDANCE,
    "SWARM_MODEL_SETTINGS": "1",
    "SWARM_ARCHITECT": "0",
    "SWARM_PUSH_FORCE": "1",
    "SWARM_ROUND_METRICS": "1",
    "SWARM_CHECKS_PROFILE": "1",
}
TASK = "00000000-0000-4000-8000-000000000001"  # the driver's task


class Budget:
    async def spend(self, n):
        pass

    async def spent(self):
        return 0


def driver_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in CLEARED}
    env.update(RESTORING)
    env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
    env["AGENT_ENGINE"] = "aider"
    env.update(extra)
    return env


def lean_precise(tmp_path) -> str:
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
    return str(lean)


def flags(seen: dict) -> list[str]:
    return [a for a in seen["argv"][0] if a.startswith("--")]


def pushes(seen: dict) -> list[list[str]]:
    return [c["cmd"] for c in seen["commands"] if c["cmd"][:2] == ["git", "push"]]


async def test_the_restoring_switches_give_lean_precises_worker(pg, tmp_path):
    """Both trees, every scenario, through agent_worker.process: the message's
    acks, the task row's written columns, the outbox events, aider's argv,
    every command, the remote — equal."""
    lean = lean_precise(tmp_path)
    env = driver_env(EQUIVALENCE_DATABASE_URL=DATABASE_URL)
    ours, theirs = run_tree(ROOT, env), run_tree(lean, env)
    worker = {name: seen["worker"] for name, seen in ours.items()}
    assert [(w["outcome"], w["acks"][0][0]) for w in worker.values()] == [
        ("done", "ack"), ("done", "ack"), ("failed", "term"),
    ]  # fmt: skip
    assert worker["red-then-repaired"]["row"]["repair_cycles"] == 1
    assert [e["event"]["kind"] for e in worker["red-to-the-end"]["outbox"]] == ["FAILED"]
    assert "--architect" in flags(worker["commits-its-work"])
    assert ours == theirs


async def test_the_driver_sees_each_switch(pg):
    """The round's values of the switches the old driver could not see change
    what it prints: aider's flags, the push, the environment, the commands and
    the row (without the fix there is no argv, command or worker to compare)."""
    one = {"EQUIVALENCE_DATABASE_URL": DATABASE_URL, "EQUIVALENCE_SCENARIOS": "commits-its-work"}
    restored = run_tree(ROOT, driver_env(**one))["commits-its-work"]
    changed = run_tree(ROOT, driver_env(**one, **ROUND))["commits-its-work"]
    assert flags(restored) == ["--yes-always", "--no-analytics", "--architect", "--model",
                               "--editor-model", "--message"]  # fmt: skip
    assert "--architect" not in flags(changed)
    assert {"--read", "--model-settings-file"} <= set(flags(changed))
    for seen in (restored, restored["worker"]):
        assert pushes(seen) == [["git", "push", "-u", "origin", f"feature/{TASK}"]]
    for seen in (changed, changed["worker"]):
        assert pushes(seen) == [["git", "push", "--force", "-u", "origin", f"feature/{TASK}"]]
    assert all("GIT_NO_REPLACE_OBJECTS" not in c["env"] for c in restored["commands"])
    assert all(c["env"].get("GIT_NO_REPLACE_OBJECTS") == "1" for c in changed["commands"])
    numstat = [c for c in changed["commands"] if "--numstat" in c["cmd"]]
    assert numstat and not [c for c in restored["commands"] if "--numstat" in c["cmd"]]
    assert "changed_files" not in restored["worker"]["row"]
    assert (changed["worker"]["row"]["changed_files"], restored["worker"]["outcome"]) == (2, "done")


@pytest.fixture
def ran(monkeypatch):
    """Every command agent.sandbox._run is given, as it is given."""
    seen = []
    real = sandbox._run

    async def recorded(cmd, *args, **kwargs):
        seen.append(list(cmd))
        return await real(cmd, *args, **kwargs)

    monkeypatch.setattr(sandbox, "_run", recorded)
    return seen


def numstats(ran) -> list[list[str]]:
    return [c for c in ran if "--numstat" in c]


@pytest.fixture
def restoring(monkeypatch):
    for name, value in RESTORING.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    "reader",
    [
        None,
        {"SWARM_ROUND_METRICS": "1"},
        {"SWARM_OPEN_PR": "1"},
        {"SPECULATIVE_CANDIDATES": "2"},
    ],  # fmt: skip
)
async def test_the_change_is_measured_only_for_a_reader(scripted, restoring, ran, monkeypatch,
                                                        reader):  # fmt: skip
    for name, value in (reader or {}).items():
        monkeypatch.setenv(name, value)
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    result = await sandbox.run_sandboxed_aider(new_task(), "tok", budget=Budget())
    if reader is None:  # as feature/lean-precise: no measure, nothing to read it
        assert numstats(ran) == [] and result.changed_files is None
    else:
        assert len(numstats(ran)) == 1 and (result.changed_files, result.changed_lines) == (2, 7)


@pytest.mark.parametrize("metrics", ["0", "1"])
async def test_the_lane_measures_the_change_only_for_a_reader(pool, monkeypatch, tmp_path, ran,
                                                              metrics):  # fmt: skip
    from tests.test_q4_pull_requests import seed_remote
    from tests.test_r20_claim_lost import staged

    monkeypatch.setenv("SWARM_ROUND_METRICS", metrics)
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    seed_remote(tmp_path, monkeypatch)
    task = await staged(pool)

    async def escalate(spec, diff, out):
        return GOOD_PATCH

    assert await escalation_worker.process(pool, Message(task), escalate, lambda n: "lane-tok")
    r = await row(pool, task)
    assert r["status"] == "done"
    assert len(numstats(ran)) == int(metrics)  # SWARM_OPEN_PR=0 here (conftest)
    assert (r["changed_files"] is not None) == (metrics == "1")
