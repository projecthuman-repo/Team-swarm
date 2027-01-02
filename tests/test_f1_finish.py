"""Finish loop F1: `make finish-check` decides from artifacts, and
scripts/finish_job.sh runs one long job at a time.

The scripts run in a fixture repository; docker, curl, syft, percli and uv
are stubs on PATH, so every probe has a known answer.
"""

import os
import re
import shutil
import subprocess
import time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS = ("finish_check.sh", "finish_job.sh", "finish_lib.sh", "finish_record.sh",
           "finish_up.sh", "dotenv_value.sh")  # fmt: skip
STEPS = ("A1 the first step", "R11/R15 v4.2 real escalation run, sealed",
         "Q13 the baseline on the smoke pack, one run")  # fmt: skip
# what scripts/evaluate.py numbers, without 7c (OpenHands, never run) and 8b
COMPARISONS = ("1", "2", "3", "4", "5", "6", "7a", "7b", "8a", "9", "10", "11a", "11b", "11c")
OWNER_STOP = """#3 #4 MODEL_SERVER `git tag finish-close 1234567`
F8: `make finish-up`, then `make baseline PACK=team-swarm`; baseline estimate: 900 h
F9: `EVAL_REVIEW_MODEL=x EVAL_MAKER_MODEL=y make compare-all PACK=team-swarm`; each ADOPT one commit
"""
EVIDENCE = (
    "F1 tests", "F2 ci-local", "F3 images build", "F3 compose unchanged", "F3 embed",
    "F3 generation", "F3 agent network", "F3 finish-up from empty",
    "F4 second run changes nothing", "F4 push to main refused, to feature/x accepted",
    "F6 fast, types and full in the target image without network",
    "F10 ci-local", "F10 postgres suite",
)  # fmt: skip
STUBS = {
    "docker": "exit 0",
    "syft": "echo 1.0",
    "percli": "echo 'Version: 0.55.1'",
    "uv": "exit 0",
    "nvidia-smi": "[ -e \"$STUB/gpu\" ] && echo 'GPU 0: a card'",
    "curl": """case "$*" in *@-*) cat > /dev/null ;; esac  # the header, as curl reads it
case "$*" in
  *api/tags*) echo '{"models":[{"name":"maxwell1500/ornith-9b:Q4_K_M"},'
    echo '{"name":"all-minilm:latest"}]}' ;;
  *api/generate*) echo '{"done":true,"eval_count":1}' ;;
  *swarm/forgejo*) echo '{"data":{"data":{"token":"t"}}}' ;;
  *repos/swarm/sandbox-repo*) echo '{"permissions":{"push":true}}' ;;
  *api/v1/user*) ;;
  *blocked.example*) [ -e "$STUB/reachable" ] || exit 56 ;;
  *) exit 7 ;;
esac""",
}


