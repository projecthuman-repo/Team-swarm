"""PHC-fit round, lane D, row D0: `make lane-d-check` decides from artifacts.

The check runs in a fixture repository in which every row is closed; each test
breaks one thing.
"""

import os
import re
import shutil
import subprocess
import tomllib

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOOP = "docs/loop/lane-d"
SHAPES = (
    "nest-postgres-buf", "fastapi-pgvector", "vite-react-bun", "worker-supabase",
    "express-jsonschema", "expo-jest", "python-scientific", "policy-opa-semgrep",
)  # fmt: skip
TOOLS = ("bun", "deno", "buf", "protoc", "opa", "semgrep", "supabase", "wrangler", "kyverno",
         "poetry")  # fmt: skip
SERVICES = ("postgres", "valkey", "nats", "seaweedfs", "apicurio", "openbao")
LIVE = {
    "D1": (
        "D1 every tool answers in its image",
        "D1 a tool with a wrong checksum fails the build",
        "D1 a containerfile is built on the agent image and checked",
        "D1 an image built with none of this is what it was",
    ),
    "D2": (
        "D2 the gate is green beside Postgres and a stream",
        "D2 the pull request's check is green beside them",
        "D2 every service answers and starts fresh for each run",
        "D2 no public address answers from inside a service",
        "D2 a profile without services is judged as before",
    ),
    "D3": tuple(f"D3 {s}" for s in SHAPES),
    "D4": ("D4 the canon turns a real gate red and an override turns it green",),
    "D5": (
        "D5 Forgejo is provisioned again without a change",
        "D5 a bot's push to a feature branch",
        "D5 a green pull request is merged by Forgejo",
        "D5 a failing test stays open and status names the stage",
        "D5 on the running server too the bot may push feature branches alone",
        "D5 a weakened workflow or profile is not merged",
        "D5 the bot's push to main is refused",
        "D5 no public address answers from inside a job",
        "D5 a job reads no token and leaves nothing to the next",
        "D5 data made on 11 is carried over",
        "D5 11 can still be chosen",
    ),
    "D6": ("D6 one task went through the cluster to a pushed branch",),
    "D7": ("D7 ci-local", "D7 postgres suite"),
}
TESTS = tuple(f"D{n} tests" for n in range(7))
EVIDENCE = TESTS + tuple(name for names in LIVE.values() for name in names)
INSTALL = """#!/bin/bash
# helm upgrade --install a comment/does-not-count
helm repo add nats https://example.invalid
helm upgrade --install nats nats/nats \\
  --version 1.2.3 --wait
helm install istio istio/base --version=1.0.0
helm -n swarm install valkey b/valkey --version "7.0.2" # helm install this too
"""
LOCK = """# data.forgejo.org/forgejo/forgejo:16.0.0 is not here
data.forgejo.org/forgejo/forgejo:11.0.16\tsha256:a
data.forgejo.org/forgejo/forgejo:15.0.1\tsha256:b
data.forgejo.org/forgejo/runner:13.3.0\tsha256:c
apache/age:release_PG16_1.6.0\tsha256:d
"""
COMPOSE = """services:
  forgejo:
    image: ${FORGEJO_IMAGE:-data.forgejo.org/forgejo/forgejo:15.0.1@sha256:b}
"""
# the files each row's live proofs stand on (a folder: one file in it)
GATE = ("agent/sandbox.py", "agent/stack_gate.py", "agent/checks_profile.py", "agent/gate_entry.py",
        "agent/ci_sandbox.py", "agent/sealed_gate.py", "agent/canon.py", "agent/manifests.py",
        "agent/services.py", "agent/strays.py", "agent/toolchain.py",
        "conventions/canon.toml")  # fmt: skip
BUILD = ("deploy/Containerfile.target", "deploy/Containerfile.agent", "deploy/target/x",
         "deploy/tools.lock", "deploy/tools/x", "scripts/target_image.py",
         "scripts/target_build.sh", "scripts/target_base.sh", "scripts/target_conformance.py",
         "agent/toolchain.py")  # fmt: skip
