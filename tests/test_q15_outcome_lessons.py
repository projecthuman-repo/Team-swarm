# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q15 — lessons from outcomes.

Scripted engine (Q0), real Postgres, a bare remote, the fake Forgejo 11 API."""

import os
import sys
import uuid

import pytest

from agent import agent_worker, context_pack, lessons, outcome_lessons, sandbox
from tests.swarm_fixtures import forge, scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool  # noqa: F401
from tests.test_r20_claim_lost import new_task

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import triage_lessons  # noqa: E402

TEST = "from slug import slugify\n\n\ndef test_slugify():\n    assert slugify('A b') == 'a-b'\n"
RED = {
    "slug.py": "import os\n\n\ndef slugify(text):\n    return '-'.join(text.lower().split())\n",
    "tests/test_slug.py": TEST,
}
GREEN = {"slug.py": "def slugify(text):\n    return '-'.join(text.lower().split())\n"}


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    monkeypatch.delenv("LESSONS_MAX_PER_TAG", raising=False)
    # nothing serves embeddings here: lessons are stored text-only, at once
    monkeypatch.setattr(lessons, "EMBEDDING_API_BASE", "http://127.0.0.1:9/v1")


async def outcome_rows(pool, tag="backend"):
    return await pool.fetch(
        "SELECT text, source, task_id FROM lessons WHERE tag=$1 ORDER BY created_at", tag
    )


async def run(pool, title="add slugify"):
    task = new_task(title=title)
    await insert(pool, task)
    return task, await agent_worker.process(pool, Message(task))


async def test_a_red_then_green_task_writes_one_lesson_not_two_on_a_repeat(pool, scripted, worker):
    scripted.play([{"write": RED}, {"write": GREEN}])  # ruff is red, the repair fixes it
    task, outcome = await run(pool)
    assert outcome == "done"
    (lesson,) = await outcome_rows(pool)
    assert lesson["source"] == "outcome" and str(lesson["task_id"]) == task.task_id
    assert lesson["text"] == (
        "Red, then green (backend): `ruff check --force-exclude` failed first.\n"
        "First error lines:\n"
        "    F401 [*] `os` imported but unused\n"
        "    --> slug.py:1:8\n"
        "The repair changed: slug.py"
    )
    scripted.play([{"write": RED}, {"write": GREEN}])  # the same story again
    _, outcome = await run(pool)
    assert outcome == "done" and len(await outcome_rows(pool)) == 1


async def test_a_task_green_at_once_or_the_flag_off_writes_nothing(
    pool, scripted, worker, monkeypatch
):
    scripted.play([{"write": {**GREEN, "tests/test_slug.py": TEST}}])
    _, outcome = await run(pool)
    assert outcome == "done" and await outcome_rows(pool) == []  # green at once: no story
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "0")
    scripted.play([{"write": RED}, {"write": GREEN}])
    _, outcome = await run(pool)
    assert outcome == "done" and await outcome_rows(pool) == []


async def test_the_cap_holds_per_tag_and_only_for_outcome_lessons(pool, monkeypatch):
    monkeypatch.setenv("LESSONS_MAX_PER_TAG", "3")
    task = new_task()
    await insert(pool, task)
    other = await lessons.write_lesson(
        pool, task.task_id, "a hand-written note", "x", tag="backend"
    )
    for i in range(5):
        await outcome_lessons.write(pool, task.task_id, f"lesson {i}", "backend", "outcome", "x")
    await outcome_lessons.write(pool, task.task_id, "lesson f", "frontend", "outcome", "x")
    texts = [r["text"] for r in await outcome_rows(pool)]
    assert texts == ["a hand-written note", "lesson 2", "lesson 3", "lesson 4"]  # oldest dropped
    assert [r["text"] for r in await outcome_rows(pool, "frontend")] == ["lesson f"]
    assert (
        await pool.fetchval("SELECT count(*) FROM lessons WHERE lesson_id=$1", uuid.UUID(other))
        == 1
    )
    assert (
        await outcome_lessons.write(pool, task.task_id, "lesson 4", "backend", "outcome", "x")
        is None
    )


async def failed_and_triaged(pool, number, role="frontend", title="add a dark mode toggle"):
    task = new_task(title=title)
    await insert(pool, task)
    await pool.execute(
        "UPDATE tasks SET status='failed', role=$2, triaged_at=now(), "
        "triage_issue=$3 WHERE task_id=$1",
        uuid.UUID(task.task_id),
        role,
        number,
    )
    return task


async def test_a_closed_needs_human_issue_becomes_one_human_triage_lesson(pool, forge):
    await failed_and_triaged(pool, 7)
    await failed_and_triaged(pool, 8, title="still open")
    forge.issues += [
        {
            "number": 7,
            "title": "[failed] task …",
            "state": "closed",
            "labels": [],
            "comments": [
                {"body": "looking"},
                {"body": "The toggle needs the theme context; wrap it in ThemeProvider."},
            ],
        },
        {
            "number": 8,
            "title": "[failed] task …",
            "state": "open",
            "labels": [],
            "comments": [{"body": "not yet"}],
        },
    ]
    assert await triage_lessons.learn(pool, "tok") == 1
    (lesson,) = await outcome_rows(pool, "human-triage:frontend")
    assert lesson["source"] == "human-triage"
    assert lesson["text"] == (
        'Human triage (frontend): a task like "add a dark mode toggle" failed; the closing '
        "comment: The toggle needs the theme context; wrap it in ThemeProvider."
    )
    assert await triage_lessons.learn(pool, "tok") == 0  # the next morning: not again
    assert "token tok" in forge.tokens


async def test_the_morning_step_is_off_with_the_flag(pool, forge, monkeypatch):
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "0")
    await failed_and_triaged(pool, 7)
    forge.issues.append(
        {"number": 7, "title": "x", "state": "closed", "labels": [], "comments": [{"body": "done"}]}
    )
    assert await triage_lessons.learn(pool, "tok") == 0 and forge.tokens == []
    with open(os.path.join(ROOT, "scripts", "morning_routine.sh")) as f:
        assert "python scripts/triage_lessons.py" in f.read()


async def test_they_reach_an_engine_only_through_the_context_pack(monkeypatch):
    tags = []

    async def search(pool, query, limit=5, tag=None):
        tags.append(tag)
        return [f"[{tag}] lesson"] if tag != "codex-index" else []

    monkeypatch.setattr(context_pack, "search_lessons", search)
    pack = await context_pack.build_context(None, "add a toggle", "frontend")
    assert tags == ["codex-index", "frontend", "human-triage:frontend"]
    assert "[frontend] lesson" in pack and "[human-triage:frontend] lesson" in pack
    assert "lesson" not in sandbox.build_message(new_task(title="add a toggle"))


def test_the_first_error_lines_leave_out_this_runs_paths_and_timings():
    out = (
        "$ pytest -q\nrootdir: /w/task-1/repo\n/w/task-1/repo/tests/test_a.py:4: AssertionError\n"
        "FAILED tests/test_a.py::test_a - assert 1 == 2\n1 failed in 0.03s\n\n$ ruff check .\nok"
    )
    lines = sandbox.first_error_lines(out, "pytest -q", "/w/task-1/repo", "/w/task-1")
    assert lines == [
        "tests/test_a.py:4: AssertionError",
        "FAILED tests/test_a.py::test_a - assert 1 == 2",
    ]
