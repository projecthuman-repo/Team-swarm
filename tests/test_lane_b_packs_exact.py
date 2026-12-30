# ruff: noqa: E501 - the tables of cases are read across
"""Lane B, row B1: nothing in a pack is lost or guessed (agent/packs).

What a reader could drop without a word — a wrapped line of a list, a row with another
letter, a rule under a heading of its own — is read, or it is a problem or a note with its
line. Every case here was once read wrong.
"""

import re
import subprocess
import time

import pytest

from agent.packs import check, forms, markdown, program
from agent.packs.acceptance import ids_in, is_test
from agent.packs.registry import MAX_TEXT, Repository

HEAD = "---\npack: p\n{}gates: [lint, unit, e2e]\n---\n"
END = "\n## Pack Completion Checklist\n- [ ] done\n\n## STOP gate\nA person says so.\n"


def prompt(n=1, title="One", constraints="none", accept="Tests: none\n\nCI gates: lint",
           note="Safe.", more="", settings=""):  # fmt: skip
    return (f"## Prompt {n} — {title}\n{settings}\n### Context\nc\n### Objective\no\n"
            f"### Constraints\n{constraints}\n### Steps\n1. s\n### Acceptance Criteria\n{accept}\n"
            f"### Out-of-scope\nnone\n### Idempotency Note\n{note}\n{more}\n")  # fmt: skip


def chained(*prompts, head="", above="", end=END):
    return forms.read("p.md", HEAD.format(head) + above + "\n".join(prompts) + end)


def names(found):
    return [n.name for n in found]


def problems(pack):
    return [str(p) for p in sorted(pack.problems, key=lambda p: p.line)]


def repo(name="acme/app", **files):
    texts = {k.replace("__", "/"): v for k, v in files.items()}
    return Repository(name, texts, texts.__getitem__)


# --- tests and gates ----------------------------------------------------------------------

A, B, C = "tests/test_a.py::test_one", "tests/test_b.py::test_two", "tests/test_b.py::test_three"


@pytest.mark.parametrize("accept, tests, gates", [
    # a list goes on over wrapped lines, explanations and sentences that end in a colon
    (f"Tests: `{A}`\n\nCI gates: lint, unit,\ne2e", [A], ["lint", "unit", "e2e"]),
    ("Tests: none\n\nCI gates:\n- `lint` — ruff over the whole tree,\n  with the rules\n- `unit`\n"
     "- `e2e`", [], ["lint", "unit", "e2e"]),
    (f"Tests:\n- {A}\n\nand in the second file:\n- {B}\n- {C}\n\nCI gates: lint", [A, B, C],
     ["lint"]),
    (f"Tests:\n- Unit:\n  - `{A}`\n- Integration:\n  - `{B}`\n\nGates: lint", [A, B], ["lint"]),
    # names without quotes: one each, as they are written
    (f"Tests: {A}, {B} and {C}.\nCI gates: lint", [A, B, C], ["lint"]),
    (f"Tests:\n- {A} passes\n- {B} — an empty order is refused\n\nCI gates: lint", [A, B], ["lint"]),
    ("Tests:\n- test_post__unbalanced__raises\n- `tests/a/__init__.py::test_x`\nGates: lint",
     ["test_post__unbalanced__raises", "tests/a/__init__.py::test_x"], ["lint"]),
    ("Tests:\n- `pytest -q tests/test_a.py` passes\n\nCI gates: lint", ["tests/test_a.py"], ["lint"]),
    ("Tests:\n- tests/test_a.py::TestA::test_b[one, two], test_c\n\nCI gates: lint",
     ["tests/test_a.py::TestA::test_b[one, two]", "test_c"], ["lint"]),
    ("Tests:\n- test_a checks the sum and that\n  nothing is rounded, ever\n- test_b\nGates: lint",
     ["test_a", "test_b"], ["lint"]),
    # what is below or behind the list is not in it
    (f"- Tests: `{A}`\n- CI gates: `lint`, `unit`\n- `GET /health` answers 200\n- README is updated",
     [A], ["lint", "unit"]),
    (f"1. Tests: `{A}`\n2. CI gates: `lint`\n3. The page loads in under 200 ms on a cold cache.",
     [A], ["lint"]),
    (f"- Tests: `{A}`\n- CI gates: lint\n- `make ci-local` is green", [A], ["lint"]),
    (f"Tests: `{A}`\n\nCI gates: lint. README updated.\n\nWith care.", [A], ["lint"]),
    ("Tests: none\n\nCI gates: lint\n\n`<LatestOrders/>` renders three rows, and `test_post` passes",
     ["test_post"], ["lint"]),
    # labels as people write them
    (f"**Tests**\n- `{A}`\n\n**CI gates**\n- lint\n- unit", [A], ["lint", "unit"]),
    (f"**Exact test names:** `{A}`\n\n**CI gates (all green):** lint · unit", [A], ["lint", "unit"]),
    (f"#### Tests\n- `{A}`\n\n#### Gates\n- lint", [A], ["lint"]),
    ("| Test | Proves |\n|---|---|\n| `test_a` | `x` is one |\n| test_b | y |\n\n"
     "| Gate | Command |\n|---|---|\n| lint | `make lint` |\n| `unit` | `make test` |",
     ["test_a", "test_b"], ["lint", "unit"]),
    ("Tests: none\n\nCI gates: all", [], ["lint", "unit", "e2e"]),
])  # fmt: skip
def test_the_names_an_acceptance_holds(accept, tests, gates):
    pack = chained(prompt(accept=accept))
    assert problems(pack) == []
    assert (names(pack.prompts[0].tests), names(pack.prompts[0].gates)) == (tests, gates)


@pytest.mark.parametrize("accept, line, why", [
    ("Tests:\n- the ledger is exact\n\nCI gates: lint", 17, "not an exact test name: the ledger"),
    ("Tests:\n- `make ci-local` is green\n\nCI gates: lint", 17, "names no exact test"),
    ("Tests:\n- `tests/test_*.py`\n\nCI gates: lint", 17, "`tests/test_*.py` is not an exact test"),
    ("Tests: none\n\nCI gates:\n- lint\n- every check of the whole tree is green", 20,
     "not a gate's name"),
    # a sentence ends a list of gates; what looks like one more is not dropped
    ("Tests: none\n\nCI gates:\n- lint\n\nAll of them are blocking.\n\n- unit\n- e2e", 23,
     "is unit a gate? It stands after “All of them are blocking.”"),
])  # fmt: skip
def test_what_is_no_exact_name_is_a_problem_with_its_line(accept, line, why):
    found = [p for p in problems(chained(prompt(accept=accept))) if why in p]
    assert found and found[0].startswith(f"p.md:{line}: ")


@pytest.mark.parametrize("name, exact", [
    ("src/latest.ts", False), ("src/inspector.ts", False), ("src/contest.ts", False),
    ("app/spectrum.py", False), ("src/inspect.go", False), ("tests/conftest.py", False),
    ("tests/fixtures/data.sql", False), ("app/latest.py", False), ("pytest tests/test_a.py", False),
    ("tests/test_a.py::test_one passes", False), ("GET /tests", False), ("make test", False),
    ("tests/test_a.py", True), ("pkg/thing_test.go", True), ("src/a.spec.tsx", True),
    ("src/__tests__/cart.js", True), ("src/OrderTest.java", True), ("spec/order_spec.rb", True),
    ("app/tests.py::PostTest::test_a", True), ("tests/ledger.rs", True), ("testAddsUp", True),
    ("src/a.test.ts > adds > up", True), ("tests.test_ledger.PostTest.test_one", True),
])  # fmt: skip
def test_an_exact_test_name(name, exact):
    assert is_test(name) is exact


def test_the_acceptance_ends_with_its_section():
    """A test a prompt is told to delete is none it has to pass."""
    more = (
        "### Rollback\nRevert, then delete `tests/test_legacy.py`.\n### Files\n- `tests/test_x.py`"
    )
    text = prompt(accept=f"Tests: `{A}`\n\nCI gates: lint\n{more}")
    assert names(chained(text).prompts[0].tests) == [A]
    assert "tests/test_legacy.py" in chained(text).prompts[0].text


# --- constraints --------------------------------------------------------------------------


@pytest.mark.parametrize("constraints, ids", [
    ("- INV-001 to INV-004", ["INV-001", "INV-002", "INV-003", "INV-004"]),
    ("- INV-001–003", ["INV-001", "INV-002", "INV-003"]),
    ("- INV-001 through INV-064", [f"INV-{n:03}" for n in range(1, 65)]),
    ("- INV-001/002/005\n- ADR-0001, 0002 and 0005",
     ["INV-001", "INV-002", "INV-005", "ADR-0001", "ADR-0002", "ADR-0005"]),
    ("These hold:\n- INV-001\n  (the first)\n- ADR-0002", ["INV-001", "ADR-0002"]),
    ("INV-001, INV-002 · ADR-1", ["INV-001", "INV-002", "ADR-1"]),
])  # fmt: skip
def test_the_ids_that_bind(constraints, ids):
    pack = chained(prompt(constraints=constraints))
    assert problems(pack) == [] and sorted(names(pack.prompts[0].constraints)) == sorted(ids)


@pytest.mark.parametrize("constraints, line, why", [
    ("- INV-001\n\nNever store a card number in clear text.", 14, "named by its ID only: Never"),
    ("- INV-001\n- No floats", 13, "named by its ID only: No floats"),
    ("- INV-004 to INV-001", 12, "INV-004 to INV-001: runs backwards"),
    ("- INV-001 to INV-900", 12, "more than 200 IDs"),
])  # fmt: skip
def test_a_constraint_that_would_be_lost_is_a_problem(constraints, line, why):
    found = problems(chained(prompt(constraints=constraints)))
    assert len(found) == 1 and found[0].startswith(f"p.md:{line}: ") and why in found[0]


def test_a_range_binds_in_every_form():
    body = "# T\n\n## One\nDo it.\n\n### Constraints\n- INV-001 to INV-004\n"
    pack = forms.read("p.md", body)
    assert pack.form == "plain" and len(pack.prompts[0].constraints) == 4
    assert {c.line for c in pack.prompts[0].constraints} == {7}


# --- the chained form ---------------------------------------------------------------------


def test_a_stop_sentence_in_a_prompt_is_not_the_gate():
    note = "Safe.\n\nSTOP. Open the pull request and wait.\n\nIf the branch exists, reuse it."
    stop = "### Stop conditions\nStop when the migration fails."
    pack = chained(prompt(note=note), prompt(2, more=stop))
    assert problems(pack) == []
    assert "reuse it" in pack.prompts[0].text and "migration fails" in pack.prompts[1].text
    assert pack.stop.name.endswith("A person says so.")


def test_a_bare_stop_line_after_the_checklist_is_the_gate():
    pack = chained(
        prompt(), end="\n## Pack Completion Checklist\n- [ ] done\n\n**STOP** — a person.\n"
    )
    assert problems(pack) == [] and "a person" in pack.stop.name


@pytest.mark.parametrize("end, line, why", [
    ("\n## STOP gate\nx\n\n## Pack Completion Checklist\n- [ ] d\n", 28, "comes after the STOP gate"),
    (END + "\n## STOP gate\nagain\n", 31, "a second STOP gate, the first in line 28"),
    (END.replace("- [ ] done\n", ""), 25, "the completion checklist has no item"),
    (END.replace("## STOP gate\nA person says so.\n", ""), 27, "no STOP gate"),
    ("\n## STOP gate\nx\n", 26, "no completion checklist"),
])  # fmt: skip
def test_the_end_of_a_chained_pack(end, line, why):
    found = [p for p in problems(chained(prompt(), end=end)) if why in p]
    assert found and found[0].startswith(f"p.md:{line}: "), problems(chained(prompt(), end=end))
    assert len(problems(chained(prompt(), end=end))) == 1


def test_what_stands_above_the_first_prompt_goes_to_all():
    above = "# Orders\nNever touch `db/legacy`.\n\n## Ground rules\nCheck the tenant.\n\n"
    pack = chained(prompt(), prompt(2), above=above)
    assert problems(pack) == [] and pack.title == "Orders"
    assert pack.context == "Never touch `db/legacy`.\n\n## Ground rules\nCheck the tenant."


