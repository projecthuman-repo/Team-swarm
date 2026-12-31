"""The header of a pack as people have written it (lane B, second round, row B9): nested or flat,
below the title or under a heading of its own, valid YAML or not, it gives the same facts."""

import time
from pathlib import Path

import pytest

from agent.packs import check, forms, program

PACKS = Path(__file__).parent / "fixtures/packs/written"
ONE = "\n\n## Prompt 04-A — One\n\n### Objective\nDo it."
BODY = ONE + ONE.replace("A — One", "B — Two") + "\n"
NESTED = """pack:
  number: "04"
  title: "Night boats"
  repo: "tern"
  depends-on: ["02", "03"]
  repo-paths-touched:
    - "services/night/"
    - "docs/adr/"
  invariants-in-scope:
    - "TRN-004"   # a berth holds one boat at a time
    - "TRN-009"
  adrs-introduced:
    - "0007"
  gates-introduced: ["night-check"]
  gate-stack-at-close: [lint, unit, night-check]
"""
FLAT = """pack: 04
title: Night boats
repo: tern
depends-on: [02, 03]
repo-paths-touched:
  - services/night/ (new)
  - docs/adr/ — one file
invariants-in-scope:
  - TRN-004 (a berth holds one boat at a time) — introduced here, active
  - TRN-009 — from Pack 02, active
adrs-delivered:
  - ADR-0007 (night boats are boats)
gates-introduced:
  - night-check
gate-stack-at-close (3): lint, unit, night-check
prompts: 2 (P04-A..P04-B), one prompt = one PR
"""
COMMAS = """pack: "04"
title: 'Night boats'
repository: tern
depends_on: 02, 03
paths: services/night/, docs/adr/
invariants: TRN-004, TRN-009
adrs: 0007
gates_introduced: night-check
gates: lint, unit, night-check
"""
WORDS = """Pack: Pack 04
Title: Night boats
Target repository: https://github.com/harbour/tern.git
Depends on: Pack 02, Pack 03
Repo paths touched:
  - `services/night/`
  - `docs/adr/`
Invariants in scope:
  - TRN-004: a berth holds one boat at a time
  - TRN-009
New ADRs:
  - ADR-0007 — night boats are boats
Gates introduced: night-check
Gate stack at close (3):
  - lint
  - unit
  - night-check
"""
OBJECTS = """pack:
  id: 4
  title: Night boats
  repo: tern
  depends-on:
    - 02
    - 03
  repo-paths-touched: [
    "services/night/",
    "docs/adr/",
  ]
  invariants-in-scope:
    - id: TRN-004
      title: a berth holds one boat at a time
    - {id: TRN-009, title: a night has one boat}
  adrs-introduced:
    - number: 0007
      title: night boats are boats
  gates-introduced: [night-check]
  gates: [lint, unit, night-check]
"""
TITLE = "# TERN — Swarm Pack 04: Night boats\n\n"
PLACES = {
    "below the title": TITLE + "```yaml\n{0}```" + BODY,
    "under a heading": TITLE + "## Fixed Metadata Header\n\n```yaml\n{0}```\n\n---" + BODY,
    "in a fence with no name": TITLE + "Intro.\n\n```\n{0}```" + BODY,
    "in tildes": TITLE + "~~~yml\n{0}~~~" + BODY,
    "between two rules": TITLE + "---\n{0}---" + BODY,
    "above the title": "```yaml\n{0}```\n\n" + TITLE + BODY,
}


def facts(pack):
    return {"number": pack.number, "title": pack.title, "depends": pack.depends_on,
            "paths": [p.name for p in pack.paths], "scope": list(pack.scope),
            "decisions": list(pack.adrs), "new": [g.name for g in pack.new_gates],
            "gates": [g.name for g in pack.gates]}  # fmt: skip


SAME = {"number": 4, "title": "Night boats", "depends": ["tern-02", "tern-03"],
        "paths": ["services/night/", "docs/adr/"], "scope": ["TRN-004", "TRN-009"],
        "decisions": ["ADR-0007"], "new": ["night-check"],
        "gates": ["lint", "unit", "night-check"]}  # fmt: skip


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("header", [NESTED, FLAT, COMMAS, WORDS, OBJECTS],
                         ids=["nested", "flat", "commas", "words", "objects"])  # fmt: skip
def test_every_way_to_write_it_gives_the_same_facts(header, place):
    pack = forms.read("a.md", PLACES[place].format(header), strict=False)
    assert [p.number for p in pack.prompts] == ["04-A", "04-B"], (pack.form, pack.problems)
    assert facts(pack) == SAME
    assert not pack.problems, pack.problems


