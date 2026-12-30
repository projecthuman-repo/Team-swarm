"""Lane G: `make lane-g-check` decides from artifacts. Driven over a repository of its own."""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOOP = "docs/loop/lane-g"
CHECK = open(f"{ROOT}/scripts/lane_g_check.sh").read()
PASSING = {  # the tools' own lines; the others end in PROOF: PASS
    "doctor says this machine's disk is too small": "missing  disk: 18 GB free, about 38 needed",
    "the user's path from a git archive, a task merged": "WALKTHROUGH: PASS",
    "make ci-local on a second machine": "ci-local: all gates passed",
    "the real escalation run": "<== [R11 real escalation run, sealed] PASS (300s, {c})",
}
ITEMS = ["stronger model", "a Mac's GPU", "container-nvidia", "command template",
         "codespace adapter", "macOS", "Windows", "84-task"]  # fmt: skip


def proofs():
    """(row, name) of every proof the check asks for."""
    out, row = [], ""
    for line in CHECK.splitlines():
        if m := re.match(r"row (G\d+)$", line):
            row = m[1]
        elif m := re.match(r'need "([^"]+)"', line):
            out.append((row, m[1]))
    return out


class Repo:
    def __init__(self, tmp):
        self.dir = tmp / "repo"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "u",
            "GIT_AUTHOR_EMAIL": "u@example.invalid",
            "GIT_COMMITTER_NAME": "u",
            "GIT_COMMITTER_EMAIL": "u@example.invalid",
        }
        for name in ("scripts", "mk", LOOP, "docs/loop/lane-m", "docs/loop/phc-fit"):
            (self.dir / name).mkdir(parents=True)
        for name in ("scripts/lane_g_check.sh", "scripts/finish_lib.sh", "mk/lane-g.mk",
                     f"{LOOP}/CHARTER.md"):  # fmt: skip
            shutil.copy2(f"{ROOT}/{name}", self.dir / name)
        self.put("Makefile", "all:\n\n-include mk/*.mk\n")
        self.git("init", "-q", "-b", "feature/codespace")
        self.git("add", "-A")
        self.old = self.commit()
        self.put("release", "4.5.0\n")
        self.new = self.commit()
        self.put("docs/loop/phc-fit/READY", f"{self.new}\n")
        self.put(f"{LOOP}/STATE.md", "- start: 2026-12-30T02:14:07Z, 4 processors\n")
        self.put(f"{LOOP}/JOURNAL.md", "core hours 12.5\n\n## Findings of part one\n")
        self.lines = {}
        for n, (row, what) in enumerate(proofs()):
            commit = self.new if row not in ("G0", "G1", "G2") else self.old
            last = PASSING.get(what, "PROOF: PASS").format(c=commit[:7])
            self.put(f"{LOOP}/p{n}.log", f"commit {commit}\n{last}\n")
            self.lines[what] = [row, what, "PASS", commit, "9", "0", "2026-12-30T03:00:00Z",
                                f"{LOOP}/p{n}.log"]  # fmt: skip
        self.handoff("READY")

    def put(self, name, text):
        (self.dir / name).write_text(text)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, env=self.env, check=True, text=True,
                              capture_output=True).stdout.strip()  # fmt: skip

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        self.git("update-ref", "refs/remotes/origin/feature/codespace", "HEAD")
        return self.git("rev-parse", "HEAD")

    def handoff(self, verdict, items=tuple(ITEMS)):
        rows = "".join(f"| {i} | what it needs |\n" for i in items)
        head = "| what | evidence |\n|---|---|\n"
        self.put(f"{LOOP}/HANDOFF.md", f"LANE-G: {verdict}\npart two of two\n\n## Proven\n\n{head}"
                 f"| a | b |\n\n## Not proven\n\n{head}{rows}")  # fmt: skip
        self.put("docs/loop/lane-m/HANDOFF.md", f"LANE-M: {verdict}\n")

    def check(self, commit=True):
        text = "".join("\t".join(line) + "\n" for line in self.lines.values())
        self.put(f"{LOOP}/evidence.tsv", text)
        if commit:
            self.commit()
        r = subprocess.run(["scripts/lane_g_check.sh"], cwd=self.dir, env=self.env, text=True,
                           capture_output=True)  # fmt: skip
        assert not r.stderr, r.stderr
        return r.returncode, r.stdout

    def log_of(self, what):
        return self.dir / self.lines[what][7]


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


