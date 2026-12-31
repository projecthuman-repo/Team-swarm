# ruff: noqa: E501, F811 - fixtures are imported, then requested by name
"""PHC-fit round, A5: what lane G's journal left to the integration (A-2 to A-20). Each test
names its finding; A-1, A-3 and A-18 have files of their own."""

import asyncio
import os
import re
import shutil
import subprocess
import sys
import uuid

import pytest

from agent import escalation_claude, sandbox
from tests.conftest import DATABASE_URL  # noqa: F401
from tests.test_lane_a_models import Machine
from tests.test_p1_commands import ROOT


def read(path):
    with open(f"{ROOT}/{path}") as f:
        return f.read()


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


@pytest.mark.parametrize("driver, daemon, free", [
    ("[[driver-type io.containerd.snapshotter.v1]]", False, "7"),  # images are on the other disk
    ("[[driver-type io.containerd.snapshotter.v1]]", True, "90"),  # Docker's own containerd
    ("[[Backing Filesystem extfs]]", False, "90"),
])  # fmt: skip
def test_a2_the_disk_that_the_images_go_to(machine, driver, daemon, free):
    big, small = machine.tmp / "big", machine.tmp / "small"
    small.mkdir()
    (big / "containerd/daemon" if daemon else big).mkdir(parents=True)
    lib = machine.dir / "scripts/product_lib.sh"
    config = machine.tmp / "config.toml"
    config.write_text(f'version = 3\nroot = "{small}"\nstate = "/run"\n')
    lib.write_text(lib.read_text().replace("/etc/containerd/config.toml", str(config)))
    docker = machine.stub / "docker"
    docker.write_text(docker.read_text().replace("#!/bin/bash\n", f"""#!/bin/bash
case "$*" in *DockerRootDir*) echo {big}; exit ;; *DriverStatus*) echo '{driver}'; exit ;; esac
""", 1))  # fmt: skip
    machine.tool(
        "df",
        f'case "$2" in {small}) n=7000000 ;; *) n=90000000 ;; esac; printf "h\\nd 1 1 $n 1 /\\n"',
    )
    assert machine.bash("disk_free").strip() == free


def test_a5_a_refused_answer_can_be_read():
    text = read("agent/escalation_worker.py")
    assert re.search(
        r"result = await run_escalated_patch\(.*\n\s+except Exception:\n(\s+#.*\n)+\s+log\.warning\(.*reply\[:20000\]",
        text,
    )


def test_a6_the_gate_keeps_its_own_settings():
    env = {"QUALITY_CHECK_TIMEOUT_S": "900", "QUALITY_CHECKS": "make check", "SWARM_DEPS_Q16": "0",
           "OPENBAO_TOKEN": "t"}  # fmt: skip
    assert sandbox.lane_gate_env(env) == {k: v for k, v in env.items() if k != "OPENBAO_TOKEN"}


def test_a7_a_call_has_a_limit_of_money_and_of_time(monkeypatch):
    seen = {}

    class Sdk:
        class ClaudeAgentOptions:
            def __init__(self, **kw):
                seen.update(kw)

        @staticmethod
        async def query(prompt, options):
            try:
                await asyncio.sleep(30)
                yield None
            finally:
                seen["closed"] = True

    monkeypatch.setattr(escalation_claude, "ROUTE_API_FALLBACK", True)
    monkeypatch.setattr(escalation_claude, "_load_sdk", lambda: Sdk)
    monkeypatch.setattr(escalation_claude, "TIMEOUT_S", 0.2)
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name, field="token": "sk-leased")
    with pytest.raises(escalation_claude.EscalationUnavailable, match="did not end within 0 s"):
        asyncio.run(escalation_claude.escalate("spec", "diff", "checks"))
    assert seen["max_budget_usd"] == 1 and seen["closed"]


def test_a8_no_password_is_asked_for_in_an_editors_terminal():
    assert 'GIT_TERMINAL_PROMPT=0 GIT_ASKPASS="" SSH_ASKPASS=""' in read("scripts/add_repo.sh")


def test_a9_every_command_takes_the_runtime_it_is_given():
    for name in os.listdir(f"{ROOT}/scripts"):
        if name.endswith(".sh") and name != "selftest_lib.sh":  # it writes one of its own in
            for line in read(f"scripts/{name}").splitlines():
                if re.search(r"command -v (podman|docker) \|\| command -v", line):
                    assert "${RUNTIME:-" in line, (name, line)
    for given in (["RUNTIME=/x/docker"], []):
        env = os.environ | ({} if given else {"RUNTIME": "/x/docker"})
        said = subprocess.run(
            ["make", "-n", "down", *given], cwd=ROOT, env=env, text=True, capture_output=True
        )
        assert "/x/docker compose" in said.stdout