def test_the_two_headers_of_the_charter():
    nested = forms.read("a.md", (PACKS / "04-crossings.md").read_text())
    assert (nested.number, nested.title, nested.name) == (4, "Crossings", "tern-04")
    assert nested.depends_on == ["tern-03"]
    assert [p.name for p in nested.paths] == ["services/crossings/", "docs/adr/"]
    assert nested.scope["TRN-004"][0] == "a berth holds one boat at a time"
    assert list(nested.scope) == ["TRN-004", "TRN-011"] and list(nested.adrs) == ["ADR-0007"]
    flat = forms.read("b.md", (PACKS / "05-timetables.md").read_text())
    assert flat.title == "Timetables v0 — the plan of a day: one boat, one line"
    assert flat.depends_on == [f"tern-0{n}" for n in range(5)]
    assert flat.scope["TRN-012"][0] == "a boat is on one line at a time"
    assert flat.adrs["ADR-0008"][0] == "timetables are files"
    assert [g.name for g in flat.gates] == ["lint", "typecheck", "unit", "license-gate",
                                            "schema-lint", "timetable-check"]  # fmt: skip
    assert [g.name for g in flat.new_gates] == ["timetable-check"]
    assert flat.told.name == "3" and not flat.problems


def test_without_a_header_the_title_says_what_it_can():
    pack = forms.read("night.md", TITLE + BODY)
    assert (pack.name, pack.number, pack.title) == ("tern-04", 4, "Night boats")
    pack = forms.read("dir/Night plan.md", "# The night\n\n## Prompt 1 — A\n\nDo a.\n")
    assert (pack.name, pack.number, pack.title) == ("night-plan", None, "The night")


def test_what_is_not_understood_is_a_note_with_its_line():
    head = (
        "pack: 04\ntitle: Night boats\nowner: the harbour\nthis line says nothing\n"
        "invariants-in-scope:\n  - whatever holds at night\n"
        "gate-stack-at-close (3): lint, unit\n"
    )
    pack = forms.read("a.md", TITLE + "```yaml\n" + head + "```" + BODY)
    assert not pack.problems
    said = {n.line: n.message for n in pack.notes}
    assert "header keys that are not used here: owner" in said[3]
    assert "this line of the header is not understood: “this line says nothing”" in said[7]
    assert "no ID is understood in “whatever holds at night”" in said[9]
    assert "says 3 gates and names 2" in said[10]


def test_a_block_that_only_looks_like_yaml_is_no_header():
    text = TITLE + "```yaml\nservices:\n  web:\n    image: tern\n```" + BODY
    pack = forms.read("a.md", text)
    assert "image: tern" in pack.context and not pack.header


def test_a_block_in_a_prompt_is_never_the_header():
    text = TITLE + "## Prompt 04-A — One\n\n```yaml\npack: 9\ntitle: another\n```\n"
    pack = forms.read("a.md", text)
    assert (pack.number, pack.title) == (4, "Night boats") and "pack: 9" in pack.prompts[0].text


def test_an_engine_and_a_model():
    pack = forms.read("a.md", TITLE + "```yaml\npack: 04\nengine: claude\nmodel: opus\n```" + BODY)
    assert (pack.engine, pack.model) == ("claude", "opus")
    pack = forms.read("a.md", TITLE + "```yaml\npack: 04\nmodel: any\n```" + BODY)
    assert not pack.engine and not pack.model
    assert any("goes with an engine" in n.message for n in pack.notes)


@pytest.mark.parametrize("text, depends", [
    ("[]", []), ("none", []), ("[00..03]", [0, 1, 2, 3]), ("Packs 01-03", [1, 2, 3]),
    ("Pack 03 (boats)", [3]), ("[1, 2]", [1, 2]), ("tern-02", [2]), ("[P02, P03]", [2, 3]),
])  # fmt: skip
def test_what_it_depends_on(text, depends):
    head = f"pack: 04\nrepo: tern\ndepends-on: {text}\n"
    pack = forms.read("a.md", TITLE + "```yaml\n" + head + "```" + BODY)
    assert pack.depends_on == [f"tern-{n:02d}" for n in depends]


# --- one fact, as many ways as it is written ---------------------------------------------------


