"""Review R13 — every task that ends `failed` reaches morning triage,
labelled, exactly once.

Real Postgres (the `pg` fixture's schema, through a real pool) and a fake
Forgejo over HTTP that, like Forgejo 11, takes issue labels only as ids and
answers a label name with 422.
"""

import asyncio
import contextlib
import importlib.util
import json
import os
import threading
import types
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import agent_worker, escalation, escalation_worker, forgejo_issues
from agent.budget import SnowballError
from agent.sandbox import PoisonError, RunResult

task_pb2 = agent_worker.task_pb2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")


def load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *parts))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dlq = load("dlq_triage_r13", "scripts", "dlq_triage.py")


class FakeForgejo:
    """GET/POST /api/v1/repos/<o>/<r>/labels and POST …/issues."""

    def __init__(self, labels=None):
        default = [{"id": 1, "name": "swarm-ready"}, {"id": 7, "name": "needs-human"}]
        self.labels = labels if labels is not None else default
        self.issues, self.created_labels, self.tokens = [], [], []
        forge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                forge.tokens.append(self.headers.get("Authorization"))
                if self.path.startswith("/api/v1/repos/swarm/sandbox-repo/labels"):
                    query = dict(p.split("=") for p in self.path.split("?")[1].split("&"))
                    page, limit = int(query["page"]), int(query["limit"])
                    self._reply(200, forge.labels[(page - 1) * limit : page * limit])
                else:
                    self._reply(404, {})

            def do_POST(self):
                forge.tokens.append(self.headers.get("Authorization"))
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/v1/repos/swarm/sandbox-repo/labels":
                    label = {"id": 100 + len(forge.created_labels), **body}
                    forge.created_labels.append(label)
                    forge.labels.append(label)
                    self._reply(201, label)
                elif self.path == "/api/v1/repos/swarm/sandbox-repo/issues":
                    labels = body.get("labels", [])
                    if not all(isinstance(x, int) for x in labels):
                        self._reply(422, {"message": "labels: must be a list of label ids"})
                        return
                    number = len(forge.issues) + 1
                    forge.issues.append({"number": number, **body})
                    self._reply(201, {"number": number})
                else:
                    self._reply(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def forge(monkeypatch):
    fake = FakeForgejo()
    monkeypatch.setenv("FORGEJO_URL", fake.url)
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    monkeypatch.setenv("FORGEJO_REPO", "sandbox-repo")
    forgejo_issues._cache.clear()
    yield fake
    fake.server.shutdown()
    forgejo_issues._cache.clear()


@pytest.fixture
async def pool(pg):
    asyncpg = pytest.importorskip("asyncpg")
    schema = await pg.fetchval("SELECT current_schema()")
    p = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=4, server_settings={"search_path": f"{schema}, public"}
    )
    yield p
    await p.close()


class KeepOpen:
    """A pool handed to code that closes its own pool when done."""

    def __init__(self, pool):
        self.pool = pool

    def __getattr__(self, name):
        return getattr(self.pool, name)

    async def close(self):
        pass


def new_task(**kw):
    tid = str(uuid.uuid4())
    return task_pb2.Task(
        task_id=tid, role="backend", title="add slugify", branch=f"feature/{tid}", **kw
    )


async def insert(pool, task, status="pending", reason=None, payload=True):
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, title, branch, budget_tokens, failure_reason, "
        "payload, repair_cycles) VALUES($1, $2, $3, $4, $5, 1000, $6, $7, 2)",
        uuid.UUID(task.task_id),
        task.role,
        status,
        task.title,
        task.branch,
        reason,
        task.SerializeToString() if payload else None,
    )


