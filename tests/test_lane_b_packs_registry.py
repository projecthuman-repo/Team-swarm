# ruff: noqa: E501 - the tables of cases are read across
"""Lane B, row B1: what binds a prompt is the rule itself, whole and as it is written
(agent/packs/registry.py), and what the packs of a program share is judged by it.

Each case is a repository that once gave a task the wrong text, or a pack that was let
through or refused by mistake.
"""

import os
import re
import subprocess
import sys
import time

import pytest

from agent.packs import forms, program
from agent.packs.model import ID, id_key
from agent.packs.registry import MAX_TEXT, Repository

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROMPT = ("### Context\nc\n### Objective\no\n### Constraints\n{0}\n### Steps\n1. {1}\n"
          "### Acceptance Criteria\nTests: none\n\nCI gates: lint\n### Out-of-scope\nnone\n"
          "### Idempotency Note\nSafe.\n")  # fmt: skip
END = "\n## Pack Completion Checklist\n- [ ] done\n\n## STOP gate\nA person says so.\n"


def pack(constraints="none", steps="s", head=""):
    text = f"---\npack: p\n{head}gates: [lint]\n---\n## Prompt 1 — One\n\n"
    return forms.read("p.md", text + PROMPT.format(constraints, steps) + END)


def repo(files):
    files = {files: ""} if isinstance(files, str) else files
    files = files if isinstance(files, dict) else dict.fromkeys(files, "")
    return Repository.archived([(path, text.encode()) for path, text in files.items()], "f")


def said(files, **what):
    """(problems, notes) of a pack in this repository."""
    one = pack(**what)
    program.check([one], repo(files))
    return [p.message for p in one.problems], [n.message for n in one.notes]


def rule(name, files):
    return repo(files).rule(name)


# --- 1: a mention and the definition ------------------------------------------------------

DEFINED = "- INV-001: No amount is ever a float.\n"
HEADED = "## INV-001 — No amount is a float\nNever.\n"


@pytest.mark.parametrize("path, text, other, mention", [
    # what another decision says of it
    ("docs/invariants.md", DEFINED, "docs/adr/0001-money.md",
     "# Money\n\n## Related\n- INV-001: this decision keeps it\n"),
    ("docs/invariants.md", DEFINED, "docs/adr/0001-money.md",
     "# Money\n\n| Rule | Effect |\n|---|---|\n| INV-001 | stays as it is |\n"),
    ("docs/INVARIANTS.md", DEFINED, "docs/adr/0001-money.md", "# Money\n\n### INV-001\nStill holds.\n"),
    ("docs/rules.md", DEFINED, "docs/adr/0001-money.md", "# Money\n\n### INV-001\nStill holds.\n"),
    ("docs/rules.md", HEADED, "docs/adr/README.md", "| ADR | Rule |\n|---|---|\n| INV-001 | No amount is a float |\n"),
    # what another document says of it
    ("docs/rules.md", HEADED, "docs/audit.md", "In March we checked INV-001: ok.\n"),
    ("docs/invariants.md", DEFINED, "docs/audit.md", "### INV-001\nChecked in March.\n"),
    ("docs/DECISIONS.md", "- INV-001: No float, never.\n", "docs/audit.md", "- INV-001: ok\n"),
    # where it is checked
    ("docs/invariants.md", DEFINED, "docs/invariants-coverage.yaml", "INV-001: tests/test_money.py\n"),
    ("docs/invariants.md", DEFINED, "docs/invariants-coverage.yaml", "INV-001: [tests/test_a.py::test_b, test_c]\n"),
    ("docs/invariants.md", DEFINED, "docs/invariants-coverage.yaml", "- id: INV-001\n  test: tests/test_a.py\n  status: covered\n"),
    ("docs/invariants.md", DEFINED, "docs/invariants-coverage.md", "| ID | Test |\n|---|---|\n| INV-001 | `tests/test_a.py` |\n"),
])  # fmt: skip
def test_the_definition_wins_over_a_mention(path, text, other, mention):
    found = rule("INV-001", {path: text, other: mention})
    assert (found.path, found.also) == (path, ())
    assert said({path: text, other: mention}, constraints="- INV-001") == ([], [])


def test_a_mention_counts_only_where_nothing_defines_the_id():
    kept = {"docs/adr/0001-money.md": "# Money\n\n- INV-001: this decision keeps it\n"}
    assert rule("INV-001", kept).path == "docs/adr/0001-money.md"
    assert rule("INV-001", {"docs/coverage.yaml": "INV-001: tests/test_money.py\n"}) is None
    assert rule("INV-001", {"docs/invariants.yaml": "INV-001: Immutable\n"}).title == "Immutable"


# --- 2: one ID, two rules -----------------------------------------------------------------


@pytest.mark.parametrize("one, two, name", [
    (("services/accounts/docs/adr/0002-lock.md", "# 2. Lock rows\n"),
     ("services/billing/docs/adr/0002-queue.md", "# 2. Use a queue\n"), "ADR-0002"),
    (("docs/adr/0007-locks.md", "# Locks\n"), ("docs/adr/0007-queue.md", "# A queue\n"), "ADR-0007"),
    (("docs/money.md", "- INV-001: No amount is a float.\n"),
     ("docs/rules.md", "- INV-001: No row is deleted.\n"), "INV-001"),
])  # fmt: skip
def test_an_id_with_two_definitions_is_a_problem_that_names_both(one, two, name):
    problems, _ = said(dict([one, two]), constraints=f"- {name}")
    assert problems == [
        f"constraint {name} is defined in 2 places: {one[0]}:1 and {two[0]}:1. Which one binds? Give "
        "the other a number of its own, or name the registry in .swarm/packs.toml"]  # fmt: skip
    assert said(dict([one, two]))[0] == []  # nothing here is bound by it
    named = {".swarm/packs.toml": f'registries = ["{two[0]}"]\n', **dict([one, two])}
    assert said(named, constraints=f"- {name}")[0] == []
    assert rule(name, named).path == two[0]
    copy = {one[0]: one[1], two[0]: one[1]}  # the same words in both
    assert said(copy, constraints=f"- {name}")[0] == []


def test_a_number_with_its_year_is_one_id():
    files = {
        "docs/adr/ADR-2024-003-queue.md": "# ADR-2024-003: Use a queue\n",
        "docs/adr/ADR-2024-004-lock.md": "# ADR-2024-004: Lock rows\n",
        "docs/adr/2024-005-cents.md": "# Cents\n",
    }
    assert sorted(repo(files).rules) == ["ADR-2024-3", "ADR-2024-4", "ADR-2024-5"]
    assert rule("ADR-2024-004", files).title == "Lock rows"
    assert rule("ADR-2024-4", files).path == "docs/adr/ADR-2024-004-lock.md"
    assert said(files, constraints="- ADR-2024-004") == ([], [])
    assert [
        "ADR-2024-006 resolves to nothing" in p
        for p in said(files, constraints="- ADR-2024-006")[0]
    ] == [True]


@pytest.mark.parametrize("text, ids", [
    ("ADR-2024-003, ADR-0002 and SEC-API-3", ["ADR-2024-003", "ADR-0002", "SEC-API-3"]),
    ("docs/adr/ADR-2024-003-queue.md", ["ADR-2024-003"]), ("docs/adr/ADR-0002-queue.md", ["ADR-0002"]),
    ("INV-001-004", []), ("D-2024-01-02", []), ("ADR-2024", ["ADR-2024"]),
])  # fmt: skip
def test_an_id_is_read_whole_or_not_at_all(text, ids):
    assert ID.findall(text) == ids
    assert id_key("ADR-2024-003") == id_key("ADR-2024-3") != id_key("ADR-2024-4")


# --- 3: where a definition ends ---------------------------------------------------------------


def test_a_first_level_heading_for_each_decision():
    files = {"DECISIONS.md": "# ADR-001: Use X\n\nText X\n\n# ADR-002: Use Y\n\nText Y\n"}
    assert said(files, constraints="- ADR-001\n- ADR-002") == ([], [])
    assert rule("ADR-001", files).text == "# ADR-001: Use X\n\nText X"
    assert rule("ADR-002", files).text == "# ADR-002: Use Y\n\nText Y"
    one = {"docs/queue.md": "# ADR-002: Use Y\n\nText\n\n# Consequences\n\nMore\n"}
    assert rule("ADR-002", one).text.endswith("More")  # one decision, and its parts


@pytest.mark.parametrize("text", [
    "**INV-001**: No amount is a float.  \n**INV-002**: No account is deleted.\n",
    "**INV-001**: No amount is a float\n**INV-002**: No account is deleted\n",
    "Rules:\n`INV-001` — No amount is a float.\n`INV-002` — No account is deleted.\n",
    "INV-001: No amount is a float.\\\nINV-002: No account is deleted.\n",
])  # fmt: skip
def test_definitions_on_lines_that_follow_each_other(text):
    files = {"docs/invariants.md": text}
    assert "deleted" not in rule("INV-001", files).text and "float" in rule("INV-001", files).text
    assert "float" not in rule("INV-002", files).text and "deleted" in rule("INV-002", files).text