def test_a_section_between_the_prompts_is_a_problem_and_one_after_the_gate_a_note():
    pack = chained(prompt(more="## Rules for the rest\nNo floats."), prompt(2))
    assert [p for p in problems(pack) if "“Rules for the rest” is no prompt" in p]
    pack = chained(prompt(), end=END + "\n## Appendix\nx\n")
    assert problems(pack) == [] and "“Appendix” is no prompt" in str(pack.notes[0])


def test_a_fence_that_nothing_closes_is_a_problem():
    pack = forms.read("p.md", "# T\n\n## One\n```md\n```sh\nx\n```\n```\n\n## Two\nx\n")
    assert problems(pack)[0].startswith("p.md:8: this fence is never closed")


# --- settings and headers -----------------------------------------------------------------


def test_settings_stand_right_under_the_heading_and_nowhere_else():
    settings = (
        "\n- Engine: codex\n- **Model:** gpt-5.2-codex\n- Repository: acme/api\n- Role: review\n"
    )
    one = chained(prompt(settings=settings)).prompts[0]
    assert (one.engine, one.model, one.repository, one.role) == (
        "codex", "gpt-5.2-codex", "acme/api", "review")  # fmt: skip
    pack = forms.read("p.md", "# T\n\n## One\nRole: You are a senior engineer.\n\n### Model\n"
                              "Add `due` to `Invoice`.\n\n### Repository\nAdd `find()`.\n")  # fmt: skip
    one = pack.prompts[0]
    assert problems(pack) == [] and not (one.engine or one.model or one.repository or one.role)
    assert "You are a senior engineer" in one.text
    pack = chained(prompt(settings="Role: wizard\n"))
    assert "no role `wizard`" in problems(pack)[0]


@pytest.mark.parametrize("gates, found, why", [
    ("  - name: lint\n    command: make lint\n  - name: unit\n    command: make test", ["lint", "unit"],
     ""),
    ("  lint: make lint\n  unit: make test", ["lint", "unit"], ""),
    ("  blocking: [lint, unit]\n  advisory: [e2e]", [], "`blocking` holds a list of its own"),
    ("  - command: make lint\n    on: push", [], "an entry without a `name`"),
])  # fmt: skip
def test_the_shapes_of_a_gate_list(gates, found, why):
    text = "---\npack: p\ngates:\n" + gates + "\n---\n" + prompt() + END
    pack = forms.read("p.md", text)
    assert names(pack.gates) == found
    assert any(why in p for p in problems(pack)) if why else problems(pack) == []


def test_the_title_of_an_adr_in_a_mapping_of_its_own():
    head = "adrs:\n  ADR-0002:\n    title: Postgres for orders\n    status: proposed\n"
    pack = chained(prompt(constraints="- ADR-0002"), head=head)
    assert pack.adrs["ADR-0002"][0] == "Postgres for orders"
    program.check(
        [pack], repo(docs__adr__0002_one="", **{"docs__adr__0002-one.md": "# One table\n"})
    )
    assert ["ADR-0002 is taken in acme/app" in p for p in problems(pack)] == [True]


def test_a_yaml_example_is_not_the_header():
    body = ("# Health\nNever change the port. Today:\n\n```yaml\nname: shop\nservices:\n  api: x\n```\n"
            "\n## One\nx\n")  # fmt: skip
    pack = forms.read("p.md", body)
    assert pack.title == "Health" and pack.name == "p" and "Never change the port" in pack.context
    assert "services:" in pack.context
    pack = forms.read("p.md", "# T\nHello.\n\n```yaml\npack: shop\n```\nThere.\n\n## One\nx\n")
    assert pack.name == "shop" and pack.context == "Hello.\n\n\n\n\nThere."


# --- which form ---------------------------------------------------------------------------


def test_a_header_makes_no_chained_pack():
    head = "---\npack: tools\nrepository: acme/shop\nengine: claude\n---\n"
    plain = forms.read("p.md", head + "# T\n\n## Trim\nx\n\n### Acceptance\n- `test_a`\n")
    assert (plain.form, len(plain.prompts), problems(plain)) == ("plain", 1, [])
    six = "# Task\n## Goal\ng\n## You will need\nn\n## Steps\ns\n## Expected\ne\n## If it fails\nf\n" \
          "## Acceptance\n`test_a`\n"  # fmt: skip
    assert forms.read("p.md", head + six).form == "six-part"


def test_the_refusal_of_a_chained_pack_names_the_way_out():
    pack = forms.read("p.md", "---\npack: p\nform: chained\n---\n# T\n\n## Trim\nx\n")
    assert "`form: plain`" in problems(pack)[0]


def test_a_list_of_priorities_makes_no_charter():
    body = ("# T\nWhat matters:\n- **P0 — Must:** no loss\n- **P1 — Should:** fast\n\n"
            "## Trim\nx\n\n## Lower\ny\n")  # fmt: skip
    pack = forms.read("p.md", body)
    assert (pack.form, len(pack.prompts)) == ("plain", 2) and "no loss" in pack.context


@pytest.mark.parametrize("body, refused", [
    # work that has to do with such a tool
    ("# T\nUse the colours and spacing in Figma; the tokens are in `src/tokens.ts`.", ""),
    ("# T\nIt will send our tokens to Figma through its REST API.", ""),
    ("# T\nThese are for Claude Code; do not paste them into Lovable.", ""),
    ("# T\nRun the page and compare it with Figma.", ""),
    ("# OAuth login for Figma", ""), ("# Keep the tokens in sync with Figma", ""),
    ("# A webhook receiver for Lovable", ""), ("# Drop the Lovable pack", ""),
    # packs for such a tool
    ("# Page\n\n## How to use this pack\nPaste each prompt into Lovable, one at a time.", "Lovable"),
    ("# T\nCopy each prompt into Lovable, one at a time.", "Lovable"),
    ("# Claude Design — dashboard screens", "Claude Design"),
    ("# Landing page — prompts for Lovable", "Lovable"),
    ("# T\nTool: Figma Make", "Figma Make"),
    ("---\ntitle: Dashboard prompts for Lovable\n---\n", "Lovable"),
    ("---\ntarget: Lovable\n---\n", "Lovable"), ("---\ntool: claude-design\n---\n", "claude-design"),
    ("# Prompts for Lovable\n\n```yaml\npack: x\n```", "Lovable"),
    ("---\npack: x\nengine: local\n---\n# Prompts for Figma", ""),  # the header has the last word
])  # fmt: skip
def test_a_design_tools_pack_and_a_mention(body, refused):
    pack = forms.read("p.md", body + "\n\n## One\nWrite `src/a.tsx`.\n\n## Two\nx\n")
    if refused:
        assert f"written for a design tool ({refused})" in problems(pack)[0] and not pack.prompts
    else:
        assert problems(pack) == [] and len(pack.prompts) >= 2


# --- charters, six parts, plain -------------------------------------------------------------


def test_a_charter_has_every_row_whatever_its_letter():
    body = ("# Round\nBackground.\n\n## Backend\n**A1 · One.** Do one. *Accept:* `test_one`.\n\n"
            "**A2 · Two.** Do two. *Accept:* `test_two`.\n\n## Rules for all\nNever push red.\n\n"
            "## Frontend\n**B1 · Three.** Do three. *Accept:* `test_three`.\n\n"
            "**B2 · Four.** Do four. *Accept:* `test_four`; gates: lint, unit,\ntypes.\n")  # fmt: skip
    pack = forms.read("p.md", body)
    assert problems(pack) == []
    assert [(p.number, names(p.tests)) for p in pack.prompts] == [
        ("A1", ["test_one"]), ("A2", ["test_two"]), ("B1", ["test_three"]), ("B2", ["test_four"])]  # fmt: skip
    assert names(pack.prompts[3].gates) == ["lint", "unit", "types"]
    assert "Background." in pack.context and "Never push red." in pack.context
    pack = forms.read("p.md", body.replace("**B1 ·", "**B3 ·"))
    assert ["B2" in p for p in problems(pack)] == [True]


def test_a_row_that_is_written_wrong_is_no_part_of_the_one_above():
    pack = forms.read(
        "p.md", "# R\n**A1 · One.** x *Accept:* `test_a`.\n\n**A2** Two. *Accept:* y\n"
    )
    assert problems(pack)[0].startswith("p.md:4: looks like a row")
    assert "Two" not in pack.prompts[0].text


def test_an_accept_below_a_heading_in_a_row_is_a_problem():
    pack = forms.read("p.md", "# R\n**A1 · One.** x\n\n### Details\ny\n\n*Accept:* `test_a`\n\n"
                              "**A2 · Two.** After\n**A1** is in. *Accept:* `test_b`\n")  # fmt: skip
    assert problems(pack) == [
        "p.md:7: this *Accept:* belongs to no row: a row ends at the next heading"]  # fmt: skip
    assert names(pack.prompts[1].tests) == ["test_b"] and "is in." in pack.prompts[1].text


def test_the_text_above_several_tasks_goes_to_all():
    part = ("## Task {0} — T{0}\n### Goal\ng\n### You will need\nn\n### Steps\ns\n### Expected\ne\n"
            "### If it fails\nf\n### Acceptance\n`test_{0}`\n\n")  # fmt: skip
    pack = forms.read("p.md", "# Two\nKeep 3.11 working.\n\n" + part.format(1) + part.format(2))
    assert pack.form == "six-part" and problems(pack) == []
    assert pack.context == "Keep 3.11 working." and [p.title for p in pack.prompts] == ["T1", "T2"]


def test_the_text_of_a_later_part_goes_to_its_prompts():
    pack = forms.read(
        "p.md", "# P\nAll.\n\n## One\nx\n\n# Part two — the API\nNeeds a scope.\n\n## Two\ny\n"
    )
    assert pack.context == "All." and pack.prompts[0].text == "x"
    assert "Needs a scope." in pack.prompts[1].text and pack.prompts[1].text.endswith("y")


# --- registries -----------------------------------------------------------------------------


def resolves(name, **files):
    return repo(**files).rule(name)


def test_a_mention_never_beats_the_definition():
    files = {
        "docs__adr__0001-money.md": "# Money\n\nCents, as required by\nINV-001. It broke twice.\n\n"
        "## Related\n- ADR-0002: see also\n- INV-001: this decision keeps it\n- INV-404\n",
        "docs__adr__0002-ledger.md": "# ADR-0002: One ledger table\n\n## Decision\nOne a tenant.\n",
        "docs__adr__README.md": "| ADR | Title |\n|---|---|\n| ADR-0002 | One ledger | Accepted |\n",
        "docs__invariants.md": "## INV-001 — Money is cents\nNever a float.\n",
        "CHANGELOG.md": "- INV-009: fixed a breach\n",
        "docs__packs__p.md": "---\npack: p\nadrs:\n  - id: ADR-0777\n    title: x\n---\n- INV-005: y\n",
    }
    rules = repo(**files)
    assert rules.rule("INV-001").text == "## INV-001 — Money is cents\nNever a float."
    assert rules.rule("ADR-0002").text.endswith("One a tenant.")
    assert rules.rule("ADR-0002").title == "One ledger table"
    for name in ("INV-404", "INV-009", "ADR-0777", "INV-005"):
        assert rules.rule(name) is None
    # an open question in another decision assigns no number
    assert "ADR-3" not in repo(**{"docs__adr__0001-a.md": "# A\n- ADR-0003: still open\n"}).rules


def test_a_pack_that_is_checked_defines_nothing():
    text = "# T\n\n## One\n- INV-404: never\n"
    rules = repo(docs__p="", **{"docs__p.md": text})
    assert rules.rule("INV-404")
    assert rules.without([text]).rule("INV-404") is None