class Tree:
    """A repository in which every row of the finish loop is closed."""

    def __init__(self, tmp):
        self.dir, self.stub = tmp / "repo", tmp / "stub"
        self.stub.mkdir()
        for name, body in STUBS.items():
            path = self.stub / name
            path.write_text(f"#!/bin/bash\n{body}\n")
            path.chmod(0o755)
        self.env = {
            "PATH": f"{self.stub}:/usr/bin:/bin",
            "HOME": str(tmp),
            "STUB": str(self.stub),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
        }
        for k in ("AUTHOR", "COMMITTER"):
            self.env |= {f"GIT_{k}_NAME": "t", f"GIT_{k}_EMAIL": "t@example.invalid"}
        subprocess.run(["git", "init", "-q", "--bare", tmp / "remote.git"], check=True)
        subprocess.run(["git", "init", "-q", "-b", "work", self.dir], check=True)
        self.git("remote", "add", "origin", str(tmp / "remote.git"))
        (self.dir / "scripts").mkdir()
        for name in SCRIPTS:
            shutil.copy2(os.path.join(ROOT, "scripts", name), self.dir / "scripts" / name)
        self.write("scripts/forgejo_provision.sh", "#!/bin/bash\n")
        (self.dir / "scripts/forgejo_provision.sh").chmod(0o755)
        self.write(".gitignore", "docs/loop/logs/\ndeploy/.secrets/\ndeploy/.env\n")
        steps = "".join(f'\t@$(VI) "{s}" true\n' for s in STEPS)
        self.write("Makefile", f"MODEL_SERVER ?= container\nforgejo-provision:\nvi:\n{steps}")
        self.write("deploy/.env", "AGENT_IMAGE=target:1\n")
        self.write("agent.py", "x = 1\n")
        words = "MODEL_SERVER `make forgejo-provision` `make finish-up` `make finish-check`\n"
        self.write("README.md", words)
        self.write("docs/RUNBOOK.md", words)
        self.write("docs/footprint-baseline.md", "| `swarm-agent:dev` | 700000000 |\n")
        self.write("eval/last_report.md", "report\n")
        self.write("eval/reports/smoke/environment.json", "{}\n")
        self.write("eval/reports/team-swarm/environment.json", "{}\n")
        self.write("eval/reports/team-swarm/baseline.md", "Runs per task: 3.\n")
        self.write("eval/reports/DECISIONS.md", "".join(
            f"| 2026-01-01 | team-swarm | {n} c{n} | a | b | 9 | +0.000 | [0, 0] | REJECT |\n"
            for n in COMPARISONS))  # fmt: skip
        for i in range(30):
            self.write(f"eval/packs/team-swarm/{i}/task.json", "{}\n")
        self.write("eval/packs/team-swarm/rejected.jsonl", "{}\n")
        self.write("docs/loop/FINISH.md", "charter\n")
        self.write("docs/loop/HANDOFF.md", "here\n")
        self.write("docs/loop/JOURNAL.md", "- F7 · 30 validated\n")
        self.write("docs/loop/compare-all-plan.md", "compare-all on team-swarm, 3 run(s)\n")
        self.write("docs/loop/STATE.md",
                   "## Finish round (F0–F10)\n**The finish round is closed**\n")  # fmt: skip
        self.write("docs/loop/OWNER_STOP.md", OWNER_STOP)
        self.write("docs/loop/HOST.md",
                   "- processors: 4\n- memory: 16\n- free disk: 30\n- docker daemon: ok\n"
                   "- container run: ok\n- internal network: ok\n- push: ok\n## Hosts\n"
                   "- prompt tokens per second: 9\n- output tokens per second: 3\n"
                   "- baseline estimate: 900 h\n")  # fmt: skip
        self.code = self.commit()
        for name in EVIDENCE:
            self.record("finish-evidence", name, "PASS")
        self.record("verify-integration", STEPS[0], "PASS")
        self.record("verify-integration", STEPS[1], "SKIP")
        self.record("verify-integration", STEPS[2], "PASS")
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

    def commit(self, message="x"):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        self.git("push", "-q", "-u", "origin", "work")
        return self.git("rev-parse", "HEAD")

    def record(self, table, name, result, commit=None):
        path = self.dir / f"docs/loop/{table}.tsv"
        rows = path.read_text().splitlines() if path.exists() else []
        rows = [r for r in rows if r.split("\t")[0] != name]
        if result:  # None: never run
            rows.append(f"{name}\t{result}\t{commit or self.code}\t1\t2026-01-01T00:00:00Z")
        path.write_text("\n".join(rows) + "\n")

    def run(self, *cmd, **env):
        return subprocess.run(cmd, cwd=self.dir, env=self.env | env, capture_output=True,
                              text=True, timeout=60)  # fmt: skip

    def check(self):
        """(exit code, last line, {row: its line})"""
        r = self.run("scripts/finish_check.sh")
        assert not r.stderr, r.stderr
        lines = r.stdout.splitlines()
        assert [x.split()[0] for x in lines[:-1]] == [f"F{n}" for n in range(11)], r.stdout
        return r.returncode, lines[-1], {x.split()[0]: " ".join(x.split()[1:]) for x in lines[:-1]}


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def without_measurements(tree):
    tree.git("rm", "-q", "-r", "eval/reports/team-swarm", "eval/reports/DECISIONS.md")


GPU = "F8\tgpu\t-\tneeds a GPU\nF9\tgpu\t-\tneeds a GPU\n"


# --- the three endings ---------------------------------------------------------------------


def test_complete(tree):
    code, last, rows = tree.check()
    assert (code, last) == (0, "FINISH-CHECK: COMPLETE"), rows
    assert set(rows.values()) == {"ok"}


