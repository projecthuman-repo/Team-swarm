"""Lane B, row B0: `make lane-b-check` decides from artifacts.

The check runs in a fixture repository in which every row is closed; each test
breaks one thing. The registry of extensions is read from this repository.
"""

import hashlib
import os
import re
import shutil
import subprocess
import tomllib

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOOP = "docs/loop/lane-b"
TARGETS = ("lane-b-check", "pack-check", "pack", "pack-status", "pack-continue", "pack-write",
           "engine-lane", "hosted-key")  # fmt: skip
EVIDENCE = (
    "B0 tests", "B1 tests", "B2 tests",
    "B2 three prompts merge three pull requests in order",
    "B2 a red second prompt stops the pack",
    "B3 tests", "B4 tests", "B4 a pack drafted by the local model",
    "B5 tests", "B5 no image contains either tool",
    "B6 tests", "B6 the local route answers through the pinned gateway",
    "B7 ci-local", "B7 postgres suite",
)  # fmt: skip
LIVE = {  # what may wait for the owner, and the key of its block
    "B2 three prompts merge three pull requests in order": "B2:merge",
    "B2 a red second prompt stops the pack": "B2:red",
    "B4 a pack drafted by the local model": "B4:live",
    "B6 the local route answers through the pinned gateway": "B6:live",
}
PACKS = (
    "make pack-check\nmake pack FILE=\nmake pack-write\nmake pack-status\n"
    "make pack-continue\nSTOP gate\n"
)
HOSTED = (
    "make engine-lane\nmake hosted-key\nHOSTED_BUDGET_USD HOSTED_TASK_USD\n"
    "What leaves the machine\nNot verified\n"
)