@pytest.mark.parametrize("path, body, title", [
    ("docs__adr__0002-x.md", "---\nstatus: accepted\ndate: 2026-01-02\n---\n\n# One table\n\nx\n", ""),
    ("docs__adr__0002-x.md", "---\nid: ADR-0002\ntitle: One table\n---\n\n## Decision\nx\n", ""),
    ("docs__adr__0002-x.md", "# ADR-0002\n\n## One table\nx\n", ""),
    ("docs__adr__0002-x.md", "# ADR 2: One table\nx\n", ""), ("docs__adr__0002.md", "# One table\n", ""),
    ("docs__adr__adr-002.md", "# One table\n", ""), ("docs__adr__0002__README.md", "# One table\n", ""),
    ("docs__ADR-0002.md", "# One table\n", ""),
    ("docs__inv.yaml", "rules:\n  - id: ADR-0002\n    title: One table\n", ""),
    ("docs__inv.yaml", "ADR-0002: One table\n", ""), ("docs__inv.yaml", "- {id: ADR-0002, text: One table}\n", ""),
    ("docs__inv.json", '{"id": "ADR-0002", "statement": "One table"}', ""),
    ("docs__inv.toml", '[[rule]]\nid = "ADR-0001"\n[[rule]]\nid = "ADR-0002"\ntext = "One table"\n', ""),
    ("docs__inv.md", "| ID | Level | Rule |\n|---|---|---|\n| ADR-0002 | high | One table |\n",
     "high | One table"),
])  # fmt: skip
def test_the_title_a_registry_gives_an_id(path, body, title):
    """The same title in the pack: it has run, and is not refused."""
    rules = repo(**{path: body})
    assert rules.rule("ADR-2").title == (title or "One table")
    head = "adrs:\n  ADR-0002: One table\n"
    pack = chained(prompt(constraints="- ADR-0002"), head=head)
    program.check([pack], rules)
    assert problems(pack) == []


@pytest.mark.parametrize("line, ids", [
    ("- INV-001 Money is counted in cents.", ["INV-001"]),
    ("- INV-001 (critical): Tenants are apart.", ["INV-001"]),
    ("- `INV-001` Rows are immutable.", ["INV-001"]),
    ("- INV-001, INV-002: No secret in a log.", ["INV-001", "INV-002"]),
    ("- **INV-001 Always UTC**", ["INV-001"]), ("- [INV-001] no eval", ["INV-001"]),
    ("- [ ] INV-001: no eval", ["INV-001"]), ("**INV-001** — x and y", ["INV-001"]),
    ("| INV-001, INV-002 | no eval |", ["INV-001", "INV-002"]),
    ("| INV-001 / INV-002 | no eval |", ["INV-001", "INV-002"]),
    ("### INV-001", ["INV-001"]),
    ("- INV-001", []), ("- INV-001, INV-002", []), ("As INV-001 says, no floats.", []),
    ("INV-001 is what we broke last week", []),
])  # fmt: skip
def test_what_defines_an_id(line, ids):
    assert sorted(repo(**{"docs__invariants.md": f"# Rules\n\n{line}\n"}).rules) == sorted(
        i.replace("INV-00", "INV-") for i in ids)  # fmt: skip


def test_a_date_is_no_adr_number():
    assert repo(**{"docs__decisions__2024-01-02-use-postgres.md": "# Postgres\n"}).rules == {}


@pytest.mark.parametrize("path, body, ends", [
    ("docs__i.md", "- **INV-001** — Never changed.\n\n  Exception: names.\n- INV-002: x\n", "Exception: names."),
    ("docs__i.md", "**INV-001: Cents**\n\nNever a float.\n\n**INV-002: x**\n", "Never a float."),
    ("docs__i.md", "INV-001: this or\nBSD-2 or that.\n", "BSD-2 or that."),
    ("docs__i.yaml", "- id: INV-001\n  applies_to:\n  - ledger\n  statement: No UPDATE.\n", "No UPDATE."),
    ("docs__i.yaml", "INV-001:\n  text: |\n    Never.\n\n    Not in a test.\n", "Not in a test."),
])  # fmt: skip
def test_the_whole_text_of_a_rule_travels(path, body, ends):
    rule = resolves("INV-001", **{path: body})
    assert rule.text.strip().endswith(ends) and not rule.cut and "INV-002" not in rule.text


def test_a_toml_entry_has_no_neighbour_in_it():
    body = '[[invariant]]\nid = "INV-001"\ntext = "a"\n[[invariant]]\nid = "INV-002"\ntext = "b"\n'
    assert "INV-001" not in resolves("INV-002", **{"docs__i.toml": body}).text


def test_a_long_decision_keeps_what_it_decides_and_says_that_it_is_cut():
    body = f"# ADR-0007: Cents\n\n## Context\n{'Long. ' * 1200}\n\n## Decision\nNever use floats.\n"
    rules = repo(**{"docs__adr__0007-cents.md": body})
    rule = rules.rule("ADR-7")
    assert rule.cut and "Never use floats." in rule.text and rule.text.startswith("# ADR-0007")
    assert len(rule.text) <= MAX_TEXT + 2
    one_line = f"## INV-001 — Title\n{'x' * 50 + ' end. '}" + "word " * 2000
    assert len(resolves("INV-001", **{"docs__i.md": one_line}).text) > 1000
    pack = chained(prompt(constraints="- ADR-0007"))
    program.check([pack], rules)
    assert problems(pack) == [] and "ADR-0007 is long" in str(pack.notes[0])
    assert "docs/adr/0007-cents.md:1" in str(pack.notes[0])


@pytest.mark.parametrize("settings, why", [
    ("registries = 5", "`registries` is a list"), ('registries = "policy/**"', "`registries` is a list"),
    ("registries = [", "not valid TOML"),
])  # fmt: skip
def test_settings_that_cannot_be_read_are_an_error(settings, why):
    with pytest.raises(ValueError, match=why):
        _ = repo(**{".swarm__packs.toml": settings, "docs__a.md": "x"}).rules


def git(root, *args):
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *me, *args], cwd=root, check=True, capture_output=True)


def test_a_clone_with_a_name_that_is_no_text(tmp_path):
    root = tmp_path / "r"
    (root / "docs").mkdir(parents=True)
    with open(bytes(root / "docs") + b"/caf\xe9.md", "wb") as f:
        f.write(b"- INV-001: the caf\xe9 is closed\n")
    (root / "docs" / "link.md").symlink_to("/etc/passwd")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x")
    for found in (Repository.at(str(root)), Repository.cloned(f"file://{root}", "main", "r")):
        assert found.rule("INV-001") and not found.has("docs/link.md")
    with pytest.raises(OSError, match="/nowhere"):
        Repository.at("/nowhere")
    stays = tmp_path / "a clone"
    assert Repository.cloned(f"file://{root}", "main", "r", to=str(stays)).rule("INV-001")
    assert (stays / "docs" / "link.md").is_symlink()


