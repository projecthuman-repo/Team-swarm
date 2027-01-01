# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B10: IDs and documents a pack leans on (agent/packs/known.py).

An ID is known by the repository, by the header of its pack or by an earlier pack of the
series; known nowhere it is a note, and the model is told. STRICT=1 refuses it.
"""

import os
import subprocess
import sys

import pytest

from agent.packs import check, forms, known, program, release, runner
from agent.packs.registry import Repository

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RULES = {
    "docs/invariants.md": "- INV-001: No berth is given twice.\n- TRN-004: A line has two ends.\n",
    "docs/adr/0001-berths.md": "# ADR-0001: Berths are numbered\n\nFrom the pier outwards.\n",
    "docs/PLAN.md": "# The plan\n",
}  # fmt: skip


def repository(**more):
    files = {**RULES, **{k.replace("__", "/"): v for k, v in more.items()}}
    return Repository("tern/harbour", files, files.__getitem__)


def written(
    number="04", head="", prompt="Constraint: INV-001.", context="", prompts=1, program_="tern"
):
    """A pack as people wrote them: a header below the title, prompts by the word."""
    body = "\n".join(
        f"## Prompt {number}-{chr(65 + i)} — Berth list {i}\n\n**Context.** The pier has berths.\n\n"
        f"**Your task.** Write `berths/list{i}.py`.\n\n**Constraints (by ID).** {prompt}\n\n"
        f"**Acceptance criteria.** `tests/test_list{i}.py` passes.\n"
        for i in range(prompts))  # fmt: skip
    return (f"# TERN — Swarm Pack {number}: Berths\n\n```yaml\npack: {number}\nproduct: {program_}\n"
            f"{head}```\n\n{context}\n\n{body}\n## Pack {number} Completion Checklist\n\n- [ ] read\n")  # fmt: skip


def read(*texts, strict=False, repo=None):
    packs = [forms.read(f"pack-{i}.md", text, strict) for i, text in enumerate(texts, 1)]
    program.check(packs, repo or repository(), every=True)
    return packs


def about(pack, name):
    """(problems, notes) that name it"""
    return ([p.message for p in pack.problems if name in p.message],
            [n.message for n in pack.notes if name in n.message])  # fmt: skip


def task(pack, packs=None, repo=None, at=0):
    repo, prompt = repo or repository(), pack.prompts[at]
    packs = packs or [pack]
    known.bind(pack, repo)
    return release.body(pack, prompt, release.rules(prompt, repo, packs, pack), [],
                        known.told(pack, prompt, packs, repo))  # fmt: skip


# --- where an ID is known ------------------------------------------------------------------


@pytest.mark.parametrize("name, head", [
    ("INV-001", ""),  # the repository defines it
    ("ADR-0001", ""),
    ("TRN-004", ""),
    ("INV-050", "invariants-in-scope:\n  - INV-050 (no boat waits)\n"),
    ("SEC-9", "invariants_in_scope: [SEC-9]\n"),
    ("ADR-0007", "adrs-introduced:\n  - ADR-0007: Berths are lent\n"),
])  # fmt: skip
def test_an_id_that_somebody_defines_is_known(name, head):
    for strict in (True, False):
        [pack] = read(written(head=head, prompt=f"Constraint: {name}."), strict=strict)
        assert [c.name for c in pack.prompts[0].constraints] == [name]
        assert not [m for m in (*about(pack, name)[0], *about(pack, name)[1]) if "resolves" in m]
        assert pack.undefined == []


@pytest.mark.parametrize("head", [
    "invariants-in-scope:\n  - INV-050 (no boat waits)\n",
    "adrs-introduced: [INV-050]\n",
])  # fmt: skip
def test_an_earlier_pack_of_the_series_defines_it(head):
    first, second = read(written("03", head), written("04", prompt="INV-050."))
    assert about(second, "INV-050") == ([], [])
    # and a later one does not
    first, second = read(written("03", prompt="INV-050."), written("04", head))
    assert "resolves to nothing" in about(first, "INV-050")[1][0]


def test_an_id_known_nowhere_is_one_note_and_strict_refuses_it():
    text = written(
        prompt="INV-050, INV-001. INV-050 again.", prompts=3, context="INV-050 binds all."
    )
    [pack] = read(text)
    problems, notes = about(pack, "INV-050")
    assert (problems, len(notes)) == ([], 1) and "The task says so to the model" in notes[0]
    assert pack.undefined == ["INV-050"]
    [pack] = read(text, strict=True)
    problems, notes = about(pack, "INV-050")
    assert problems and not notes and "resolves to nothing" in problems[0]


@pytest.mark.parametrize("text", [
    "Prompt 04-A comes first; see RFC-3339, ISO-8601, UTF-8, SHA-256 and CVE-2024-1234.",
    "PHASE-1 and WEEK-2 are over, PACK-03 is done.",
])  # fmt: skip
def test_a_place_in_a_plan_and_a_norm_are_no_ids(text):
    [pack] = read(written(prompt=f"INV-001. {text}"))
    assert [c.name for c in pack.prompts[0].constraints] == ["INV-001"]
    assert not [n for n in pack.notes if "resolves" in n.message]


def test_the_numbers_of_the_prompts_are_no_ids():
    text = ("# Tern — Prompt Pack\n\n## Prompt pack\n\n### Pack L9-01 — The pier\n\n**Objective.** Planks.\n\n"
            "**Constraints.** INV-001; after L9-01 nothing floats.\n\n### Pack L9-02 — The light\n\n"
            "**Objective.** Light.\n\n**Constraints.** Needs L9-01.\n")  # fmt: skip
    [pack] = read(text)
    assert [[c.name for c in p.constraints] for p in pack.prompts] == [["INV-001"], []]


def test_without_a_repository_each_id_is_said_once():
    pack = forms.read("p.md", written(prompt="INV-001 and INV-050.", prompts=3), False)
    program.check([pack], None)
    said = [n.message for n in pack.notes if "no repository" in n.message]
    assert said == [f"{n}: no repository to look it up in" for n in ("INV-001", "INV-050")]


# --- documents -------------------------------------------------------------------------------


def test_a_document_nobody_has_is_a_note_once():
    text = written(prompt="Read `docs/MASTER.md` first, then docs/PLAN.md. INV-001.", prompts=2,
                   context="This follows docs/MASTER.md and the Harbour Master Plan v2.")  # fmt: skip
    [pack] = read(text)
    assert len(about(pack, "docs/MASTER.md")[1]) == 1 and not about(pack, "docs/PLAN.md")[1]
    [pack] = read(text, strict=True)
    assert len(about(pack, "docs/MASTER.md")[0]) == 1
    # once for a series as well
    first, second = read(
        written("03", context="See docs/MASTER.md."), written("04", context="See docs/MASTER.md.")
    )
    assert (len(about(first, "MASTER.md")[1]), about(second, "MASTER.md")) == (1, ([], []))


@pytest.mark.parametrize("line", [
    "Write `docs/runbook.md` with the steps.",
    "Create docs/runbook.md; read it again afterwards.",
    "Add a chapter to `docs/runbook.md`.",
    "`docs/runbook.md` (new)",
    "Name it docs/adr/NNNN-<title>.md.",
    "See https://example.org/guide.md for more.",
    "Read `docs/PLAN.md`.",
    "Read PLAN.md.",
    "Decision: docs/adr/0001-berths.md.",
])  # fmt: skip
def test_what_a_prompt_writes_or_the_repository_has_is_not_missing(line):
    [pack] = read(written(prompt=f"INV-001. {line}"))
    assert not [n.message for n in pack.notes if "leans on" in n.message]


def test_a_document_named_by_its_title():
    [pack] = read(written(context="Every prompt inherits the Harbour Working Contract."))
    assert about(pack, "Harbour Working Contract")[1]
    [pack] = read(written(context="Every prompt inherits the Harbour Working Contract."),
                  repo=repository(docs__HARBOUR_WORKING_CONTRACT__="", **{"docs__harbour-working-contract.md": ""}))  # fmt: skip
    assert not about(pack, "Harbour Working Contract")[1]


# --- what the model gets -----------------------------------------------------------------------


def test_the_task_says_what_nobody_defines():
    [pack] = read(written(prompt="INV-050, INV-001. Read docs/MASTER.md."))
    text = task(pack)
    assert "No berth is given twice." in text
    assert "## What nothing here defines" in text
    said = text.split("## What nothing here defines")[1]
    assert (
        "tern/harbour does not define `INV-050`" in said and "do not make up what it means" in said
    )
    assert (
        "does not hold `docs/MASTER.md`" in said
        and "do not make up what this document says" in said
    )
    assert "`INV-001`" not in said


def test_the_task_of_a_prompt_that_names_only_what_is_there_says_nothing():
    [pack] = read(written(prompt="INV-001."))
    assert "What nothing here defines" not in task(pack)


def test_what_a_header_says_of_an_id_reaches_the_model():
    first, second = read(written("03", "invariants-in-scope:\n  - INV-050 (no boat waits)\n  - INV-051\n"),
                         written("04", prompt="INV-050 and INV-051."))  # fmt: skip
    text = task(second, [first, second])
    assert "no boat waits (so says the header of the pack tern-03" in text
    said = text.split("## What nothing here defines")[1]
    assert "`INV-051`" in said and "`INV-050`" not in said  # a header that only names it


# --- how it is kept with the pack -----------------------------------------------------------------


def row(text, pack):
    return {"path": "p.md", "name": pack.name, "text": runner.kept(text, pack)}


def test_the_runner_reads_a_pack_as_it_was_taken_in():
    text = written(prompt="INV-050 and INV-001.")
    [pack] = read(text)
    again = runner.parsed(row(text, pack))
    assert (again.strict, again.undefined) == (False, ["INV-050"])
    assert runner.given(runner.kept(text, pack))[0] == text
    assert [p.digest() for p in again.prompts] == [p.digest() for p in pack.prompts]
    known.bind(again, repository())
    assert "INV-050" not in dict(release.rules(again.prompts[0], repository(), [again], again))
    strict = forms.read("p.md", written())
    assert runner.kept(text, strict) == text and runner.parsed(row(text, strict)).strict


def test_a_rule_that_was_there_and_is_gone_still_stops_the_prompt():
    text = written(prompt="INV-050 and INV-001.")
    [pack] = read(text)
    again, empty = runner.parsed(row(text, pack)), Repository("t/h", {}, {}.__getitem__)
    known.bind(again, empty)
    with pytest.raises(release.Unresolved, match="^INV-001: nothing in"):
        release.rules(again.prompts[0], empty, [again], again)


# --- the command -------------------------------------------------------------------------------------


@pytest.fixture
def harbour(tmp_path):
    root = tmp_path / "harbour"
    for path, text in RULES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": "/dev/null"}
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)
    return root


def test_strict_is_a_switch_of_the_commands(harbour, tmp_path):
    """scripts/pack.sh hands STRICT=1 on, and only that."""
    runtime = tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
case "$1" in
  run) for a in "$@"; do case "$a" in STRICT=*) export GIVEN="$a" ;; esac; done
    while [ "$1" != python ]; do shift; done; shift
    unset STRICT; export "$GIVEN"; cd {ROOT} && exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)
    folder = tmp_path / "series"
    folder.mkdir()
    (folder / "03.md").write_text(written("03", "invariants-in-scope: [INV-040]\n"))
    (folder / "04.md").write_text(written("04", prompt="INV-040, INV-050."))

    def run(*more):
        done = subprocess.run(["make", "--no-print-directory", f"RUNTIME={runtime}", "pack-check",
                               f"FILE={folder}", f"REPO={harbour}", *more],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip
        return done.stdout + done.stderr

    out = run()
    assert f"note: {folder}/04.md:16: INV-050 resolves to nothing" in out, out
    assert "INV-040 resolves" not in out
    out = run("STRICT=1")
    assert f"\n{folder}/04.md:16: constraint INV-050 resolves to nothing" in out, out


def test_the_commands_read_without_strict(monkeypatch):
    monkeypatch.delenv("STRICT", raising=False)
    assert not check.is_strict()
    monkeypatch.setenv("STRICT", "1")
    assert check.is_strict()


def test_a_document_that_only_the_checklist_names_is_what_the_list_asks_for():
    """That it is there is looked at when the prompts are done: the last of them writes it."""
    text = ("# Tern — prompts\n\n## Prompt 1 — Pier\n\nWrite `pier.py`.\n\n"
            "## Pack Completion Checklist\n\n- [ ] `docs/pier.md` is there\n")  # fmt: skip
    assert known.leaned_on(forms.read("a.md", text)) == []
    named = known.leaned_on(
        forms.read("a.md", text.replace("Write `pier.py`", "Read `docs/pier.md`"))
    )
    assert [(n.name, n.line) for n in named] == [("docs/pier.md", 5)]
