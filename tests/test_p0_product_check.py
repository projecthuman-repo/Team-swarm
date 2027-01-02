"""Product round P0: `make product-check` decides from artifacts.

The check runs in a fixture repository in which every row is closed; each test
breaks one thing. The finish check and docker are stubs with a known answer.
"""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COMMANDS = ("doctor", "start", "add-repo", "task", "status", "results", "stop")
FINISHED = "".join(f"F{n:<3} {'owner  a GPU' if n in (5, 8, 9) else 'ok'}\n" for n in range(11))
EVIDENCE = (
    "P0 tests",
    "P1 tests", "P1 doctor and start with only the named tools",
    "P2 tests", "P2 a green pull request is merged by Forgejo",
    "P2 a failing test stays open and status names the stage",
    "P2 a weakened workflow or profile is not merged",
    "P2 the bot's push to main is refused",
    "P2 no public address answers from inside a job",
    "P2 a job reads no token and leaves nothing to the next",
    "P3 tests", "P3 the recorded no-op repair changes something",
    "P3 a whole task without a cloud call",
    "P4 tests", "P4 start from empty pulls the recorded digests",
    "P5 tests", "P6 the ten-task baseline again", "P7 walkthrough",
)  # fmt: skip
OWNER_STOP = """1. #3: "Create a merge commit".
2. #4 the same way.
3. "Draft a new release", tag v4.5.0, docs/RELEASE_NOTES-4.5.0.md
Then a GPU: make baseline PACK=team-swarm
"""


