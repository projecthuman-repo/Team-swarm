# ruff: noqa: E501 - the packs and the texts are read across
"""Lane B, row B10: IDs and documents a pack leans on (agent/packs/known.py).

An ID is known by the repository, by the header of its pack or by an earlier pack of the
series; known nowhere it is a note, and the model is told. STRICT=1 refuses it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent.packs import check, documents, forms, known, program, release, runner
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
    ("The choice is recorded in `docs/C.md`, as `docs/A.md` demands.", "A"),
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
    ("Build the runbook.\n\n- `docs/C.md` has one section for each alarm.", ""),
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
    text = written(prompt="INV-001.\n\n**Notes.** Mind VLV-12.")
    [pack] = read(text)
    assert not about(pack, "VLV-12")[1]
    again, later = (
        runner.parsed(row(text, pack)),
        repository(**{"docs/v.md": "- VLV-11: It closes.\n"}),
    )
    known.bind(again, later)
    assert [n for n, _ in release.rules(again.prompts[0], later, [again], again)] == [
        "INV-001 (docs/invariants.md:1)"
    ]
    assert "does not define `VLV-12`" in known.told(again, again.prompts[0], [again], later)