@pytest.mark.parametrize("text", [
    "**INV-001**: Amounts are cents, as in\n**ADR-0002** and all that follows.\n",
    "INV-001: Amounts are cents. We took\nINV-002: of the old list with it.\n",
    "INV-001: Amounts are cents. The licence is\n`BSD-2-Clause` or another.\n",
])  # fmt: skip
def test_a_wrapped_line_that_begins_with_an_id_is_none(text):
    files = {"docs/invariants.md": text}
    assert list(repo(files).rules) == ["INV-1"] and rule("INV-001", files).text == text.strip()


# --- 4: the whole text --------------------------------------------------------------------------

FENCE = ("- **INV-001** — Every release runs:\n\n  ```bash\n  # never with --skip\n  make gate\n\n"
         "- no item\n  ```\n\n  A red gate stops it.\n- INV-002: Another rule.\n")  # fmt: skip
WHO = "**INV-001 — Who may post**\n\n| Role | May post |\n|---|---|\n| admin | always |\n| guest | never |\n"


@pytest.mark.parametrize("text, whole", [
    (FENCE, FENCE.partition("\n- INV-002")[0]), (WHO, WHO.strip()), (WHO + "\nSo it is.\n", WHO + "\nSo it is."),
    ("| ID | Never |\n|---|---|\n| INV-002 | delete a row |\n| INV-001 | store an amount as a float |\n",
     "| ID | Never |\n|---|---|\n| INV-001 | store an amount as a float |"),
    ("INV-001: See below.\n\n| ID | Rule |\n|---|---|\n| INV-002 | delete no row |\n", "INV-001: See below."),
])  # fmt: skip
def test_the_text_of_a_rule_is_not_cut(text, whole):
    found = rule("INV-001", {"docs/invariants.md": text})
    assert (found.text, found.cut) == (whole, False)


# --- 5: the words as they are written ---------------------------------------------------------------


@pytest.mark.parametrize("path, text, lines", [
    ("docs/invariants.yaml", "- id: INV-001\n  title: Where and when we run\n  python: 3.10\n"
     "  window_opens: 22:30\n  countries: [DE, NO]\n  tls: on\n  since: 2024-01-02\n  mode: 0644\n",
     ["python: 3.10", "window_opens: 22:30", "  - NO", "tls: on", "since: 2024-01-02", "mode: 0644"]),
    ("docs/invariants.toml", '[[rule]]\nid = "INV-001"\ntext = "On this version"\npython = 3.10\ntls = true\n',
     ["python: 3.10", "tls: true"]),
    ("docs/invariants.json", '{"id": "INV-001", "text": "On this version", "python": 3.10, "tls": true}',
     ["python: 3.10", "tls: true"]),
])  # fmt: skip
def test_the_values_of_a_registry_stay_as_they_are_written(path, text, lines):
    found = rule("INV-001", {path: text}).text.splitlines()
    assert [line for line in lines if line not in found] == []


def test_an_empty_value_defines_nothing():
    files = {"docs/invariants.yaml": "INV-001: null\nINV-002: ~\nINV-003:\nINV-004: false\n"}
    assert repo(files).rules == {}


# --- 6: taken, or the pack's own -----------------------------------------------------------------------


@pytest.mark.parametrize("title, path, text, problem", [
    ("Auth", "docs/adr/0002-a.md", "# ADR-0002: Authors may edit drafts\n", "“Authors may edit drafts”"),
    ("One ledger table", "docs/adr/0002-queue.md", "One queue per tenant\n====================\n\nx\n", "“One queue per tenant”"),
    ("One ledger table", "docs/adr/0002-queue.adoc", "= ADR-0002: One queue per tenant\n\nx\n", "“One queue per tenant”"),
    ("One ledger table", "docs/adr/0002-queue.md", "Accepted.\n", "“queue”"),
    ("One ledger table", "docs/adr/0002-queue.md", "# ADR-0002\n\n## Status\nAccepted.\n", "“queue”"),
    ("One ledger table", "docs/adr/0002.md", "Accepted.\n", "no title there says whether it is this pack's"),
    ("Деньги в копейках", "docs/adr/0002-x.md", "# Деньги в рублях\n", "“Деньги в рублях”"),
    # its own
    ("Деньги в копейках", "docs/adr/0002-x.md", "# ADR-0002: Деньги в копейках\n", ""),
    ("金额以分计", "docs/adr/0002-x.md", "# 金额以分计\n", ""),
    ("One queue per tenant", "docs/adr/0002-x.md", "One queue per tenant\n---\n", ""),
    ("Use a `queue`", "docs/adr/0002-queue.md", "# 2. Use a queue\n", ""),
])  # fmt: skip
def test_a_number_that_is_taken_and_one_that_is_the_packs_own(title, path, text, problem):
    problems, notes = said(
        {path: text}, constraints="- ADR-0002", head=f'adrs:\n  ADR-0002: "{title}"\n'
    )
    assert notes == []
    assert len(problems) == bool(problem) and all(problem in p and path in p for p in problems)


def test_a_title_within_another_is_a_note():
    problems, notes = said({"docs/adr/0002-x.md": "# Do not use a queue\n"}, constraints="- ADR-0002",
                           head="adrs:\n  ADR-0002: Use a queue\n")  # fmt: skip
    assert problems == []
    assert notes == [
        "ADR-0002 exists in f: docs/adr/0002-x.md:1 “Do not use a queue”: that is what binds"
    ]


@pytest.mark.parametrize("path, text", [
    ("docs/invariants.md", "## INV-010 — Immutable postings\n\nA posted entry is never changed.\n"),
    ("docs/invariants.md", "## INV-010\n\nA posted entry\nis never changed.\n"),
    ("docs/invariants.yaml", "- id: INV-010\n  title: Immutable postings\n  statement: A posted entry is never changed.\n"),
])  # fmt: skip
def test_an_invariant_is_the_packs_own_by_its_text(path, text):
    what = {
        "constraints": "- INV-010",
        "head": "invariants:\n  INV-010: A posted entry is never changed\n",
    }
    problems, notes = said({path: text}, **what)
    assert problems == [] and ["that is what binds" in n for n in notes] == [True]
    problems, _ = said({path: text.replace("never", "seldom")}, **what)
    assert len(problems) == 1 and path in problems[0]


# --- 7: every directory of migrations -------------------------------------------------------------------


@pytest.mark.parametrize("there, listed, steps, why", [
    ("migrations/postgres/0007_a.up.sql", "", "migrations/postgres/0007_b.up.sql",
     "migration number 7 is taken by migrations/postgres/0007_a.up.sql in f"),
    ("db/migration/h2/V7__a.sql", "db/migration/h2/V7__b.sql", "", "number 7 is taken by db/migration/h2/V7__a.sql"),
    ("alembic/versions/0007_a.py", "alembic/versions/0007_b.py", "", "number 7 is taken by alembic/versions/0007_a.py"),
    ("alembic/versions/0007_a.py", "", "alembic/versions/0006_b.py", "migrations rise"),
    ("src/App/Migrations/20260601000000_Init.cs", "src/App/Migrations/20250101000000_Ledger.cs", "", "migrations rise"),
    ("drizzle/0007_a.sql", "drizzle/0007_b.sql", "", "number 7 is taken by drizzle/0007_a.sql"),
    ("db/changes/0007_a.sql", "./db/changes/0007_b.sql", "", "number 7 is taken by db/changes/0007_a.sql"),
    (["a/migrations/0007_a.sql", "b/migrations/0002_a.sql"], "0007_b.sql", "",
     "which directory is migration 0007_b.sql in: a/migrations/ or b/migrations/?"),
    (["a/migrations/0007_a.sql", "b/migrations/0002_a.sql"], "0003_b.sql", "b/migrations/0003_b.sql", ""),
    # each directory for itself, the halves of one together
    (["migrations/postgres/0007_a.sql", "migrations/sqlite/0002_a.sql"], "", "migrations/sqlite/0003_b.sql", ""),
    ("src/App/Migrations/20260601000000_Init.cs", "",
     "src/App/Migrations/20260701000000_B.cs` and `src/App/Migrations/20260701000000_B.Designer.cs", ""),
    ("prisma/migrations/20260601000000_a/migration.sql", "", "prisma/migrations/20260701000000_b/migration.sql", ""),
])  # fmt: skip
def test_migrations_are_compared_wherever_they_are(there, listed, steps, why):
    head = f"migrations: [{listed}]\n" if listed else ""
    problems, _ = said(there, steps=f"Write `{steps or 'src/a.py'}`.", head=head)
    assert len(problems) == bool(why) and all(why in p for p in problems)


# --- 8: where registries are ------------------------------------------------------------------------------


