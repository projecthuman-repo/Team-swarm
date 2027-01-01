# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B10: IDs and documents a pack leans on (agent/packs/known.py).

An ID is known by the repository, by the header of its pack or by an earlier pack of the
series; known nowhere it is a note, and the model is told. STRICT=1 refuses it.
"""

import io
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agent.packs import check, documents, forms, known, program, registry, release, runner
from agent.packs.registry import Repository

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROOT_PACKS = Path(ROOT) / "tests/fixtures/packs"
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
        assert (name in pack.defined) == (head == "")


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
    assert pack.defined == {"INV-001"}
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
    "Write a chapter on the crew in `docs/runbook.md`.",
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
    assert "does not hold `docs/MASTER.md`" in said and "do not make up what this says" in said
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
    assert (again.strict, again.defined) == (False, {"INV-001"})
    assert runner.given(runner.kept(text, pack))[0] == text
    assert [p.digest() for p in again.prompts] == [p.digest() for p in pack.prompts]
    known.bind(again, repository())
    assert "INV-050" not in dict(release.rules(again.prompts[0], repository(), [again], again))
    [strict] = read(written(), strict=True)
    again = runner.parsed(row(written(), strict))
    assert (again.strict, again.defined) == (True, {"INV-001"})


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
    assert documents.leaned_on(forms.read("a.md", text)) == []
    named = documents.leaned_on(
        forms.read("a.md", text.replace("Write `pier.py`", "Read `docs/pier.md`"))
    )
    assert [(n.name, n.line) for n in named] == [("docs/pier.md", 5)]


# --- the pack's own header -------------------------------------------------------------------------


WATCH = os.path.join(os.path.dirname(__file__), "fixtures/packs/written/ids-of-the-header.md")


def test_the_check_says_that_the_header_of_the_pack_defines_an_id():
    """An ID that the header lists under invariants-in-scope is not known nowhere."""
    with open(WATCH) as f:
        [pack] = read(f.read())
    bound = [line for line in check.report(pack, repository()) if line.startswith("         bound")]
    first, second = bound
    assert "TRN-004 (docs/invariants.md:2)" in first
    assert "INV-061 (the pack’s header, line 13: in scope)" in first
    assert "INV-062 (the pack’s header, line 14: in scope, not a word of what it says)" in first
    assert "ADR-0012 (the pack’s header, line 16: introduced)" in second
    assert "INV-099 (nowhere)" in second and "nowhere" not in first
    assert [n.message.split()[0] for n in pack.notes if "resolves" in n.message] == ["INV-099"]


def test_the_check_says_which_earlier_header_defines_an_id():
    first, second = read(written("03", "invariants-in-scope: [INV-050]\n"),
                         written("04", prompt="INV-050."))  # fmt: skip
    [bound] = [x for x in check.report(second, repository(), (first,)) if "bound" in x]
    assert "INV-050 (the header of pack-1.md, line 6: in scope" in bound


@pytest.mark.parametrize("state", [
    "INV-051  # introduced here, active", "INV-051 (carried forward from Pack 02)", "INV-051: TBD",
    "INV-051 (new)", "INV-051 — unchanged", "INV-051",
])  # fmt: skip
def test_the_state_of_an_id_is_no_word_of_its_meaning(state):
    for strict in (True, False):
        [pack] = read(
            written(head=f"invariants-in-scope:\n  - {state}\n", prompt="INV-051."), strict=strict
        )
        assert about(pack, "INV-051 resolves") == ([], [])
        text = task(pack)
        assert "### INV-051" not in text
        said = text.split("## What nothing here defines")[1]
        assert "A header of this series names `INV-051` without a word of what it means" in said


def test_what_a_pack_brings_itself_is_not_forbidden_to_it():
    """`Write ADR-0007` and `add INV-050 to the list` are the work of the prompt."""
    for head, name in (("adrs-introduced: [ADR-0007]\n", "ADR-0007"), ("", "ADR-0007"),
                       ("invariants-introduced: [INV-050]\n", "INV-050")):  # fmt: skip
        [pack] = read(written(head=head, prompt=f"{name}. Write {name} down: a light burns."))
        text = task(pack)
        assert "write no definition" not in text and "no pack of this series" not in text
        assert "do not make up" in text


def test_a_later_pack_says_nothing_to_an_earlier_prompt():
    first, second = read(written("03", prompt="ADR-0007."),
                         written("04", "adrs-introduced:\n  - ADR-0007: lent by the hour\n", "ADR-0007."))  # fmt: skip
    assert "lent by the hour" not in task(first, [first, second])
    assert "lent by the hour" in task(second, [first, second])


def test_the_header_of_another_program_defines_nothing():
    ours = written("04", prompt="INV-050.")
    other = written(
        "03", "invariants-in-scope:\n  - INV-050 (a book is lent once)\n", program_="lumen"
    )
    packs = [forms.read(f"{i}.md", t, False) for i, t in enumerate((other, ours))]
    for pack in packs:
        known.bind(pack, repository(), packs)
        pack.defined = set()
    assert known.where("INV-050", packs[1], packs, repository()) == "nowhere"
    assert "lent once" not in task(packs[1], packs)


# --- which names are IDs --------------------------------------------------------------------------


def unknown(text, strict=False, **more):
    [pack] = read(written(prompt=f"INV-001.\n\n**Notes.** {text}", **more), strict=strict)
    return " ".join(p.message.replace("constraint ", "").split(" ")[0]
                    for p in (*pack.notes, *pack.problems) if "resolves to nothing" in p.message)  # fmt: skip


@pytest.mark.parametrize("text, ids", [
    ("LUM-004 holds here: check it in every branch.", "LUM-004"),
    ("Store the list as decision D-107 says.", "D-107"),
    ("Implements FR-12 and NFR-3.", "FR-12 NFR-3"),
    ("No berth is given twice (LUM-40).", "LUM-40"),
    ("The answer is as SEC-API-3 requires.", "SEC-API-3"),
    ("Every boat keeps rule R-7.", "R-7"),
    ("Follow ADR 0042 for the queue.", "ADR-0042"),
    ("INV-050a holds.", "INV-050a"),
    ("INV-001 to INV-003 hold.", "INV-002 INV-003"),
    ("INV‑050 holds.", "INV-050"),  # the hyphen that does not break a line
    ("The valve XV-12 closes; the unit speaks RS-485 and runs on ESP-32.", ""),
    ("Hash with HMAC-SHA-256 or SHA3-256, AES-GCM-256, RSA-2048, ED-25519.", ""),
    ("Under ISO-IEC-27001, SOC-2, PCI-DSS-4.0; APACHE-2.0 and CC-BY-4.0.", ""),
    ("UUID-7, WINDOWS-1252 and BASE-64. GH-88, PR-12.", ""),
])  # fmt: skip
def test_what_a_sentence_treats_as_a_rule_is_an_id(text, ids):
    assert unknown(text) == ids
    assert unknown(text, strict=True) == ids


@pytest.mark.parametrize("part", [
    "**Constraints (by ID).**\n\n- **LUM-4** — keep to it\n- **LUM-6** — keep to it",
    "**Constraints.**\n\nThese rules hold:\n\n- LUM-4\n- LUM-6",
    "#### Constraints\n\n1. **LUM-4**: keep to it\n2. **LUM-6**: keep to it",
    "**Constraints:** LUM-4, LUM-6",
])  # fmt: skip
def test_every_id_of_the_constraints_is_one(part):
    text = f"# Lumen — Claude Code Prompt Pack\n\n## PROMPT 1 — Shelf\n\n**Task.** Write `a.py`.\n\n{part}\n"
    for strict in (True, False):
        [pack] = read(text, strict=strict)
        said = about(pack, "resolves to nothing")[0 if strict else 1]
        assert {n.replace("constraint ", "").split()[0] for n in said} == {"LUM-4", "LUM-6"}


def test_a_rule_that_bears_the_number_of_a_pack_is_a_rule():
    """LUM-004 is a rule beside the pack lum-04, as its digits show; LUM-04 is the pack."""

    def trn(number, prompt, head=""):
        return written(number, head, prompt, program_="trn").replace("# TERN", "# TRN")  # fmt: skip

    for strict in (True, False):
        [pack] = read(trn("04", "TRN-004."), strict=strict)
        assert [c.name for c in pack.prompts[0].constraints] == ["TRN-004"]
        assert "A line has two ends" in task(pack)
        _, pack = read(trn("04", "INV-001."), trn("05", "TRN-005, INV-001."), strict=strict)
        assert about(pack, "TRN-005 resolves")[0 if strict else 1]
        _, pack = read(trn("04", "INV-001."), trn("05", "INV-001. After TRN-04."), strict=strict)
        assert about(pack, "TRN-04 resolves") == ([], [])


def test_the_packs_and_prompts_of_the_series_are_no_ids():
    for strict in (True, False):
        [pack] = read(
            written(prompt="INV-001. TERN-03 and TERN-05 touch the same files."), strict=strict
        )
        assert [c.name for c in pack.prompts[0].constraints] == ["INV-001"]
        assert about(pack, "resolves") == ([], [])
    text = ("# Plan\n\n### Pack L9-01 — The pier\n\n**Objective.** Planks.\n\n"
            "**Constraints.** INV-001; L8-03 of the other lane is merged.\n")  # fmt: skip
    [pack] = read(text)
    assert not about(pack, "L8-03")[1]


@pytest.mark.parametrize("path, text", [
    ("specs/001-lending/spec.md", "# Lending\n\n- **LUM-004**: A book is lent once.\n"),
    ("requirements/lending.md", "## LUM-004 — A book is lent once\n\nAt a time.\n"),
    ("design/rules.md", "- LUM-004: A book is lent once.\n"),
    ("services/lending/docs/rules.md", "- LUM-004: A book is lent once.\n"),
])  # fmt: skip
def test_a_rule_is_found_where_repositories_keep_them(path, text):
    repo = repository(**{path: text})
    [pack] = read(written(prompt="LUM-004."), repo=repo)
    assert not about(pack, "LUM-004")[1]
    assert "A book is lent once" in task(pack, repo=repo)


def test_docs_go_before_the_further_places():
    rules = repository(docs__rules__="", **{"docs/rules.md": "- LUM-004: A book is lent once.\n",
                       "specs/a/spec.md": "- LUM-004: A book is lent to one reader.\n"}).rules  # fmt: skip
    assert (rules["LUM-4"].path, rules["LUM-4"].also) == ("docs/rules.md", ())


def test_an_id_that_stands_in_the_repository_is_to_be_read_there():
    html = "<table>\n<tr><td>LUM-004</td><td>lent once</td></tr>\n</table>\n"
    repo = repository(**{"docs/rules.md": html, "docs/more.md": "As INV-050a says.\n"})
    [pack] = read(written(prompt="LUM-004, INV-050a."), repo=repo)
    said = task(pack, repo=repo).split("## What nothing here defines")[1]
    assert "tern/harbour names `LUM-004` at docs/rules.md:2" in said
    assert (
        "tern/harbour names `INV-050a` at docs/more.md:1" in said and "does not define" not in said
    )


# --- how the sentence uses a document -------------------------------------------------------------


@pytest.mark.parametrize("text, names", [
    ("Create the tables described in `docs/A.md`.", "A"),
    ("Write `a.py` as specified in `docs/A.md`.", "A"),
    ("Keep to `docs/A.md` in every line.", "A"),
    ("The new endpoint is specified in full in `docs/A.md`.", "A"),
    ("Add the table laid out in `docs/A.md`.", "A"),
    ("Source documents: `docs/A.md`, `docs/B.md`.", "A B"),
    ("Read `docs/A.md` and `docs/B.md`, then write `docs/C.md`.", "A B"),
    ("Implement the contract in `docs/A.md`.", "A"),
    ("Generate `docs/C.md` from `docs/A.md`.", "A"),
    ("Document the API in `docs/C.md`, in the form of `docs/A.md`.", "A"),
    ("Create `docs/C.md` with: purpose, limits (see docs/A.md), owners.", "A"),
    ("The choice is recorded in `docs/C.md`, as `docs/A.md` demands.", "A C"),
    ("Write tests for everything `docs/A.md` promises.", "A"),
    ("Do not edit `docs/A.md`.", "A"),
    ("**Read first:** `docs/A.md`, `docs/B.md`\n\n**Build:** `docs/C.md`, `a.py`", "A B"),
    ("**Files to read.**\n\n- `docs/A.md`\n- `docs/B.md` (section 4)\n\n**Files to create.**\n\n- `docs/C.md`", "A B"),
    ("Your inputs:\n1. docs/A.md\n2. docs/B.md\n\nYour outputs:\n1. docs/C.md", "A B"),
    ("1. Read `docs/A.md`.\n2. Create `a.py` as it says.\n3. Write `docs/C.md`.", "A"),
    ("Read `docs/A.md`. When done, update `docs/A.md`.", "A"),
    ("Write the runbook for the night shift into\n`docs/C.md`.", ""),
    ("Create:\n\n- `docs/C.md`\n- `a.py`", ""),
    ("Summarise the outcome in `docs/C.md`.", ""), ("Describe the tables in `docs/C.md`.", ""),
    ("Place a note for the night shift in `docs/C.md`.", ""), ("Provide `docs/C.md`.", ""),
    ("Ship the service with a `docs/C.md`.", ""), ("Log every choice in `docs/C.md`.", ""),
    ("Build the runbook.\n\n- `docs/C.md` has one section for each alarm.", "C"),
    ("Lay it out so:\n\n```text\ndocs/\n  C.md\na.py\n```", ""),
    ("| File | What |\n|---|---|\n| `docs/C.md` | new |", ""),
    ("Commit `a.py`, `docs/B.md` and `docs/C.md`.", ""),
    ("The endpoint answers with `berths.xlsx`, and takes `list.docx`.", ""),
])  # fmt: skip
def test_the_sentence_says_whether_a_document_is_leaned_on(text, names):
    for strict in (True, False):
        [pack] = read(written(prompt=f"INV-001.\n\n**Steps.** {text}"), strict=strict)
        said = [
            m.split("leans on ")[1].split(",")[0]
            for m in about(pack, "leans on")[0 if strict else 1]
        ]
        assert sorted(x.rsplit("/", 1)[-1].removesuffix(".md") for x in said) == names.split()


@pytest.mark.parametrize("files, missing", [
    ({"docs/00-overview.md": "# Harbour Master Plan\n\nAll of it.\n"}, False),
    ({"docs/HARBOUR_MASTER_PLAN.md": "x"}, False), ({"docs/master-plan-v2.md": "x"}, False),
    ({"docs/tern.md": "# Tern\n\nA harbour.\n"}, True), ({"docs/api/v2.md": "# API v2\n"}, True),
    ({"docs/harbour-master-plan-v1.md": "# Harbour Master Plan v1\n"}, True),  # another one
])  # fmt: skip
def test_a_document_by_its_title_is_the_one_that_bears_it(files, missing):
    repo = Repository("tern/harbour", files, files.__getitem__)
    [pack] = read(written(context="This pack follows the Harbour Master Plan v2."), repo=repo)
    assert bool(about(pack, "leans on Harbour Master Plan v2, and")[1]) == missing


@pytest.mark.parametrize("first, second", [
    ("See docs/MASTER.md.", "See MASTER.md, and `../docs/MASTER.md`."),
    ("This follows the Tern Master Plan v3.", "This follows the Tern Master Plan."),
    ("See `docs/TERN_MASTER_PLAN.md`.", "This follows the Tern Master Plan."),
])  # fmt: skip
def test_a_document_is_said_once_in_a_series_however_it_is_written(first, second):
    packs = read(written("03", context=first), written("04", context=second))
    assert [len(about(pack, "leans on")[1]) for pack in packs] == [1, 0]


def test_what_an_earlier_pack_writes_is_there():
    first, second = (
        written("03", prompt="Write `docs/C.md`."),
        written("04", prompt="Read `docs/C.md`."),
    )
    assert not [m for pack in read(first, second) for m in about(pack, "leans on")[1]]
    first, second = (
        written("03", prompt="Read `docs/C.md`."),
        written("04", prompt="Write `docs/C.md`."),
    )
    assert [len(about(pack, "leans on")[1]) for pack in read(first, second)] == [1, 0]


# --- what the table keeps ------------------------------------------------------------------------


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("line", [
    "<!-- make pack without STRICT=1. The repository defined: none of them -->",
    "<!-- make pack with STRICT=1. The repository defined: INV-007 -->",
])  # fmt: skip
def test_a_pack_that_ends_like_the_line_of_the_table_is_read_as_it_was_given(strict, line):
    for text in (written(), (ROOT_PACKS / "chained-1.md").read_text()):
        text = f"{text}\n{line}\n"
        pack = forms.read("p.md", text, strict)
        pack.defined = {"INV-001"}
        kept = runner.kept(text, pack)
        assert runner.given(kept) == (text, strict, {"INV-001"})
        assert runner.parsed({"path": "p.md", "name": "x", "text": kept}).strict == strict


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("head", ["", "invariants-in-scope: [INV-001]\n",
                                  "invariants-in-scope:\n  - INV-001 (no berth twice)\n"])  # fmt: skip
def test_a_rule_that_the_repository_had_and_lost_stops_the_prompt(strict, head):
    text = written(head=head, prompt="INV-001.")
    [pack] = read(text, strict=strict)
    again, empty = runner.parsed(row(text, pack)), Repository("t/h", {}, {}.__getitem__)
    known.bind(again, empty)
    with pytest.raises(release.Unresolved, match="^INV-001: nothing in"):
        release.rules(again.prompts[0], empty, [again], again)


def test_an_id_that_became_known_to_be_one_later_stops_nothing():
    """A name that nothing showed to be a rule at first is one when the repository has a rule
    of its kind: it was never defined, and the model is told so."""
    text = written(prompt="INV-001.\n\n**Notes.** Mind PAGE-12.")
    [pack] = read(text)
    assert not about(pack, "PAGE-12")[1]
    again, later = (
        runner.parsed(row(text, pack)),
        repository(**{"docs/v.md": "- PAGE-11: It closes.\n"}),
    )
    known.bind(again, later)
    assert [n for n, _ in release.rules(again.prompts[0], later, [again], again)] == [
        "INV-001 (docs/invariants.md:1)"
    ]
    assert "does not define `PAGE-12`" in known.told(again, again.prompts[0], [again], later)


# --- what the second reader of this row found -------------------------------------------------------


def nowhere(pack):
    return sorted({m.message.removeprefix("constraint ").split(" ")[0]
                   for m in (*pack.notes, *pack.problems) if "resolves to nothing" in m.message})  # fmt: skip


def missing(pack):
    return [m.message.split("leans on ")[1].split(", and tern/")[0]
            for m in (*pack.notes, *pack.problems) if "leans on " in m.message]  # fmt: skip


@pytest.mark.parametrize("text, ids", [
    ("INV-050, 051 and 052 hold.", "INV-050 INV-051 INV-052"),
    ("INT-004, PHI-002, MIT-03, CP-007, ES-011 and MD-012.",
     "CP-007 ES-011 INT-004 MD-012 MIT-03 PHI-002"),
    ("__INV-050__ and _INV-051_, __SEC-7__ holds.", "INV-050 INV-051 SEC-7"),
    ("INV-001.\n\n**Satisfies:** FR-12", "FR-12"), ("INV-001.\n\n**Traces to:** NFR-3, FR-12", "FR-12 NFR-3"),
    ("INV-001.\n\n**Covers:** FR-12", "FR-12"), ("INV-001.\n\n**Enforces:** SEC-7", "SEC-7"),
    ("INV-001.\n\n**Governed by:** SEC-7", "SEC-7"),
    ("TERN-12 (no berth is lent at noon).", "TERN-12"), ("INV-001. After TERN-03 and 04-A.", ""),
    ("INV-001.\n\n```text\nGUARDRAILS\nSEC-7: no dry berth\n```", "SEC-7"),
    # and what is none
    ("INV-001. Store the ISBN-13, never the ISBN-10; labels carry EAN-13, CODE-128 or GS1-128.", ""),
    ("INV-001. It runs on an ESP-32 in a box of IP-67, with CAT-6, by MIL-STD-461 and DO-178.", ""),
    ("INV-001. The receipt is PDF/A-3, the store SQL-92, an outage SEV-1, a token ERC-20.", ""),
    ("INV-001. ES-256, MIT-0, PHI-3, INT-8 and MD-5.", ""),
    ("INV-001.\n\n```json\n{\"sku\": \"SKU-00042\", \"berth\": \"BER-007\"}\n```", ""),
    ("INV-001.\n\n**Acceptance.**\n\n- AC-01: an empty list answers 200.", ""),
])  # fmt: skip
def test_what_is_an_id_and_what_a_product_or_a_norm(text, ids):
    [pack] = read(written(prompt=text))
    assert nowhere(pack) == ids.split()


def test_an_id_under_a_key_of_the_header_nobody_knows():
    for strict in (True, False):
        [pack] = read(written(head="guardrails: keep INV-099 in every prompt\n"), strict=strict)
        assert nowhere(pack) == ["INV-099"] and bool(about(pack, "INV-099")[0]) is strict
        assert "does not define `INV-099`" in task(pack)


def test_the_rules_of_the_shared_text_bind_every_prompt():
    chapter = "## Constraints for every prompt\n\n- TRN-004\n"
    for context in (chapter, "Every prompt keeps TRN-004."):
        [pack] = read(written(context=context, prompts=2))
        assert all("A line has two ends" in task(pack, at=n) for n in (0, 1))
    [pack] = read(written(context="Pack 01 wrote TRN-004 down."))
    assert "A line has two ends" not in task(pack)
    [pack] = read(written(head="invariants-in-scope:\n  - INV-050 (no boat waits)\n",
                          context="Every prompt keeps INV-050."))  # fmt: skip
    assert "no boat waits" in task(pack)


def test_the_rule_of_a_phase_binds_the_prompts_of_the_phase():
    text = ("# TERN — Swarm Pack 04: Berths\n\n## Phase 1 — Land\n\nEvery prompt keeps TRN-004.\n\n"
            "### Prompt 1 — Pier\n\n**Task.** Do it.\n\n## Phase 2 — Sea\n\n### Prompt 2 — Boat\n\n"
            "**Task.** Do it.\n")  # fmt: skip
    [pack] = read(text)
    assert [[c.name for c in p.constraints] for p in pack.prompts] == [["TRN-004"], []]


@pytest.mark.parametrize(
    "place", ["documentation/rules.md", "services/berths/README.md", "handbook/a.md"]
)
def test_an_id_that_stands_in_any_text_is_not_called_undefined(place):
    repo = repository(**{place: "# Rules\n\n- SEC-7: No berth is dry.\n"})
    [pack] = read(written(prompt="SEC-7."), repo=repo)
    said = task(pack, repo=repo)
    assert f"names `SEC-7` at {place}:3" in said and "does not define" not in said


@pytest.mark.parametrize("text", [
    "Write `docs/adr/0012-queue.md` (ADR-0012): compare two queues and decide for one.",
    "Propose three invariants for the berths, INV-050 to INV-052, and add them to docs/invariants.md.",
    "Introduce INV-050.", "Draft the decision ADR-0012.",
])  # fmt: skip
def test_a_prompt_that_is_to_write_the_rule_may_decide_it(text):
    """Which rule a prompt decides and which it only keeps no reader tells surely: the model is
    told a sentence that holds for both."""
    [pack] = read(written(prompt=f"INV-001.\n\n**Build.** {text}"))
    said = task(pack).split("## What nothing here defines")[1]
    assert re.search(r"Only where that text asks you to decide (?:it|one of them) or to "
                     r"write (?:it|one of them) down, do so\.", said)  # fmt: skip


@pytest.mark.parametrize("text", [
    "Write `a.py` and keep to INV-050.", "Create the table per INV-050.", "Do not write INV-050.",
    "Add a test that INV-050 holds for.",
])  # fmt: skip
def test_a_prompt_that_only_names_the_rule_may_not(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Build.** {text}"))
    assert "do not make up what it means" in task(pack)


@pytest.mark.parametrize("said, state", [
    ("see docs/PLAN.md", True), ("activated in this pack", True), ("partially enforced", True),
    ("first enforced in pack 03", True), ("full text in the registry", True), ("must hold", True),
    ("re-affirmed", True), ("non-negotiable", True), ("confirmed in pack 02", True), ("blocking", True),
    ("stays green", True), ("IDs are unchanged", False), ("Global registry", False),
    ("the registry is global", False), ("no boat waits", False), ("open standards", False),
])  # fmt: skip
def test_a_state_is_no_meaning(said, state):
    assert bool(known.meaning(said)) is not state
    [pack] = read(written(head=f"invariants-in-scope:\n  - INV-050 ({said})\n", prompt="INV-050."))
    assert ("names `INV-050` without a word" in task(pack)) is state


def test_the_packs_own_words_go_before_those_of_an_earlier_one():
    first = written("03", head="invariants-in-scope:\n  - INV-050 (a berth is numbered)\n")
    head = "invariants-in-scope:\n  - INV-050 (no boat waits at night)\n"
    packs = read(first, written("04", head, prompt="INV-050."))
    assert (
        "“no boat waits at night” here and “a berth is numbered”"
        in about(packs[1], "INV-050")[1][0]
    )
    said = task(packs[1], packs)
    assert "no boat waits at night" in said and "a berth is numbered" not in said
    packs = read(first, written("04", head.replace("no boat waits at night", "berths are numbered"),
                                prompt="INV-050."))  # fmt: skip
    assert about(packs[1], "INV-050") == ([], [])
    packs = read(first, written("04", head.replace("no boat waits at night", "carried over"),
                                prompt="INV-050."))  # fmt: skip
    assert "a berth is numbered" in task(packs[1], packs)


@pytest.mark.parametrize(
    "text", ["As D-107 says, a berth is a number.", "SEC-7 wants the log signed."]
)
def test_a_rule_named_in_a_sentence_that_has_gone_stops_the_prompt(text):
    repo = repository(
        **{"docs/decisions.md": "- D-107: Berths are numbers.\n- SEC-7: Logs are signed.\n"}
    )
    stored = written(prompt=f"INV-001. {text}")
    [pack] = read(stored, repo=repo)
    again = runner.parsed({"path": "p.md", "name": pack.name, "text": runner.kept(stored, pack)})
    with pytest.raises(release.Unresolved, match="defines it any more"):
        task(again)


@pytest.mark.parametrize("head, context, prompt", [
    ("", "Every prompt keeps TRN-004.", "INV-001."),  # named in the shared text alone
    ("adrs-introduced:\n  - ADR-0001: Berths are numbered\n", "", "ADR-0001."),
    ("adrs-introduced: [ADR-0001]\n", "", "ADR-0001."),
])  # fmt: skip
def test_a_rule_that_has_gone_stops_the_prompt_wherever_it_was_named(head, context, prompt):
    stored = written(head=head, context=context, prompt=prompt)
    [pack] = read(stored)
    again = runner.parsed({"path": "p.md", "name": pack.name, "text": runner.kept(stored, pack)})
    assert task(again)
    files = {"docs/invariants.md": "- INV-001: No berth is given twice.\n"}
    with pytest.raises(release.Unresolved, match="defines it any more"):
        task(again, repo=Repository("tern/harbour", files, files.__getitem__))


def test_of_two_specs_the_one_that_is_named_binds():
    repo = repository(**{"specs/001-login/spec.md": "# Login\n\n- **FR-001**: A skipper signs in.\n",
                         "specs/002-berths/spec.md": "# Berths\n\n- **FR-001**: A berth is free or not.\n"})  # fmt: skip
    [pack] = read(written(prompt="FR-001 of `specs/002-berths/spec.md`."), repo=repo)
    said = task(pack, repo=repo)
    assert "A berth is free or not" in said and "signs in" not in said
    [pack] = read(written(prompt="FR-001."), repo=repo)
    assert "also defined, otherwise, at" in task(pack, repo=repo)


def test_a_further_place_changes_nothing_that_was_bound():
    """A text in design/ does not decide against the registry, and test data defines nothing."""
    files = {
        "docs/invariants.md": "# Invariants\n\n- INV-1: Locks\n",
        "design/night.md": "- INV-1: The locks of the pier are shut at night by hand.\n",
    }
    rule = Repository("a/b", files, files.__getitem__).rules["INV-1"]
    assert (rule.path, rule.also) == ("docs/invariants.md", ())
    files = {"spec/fixtures.yaml": "- id: ORD-1\n  name: a boat\n", "specs/quadrants/a.yaml": "ADR-5: [\n",
             "docs/a.md": "- ADR-5: Boats float on water.\n"}  # fmt: skip
    rules = Repository("a/b", files, files.__getitem__).rules
    assert set(rules) == {"ADR-5"} and not rules["ADR-5"].also


@pytest.mark.parametrize("text, names", [
    ("Create the tables from section 4 of `docs/A.md`.", "A"),
    ("Add the fields listed in chapter 3 of `docs/A.md`.", "A"),
    ("Write the handler the way `docs/A.md` describes it.", "A"),
    ("Name every field as `docs/A.md` has it.", "A"), ("Summarise `docs/A.md` on the start page.", "A"),
    ("Translate `docs/A.md` into German.", "A"), ("Copy `docs/A.md` to `docs/B.md` and fill it in.", "A"),
    ("Build on `docs/A.md`.", "A"), ("Render `docs/A.md` as the help page.", "A"),
    ("Write the tests which `docs/A.md` lists.", "A"), ("Generate the client out of `docs/A.md`.", "A"),
    ("Create the tables of `docs/A.md`.", "A"), ("Add the alarms that stand in `docs/A.md`.", "A"),
    ("Deliver what was promised in `docs/A.md`.", "A"), ("Build the page to the letter of `docs/A.md`.", "A"),
    ("Write a first draft of `docs/A.md`.", ""), ("Write a guide on berths (`docs/A.md`).", ""),
    ("`docs/A.md` must describe the night shift.", ""), ("The outcome lands in `docs/A.md`.", ""),
    ("Use `docs/A.md` to record every choice.", ""), ("Finish with a short guide in `docs/A.md`.", ""),
    ("The service comes with a README.md.", ""), ("An entry in `CHANGELOG.md`.", ""),
    ("A name such as `A.md` is allowed for an upload.", ""), ("The command reads `A.md` and prints HTML.", ""),
    ("One test makes `tmp/A.md` and reads it again.", ""), ("The user uploads `invoice.pdf`.", ""),
    ("Use this structure:\n\n```text\ndocs/\n  A.md\n```", ""),
    ("**Acceptance.**\n\n- [ ] `docs/A.md` passes markdownlint.", ""),
])  # fmt: skip
def test_more_sentences_and_whether_they_lean_on_a_document(text, names):
    [pack] = read(written(prompt=f"INV-001.\n\n**Task.** {text}"))
    assert [Path(n).stem for n in missing(pack)] == names.split()


@pytest.mark.parametrize("text, names", [
    ("Read the Pier Master Plan first.", ["Pier Master Plan"]), ("See the Pier Handbook.", ["Pier Handbook"]),
    ("**Source:** Pier Master Plan v3, chapter 4.", ["Pier Master Plan v3"]),
    ("The Pier Working Contract binds every prompt.", ["Pier Working Contract"]),
    ("Inherits the Pier Working Contract in full.", ["Pier Working Contract"]),
    ("Per the Pier Style Standards, names are short.", ["Pier Style Standards"]),
    ("Read `docs/glossary.txt` for the words.", ["docs/glossary.txt"]), ("See `requirements.txt`.", []),
    ("The service follows Clean Architecture.", []),
    ("It is traced by the OpenTelemetry Specification.", []),
    ("Commits follow the Conventional Commits Specification.", []),
    ("Schemas are valid by the JSON Schema Specification.", []),
])  # fmt: skip
def test_documents_that_have_a_name_of_their_own(text, names):
    [pack] = read(written(context=text))
    assert missing(pack) == names


def test_a_document_of_one_name_in_two_places():
    spec = {"specs/001-login/spec.md": "# Login\n\nA skipper signs in.\n"}
    [pack] = read(written(context="This pack is based on the Berth Spec."), repo=repository(**spec))
    assert missing(pack) == ["Berth Spec"]
    [pack] = read(written(prompt="INV-001. Read `docs/old/README.md`. Then write `README.md`."))
    assert missing(pack) == ["docs/old/README.md"]
    spaced = repository(**{"docs/Berth Plan.md": "# Berths\n"})
    [pack] = read(written(context="Read [the plan](docs/Berth%20Plan.md)."), repo=spaced)
    assert missing(pack) == []


def test_the_order_of_the_prompts_says_who_has_a_document():
    text = written(prompts=2).replace(
        "**Constraints", "Read `docs/C.md` first.\n\n**Constraints", 1
    )
    text = text.replace("Write `berths/list1.py`.", "Write `docs/C.md`.")
    [pack] = read(text)
    assert (
        "docs/C.md, and tern/harbour does not hold it: a later prompt of the pack writes it"
        in str(pack.notes[0].message)
    )
    assert "does not hold `docs/C.md`" in task(pack) and "docs/C.md" not in known.told(
        pack, pack.prompts[1], [pack], repository()
    )
    text = written(prompts=2).replace("Write `berths/list0.py`.", "Write `docs/C.md`.").replace(
        "Write `berths/list1.py`.", "Read `docs/C.md`.")  # fmt: skip
    [pack] = read(text)
    assert missing(pack) == []


def test_a_prompt_in_a_block_leans_on_what_it_names():
    text = ("# Tern — Claude Code Prompt Pack\n\n## PROMPT 1 — Berths\n\nWhy: the pier.\n\n```text\nYou are building "
            "the list of the berths. Follow docs/MASTER.md, section 4, to the letter.\n\n1. Write berths/list.py.\n"
            "{}```\n\n## PROMPT 2 — Boats\n\n```text\nWrite boats/list.py.\n```\n")  # fmt: skip
    for more in ("", "OUTPUTS\n- docs/night.md\n"):
        [pack] = read(text.format(more))
        assert missing(pack) == ["docs/MASTER.md"]
        assert "does not hold `docs/MASTER.md`" in task(pack) and not known.told(
            pack, pack.prompts[1], [pack], repository())  # fmt: skip


def test_only_what_the_header_leans_on_is_missing():
    [pack] = read(written(head="sources:\n  - docs/A.md\n"))
    assert missing(pack) == ["docs/A.md"]
    [pack] = read(written(head="deliverables:\n  - docs/night.md\n  - berths/list0.py\n"))
    assert missing(pack) == []


def test_a_pattern_and_the_packs_own_title_are_no_documents():
    text = written(
        context="See `docs/adr/NNNN-<title>.md`, docs/adr/NNNN-title.md. Read the Berth Master Plan."
    )
    [pack] = read(
        text.replace("TERN — Swarm Pack 04: Berths", "TERN — Swarm Pack 04: Berth Master Plan")
    )
    assert missing(pack) == []


def test_a_link_in_the_repository_is_there(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Agents\n")
    (tmp_path / "CLAUDE.md").symlink_to("AGENTS.md")
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "a"],
    ):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    tar = subprocess.run(["git", "-C", str(tmp_path), "archive", "--format=tar", "--prefix=@repo/", "HEAD"],
                         check=True, capture_output=True).stdout  # fmt: skip
    _, members = registry.unpacked(io.BytesIO(tar), "@repo/")
    for repo in (Repository.at(str(tmp_path)), Repository.archived(members, "a/b")):
        assert documents.holds(repo, "CLAUDE.md") and repo.paths == ["AGENTS.md"] and not repo.rules


@pytest.mark.parametrize("names", [
    "\n".join(f"docs/{chr(97 + i)}.md" for i in range(20)), " ".join(f"docs/a{i}.md" for i in range(30)),
    " and ".join(f"docs/a{i}.md" for i in range(30)), "aB3+" * 2400,
])  # fmt: skip
def test_no_list_of_names_takes_long(names):
    pack = forms.read("p.md", written(prompt=f"Read {names} and then docs/z.md."), False)
    began = time.process_time()
    documents.leaned_on(pack)
    known.bind(pack, repository())
    assert time.process_time() - began < 2


def test_a_long_pack_with_many_names_is_read_in_a_moment():
    lines = "\n".join(
        f"- Read `docs/part{i % 50}/chapter-{i:05d}.md`; SEC-{i} holds there." for i in range(3000)
    )
    pack = forms.read("p.md", written(prompt=lines, prompts=2), False)
    began = time.process_time()
    program.check([pack], repository(), every=True)
    known.told(pack, pack.prompts[0], [pack], repository())
    assert time.process_time() - began < 10


def test_strict_is_one_and_nothing_else(monkeypatch):
    for value, strict in (("1", True), ("0", False), ("", False), ("no", False)):
        monkeypatch.setenv("STRICT", value)
        assert check.is_strict() is strict


# --- an ID is one by its shape, a document by what the sentence does with it -------------------


@pytest.mark.parametrize("where", ["INV-001. ", "INV-001.\n\n**Notes.** "])
@pytest.mark.parametrize("text, ids", [
    ("Berths are numbered (BRT-7).", "BRT-7"), ("Careful: BRT-7!", "BRT-7"),
    ("The fee follows LOY-3. It is never below zero (LOY-4). Read the ledger.", "LOY-3 LOY-4"),
    ("This closes BRT-7 and BRT-8.", "BRT-7 BRT-8"), ("Do not break BRT-7.", "BRT-7"),
    ("No berth is dark (BRT-3); no rope is wet (BRT-4), ever.", "BRT-3 BRT-4"),
    ("SEC\u2011API\u20119 and INV\u2011050 hold.", "INV-050 SEC-API-9"),
    ("INV-050\u2013053 hold.", "INV-050 INV-051 INV-052 INV-053"),
    ("INV-050-052 hold.", "INV-050 INV-051 INV-052"),
    # norms, products, places in a plan, samples of data
    ("It follows HIPAA-164, E-164, NMEA-2000 and RHEL-9; the box has an RTX-4090.", ""),
    ("Use GLM-4.6 or LLAMA-3 on CUDA-12, and after TERN-03 go on.", ""),
    ("Errors are `ERR-001` (no seat) and `ERR-002` (no sailing).", ""),
    ("A reason has a code such as `CXL-01` (weather) or `CXL-02` (crew).", ""),
    ("Flight LH-454 is an example.", ""), ("The ticket number is KFT-000123.", ""),
])  # fmt: skip
def test_a_name_in_the_shape_of_an_id_is_one(where, text, ids):
    [pack] = read(written(prompt=where + text))
    assert nowhere(pack) == ids.split()
    assert all(f"`{i}`" in task(pack).split("## What nothing here defines")[1] for i in ids.split())


@pytest.mark.parametrize("entry", [
    "SQL-004", "DB-101", "TLS-002", "CODE-003", "TASK-004", "PR-004", "EN-003", "IP-12", "MD-12",
    "INT-12", "PAGE-2", "RELEASE-3", "AC-3", "DEL-2", "EU-4", "R-3",
])  # fmt: skip
def test_an_entry_among_the_constraints_is_one_whatever_its_letters_mean(entry):
    for line in (f"\n\n- {entry}: no berth is dark\n- INV-001", f"INV-001; {entry}; INV-002.",
                 f"INV-001 (no berth is lent twice), {entry}."):  # fmt: skip
        [pack] = read(written(prompt=line))
        assert entry in nowhere(pack), line


def test_an_id_of_a_kind_the_repository_has_is_one():
    repo = repository(**{"docs/sql.md": "- SQL-001: Bound values.\n- SQL-002: One statement.\n"})
    [pack] = read(written(prompt="INV-001. Every query keeps SQL-009."), repo=repo)
    assert nowhere(pack) == ["SQL-009"]


def test_the_invariants_a_header_inherits_are_in_scope():
    head = "inherits-invariants: INV-050–INV-052\n"
    [pack] = read(written(head=head, prompt="INV-051."))
    assert not nowhere(pack) and "names `INV-051` without a word" in task(pack)


@pytest.mark.parametrize("text", [
    "Add a rate limit to each route (BRT-050).", "Create the `berths` table (BRT-050).",
    "Write one outbox row for each change (BRT-050).", "Record every refusal (BRT-050) and go on.",
    "New tables have a tenant (BRT-050).", "Add a check that BRT-050 is kept.",
    "Introduce a lock so that no berth is given twice (BRT-050).", "Assign the berth once (BRT-050).",
    "Create the endpoint and enforce BRT-050.", "Add nothing beyond BRT-050.",
    "- BRT-050: add no column without a default",
])  # fmt: skip
def test_the_model_is_never_told_to_write_a_rule_it_only_has_to_keep(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    said = task(pack).split("## What nothing here defines")[1]
    assert "does not define `BRT-050`" in said and "do not make up what it means" in said


@pytest.mark.parametrize("text", [
    "Read `docs/A.md` first. Then create `a.py` with the constants in `docs/A.md`.",
    "Create `a.py` with the limits in `docs/A.md`.", "Write one decoder for each frame in `docs/A.md`.",
    "Create the `sailings` table (`docs/A.md`, section 4).", "Add a test for each rule in `docs/A.md`.",
    "Set the limits to the values in `docs/A.md`.", "Add the alarms in `docs/A.md` to `ops/a.yaml`.",
    "The screens look like the sketch in `docs/A.md`.", "The team has written docs/A.md, and it holds.",
    "**Read first:** `docs/A.md`\n\n**Build:** `a.py`, and `docs/A.md` gets a chapter on tokens",
    "`docs/A.md` should list the piers already; take them from there.",
])  # fmt: skip
def test_a_document_that_something_is_made_from_is_leaned_on(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert missing(pack) == ["docs/A.md"]
    said = task(pack).split("## What nothing here defines")[1]
    assert "does not hold `docs/A.md`" in said and "do not make up what this says" in said
    # and a later pack of the series does not count on it
    _, later = read(
        written("04", prompt=f"INV-001. {text}"), written("05", prompt="Read docs/A.md.")
    )
    assert "docs/A.md" in task(later, [_, later])


@pytest.mark.parametrize("text", [
    "Your deliverable is `docs/A.md`.", "Start `docs/A.md` with the list of berths.",
    "The result is a file `docs/A.md` with three chapters.", "What you found goes into `docs/A.md`.",
    "The texts come from `docs/A.md` (create it, German).", "We need a `docs/A.md` for the crew.",
    "Document the format. File: `docs/A.md`.", "One page, `docs/A.md`, for the crew.",
    "Write `a.py`, test it, and describe it in `docs/A.md`.",
    "Files when you are done:\n\n```\ndocs/A.md\na.py\n```\n\nThen link `docs/A.md` from the README.",
    "**Done when:** `pytest x` passes; `docs/A.md` explains the weights.",
])  # fmt: skip
def test_a_document_the_prompt_writes_is_not_missed(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert not missing(pack) and "docs/A.md" not in task(pack).partition("## What nothing")[2]


@pytest.mark.parametrize("text, titles", [
    ("Source of truth: **Kelp Telemetry PRD v4**.", ["Kelp Telemetry PRD v4"]),
    ("This pack builds on the Kelp Telemetry PRD v4.", ["Kelp Telemetry PRD v4"]),
    ("Keep to the Crew App Product Spec and the Kelp Design Handbook.",
     ["Crew App Product Spec", "Kelp Design Handbook"]),
    ("Read first:\n\n- the Kelp Telemetry PRD\n- the code", ["Kelp Telemetry PRD"]),
    ("| Source | Kelp Telemetry PRD v4 |", ["Kelp Telemetry PRD v4"]),
    ("You will write the Kelp Telemetry PRD in Pack 9.", []), ("We do not need a Kelp PRD.", []),
    ("Customers on the Free Plan see ads; the price is in the Price Book.", []),
    ("Take the tax from the Smart Contract and the seat from the Seating Plan.", []),
    ("Sign as in the JSON Web Token Specification, by the MQTT Specification.", []),
])  # fmt: skip
def test_a_document_by_its_title(text, titles):
    assert missing(read(written(context=text))[0]) == titles


# --- what the third reader of this row found ---------------------------------------------------


@pytest.mark.parametrize("entry", [
    "INV-050 (active): no boat waits", "INV-050 [new] — no boat waits", "no boat waits (INV-050)",
    "INV-050 | no boat waits", "INV-050 = no boat waits", "\"[INV-050] no boat waits\"",
    "INV-050 (proposed) — no boat waits", "INV-050: no boat waits",
])  # fmt: skip
def test_what_the_header_says_of_an_id_reaches_the_model(entry):
    [pack] = read(written(head=f"invariants-in-scope:\n  - {entry}\n", prompt="INV-050."))
    assert nowhere(pack) == [] and "no boat waits (so says the header" in task(pack)


def test_what_the_header_says_below_an_id_reaches_the_model():
    for key in ("title", "statement", "text", "rule", "description"):
        head = f"invariants-in-scope:\n  INV-050:\n    {key}: no boat waits\n    status: active\n"
        [pack] = read(written(head=head, prompt="INV-050."))
        assert "no boat waits" in task(pack)


@pytest.mark.parametrize("text, ids", [
    ("SEC-7, 8 and 9 hold.", "SEC-7 SEC-8 SEC-9"), ("SEC-7/8 hold.", "SEC-7 SEC-8"),
    ("INV-5–8 hold.", "INV-5 INV-6 INV-7 INV-8"), ("See SEC_7.", "SEC-7"), ("Mind inv-077.", "INV-077"),
    ("SEC-7, 8 berths and 9 boats.", "SEC-7"), ("D-12 chose NATS.", "D-12"),
    ("Set the status as ORD-5 wants it.", "ORD-5"), ("Like LOY-3, this rule holds.", "LOY-3"),
    ("**Constraints.** GDPR-001 (gone after a month), COM-3, PCI-002.", "COM-3 GDPR-001 PCI-002"),
    ("**Constraints.** CVE-2024-0012 is fixed, as ISO-8601 wants.", ""),
    ("Coordinates are in WGS-84, payments by PSD-2, a week before (T-7).", ""),
    ("The sample order is ORD-5.", ""), ("The voucher WELCOME-10 is spent.", ""),
])  # fmt: skip
def test_which_names_are_ids_however_they_are_written(text, ids):
    [pack] = read(written(prompt=f"INV-001.\n\n{text}"))
    assert nowhere(pack) == ids.split()


@pytest.mark.parametrize("text", [
    "- ADR 12: Boats wait in a queue.", "- SEC_7: No berth is dry.", "- LUM-3 to LUM-5: Lent once.",
])  # fmt: skip
def test_an_entry_in_another_spelling_is_pointed_to(text):
    name = {"A": "ADR-12", "S": "SEC-7", "L": "LUM-4"}[text[2]]
    repo = repository(**{"docs/r.md": f"# R\n\n{text}\n"})
    [pack] = read(written(prompt=f"{name}."), repo=repo)
    said = task(pack, repo=repo)
    assert f"names `{name}` at docs/r.md:3" in said and "does not define" not in said
    repo = repository(**{"governance/rules.yaml": "rules:\n  - key: SEC-7 is here\n"})
    [pack] = read(written(prompt="SEC-7."), repo=repo)
    assert "names `SEC-7` at governance/rules.yaml:2" in task(pack, repo=repo)


@pytest.mark.parametrize("text", [
    "Write `a.py`. `docs/A.md` describes the format.", "Write `a.py`; `docs/A.md` has the order.",
    "- Write `a.py`\n- `docs/A.md` has the limits", "Update `a.css` with the colours in `docs/A.md`.",
    "Extend the importer to cover `docs/A.md`.", "Update `docs/A.md`.", "Keep the promises in `docs/A.md`.",
    "Set the headers in docs/A.md on every answer.", "Write the service to `docs/A.md`.",
    "Add `docs/A.md` terms as tooltips.", "Never write to `docs/A.md`.", "Look at it with `less docs/A.md`.",
    "**Acceptance.** The totals equal the table in `docs/A.md`.", "Read @docs/A.md first.",
    "**Done when:** the cases in `docs/A.md` pass.", "**You must NOT.**\n\n- edit `docs/A.md`",
])  # fmt: skip
def test_what_only_leans_on_a_document_is_not_taken_for_writing_it(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert missing(pack) == ["docs/A.md"] and documents.written(pack) == []
    assert "does not hold `docs/A.md`" in task(pack)


@pytest.mark.parametrize("text", [
    "Turn your notes into `docs/A.md`.", "Mention the flag in `docs/A.md`.", "Hand in `docs/A.md`.",
    "Every command is described in `docs/A.md`, which you write.", "Sum up the week in `docs/A.md`.",
    "Files you touch: `a.py`, `docs/A.md`.", "Also a short `docs/A.md` on the three commands.",
])  # fmt: skip
def test_what_writes_a_document_in_other_words(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert missing(pack) == [] and documents.written(pack) == ["docs/A.md"]


@pytest.mark.parametrize("text, names", [
    ("Read the Tern Style Guide first.", ["Tern Style Guide"]),
    ("Prices are cut as the Tern Fare Policy says.", ["Tern Fare Policy"]),
    ("The Tern Threat Model governs every prompt.", ["Tern Threat Model"]),
    ("It inherits the Standing Contract of the Tern Master Document.", ["Tern Master Document"]),
    ("Read the Google Style Guide, and pay from the Travel Book.", []),
])  # fmt: skip
def test_more_documents_by_their_titles(text, names):
    [pack] = read(written(context=text))
    assert missing(pack) == names


def test_of_two_earlier_headers_the_later_one_is_what_the_model_gets():
    packs = read(
        *[
            written(f"0{n}", f"invariants-in-scope:\n  - INV-050 ({said})\n", prompt="INV-050.")
            for n, said in ((3, "a berth is numbered"), (4, "no boat waits at night"), (5, "kept"))
        ]
    )
    said = task(packs[2], packs)
    assert "no boat waits at night" in said and "a berth is numbered" not in said


def test_packs_without_a_product_say_that_they_are_no_series():
    first, second = ("---\npack: {n}\ninvariants-in-scope: [INV-050 (a b c)]\n---\n\n# Berths\n\n"
                     "## Prompt 0{n}-A — One\n\n**Task.** INV-050 holds.\n".replace("{n}", n)
                     for n in "34")  # fmt: skip
    packs = read(first, second.replace("invariants-in-scope: [INV-050 (a b c)]\n", ""))
    assert [len(about(pack, "no product is named")[1]) for pack in packs] == [1, 1]
    assert nowhere(packs[1]) == ["INV-050"]


def test_thousands_of_ids_and_documents_are_read_in_seconds():
    rows = "\n".join(f"| {i} | `docs/a{i}.md` | LOY-{i} |" for i in range(1500))
    begun = time.process_time()
    [pack] = read(written(prompt=f"INV-001.\n\n{rows}"))
    assert len(missing(pack)) == 1500 and time.process_time() - begun < 20


# --- what the fourth reader of this row found ------------------------------------------------


@pytest.mark.parametrize("text", [
    "Read before you start: docs/A.md", "Before you start:\n\n- docs/A.md", "Begin with docs/A.md.",
    "Start with docs/A.md, then write `a.py`.", "Open docs/A.md and follow it.",
    "**Files to change**\n\n- docs/A.md", "**Files to modify:** `docs/A.md`", "**Relevant files**\n\n- docs/A.md",
    "**Key files**\n\n- `docs/A.md` — names", "Look at these files:\n\n- docs/A.md",
    "**Files:** docs/A.md (read), a.py (create)", "Read the new spec (docs/A.md).",
    "Follow the new guide docs/A.md.", "See docs/A.md for the decisions behind this.",
    "docs/A.md has a section on retries; follow it.", "If docs/A.md exists, follow it.",
    "Use docs/A.md to keep the names the same.", "All decisions so far are recorded in docs/A.md.",
    "Our conventions are written down in docs/A.md; keep to them.",
    "Create a component for every entry in docs/A.md.", "Write the SQL for the report in docs/A.md.",
    "Explain in the PR how the change relates to docs/A.md.", "Add a section on retries to docs/A.md.",
    "**Acceptance.**\n\n- docs/A.md is unchanged", "**Acceptance.**\n\n- docs/A.md is followed",
    "**Acceptance.**\n\n- docs/A.md and the code agree", "Write the reducer according to docs/A.md.",
    "**Acceptance.**\n\n- The error texts are as listed in docs/A.md", "Put a link to it into docs/A.md.",
])  # fmt: skip
def test_what_reads_a_document_or_changes_it_leans_on_it(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert missing(pack) == ["docs/A.md"] and documents.written(pack) == []


@pytest.mark.parametrize("text", [
    "**Deliverables:** `a.py`, a guide at docs/A.md.", "**Deliverables**\n\n- a guide at docs/A.md",
    "**Done when** docs/A.md lists every event.", "Write the threat model to docs/A.md.",
    "**Files to create**\n\n- docs/A.md", "**Files you may create or modify.**\n\n- docs/A.md",
    "Start docs/A.md with a list of the ports.", "Open a new document docs/A.md and note them there.",
    "Ship a runbook: docs/A.md.", "**Acceptance.**\n\n- docs/A.md is there", "Use docs/A.md to record it.",
])  # fmt: skip
def test_what_brings_a_document_is_no_note(text):
    [pack] = read(written(prompt=f"INV-001.\n\n**Steps.**\n\n{text}"))
    assert missing(pack) == [] and documents.written(pack) == ["docs/A.md"]


def test_a_new_document_that_is_read_is_missed_in_the_whole_series():
    packs = [written(f"0{n}", prompt="INV-001.", context=text) for n, text in (
        (3, "Read the new spec (docs/SPEC.md)."), (4, "Read docs/SPEC.md."))]  # fmt: skip
    assert [missing(pack) for pack in read(*packs)] == [["docs/SPEC.md"], []]
    assert all("does not hold `docs/SPEC.md`" in task(p, read(*packs)) for p in read(*packs))
    assert all(about(p, "docs/SPEC.md")[0] for p in read(packs[0], strict=True))


PLAN = """# TERN — Development Plan