async def row(pool, task):
    return await pool.fetchrow("SELECT * FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id))


class Message:
    def __init__(self, task):
        self.data = task.SerializeToString()
        self.calls = []

    async def ack(self):
        self.calls.append("ack")

    async def nak(self, delay=None):
        self.calls.append("nak")

    async def term(self):
        self.calls.append("term")


@pytest.fixture
def worker(monkeypatch):
    state = types.SimpleNamespace(step=None, breaker=None)

    @contextlib.asynccontextmanager
    async def lock(key, ttl):
        yield None

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            if state.breaker:
                raise state.breaker

    class Budget:
        def __init__(self, **kw):
            pass

        async def spent(self):
            return 0

    async def sandbox_run(task, secret, budget, **kw):
        if state.step:
            raise state.step
        return RunResult(branch=task.branch)

    monkeypatch.setattr(agent_worker, "valkey_lock", lock)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "ValkeyBudget", Budget)
    monkeypatch.setattr(agent_worker, "lease_secret", lambda name: "leased")
    monkeypatch.setattr(agent_worker, "run_sandboxed_aider", sandbox_run)
    monkeypatch.setattr(agent_worker, "emit_trace", lambda *a, **k: None)
    return state


# --- the reason is on the row -----------------------------------------------


async def test_a_poisoned_task_records_its_reason(pool, worker):
    task = new_task()
    await insert(pool, task)
    worker.step = PoisonError("red after 2 repair cycle(s); not pushing.")
    m = Message(task)
    assert await agent_worker.process(pool, m) == "failed" and m.calls == ["term"]
    r = await row(pool, task)
    assert r["status"] == "failed" and r["failure_reason"].startswith("red after 2 repair")


async def test_a_snowball_records_its_reason(pool, worker):
    task = new_task()
    await insert(pool, task)
    worker.breaker = SnowballError("task x: 9 cumulative attempts > cap 8")
    assert await agent_worker.process(pool, Message(task)) == "failed"
    assert (await row(pool, task))["failure_reason"] == (
        "reason=snowball task x: 9 cumulative attempts > cap 8"
    )


async def test_an_escalation_lane_failure_records_its_reason(pool, monkeypatch):
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    task = new_task()
    await insert(pool, task, status="claimed")
    assert await escalation.hand_off(pool, task, "red", "diff", "out", "backend")
    assert await escalation.claim(pool, task.task_id, "escalation-1")

    async def unavailable(spec, diff, out):
        from agent.escalation_claude import EscalationUnavailable

        raise EscalationUnavailable("Claude Agent SDK not installed")

    assert await escalation_worker.handle(pool, task, unavailable, lambda n: "t") is False
    r = await row(pool, task)
    assert r["status"] == "failed"
    assert r["failure_reason"] == (
        "reason=escalation-failed escalation unavailable: Claude Agent SDK not installed"
    )


async def test_a_done_event_leaves_the_reason_alone(pool):
    task = new_task()
    await insert(pool, task, reason="an old reason")
    await agent_worker.emit(pool, task.task_id, 3, status="done", detail="branch=x")
    assert (await row(pool, task))["failure_reason"] == "an old reason"


# --- one issue per failed task ------------------------------------------------


async def test_one_pass_opens_one_labelled_issue_per_failed_task(pool, forge):
    failed = [new_task() for _ in range(3)]
    for i, t in enumerate(failed):
        await insert(pool, t, status="failed", reason=f"reason {i}")
    done = new_task()
    await insert(pool, done, status="done")
    assert await dlq.triage_failed(pool, "tok") == 3
    assert len(forge.issues) == 3 and all(i["labels"] == [7] for i in forge.issues)
    for t in failed:
        r = await row(pool, t)
        assert r["triaged_at"] is not None
        (issue,) = [i for i in forge.issues if t.task_id in i["title"]]
        assert r["triage_issue"] == issue["number"]
        body = issue["body"]
        for needle in (t.task_id, t.title, "`backend`", r["failure_reason"], "repair cycles: 2",
                       t.branch, "escalated: no"):  # fmt: skip
            assert needle in body, needle
    assert (await row(pool, done))["triaged_at"] is None
    assert await dlq.triage_failed(pool, "tok") == 0 and len(forge.issues) == 3  # second pass
    assert set(forge.tokens) == {"token tok"}


async def test_the_issue_says_when_the_task_was_escalated(pool, forge):
    task = new_task()
    await insert(pool, task, status="failed", reason="reason=escalation-failed red")
    await pool.execute("UPDATE tasks SET escalated_at=now()")
    await dlq.triage_failed(pool, "tok")
    assert "escalated: yes" in forge.issues[0]["body"]


