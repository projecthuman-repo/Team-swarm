"""Product round P1: from an issue to a task that ends, and what `status` says of it."""

import asyncio
import io
import json
import os
import sys
import time
import uuid

import pytest

from agent import agent_worker, budget, delivery, model_turns, pull_requests
from ingest import forgejo_issue_sync as sync
from ingest import new_task as command
from tests.test_r12_delivery import Message, insert, new_task, pool, row, worker  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)


class Valkey:
    """The few commands model_turns uses, in memory; keys expire by a clock the test moves."""

    def __init__(self):
        self.lists, self.keys, self.now = {}, {}, 0.0

    async def set(self, key, value, ex=None):
        self.keys[key] = (str(value).encode(), self.now + ex if ex else None)

    async def get(self, key):
        value, until = self.keys.get(key, (None, None))
        return None if value is None or (until is not None and until <= self.now) else value

    async def exists(self, key):
        return int(await self.get(key) is not None)

    async def delete(self, key):
        self.keys.pop(key, None)

    async def expire(self, key, seconds):
        pass

    async def incrbyfloat(self, key, amount):
        await self.set(key, float(await self.get(key) or 0) + amount)

    async def rpush(self, name, item):
        self.lists.setdefault(name, []).append(item.encode())

    async def lpush(self, name, item):
        self.lists.setdefault(name, []).insert(0, item.encode())

    async def lrange(self, name, start, stop):
        items = self.lists.get(name, [])
        return items[start:] if stop == -1 else items[start : stop + 1]

    async def lrem(self, name, count, item):
        item = item if isinstance(item, bytes) else item.encode()
        if item in self.lists.get(name, []):
            self.lists[name].remove(item)


@pytest.fixture
def db(monkeypatch):
    fake = Valkey()
    monkeypatch.setattr(budget, "client", lambda: fake)
    monkeypatch.setattr(model_turns, "POLL_S", 0.01)
    monkeypatch.setattr(model_turns, "GRACE_S", 0.1)
    monkeypatch.setenv("MODEL_TURNS", "1")
    return fake


# --- turns at the model ------------------------------------------------------------------


@pytest.mark.parametrize("slots", [1, 2])
async def test_no_more_engines_than_turns_in_the_order_they_came(db, monkeypatch, slots):
    monkeypatch.setenv("MODEL_TURNS", str(slots))
    running, most, order = 0, 0, []

    async def run(name):
        nonlocal running, most
        async with model_turns.turn(name):
            running += 1
            most = max(most, running)
            order.append(name)
            await asyncio.sleep(0.05)
            running -= 1

    jobs = []
    for name in ("a", "b", "c", "d"):
        jobs.append(asyncio.create_task(run(name)))
        await asyncio.sleep(0.005)
    await asyncio.gather(*jobs)
    assert most == slots and order == ["a", "b", "c", "d"]
    assert db.lists[model_turns.QUEUE] == []


async def test_a_turn_whose_worker_died_is_passed_on(db):
    await db.rpush(model_turns.QUEUE, "dead:1")  # nobody keeps it alive
    async with asyncio.timeout(5):
        async with model_turns.turn("b"):
            pass


async def test_a_failed_or_cancelled_run_gives_its_turn_up(db):
    with pytest.raises(RuntimeError):
        async with model_turns.turn("a"):
            raise RuntimeError
    async with model_turns.turn("b"):
        waiting = asyncio.create_task(model_turns.turn("c").__aenter__())
        await asyncio.sleep(0.03)
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        assert len(db.lists[model_turns.QUEUE]) == 1


@pytest.mark.parametrize("loss", ["the list", "the signs of life"])
async def test_whoever_is_at_work_keeps_the_turn_when_valkey_forgets(db, monkeypatch, loss):
    monkeypatch.setattr(model_turns, "ALIVE_S", 0.16)  # a beat every 0.04 s
    running = most = 0

    async def run(name):
        nonlocal running, most
        async with model_turns.turn(name):
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.4)
            running -= 1

    jobs = [asyncio.create_task(run("a"))]
    await asyncio.sleep(0.02)
    jobs += [asyncio.create_task(run("b")), asyncio.create_task(run("c"))]
    await asyncio.sleep(0.05)
    if loss == "the list":
        db.lists.clear()
    db.keys.clear()
    await asyncio.gather(*jobs)
    assert most == 1