SELFTEST, ESCALATION = "make selftest", "the real escalation run"


def test_the_three_endings(repo):
    rc, out = repo.check()
    assert rc == 0 and out.endswith("LANE-G: READY\n"), out
    codex = repo.lines["the Codex engine"]
    codex[2], codex[7] = "NOT PROVEN", codex[7] + "; needs: the owner's Codex sign-in"
    repo.handoff("OWNER 1")
    rc, out = repo.check()
    assert rc == 3 and out.endswith("LANE-G: OWNER 1\n") and "the owner's Codex sign-in" in out
    del repo.lines[SELFTEST]
    repo.handoff("OPEN 1")
    rc, out = repo.check()
    assert rc == 1 and "G9   open   make selftest: never run" in out


@pytest.mark.parametrize("field,value,says", [
    (2, "FAIL", "FAIL"), (2, "", "no result"), (3, "0" * 40, "not in this history"),
    (3, "old", "did not run on 4.5.0"), (4, "", "no seconds"), (5, "free", "no cost"),
    (5, "41.00 USD", "USD spent, 40 allowed"), (5, "11 login runs", "login runs, 10 allowed"),
    (6, "", "no time"), (7, f"{LOOP}/STATE.md", "is no log"), (7, "docs/none.log", "not committed"),
])  # fmt: skip
def test_a_line_that_proves_nothing(repo, field, value, says):
    repo.lines[SELFTEST][field] = repo.old if value == "old" else value
    rc, out = repo.check()
    assert rc == 1 and says in out, out


@pytest.mark.parametrize("what,text,says", [
    (SELFTEST, "commit {c}\nmake: *** Error 1\nPROOF: FAIL\n", "does not end in PROOF: PASS"),
    (SELFTEST, "PROOF: PASS\n", "does not name its commit"),
    (ESCALATION, "commit {c}\n<== [R11 real escalation run] SKIP (3s, {c})\n", "does not say"),
    (ESCALATION, "<== [R11 real escalation run] PASS (3s, {c}-dirty)\n", "on uncommitted code"),
])  # fmt: skip
def test_a_log_that_proves_nothing(repo, what, text, says):
    repo.log_of(what).write_text(text.format(c=repo.lines[what][3][:7]))
    rc, out = repo.check()
    assert rc == 1 and says in out, out


@pytest.mark.parametrize("where", ["", "; needs:", "; needs:  "])
def test_not_proven_says_what_it_needs(repo, where):
    repo.lines[SELFTEST][2] = "NOT PROVEN"
    repo.lines[SELFTEST][7] += where
    rc, out = repo.check()
    assert rc == 1 and "not what it needs" in out


def test_what_the_table_says_only_in_the_working_copy_is_no_proof(repo):
    repo.lines[SELFTEST][2] = "FAIL"
    repo.check()
    repo.lines[SELFTEST][2] = "PASS"
    rc, out = repo.check(commit=False)
    assert rc == 1 and re.search(r"^G0 +open .*evidence\.tsv is not committed", out, re.M)


def test_the_handoff_begins_with_the_verdict_and_names_what_stays(repo):
    repo.handoff("OPEN 3")
    rc, out = repo.check()
    assert rc == 1 and "begins with another verdict" in out and "LANE-G: READY\n" in out
    repo.handoff("READY", ITEMS[1:])
    rc, out = repo.check()
    assert rc == 1 and "has no row for: stronger model" in out


def test_without_4_5_part_two_is_open(repo):
    (repo.dir / "docs/loop/phc-fit/READY").unlink()
    rc, out = repo.check()
    assert rc == 1 and all(re.search(rf"^G{n} +open", out, re.M) for n in range(4, 10))
    assert all(re.search(rf"^G{n} +ok", out, re.M) for n in range(4))


def test_something_like_a_key_is_never_committed(repo):
    repo.put("docs/note.md", "sk-ant-" + "abc123\n")
    rc, out = repo.check()
    assert rc == 1 and "like a Claude key" in out
