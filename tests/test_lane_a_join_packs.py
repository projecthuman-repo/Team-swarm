# ruff: noqa: E501, F811 - fixtures are imported, then requested by name
"""PHC-fit round, A5: lane B's packs and engine lanes with lane C's several repositories."""

import io
import os
import shutil
import subprocess
import uuid

import asyncpg
import pytest

from agent import acceptance, gate_entry, repos, sandbox, services
from agent.hosted import flow, lane, status
from agent.packs import runner, start
from agent.packs import status as pack_status
from agent.packs.forge import Forge, work_on
from ingest import engine_route, new_task
from tests.test_lane_b_engine_commands import lane as lane_tree  # noqa: F401
from tests.test_lane_b_engines import Queue
from tests.test_lane_b_packs_run import Refused, forge, pack_text, swarm  # noqa: F401
from tests.test_lane_c_commands import ROOT, tree  # noqa: F401
from tests.test_p1_commands import SPINE
from tests.test_r12_delivery import pool  # noqa: F401

SERVED = "swarm/sandbox-repo= swarm/other=other"
task_pb2 = lane.task_pb2


@pytest.fixture
def two(swarm, monkeypatch):
    monkeypatch.setenv("SWARM_REPOS", SERVED)
    monkeypatch.setenv("FORGEJO_REPO", "sandbox-repo")
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    return swarm


def goes_to(swarm, name):
    """What `make pack REPO=<name>` runs with."""
    work_on(f"swarm/{name}")
    swarm.fake.prefix = f"/api/v1/repos/swarm/{name}"
    swarm.forge = Forge("t")


# --- packs -------------------------------------------------------------------------------


@pytest.mark.parametrize("engine, queue", [
    ("", "swarm.tasks.repo.other.backend"), ("claude", "swarm.tasks.repo.other.engine.claude"),
])  # fmt: skip
async def test_a_prompt_goes_to_the_queue_of_its_own_repository(two, engine, queue):
    goes_to(two, "other")
    assert await two.pack(pack_text(n=1), engine=engine) == 0
    await two.tick()
    sent = await two.conn.fetchrow("SELECT subject, payload FROM outbox")
    task = task_pb2.Task.FromString(sent["payload"])
    assert sent["subject"] == queue
    assert (task.repo, task.queue, task.pack.repository) == ("swarm/other", "other", "swarm/other")


async def test_one_runner_looks_after_every_repository_that_is_served(two, monkeypatch):
    """However one of them is the active one: the packs of both go on."""
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name: "t")
    monkeypatch.setattr(runner, "LOCK", uuid.uuid4().int >> 66)
    schema, connect = await two.conn.fetchval("SELECT current_schema()"), asyncpg.connect
    monkeypatch.setattr(asyncpg, "connect", lambda url: connect(
        url, server_settings={"search_path": f"{schema}, public"}))  # fmt: skip
    seen = []

    async def advance(conn, forge, ask=None):
        seen.append((forge.repo, os.environ["FORGEJO_REPO"]))

    monkeypatch.setattr(runner, "advance", advance)
    await two.pack(pack_text(n=1))
    for _ in range(2):
        assert await runner.tick()
    assert seen == [("swarm/sandbox-repo", "sandbox-repo"), ("swarm/other", "other")] * 2
    monkeypatch.delenv("SWARM_REPOS")
    monkeypatch.setenv("FORGEJO_REPO", "sandbox-repo")
    assert await runner.tick() and seen[4:] == [("swarm/sandbox-repo", "sandbox-repo")]


async def test_a_pack_on_a_further_repository_does_not_stand_still(two, monkeypatch):
    goes_to(two, "other")
    await two.pack(pack_text(n=2))
    work_on("swarm/sandbox-repo")
    said = "\n".join(await pack_status.brief(two.conn))
    assert "ledger-1" in said and "stands still" not in said
    monkeypatch.setenv("SWARM_REPOS", "swarm/sandbox-repo=")  # it was taken out
    assert "stands still on swarm/other" in "\n".join(await pack_status.brief(two.conn))