BESIDE = ("deploy/Containerfile.services", "deploy/compose.services.yaml", "deploy/services/x",
          "deploy/images.lock", "scripts/services.sh", "scripts/services_lib.sh",
          "agent/services.py", "agent/strays.py")  # fmt: skip
SERVER = ("mk/lane-d.mk", "deploy/compose.yaml",
          "deploy/images.lock", "deploy/forgejo/x", "agent/ci_checker.py",
          "agent/ci_sandbox.py", "scripts/forgejo_admin.py", "scripts/forgejo_gates.sh",
          "scripts/forgejo_provision.sh", "scripts/forgejo_setup.sh", "scripts/product_lib.sh",
          "scripts/product_proofs.sh", "scripts/finish_proofs.sh")  # fmt: skip
CANON = ("conventions/canon.toml", "agent/canon.py", "agent/manifests.py")
PROOFS = ("scripts/lane_d_proofs.sh", "scripts/product_lib.sh", "scripts/runtime_inputs.sh",
          "deploy/agent-settings.toml")  # fmt: skip
SHAPED = ("scripts/profile_init.py", "scripts/profile_stack.py", "scripts/profile_gpu.py",
          "scripts/add_repo.sh",
          "scripts/lane_d_shapes.sh", "scripts/status.sh",
          *(f"tests/fixtures/stacks/{s}/README.md" for s in SHAPES),
          *(f"tests/fixtures/stacks/_with/{s}/checks.toml" for s in SHAPES))  # fmt: skip
LOCKS = (*(f"tests/fixtures/toolchains/tools/{x}" for x in (
             "yarn4/yarn.lock", "js/bun.lock", "deno/deno.lock", "poetry.lock")),
         *(f"tests/fixtures/toolchains/managers/{x}" for x in (
             "npm/package-lock.json", "pnpm/pnpm-lock.yaml", "yarn/yarn.lock", "uv/uv.lock",
             "pip/requirements.txt")),
         "tests/fixtures/toolchains/older/requirements.txt")  # fmt: skip