def of(value: str, key: str, more: str = "") -> object:
    """The pack whose header says `key: value`, and the rest as always."""
    value = value if value.startswith("\n") else f" {value}"
    head = f"pack: 04\ntitle: Night boats\nrepo: tern\n{key}:{value}\n"
    return forms.read("a.md", f"{TITLE}```yaml\n{head}{more}\n```{BODY}", strict=False)


@pytest.mark.parametrize("value, packs", [
    ('"03"', "03"), ("[P03]", "03"), ("Pack 03 — Piers", "03"), ("[03: Piers]", "03"),
    ("Pack 03 (Piers, poles), Pack 02", "03 02"), ("Packs 01, 02 and 03", "01 02 03"),
    ("Pack 02 & Pack 03", "02 03"), ("02 + 03", "02 03"), ("00–03", "00 01 02 03"),
    ("Pack 00 through Pack 02", "00 01 02"), ("[03, ]", "03"), ("[02, 03], both merged", "02 03"),
    ("[03]  # the piers", "03"), ("{pack: 03}", "03"), ('[{pack: "03", title: Piers}]', "03"),
    ("[]", ""), ("none (first pack)", ""), ("~", ""), ("n/a", ""), ("3", "03"), ("-", ""),
    ("\n  - pack: 03\n    title: Piers\n  - pack: 02\n    title: Poles", "03 02"),
    ("\n  - id: 03\n    reason: a pier has to be there", "03"),
    ("\n- 02\n- 03  # piers", "02 03"), ("\n  * 02\n  * 03", "02 03"),
    ("[\n  02,  # poles\n  03   # piers\n]", "02 03"), (">\n  Pack 02, Pack 03", "02 03"),
])  # fmt: skip
def test_the_packs_it_depends_on(value, packs):
    assert of(value, "depends-on").depends_on == [f"tern-{n}" for n in packs.split()]


def test_a_pack_of_another_program_keeps_its_name():
    assert of("[03, harbour-02]", "depends-on").depends_on == ["tern-03", "harbour-02"]


@pytest.mark.parametrize("value, ids", [
    ("[TRN-004, TRN-009]", "TRN-004 TRN-009"), ("TRN-004 and TRN-009", "TRN-004 TRN-009"),
    ("TRN-004..TRN-006", "TRN-004 TRN-005 TRN-006"), ("TRN-004 – 006", "TRN-004 TRN-005 TRN-006"),
    ("\n  - TRN-004: a berth holds one boat\n  - TRN-009", "TRN-004 TRN-009"),
    ('\n  - id: TRN-004\n    text: "a berth: one boat"\n  - id: TRN-009', "TRN-004 TRN-009"),
    ("\n  - TRN-004 (see TRN-001)\n  - **TRN-009** — active", "TRN-004 TRN-009"),
    ("TRN-004a, TRN-004b", "TRN-004a TRN-004b"), ("none new", ""), ("[]", ""),
])  # fmt: skip
def test_the_ids_in_scope(value, ids):
    pack = of(value, "invariants-in-scope")
    assert list(pack.scope) == ids.split(), pack.notes


@pytest.mark.parametrize("value, ids, said", [
    ("\n  - TRN-004\n  - TRN-005 (retired)", "TRN-004", "TRN-005 is retired: not taken"),
    ("\n  - TRN-004\n  - TRN-005 — superseded by TRN-008", "TRN-004", "TRN-005 is superseded"),
    ("TRN-001 to TRN-003 except TRN-002", "TRN-001 TRN-003", ""),
    ("TRN-001 to TRN-003 (not TRN-002)", "TRN-001 TRN-003", ""),
    ("all of Pack 03 except TRN-005", "", "no ID is understood in “all of Pack 03 except TRN-005”"),
])  # fmt: skip
def test_an_id_that_the_words_take_out_is_not_in_scope(value, ids, said):
    pack = of(value, "invariants-in-scope")
    assert list(pack.scope) == ids.split()
    assert any(said in n.message for n in pack.notes) or not said


@pytest.mark.parametrize("value, gates", [
    ("lint, unit, night-check", "lint unit night-check"), ("lint → unit → night-check",
                                                           "lint unit night-check"),
    ("[lint, unit]  # and no more", "lint unit"), ("lint + unit", "lint unit"),
    ("`lint`, `unit`", "lint unit"), ("\n  - lint (ruff)\n  - unit — pytest", "lint unit"),
    ("\n  lint: ruff\n  unit: pytest", "lint unit"), ("\n  1. lint\n  2. unit", "lint unit"),
    ("(2) lint, unit", "lint unit"), ("none", ""),
])  # fmt: skip
def test_the_gates(value, gates):
    pack = of(value, "gate-stack-at-close")
    assert [g.name for g in pack.gates] == gates.split(), pack.notes