async def test_pack_continue_finds_the_pack_wherever_it_is_served(two):
    goes_to(two, "other")
    await two.pack(pack_text(n=2), last="1")
    await two.tick()
    await two.merges()
    assert (await two.state())[0] == "held"
    work_on("swarm/sandbox-repo")  # another one was used last
    assert await start.go_on(two.conn, Forge("t"), "ledger-1") == 0
    assert (await two.state())[0] == "running"


async def test_a_pack_for_a_further_repository_says_how_it_gets_there(two):
    with pytest.raises(Refused, match="is for phc/other, .* REPO=swarm/other to run it there"):
        await two.pack(pack_text(n=1, head="repository: phc/other\n"))
    with pytest.raises(Refused, match="is for phc/none, .* make add-repo, or REPO="):
        await two.pack(pack_text(n=1, head="repository: phc/none\n"))


# --- engine lanes ------------------------------------------------------------------------


def of(repo, queue, engine="claude"):
    tid = str(uuid.uuid4())
    return task_pb2.Task(task_id=tid, role="backend", title="t", branch=f"feature/{tid}",
                         engine=engine, repo=repo, queue=queue)  # fmt: skip


async def insert(pool, task):
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, title, branch, budget_tokens, payload, "
        "engine, repo) VALUES($1, 'backend', 'pending', 't', $2, 1000, $3, $4, $5)",
        uuid.UUID(task.task_id), task.branch, task.SerializeToString(), task.engine,
        task.repo or None)  # fmt: skip


def test_an_engines_task_waits_in_the_queue_of_its_repository():
    ours, theirs = of("swarm/app", ""), of("swarm/other", "other")
    assert engine_route.routed("x", ours) == "swarm.tasks.engine.claude"
    assert engine_route.routed("x", theirs) == "swarm.tasks.repo.other.engine.claude"
    assert engine_route.durable_of("claude", "other") == "repo-other-engine-claude"
    # no worker of the agents listens there, and `make remove-repo` takes the consumer away
    roles = {repos.subject(role, "", "other") for role in repos.ROLES}
    assert engine_route.subject_of("claude", "other") not in roles
    assert engine_route.subject_of("claude", "other").startswith("swarm.tasks.repo.other.")


async def test_a_lane_of_a_further_repository_takes_its_tasks_and_no_other(pool, monkeypatch):
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    first, old, theirs = of("swarm/app", ""), of("", ""), of("swarm/other", "other")
    for task in (first, old, theirs):
        await insert(pool, task)

    class Empty(Queue):
        async def get_msg(self, stream, seq, subject, next):
            raise lane.NotFoundError

    async def queued():
        rows = await pool.fetch("SELECT subject, payload FROM outbox ORDER BY id")
        return [(r["subject"], task_pb2.Task.FromString(r["payload"]).task_id) for r in rows]

    monkeypatch.setenv("FORGEJO_REPO", "other")
    monkeypatch.setenv("SWARM_REPO_KEY", "other")
    queue = Empty()
    await lane.consumer(queue, "claude")
    made_ = queue.consumers["repo-other-engine-claude"]
    assert made_.filter_subject == "swarm.tasks.repo.other.engine.claude"
    # one without a note of its repository is the first one's
    assert await lane.find_lost(pool, queue, "claude") == 1
    assert await queued() == [("swarm.tasks.repo.other.engine.claude", theirs.task_id)]
    monkeypatch.setenv("FORGEJO_REPO", "app")
    monkeypatch.delenv("SWARM_REPO_KEY")
    assert await lane.find_lost(pool, Empty(), "claude") == 2
    assert {t for _, t in (await queued())[1:]} == {first.task_id, old.task_id}
    async with pool.acquire() as conn:  # and one that is given back returns to its own
        await flow.queue_again(conn, theirs, theirs.SerializeToString())
    assert (await queued())[-1] == ("swarm.tasks.repo.other.engine.claude", theirs.task_id)