async def test_without_a_token_nothing_is_triaged(pool, forge):
    task = new_task()
    await insert(pool, task, status="failed", reason="r")
    assert await dlq.triage_failed(pool, None) == 0
    assert forge.issues == [] and (await row(pool, task))["triaged_at"] is None


async def test_a_failed_issue_call_marks_nothing(pool, forge):
    task = new_task()
    await insert(pool, task, status="failed", reason="r")

    def broken(token, title, body):
        raise ConnectionError("forgejo down")

    with pytest.raises(ConnectionError):
        await dlq.triage_failed(pool, "tok", open_issue=broken)
    assert (await row(pool, task))["triaged_at"] is None  # rolled back with the issue


async def test_two_passes_at_once_open_one_issue_per_task(pool, forge):
    for _ in range(4):
        await insert(pool, new_task(), status="failed", reason="r")
    counts = await asyncio.gather(dlq.triage_failed(pool, "tok"), dlq.triage_failed(pool, "tok"))
    assert sum(counts) == 4 and len(forge.issues) == 4


async def test_an_advisory_and_a_failed_row_make_one_issue(pool, forge):
    poisoned, exhausted = new_task(), new_task()
    await insert(pool, poisoned, status="failed", reason="red after 2 repair cycle(s)")
    await insert(pool, exhausted, status="pending")
    # both reached by an advisory as well
    assert await dlq.record_max_deliveries(pool, poisoned.task_id, 5)
    assert await dlq.record_max_deliveries(pool, exhausted.task_id, 5)
    assert (await row(pool, poisoned))["failure_reason"] == "red after 2 repair cycle(s)"
    assert (await row(pool, exhausted))["failure_reason"] == "max-deliveries after 5"
    assert await dlq.triage_failed(pool, "tok") == 2
    assert sorted(i["title"].split()[2].rstrip(":") for i in forge.issues) == sorted(
        [poisoned.task_id, exhausted.task_id]
    )


async def test_an_advisory_whose_message_is_gone_is_found_by_its_claim(pool):
    task = new_task()
    await insert(pool, task, status="pending")
    await pool.execute("UPDATE tasks SET claim_seq=77")

    class GoneStream:
        async def get_msg(self, stream, seq):
            raise RuntimeError("no message found")

    assert await dlq.advisory_task_id(pool, GoneStream(), 77) == task.task_id
    assert await dlq.advisory_task_id(pool, GoneStream(), 78) is None


# --- the label goes by id ---------------------------------------------------------


async def test_a_missing_label_is_created_then_used(forge):
    forge.labels[:] = [{"id": i, "name": f"l{i}"} for i in range(1, 60)]  # two pages, no label
    number = forgejo_issues.open_needs_human_issue("tok", "t", "b")
    (created,) = forge.created_labels
    assert created["name"] == "needs-human" and created["color"] == "#b60205"
    assert forge.issues[number - 1]["labels"] == [created["id"]]
    forgejo_issues.open_needs_human_issue("tok", "t2", "b")
    assert len(forge.created_labels) == 1  # found (cached) the second time


def test_the_label_is_found_on_a_later_page(forge):
    forge.labels[:] = [{"id": i, "name": f"l{i}"} for i in range(1, 60)] + [
        {"id": 99, "name": "needs-human"}
    ]
    assert forgejo_issues.label_id("tok") == 99 and forge.created_labels == []


def test_the_three_scripts_send_label_ids(forge):
    audit = load("morning_audit_r13", "scripts", "morning_audit.py")
    strix = load("strix_findings_r13", "scripts", "strix_findings.py")
    audit.open_issue("tok", "[morning-audit] PR #3 needs human review", "lesson")
    strix.open_needs_human_issue("tok", {"title": "SSRF"}, "lesson")
    dlq.open_forgejo_issue("tok", new_task(), 5)
    assert [i["labels"] for i in forge.issues] == [[7], [7], [7]]
    assert forge.issues[1]["title"] == "[strix] SSRF"