@pytest.mark.parametrize("value, paths", [
    ("[services/night/, docs/adr/]", "services/night/ docs/adr/"),
    ("services/night/ and docs/adr/", "services/night/ docs/adr/"),
    ("\n  - services/night/ (new)\n  - docs/adr/ — one file", "services/night/ docs/adr/"),
    ("\n  - create: services/night/app.py\n  - modify: pyproject.toml",
     "services/night/app.py pyproject.toml"),
    ("\n  create:\n    - services/night/\n  modify:\n    - pyproject.toml",
     "services/night/ pyproject.toml"),
    ("\n  - services/night/**\n  - tests/night/*.py", "services/night/** tests/night/*.py"),
    ("\n  - `services/night/`  # the boats", "services/night/"), ("none", ""),
    ("\n  - path: services/night/\n    why: the boats", "services/night/"),
])  # fmt: skip
def test_the_paths(value, paths):
    pack = of(value, "repo-paths-touched")
    assert [p.name for p in pack.paths] == paths.split(), pack.notes


@pytest.mark.parametrize("value, title", [
    ("Night boats: one, and one more", "Night boats: one, and one more"),
    ('"Night boats"  # the third', "Night boats"), ("'Mira''s boats'", "Mira's boats"),
    (">\n  Night boats\n  and one more", "Night boats and one more"), ("|\n  Night boats",
    "Night boats"),
    ('"Night: boats #2"', "Night: boats #2"),
])  # fmt: skip
def test_the_title(value, title):
    head = f"pack: 04\ntitle: {value}\nrepo: tern\n"
    assert forms.read("a.md", f"{TITLE}```yaml\n{head}```{BODY}").title == title


@pytest.mark.parametrize("value, repository", [
    ("tern", "tern"), ("harbour/tern", "harbour/tern"), ("`harbour/tern`", "harbour/tern"),
    ("https://github.com/harbour/tern.git", "harbour/tern"), ("tern (private)", "tern"),
    ("git@github.com:harbour/tern.git", "harbour/tern"), ("tbd", ""), ("none yet", ""),
])  # fmt: skip
def test_the_repository(value, repository):
    head = f"pack: 04\ntitle: Night boats\nrepo: {value}\ndepends-on: [03]\n"
    assert forms.read("a.md", f"{TITLE}```yaml\n{head}```{BODY}").repository == repository


@pytest.mark.parametrize("value, count", [
    ("3", 3), ("3 (P04-A..P04-C)", 3), ("P04-A..P04-C", 3), ("[P04-A, P04-B, P04-C]", 3),
    ("\n  - P04-A: One\n  - P04-B: Two\n  - P04-C: Three", 3), ("three", 3),
])  # fmt: skip
def test_the_number_of_prompts_is_held_against_what_is_there(value, count):
    said = [p.message for p in of(value, "prompts").problems]
    assert f"the header says {count} prompts, 2 are here" in said


@pytest.mark.parametrize("number, named, part", [
    ("4a", "tern-04a", "a"), ("4.1", "tern-04.1", "1"), ("04", "tern-04", ""),
    ("Pack 04 of 12", "tern-04", ""), ("TERN-04", "tern-04", ""), ("#4", "tern-04", ""),
])  # fmt: skip
def test_the_number(number, named, part):
    head = f"pack: {number}\ntitle: Night boats\nrepo: tern\ndepends-on: [03]\n"
    pack = forms.read("a.md", f"# Night boats\n\n```yaml\n{head}```{BODY}", strict=False)
    assert (pack.name, pack.number, pack.part) == (named, 4, part)


def test_a_title_and_a_header_that_differ_are_told():
    pack = forms.read("a.md", f"{TITLE.replace('04', '05')}```yaml\n{FLAT}```{BODY}", strict=False)
    assert pack.number == 4 and any("5" in n.message and "4" in n.message for n in pack.notes)


# --- where it stands, and what is none ----------------------------------------------------------