def test_owner_when_only_the_measurements_wait_for_a_gpu(tree):
    without_measurements(tree)
    tree.write("docs/loop/blocked.tsv", GPU)
    tree.commit()
    code, last, rows = tree.check()
    assert (code, last) == (3, "FINISH-CHECK: OWNER 2"), rows
    assert rows["F8"] == "owner the baseline has not run: needs a GPU"
    assert {k for k, v in rows.items() if v != "ok"} == {"F8", "F9"}


def test_open_and_state_md_is_not_believed(tree):
    without_measurements(tree)
    tree.write("docs/loop/STATE.md",
               "## Finish round (F0–F10)\n| F8 | DONE |\n| F9 | DONE |\n"
               "**The finish round is closed**\n")  # fmt: skip
    tree.commit()
    code, last, rows = tree.check()
    assert (code, last) == (1, "FINISH-CHECK: OPEN 2"), rows


# --- a block is probed again, covers only what waits, and needs its action --------------------


def test_a_block_that_no_longer_holds_reopens_the_row(tree):
    without_measurements(tree)
    tree.write("docs/loop/blocked.tsv", GPU)
    tree.commit()
    (tree.stub / "gpu").touch()
    assert tree.check()[1] == "FINISH-CHECK: OPEN 2"


def test_a_host_the_owner_has_since_allowed_reopens(tree):
    tree.write("docs/loop/blocked.tsv", f"F5:{STEPS[0]}\thost\tblocked.example\tnot allowed\n")
    tree.edit("docs/loop/OWNER_STOP.md", "F8:", f"F5: allow blocked.example, then {STEPS[0]}\nF8:")
    tree.record("verify-integration", STEPS[0], "FAIL")
    tree.commit()
    code, last, rows = tree.check()
    assert (code, last) == (3, "FINISH-CHECK: OWNER 1"), rows
    (tree.stub / "reachable").touch()
    assert tree.check()[2]["F5"] == f"open {STEPS[0]}: FAIL"


@pytest.mark.parametrize("block, holds", [
    ("estimate\t9", True), ("estimate\t7.5", False),
    ("disk\t99999999", True), ("disk\t0", False),
    ("attempts\tdocs/loop/tried.md", True), ("attempts\tdocs/loop/missing.md", False),
    ("attempts\tREADME.md", False), ("because\tI say so", False),
])  # fmt: skip
def test_the_kinds_of_block(tree, block, holds):
    tree.write("docs/loop/tried.md", "three fixes\n")
    tree.write("docs/loop/blocked.tsv", f"F5:{STEPS[0]}\t{block}\ta reason\n")
    tree.edit("docs/loop/OWNER_STOP.md", "F8:", f"F5: {STEPS[0]}\nF8:")
    tree.record("verify-integration", STEPS[0], "FAIL")
    tree.commit()
    assert tree.check()[1] == f"FINISH-CHECK: {'OWNER' if holds else 'OPEN'} 1"


def test_a_block_does_not_cover_work_that_is_done_here(tree):
    without_measurements(tree)
    tree.git("rm", "-q", "docs/loop/compare-all-plan.md")
    tree.write("docs/loop/blocked.tsv", GPU)
    tree.commit()
    rows = tree.check()[2]
    assert rows["F8"].startswith("owner") and rows["F9"].startswith("open the dry-run plan")


def test_a_block_covers_only_the_item_it_names(tree):
    tree.write("docs/loop/blocked.tsv", "F3:model\tgpu\t-\tno\nF3\tgpu\t-\tno\nF2\tgpu\t-\tno\n")
    tree.edit("docs/loop/OWNER_STOP.md", "F8:", "F2 F3 F3:model\nF8:")
    tree.record("finish-evidence", "F3 generation", None)
    tree.record("finish-evidence", "F3 images build", "FAIL")
    tree.record("finish-evidence", "F2 ci-local", "FAIL")
    tree.commit()
    rows = tree.check()[2]
    assert rows["F3"].startswith("open F3 images build: FAIL")
    assert rows["F2"] == "open F2 ci-local: FAIL"
    tree.record("finish-evidence", "F3 images build", "PASS")
    tree.commit()
    assert tree.check()[2]["F3"] == "open F3 generation: never run"  # the model answers
    (tree.stub / "curl").write_text("#!/bin/bash\nexit 7\n")
    rows = tree.check()[2]
    assert rows["F3"].startswith("owner the model server does not list"), rows


