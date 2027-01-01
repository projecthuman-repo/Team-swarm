"""Packs as people have written them, run (lane B, second round). Needs Postgres."""

import pytest
from test_lane_b_packs_run import forge, pack_text, swarm, task_pb2  # noqa: F401

from agent.packs import runner, start, verify


async def test_a_dependency_is_found_by_its_number_in_the_program(swarm, capsys):  # noqa: F811
    """`depends-on: 01` is `ledger-01`, and the first pack called itself `opening`."""
    await swarm.pack(pack_text("opening", n=1, head="program: ledger\nnumber: 1\n"))
    after = pack_text("second", n=1, first=2, head="program: ledger\nnumber: 2\ndepends_on: 01\n")
    await swarm.pack(after)
    assert "was not run here" not in capsys.readouterr().out
    lone = pack_text("third", n=1, first=9, head="program: ledger\nnumber: 9\ndepends_on: 07\n")
    await swarm.pack(lone)
    assert "third depends on ledger-07, which was not run here" in capsys.readouterr().out


# --- a pack in layout 4 (row B11) -----------------------------------------------------------------

BOATS = """# Tern night boat — build pack

Everything here is standard library only.

## P1.1 — Boat repository

**Context for Claude Code.** The harbour has berths.

**Your task.** Write `boats/repository.py`. Then commit on a branch and open a pull request.

**Files you may create or modify.**
- `boats/repository.py`
- `tests/test_boats.py`

**Definition of done.** `tests/test_boats.py` passes.

**Verification.** `pytest tests/test_boats.py` and `make lint` are green.

**Stop and ask if.** The harbour already has a class for boats.

## P1.2 — Boat service

**Your task.** Write `boats/service.py`.

**Definition of done.** `launch` refuses a boat without a name. CI gates: `full`, `lending-check`.

## P2.1 — The light

**Your task.** `boats/light.py` switches the light on.

**Definition of done.** `tests/test_light.py` passes.
"""


def payload(line):
    return task_pb2.Task.FromString(line["payload"])