@pytest.mark.parametrize("block", [
    '```json\n{"pack": {"number": "04", "title": "Night boats", "depends-on": ["03"],},}\n```',
    '```toml\npack = "04"\ntitle = "Night boats"\nrepo = "tern"\ndepends-on = ["03"]\n```',
    "| Field | Value |\n|---|---|\n| Pack | 04 |\n| Title | Night boats |\n| Depends on | "
    "Pack 03 |",
    "- **Pack:** 04\n- **Title:** Night boats\n- **Depends on:** Pack 03",
    "**Pack:** 04\n**Title:** Night boats\n**Depends on:** Pack 03",
    "> **Pack:** 04\n> **Title:** Night boats\n> **Depends on:** Pack 03",
    "---\npack: 04\ntitle: Night boats\ndepends-on: [03]\n...",
    "```yaml\npack: 04\ntitle: Night boats\n```\n\n```yaml\ndepends-on: [03]\nrepo: tern\n```",
    "```yaml\n# the header of this pack\nversion: 2\npack:\n  number: 4\n  title: Night boats\n"
    "  depends-on: [03]\n```",
])  # fmt: skip
@pytest.mark.parametrize(
    "over", ["", "## Fixed Metadata Header\n\n", "## 0. Pack header (fixed)\n\n"]
)
def test_whatever_box_it_stands_in(block, over):
    pack = forms.read("a.md", f"{TITLE}{over}{block}{BODY}", strict=False)
    assert (pack.number, pack.title, pack.depends_on) == (4, "Night boats", ["tern-03"])


@pytest.mark.parametrize("block", [
    "```yaml\nservices:\n  db:\n    image: postgres\n    depends_on: [cache]\n```",
    "```yaml\non: [push]\njobs:\n  gates:\n    needs: [lint]\n```",
    "```yaml\napiVersion: v1\nkind: Pod\nmetadata:\n  name: boats\n```",
    "```python\ntitle: str = 'Boats'\npaths: list[str] = ['src/']\n```",
    "```markdown\n---\nstatus: accepted\ntitle: One pier\nadr: 0007\n---\n```",
])  # fmt: skip
def test_what_an_example_says_is_no_fact_of_the_pack(block):
    said = f"{TITLE}```yaml\n{FLAT}```\n\n## Stack\n\nIt runs like this:\n\n{block}{BODY}"
    pack = forms.read("a.md", said, strict=False)
    assert facts(pack) == facts(
        forms.read("a.md", f"{TITLE}```yaml\n{FLAT}```{BODY}", strict=False)
    )
    assert block.splitlines()[1] in pack.context
    alone = forms.read("a.md", f"{TITLE}## Stack\n\n{block}{BODY}", strict=False)
    assert (alone.number, alone.title, alone.depends_on, alone.gates) == (4, "Night boats", [], [])


def test_a_chapter_between_two_rules_is_no_header():
    said = "---\n\n## Ground rules\n\n**Gates:** never red\n\nFares are cents.\n\n---"
    pack = forms.read("a.md", f"{TITLE}{said}{BODY}", strict=False)
    assert "Fares are cents." in pack.context and not pack.gates


def test_a_block_that_is_never_closed_and_numbers_that_are_none():
    for head in (
        "depends-on: [02, 03",
        'title: "Night boats',
        "prompts: ²",
        "number: ²",
        "- : -",
        "order: ²",
    ):
        forms.read("a.md", f"{TITLE}```yaml\npack: 04\n{head}\nrepo: tern\n```{BODY}")
        body = "## Prompt 1 — A\n\n### Context\n\nIt is.\n"  # this program's own form
        forms.read("a.md", f"---\npack: x\nprogram: y\n{head}\n---\n\n{body}")


def test_a_long_header_is_read_at_once():
    lines = "".join(f"  - TRN-{n:04d} (rule {n}\n    goes on)\n" for n in range(4000))
    begin = time.monotonic()
    pack = of("\n" + lines, "invariants-in-scope")
    assert time.monotonic() - begin < 10 and pack.header


def test_a_pack_is_found_by_its_number_whatever_it_calls_itself():
    """03 and 3 are one, and `depends-on: [03]` finds the pack that calls itself `piers`."""
    three = f"# TERN — Swarm Pack 3: Piers\n\n```yaml\npack: 3\nname: piers\n```{ONE}\n"
    four = f"{TITLE}```yaml\npack: 04\ndepends-on: [03]\n```{BODY}"
    packs = check.read_all([("b.md", four.encode()), ("a.md", three.encode())], strict=False)
    assert [(p.name, p.number) for p in packs] == [("piers", 3), ("tern-04", 4)]
    program.check(packs, None)
    assert not any("not among these packs" in n.message for p in packs for n in p.notes)
    alone = check.read_all([("b.md", four.encode())], strict=False)
    program.check(alone, None)
    assert any("it depends on tern-03, which is not among" in n.message for n in alone[0].notes)
