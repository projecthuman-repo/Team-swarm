"""Lane B, row B14: `make lane-b-check` decides the rows of the second round as well.

The same fixture repository as in tests/test_lane_b_check.py, with what the second round adds;
each test breaks one thing.
"""

import hashlib
import os
import shutil
import subprocess

import pytest
from test_lane_b_check import LOOP, ROOT, Tree

EVIDENCE = ("B8 tests", "B9 tests", "B10 tests", "B11 tests",
            "B11 three prompts of an older pack merge in order", "B12 tests",
            "B13 tests")  # fmt: skip
WRITTEN = "tests/fixtures/packs/written"
SAMPLES = ("tests/test_lane_b_packs_real.py",
           f"{WRITTEN}/phases.md", f"{WRITTEN}/compact.md",
           f"{WRITTEN}/fenced-capitals.md", "tests/fixtures/packs/verdict/expected.txt",
           f"{LOOP}/proofs/older-4.md")  # fmt: skip
SAYS = "STRICT=1\nneeds you\nready, with notes\nmake pack-import\n"
LAYOUTS = ("1 chained", "2 phases", "3 fenced", "4 bold leads", "5 compact", "6 PDF")


def recorded(tree):
    """Every check has passed on the code that is there now."""
    code = tree.commit()
    with open(tree.dir / LOOP / "evidence.tsv") as f:
        before = [line.split("\t")[0] for line in f if not line.startswith("#")]
    for name in dict.fromkeys((*before, *EVIDENCE)):
        tree.record(name, "PASS", code)


@pytest.fixture
def tree(tmp_path):
    tree = Tree(tmp_path)
    shutil.copy2(os.path.join(ROOT, LOOP, "CHARTER-2.md"), tree.dir / LOOP / "CHARTER-2.md")
    for name in SAMPLES:
        tree.write(name, "x\n")
    with open(tree.dir / "mk/lane-b.mk", "a") as f:
        f.write("pack-import:\n\t@true\n")
    with open(tree.dir / "docs/PACKS.md", "a") as f:
        f.write(SAYS)
    tree.write("conventions/packs.md", SAYS + "".join(f"| {name} | x |\n" for name in LAYOUTS))
    recorded(tree)
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: READY\nsecond round\n")
    tree.commit()
    return tree


def check(tree, *args):
    """(exit code, last line, {row: its line})"""
    done = subprocess.run(["scripts/lane_b_check.sh", *args], cwd=tree.dir, env=tree.env,
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert not done.stderr, done.stderr
    *lines, last = done.stdout.splitlines()
    assert [line.split()[0] for line in lines] == [f"B{n}" for n in range(15)], done.stdout
    return done.returncode, last, {x.split()[0]: " ".join(x.split()[1:]) for x in lines}


def only_open(tree, row, why):
    """The row is open for this reason; besides it only B14, which waits for the handoff."""
    code, last, rows = check(tree)
    assert rows[row].startswith("open") and why in rows[row], rows
    assert {text for name, text in rows.items() if name not in (row, "B14")} <= {"ok"}, rows
    assert code == 1 and last in ("LANE-B: OPEN 1", "LANE-B: OPEN 2")


def test_ready_with_all_rows(tree):
    assert check(tree) == (0, "LANE-B: READY", {f"B{n}": "ok" for n in range(15)})


@pytest.mark.parametrize("name", EVIDENCE)
def test_every_result_of_the_second_round_is_asked_for(tree, name):
    with open(tree.dir / LOOP / "evidence.tsv") as f:
        kept = [line for line in f if not line.startswith(name + "\t")]
    tree.write(f"{LOOP}/evidence.tsv", "".join(kept))
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: OPEN 1\nsecond round\n")
    tree.commit()
    only_open(tree, name.split()[0], f"{name}: never run")


@pytest.mark.parametrize(("row", "name", "old", "new", "why"), [
    ("B13", "mk/lane-b.mk", "pack-import:", "pack-export:", "make pack-import does not exist"),
    ("B14", f"{LOOP}/CHARTER-2.md", "\n", "\n\n", "CHARTER-2.md is not the post, unchanged"),
    *(("B14", "conventions/packs.md", f"| {name} |", "| |", f"does not describe the layout: {name}")
      for name in LAYOUTS),
    *(("B14", doc, f"{word}\n", "", f"{doc} does not say: {word}")
      for doc in ("docs/PACKS.md", "conventions/packs.md") for word in SAYS.splitlines()),
])  # fmt: skip
def test_every_artifact_of_the_second_round_is_asked_for(tree, row, name, old, new, why):
    with open(tree.dir / name) as f:
        text = f.read()
    tree.write(name, text.replace(old, new, 1))
    recorded(tree)
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: OPEN 1\nsecond round\n")
    tree.commit()
    only_open(tree, row, why)


def test_the_second_line_of_the_handoff(tree):
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: OPEN 1\n")
    tree.commit()
    only_open(tree, "B14", "the second line of docs/loop/lane-b/HANDOFF.md is not: second round")


def test_the_second_round_does_not_go_away_with_its_charter(tree):
    (tree.dir / LOOP / "CHARTER-2.md").unlink()
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: OPEN 1\nsecond round\n")
    tree.commit()
    only_open(tree, "B14", "CHARTER-2.md is not committed")


def test_the_due_line_is_written_above_the_second_one(tree):
    tree.write(f"{LOOP}/HANDOFF.md", "LANE-B: OPEN 7\nsecond round\n\nText.\n")
    tree.commit()
    check(tree, "--handoff")
    with open(tree.dir / LOOP / "HANDOFF.md") as f:
        assert f.read() == "LANE-B: READY\nsecond round\n\nText.\n"


def test_the_second_charter_here_is_the_one_the_check_knows():
    with open(os.path.join(ROOT, LOOP, "CHARTER-2.md"), "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(ROOT, "scripts/lane_b_check.sh")) as f:
        assert digest in f.read()
