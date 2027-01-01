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


@pytest.mark.parametrize("header", [
    # a list, and the next key with the same indentation
    'pack:\n  number: "04"\n  title: Night boats\n  depends-on: ["03"]\n'
    '  paths: ["services/night/"]\n  gates: [lint]\n',
    "- **Header**\n  - Pack: 04\n  - Title: Night boats\n  - Depends on: [03]\n  - Gates: [lint]\n"
    "  - Paths: [services/night/]\n",
    "| Pack | Title | Depends on | Paths | Gates |\n|---|---|---|---|---|\n"
    "| 04 | Night boats | 03 | services/night/ | lint |\n",
])  # fmt: skip
def test_a_header_in_no_block_loses_no_key(header):
    pack = forms.read("a.md", "# TERN\n\n" + header + BODY, strict=False)
    assert (pack.number, pack.title) == (4, "Night boats")
    assert [d.rsplit("-", 1)[-1] for d in pack.depends_on] == ["03"]
    assert [p.name for p in pack.paths] == ["services/night/"]
    assert [g.name for g in pack.gates] == ["lint"]


@pytest.mark.parametrize("title", ["## 1. Metadata", "## 3. Fixed metadata header"])
def test_the_heading_of_the_header_may_have_a_number(title):
    text = TITLE + title + "\n\n- Depends on: Pack 03\n- Gates: lint\n- Paths: pier/\n" + BODY
    pack = forms.read("a.md", text, strict=False)
    assert not pack.problems and [p.number for p in pack.prompts] == ["04-A", "04-B"]
    assert pack.depends_on == ["tern-03"]


def test_a_year_in_the_title_is_no_number():
    pack = forms.read("a.md", "# Harbour swarm pack 2027: Winter" + BODY, strict=False)
    assert pack.number is None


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
    assert "“whatever holds at night” names no ID: it goes to every prompt" in said[9]
    assert pack.context.splitlines()[:2] == ["this line says nothing",
                                             "  - whatever holds at night"]  # fmt: skip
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
    ("\n  - TRN-004\n  - TRN-005 (retired)", "TRN-004", "TRN-005 is not taken: “retired”"),
    ("\n  - TRN-004\n  - TRN-005 — superseded by TRN-008", "TRN-004",
     "TRN-005 is not taken: “superseded”"),
    ("TRN-001 to TRN-003 except TRN-002", "TRN-001 TRN-003", ""),
    ("TRN-001 to TRN-003 (not TRN-002)", "TRN-001 TRN-003", ""),
    ("all of Pack 03 except TRN-005", "", "“all of Pack 03 except TRN-005” names no ID"),
    ("TRN-001..TRN-003, except TRN-002", "TRN-001 TRN-003", "left out: TRN-002"),
    ("TRN-001..TRN-003 (excluding TRN-002)", "TRN-001 TRN-003", "left out: TRN-002"),
    ("TRN-001..TRN-003 minus TRN-002", "TRN-001 TRN-003", ""),
    ("\n  - TRN-001 to TRN-003 (TRN-002 excluded)", "TRN-001 TRN-003", ""),
    ("\n  - TRN-004\n  - TRN-005 (out of scope here)", "TRN-004", "“out of scope”"),
    ("\n  - TRN-004\n  - TRN-005 — not in this pack", "TRN-004", "“not in this”"),
    ("\n  - TRN-004\n  - TRN-005 (deferred to Pack 06)", "TRN-004", "“deferred”"),
    ("\n  - TRN-004\n  - TRN-005  # retired by ADR-0006", "TRN-004", "“retired”"),
    ("\n  - id: TRN-004\n    status: active\n  - id: TRN-005\n    status: retired", "TRN-004",
     "“retired”"),
    ("[{id: TRN-004}, {id: TRN-005, status: superseded}]", "TRN-004", "“superseded”"),
    ("\n  active: [TRN-004]\n  inactive: [TRN-005]", "TRN-004", "not taken: “inactive: "),
    # words that belong to the rule itself take nothing out
    ("\n  - TRN-004 — removed boats leave no berth", "TRN-004", ""),
    ("\n  - TRN-004 — no boat without a pilot, except TRN-009 boats", "TRN-004", ""),
])  # fmt: skip
def test_an_id_that_the_words_take_out_is_not_in_scope(value, ids, said):
    pack = of(value, "invariants-in-scope")
    assert list(pack.scope) == ids.split()
    assert any(said in n.message for n in pack.notes) or not said


