# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16 — the evaluation (D-081).

Pack runs apply the context pack and outcome lessons as the worker does (C22),
start from the task's base whatever the pull-request settings say (C24), give
the engine an origin holding only the base (C25) and record a timeout as a
failed run (C26); a reviewer comparison does not adopt a reviewer that blocks
everything or errors (C23), an unreachable rubric grader is an error (C27),
a review results file holds one configuration (C28); a side in an engine's
image gets the host's settings and a mirror (C29); a rerun of compare replaces
its row (C30); the estimate counts only the swarm-hard tasks for such a side
(C31). EVAL_Q16=0 restores each as it was.
"""

import argparse
import asyncio
import json
import os
import shutil
import sys

import pytest

from agent import lessons, sandbox, verifier
from tests.swarm_fixtures import FAKE_ENGINE, GIT_IDENTITY, git
from tests.test_r12_delivery import pool  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import evaluate  # noqa: E402
import pack_eval  # noqa: E402
import review_eval  # noqa: E402

BASE = {
    "calc.py": "def sub(a, b):\n    return a + b\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
    "tests/test_ok.py": "def test_ok():\n    assert True\n",
}
FIXED = "def sub(a, b):\n    return a - b\n"
HELD = "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"
NOOP = [{"append": {"notes.txt": "hello\n"}}]  # changes something, fixes nothing


@pytest.fixture
def mined(tmp_path, monkeypatch):
    """A mirror whose main has the base and then the reference fix (as in any
    mined history), and a one-task pack at the base; `play(script, title)`
    sets the scripted engine and the task's title."""
    repo = tmp_path / "mirror"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for path, content in BASE.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "calc.py").write_text(FIXED)
    (repo / "tests" / "test_sub.py").write_text(HELD)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fix sub")
    fix = git(repo, "rev-parse", "HEAD").strip()
    inst = tmp_path / "packs" / "fx" / "t-sub"
    (inst / "held_out" / "tests").mkdir(parents=True)
    (inst / "held_out" / "tests" / "test_sub.py").write_text(HELD)
    script = tmp_path / "script.json"

    def play(steps, title="fix sub"):
        (inst / "task.json").write_text(json.dumps({
            "id": "t-sub", "repository": str(repo), "base": base, "fix": fix, "title": title,
            "body": "", "labels": [], "role": "backend",
            "fail_to_pass": ["tests/test_sub.py"], "pass_to_pass": [],
            "tests_run": ["pytest", "-q"],
            "reference": {"files": 1, "hunks": 1, "lines": 2}}))  # fmt: skip
        script.write_text(json.dumps(steps))

    play(NOOP)
    monkeypatch.setenv("FAKE_ENGINE_SCRIPT", str(script))
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{sys.executable} {FAKE_ENGINE} {{message}}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    for name in ("EVAL_Q16", "SWARM_OPEN_PR", "FORGEJO_BASE_BRANCH", "CONTEXT_PACK",
                 "LESSONS_FROM_OUTCOMES"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    return argparse.Namespace(packs=tmp_path / "packs", out=tmp_path / "runs" / "A.jsonl",
                              play=play, log=str(script) + ".log", tmp=tmp_path)  # fmt: skip


def run_pack(m, runs=1, pool=None):
    return asyncio.run(pack_eval.run_pack("fx", "A", runs, packs_dir=str(m.packs),
                                          out=str(m.out), pool=pool))  # fmt: skip


def prompts(m) -> list[str]:
    with open(m.log) as f:
        return [json.loads(line)["argv"][-1] for line in f]


# --- C24: every pack run starts from the task's base -----------------------------------


@pytest.mark.parametrize("setting", [{"SWARM_OPEN_PR": "0"}, {"FORGEJO_BASE_BRANCH": "main"}])
def test_a_run_starts_from_the_base_whatever_the_pull_request_settings(mined, monkeypatch,
                                                                       setting):  # fmt: skip
    for key, value in setting.items():
        monkeypatch.setenv(key, value)
    (record,) = run_pack(mined)
    assert record["green"] and record["resolved"] is False  # the engine fixed nothing


# --- C25: the engine's origin holds only the base ------------------------------------------


def test_the_engines_origin_holds_only_the_base(mined, monkeypatch):
    refs = mined.tmp / "refs.txt"
    cheat = (f"sh -c \"git ls-remote origin > {refs}; git fetch -q origin main && "
             "git show FETCH_HEAD:calc.py > calc.py; "
             "echo 'Tokens: 1.2k sent, 300 received.'\" {message}")  # fmt: skip
    monkeypatch.setattr(sandbox, "ENGINE_CMD", cheat)
    (record,) = run_pack(mined)
    base = json.loads((mined.packs / "fx" / "t-sub" / "task.json").read_text())["base"]
    listed = dict(line.split("\t")[::-1] for line in refs.read_text().splitlines())
    assert listed == {"HEAD": base, "refs/heads/integration": base}
    assert record["resolved"] is False  # no reference fix to fetch


def test_eval_q16_0_clones_the_whole_mirror_and_its_tip_with_open_pr_off(mined, monkeypatch):
    monkeypatch.setenv("SWARM_OPEN_PR", "0")
    monkeypatch.setenv("EVAL_Q16", "0")
    refs = mined.tmp / "refs.txt"
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"sh -c \"git ls-remote origin > {refs}; "
                        "echo hi >> notes.txt\" {message}")  # fmt: skip
    (record,) = run_pack(mined)
    assert "refs/heads/main" in refs.read_text()  # as Q10: every branch of the mirror
    assert record["resolved"] is True  # and the clone had the reference fix