@pytest.mark.parametrize("model_answers", [True, False])
def test_a_check_that_failed_is_never_covered_by_a_block(tree, model_answers):
    tree.write("docs/loop/blocked.tsv", "F3:model\tgpu\t-\tno\n")
    tree.edit("docs/loop/OWNER_STOP.md", "F8:", "F3:model\nF8:")
    tree.record("finish-evidence", "F3 agent network", "FAIL")
    tree.commit()
    if not model_answers:
        (tree.stub / "curl").write_text("#!/bin/bash\nexit 7\n")
    assert tree.check()[2]["F3"] == "open F3 agent network: FAIL"


def test_what_a_blocked_step_would_have_produced_waits_with_it(tree):
    tree.git("rm", "-q", "-r", "eval/reports/smoke")
    tree.commit()
    assert tree.check()[2]["F5"] == "open eval/reports/smoke/ is not committed"
    tree.write("docs/loop/blocked.tsv", f"F5:{STEPS[2]}\testimate\t20\t20 h here")  # no newline
    tree.edit("docs/loop/OWNER_STOP.md", "F8:", f"F5: {STEPS[2]}\nF8:")
    tree.record("verify-integration", STEPS[2], None)
    tree.commit()
    assert tree.check()[2]["F5"].startswith("owner ")
    tree.record("verify-integration", STEPS[2], "PASS")  # it ran: committing is work here
    tree.commit()
    assert tree.check()[2]["F5"] == "open eval/reports/smoke/ is not committed"


@pytest.mark.parametrize("name, old, row", [
    ("OWNER_STOP.md", "EVAL_MAKER_MODEL", "F9"), ("OWNER_STOP.md", "ADOPT", "F9"),
    ("OWNER_STOP.md", "baseline estimate: 900 h", "F8"), ("OWNER_STOP.md", "make finish-up", "F8"),
    ("compare-all-plan.md", "team-swarm", "F9"), ("OWNER_STOP.md", "finish-close 1234567", "F10"),
])  # fmt: skip
def test_the_owner_rows_need_their_whole_text(tree, name, old, row):
    without_measurements(tree)
    tree.write("docs/loop/blocked.tsv", GPU)
    tree.edit(f"docs/loop/{name}", old, "")
    tree.commit()
    assert tree.check()[2][row].startswith("open "), row


def test_every_comparison_and_every_adopt_counts(tree):
    report = "eval/reports/DECISIONS.md"
    text = (tree.dir / report).read_text()
    tree.write(report, "".join(x for x in text.splitlines(True) if "| 7b " not in x))
    assert tree.check()[2]["F9"] == "open comparisons not run: 7b"
    tree.write(report, text.replace("REJECT", "ADOPT", 7))
    assert tree.check()[2]["F9"].startswith("open 7 ADOPT row(s)")
    tree.commit()
    for _ in range(7):
        tree.git("commit", "-q", "--allow-empty", "-m", "finish(F9): adopt a default")
    assert tree.check()[2]["F9"] == "ok"


def test_a_block_without_its_owner_action_is_open(tree):
    tree.write("docs/loop/blocked.tsv", f"F5:{STEPS[0]}\tgpu\t-\tneeds a GPU\n")
    tree.record("verify-integration", STEPS[0], "FAIL")
    tree.commit()
    assert tree.check()[2]["F5"] == f"open OWNER_STOP.md has no action for {STEPS[0]}"


# --- recorded results -------------------------------------------------------------------------


@pytest.mark.parametrize("path, stale", [
    ("agent.py", True), ("eval/golden/x.json", True),
    ("docs/note.md", False), ("eval/reports/x.md", False), ("eval/last_report.md", False),
])  # fmt: skip
def test_a_step_is_stale_once_code_changed(tree, path, stale):
    tree.write(path, "changed\n")
    tree.commit()
    rows = tree.check()[2]
    assert rows["F5"].startswith(f"open {STEPS[0]}: stale") == stale, rows
    assert rows["F10"].startswith("open F10 ci-local: stale") == stale, rows
    assert rows["F3"] == "ok"