def test_forgejo_refuses_a_label_name_as_the_old_strix_script_sent_it(forge):
    import requests

    resp = requests.post(
        f"{forge.url}/api/v1/repos/swarm/sandbox-repo/issues",
        json={"title": "t", "body": "b", "labels": ["needs-human"]},
        timeout=5,
    )
    assert resp.status_code == 422  # what the fake does, as Forgejo does


# --- replay by task id ---------------------------------------------------------


async def test_replay_by_task_id_writes_one_outbox_row_on_the_role_subject(pool, forge):
    task = new_task(verify_cmd="pytest -q", deadline_unix=123, parent_task_id="p-1")
    await insert(pool, task, status="failed", reason="red")
    await dlq.triage_failed(pool, "tok")
    assert await dlq.replay_task_by_id(pool, task.task_id) == "swarm.tasks.backend"
    r = await row(pool, task)
    assert (r["status"], r["failure_reason"], r["triaged_at"], r["attempt"]) == (
        "pending", None, None, 1
    )  # fmt: skip
    (out,) = await pool.fetch("SELECT subject, payload FROM outbox")
    assert out["subject"] == "swarm.tasks.backend"
    replayed = task_pb2.Task.FromString(out["payload"])
    assert (replayed.verify_cmd, replayed.deadline_unix, replayed.parent_task_id) == (
        "pytest -q", 123, "p-1"
    )  # fmt: skip
    # it fails again: triaged again
    await agent_worker.emit(pool, task.task_id, 4, status="failed", detail="red again")
    assert await dlq.triage_failed(pool, "tok") == 1 and len(forge.issues) == 2


async def test_replay_keeps_the_tier_subject(pool):
    task = new_task(tier="35b-q4")
    await insert(pool, task, status="failed", reason="r")
    assert await dlq.replay_task_by_id(pool, task.task_id) == "swarm.tasks.backend.35b-q4"


async def test_replay_refuses_a_task_without_payload(pool):
    task = new_task()
    await insert(pool, task, status="failed", reason="r", payload=False)
    with pytest.raises(dlq.ReplayRefused, match="re-inject it from its source"):
        await dlq.replay_task_by_id(pool, task.task_id)
    assert await pool.fetchval("SELECT count(*) FROM outbox") == 0
    assert (await row(pool, task))["status"] == "failed"


async def test_replay_refuses_a_task_that_did_not_fail(pool):
    task = new_task()
    await insert(pool, task, status="done")
    with pytest.raises(dlq.ReplayRefused, match="not `failed`"):
        await dlq.replay_task_by_id(pool, task.task_id)