@pytest.mark.parametrize("key, value, ids", [
    # a number in the words of an ID is none
    ("invariants-in-scope", "\n  - TRN-003 — a lost boat answers 404, 410\n  - TRN-004",
     "TRN-003 TRN-004"),
    ("invariants-in-scope", "\n  - SEC-401 — a wrong key gives 401, 403, never 500", "SEC-401"),
    ("adrs-introduced", "\n  - ADR-0007 — boats, accepted, 2026-01-02", "ADR-0007"),
    ("adrs-introduced", "ADR-0007 — night boats, 2026", "ADR-0007"),
    ("adrs-introduced", "0007 (boats), 0008 — piers", "ADR-0007 ADR-0008"),
    # how many there are
    ("adrs-introduced", "2 (ADR-0007, ADR-0008)", "ADR-0007 ADR-0008"),
    ("adrs-introduced", "1 — ADR-0007 (boats)", "ADR-0007"), ("adrs-introduced", "2", ""),
    ("invariants-in-scope", "3 (TRN-001, TRN-002, TRN-004)", "TRN-001 TRN-002 TRN-004"),
    # in groups
    ("invariants-in-scope", "\n  boats: [TRN-004]\n  doors:\n    - SEC-001", "TRN-004 SEC-001"),
    ("invariants-in-scope", "\n  - Boats: TRN-004, TRN-005\n  - Doors: SEC-001",
     "TRN-004 TRN-005 SEC-001"),
    ("invariants-in-scope", "\n  - **Boats** — TRN-004\n  - **Doors** — SEC-001",
     "TRN-004 SEC-001"),
    ("invariants-in-scope", "all inherited (TRN-001..TRN-003) + TRN-004",
     "TRN-001 TRN-002 TRN-003 TRN-004"),
])  # fmt: skip
def test_ids_counted_grouped_and_beside_numbers(key, value, ids):
    pack = of(value, key)
    assert [*pack.scope, *pack.adrs] == ids.split(), pack.notes


def test_a_date_beside_the_decisions_is_no_decision():
    assert list(of("[ADR-0007]", "adrs-introduced", "adrs-accepted-on: 2026-01-02").adrs) == [
        "ADR-0007"
    ]


@pytest.mark.parametrize("value, packs, said", [
    # words that say the opposite
    ("Pack 03, unlocks Pack 05", "03", "“unlocks Pack 05” is no pack to wait for"),
    ("Pack 03; blocks Pack 05 and 06", "03", "“blocks Pack 05”"),
    ("Pack 03 (merged), before Pack 05", "03", "“before Pack 05”"),
    ("Pack 03; next: Pack 05", "03", ""), ("Pack 03, but not Pack 02", "03", ""),
    ("Pack 02; parallel with Pack 03", "02", ""), ("independent of Pack 03", "", ""),
    ("no dependency on Pack 02", "", ""), ("not before Pack 03", "03", ""),
    ("Pack 03, which itself needs Pack 01", "03", ""),
    ("\n  - Pack 02 (poles)\n  - Pack 03 (piers), which itself\n    needs Pack 01", "02 03", ""),
    # no packs
    ("[03, ADR-0003]", "03", "ADR-0003 is no pack"),
    ("Pack 03, TRN-004", "03", "TRN-004 is no pack"),
    # other ways to say it
    ("[P03-C]", "03", ""), ("all packs up to 03", "01 02 03", ""),
    ("all previous packs", "01 02 03", ""), ("“02”, “03”", "02 03", ""), ("[“03”]", "03", ""),
    ('"02", "03"', "02 03", ""), ("Pack 03 must be merged and its gates green", "03", ""),
    ("[Pack 03](./pack-03-piers.md), [Pack 02](pack-02.md)", "03 02", ""),
    ("\n  - [x] Pack 02 merged\n  - [ ] Pack 03 merged", "02 03", ""),
    ("\n  required: [03]\n  optional: [02]", "03 02", ""),
    ("\n  packs: [03]\n  services: [postgres, nats]", "03", "not taken: “services: "),
    ("&before [02, 03]", "02 03", ""),
])  # fmt: skip
def test_what_it_waits_for_and_what_not(value, packs, said):
    pack = of(value, "depends-on")
    assert pack.depends_on == [f"tern-{n}" for n in packs.split()], pack.notes
    assert any(said in n.message for n in pack.notes) or not said


