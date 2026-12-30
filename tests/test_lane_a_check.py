"""PHC-fit round, A0: `make lane-a-check` decides from artifacts, `make release-check` is
READY only when every lane's check and those of the rounds before allow it."""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LAST = {"lane_a": "LANE-A", "lane_b": "LANE-B", "lane_c": "LANE-C", "lane_d": "LANE-D",
        "lane_g": "LANE-G", "product": "PRODUCT-CHECK", "finish": "FINISH-CHECK"}  # fmt: skip


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "scripts").mkdir()
    for name in ("release_check.sh", "lane_a_check.sh", "finish_lib.sh"):
        shutil.copy2(f"{ROOT}/scripts/{name}", tmp_path / "scripts")
    return tmp_path


def run(tree, script):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run([f"scripts/{script}"], cwd=tree, env=env, text=True, capture_output=True,
                       timeout=60)  # fmt: skip
    return r.returncode, r.stdout.splitlines()


def say(tree, check, line, code=0):
    path = tree / f"scripts/{check}_check.sh"
    path.write_text(f"#!/bin/sh\necho 'a row'\necho '{line}'\nexit {code}\n")
    path.chmod(0o755)


def all_ready(tree):
    for check, word in LAST.items():
        say(tree, check, f"{word}: READY")
    say(tree, "finish", "FINISH-CHECK: OWNER 3", 3)


def test_ready_only_when_every_check_allows_it(tree):
    all_ready(tree)
    code, out = run(tree, "release_check.sh")
    assert (code, out[-1]) == (0, "RELEASE-CHECK: READY") and len(out) == 8
    say(tree, "finish", "FINISH-CHECK: COMPLETE")  # what it says when nothing waits
    assert run(tree, "release_check.sh")[0] == 0


@pytest.mark.parametrize("check", LAST)
def test_every_check_is_asked(tree, check):
    all_ready(tree)
    say(tree, check, f"{LAST[check]}: OPEN 1", 1)
    assert run(tree, "release_check.sh")[1][-1] == "RELEASE-CHECK: OPEN 1"
    (tree / f"scripts/{check}_check.sh").unlink()
    code, out = run(tree, "release_check.sh")
    assert (code, out[-1]) == (1, "RELEASE-CHECK: OPEN 1")
    assert f"open   no such check  (scripts/{check}_check.sh)" in out


@pytest.mark.parametrize("line, code", [
    ("LANE-C: OPEN 2", 0), ("LANE-C: OWNER", 3), ("LANE-C: READY, nearly", 0),
    ("LANE-B: READY", 0), ("", 0), ("LANE-C: READY", 1), ("LANE-C: OWNER 2", 0),
])  # fmt: skip
def test_only_the_whole_line_and_its_exit_code_count(tree, line, code):
    all_ready(tree)
    say(tree, "lane_c", line, code)
    code, out = run(tree, "release_check.sh")
    assert (code, out[-1]) == (1, "RELEASE-CHECK: OPEN 1")


def git(tree, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}  # fmt: skip
    return subprocess.run(["git", *args], cwd=tree, env=env, text=True, check=True,
                          capture_output=True).stdout.strip()  # fmt: skip


def rows(tree):
    code, out = run(tree, "lane_a_check.sh")
    assert code == 1 and out[-1].startswith("LANE-A: OPEN ")
    return {line.split()[0]: line.split(None, 2)[1:] for line in out[:-1]}


def test_a_recorded_result_counts_until_the_code_changes(tree):
    git(tree, "init", "-q")
    (tree / "code.py").write_text("a = 1\n")
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "a")
    loop = tree / "docs/loop/lane-a"
    loop.mkdir(parents=True)
    head = git(tree, "rev-parse", "HEAD")
    (loop / "evidence.tsv").write_text(f"A5c tests\tPASS\t{head}\t1\tt\n")
    (loop / "STATE.md").write_text("| A5c | done | A6 | DONE |\n")  # nobody reads this
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "documents alone")
    seen = rows(tree)
    assert seen["A5c"] == ["ok"] and seen["A6"][0] == "open"
    (tree / "code.py").write_text("a = 2\n")
    assert rows(tree)["A5c"] == ["open", f"A5c tests: stale: the code changed since {head[:7]}"]


def test_a_dirty_or_failed_result_does_not_count(tree):
    git(tree, "init", "-q")
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "a")
    loop = tree / "docs/loop/lane-a"
    loop.mkdir(parents=True)
    head = git(tree, "rev-parse", "HEAD")
    for result in (f"PASS\t{head}-dirty", f"FAIL\t{head}", f"PASS\t{'0' * 40}"):
        (loop / "evidence.tsv").write_text(f"A5c tests\t{result}\t1\tt\n")
        assert rows(tree)["A5c"][0] == "open", result