async def test_a_finished_run_survives_a_valkey_that_is_gone(db):
    async def gone(*a):
        raise ConnectionError("valkey is away")

    async with model_turns.turn("a"):
        db.lrem = gone


async def test_waiting_is_not_time_worked(db):
    async def first():
        async with model_turns.turn("a"):
            await asyncio.sleep(0.3)

    running = asyncio.create_task(first())
    await asyncio.sleep(0.02)
    start = time.monotonic()
    async with model_turns.turn("waited"):
        await asyncio.sleep(0.05)
    await model_turns.add_worked("waited", time.monotonic() - start)
    await running
    assert 0.04 < await model_turns.worked("waited") < 0.2


async def test_without_turns_nothing_is_asked(monkeypatch):
    monkeypatch.delenv("MODEL_TURNS", raising=False)
    monkeypatch.setattr(budget, "client", lambda: pytest.fail("Valkey was asked"))
    async with model_turns.turn("a"):
        pass


async def test_the_engine_runs_in_its_turn():
    text = open(os.path.join(ROOT, "agent", "sandbox.py")).read()
    turn = text.index("async with model_turns.turn(")
    assert text.index("await _run(cmd, repo, env, TASK_TIMEOUT_S", turn) - turn < 250


# --- a task ends -------------------------------------------------------------------------


class Last(Message):
    def __init__(self, task, delivered):
        super().__init__(task)
        self.metadata.num_delivered = delivered


@pytest.mark.parametrize("turns,delivered,status,verb", [
    ("1", 5, "failed", "term"), ("1", 4, "pending", "nak"), ("0", 5, "pending", "nak"),
])  # fmt: skip
async def test_the_last_delivery_ends_the_task(pool, worker, db, monkeypatch, turns, delivered,  # noqa: F811
                                               status, verb):  # fmt: skip
    monkeypatch.setenv("MODEL_TURNS", turns)
    task = new_task()
    await insert(pool, task)

    async def slow(task):
        raise TimeoutError("aider exceeded 3600s")

    worker.step = slow
    m = Message(task)
    monkeypatch.setattr(delivery, "info", lambda m: (1, delivered))
    await agent_worker.process(pool, m)
    now = await row(pool, task)
    assert (now["status"], m.verbs()) == (status, [verb])
    if status == "failed":
        assert "gave up after 5 deliveries" in now["failure_reason"]
        assert "aider exceeded 3600s" in now["failure_reason"]
    else:
        assert now["last_error"] == "aider exceeded 3600s"


@pytest.mark.parametrize("turns,delivered,again", [("1", 5, 1), ("1", 4, 0), ("0", 5, 0)])
async def test_a_task_stopped_on_its_last_delivery_is_queued_again(
    pool,  # noqa: F811
    worker,  # noqa: F811
    db,
    monkeypatch,
    turns,
    delivered,
    again,  # noqa: F811
):
    """`make stop` while it waits or works: a delivery is spent, not the task."""
    monkeypatch.setenv("MODEL_TURNS", turns)
    task = new_task()
    await insert(pool, task)
    begun = asyncio.Event()

    async def long(task):
        begun.set()
        await asyncio.sleep(30)

    worker.step = long
    monkeypatch.setattr(delivery, "info", lambda m: (1, delivered))
    m = Message(task)
    running = asyncio.create_task(agent_worker.process(pool, m))
    await begun.wait()
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert (await row(pool, task))["status"] == "pending"
    queued = await pool.fetch("SELECT subject, msg_id, payload FROM outbox")
    assert len(queued) == again and m.verbs() == ["ack"] * again
    if again:
        assert queued[0]["subject"] == "swarm.tasks.backend"
        assert queued[0]["msg_id"].startswith(f"again-{task.task_id}")
        assert queued[0]["payload"] == task.SerializeToString()