class Tree:
    def __init__(self, tmp):
        self.dir, self.stub = tmp / "repo", tmp / "stub"
        self.stub.mkdir()
        docker = self.stub / "docker"
        docker.write_text('#!/bin/bash\n[ -e "$STUB/no-runner" ] || echo 1234\n')
        docker.chmod(0o755)
        self.env = {
            "PATH": f"{self.stub}:/usr/bin:/bin", "HOME": str(tmp), "STUB": str(self.stub),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }  # fmt: skip
        subprocess.run(["git", "init", "-q", "--bare", tmp / "remote.git"], check=True)
        subprocess.run(["git", "init", "-q", "-b", "work", self.dir], check=True)
        self.git("remote", "add", "origin", str(tmp / "remote.git"))
        (self.dir / "scripts").mkdir()
        for name in ("product_check.sh", "finish_lib.sh", "finish_record.sh"):
            shutil.copy2(os.path.join(ROOT, "scripts", name), self.dir / "scripts" / name)
        self.finish(FINISHED + "FINISH-CHECK: OWNER 3\n")
        self.write("scripts/walkthrough.sh", "#!/bin/bash\n")
        self.write(".gitignore", "deploy/.secrets/\n")
        targets = "".join(f"{c}:\n\t@true\n" for c in (*COMMANDS, "product-check"))
        shown = "".join(f"\t@echo '  make {c}   does it'\n" for c in COMMANDS)
        self.write("Makefile", f"help:\n{shown}{targets}")
        for name in ("deploy/images.lock", "deploy/models.lock", "docs/TROUBLESHOOTING.md",
                     "tests/test_p0_product_check.py"):  # fmt: skip
            self.write(name, "x\n")
        named = "".join(f"make {c}\n" for c in COMMANDS)
        self.write("README.md", named)
        self.write("docs/USER_GUIDE.md", named)
        self.write("CHANGELOG.md", "## 4.5.0\n")
        self.write("docs/RELEASE_NOTES-4.5.0.md", "| proven | not proven |\n")
        self.write("pyproject.toml", 'version = "4.5.0"\n')
        self.write("conventions/licensing.md", "| Forgejo runner | Zone A |\n")
        for day in ("2026-12-22", "2026-12-30"):
            self.write(f"eval/reports/smoke/{day}/baseline.json", '"latency_s": 1\n' * 10)
        self.write("docs/loop/PRODUCT.md",
                   "### 1. What it means\n### 7. Rows\n**P8 · Close.**\n")  # fmt: skip
        self.write("docs/loop/STATE.md",
                   "## Product round (P0–P8)\n**The product round is closed**\n")  # fmt: skip
        self.write("docs/loop/JOURNAL.md",
                   "- P0 · FINISH-CHECK: OWNER 3\n- P8 · description of #4\n")  # fmt: skip
        self.write("docs/loop/OWNER_STOP.md", OWNER_STOP)
        self.code = self.commit()
        for name in EVIDENCE:
            self.record("product-evidence", name, "PASS")
        for name in ("F10 ci-local", "F10 postgres suite"):
            self.record("finish-evidence", name, "PASS")
        self.write("eval/reports/smoke/side-by-side.md",
                   f"2026-12-22 | 2026-12-30 on {self.code[:7]}\n")  # fmt: skip
        self.write("docs/loop/walkthrough.log", f"commit {self.code}\nWALKTHROUGH: PASS\n")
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

    def finish(self, says):
        self.write("scripts/finish_check.sh", f"#!/bin/bash\ncat <<'E'\n{says}E\n")
        (self.dir / "scripts/finish_check.sh").chmod(0o755)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        self.git("push", "-q", "-u", "origin", "work")
        return self.git("rev-parse", "HEAD")

    def record(self, table, name, result, commit=None):
        path = self.dir / f"docs/loop/{table}.tsv"
        rows = path.read_text().splitlines() if path.exists() else []
        rows = [r for r in rows if r.split("\t")[0] != name]
        if result:  # None: never run
            rows.append(f"{name}\t{result}\t{commit or self.code}\t1\t2026-01-01T00:00:00Z")
        path.write_text("\n".join(rows) + "\n")

    def check(self):
        """(exit code, last line, {row: its line})"""
        r = subprocess.run(["scripts/product_check.sh"], cwd=self.dir, env=self.env,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
        assert not r.stderr, r.stderr
        lines = r.stdout.splitlines()
        assert [x.split()[0] for x in lines[:-1]] == [f"P{n}" for n in range(9)], r.stdout
        return r.returncode, lines[-1], {x.split()[0]: " ".join(x.split()[1:]) for x in lines[:-1]}


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def only_open(tree, row, why):
    """The row is open for this reason and no other row is."""
    rc, last, rows = tree.check()
    assert rows[row].startswith("open") and why in rows[row], rows
    assert (rc, last) == (1, "PRODUCT-CHECK: OPEN 1"), rows


# --- the three endings ---------------------------------------------------------------------


def test_ready(tree):
    rc, last, rows = tree.check()
    assert (rc, last) == (0, "PRODUCT-CHECK: READY"), rows
    assert set(rows.values()) == {"ok"}


BLOCK = "P2:runner\tattempts\tdocs/loop/runner.md\tthree designs failed\n"


def block_the_runner(tree, action="P2: the runner (P2:runner)\n"):
    for name in EVIDENCE:
        if name.startswith("P2 ") and "tests" not in name and "main" not in name:
            tree.record("product-evidence", name, None)
    (tree.stub / "no-runner").touch()
    tree.write("docs/loop/runner.md", "one, two, three\n")
    tree.write("docs/loop/product-blocked.tsv", BLOCK)
    tree.write("docs/loop/OWNER_STOP.md", OWNER_STOP + action)
    tree.commit()


def test_owner(tree):
    block_the_runner(tree)
    rc, last, rows = tree.check()
    assert (rc, last) == (3, "PRODUCT-CHECK: OWNER 1"), rows
    assert "three designs failed" in rows["P2"]


def test_open(tree):
    tree.record("product-evidence", "P3 tests", "FAIL")
    tree.record("product-evidence", "P4 tests", None)
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "PRODUCT-CHECK: OPEN 2"), rows
    assert rows["P3"] == "open P3 tests: FAIL" and rows["P4"] == "open P4 tests: never run"


# --- what does not count -----------------------------------------------------------------------


def test_a_block_needs_its_action_and_its_evidence(tree):
    block_the_runner(tree, action="")
    only_open(tree, "P2", "OWNER_STOP.md has no action for P2:runner")
    tree.git("rm", "-q", "docs/loop/runner.md")
    tree.commit()
    assert "(+5 more)" in tree.check()[2]["P2"]  # no attempts told, no block


@pytest.mark.parametrize("kind,arg,covers", [
    ("attempts", "docs/loop/runner.md", True), ("estimate", "99", False), ("gpu", "-", False),
])  # fmt: skip
def test_a_failure_is_covered_only_by_the_attempts_made(tree, kind, arg, covers):
    block_the_runner(tree)
    tree.write("docs/loop/product-blocked.tsv", f"P2:runner\t{kind}\t{arg}\tthree designs\n")
    tree.record("product-evidence", "P2 no public address answers from inside a job", "FAIL")
    tree.commit()
    assert tree.check()[0] == (3 if covers else 1)


def test_no_block_covers_a_stale_result_or_the_push_to_main(tree):
    block_the_runner(tree)
    tree.record("product-evidence", "P2 the bot's push to main is refused", "FAIL")
    tree.commit()
    only_open(tree, "P2", "push to main is refused: FAIL")


def test_a_blocked_runner_is_never_ready(tree):
    block_the_runner(tree)
    for name in EVIDENCE:
        tree.record("product-evidence", name, "PASS")
    tree.commit()
    assert tree.check()[0] == 3