# --- a finished round ------------------------------------------------------------------
LANES = {"codespace": "G", "packs": "B", "repos": "C", "stack": "D"}
SECOND = "A1 a second model is added and used for the review role, one task merged"
EVIDENCE = {
    "A0": ["A0 tests"],
    "A1": ["A1 tests", SECOND],
    "A2": ["A2 tests", "A2 a task on a model server behind a tunnel",
           "A2 a broken tunnel: status says so and tasks wait"],
    "A3": ["A3 tests"],
    "A5": ["A5 every registered extension passes its own check"],
    "A5a": ["A5a the server refuses the bot a branch outside feature/*, a tag and the deletion "
            "of another's branch, by git and by the API",
            "A5a a forced push to its own feature/* branch still works",
            "A5a the rules are on every registered repository"],
    "A5b": ["A5b from inside an agent the hosted key and the GitHub token cannot be read, "
            "the bot's lease can", "A5b no engine holds the store's root token"],
    "A5c": ["A5c tests"],
    "A5d": ["A5d tests"],
    "A6": ["A6 ci-local", "A6 postgres suite",
           "A6 every step of verify-integration that can run here", "A6 walkthrough",
           "A6 start from empty pulls the recorded digests"],
}  # fmt: skip
FILES = {
    "Makefile": ("A0", "all:\n\n-include mk/*.mk\n"),
    "mk/lane-a.mk": ("A0", "".join(f"{t}:\n" for t in ("lane-a-check", "release-check", "model-add",
                                                       "model-use", "model-qualify",
                                                       "cloud-model"))),
    "conventions/extensions.d/lane-a.toml": ("A0", "x\n"),
    "tests/test_lane_a_check.py": ("A0", "x\n"),
    "docs/loop/lane-a/CHARTER.md": ("A0", "x\n"),
    "docs/loop/lane-a/JOURNAL.md": ("A0", "x\n"),
    "docs/loop/lane-a/HANDOFF.md": ("A0", "x\n"),
    "docs/loop/lane-a/STATE.md": ("A7", "**The PHC-fit round is closed**\n"),
    "deploy/models.catalog.toml": ("A1", "x\n"),
    "docs/CLOUD.md": ("A3", "x\n"),
    "docs/MODELS.md": ("A3", "x\n"),
    "pyproject.toml": ("A5", 'version = "4.5.0"\n'),
    "CHANGELOG.md": ("A5", "## 4.5.0\n"),
    "docs/RELEASE_NOTES-4.5.0.md": ("A5", "## Proven and not proven\n"),
    "docs/loop/PR_BODY.md": ("A7", "x\n"),
    "docs/loop/OWNER_STOP.md": ("A7", "v4.5.0 RELEASE_NOTES-4.5.0.md Create a merge commit "
                                      "Change visibility\n"),
}  # fmt: skip


@pytest.fixture
def finished(tree):
    """Every row's artifacts, as they are when the round is over."""
    git(tree, "init", "-q", "-b", "feature/phc-fit")
    for name in ("release_check.sh", "lane_a_check.sh"):
        assert (tree / "scripts" / name).exists()
    for path, (_, text) in FILES.items():
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text)
    for name, letter in LANES.items():
        handoff = tree / f"docs/loop/lane-{letter.lower()}/HANDOFF.md"
        handoff.parent.mkdir(parents=True, exist_ok=True)
        handoff.write_text(f"LANE-{letter}: READY\n")
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", name)
        git(tree, "update-ref", f"refs/remotes/origin/feature/{name}", "HEAD")
    head = git(tree, "rev-parse", "HEAD")
    record(tree, [n for names in EVIDENCE.values() for n in names], head)
    ready = tree / "docs/loop/phc-fit/READY"
    ready.parent.mkdir()
    lasts = [f"LANE-{x}: READY" for x in "ABCDG"]
    ready.write_text("\n".join([head, *lasts, "PRODUCT-CHECK: READY", "FINISH-CHECK: OWNER 3", ""]))
    push(tree)
    return tree


def record(tree, names, commit, result="PASS"):
    lines = [f"{n}\t{result}\t{commit}\t1\tt\n" for n in names]
    (tree / "docs/loop/lane-a/evidence.tsv").write_text("".join(lines))


def push(tree):
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "x", "--allow-empty")
    git(tree, "update-ref", "refs/remotes/origin/feature/phc-fit", "HEAD")


def not_ok(tree):
    code, out = run(tree, "lane_a_check.sh")
    return code, out[-1], [x.split()[0] for x in out[:-1] if x.split()[1] != "ok"]


def test_a_finished_round_is_ready(finished):
    assert not_ok(finished) == (0, "LANE-A: READY", [])