@pytest.mark.parametrize("path, text, name", [
    ("docs/architecture-decision-records/0002-use-x.md", "# 2. Use X\n", "ADR-0002"),
    ("docs/decision-records/0002-use-x.md", "# 2. Use X\n", "ADR-0002"),
    ("ADR/0002-use-x.md", "# 2. Use X\n", "ADR-0002"), ("documentation/ADR/0002-use-x.md", "# 2. Use X\n", "ADR-0002"),
    ("services/news/docs/adr/0001-x.md", "# 1. Use X\n", "ADR-0001"),
    ("governance/decisions.yaml", "- id: D-7\n  text: One queue\n", "D-7"),
    ("decisions.yaml", "- id: D-7\n  text: One queue\n", "D-7"), ("adr.toml", 'ADR-0002 = "Use X"\n', "ADR-0002"),
    ("DECISIONS.adoc", "= Decisions\n\n== D-7: One queue\n\nx\n", "D-7"),
    ("docs/invariants.json", '\ufeff[{"id": "INV-001", "text": "No float"}]', "INV-001"),
    ("docs/invariants.toml", '\ufeffINV-001 = "No float"\n', "INV-001"),
    ("docs/rules.md", "\ufeff## INV-002: Keep all\n", "INV-002"),
    ("docs/invariants/release.md", "- INV-003: Never on a Friday.\n", "INV-003"),
    ("docs/history/2024.md", "- INV-001: fixed a breach\n", ""),
    ("docs/release-1.2.md", "- INV-001: fixed a breach\n", ""), ("CHANGELOG-2024.md", "- INV-001: fixed a breach\n", ""),
    ("docs/invariants/CHANGELOG.md", "- INV-001: said in better words\n", ""),
])  # fmt: skip
def test_where_the_registries_are(path, text, name):
    assert list(repo({path: text}).rules) == ([id_key(name)] if name else [])


def test_a_clone_without_the_marks_of_its_editors(tmp_path):
    """A byte order mark is no part of the text, however the repository is read."""
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    text = "---\n# metadata, feel free to remove\nstatus: accepted\n---\n# Use a queue\n"
    (tmp_path / "docs" / "adr" / "0002-x.md").write_text(text, encoding="utf-8-sig")
    me = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], [*me, "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    for found in (
        Repository.at(str(tmp_path)),
        Repository.cloned(f"file://{tmp_path}", "main", "r"),
    ):
        assert found.rule("ADR-0002").title == "Use a queue"


# --- 9: the state of a decision, and what it decides ---------------------------------------------------------

LONG = "Words of the context. " * 400


@pytest.mark.parametrize("path, text, status", [
    ("docs/decisions/0002-x.md", "---\nstatus: superseded by ADR-0005\n---\n# Use a queue\n\nA queue.\n", "superseded by ADR-0005"),
    ("docs/decisions/0002-x.md", "---\nstatus: accepted\nsuperseded_by: ADR-0005\n---\n# Use a queue\n", "superseded_by: ADR-0005"),
    ("docs/decisions/0002-x.md", f"# Use a queue\n\nStatus: superseded by ADR-9\n\n## Context\n{LONG}\n\n## Decision\nA queue.\n", "superseded by ADR-9"),
    ("docs/adr/0002-x.md", f"# 2. Use a queue\n\n## Status\n\nSuperseded by [ADR-9](0009-y.md)\n\n## Context\n{LONG}\n\n## Decision\nA queue.\n", "Superseded by [ADR-9]"),
    ("docs/adr/0002-x.md", "# 2. Use a queue\n\n**Status:** Deprecated\n**Date:** 2024-01-02\n", "Deprecated"),
    ("DECISIONS.md", "# Decisions\n\n## ADR-0002: Use a queue\n\n- Status: rejected\n", "rejected"),
])  # fmt: skip
def test_a_decision_that_is_replaced_says_so(path, text, status):
    found = rule("ADR-0002", {path: text})
    assert status in found.text and status in found.status
    problems, notes = said({path: text}, constraints="- ADR-0002")
    assert problems == [] and [status in n and path in n for n in notes if "bind no more" in n] == [
        True
    ]


@pytest.mark.parametrize("text", [
    "---\nstatus: accepted\nsuperseded_by: null\n---\n# Use a queue\n",
    "# Use a queue\n\n- Status: accepted\n- Superseded by: —\n\nIt supersedes ADR-1.\n",
    "# Use a queue\n\n## Status\nAccepted\n\n## Context\nStatus: deprecated is what the old API said.\n",
])  # fmt: skip
def test_a_decision_that_stands_has_no_note(text):
    assert said({"docs/adr/0002-x.md": text}, constraints="- ADR-0002") == ([], [])


@pytest.mark.parametrize("text, decides, told", [
    (f"# Geld\n\n## Kontext\n{LONG}\n\n## Entscheidung\nNie Gleitkomma.\n", "Nie Gleitkomma.", True),
    (f"# ADR-0007: Make the pricing decision on the server\n\n## Context\n{LONG}\n\n## Decision\nNever in the browser.\n", "Never in the browser.", True),
    (f"# Pricing\n\n**Context**\n\n{LONG}\n\n**Decision**\n\nNever in the browser.\n\n**Notes**\n\nn\n", "Never in the browser.", True),
    (f"# Pricing\n\n## Decision Drivers\n{LONG}\n\n## Decision Outcome\nNever in the browser.\n", "Never in the browser.", True),
    (f"Pricing\n=======\n\nContext\n-------\n{LONG}\n\nDecision\n--------\nNever in the browser.\n", "Never in the browser.", True),
    # no heading says it: every part keeps its beginning, and the note tells
    (f"# Prix\n\n## Contexte\n{LONG}\n\n## Choix\nJamais dans le navigateur.\n", "Jamais dans le navigateur.", False),
    (f"# Pricing\n\n## Decision\nNever in the browser. {LONG}\n", "Never in the browser.", False),
])  # fmt: skip
def test_a_long_decision_keeps_what_it_decides(text, decides, told):
    files = {"docs/adr/0007-x.md": text}
    found = rule("ADR-0007", files)
    assert decides in found.text and found.text.startswith(text.splitlines()[0])
    assert (found.cut, found.decided, len(found.text) <= MAX_TEXT + 2) == (True, told, True)
    _, notes = said(files, constraints="- ADR-0007")
    assert [("the decision itself is cut" in n) for n in notes] == [not told]


# --- 10: good programs -------------------------------------------------------------------------------------------


@pytest.fixture
def pack_check(tmp_path):
    """scripts/pack.sh check with a runtime that runs the image's Python here."""
    runtime = tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