def test_a_walkthrough_that_stayed_red_waits_for_the_owner(tree):
    tree.git("rm", "-q", "docs/loop/walkthrough.log")
    tree.record("product-evidence", "P7 walkthrough", "FAIL")
    tree.write("docs/loop/runs.md", "three runs\n")
    tree.write("docs/loop/product-blocked.tsv",
               "P7:walkthrough\tattempts\tdocs/loop/runs.md\tthree red runs\n")  # fmt: skip
    tree.write("docs/loop/OWNER_STOP.md", OWNER_STOP + "P7: P7:walkthrough\n")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (3, "PRODUCT-CHECK: OWNER 1"), rows


def test_a_result_of_code_that_was_never_committed_is_marked(tree):
    record = ["scripts/finish_record.sh", "docs/loop/product-evidence.tsv", "P3 tests", "--"]
    tree.write("eval/packs/team-swarm/t", "x\n")
    subprocess.run([*record, "true"], cwd=tree.dir, env=tree.env, check=True, capture_output=True)
    (tree.dir / "eval/packs/team-swarm/t").unlink()
    tree.commit()
    only_open(tree, "P3", "-dirty")


REMOVED = {  # what goes -> the row that opens
    "deploy/images.lock": "P4", "deploy/models.lock": "P4", "docs/USER_GUIDE.md": "P5",
    "docs/TROUBLESHOOTING.md": "P5", "CHANGELOG.md": "P5", "docs/RELEASE_NOTES-4.5.0.md": "P5",
    "eval/reports/smoke/2026-12-22/baseline.json": "P6", "scripts/walkthrough.sh": "P7",
    "docs/loop/walkthrough.log": "P7", "docs/loop/PRODUCT.md": "P0",
    "tests/test_p0_product_check.py": "P0",
}  # fmt: skip
CHANGED = [  # file, old, new, row
    ("Makefile", "doctor:\n\t@true\n", "", "P1"),
    ("Makefile", "product-check:\n\t@true\n", "", "P0"),
    ("conventions/licensing.md", "runner", "x", "P2"),
    ("pyproject.toml", "4.5.0", "4.3.0", "P5"),
    ("CHANGELOG.md", "4.5.0", "4.3.0", "P5"),
    ("docs/RELEASE_NOTES-4.5.0.md", "not proven", "x", "P5"),
    ("README.md", "make results\n", "", "P5"),
    ("docs/USER_GUIDE.md", "make stop\n", "", "P5"),
    ("docs/loop/STATE.md", "**The product round is closed**", "", "P8"),
    ("docs/loop/STATE.md", "## Product round (P0–P8)", "", "P0"),
    ("docs/loop/JOURNAL.md", "- P8", "", "P8"),
    ("docs/loop/JOURNAL.md", "OWNER 3", "", "P0"),
    ("docs/loop/PRODUCT.md", "### 7. Rows", "", "P0"),
]


def test_each_condition_opens_its_row(tree):
    """One thing gone, every recorded result made fresh again: its row alone opens."""
    whole = tree.git("rev-parse", "HEAD")

    def opened(row, what):
        code = tree.commit()
        for name in EVIDENCE:
            tree.record("product-evidence", name, "PASS", code)
        for name in ("F10 ci-local", "F10 postgres suite"):
            tree.record("finish-evidence", name, "PASS", code)
        log = tree.dir / "docs/loop/walkthrough.log"
        if log.exists():
            log.write_text(f"commit {code}\nWALKTHROUGH: PASS\n")
        tree.write("eval/reports/smoke/side-by-side.md", f"2026-12-22 2026-12-30 {code[:7]}\n")
        tree.commit()
        rows = tree.check()[2]
        assert [r for r, x in rows.items() if x.startswith("open")] == [row], (what, rows)
        tree.git("reset", "-q", "--hard", whole)
        tree.git("push", "-qf", "origin", "work")

    for name, row in REMOVED.items():
        tree.git("rm", "-q", name)
        opened(row, name)
    for name, old, new, row in CHANGED:
        tree.edit(name, old, new)
        opened(row, (name, old))


def test_every_result_is_asked_for(tree):
    for name in EVIDENCE:
        tree.record("product-evidence", name, None)
    tree.commit()
    rows = tree.check()[2]
    for row in (f"P{n}" for n in range(8)):
        asked = [n for n in EVIDENCE if n.startswith(row)]
        more = len(asked) - 1
        assert rows[row] == f"open {asked[0]}: never run" + (f" (+{more} more)" if more else "")