@pytest.mark.parametrize("head, packs", [
    ("requires: [docker, postgres]\ndepends-on: [02, 03]", "02 03"),
    ("dependencies: [fastapi, pydantic]\ndepends-on: [03]", "03"),
    ("previous: 03\nnext: 05\ndepends-on: [01, 03]", "01 03"), ("previous: 03", "03"),
    ("requires: Pack 03", "03"), ("order: after Pack 03", "03"),
])  # fmt: skip
def test_the_key_that_says_it_best_counts(head, packs):
    head = f"id: night-boats\npack: 04\ntitle: Night boats\nrepo: tern\n{head}"
    pack = forms.read("a.md", f"{TITLE}```yaml\n{head}\n```{BODY}", strict=False)
    assert (pack.number, pack.depends_on) == (4, [f"tern-{n}" for n in packs.split()])


@pytest.mark.parametrize("value, gates", [
    ("lint, unit, NEW night-check", "lint unit night-check"),
    ("lint, unit, new: night-check", "lint unit night-check"),
    ("lint, unit, night-check [NEW]", "lint unit night-check"),
    ("\n  - lint\n  - night-check   # new\n  - license-gate ← Pack 02",
     "lint night-check license-gate"),
    ("3 gates — lint, typecheck, unit", "lint typecheck unit"),
    ("lint / typecheck / unit", "lint typecheck unit"), ("[“lint”, “unit”]", "lint unit"),
    ("\n  blocking: [lint, unit]\n  advisory: [e2e]", "lint unit"),
    ("\n  required:\n    - lint\n    - unit", "lint unit"),
    ("\n  count: 2\n  gates: [lint, unit]", "lint unit"),
    ("\n  - {name: lint, status: active}\n  - {name: old, status: removed}", "lint"),
    ("\n  - lint\n  - e2e (deferred to Pack 06)", "lint"),
    ("\n  - a person has to review it\n  - lint", "lint"),
    ("unit tests pass, no lint errors", ""),
])  # fmt: skip
def test_the_gates_and_no_sentence_about_them(value, gates):
    pack = of(value, "gate-stack-at-close")
    assert [g.name for g in pack.gates] == gates.split(), pack.notes


@pytest.mark.parametrize("head", [
    "gate-stack-at-open (2): lint, unit\ngate-stack-at-close (3): lint, unit, night-check",
    "gate-stack-before: [lint, unit]\ngate-stack-after: [lint, unit, night-check]",
    "gate-stack-at-open: [lint, unit]\ngates-introduced: [night-check]",
])  # fmt: skip
def test_the_gates_at_the_close_and_not_at_the_open(head):
    pack = of("none", "depends-on", head)
    assert [g.name for g in pack.gates] == ["lint", "unit", "night-check"]
    assert not [n for n in pack.notes if "gate" in n.message]


def test_new_gates_with_a_word_about_each():
    pack = of("\n  night-check: no boat at night\n  fog-check: a bell rings", "gates-introduced")
    assert [g.name for g in pack.new_gates] == ["night-check", "fog-check"]