def test_the_token_goes_to_git_and_on_no_command_line(tmp_path, monkeypatch):
    seen = tmp_path / "seen"
    fake = tmp_path / "git"
    fake.write_text(f'#!/bin/sh\necho "$@" > {seen}\nenv | grep GIT_CONFIG >> {seen}\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    with pytest.raises(OSError, match="cannot clone acme/app"):
        Repository.cloned("http://forgejo/acme/app.git", "integration", "acme/app", "s3cret")
    said = seen.read_text().splitlines()
    assert "s3cret" not in said[0] and any("Authorization: Basic" in x for x in said[1:])


# --- a program ----------------------------------------------------------------------------------


def test_an_adr_is_used_in_a_range_and_as_the_last_word():
    head = "adrs:\n  ADR-0002: A\n  ADR-0003: B\n  ADR-0004: C\n"
    pack = chained(prompt(constraints="- ADR-0002 to ADR-0004"), head=head)
    program.check([pack], repo())
    assert problems(pack) == []
    body = "---\nadrs:\n  ADR-0002: A\n---\n# R\n**P1 · Ledger.** Do. *Accept:* `test_a`, as in ADR-0002\n"
    pack = forms.read("p.md", body)
    program.check([pack], repo())
    assert problems(pack) == []


def test_a_later_pack_without_any_gate_leaves_them_all_out():
    one = chained(prompt(), head="number: 1\nprogram: x\n")
    text = "---\npack: q\nprogram: x\nnumber: 2\n---\n" + prompt(
        accept="Tests: none\n\nCI gates: none"
    )
    two = forms.read("q.md", text + END)
    program.check([one, two], repo())
    assert "leaves out lint (p.md), unit (p.md), e2e (p.md)" in problems(two)[0]


def test_a_gate_that_is_not_in_the_headers_list():
    pack = chained(prompt(accept="Tests: none\n\nCI gates: lint, types"))
    program.check([pack], repo())
    assert problems(pack) == ["p.md:18: gate types is not in the header's list"]


def test_an_assigned_number_without_a_title_that_exists_is_a_note():
    pack = chained(prompt(constraints="- ADR-0002"), head="adrs: [ADR-0002]\n")
    program.check([pack], repo(**{"docs__adr__0002-queue.md": "# ADR-0002: One queue\n"}))
    assert problems(pack) == []
    assert "ADR-0002 exists in acme/app: docs/adr/0002-queue.md:1 “One queue”" in str(pack.notes[0])


@pytest.mark.parametrize("there, new, why", [
    # every directory counts for itself, and a pair is one
    ([], ["db/migrations/0004_a.up.sql", "db/migrations/0004_a.down.sql"], ""),
    (["accounts/migrations/0009_n.py", "ledger/migrations/0001_i.py"],
     ["ledger/migrations/0002_c.py", "stats/migrations/0001_i.py"], ""),
    (["db/migrations/0009_x.sql"], ["services/b/migrations/0003_z.sql"], ""),
    (["db/migrations/0004_ledger.sql", "db/migrations/meta/0004_snapshot.json",
      "tests/fixtures/migrations/9999_bad.sql"], ["db/migrations/0004_ledger.sql",
                                                  "db/migrations/0005_b.sql"], ""),
    (["database/migrations/2026_01_01_000000_users.php"],
     ["database/migrations/2026_02_02_000000_ledgers.php"], ""),
    (["database/migrations/2026_03_01_000000_users.php"],
     ["database/migrations/2026_02_02_000000_ledgers.php"], "migrations rise"),
    (["prisma/migrations/20260601000000_users/migration.sql"],
     ["prisma/migrations/20250101000000_ledger/migration.sql"], "migrations rise"),
    (["db/migration/V7__users.sql"], ["db/migration/V7__ledger.sql"],
     "migration number 7 is taken by db/migration/V7__users.sql"),
    (["db/migration/V7__users.sql"], ["db/migration/V7_1__ledger.sql"], ""),
    (["db/migrate/20260601000000_users.rb"], ["db/migrate/20250101000000_x.rb"], "migrations rise"),
    ([], ["db/migrations/0004_a.sql", "db/migrations/0004_b.sql"], "number 4 is taken by 0004_a.sql"),
])  # fmt: skip
def test_the_order_of_migrations(there, new, why):
    pack = chained(prompt(note="Writes " + " and ".join(f"`{p}`" for p in new)))
    program.check([pack], Repository("acme/app", there, lambda path: ""))
    assert any(why in p for p in problems(pack)) if why else problems(pack) == []


@pytest.mark.parametrize("listed, why", [
    ("[0005_b.sql]", ""), ("[5]", ""), ("[db/migrations/0002_b.sql]", "migrations rise"),
    ("[0004]", "migration number 4 is taken by db/migrations/0004_a.sql"), ("[later]", "is no migration"),
])  # fmt: skip
def test_the_migrations_a_header_lists(listed, why):
    pack = chained(prompt(), head=f"migrations: {listed}\n")
    program.check([pack], Repository("acme/app", ["db/migrations/0004_a.sql"], lambda path: ""))
    assert any(why in p for p in problems(pack)) if why else problems(pack) == []


def test_a_pack_for_another_repository_than_the_one_looked_up_is_a_note():
    pack = chained(prompt(), head="repository: acme/billing\n")
    check.elsewhere([pack], repo("app"))
    assert "it is for acme/billing, and its IDs were looked up in app" in str(pack.notes[0])
    pack = chained(prompt(), head="repository: Acme/App\n")
    check.elsewhere([pack], repo("app"))
    assert pack.notes == []


# --- time ------------------------------------------------------------------------------------------


def test_no_line_makes_the_check_slow():
    """A line that is no prose costs at most a moment; a longer one is not read."""
    n = forms.MAX_LINE
    lines = ["# a" + " " * (n - 9) + "b", "#" * n, "a/" * (n // 2), "A-" * (n // 2), "`" * n,
             "INV-1 to " * (n // 9), "*" * n, "| " * (n // 2), "test_" * (n // 5), "INV-1/" * (n // 6),
             "migrations/" * (n // 11), "a::" * (n // 3)]  # fmt: skip
    start = time.process_time()
    for line in lines:
        accept = f"Tests: {line}\n\nCI gates:\n- {line}"
        pack = chained(prompt(constraints=line, accept=accept, note=line))
        short = line[:4000]
        files = {"docs__a.md": short, "docs__adr__0001-a.md": f"# {short}\n{short}"}
        program.check([pack], repo(**files))
    assert time.process_time() - start < 20
    pack = chained(prompt(note="x" * (n + 1)))
    assert any(p.startswith("p.md:22: a line of 10001 characters") for p in problems(pack))


# --- what a second reading found ----------------------------------------------------------


def plain_pack(accept, more=""):
    return forms.read("p.md", f"# T\n\n## One\nx\n\n### Acceptance\n{accept}\n{more}")


def test_what_is_commented_out_is_not_read():
    text = (
        "# T\n\n## One\nx <!-- a word --> y\n\n<!-- not yet:\n## Two\nDrop the old table.\n-->\n\n"
        "## Three\n`<!--` opens a comment.\n\n```html\n<!-- shown -->\n```\nz\n"
    )
    pack = forms.read("p.md", text)
    assert [(p.title, p.line) for p in pack.prompts] == [("One", 3), ("Three", 11)]
    assert "Drop" not in pack.prompts[0].text and "a word" not in pack.prompts[0].text
    assert "<!-- shown -->\n```\nz" in pack.prompts[1].text and not pack.problems
    assert [n.line for n in pack.notes if "commented out" in n.message] == [4, 6]
    row = "**P1 · One.** x. *Accept:* `test_a`.\n<!--\n**P2 · Two.** y. *Accept:* `test_b`.\n-->\n"
    assert [p.number for p in forms.read("p.md", row).prompts] == ["P1"]
    pack = chained(prompt(accept="Tests: `test_a`\n<!-- later: `test_b` -->\n\nCI gates: lint"))
    assert names(pack.prompts[0].tests) == ["test_a"] and not pack.problems
    pack = forms.read("p.md", "# T\n\n## One\nx\n\n<!-- later\n## Two\ny\n")
    assert problems(pack) == [
        "p.md:6: this comment (<!--) is never closed: everything below it would be left out"
    ]


@pytest.mark.parametrize("mark", ["1. ", "- ", "10) ", "    ", "* "])
def test_a_fence_on_the_line_of_a_list_item_is_one(mark):
    inner = " " * len(mark)
    block = f"{mark}```sh\n{inner}## no heading\n{inner}make a\n{inner}```\n"
    pack = forms.read("p.md", f"# T\n\n## One\n{block}\n## Two\n{block}\n## Three\nx\n")
    assert [p.title for p in pack.prompts] == ["One", "Two", "Three"] and not pack.problems


def test_numbered_sections_are_the_same_sections():
    six = ["Goal", "You will need", "Steps", "Expected", "If it fails", "Acceptance"]
    text = "# A slug\n\n" + "".join(f"## {i}. {n}\n- `test_a`\n\n" for i, n in enumerate(six, 1))
    pack = forms.read("p.md", text)
    assert (pack.form, len(pack.prompts), problems(pack)) == ("six-part", 1, [])
    assert names(pack.prompts[0].tests) == ["test_a"]
    pack = forms.read("p.md", "# T\n\n## One\nx\n\n### 5. Acceptance criteria\n- `test_a`\n")
    assert names(pack.prompts[0].tests) == ["test_a"]
    seven = prompt()
    for i, name in enumerate(
        [
            "Context",
            "Objective",
            "Constraints",
            "Steps",
            "Acceptance Criteria",
            "Out-of-scope",
            "Idempotency Note",
        ],
        1,
    ):
        seven = seven.replace(f"### {name}\n", f"### {i}. {name}\n")
    assert not chained(seven).problems


@pytest.mark.parametrize("lead", ["- [ ] ", "1. ", "* ", "2) "])
def test_rows_of_a_charter_may_be_a_list(lead):
    pack = forms.read(
        "p.md",
        f"# Round 3\n\n## Rows\n{lead}**P1 · The report.** Write it. *Accept:* "
        f"`test_a`.\n{lead}**P2 · The command.** Print it. *Accept:* `test_b`.\n",
    )
    assert pack.form == "charter" and not pack.problems
    assert [(p.number, names(p.tests)) for p in pack.prompts] == [
        ("P1", ["test_a"]),
        ("P2", ["test_b"]),
    ]


def test_a_row_of_an_unknown_kind_is_a_problem_and_not_text():
    pack = forms.read(
        "p.md",
        "**P1 · The report.** Write it. *Accept:* `test_a`.\n\n"
        "**Q1** The API.\n*Accept:* `test_c`.\n",
    )
    assert names(pack.prompts[0].tests) == ["test_a"]
    assert problems(pack) == ["p.md:3: looks like a row, but is not written **Q1 · title.**"]
    pack = forms.read("p.md", "# R\n\n## Rows\n**P1** · The report. *Accept:* `test_a`.\n")
    assert pack.form == "charter"
    assert problems(pack) == ["p.md:4: looks like a row, but is not written **P1 · title.**"]


@pytest.mark.parametrize("line, gates, said", [
    ("lint, unit, and e2e", ["lint", "unit", "e2e"], ""),
    ("none — docs only", [], ""), ("all — as ever", ["lint", "unit", "e2e"], ""),
    ("lint, unit; all green", ["lint", "unit"], ""),
    ("`lint` — ruff, `unit` — pytest, not the slow ones", ["lint", "unit"], "“not the slow ones”"),
    ("all but `e2e`", [], "“all but `e2e`”: name the gates, not those that are left out"),
    ("`lint`, `unit`, not `e2e`", ["lint", "unit"], "“not `e2e`”: name the gates"),
    ("lint and unit must pass", ["lint"], "not a gate's name: unit must pass"),
    ("`Unit tests`, lint", ["Unit tests", "lint"], ""),
])  # fmt: skip
def test_gates_are_not_made_of_the_words_around_them(line, gates, said):
    pack = chained(prompt(accept=f"Tests: none\n\nCI gates: {line}"))
    assert names(pack.prompts[0].gates) == gates
    assert [said in p for p in problems(pack)] == ([True] if said else [])


@pytest.mark.parametrize(
    "accept, tests",
    [
        (f"- {A} passes\n- test_two passes", [A, "test_two"]),
        (f"Then {A} passes, and so does {B}.", [A, B]),
        ("Tests: `test_a`, test_b", ["test_a", "test_b"]),
        ("Tests: test_a, test_b, and test_c", ["test_a", "test_b", "test_c"]),
        ("Tests: none — docs only", []),
        (
            "Tests: `test_a`\n\nRegression tests:\n- test_b\n- test_c",
            ["test_a", "test_b", "test_c"],
        ),
        (
            "Tests: `test_a`\n\nWhat stays green:\n- test_b\n- test_c",
            ["test_a", "test_b", "test_c"],
        ),
        (f"Tests:\n- Add {A}", [A]),
        (f"```\nTests:\n- {A}\n- {B}\n```", [A, B]),
        ("Tests: `test_a` — takes over what test_old did", ["test_a"]),
    ],
)
def test_a_test_without_backticks_is_not_lost(accept, tests):
    pack = plain_pack(accept)
    assert sorted(names(pack.prompts[0].tests)) == sorted(tests) and not pack.problems


@pytest.mark.parametrize("opens, ends", [
    ("**Acceptance:**", "**Rollback:**"), ("Acceptance:", "Out of scope:"),
    ("### Acceptance", "**Rollback.** x"), ("**Acceptance Criteria.**", "**Non-goals:**"),
])  # fmt: skip
def test_the_label_of_another_part_ends_the_acceptance(opens, ends):
    pack = forms.read(
        "p.md",
        f"# T\n\n## One\nx\n\n{opens}\n- `test_a`\n\n{ends}\nDelete `tests/test_legacy.py`.\n",
    )
    assert names(pack.prompts[0].tests) == ["test_a"] and not pack.problems
    # a label that nobody knows may stand above more of the same: nothing below it is lost
    pack = forms.read(
        "p.md", f"# T\n\n## One\nx\n\n{opens}\nNote: run it with -q\nTests: `test_a`\n"
    )
    assert names(pack.prompts[0].tests) == ["test_a"]


def test_a_setting_is_read_or_it_is_a_problem():
    pack = forms.read(
        "p.md",
        "# T\n\n## One\nEngine: codex (the ledger is hard)\nRepository: acme/api\n"
        "\nx\n\n## Two\nRole: backend\nSize: S\nEngine: claude — needs care\n\ny\n\n"
        "## Three\nEngine: codex | Model: gpt-5.2-codex\n\nz\n",
    )
    assert [(p.engine, p.repository, p.model) for p in pack.prompts] == [
        ("codex", "acme/api", ""),
        ("claude", "", ""),
        ("codex", "", "gpt-5.2-codex"),
    ]
    assert not pack.problems
    pack = forms.read(
        "p.md",
        "# T\n\n## One\nRole: senior backend engineer\nModel: Opus 4.5\n"
        "Engine: claude\n\nx\n\n## Two\nModel: the ledger as one table per tenant.\n",
    )
    assert problems(pack) == [
        "p.md:4: no role `senior backend engineer`: one of backend, frontend, review, triage",
        "p.md:5: no model's name: `Opus 4.5` (its ID, like claude-opus-5)",
    ]
    assert pack.prompts[0].engine == "claude" and pack.prompts[1].model == ""
    row = forms.read("p.md", "**P1 · One.** x. *Accept:* `test_a`.\nEngine: codex\n").prompts[0]
    assert row.engine == "codex"
    # a line of tests is no setting, whatever stands below it
    pack = forms.read("p.md", "# T\n\n## One\nAcceptance: `test_a`\nEngine: claude\n")
    assert names(pack.prompts[0].tests) == ["test_a"]


@pytest.mark.parametrize("line, ids", [
    ("INV-001 - INV-004", ["INV-001", "INV-002", "INV-003", "INV-004"]),
    ("INV-001-004", ["INV-001", "INV-002", "INV-003", "INV-004"]),
    ("INV-001–003, ADR-2", ["INV-001", "INV-002", "INV-003", "ADR-2"]),
    ("INV-8 to 11 and ADR-2", ["INV-8", "INV-9", "INV-10", "INV-11", "ADR-2"]),
    ("INV-003 — 5 retries at most", ["INV-003"]),
    ("INV-003 — 100 % of the entries balance", ["INV-003"]),
    ("ADR-0002 — 2024-05-01, one table per tenant", ["ADR-0002"]),
    ("INV-3 — 7 retries", ["INV-3"]), ("INV-003 to 500 ms", ["INV-003"]),
])  # fmt: skip
def test_a_range_is_one_only_when_it_is_written_as_one(line, ids):
    pack = chained(prompt(constraints=f"- {line}"))
    assert sorted(names(pack.prompts[0].constraints)) == sorted(ids) and not pack.problems


def test_a_plain_prompt_names_its_constraints_like_any_other():
    pack = forms.read(
        "p.md", "# T\n\n## One\nKeeps ADR-7.\n\n### Constraints\n- SEC-API-3\n- No floats, ever.\n"
    )
    assert names(pack.prompts[0].constraints) == ["ADR-7", "SEC-API-3"]
    assert problems(pack) == ["p.md:8: a constraint is named by its ID only: No floats, ever."]
    pack = chained(prompt(constraints="| ID | Rule |\n|---|---|\n| INV-001 | none |"))
    assert names(pack.prompts[0].constraints) == ["INV-001"] and not pack.problems


def test_a_number_given_twice_in_the_header_is_a_problem():
    pack = forms.read(
        "p.md",
        "---\npack: p\nadrs:\n  ADR-0002: One ledger table\n"
        "  ADR-0002: Money in cents\n---\n# T\n\n## One\nWrite ADR-0002.\n",
    )
    assert "p.md:5: `ADR-0002` is here twice, first in line 4" in problems(pack)
    assert pack.adrs["ADR-0002"][0] == "One ledger table"


def test_smaller_things_of_the_second_reading():
    used = "# T\n\nRun each prompt in order; the screens are in Figma.\n\n## One\nx\n"
    assert forms.read("p.md", used).form == "plain"
    pack = chained(
        prompt().replace("### Context\nc\n", "### Context\n\n**Background:** the ledger\n")
    )
    assert not pack.problems
    six = "".join(
        f"### {n}\n{n}\n\n"
        for n in ["Goal", "You will need", "Steps", "Expected", "If it fails", "Acceptance"]
    )
    pack = forms.read("p.md", f"# T\n\n## First\n{six}# Part 2\nMind the lock.\n\n## Second\n{six}")
    assert [p.title for p in pack.prompts] == ["First", "Second"]
    assert ["Mind the lock." in p.text for p in pack.prompts] == [False, True]
    end = END.replace(
        "- [ ] done\n", "- [ ] `lint` is green\non every branch\n\nAsk the owner too.\n"
    )
    pack = chained(prompt(), end=end)
    assert names(pack.checklist) == ["`lint` is green on every branch"]
    assert any("no item of the checklist" in n.message for n in pack.notes)


@pytest.mark.parametrize("text, ids", [
    ("ADR-2024-003 to ADR-2024-005", ["ADR-2024-003", "ADR-2024-004", "ADR-2024-005"]),
    ("ADR-2024-003..005", ["ADR-2024-003", "ADR-2024-004", "ADR-2024-005"]),
    ("ADR-2024-003/004", ["ADR-2024-003", "ADR-2024-004"]),
    ("ADR-2024-003, 004 and 007", ["ADR-2024-003", "ADR-2024-004", "ADR-2024-007"]),
])  # fmt: skip
def test_numbers_with_their_year_are_written_out(text, ids):
    assert ids_in(text) == ids


# --- the last reading ----------------------------------------------------------------------


@pytest.mark.parametrize("accept, tests, gates, said", [
    ("Tests: `TestPost`, `TestPost/zero_amount`, `TestPost/two_currencies`\nCI gates: lint",
     ["TestPost", "TestPost/zero_amount", "TestPost/two_currencies"], ["lint"], []),
    ("Tests: `tests/ledger.rs::posts_once`, `ledger::tests::rejects_zero`\nCI gates: lint",
     ["tests/ledger.rs::posts_once", "ledger::tests::rejects_zero"], ["lint"], []),
    ("Tests: `LedgerTest#postsOnce`, `LedgerTest.balances`\nCI gates: lint",
     ["LedgerTest#postsOnce", "LedgerTest.balances"], ["lint"], []),
    (f"Tests: `{A}`, `the ledger balances`\nCI gates: lint", [A], ["lint"],
     ["not an exact test name: `the ledger balances`"]),
    (f"Tests: `{A}` shows that `Ledger.post` rounds\nCI gates: lint", [A], ["lint"], []),
    (f"Tests: `{A}` — `Ledger.post`, `Ledger.sum`\nCI gates: lint", [A], ["lint"], []),
    (f"Tests: `{A}`\n\nCI gates: `lint`. Also `smoke`, new here.", [A], ["lint"], ["is `smoke` a gate?"]),
    (f"Tests: `{A}`\n\nCI gates: `lint`. Then comes `unit`.", [A], ["lint"], ["is `unit` a gate?"]),
    (f"Tests: `{A}`\n\nCI gates: `lint`. It goes to `integration`.", [A], ["lint"], []),
    # a bold word that begins an item is text of the acceptance
    (f"- **Idempotency**: twice posts once\n- **Rollback**: `{B}` drops it\n- Tests: `{A}`\n- CI gates: lint",
     [B, A], ["lint"], []),
])  # fmt: skip
def test_no_name_beside_another_is_dropped(accept, tests, gates, said):
    pack = chained(prompt(accept=accept))
    assert sorted(names(pack.prompts[0].tests)) == sorted(tests)
    assert names(pack.prompts[0].gates) == gates
    found = problems(pack)
    assert len(found) == len(said) and all(why in f for why, f in zip(said, found, strict=True)), (
        found
    )
    if "`integration`" in accept:
        assert any("`integration` is not read as a gate" in str(n) for n in pack.notes)


@pytest.mark.parametrize("line, ids, said", [
    ("INV-9–12", ["INV-9", "INV-10", "INV-11", "INV-12"], False),
    ("INV-98–102", ["INV-98", "INV-99", "INV-100", "INV-101", "INV-102"], False),
    ("INV-1, INV-9-12", ["INV-1"], True), ("INV-001, -002, -003", ["INV-001"], True),
    ("INV-001; 002; 003", ["INV-001"], True), ("INV-001 — at most 3 retries", ["INV-001"], False),
    ("INV-001 — 3 retries at most", ["INV-001"], False), ("INV-001 (since 2024)", ["INV-001"], False),
    ("SEC-1.2", ["SEC-1.2"], False), ("SEC-1.1 to SEC-1.3", ["SEC-1.1", "SEC-1.3"], True),
    ("INV-001 — ADR-0004 says how", ["INV-001", "ADR-0004"], False),
    ("ADR-0012-2fa-with-totp.md", ["ADR-0012"], False), ("ADR-0012.", ["ADR-0012"], False),
])  # fmt: skip
def test_every_id_of_a_line_is_read_or_it_says_so(line, ids, said):
    pack = chained(prompt(constraints=f"- {line}"))
    assert names(pack.prompts[0].constraints) == ids
    assert bool(problems(pack)) is said, problems(pack)


def test_an_id_with_a_dot_is_no_part_of_another():
    rules = repo(docs__security_md="").without([])
    rules = Repository(
        "a",
        {"docs/security.md": ""},
        lambda path: "- SEC-1.1: Passwords are hashed.\n- SEC-1.2: Tokens end.\n",
    )
    assert rules.rule("SEC-1.2").text.endswith("Tokens end.") and rules.rule("SEC-1") is None


@pytest.mark.parametrize("text", [
    HEAD.format("") + "## Prompt 1\n\n### Context\n\n### Objective\n\n### Constraints\n" + END,
    "### Goal\n\n### You will need\n\n### Steps\n\n### Expected\n\n### If it fails\n\n### Acceptance\n",
])  # fmt: skip
def test_an_empty_skeleton_is_read(text):
    assert any("is empty" in p for p in problems(forms.read("p.md", text)))


def test_a_line_of_backticks_takes_no_time():
    start = time.process_time()
    for line in (
        "`" * 9000,
        "`" * 4500 + " <!-- " + "`" * 4400,
        "` `` " * 1800 + "<!--",
        "`a" * 4500,
    ):
        forms.read("p.md", f"# T\n{line}\n\n## 1. A\nEngine: {line}\n{line} <!-- x -->\n")
    assert time.process_time() - start < 5
    assert markdown.CODE.findall("``a`b`` and `c`, ``d`") == [("``", "a`b"), ("`", "c")]


# --- nothing that looks like something the reader knows is passed over ---------------------


def told(text, **files):
    """(problems, notes, pack) after the last look, `line: message`."""
    pack = forms.read("p.md", text)
    program.check([pack], repo(**(files or {"docs__invariants.md": RULES})))
    lines = [[f"{p.line}: {p.message}" for p in found] for found in (pack.problems, pack.notes)]
    return *lines, pack


RULES = "- INV-001: No amount is a float.\n- INV-002: An entry stays.\n- INV-003: One tenant.\n- INV-004: Cents.\n"
FRONT = "---\nengine: claude\nrepository: swarm/app\n---\n"


def task(body, front="", accept="- `test_x` passes\n- Gates: `lint`"):
    return f"{front}# Work\n\nText.\n\n## One\n\n{body}\n\n### Acceptance\n\n{accept}\n"


@pytest.mark.parametrize("body, what", [
    ("The task.\n\nEngine:\ncodex", "the engine “codex” stands"), ("The task.\n\n**Engine:**\n\n- Codex", "the engine “codex” stands"), ("The task.\n\n(engine: codex)", "the engine “codex” stands"),
    ("The task.\n\n[engine: codex]", "the engine “codex” stands"), ("The task.\n\nRun with Codex.", "the engine “codex” stands"), ("The task.\n\nThe engine is codex.", "the engine “codex” stands"),
    ("The task.\n\nEngine: codex because it is a long and hard one", "the engine “codex” stands"), ("The task.\n\n```yaml\nname: x\nmodel: gpt-5\n```", ""),
    ("The task.\n\n```yaml\ncolour: red\n```", ""),
    ("The task.\n\nEngine：codex", "the engine “codex” stands"),
    ("It stays on this machine.\n\nEngine: local", "the engine “local” stands where it is not read: write `Engine: local` right"),
    ("Depends on: the merge of prompt 3\nEngine: local", ""),  # a label that is none of ours ends nothing
    ("*Size S*\n\nEngine: codex", "the engine “codex”"), ("The task.\n\n**Engine:** codex", "the engine “codex”"),
    ("Text.\n\n| Engine | codex |\n|---|---|", "the engine “codex”"), ("Text.\n\n> Engine: codex", "the engine “codex”"),
    ("Text.\n\nEngine — codex", "the engine “codex”"), ("Text.\n\nengine codex", "the engine “codex”"),
    ("Text. Model: claude-opus-5", "the model “claude-opus-5”"), ("Text.\n\nLLM = claude-opus-5", "the model “claude-opus-5”"),
    ("Text.\n\nTarget repository: swarm/web", "the repository “swarm/web”"),
    ("Text.\n\nRepository: the web repository of the team", "the repository “the web repository of the team”"),
    ("Text.\n\nRuns on: codex", "the engine “codex”"),
    ("Text.\n\n```yaml\nengine: codex\nmodel: gpt-5\n```", "the engine “codex”"),
    # what holds anyway may be said again
    ("Text.\n\nEngine: claude", ""), ("Text.\n\nTarget repository: swarm/app", ""),
])  # fmt: skip
def test_a_setting_that_stands_too_low_is_a_problem(body, what):
    problems, notes, pack = told(task(body, FRONT))
    assert (len(problems), notes) == (bool(what), [])
    assert all(p.partition(": ")[2].startswith(what) for p in problems)
    if not what and "local" in body:
        assert pack.prompts[0].engine == "local"


@pytest.mark.parametrize("line, engine", [
    ("Engine: local only", "local"), ("Engine: local model", "local"), ("Engine: the local model", "local"), ("Engine: only local", "local"),
    ("Engine: must be local", "local"), ("Engine: this machine only", "local"), ("Engine: “local”", "local"), ("Engine for this prompt: local", "local"),
    ("Engine (required): local", "local"), ("Note: Engine: local", "local"), ("Engine: use codex", "codex"), ("Runs on: this machine", "local"),
    ("The engine must be local.", "local"), ("The engine is always local.", "local"), ("Engine: run it locally", "local"), ("Engine: not claude, only local", "local"),
    ("Engine: no hosted engine", "local"), ("Engine: `local`, `claude` is not allowed", "local"), ("Engine: never claude", "not claude"), ("Engine: anything but claude", "not claude"),
    ("Engine: Claude is not allowed here", "not claude"), ("```yaml\nengine: local only\n```", "local only"),
    # what holds anyway, or is another engine
    ("Engine: never codex", ""), ("Engine: only claude", ""), ("Engine: Claude, not codex", ""), ("Engine: a local Postgres, no other", ""), ("Engine: local-first sync", ""), ("Engine: local-only", "local"),
])  # fmt: skip
def test_an_engine_that_stands_too_low_is_a_problem_whatever_stands_beside_it(line, engine):
    problems, notes, _ = told(task(f"It touches customer data.\n\n{line}", FRONT))
    said = [re.sub(r"\d+: the engine “(.*?)” stands where .*", r"\1", p) for p in problems]
    assert (said, notes) == ([engine] if engine else [], [])


@pytest.mark.parametrize("line, what", [
    ("Model: must be gpt-5", "the model “gpt-5”"), ("Repository: only acme/web", "the repository “acme/web”"), ("Role: frontend only", "the role “frontend”"),
])  # fmt: skip
def test_another_setting_that_stands_too_low_is_a_problem_beside_a_word_too(line, what):
    problems, notes, _ = told(task(f"The task.\n\n{line}", FRONT))
    assert [what in p for p in problems] == [True] and notes == []


@pytest.mark.parametrize("line", [
    "Repository: `orders`, a class with `get` and `add`", "`engine: codex` in the file is refused.", "It logs the row (engine: codex).",
    "Because of the customer data:\n\n```yaml\nengine: codex\n```",
])  # fmt: skip
def test_what_may_be_a_setting_or_a_part_of_the_work_is_a_note(line):
    problems, notes, _ = told(task(f"The task.\n\n{line}", FRONT))
    assert problems == [] and "is not read: if this prompt is meant, write `" in " ".join(notes)


@pytest.mark.parametrize("table", [
    "| Prompt | Engine |\n|---|---|\n| One | codex |", "| Engine | Why |\n|---|---|\n| codex | it is a hard one |",
    "| Setting | Value |\n|---|---|\n| Engine | codex |", "| # | Engine |\n|---|---|\n| 1 | codex |\n| 2 | claude |",
])  # fmt: skip
def test_a_table_that_gives_a_prompt_its_engine_is_a_problem(table):
    problems, notes, _ = told(task(f"Do it.\n\n{table}", FRONT))
    assert [p.partition(" stands")[0] for p in problems] == ["15: the engine “codex”"], notes


@pytest.mark.parametrize("title, what", [
    ("One (engine: codex)", "the engine “codex” stands"), ("One [Engine: codex]", "the engine “codex” stands"), ("One — Engine: codex", "the engine “codex” stands"),
    ("The engine — how it starts", ""), ("One engine (claude) for all", ""), ("Models (engines and tools)", ""), ("Engine: claude", ""),
])  # fmt: skip
def test_a_setting_in_a_heading_is_a_problem(title, what):
    problems, notes, _ = told(task("Do it.", FRONT).replace("## One", f"## {title}"))
    assert ([p.partition(": ")[2][: len(what)] for p in problems], notes) == (
        [what] if what else [],
        [],
    )


def test_no_line_makes_the_closing_look_slow():
    n = forms.MAX_LINE
    for part in (
        "## a" + " " * (n - 20) + "b ",
        " (engine: ",
        "Engine: codex ",
        "lint, ",
        "gates (a, ",
        "the gate `a`, ",
        "—",
        "not local ",
        "(",
        "Respect INV-1 ",
        "test_a[1], ",
    ):
        # the processor's time: how busy the machine is says nothing of the patterns
        line, start = (part * n)[: n - 9], time.process_time()
        told(HEAD.format(f"{line}\n") + prompt(note=line, accept=f"{line}\n\nCI gates: lint") + END)
        assert time.process_time() - start < 1, part[:20]


SHOWN = "# Work\n\n{}\n\n## One\n\nDo it.\n\n### Acceptance\n\n- `test_x`\n\n## Two\nEngine: codex\n\nDo it.\n\n### Acceptance\n\n- `test_y`\n"


@pytest.mark.parametrize("above, said", [
    # a table of the prompts says what they are, or it is a problem
    ("| Prompt | Engine |\n|---|---|\n| 1 | local |\n| 2 | codex |", ""), ("| Prompt | Engine |\n|---|---|\n| One | claude |", "5: the engine “claude”"),
    ("| Prompt | Engine | Model |\n|---|---|---|\n| 2 | codex | gpt-5 |", "5: the model “gpt-5”"),
    ("| Prompt | Tool |\n|---|---|\n| all | claude |", "5: the engine “claude”"), ("| Prompt | Tool |\n|---|---|\n| all | codex |", ""),
    ("| Model | Price |\n|---|---|\n| claude-opus-5 | high |", ""),  # it is about models
    ("| Engine | codex |\n| Model | gpt-5 |", "3: the engine “codex”"),
    # the same repository, however it is written
    ("Repository: https://example.org/acme/app.git", ""), ("Repo: acme/web", "3: the repository “acme/web”"), ("Role: backend", ""),
    ("Role: review", "3: the role “review”"), ("Agents: codex", ""), ("The engine codex is fast.", ""), ("Engine codex", "3: the engine “codex”"),
    ("Model: `app/models/claude.py`", ""), ("Model: claude.py", ""), ("Repository: `app/repository.py`", ""),
])  # fmt: skip
def test_what_is_said_above_the_prompts_about_where_they_run(above, said):
    problems, _, _ = told(SHOWN.format(above))
    assert (
        problems[:1] == []
        if not said
        else problems[0].startswith(said + " stands where it is not read")
    )


def test_a_prompt_in_a_fence_is_text_and_an_example_in_it_is_none():
    text = "## Prompt 1 — One\n\n````markdown\nEngine: claude\n\n### Context\nc\n\nEngine: codex\n\n```yaml\nengine: codex\nrole: x\n```\n"
    rest = prompt().partition("### Objective")[2]
    problems, _, pack = told(HEAD.format("") + text + "### Objective" + rest + "````\n" + END)
    assert (pack.prompts[0].engine, len(problems)) == ("claude", 1) and problems[0].startswith(
        "13: the engine “codex”"
    )


@pytest.mark.parametrize("line, what", [
    ("> **R1 · Old.** Drop it.", "“R1 · Old. Drop it.” is quoted or struck out: not read"),
    ("~~**R1 · Old.** Drop it.~~", "“R1 · Old. Drop it.” is quoted or struck out: not read"),
    ("> ## Prompt 1 — Old", "“Prompt 1 — Old” is quoted or struck out: not read"), ("> The team said: soon.", ""),
])  # fmt: skip
def test_a_prompt_that_is_quoted_or_struck_out_is_a_note(line, what):
    problems, notes, _ = told(task(f"Do it.\n\n{line}"))
    assert (problems, notes) == ([], [f"9: {what}"] * bool(what))


def test_a_setting_on_the_line_of_a_row_is_a_problem():
    problems, _, _ = told(
        "# Rows\n\n**R1 · The report.** Engine: codex. Write it. *Accept:* `test_x`.\n"
    )
    assert problems == [
        "3: the engine “codex” stands where it is not read: write `Engine: codex` right under the "
        "prompt's heading, or `engine: codex` in the header"
    ]


LOOKS = "these keys look like a header and are not read as one"


@pytest.mark.parametrize("above, what", [
    ("# Reports\n---\nengine: claude\nrepository: swarm/web\n---\n", f"2: {LOOKS}"),
    ("# Reports\n\n```yaml\nengine: claude\nmodel: claude-opus-5\n```\n", f"3: {LOOKS}"),
    ("# Reports\n---\nname: x\nnumber: 2\n---\n", f"2: {LOOKS}"), ("# Reports\n---\nFirst the table, then the page.\nengine: local\n---\n", ""),
    ("# Reports\n\n```toml\npack = \"x\"\n```\n", f"3: {LOOKS}"), ("# Reports\n\n```json\n{\"pack\": \"x\"}\n```\n", f"3: {LOOKS}"),
    ("# Reports\n\nEngine: claude\n", "3: the engine “claude” stands where it is not read"),
    ("# Reports\n\n| Engine | claude |\n|---|---|\n", "3: the engine “claude” stands where it is not read"),
    ("---\npack: {name: x, engine: local}\n---\n", "2: `pack` is one value, no list and no keys of its own"),
    ("---\npack: x\nnumber: [2]\n---\n", "3: `number` is one value"), ("---\npack: x\nmodel: [claude-opus-5]\n---\n", "3: `model` is one value"),
    ("---\npack: x\nrun:\n  engine: codex\n---\n", "3: `engine` stands inside `run`"), ("---\npack: x\nproduct: a\nprogram: b\n---\n", "4: `program`"),
    ("---\npack: x\nagent: codex\n---\n", "3: the engine “codex” stands where it is not read"),
    ("# Reports\n\n```text\npack: x\n```\n", f"3: {LOOKS}"), ("---\npack: x\nprompts: [One, Two]\n---\n", "3: "), ("---\npack: x\nprompts: 2\n---\n", "3: "),
    # read, or an example
    ("---\npack: x\nowner:\n  team: a\n---\n", ""), ("---\npack: x\nprompts: [One]\ngates:\n  lint: ruff check .\n---\n", ""), ("```yaml title=header\npack: x\nengine: claude\n```\n", ""), ("# Reports\n\n```yaml\nservices:\n  db: x\n```\n", ""),
    ("---\npack: x\nproduct: a\nprogram: a\n---\n", ""),
])  # fmt: skip
def test_a_header_is_read_or_it_is_a_problem(above, what):
    problems, _, _ = told(f"{above}\n## One\n\nDo it.\n\n### Acceptance\n\n- `test_x`\n")
    assert len(problems) == bool(what) and all(p.startswith(what) for p in problems)


def test_an_example_in_a_prompt_is_no_header():
    _, notes, pack = told(
        "## One\n\nWrite this file:\n\n```yaml\npack: x\nengine: codex\n```\n\n### Acceptance\n\n- `test_x`\n"
    )
    assert (pack.name, pack.engine, notes) == ("p", "", [])


@pytest.mark.parametrize("line, tests", [
    # one after the other, whatever stands between them
    ("test_a / test_b", 2), ("test_a + test_b", 2), ("test_a & test_b", 2), ("test_a test_b", 2), ("test_a (and test_b)", 2),
    ("test_a. Also test_b.", 2), ("tests/test_a.py: test_one, test_two", 3), ("TestLedger (test_a, test_b)", 3),
    ("test_a\n\ntest_b and test_c", 3), ("\n- test_a passes\n- also test_b passes", 2), ('"adds up", "refuses zero"', 2),
    ("\n- `tests/test_a.py`:\n- `test_b`", 2), ("\n\n  - `test_a`\n\n  - `test_b`", 2),
    # a problem that names what would be lost
    ("test_a to test_c", "test_c"), ("test_a … test_c", "test_c"), ("`test_a, `test_b`", "backtick"),
    ("`tests/test_a.py::test_old` is removed", "removed"), ("`test_one` (not `tests/test_a.py::test_two`)", "test_two"),
    ("~~`test_a`~~, `test_b`", "test_a"), ("test_a, tests::money", 2), ("test_a, test_b*", "test_b*"),
])  # fmt: skip
def test_every_test_of_a_list_is_read_or_named(line, tests):
    problems, _, pack = told(task("Do it.", accept=f"Tests: {line}\n\nCI gates: lint"))
    if isinstance(tests, int):
        assert (problems, len(pack.prompts[0].tests)) == ([], tests), names(pack.prompts[0].tests)
    else:
        assert problems and tests in problems[0]


@pytest.mark.parametrize("line, test", [
    ("- `cd api && pytest tests/test_a.py::test_one` passes", "tests/test_a.py::test_one"),
    ("- `PYTHONPATH=. pytest tests/test_a.py::test_one` passes", "tests/test_a.py::test_one"),
    ("- `$ pytest -q tests/test_a.py::test_one`", "tests/test_a.py::test_one"),
    ("- `docker compose run app pytest tests/test_a.py::test_one` is green", "tests/test_a.py::test_one"),
    ("- `./gradlew test --tests LedgerTest` passes", "LedgerTest"),
    ("- `bin/check tests/test_a.py::test_one` is green", ""),  # nobody knows what that runs
])  # fmt: skip
def test_a_test_in_a_command_counts_or_is_a_problem(line, test):
    problems, _, pack = told(task("Do it.", accept=line))
    assert names(pack.prompts[0].tests) == [test] * bool(test)
    assert problems == [] if test else "tests/test_a.py::test_one" in problems[0]


@pytest.mark.parametrize("accept, tests, what", [
    # a command that only reads a test's file, a test that goes, a function: none of them is asked for
    ("- `ruff check tests/test_b.py` is clean\n- `grep -c skip tests/test_b.py` is 0\n- `test_x`", ["test_x"], ""),
    ("- `pytest tests/test_a.py && ruff check tests/test_b.py`", ["tests/test_a.py"], ""),
    ("- `pytest tests/test_a.py && bin/check tests/test_b.py`", ["tests/test_a.py"], "tests/test_b.py stands in the acceptance and is not read"),
    ("- `test_x` passes; `tests/test_a.py::test_old` is removed", ["test_x"], ""),
    ("Tests: `test_x`; `tests/test_a.py::test_old` is removed", ["test_x"], "“`tests/test_a.py::test_old` is removed”: name the tests that have to pass"),
    ("- test_client() answers\n- `'adds up'` is shown\n- `test_x`", ["test_x"], ""), ("*test_x* and **test_y** pass", ["test_x", "test_y"], ""),
    ("- the tests::of_money hold", ["tests::of_money"], ""), ("Tests: `test_x` and the rest of `tests/test_a.py`", ["test_x", "tests/test_a.py"], ""),
    ("Tests: tests/test_a.py::test_one, tests/test_b.py::test_two pass", ["tests/test_a.py::test_one", "tests/test_b.py::test_two"], ""),
    ("**Tests** `test_x`", ["test_x"], ""), ("CI gates: `lint` (lint of the whole tree)\n\n- `test_x`", ["test_x"], ""),
    # what is no name in a list of tests
    ("Tests: `app/x.py` only", [], "names no exact test: `app/x.py` only"), ("Tests: `test_x`, `app/x.py`", ["test_x"], "not an exact test name: `app/x.py`"),
    ("Tests: `pytest -k 'not slow'`", [], "`pytest -k 'not slow'` leaves tests out"), ("Tests: the ones of prompt 1", [], "not an exact test name: the ones of prompt 1"),
    ("- the test `adds up` passes\n- `test_x`", ["test_x"], "`adds up` is not an exact test name"), ("- the test `make test` runs is `test_x`", ["test_x"], ""),
    ("- whatever test_slow says\n- `test_x`", ["test_x"], "is test_slow a test that has to pass?"), ("- the page loads — whatever test_slow says\n- `test_x`", ["test_x"], ""),
    ("- tests/test_*.py passes", [], "not an exact test name: tests/test_*.py"), ("- test_a to test_c pass", ["test_a", "test_c"], "write every test of this range out"),
    # two in one code span are two, and none of them is read
    ("Tests: test_a[1], test_a[2]", ["test_a[1]", "test_a[2]"], ""), ("Tests: test_a[x, y]", ["test_a[x, y]"], ""),
    ("Tests: `test_a[1], test_a[2]`", [], "names no exact test: `test_a[1], test_a[2]`"), ("- `tests/test_a.py -k one` passes\n- `test_x`", ["test_x"], "tests/test_a.py stands"),
    ("- `test_x`\n- `post(test_db, 3)` is 3", ["test_x"], ""),
])  # fmt: skip
def test_the_tests_an_acceptance_asks_for(accept, tests, what):
    problems, _, pack = told(task("Do it.", accept=accept))
    assert (names(pack.prompts[0].tests), len(problems)) == (tests, bool(what)), problems
    assert all(p.startswith(f"11: {what}") for p in problems)


@pytest.mark.parametrize("line, lost", [
    ("Checks: lint, contract", "lint contract"), ("Required checks — lint", "lint"), ("CI-Checks: lint", "lint"), ("Pipeline: lint, contract", "lint contract"),
    ("CI gates → lint", "lint"), ("gates=lint", "lint"), ("CI gates are lint and contract", "lint contract"), ("All of lint, unit and contract are green.", "lint unit contract"),
    ("- lint", "lint"), ("Gates: unit. lint.", "lint"),
    # the word is no gate here
    ("The disk is full.", ""), ("- Types: the money type is exact", ""), ("- `Ledger adds up` (contract)", ""), ("- `Ledger adds up` (contract, unit)", ""), ("Lint the whole tree by hand.", ""),
])  # fmt: skip
def test_a_known_gate_alone_or_in_a_list_is_read_or_a_problem(line, lost):
    front = "---\npack: p\ngates: [lint, unit, contract, types, full]\n---\n"
    problems, notes, _ = told(task("Do it.", accept=f"- `test_x`\n\n{line}", front=front))
    assert ([p.split()[1] for p in problems], notes) == (lost.split(), []), problems


@pytest.mark.parametrize("line, lost", [
    ("gates lint, unit.", "lint unit"), ("gates lint and unit are green.", "lint unit"), ("gate lint", "lint"), ("the lint gate is green", "lint"),
    ("the lint gate and the unit gate are green", "lint unit"), ("the lint, unit and types gates are green", "lint unit types"), ("CI job unit is green", "unit"),
    ("the unit job is green", "unit"), ("required checks lint, unit", "lint unit"), ("unit, lint: green", "unit lint"), ("checks: lint, unit", "lint unit"),
    ("the gates are green.", ""), ("gates as before.", ""), ("the quality gate is green.", ""), ("the merge gate stays closed.", ""),
])  # fmt: skip
def test_a_usual_gate_without_backticks_is_a_problem_where_no_header_lists_it(line, lost):
    charter = f"# The program\n\n**R1 · One.** Do it. *Accept:* `test_x`; {line}\n"
    for text in (charter, task("Do it.", accept=f"- `test_x`\n- {line}")):
        problems, notes, pack = told(text)
        assert ([p.split()[1] for p in problems], notes) == (lost.split(), []), problems
        assert pack.prompts[0].gates == []


@pytest.mark.parametrize("line", [
    "The gate `contract` comes with prompt 2.", "The CI gate `contract` may be missing.", "Gate `contract` does not exist yet; prompt 2 adds it.",
    "The gate `contract` is not needed.", "The gate `contract` opens at nine.", "The gate `contract` comes later, the gate `lint` is green.",
])  # fmt: skip
def test_a_gate_the_acceptance_only_speaks_of_is_not_asked_for_and_a_note(line):
    problems, notes, pack = told(task("Do it.", accept=f"- `test_x`\n- CI gates: `lint`\n\n{line}"))
    assert ({*names(pack.prompts[0].gates)}, problems) == ({"lint"}, [])
    [note] = notes
    assert "contract stands in the acceptance" in note and "if it has to pass, name it" in note


def test_other_words_behind_gates_may_be_names_and_are_a_note():
    problems, notes, _ = told(task("Do it.", accept="- `test_x`\n- gates drift and schema."))
    assert (problems, [note.split()[1] for note in notes]) == ([], ["drift", "schema"])


@pytest.mark.parametrize("line", [
    "The gate `contract` is green.", "Gate `contract` has to pass.", "The gates `contract` and `types` stay green", "CI gate `contract`, too.",
    "The gate `contract` is green, and the gate `later-one` comes with prompt 2.",
])  # fmt: skip
def test_a_gate_the_acceptance_says_has_to_pass_is_asked_for(line):
    problems, _, pack = told(task("Do it.", accept=f"- `test_x`\n- CI gates: `lint`\n\n{line}"))
    assert (names(pack.prompts[0].gates)[:2], problems) == (["lint", "contract"], [])


@pytest.mark.parametrize("body, accept, said", [
    # only what stands below a heading or beside a label is its own
    ("### Verification\n\nSee below.\n\n### Notes\n\n`test_y` is old.", "- `test_x`", []), ("**Tests:** see the acceptance.\n\nThe helper `test_y` is old.", "- `test_x`", []),
    ("**Tests:**\n\n- `test_y`", "- `test_x`", ["note test_y"]), ("### CI\n\nCI is green.", "- `test_x`", []), ("### CI gates\n\nlint, unit", "- `test_x`", ["problem lint, unit"]),
    ("**CI gates**\n\n- lint", "- `test_x`", ["problem lint"]),
])  # fmt: skip
def test_what_another_part_of_a_prompt_names(body, accept, said):
    front = "---\npack: p\ngates: [lint, unit]\n---\n"
    problems, notes, _ = told(task(body, front=front, accept=accept))
    found = [
        f"{kind} {t}" for kind, texts in (("problem", problems), ("note", notes)) for t in texts
    ]
    assert [re.sub(r"\d+: .* and it names ([^:]*):.*", r"\1", t) for t in found] == said


@pytest.mark.parametrize("gates, found, said", [
    ("`lint` (with ruff)", ["lint"], []), ("lint (ruff and mypy), unit", ["lint", "unit"], []), ("lint (lint of the whole tree)", ["lint"], []),
    ("lint (e2e comes with the next prompt)", ["lint"], ["note"]), ("lint (and e2e)", ["lint"], ["problem"]), ("lint (with e2e)", ["lint"], ["problem"]),
    ("lint (and contract)", ["lint"], ["problem"]), ("lint (e2e)", ["lint"], ["problem"]),
])  # fmt: skip
def test_a_gate_in_brackets(gates, found, said):
    pack = chained(prompt(accept=f"Tests: none\n\nCI gates: {gates}"))
    kinds = ["problem"] * len(pack.problems) + ["note"] * len(pack.notes)
    assert (names(pack.prompts[0].gates), kinds) == (found, said), (problems(pack), pack.notes)


@pytest.mark.parametrize("between, found, said", [
    *((one, ["lint", "unit"], []) for one in ("/", " / ", " + ", " & ", " | ", " then ", ", then ", " → ", " -> ", " or ", " plus ", " as well as ", " (ruff) + ")),
    # a verb explains the first; and nobody can tell what this is
    (" runs ", ["lint"], []), (" uses only ", ["lint"], []), (" = ", ["lint"], []), (" with ", ["lint"], ["is `unit` a gate in"]), (" before ", ["lint"], ["is `unit` a gate in"]),
])  # fmt: skip
def test_every_gate_of_a_list_is_read_whatever_stands_between(between, found, said):
    for accept in (f"CI gates: `lint`{between}`unit`", f"CI gates:\n\n- `lint`{between}`unit`"):
        pack = chained(prompt(accept=f"Tests: none\n\n{accept}"))
        assert names(pack.prompts[0].gates) == found
        assert [said[0] in str(p) for p in pack.problems] == [True] * len(said), problems(pack)


@pytest.mark.parametrize("accept, gates, what", [
    ("- CI gates — `lint`, `unit`", 2, ""), ("- CI gates `lint` and `unit` are green", 2, ""), ("- CI-Gates: lint", 1, ""),
    ("- Gates that must be green: `lint`", 1, ""), ("- `test_x`, gates: `lint`", 1, ""), ("- CI gates: `lint`\n- also `unit`", 1, "is `unit` a gate?"),
    ("CI gates:\n\n- `lint`:\n- `unit`", 2, ""), ("CI gates: `lint`\n\n  - `unit`", 2, ""),
    ("CI gates: `lint`\n\nThe gate `contract` must be green as well.", 2, ""),
    ("CI gates: lint, unit (and contract)", 2, "contract"), ("CI gates: `lint`\n\nThe `contract` gate too.", 1, "contract"),
    ("CI gates: `lint`\n\nThe `contract` gate is not needed.", 1, ""),  # a note
])  # fmt: skip
def test_a_gate_named_in_the_acceptance_is_read_or_a_problem(accept, gates, what):
    problems, _, pack = told(task("Do it.", accept=f"- `test_x`\n\n{accept}"))
    assert (len(pack.prompts[0].gates), len(problems)) == (gates, bool(what)), problems
    assert all(what in p for p in problems)


def test_a_gate_of_the_headers_list_is_missed_when_the_acceptance_only_mentions_it():
    accept = (
        "Tests: none\n\nCI gates: `lint`, `unit`\n\nWhen `e2e` is green as well, a person merges."
    )
    problems, _, _ = told(HEAD.format("") + prompt(accept=accept) + END)
    assert problems == [
        "20: e2e stands in the acceptance and is not read as a gate: name it behind `CI gates:`"
    ]


@pytest.mark.parametrize("line, bound, what", [
    ("INV-002 - 004", [2, 3, 4], ""), ("INV-002 -- INV-004", [2, 3, 4], ""), ("INV-002 up to and including 004", [2, 3, 4], ""),
    ("INV-002 thru INV-004", [2, 3, 4], ""), ("INV-002 ~ INV-004", [2, 3, 4], ""), ("INV-004 to INV-004", None, "runs backwards"),
    ("INV-002 → INV-004", None, "write every ID of this range out"), ("INV-002 ff.", None, "write every ID"),
    ("INV-002 onwards", None, "write every ID"), ("INV-00x", None, "INV-00x"), ("INV-*", None, "INV-*"),
    ("between INV-002 and INV-004", None, "write every ID"), ("INV-001 or 002", None, "INV-001 or 002"),
    ("INV-001 to INV-004 except INV-003", None, "INV-003"), ("all but INV-003", None, "INV-003"),
    ("INV-001 — UTF-8 and SHA-256 stay", [1], ""),
])  # fmt: skip
def test_a_range_of_constraints_is_read_or_a_problem(line, bound, what):
    problems, _, pack = told(HEAD.format("") + prompt(constraints=f"- {line}") + END)
    if bound:
        assert (problems, names(pack.prompts[0].constraints)) == ([], [f"INV-00{n}" for n in bound])
    else:
        assert problems and what in problems[0], problems


def test_a_range_holds_two_hundred():
    ids = [f"INV-{n:03}" for n in range(1, 203)]
    files = {
        "docs__invariants.md": "".join(f"- {name}: Rule {name[4:]} of them all.\n" for name in ids)
    }
    for last, count in ((201, 201), (202, 0)):
        problems, _, pack = told(
            HEAD.format("") + prompt(constraints=f"- INV-001 to INV-{last}") + END, **files
        )
        assert (len(pack.prompts[0].constraints) == count) != bool(problems)


FORMS = {
    "chained": lambda above, within: HEAD.format("") + above + "\n\n" + prompt(more=within.replace("Constraints:", "Invariants:")) + END,
    "charter": lambda above, within: f"# Rows\n\n{above}\n\n**R1 · One.** Do it.\n{within}\n*Accept:* `test_x`.\n",
    "six-part": lambda above, within: (f"# One\n\n{above}\n\n## Goal\ng\n## You will need\nn\n{within}\n## Steps\ns\n"
                                       "## Expected\ne\n## If it fails\nf\n## Acceptance\n- `test_x`\n"),
    "plain": lambda above, within: f"# Work\n\n{above}\n\n## One\n\nDo it.\n\n{within}\n\n### Acceptance\n\n- `test_x`\n",
}  # fmt: skip


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("above, within", [
    ("Constraints for all prompts: INV-002, INV-003", ""), ("Constraints:\n\n- INV-002\n- INV-003", ""),
    ("", "Constraints: INV-002, INV-003."), ("", "Additional constraints: INV-002, INV-003"), ("", "Invariants: INV-002 to INV-003"),
])  # fmt: skip
def test_an_explicit_list_of_constraints_binds_in_every_form(form, above, within):
    problems, _, pack = told(FORMS[form](above, within))
    assert (pack.form, problems) == (form, [])
    assert names(pack.prompts[0].constraints) == ["INV-002", "INV-003"]


@pytest.mark.parametrize("text", [
    "# A\n\nText.\n\n## One\n\nDo it.\n\n# B\n\nConstraints: INV-002\n\n## Two\n\nDo it.\n",
    ("# A\n\n{0}\n# B\n\nConstraints: INV-002\n\n{0}").format("## Task\n" + "".join(f"### {p}\nx\n" for p in (
        "Goal", "You will need", "Steps", "Expected", "If it fails", "Acceptance"))),
])  # fmt: skip
def test_constraints_under_a_later_part_bind_the_prompts_below_it(text):
    _, _, pack = told(text)
    assert [names(p.constraints) for p in pack.prompts] == [[], ["INV-002"]], pack.form


def test_a_setting_that_is_given_twice_and_differently_is_a_problem():
    problems, _, _ = told(
        HEAD.format("") + prompt(settings="Engine: codex\nEngine: claude\n") + END
    )
    assert problems == ["7: prompt 1: `Engine` is here a second time, and otherwise"]
    assert told(HEAD.format("") + prompt(settings="Engine: codex\nEngine: codex\n") + END)[0] == []


def test_ids_under_a_heading_about_invariants_that_exist_are_named():
    _, notes, _ = told(
        HEAD.format("")
        + prompt(more="### How invariants are kept\nD-9, SEC-3 and INV-003.\n")
        + END
    )
    assert [n.partition(": ")[2].split(" under ")[0] for n in notes] == ["INV-003"]


@pytest.mark.parametrize("line, lost", [
    ("Respect INV-003.", "INV-003"), ("Binding rules: INV-003, INV-004", "INV-003, INV-004"), ("This prompt is bound by INV-003.", "INV-003"),
    ("Respect INV-001.", ""), ("This repairs what broke INV-003.", ""), ("Respect UTF-8.", ""),
])  # fmt: skip
def test_an_id_a_prompt_orders_to_keep_outside_its_constraints_is_a_note(line, lost):
    problems, notes, _ = told(HEAD.format("") + prompt(note=line, constraints="- INV-001") + END)
    assert (problems, [n.partition(": ")[2] for n in notes]) == (
        [],
        [f"{lost} is named here and binds nobody: name it under `### Constraints`"] if lost else [],
    )


@pytest.mark.parametrize("more, bound", [
    ("### Invariants\n- INV-002\n### Notes\n- INV-004\n", ["INV-002"]), ("Invariants: INV-002\n\nINV-004 is for later.\n", ["INV-002"]),
    ("Related: INV-004\n", []), ("Invariants: INV-002. Reports: INV-004.\n", ["INV-002"]), ("Invariants:\n\n- INV-002\n- INV-004\n", ["INV-002", "INV-004"]),
])  # fmt: skip
def test_a_list_of_constraints_ends_where_it_ends(more, bound):
    problems, _, pack = told(HEAD.format("") + prompt(more=more) + END)
    assert (problems, names(pack.prompts[0].constraints)) == ([], bound)


@pytest.mark.parametrize("form", FORMS)
def test_every_id_in_a_list_of_constraints_has_to_exist(form):
    problems, _, _ = told(FORMS[form]("", "Constraints: SEC-99, INV-001"))
    assert len(problems) == 1 and "constraint SEC-99 resolves to nothing" in problems[0]


@pytest.mark.parametrize("form", FORMS)
def test_an_id_above_the_prompts_that_binds_nobody_is_a_note(form):
    problems, notes, pack = told(FORMS[form]("Every prompt keeps INV-003 and INV-004.", ""))
    if form == "six-part":  # one task, and this is its text
        assert (problems, notes, len(pack.prompts[0].constraints)) == ([], [], 2)
        return
    assert (problems, pack.prompts[0].constraints) == ([], [])
    [note] = notes
    assert (
        "INV-003, INV-004 stands above the prompts and binds none of them: write `Constraints: INV-003`"
        in note
    )


def test_ids_under_a_heading_about_invariants_bind_or_a_note_names_the_line():
    for title, bound in (
        ("Invariants", 1),
        ("Additional constraints", 1),
        ("What the invariants mean here", 0),
    ):
        _, notes, pack = told(HEAD.format("") + prompt(more=f"### {title}\n- INV-004\n") + END)
        assert len(pack.prompts[0].constraints) == bound, title
        assert [f"INV-004 under “{title}” binds nobody" in n for n in notes] == [True] * (not bound)


@pytest.mark.parametrize("title", ["Context", "Constraints", "4. Constraints", "Acceptance", "STOP gate", "🛑 STOP gate",
                                   "Checklist", "Pack Completion Checklist", "Gates", "CI gates", "You will need"])  # fmt: skip
def test_a_heading_that_is_no_task_is_a_problem_in_a_plain_pack(title):
    problems, _, pack = told(
        f"# Ledger\n\n## The ledger table\n\nWrite it.\n\n### Acceptance\n\n- `test_x`\n\n## {title}\n\nWords.\n"
    )
    assert len(pack.prompts) == 1
    assert problems == [
        f"11: “{title}” is no task, and in a plain pack each ## heading is one: write it with ### in the "
        "task it belongs to, or as text above the first task"
    ]


def test_a_task_that_only_speaks_of_such_a_part_is_one():
    titles = (
        "The context menu",
        "Constraints of the ledger table",
        "Steps in the wizard",
        "Gates of the airport",
        "Stop the queue",
    )
    text = "".join(
        f"## {title}\n\nWrite it.\n\n### Acceptance\n\n- `test_x`\n\n" for title in titles
    )
    problems, notes, pack = told(f"# Ledger\n\n{text}")
    assert (problems, notes, len(pack.prompts)) == ([], [], len(titles))


@pytest.mark.parametrize(
    "title",
    ["Acceptance tests", "Acceptance & gates", "Tests", "Verification", "Definition of done"],
)
def test_tests_under_another_heading_than_acceptance_are_read_or_a_problem(title):
    problems, _, pack = told(f"## One\n\nDo it.\n\n### {title}\n\n- `test_x`\n")
    assert (
        names(pack.prompts[0].tests) == ["test_x"]
        or f"“{title}” is not read as acceptance, and it names test_x" in problems[0]
    )


@pytest.mark.parametrize("body, accept, problem, note", [
    # beside the acceptance: gates are missed, tests may be the prompt's own
    ("### CI\n\nlint, unit", "- `test_x`", "9: “CI” is not read as acceptance, and it names lint, unit", ""),
    ("### Gates\n\n- `lint`", "- `test_x`\n- Gates: `lint`", "", ""), ("CI gates: `e2e`", "- `test_x`", "9: “CI gates” is not read as acceptance", ""),
    ("### Tests\n\n- `test_y`", "- `test_x`", "", "9: “Tests” is not read as acceptance, and it names test_y"),
    ("### Tests\n\n- `test_x` is new", "- `test_x`", "", ""), ("### Tests\n\n- `test_y`", "The page loads.", "9: “Tests” is not read", ""),
    ("Accept: `tests/test_a.py::test_one` passes.", "The page loads.", "9: “Accept” is not read as acceptance", ""),
    ("Write it. Done when: `test_y` passes.", "The page loads.", "9: “Done when” is not read as acceptance", ""),
    ("### Steps\n\n1. Write `test_y` first.", "- `test_x`", "", ""),
    ("### Verification\n\n#### Tests\n\n- `test_y`", "The page loads.", "9: “Verification” is not read", ""),
    ("### Checks\n\nAll gates (lint, unit) are green.", "- `test_x`", "", ""),
    ("### Gates\n\nAll gates (lint, unit) are green.", "- `test_x`", "9: “Gates” is not read as acceptance, and it names lint, unit", ""),
    ("Write `test_y`.", "The page loads.", "", "5: prompt 1 names no test that has to pass; its text names test_y (line 9)"),
    ("Write `test_y`.", "Tests: none", "", ""), ("Write `test_y`.", "- `test_x`", "", ""),
])  # fmt: skip
def test_tests_and_gates_beside_the_acceptance(body, accept, problem, note):
    problems, notes, _ = told(task(f"Do it.\n\n{body}", accept=accept))
    assert [len(problems), len(notes)] == [bool(problem), bool(note)], (problems, notes)
    assert all(p.startswith(problem) for p in problems) and all(n.startswith(note) for n in notes)


def test_a_prompt_without_acceptance_is_a_note_that_names_the_test_in_its_text():
    _, notes, _ = told("## One\n\nWrite `tests/test_a.py::test_one` first.\n")
    assert notes == [
        "1: prompt 1 has no `### Acceptance`: only the repository's own checks judge it; its text names "
        "tests/test_a.py::test_one (line 3)"
    ]


# --- the smaller ones -----------------------------------------------------------------------


def test_gates_in_the_header_are_names_and_no_sentence():
    problems, _, pack = told(
        "---\npack: x\ngates: lint and unit\n---\n## One\n\nDo it.\n\n### Acceptance\n\n- `test_x`\n"
    )
    assert problems and "is `lint and unit` one gate?" in problems[0]


def test_a_pack_depends_on_one_that_comes_before_it():
    packs = [forms.read(f"{name}.md", HEAD.format(f"number: {n}\nprogram: x\ndepends_on: [{on}]\n").replace("pack: p", f"pack: {name}")
                        + prompt() + END) for n, (name, on) in enumerate([("a", "c"), ("b", "a, b"), ("c", "B, old")], 1)]  # fmt: skip
    program.check(packs, repo())
    assert [str(p) for pack in packs for p in pack.problems] == [
        "a.md:5: it depends on c, which comes later", "b.md:5: it depends on b, which is this pack"]  # fmt: skip
    assert [str(n) for pack in packs for n in pack.notes] == [
        "c.md:5: it depends on old, which is not among these packs"
    ]


def test_an_adr_is_used_by_its_path():
    problems, _, _ = told(HEAD.format("adrs: {ADR-0003: Keep the queue in the database}\n") + prompt(
        accept="Tests: none\n\nCI gates: lint", note="`docs/adr/0003-queue.md` says why.") + END)  # fmt: skip
    assert problems == []


def test_a_block_of_four_backticks_holds_one_of_three():
    inner = "````markdown\n```yaml\na: b\n```\n## Prompt 9 — No prompt\n````\n"
    _, _, pack = told(HEAD.format("") + prompt(note=inner) + END)
    assert (len(pack.prompts), pack.problems) == (1, [])


def test_a_model_under_the_packs_engine_has_to_fit_it():
    problems, _, _ = told(HEAD.format("engine: claude\n") + prompt(settings="Model: gpt-5\n") + END)
    assert len(problems) == 1 and "gpt-5" in problems[0]


def test_gaps_in_the_numbers_of_a_charter_are_allowed():
    problems, _, pack = told(
        "**R1 · One.** Do it. *Accept:* `test_x`.\n\n**R4 · Four.** Do it. *Accept:* `test_y`.\n"
    )
    assert (problems, len(pack.prompts)) == ([], 2)
