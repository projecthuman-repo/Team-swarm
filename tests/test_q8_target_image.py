# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q8 — the agent can build and test the target's stack.

In the session: the cache is selected by the lockfile's hash; a lockfile
without a cache, and a change to the dependencies, fail the task at once;
with Node present, the whole gate (a `tsc --noEmit` types stage and Node's
built-in test runner) runs on the committed TypeScript fixture. The image
build itself is a `make verify-integration` step (scripts/target_image_smoke.sh).
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

from agent import agent_worker, gate_entry, sandbox, sealed_gate
from tests.swarm_fixtures import git, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "ts-target")


def fixture_files() -> dict[str, str]:
    out = {}
    for dirpath, _, names in os.walk(FIXTURE):
        for name in names:
            full = os.path.join(dirpath, name)
            with open(full) as f:
                out[os.path.relpath(full, FIXTURE)] = f.read()
    return out


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def lock_key() -> str:
    with open(os.path.join(FIXTURE, "package-lock.json"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


@pytest.fixture
def ts_remote(scripted, tmp_path, monkeypatch):
    bare = make_remote(tmp_path / "ts", files=fixture_files())
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    scripted.bare = bare
    return bare


@pytest.fixture(scope="session")
def node_cache(tmp_path_factory):
    """A real cache for the fixture's lockfile: `npm ci` (TypeScript only)."""
    if not (shutil.which("node") and shutil.which("npm")):
        pytest.skip("Node is not present here; the image step runs it (verify-integration)")
    root = tmp_path_factory.mktemp("deps")
    work = root / lock_key()
    work.mkdir()
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(os.path.join(FIXTURE, name), work / name)
    out = subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=work,
                         capture_output=True, text=True, timeout=300)  # fmt: skip
    if out.returncode != 0:
        pytest.skip(f"npm ci could not fetch TypeScript here: {out.stderr[-300:]}")
    return root


# --- cache selection ------------------------------------------------------------------


def test_the_cache_is_selected_by_the_lockfiles_hash(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    reqs = "requests==2.32.3\n"
    files = {"web/package.json": "{}\n", "web/package-lock.json": '{"lockfileVersion": 3}\n',
             "requirements.txt": reqs, "app.py": "x = 1\n"}  # fmt: skip
    for path, content in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    root = tmp_path / "deps"
    (root / sha(files["web/package-lock.json"]) / "node_modules" / "typescript").mkdir(parents=True)
    (root / sha(reqs) / "venv" / "bin").mkdir(parents=True)
    (root / sha("another lock\n") / "node_modules").mkdir(parents=True)  # not this one
    env = asyncio.run(sandbox.prepare_dependencies(str(repo), {"PATH": "/usr/bin"}, base,
                                                   str(root)))  # fmt: skip
    link = repo / "web" / "node_modules"
    assert link.is_symlink()
    assert os.readlink(link) == str(root / sha(files["web/package-lock.json"]) / "node_modules")
    assert env["PATH"].split(os.pathsep)[0] == str(root / sha(reqs) / "venv" / "bin")
    assert env["VIRTUAL_ENV"] == str(root / sha(reqs) / "venv")
    assert git(repo, "status", "--porcelain") == ""  # the link is never part of the change


def test_a_lockfile_without_a_cache_is_named(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n")
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\nversion = '0'\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    with pytest.raises(sandbox.DependencyError, match="no dependency cache for uv.lock"):
        asyncio.run(sandbox.prepare_dependencies(str(repo), {}, base, str(tmp_path / "deps")))


async def test_no_cache_fails_the_task_at_once(pool, scripted, ts_remote, worker, monkeypatch,
                                               tmp_path):  # fmt: skip
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(tmp_path / "empty-deps"))
    scripted.play([{"write": {"src/x.ts": "export const x = 1;\n"}}])
    task = new_task()
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "failed"
    r = await row(pool, task)
    assert r["failure_reason"] == "no dependency cache for package-lock.json"
    assert scripted.prompts() == []  # the engine never ran: not a repair cycle


async def test_a_dependency_change_fails_the_task_at_once(pool, scripted, ts_remote, worker,
                                                          monkeypatch, tmp_path):  # fmt: skip
    root = tmp_path / "deps"
    (root / lock_key() / "node_modules").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(root))
    pkg = json.loads(fixture_files()["package.json"])
    pkg["devDependencies"]["left-pad"] = "1.3.0"
    scripted.play([{"write": {"package.json": json.dumps(pkg)}}])
    task = new_task()
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "failed"
    r = await row(pool, task)
    assert r["failure_reason"] == "dependency change needs a rebuilt target image: package.json"
    assert len(scripted.prompts()) == 1 and r["repair_cycles"] == 0


def test_without_a_deps_root_nothing_changes(monkeypatch):
    monkeypatch.delenv("SWARM_DEPS_ROOT", raising=False)
    assert sandbox.deps_root() == ""  # not a target image: the flow before


# --- the whole gate on the TypeScript fixture (Node present) -----------------------


MAX = {
    "src/max.ts": "export function max(values: number[]): number {\n"
                  "  return Math.max(...values);\n}\n",
    "test/max.test.ts": 'import { test } from "node:test";\nimport { strictEqual } from '
                        '"node:assert";\nimport { max } from "../src/max.js";\n\n'
                        'test("max", () => {\n  strictEqual(max([1, 3, 2]), 3);\n});\n',
}  # fmt: skip


async def test_the_typescript_gate_runs_tsc_and_node_test(pool, scripted, ts_remote, worker,
                                                          monkeypatch, node_cache):  # fmt: skip
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(node_cache))
    monkeypatch.setenv("PATH", os.path.dirname(shutil.which("node")) + os.pathsep
                       + os.environ["PATH"])  # fmt: skip
    scripted.play([{"write": MAX}])
    task = new_task(title="add max")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "done"
    r = await row(pool, task)
    assert r["first_pass_green"] is True and isinstance(r["gate_types_ms"], int)
    branch = f"feature/{task.task_id}"
    assert "Math.max" in git(scripted.bare, "show", f"{branch}:src/max.ts")
    assert git(scripted.bare, "show", f"{branch}:node_modules", check=False) == ""  # not pushed