async def test_status_says_whose_lane_is_missing(pg, monkeypatch):
    monkeypatch.setenv("SWARM_REPOS", "swarm/app= swarm/other=other")
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    for task in (of("swarm/app", ""), of("", ""), of("swarm/other", "other")):
        await insert(pg, task)
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    monkeypatch.setenv("FORGEJO_REPO", "app")
    await lane.Lane("claude", pg).shows()
    ours, theirs = await status.brief(pg)
    assert "engine claude: 2 tasks wait; a lane runs since" in ours
    assert ("engine claude on other: 1 task waits; no lane runs: make engine-lane ENGINE=claude "
            "REPO=other") in theirs  # fmt: skip


def test_the_hosted_routes_are_refused_for_a_further_repository(monkeypatch):
    """No worker listens there: the task would wait for ever."""
    monkeypatch.setenv("SWARM_REPOS", SERVED)
    monkeypatch.setenv("TASK_TITLE", "x")
    monkeypatch.setenv("TASK_LABELS", "tier:api")
    monkeypatch.setattr(new_task.sys, "stdin", io.StringIO())
    monkeypatch.setattr(new_task.sync, "OWNER", "swarm")
    monkeypatch.setattr(new_task.sync, "REPO", "other")
    monkeypatch.setattr(new_task, "label_ids", lambda *a: pytest.fail("it went on"))
    with pytest.raises(new_task.Refused, match="tier:api: .* the first repository, not other"):
        new_task.main()


# --- the commands ------------------------------------------------------------------------


def test_a_lane_is_started_for_the_repository_that_is_named(lane_tree, tmp_path):
    root = tmp_path / "tree"
    for name in ("repos_lib", "services_lib"):
        shutil.copy(f"{ROOT}/scripts/{name}.sh", root / "scripts")
    local = root / "deploy/.local"
    (local / "registry").mkdir(parents=True)
    (local / "registry/other").write_text("other\n")
    (local / "first-repo").write_text("app\n")
    (local / "used-repo").write_text("other\n")  # what a task was given to last
    (local / "services").mkdir()
    (local / "services/other").write_text("postgres,nats\n")
    (local / "services/app").write_text("\n")
    env = "HOSTED_ENGINES=claude\nFORGEJO_REPO=app\nAGENT_IMAGE=swarm-target-app:dev\n"
    env += "CHECK_SERVICES=postgres,nats\n"

    def lane(*words):
        code, said = lane_tree("ENGINE=claude", *words, env=env)
        assert code == 0, said
        return dict(x.split("=", 1) for x in said.splitlines() if "=" in x)

    names = ("FORGEJO_REPO", "SWARM_REPO_KEY", "AGENT_IMAGE", "CHECK_SERVICES")
    got = lane("REPO=other")
    assert [got[n] for n in names] == ["other", "other", "swarm-target-other:dev", "nats,postgres"]
    got = lane()  # the first one's, whichever was used last
    assert [got[n] for n in names] == ["app", "", "swarm-target-app:dev", ""]
    code, said = lane_tree("ENGINE=claude", "REPO=none", env=env)
    assert code and "REPO=none is not served here" in said


@pytest.fixture
def packs(tree):
    """`app` and `Lib.x` are served; the containers are stand-ins."""
    tree.two()
    shutil.copy2(f"{ROOT}/scripts/pack.sh", tree.dir / "scripts")
    shutil.copy2(f"{ROOT}/deploy/compose.packs.yaml", tree.dir / "deploy")
    (tree.tmp / "p.md").write_text("a pack\n")
    return tree


def test_a_pack_is_given_to_the_repository_that_is_named(packs):
    file = str(packs.tmp / "p.md")
    for repo, its in (("phc/Lib.x", "Lib.x"), ("app", "app")):
        subprocess.run(["bash", "scripts/pack.sh", "start"], cwd=packs.dir, capture_output=True,
                       env=packs.env | {"FILE": file, "REPO": repo})  # fmt: skip
        call = next(c for c in packs.calls().splitlines()[::-1] if "agent.packs start" in c)
        assert f"-e FORGEJO_REPO={its} " in call and f"--repo-name={its}" in call