async def test_a_task_that_only_waited_is_not_too_old(pool, worker, db, monkeypatch):  # noqa: F811
    from agent.budget import CircuitBreaker

    async def attempt(self):
        return 1

    monkeypatch.setattr(CircuitBreaker, "record_attempt", attempt)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", CircuitBreaker)
    task = new_task()
    await insert(pool, task)
    await pool.execute("UPDATE tasks SET created_at = now() - interval '3 days'")
    assert await agent_worker.process(pool, Message(task)) == "done"
    again = new_task()
    await insert(pool, again)
    await model_turns.add_worked(again.task_id, 10**6)  # worked on for longer than allowed
    assert await agent_worker.process(pool, Message(again)) == "failed"
    assert "wall clock" in (await row(pool, again))["failure_reason"]


def test_the_last_delivery_is_the_consumers():
    text = open(os.path.join(ROOT, "scripts", "bootstrap_jetstream.sh")).read()
    assert f'"max_deliver": {delivery.MAX_DELIVER},' in text


@pytest.mark.parametrize("answers,armed,calls", [
    ([(405, "Please try again later"), (405, "Please try again later"), (201, "")], True, 3),
    ([(409, "already scheduled to auto merge")], True, 1),
    ([(405, "not allowed")], False, 1),
    ([(409, "conflict")], False, 1),
])  # fmt: skip
def test_a_pull_request_a_moment_old_is_armed(monkeypatch, answers, armed, calls):
    import types

    asked = []

    def call(method, path, token, **kw):
        if path.endswith("/merge"):
            asked.append(path)
            code, text = answers[len(asked) - 1]
            return types.SimpleNamespace(status_code=code, text=text)
        body = {"number": 7}
        return types.SimpleNamespace(status_code=201, text="", json=lambda: body)

    monkeypatch.setattr(pull_requests, "_call", call)
    monkeypatch.setattr(pull_requests, "ARM_WAITS_S", (0, 0, 0))
    monkeypatch.setattr(pull_requests, "merge_eligibility", lambda token, base: (True, ""))
    monkeypatch.setattr(pull_requests, "_open_for", lambda *a: None)
    from agent.sandbox import RunResult

    task = new_task()
    got = pull_requests.open_pull_request("t", task, RunResult(branch=task.branch))
    assert (got["armed"], len(asked)) == (armed, calls)


# --- issues become tasks -----------------------------------------------------------------


def issue(number, title="t", labels=("swarm-ready", "role:backend"), **kw):
    return {"number": number, "title": title, "body": "", "labels": [{"name": n} for n in labels],
            "html_url": f"http://localhost:3000/i/{number}", **kw}  # fmt: skip