SCOPES = {
    "D1": {*BUILD, *GATE, *PROOFS, *LOCKS, "deploy/images.lock", "tests/fixtures/toolchains/x",
           "tests/fixtures/ts-target/x"},
    "D2": {*BUILD, *BESIDE, *GATE, *SERVER, *PROOFS, "scripts/add_repo.sh",
           "tests/fixtures/services/x", "tests/fixtures/ts-target/x"},
    "D3": {*BUILD, *BESIDE, *GATE, *SERVER, *CANON, *SHAPED, *PROOFS},
    "D4": {*CANON, *GATE, *PROOFS},
    "D5": {*SERVER, *GATE, *PROOFS, "scripts/status.sh", "tests/fixtures/forgejo/x"},
    "D6": {"deploy/k8s/install.sh", "deploy/images.lock",
           *(f"scripts/k8s_{x}" for x in ("task.sh", "node.sh", "forward.py", "ways_out.py"))},
}  # fmt: skip
# the proofs a block can cover, each with its key; every other cannot be blocked
KEYS = {
    "D1:tools": LIVE["D1"][0], "D1:containerfile": LIVE["D1"][2],
    "D2:gate": LIVE["D2"][0], "D2:pull": LIVE["D2"][1], "D2:services": LIVE["D2"][2],
    **{f"D3:{s}": f"D3 {s}" for s in SHAPES},
    "D5:provision": LIVE["D5"][0], "D5:push": LIVE["D5"][1], "D5:merge": LIVE["D5"][2],
    "D5:failing": LIVE["D5"][3], "D5:data": LIVE["D5"][9], "D5:choice": LIVE["D5"][10],
    "D6:cluster": LIVE["D6"][0],
}  # fmt: skip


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
        (self.dir / "scripts").mkdir()
        for name in ("lane_d_check.sh", "finish_lib.sh", "finish_record.sh"):
            shutil.copy2(os.path.join(ROOT, "scripts", name), self.dir / "scripts" / name)
        (self.dir / LOOP).mkdir(parents=True)
        shutil.copy2(os.path.join(ROOT, LOOP, "CHARTER.md"), self.dir / LOOP / "CHARTER.md")
        for name in ("STATE", "DECISIONS", "LEDGER"):
            self.write(f"{LOOP}/{name}.md", "x\n")
        self.write(f"{LOOP}/JOURNAL.md", "- 2026-01-01T00:00Z · D0 · x\n")
        self.write(f"{LOOP}/HANDOFF.md", "LANE-D: READY\n")
        self.write("Makefile", "all:\n\t@true\n\n-include mk/*.mk\n")
        for name in ("conventions/extensions.d/lane-d.toml", "tests/test_lane_d_check.py",
                     "README.md", *sorted(set().union(*SCOPES.values()))):  # fmt: skip
            self.write(name, "x\n")
        self.write("mk/lane-d.mk", "lane-d-check: ## x\n\t@true\n")
        self.write("deploy/compose.yaml", COMPOSE)
        self.write("deploy/tools.lock", "".join(f'[[tool]]\nname = "{t}"\n' for t in TOOLS))
        self.write(
            "conventions/licensing.md",
            "".join(f"| `{t}` | MIT |\n" for t in (*TOOLS, "pnpm", "yarn")),
        )
        beside = "".join(f"  check-{s}:\n    x: 1\n" for s in SERVICES)
        self.write("deploy/compose.services.yaml", "services:\n" + beside)
        self.write("deploy/images.lock", LOCK)
        self.write("deploy/k8s/install.sh", INSTALL)
        self.write("docs/STACKS.md", "\n".join(("[toolchain]", "[services]", "[canon]", *SHAPES)))
        self.code = self.commit()
        for name in EVIDENCE:
            self.record(name, "PASS")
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

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        self.git("push", "-q", "-u", "origin", "work")
        return self.git("rev-parse", "HEAD")

    def record(self, name, result, commit=None, command="./scripts/lane_d_proofs.sh on15 x"):
        path = self.dir / LOOP / "evidence.tsv"
        rows = path.read_text().splitlines() if path.exists() else []
        rows = [r for r in rows if r.split("\t")[0] != name]
        if result:  # None: never run
            rows.append(f"{name}\t{result}\t{commit or self.code}\t1\t2026-01-01T00:00:00Z"
                        f"\t{command}")  # fmt: skip
        path.write_text("\n".join(rows) + "\n")

    def check(self):
        """(exit code, last line, {row: its line})"""
        r = subprocess.run(["scripts/lane_d_check.sh"], cwd=self.dir, env=self.env,
                           capture_output=True, text=True, timeout=60)  # fmt: skip
        assert not r.stderr, r.stderr
        lines = r.stdout.splitlines()
        assert [x.split()[0] for x in lines[:-1]] == [f"D{n}" for n in range(8)], r.stdout
        return r.returncode, lines[-1], {x.split()[0]: " ".join(x.split()[1:]) for x in lines[:-1]}


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    return Tree(tmp_path_factory.mktemp("lane-d"))


@pytest.fixture
def tree(built, tmp_path):
    """A copy of the repository in which every row is closed."""
    shutil.copytree(built.dir.parent, tmp_path / "t", symlinks=True)
    copy = Tree.__new__(Tree)
    copy.code = built.code
    copy.dir, copy.env = tmp_path / "t" / "repo", {**built.env, "HOME": str(tmp_path)}
    copy.git("remote", "set-url", "origin", str(tmp_path / "t" / "remote.git"))
    return copy


def only_open(tree, row, why):
    rc, last, rows = tree.check()
    assert rows[row].startswith("open") and why in rows[row], rows
    assert (rc, last) == (1, "LANE-D: OPEN 1"), rows


# --- the three endings ---------------------------------------------------------------------


