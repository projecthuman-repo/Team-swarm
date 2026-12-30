"""Lane C, C1: several repositories at once — whose a task is, where it waits, who may
run it. The commands are in tests/test_lane_c_commands.py; both on a running swarm:
docs/loop/lane-c/product-evidence.tsv."""

import asyncio
import io
import os
import re
import types
import uuid

import pytest

from agent import agent_worker, delivery, escalation, model_turns, planner, repos
from ingest import forgejo_issue_sync as sync
from scripts import dlq_triage, forgejo_admin, render_gates
from tests.test_p1_tasks import ingesting, issue  # noqa: F401
from tests.test_p2_gates import PROFILE, Forgejo
from tests.test_r12_delivery import Message, insert, new_task, pool, row, worker  # noqa: F401
from tests.test_r12_nats import js_server  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
task_pb2 = agent_worker.task_pb2
TWO = "swarm/app= swarm/Lib.x=lib-x-42"


@pytest.fixture(autouse=True)
def nobody_said(monkeypatch):
    for name in ("SWARM_REPOS", "SWARM_REPO_KEY", "FORGEJO_REPO", "FORGEJO_OWNER"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def lib(monkeypatch):
    """This process works for the second repository."""
    monkeypatch.setenv("SWARM_REPO_KEY", "lib-x-42")
    monkeypatch.setenv("FORGEJO_REPO", "Lib.x")


async def sent(pool):  # noqa: F811
    rows = await pool.fetch("SELECT subject, payload FROM outbox ORDER BY id")
    return [(r["subject"], task_pb2.Task.FromString(r["payload"])) for r in rows]


# --- names ------------------------------------------------------------------------------


def test_the_first_repository_keeps_every_name_it_had():
    assert repos.subject("backend") == "swarm.tasks.backend"
    assert repos.subject("backend", "gpu") == "swarm.tasks.backend.gpu"
    assert repos.durable("backend", "gpu") == "backend-gpu"
    task = new_task()
    assert repos.stamp(task) is task and not task.repo and not task.queue
    assert repos.subject_of(task) == "swarm.tasks.backend"
    assert repos.served() == {} and repos.key_of("swarm/anything") == ""


def test_a_further_one_has_queues_no_other_consumer_reads(lib):
    assert repos.subject("review", "gpu", "lib-x-42") == "swarm.tasks.repo.lib-x-42.review.gpu"
    assert repos.durable("review", "gpu", "lib-x-42") == "repo-lib-x-42-review-gpu"
    task = repos.stamp(new_task())
    assert (task.repo, task.queue) == ("swarm/Lib.x", "lib-x-42")
    assert repos.subject_of(task) == "swarm.tasks.repo.lib-x-42.backend"


def test_a_repository_nobody_serves_is_refused(monkeypatch):
    monkeypatch.setenv("SWARM_REPOS", TWO)
    assert [repos.key_of(r) for r in ("swarm/app", "swarm/lib.X")] == ["", "lib-x-42"]
    monkeypatch.setenv("FORGEJO_REPO", "other")  # nor when this process is told of it
    with pytest.raises(repos.UnknownRepository, match="make add-repo"):
        repos.key_of("swarm/other")


def test_make_task_opens_no_issue_where_nobody_works(monkeypatch):
    """After the add-repo that it advises, the next pass would make a second task of it."""
    from ingest import new_task as command

    monkeypatch.setattr(command, "_call", lambda *a, **kw: pytest.fail("it asked Forgejo"))
    monkeypatch.setenv("TASK_TITLE", "Do it")
    monkeypatch.setenv("SWARM_REPOS", "swarm/app= swarm/Lib.x=lib-x")
    monkeypatch.setattr(command.sync, "OWNER", "swarm")
    monkeypatch.setattr(command.sync, "REPO", "old")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    monkeypatch.setattr("agent.openbao.lease_secret", lambda _: "tok")
    with pytest.raises(command.Refused, match="no worker serves swarm/old: make add-repo"):
        command.main()


def test_the_list_says_the_key_not_the_process(monkeypatch):
    """`FORGEJO_REPO=Lib.x make dlq-replay` knows the name and the list, not the key."""
    monkeypatch.setenv("FORGEJO_REPO", "Lib.x")
    assert repos.key_of("swarm/Lib.x") == ""  # one repository, whatever its name: as in 4.4
    monkeypatch.setenv("SWARM_REPOS", TWO)
    assert repos.key_of("swarm/Lib.x") == "lib-x-42" and repos.key_of("swarm/app") == ""


def test_a_key_is_a_plain_word(monkeypatch):
    for bad in ("a.b", "*", ">", "A", "-a", "a" * 51):
        monkeypatch.setenv("SWARM_REPO_KEY", bad)
        with pytest.raises(SystemExit):
            repos.key()


def test_the_role_is_the_one_of_the_queue():
    assert repos.role_of("swarm.tasks.repo.lib-x-42.triage", "backend") == "triage"
    assert repos.role_of("swarm.tasks.repo.lib-x-42.review.gpu", "backend") == "review"
    for first in ("swarm.tasks.frontend", "swarm.tasks.backend.gpu", "", None):
        assert repos.role_of(first, "backend") == "backend"


# --- who may run it ---------------------------------------------------------------------


@pytest.mark.parametrize("repo,env,runs", [
    ("", {}, True),
    ("", {"FORGEJO_REPO": "app"}, True),  # a task of 4.4 has no note
    ("swarm/app", {"FORGEJO_REPO": "App"}, True),
    ("swarm/sandbox-repo", {}, True),  # what a worker without a setting works on
    ("swarm/app", {}, False),
    ("swarm/lib", {"FORGEJO_REPO": "app"}, False),
    ("other/app", {"FORGEJO_REPO": "app"}, False),
])  # fmt: skip
def test_a_worker_knows_its_own(monkeypatch, repo, env, runs):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert (repos.foreign(new_task(repo=repo)) == "") is runs


async def test_a_task_of_another_repository_is_never_run(pool, worker, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FORGEJO_REPO", "app")
    ran = []

    async def step(task):
        ran.append(task)

    worker.step = step
    task = new_task(repo="swarm/lib", queue="lib")
    await insert(pool, task)
    m = Message(task)
    assert await agent_worker.process(pool, m) == "failed"
    now = await row(pool, task)
    assert not ran and now["status"] == "failed" and m.verbs() == ["term"]
    assert "swarm/lib's and this worker serves swarm/app" in now["failure_reason"]


async def test_the_escalation_lane_does_not_run_it_either(pool, monkeypatch):  # noqa: F811
    from agent import escalation_worker

    monkeypatch.setenv("FORGEJO_REPO", "app")
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    task = new_task(repo="swarm/lib", queue="lib")
    await insert(pool, task, status="claimed", claimed_by="me")
    await pool.execute("INSERT INTO escalations(task_id, reason, failing_diff, gate_output) "
                       "VALUES($1, 'r', 'd', 'o')", uuid.UUID(task.task_id))  # fmt: skip

    async def asked(*a):
        raise AssertionError("the model was asked")

    assert not await escalation_worker.handle(pool, task, asked, lambda n: "t", holder="me")
    assert "this worker serves swarm/app" in (await row(pool, task))["failure_reason"]


# --- into its queue, and back into it ---------------------------------------------------


async def test_an_issue_goes_into_the_queue_of_its_repository(ingesting, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SWARM_REPOS", TWO)
    for name in ("app", "Lib.x"):
        monkeypatch.setattr(sync, "REPO", name)
        found = [issue(1, labels=("swarm-ready", "role:frontend"))]
        assert await sync.ingest(found) == 1 and await sync.ingest(found) == 0
    out = await sent(ingesting)
    assert [(subject, task.repo, task.queue) for subject, task in out] == [
        ("swarm.tasks.frontend", "swarm/app", ""),
        ("swarm.tasks.repo.lib-x-42.frontend", "swarm/Lib.x", "lib-x-42"),
    ]
    rows = await ingesting.fetch("SELECT repo FROM tasks ORDER BY created_at")
    assert [r["repo"] for r in rows] == ["swarm/app", "swarm/Lib.x"]


def test_the_pass_goes_on_past_one_it_cannot_read(monkeypatch):
    import requests

    monkeypatch.setenv("SWARM_REPOS", "swarm/gone=gone swarm/app=")
    monkeypatch.setattr(sync, "OWNER", "swarm")
    monkeypatch.setattr(sync, "REPO", "app")
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name: "t")
    done = []

    def issues(token):
        if sync.REPO == "gone":
            raise requests.HTTPError("404")
        return ["one"]

    async def ingest(found):
        done.append((sync.REPO, found))
        return len(found)

    monkeypatch.setattr(sync, "fetch_swarm_ready_issues", issues)
    monkeypatch.setattr(sync, "ingest", ingest)
    with pytest.raises(SystemExit, match="not read: swarm/gone"):
        sync.main()
    assert done == [("app", ["one"])]


async def test_given_again_it_goes_to_its_own(pool, lib, monkeypatch):  # noqa: F811
    """The last delivery given back, the escalation lane, a subtask."""
    task = repos.stamp(new_task(tier="gpu"))
    await insert(pool, task, status="claimed", claimed_by=agent_worker.WORKER_ID)
    monkeypatch.setattr(model_turns, "turns", lambda: 1)
    await agent_worker.give_back(pool, Message(task), task, delivery.MAX_DELIVER)
    await pool.execute("UPDATE tasks SET status='claimed', claimed_by='me'")
    assert await escalation.hand_off(pool, task, "r", "d", "o", "backend", holder="me")
    await planner.emit_subtasks(pool, task.task_id,
                                [{"role": "review", "title": "s", "verify_cmd": "v"}])  # fmt: skip
    own = "swarm.tasks.repo.lib-x-42"
    subjects = [s for s, _ in await sent(pool) if s != "swarm.events.agent"]
    assert subjects == [f"{own}.backend.gpu", f"{own}.escalation", f"{own}.review"]
    assert await pool.fetchval("SELECT repo FROM tasks WHERE title='s'") == "swarm/Lib.x"


@pytest.mark.parametrize("served,goes", [
    ("", "swarm.tasks.repo.lib-x-42.backend"),  # nobody says: where it was
    (TWO, "swarm.tasks.repo.lib-x-42.backend"),
    ("swarm/Lib.x=", "swarm.tasks.backend"),  # it is the first one now
    ("swarm/app=", None),
])  # fmt: skip
async def test_a_replay_finds_the_queue_of_today(pool, monkeypatch, served, goes):  # noqa: F811
    if served:
        monkeypatch.setenv("SWARM_REPOS", served)
    task = new_task(repo="swarm/Lib.x", queue="lib-x-42")
    await insert(pool, task, status="failed")
    await pool.execute("UPDATE tasks SET payload=$1", task.SerializeToString())
    if goes is None:
        with pytest.raises(dlq_triage.ReplayRefused, match="no worker serves swarm/Lib.x"):
            await dlq_triage.replay_task_by_id(pool, task.task_id)
        assert (await row(pool, task))["status"] == "failed" and not await sent(pool)
        return
    assert await dlq_triage.replay_task_by_id(pool, task.task_id) == goes
    [(subject, message)] = await sent(pool)
    assert subject == goes and repos.subject_of(message) == goes


async def test_a_message_of_4_4_is_replayed_where_its_row_belongs(pool, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SWARM_REPOS", TWO)
    task = new_task()  # such a message names no repository
    await insert(pool, task, status="failed")
    await pool.execute("UPDATE tasks SET payload=$1, repo='swarm/Lib.x'", task.SerializeToString())
    await dlq_triage.replay_task_by_id(pool, task.task_id)
    [(subject, message)] = await sent(pool)
    assert subject == "swarm.tasks.repo.lib-x-42.backend" and message.repo == "swarm/Lib.x"


@pytest.mark.parametrize("served,goes", [
    (None, "swarm.tasks.repo.lib-x-42.backend.gpu"),
    ("swarm/Lib.x=", "swarm.tasks.backend.gpu"),
    ("swarm/app=", None),
])  # fmt: skip
async def test_a_replay_by_sequence_does_too(pool, monkeypatch, served, goes):  # noqa: F811
    task = new_task(repo="swarm/Lib.x", queue="lib-x-42", tier="gpu")
    await insert(pool, task, status="failed")

    class Server:
        def jetstream(self):
            return self

        async def get_msg(self, stream, seq):
            return types.SimpleNamespace(
                data=task.SerializeToString(), subject=repos.subject_of(task)
            )

        async def drain(self):
            pass

    class Kept:  # the pool of this test outlives the command
        def __getattr__(self, name):
            return getattr(pool, name)

        async def close(self):
            pass

    async def give(what, *a, **k):
        return what

    monkeypatch.setattr(dlq_triage.asyncpg, "create_pool", lambda *a, **k: give(Kept()))
    monkeypatch.setattr(dlq_triage.nats, "connect", lambda *a, **k: give(Server()))
    if served:
        monkeypatch.setenv("SWARM_REPOS", served)
    if goes is None:
        with pytest.raises(dlq_triage.ReplayRefused, match="no worker serves"):
            await dlq_triage.replay(7)
        assert (await row(pool, task))["status"] == "failed" and not await sent(pool)
        return
    await dlq_triage.replay(7)
    [(subject, _)] = await sent(pool)
    assert subject == goes and (await row(pool, task))["status"] == "pending"


def test_a_message_of_an_escalation_queue_goes_back_to_the_role():
    assert repos.back_to_role("swarm.tasks.escalation", "review") == "swarm.tasks.review"
    assert repos.back_to_role("swarm.tasks.repo.a.escalation", "review") == (
        "swarm.tasks.repo.a.review")  # fmt: skip
    assert repos.back_to_role("swarm.tasks.backend.gpu", "backend") == "swarm.tasks.backend.gpu"


async def test_a_red_task_asks_where_it_belongs(pool, monkeypatch):  # noqa: F811
    from agent import forgejo_issues

    asked = []

    def call(method, url, **kw):
        asked.append((method, url))
        answer = [{"id": 5, "name": "needs-human"}] if method == "GET" else {"number": 9}
        return types.SimpleNamespace(json=lambda: answer, raise_for_status=lambda: None,
                                     status_code=200)  # fmt: skip

    monkeypatch.setattr(forgejo_issues.requests, "request", call, raising=False)
    monkeypatch.setattr(forgejo_issues.requests, "get", lambda url, **k: call("GET", url))
    monkeypatch.setattr(forgejo_issues.requests, "post", lambda url, **k: call("POST", url))
    for repo in ("swarm/lib", None):
        task = new_task()
        await insert(pool, task, status="failed")
        await pool.execute("UPDATE tasks SET repo=$1 WHERE repo IS NULL AND triaged_at IS NULL",
                           repo)  # fmt: skip
        assert await dlq_triage.triage_failed(pool, "t") == 1
    opened = [url.split("/repos/")[1] for method, url in asked if method == "POST"]
    assert opened == ["swarm/lib/issues", "swarm/sandbox-repo/issues"]


async def test_a_repository_that_is_gone_keeps_no_other_task_waiting(pool, monkeypatch):  # noqa: F811
    import requests

    from agent import forgejo_issues

    opened = []

    def issue_in(token, title, body, of=None):
        if of == "swarm/gone":
            raise requests.HTTPError(response=types.SimpleNamespace(status_code=404))
        opened.append((of, "swarm/gone" in body))
        return len(opened)

    monkeypatch.setattr(forgejo_issues, "open_needs_human_issue", issue_in)
    for repo in ("swarm/gone", "swarm/app"):
        task = new_task()
        await insert(pool, task, status="failed")
        await pool.execute("UPDATE tasks SET repo=$2 WHERE task_id=$1",
                           uuid.UUID(task.task_id), repo)  # fmt: skip
    assert await dlq_triage.triage_failed(pool, "t") == 2
    assert opened == [(None, True), ("swarm/app", False)]


async def test_the_lesson_is_read_where_the_issue_is(pool, monkeypatch):  # noqa: F811
    """The number alone is another issue in every other repository."""
    import requests

    from scripts import triage_lessons

    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    issues, tasks = {}, {}
    for number, repo in enumerate(("swarm/app", "swarm/gone", "swarm/4.4"), 1):
        task = tasks[repo] = new_task()
        await insert(pool, task, status="failed")
        await pool.execute("UPDATE tasks SET repo=$2, triaged_at=now(), triage_issue=$3 WHERE "
                           "task_id=$1", uuid.UUID(task.task_id), repo, number)  # fmt: skip
        issues["swarm/sandbox-repo", number] = ("[failed] task " + str(uuid.uuid4()) + ": x",
                                                "a stranger's")  # fmt: skip
    issues["swarm/app", 1] = (f"[failed] task {tasks['swarm/app'].task_id}: x", "the answer")
    # where the triage opens it when Forgejo has the repository no more, and 4.4 always did
    for number, repo in ((2, "swarm/gone"), (3, "swarm/4.4")):
        issues["swarm/sandbox-repo", number] = (
            f"[failed] task {tasks[repo].task_id}: x", f"the answer {number}")  # fmt: skip
    issues["swarm/4.4", 3] = ("Add slugify", "merged pull request 3")

    def get(url, **kw):
        repo, _, rest = url.split("/repos/")[1].partition("/issues/")
        number, _, comments = rest.partition("/")
        found = issues.get((repo, int(number)))
        if found is None:
            raise requests.HTTPError(response=types.SimpleNamespace(status_code=404))
        answer = [{"body": found[1]}] if comments else {"state": "closed", "title": found[0]}
        return types.SimpleNamespace(json=lambda: answer, raise_for_status=lambda: None)

    monkeypatch.setattr(requests, "get", get)
    assert await triage_lessons.learn(pool, "t") == 3
    texts = [r["text"] for r in await pool.fetch("SELECT text FROM lessons")]
    assert sorted(t.split("comment: ")[1] for t in texts) == [
        "the answer", "the answer 2", "the answer 3"]  # fmt: skip
    del issues["swarm/app", 1]
    await pool.execute("DELETE FROM lessons")
    assert await triage_lessons.learn(pool, "t") == 2  # the stranger's is none


@pytest.mark.parametrize("title, body, more, learnt", [
    ("Add slugify", "Task `{}`\nIt adds slugify.", {"pull_request": {"merged": True}}, 0),
    ("[failed] task {}: x", "", {"pull_request": {}}, 1),  # Forgejo has the key in issues: null
    ("I wrote it anew", "Task `{}` ended `failed`.\n", {"pull_request": None}, 1),
    ("I wrote it anew", "Task `{}`\nis mentioned", {}, 0),
])  # fmt: skip
async def test_the_tasks_own_pull_request_is_no_triage_issue(
    pool,  # noqa: F811
    monkeypatch, title, body, more, learnt
):  # fmt: skip
    import requests

    from scripts import triage_lessons

    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    task = new_task()
    await insert(pool, task, status="failed")
    await pool.execute("UPDATE tasks SET repo='swarm/app', triaged_at=now(), triage_issue=3")

    def get(url, **kw):
        if "/swarm/app/" not in url:
            raise requests.HTTPError(response=types.SimpleNamespace(status_code=404))
        answer = {"state": "closed", "title": title.format(task.task_id),
                  "body": body.format(task.task_id), **more}  # fmt: skip
        if url.endswith("/comments"):
            answer = [{"body": "LGTM"}]
        return types.SimpleNamespace(json=lambda: answer, raise_for_status=lambda: None)

    monkeypatch.setattr(requests, "get", get)
    assert await triage_lessons.learn(pool, "t") == learnt


@pytest.mark.parametrize("before, after, again", [
    ("Lib.x", "lib.x", 0), ("lib.x", "Lib.x", 0), ("Lib.x", "lib-x", 2),
])  # fmt: skip
async def test_a_name_in_other_letters_is_the_same_repository(
    ingesting,  # noqa: F811
    monkeypatch, before, after, again
):  # fmt: skip
    """Taken out and added again as `lib.x`: its issues had their tasks."""
    issues = [issue(n) for n in (1, 2)]
    for name, new in ((before, 2), (after, again), (after, 0)):
        monkeypatch.setenv("SWARM_REPOS", f"swarm/{name}=k")
        monkeypatch.setattr(sync, "REPO", name)
        assert await sync.ingest(issues) == new


async def test_a_deleted_one_leaves_the_next_of_its_name_nothing(ingesting, monkeypatch):  # noqa: F811
    """What `make remove-repo DATA=delete` asks the database, from scripts/repos.sh itself."""
    text = open(f"{ROOT}/scripts/repos.sh").read().split("<< 'S'")[1]
    sql = text.partition("\n")[2].split("\nS\n")[0]
    monkeypatch.setenv("SWARM_REPOS", "swarm/Lib.x=k swarm/other=o")
    for name in ("Lib.x", "other"):
        monkeypatch.setattr(sync, "REPO", name)
        assert await sync.ingest([issue(1)]) == 1
    await ingesting.execute("UPDATE tasks SET status='failed'")
    await ingesting.execute(sql.replace(":'repo'", "'swarm/lib.X'"))
    rows = await ingesting.fetch("SELECT repo, ext_id, triaged_at IS NULL AS open FROM tasks "
                                 "ORDER BY repo")  # fmt: skip
    assert [(r["repo"], r["open"]) for r in rows] == [
        ("swarm/Lib.x (deleted)", False), ("swarm/other", True)]  # fmt: skip
    assert rows[0]["ext_id"].startswith("deleted:")
    assert await sync.ingest([issue(1)]) == 0  # the other one's
    monkeypatch.setattr(sync, "REPO", "Lib.x")
    assert await sync.ingest([issue(1)]) == 1  # another repository, another issue 1


# --- the consumers ----------------------------------------------------------------------


class Stream:
    def __init__(self):
        self.made, self.read = {}, []

    async def add_consumer(self, stream, config):
        assert stream == "SWARM_TASKS"
        self.made[config.durable_name] = config

    async def pull_subscribe(self, subject, durable):
        on = self.made[durable].filter_subjects if durable in self.made else [subject]
        assert on[0] == subject
        self.read.append((durable, on))
        return subject


async def test_a_further_worker_reads_its_four_roles_and_the_first_ones_nothing(monkeypatch):
    js = Stream()
    assert await repos.subscriptions(js, ["default"]) == [] and not js.made
    monkeypatch.setenv("SWARM_REPO_KEY", "app")
    await repos.subscriptions(js, ["gpu", "default"])
    assert js.read == [
        (f"repo-app-tasks{name}", [f"swarm.tasks.repo.app.{r}{tier}" for r in repos.ROLES])
        for name, tier in (("-gpu", ".gpu"), ("", ""))]  # fmt: skip


class Enough(Exception):
    pass


async def works(monkeypatch, js, messages):
    """agent_worker.main() on `js` until `messages` of them were taken: [(role, task)]."""
    took = []

    async def nothing(*a, **k):
        return types.SimpleNamespace(jetstream=lambda: js)

    async def consume(_, m):
        took.append((agent_worker.ROLE, m.data.decode()))
        await m.ack()
        if len(took) == messages:
            raise Enough

    monkeypatch.setattr(agent_worker, "ROLE", "backend")
    monkeypatch.setattr(agent_worker, "stop_on_sigterm", lambda: None)
    monkeypatch.setattr(agent_worker, "serve_health", nothing)
    monkeypatch.setattr(agent_worker, "consume", consume)
    monkeypatch.setattr(agent_worker.asyncpg, "create_pool", nothing)
    monkeypatch.setattr(agent_worker.nats, "connect", nothing)
    with pytest.raises(Enough):  # one that reads another queue would wait for ever
        await asyncio.wait_for(agent_worker.main(), 60)
    return took


async def test_its_worker_takes_what_was_given_first(js_server, monkeypatch):  # noqa: F811
    """The worker's own loop on a real server: its queue alone, in order, each task in its
    role; the first repository's tasks stay where they are."""
    monkeypatch.setenv("SWARM_REPO_KEY", "app")
    given = [("triage", "1"), ("backend", "2"), ("review", "3"), ("backend", "4")]
    await js_server.publish("swarm.tasks.backend", b"the first repository's")
    for role, name in given:
        await js_server.publish(f"swarm.tasks.repo.app.{role}", name.encode())
    assert await works(monkeypatch, js_server, 4) == given
    left = await js_server.pull_subscribe("swarm.tasks.backend", durable="backend")
    [m] = await left.fetch(1, timeout=5)
    assert m.data == b"the first repository's"
    await m.ack()


async def test_the_first_ones_agents_read_what_they_always_did(js_server, monkeypatch):  # noqa: F811
    await js_server.publish("swarm.tasks.repo.app.backend", b"a further one's")
    await js_server.publish("swarm.tasks.backend", b"mine")
    assert await works(monkeypatch, js_server, 1) == [("backend", "mine")]


async def test_the_consumers_are_the_bootstraps(js_server, monkeypatch):  # noqa: F811
    """On a real server: the settings of scripts/bootstrap_jetstream.sh, a second worker
    joins the same consumer, and a removed repository leaves none behind."""
    monkeypatch.setattr(delivery, "TASK_ACK_WAIT_S", 2.0)  # what js_server bootstrapped with
    monkeypatch.setenv("NATS_URL", os.environ["NATS_TEST_URL"])
    monkeypatch.setenv("SWARM_REPO_KEY", "app")
    subs = await repos.subscriptions(js_server, ["default"])
    await repos.subscriptions(js_server, ["default"])
    first = (await js_server.consumer_info("SWARM_TASKS", "backend")).config
    mine = (await js_server.consumer_info("SWARM_TASKS", "repo-app-tasks")).config
    for name in ("ack_policy", "ack_wait", "max_deliver", "max_ack_pending", "deliver_policy",
                 "backoff", "replay_policy"):  # fmt: skip
        assert getattr(mine, name) == getattr(first, name), name
    await js_server.publish("swarm.tasks.repo.app.review", b"x")
    [m] = await subs[0].fetch(1, timeout=5)
    assert m.data == b"x" and repos.role_of(m.subject, "backend") == "review"
    await m.ack()
    assert await repos.forget("ap") == 0 and await repos.forget("app") == 1
    left = {c.name for c in await js_server.consumers_info("SWARM_TASKS")}
    assert "backend" in left and not [n for n in left if n.startswith("repo-")]


# --- the local check --------------------------------------------------------------------


def test_the_job_asks_the_checker_its_runner_was_given():
    text = render_gates.render(PROFILE)
    assert 'url="http://${GATE_CHECKER:-gate-checker}:8300/check/$NUMBER"' in text
    assert '-O - "$url"' in text


def test_a_workflow_of_4_4_is_renewed_only_where_it_must_be(monkeypatch, capsys):
    old = render_gates.render(PROFILE).replace("${GATE_CHECKER:-gate-checker}", "gate-checker")

    class Api(Forgejo):
        def __call__(self, method, path, missing_ok=False, json=None):
            if method == "PUT":
                assert json["sha"] == "blob"
                method = "POST"
            got = super().__call__(method, path, missing_ok, json)
            return got | {"sha": "blob"} if isinstance(got, dict) and "content" in got else got

    api = Api({".swarm/checks.toml": PROFILE, render_gates.PATH: old})
    forgejo_admin.on(api)
    assert api.files[render_gates.PATH] == old  # the first repository's: as it was
    monkeypatch.setenv("SWARM_REPO_KEY", "app")
    forgejo_admin.on(api)
    assert api.files[render_gates.PATH] == render_gates.render(PROFILE)
    assert api.rule["enable_push"] is False
    capsys.readouterr()
    api.calls.clear()
    forgejo_admin.on(api)
    assert api.calls == [] and capsys.readouterr().out == ""


# --- status -----------------------------------------------------------------------------


async def test_status_shows_one(pool, monkeypatch, capsys):  # noqa: F811
    from scripts import swarm_status

    class Quiet:
        def get(self, path, **kw):
            return None

        def pages(self, path, **kw):
            return []

    for n, (repo, status) in enumerate([
        (None, "pending"), ("swarm/app", "failed"), ("swarm/lib", "claimed"),
        ("swarm/lib", "failed"), ("swarm/old", "done"), ("swarm/old", "failed"),
        ("swarm/x (deleted)", "failed"),
    ]):  # fmt: skip
        task = new_task()
        await insert(pool, task, status=status)
        await pool.execute("UPDATE tasks SET repo=$2, title=$3 WHERE task_id=$1",
                           uuid.UUID(task.task_id), repo, f"title-{n}")  # fmt: skip
    monkeypatch.setattr(swarm_status, "turns", lambda: asyncio.sleep(0, []))

    async def seen(served, repo):
        monkeypatch.setattr(swarm_status, "SERVED", served)
        monkeypatch.setattr(swarm_status, "REPO", repo)
        await swarm_status.overview(pool, Quiet())
        out = capsys.readouterr().out
        return sorted(re.findall(r"title-(\d)", out)), out

    both = ["swarm/app", "swarm/lib"]
    titles, out = await seen(both, "swarm/app")
    assert titles == ["0", "1"] and out.count(" is red: ") == 1
    assert "other repositories: lib 1 under way, 1 wait for a human" in out
    titles, out = await seen(both, "swarm/lib")
    assert titles == ["2", "3"]
    assert "other repositories: app 1 under way, 1 wait for a human" in out
    assert "old" not in out  # it was taken out: `make repos` says what is served
    titles, out = await seen(["swarm/app"], "swarm/app")  # one repository: as in 4.4
    assert titles == list("0123456") and "other repositories" not in out
    assert out.count(" is red: ") == 3  # nobody has to look at what was deleted


async def test_one_tasks_pull_request_is_its_own(pool, monkeypatch, capsys):  # noqa: F811
    from scripts import swarm_status

    class Asked:
        def get(self, path, **kw):
            pulls.append(f"{swarm_status.REPO}{path}")

    monkeypatch.setattr(swarm_status, "turns", lambda: asyncio.sleep(0, []))
    monkeypatch.setattr(swarm_status, "SERVED", ["swarm/app", "swarm/Lib.x"])
    for repo, asks in ((None, ["swarm/app/pulls/3"]), ("swarm/lib.X", ["swarm/Lib.x/pulls/3"]),
                       ("swarm/old", [])):  # fmt: skip
        pulls: list[str] = []
        monkeypatch.setattr(swarm_status, "REPO", "swarm/Lib.x")  # the one used last
        task = new_task()
        await insert(pool, task, status="done")
        await pool.execute("UPDATE tasks SET repo=$2, pr_number=3 WHERE task_id=$1",
                           uuid.UUID(task.task_id), repo)  # fmt: skip
        await swarm_status.one(pool, Asked(), task.task_id)
        assert pulls == asks, repo


def test_what_a_message_says_is_in_the_checked_in_code():
    text = open(f"{ROOT}/proto/swarm/v1/task.proto").read()
    text = re.search(r"^message Task \{(.*?)^\}", text, re.M | re.S)[1]  # PackPrompt counts anew
    numbers = [int(n) for n in re.findall(r"= (\d+);", text)]
    assert len(numbers) == len(set(numbers))
    fields = {f.name: f.number for f in task_pb2.Task.DESCRIPTOR.fields}
    assert (fields["repo"], fields["queue"]) == (16, 17)
