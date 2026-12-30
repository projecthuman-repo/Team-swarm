# ruff: noqa: E501 - the tables of cases are read across
"""Lane B, row B1: nothing in a pack is lost or guessed (agent/packs).

What a reader could drop without a word — a wrapped line of a list, a row with another
letter, a rule under a heading of its own — is read, or it is a problem or a note with its
line. Every case here was once read wrong.
"""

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
    start = time.monotonic()
    for line in lines:
        accept = f"Tests: {line}\n\nCI gates:\n- {line}"
        pack = chained(prompt(constraints=line, accept=accept, note=line))
        short = line[:4000]
        files = {"docs__a.md": short, "docs__adr__0001-a.md": f"# {short}\n{short}"}
        program.check([pack], repo(**files))
    assert time.monotonic() - start < 20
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
    start = time.monotonic()
    for line in (
        "`" * 9000,
        "`" * 4500 + " <!-- " + "`" * 4400,
        "` `` " * 1800 + "<!--",
        "`a" * 4500,
    ):
        forms.read("p.md", f"# T\n{line}\n\n## 1. A\nEngine: {line}\n{line} <!-- x -->\n")
    assert time.monotonic() - start < 5
    assert markdown.CODE.findall("``a`b`` and `c`, ``d`") == [("``", "a`b"), ("`", "c")]