# --- C26: a timeout fails that run, the pack goes on ------------------------------------------


def test_an_engine_timeout_is_a_failed_run_and_the_pack_goes_on(mined, monkeypatch):
    mined.play([{"sleep": 5, "append": {"notes.txt": "x\n"}}])
    monkeypatch.setattr(sandbox, "TASK_TIMEOUT_S", 1)
    records = run_pack(mined, runs=2)
    assert len(records) == 2
    assert all(r["timed_out"] and not r["green"] and not r["resolved"] for r in records)
    assert all(r["error"].startswith("timeout: ") for r in records)


async def test_a_hanging_held_out_test_is_unresolved(mined, monkeypatch):
    repo = mined.tmp / "work-tree"
    repo.mkdir()
    (repo / "calc.py").write_text("import time\n\n\ndef sub(a, b):\n    time.sleep(60)\n")
    (repo / "pyproject.toml").write_text(BASE["pyproject.toml"])
    inst = {**json.loads((mined.packs / "fx" / "t-sub" / "task.json").read_text()),
            "dir": str(mined.packs / "fx" / "t-sub")}  # fmt: skip
    monkeypatch.setattr(sandbox, "QUALITY_CHECK_TIMEOUT_S", 1)
    assert await pack_eval.grade(str(repo), dict(os.environ), inst) is False
    monkeypatch.setenv("EVAL_Q16", "0")
    with pytest.raises(TimeoutError):  # as Q10: out of the pack
        await pack_eval.grade(str(repo), dict(os.environ), inst)
    await asyncio.sleep(0.5)  # the killed runs are reaped


def test_eval_q16_0_lets_a_timeout_stop_the_pack(mined, monkeypatch):
    monkeypatch.setenv("EVAL_Q16", "0")
    mined.play([{"sleep": 5, "append": {"notes.txt": "x\n"}}])
    monkeypatch.setattr(sandbox, "TASK_TIMEOUT_S", 1)
    with pytest.raises(TimeoutError):
        run_pack(mined)
    assert pack_eval.load_results(str(mined.out)) == []


# --- C22: the context pack and outcome lessons, as the worker -----------------------------


@pytest.fixture
def no_embedder(monkeypatch):
    # nothing serves embeddings here: lessons are stored and searched as text
    monkeypatch.setattr(lessons, "EMBEDDING_API_BASE", "http://127.0.0.1:9/v1")


async def test_context_pack_1_gives_the_engine_the_context_pack(mined, pool, no_embedder,
                                                                monkeypatch):  # fmt: skip
    await pool.execute(
        "INSERT INTO lessons(lesson_id, text, tag) VALUES "
        "(gen_random_uuid(), 'fix sub: subtract, never add', 'backend')"
    )
    monkeypatch.setenv("CONTEXT_PACK", "1")
    await pack_eval.run_pack("fx", "A", 1, packs_dir=str(mined.packs), out=str(mined.out),
                             pool=pool)  # fmt: skip
    (prompt,) = prompts(mined)
    assert "# Repository context" in prompt and "fix sub: subtract, never add" in prompt
    monkeypatch.setenv("EVAL_Q16", "0")  # as Q10: never built
    await pack_eval.run_pack("fx", "B", 1, packs_dir=str(mined.packs),
                             out=str(mined.tmp / "B.jsonl"), pool=pool)  # fmt: skip
    assert "# Repository context" not in prompts(mined)[1]