@pytest.mark.parametrize("value, paths, said", [
    ("\n  backend:\n    - services/night/\n  frontend:\n    - web/night/\n  tests: [tests/night/]",
     "services/night/ web/night/ tests/night/", ""),
    ("\n  include: [services/night/]\n  exclude: [services/day/]", "services/night/", "exclude"),
    ("\n  services/night/: the API\n  docs/adr/: one decision", "services/night/ docs/adr/", ""),
    ("\n  - services/** except services/day/", "services/**", "services/day/ is left out"),
    ("\n  - services/ (not services/day/)", "services/", "services/day/ is left out"),
    ("\n  - services/night/\n  - services/day/ (do not touch)", "services/night/",
     "services/day/ is not taken: “do not touch”"),
    ("\n  - services/night/\n  - docs/contracts/ (read-only)", "services/night/", "read-only"),
    ("\n  - services/night/\n  - '!services/night/old/'", "services/night/", "is left out"),
    ("\n  - path: services/night/\n    mode: create\n  - path: services/day/\n    mode: read-only",
     "services/night/", "services/day/ is read-only"),
    ("\n  - services/old/ → services/new/", "services/old/ services/new/", ""),
    ("[“services/night/”, “docs/adr/”]", "services/night/ docs/adr/", ""),
    ("\n  - services/night/ — api, store and 3 tests\n  - docs/", "services/night/ docs/", ""),
    ("services/night/ and/or services/day/", "services/night/ services/day/", ""),
    ("\n  - services/night/{api.py, store.py}\n  - tests/",
     "services/night/{api.py,store.py} tests/", ""),
    ("everything under services/night/, plus docs/adr/", "services/night/ docs/adr/", ""),
])  # fmt: skip
def test_where_it_may_work_and_where_not(value, paths, said):
    pack = of(value, "repo-paths-touched")
    assert [p.name for p in pack.paths] == paths.split(), pack.notes
    assert any(said in n.message for n in pack.notes) or not said


def test_a_number_of_files_is_no_path():
    assert [p.name for p in of("[services/night/]", "touched-paths", "max-files-touched: 25").paths
            ] == ["services/night/"]  # fmt: skip


@pytest.mark.parametrize("value", [
    "one per PR", "1 per PR", "one prompt = one PR", "2-3", "1 prompt = 1 PR, 2 in all",
])  # fmt: skip
def test_what_says_nothing_about_how_many_prompts_there_are(value):
    pack = of(value, "prompts")
    assert not pack.problems and (pack.told is None or pack.told.name == "2")


def test_boxes_inside_the_header():
    text = (
        "pack:\n  number: 04\n  title: Night boats\n  repo:\n    name: tern\n    paths-touched:\n"
        "      - services/night/\nscope:\n  invariants:\n    - TRN-004\n  adrs:\n    - ADR-0007\n"
        "quality:\n  gates: [lint, unit]\norder:\n  depends-on:\n    - 03\n"
        "example:\n  gates: [none-of-ours]\n"
    )
    pack = forms.read("a.md", f"{TITLE}```yaml\n{text}```{BODY}", strict=False)
    assert [p.name for p in pack.paths] == ["services/night/"] and pack.repository == "tern"
    assert (list(pack.scope), list(pack.adrs)) == (["TRN-004"], ["ADR-0007"])
    assert ([g.name for g in pack.gates], pack.depends_on) == (["lint", "unit"], ["tern-03"])


@pytest.mark.parametrize("repo", ["new — created by this pack", "this repository", "tbd"])
def test_a_repository_without_a_name(repo):
    text = f"{TITLE}```yaml\npack: 04\ntitle: Night boats\nrepo: {repo}\n```{BODY}"
    assert forms.read("a.md", text, strict=False).repository == ""


def test_of_a_project_and_a_program_the_program_names_the_series():
    head = "project: harbour-prod\nprogram: tern\npack: 04\ndepends-on: [03]"
    pack = forms.read("a.md", f"# Boats\n\n```yaml\n{head}\n```{BODY}", strict=False)
    assert (pack.program, pack.depends_on) == ("tern", ["tern-03"])


