# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Q16 (D-077) — guidance and settings: the swarm's AGENTS.override.md never
reaches a commit (C01); the target's own AGENTS.md has the bound first (C02);
an empty QUALITY_FAST_CHECK reaches the compose agents (C03); BLOCKED_EXIT=0 /
PROTECT_TESTS=0 take their rule out of the guidance too (C50)."""

import asyncio
import json
import os
import subprocess
import sys
import tomllib
import types

import pytest

from agent import agent_worker, sandbox
from tests.swarm_fixtures import BASE_FILES, FAKE_ENGINE, GIT_ENV, GIT_IDENTITY, git, make_remote
from tests.test_q0_scripted_engine import SLUGIFY, Budget, worker  # noqa: F401
from tests.test_q2_guidance_and_sampling import FIVE, ROOT, clone, reads, setup
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

# an allow-list .gitignore: its `!*.md` re-includes what .git/info/exclude ignores
ALLOW_LIST = "*\n!*/\n!*.py\n!*.md\n!*.toml\n!.gitignore\n"
OVERRIDE = "AGENTS.override.md"


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for name in ("SWARM_GUIDANCE_FILES", "SWARM_COMMIT_WORK", "ALLOW_EMPTY_CHANGE",
                 "BLOCKED_EXIT", "PROTECT_TESTS", "SWARM_MODEL_SETTINGS"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")


# --- C01: the override is never committed, measured, gated or pushed -------------


@pytest.fixture
def codex_flow(tmp_path, monkeypatch):
    """The real sandbox flow with AGENT_ENGINE=codex, the scripted engine in
    Codex's place, and a target whose .gitignore re-includes *.md."""
    bare = make_remote(tmp_path / "forge", files={**BASE_FILES, ".gitignore": ALLOW_LIST})
    script = tmp_path / "s.json"
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setattr(sandbox, "ENGINE", "codex")
    monkeypatch.setattr(
        sandbox, "engine_cmd", lambda message, extra=None: [sys.executable, FAKE_ENGINE, message]
    )
    monkeypatch.setenv("FAKE_ENGINE_SCRIPT", str(script))
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    return types.SimpleNamespace(bare=bare, play=lambda e: script.write_text(json.dumps(e)))


def pushed(bare, branch):
    files = git(bare, "ls-tree", "-r", "--name-only", branch, check=False).split()
    touching = git(bare, "log", "--format=%s", branch, "--", OVERRIDE, check=False).split()
    return files, touching


# (SWARM_COMMIT_WORK, the engine commits itself); with 0 only the engine's commits reach the branch
@pytest.mark.parametrize("commit_work, engine_commits", [("1", False), ("1", True), ("0", True)])
def test_the_override_is_never_pushed(codex_flow, monkeypatch, commit_work, engine_commits):
    monkeypatch.setenv("SWARM_COMMIT_WORK", commit_work)
    codex_flow.play([{"write": SLUGIFY, "commit": engine_commits, "tokens": "codex"}])
    task = new_task(title="add slugify")
    result = asyncio.run(sandbox.run_sandboxed_aider(task, "tok", budget=Budget()))
    files, touching = pushed(codex_flow.bare, result.branch)
    assert "slug.py" in files and OVERRIDE not in files
    assert touching == []  # no pushed commit carries it, Codex's own included
    assert (result.changed_files, result.changed_lines) == (2, 7)


def test_a_run_that_changes_nothing_is_red_and_never_pushed(codex_flow):
    codex_flow.play([{"print": "I looked around.", "tokens": "codex"}])
    task = new_task(title="add slugify")
    with pytest.raises(sandbox.PoisonError, match="no change produced"):
        asyncio.run(sandbox.run_sandboxed_aider(task, "tok", budget=Budget()))
    heads = git(codex_flow.bare, "branch", "--list", "--format=%(refname:short)").split()
    assert f"feature/{task.task_id}" not in heads