def test_ready(tree):
    rc, last, rows = tree.check()
    assert (rc, last) == (0, "LANE-D: READY"), rows
    assert set(rows.values()) == {"ok"}


CLUSTER = LIVE["D6"][0]


def block(
    tree, key="D6:cluster", result=None, kind="attempts", arg=f"{LOOP}/tried.md", action=None
):
    tree.record(KEYS.get(key, key), result)
    tree.write(f"{LOOP}/tried.md", "one, two, three\n")
    tree.write(f"{LOOP}/blocked.tsv", f"{key}\t{kind}\t{arg}\tthree attempts failed\n")
    action = f"- {key} — start it elsewhere\n" if action is None else action
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-D: OWNER 1\n" + action)
    tree.commit()


@pytest.mark.parametrize("key", KEYS)
def test_owner(tree, key):
    """Each key covers its own proof, never run or red."""
    row = key[:2]
    for result in (None, "FAIL"):
        block(tree, key, result)
        rc, last, rows = tree.check()
        assert (rc, last) == (3, "LANE-D: OWNER 1"), rows
        assert rows[row].startswith("owner") and "three attempts failed" in rows[row]


def test_a_block_covers_nothing_but_its_proof(tree):
    for name in EVIDENCE:
        tree.record(name, "FAIL")
    rows = "".join(f"{k}\tattempts\t{LOOP}/tried.md\tx\n" for k in KEYS)
    tree.write(f"{LOOP}/tried.md", "x\n")
    tree.write(f"{LOOP}/blocked.tsv", rows)
    tree.write(f"{LOOP}/HANDOFF.md", "x\n" + "".join(f"- {k} — x\n" for k in KEYS))
    tree.commit()
    left = [name for name in EVIDENCE if name not in KEYS.values()]  # the tests, and the rest
    while left:  # each round every row's first one is made good
        rows = tree.check()[2]
        first = {name[:2]: name for name in reversed(left)}
        for row, name in first.items():
            assert rows[row].startswith(f"open {name}: FAIL"), (name, rows)
            tree.record(name, "PASS")
            left.remove(name)
        tree.commit()
    assert {r for r, x in tree.check()[2].items() if x.startswith("owner")} == {k[:2] for k in KEYS}


def test_open(tree):
    tree.record("D3 expo-jest", "FAIL")
    tree.record("D4 tests", None)
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-D: OPEN 2"), rows
    assert rows["D3"] == "open D3 expo-jest: FAIL" and rows["D4"] == "open D4 tests: never run"


# --- what does not count -----------------------------------------------------------------------


@pytest.mark.parametrize("action", ["", "we are still trying D6:cluster, nothing for the owner\n",
                                    "- D6 — a cluster\n", "- D6:cluster —\n"])  # fmt: skip
def test_a_block_needs_its_action(tree, action):
    block(tree, action=action)
    only_open(tree, "D6", 'HANDOFF.md has no line "- D6:cluster — <the action>"')


@pytest.mark.parametrize("kind,arg", [
    ("attempts", f"{LOOP}/none.md"), ("attempts", f"{LOOP}/CHARTER.md"), ("attempts", "README.md"),
    ("attempts", f"{LOOP}/blocked.tsv"), ("gpu", "-"), ("estimate", "99"), ("disk", "999999"),
])  # fmt: skip
@pytest.mark.parametrize("result", [None, "FAIL"])
def test_a_block_needs_three_attempts_told(tree, kind, arg, result):
    block(tree, result=result, kind=kind, arg=arg)
    only_open(tree, "D6", f"{CLUSTER}: {result or 'never run'}")


@pytest.mark.parametrize("result", ["PASS", "FAIL"])
def test_no_block_covers_a_stale_result(tree, result):
    block(tree, result=result)
    tree.edit("deploy/k8s/install.sh", "1.2.3", "1.2.4")
    tree.commit()
    tree.record("D7 ci-local", "PASS", tree.git("rev-parse", "HEAD"))
    tree.record("D7 postgres suite", "PASS", tree.git("rev-parse", "HEAD"))
    tree.commit()
    only_open(tree, "D6", "stale")