# --- what the header says to whoever writes the code ---------------------------------------------


@pytest.mark.parametrize("head", [
    "```yaml\npack: 04\nrepo: tern\nrules:\n  - Never sail in fog.\n  - Ropes are dry.\n```",
    "```yaml\npack: 04\nrepo: tern\nconstraints:\n  - Never sail in fog.\n  - TRN-004\n```",
    "```yaml\npack: 04\nrepo: tern\nout-of-scope:\n  - Never sail in fog.\n```",
    "**Pack:** 04\n**Title:** Night boats\n**Repo:** tern\n**Depends on:** Pack 03\n"
    "**Constraints:** Ropes are dry; never sail in fog.",
    "---\n**Pack:** 04\n**Repo:** tern\n**Depends on:** Pack 03\n**Rules:**\n"
    "- Never sail in fog.\n---",
    "**Pack:** 04\n**Repo:** tern\n**Depends on:** Pack 03\n"
    "**Gates:** never sail in fog without `make`.",
    "**Pack:** 04\n**Repo:** tern\n**Depends on:** Pack 03\n"
    "**Model:** never sail in fog, code second.",
])  # fmt: skip
def test_a_rule_in_the_header_goes_to_every_prompt(head):
    pack = forms.read("a.md", TITLE + head + BODY, strict=False)
    assert (pack.number, pack.repository) == (4, "tern") and not pack.problems
    assert pack.context.lower().count("never sail in fog") == 1
    assert "repo" not in pack.context.lower()


# --- which lines are the header -----------------------------------------------------------------

HEAD = "```yaml\npack: 04\ntitle: Night boats\nrepo: tern\ndepends-on: [03]\n```\n"


@pytest.mark.parametrize("other, kept", [
    ("## Book metadata\n\n```yaml\nid: 17\ntitle: The Whale\nauthor: M.\n```", "The Whale"),
    ('### Event metadata\n\n```json\n{"id": "evt-1", "name": "boat.lent", "version": 1}\n```',
     "boat.lent"),
    ("### Cluster manifest\n\n```yaml\nkind: Deployment\nmetadata:\n  name: night\n```",
     "Deployment"),
    ('## Package manifest\n\n```toml\n[project]\nname = "night"\ndependencies = ["fastapi"]\n```',
     "fastapi"),
    ("## Request header\n\n```text\nAuthorization: Bearer <token>\nOrder: 17\n```", "Bearer"),
    ("## ADR front matter\n\nEach begins with:\n\n```yaml\nid: ADR-NNNN\ntitle: <title>\n```",
     "ADR-NNNN"),
    ("## Page header\n\nOn top of each:\n\n```text\nTitle: Harbour of the city\nRole: banner\n```",
     "Role: banner"),
    ("The next pack will add:\n\n```yaml\ngates-introduced: [fog-check]\nmigrations: [0013]\n```",
     "fog-check"),
    ("A prompt with a decision writes this:\n\n```yaml\nadrs-introduced: [ADR-0099]\n```",
     "ADR-0099"),
    ("## For the next pack\n\nCopy this header:\n\n```yaml\npack: 05\ntitle: <title>\n"
     "depends-on: [04]\n```", "pack: 05"),
    ("## Manifest format\n\nEach has one:\n\n```yaml\nname: night\npaths: [services/night/]\n"
     "gates: [lint]\n```", "name: night"),
    ("## Configuration\n\n```yaml\nname: night\nnumber: 12\ntitle: A pier\n```", "A pier"),
    ("## Event metadata\n\n- **Id:** a uuid\n- **Title:** boat lent\n- **Order:** 9", "boat lent"),
])  # fmt: skip
@pytest.mark.parametrize("head", [HEAD, "**Repo:** tern\n**Depends on:** Pack 03\n"],
                         ids=["a block", "labels"])  # fmt: skip