def test_the_measures_leave_the_override_out(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE", "codex")
    repo, base = clone(tmp_path, {"app.py": "x = 1\n", ".gitignore": ALLOW_LIST})
    work = tmp_path / "work"
    work.mkdir()

    async def flow():
        await sandbox.engine_setup(str(repo), str(work), GIT_ENV, base)
        assert (repo / OVERRIDE).exists()
        seen = (await sandbox.unchanged(str(repo), GIT_ENV, base),
                await sandbox.touched_paths(str(repo), GIT_ENV, base),
                await sandbox.workspace_diff(str(repo), GIT_ENV, base),
                await sandbox.commit_work(str(repo), GIT_ENV, new_task(title="t")))  # fmt: skip
        (repo / "app.py").write_text("x = 2\n")
        return seen, await sandbox.touched_paths(str(repo), GIT_ENV, base)

    (same, touched, diff, committed), after = asyncio.run(flow())
    assert (same, touched, diff, committed) == (True, [], "", False)
    assert after == ["app.py"]
    assert git(repo, "rev-parse", "HEAD").strip() == base


def test_the_fast_stage_never_sees_the_override(tmp_path, monkeypatch):
    """Reader of 38b9d36: changed_files (the fast stage's files) left it in, so
    a target's markdown check ran on the swarm's file and went red."""
    from tests.test_q5_checks_profile import PY, profile_toml, repo_at_base, tool

    monkeypatch.setattr(sandbox, "ENGINE", "codex")
    prof = profile_toml(fast=[{"run": tool("mdlint", 1), "files": ["**/*.md"]}],
                        full=[{"run": tool("tests")}])  # fmt: skip
    repo, base = repo_at_base(tmp_path, {".gitignore": ALLOW_LIST, "app.py": "x = 1\n",
                                         ".swarm/checks.toml": prof})  # fmt: skip
    work = tmp_path / "work"
    work.mkdir()
    env = {**GIT_ENV, "PATH": os.path.dirname(PY) + os.pathsep + os.environ["PATH"]}

    async def flow():
        await sandbox.engine_setup(str(repo), str(work), GIT_ENV, base)
        assert (repo / OVERRIDE).exists()
        (repo / "app.py").write_text("x = 2\n")
        files = await sandbox.changed_files(str(repo), GIT_ENV, base)
        return files, await sandbox.check_workspace(str(repo), env, "", {}, base)

    files, (green, out) = asyncio.run(flow())
    assert files == ["app.py"]
    assert green is True and "mdlint" not in out, out


def test_a_target_that_tracks_its_own_override_keeps_it_measured(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE", "codex")
    repo, base = clone(tmp_path, {OVERRIDE: "# theirs\n"})
    work = tmp_path / "work"
    work.mkdir()

    async def flow():
        await sandbox.engine_setup(str(repo), str(work), GIT_ENV, base)
        (repo / OVERRIDE).write_text("# theirs, changed\n")
        return await sandbox.touched_paths(str(repo), GIT_ENV, base)

    assert asyncio.run(flow()) == [OVERRIDE]


async def test_through_the_worker_the_task_is_done_without_the_override(pool, codex_flow, worker):
    codex_flow.play([{"write": SLUGIFY, "tokens": "codex"}])
    task = new_task(title="add slugify")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "done"
    files, _ = pushed(codex_flow.bare, f"feature/{task.task_id}")
    assert "slug.py" in files and OVERRIDE not in files


async def test_through_the_worker_no_change_fails(pool, codex_flow, worker):
    codex_flow.play([{"print": "I looked around.", "tokens": "codex"}])
    task = new_task(title="add slugify")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "failed"
    r = await row(pool, task)
    assert r["failure_reason"].startswith("no change produced")


# --- C02: the target's own AGENTS.md has the bound first --------------------------

TARGET = "# TARGET RULE: never touch db/\n" + "x" * (26 * 1024)  # fits 32 KiB, not beside ours


def test_codex_keeps_a_26_kib_target_agents_md(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.md": TARGET})
    setup(tmp_path, repo, base, engine="codex")
    text = (repo / OVERRIDE).read_text()
    assert "TARGET RULE" in text and text.rstrip().endswith("x" * 100)
    assert len(text.encode()) <= 32 * 1024
    with open(os.path.join(ROOT, "AGENTS.md")) as f:
        assert f.read().strip() in text  # the swarm's first file still fits


def test_aider_reads_a_26_kib_target_agents_md(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.md": TARGET})
    got = reads(setup(tmp_path, repo, base))
    assert got[-1] == str(repo / "AGENTS.md")
    assert sum(os.path.getsize(p) for p in got) <= 32 * 1024
    assert got[:-1] == [os.path.join(ROOT, n) for n in FIVE][: len(got) - 1]


def test_codex_reads_a_target_over_the_bound_itself(tmp_path):
    repo, base = clone(tmp_path, {"AGENTS.md": "# TARGET RULE\n" + "x" * (40 * 1024)})
    assert setup(tmp_path, repo, base, engine="codex") == []
    assert not (repo / OVERRIDE).exists()  # nothing shadows the target's AGENTS.md


# --- C03: QUALITY_FAST_CHECK keeps an empty value ---------------------------------


def test_an_empty_fast_check_reaches_the_compose_agents():
    with open(os.path.join(ROOT, "deploy", "agent-settings.toml"), "rb") as f:
        names = {s["name"]: s for s in tomllib.load(f)["setting"]}
    assert names["QUALITY_FAST_CHECK"]["keep_empty"] is True
    with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
        compose = f.read()
    assert 'QUALITY_FAST_CHECK: "${QUALITY_FAST_CHECK-ruff check --force-exclude}"' in compose
    echo = 'echo "${QUALITY_FAST_CHECK-ruff check --force-exclude}"'
    out = subprocess.run(["sh", "-c", echo], env={"QUALITY_FAST_CHECK": ""}, capture_output=True,
                         text=True)  # fmt: skip
    assert out.stdout == "\n"  # the same substitution: empty stays empty


# --- C50: a restoring switch takes its rule out of the guidance -------------------


def guidance_agents_md(tmp_path, engine="aider"):
    repo, base = clone(tmp_path)
    args = setup(tmp_path, repo, base, engine=engine)
    if engine == "codex":
        return (repo / OVERRIDE).read_text()
    (path,) = [p for p in reads(args) if os.path.basename(p) == "AGENTS.md"]
    assert not path.startswith(str(repo))  # never in the clone
    with open(path) as f:
        return f.read()


def test_by_default_the_engine_reads_agents_md_as_it_is(tmp_path):
    repo, base = clone(tmp_path)
    assert reads(setup(tmp_path, repo, base))[0] == os.path.join(ROOT, "AGENTS.md")


@pytest.mark.parametrize("engine", ["aider", "codex"])
def test_blocked_exit_0_gives_r21s_rule_7(tmp_path, monkeypatch, engine):
    monkeypatch.setenv("BLOCKED_EXIT", "0")
    text = guidance_agents_md(tmp_path, engine)
    assert "SWARM_BLOCKED.md" not in text
    assert sandbox.RULE7_BEFORE_Q7 in text
    assert "\n8. Existing tests and the repository's checks are read-only." in text


@pytest.mark.parametrize("engine", ["aider", "codex"])
def test_protect_tests_0_leaves_rule_8_out(tmp_path, monkeypatch, engine):
    monkeypatch.setenv("PROTECT_TESTS", "0")
    text = guidance_agents_md(tmp_path, engine)
    assert "Existing tests and the repository's checks are read-only" not in text
    assert "SWARM_BLOCKED.md" in text


def test_both_off_give_feature_lean_precise_agents_md(tmp_path, monkeypatch):
    old = subprocess.run(["git", "show", "fb32d6a:AGENTS.md"], cwd=ROOT, capture_output=True,
                         text=True)  # fmt: skip
    if old.returncode:
        pytest.skip("fb32d6a is not in this clone's history")
    monkeypatch.setenv("BLOCKED_EXIT", "0")
    monkeypatch.setenv("PROTECT_TESTS", "0")
    assert guidance_agents_md(tmp_path) == old.stdout
    with open(os.path.join(ROOT, "AGENTS.md")) as f:
        assert "SWARM_BLOCKED.md" in f.read()  # AGENTS.md itself is unchanged
