"""The header of a pack as people have written it (lane B, second round, row B9): nested or flat,
below the title or under a heading of its own, valid YAML or not, it gives the same facts."""

from pathlib import Path

import pytest

from agent.packs import forms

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