@pytest.mark.parametrize("path", FILES)
def test_every_file_is_asked_for_by_its_row(finished, path):
    record_again = not path.startswith("docs/")  # else every recorded result is stale
    git(finished, "rm", "-q", path)
    push(finished)
    if record_again:
        head = git(finished, "rev-parse", "HEAD")
        record(finished, [n for names in EVIDENCE.values() for n in names], head)
        ready = finished / "docs/loop/phc-fit/READY"
        ready.write_text(head + ready.read_text()[40:])
        push(finished)
    code, last, rows_open = not_ok(finished)
    assert code == 1 and FILES[path][0] in rows_open
    if path != "mk/lane-a.mk":  # its targets are asked for by three rows
        assert rows_open == sorted({FILES[path][0]} | ({"A0"} if "lane-a/STATE" in path else set()))


@pytest.mark.parametrize("name", [n for names in EVIDENCE.values() for n in names])
def test_every_proof_is_asked_for_by_its_row(finished, name):
    head = git(finished, "rev-parse", "HEAD")
    record(finished, [n for names in EVIDENCE.values() for n in names if n != name], head)
    push(finished)
    assert not_ok(finished) == (1, "LANE-A: OPEN 1", [name.split()[0]])


def test_a_block_with_its_key_and_the_owners_line_waits_for_the_owner(finished):
    head = git(finished, "rev-parse", "HEAD")
    record(finished, [n for ns in EVIDENCE.values() for n in ns if n != SECOND], head)
    (finished / "docs/loop/lane-a/tried.md").write_text("three attempts\n")
    block = "\tattempts\tdocs/loop/lane-a/tried.md\tno room\n"
    owner = finished / "docs/loop/OWNER_STOP.md"
    owner.write_text(owner.read_text() + "A1: A1:live — do it\n")
    blocked = finished / "docs/loop/lane-a/blocked.tsv"
    blocked.write_text("A1:live" + block)
    push(finished)
    assert not_ok(finished) == (3, "LANE-A: OWNER 1", ["A1"])
    blocked.write_text("none" + block)  # a key nothing names covers nothing
    push(finished)
    assert not_ok(finished) == (1, "LANE-A: OPEN 1", ["A1"])


@pytest.mark.parametrize("text", ["", "{head}\n", "{zero}\n{rest}"])
def test_what_lane_m_waits_for_is_whole(finished, text):
    ready = finished / "docs/loop/phc-fit/READY"
    head, _, rest = ready.read_text().partition("\n")
    ready.write_text(text.format(head=head, zero="0" * 40, rest=rest))
    push(finished)
    assert not_ok(finished) == (1, "LANE-A: OPEN 1", ["A6"])


@pytest.mark.parametrize("name, first, ok", [
    ("packs", "LANE-B: OWNER 2", True), ("packs", "LANE-B: OWNER 2, and 6 rows open", False),
    ("packs", "LANE-B: OPEN 8\npart one of two", False), ("packs", "", False),
    ("codespace", "LANE-G: OPEN 7\npart one of two", True), ("codespace", "LANE-G: OPEN 7", False),
])  # fmt: skip
def test_a_lane_is_ready_when_its_own_branch_says_so(finished, name, first, ok):
    path = finished / f"docs/loop/lane-{LANES[name].lower()}/HANDOFF.md"
    path.write_text(first + "\n")
    push(finished)
    git(finished, "update-ref", f"refs/remotes/origin/feature/{name}", "HEAD")
    assert not_ok(finished)[2] == ([] if ok else ["A4"])


def test_a_lanes_branch_that_moved_on_is_not_merged(finished):
    git(finished, "checkout", "-q", "-b", "elsewhere")
    git(finished, "commit", "-q", "--allow-empty", "-m", "one more")
    git(finished, "update-ref", "refs/remotes/origin/feature/stack", "HEAD")
    git(finished, "checkout", "-q", "feature/phc-fit")
    assert not_ok(finished) == (1, "LANE-A: OPEN 1", ["A5"])


def test_the_recorder_calls_the_same_things_code(finished):
    """What the check calls a change must make a recording dirty, too."""
    shutil.copy2(f"{ROOT}/scripts/finish_record.sh", finished / "scripts")
    push(finished)
    pack = finished / "eval/packs/team-swarm/x.json"
    pack.parent.mkdir(parents=True)
    pack.write_text("{}\n")
    table = "docs/loop/lane-a/evidence.tsv"
    subprocess.run(["scripts/finish_record.sh", table, "A5c tests", "--", "true"], cwd=finished,
                   check=True, capture_output=True)  # fmt: skip
    (row,) = [x for x in (finished / table).read_text().splitlines() if x.startswith("A5c tests")]
    assert row.split("\t")[2].endswith("-dirty")