@pytest.mark.parametrize("path", ["eval/last_report.md", "eval/packs/team-swarm/x", "README.md"])
def test_any_change_outside_documents_and_reports_makes_results_stale(tree, path):
    tree.write(path, "".join(f"make {c}\n" for c in COMMANDS) + "new\n")
    tree.commit()
    rc, _, rows = tree.check()
    assert rc == 1 and all("stale" in rows[f"P{n}"] for n in range(8)), rows


def test_documents_and_reports_do_not(tree):
    tree.write("docs/more.md", "x\n")
    tree.write("eval/reports/more.md", "x\n")
    tree.commit()
    assert tree.check()[0] == 0


def test_a_result_on_uncommitted_code_does_not_count(tree):
    tree.record("product-evidence", "P1 tests", "PASS", tree.code + "-dirty")
    tree.commit()
    only_open(tree, "P1", "not in this history")


# --- the rows' own conditions ---------------------------------------------------------------------


@pytest.mark.parametrize("says", [
    FINISHED + "FINISH-CHECK: OPEN 1\n",
    FINISHED.replace("F7   ok", "F7   owner  x").replace("F9   owner  a GPU", "F9   ok")
    + "FINISH-CHECK: OWNER 3\n",
    "",
])  # fmt: skip
def test_the_earlier_round_must_end_as_it_did(tree, says):
    tree.git("reset", "-q", "--hard")
    tree.finish(says)
    tree.git("update-index", "--assume-unchanged", "scripts/finish_check.sh")
    only_open(tree, "P6", "make finish-check:")


def test_make_help_shows_the_seven_first(tree):
    text = (tree.dir / "Makefile").read_text().replace("help:\n", "help:\n\t@echo 'make up'\n")
    tree.write("Makefile", text)
    tree.commit()
    assert "make help does not show the seven commands first" in tree.check()[2]["P1"]


def test_a_runner_that_is_not_there(tree):
    (tree.stub / "no-runner").touch()
    only_open(tree, "P2", "the runner is not running")


def test_the_second_baseline_and_its_comparison(tree):
    both, second = "eval/reports/smoke/side-by-side.md", "eval/reports/smoke/2026-12-30"
    for text, why in ((f"2026-12-22 {tree.code[:7]}", "2026-12-30"),
                      (f"2026-12-30 {tree.code[:7]}", "2026-12-22"),
                      ("2026-12-22 2026-12-30", tree.code[:7])):  # fmt: skip
        tree.write(both, text + "\n")
        tree.commit()
        only_open(tree, "P6", f"does not name {why}")
    tree.write(both, f"2026-12-22 2026-12-30 {tree.code[:7]}\n")
    tree.write(second + "/baseline.json", '"latency_s": 1\n')
    tree.commit()
    only_open(tree, "P6", "does not hold ten tasks")
    tree.git("rm", "-q", "-r", second)
    tree.commit()
    only_open(tree, "P6", "the second baseline is not committed")


def test_the_walkthrough_log(tree):
    secret = "a-generated-value"
    tree.write("deploy/.secrets/x", secret + "\n")
    assert tree.check()[0] == 0
    log = (tree.dir / "docs/loop/walkthrough.log").read_text()
    tree.write("docs/loop/walkthrough.log", secret + "\n" + log)
    tree.commit()
    only_open(tree, "P7", "holds a value of deploy/.secrets/x")
    failed = f"commit {tree.code}\nWALKTHROUGH: PASS\nWALKTHROUGH: FAIL\n"
    tree.write("docs/loop/walkthrough.log", failed)
    tree.commit()
    only_open(tree, "P7", "does not end in a pass")
    tree.write("docs/loop/walkthrough.log", "commit 1234\nWALKTHROUGH: PASS\n")
    tree.commit()
    only_open(tree, "P7", "not of the recorded commit")


def test_the_owners_page_begins_with_the_taps(tree):
    tree.write("docs/loop/OWNER_STOP.md", "make baseline PACK=team-swarm\n" + OWNER_STOP)
    tree.commit()
    only_open(tree, "P8", "does not begin with the three taps")
    first, second, *rest = OWNER_STOP.splitlines(keepends=True)
    tree.write("docs/loop/OWNER_STOP.md", second + first + "".join(rest))
    tree.commit()
    only_open(tree, "P8", "in order (#4)")
    tree.write("docs/loop/OWNER_STOP.md", OWNER_STOP.replace("#3", "it"))
    tree.commit()
    only_open(tree, "P8", "does not say: #3")


def test_uncommitted_and_unpushed_work_is_open(tree):
    tree.write("docs/new.md", "x\n")
    only_open(tree, "P8", "uncommitted changes")
    tree.git("add", "-A")
    tree.git("commit", "-qm", "x")
    only_open(tree, "P8", "not pushed")