def test_a_result_of_uncommitted_code_does_not_count(tree):
    tree.record("D1 tests", "PASS", tree.code + "-dirty")
    tree.commit()
    only_open(tree, "D1", "not in this history")


def test_every_result_is_asked_for(tree):
    for name in EVIDENCE:
        tree.record(name, None)
    tree.commit()
    rows = tree.check()[2]
    for row in rows:
        asked = [n for n in EVIDENCE if n.startswith(row)]
        more = f" (+{len(asked) - 1} more)" if len(asked) > 1 else ""
        assert rows[row] == f"open {asked[0]}: never run{more}"


def test_a_change_makes_stale_what_it_touches(tree):
    """Every path of every scope, and three that are in none."""
    whole = tree.git("rev-parse", "HEAD")
    for path in sorted(set().union(*SCOPES.values())) + ["README.md", "docs/more.md"]:
        old = (tree.dir / path).read_text() if (tree.dir / path).exists() else ""
        tree.write(path, old + "# more\n")
        tree.commit()
        rows = tree.check()[2]
        want = {row for row, paths in SCOPES.items() if path in paths}
        want |= set() if path.startswith("docs/") else {"D7"}
        assert {r for r, x in rows.items() if "stale" in x} == want, (path, rows)
        assert {r for r, x in rows.items() if x != "ok"} == want, (path, rows)
        tree.git("reset", "-q", "--hard", whole)
        tree.git("push", "-qf", "origin", "work")


# --- the rows' own conditions -------------------------------------------------------------------

REMOVED = {
    f"{LOOP}/CHARTER.md": {"D0"}, f"{LOOP}/LEDGER.md": {"D0"}, "mk/lane-d.mk": {"D0", "D2", "D5"},
    "conventions/extensions.d/lane-d.toml": {"D0"}, "docs/STACKS.md": {"D7"},
    # a scope's path that is not there would never be stale
    # (D3 leaves the others' to the others)
    **{path: {row for row, paths in SCOPES.items() if path in paths} - {"D3"} or {"D3"}
       for path in ("deploy/tools/x", "deploy/services/x", "deploy/forgejo/x", "agent/canon.py",
                    "scripts/profile_stack.py", "agent/sandbox.py", "deploy/k8s/install.sh",
                    "tests/fixtures/stacks/expo-jest/README.md")},
}  # fmt: skip
CHANGED = [
    (f"{LOOP}/CHARTER.md", "Team-swarm lane D", "x", "D0"),
    ("Makefile", "-include mk/*.mk\n", "", "D0"),
    ("mk/lane-d.mk", "lane-d-check:", "other:", "D0"),
    (f"{LOOP}/JOURNAL.md", "D0", "D9", "D0"),
    ("deploy/tools.lock", '"opa"', '"opa-other"', "D1"),
    ("conventions/licensing.md", "`semgrep`", "`semgrep-other`", "D1"),
    ("conventions/licensing.md", "| `buf` |", "| buf-other |", "D1"),
    ("conventions/licensing.md", "`yarn`", "x", "D1"),
    ("deploy/compose.services.yaml", "check-nats:", "nats:", "D2"),
    ("deploy/images.lock", "apache/age", "x", "D2"),
    ("deploy/images.lock", "\napache/age", "\n# apache/age", "D2"),
    ("deploy/images.lock", "\ndata.forgejo.org/forgejo/forgejo:11", "\n#", "D5"),
    ("deploy/images.lock", "\ndata.forgejo.org/forgejo/forgejo:15", "\n#", "D5"),
    ("deploy/images.lock", "forgejo:11.0.16", "forgejo:14.0.1", "D5"),
    ("deploy/images.lock", "forgejo:15.0.1", "forgejo:11.0.17", "D5"),
    ("deploy/compose.yaml", "forgejo:15.0.1", "forgejo:11.0.16", "D5"),
    ("deploy/compose.yaml", "    image:", "    # image:", "D5"),
    ("deploy/k8s/install.sh", "--version 1.2.3", "", "D6"),
    ("deploy/k8s/install.sh", "--version 1.2.3", "--version 1.x", "D6"),
    ("deploy/k8s/install.sh", "--version 1.2.3", "--version '*'", "D6"),
    ("deploy/k8s/install.sh", " --version=1.0.0", "", "D6"),
    ("deploy/k8s/install.sh", " --version=1.0.0", " # --version 1.0.0", "D6"),
    ("deploy/k8s/install.sh", ' --version "7.0.2"', "", "D6"),
    (
        "deploy/k8s/install.sh",
        "helm install istio",
        "helm install a b/a && helm install istio",
        "D6",
    ),
    ("docs/STACKS.md", "[canon]", "", "D7"),
    ("docs/STACKS.md", "expo-jest", "", "D7"),
]