async def test_lessons_from_outcomes_are_written_and_reach_the_next_run(mined, pool,
                                                                        no_embedder,
                                                                        monkeypatch):  # fmt: skip
    red = "import os\n\n\ndef sub(a, b):\n    return a - b\n"
    story = [{"write": {"calc.py": red}}, {"write": {"calc.py": FIXED}}]
    mined.play({"imported but unused": story * 2}, title="os imported but unused")
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 1)
    monkeypatch.setenv("CONTEXT_PACK", "1")
    monkeypatch.setenv("LESSONS_FROM_OUTCOMES", "1")
    first, second = await pack_eval.run_pack("fx", "A", 2, packs_dir=str(mined.packs),
                                             out=str(mined.out), pool=pool)  # fmt: skip
    assert first["resolved"] and first["repair_cycles"] == 1 and "lesson_error" not in first
    rows = await pool.fetch("SELECT l.text, l.source, t.status, t.ext_id FROM lessons l "
                            "JOIN tasks t USING (task_id) WHERE l.tag = 'backend'")  # fmt: skip
    (row,) = rows  # the second run (red again, then green) writes the same text: not again
    assert row["source"] == "outcome" and row["status"] == "eval"
    assert row["ext_id"].startswith("eval:t-sub/0/")
    assert row["text"].startswith("Red, then green (backend): `ruff check --force-exclude`")
    first_prompt, _, second_prompt, _ = prompts(mined)
    assert "Red, then green" not in first_prompt and "Red, then green" in second_prompt