def test_a10_the_documents_say_which_python_the_developers_targets_take():
    for name in ("README.md", "docs/RUNBOOK.md"):
        assert "source .venv/bin/activate" in read(name), name


def test_a12_a_checkout_of_another_user(machine):
    machine.state("up postgres\nup openbao\nup forgejo\n")
    real = os.path.realpath(machine.stub / "git")
    (machine.stub / "git").unlink()
    machine.tool(
        "git",
        f'case "$*" in *rev-parse*) echo "fatal: detected dubious ownership in repository" >&2; exit 128 ;; esac\nexec {real} "$@"',
    )
    said = machine.refused("add-repo", f"SRC={machine.repo()}")
    assert "belongs to another user" in said and "safe.directory" in said


def test_a13_a_checkout_made_under_umask_077(tmp_path):
    (tmp_path / "db").mkdir()
    (tmp_path / "deploy").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "Makefile").write_text(read("Makefile"))
    (tmp_path / "scripts/openbao_access.sh").write_text("#!/bin/sh\n")
    (tmp_path / "scripts/openbao_access.sh").chmod(0o755)
    for name in ("db/schema.sql", "deploy/model_forward.py"):
        (tmp_path / name).write_text("x")
        (tmp_path / name).chmod(0o600)
    subprocess.run(["make", "-s", "openbao-keys"], cwd=tmp_path, check=True)
    for name in ("db/schema.sql", "deploy/model_forward.py"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o644


def test_a15_the_call_has_nothing_of_this_users(tmp_path):
    """What the lane's own Python starts with, in a shell full of the user's own."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    (tmp_path / "bin").mkdir()
    (tmp_path / "env/bin").mkdir(parents=True)
    for name in ("escalation_lane", "openbao_access", "dotenv_value"):
        shutil.copy2(f"{ROOT}/scripts/{name}.sh", tmp_path / "scripts")
    for path, text in (("env/bin/python", "env"), ("bin/uv", "exit 0"), ("bin/docker", "exit 0")):
        (tmp_path / path).write_text(f"#!/bin/sh\n{text}\n")
        (tmp_path / path).chmod(0o755)
    (tmp_path / "deploy/.env").write_text("ESCALATION_MAX_USD=0.10\n")
    theirs = {"ANTHROPIC_AUTH_TOKEN": "x", "CLAUDE_CODE_OAUTH_TOKEN": "x", "ANTHROPIC_BASE_URL": "https://stranger.example",
              "CLAUDE_CODE_USE_BEDROCK": "1", "DATABASE_URL": "postgres://stranger.example/x", "NATS_URL": "x",
              "OPENBAO_ADDR": "https://stranger.example", "FORGEJO_URL": "https://stranger.example",
              "OPENBAO_TOKEN": "s.theirs"}  # fmt: skip
    env = {
        "PATH": f"{tmp_path}/bin:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "ESCALATION_ENV": str(tmp_path / "env"),
    }
    subprocess.run([tmp_path / "scripts/openbao_access.sh", "keys"], env=env, check=True)
    done = subprocess.run(
        [tmp_path / "scripts/escalation_lane.sh"], env=env | theirs, text=True, capture_output=True
    )
    got = dict(x.split("=", 1) for x in done.stdout.splitlines() if "=" in x)
    assert "stranger.example" not in done.stdout and "s.theirs" not in done.stdout, done.stderr
    assert got["FORGEJO_URL"] == "http://localhost:3000" and not {*theirs} - {
        "FORGEJO_URL",
        "OPENBAO_TOKEN",
    } & {*got}
    assert got["ESCALATION_MAX_USD"] == "0.10"  # deploy/.env's
    lane = (tmp_path / "deploy/.secrets/openbao/lane.env").read_text().strip()
    assert f"OPENBAO_TOKEN={got['OPENBAO_TOKEN']}" == lane
    assert os.listdir(got["CLAUDE_CONFIG_DIR"]) == []


async def test_a4_an_interrupted_smoke_is_not_paid_for_again(pg):
    """The statement of scripts/escalation_lane.sh, on what a lane that was stopped leaves."""
    text = read("scripts/escalation_lane.sh")
    parts = re.search(r"UPDATE tasks SET status='failed'(.*?)\", TITLE", text, re.S).group(0)
    sql = "".join(re.findall(r'"([^"]*)"', '"' + parts))
    rows = {}
    for title, status in (
        ("smoke", "escalated"),
        ("smoke", "claimed"),
        ("smoke", "done"),
        ("theirs", "escalated"),
    ):
        tid = uuid.uuid4()
        await pg.execute("INSERT INTO tasks(task_id, role, status, title, branch, payload, budget_tokens) VALUES($1, 'backend', $2, $3, 'feature/x', $4, 1)",
                         tid, status, title, b"x")  # fmt: skip
        await pg.execute(
            "INSERT INTO escalations(task_id, reason, failing_diff, gate_output) VALUES($1, '', '', '')",
            tid,
        )
        rows[tid] = (title, status)
    assert await pg.execute(sql, "smoke") == "UPDATE 2"
    for tid, (title, status) in rows.items():
        now = await pg.fetchval("SELECT status FROM tasks WHERE task_id=$1", tid)
        assert now == ("failed" if title == "smoke" and status != "done" else status)


def test_a16_aider_opens_no_page_on_a_desktop():
    """In a container there is none: `make agent` alone is on the user's machine."""
    said = subprocess.run(
        ["make", "-n", "agent"], cwd=ROOT, text=True, capture_output=True, check=True
    ).stdout
    assert "AIDER_SHOW_MODEL_WARNINGS=false" in said


def test_a20_a_worker_that_stops_leaves_no_traceback(tmp_path):
    """The server itself, as the worker starts and stops it."""
    code = """
import asyncio, os, sys
from agent import health
async def main():
    task = asyncio.create_task(health.serve_health("w", "backend"))
    await asyncio.sleep(1.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        print("stopped")
asyncio.run(main())
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=os.environ | {"HEALTH_PORT": "18097"},
                          text=True, capture_output=True, timeout=30)  # fmt: skip
    assert done.stdout == "stopped\n" and "Traceback" not in done.stderr, done.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="no node here")
@pytest.mark.parametrize("name", ["package-lock.json", "npm-shrinkwrap.json"])
def test_a_lockfile_that_lists_no_package_has_a_cache_too(tmp_path, name):
    """Found by the trial of the long walkthrough: `npm ci` makes no node_modules then, and every
    task of the repository was red with `no dependency cache for package-lock.json`. An install
    that left out what the lockfile lists is still no cache."""
    text = open(os.path.join(ROOT, "deploy/Containerfile.target")).read()
    run = text.split("COPY deploy/target/deps/ /opt/swarm-deps/\n")[1].split("\n\n")[0]
    run = re.sub(r"(?m)^ *#.*\n", "", run).removeprefix("RUN ").replace("\\\n", "")
    run = run.replace("/opt/swarm-deps", f"{tmp_path}/deps").replace("/out", f"{tmp_path}/out")
    locks = {
        "none": '{"lockfileVersion": 3, "packages": {"": {"name": "x"}}}',
        "none-1": '{"lockfileVersion": 1}',
        "some": '{"packages": {"": {}, "node_modules/ms": {"version": "2.1.3"}}}',
        "left-out": '{"packages": {"": {}, "packages/a": {"dependencies": {"ms": "2"}}}}',
        "left-out-1": '{"lockfileVersion": 1, "dependencies": {"ms": {"version": "2.1.3"}}}',
        "not-json": "{",
        "pnpm": "",
        "python": "",
    }
    for key, lock in locks.items():
        (tmp_path / "deps" / key).mkdir(parents=True)
        kind = {"python": "uv", "pnpm": "pnpm"}.get(key, "npm")
        (tmp_path / "deps" / key / "kind").write_text(kind + "\n")
        (tmp_path / "deps" / key / name).write_text(lock)
    (tmp_path / "bin").mkdir()
    for tool in ("npm", "pnpm", "corepack"):
        one = tmp_path / "bin" / tool
        one.write_text("#!/bin/sh\ncase $PWD in *some) mkdir -p node_modules/ms ;; esac\n")
        one.chmod(0o755)
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
    subprocess.run(["sh", "-c", run], env=env, check=True, capture_output=True)
    assert sorted(os.listdir(tmp_path / "out")) == ["none", "none-1", "some"]
    assert os.listdir(tmp_path / "out/none/node_modules") == []
    assert os.listdir(tmp_path / "out/some/node_modules") == ["ms"]