@pytest.fixture
def ingesting(pool, monkeypatch):  # noqa: F811
    class Shared:
        acquire = pool.acquire
        execute, fetch, fetchval = pool.execute, pool.fetch, pool.fetchval

        async def close(self):
            pass

    async def create_pool(*a, **kw):
        return Shared()

    monkeypatch.setattr(sync.asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(sync, "REPO", "one")
    return pool


async def test_issue_one_of_a_second_repository_is_another_task(ingesting, monkeypatch):
    assert await sync.ingest([issue(1)]) == 1
    assert await sync.ingest([issue(1)]) == 0  # the same again
    monkeypatch.setattr(sync, "REPO", "two")
    assert await sync.ingest([issue(1)]) == 1
    found = await ingesting.fetch("SELECT repo, ext_id FROM tasks ORDER BY repo")
    assert [r["repo"] for r in found] == ["swarm/one", "swarm/two"]
    assert [pull_requests.source_issue(r["ext_id"]) for r in found] == ["#1", "#1"]


async def test_two_passes_at_once_make_one_task(ingesting):
    made = await asyncio.gather(*(sync.ingest([issue(n) for n in range(1, 6)]) for _ in range(3)))
    assert sum(made) == 5
    assert await ingesting.fetchval("SELECT count(*) FROM outbox") == 5


async def test_a_task_from_before_is_not_given_twice(ingesting):
    await ingesting.execute(
        "INSERT INTO tasks(task_id, role, title, ext_id, budget_tokens) "
        "VALUES($1, 'backend', 'old', 'forgejo#1', 1)", uuid.uuid4())  # fmt: skip
    assert await sync.ingest([issue(1, "old")]) == 0
    assert await sync.ingest([issue(1, "another repository's first issue")]) == 1


def test_only_labelled_issues_are_read_to_the_last_page(monkeypatch):
    pages = [
        [issue(n) for n in range(1, 50)] + [issue(50, labels=("bug",))],  # an ignored filter
        [issue(51), issue(52, pull_request={"merged": False})],
    ]

    class Reply:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    def get(url, params, **kw):
        assert params["type"] == "issues"
        return Reply(pages[params["page"] - 1])

    monkeypatch.setattr(sync.requests, "get", get)
    assert [i["number"] for i in sync.fetch_swarm_ready_issues("t")] == [*range(1, 50), 51]


# --- `make task` -------------------------------------------------------------------------


@pytest.fixture
def asked(monkeypatch):
    """Runs the command against a Forgejo of three labels; returns what it posted."""
    posted = []

    def call(method, path, token, **kw):
        if path == "/labels":
            names = ("swarm-ready", "role:backend", "role:review")
            return [{"id": i, "name": n} for i, n in enumerate(names, 1)]
        posted.append(kw["json"])
        return issue(9)

    async def task_of(issue):
        return "0a1b" if posted else None

    async def ingest(issues):
        return len(issues)

    monkeypatch.setattr(command, "_call", call)
    monkeypatch.setattr(command, "task_of", task_of)
    monkeypatch.setattr(sync, "ingest", ingest)
    monkeypatch.setattr(sync, "fetch_swarm_ready_issues", lambda token: [issue(9)])
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name: "t")

    def run(title="do it", body="how", **env):
        for name in ("ROLE", "LABELS"):
            monkeypatch.setenv(f"TASK_{name}", env.get(name, ""))
        monkeypatch.setenv("TASK_TITLE", title)
        monkeypatch.setattr(sys, "stdin", io.StringIO(body))
        command.main()
        return posted[-1]

    run.posted = posted
    return run


def test_task_opens_a_labelled_issue(asked, capsys):
    assert asked() == {"title": "do it", "body": "how", "labels": [1, 2]}
    assert capsys.readouterr().out == "task 0a1b\nissue http://localhost:3000/i/9\n"
    assert asked(ROLE="review")["labels"] == [1, 3]
    asked(body="x" * 9000)
    assert "shortened" in capsys.readouterr().out


@pytest.mark.parametrize("kw,why", [
    ({"title": " "}, "one-line title"), ({"title": "a\nb"}, "one-line title"),
    ({"title": "x" * 256}, "256 characters"), ({"ROLE": "boss"}, "no role boss"),
    ({"LABELS": "tier:35b-q4"}, "no worker here listens"), ({"LABELS": "role:review"}, "ROLE="),
    ({"LABELS": "urgent"}, "no label urgent"),
])  # fmt: skip
def test_task_opens_nothing_it_could_not_finish(asked, kw, why):
    with pytest.raises(SystemExit) as refused:
        asked(**kw)
    assert why in str(refused.value) and asked.posted == []


# --- `make status` -----------------------------------------------------------------------


def test_a_forgotten_token_is_said_with_its_repair(monkeypatch):
    import requests

    from scripts import swarm_status

    def forgotten(name):
        raise requests.HTTPError("404")

    monkeypatch.setattr("agent.openbao.lease_secret", forgotten)
    monkeypatch.setenv("TASK_TITLE", "t")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    for ask in (command.main, swarm_status.Forgejo):
        with pytest.raises(SystemExit) as said:
            ask()
        assert "make start" in str(said.value)


def test_the_reason_in_a_line():
    from scripts.swarm_status import cut, reason

    red = (
        "red after 2 repair cycle(s); not pushing. Last check output:\n$ pytest -q\n..F\n"
        "E   assert 1 == 2\nFAILED tests/test_a.py::test_x - assert 1 == 2\n1 failed in 0.1s\n"
    )
    assert reason(red) == "red after 2 repair cycle(s): 1 failed in 0.1s"
    assert reason("no change produced: x\ny") == "no change produced: x"
    assert reason(None) == "" and cut("a  b\nc", 4) == "a b…"


