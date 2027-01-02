# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16 — the evaluation, after its reading (D-081 (k)–(m)).

The lessons a pack side writes stay in that side's own pass and never reach
the live tables, the same task's next run or another side (k); a side in an
engine's image is given each task's base alone, never the mirror with the
reference fix in it (l), and reaches the database on the internal network (m).
"""

import asyncio
import json
import os
import shutil
import subprocess
import types

from agent import sandbox, sla_metrics
from tests.test_q16_evaluation import (  # noqa: F401
    FIXED,
    evaluate,
    mined,
    no_embedder,
    pack_eval,
    pool,
    prompts,
)

RED = "import os\n\n\ndef sub(a, b):\n    return a - b\n"
STORY = [{"write": {"calc.py": RED}}, {"write": {"calc.py": FIXED}}]  # red, then green


def lessons_on(mined, monkeypatch, runs, tasks=1):
    """Each run of each task goes red, then green; the context pack and lessons on."""
    mined.play({"imported but unused": STORY * runs * tasks}, title="os imported but unused")
    for n in range(1, tasks):
        src = mined.packs / "fx" / "t-sub"
        dest = mined.packs / "fx" / f"t-sub{n}"
        shutil.copytree(src, dest)
        task = json.loads((dest / "task.json").read_text())
        (dest / "task.json").write_text(json.dumps({**task, "id": f"t-sub{n}"}))
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)
    monkeypatch.setenv("CONTEXT_PACK", "1")
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")


async def scopes_left(pool, out) -> list[str]:
    prefix = pack_eval.scope_schema(str(out), 0)[:-1]
    rows = await pool.fetch("SELECT nspname FROM pg_namespace WHERE nspname LIKE $1", prefix + "%")
    return [r["nspname"] for r in rows]


# --- (k) C22: a side's lessons stay in the side --------------------------------------------


async def test_a_sides_lessons_never_reach_the_live_tables(mined, pool, no_embedder,
                                                          monkeypatch):  # fmt: skip
    lessons_on(mined, monkeypatch, runs=1)
    monkeypatch.setenv("LESSONS_MAX_PER_TAG", "1")
    await pool.execute(
        "INSERT INTO lessons(lesson_id, text, tag, source, created_at) VALUES "
        "(gen_random_uuid(), 'a production lesson', 'backend', 'outcome', now() - interval '1h')"
    )
    tasks = await sla_metrics.completion(pool, 24)
    outbox = await pool.fetchval("SELECT count(*) FROM outbox")
    (record,) = await pack_eval.run_pack("fx", "A", 1, packs_dir=str(mined.packs),
                                         out=str(mined.out), pool=pool)  # fmt: skip
    assert record["resolved"] and record["repair_cycles"] == 1 and "lesson_error" not in record
    live = await pool.fetch("SELECT text FROM lessons")
    assert [r["text"] for r in live] == ["a production lesson"]  # not written, not pushed out
    assert await sla_metrics.completion(pool, 24) == tasks  # no task the SLA counts
    assert await pool.fetchval("SELECT count(*) FROM outbox") == outbox  # no LESSON event
    assert await scopes_left(pool, mined.out) == []  # the side is complete: its pass is gone


async def test_a_pass_reads_its_earlier_tasks_lessons_never_its_own_tasks(mined, pool,
                                                                         no_embedder,
                                                                         monkeypatch):  # fmt: skip
    lessons_on(mined, monkeypatch, runs=2, tasks=2)
    records = await pack_eval.run_pack("fx", "A", 2, packs_dir=str(mined.packs),
                                       out=str(mined.out), pool=pool)  # fmt: skip
    assert [(r["task"], r["run"], r["resolved"]) for r in records] == [
        ("t-sub", 0, True), ("t-sub", 1, True),
        ("t-sub1", 0, True), ("t-sub1", 1, True)]  # fmt: skip
    first = prompts(mined)[::2]  # each run's first prompt (the second is its repair)
    # the same task's next run is another pass: no hint about its own task
    assert ["Red, then green" in p for p in first] == [False, False, True, True]


async def test_an_interrupted_side_resumes_its_pass_and_a_new_one_starts_fresh(pool):
    out = "/tmp/no-such-dir/A.jsonl"
    scope = await pack_eval.eval_scope(pool, out, 0, fresh=True)
    await scope.execute("INSERT INTO lessons(lesson_id, text, tag) VALUES "
                        "(gen_random_uuid(), 'written in the pass', 'backend')")  # fmt: skip
    assert await pool.fetchval("SELECT count(*) FROM lessons") == 0  # the live table
    again = await pack_eval.eval_scope(pool, out, 0, fresh=False)  # resumed
    assert await again.fetchval("SELECT count(*) FROM lessons") == 1
    new = await pack_eval.eval_scope(pool, out, 0, fresh=True)  # no run of it recorded
    assert await new.fetchval("SELECT count(*) FROM lessons") == 0
    await pool.execute(f'DROP SCHEMA "{new.schema}" CASCADE')


async def test_a_completed_side_drops_a_pass_it_had_finished_before(mined, pool, no_embedder,
                                                                   monkeypatch):  # fmt: skip
    lessons_on(mined, monkeypatch, runs=1)
    done = {"task": "t-sub", "run": 0, "size": 1, "role": "backend", "resolved": True}
    mined.out.parent.mkdir(parents=True, exist_ok=True)
    mined.out.write_text(json.dumps(done) + "\n")  # pass 0 finished, then interrupted
    await pack_eval.eval_scope(pool, str(mined.out), 0, fresh=True)
    records = await pack_eval.run_pack("fx", "A", 2, packs_dir=str(mined.packs),
                                       out=str(mined.out), pool=pool)  # fmt: skip
    assert [r["run"] for r in records] == [0, 1]
    assert await scopes_left(pool, mined.out) == []  # pass 0 too, though it ran nothing now


async def test_the_hybrid_search_reads_the_pass_not_the_live_table(pool, monkeypatch):
    from agent import lessons

    monkeypatch.setattr(lessons, "embed", lambda text: [1.0] + [0.0] * 383)
    scope = await pack_eval.eval_scope(pool, "/tmp/no-such-dir/B.jsonl", 0, fresh=True)
    try:
        tid = "00000000-0000-0000-0000-000000000001"
        await lessons.write_lesson(scope, tid, "pin the parser version", "pack-eval", tag="backend")
        query = ("parser version", 5, "backend")
        assert await lessons.search_lessons(scope, *query) == ["pin the parser version"]
        assert await lessons.search_lessons(pool, *query) == []  # match_lessons_hybrid, live
        assert await pool.fetchval("SELECT count(*) FROM outbox") == 0
    finally:
        await pool.execute(f'DROP SCHEMA "{scope.schema}" CASCADE')


# --- (l) C25/C29: a side in an image is given each task's base alone -----------------------


def task_json(mined) -> dict:
    return json.loads((mined.packs / "fx" / "t-sub" / "task.json").read_text())


def test_an_image_side_is_given_each_tasks_base_never_the_mirror(mined, monkeypatch):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    inst = task_json(mined)
    args = types.SimpleNamespace(mirror=None, packs_dir=str(mined.packs),
                                 runs_dir=str(mined.tmp / "runs"), runs=1)  # fmt: skip
    seen = {}

    def run(cmd, env, cwd):  # the container: what is mounted in it
        mounts = [cmd[i + 1].split(":")[0] for i, f in enumerate(cmd) if f == "-v"]
        seen["mounts"] = mounts
        repos = [os.path.join(m, n) for m in mounts if os.path.isdir(m) for n in os.listdir(m)
                 if n.endswith(".git")]  # fmt: skip
        seen["repos"] = [os.path.basename(r) for r in repos]
        for repo in repos:
            fix = subprocess.run(["git", "-C", repo, "cat-file", "-e", inst["fix"]],
                                 capture_output=True)  # fmt: skip
            assert fix.returncode != 0  # the reference fix is in no repository it can read
            head = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True,
                                  text=True)  # fmt: skip
            assert head.stdout.strip() == inst["base"]
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(evaluate, "subprocess", types.SimpleNamespace(run=run))
    evaluate.run_side("fx", {"AGENT_ENGINE": "mini-swe-agent"}, 1, args)
    assert str(mined.tmp / "mirror") not in seen["mounts"] and seen["repos"] == ["t-sub.git"]
    assert not os.path.exists(seen["mounts"][-1])  # removed after the side


def test_a_run_from_the_bases_reads_no_fix(mined, monkeypatch, tmp_path):
    from mine_pack import load_pack

    inst = task_json(mined)
    bases = tmp_path / "bases"
    pack_eval.write_bases(load_pack(str(mined.packs / "fx")), None, str(bases))
    cheat = (f"sh -c \"git -C {bases}/t-sub.git show {inst['fix']}:calc.py > calc.py; "
             "echo hi >> notes.txt; "
             "echo 'Tokens: 1.2k sent, 300 received.'\" {message}")  # fmt: skip
    monkeypatch.setattr(sandbox, "ENGINE_CMD", cheat)
    (record,) = asyncio.run(pack_eval.run_pack("fx", "A", 1, packs_dir=str(mined.packs),
                                               out=str(mined.out), bases=str(bases)))  # fmt: skip
    assert record["green"] and record["resolved"] is False


# --- (m) C29/C22: a side in an image reaches the database ----------------------------------


def test_an_image_side_reaches_the_database_on_the_internal_network(mined, monkeypatch):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    monkeypatch.setenv("CONTEXT_PACK", "1")
    monkeypatch.setenv("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
    args = types.SimpleNamespace(mirror=None, packs_dir=str(mined.packs), runs_dir="r")
    settings = {"AGENT_ENGINE": "mini-swe-agent"}
    cmd, env = evaluate.side_command("fx", settings, 1, args)
    flags = cmd[: cmd.index("swarm-engine-mini:dev")]
    assert ["-e", "DATABASE_URL"] == flags[flags.index("DATABASE_URL") - 1 :][:2]
    assert env["DATABASE_URL"] == "postgres://postgres:dev@postgres:5432/swarm"
    assert "dev@" not in " ".join(cmd)  # the password never on the command line
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@db.internal:6432/swarm")
    assert evaluate.side_command("fx", settings, 1, args)[1]["DATABASE_URL"].endswith(
        "@db.internal:6432/swarm")  # fmt: skip
    own, _ = evaluate.side_command("fx", {**settings, "DATABASE_URL": "postgres://x"}, 1, args)
    assert "DATABASE_URL" not in own and "DATABASE_URL=postgres://x" in own  # the row's wins
    monkeypatch.setenv("EVAL_Q16", "0")
    old, _ = evaluate.side_command("fx", settings, 1, args)
    assert "DATABASE_URL" not in old  # as Q13