@pytest.mark.parametrize("step, result, why", [
    (STEPS[0], "SKIP", "SKIP"), (STEPS[0], "FAIL", "FAIL"), (STEPS[1], "FAIL", "FAIL"),
])  # fmt: skip
def test_only_the_real_escalation_run_may_skip(tree, step, result, why):
    tree.record("verify-integration", step, result)
    tree.commit()
    assert tree.check()[2]["F5"] == f"open {step}: {why}"


@pytest.mark.parametrize("commit", ["dirty", "0" * 40, "HEAD", ""])
def test_a_result_needs_a_commit_of_this_history(tree, commit):
    commit = f"{tree.code}-dirty" if commit == "dirty" else commit or " "
    tree.record("verify-integration", STEPS[0], "PASS", commit)
    tree.commit()
    assert "not in this history" in tree.check()[2]["F5"]


def test_uncommitted_and_unpushed_work_is_open(tree):
    tree.write("docs/note.md", "x\n")
    assert tree.check()[2]["F10"] == "open the working tree has uncommitted changes"
    tree.git("add", "-A")
    tree.git("commit", "-qm", "x")
    assert tree.check()[2]["F10"] == "open the last commit is not pushed"


def test_the_live_probes_decide(tree):
    (tree.stub / "curl").write_text("#!/bin/bash\nexit 7\n")
    rows = tree.check()[2]
    assert rows["F3"].startswith("open the model server does not list")
    assert rows["F4"].startswith("open Forgejo does not accept the bot token")


def test_every_step_of_the_real_makefile_is_seen():
    text = open(os.path.join(ROOT, "Makefile")).read()
    pattern = re.search(r"sed -n '(s/.*?/p)' Makefile",
                        open(os.path.join(ROOT, "scripts/finish_check.sh")).read())[1]  # fmt: skip
    seen = subprocess.run(["sed", "-n", pattern], input=text, capture_output=True, text=True,
                          check=True).stdout.splitlines()  # fmt: skip
    steps = [x for x in text.splitlines() if x.startswith("\t@$(VI) ") and "--reset" not in x]
    assert len(seen) == len(steps) >= 23
    assert sum(s.startswith("R11/R15 v4.2 real escalation run") for s in seen) == 1


# --- recording --------------------------------------------------------------------------------


def test_record_replaces_the_row_and_marks_a_dirty_tree(tree):
    table = "docs/loop/verify-integration.tsv"

    def record(*cmd):
        r = tree.run("scripts/finish_record.sh", table, STEPS[0], "--", *cmd)
        rows = [x.split("\t") for x in (tree.dir / table).read_text().splitlines()]
        [row] = [x for x in rows if x[0] == STEPS[0]]
        return r.returncode, row[1], row[2]

    head = tree.git("rev-parse", "HEAD")
    assert record("true") == (0, "PASS", head)
    assert record("sh", "-c", "exit 77") == (77, "SKIP", head)
    assert record("false") == (1, "FAIL", head)
    assert record("sh", "-c", "echo x > agent.py") == (0, "PASS", f"{head}-dirty")
    assert record("true") == (0, "PASS", f"{head}-dirty")
    tree.git("checkout", "-q", "agent.py")
    moved = "echo y > agent.py; git commit -qam moved"
    assert record("sh", "-c", moved) == (0, "PASS", f"{head}-dirty")


# --- one long job at a time ---------------------------------------------------------------------


@pytest.fixture
def job(tree):
    def call(*args, **env):
        r = tree.run("scripts/finish_job.sh", *args, **({"FINISH_BEAT_S": "1"} | env))
        return r.returncode, (r.stdout + r.stderr).strip()

    yield call
    call("stop")