def test_each_condition_opens_its_row(tree):
    """One thing gone, every recorded result made fresh again: its row alone opens."""
    whole = tree.git("rev-parse", "HEAD")

    def opened(rows_open, what):
        code = tree.commit()
        for name in EVIDENCE:
            tree.record(name, "PASS", code)
        tree.commit()
        rows = tree.check()[2]
        assert {r for r, x in rows.items() if x.startswith("open")} == rows_open, (what, rows)
        tree.git("reset", "-q", "--hard", whole)
        tree.git("push", "-qf", "origin", "work")

    for name, row in REMOVED.items():
        tree.git("rm", "-q", name)
        opened(row, name)
    for name, old, new, row in CHANGED:
        tree.edit(name, old, new)
        opened({row}, (name, old, new))


def test_a_chart_in_another_script_floats_too(tree):
    tree.write("deploy/k8s/up.sh", "helm install more c/more\n")
    code = tree.commit()
    for name in EVIDENCE:
        tree.record(name, "PASS", code)
    tree.commit()
    only_open(tree, "D6", "1 charts of deploy/k8s have no fixed version")


def test_the_handoff_begins_with_the_last_line(tree):
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-D: OPEN 1\n")
    tree.commit()
    only_open(tree, "D7", 'HANDOFF.md does not begin with "LANE-D: READY"')
    block(tree)
    assert tree.check()[:2] == (3, "LANE-D: OWNER 1")
    tree.edit(f"{LOOP}/HANDOFF.md", "OWNER 1", "READY")
    tree.commit()
    rc, last, rows = tree.check()
    assert (rc, last) == (1, "LANE-D: OPEN 1") and '"LANE-D: OWNER 1"' in rows["D7"], rows


def test_uncommitted_and_unpushed_work_is_open(tree):
    tree.write("docs/new.md", "x\n")
    only_open(tree, "D7", "uncommitted changes")
    tree.git("add", "-A")
    tree.git("commit", "-qm", "x")
    only_open(tree, "D7", "not pushed")


def test_a_row_is_never_taken_from_what_the_state_says(tree):
    tree.record("D2 tests", None)
    tree.write(f"{LOOP}/STATE.md", "D2 done, READY\n")
    tree.commit()
    only_open(tree, "D2", "D2 tests: never run")


# --- the real files -------------------------------------------------------------------------


def test_the_recorder_and_the_check_call_the_same_things_code(tree):
    """A report of the finish loop is code here: a run beside a change to it is not clean."""
    tree.write("eval/packs/team-swarm/x.json", "{}\n")
    record = ["scripts/finish_record.sh", f"{LOOP}/evidence.tsv", "D7 ci-local", "--", "true"]
    subprocess.run(record, cwd=tree.dir, env=tree.env, check=True, capture_output=True)
    (tree.dir / "eval/packs/team-swarm/x.json").unlink()
    tree.commit()
    only_open(tree, "D7", "D7 ci-local: ran on code that is not in this history")