case "$1" in
  run) while [ "$1" != python ]; do shift; done; shift; cd {ROOT} && exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)
    return lambda name: subprocess.run(
        ["make", "--no-print-directory", f"RUNTIME={runtime}", "pack-check", f"FILE={name}"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip


def test_a_readme_beside_the_packs_is_none(pack_check, tmp_path):
    folder = tmp_path / "the packs"
    folder.mkdir()
    for n in (1, 2):
        text = (
            f"---\npack: p{n}\nprogram: x\nnumber: {n}\ngates: [lint]\n---\n## Prompt 1 — One\n\n"
        )
        (folder / f"{n}.md").write_text(text + PROMPT.format("none", "s") + END)
    for name in ("README.md", "readme.de.markdown", "index.md"):
        (folder / name).write_text("# The packs\n\n## Order\n\nFirst 1, then 2.\n")
    done = pack_check(folder)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "pack-check: 2 packs, 2 prompts, no problem" in done.stdout
    left = re.findall(r"^pack-check: (.*) is left out", done.stderr, re.M)
    assert left == [f"{folder}/{name}" for name in ("README.md", "index.md", "readme.de.markdown")]
    assert "1 pack, 1 prompt" in pack_check(folder / "README.md").stdout  # named, it is read


@pytest.mark.parametrize("listed, there, why", [
    ("5", "db/migrations/0005_ledger.sql", ""), ("0005", "db/migrations/0005_ledger.sql", ""),
    ("5", ["a/migrations/0009_x.sql", "db/migrations/0004_x.sql"], ""),
    ("5", "db/migrations/0005_other.sql", "number 5 is taken by db/migrations/0005_other.sql"),
    ("6", "db/migrations/0006_other.sql", "number 6 is taken by db/migrations/0006_other.sql"),
])  # fmt: skip
def test_a_number_in_the_header_is_the_migration_the_prompt_writes(listed, there, why):
    problems, _ = said(there, steps="Write `db/migrations/0005_ledger.sql`.", head=f"migrations: [{listed}]\n")  # fmt: skip
    assert len(problems) == bool(why) and all(why in p for p in problems)


# --- 11: which definition binds ------------------------------------------------------------------------------------

RULE = "No amount is ever stored as a float. Amounts are integers of cents."
SAID = {"docs/testing.md": "# Testing\n\n- INV-001: covered by a property test since March\n"}
BARE = "constraint INV-001 is defined in 2 places: "


@pytest.mark.parametrize("path, text", [
    ("docs/invariants.yaml", f"invariants:\n  - id: INV-001\n    name: no-float-amounts\n    rule: {RULE}\n"),
    ("docs/invariants.yaml", f"- id: INV-001\n  requirement: {RULE}\n"),
    ("invariants.toml", f'[[invariant]]\nid = "INV-001"\nname = "immutability"\nstatement = "{RULE}"\n'),
    ("docs/invariants.md", f"- **INV-001 — Immutability**\n  {RULE}\n"),
    ("docs/invariants.md", f"- **INV-001** (accepted)\n\n  {RULE}\n"),
    ("docs/invariants.md", f"| ID | Name | Rule |\n|---|---|---|\n| INV-001 | Immutability | {RULE} |\n"),
    ("docs/invariants.md", "- INV-001: 金額は常に整数で保存し、浮動小数点数を使わない。\n"),
    ("docs/invariants/INV-001-cents.md", f"# Cents\n\n{RULE}\n"),
])  # fmt: skip
def test_an_entry_binds_by_all_that_it_says(path, text):
    assert rule("INV-001", {path: text, **SAID}).path == path
    assert said({path: text, **SAID}, constraints="- INV-001") == ([], [])


def test_a_single_word_and_a_sentence_are_a_problem_and_a_table_of_labels_is_none():
    problems, _ = said({"docs/invariants.md": "- INV-001: Immutability\n", **SAID}, constraints="- INV-001")  # fmt: skip
    assert [
        p.startswith(f"{BARE}docs/invariants.md:1 and docs/testing.md:3.") for p in problems
    ] == [True]
    labels = "| ID | Part | Risk |\n|---|---|---|\n| INV-001 | ledger | high |\n"
    for files in ({"docs/invariants.md": f"{labels}\n- INV-001: {RULE}\n"},
                  {"docs/invariants.md": f"- INV-001: {RULE}\n", "docs/invariants/parts.md": labels}):  # fmt: skip
        assert RULE in rule("INV-001", files).text
        assert said(files, constraints="- INV-001") == ([], [])


@pytest.mark.parametrize("files, name, binds", [
    ({".swarm/packs.toml": 'registries = ["architecture/decisions.md"]\n',
      "architecture/decisions.md": "# Decisions\n\n## ADR-0002: One ledger per tenant\n\nx\n",
      "docs/adr/0002-shared.md": "# 2. One shared ledger\n"}, "ADR-0002", "architecture/decisions.md"),
    ({"docs/DECISIONS.md": "- D-3: One queue for all\n", "docs/notes.md": "- D-3: waits for the board\n"},
     "D-3", "docs/DECISIONS.md"),
    # a registry that only lists what one other document says in full
    ({"docs/design/queue.md": "# ADR-0002: Use a queue\n\nWith a dead letter.\n",
      "docs/DECISIONS.md": "| ADR-0002 | Use a queue |\n"}, "ADR-0002", "docs/design/queue.md"),
])  # fmt: skip
def test_the_registry_of_its_kind_comes_first_and_a_named_one_before_all(files, name, binds):
    assert rule(name, files).path == binds
    assert said(files, constraints=f"- {name}") == ([], [])


@pytest.mark.parametrize(
    "text", ["- SEC-3: No secret in a log\n", "## SEC-3 — No secret in a log\n\nNever.\n"]
)
def test_between_two_documents_that_are_no_registry_nobody_guesses(text):
    files = {
        "docs/security.md": text,
        "docs/DECISIONS.md": "- SEC-3: accepted by the board for now\n",
    }
    problems, _ = said(files, constraints="- SEC-3")
    assert ["docs/DECISIONS.md:1 and docs/security.md:1" in p for p in problems] == [True]
    named = {**files, ".swarm/packs.toml": 'registries = ["docs/security.md"]\n'}
    assert (
        said(named, constraints="- SEC-3") == ([], [])
        and rule("SEC-3", named).path == "docs/security.md"
    )


@pytest.mark.parametrize("path, text, lines", [
    ("docs/invariants.md", "- INV-001: No amount is a float.\n- INV-001: No tenant reads another's rows.\n", (1, 2)),
    ("docs/invariants.md", "## INV-001 — No float\nNever.\n\n## INV-001 — Tenants\nNo tenant reads another's rows.\n", (1, 4)),
    ("docs/invariants.md", "| ID | About |\n|---|---|\n| INV-001 | tenant isolation |\n\n- **INV-001**: No tenant reads another's rows.\n", (3, 5)),
    ("docs/rules.md", "- INV-001: No amount is a float.\n\n## INV-001 — Tenants\nNo tenant reads another's rows.\n", (1, 3)),
    ("docs/invariants.yaml", "- id: INV-001\n  rule: No amount is a float\n- id: INV-001\n  rule: No tenant reads another\n", (1, 3)),
    ("docs/invariants.yaml", "INV-001: No amount is a float\nINV-002: x\nINV-001: No tenant reads another\n", (1, 3)),
    ("docs/invariants.json", '{"INV-001": "No amount is a float",\n "INV-001": "No tenant reads another"}', (1, 2)),
])  # fmt: skip
def test_two_rules_under_one_id_in_one_file_are_a_problem(path, text, lines):
    problems, _ = said({path: text}, constraints="- INV-001")
    assert problems == [
        f"{BARE}{path}:{lines[0]} and {path}:{lines[1]}. Which one binds? Give the other a number "
        "of its own, or let no line that only speaks of the rule begin with the ID"]  # fmt: skip


INDEX = "| ID | Rule | Test |\n|---|---|---|\n| [INV-001](money.md) | No amount is ever stored as a float | `tests/test_a.py` |\n"


@pytest.mark.parametrize("files, name, binds", [
    # one that holds the words of the other, wherever they stand
    ({"docs/invariants.md": f"{INDEX}\n## Rules\n\n- **INV-001**: {RULE}\n"}, "INV-001", "docs/invariants.md:7"),
    ({"docs/invariants.md": f"- **INV-001** — {RULE}\n", "docs/invariants/coverage.md": INDEX}, "INV-001", "docs/invariants.md:1"),
    ({"docs/DECISIONS.md": "- [ADR-0002: Use a queue](#adr-0002)\n\n## ADR-0002: Use a queue\n\nx\n"}, "ADR-0002", "docs/DECISIONS.md:3"),
    ({"docs/invariants.yaml": "- id: INV-001\n  title: No float\n  rule: Amounts are integers.\n",
      "docs/invariants.md": "## INV-001 — No float\n\nAmounts are integers.\n"}, "INV-001", "docs/invariants.md:1"),
    # a README that points to the file with the rule
    ({"docs/invariants/README.md": "| INV-001 | Integer amounts | [money](money.md) |\n",
      "docs/invariants/money.md": f"- **INV-001** — {RULE}\n"}, "INV-001", "docs/invariants/money.md:1"),
    # what an entry holds of another
    ({"docs/invariants.yaml": "- id: INV-002\n  title: Cents\n  related:\n  - id: INV-001\n    why: the same for a posting\n"
      f"- id: INV-001\n  title: No float\n  rule: {RULE}\n"}, "INV-001", "docs/invariants.yaml:6"),
    # what is no longer there
    ({"docs/invariants.md": f"<!-- until 2025:\n- INV-001: Reports may hold floats.\n-->\n- INV-001: {RULE}\n"}, "INV-001", "docs/invariants.md:4"),
    # no second decision: a translation, a template, what lies beside a decision
    ({"docs/adr/0002-queue.md": "# 2. Use a queue\n", "docs/adr/0002-queue.de.md": "# 2. Eine Queue\n"}, "ADR-0002", "docs/adr/0002-queue.md:1"),
    ({"docs/adr/0002-queue.md": "# 2. Use a queue\n", "docs/adr/adr-template.md": "# ADR-0002: Example\n",
      "docs/adr/templates/long.md": "# ADR-0002: Long\n"}, "ADR-0002", "docs/adr/0002-queue.md:1"),
    ({"docs/adr/0001-record.md": "# 1. Record\n", "docs/adr/0003-cache.md": "# 3. Cache\n",
      "docs/adr/0003-cache/01-benchmark.md": "# Benchmark\n"}, "ADR-0001", "docs/adr/0001-record.md:1"),
    ({"docs/adr/0007-email-templates.md": "# 7. Mails\n"}, "ADR-0007", "docs/adr/0007-email-templates.md:1"),
    ({"docs/adr/2024/0003-cache.md": "# 3. Cache\n"}, "ADR-0003", "docs/adr/2024/0003-cache.md:1"),
])  # fmt: skip
def test_what_only_lists_a_rule_is_no_second_one(files, name, binds):
    found = rule(name, files)
    assert f"{found.path}:{found.line}" == binds
    assert said(files, constraints=f"- {name}") == ([], [])


FORMS = {
    ".md": [f"## INV-001 — Money\n\n{RULE}\n", f"## INV-001: {RULE}\n", f"### INV-001\n\n{RULE}\n", f"- INV-001: {RULE}\n",
            f"- **INV-001 — Money**\n  {RULE}\n", f"1. [ ] `INV-001` {RULE}\n", f"INV-001: {RULE}\n", f"**INV-001 — Money**\n\n{RULE}\n",
            f"| ID | Rule |\n|---|---|\n| INV-001 | {RULE} |\n"],
    ".yaml": [f"- id: INV-001\n  name: money\n  must: {RULE}\n", f"INV-001: {RULE}\n"],
    ".toml": [f'[[r]]\nid = "INV-001"\nname = "money"\ntext = "{RULE}"\n'],
}  # fmt: skip
QUOTES = ["- [INV-001](x.md): No amount is ever stored as a float\n", INDEX, "### INV-001 — No amount is ever stored as a float\n",
          "- INV-001: `tests/test_a.py`\n", "<!-- - INV-001: Reports may hold floats. -->\n", "| INV-001 | covered |\n"]  # fmt: skip
MENTIONS = ["- INV-001: covered by a property test since March\n", "| ID | How |\n|---|---|\n| INV-001 | nightly run, by hand |\n",
            "### INV-001\n\nChecked in March.\n", "- Tests\n  - INV-001: the nightly run has it\n"]  # fmt: skip
TITLED = "### INV-001 — how it is tested\n\nBy hand.\n"


def test_the_rule_binds_or_a_problem_names_it():
    """Every form of a definition in every place, beside every kind of mention, before it
    and after it: the text that travels is the rule, or both places are named. In documents
    that are no registry a heading comes first, so TITLED stands in the same file only."""
    lost, refused = [], []
    for base, name in (("docs/invariants", "INV-001"), ("docs/rules", "INV-001"), ("docs/security", "SEC-3")):  # fmt: skip
        registry = base == "docs/invariants"
        for end, text in ((end, text) for end, texts in FORMS.items() for text in texts):
            for other in [*QUOTES, *MENTIONS, TITLED]:
                places = [{base + end: text, path: other} for path in ("docs/a.md", "docs/z.md", "README.md")]  # fmt: skip
                places = places if registry or other != TITLED else []
                if end == ".md":
                    places += [{base + end: f"{one}\n{two}"} for one, two in ((text, other), (other, text))]  # fmt: skip
                for files in places:
                    found = rule(name, {p: t.replace("INV-001", name) for p, t in files.items()})
                    held = RULE in found.text
                    if not (held or found.also):
                        lost.append((files, found))
                    if found.also and (other in QUOTES or (registry and len(files) == 2)):
                        refused.append((files, found))
    assert (lost, refused) == ([], [])


# --- 12: what travels of a rule ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path, text, keeps", [
    ("docs/invariants/INV-001.md", f"---\nid: INV-001\ntitle: No float\nstatement: {RULE}\n---\n\nChecked by tests.\n",
     ["title: No float", RULE, "Checked by tests."]),
    ("docs/invariants/INV-001.md", f"---\ntitle: Money: no float\nstatement: {RULE}\n---\nChecked by tests.\n",  # no YAML
     ["title: Money: no float", RULE]),
    ("docs/invariants/INV-001.md", f"---\nid: INV-001\nstatement: {RULE}\n---\n\n## Context\n{LONG}\n", [RULE]),
])  # fmt: skip
def test_the_front_matter_of_an_own_file_travels(path, text, keeps):
    found = rule("INV-001", {path: text})
    assert [part for part in keeps if part not in found.text] == []