async def test_a_type_error_is_red_in_the_types_stage_and_full_does_not_run(
    pool, scripted, ts_remote, worker, monkeypatch, node_cache
):
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(node_cache))
    monkeypatch.setenv("PATH", os.path.dirname(shutil.which("node")) + os.pathsep
                       + os.environ["PATH"])  # fmt: skip
    wrong = {**MAX, "src/max.ts": "export function max(values: number[]): number {\n"
             "  return 'not a number';\n}\n"}  # fmt: skip
    scripted.play([{"write": wrong}, {"write": MAX}])
    task = new_task(title="add max")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "done"
    repair = scripted.prompts()[1]
    assert "node_modules/typescript/bin/tsc --noEmit" in repair and "TS2322" in repair
    assert "--test" not in repair  # the full stage did not run
    assert (await row(pool, task))["repair_cycles"] == 1


# --- the build ------------------------------------------------------------------------


def test_the_build_context_and_command(tmp_path):
    work = tmp_path / "t"
    shutil.copytree(FIXTURE, work)
    git(work, "init", "-q")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "x")
    context = tmp_path / "ctx"
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "target_image.py"),
                          str(work), "--tag", "t:1", "--context-only", str(context)],
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    deps = context / "deploy" / "target" / "deps" / lock_key()
    assert sorted(os.listdir(deps)) == ["kind", "package-lock.json", "package.json"]
    assert (deps / "kind").read_text() == "npm\n"
    line = next(x for x in out.splitlines() if " build " in x)
    for part in ("deploy/Containerfile.target", "AGENT_IMAGE=swarm-agent:dev",
                 "NODE_VERSION=22", "WITH_NODE=1", "-t t:1"):  # fmt: skip
        assert part in line


def test_an_unsupported_toolchain_stops_the_build(tmp_path):
    work = tmp_path / "t"
    (work / ".swarm").mkdir(parents=True)
    (work / ".swarm" / "checks.toml").write_text('[toolchain]\ngo = "1.23"\n')
    git(work, "init", "-q")
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "target_image.py"),
                          str(work), "--context-only", str(tmp_path / "c")],
                         capture_output=True, text=True)  # fmt: skip
    assert out.returncode != 0
    assert "toolchain go is not supported in this round" in (out.stderr + out.stdout)


