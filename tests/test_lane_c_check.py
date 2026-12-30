"""Lane C, C0: `make lane-c-check` decides from artifacts.

The check runs in a fixture repository in which every row is closed; each test breaks
one thing. As tests/test_p0_product_check.py does for the round before.
"""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOOP = "docs/loop/lane-c"
LIVE = {  # a proof on the running swarm -> the name of its result
    "two-repositories":
        "C1 two repositories, a task each at once, both merged, each on its own image",
    "one-repository": "C1 one repository behaves as in 4.4",
    "private-address": "C2 a private address is read with the developer's own login",
    "sync": "C2 the source's new commits arrive, a conflict stops with an issue",
    "publish": "C3 the merged work reaches the second git server",
    "selftest": "C5 the self-test passes beside a started swarm",
    "report": "C5 the report is written beside a started swarm",
}  # fmt: skip
RESULTS = (
    *(f"C{n} tests" for n in range(7)), "C6 conformance of this lane's pieces",
    "C7 ci-local", "C7 postgres suite", *LIVE.values(),
)  # fmt: skip
FILES = {  # what has to be committed -> the row that asks for it
    **dict.fromkeys((f"{LOOP}/JOURNAL.md", f"{LOOP}/DECISIONS.md", f"{LOOP}/LEDGER.md",
                     "tests/test_lane_c_check.py"), "C0"),
    "agent/repos.py": "C1", "scripts/repos_lib.sh": "C1", "scripts/lane_c_proofs.sh": "C1",
    "scripts/sync.sh": "C2", "ingest/github_issues.py": "C4",
    "docs/EXTENDING.md": "C6", "conventions/extensions.d/lane-c.toml": "C6",
    "docs/REPOSITORIES.md": "C7", "docs/GITHUB.md": "C7",
}  # fmt: skip
PAGES = {  # what a page has to say, a line each
    "docs/EXTENDING.md": [
        "## An engine", "## A model", "## A model route", "## A cloud provider",
        "## A toolchain tool", "## A service", "## A source of tasks",
        "## A place results go to", "## A check stage", "conventions/evaluation.md",
        "make conformance"],
    "conventions/extensions.d/lane-c.toml": [
        "[[extension]]", 'kind = "source"', 'name = "github"', 'entry = "x"', 'check = "x"'],
    "docs/REPOSITORIES.md": [
        "make add-repo", "make repos", "make remove-repo", "make sync", "REPO="],
    "docs/GITHUB.md": ["make sync", "make publish", "swarm-ready", "secret/data/swarm/github"],
}  # fmt: skip
TARGETS = {"lane-c-check": "C0", "repos": "C1", "remove-repo": "C1", "publish": "C3",
           "selftest": "C5", "report": "C5", "conformance": "C6"}  # fmt: skip