def test_a_decision_with_its_title_in_the_front_matter_only():
    text = f"---\ntitle: Use Postgres for the ledger\n---\n\n## Context\n{LONG}\n\n## Decision\nOne store.\n"
    for body in (text, text.replace(LONG, "x")):
        found = rule("ADR-0002", {"docs/adr/0002-x.md": body})
        assert found.title == "Use Postgres for the ledger"
        assert found.title in found.text and "One store." in found.text


def test_a_long_rule_keeps_its_statement():
    text = f"## INV-001 — Money\n\n{RULE}\n\n### Rationale\n{LONG}\n\n### Consequences of a breach\nThe release stops.\n"
    found = rule("INV-001", {"docs/invariants.md": text})
    assert RULE in found.text and "The release stops." in found.text and found.decided
    _, notes = said({"docs/invariants.md": text}, constraints="- INV-001")
    assert notes == [
        "INV-001 is long: the task gets the main part and the path, docs/invariants.md:1"
    ]
    cut = {"docs/invariants.md": f"## INV-001 — Money\n\n{RULE} {LONG}\n"}
    assert said(cut, constraints="- INV-001")[1] == [notes[0] + "; its beginning is cut too"]


@pytest.mark.parametrize("parts, told", [
    (f"## Context\n{LONG}\n\n## Solution\nNever in the browser.\n\n## Consequences\nMore calls.\n", True),
    (f"## Context\n{LONG}\n\n## 3. Resolution\nNever in the browser.\n\n## Consequences\nMore calls.\n", True),
    (f"## Context\n{LONG}\n\n## Chosen option: the server\nNever in the browser.\n", True),
    (f"## Context\n{LONG}\n\n## What we decided\nNever in the browser.\n", True),
    (f"## Decision makers\nAnna, Ben\n\n## Context\n{LONG}\n\n## Decision\nNever in the browser.\n", True),
    # not whole, or no heading that says where it is
    (f"## Decision makers\nAnna, Ben\n\n## Decision\nNever in the browser. {LONG}\n", False),
    (f"## Context\n{LONG}\n\n## Decision\nNever in the browser.\n\n## Decision outcome\n{LONG}\n", False),
    (f"## Context\n{LONG}\n\n## Rule\nNever in the browser.\n\n## Consequences\nMore calls.\n", False),
])  # fmt: skip
def test_a_long_decision_says_when_the_decision_is_not_whole(parts, told):
    files = {"docs/adr/0007-x.md": f"# 7. Prices\n\n{parts}"}
    found = rule("ADR-0007", files)
    assert "Never in the browser." in found.text and "# 7. Prices" in found.text
    assert (found.cut, found.decided, len(found.text) <= MAX_TEXT + 2) == (True, told, True)
    _, notes = said(files, constraints="- ADR-0007")
    assert ["the decision itself is cut" in n for n in notes] == [not told]


@pytest.mark.parametrize("path, text, status", [
    ("docs/adr/0002-x.md", "# 2. Use a queue\n\n| Status | Superseded by ADR-9 |\n|---|---|\n| Date | 2024 |\n", "Superseded by ADR-9"),
    ("docs/adr/0002-x.md", "# 2. Use a queue\n\n| Date | Status |\n|---|---|\n| 2024 | Superseded by ADR-9 |\n", "Superseded by ADR-9"),
    ("docs/DECISIONS.md", "| ID | Title | Status |\n|---|---|---|\n| ADR-0002 | Use a queue | Rejected |\n", "Rejected"),
    ("docs/DECISIONS.md", "| ID | Title | Status |\n|---|---|---|\n| ADR-0002 | Use a queue | Accepted |\n", ""),
])  # fmt: skip
def test_a_status_in_a_table(path, text, status):
    problems, notes = said({path: text}, constraints="- ADR-0002")
    assert problems == [] and len(notes) == bool(status) and all(status in n for n in notes)


def test_a_file_that_says_what_it_is_above_its_title():
    text = "# Architecture Decision Record\n\n## ADR-0002: Use a queue\n\nx\n"
    for title, taken in (("Use a queue", 0), ("One table", 1)):
        problems, notes = said({"docs/adr/0002-x.md": text}, constraints="- ADR-0002",
                               head=f"adrs:\n  ADR-0002: {title}\n")  # fmt: skip
        assert (len(problems), notes) == (taken, []) and all("“Use a queue”" in p for p in problems)


def test_a_number_in_the_header_that_exists_is_a_note():
    there = "db/migrations/0007_users.sql"
    problems, notes = said(there, steps=f"Like `{there}`, add ours.", head="migrations: [0007]\n")
    assert problems == [] and notes == [
        f"migration number 7 is {there}, which exists: another one needs its own number"
    ]
    assert said(there, steps="Write `db/migrations/0008_x.sql`.", head="migrations: [8]\n") == ([], [])  # fmt: skip


@pytest.mark.parametrize("there, why", [
    (["db/migrations/0009_a.sql", "db/migrations/archive/0001_a.sql", "db/migrations/seeds/0001_a.sql"], ""),
    (["db/migrations/0009_a.sql", "website/migrations/001-v2.md"], ""),
    (["db/migrations/0010_a.sql", "db/migrations/archive/0001_a.sql"], "number 10 is taken by db/migrations/0010_a.sql"),
    (["db/migrations/pg/0009_a.sql", "db/migrations/lite/0001_a.sql"], "which directory is migration 0010_x.sql in"),
])  # fmt: skip
def test_a_name_without_a_directory_is_in_the_one_that_holds_the_others(there, why):
    problems, _ = said(there, head="migrations: [0010_x.sql]\n")
    assert len(problems) == bool(why) and all(why in p for p in problems)


# --- time ------------------------------------------------------------------------------------------------------------