def test_the_containerfile_ships_node_without_npm():
    with open(os.path.join(ROOT, "deploy", "Containerfile.target")) as f:
        text = f.read()
    final = text.split("# --- the target image")[1]
    assert "COPY --from=node-runtime /out/bin/ /usr/local/bin/" in final
    assert "npm" not in final.replace("never npm", "")  # npm stays in the builder stages
    assert "ENV SWARM_DEPS_ROOT=/opt/swarm-deps" in final and "USER swarm" in final


# --- AGENT_IMAGE ----------------------------------------------------------------------


def test_agents_run_agent_image_when_set(tmp_path):
    from tests.test_r19_agent_limits import _clean_env, compose_cli

    docker = compose_cli()
    cmd = [docker, "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml"), "-f",
           os.path.join(ROOT, "deploy", "compose.agent-image.yaml"), "--profile", "swarm",
           "config", "--format", "json"]  # fmt: skip
    env = _clean_env(AGENT_IMAGE="swarm-target-x:dev")
    services = json.loads(subprocess.run(cmd, env=env, capture_output=True, text=True,
                                         check=True).stdout)["services"]  # fmt: skip
    for name in ("agent-backend", "agent-frontend", "agent-review", "agent-triage"):
        assert services[name]["image"] == "swarm-target-x:dev" and "build" not in services[name]
    up = subprocess.run(["make", "--no-print-directory", "-n", "up"], cwd=ROOT,
                        env=_clean_env(AGENT_IMAGE="swarm-target-x:dev"), capture_output=True,
                        text=True, check=True).stdout  # fmt: skip
    assert "-f deploy/compose.agent-image.yaml" in up
    plain = subprocess.run(["make", "--no-print-directory", "-n", "up"], cwd=ROOT,
                           env=_clean_env(), capture_output=True, text=True,
                           check=True).stdout  # fmt: skip
    assert "compose.agent-image" not in plain


def test_the_sealed_gate_follows_agent_image(monkeypatch):
    monkeypatch.delenv("ESCALATION_GATE_IMAGE", raising=False)
    monkeypatch.delenv("AGENT_IMAGE", raising=False)
    assert sealed_gate.image() == "swarm-agent:dev"
    monkeypatch.setenv("AGENT_IMAGE", "swarm-target-x:dev")
    assert sealed_gate.image() == "swarm-target-x:dev"
    monkeypatch.setenv("ESCALATION_GATE_IMAGE", "explicit:1")
    assert sealed_gate.image() == "explicit:1"


def test_the_sealed_gates_entry_prepares_the_caches(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("x==1\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(tmp_path / "none"))
    args = types.SimpleNamespace(repo=str(repo), base=base, verify_cmd="")
    green, out = asyncio.run(gate_entry._gate(args, dict(os.environ), {}))
    assert green is False and out == "no dependency cache for requirements.txt"


def test_the_fail_to_pass_run_sees_the_caches_on_the_base(tmp_path, monkeypatch):
    """Without them a new test 'fails on the base' only because node_modules
    is missing there — a bug fix would prove nothing."""
    code = "import os, sys; sys.exit(0 if os.path.isdir('node_modules/typescript') else 1)"
    probe = [sys.executable, "-c", code]
    profile = f'[tests]\npaths = ["test/**"]\nrun = {json.dumps(probe)}\n'
    lock = '{"lockfileVersion": 3}\n'
    repo = tmp_path / "repo"
    for path, content in {".swarm/checks.toml": profile, "package.json": "{}\n",
                          "package-lock.json": lock}.items():  # fmt: skip
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "test").mkdir()
    (repo / "test" / "new.test.js").write_text("// new\n")
    root = tmp_path / "deps"
    (root / sha(lock) / "node_modules" / "typescript").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(root))
    work = tmp_path / "work"
    work.mkdir()
    failed, out = asyncio.run(sandbox.fails_on_base(str(repo), dict(os.environ), base,
                                                    ["test/new.test.js"], str(work)))  # fmt: skip
    assert failed is False, out  # the probe found the cache in the scratch worktree