@pytest.mark.parametrize("task,queue,says", [
    ({"status": "pending", "attempt": 0}, [], "queued"),
    ({"status": "pending", "attempt": 1}, [], "to be retried"),
    ({"status": "claimed"}, ["me:1"], "at work"),
    ({"status": "claimed"}, ["x:1", "y:1", "me:1"], "waits for the model (2 before it)"),
    ({"status": "failed", "blocked": True}, [], "declined"),
    ({"status": "failed", "blocked": False}, [], "red"),
    ({"status": "done"}, [], "done"),
])  # fmt: skip
def test_the_state_of_a_task_in_words(monkeypatch, task, queue, says):
    from scripts.swarm_status import state

    monkeypatch.setenv("MODEL_TURNS", "1")
    assert state({"task_id": "me", **task}, queue) == says


CONTEXT = "swarm-gates / gates (pull_request_target)"


@pytest.mark.parametrize("statuses,review,says", [
    ([], None, f"waits for the check '{CONTEXT}'"),
    ([("pending", 1)], None, "being checked"),
    ([("failure", 3), ("pending", 1), ("pending", 2)],
     ("REQUEST_CHANGES", "gates red in full: x\n"), "red in full: x"),
    ([("success", 2)], ("APPROVED", "gates green"), "green; a human merges it"),
])  # fmt: skip
def test_the_check_of_a_pull_request(statuses, review, says):
    from scripts.swarm_status import pull_state

    class Forgejo:
        def get(self, path, **kw):
            if path.startswith("/branches"):
                return {"status_check_contexts": [CONTEXT]}
            if path.endswith("/statuses"):
                return [{"context": CONTEXT, "status": s, "id": i} for s, i in statuses]
            if review is None:
                return []
            return [{"user": {"login": "swarm-checker"}, "state": review[0], "body": review[1]}]

    assert pull_state(Forgejo(), {"number": 1, "head": {"sha": "a"}}).startswith(says)


async def test_status_fits_one_screen(pool, monkeypatch, capsys):  # noqa: F811
    """Much of everything: 15 queued tasks do not hide that 15 red ones and 20 pull
    requests wait, and what is left out is counted."""
    from scripts import swarm_status

    for n in range(30):
        task = new_task()
        await insert(pool, task, status="failed" if n % 2 else "pending")
    pulls = [{"number": n, "title": "t " * 60, "head": {"sha": "a"}} for n in range(1, 21)]
    await pool.execute("UPDATE tasks SET failure_reason = $1 WHERE status = 'failed'",
                       json.dumps("x" * 3000))  # fmt: skip

    class Forgejo:
        def get(self, path, **kw):
            return None

        def pages(self, path, **kw):
            return pulls

    monkeypatch.setattr(swarm_status, "turns", lambda: asyncio.sleep(0, []))
    await swarm_status.overview(pool, Forgejo())
    out = capsys.readouterr().out.splitlines()
    assert len(out) <= 36 and max(map(len, out)) <= 125  # and three lines of status.sh
    assert "  … and 22 older (make status TASK=<id>)" in out and "  … and 14 more in Forgejo" in out
    waits = out[out.index("waits for a human") :]
    assert "20 pull request(s)" in waits[1] and "is red: make status TASK=" in waits[2]
    assert waits[-1] == "  … and 10 more"


@pytest.mark.parametrize("merged", [False, True])
async def test_integration_waits_only_after_a_merge(pool, monkeypatch, capsys, merged):  # noqa: F811
    """Right after add-repo integration is ahead by the swarm's own setup alone."""
    from scripts import swarm_status

    class Forgejo:
        def get(self, path, **kw):
            return {"total_commits": 2} if path.startswith("/compare/") else None

        def pages(self, path, *, state):
            closed = {"number": 1, "merged": merged, "base": {"ref": "integration"}}
            return [closed] if state == "closed" else []

    monkeypatch.setattr(swarm_status, "turns", lambda: asyncio.sleep(0, []))
    await swarm_status.overview(pool, Forgejo())
    out = capsys.readouterr().out
    assert ("integration is 2 commit(s) ahead" in out) is merged
    assert ("waits for a human: nothing" in out) is not merged