Product: tern

## 1. Vision

Everybody finds a berth.

## 3. Invariants

| ID | Rule |
|---|---|
| INV-060 | Every list is paged |
| INV-061 | see INV-060 |

## 4. Prompts

### Prompt 1 — Paging

Write `a.py`. Invariants: INV-060, INV-061.

### Prompt 2 — Pages

Write `b.py`.

## 5. Risks

- R-1: the tide comes early and nobody looks
"""


def test_what_a_plan_says_of_its_own_rules_is_known_and_told():
    [pack] = read(PLAN)
    assert len(pack.prompts) == 2 and nowhere(pack) == ["INV-061"]
    said = task(pack)
    assert "Every list is paged (so says the pack" in said and "see INV-060 (so" not in said
    assert "does not define `INV-061`" in said and "INV-060" not in task(pack, at=1)
    known.bind(pack, repository())
    assert "(the pack’s own text, line 13)" in "\n".join(check.report(pack, repository()))
    [pack] = read(PLAN.replace("## 1. Vision\n\nEverybody finds a berth.\n\n", ""))
    assert task(pack).count("Every list is paged") == 1  # the table is in the task itself


def test_a_rule_of_a_plan_reaches_the_later_packs_of_its_series():
    later = written("05", prompt="INV-060.")
    first = PLAN.replace("Product: tern", "```yaml\npack: 04\nproduct: tern\n```")
    packs = read(first, later)
    assert nowhere(packs[1]) == [] and "Every list is paged" in task(packs[1], packs)
    assert nowhere(read(later)[0]) == ["INV-060"]


@pytest.mark.parametrize("entry, says", [
    ("INV-050 no boat waits", "no boat waits"), ("INV-050 a boat has one owner", "a boat has one owner"),
    ("INV-050 introduced here", ""), ("INV-050 active since pack 3", ""), ("INV-050 and INV-051", ""),
])  # fmt: skip
def test_the_words_of_an_entry_without_a_mark_between(entry, says):
    [pack] = read(written(head=f"invariants-in-scope:\n  - {entry}\n", prompt="INV-050."))
    assert known.meaning(pack.scope["INV-050"][0]) == says
    assert ("without a word of what it means" in task(pack)) is not says


@pytest.mark.parametrize("key, missed", [
    ("files-to-read", True), ("paths-to-read", True), ("context-files", True), ("files-touched", False),
])  # fmt: skip
def test_a_key_of_the_header_says_whether_a_document_is_read(key, missed):
    [pack] = read(written(head=f"{key}:\n  - docs/A.md\n"))
    assert missing(pack) == (["docs/A.md"] if missed else [])


def test_an_id_with_a_capital_behind_its_number():
    [pack] = read(written(prompt="INV-090A and SEC-4B."))
    assert nowhere(pack) == ["INV-090A", "SEC-4B"]