HANDOFF = """LANE-C: READY

**Not verified:**
- a thing
- the run against the real GitHub: lane G's

more
"""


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
        for name in ("scripts/lane_c_check.sh", "scripts/finish_lib.sh",
                     "scripts/finish_record.sh", f"{LOOP}/CHARTER.md"):  # fmt: skip
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(os.path.join(ROOT, name), self.dir / name)
        for name in FILES:
            self.write(name, "\n".join(PAGES.get(name, ["x"])) + "\n")
        self.write("Makefile", "all:\nsync: ## with REPO=\n\t@true\n\n-include mk/*.mk\n")
        self.write("mk/lane-c.mk", "".join(f"{t}: ## what it does\n\t@true\n" for t in TARGETS))
        self.write(f"{LOOP}/STATE.md", "**Lane C is closed**\n")
        self.write(f"{LOOP}/HANDOFF.md", HANDOFF)
        self.fresh()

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

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        self.git("push", "-q", "-u", "origin", "work")
        return self.git("rev-parse", "HEAD")

    def fresh(self):
        """Every result recorded, and every proof's log written, on the code as it is."""
        self.code = self.commit()
        for name in RESULTS:
            self.record(name, "PASS")
        for proof in LIVE:
            self.write(f"{LOOP}/proofs/{proof}.log", f"commit {self.code}\nPROOF: PASS\n")
        self.commit()

    def record(self, name, result, commit=None):
        path = self.dir / LOOP / "product-evidence.tsv"
        rows = path.read_text().splitlines() if path.exists() else []
        rows = [r for r in rows if r.split("\t")[0] != name]
        if result:  # None: never run
            rows.append(f"{name}\t{result}\t{commit or self.code}\t1\t2026-01-01T00:00:00Z")
        path.write_text("\n".join(rows) + "\n")

    def handoff(self, first, rest=""):
        self.write(f"{LOOP}/HANDOFF.md", first + "\n" + HANDOFF.split("\n", 1)[1] + rest)

    def check(self):
        """(exit code, last line, {row: its line}); the shell's own setting changes nothing"""
        env = dict(self.env, FINISH_STEP_MAX_HOURS="0")
        r = subprocess.run(["scripts/lane_c_check.sh"], cwd=self.dir, env=env,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
        assert not r.stderr, r.stderr
        lines = r.stdout.splitlines()
        assert [x.split()[0] for x in lines[:-1]] == [f"C{n}" for n in range(8)], r.stdout
        return r.returncode, lines[-1], {x.split()[0]: " ".join(x.split()[1:]) for x in lines[:-1]}


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def opened(tree):
    return [row for row, line in tree.check()[2].items() if line.startswith("open")]


# --- the three endings ---------------------------------------------------------------------


def test_ready(tree):
    rc, last, rows = tree.check()
    assert (rc, last) == (0, "LANE-C: READY"), rows
    assert set(rows.values()) == {"ok"}


ACTION = "\n1. C5:selftest: give the machine more memory, make selftest\n"
ATTEMPTS = "".join(f"## Attempt {n}\n\nwhat, and what it said\n\n" for n in (1, 2, 3))


def block(tree, handoff="LANE-C: OWNER 1", action=ACTION, kind="attempts",
          arg=f"{LOOP}/attempts-selftest.md", key="C5:selftest", text=ATTEMPTS,
          result="FAIL"):  # fmt: skip
    tree.write(f"{LOOP}/attempts-selftest.md", text)
    tree.write(f"{LOOP}/blocked.tsv", f"{key}\t{kind}\t{arg}\tthe reason\n")
    tree.record(LIVE["selftest"], result)
    tree.handoff(handoff, action)
    tree.commit()


def test_owner(tree):
    block(tree)
    rc, last, rows = tree.check()
    assert (rc, last) == (3, "LANE-C: OWNER 1"), rows
    assert rows["C5"].startswith("owner") and "FAIL: the reason" in rows["C5"]


def test_owner_for_what_cannot_run_here(tree):
    block(tree, kind="estimate", arg="99", result=None)
    rc, last, rows = tree.check()
    assert (rc, last) == (3, "LANE-C: OWNER 1"), rows
    assert "never run: the reason" in rows["C5"]


def test_open(tree):
    tree.record("C2 tests", "FAIL")
    tree.record("C3 tests", None)
    tree.handoff("LANE-C: OPEN 2")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-C: OPEN 2"), rows
    assert rows["C2"] == "open C2 tests: FAIL" and rows["C3"] == "open C3 tests: never run"
    assert rows["C7"] == "ok"  # the handoff says so


# --- the handoff's first line is the check's last -----------------------------------------------


@pytest.mark.parametrize("first", ["LANE-C: OPEN 1", "LANE-C: OWNER 1", "", "# Handoff"])
def test_a_handoff_that_says_something_else(tree, first):
    tree.handoff(first)
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-C: OPEN 1"), rows
    assert "HANDOFF.md has to begin with: LANE-C: READY" in rows["C7"]


def test_a_handoff_that_is_right_while_c7_itself_is_open(tree):
    tree.handoff("LANE-C: OPEN 1")
    tree.git("rm", "-q", "docs/GITHUB.md")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-C: OPEN 1")
    # that it is gone and what it does not say, and nothing about the line
    assert rows["C7"] == "open docs/GITHUB.md is not committed (+4 more)"


# --- what does not count -----------------------------------------------------------------------


@pytest.mark.parametrize("how", [
    {"action": ""}, {"action": "\nnothing to do for C5:selftest\n"},
    {"action": "\n1. C5: a row is not a proof\n"},
    {"kind": "estimate", "arg": "99"}, {"kind": "gpu", "arg": "-"},  # it ran, and failed
    {"arg": f"{LOOP}/absent.md"}, {"arg": f"{LOOP}/CHARTER.md"}, {"text": "one, two, three\n"},
    {"text": ATTEMPTS.replace("Attempt 3", "Attempt")}, {"key": "C5:report"},
    {"result": None}, {"result": None, "kind": "estimate", "arg": "1"},  # it was never tried
])  # fmt: skip
def test_a_block_needs_its_action_and_the_attempts(tree, how):
    block(tree, "LANE-C: OPEN 1", **how)
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-C: OPEN 1") and rows["C5"].startswith("open"), rows


def test_every_block_of_a_key_is_looked_at_for_the_one_that_covers(tree):
    """Attempts that are not there are not made up for by an estimate."""
    block(tree)
    both = f"C5:selftest\tattempts\t{LOOP}/absent.md\tx\nC5:selftest\testimate\t99\tx\n"
    tree.write(f"{LOOP}/blocked.tsv", both)
    tree.commit()
    assert tree.check()[0] == 1


def test_no_block_covers_a_test(tree):
    block(tree, key="C5:tests")
    tree.record(LIVE["selftest"], "PASS")
    tree.record("C5 tests", "FAIL")
    tree.commit()
    assert opened(tree) == ["C5", "C7"]


def test_no_block_covers_a_result_of_other_code(tree):
    block(tree)
    tree.record(LIVE["selftest"], "FAIL", "0" * 40 + "-dirty")
    tree.commit()
    assert "FAIL, and ran on code that is not" in tree.check()[2]["C5"]
    tree.write("agent/more.py", "x\n")
    tree.code = tree.commit()
    for name in set(RESULTS) - {LIVE["selftest"]}:
        tree.record(name, "PASS")
    for proof in LIVE:
        tree.write(f"{LOOP}/proofs/{proof}.log", f"commit {tree.code}\nPROOF: PASS\n")
    tree.record(LIVE["selftest"], "FAIL", tree.git("rev-parse", "HEAD~1"))
    tree.commit()
    assert "FAIL, and stale" in tree.check()[2]["C5"]


@pytest.mark.parametrize("path,live_too", [
    ("agent/more.py", True), ("README.md", True), ("eval/packs/x", True), ("mk/lane-c.mk", True),
    ("tests/fake_engine.py", True), ("tests/test_more.py", False),
])  # fmt: skip
def test_a_change_of_the_code_makes_results_stale(tree, path, live_too):
    """A proof on the running swarm outlives a change of the tests, and of nothing else."""
    before = (tree.dir / path).read_text() if (tree.dir / path).exists() else ""
    tree.write(path, before + "# new\n")
    tree.commit()
    assert opened(tree) == [f"C{n}" for n in range(8)]
    for name in RESULTS:
        if name not in LIVE.values():
            tree.record(name, "PASS", tree.git("rev-parse", "HEAD"))
    tree.commit()
    assert opened(tree) == (["C1", "C2", "C3", "C5", "C7"] if live_too else [])


def test_documents_and_reports_do_not(tree):
    tree.write("docs/more.md", "x\n")
    tree.write("eval/reports/more.md", "x\n")
    tree.commit()
    assert tree.check()[0] == 0


def test_a_result_on_uncommitted_code_does_not_count(tree):
    tree.write("agent/new.py", "x\n")
    record = ["scripts/finish_record.sh", f"{LOOP}/product-evidence.tsv", "C1 tests", "--", "true"]
    subprocess.run(record, cwd=tree.dir, env=tree.env, check=True, capture_output=True)
    (tree.dir / "agent/new.py").unlink()
    tree.commit()
    rows = tree.check()[2]
    assert "C1 tests: ran on code that is not in this history" in rows["C1"], rows


@pytest.mark.parametrize("text,why", [
    ("commit {0}\nPROOF: PASS\nPROOF: FAIL\n", "does not end in a pass"),
    ("commit 1234\nPROOF: PASS\n", "is not of the recorded commit"),
    (None, "is not committed"),
])  # fmt: skip
def test_a_proof_is_its_log_too(tree, text, why):
    log = f"{LOOP}/proofs/sync.log"
    if text is None:
        tree.git("rm", "-q", log)
    else:
        tree.write(log, text.format(tree.code))
    tree.commit()
    rows = tree.check()[2]
    assert why in rows["C2"] and [r for r in rows if rows[r].startswith("open")] == ["C2", "C7"]


# --- the rows' own conditions ---------------------------------------------------------------------


def test_each_condition_opens_its_row(tree):
    """One thing gone, every result made fresh again: its row alone opens (and C7, whose
    first line of the handoff is then wrong)."""
    whole = tree.git("rev-parse", "HEAD")

    def opens(row, what):
        tree.fresh()
        assert opened(tree) == sorted({row, "C7"}), (what, tree.check()[2])
        tree.git("reset", "-q", "--hard", whole)
        tree.git("push", "-qf", "origin", "work")

    for name, row in FILES.items():
        tree.git("rm", "-q", name)
        opens(row, name)
        tree.write(name, "")
        opens(row, f"{name}, empty")
    for name, lines in PAGES.items():
        for line in lines:
            tree.write(name, "\n".join(x for x in lines if x != line) + "\n")
            opens(FILES[name], (name, line))
    for target, row in TARGETS.items():
        tree.edit("mk/lane-c.mk", f"{target}: ##", f"x-{target}: ##")
        opens(row, target)
    tree.edit("Makefile", "REPO=", "")
    opens("C2", "make sync for a repository")
    tree.edit("mk/lane-c.mk", "publish: ##", "sync: ## x\n\t@true\npublish: ##")
    opens("C0", "a target of 4.4 taken away")
    tree.edit(f"{LOOP}/CHARTER.md", "Report only what you can show", "Report")
    opens("C0", "the charter")
    tree.edit("Makefile", "\n-include mk/*.mk\n", "")
    tree.write("Makefile", "-include mk/*.mk\n" + (tree.dir / "Makefile").read_text())
    opens("C0", "the Makefile's last line")
    tree.edit(f"{LOOP}/HANDOFF.md", "**Not verified:**\n", "**Verified:**\n")
    opens("C4", "the real GitHub run")
    tree.edit(f"{LOOP}/HANDOFF.md", "- the run against the real GitHub", "- not the real GitHub")
    opens("C4", "the real GitHub run")
    tree.edit(f"{LOOP}/STATE.md", "**Lane C is closed**", "")
    opens("C7", "the state")


@pytest.mark.parametrize("name", ["mk/lane-c.mk", "scripts/lane_c_check.sh",
                                  f"{LOOP}/product-evidence.tsv"])  # fmt: skip
def test_what_is_there_but_not_committed(tree, name):
    tree.git("rm", "-q", "--cached", name)
    tree.git("commit", "-qm", "x")
    assert f"{name} is not committed" in tree.check()[2]["C0"]


def test_no_page_holds_a_secret(tree):
    secret = tree.dir / "deploy/.secrets/token"
    tree.write(".gitignore", "deploy/.secrets/\n")
    tree.write("deploy/.secrets/token", "s3cr3t-value\n")
    tree.write("deploy/.secrets/short", "a\n")  # is in every page
    tree.fresh()
    assert tree.check()[0] == 0
    log = f"{LOOP}/proofs/report.log"
    tree.write(log, secret.read_text() + (tree.dir / log).read_text())
    tree.commit()
    assert "a committed page holds a value of deploy/.secrets/token" in tree.check()[2]["C0"]


def test_every_result_is_asked_for(tree):
    for name in RESULTS:
        tree.record(name, None)
    tree.commit()
    rows = tree.check()[2]
    for row in (f"C{n}" for n in range(7)):
        asked = [n for n in RESULTS if n.startswith(row + " ")]
        assert "never run" in rows[row]
        assert re.search(r"\(\+(\d+) more\)|$", rows[row])[1] == (
            str(len(asked) - 1) if len(asked) > 1 else None), rows[row]  # fmt: skip


def test_what_is_not_committed_or_not_pushed(tree):
    tree.write("docs/more.md", "x\n")
    assert "uncommitted changes" in tree.check()[2]["C7"]
    tree.git("add", "-A")
    tree.git("commit", "-qm", "x")
    assert "not pushed" in tree.check()[2]["C7"]
    tree.git("push", "-q")
    tree.git("config", "status.showUntrackedFiles", "no")
    assert tree.check()[0] == 0
    tree.write("agent/more.py", "x\n")
    assert "uncommitted changes" in tree.check()[2]["C7"]


def test_help_names_the_targets_of_every_lane():
    said = subprocess.run(["make", "--no-print-directory", "help"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout  # fmt: skip
    assert re.search(r"^  lane-c-check  ", said, re.M)