class Tree:
    def __init__(self, tmp):
        self.dir = tmp / "repo"
        self.env = {
            "PATH": "/usr/bin:/bin", "HOME": str(tmp),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }  # fmt: skip
        subprocess.run(["git", "init", "-q", "--bare", tmp / "remote.git"], check=True)
        subprocess.run(["git", "init", "-q", "-b", "work", self.dir], check=True)
        self.git("remote", "add", "origin", str(tmp / "remote.git"))
        for name in ("scripts/lane_b_check.sh", "scripts/finish_lib.sh", f"{LOOP}/CHARTER.md"):
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(os.path.join(ROOT, name), self.dir / name)
        self.write("Makefile", "help:\n\t@true\n-include mk/*.mk\n")
        self.write("mk/lane-b.mk", "".join(f"{t}:\n\t@true\n" for t in TARGETS))
        self.write("conventions/packs.md", "x\n")
        self.write(
            "conventions/extensions.d/lane-b.toml",
            "".join(
                f'[[extension]]\nkind = "{k}"\n'
                for k in ("pack-form", "hosted-engine", "hosted-route")
            ),
        )
        self.write("tests/test_lane_b_check.py", "x\n")
        self.write("docs/PACKS.md", PACKS)
        self.write("docs/HOSTED_ENGINES.md", HOSTED)
        for name in ("STATE", "JOURNAL", "DECISIONS", "LEDGER", "OWNER_STOP"):
            self.write(f"{LOOP}/{name}.md", "x\n")
        self.code = self.commit()
        for name in EVIDENCE:
            self.record(name, "PASS")
        self.handoff("LANE-B: READY")
        self.commit()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()  # fmt: skip

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def edit(self, name, old, new):
        text = (self.dir / name).read_text()
        assert old in text, (name, old)
        self.write(name, text.replace(old, new))

    def handoff(self, line):
        self.write(f"{LOOP}/HANDOFF.md", f"{line}\n\nWhere things stand.\n")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        self.git("push", "-q", "-u", "origin", "work")
        return self.git("rev-parse", "HEAD")

    def record(self, name, result, commit=None):
        path = self.dir / LOOP / "evidence.tsv"
        rows = path.read_text().splitlines() if path.exists() else []
        rows = [r for r in rows if r.split("\t")[0] != name]
        if result:  # None: never run
            rows.append(f"{name}\t{result}\t{commit or self.code}\t1\t2026-01-01T00:00:00Z")
        path.write_text("\n".join(rows) + "\n")

    def wait_for_owner(self, name):
        self.record(name, None)
        self.write(f"{LOOP}/blocked.tsv", f"{LIVE[name]}\tdisk\t99999999\tno room here\n")
        self.write(f"{LOOP}/OWNER_STOP.md", f"{name[:2]}: `{LIVE[name]}` — free the disk\n")

    def check(self, *args):
        """(exit code, last line, {row: its line})"""
        r = subprocess.run(["scripts/lane_b_check.sh", *args], cwd=self.dir, env=self.env,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
        assert not r.stderr, r.stderr
        lines = r.stdout.splitlines()
        assert [x.split()[0] for x in lines[:-1]] == [f"B{n}" for n in range(8)], r.stdout
        return r.returncode, lines[-1], {x.split()[0]: " ".join(x.split()[1:]) for x in lines[:-1]}


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def only_open(tree, row, why):
    """The row is open for this reason; besides it only B7, which waits for HANDOFF.md."""
    rc, last, rows = tree.check()
    assert rows[row].startswith("open") and why in rows[row], rows
    others = {r: t for r, t in rows.items() if r not in (row, "B7")}
    assert set(others.values()) == {"ok"}, rows
    assert rc == 1 and re.fullmatch(r"LANE-B: OPEN [12]", last)


def test_ready(tree):
    assert tree.check() == (0, "LANE-B: READY", {f"B{n}": "ok" for n in range(8)})


@pytest.mark.parametrize("name", LIVE)
def test_owner_when_only_a_blocked_proof_is_missing(tree, name):
    tree.wait_for_owner(name)
    tree.handoff("LANE-B: OWNER 1")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (3, "LANE-B: OWNER 1"), rows
    assert rows[name[:2]] == f"owner {name}: never run: no room here"


def test_open_when_a_check_failed(tree):
    tree.record("B3 tests", "FAIL")
    tree.commit()
    only_open(tree, "B3", "B3 tests: FAIL")


def test_a_block_that_no_longer_holds_or_has_no_action_leaves_the_row_open(tree):
    name = "B6 the local route answers through the pinned gateway"
    tree.wait_for_owner(name)
    tree.write(f"{LOOP}/blocked.tsv", "B6:live\tdisk\t0\tno room here\n")
    tree.commit()
    only_open(tree, "B6", "never run")
    tree.wait_for_owner(name)
    tree.write(f"{LOOP}/OWNER_STOP.md", "nothing\n")
    tree.commit()
    only_open(tree, "B6", "OWNER_STOP.md has no action for B6:live")


ATTEMPTS = "".join(f"## Attempt {n}\nwhat was tried\n" for n in (1, 2, 3))


def test_a_failed_live_proof_waits_only_with_its_attempts(tree):
    name = "B2 a red second prompt stops the pack"
    tree.wait_for_owner(name)
    tree.record(name, "FAIL")
    tree.commit()
    only_open(tree, "B2", "FAIL")  # what kept it from running does not cover a failure
    table, told = f"{LOOP}/blocked.tsv", f"{LOOP}/attempts-red.md"
    tree.write(table, f"B2:red\tattempts\t{told}\ttried\nB2:red\tdisk\t99999999\tno room\n")
    tree.commit()
    only_open(tree, "B2", "FAIL")  # no such file, beside a block that holds
    tree.write(told, ATTEMPTS.replace("## Attempt 3", "Attempt 3"))
    tree.commit()
    only_open(tree, "B2", "FAIL")  # two are not three
    tree.write(told, ATTEMPTS)
    tree.handoff("LANE-B: OWNER 1")
    tree.commit()
    assert tree.check()[:2] == (3, "LANE-B: OWNER 1")


def test_a_proof_nobody_ran_is_covered_by_no_attempts(tree):
    name = "B2 a red second prompt stops the pack"
    tree.wait_for_owner(name)
    tree.write(f"{LOOP}/attempts.md", ATTEMPTS)
    for row in (f"B2:red\tattempts\t{LOOP}/attempts.md\ttried\n",
                "B2:merge\tdisk\t99999999\tthe other proof's\n"):  # fmt: skip
        tree.write(f"{LOOP}/blocked.tsv", row)
        tree.commit()
        only_open(tree, "B2", "never run")


@pytest.mark.parametrize("name", EVIDENCE)
def test_every_result_is_asked_for(tree, name):
    tree.record(name, None)
    tree.commit()
    only_open(tree, name[:2], f"{name}: never run")


def test_a_result_ends_with_the_code_it_ran_on(tree):
    tree.write("agent/new.py", "x = 1\n")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-B: OPEN 8")
    assert "stale: the code changed" in rows["B4"]
    tree.record("B4 tests", "PASS", "f" * 40)
    assert "not in this history" in tree.check()[2]["B4"]


def test_a_task_pack_is_code_too(tree):
    """`make ci-local` lints it (D-104 b)."""
    tree.write("eval/packs/team-swarm/new.py", "x = 1\n")
    tree.commit()
    assert tree.check()[1] == "LANE-B: OPEN 8"
    with open(os.path.join(ROOT, "scripts/finish_record.sh")) as f:
        assert '*/lane-b/evidence.tsv) CODE=("${PRODUCT_CODE[@]}")' in f.read()


CHANGED = [
    ("B0", f"{LOOP}/CHARTER.md", "Lane B", "lane B", "CHARTER.md is not the post"),
    ("B0", "Makefile", "-include mk/*.mk\n", "-include mk/*.mk\nx:\n", "the Makefile does not end"),
    *[(row, "mk/lane-b.mk", f"{t}:\n", f"no-{t}:\n", f"make {t} does not exist") for row, t in (
        ("B0", "lane-b-check"), ("B1", "pack-check"), ("B2", "pack-status"),
        ("B2", "pack-continue"), ("B4", "pack-write"), ("B5", "engine-lane"),
        ("B5", "hosted-key"))],
    *[(row, "conventions/extensions.d/lane-b.toml", f'"{k}"', '"other"', f"registers no {k}")
      for row, k in (("B1", "pack-form"), ("B5", "hosted-engine"), ("B6", "hosted-route"))],
]  # fmt: skip


@pytest.mark.parametrize("row, name, old, new, why", CHANGED)
def test_every_artifact_is_asked_for(tree, row, name, old, new, why):
    if name.endswith("CHARTER.md"):
        old, new = "You are an engineer", "You are the engineer"
    tree.edit(name, old, new)
    code = tree.commit()
    for evidence in EVIDENCE:
        tree.record(evidence, "PASS", code)
    tree.commit()
    only_open(tree, row, why)


@pytest.mark.parametrize("doc, word", [
    ("docs/PACKS.md", "STOP gate"), ("docs/PACKS.md", "make pack-check"),
    ("docs/HOSTED_ENGINES.md", "Not verified"), ("docs/HOSTED_ENGINES.md", "HOSTED_TASK_USD"),
])  # fmt: skip
def test_the_documents_say_what_the_charter_asks(tree, doc, word):
    tree.edit(doc, word, "")
    tree.handoff("LANE-B: OPEN 1")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-B: OPEN 1") and doc in rows["B7"], rows


def test_uncommitted_and_unpushed_work_is_open(tree):
    tree.write(f"{LOOP}/JOURNAL.md", "more\n")
    assert "uncommitted" in tree.check()[2]["B7"]
    tree.git("commit", "-qam", "x")
    assert "not pushed" in tree.check()[2]["B7"]


def test_the_handoff_begins_with_the_last_line(tree):
    tree.record("B3 tests", "FAIL")
    tree.commit()
    rc, last, rows = tree.check()
    assert last == "LANE-B: OPEN 2" and 'does not begin with "LANE-B: OPEN 1"' in rows["B7"]
    tree.check("--handoff")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last, rows["B7"]) == (1, "LANE-B: OPEN 1", "ok")
    text = (tree.dir / LOOP / "HANDOFF.md").read_text()
    assert text == "LANE-B: OPEN 1\n\nWhere things stand.\n"  # the rest stays