async def test_an_older_pack_runs_prompt_by_prompt(swarm, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(verify.shutil, "which", lambda name: name if name == "pytest" else None)
    assert await swarm.pack(BOATS, strict=False) == 0
    said = capsys.readouterr().out
    assert "p0: 3 prompts to run" in said
    assert "there is no `make` in the image the agents work in" in said
    await swarm.tick()
    line = await swarm.out()
    task = payload(line)
    assert (line["number"], task.pack.prompt) == ("P1.1", "P1.1")
    assert list(task.pack.tests) == ["tests/test_boats.py"]
    assert task.verify_cmd == "pytest tests/test_boats.py"
    for part in (
        "Everything here is standard library only.",
        "Then commit on a branch and open a pull request.",
        "- `make lint`: there is no `make`",
        "do none of it, only change the files",
        "## When to stop",
        "Touch only these files:\n- `boats/repository.py`\n- `tests/test_boats.py`",
    ):
        assert part in task.title
    assert task.title.partition("\n\n")[2] in swarm.fake.issues[line["issue"]]["body"]
    await swarm.merges()
    line = await swarm.out()
    task = payload(line)
    assert (line["number"], list(task.pack.tests), task.verify_cmd) == ("P1.2", [], "")
    # it is no check here: the pull request says so, and nothing waits for it
    assert list(task.pack.gates) == ["full", "lending-check"]
    assert list(task.pack.allow_missing_gates) == ["lending-check"]
    await swarm.merges()
    assert (await swarm.out())["number"] == "P2.1"
    await swarm.merges()
    assert await swarm.state("p0") == ("gate", "merged merged merged")


async def test_a_condition_to_stop_that_is_met_ends_with_an_issue_for_a_person(swarm):  # noqa: F811
    await swarm.pack(BOATS, strict=False)
    await swarm.tick()
    line = await swarm.out()
    await swarm.conn.execute(  # as the worker writes down SWARM_BLOCKED.md
        "UPDATE tasks SET status='failed', blocked=true, failure_reason="
        "'blocked: The harbour already has a class for boats: harbour/boat.py' WHERE task_id=$1",
        line["task_id"],
    )
    await swarm.tick()
    assert await swarm.state("p0") == ("red", "red waiting waiting")
    (issue,) = swarm.fake.open_issues("needs-human")
    assert issue["title"] == "Pack p0: prompt P1.1 is red"
    assert "was declined: blocked: The harbour already has a class" in issue["body"]
    assert "The prompt says when to stop:\n\n- The harbour already has a class" in issue["body"]
    assert await swarm.tasks() == 1


async def test_a_test_file_the_prompt_may_change_can_be_changed(swarm):  # noqa: F811
    swarm.fake.files["tests/test_boats.py"] = "def test_old(): pass\n"
    await swarm.pack(BOATS, strict=False)
    await swarm.tick()
    line = await swarm.out()
    assert "swarm-tests-change" in line["labels"]
    assert "They go into files that exist (tests/test_boats.py)" in payload(line).title


# --- a prompt that an agent cannot do (row B12) --------------------------------------------------

LIGHT = """# Tern night boat — build pack

## P1.1 — Boat repository

**Your task.** Write `boats/repository.py`.

## P1.2 — The harbour's server

**Your task.** Deploy the service to the staging cluster.

## P1.3 — The light

**Your task.** `boats/light.py` switches the light on.
"""
WHY = "it needs a live cluster: “Deploy the service to the staging cluster.”"


async def held(swarm, capsys):  # noqa: F811
    """-> the issue a person gets, when the first prompt is merged."""
    assert await swarm.pack(LIGHT, strict=False) == 0
    said = capsys.readouterr().out
    held = f"and is held before it: prompt P1.2 needs you: {WHY}"
    assert f"p0: runs up to prompt P1.2, {held}" in said
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state("p0") == ("held", "merged waiting waiting")
    assert await swarm.tasks() == 1
    (issue,) = swarm.fake.open_issues("needs-human")
    assert issue["title"] == "Pack p0: prompt P1.2 needs you" and WHY in issue["body"]
    assert (await swarm.row("p0"))["reason"] == f"prompt P1.2 needs you: {WHY}"
    await swarm.tick()
    assert len(swarm.fake.open_issues("needs-human")) == 1
    return issue


async def test_a_pack_stops_before_the_first_prompt_that_needs_a_person(swarm, capsys):  # noqa: F811
    await held(swarm, capsys)
    with pytest.raises(start.Refused) as refused:
        await swarm.go_on("p0")
    assert f"p0: prompt P1.2 needs you still: {WHY}" in str(refused.value)
    assert "ANYWAY=1 goes on behind it" in str(refused.value)
    assert await swarm.pack(LIGHT, strict=False) == 0  # the same file again changes nothing
    assert "it stays held: prompt P1.2 needs you" in capsys.readouterr().out
    await swarm.tick()
    assert await swarm.state("p0") == ("held", "merged waiting waiting")
    assert len(swarm.fake.open_issues("needs-human")) == 1
    await swarm.go_on("p0", anyway=True)  # a person has done it
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "merged skipped released")
    assert not swarm.fake.open_issues("needs-human")
    await swarm.merges()
    assert await swarm.state("p0") == ("gate", "merged skipped merged")
    assert "Left out by a person: P1.2" in swarm.fake.open_issues("needs-human")[0]["body"]


async def test_a_person_gives_the_prompt_to_an_agent_all_the_same(swarm, capsys):  # noqa: F811
    await held(swarm, capsys)
    await swarm.pack(LIGHT, strict=False, first="P1.2")
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "merged released waiting")
    assert not swarm.fake.open_issues("needs-human")
    # and once it has run, it is not asked again: red, it starts again as any other
    line = await swarm.out()
    failed = "UPDATE tasks SET status='failed', failure_reason='no' WHERE task_id=$1"
    await swarm.conn.execute(failed, line["task_id"])
    await swarm.tick()
    await swarm.go_on("p0")
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "merged released waiting")


READY = LIGHT.replace("Deploy the service to the staging cluster.", "Write `boats/service.py`.")