@pytest.mark.parametrize("file", ["mk/lane-b.mk mk/lane-c.mk", "mk/lane-c.mk mk/lane-b.mk"])
def test_repo_on_the_command_line_reaches_the_script_and_a_shells_own_does_not(tmp_path, file):
    """GNU Make from 3.82 to 4.2 reads mk/*.mk in no particular order."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "mk").mkdir()
    for name in ("lane-b", "lane-c"):
        shutil.copy(f"{ROOT}/mk/{name}.mk", tmp_path / "mk")
    for name in ("pack", "engine_lane", "repos", "dotenv_value"):
        path = tmp_path / f"scripts/{name}.sh"
        path.write_text('#!/bin/bash\necho "REPO=[$REPO]"\n' if name != "dotenv_value" else "")
        path.chmod(0o755)
    (tmp_path / "Makefile").write_text(f"include {file}\n")
    env = {k: v for k, v in os.environ.items() if k not in ("REPO", "MAKEFLAGS")}
    for target in ("pack", "pack-check", "pack-write", "engine-lane", "repos"):
        for typed, shell, gets in ((["REPO=other"], {}, "other"), ([], {"REPO": "mine"}, ""),
                                   (["REPO=other"], {"REPO": "mine"}, "other")):  # fmt: skip
            said = subprocess.run(["make", "-s", target, *typed], cwd=tmp_path, env=env | shell,
                                  capture_output=True, text=True)  # fmt: skip
            assert said.stdout == f"REPO=[{gets}]\n", (target, typed, said.stderr)


# --- lane D's services beside what a pack names -------------------------------------------

NEEDS_IT = {
    "a.py": "x = 1\n",
    "tests/test_db.py": "import os\n\ndef test_there():\n    assert os.environ['DATABASE_URL']\n",
    ".swarm/checks.toml": '[[full]]\nrun = ["pytest", "-q"]\n[services.postgres]\n'
                          'env = { DATABASE_URL = "postgres://{host}:{port}/x" }\n',
}  # fmt: skip


async def test_a_named_test_has_the_services_of_the_profile(tmp_path, monkeypatch):
    import argparse
    import contextlib

    given = []

    @contextlib.asynccontextmanager
    async def beside(env):
        given.append(bool(services._WANTED.get()))
        yield {**env, "DATABASE_URL": "postgres://x"} if services._WANTED.get() else env

    monkeypatch.setattr(services, "beside", beside)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    repo = tmp_path / "r"
    for name, text in NEEDS_IT.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, text=True,
                          capture_output=True).stdout.strip()  # fmt: skip
    names = {"tests": ["tests/test_db.py::test_there"], "gates": ["full"],
             "allow_missing_gates": []}  # fmt: skip
    timings: dict = {}
    args = argparse.Namespace(repo=str(repo), base=base, verify_cmd="", accept=names)
    green, out = await gate_entry._gate(args, env, timings)
    assert green, out
    assert all(r["ok"] for r in timings["acceptance"]) and given.count(True) >= 2


async def test_a_service_that_is_away_gives_an_engines_task_back(monkeypatch):
    """The change is paid for: a fault of this machine does not end its task."""
    work = flow.Work.__new__(flow.Work)
    work.task, work.secret, work.engine = of("", ""), "t", "claude"
    work.result = sandbox.RunResult(branch="feature/x", first_pass_green=False)

    class Place:
        kept = "/x"

        async def change(self):
            return "a patch"

    async def session(*a):
        pass

    async def gate(*a, **kw):
        raise services.ServicesUnavailable("postgres does not answer")

    work.place, work.session = Place(), session
    monkeypatch.setattr(sandbox, "run_escalated_patch", gate)
    with pytest.raises(flow.GivenBack, match="postgres does not answer"):
        await work.until_green("x", "write")


def test_the_check_that_is_asked_is_the_repositorys_own(monkeypatch):
    asked = []

    def post(url, **kw):
        asked.append(url)
        raise acceptance.Unavailable("x")

    monkeypatch.setattr("requests.post", post)
    monkeypatch.delenv("GATE_CHECKER_URL", raising=False)
    monkeypatch.setenv("SWARM_REPOS", SERVED)
    for repo in ("swarm/sandbox-repo", "swarm/other"):
        work_on(repo)
        with pytest.raises(acceptance.Unavailable):
            acceptance.ask({"tests": ["a"]}, None)
    assert asked == [
        "http://gate-checker:8300/accept",
        "http://repo-other-gate-checker:8300/accept",
    ]
    monkeypatch.setenv("GATE_CHECKER_URL", "http://here:1")
    with pytest.raises(acceptance.Unavailable):
        acceptance.ask({"tests": ["a"]}, None)
    assert asked[-1] == "http://here:1/accept"


# --- the containers -----------------------------------------------------------------------


def test_a_further_check_knows_the_agents_gate_as_the_first_one_does(tree):
    tree.two()
    assert "SWARM_ACCEPTANCE" not in tree.yaml()
    tree.env |= {"SWARM_ACCEPTANCE": "0", "QUALITY_CHECKS": 'mypy "a $b"'}
    tree.bash("repos_compose")
    [line] = [x for x in tree.yaml().splitlines() if "SWARM_ACCEPTANCE" in x]
    assert 'SWARM_ACCEPTANCE: "0", QUALITY_CHECKS: "mypy \\"a $$b\\""' in line


def test_no_prompt_is_released_while_a_repository_is_taken_out(packs):
    shutil.copy2(f"{ROOT}/scripts/pack.sh", packs.dir / "scripts")
    packs.up()
    packs.also("up pack-runner")
    r = packs.make("remove-repo", "NAME=Lib.x")
    assert r.returncode == 0, r.stderr
    calls = packs.calls()
    down, count = calls.index("stop pack-runner"), calls.index("SELECT count(*) FROM tasks")
    assert down < count < calls.rindex("--no-deps pack-runner")
    packs.state(SPINE + "up pack-runner\nbusy Lib.x\n")
    assert packs.make("remove-repo", "NAME=app").returncode != 0
    assert "--no-deps pack-runner" in packs.calls()  # refused, and the packs go on


async def test_a_deleted_repository_leaves_no_pack_to_a_new_one_of_its_name(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    sql = open(f"{ROOT}/scripts/repos.sh").read()
    sql = sql.split("<< 'P'")[1].partition("\n")[2].split("\nP\n")[0]
    await swarm.conn.execute(sql.replace(":'repo'", "'swarm/sandbox-repo'"))
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 0
    assert await swarm.conn.fetchval("SELECT count(*) FROM tasks") == 1  # as history


def test_the_agents_of_the_api_tier_get_the_sockets_too(packs):
    shutil.copy2(f"{ROOT}/scripts/services_lib.sh", packs.dir / "scripts")
    packs.local("services/app", "postgres,nats\n")
    packs.local("services/Lib.x", "valkey\n")
    text = open(f"{ROOT}/scripts/api_tier.sh").read().split('case "${1:-}" in')[0]
    (packs.dir / "scripts/api_part.sh").write_text(text + "services_beside; echo $FILE_API\n")
    said = subprocess.run(["bash", "scripts/api_part.sh"], cwd=packs.dir, env=packs.env, text=True,
                          capture_output=True)  # fmt: skip
    assert "-f deploy/.local/compose.api-services.yaml" in said.stdout, said.stderr
    got = packs.local("compose.api-services.yaml")
    assert '  api-agent-review: { volumes: ["check-nats:/run/services/nats:ro", ' \
           '"check-postgres:/run/services/postgres:ro"] }' in got  # fmt: skip
    assert "valkey" not in got