def test_the_line_that_is_due_is_written_once(tree):
    """A result just recorded, the line, one commit, one push: ready — and not before."""
    tree.record("B3 tests", None)
    tree.handoff("LANE-B: OPEN 1")
    tree.commit()
    assert tree.check()[1] == "LANE-B: OPEN 1"
    tree.record("B3 tests", "PASS")
    rc, last, rows = tree.check("--handoff")
    assert (rc, last) == (1, "LANE-B: OPEN 1") and "uncommitted" in rows["B7"]
    assert (tree.dir / LOOP / "HANDOFF.md").read_text().startswith("LANE-B: READY\n")
    tree.commit()
    assert tree.check()[:2] == (0, "LANE-B: READY")


# --- this repository -------------------------------------------------------------


def test_the_charter_here_is_the_one_the_check_knows():
    with open(os.path.join(ROOT, LOOP, "CHARTER.md"), "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(ROOT, "scripts/lane_b_check.sh")) as f:
        assert f'CHARTER_SHA256="{digest}"' in f.read()


def test_make_help_lists_the_lanes_targets():
    shown = subprocess.run(["bash", "scripts/help.sh"], cwd=ROOT, capture_output=True, text=True)
    with open(os.path.join(ROOT, "mk", "lane-b.mk")) as f:
        named = re.findall(r"^([a-z][a-z0-9-]*):.*## ", f.read(), re.M)
    assert "lane-b-check" in named
    for name in named:
        assert re.search(rf"^  {name} ", shown.stdout, re.M), name


def extensions():
    with open(os.path.join(ROOT, "conventions", "extensions.d", "lane-b.toml"), "rb") as f:
        return tomllib.load(f).get("extension", [])


def test_every_registered_piece_exists_and_has_its_check():
    names = [(e["kind"], e["name"]) for e in extensions()]
    assert names and len(names) == len(set(names))
    for e in extensions():
        assert set(e) == {"kind", "name", "entry", "check"}, e
        for place in (e["entry"], e["check"]):
            path, _, symbol = place.partition(":")
            with open(os.path.join(ROOT, path)) as f:
                assert symbol in f.read(), (e["name"], place)


@pytest.mark.parametrize("doc", ["docs/PACKS.md", "docs/HOSTED_ENGINES.md"])
def test_the_lanes_documents_name_targets_that_exist(doc):
    """The older tests read neither these two nor `mk/` (LB-2)."""
    path = os.path.join(ROOT, doc)
    if not os.path.exists(path):
        pytest.skip(f"{doc} is not written yet: the check asks for it (B7)")
    text = "".join(
        open(os.path.join(ROOT, name)).read()  # noqa: SIM115
        for name in ("Makefile", "mk/lane-b.mk")
    )
    there = set(re.findall(r"^([a-z][a-z0-9-]*):", text, re.M))
    with open(path) as f:
        named = set(re.findall(r"\bmake ([a-z][a-z0-9-]*)", f.read()))
    assert named and named <= there, named - there