def test_a_block_about_something_else_is_text(head, other, kept):
    pack = forms.read("a.md", f"{TITLE}{head}\n{other}\n{BODY}", strict=False)
    assert facts(pack) == {"number": 4, "title": "Night boats", "depends": ["tern-03"], "paths": [],
                           "scope": [], "decisions": [], "new": [], "gates": []}  # fmt: skip
    assert pack.repository == "tern" and kept in pack.context


def test_a_second_block_belongs_to_the_header_when_only_a_heading_stands_between():
    more = "invariants-in-scope: [TRN-004]\nadrs-introduced: [ADR-0007]"
    text = f"{TITLE}{HEAD}\n## Scope\n\n```yaml\n{more}\n```\n{BODY}"
    pack = forms.read("a.md", text, strict=False)
    assert (pack.number, list(pack.scope), list(pack.adrs)) == (4, ["TRN-004"], ["ADR-0007"])


FIELDS = [("Pack", "04"), ("Repo", "tern"), ("Depends on", "Pack 03"),
          ("Invariants in scope", "TRN-004"), ("ADRs introduced", "ADR-0007")]  # fmt: skip


@pytest.mark.parametrize("by", ["\n", " | ", " · "])
@pytest.mark.parametrize("line", [
    "**{}:** {}", "- **{}** — {}", "**{}.** {}.", "*{}:* {}", "- {}: {}", "**{}:**\n{}\n",
    "| **{}** | {} |",
])  # fmt: skip
@pytest.mark.parametrize("over", [
    "", "## Pack info\n\n", "## At a glance\n\n", "## Pack facts\n\n", "## 0. Pack identity\n\n",
    "## TERN-04 metadata\n\n", "## Swarm pack header (read first)\n\n",
])  # fmt: skip
def test_labels_in_no_block(over, line, by):
    if by != "\n" and (line[0] in "-|" or "\n" in line):
        return
    text = by.join(line.format(*x) for x in FIELDS)
    pack = forms.read("a.md", f"{TITLE}{over}{text}\n{BODY}", strict=False)
    assert (pack.number, pack.repository, pack.depends_on) == (4, "tern", ["tern-03"])
    assert (list(pack.scope), list(pack.adrs)) == (["TRN-004"], ["ADR-0007"])


def test_a_cell_with_two_lines():
    rows = "| Field | Value |\n|---|---|\n| **Pack** | 04 |\n| **Repo** | tern |\n" \
           "| **Depends on** | Pack 02<br>Pack 03 |\n" \
           "| **Repo paths touched** | `a/`<br>`b/` |\n"  # fmt: skip
    pack = forms.read("a.md", f"{TITLE}{rows}{BODY}", strict=False)
    assert pack.depends_on == ["tern-02", "tern-03"]
    assert [p.name for p in pack.paths] == ["a/", "b/"]


@pytest.mark.parametrize("word", ["metadata", "pack", "header", "frontmatter", "plain", "none"])
def test_a_block_with_a_word_that_is_no_language(word):
    pack = forms.read("a.md", TITLE + HEAD.replace("yaml", word) + BODY, strict=False)
    assert (pack.repository, pack.depends_on) == ("tern", ["tern-03"])


def test_boxes_in_boxes_without_end():
    for text in ("[" * 4000, "{a: " * 4000, "{" * 3000 + "}" * 3000,
                 "\n".join(" " * n + f"k{n}:" for n in range(3000))):  # fmt: skip
        pack = forms.read("a.md", f"{TITLE}```yaml\npack: 04\ndepends-on: {text}\n```{BODY}")
        assert pack.number == 4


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


@pytest.mark.parametrize("key", [
    "ci-gates-to-satisfy", "gates-that-must-pass", "required-gates", "gates-to-hold",
    "active-gates", "gate-stack-after-this-pack",
])  # fmt: skip
def test_the_gates_by_another_name(key):
    header = f"```yaml\npack: 04\n{key}: [lint, unit]\n```\n\n"
    pack = forms.read("a.md", f"{TITLE}{header}{BODY}", strict=False)
    assert [g.name for g in pack.gates] == ["lint", "unit"]
