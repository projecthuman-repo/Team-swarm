# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B2: a pack runs prompt by prompt (agent/packs/start.py, runner.py).

Against Postgres and a stand-in for Forgejo; the agents are played by the test. The
packs are fixtures like the ones `make pack-check` reads.
"""

import asyncio
import json
import os
import re
import subprocess

import asyncpg
import pytest
import yaml

from agent import agent_worker
from agent.packs import checklist, forms, release, runner, start, status
from agent.packs.forge import Forge, Unreachable
from agent.packs.registry import Repository
from agent.packs.start import Refused, Typed
from tests.lane_b_forge import TIP, PackForge

task_pb2 = agent_worker.task_pb2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = "swarm/sandbox-repo"
RULES = {"docs/invariants.md": "- INV-001: No amount is ever a float.\n",
         "docs/adr/0001-money.md": "# ADR-0001: Money is an integer of cents\n\nAlways.\n"}  # fmt: skip


def pack_text(name="ledger-1", n=3, head="", first=1, change=None, checklist="- [ ] all read by a person",
              rules="- INV-001", accept=None):  # fmt: skip
    out = [f"---\npack: {name}\n{head}gates: [full]\n---\nEverything counts in cents.\n"]
    for i in range(first, first + n):
        out.append(
            f"## Prompt {i} — Step {i}\n\n### Context\nc\n### Objective\no\n### Constraints\n{rules}\n"
            f"### Steps\n1. {(change or {}).get(i, 'do it')}\n### Acceptance Criteria\n"
            f"{accept or f'Tests: `tests/test_s{i}.py::test_one`'}\n\nCI gates: `full`\n"
            "### Out-of-scope\nnone\n### Idempotency Note\nSafe.\n"
        )
    out.append(f"## Pack Completion Checklist\n{checklist}\n\n## STOP gate\nA person looks.\n")
    return "\n".join(out)


@pytest.fixture
def forge(monkeypatch):
    fake = PackForge()
    monkeypatch.setenv("FORGEJO_URL", fake.url)
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    monkeypatch.setenv("FORGEJO_REPO", "sandbox-repo")
    monkeypatch.setattr("agent.forgejo_issues._cache", {})
    monkeypatch.setattr("agent.pull_requests.BACKOFF_S", 0)
    monkeypatch.setattr(Forge, "snapshot", lambda self: repository())
    yield fake
    fake.server.shutdown()


def repository():
    return Repository(REPO, RULES, RULES.__getitem__)


class Swarm:
    """What a person types, and what the swarm does in between."""

    def __init__(self, conn, fake):
        self.conn, self.fake, self.forge = conn, fake, Forge("t")

    async def pack(self, *texts, **typed):
        files = [(f"p{i}.md", text.encode()) for i, text in enumerate(texts)]
        return await start.start(files, repository(), Typed(**typed), self.conn, self.forge)

    async def go_on(self, name, **kw):
        return await start.go_on(self.conn, self.forge, name, **kw)

    async def tick(self, ask=None):
        return await runner.advance(self.conn, self.forge, ask)

    async def state(self, name="ledger-1"):
        row = await self.conn.fetchrow("SELECT * FROM packs WHERE name=$1", name)
        lines = await runner.prompts_of(self.conn, row["pack_id"])
        return row["status"], " ".join(p["status"] for p in lines)

    async def row(self, name="ledger-1"):
        return await self.conn.fetchrow("SELECT * FROM packs WHERE name=$1", name)

    async def out(self):
        return await self.conn.fetchrow(
            "SELECT p.*, t.payload, t.labels, t.title AS task_title, t.status AS task FROM "
            "pack_prompts p JOIN tasks t USING (task_id) WHERE p.status IN ('released','red') "
            "ORDER BY released_at DESC LIMIT 1")  # fmt: skip

    async def done(self, base="integration"):
        """The prompt that is out: its agent opened a pull request. -> its number"""
        line = await self.out()
        number = self.fake.open_pull(f"feature/{line['task_id']}", base)
        await self.conn.execute("UPDATE tasks SET status='done', pr_number=$2 WHERE task_id=$1",
                                line["task_id"], number)  # fmt: skip
        return number

    async def merges(self, ask=None):
        self.fake.merge(await self.done())
        return await self.tick(ask)

    async def tasks(self):
        return await self.conn.fetchval("SELECT count(*) FROM tasks")


@pytest.fixture
def swarm(pg, forge):
    return Swarm(pg, forge)


# --- one after the other --------------------


async def test_a_pack_runs_prompt_by_prompt_to_its_stop_gate(swarm):
    fake = swarm.fake
    assert await swarm.pack(pack_text()) == 0
    assert await swarm.state() == ("running", "waiting waiting waiting")
    assert await swarm.tasks() == 0  # the command starts nothing itself
    await swarm.tick()
    for n in (1, 2, 3):
        line = await swarm.out()
        assert (line["number"], await swarm.tasks()) == (str(n), n)
        assert await swarm.tick() == [] and await swarm.tasks() == n  # nothing is done twice
        pull = await swarm.done()
        await swarm.tick()
        assert await swarm.tasks() == n  # green or not: only a merge counts
        fake.merge(pull)
        await swarm.tick()
        assert fake.issues[line["issue"]]["state"] == "closed"
    assert await swarm.state() == ("gate", "merged merged merged")
    assert [i["title"] for i in fake.open_issues("needs-human")] == [
        "Pack ledger-1: at its STOP gate"
    ]
    assert await swarm.tick() == [] and await swarm.tasks() == 3
    merged = await swarm.conn.fetch(
        "SELECT merged_sha, pr_number FROM pack_prompts ORDER BY position"
    )
    assert all(r["merged_sha"] == f"{r['pr_number']:040d}" for r in merged)
    assert (await swarm.row())["base_sha"] == TIP
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("passed", "merged merged merged")
    assert not fake.open_issues("needs-human") and not fake.open_issues("pack")


async def test_the_task_carries_what_its_prompt_says(swarm):
    head = "repository: other/Sandbox-Repo\nengine: claude\nmodel: claude-opus-5\nallow_missing_gates: [e2e]\n"
    swarm.fake.files["tests/test_s1.py"] = "def test_other(): pass\n"
    await swarm.pack(pack_text(n=1, head=head, rules="- INV-001\n- ADR-1"))
    await swarm.tick()
    line = await swarm.out()
    task = task_pb2.Task.FromString(line["payload"])
    assert (task.engine, task.model, task.role) == ("claude", "claude-opus-5", "backend")
    assert (task.pack.pack, task.pack.prompt, task.pack.repository) == ("ledger-1", "1", REPO)
    assert list(task.pack.tests) == ["tests/test_s1.py::test_one"]
    assert (list(task.pack.gates), list(task.pack.allow_missing_gates)) == (["full"], ["e2e"])
    assert task.branch == f"feature/{line['task_id']}"
    title, _, text = task.title.partition("\n\n")
    assert title == "Step 1 (ledger-1, prompt 1)" == line["task_title"]
    for part in ("Everything counts in cents.", "### Steps\n1. do it", "No amount is ever a float.",
                 "Money is an integer of cents", "`tests/test_s1.py::test_one`",
                 "They go into files that exist (tests/test_s1.py)"):  # fmt: skip
        assert part in text
    assert "[full]" not in text  # the header is no text of a prompt
    # only the outbox publishes, to the engine's lane
    assert [tuple(r) for r in await swarm.conn.fetch("SELECT subject, msg_id, payload FROM outbox")] \
        == [("swarm.tasks.engine.claude", str(line["task_id"]), line["payload"])]  # fmt: skip
    labels = {"role:backend", "pack", "engine:claude", "swarm-tests-change"}
    issue = swarm.fake.issues[line["issue"]]
    assert set(line["labels"]) == labels == set(issue["labels"]) and "swarm-ready" not in labels
    ext = await swarm.conn.fetchval("SELECT ext_id FROM tasks")
    assert ext == f"forgejo:{REPO}#{line['issue']}" and text in issue["body"]


async def test_a_local_prompt_goes_to_the_agents(swarm, monkeypatch):
    monkeypatch.setenv("PACK_TESTS_CHANGE", "0")
    swarm.fake.files["tests/test_s1.py"] = "x"
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    line = await swarm.out()
    assert set(line["labels"]) == {"role:backend", "pack"}
    assert await swarm.conn.fetchval("SELECT subject FROM outbox") == "swarm.tasks.backend"
    task = task_pb2.Task.FromString(line["payload"])
    assert (task.engine, task.model) == ("", "") and "files that exist" not in task.title


async def test_what_was_cut_short_is_finished_and_not_done_twice(swarm, monkeypatch):
    """The issue was made and the process ended before the task was written."""
    await swarm.pack(pack_text(n=1))
    recorded = release._recorded

    async def cut(*a):
        raise ConnectionResetError("cut")

    monkeypatch.setattr(release, "_recorded", cut)
    with pytest.raises(ConnectionResetError):
        await swarm.tick()
    assert len(swarm.fake.issues) == 1 and await swarm.tasks() == 0
    monkeypatch.setattr(release, "_recorded", recorded)
    await swarm.tick()
    assert len(swarm.fake.issues) == 1 and await swarm.tasks() == 1


async def test_forgejo_down_is_a_reason_to_wait(swarm):
    await swarm.pack(pack_text(n=1))
    swarm.fake.down = True
    assert await swarm.tick() == []
    assert "tried again soon" in (await swarm.row())["reason"]
    swarm.fake.down = False
    await swarm.tick()
    assert await swarm.tasks() == 1
    with pytest.raises(Unreachable):
        swarm.fake.down = True
        swarm.forge.tip()


async def test_one_broken_pack_does_not_stop_the_others(swarm, monkeypatch):
    await swarm.pack(pack_text("a", n=1))  # each is a program of its own, given by itself
    await swarm.pack(pack_text("b", n=1))
    whole = runner.parsed

    def parsed(row):
        if row["name"] == "a":
            raise RuntimeError("boom")
        return whole(row)

    monkeypatch.setattr(runner, "parsed", parsed)
    await swarm.tick()
    assert await swarm.state("b") == ("running", "released")
    assert "RuntimeError: boom" in (await swarm.row("a"))["reason"]


# --- red --------------------


async def fails(swarm):
    line = await swarm.out()
    await swarm.conn.execute("UPDATE tasks SET status='failed', failure_reason='gate red: full' "
                             "WHERE task_id=$1", line["task_id"])  # fmt: skip


async def closed(swarm):
    swarm.fake.pulls[await swarm.done()]["state"] = "closed"


async def elsewhere(swarm):
    swarm.fake.merge(await swarm.done(), into="main")


async def refused(swarm):
    n = await swarm.done()
    swarm.fake.review(n, "REQUEST_CHANGES", "gates red in full\nmore")


async def no_verdict(swarm):
    n = await swarm.done()
    swarm.fake.status(n, "pending")
    swarm.fake.status(n, "failure")


async def no_pull(swarm):
    await swarm.conn.execute("UPDATE tasks SET status='done'")


@pytest.mark.parametrize("play, why", [
    (fails, "its task failed: gate red: full"), (closed, "was closed without a merge"),
    (elsewhere, "was merged into main"), (refused, "gates red in full"),
    (no_verdict, "ended without a verdict"), (no_pull, "opened no pull request"),
])  # fmt: skip
async def test_a_red_prompt_stops_the_pack_and_a_person_hears_of_it(swarm, play, why):
    await swarm.pack(pack_text())
    await swarm.tick()
    await swarm.merges()
    await play(swarm)
    await swarm.tick()
    assert await swarm.state() == ("red", "merged red waiting")
    assert why in (await swarm.row())["reason"]
    [issue] = swarm.fake.open_issues("needs-human")
    assert issue["title"] == "Pack ledger-1: prompt 2 is red" and why in issue["body"]
    assert "make pack-continue PACK=ledger-1" in issue["body"]
    for _ in range(2):
        assert await swarm.tick() == []
    assert await swarm.tasks() == 2 and len(swarm.fake.open_issues("needs-human")) == 1


async def test_what_is_open_is_not_red(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    n = await swarm.done()
    fake = swarm.fake
    fake.review(n, "REQUEST_CHANGES", "a person's own", user="ada")
    fake.status(n, "failure")
    fake.status(n, "pending")  # the check runs again: the latest counts
    await swarm.tick()
    assert await swarm.state() == ("running", "released")
    fake.review(n, "REQUEST_CHANGES", "gates red")
    fake.pulls[n]["head"]["sha"] = "f" * 40  # and a new commit since
    await swarm.tick()
    assert await swarm.state() == ("running", "released")
    fake.status(n, "success")
    await swarm.tick()
    assert "green" in (await swarm.row())["reason"]
    await swarm.conn.execute("UPDATE tasks SET status='escalated', pr_number=NULL")
    await swarm.tick()
    assert "escalation" in (await swarm.row())["reason"]


async def test_a_red_prompt_starts_again_as_a_new_task(swarm):
    await swarm.pack(pack_text())
    await swarm.tick()
    await refused(swarm)
    await swarm.tick()
    old = await swarm.out()
    await swarm.go_on("ledger-1")
    await swarm.tick()
    new = await swarm.out()
    assert (new["number"], new["tries"]) == ("1", 2)
    assert new["task_id"] != old["task_id"] and new["issue"] != old["issue"]
    fake = swarm.fake
    assert fake.issues[old["issue"]]["state"] == "closed" == fake.pulls[old["pr_number"]]["state"]
    assert not fake.open_issues("needs-human")
    await swarm.merges()
    assert await swarm.state() == ("running", "merged released waiting")


async def test_a_red_prompt_a_person_merged_goes_on(swarm):
    await swarm.pack(pack_text())
    await swarm.tick()
    await refused(swarm)
    await swarm.tick()
    swarm.fake.merge((await swarm.out())["pr_number"])
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released waiting")
    assert await swarm.tasks() == 2 and not swarm.fake.open_issues("needs-human")


async def test_a_rule_that_is_gone_stops_the_prompt_that_names_it(swarm, monkeypatch):
    await swarm.pack(pack_text(n=1))
    empty = Repository(REPO, {}, {}.__getitem__)
    monkeypatch.setattr(Forge, "snapshot", lambda self: empty)
    await swarm.tick()
    assert await swarm.state() == ("red", "red") and await swarm.tasks() == 0
    assert "INV-001: nothing in swarm/sandbox-repo defines it" in (await swarm.row())["reason"]
    monkeypatch.setattr(Forge, "snapshot", lambda self: repository())
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("running", "released")


# --- the same file again --------------------


async def snapshot(swarm):
    return [[tuple(r) for r in await swarm.conn.fetch(f"SELECT * FROM {t} ORDER BY 1, 2")]
            for t in ("packs", "pack_prompts", "tasks", "outbox")]  # fmt: skip


async def test_the_same_file_again_changes_nothing(swarm, capsys):
    await swarm.pack(pack_text())
    before = await snapshot(swarm)
    await swarm.pack(pack_text())
    assert await snapshot(swarm) == before
    await swarm.tick()
    await swarm.merges()
    before = await snapshot(swarm)
    await swarm.pack(pack_text())
    assert await snapshot(swarm) == before
    assert "nothing changed; it is running" in capsys.readouterr().out


async def test_a_waiting_prompt_takes_its_new_text_a_released_one_does_not(swarm, capsys):
    await swarm.pack(pack_text())
    await swarm.tick()
    await swarm.merges()
    before = await snapshot(swarm)
    for n, what in ((1, "merged"), (2, "at work")):
        with pytest.raises(Refused, match=f"prompt {n}, which is {what}"):
            await swarm.pack(pack_text(change={n: "other", 3: "other"}))
    with pytest.raises(Refused, match="prompt 2, which is at work"):
        await swarm.pack(pack_text(n=1))
    assert await snapshot(swarm) == before
    await swarm.pack(pack_text(n=4, change={3: "do it well"}))
    out = capsys.readouterr().out
    assert "prompt 3 takes its new text" in out and "prompt 4 is new" in out
    await swarm.merges()
    assert "do it well" in task_pb2.Task.FromString((await swarm.out())["payload"]).title


async def test_a_red_prompt_takes_a_new_text_when_it_is_named(swarm):
    await swarm.pack(pack_text())
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    with pytest.raises(Refused, match="FROM=1 starts it again"):
        await swarm.pack(pack_text(change={1: "smaller"}))
    await swarm.pack(pack_text(change={1: "smaller"}), first="1")
    await swarm.tick()
    line = await swarm.out()
    assert "smaller" in task_pb2.Task.FromString(line["payload"]).title and line["tries"] == 2


async def test_from_and_to(swarm, capsys):
    await swarm.pack(pack_text(n=4), first="2", last="3")
    assert await swarm.state() == ("running", "skipped waiting waiting waiting")
    await swarm.tick()
    await swarm.merges()
    await swarm.merges()
    assert await swarm.state() == ("held", "skipped merged merged waiting")
    with pytest.raises(Refused, match="FROM=3: prompt 3 is released already"):
        await swarm.pack(pack_text(n=4), first="3")
    before = await snapshot(swarm)
    for typed in (dict(first="2", last="3"), dict(first="2"), {}):  # the same command, or less
        await swarm.pack(pack_text(n=4), **typed)
        assert await snapshot(swarm) == before
        assert "nothing changed; it is held" in capsys.readouterr().out
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("running", "skipped merged merged released")
    for typed, why in ((dict(first="9"), "no such prompt"), (dict(first="3", last="2"), "before")):
        with pytest.raises(Refused, match=why):
            await swarm.pack(pack_text("other"), **typed)
    with pytest.raises(Refused, match="one pack"):
        await swarm.pack(pack_text("x"), pack_text("y"), first="1")
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 1


async def test_to_holds_until_a_person_lifts_it(swarm, capsys):
    await swarm.pack(pack_text(), last="P1")
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state() == ("held", "merged waiting waiting")
    await swarm.pack(pack_text(change={3: "better"}))  # nobody spoke of TO=
    await swarm.tick()
    assert await swarm.state() == ("held", "merged waiting waiting")
    await swarm.pack(pack_text(change={3: "better"}), last="2")
    assert "held after prompt 2" in capsys.readouterr().out
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state() == ("held", "merged merged waiting")
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("running", "merged merged released")


async def test_to_stays_with_its_prompt_when_one_is_put_before_it(swarm):
    await swarm.pack(pack_text(), last="2")
    longer = pack_text().replace(
        "## Prompt 2 —",
        "## Prompt 1a — Between\n\n"
        + pack_text(n=1).split("Step 1\n\n")[1].split("## Pack")[0]
        + "\n## Prompt 2 —",
    )
    await swarm.pack(longer)
    assert (await swarm.row())["until"] == 3 and (await swarm.state())[1].count("waiting") == 4


async def test_a_pack_changed_while_its_prompt_goes_out(swarm, monkeypatch):
    """`make pack` ends between the reading of the prompt and the writing of its task."""
    await swarm.pack(pack_text(n=1))
    recorded = release._recorded

    async def after_a_change(conn, *a):
        monkeypatch.setattr(release, "_recorded", recorded)
        await swarm.pack(pack_text(n=1, change={1: "otherwise"}))
        return await recorded(conn, *a)

    monkeypatch.setattr(release, "_recorded", after_a_change)
    await swarm.tick()
    assert await swarm.tasks() == 0 and not swarm.fake.open_issues("pack")
    await swarm.tick()
    assert "otherwise" in task_pb2.Task.FromString((await swarm.out())["payload"]).title


# --- engines, repositories, problems --------------------


async def test_what_is_typed_wins_over_the_pack(swarm, monkeypatch):
    monkeypatch.setenv("AIDER_MODEL", "ollama/some/ornith-9b:Q4")
    head = "engine: claude\nmodel: claude-opus-5\n"
    await swarm.pack(pack_text(head=head, n=1), engine="codex", model="gpt-5.2-codex")
    row = await swarm.conn.fetchrow("SELECT engine, model FROM pack_prompts")
    assert tuple(row) == ("codex", "gpt-5.2-codex")
    await swarm.pack(pack_text(head=head, n=1))  # what was typed stays
    assert tuple(await swarm.conn.fetchrow("SELECT engine, model FROM pack_prompts")) == tuple(row)
    await swarm.pack(pack_text(head=head, n=1), engine="local")
    assert tuple(await swarm.conn.fetchrow("SELECT engine, model FROM pack_prompts")) == ("", "")
    with pytest.raises(Refused, match="does not run"):
        await swarm.pack(pack_text("b", n=1), engine="claude", model="gpt-5.2-codex")
    with pytest.raises(Refused, match="the agents of this machine run ollama/some/ornith-9b:Q4"):
        await swarm.pack(pack_text("b", n=1), model="gpt-oss:20b")
    await swarm.pack(pack_text("b", n=1), model="ornith-9b")


async def test_a_pack_for_another_repository_is_refused(swarm):
    text = pack_text(head="repository: acme/billing\n", n=1)
    with pytest.raises(
        Refused, match="is for acme/billing, the active repository is swarm/sandbox"
    ):
        await swarm.pack(text)
    with pytest.raises(Refused, match="REPO=acme/x: the active repository"):
        await swarm.pack(text, repository="acme/x")
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 0
    assert await swarm.pack(text, repository="sandbox-repo") == 0


async def test_a_pack_with_a_problem_starts_nothing(swarm, capsys):
    assert await swarm.pack(pack_text(rules="- INV-404")) == 1
    out = capsys.readouterr().out
    assert "INV-404 resolves to nothing" in out and out.endswith("nothing was started\n")
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 0


# --- a program --------------------


def program(n, **kw):
    return pack_text(f"ledger-{n}", n=1, first=n, head=f"program: ledger\nnumber: {n}\n", **kw)


async def test_the_next_pack_starts_when_a_person_passes_the_gate(swarm, capsys):
    assert await swarm.pack(program(1), program(2)) == 0
    await swarm.tick()
    assert (await swarm.state("ledger-2"))[0] == "waiting"
    with pytest.raises(Refused, match="waits for the pack ledger-1, which is running"):
        await swarm.go_on("ledger-2")
    await swarm.merges()
    for _ in range(2):
        await swarm.tick()
    assert ((await swarm.state("ledger-1"))[0], (await swarm.state("ledger-2"))[0]) == (
        "gate",
        "waiting",
    )
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state("ledger-2") == ("running", "released")
    capsys.readouterr()
    await swarm.merges()
    await swarm.go_on("ledger-2")
    assert "no pack waits behind ledger-2: make pack FILE=" in capsys.readouterr().out
    # one that is loaded later is checked with the ones before it, and starts at once
    assert await swarm.pack(program(3).replace("gates: [full]", "gates: [lint]")) == 1
    assert "leaves out full" in capsys.readouterr().out
    await swarm.pack(program(3))
    assert (await swarm.state("ledger-3"))[0] == "running"
    with pytest.raises(Refused, match="as a new prompt after it"):
        await swarm.pack(program(1, change={1: "x"}))


async def test_a_gate_grows_when_the_pack_does(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state() == ("gate", "merged")
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")
    assert not swarm.fake.open_issues("needs-human")


# --- the checklist --------------------


LIST = ("- [ ] `tests/test_s1.py::test_one` passes on `integration`\n- [ ] all CI gates are green\n"
        "- [ ] `docs/ledger.md` is there\n- [ ] the owner has seen it")  # fmt: skip


def answers(ok=True, seen=None):
    def ask(names, since, say=print):
        if seen is not None:
            seen.append((names, since))
        found = [{"kind": k[:-1], "name": n, "ok": ok, "said": "" if ok else "not collected"}
                 for k in ("tests", "gates") for n in names[k]]  # fmt: skip
        return {"green": ok, "stage": "full", "acceptance": found, "commit": TIP}

    return ask


async def test_the_checklist_is_looked_at_item_by_item(swarm):
    seen = []
    await swarm.pack(pack_text(n=1, checklist=LIST))
    await swarm.tick()
    await swarm.merges(answers(seen=seen))
    assert seen == [({"tests": ["tests/test_s1.py::test_one"], "gates": ["full"],
                      "allow_missing_gates": []}, TIP)]  # fmt: skip
    items = json.loads((await swarm.row())["checklist"])
    assert [i["state"] for i in items] == ["met", "met", "unmet", "person"]
    [issue] = swarm.fake.open_issues("needs-human")
    assert (
        "- [ ] **not met:** docs/ledger.md is there — docs/ledger.md: is not there" in issue["body"]
    )
    with pytest.raises(Refused, match="1 of the checklist of ledger-1 is not met"):
        await swarm.go_on("ledger-1", ask=answers())
    swarm.fake.files["docs/ledger.md"] = "x"  # and now it is there: no ANYWAY= needed
    await swarm.go_on("ledger-1", ask=answers())
    assert (await swarm.state())[0] == "passed"


async def test_a_red_name_in_the_checklist_holds_the_gate(swarm):
    await swarm.pack(pack_text(n=1, checklist=LIST))
    await swarm.tick()
    await swarm.merges(answers(ok=False))
    with pytest.raises(Refused, match="test_one: not collected"):
        await swarm.go_on("ledger-1", ask=answers(ok=False))
    await swarm.go_on("ledger-1", anyway=True)
    assert (await swarm.state())[0] == "passed"


def test_what_cannot_be_looked_at_is_said():
    pack = forms.read("p.md", pack_text(n=1, checklist=LIST))
    found = checklist.evaluate(pack, TIP, type("F", (), {"there": lambda s, p: True})())
    assert [i["state"] for i in found] == ["unknown", "unknown", "met", "person"]
    assert "not looked at" in found[0]["said"]


# --- how long a task's text may be --------------------


def test_long_rules_are_cut_evenly_and_short_ones_stay_whole():
    rules = [("a", "x" * 100), ("b", "y" * 39_000), ("c", "z" * 39_000)]
    cut = release.fair(rules)
    assert cut[0] == rules[0] and all("cut here" in text for _, text in cut[1:])
    assert sum(len(t) for _, t in cut) < release.MAX_RULES + 300
    assert release.fair(rules[:2]) == rules[:2] and release.fair([]) == []


async def test_a_text_no_message_holds_is_red_and_not_sent(swarm, monkeypatch):
    """The relay would send it again for ever, and nothing after it."""
    monkeypatch.setattr(release, "MAX_BODY", 500)
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    assert await swarm.state() == ("red", "red")
    assert await swarm.conn.fetchval("SELECT count(*) FROM outbox") == 0


# --- where it stands --------------------


async def test_the_status_says_where_every_pack_stands(swarm, monkeypatch):
    assert await status.brief(swarm.conn) == []
    await swarm.pack(program(1), program(2))
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    lines = await status.brief(swarm.conn)
    assert lines[1] == "packs"
    assert re.match(r"  ledger-1: 0 of 1 merged; RED: prompt 1: its task failed: gate red: full; "
                    r"issue #\d+; make pack-continue PACK=ledger-1$", lines[2])  # fmt: skip
    assert "ledger-2: 0 of 1 merged; waits for the pack ledger-1" in lines[3]
    assert not any("make start" in line for line in lines)
    await swarm.go_on("ledger-1")
    monkeypatch.setenv("PACK_RUNNER", "0")
    assert "the pack runner is not running" in (await status.brief(swarm.conn))[-1]


# --- two at once -----------------------------------------------------------------------


async def test_the_runner_waits_for_a_make_pack_that_is_at_it(swarm):
    await swarm.pack(pack_text(n=1))
    row = await swarm.row()
    line = (await runner.prompts_of(swarm.conn, row["pack_id"]))[0]
    schema = await swarm.conn.fetchval("SELECT current_schema()")
    other = await asyncpg.connect(
        runner.DATABASE_URL, server_settings={"search_path": f"{schema}, public"}
    )
    try:

        async def release_it():
            async with other.transaction():
                await runner.unchanged(other, row, line)

        await release_it()  # nobody else is there
        async with swarm.conn.transaction():
            await swarm.conn.execute("LOCK TABLE packs IN SHARE ROW EXCLUSIVE MODE")
            waits = asyncio.create_task(release_it())
            await asyncio.sleep(0.3)
            assert not waits.done()
            await swarm.conn.execute("UPDATE pack_prompts SET digest='another'")
        with pytest.raises(release.Changed):
            await asyncio.wait_for(waits, 5)
    finally:
        await other.close()


async def test_one_runner_at_a_time(swarm, monkeypatch):
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name: "t")
    seen = []

    async def advance(conn, forge, ask=None):
        seen.append(await runner.tick())  # a second one, while the first is at work

    await swarm.pack(pack_text(n=1))
    schema = await swarm.conn.fetchval("SELECT current_schema()")
    connect = asyncpg.connect
    monkeypatch.setattr(asyncpg, "connect", lambda url: connect(
        url, server_settings={"search_path": f"{schema}, public"}))  # fmt: skip
    monkeypatch.setattr(runner, "advance", advance)
    assert await runner.tick() is True and seen == [False]


# --- the commands ----------------------------------------------------------------------


@pytest.fixture
def typed(tmp_path):
    """The make targets with a runtime that notes what it is asked for."""
    calls, runtime = tmp_path / "calls", tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
printf '<%s>' "$@" >> {calls}; echo >> {calls}
case "$*" in
  "ps -q "*pack-runner*) [ -z "${{RUNNER_UP:-}}" ] || echo id ;;
  "ps -aq "*pack-runner*) [ -z "${{RUNNER_THERE:-}}" ] || echo id ;;
  "ps -q "*) echo id ;;
  *"agent.packs start"*) cat > {tmp_path}/in; exit "${{START_RC:-0}}" ;;
  "exec id psql"*"FROM packs"*) [ -z "${{PACKS_GO_ON:-}}" ] || echo 1 ;;
  compose*) exit "${{COMPOSE_RC:-0}}" ;;
esac
""")
    runtime.chmod(0o755)

    def run(*args, **env):
        calls.write_text("")
        done = subprocess.run(["make", "--no-print-directory", f"RUNTIME={runtime}", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=60, env={**os.environ, **env})  # fmt: skip
        return done.returncode, done.stdout + done.stderr, calls.read_text()

    return run


def test_make_pack_hands_on_what_is_typed_and_starts_the_runner(typed, tmp_path):
    pack = tmp_path / "my $pack.md"
    pack.write_text("x")
    rc, out, calls = typed(
        "pack", f"FILE={pack}", "MODEL=gpt-5.2 $x", "ENGINE=codex", "FROM=2", "TO=P3"
    )
    assert rc == 0, out
    assert ("<agent.packs><start><--repo-name=><--from=2><--to=P3><--engine=codex>"
            "<--model=gpt-5.2 $x>") in calls  # fmt: skip
    assert "<AIDER_MODEL=ollama/maxwell1500/ornith-9b:Q4_K_M>" in calls
    up = "<compose><-f><deploy/compose.yaml><-f><deploy/compose.packs.yaml><up><-d><--no-deps><pack-runner>"
    assert calls.index("<start>") < calls.index(up) < calls.index("<agent.packs><status><--wait>")
    # the Makefile's own defaults of ENGINE and PACK are nothing a person typed
    calls = typed("pack", f"FILE={pack}")[2]
    assert "<--engine=>" in calls and "<--model=>" in calls
    rc, out, calls = typed("pack", f"FILE={pack}", START_RC="1")
    assert rc != 0 and "pack-runner" not in calls
    rc, out, _ = typed("pack")
    assert rc != 0 and "usage: make pack FILE=" in out


def test_the_other_commands(typed):
    rc, out, _ = typed("pack-continue")
    assert rc != 0 and "usage: make pack-continue PACK=" in out
    calls = typed("pack-continue", "PACK=ledger-1", "ANYWAY=1")[2]
    assert "<agent.packs><continue><--pack><ledger-1><--anyway>" in calls and "<up>" in calls
    assert "--anyway" not in typed("pack-continue", "PACK=a")[2]
    assert "<agent.packs><status><ledger-1>" in typed("pack-status", "PACK=ledger-1")[2]
    assert "<PACK_RUNNER=0>" in typed("pack-status")[2]
    assert "<PACK_RUNNER=1>" in typed("pack-status", RUNNER_UP="1")[2]


def test_start_and_stop_take_the_runner_with_them(typed):
    # there, or taken away by `make clean` while a pack goes on
    for env, does in (({}, False), ({"RUNNER_THERE": "1"}, True), ({"PACKS_GO_ON": "1"}, True)):
        done = typed("--eval=x: ; @./scripts/pack.sh runner", "x", **env)
        assert done[0] == 0 and ("<up>" in done[2]) == does, done
    for env, does in (({}, False), ({"RUNNER_UP": "1"}, True)):
        done = typed("--eval=x: ; @./scripts/pack.sh runner-down", "x", **env)
        assert done[0] == 0 and ("<stop><pack-runner>" in done[2]) == does, done
    for name, call in (("start", "runner"), ("stop", "runner-down"), ("add_repo", "runner-down")):
        with open(os.path.join(ROOT, "scripts", f"{name}.sh")) as f:
            script = f.read()
        assert f"\n./scripts/pack.sh {call} # lane B" in script
    # add_repo.sh: down before it asks for tasks at work, up again however it ends
    assert script.index("pack.sh runner-down # lane B") < script.index("SELECT count(*) FROM tasks")
    assert re.search(r"^trap .*env -u FORGEJO_REPO -u FORGEJO_OWNER ./scripts/pack.sh runner' EXIT$",
                     script, re.M)  # fmt: skip
    done = typed("-n", "down")
    assert done[1].index("pack.sh runner-gone") < done[1].index("compose.yaml down")
    assert "<rm><-sf><pack-runner>" in typed("pack-runner-gone", RUNNER_THERE="1")[2]
    assert "<rm>" not in typed("pack-runner-gone")[2]


def test_a_runner_that_does_not_start_is_said(typed, tmp_path):
    (tmp_path / "p.md").write_text("x")
    rc, out, _ = typed("pack", f"FILE={tmp_path}/p.md", COMPOSE_RC="1")
    assert rc != 0 and "the pack is taken in, and its runner did not start: make start" in out


def test_the_runner_has_no_way_out_and_no_rights():
    with open(os.path.join(ROOT, "deploy", "compose.packs.yaml")) as f:
        [(name, service)] = yaml.safe_load(f)["services"].items()
    assert name == "pack-runner" and service["image"] == "swarm-agent:dev"
    assert service["networks"] == ["swarm-internal"] and "ports" not in service
    assert service["read_only"] and service["cap_drop"] == ["ALL"] and "volumes" not in service
    with open(os.path.join(ROOT, ".env.example")) as f:
        example = f.read()
    for name in service["environment"]:
        assert re.search(rf"^#?{name}=", example, re.M), name


# --- what two fresh readers found ---------------------------------------------------------


async def test_a_red_prompt_goes_to_the_engine_that_is_typed_for_it(swarm, capsys):
    await swarm.pack(pack_text())
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    await swarm.pack(pack_text(), first="1", engine="claude", model="claude-opus-5")
    out = capsys.readouterr().out
    assert "prompt 1 runs on claude, claude-opus-5, as backend" in out and "starts again" in out
    await swarm.tick()
    line = await swarm.out()
    task = task_pb2.Task.FromString(line["payload"])
    assert (task.engine, task.model, line["tries"]) == ("claude", "claude-opus-5", 2)
    assert "engine:claude" in line["labels"]
    assert (
        await swarm.conn.fetchval("SELECT subject FROM outbox ORDER BY id DESC LIMIT 1")
        == "swarm.tasks.engine.claude"
    )
    # and to the engine and role the file names by now, when it goes on or starts again
    await fails(swarm)
    await swarm.tick()
    await swarm.pack(pack_text(head="role: frontend\n"), first="1", engine="local")
    await swarm.tick()
    line = await swarm.out()
    assert (line["engine"], line["role"], line["tries"]) == ("", "frontend", 3)


@pytest.mark.parametrize(
    "play, why", [("merge", r"pull request #\d+ is merged"), ("replay", "at work")]
)
async def test_from_does_not_start_again_what_is_not_red_any_more(swarm, play, why):
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    await (refused if play == "merge" else fails)(swarm)
    await swarm.tick()
    line = await swarm.out()
    if play == "merge":
        swarm.fake.merge(line["pr_number"])
    else:  # make dlq-replay
        await swarm.conn.execute("UPDATE tasks SET status='claimed', failure_reason=NULL")
    with pytest.raises(Refused, match=f"prompt 1 is not red any more .{why}.*pack-continue"):
        await swarm.pack(pack_text(n=2), first="1")
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.tasks() == (2 if play == "merge" else 1)


async def test_a_task_that_lives_again_is_waited_for(swarm):
    """Between `make pack-continue` and the runner's next look."""
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    await swarm.go_on("ledger-1")
    await swarm.conn.execute("UPDATE tasks SET status='pending'")
    [said] = await swarm.tick()
    assert "prompt 1: its earlier task goes on" in said
    assert await swarm.tasks() == 1 and await swarm.state() == ("running", "released waiting")
    number = await swarm.done()
    swarm.fake.status(number, "pending")
    await swarm.tick()  # its checks run: no second task beside it
    assert await swarm.tasks() == 1 and not swarm.fake.open_issues("needs-human")
    swarm.fake.merge(number)
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")


@pytest.mark.parametrize("change", [{3: "better"}, {1: "smaller"}])
async def test_a_file_given_after_a_new_start_keeps_the_start(swarm, change):
    await swarm.pack(pack_text())
    await swarm.tick()
    await refused(swarm)
    await swarm.tick()
    old = await swarm.out()
    await swarm.go_on("ledger-1")
    await swarm.pack(pack_text(change=change))
    await swarm.tick()
    new = await swarm.out()
    assert new["task_id"] != old["task_id"] and new["tries"] == 2 and new["task"] == "pending"
    fake = swarm.fake
    assert fake.issues[old["issue"]]["state"] == "closed" == fake.pulls[old["pr_number"]]["state"]
    assert len(fake.open_issues("pack")) == 1
    await swarm.go_on("ledger-1")  # it is running: nothing to do


async def test_a_started_prompt_is_not_taken_out_of_the_file(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    with pytest.raises(Refused, match="red, and the file has another text in its place: FROM=1a"):
        await swarm.pack(pack_text(n=1).replace("## Prompt 1 —", "## Prompt 1a —"))
    await swarm.pack(pack_text(n=1).replace("## Prompt 1 —", "## Prompt 1a —"), first="1a")
    with pytest.raises(Refused, match="no such prompt"):
        await swarm.pack(pack_text(n=1).replace("## Prompt 1 —", "## Prompt 2 —"), first="1")


async def test_a_red_prompt_can_be_left_out(swarm):
    for way in ("FROM", "ANYWAY"):
        name = f"p-{way.lower()}"
        await swarm.pack(pack_text(name))
        await swarm.tick()
        await refused(swarm)
        await swarm.tick()
        old = await swarm.out()
        if way == "FROM":
            await swarm.pack(pack_text(name), first="2")
        else:
            await swarm.go_on(name, anyway=True)
        await swarm.tick()
        assert await swarm.state(name) == ("running", "skipped released waiting")
        fake = swarm.fake
        assert (
            fake.issues[old["issue"]]["state"] == "closed" == fake.pulls[old["pr_number"]]["state"]
        )
        assert not fake.open_issues("needs-human") and len(fake.open_issues("pack")) == 1
        before = await snapshot(swarm)
        await swarm.pack(pack_text(name), first="2")  # the same command again
        assert await snapshot(swarm) == before
        await swarm.merges()
        await swarm.merges()
        await swarm.go_on(name)
        await swarm.tick()


async def test_a_decision_on_old_rows_is_not_written(swarm, monkeypatch):
    # two people type `make pack-continue`, and the runner looks in between
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    looked = start.look

    async def meanwhile(conn, forge, line):
        monkeypatch.setattr(start, "look", looked)
        await swarm.go_on("ledger-1")
        await swarm.tick()
        return "red", "its task failed", None

    monkeypatch.setattr(start, "look", meanwhile)
    with pytest.raises(release.Changed):
        await swarm.go_on("ledger-1")
    assert (await swarm.out())["tries"] == 2 and await swarm.tasks() == 2


async def test_a_pack_that_grows_during_its_checklist_is_not_passed(swarm):
    text = pack_text(n=1, checklist="- [ ] all CI gates are green")
    await swarm.pack(text)
    await swarm.tick()
    await swarm.merges(answers(ok=False))
    loop = asyncio.get_running_loop()

    def ask(names, since, say=print):  # in a thread, for minutes
        longer = pack_text(n=2, checklist="- [ ] all CI gates are green")
        asyncio.run_coroutine_threadsafe(swarm.pack(longer), loop).result(20)
        return answers()(names, since)

    with pytest.raises(release.Changed):
        await swarm.go_on("ledger-1", ask=ask)
    assert await swarm.state() == ("running", "merged waiting")


async def test_an_issue_whose_answer_was_lost_is_not_made_twice(swarm):
    fake = swarm.fake
    await swarm.pack(pack_text(n=1))
    fake.loses = 1
    await swarm.tick()
    assert await swarm.tasks() == 0 and "tried again soon" in (await swarm.row())["reason"]
    await swarm.tick()
    assert await swarm.tasks() == 1 and len(fake.issues) == 1
    await fails(swarm)
    fake.loses = 1
    await swarm.tick()
    await swarm.tick()
    assert len(fake.issues) == 2 and (await swarm.state())[0] == "red"


async def test_an_issue_that_cannot_be_closed_holds_no_pack(swarm):
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    swarm.fake.keeps_open.add((await swarm.out())["issue"])
    await swarm.merges()
    assert await swarm.state() == ("running", "merged released")


async def test_packs_without_a_program_are_given_one_by_one(swarm):
    with pytest.raises(Refused, match="several packs run one after the other when.*p0.md: none"):
        await swarm.pack(pack_text("a"), pack_text("b", first=4))
    with pytest.raises(Refused, match="one `program:`"):
        await swarm.pack(program(1), pack_text("x", head="program: other\n"))
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 0


async def test_one_pack_of_a_program_at_a_time_in_whatever_order_they_come(swarm, capsys):
    await swarm.pack(program(2))
    assert (
        "ledger-2 is number 2 of ledger, and number 1 was not run here" in capsys.readouterr().out
    )
    await swarm.pack(program(1))
    await swarm.pack(program(3))
    await swarm.tick()
    states = [(await swarm.state(f"ledger-{n}"))[0] for n in (1, 2, 3)]
    assert states == ["waiting", "running", "waiting"] and await swarm.tasks() == 1
    assert (await swarm.row("ledger-1"))["reason"] == "waits for the pack ledger-2"
    await swarm.merges()
    await swarm.go_on("ledger-2")
    await swarm.tick()
    states = [(await swarm.state(f"ledger-{n}"))[0] for n in (1, 2, 3)]
    assert states == ["running", "passed", "waiting"]


async def test_a_waiting_pack_that_leaves_its_program_starts(swarm):
    await swarm.pack(program(1), program(2))
    await swarm.pack(pack_text("ledger-2", n=1, first=2, head="number: 2\n"))
    assert (await swarm.state("ledger-2"))[0] == "running"


async def test_a_number_that_is_taken_is_refused(swarm, capsys):
    await swarm.pack(program(1))
    assert await swarm.pack(program(1).replace("pack: ledger-1", "pack: ledger-one")) == 1
    assert "its number 1 is also that of" in capsys.readouterr().out
    assert await swarm.conn.fetchval("SELECT count(*) FROM packs") == 1


async def test_the_triage_and_the_pack_leave_one_issue(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    await fails(swarm)
    first = swarm.forge.needs_human("<!-- triage -->", "[failed] task", "make dlq-replay TASK=…")
    await swarm.conn.execute("UPDATE tasks SET triaged_at=now(), triage_issue=$1", first)
    await swarm.tick()
    [issue] = swarm.fake.open_issues("needs-human")
    assert issue["title"] == "Pack ledger-1: prompt 1 is red"
    assert f"see #{issue['number']}" in swarm.fake.issues[first]["comments"][0]


async def test_a_stop_that_is_overtaken_leaves_no_issue(swarm, monkeypatch):
    await swarm.pack(pack_text(n=2))
    empty = Repository(REPO, {}, {}.__getitem__)
    monkeypatch.setattr(Forge, "snapshot", lambda self: empty)
    stopped = runner._stopped

    async def after_a_change(conn, *a):
        monkeypatch.setattr(runner, "_stopped", stopped)
        await swarm.pack(pack_text(n=2, change={1: "otherwise"}))
        await stopped(conn, *a)

    monkeypatch.setattr(runner, "_stopped", after_a_change)
    await swarm.tick()
    assert (await swarm.state())[0] == "running" and not swarm.fake.open_issues("needs-human")

    async def cut(*a):  # and one that was cut short goes when the prompt is merged
        raise ConnectionResetError("cut")

    monkeypatch.setattr(Forge, "snapshot", lambda self: repository())
    await swarm.tick()
    await fails(swarm)
    monkeypatch.setattr(runner, "_stopped", cut)
    with pytest.raises(ConnectionResetError):
        await swarm.tick()
    assert len(swarm.fake.open_issues("needs-human")) == 1
    swarm.fake.merge(await swarm.done())
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")
    assert not swarm.fake.open_issues("needs-human")


async def test_an_issue_that_is_found_again_says_what_is_so_now(swarm, monkeypatch):
    """The engine was typed between a cut and the next look."""
    await swarm.pack(pack_text(n=1))
    recorded = release._recorded

    async def cut(*a):
        raise ConnectionResetError("cut")

    monkeypatch.setattr(release, "_recorded", cut)
    with pytest.raises(ConnectionResetError):
        await swarm.tick()
    monkeypatch.setattr(release, "_recorded", recorded)
    await swarm.pack(pack_text(n=1).replace("in cents", "in euros"), engine="claude")
    await swarm.tick()
    [issue] = swarm.fake.issues.values()
    assert "engine:claude" in issue["labels"] and "in euros" in issue["body"]
    assert issue["state"] == "open"


async def test_the_text_around_a_prompt_counts_while_it_goes_out(swarm, monkeypatch):
    await swarm.pack(pack_text(n=1))
    recorded = release._recorded

    async def after_a_change(conn, *a):
        monkeypatch.setattr(release, "_recorded", recorded)
        await swarm.pack(pack_text(n=1, head="role: frontend\n").replace("in cents", "in euros"))
        return await recorded(conn, *a)

    monkeypatch.setattr(release, "_recorded", after_a_change)
    await swarm.tick()
    assert await swarm.tasks() == 0
    await swarm.tick()
    line = await swarm.out()
    assert "in euros" in task_pb2.Task.FromString(line["payload"]).title
    assert "role:frontend" in line["labels"]


async def test_a_checklist_that_changes_at_the_gate_is_looked_at(swarm):
    await swarm.pack(pack_text(n=1, checklist="- [ ] `docs/a.md` is there"))
    swarm.fake.files["docs/a.md"] = "x"
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state() == ("gate", "merged")
    await swarm.pack(
        pack_text(n=1, checklist="- [ ] `docs/a.md` is there\n- [ ] `docs/b.md` is there")
    )
    await swarm.tick()
    assert await swarm.state() == ("gate", "merged")
    [issue] = swarm.fake.open_issues("needs-human")
    assert "docs/b.md: is not there" in issue["body"]
    with pytest.raises(Refused, match="docs/b.md"):
        await swarm.go_on("ledger-1")


async def test_a_check_that_was_away_is_asked_again_at_the_gate(swarm):
    from agent import acceptance

    def away(*a, **kw):
        raise acceptance.Unavailable("the local check is not running")

    await swarm.pack(pack_text(n=1, checklist=LIST))
    swarm.fake.files["docs/ledger.md"] = "x"
    await swarm.tick()
    await swarm.merges(away)
    assert (await swarm.row())[
        "reason"
    ] == "checklist: 1 met, 0 not met, 2 not looked at, 1 for a person"
    with pytest.raises(Refused, match="2 of the checklist .* not looked at"):
        await swarm.go_on("ledger-1", ask=away)
    with pytest.raises(Refused, match="not collected"):
        await swarm.go_on("ledger-1", ask=answers(ok=False))
    await swarm.go_on("ledger-1", ask=answers())
    assert (await swarm.state())[0] == "passed"


@pytest.mark.parametrize("item, files, state", [
    ("`src/legacy.py` is deleted", [], "person"), ("`src/legacy.py` is deleted", ["src/legacy.py"], "person"),
    ("No `TODO.md` is left", ["TODO.md"], "person"), ("`Ledger.post` is the only writer", [], "person"),
    ("Tagged `v1.2.0`", [], "person"), ("`feature/ledger` is merged", [], "person"),
    ("`amount.cents` is an integer", [], "person"), ("coverage is above `80.5`", [], "person"),
    ("`example.com` answers", [], "person"), ("`docs/ledger.md` exists", ["docs/ledger.md"], "met"),
    ("`docs/ledger.md` explains rounding, and the owner has signed it", ["docs/ledger.md"], "person"),
    ("`docs/ledger.md` explains rounding", [], "unmet"), ("`docs/adr/` and `README.md`", ["docs/adr/1.md"], "unmet"),
    ("All CI gates are green on `integration` and the owner has signed off", [], "person"),
    ("All CI gates are green", [], "met"), ("`.swarm/checks.toml` is there", [".swarm/checks.toml"], "met"),
])  # fmt: skip
def test_an_item_is_met_when_all_it_says_was_looked_at(item, files, state):
    pack = forms.read("p.md", pack_text(n=1, checklist=f"- [ ] {item}"))
    there = type("F", (), {"there": lambda s, p: any(f.startswith(p) for f in files)})()
    [found] = checklist.evaluate(pack, TIP, there, answers())
    assert found["state"] == state, found


async def test_a_model_of_the_pack_is_kept_or_named(swarm, capsys):
    head = "model: claude-opus-5\n"
    with pytest.raises(Refused, match="ENGINE=claude"):
        await swarm.pack(pack_text(head=head, n=1))
    await swarm.pack(pack_text(head=head, n=1), engine="claude")
    assert tuple(await swarm.conn.fetchrow("SELECT engine, model FROM pack_prompts")) == (
        "claude",
        "claude-opus-5",
    )
    capsys.readouterr()
    await swarm.pack(pack_text("b", head=head, n=1), engine="codex")
    assert "prompt 1 asks for `claude-opus-5`, which codex does not run" in capsys.readouterr().out


async def test_packs_of_another_repository_stand_still_and_say_so(swarm, monkeypatch):
    await swarm.pack(pack_text())
    await swarm.tick()
    monkeypatch.setenv("FORGEJO_REPO", "other")
    monkeypatch.setenv("PACK_RUNNER", "0")
    lines = await status.brief(swarm.conn)
    assert "stands still on swarm/sandbox-repo, the active repository is swarm/other" in lines[2]
    assert len(lines) == 3  # and no word of a runner that is down
    with pytest.raises(
        Refused, match="is on swarm/sandbox-repo, and the active repository is swarm/other"
    ):
        await start.go_on(swarm.conn, Forge("t"), "ledger-1")


async def test_a_rule_with_two_definitions_stops_the_prompt(swarm, monkeypatch):
    await swarm.pack(pack_text(n=1))
    two = {
        "docs/invariants.md": "- INV-001: No float.\n",
        "docs/billing/invariants.md": "- INV-001: No VAT.\n",
    }
    monkeypatch.setattr(Forge, "snapshot", lambda self: Repository(REPO, two, two.__getitem__))
    await swarm.tick()
    assert "INV-001: " in (await swarm.row())["reason"] and (await swarm.state())[0] == "red"


# --- what the third reader found ----------------------------------------------------------


def with_one(text, number, before, title="Between"):
    """`text` with one more prompt before the prompt `before`."""
    block = pack_text(n=1).split("Step 1\n\n")[1].split("## Pack")[0]
    return text.replace(
        f"## Prompt {before} —", f"## Prompt {number} — {title}\n\n{block}\n## Prompt {before} —"
    )


def charter(*numbers, name="c"):
    return f"---\npack: {name}\n---\n" + "\n".join(
        f"**P{n} · Step {n}.** do {n}. *Accept:* `tests/test_s{n}.py::test_one`\n" for n in numbers
    )


async def red_at(swarm, number, text, play=fails, name="ledger-1"):
    await swarm.pack(text)
    await swarm.tick()
    for _ in range(number - 1):
        await swarm.merges()
    await play(swarm)
    await swarm.tick()
    assert (await swarm.state(name))[0] == "red"
    return await swarm.out()


async def numbers(swarm, name="ledger-1"):
    row = await swarm.row(name)
    return {p["number"]: p["status"] for p in await runner.prompts_of(swarm.conn, row["pack_id"])}


async def ends(swarm, name="ledger-1"):
    """Everything that is left merges; the gate is passed; nothing of the pack stays open."""
    while (await swarm.state(name))[0] == "running":
        await swarm.merges()
    await swarm.go_on(name)
    await swarm.tick()
    assert (await swarm.state(name))[0] == "passed"
    assert not swarm.fake.open_issues("pack") and not swarm.fake.open_issues("needs-human")
    assert not [n for n, p in swarm.fake.pulls.items() if p["state"] == "open"]


async def test_a_prompt_that_was_left_out_stays_so_wherever_it_stands(swarm, capsys):
    await red_at(swarm, 2, pack_text())
    await swarm.go_on("ledger-1", anyway=True)
    capsys.readouterr()
    await swarm.pack(with_one(pack_text(), "1a", 2))
    out = capsys.readouterr().out
    assert "prompt 1a is new" in out and "prompt 2" not in out and "prompt 3" not in out
    assert await numbers(swarm) == {"1": "merged", "1a": "waiting", "2": "skipped", "3": "waiting"}
    await swarm.tick()
    assert (await swarm.out())["number"] == "1a"
    await ends(swarm)


async def test_from_is_about_the_prompts_and_not_their_places(swarm, capsys):
    await swarm.pack(program(1))
    text = pack_text("ledger-2", n=3, head="program: ledger\nnumber: 2\n")
    await swarm.pack(text, first="2")
    for typed in ({}, dict(first="2")):
        await swarm.pack(with_one(text, "1a", 2), **typed)
        assert (await numbers(swarm, "ledger-2")) == {
            "1": "skipped",
            "1a": "skipped",
            "2": "waiting",
            "3": "waiting",
        }
    assert "prompt 1a is new, and left out" in capsys.readouterr().out
    # and when the one that was left out is gone from the file, nobody takes its place
    await swarm.pack(pack_text("ledger-2", n=2, first=2, head="program: ledger\nnumber: 2\n"))
    assert await numbers(swarm, "ledger-2") == {"2": "waiting", "3": "waiting"}
    assert "prompt 1 is gone" in capsys.readouterr().out


async def test_prompts_that_are_numbered_anew_are_the_same_prompts(swarm, capsys):
    """A form without numbers of its own: one put before the others moves them all."""
    old = await red_at(swarm, 2, pack_text(n=3))
    await swarm.go_on("ledger-1", anyway=True)
    text = pack_text(n=3)
    for n in (3, 2):
        text = text.replace(f"## Prompt {n} —", f"## Prompt {n + 1} —")
    capsys.readouterr()
    await swarm.pack(with_one(text, "2", 3))
    said = capsys.readouterr().out
    assert "prompt 4 was prompt 3" in said and "prompt 2 is new" in said and "new text" not in said
    lines = await runner.prompts_of(swarm.conn, (await swarm.row())["pack_id"])
    assert [(p["number"], p["status"], p["issue"]) for p in lines[1:]] == [
        ("2", "waiting", None),
        ("3", "skipped", old["issue"]),
        ("4", "waiting", None),
    ]
    await swarm.tick()
    assert swarm.fake.issues[old["issue"]]["state"] == "closed"
    await ends(swarm)


async def test_from_names_the_first_to_run_in_the_file_as_it_is_now(swarm, capsys):
    smaller = with_one(pack_text(n=2), "0", 1, "Smaller first")
    await red_at(swarm, 1, pack_text(n=2))
    with pytest.raises(
        Refused, match="prompt 1 is red, and the file has another before it: FROM=0"
    ):
        await swarm.pack(smaller)
    await swarm.pack(smaller, first="1")
    out = capsys.readouterr().out
    assert "prompt 0 is new, and left out" in out and "prompt 1 starts again, as a new task" in out
    assert await numbers(swarm) == {"0": "skipped", "1": "waiting", "2": "waiting"}
    await swarm.tick()
    await fails(swarm)
    await swarm.tick()
    await swarm.pack(smaller, first="0")
    out = capsys.readouterr().out
    assert (
        "prompt 0 is back" in out and "goes on with prompt 0, prompt 1 starts again after it" in out
    )
    await swarm.tick()
    line = await swarm.out()
    assert (line["number"], line["tries"], await swarm.tasks()) == ("0", 1, 3)
    await swarm.merges()
    line = await swarm.out()
    assert (line["number"], line["tries"]) == ("1", 3)
    await ends(swarm)


async def test_a_released_prompt_keeps_its_place(swarm):
    await swarm.pack(pack_text())
    await swarm.tick()
    await swarm.merges()
    with pytest.raises(
        Refused,
        match="has “Between” in the place of prompt 1, which is merged: what is new goes after it",
    ):
        await swarm.pack(with_one(pack_text(), "0", 1))
    with pytest.raises(Refused, match="has “Between” in the place of prompt 2, which is at work"):
        await swarm.pack(with_one(pack_text(), "1a", 2))


async def test_a_started_prompt_leaves_the_file_once_it_is_left_out(swarm):
    old = await red_at(swarm, 2, charter(1, 2, 3, 4), name="c")
    with pytest.raises(
        Refused, match="prompt P2 is red, and the file has another text in its place|FROM=P3"
    ):
        await swarm.pack(charter(1, 3, 4))
    await swarm.go_on("c", anyway=True)
    with pytest.raises(Refused, match="prompt P2 was started before, and the file has none"):
        await swarm.pack(charter(1, 3, 4))  # its issue is open still
    await swarm.pack(charter(1, 2, 3, 4), last="P1")  # so that 3 waits
    await swarm.tick()
    assert (await swarm.state("c"))[0] == "held" and swarm.fake.issues[old["issue"]][
        "state"
    ] == "closed"
    await swarm.pack(charter(1, 3, 4))
    assert await numbers(swarm, "c") == {"P1": "merged", "P3": "waiting", "P4": "waiting"}
    await swarm.tick()
    await swarm.go_on("c")
    await swarm.tick()
    await ends(swarm, "c")


async def replay(swarm, task_id):
    """make dlq-replay TASK=<id>"""
    import contextlib

    from scripts import dlq_triage

    class Pool:
        def acquire(self):
            return contextlib.nullcontext(swarm.conn)

    return await dlq_triage.replay_task_by_id(Pool(), str(task_id))


async def test_a_task_is_replayed_while_it_is_its_prompts_own(swarm):
    from scripts.dlq_triage import ReplayRefused

    old = await red_at(swarm, 1, pack_text(n=2))
    assert await replay(swarm, old["task_id"]) == "swarm.tasks.backend"
    with pytest.raises(Refused, match="not red any more"):
        await swarm.pack(pack_text(n=2), first="1")
    await fails(swarm)
    await swarm.go_on("ledger-1")
    with pytest.raises(
        ReplayRefused, match="prompt 1 of the pack ledger-1 starts again as a new task"
    ):
        await replay(swarm, old["task_id"])
    await swarm.tick()
    with pytest.raises(ReplayRefused, match="has another task by now"):
        await replay(swarm, old["task_id"])
    await fails(swarm)
    await swarm.tick()
    new = await swarm.out()
    await swarm.go_on("ledger-1", anyway=True)
    with pytest.raises(ReplayRefused, match="was left out"):
        await replay(swarm, new["task_id"])
    assert await swarm.conn.fetchval("SELECT count(*) FROM tasks WHERE status='pending'") == 0


async def test_a_task_of_no_pack_is_replayed_as_ever(swarm):
    tid = "00000000-0000-4000-8000-000000000001"
    task = task_pb2.Task(task_id=tid, role="backend", title="t")
    await swarm.conn.execute("INSERT INTO tasks(task_id, role, status, title, budget_tokens, payload) VALUES($1, 'backend', 'failed', 't', 1, $2)",
                             tid, task.SerializeToString())  # fmt: skip
    assert await replay(swarm, tid) == "swarm.tasks.backend"
    await swarm.conn.execute("UPDATE tasks SET status='failed'")
    await swarm.conn.execute("DROP TABLE pack_prompts, packs")  # before migration 016
    assert await replay(swarm, tid) == "swarm.tasks.backend"


@pytest.mark.parametrize("command", ["FROM", "continue", "ANYWAY"])
async def test_a_replay_at_the_same_moment_wins(swarm, monkeypatch, command):
    """The task was over when it was looked at, and lives when the decision is written."""
    old = await red_at(swarm, 1, pack_text(n=2))
    looked = start.look

    async def look(conn, forge, line):
        found = await looked(conn, forge, line)
        await replay(swarm, old["task_id"])
        return found

    monkeypatch.setattr(start, "look", look)
    with pytest.raises(release.Changed, match="started again at this moment"):
        if command == "FROM":
            await swarm.pack(pack_text(n=2), first="2")
        else:
            await swarm.go_on("ledger-1", anyway=command == "ANYWAY")
    assert await swarm.state() == ("red", "red waiting")


@pytest.mark.parametrize(
    "smaller",
    [
        pack_text(n=2, change={1: "smaller"}),
        with_one(pack_text(n=2, change={1: "smaller"}), "0", 1),
    ],
)
async def test_a_text_that_never_went_out_does_not_count_as_merged(swarm, smaller):
    old = await red_at(swarm, 1, pack_text(n=2), refused)
    first = forms.read("p.md", smaller).prompts[0].number
    await swarm.pack(smaller, first=first)
    swarm.fake.merge(old["pr_number"])  # by a person, before the runner looks
    await swarm.tick()
    if first == "0":  # that is another prompt, and it runs
        assert await numbers(swarm) == {"0": "released", "1": "waiting", "2": "waiting"}
        await swarm.merges()
    assert (await swarm.state())[0] == "red" and (await numbers(swarm))["1"] == "red"
    assert "is merged, with the text the prompt had before" in (await swarm.row())["reason"]
    [issue] = swarm.fake.open_issues("needs-human")
    assert (
        "What its new text adds goes into a new prompt" in issue["body"]
        and "ANYWAY" not in issue["body"]
    )
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert (await numbers(swarm))["1"] == "merged"
    await ends(swarm)


async def test_an_earlier_task_with_the_old_text_is_waited_for(swarm):
    await red_at(swarm, 1, pack_text(n=1))
    await swarm.pack(pack_text(n=1, change={1: "smaller"}), first="1")
    await swarm.conn.execute("UPDATE tasks SET status='pending', failure_reason=NULL")  # by hand
    await swarm.tick()
    assert (
        "with the text it had before, is not over: waits for its turn"
        in (await swarm.row())["reason"]
    )
    assert await swarm.tasks() == 1 and await swarm.state() == ("running", "waiting")
    await swarm.conn.execute("UPDATE tasks SET status='failed', failure_reason='again'")
    await swarm.tick()
    assert (
        await swarm.tasks() == 2
        and "smaller" in task_pb2.Task.FromString((await swarm.out())["payload"]).title
    )


async def test_a_merge_while_the_runner_clones_is_seen(swarm, monkeypatch):
    old = await red_at(swarm, 1, pack_text(n=2), refused)
    await swarm.go_on("ledger-1")

    def snapshot(self):
        swarm.fake.merge(old["pr_number"])
        return repository()

    monkeypatch.setattr(Forge, "snapshot", snapshot)
    await swarm.tick()
    assert await swarm.tasks() == 1
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")


# what a lost answer left in Forgejo, in no table: each is closed when the pack goes on


async def test_no_issue_stays_when_its_answer_was_lost(swarm, monkeypatch):
    fake, snap = swarm.fake, Forge.snapshot
    # a prompt's own, and the text changes
    await swarm.pack(pack_text(n=2))
    fake.loses = 1
    await swarm.tick()
    await swarm.pack(pack_text(n=2, change={1: "better"}))
    await swarm.tick()
    assert len(fake.open_issues("pack")) == 1 and len(fake.issues) == 2
    # that of a red prompt, which is then left out
    await swarm.merges()
    await fails(swarm)
    fake.loses = 1
    await swarm.tick()
    assert (await swarm.state())[0] == "running" and len(fake.open_issues("needs-human")) == 1
    await swarm.conn.execute(
        "UPDATE pack_prompts SET tries=tries+1 WHERE position=2"
    )  # its mark is another by now
    await swarm.tick()
    assert [i["title"] for i in fake.open_issues("needs-human")] == [
        "Pack ledger-1: prompt 2 is red"
    ]
    # that of the gate, and the pack grows
    await swarm.go_on("ledger-1", anyway=True)
    fake.loses = 1
    await swarm.tick()
    assert (await swarm.state())[0] == "running"
    await swarm.pack(pack_text(n=3, change={1: "better"}))
    await swarm.tick()
    assert [i["title"] for i in fake.open_issues("pack")] == ["Step 3 (ledger-1, prompt 3)"]
    # and of a rule that was gone
    await fails(swarm)
    await swarm.tick()
    await swarm.go_on("ledger-1")
    monkeypatch.setattr(Forge, "snapshot", lambda self: Repository(REPO, {}, {}.__getitem__))
    fake.loses = 1
    await swarm.tick()
    monkeypatch.setattr(Forge, "snapshot", snap)
    await swarm.tick()
    assert [i["title"] for i in fake.open_issues("pack")] == ["Step 3 (ledger-1, prompt 3)"]
    await ends(swarm)


async def test_the_issues_of_other_packs_are_left_alone(swarm):
    fake = swarm.fake
    await swarm.pack(pack_text("ledger", n=1))
    await swarm.pack(pack_text("ledger-1", n=1, first=2))
    await swarm.tick()
    assert len(fake.open_issues("pack")) == 2
    person = fake.issues[fake.number]["number"]
    fake.issues[person]["body"] += "\n\na person's own words below the mark"
    await swarm.conn.execute("DELETE FROM pack_prompts WHERE number='1'")
    await swarm.conn.execute("DELETE FROM packs WHERE name='ledger'")
    await swarm.merges()
    assert [i["title"] for i in fake.open_issues("pack") if "STOP" not in i["title"]] == [
        "Step 1 (ledger, prompt 1)"
    ]


async def test_a_red_stop_that_was_overtaken_leaves_one_issue(swarm):
    """The needs-human issue of a stop whose number no row holds any more."""
    await red_at(swarm, 1, pack_text(n=1))
    await swarm.conn.execute("UPDATE packs SET status='running', issue=NULL")
    await swarm.conn.execute("UPDATE pack_prompts SET status='waiting'")
    await swarm.tick()
    assert await swarm.tasks() == 2 and not swarm.fake.open_issues("needs-human")


async def test_the_triage_issue_of_a_replayed_task_is_closed(swarm, monkeypatch):
    """Red; make dlq-replay; it fails again; the morning triage sees it before a person."""
    await red_at(swarm, 1, pack_text(n=1))
    await swarm.conn.execute("UPDATE tasks SET triaged_at=NULL")
    first = swarm.forge.needs_human("<!-- triage -->", "[failed] task", "make dlq-replay TASK=…")
    await swarm.conn.execute("UPDATE tasks SET triaged_at=now(), triage_issue=$1", first)
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert swarm.fake.issues[first]["state"] == "closed"
    # and one Forgejo did not close at the first try is tried again
    await fails(swarm)
    second = swarm.forge.needs_human("<!-- triage -->", "[failed] task", "make dlq-replay TASK=…")
    line = await swarm.out()
    await swarm.conn.execute(
        "UPDATE tasks SET triaged_at=now(), triage_issue=$1 WHERE task_id=$2",
        second,
        line["task_id"],
    )
    close = Forge._close

    def away(self, kind, number, comment):
        if number == second:
            raise Unreachable("Forgejo: HTTP 503")
        close(self, kind, number, comment)

    monkeypatch.setattr(Forge, "_close", away)
    await swarm.tick()
    assert (await swarm.state())[0] == "running"
    monkeypatch.setattr(Forge, "_close", close)
    await swarm.tick()
    assert (await swarm.state())[0] == "red" and swarm.fake.issues[second]["state"] == "closed"
    await swarm.go_on("ledger-1")
    await swarm.tick()
    await ends(swarm)


async def test_the_triage_finds_nothing_to_do_after_a_red_stop(swarm):
    await red_at(swarm, 1, pack_text(n=1))
    row = await swarm.conn.fetchrow("SELECT triaged_at, triage_issue FROM tasks")
    assert row["triaged_at"] and row["triage_issue"] == (await swarm.row())["issue"]


async def test_a_pull_request_that_cannot_be_closed_holds_no_pack(swarm):
    old = await red_at(swarm, 1, pack_text(n=2), refused)
    swarm.fake.keeps_open.add(old["pr_number"])
    await swarm.go_on("ledger-1")
    await swarm.tick()
    assert await swarm.state() == ("running", "released waiting") and await swarm.tasks() == 2
    assert swarm.fake.pulls[old["pr_number"]]["comments"] == []


async def test_what_forgejo_does_not_close_because_it_is_away_is_closed_later(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    line = await swarm.out()
    handle, away = swarm.fake.handle, [True]

    def down(method, path, query, body):
        if away[0] and method == "PATCH" and path == ["issues", str(line["issue"])]:
            return 503, {"message": "down"}
        return handle(method, path, query, body)

    swarm.fake.handle = down
    await swarm.merges()
    assert await swarm.state() == ("running", "released")
    away[0] = False
    await swarm.tick()
    assert (
        swarm.fake.issues[line["issue"]]["state"] == "closed" and (await swarm.state())[0] == "gate"
    )


# --- the checklist


@pytest.mark.parametrize("item, files, state", [
    ("All tests pass and `docs/a.md` is there", ["docs/a.md"], "person"),
    ("The full suite is green, and `docs/a.md` is there", ["docs/a.md"], "person"),
    ("The checks pass, `docs/a.md` is present", ["docs/a.md"], "person"),
    ("CI is green on main and `docs/a.md` is there", ["docs/a.md"], "person"),
    ("`docs/a.md` is merged into main", ["docs/a.md"], "person"),
    ("All CI gates are green on main", [], "person"), ("All CI gates are green on every commit", [], "person"),
    ("All tests and gates are green", [], "person"), ("`full` is green in every run", [], "person"),
    ("All tests are green, `tests/test_s1.py::test_one` among them", [], "person"),
    ("`docs/adr/` has 3 files", ["docs/adr/1.md"], "person"), ("`docs/a.md`, 20 lines", ["docs/a.md"], "person"),
    ("`full` is green", [], "met"), ("Every named test passes", [], "met"), ("The gate `full` is green", [], "met"),
    ("All named tests and all CI gates are green on `integration`", [], "met"),
    ("The tests `tests/test_s1.py::test_one` and `tests/test_s1.py::test_two` pass", [], "met"),
    ("The files `docs/a.md` and `docs/b.md` exist", ["docs/a.md", "docs/b.md"], "met"),
])  # fmt: skip
def test_an_item_that_claims_more_than_its_names_is_for_a_person(item, files, state):
    pack = forms.read("p.md", pack_text(n=1, checklist=f"- [ ] {item}"))
    there = type("F", (), {"there": lambda s, p: any(f.startswith(p) for f in files)})()
    [found] = checklist.evaluate(pack, TIP, there, answers())
    assert found["state"] == state, found


async def test_a_gate_that_joins_the_header_at_the_stop_gate_is_looked_at(swarm):
    text = pack_text(n=1, checklist="- [ ] all CI gates are green")
    await swarm.pack(text)
    await swarm.tick()
    await swarm.merges(answers())
    assert (await swarm.state())[0] == "gate"
    await swarm.pack(text.replace("gates: [full]", "gates: [full, lint]"))
    asked = []
    await swarm.tick(answers(ok=False, seen=asked))
    assert (
        asked[-1][0]["gates"] == ["full", "lint"] and "1 not met" in (await swarm.row())["reason"]
    )
    assert len(swarm.fake.open_issues("needs-human")) == 1


async def test_the_gate_says_which_prompts_were_left_out(swarm):
    await red_at(swarm, 2, pack_text(n=2))
    await swarm.go_on("ledger-1", anyway=True)
    await swarm.tick()
    [issue] = swarm.fake.open_issues("needs-human")
    assert issue["body"].startswith(
        "Of the pack `ledger-1` are merged into `integration`: 1. Left out by a person: 2."
    )
    await swarm.pack(pack_text(n=2), engine="claude")  # of nobody who runs
    assert (await swarm.state())[0] == "gate"
    await ends(swarm)
    await swarm.pack(pack_text(n=2))  # the same file once more
    await swarm.pack(pack_text(n=2), engine="codex", last="2")
    assert ((await swarm.row())["engine"], (await swarm.row())["until"]) == ("claude", None)


# --- what is typed is said


async def test_an_engine_for_a_red_prompt_is_said_before_it_costs(swarm, capsys):
    await red_at(swarm, 1, pack_text(n=1))
    capsys.readouterr()
    await swarm.pack(pack_text(n=1), engine="claude")
    out = capsys.readouterr().out
    assert "prompt 1 runs on claude, as backend" in out and "nothing changed" not in out
    assert await swarm.state() == ("red", "red")
    await swarm.pack(pack_text(n=1), engine="claude")
    assert "nothing changed; it is red" in capsys.readouterr().out
    await swarm.go_on("ledger-1")
    assert "prompt 1 starts again, as a new task on claude" in capsys.readouterr().out
    await swarm.tick()
    assert (await swarm.out())["engine"] == "claude"
    await swarm.pack(pack_text(n=1), engine="local")  # it is out: that is for what comes
    assert "what starts from now on runs on local" in capsys.readouterr().out


async def test_to_whose_prompt_is_gone_holds_after_the_one_before(swarm, capsys):
    await swarm.pack(charter(1, 2, 3), last="P2")
    await swarm.pack(charter(1, 3))
    assert "prompt P2, where TO= holds, is gone: held after prompt P1" in capsys.readouterr().out
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state("c") == ("held", "merged waiting")
    await swarm.pack(charter(3, 4, name="d"), last="P3")
    await swarm.pack(charter(4, name="d"))
    assert "held before the first prompt" in capsys.readouterr().out
    await swarm.tick()
    assert await swarm.state("d") == ("held", "waiting")


async def test_to_before_a_prompt_that_is_to_come_is_refused(swarm):
    await swarm.pack(pack_text(n=3))
    await swarm.tick()
    await swarm.merges()
    await swarm.merges()
    with pytest.raises(Refused, match="TO=2 comes before prompt 3"):
        await swarm.pack(pack_text(n=4), last="2")
    assert await swarm.state() == ("running", "merged merged released")


async def test_a_hold_that_is_lifted_at_the_same_moment_does_not_hold(swarm, monkeypatch):
    await swarm.pack(pack_text(n=2), last="1")
    await swarm.tick()
    await swarm.merges()
    await swarm.conn.execute("UPDATE packs SET status='running'")
    read = runner.prompts_of

    async def meanwhile(conn, pack_id):
        monkeypatch.setattr(runner, "prompts_of", read)
        await swarm.conn.execute("UPDATE packs SET until=NULL")
        return await read(conn, pack_id)

    monkeypatch.setattr(runner, "prompts_of", meanwhile)
    await swarm.tick()
    assert (await swarm.state())[0] == "running"
    await swarm.tick()
    assert await swarm.state() == ("running", "merged released")


async def test_to_typed_while_a_prompt_goes_out_counts(swarm, monkeypatch):
    await swarm.pack(pack_text(n=2))
    await swarm.tick()
    recorded = release._recorded

    async def after_to(conn, *a):
        monkeypatch.setattr(release, "_recorded", recorded)
        await swarm.pack(pack_text(n=2), last="1")
        return await recorded(conn, *a)

    monkeypatch.setattr(release, "_recorded", after_to)
    await swarm.merges()
    await swarm.tick()
    assert await swarm.state() == ("held", "merged waiting") and await swarm.tasks() == 1


async def test_a_text_that_comes_while_the_gate_is_reached_counts(swarm, monkeypatch):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    needs = Forge.needs_human

    def meanwhile(self, *a):
        monkeypatch.setattr(Forge, "needs_human", needs)
        made.append(needs(self, *a))
        return made[0]

    made: list = []
    evaluate = checklist.evaluate
    loop = asyncio.get_running_loop()

    def slowly(*a):
        monkeypatch.setattr(checklist, "evaluate", evaluate)
        found = evaluate(*a)
        text = pack_text(n=1, checklist="- [ ] another person reads it")
        asyncio.run_coroutine_threadsafe(swarm.pack(text), loop).result(20)
        return found

    monkeypatch.setattr(Forge, "needs_human", meanwhile)
    monkeypatch.setattr(checklist, "evaluate", slowly)
    await swarm.merges()
    assert (await swarm.state())[0] == "running" and swarm.fake.issues[made[0]]["state"] == "closed"
    await swarm.tick()
    [item] = json.loads((await swarm.row())["checklist"])
    assert item["text"] == "another person reads it"


async def test_the_old_checklist_is_gone_when_a_pack_goes_on(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    await swarm.merges()
    assert json.loads((await swarm.row())["checklist"])
    await swarm.pack(pack_text(n=2))
    assert json.loads((await swarm.row())["checklist"]) == []


# --- one after the other


async def test_a_pack_that_has_begun_joins_no_program_at_work(swarm):
    await swarm.pack(program(1))
    await swarm.pack(pack_text("z", n=1, first=5))
    joined = pack_text("z", n=1, first=5, head="program: ledger\nnumber: 2\n")
    with pytest.raises(
        Refused, match="z has begun, and ledger-1 of the program ledger is running: one at a time"
    ):
        await swarm.pack(joined)
    await swarm.tick()
    await fails(swarm)
    await swarm.conn.execute("UPDATE tasks SET status='failed', failure_reason='x'")
    await swarm.tick()
    with pytest.raises(Refused, match="is red"):  # a red one has begun too
        await swarm.pack(joined)


@pytest.mark.parametrize("state", ["red", "held"])
async def test_a_pack_that_stands_still_keeps_its_program(swarm, state):
    if state == "red":
        await red_at(
            swarm,
            1,
            pack_text("ledger-2", n=2, head="program: ledger\nnumber: 2\n"),
            name="ledger-2",
        )
    else:
        await swarm.pack(pack_text("ledger-2", n=2, head="program: ledger\nnumber: 2\n"), last="1")
        await swarm.tick()
        await swarm.merges()
    assert (await swarm.state("ledger-2"))[0] == state
    await swarm.pack(pack_text("ledger-1", n=1, first=7, head="program: ledger\nnumber: 1\n"))
    assert (await swarm.state("ledger-1"))[0] == "waiting"


async def test_what_a_pack_depends_on_is_done_first(swarm, capsys):
    await swarm.pack(pack_text("a", n=1))
    after = pack_text("b", n=1, first=2, head="depends_on: [a, elsewhere-3]\n")
    with pytest.raises(
        Refused, match="b depends on a, which is running: give it when that is done"
    ):
        await swarm.pack(after)
    assert await swarm.row("b") is None
    await swarm.tick()
    await ends(swarm, "a")
    await swarm.pack(after)
    assert "b depends on elsewhere-3, which was not run here" in capsys.readouterr().out
    assert (await swarm.state("b"))[0] == "running"
    # in a program its order sees to that, given together or one by one
    one, two = (
        program(1),
        pack_text(
            "ledger-2", n=1, first=5, head="program: ledger\nnumber: 2\ndepends_on: ledger-1\n"
        ),
    )
    await swarm.pack(two, one)
    assert "not run here" not in capsys.readouterr().out
    assert [(await swarm.state(n))[0] for n in ("ledger-1", "ledger-2")] == ["running", "waiting"]


async def test_a_pack_that_is_passed_takes_no_new_prompts(swarm):
    await swarm.pack(pack_text(n=1))
    await swarm.tick()
    await ends(swarm)
    with pytest.raises(
        Refused, match="has run and its STOP gate is passed: what comes now is a new pack"
    ):
        await swarm.pack(pack_text(n=2))


async def test_two_people_at_once_wait_for_each_other(swarm, monkeypatch):
    """The second reads what the first has written."""
    other = await asyncpg.connect(os.environ["DATABASE_URL"], server_settings={
        "search_path": await swarm.conn.fetchval("SHOW search_path")})  # fmt: skip
    try:
        begun = asyncio.Event()
        news = start._new

        async def slowly(*a):
            begun.set()
            await asyncio.sleep(0.3)
            return await news(*a)

        monkeypatch.setattr(start, "_new", slowly)
        one = asyncio.create_task(swarm.pack(pack_text(n=2)))
        await begun.wait()
        files = [("p.md", pack_text(n=3).encode())]
        two = asyncio.create_task(start.start(files, repository(), Typed(), other, swarm.forge))
        assert await asyncio.gather(one, two) == [0, 0]
    finally:
        await other.close()
    assert await swarm.state() == ("running", "waiting waiting waiting")


async def test_what_stood_before_a_released_prompt_stays_in_the_file(swarm):
    await swarm.pack(charter(1, 2, 3, 4), first="P2")
    await swarm.tick()
    with pytest.raises(
        Refused, match="before prompt P2, which is at work, is gone from the file: put it back"
    ):
        await swarm.pack(charter(2, 3, 4))