def test_job_start_second_start_status_wait(tree, job):
    assert job("status") == (2, "job: none")
    assert job("stop") == (2, "job: none")
    begin = time.monotonic()
    code, text = job("start", "one", "--", "sh", "-c", "echo hello; sleep 4; exit 0")
    assert code == 0 and time.monotonic() - begin < 3  # it does not wait for the job
    code, text = job("start", "two", "--", "true")
    assert code == 1 and text.startswith("refused: job one: running")
    assert job("status")[0] == 5
    assert job("wait", FINISH_WAIT_S="0")[0] == 5  # the wait's own limit, still running
    code, text = job("wait")
    assert code == 0 and text.startswith("job one: finished, exit 0")
    assert (tree.dir / "docs/loop/logs/one.log").read_text() == "hello\n"
    assert job("start", "two", "--", "sh", "-c", "exit 3")[0] == 0
    code, text = job("wait")
    assert code == 1 and "job two: finished, exit 3" in text


def test_job_without_work_loses_its_heartbeat(tree, job):
    # no container works either: this machine's own may, the swarm's do all the time (P1)
    (tree.stub / "ps").write_text(
        '#!/bin/bash\n[ "$1" = -eo ] || exec /usr/bin/ps "$@"\n'
        'echo "7 5:cpuacct:/docker/abc"\n')  # fmt: skip
    (tree.stub / "ps").chmod(0o755)
    job("start", "hung", "--", "sleep", "60")
    code, text = job("wait", FINISH_STALE_S="3")
    assert code == 4 and "NO HEARTBEAT" in text
    code, text = job("stop")
    assert "job hung: finished, exit 143" in text
    assert job("start", "again", "--", "true")[0] == 0
    assert job("wait")[0] == 0


def test_job_that_works_keeps_its_heartbeat(job):
    job("start", "busy", "--", "sh", "-c", "for i in 1 2 3 4 5 6; do echo $i; sleep 1; done")
    code, text = job("wait", FINISH_STALE_S="4")
    assert code == 0, text


def test_job_whose_work_runs_in_a_container_keeps_its_heartbeat(tree, job):
    # ps as the keeper asks it: the containers' processor time rises by 2 s a second
    (tree.stub / "ps").write_text(
        '#!/bin/bash\n[ "$1" = -eo ] || exec /usr/bin/ps "$@"\n'
        'echo "$(($(date +%s) * 2 % 100000)) 5:cpuacct:/docker/abc"\n')  # fmt: skip
    (tree.stub / "ps").chmod(0o755)
    job("start", "asks", "--", "sleep", "7")
    code, text = job("wait", FINISH_STALE_S="4")
    assert code == 0, text


def test_stop_ends_a_process_that_ignores_term(tree, job):
    job("start", "deaf", "--", "bash", "-c", "(trap '' TERM; exec sleep 60) & wait")
    time.sleep(1)
    session = (tree.dir / "docs/loop/logs/job/pid").read_text().strip()
    left = ["ps", "-o", "args=", "-s", session]
    assert "sleep 60" in subprocess.run(left, capture_output=True, text=True).stdout
    assert "finished" in job("stop")[1]
    assert subprocess.run(left, capture_output=True, text=True).stdout == ""


def test_a_job_that_signals_its_group_is_still_recorded(job):
    job("start", "group", "--", "sh", "-c", "sleep 1; kill 0")
    code, text = job("wait")
    assert code == 1 and "job group: finished, exit 143" in text


def test_start_works_from_any_directory_and_probes_do_not_collide(tree, job):
    r = subprocess.run(["./finish_job.sh", "start", "rel", "--", "true"], cwd=tree.dir / "scripts",
                       env=tree.env, capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0
    assert job("wait")[1].startswith("job rel: finished, exit 0")
    many = "for i in $(seq 40); do scripts/finish_job.sh status & done; wait"
    lines = tree.run("bash", "-c", many).stdout.splitlines()
    assert len(lines) == 40 and all("finished, exit 0" in x for x in lines), lines


def test_job_that_vanished_with_the_machine(tree, job):
    job("start", "lost", "--", "sleep", "60")
    time.sleep(1)
    pid = (tree.dir / "docs/loop/logs/job/pid").read_text().strip()
    subprocess.run(["pkill", "-KILL", "-s", pid], check=True)
    time.sleep(0.5)
    code, text = job("status")
    assert code == 3 and "GONE" in text
    assert job("start", "lost", "--", "true")[0] == 0


@pytest.mark.parametrize("args", [(), ("start", "x"), ("start", "../x", "--", "true"),
                                  ("start", "job", "--", "true")])  # fmt: skip
def test_job_usage(job, args):
    assert job(*args)[0] == 2