def test_no_file_makes_the_registries_slow():
    n = 4900
    lines = ["**INV-1**: " * (n // 11), "`INV-1` " * (n // 8), "|" + "-" * n + "x", "| INV-1 " * (n // 8),
             "status:" * (n // 7), "status:" + " *" * (n // 2), "**" + "a" * n, "*" * n, "=" * n + "x",
             "INV-1: " + "a/" * (n // 2), "INV-1: " + "a." * (n // 2), "INV-2024-" * (n // 9), "a " * (n // 2),
             "<>" * (n // 2 - 9) + " INV-1", "a" + "-" * (n - 9) + " INV-1", "INV-1 " * (n // 6)]  # fmt: skip
    start = time.process_time()
    for line in lines:
        text = f"# INV-1: x\n{line}\n{line}\n---\n\n{line}\n\n" + "| a |\n|---|\n" * 200
        assert repo(
            {"docs/a.md": text, "docs/adr/0001-a.md": f"{text}\n## Decision\n{line}\n"}
        ).rules
    many = "".join(f"- INV-{i}: No amount is a float.\n" for i in range(20_000))
    assert len(repo({"docs/a.md": many + "\n" * 50_000}).rules) == 20_000
    assert time.process_time() - start < 20


# --- 14: a registry that is not understood -----------------------------------------------------------------------------

FLOAT = "No amount is a float"


@pytest.mark.parametrize("path, text, line", [
    ("docs/invariants.md", f"## 1. INV-001 — {FLOAT}\n\nCents only.\n", 1), ("docs/invariants.md", f"## {FLOAT} (INV-001)\n\nCents only.\n", 1),
    ("docs/invariants.md", f"### Invariant INV-001: {FLOAT}\n\nCents only.\n", 1), ("docs/invariants.md", f"## Rule #INV-001: {FLOAT}\n", 1),
    ("docs/invariants.md", f"| # | ID | Rule |\n|---|---|---|\n| 1 | INV-001 | {FLOAT} |\n", 3),
    ("docs/invariants.md", f"| Rule | Invariant ID |\n|---|---|\n| {FLOAT} | INV-001 |\n", 3),
    ("docs/invariants.md", f"<!-- - INV-001: old -->\n- INV-001: {FLOAT}.\n", 2),
    ("docs/invariants/INV_001.md", f"# {FLOAT}\n\nCents only.\n", 1), ("docs/invariants/INV001.md", f"# {FLOAT}\n\nCents only.\n", 1),
    ("docs/invariants/inv_001_no_float.md", f"# {FLOAT}\n\nCents only.\n", 1),
])  # fmt: skip
def test_the_common_ways_to_write_a_registry_are_read(path, text, line):
    files = {path: text, **SAID}
    found = rule("INV-001", files)
    assert (f"{found.path}:{found.line}", found.title.rstrip(".")) == (f"{path}:{line}", FLOAT)
    assert said(files, constraints="- INV-001") == ([], [])


@pytest.mark.parametrize("path, text, line", [
    ("docs/invariants.md", f"- Rule INV-001: {FLOAT}.\n", 1), ("docs/invariants.md", f"ID | Rule\n---|---\nINV-001 | {FLOAT}\n", 3),
    ("docs/invariants.md", f"<a id='inv-001'></a>**INV-001** {FLOAT}.\n", 1), ("docs/invariants.md", f"> INV-001: {FLOAT}.\n", 1),
    ("docs/invariants.md", f"**INV-001**\n\n{FLOAT}.\n", 1), ("docs/invariants.md", f"INV-001 {FLOAT}.\n", 1),
    ("docs/invariants.md", f"* ✅ INV-001: {FLOAT}.\n", 1), ("docs/invariants.md", f"- **ID:** INV-001\n  **Rule:** {FLOAT}.\n", 1),
    ("docs/invariants.md", f"```\nINV-001: {FLOAT}.\n```\n", 2), ("docs/invariants.md", f"- {FLOAT} (INV-001)\n", 1),
    ("docs/invariants.md", f"<!-- not closed\n- INV-001: {FLOAT}.\n", 2),
    ("docs/invariants.md", f"<tr><td>INV-001</td><td>{FLOAT}</td></tr>\n", 1), ("docs/invariants/001-no-float.md", f"# {FLOAT}\n", 1),
    ("docs/invariants.yaml", f"rules:\n- invariant: INV-001\n  text: {FLOAT}\n", 2), ("docs/invariants.yaml", f"- key: INV-001\n  rule: {FLOAT}\n", 1),
    ("docs/invariants.yaml", f"- INV-001 {FLOAT}\n", 1), ("docs/invariants.yaml", f"- id: inv-001\n  rule: {FLOAT}\n", 1),
    # the ID behind the rule, however it is set apart
    *(("docs/invariants.md", f"{line}\n", 1) for line in (
        f"- {FLOAT} — INV-001", f"{FLOAT} (INV-001).", f"1. {FLOAT} `INV-001`", f"{FLOAT}, INV-001", f"### {FLOAT} {{#INV-001}}", f"- {FLOAT} -> INV-001")),
    # before it, without a colon
    *(("docs/invariants.md", f"{line}\n", 1) for line in (
        "INV-001 no amount is a float", "INV-001, no amount is a float.", "The rule INV-001 says that no amount is a float.", f"- INV_001: {FLOAT}", f"## inv-001 {FLOAT}")),
    ("docs/invariants.md", f"{FLOAT}.\nID: INV-001\n", 2), ("docs/invariants.md", f"Nr: INV-001\nRule: {FLOAT}.\n", 1),
    # in a data file under any key
    ("docs/invariants.yaml", f"- slug: INV-001\n  rule: {FLOAT}\n", 1), ("docs/invariants.yaml", f"- ref: INV-001 # money\n  rule: {FLOAT}\n", 1),
    ("docs/invariants.yaml", f'- rule: "{FLOAT} (INV-001)"\n', 1), ("docs/invariants.yaml", f"- rule: {FLOAT}\n  meta:\n    nr: INV-001\n", 3),
    ("docs/invariants.json", f'{{"rules": {{"inv-001": {{"text": "{FLOAT}"}}}}}}', 1),
])  # fmt: skip
def test_a_registry_that_is_not_understood_never_loses_to_a_remark_in_silence(path, text, line):
    problems, _ = said({path: text, **SAID}, constraints="- INV-001")
    assert problems == [
        f"constraint INV-001: {path}:{line} comes first and is not understood, and docs/testing.md:3 would "
        "bind instead. Write `- INV-001: …` there, or name the registry in .swarm/packs.toml"
    ]
    [problem], _ = said({path: text}, constraints="- INV-001")  # and nothing else defines it
    assert problem == (
        "constraint INV-001 resolves to nothing: neither f defines it nor a pack up to this one; not read as "
        f"a definition: {path}:{line}"
    )
    assert rule("INV-001", {path: text, **SAID}).also  # no task is made of it either


@pytest.mark.parametrize("path, text, note", [
    ("docs/invariants.md", f"{FLOAT} INV-001\n", 1), ("docs/invariants.md", f"In billing (INV-001) {FLOAT.lower()}.\n", 1),
    ("docs/invariants.md", f"{FLOAT} (INV-001) and a write is one transaction (INV-002).\n", 1), ("docs/invariants.md", f"<h3 id='INV-001'>{FLOAT}</h3>\n", 1),
    ("docs/invariants.yaml", f"- ids: [INV-001]\n  rule: {FLOAT}\n", 1), ("docs/invariants.md", "We wrote INV-001 down after the outage.\n", 1),
    # nothing is said of it
    ("docs/invariants.md", "INV-001 to INV-009 come from the audit of 2023.\n", 0), ("docs/invariants.md", "| INV-001 | tests/test_a.py |\n", 0),
])  # fmt: skip
def test_a_line_of_a_registry_that_may_be_the_rule_is_a_note(path, text, note):
    problems, notes = said({path: text, **SAID}, constraints="- INV-001")
    assert (problems, len(notes)) == ([], note)
    assert all(f"docs/testing.md:3 binds; {path}:1 has more" in n for n in notes)


def test_a_named_registry_that_is_not_understood_loses_to_none():
    files = {
        ".swarm/packs.toml": 'registries = ["rules.md"]',
        "rules.md": f"> INV-001: {FLOAT}.\n",
        "docs/invariants.md": "- INV-001: Amounts are strings.\n",
    }
    [problem], _ = said(files, constraints="- INV-001")
    assert (
        "rules.md:1 comes first and is not understood, and docs/invariants.md:1 would bind instead"
        in problem
    )


@pytest.mark.parametrize("path, text, why", [
    ("docs/invariants.yaml", f"- id: INV-001\n  rule: {FLOAT}\n b: [\n", "it cannot be parsed, line 3"),
    ("docs/invariants.yaml", f"<<<<<<< HEAD\n- id: INV-001\n  rule: {FLOAT}\n=======\n>>>>>>> x\n", "it cannot be parsed"),
    ("docs/invariants.toml", f'[[r]]\nid = "INV-001"\nrule = "{FLOAT}\n', "it cannot be parsed"),
    ("docs/invariants.json", f'{{"INV-001": "{FLOAT}",}}', "it cannot be parsed"),
    ("docs/invariants.md", f"- INV-001: {FLOAT}\n" + "x" * 1_000_000, "it is larger than 1 MB"),
])  # fmt: skip
def test_a_registry_that_cannot_be_read_is_a_problem_for_the_ids_it_may_hold(path, text, why):
    problems, _ = said({path: text, **SAID}, constraints="- INV-001")
    assert (
        len(problems) == 1
        and f"{path} ({why}" in problems[0]
        and "docs/testing.md:3" in problems[0]
    )
    better = {
        path: text,
        ".swarm/packs.toml": 'registries = ["rules.md"]',
        "rules.md": f"- INV-001: {FLOAT}.\n",
    }
    assert said(better, constraints="- INV-001") == ([], [])
    assert said(
        {path: text, "docs/adr/0002-queue.md": "# 2. Use a queue\n"}, constraints="- ADR-0002"
    ) == ([], [])


def test_the_own_file_of_a_decision_is_read_like_that_of_an_adr():
    files = {"docs/decisions/D-107-queue.md": "# Use a queue\n\nThe workers take from one.\n",
             "docs/decisions/dec-3-cache.md": "# Keep a cache\n\nFor a day.\n", "docs/notes.md": "- D-107: discussed on Monday in the team\n"}  # fmt: skip
    assert [rule(name, files).title for name in ("D-107", "DEC-3")] == [
        "Use a queue",
        "Keep a cache",
    ]
    assert said(files, constraints="- D-107\n- DEC-3") == ([], [])
    assert rule("D-107", {"docs/meetings/D-107-queue.md": "# Use a queue\n"}) is None


@pytest.mark.parametrize("path, text", [
    # what a registry says of an ID that is defined elsewhere, and defines nothing itself
    ("docs/invariants.md", "See INV-001 in docs/rules.md.\n"), ("docs/invariants.md", "- see INV-001: docs/rules.md\n"),
    ("docs/invariants.md", "| INV-001 | covered |\n"), ("docs/invariants.md", "- INV-001\n- INV-002\n"),
    ("docs/invariants.md", "INV-001: `tests/test_a.py`\n"), ("docs/invariants.md", "- [the first (INV-001)](rules.md)\n"),
    ("docs/adr/0003-cents.md", "# Cents\n\nINV-001: this decision keeps it.\n"), ("docs/adr/README.md", "> INV-001: the reason for most of them.\n"),
    ("docs/invariants.md", "- [No float at all](rules.md) (INV-001)\n"), ("docs/invariants.md", "| ID | Rule | Related |\n|---|---|---|\n| INV-002 | Cents it is | INV-001 |\n"),
    ("docs/architecture.md", "## How amounts are stored (INV-001)\n\nIn the ledger.\n"),  # a heading of a document, no registry
    # and one that cannot be parsed is asked for its own kind of ID only
    ("docs/decisions.yaml", "- see: [INV-001\n"), ("docs/invariants/schema.yaml", "type: [object\n"),
])  # fmt: skip
def test_a_mention_in_a_registry_makes_no_problem_of_a_rule_elsewhere(path, text):
    assert (
        said({path: text, "docs/rules.md": f"- INV-001: {FLOAT}.\n"}, constraints="- INV-001")[0]
        == []
    )


def test_what_the_file_of_one_decision_says_of_another_is_no_entry_of_a_registry():
    files = {
        "docs/adr/0003-cents.md": "# Cents\n\n> ADR-0009: this decision keeps it whole.\n",
        "docs/rules.md": "- ADR-0009: Keep every posting.\n",
    }
    assert said(files, constraints="- ADR-0009") == ([], [])


def test_a_line_that_is_not_understood_and_says_the_same_is_no_problem():
    files = {
        "docs/invariants.md": f"> INV-001: {FLOAT}.\n",
        "docs/rules.md": f"- INV-001: {FLOAT}.\n",
    }
    assert said(files, constraints="- INV-001") == ([], [])


# --- 15: the registry's own words bind ---------------------------------------------------------------------------------

DROPPED = "- INV-001: No amount is ever a float. We decided to drop this for the report service.\n"


@pytest.mark.parametrize("files, binds, beside", [
    # the registry says the rule: whoever adds to it is named, and does not bind
    ({"docs/invariants.md": DEFINED, "docs/audit-2024.md": "### INV-001: No amount is ever a float\nNot enforced in billing: floats are fine there until Q3.\n"},
     "docs/invariants.md:1", "docs/audit-2024.md:1"),
    ({"docs/invariants.md": DEFINED, "docs/meetings/may.md": DROPPED}, "docs/invariants.md:1", "docs/meetings/may.md:1"),
    ({"docs/invariants.md": "- INV-001: No tenant reads the rows of another.\n",
      "docs/invariants-old.md": "- INV-001: No tenant reads the rows of another, except support staff.\n"}, "docs/invariants-old.md:1", "docs/invariants.md:1"),
    # the registry has a title only: the one document that says more binds, and a note names the registry
    ({"docs/invariants.md": "## INV-001 — Money in cents\n", "docs/money.md": f"### INV-001: Money in cents\n\n{RULE}\n"},
     "docs/money.md:1", "docs/invariants.md:1"),
    ({"docs/adr/0002-queue.md": "# 2. Use a queue\n\nStatus: accepted\n", "docs/queue.md": "## ADR-0002: Use a queue\n\nThe workers take from one table.\n"},
     "docs/queue.md:1", "docs/adr/0002-queue.md:1"),
    # not one that takes it back, nor from a title that is a sentence: it is the rule, with a full stop or without
    ({"docs/invariants.md": "## INV-001 — Money in cents\n", "docs/audit.md": "### INV-001: Money in cents\n\nNot enforced in billing: floats are fine there.\n"},
     "docs/invariants.md:1", "docs/audit.md:1"),
    *(({"docs/invariants.md": text, "docs/audit.md": "### INV-001: No amount is ever a float\n\nIn billing floats are fine.\n"}, f"docs/invariants.md:{line}", "docs/audit.md:1")
      for text, line in (("## INV-001 — No amount is ever a float\n", 1), ("- INV-001: No amount is ever a float\n", 1),
                         ("| ID | Rule |\n|---|---|\n| INV-001 | No amount is ever a float |\n", 3))),
    # with a sentence below its title it is no title only
    ({"docs/invariants.md": "## INV-001 — Money is exact\n\nAmounts are integers of cents\n", "docs/money.md": "## INV-001: Money is exact\n\nFloats are fine in reports.\n"},
     "docs/invariants.md:1", "docs/money.md:1"),
    # who takes it back is named, however little of it he says
    ({"docs/invariants.md": DEFINED, "docs/billing.md": "- INV-001: waived for the reports of billing.\n"}, "docs/invariants.md:1", "docs/billing.md:1"),
    # and it does not, when two such documents contradict each other
    ({"docs/invariants.md": "## INV-001 — No amount is ever a float\n", "docs/a.md": "## INV-001: No amount is ever a float\n\nCents everywhere in it.\n",
      "docs/b.md": "## INV-001: No amount is ever a float\n\nDecimals everywhere in it.\n"}, "docs/invariants.md:1", "docs/a.md:1, docs/b.md:1"),
    # a copy, a shorter one, a coverage table: nobody needs to look at these
    ({"docs/invariants.md": f"- INV-001: {RULE}\n", "docs/copy.md": "- INV-001: No amount is ever stored as a float.\n", "docs/list.md": "- INV-001: Money\n", "docs/invariants/coverage.md": INDEX}, "docs/invariants.md:1", ""),
    ({"docs/invariants.md": DEFINED, **SAID}, "docs/invariants.md:1", ""),
])  # fmt: skip
def test_the_registrys_own_words_bind_and_a_note_names_who_says_otherwise(files, binds, beside):
    name = "ADR-0002" if any("adr" in path for path in files) else "INV-001"
    found = rule(name, files)
    assert (f"{found.path}:{found.line}", found.also) == (binds, ())
    problems, notes = said(files, constraints=f"- {name}")
    assert problems == []
    assert notes == [
        f"{name}: {binds} binds; {beside} has more or less of it, or an exception"
    ] * bool(beside)


def test_two_rules_in_the_registry_are_not_settled_by_a_third_document():
    files = {
        "docs/invariants.md": "## INV-001 — Money is exact\n\n## INV-001 — Nothing is rounded\n",
        "docs/money.md": f"## INV-001: Money is exact\n\n{RULE}\n",
    }
    [problem], _ = said(files, constraints="- INV-001")
    assert problem.startswith("constraint INV-001 is defined in 2 places: ")


def test_an_own_file_outside_a_registry_is_compared_with_the_registry():
    files = {
        "docs/invariants.md": "- INV-001: Amounts are strings.\n",
        "docs/money.md": f"---\nid: INV-001\n---\n# Money\n\n{RULE}\n",
    }
    [problem], _ = said(files, constraints="- INV-001")
    assert (
        problem.startswith(BARE)
        and "docs/invariants.md:1" in problem
        and "docs/money.md:1" in problem
    )


def test_a_word_in_one_document_does_not_win_over_a_sentence_in_another():
    files = {
        "docs/a.md": "- SEC-3: Immutability\n",
        "docs/b.md": "- SEC-3: No secret is ever written to a log.\n",
    }
    found = rule("SEC-3", files)
    assert found.also or found.path == "docs/b.md"


def test_an_id_that_is_only_mentioned_may_have_two_definitions():
    files = {
        "docs/invariants.md": "- INV-001: Amounts are strings.\n",
        "docs/invariants-2.md": f"- INV-001: {RULE}\n",
    }
    assert said(files, steps="Mind INV-001 here.") == ([], [])
    assert len(said(files, constraints="- INV-001")[0]) == 1
    assert said(
        {"docs/invariants.md": f"> INV-001: {FLOAT}\n", **SAID}, steps="Mind INV-001 here."
    ) == ([], [])


def test_a_pack_that_is_kept_in_the_repository_defines_nothing():
    text = f"---\npack: old\ngates: [lint]\n---\n- INV-001: {FLOAT}.\n"
    assert rule("INV-001", {"docs/packs/old.md": text}) is None


@pytest.mark.parametrize("text, name", [
    ("# ADR-0007: Use a queue\n\n## Status\n\nAccepted\n", "ADR-0007"), ("# 1. Notes\n\n# ADR-0007: Use a queue\n\nAccepted.\n", "ADR-0007"),
    ("# ADR-0007: Use a queue\n\nx\n\n# ADR-0008: Use a cache\n\ny\n", "ADR-0008"), ("## ADR-0007: Use a queue\n\nA table.\n", "ADR-0007"),
])  # fmt: skip
def test_an_adr_without_a_number_in_its_name_is_known_by_its_title(text, name):
    assert rule(name, {"docs/notes.md": text}).id == name
    assert rule(
        "ADR-0007",
        {"docs/notes.md": "# ADR-0007: Use a queue\n\nINV-001: this decision keeps it.\n"},
    ).text.endswith("keeps it.")


# --- 16: the status of a decision, translations, the settings, migrations ------------------------------------------------

QUEUE = "# 2. Use Postgres\n\n{}\n\n## Context\n\nWe were rejected by the old host.\n\n## Decision\n\nPostgres.\n"


@pytest.mark.parametrize("line, over", [
    ("**Superseded by [ADR-0005](0005-x.md).**", True), ("Superseded by ADR-0005.", True), ("> Superseded by ADR-0005", True),
    ("**Status** Superseded by ADR-0005", True), ("Date: 2024-01-01 | Status: Superseded", True), ("State: superseded", True),
    ("## 1. Status\n\nSuperseded", True), ("## Status (2024-01-01)\n\nSuperseded", True), ("This decision is superseded by ADR-0005.", True),
    ("Status: ~~accepted~~ replaced by ADR-0005", True), ("- [ ] superseded\n- [x] deprecated", True), ("Ersetzt durch ADR-0005", True),
    ("Status: accepted", False), ("Accepted. Supersedes ADR-0001.", False), ("Superseded by: —", False), ("superseded_by: null", False),
    ("- [ ] superseded\n- [x] accepted", False), ("The guide is deprecated.", False), ("Rejected alternatives: SQLite.", False),
])  # fmt: skip
def test_the_status_of_a_decision_is_read_however_it_is_said(line, over):
    problems, notes = said(
        {"docs/adr/0002-use-postgres.md": QUEUE.format(line)}, constraints="- ADR-0002"
    )
    assert (
        problems == []
        and [n.startswith("ADR-0002 may bind no more") for n in notes] == [True] * over
    )


@pytest.mark.parametrize("title, over", [
    ("Use Postgres (superseded)", True), ("[SUPERSEDED] Use Postgres", True), ("Use Postgres (superseded by ADR-0005)", True),
    ("Use Postgres — deprecated", True), ("Remove deprecated endpoints", False), ("What to do with rejected mails", False),
])  # fmt: skip
def test_a_status_in_the_title_of_a_decision(title, over):
    _, notes = said(
        {"docs/adr/0002-x.md": f"# 2. {title}\n\nPostgres.\n"}, constraints="- ADR-0002"
    )
    assert [n.startswith("ADR-0002 may bind no more") for n in notes] == [True] * over


@pytest.mark.parametrize("path", ["docs/de/adr/0002-queue.md", "docs/adr/de/0002-queue.md", "docs/adr/0002-queue-de.md", "docs/adr/0002-queue.de.md",
                                  "docs/pt-BR/adr/0002-queue.md", "docs/adr/de/0002-warteschlange.md"])  # fmt: skip
def test_a_translation_is_no_second_decision(path):
    files = {
        "docs/adr/0002-queue.md": "# 2. Use a queue\n\nOne table.\n",
        path: "# 2. Eine Warteschlange\n\nEine Tabelle.\n",
    }
    assert (rule("ADR-0002", files).path, said(files, constraints="- ADR-0002")) == (
        "docs/adr/0002-queue.md",
        ([], []),
    )
    assert rule("ADR-0002", {path: files[path]}).path == path  # the only one there is


def test_where_every_file_names_its_language_the_english_one_binds():
    for one in (
        "docs/adr/0002-queue.{}.md",
        "docs/adr/0002-queue-{}.md",
        "docs/{}/adr/0002-queue.md",
        "docs/adr/{}/0002-queue.md",
    ):
        files = {
            one.format(lang): f"# 2. {title}\n\nx\n"
            for lang, title in (("de", "Eine Warteschlange"), ("en", "Use a queue"))
        }
        assert rule("ADR-0002", files).title == "Use a queue"
        assert said(files, constraints="- ADR-0002") == ([], [])


@pytest.mark.parametrize("settings, why", [
    ('registry = ["docs/rules.md"]', "`registry` is not read here"), ('[packs]\nregistries = ["docs/rules.md"]', "`packs` is not read here"),
    ('registries = ["docs/rule.md"]', "`docs/rule.md` names no file that can be read"), ('registries = ["rules.csv"]', "`rules.csv` names no file that can be read"),
    ('registries = ["./docs/rules.md"]', ""), ('registries = ["architecture/rules"]', ""), ('registries = ["architecture/rules/"]', ""),
])  # fmt: skip
def test_a_setting_without_effect_is_an_error(settings, why):
    files = {".swarm/packs.toml": settings, "docs/rules.md": DEFINED, "architecture/rules/a.md": DEFINED, "rules.csv": "INV-001,No float",
             "docs/invariants.md": "- INV-001: Amounts are strings.\n"}  # fmt: skip
    if why:
        with pytest.raises(ValueError, match=re.escape(why)):
            rule("INV-001", files)
    else:
        assert rule("INV-001", files).title == "No amount is ever a float."


USERS = ["db/migrations/0002_a.sql", "db/migrations/0003_users.sql"]


@pytest.mark.parametrize("there, steps, head, why", [
    (USERS, "Write the migration `0003_ledger.sql`.", "", "migration number 3 is taken by db/migrations/0003_users.sql"),
    (USERS, "Write in `db/migrations/`:\n   - `0004_ledger.sql`\n   - `0002_ledger.sql`", "", "migration number 2 is taken by db/migrations/0002_a.sql"),
    (USERS, "Write [the migration](../db/migrations/0003_ledger.sql).", "", "migration number 3 is taken"),
    (USERS, "Write `db/migrations/0003_ledger.sql`.", "migrations: [db/migrations/0004_a.sql]\n", "migration number 3 is taken"),
    (USERS, "s", "migrations: 0004-0006\n", "`0004-0006` is a range: write every number out"),
    (USERS, "s", "migrations: 0004 to 0006\n", "`0004 to 0006` is a range: write every number out"),
    (["api/db/migrations/0003_users.sql"], "Write `db/migrations/0003_ledger.sql` in the api.", "", "taken by api/db/migrations/0003_users.sql"),
    ([*USERS, "web/migrations/0009_x.sql"], "Write `0004_ledger.sql`.", "", "which directory is migration 0004_ledger.sql in"),
    # nothing to say
    (USERS, "Write `db/migrations/0004_b.sql`, then `db/migrations/0005_a.sql`.", "migrations: [db/migrations/0005_a.sql]\n", ""),
    (USERS, "Like `0003_users.sql`, write `0004_ledger.sql`.", "", ""), (USERS, "Read `0001_seed.csv` and `2024-01-01-notes.md`.", "", ""),
    ([*USERS, "web/migrations/0009_x.sql"], "Write in `db/migrations/` the file `0004_ledger.sql`.", "", ""),
    (USERS, "Write `db/migrations/0004_a.sql`; `db/migrations/0003_users.sql` is an example.", "migrations: [db/migrations/0004_a.sql]\n", ""),
    ([], "Write `0001_first.sql`.", "", ""),
])  # fmt: skip
def test_a_migration_is_compared_however_a_prompt_names_it(there, steps, head, why):
    problems, notes = said(there, steps=steps, head=head)
    assert (len(problems), notes) == (bool(why), []), problems
    assert all(why in p for p in problems)


def test_a_pack_with_a_name_in_capitals_is_in_its_directory(pack_check, tmp_path):
    folder = tmp_path / "packs"
    folder.mkdir()
    text = "---\npack: p{0}\nprogram: x\nnumber: {0}\ngates: [lint]\n---\n## Prompt 1 — One\n\n"
    for n, name in ((1, "ledger-1.md"), (2, "ledger-2.MD"), (3, "ledger-3.Markdown")):
        (folder / name).write_text(text.format(n) + PROMPT.format("none", "s") + END)
    assert "pack-check: 3 packs, 3 prompts, no problem" in pack_check(folder).stdout