def test_make_dlq_replay_takes_seq_or_task():
    import subprocess

    def dry(*args):
        cmd = ["make", "--no-print-directory", "-n", "dlq-replay", *args]
        return subprocess.run(
            cmd, cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()

    assert dry("SEQ=12") == "python scripts/dlq_triage.py --replay 12"
    assert dry("TASK=abc") == "python scripts/dlq_triage.py --replay-task abc"


# --- every insert stores the payload --------------------------------------------


async def test_every_ingest_path_stores_the_payload(pool, monkeypatch):
    from agent import planner
    from ingest import chat_ingress, forgejo_issue_sync

    keep = KeepOpen(pool)

    async def create_pool(*a, **k):
        return keep

    (planned,) = await planner.emit_subtasks(pool, "parent-1", [
        {"role": "backend", "title": "sub", "verify_cmd": "pytest -q"}])  # fmt: skip
    chat = await chat_ingress.create_task(pool, "telegram#1", "fix the login page")
    monkeypatch.setattr(forgejo_issue_sync.asyncpg, "create_pool", create_pool)
    monkeypatch.setenv("ROUTER_ENABLED", "0")
    issue = {"number": 5, "title": "add /healthz", "body": "", "labels": [{"name": "role:backend"}]}
    assert await forgejo_issue_sync.ingest([issue]) == 1
    inject = load("inject_task_r13", "scripts", "inject_task.py")
    monkeypatch.setattr(inject.asyncpg, "create_pool", create_pool)
    await inject.inject("backend", "synthetic", 1)

    rows = await pool.fetch("SELECT task_id, payload FROM tasks")
    assert len(rows) == 4
    for r in rows:
        assert r["payload"] is not None
        assert task_pb2.Task.FromString(r["payload"]).task_id == str(r["task_id"])
    outbox = {
        o["msg_id"]: o["payload"] for o in await pool.fetch("SELECT msg_id, payload FROM outbox")
    }
    for r in rows:  # the stored payload is the published one
        assert outbox[str(r["task_id"])] == r["payload"]
    assert planned and chat
    with open(os.path.join(ROOT, "scripts", "escalation_lane.sh")) as f:
        assert "task.SerializeToString()," in f.read()  # the smoke's staging insert


# --- migration -------------------------------------------------------------------


async def test_migration_013_is_idempotent_and_mirrored(pg):
    await pg.execute(
        "DROP INDEX tasks_untriaged_idx; ALTER TABLE tasks DROP COLUMN failure_reason, "
        "DROP COLUMN triaged_at, DROP COLUMN triage_issue, DROP COLUMN payload"
    )
    with open(os.path.join(ROOT, "db", "migrations", "013_task_triage.sql")) as f:
        sql = f.read()
    await pg.execute(sql)
    await pg.execute(sql)
    cols = {
        r["column_name"]: r["data_type"]
        for r in await pg.fetch(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'tasks'"
        )
    }
    assert cols["failure_reason"] == "text" and cols["payload"] == "bytea"
    assert cols["triaged_at"].startswith("timestamp") and cols["triage_issue"] == "integer"
    with open(os.path.join(ROOT, "db", "schema.sql")) as f:
        schema = f.read()
    for column in ("failure_reason", "triaged_at", "triage_issue", "payload"):
        assert f"ADD COLUMN IF NOT EXISTS {column} " in sql and f"  {column} " in schema


# --- review of R12–R16 ------------------------------------------------------------


@pytest.mark.parametrize("title", ["", None, "   ", "\n\nsecond line"])
async def test_a_task_without_a_title_is_triaged_and_does_not_block_the_rest(pool, forge, title):
    blank, other = new_task(), new_task()
    await insert(pool, blank, status="failed", reason="r")
    await pool.execute(
        "UPDATE tasks SET title=$2 WHERE task_id=$1", uuid.UUID(blank.task_id), title
    )
    await insert(pool, other, status="failed", reason="r")
    assert await dlq.triage_failed(pool, "tok") == 2
    (issue,) = [i for i in forge.issues if blank.task_id in i["title"]]
    expected = "second line" if title and title.strip() else "(untitled)"
    assert issue["title"].endswith(expected)


async def test_a_task_replayed_by_sequence_that_fails_again_is_triaged_again(
    pool, forge, monkeypatch
):
    task = new_task()
    await insert(pool, task, status="failed", reason="max-deliveries after 5")
    assert await dlq.triage_failed(pool, "tok") == 1

    class Stream:
        async def get_msg(self, stream, seq):
            return types.SimpleNamespace(
                data=task.SerializeToString(), subject="swarm.tasks.backend"
            )

    class Connection:
        def jetstream(self):
            return Stream()

        async def drain(self):
            pass

    async def connect(url):
        return Connection()

    async def create_pool(*a, **k):
        return KeepOpen(pool)

    monkeypatch.setattr(dlq.nats, "connect", connect)
    monkeypatch.setattr(dlq.asyncpg, "create_pool", create_pool)
    await dlq.replay(42)
    r = await row(pool, task)
    assert (r["status"], r["failure_reason"], r["triaged_at"]) == ("pending", None, None)
    assert await pool.fetchval("SELECT subject FROM outbox") == "swarm.tasks.backend"
    await agent_worker.emit(pool, task.task_id, 4, status="failed", detail="red again")
    assert await dlq.triage_failed(pool, "tok") == 1 and len(forge.issues) == 2
    assert "red again" in forge.issues[1]["body"]