def test_without_a_database_a_pack_run_with_them_stops(mined, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://postgres:dev@127.0.0.1:9/swarm")
    for name in ("CONTEXT_PACK", "LESSONS_FROM_OUTCOMES"):
        monkeypatch.setenv(name, "1")
        with pytest.raises(SystemExit, match="need the database"):
            run_pack(mined)
        monkeypatch.delenv(name)
    assert not os.path.exists(mined.log)  # never a B that runs as A


def test_comparisons_6_and_10_are_skipped_without_a_database(monkeypatch):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    caps = {"can_serve": ["9b-q4"], "database": False}
    rows = {r["name"]: r for r in evaluate.comparisons({}, caps)}
    for name in ("context-pack", "lessons"):
        assert "not reachable" in rows[name]["skip"]
    # lessons reach an engine only through the context pack: A has it too
    assert rows["lessons"]["a"] == {"CONTEXT_PACK": "1"}
    assert rows["lessons"]["b"] == {"CONTEXT_PACK": "1", "LESSONS_FROM_OUTCOMES": "1"}
    reachable = {r["name"]: r for r in evaluate.comparisons({}, {**caps, "database": True})}
    assert not reachable["context-pack"].get("skip") and not reachable["lessons"].get("skip")
    monkeypatch.setenv("EVAL_Q16", "0")
    old = {r["name"]: r for r in evaluate.comparisons({}, caps)}
    assert not old["lessons"].get("skip") and old["lessons"]["a"] == {}


def test_the_probe_says_whether_the_database_is_reachable(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://postgres:dev@127.0.0.1:9/swarm")
    assert pack_eval.database_reachable() is False


# --- C23 / C30: the reviewer verdict, one row per comparison -------------------------------


def review_records(blocks_seeded, blocks_clean, errors=0):
    seeded = [{"case": f"s{i}", "run": 0, "language": "python", "class": "off-by-one",
               "blocked": blocks_seeded(i), "correct": blocks_seeded(i), "errors": errors}
              for i in range(20)]  # fmt: skip
    clean = [{"case": f"c{i}", "run": 0, "language": "python", "class": "clean",
              "blocked": blocks_clean, "correct": not blocks_clean, "errors": errors}
             for i in range(10)]  # fmt: skip
    return seeded + clean


@pytest.fixture
def review_compare(tmp_path, monkeypatch):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    sides = {}
    monkeypatch.setattr(evaluate, "run_side", lambda pack, settings, *a: sides[
        tuple(sorted(settings.items()))])  # fmt: skip
    row = {"n": "11a", "name": "reviewer-catch", "title": "t", "kind": "review", "a": {},
           "b": {"VERIFIER_MODEL": "other"}}  # fmt: skip
    reports, runs = str(tmp_path / "reports"), str(tmp_path / "runs")
    args = argparse.Namespace(pack="fx", runs=1, reports_dir=reports, runs_dir=runs,
                              packs_dir="", mirror=None)  # fmt: skip

    def run(a, b):
        sides[()] = a
        sides[(("VERIFIER_MODEL", "other"),)] = b
        assert evaluate.compare(args, row) == 0
        return [line for line in (tmp_path / "reports" / "DECISIONS.md").read_text()
                .splitlines() if "| fx |" in line]  # fmt: skip

    return run


HALF = review_records(lambda i: i % 2 == 0, False)  # catches half, blocks no clean change


def test_a_reviewer_that_blocks_everything_is_not_adopted(review_compare, monkeypatch):
    (row,) = review_compare(HALF, review_records(lambda i: True, True))
    assert "| +0.500 |" in row  # it does catch more
    assert row.endswith("| REJECT (catch on seeded: ADOPT; pass on clean: REJECT; "
                        "B runs with a reviewer ERROR: 0) |")  # fmt: skip
    monkeypatch.setenv("EVAL_Q16", "0")
    assert review_compare(HALF, review_records(lambda i: True, True))[-1].endswith("| ADOPT |")


def test_an_unreachable_reviewer_is_not_adopted(review_compare):
    a = review_records(lambda i: True, True)  # A blocks everything too: clean shows no change
    (row,) = review_compare(a, review_records(lambda i: True, True, errors=3))
    assert row.endswith("| REJECT (catch on seeded: NO DIFFERENCE DETECTED; pass on clean: "
                        "NO DIFFERENCE DETECTED; B runs with a reviewer ERROR: 30) |")  # fmt: skip


def test_a_reviewer_that_catches_more_and_passes_clean_changes_is_adopted(review_compare):
    (row,) = review_compare(HALF, review_records(lambda i: True, False))
    assert "| ADOPT (catch on seeded: ADOPT; pass on clean: NO DIFFERENCE DETECTED;" in row


def test_a_rerun_of_compare_replaces_its_row(review_compare, monkeypatch):
    better = review_records(lambda i: True, False)
    review_compare(HALF, better)
    rows = review_compare(HALF, better)
    assert len(rows) == 1  # one row per comparison
    monkeypatch.setenv("EVAL_Q16", "0")
    assert len(review_compare(HALF, better)) == 2  # as Q13: appended


# --- C27 / C28: the review runner ----------------------------------------------------------


def two_cases(tmp_path):
    cases = tmp_path / "cases"
    cases.mkdir()
    for cid in ("py-off-by-one", "py-clean-pager"):
        shutil.copy(os.path.join(review_eval.CASES, cid + ".toml"), cases)
    return str(cases)


def test_an_unreachable_rubric_grader_is_an_error(monkeypatch, tmp_path):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    monkeypatch.setattr(verifier, "OPENAI_BASE", "http://127.0.0.1:9/v1")
    assert verifier.grade_rubric("x")["verdict"] == "MISS"  # the gate's reading is unchanged
    cases = two_cases(tmp_path)
    results = review_eval.run_eval(["rubric"], "R", 1, cases, str(tmp_path / "R.jsonl"))
    assert all(r["blocked"] and r["errors"] == 1 for r in results)  # fail-closed, counted
    assert all(r["findings"] == {"rubric": "ERROR"} for r in results)
    assert review_eval.summary(results)["error_runs"] == 1.0
    monkeypatch.setenv("EVAL_Q16", "0")
    old = review_eval.run_eval(["rubric"], "O", 1, cases, str(tmp_path / "O.jsonl"))
    assert all(r["blocked"] and r["errors"] == 0 for r in old)  # as Q11: a perfect catcher


def test_a_results_file_holds_one_reviewer_configuration(monkeypatch, tmp_path):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    seen = []

    def judge(case, reviewers):
        seen.append(",".join(reviewers))
        return {"blocked": True, "errors": 0, "findings": {}}

    monkeypatch.setattr(review_eval, "judge", judge)
    cases, out = two_cases(tmp_path), str(tmp_path / "default.jsonl")
    review_eval.run_eval(["rubric"], "default", 1, cases, out)
    with pytest.raises(SystemExit, match="another reviewer configuration"):
        review_eval.run_eval(["lenses"], "default", 1, cases, out)
    assert review_eval.run_eval(["rubric"], "default", 1, cases, out)  # the same one resumes
    assert seen == ["rubric", "rubric"]
    # the default label names reviewers other than the lenses
    monkeypatch.setattr(review_eval, "RUNS", str(tmp_path / "runs"))
    monkeypatch.delenv("VERIFIER_MODEL", raising=False)
    assert review_eval.main(["--reviewer", "rubric", "--runs", "1", "--cases", cases]) == 0
    assert review_eval.main(["--runs", "1", "--cases", cases]) == 0
    assert sorted(os.listdir(tmp_path / "runs")) == ["default+rubric.jsonl", "default.jsonl"]
    monkeypatch.setenv("EVAL_Q16", "0")  # as Q11: resumed from the rubric's results
    review_eval.run_eval(["lenses"], "default", 1, cases, out)
    assert seen.count("lenses") == 2  # only main's lenses run, none here


# --- C29: a side in an engine's image ------------------------------------------------------


def test_a_sealed_side_gets_the_hosts_settings_and_a_mirror(mined, monkeypatch):
    monkeypatch.setenv("AIDER_MODEL", "ollama/big-35b")
    monkeypatch.setenv("TASK_TIMEOUT_S", "3600")
    args = argparse.Namespace(mirror=None, packs_dir=str(mined.packs), runs_dir="r")
    settings = {"AGENT_ENGINE": "mini-swe-agent", "TASK_TIMEOUT_S": "60"}
    cmd, env = evaluate.side_command("fx", settings, 1, args)
    image = cmd.index("swarm-engine-mini:dev")
    flags = cmd[:image]
    assert ["-e", "AIDER_MODEL"] == flags[flags.index("AIDER_MODEL") - 1 :][:2]
    assert "ollama/big-35b" not in " ".join(cmd) and env["AIDER_MODEL"] == "ollama/big-35b"
    assert "TASK_TIMEOUT_S=60" in flags and "TASK_TIMEOUT_S" not in flags  # the row's wins
    assert f"{mined.tmp / 'mirror'}:/mirror:ro" in flags and cmd[-2:] == ["--mirror", "/mirror"]
    remote = json.loads((mined.packs / "fx" / "t-sub" / "task.json").read_text())
    remote["repository"] = "https://forge.example/x.git"
    (mined.packs / "fx" / "t-sub" / "task.json").write_text(json.dumps(remote))
    with pytest.raises(SystemExit, match="MIRROR="):
        evaluate.side_command("fx", settings, 1, args)
    monkeypatch.setenv("EVAL_Q16", "0")
    old, _ = evaluate.side_command("fx", settings, 1, args)
    assert "AIDER_MODEL" not in old and "--mirror" not in old  # as Q13


# --- C31: the estimate of a swarm-hard side ------------------------------------------------


def test_the_estimate_counts_only_swarm_hard_tasks_for_such_a_side(tmp_path, monkeypatch):
    monkeypatch.delenv("EVAL_Q16", raising=False)
    for i in range(10):
        inst = tmp_path / "packs" / "p" / f"t{i}"
        inst.mkdir(parents=True)
        labels = ["swarm-hard"] if i == 0 else []
        (inst / "task.json").write_text(json.dumps({"id": f"t{i}", "title": "x", "labels": labels}))
    runs = tmp_path / "runs" / "p"
    runs.mkdir(parents=True)
    (runs / "default.jsonl").write_text(
        "".join(json.dumps({"task": f"t{i}", "run": 0, "wall_s": 60}) + "\n" for i in range(10))
    )
    args = argparse.Namespace(packs_dir=str(tmp_path / "packs"), runs_dir=str(tmp_path / "runs"))
    hard = [({}, True), ({"SPECULATIVE_CANDIDATES": "3"}, True)]
    assert evaluate.estimate_s("p", hard, 1, args) == 120.0  # one task, two sides
    assert evaluate.estimate_s("p", [({"X": "1"}, False)], 1, args) == 600.0
    monkeypatch.setenv("EVAL_Q16", "0")
    assert evaluate.estimate_s("p", hard, 1, args) == 1200.0  # as Q13


def test_the_switch_is_documented():
    with open(os.path.join(ROOT, ".env.example")) as f:
        assert "#EVAL_Q16=1" in f.read()
    with open(os.path.join(ROOT, "README.md")) as f:
        assert "`EVAL_Q16=0`" in f.read()