async def test_from_is_said_of_one_text_and_not_of_the_next(swarm, capsys):  # noqa: F811
    """FROM= named a prompt an agent can do; the file changes before its turn."""
    await swarm.pack(READY, strict=False, first="P1.2")
    await swarm.pack(LIGHT, strict=False)
    assert f"held before it: prompt P1.2 needs you: {WHY}" in capsys.readouterr().out
    await swarm.tick()
    assert await swarm.state("p0") == ("held", "skipped waiting waiting")
    await swarm.pack(LIGHT, strict=False, first="P1.2")  # this one, he says
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "skipped released waiting")


async def test_a_red_prompt_with_another_text_is_asked_about(swarm):  # noqa: F811
    await swarm.pack(READY, strict=False)
    await swarm.tick()
    await swarm.merges()
    line = await swarm.out()
    failed = "UPDATE tasks SET status='failed', failure_reason='no' WHERE task_id=$1"
    await swarm.conn.execute(failed, line["task_id"])
    await swarm.tick()
    assert await swarm.state("p0") == ("red", "merged red waiting")
    before = "## P1.2"
    more = LIGHT.replace(before, f"## P1.1a — The rope\n\n**Your task.** Write `a.py`.\n\n{before}")
    await swarm.pack(more, strict=False, first="P1.1a")
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state("p0") == ("held", "merged merged waiting waiting")


async def test_what_comes_after_to_is_not_announced(swarm, capsys):  # noqa: F811
    await swarm.pack(LIGHT, strict=False, last="P1.1")
    said = capsys.readouterr().out
    assert "held after prompt P1.1" in said and "needs you" not in said.split("p0: ", 1)[1]


async def test_another_text_lets_it_go_on(swarm, capsys):  # noqa: F811
    await held(swarm, capsys)
    await swarm.pack(LIGHT.replace("Deploy the service to the staging cluster.",
                                   "Write `deploy/service.yaml`."), strict=False)  # fmt: skip
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "merged released waiting")


async def test_the_first_prompt_may_need_a_person(swarm, capsys):  # noqa: F811
    work = "Create a new GitHub repository for boats."
    first = LIGHT.replace("Write `boats/repository.py`.", work)
    await swarm.pack(first, strict=False)
    await swarm.tick()
    assert await swarm.state("p0") == ("held", "waiting waiting waiting")
    assert await swarm.tasks() == 0


OTHER = LIGHT.replace("**Your task.** Deploy the service to the staging cluster.",
                      "**Repository:** `tern-site`\n\n**Your task.** Write `site.py`.")  # fmt: skip


async def test_a_prompt_for_another_repository(swarm, capsys, monkeypatch):  # noqa: F811
    """It runs what is for this one, and is held before the prompt that is not; when the
    repository is registered here, or a person says REPO=, it goes on."""
    monkeypatch.setenv("SWARM_REPOS", f"{swarm.forge.repo}=")
    await swarm.pack(OTHER, strict=False)
    await swarm.tick()
    await swarm.merges()
    assert await swarm.state("p0") == ("held", "merged waiting waiting")
    assert "tern-site, is not registered" in (await swarm.row("p0"))["reason"]
    await swarm.pack(OTHER, strict=False, repository=swarm.forge.repo)
    await swarm.tick()
    assert await swarm.state("p0") == ("running", "merged released waiting")
    assert runner.parsed(await swarm.row("p0")).placed
    await swarm.merges()
    await swarm.merges()
    assert (await swarm.state("p0"))[0] == "gate"


async def test_a_pack_for_another_repository_alone_is_refused_as_before(swarm):  # noqa: F811
    text = LIGHT.replace("## P1.1", "**Repository:** tern-site\n\n## P1.1").replace(
        "**Your task.**", "**Repository:** `tern-site`\n\n**Your task.**")  # fmt: skip
    with pytest.raises(start.Refused, match="is for tern-site, the active repository is"):
        await swarm.pack(text, strict=False)


async def test_where_to_holds_it_first(swarm, capsys):  # noqa: F811
    await swarm.pack(LIGHT, strict=False, last="P1.1")
    await swarm.tick()
    await swarm.merges()
    assert (await swarm.row("p0"))["reason"] == "TO= ends before prompt P1.2"
    await swarm.go_on("p0")  # past the TO=, and up to the prompt that needs a person
    await swarm.tick()
    assert (await swarm.row("p0"))["reason"] == f"prompt P1.2 needs you: {WHY}"