def test_a_proof_on_the_server_says_which_one_answered(tree):
    """The proofs of earlier rounds pass on 11 as well; `on15` does not."""
    tree.record("D5 the bot's push to main is refused", "PASS",
                command="./scripts/product_proofs.sh main")  # fmt: skip
    tree.commit()
    _, last, rows = tree.check()
    assert last == "LANE-D: OPEN 1" and "not recorded through lane_d_proofs.sh on15" in rows["D5"]
    # nor does it once something else has changed that the proof is not about
    (tree.dir / "README.md").write_text("another\n")
    commit = tree.commit()
    for name in ("D7 ci-local", "D7 postgres suite"):
        tree.record(name, "PASS", commit)
    tree.commit()
    _, last, rows = tree.check()
    assert last == "LANE-D: OPEN 1" and "not recorded through lane_d_proofs.sh on15" in rows["D5"]
    # these start servers of their own, and choose the version
    tree.record("D5 the bot's push to main is refused", "PASS")
    for name in ("D5 a bot's push to a feature branch", "D5 11 can still be chosen",
                 "D5 data made on 11 is carried over"):  # fmt: skip
        tree.record(name, "PASS", command="./scripts/lane_d_proofs.sh x")
    tree.commit()
    assert tree.check()[1] == "LANE-D: READY"


def test_the_recorder_keeps_the_command_for_this_lane_only(tmp_path):
    for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                  "commit", "-q", "--allow-empty", "-m", "x"]):  # fmt: skip
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    (tmp_path / "scripts").mkdir()
    shutil.copy(os.path.join(ROOT, "scripts/finish_record.sh"), tmp_path / "scripts")
    for table, more in ((f"{LOOP}/evidence.tsv", ["sh -c true a b"]), ("docs/other.tsv", [])):
        (tmp_path / table).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["./scripts/finish_record.sh", table, "x", "--", "sh", "-c", "true",
                        "a\tb"], cwd=tmp_path, check=True, capture_output=True)  # fmt: skip
        row = (tmp_path / table).read_text().splitlines()[-1].split("\t")
        assert row[:2] == ["x", "PASS"] and row[5:] == more


def test_help_lists_every_lanes_targets(tmp_path):
    for name in ("scripts", "mk"):
        (tmp_path / name).mkdir()
    shutil.copy(os.path.join(ROOT, "scripts/help.sh"), tmp_path / "scripts")
    (tmp_path / "Makefile").write_text("lint: ## the linters")
    (tmp_path / "mk/lane-b.mk").write_text("pack: ## of lane B")  # no newline at its end
    (tmp_path / "mk/lane-c.mk").write_text("repos: ## of lane C\n")
    out = subprocess.run(["scripts/help.sh"], cwd=tmp_path, check=True, capture_output=True,
                         text=True).stdout  # fmt: skip
    assert [x.split() for x in out.splitlines()[-3:]] == [
        ["lint", "the", "linters"], ["pack", "of", "lane", "B"], ["repos", "of", "lane", "C"]
    ]  # fmt: skip


def test_the_make_target_and_the_registry():
    makefile = open(os.path.join(ROOT, "Makefile")).read()
    assert re.search(r"^-include mk/\*\.mk$", makefile, re.M)
    r = subprocess.run(["make", "-n", "lane-d-check"], cwd=ROOT, capture_output=True, text=True)
    assert "scripts/lane_d_check.sh" in r.stdout, r.stderr
    with open(os.path.join(ROOT, "conventions/extensions.d/lane-d.toml"), "rb") as f:
        pieces = tomllib.load(f)["extension"]
    for piece in pieces:
        assert set(piece) == {"kind", "name", "entry", "check"}, piece
        assert all(isinstance(v, str) and v for v in piece.values()), piece
        for key, mark in (("entry", "#"), ("check", "::")):  # the file, and the part of it
            path, _, part = piece[key].partition(mark)
            with open(os.path.join(ROOT, path)) as f:
                assert part in f.read(), piece[key]
    assert len({(p["kind"], p["name"]) for p in pieces}) == len(pieces)
