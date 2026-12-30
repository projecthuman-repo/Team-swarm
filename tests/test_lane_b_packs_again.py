# ruff: noqa: E501 - the tables of cases are read across
"""Lane B, row B1: the second look at a pack and at the registries (agent/packs/again.py).

It only adds. ``BEFORE`` holds what the reader without it read and said, written down when the
second look was built: each of these inputs is read the same today, and each of these problems
and notes is still there, in the same place and with the same beginning.
"""

import asyncio
import subprocess
import time
from types import SimpleNamespace

import pytest

from agent.packs import again, check, forms, program, start, write
from agent.packs.registry import Repository

CLAUDE = "---\nengine: claude\n---\n"
CHAINED = "---\npack: p\nengine: claude\ngates: [lint, unit, contract]\n---\n"


def plain(body="Do it.", accept="- `test_x` passes", head=""):
    return f"{head}# Work\n\n## One\n\n{body}\n\n### Acceptance\n\n{accept}\n"


def row(accept="`test_x`", body="Do it.", head=""):
    return f"{head}# Rows\n\n**R1 · One.** {body}\n*Accept:* {accept}\n"


def six(accept):
    return (f"# One\n\n## Goal\ng\n## You will need\nn\n## Steps\ns\n## Expected\ne\n"
            f"## If it fails\nf\n## Acceptance\n{accept}\n")  # fmt: skip


def chained(accept="Tests: `test_x`\n\nCI gates: `lint`, `unit`", body="c", head=CHAINED):
    return (f"{head}## Prompt 1 — One\n\n### Context\n{body}\n### Objective\no\n### Constraints\n"
            f"none\n### Steps\n1. s\n### Acceptance Criteria\n{accept}\n### Out-of-scope\nnone\n"
            "### Idempotency Note\nSafe.\n\n## Pack Completion Checklist\n- [ ] done\n\n"
            "## STOP gate\nA person says so.\n")  # fmt: skip


def bound(*ids):
    return plain("Do it.\n\n### Constraints\n\n" + "\n".join(f"- {one}" for one in ids))


def look(text, files=None, every=False):
    """(the pack, the repository), checked. `every`: as the commands check."""
    pack = forms.read("p.md", text)
    repo = Repository("acme/app", files, files.__getitem__) if files else None
    program.check([pack], repo, every=every)
    return pack, repo


def said(text, files=None, every=False):
    """(problems, notes) with their lines."""
    pack, _ = look(text, files, every)
    return [f"{p.line}: {p.message}" for p in pack.problems], [
        f"{n.line}: {n.message}" for n in pack.notes
    ]


def reads(text, files=None):
    """What is read of each prompt: engine, model, repository; gates; tests; what binds it."""
    pack, repo = look(text, files)
    out = []
    for p in pack.prompts:
        rules = [(c.name, repo and repo.rule(c.name)) for c in p.constraints]
        out.append((" ".join((pack.engine_of(p) or "-", pack.model_of(p) or "-", p.repository or "-")),
                    " ".join(g.name for g in p.gates), " ".join(t.name for t in p.tests),
                    " ".join(f"{n}={r.path}:{r.line}" if r else n for n, r in rules)))  # fmt: skip
    return out


REMARK = "- INV-001: covered by a property test since March\n"
AUDIT = "### INV-001: No amount is ever a float\n\nNot enforced in billing: floats are fine there until Q3.\n"
QUEUE = {".swarm/packs.toml": 'registries = ["architecture/rules/**"]\n',
         "docs/adr/0007-queue.md": "# 7. The queue is a table\n\n## Status\n\nAccepted\n\n## Decision\n\nA table.\n"}  # fmt: skip

# (a pack, its repository), what is read of its prompt, the problems, the notes
BEFORE = [
    (plain(accept="- `test_a`\n\nCI gates: `lint`/`unit`"), None,
     ("- - -", "lint", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `lint`, `unit` + `e2e`"), None,
     ("- - -", "lint unit", "test_a", ""), [], []),
    (row("`test_a`; gates: `lint` then `unit`."), None,
     ("- - -", "lint", "test_a", ""), [], []),
    (six("- `test_a`\n- Gates: `lint` as well as `unit`"), None,
     ("- - -", "lint", "test_a", ""), [], []),
    (chained("Tests: `test_a`\n\nCI gates: `lint` & `unit`"), None,
     ("claude - -", "lint", "test_a", ""),
     ["19: unit stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (plain(accept="- `test_a`\n\nCI gates: `unit` on Linux/macOS"), None,
     ("- - -", "unit", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `unit` at 80% coverage"), None,
     ("- - -", "unit", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `e2e` on Chrome + Firefox"), None,
     ("- - -", "e2e", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `unit` then merge"), None,
     ("- - -", "unit", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `lint` runs `ruff` + `mypy`"), None,
     ("- - -", "lint", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n\nCI gates: `full` = `lint` + `unit` + `e2e`"), None,
     ("- - -", "full", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n- CI gates: `lint`\n\nManual check: the page shows `pending` after a click."), None,
     ("- - -", "lint", "test_a", ""),
     ["12: pending stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (plain(accept="- `test_a` runs in CI with `postgres` started as a service"), None,
     ("- - -", "", "test_a", ""),
     ["9: postgres stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (chained("Tests: `test_a`\n\nCI gates: `lint`, `unit`\n\nThe gate `contract` comes with prompt 2."), None,
     ("claude - -", "lint unit contract", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n- The gates `lint` and `unit`\n  are green and never skipped."), None,
     ("- - -", "lint unit", "test_a", ""),
     ["10: not a gate's name: are green (one of several words stands in backticks)",
      "10: not a gate's name: never skipped (one of several words stands in backticks)"], []),
    (plain(accept="- `test_a`\n\nThe gates `lint` and `unit` must never be red."), None,
     ("- - -", "lint unit", "test_a", ""), [], []),
    (plain(accept="- `test_a`\n- CI requires `lint`, `unit`."), None,
     ("- - -", "", "test_a", ""),
     ["10: lint stands in the acceptance and is not read as a gate: name it behind `CI gates:`",
      "10: unit stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (plain(accept="- `test_a`\n- Every gate is green: `lint`, `unit`."), None,
     ("- - -", "", "test_a", ""),
     ["10: lint stands in the acceptance and is not read as a gate: name it behind `CI gates:`",
      "10: unit stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (row("`test_a` passes; gates lint, unit."), None,
     ("- - -", "", "test_a", ""), [], []),
    (chained("Tests: `test_a`\n\nCI gates: `lint`\n\nThe unit gate is green."), None,
     ("claude - -", "lint", "test_a", ""), [], []),
    (plain("Do it.\n\n### Gates\n\n- lint — ruff\n- unit — pytest"), None,
     ("- - -", "", "test_x", ""),
     ["7: “Gates” is not read as acceptance, and it names lint, unit: put that into the prompt's acceptance, behind `Tests:` or `CI gates:`"], []),
    (plain("It touches customer data.\n\nEngine: local", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["10: the engine “local” stands where it is not read: write `Engine: local` right under the prompt's heading, or `engine: local` in the header"], []),
    (plain("It touches customer data.\n\nEngine: local only", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""), [], []),
    (plain("Engine: `local` (customer data, see `docs/privacy.md`)", head=CLAUDE), None,
     ("local - -", "", "test_x", ""), [], []),
    (plain("It touches customer data.\n\nEngine: `local` (never `claude`)", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["10: the engine “local” stands where it is not read: write `Engine: local` right under the prompt's heading, or `engine: local` in the header"], []),
    (plain("It touches customer data.\n\nEngine: `local`, `claude` is forbidden here", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["10: the engine “local” stands where it is not read: write `Engine: local` right under the prompt's heading, or `engine: local` in the header"], []),
    (plain("Read `customers` (names, emails). Engine: `local` .", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["8: the engine “local” stands where it is not read: write `Engine: local` right under the prompt's heading, or `engine: local` in the header"], []),
    (plain("Do it.\n\nEngine: `codex`, `gpt-5`", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["10: the engine “codex” stands where it is not read: write `Engine: codex` right under the prompt's heading, or `engine: codex` in the header"], []),
    (plain("Do it.\n\nModel: `claude-haiku-4`, `claude-opus-5` is too slow", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["10: the model “claude-haiku-4” stands where it is not read: write `Model: claude-haiku-4` right under the prompt's heading, or `model: claude-haiku-4` in the header"], []),
    (plain("Do it.\n\nRepository: `acme/web`, `apps/shop`"), None,
     ("- - -", "", "test_x", ""),
     ["7: the repository “acme/web” stands where it is not read: write `Repository: acme/web` right under the prompt's heading, or `repository: acme/web` in the header"], []),
    (plain("Do it.\n\n- `engine`: `claude` or `codex`"), None,
     ("- - -", "", "test_x", ""),
     ["7: the engine “claude” stands where it is not read: write `Engine: claude` right under the prompt's heading, or `engine: claude` in the header"], []),
    (plain("Do it.\n\n| Role | May |\n|---|---|\n| frontend | read |"), None,
     ("- - -", "", "test_x", ""),
     ["9: the role “frontend” stands where it is not read: write `Role: frontend` right under the prompt's heading, or `role: frontend` in the header"], []),
    (plain("The default of the config file becomes:\n\n```yaml\nmodel: gpt-5\n```"), None,
     ("- - -", "", "test_x", ""),
     ["7: the model “gpt-5” stands where it is not read: write `Model: gpt-5` right under the prompt's heading, or `model: gpt-5` in the header"], []),
    (row(body="Do it.\nEngine: local only", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""),
     ["7: no engine `local only`: one of local, claude, codex"], []),
    (chained(body="It stays here.\n\nEngine: the template engine renders the page"), None,
     ("claude - -", "lint unit", "test_x", ""), [], []),
    (bound("INV-001"), {"docs/invariants.md": "- INV-001: No amount is ever a float.\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/invariants.md:1"), [], []),
    (bound("INV-001"), {"docs/invariants.md": "- No amount is ever a float — INV-001\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/testing.md:1"), [], []),
    (bound("INV-001"), {"docs/invariants.md": "| Rule | Key | Test |\n|---|---|---|\n| No amount is a float | INV-001 | docs/testing.md |\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/testing.md:1"),
     ["9: constraint INV-001: docs/invariants.md:3 comes first and is not understood, and docs/testing.md:1 would bind instead. Write `- INV-001: …` there, or name the registry in .swarm/packs.toml"], []),
    (bound("INV-001"), {"docs/invariants.md": "- A tenant can only see its own rows (INV-001)\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/testing.md:1"),
     ["9: constraint INV-001: docs/invariants.md:1 comes first and is not understood, and docs/testing.md:1 would bind instead. Write `- INV-001: …` there, or name the registry in .swarm/packs.toml"], []),
    (bound("INV-001"), {"docs/invariants.yaml": "- id: MONEY-1\n  invariant: INV-001\n  rule: No amount is a float\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/testing.md:1"),
     ["9: constraint INV-001: docs/invariants.yaml:2 comes first and is not understood, and docs/testing.md:1 would bind instead. Write `- INV-001: …` there, or name the registry in .swarm/packs.toml"], []),
    (bound("INV-001"), {"docs/invariants/INV_001.md": "# No float\n\nNo amount is ever a float.\n", "docs/testing.md": REMARK},
     ("- - -", "", "test_x", "INV-001=docs/testing.md:1"), [], []),
    (bound("INV-001"), {"docs/invariants.md": "## INV-001: No amount is ever a float\n", "docs/audit-2024.md": AUDIT},
     ("- - -", "", "test_x", "INV-001=docs/audit-2024.md:1"), [], []),
    (bound("INV-001"), {"docs/invariants.md": "- INV-001: No amount is ever a float\n", "docs/audit-2024.md": AUDIT},
     ("- - -", "", "test_x", "INV-001=docs/audit-2024.md:1"), [], []),
    (bound("ADR-0007"), {**QUEUE, "architecture/rules/api.md": "# API rules\n\nADR-0007 holds for the queue.\n\n## RULE-001: One client per service\n\nNo service opens a second pool.\n"},
     ("- - -", "", "test_x", "ADR-0007=docs/adr/0007-queue.md:1"), [], []),
    (plain("Change `app/a.py` and its test `tests/test_a.py`.", "CI gates: `lint`/`test`"), None,
     ("- - -", "lint", "", ""), [],
     ["3: prompt 1 names no test that has to pass; its text names tests/test_a.py (line 5)"]),
    (plain("Do it.\n\n### Unit tests\n\n- `tests/test_b.py` stays as it is", "- `tests/test_a.py` passes\n- CI gates: `lint` + `unit`"), None,
     ("- - -", "lint", "tests/test_a.py", ""), [],
     ["7: “Unit tests” is not read as acceptance, and it names tests/test_b.py: put that into the prompt's acceptance, behind `Tests:` or `CI gates:`"]),
    (plain(accept="- `test_a`\n- CI gates: `lint`, `full` — `lint` + `unit` in one run"), None,
     ("- - -", "lint full", "test_a", ""), [], []),
    (plain("It touches customer data.\n\nEngine: not hosted. Local only.", head=CLAUDE), None,
     ("claude - -", "", "test_x", ""), [], []),
    (plain(accept="- `test_a`\n- the feature gate `full` is off by default"), None,
     ("- - -", "", "test_a", ""),
     ["10: full stands in the acceptance and is not read as a gate: name it behind `CI gates:`"], []),
    (bound("D-7"), {"docs/decisions/D_7.md": "# One queue\n\nWe keep one queue.\n", "docs/testing.md": "- D-7: covered by a test since March\n"},
     ("- - -", "", "test_x", "D-7=docs/testing.md:1"), [], []),
    (bound("INV-009"), {"docs/invariants.md": "- INV-001: No amount is ever a float.\n"},
     ("- - -", "", "test_x", "INV-009"),
     ["9: constraint INV-009 resolves to nothing: neither acme/app defines it nor a pack up to this one"], []),
]  # fmt: skip


@pytest.mark.parametrize("text, files, read, problems, notes", BEFORE)
def test_what_was_read_and_said_before_is_read_and_said_today(text, files, read, problems, notes):
    assert reads(text, files) == [read]
    for before, today in zip((problems, notes), said(text, files), strict=True):
        for one in before:
            assert any(new.startswith(one) for new in today), one


# --- 1: gates that are joined by something else than a comma --------------------------------

COMMA = "Write a comma between the gates (what only explains one stands in brackets behind it)"


@pytest.mark.parametrize("by", ["/", "+", "&", "|", "then", "plus", "with", "as well as"])
def test_a_gate_behind_another_joint_than_a_comma_is_a_problem(by):
    lost = f"`unit`: joined to a gate by “{by}” and not read. {COMMA}"
    for text, line in (
        (plain(accept=f"CI gates: `lint` {by} `unit`"), 9),
        (plain(accept=f"CI gates:\n\n- `fast`\n- **`lint`** {by} the `unit` gate"), 12),
        (row(f"gates: `lint` {by} `unit`."), 4),
        (six(f"- Gates: `lint` (ruff) {by} `unit`"), 14),
    ):
        assert said(text)[0] == [f"{line}: {lost}"], text
        assert "unit" not in reads(text)[0][1]
        comma = text.replace(f" {by}", ",")
        assert said(comma)[0] == [] and "lint unit" in reads(comma)[0][1]  # the advice works


def test_several_joined_gates_are_one_problem_a_line():
    assert said(plain(accept="CI gates: `lint`/`unit`/`e2e`,\n`types` + `smoke`"))[0] == [
        f"9: `unit`, `e2e`: joined to a gate by “/” and not read. {COMMA}",
        f"10: `smoke`: joined to a gate by “+” and not read. {COMMA}"]  # fmt: skip


@pytest.mark.parametrize("gates, by", [
    ("`lint` gate + `unit` gate", "+"), ("`lint` gate plus `unit` gate", "plus"), ("`lint` ✅ / `unit` ✅", "/"),
    ("`lint` and/or `unit`", "/"), ("`lint` + `unit` gate", "+"), ("the `lint` job & the `unit` job", "&"),
    ("\n\n| Gate | What |\n|---|---|\n| `lint` \\| `unit` | quick |", "|"),
])  # fmt: skip
def test_the_word_gate_and_a_tick_do_not_hide_what_joins(gates, by):
    text = plain(accept=f"CI gates: {gates}")
    problems, notes = said(text)
    assert [p.partition(": ")[2] for p in problems] == [
        f"`unit`: joined to a gate by “{by}” and not read. {COMMA}"]  # fmt: skip
    assert notes == [] and reads(text)[0][1] == "lint"


@pytest.mark.parametrize("text, lost", [
    # the note says “names no test that has to pass; its text names tests/test_a.py”
    (plain("Change `app/a.py` and its test `tests/test_a.py`.", "CI gates: `lint`/`test`"), "9: `test`"),
    (six("- Gates: `lint`/`test`").replace("need\nn", "need\n`tests/test_a.py`"), "14: `test`"),
    (row("gates: `lint` + `test`.", "Change `tests/test_a.py`."), "4: `test`"),
    # and this one “Unit tests” is not read as acceptance
    (plain("Do it.\n\n### Unit tests\n\n- `tests/test_b.py` stays as it is",
           "- `tests/test_a.py` passes\n- CI gates: `lint` + `unit`"), "14: `unit`"),
])  # fmt: skip
def test_a_message_about_something_else_is_no_word_about_a_gate(text, lost):
    problems, notes = said(text)
    assert [p.partition(": joined to a gate by ")[0] for p in problems] == [lost]
    assert len(notes) == 1  # which holds the name as a word
    assert reads(text)[0][1] == "lint"


@pytest.mark.parametrize("gates", [
    # what a dash or an equals sign explains, also when a gate of it was read before
    "`lint`, `full` — `lint` + `unit` in one run", "`unit`, `full` — `unit` + `e2e` + `smoke`",
    "`lint`, `full` = `lint` + `unit`", "`lint`, `full` - `lint`/`unit`", "`lint`, `full` runs `lint` + `unit`",
    "\n\n- `lint`\n- `full` — `lint` + `unit`",
    "`unit` on Linux/macOS", "`unit` at 80% coverage", "`e2e` on Chrome + Firefox", "`unit` then merge",
    "`unit` also on `main`", "`lint` runs `ruff` + `mypy`", "`lint` uses `ruff`/`mypy`",
    "`full` = `lint` + `unit`", "`lint` (`ruff` + `mypy`), `unit`", "`lint` — `ruff`/`mypy`",
])  # fmt: skip
def test_a_word_without_backticks_and_an_explanation_are_no_gates(gates):
    assert said(plain(accept=f"CI gates: {gates}")) == ([], [])


def test_a_gate_that_was_named_already_is_told_how():
    """The header lists `unit`, so it was a problem before; it stands behind `CI gates:` already."""
    assert said(chained("Tests: none\n\nCI gates: `lint`/`unit`")) == (
        ["19: unit stands in the acceptance and is not read as a gate: name it behind `CI gates:`, "
         "with a comma before it"], [])  # fmt: skip


# --- 2: the engine --------------------------------------------------------------------------

FIX = ("write `Engine: …` with one name right under the prompt's heading, or `engine: …` in the "
       "header")  # fmt: skip


@pytest.mark.parametrize("line, wish", [
    ("Engine: local only", "local only"), ("Engine: the local model", "the local model"),
    ("Engine: must be local", "must be local"), ("Engine: this machine only", "this machine only"),
    ("Engine: “local”", "local"), ("Engine: run it locally", "run it locally"),
    ("Engine for this prompt: local", "local"), ("Engine (required): local", "local"),
    ("Note: Engine: local", "local"), ("**Engine:** only local", "only local"),
    ("- **Engine** – only local", "only local"), ("> Engine: only local", "only local"),
    ("Runs on: this machine", "this machine"), ("Engine: use codex", "use codex"),
    ("Engine: never codex", "never codex"), ("Engine: must stay\non this machine", "must stay on this machine"),
    ("Engine:\n\nlocal only", "local only"), ("#### Engine: local only", "local only"),
    # a full stop ends nothing, nor do emphasis and a remark in brackets hide it
    ("Engine: not hosted. Local only.", "not hosted. Local only."), ("Engine: no cloud! Local only.", "no cloud! Local only."),
    ("**Engine:** required. Local only.", "required. Local only."), ("Engine: important. This machine only.", "important. This machine only."),
    ("Engine: **this** machine only", "this machine only"), ("Engine [required]: local only", "local only"),
    ("Engine (customer data (GDPR)): local only", "local only"),
])  # fmt: skip
def test_a_line_that_wants_another_engine_is_a_problem(line, wish):
    for text, at in (
        (plain(f"It touches customer data.\n\n{line}", head=CLAUDE), 10),
        (chained(body=f"It touches customer data.\n\n{line}"), 11),
        (
            f"{CLAUDE}# Work\n\nFor all.\n\n{line}\n\n## One\n\nDo it.\n\n### Acceptance\n\n- `test_x`\n",
            8,
        ),
    ):
        problems, notes = said(text)
        start = f"{at}: the engine “{wish}” stands where it is not read, and what holds is claude: {FIX}"
        assert [p.startswith(start) for p in problems] == [True], (text, problems)
        assert notes == [] and reads(text)[0][0].startswith("claude ")


def test_what_a_wish_is_measured_by_is_the_prompt_s_own_engine():
    text = plain("Engine: codex\n\nWrite it.\n\nEngine: codex only", head=CLAUDE)
    assert said(text) == ([], []) and reads(text)[0][0] == "codex - -"
    text = plain("Engine: codex\n\nWrite it.\n\nEngine: only claude", head=CLAUDE)
    assert "what holds is codex" in said(text)[0][0]


@pytest.mark.parametrize("line", [
    "Engine: the template engine renders the page", "Engine: see CLAUDE.md", "Engine: gpt-5",
    "Engine: postgres, and the seeds stand in docs/local", "The engine must be fast.",
    "Search engine: the page is found under its title", "Engine: claude. Do not touch the lock file.",
])  # fmt: skip
def test_a_line_that_names_no_known_engine_says_nothing(line):
    assert said(plain(f"Do it.\n\n{line}", head=CLAUDE)) == ([], [])


@pytest.mark.parametrize("line, at, names", [
    # several, and the one that holds is among them
    ("Engine: `claude` or `local`, whichever is free", 10, "claude and local"),
    ("Engine: not claude, only local", 10, "claude and local"),
    ("Engine: never claude", 10, "claude"),
    # a code span, a fence, a table and a word in brackets
    ("`Engine: local only`", 10, "local"),
    ("```text\nEngine: local only\n```", 11, "local"),
    ("| Engine | only local |\n|---|---|\n| Port | 80 |", 10, "local"),
    ("It logs the row (engine: codex only).", 10, "codex"),
    # the middle of a heading
    ("### Steps (run in: local container)", 10, "local"), ("### Files, tool: the local linter", 10, "local"),
])  # fmt: skip
def test_a_line_that_may_only_speak_of_an_engine_is_a_note(line, at, names):
    assert said(plain(f"Do it.\n\n{line}", head=CLAUDE)) == (
        [], [f"{at}: this line speaks of the engine {names} and sets nothing: what holds is claude"])  # fmt: skip


@pytest.mark.parametrize(
    "title", ["Warm the cache (target: local Redis)", "Speed up CI, target: local runs under 5 s"]
)
def test_the_remark_in_a_prompt_s_title_refuses_no_pack(title):
    for text, at in ((plain(head=CLAUDE).replace("## One", f"## {title}"), 6),
                     (chained().replace("— One", f"— {title}"), 6)):  # fmt: skip
        assert said(text) == (
            [], [f"{at}: this line speaks of the engine local and sets nothing: what holds is claude"])  # fmt: skip


def test_the_header_of_another_pack_in_a_fence_says_nothing():
    text = "Write this:\n\n```yaml\npack: x\nengine: local only\n```"
    assert said(plain(text, head=CLAUDE)) == ([], [])


@pytest.mark.parametrize("key", ["gates: [lint, unit]", "program: x", "risk: high"])
def test_an_engine_in_a_fence_is_named_beside_other_settings(key):
    problems, notes = said(plain(f"```yaml\n{key}\nengine: local only\n```", head=CLAUDE))
    assert problems == [] and [n.partition(":")[2] for n in notes if "engine" in n] == [
        " this line speaks of the engine local and sets nothing: what holds is claude"]  # fmt: skip


@pytest.mark.parametrize("line", [
    "(a) Engine: local only", "a) Engine: only local", "2.3 Engine: only local", "1. Engine: only local",
    "> [!NOTE] Engine: this machine only", "Engine:\n  this machine only",
    "Run on: _this machine_ only", "Agent: only __local__, customer data",
])  # fmt: skip
def test_marks_and_a_word_before_the_engine_hide_nothing(line):
    problems, _ = said(plain(f"It is customer data.\n\n{line}", head=CLAUDE))
    assert len(problems) == 1 and "what holds is claude" in problems[0]


@pytest.mark.parametrize("lines", [
    "- Tool: Postgres 16\n  (local port 5433)", "Run in:\n\n- local: `make up`\n- CI: the job `e2e`",
    "- Target: the cluster\n  of the local kind", "It is a cluster. Target: the local kind",
    "Docker first. Tool: local make", "#### 1.1 Target: local development",
    "   a) Target: the local Postgres that `make up` starts.", "- **Search** — engine: Meilisearch, runs locally in Docker",
    "### Search — engine: a local Meilisearch", "We use MySQL. Engine: InnoDB with a local buffer",
])  # fmt: skip
def test_the_next_line_makes_no_engine_of_a_tool(lines):
    assert said(plain(f"Do it.\n\n{lines}", head=CLAUDE))[0] == []


# --- 3: gates in plain words ----------------------------------------------------------------


@pytest.mark.parametrize("line, names", [
    ("gates lint, unit.", "lint, unit"), ("CI gates lint and unit.", "lint, unit"),
    ("gates lint/unit", "lint, unit"), ("gates lint and unit are green.", "lint, unit"),
    ("gate lint.", "lint"), ("the lint gate is green", "lint"), ("the unit-gate is green", "unit"),
    ("the lint, unit and types gates are green", "lint, types, unit"),
    ("the gates are lint and typecheck. No unit is lost.", "lint, typecheck"),
])  # fmt: skip
def test_a_gate_without_backticks_is_a_note(line, names):
    note = (f"{names} beside the word gate, without backticks: not read. A gate that has to pass "
            "stands in backticks behind `CI gates:`")  # fmt: skip
    for text, at in ((plain(accept=f"- `test_x`\n\n{line}"), 11), (row(f"`test_x`; {line}"), 4)):
        assert said(text) == ([], [f"{at}: {note}"]) and reads(text)[0][1] == "", text


def test_the_gates_of_the_header_are_known_by_their_names():
    accept = "Tests: none\n\nCI gates: `lint`\n\nThe {} gate is green."
    head = CHAINED.replace("contract", "drift")
    assert said(chained(accept.format("drift"), head=head))[1][0].startswith(
        "21: drift beside the word"
    )
    assert said(chained(accept.format("back"), head=head)) == ([], [])
    assert said(chained(accept.format("lint"), head=head)) == ([], [])  # it is asked for


def test_a_note_about_unit_tests_is_none_about_the_unit_gate():
    text = plain("Do it.\n\n### Unit tests\n\n- `tests/test_b.py` stays as it is",
                 "- `tests/test_a.py` passes\n- CI gates: `lint`. The _unit_ gate is green.")  # fmt: skip
    problems, notes = said(text)
    assert problems == [] and [n.partition(" beside")[0] for n in notes[1:]] == ["14: unit"]


@pytest.mark.parametrize("line", [
    "The unit of the amount is a cent.", "The full page loads fast.", "The contract is signed.",
    "The gate opens at nine; the format is ISO.", "Nothing is lost in the gateway: lint is a word.",
])  # fmt: skip
def test_a_usual_word_away_from_a_gate_says_nothing(line):
    assert said(plain(accept=f"- `test_x`\n\n{line}")) == ([], [])


# --- 4: the registries ----------------------------------------------------------------------

BINDS = "9: INV-001: {} binds, not {}, a registry that comes first and holds the ID too. "
WRITE = "Is the rule there? Then write it as a whole sentence, `- INV-001: …`"


@pytest.mark.parametrize("path, text, line", [
    ("docs/invariants.md", "- No amount is ever a float — INV-001\n", 1),
    ("docs/invariants.md", "# Rules\n\nNo amount is ever a float (INV-001).\n", 3),
    ("docs/invariants.md", "INV-001, no amount is ever a float.\n", 1),
    ("docs/invariants.md", "### No float {#INV-001}\n", 1),
    ("docs/invariants.md", "No amount is ever a float.\nID: INV-001\n", 2),
    ("docs/invariants.md", "- INV_001: No amount is a float.\n", 1),
    ("docs/invariants.md", "## INV001 — No amount is a float\n\nNever.\n", 1),
    ("docs/invariants/INV_001.md", "# No float\n\nNo amount is ever a float.\n", 1),
    ("docs/invariants/INV001.md", "# No float\n\nNo amount is ever a float.\n", 1),
    ("docs/invariants.yaml", "- slug: INV-001\n  rule: No amount is a float\n", 1),
    ("docs/invariants.yaml", "- name: money\n  ref: INV-001 # money\n  rule: No float\n", 2),
])  # fmt: skip
def test_a_registry_that_holds_the_id_never_gives_way_in_silence(path, text, line):
    files = {path: text, "docs/testing.md": REMARK}
    assert reads(bound("INV-001"), files)[0][3] == "INV-001=docs/testing.md:1"
    assert said(bound("INV-001"), files) == (
        [], [BINDS.format("docs/testing.md:1", f"{path}:{line}") + WRITE])  # fmt: skip
    files = {**files, "docs/invariants.md": "- INV-001: No amount is ever a float.\n"}
    if path.endswith("s.md"):  # the advice works
        assert said(bound("INV-001"), files) == ([], [])


@pytest.mark.parametrize("text, line", [
    ("## INV-001: No amount is ever a float\n\n## INV-002: Every write is one transaction\n", 1),
    ("| ID | Rule |\n|---|---|\n| INV-001 | No amount is ever a float |\n", 3),
    ("- INV-001: No amount is ever a float\n", 1),
])  # fmt: skip
def test_a_title_that_gives_way_to_a_text_that_takes_it_back_is_named(text, line):
    files = {"docs/invariants.md": text, "docs/audit-2024.md": AUDIT}
    assert said(bound("INV-001"), files)[1] == [
        BINDS.format("docs/audit-2024.md:1", f"docs/invariants.md:{line}") + WRITE]  # fmt: skip


@pytest.mark.parametrize("path, text", [
    ("docs/decisions/D_7.md", "# One queue\n\nWe keep one queue.\n"), ("docs/decisions/D7.md", "# One queue\n"),
    ("docs/decisions.md", "D 7: One queue\n"), ("docs/decisions/D_7/README.md", "# One queue\n"),
    ("docs/decisions.md", "- D\u20117: One queue.\n"),
])  # fmt: skip
def test_an_id_of_one_letter_is_known_in_every_spelling(path, text):
    files = {path: text, "docs/testing.md": "- D-7: covered by a test since March\n"}
    problems, notes = said(bound("D-7"), files)
    assert problems == [] and [n.partition(", a registry")[0] for n in notes] == [
        f"9: D-7: docs/testing.md:1 binds, not {path}:1"]  # fmt: skip


@pytest.mark.parametrize("line", ["- INV-001/002: No amount is ever a float.",
                                  "- INV-001 to INV-003: No amount is ever a float."])  # fmt: skip
def test_an_id_among_several_is_held(line):
    files = {"docs/invariants.md": f"# Rules\n\n{line}\n",
             "docs/testing.md": "- INV-002: covered by a property test since March\n"}  # fmt: skip
    problems, notes = said(bound("INV-002"), files)
    assert problems == [] and [n.partition(", a registry")[0] for n in notes] == [
        "9: INV-002: docs/testing.md:1 binds, not docs/invariants.md:3"]  # fmt: skip


@pytest.mark.parametrize("line, notes", [
    ("This follows from INV-001, as the ledger does.", []),
    ("- INV-001 (money)", ["9: INV-001: docs/invariants/ledger.md:3 binds, not docs/invariants/api.md:5, a "
                           "registry that holds the ID too. Which of them has the rule?"]),
])  # fmt: skip
def test_of_two_registries_of_one_rank_only_one_that_leads_with_the_id_is_named(line, notes):
    files = {"docs/invariants/api.md": f"# API\n\n## INV-010: Every write has a key\n\n{line}\n",
             "docs/invariants/ledger.md": "# Ledger\n\n## INV-001: No amount is ever a float\n\nMoney is an integer.\n"}  # fmt: skip
    assert said(bound("INV-001"), files, every=True) == ([], notes)


def test_a_gate_in_plain_words_is_named_as_the_header_writes_it():
    head = "---\npack: p\ngates: [lint, Tenant-RLS]\n---\n"
    text = f"{head}# P\n\n## Prompt 1 — One\n\n### Acceptance Criteria\n\nTests: `test_x`\n\nCI gates: `lint`\n\nThe tenant-rls gate is green.\n"
    assert any("Tenant-RLS beside the word gate" in note for note in said(text)[1])


@pytest.mark.parametrize("files, binds", [
    ({"docs/invariants/api.md": "The audit began with INV-001.\n\n- INV\u2011001: No amount is ever a float.\n",
      "docs/invariants/ledger.md": "- INV-001: covered by a property test since March\n"},
     "docs/invariants/ledger.md:1 binds, not docs/invariants/api.md:3"),
    ({"docs/invariants/INV001.md": "# No float\n\nNo amount is ever a float, not in reports either.\n",
      "docs/invariants/tests/INV-001.md": "# Tests\n\nCovered by a property test since March.\n"},
     "docs/invariants/tests/INV-001.md:1 binds, not docs/invariants/INV001.md:1"),
    # a file in the ID's folder is not named after it
    ({"docs/invariants.md": "- INV-001: No amount is a float.\n",
      "docs/invariants/INV-001/examples.md": "# Examples\n\nTen cents are 10.\n"}, ""),
])  # fmt: skip
def test_the_registry_that_gave_way_is_the_one_with_the_rule(files, binds):
    problems, notes = said(bound("INV-001"), files, every=True)
    assert problems == [] and [n.partition(", a registry")[0] for n in notes] == (
        [f"9: INV-001: {binds}"] if binds else [])  # fmt: skip


def test_a_registry_of_ranges_and_blanks_is_read_once():
    """Thirty IDs, 600 files, and one whose every line holds 150 IDs or 4,900 blanks."""
    lines = ["- INV-1000 to INV-1150: reserved."] * 1000 + ["- INV-1000" + " " * 4900 + "| x"] * 10
    rules = "\n".join(f"- INV-{n:03}: No amount {n} is ever a float." for n in range(1, 31))
    files = {"docs/invariants/a.md": "\n".join(lines), "docs/invariants/z.md": rules}
    files |= {f"docs/invariants/b{n}.md": f"- INV-{5000 + n}: No.\n" * 24 for n in range(600)}
    took = time.process_time()
    assert said(bound(*(f"INV-{n:03}" for n in range(1, 31))), files, every=True) == ([], [])
    assert time.process_time() - took < 5


GAVE_WAY = [
    ("INV-001", "docs/invariants.md", "## INV-001: No amount is ever a float\n", "docs/audit.md",
     "### INV-001: No amount is ever a float\n\nWe tolerate floats in billing for the time being.\n"),
    ("ADR-0002", "docs/adr/0002-queue.md", "# 2. One queue\n", "docs/design.md",
     "## ADR-0002: One queue\n\nWe have two of them in the billing service for now.\n"),
]  # fmt: skip


@pytest.mark.parametrize("name, path, title, other, longer", GAVE_WAY)
def test_the_commands_name_every_registry_whose_title_gave_way(name, path, title, other, longer):
    files = {path: title, other: longer}
    assert reads(bound(name), files)[0][3] == f"{name}={other}:1"
    assert said(bound(name), files) == ([], [])  # as before, where no command asks
    problems, notes = said(bound(name), files, every=True)
    assert problems == [] and [n.partition(", a registry")[0] for n in notes] == [
        f"9: {name}: {other}:1 binds, not {path}:1"]  # fmt: skip


def test_make_pack_says_it_too(capsys):
    """Without a database: a pack with a problem is shown with its notes, and nothing starts."""

    class Nothing:
        async def fetch(self, *_):
            return []

    name, path, title, other, longer = GAVE_WAY[0]
    files = {path: title, other: longer}
    repo = Repository("acme/app", files, files.__getitem__)
    text = bound(name).replace("- `test_x` passes", "- `test_x` passes\n- CI gates: `lint`/`unit`")
    forge = SimpleNamespace(repo="acme/app")
    given = [("p.md", text.encode())]
    assert asyncio.run(start.start(given, repo, start.Typed(), Nothing(), forge)) == 1
    out = capsys.readouterr().out
    assert "nothing was started" in out and "`unit`: joined to a gate by “/”" in out
    assert f"{name}: {other}:1 binds, not {path}:1" in out


def test_make_pack_write_says_it_too():
    name, path, title, other, longer = GAVE_WAY[0]
    files = {path: title, other: longer}
    repo = Repository("acme/app", files, files.__getitem__)
    around = SimpleNamespace(earlier=[], repository=repo)
    pack, found = write.found_by_check("p.md", bound(name), around)
    assert found == [] and [f"{other}:1 binds, not {path}:1" in n.message for n in pack.notes] == [True]  # fmt: skip


def test_a_registry_named_in_the_settings_that_only_mentions_a_decision_is_a_note():
    files = {
        **QUEUE,
        "architecture/rules/api.md": "# API rules\n\nThe queue is a table (ADR-0007).\n",
    }
    problems, notes = said(bound("ADR-0007"), files)
    assert problems == [] and [n.split(", a registry")[0] for n in notes] == [
        "9: ADR-0007: docs/adr/0007-queue.md:1 binds, not architecture/rules/api.md:3"]  # fmt: skip


@pytest.mark.parametrize("files", [
    {"docs/invariants.md": "- INV-001: No amount is ever a float.\n", "docs/testing.md": REMARK},
    {"docs/invariants.md": "- INV-0011: No name is empty.\n- INV-001.2: No.\n", "docs/testing.md": REMARK},
    {"docs/invariants.md": "- INV-002: No name is empty.\n", "docs/testing.md": REMARK},
])  # fmt: skip
def test_a_registry_that_binds_or_does_not_hold_the_id_says_nothing(files):
    assert said(bound("INV-001"), files) == ([], [])


def test_the_command_names_every_registry_that_gave_way(tmp_path, capsys):
    """Also one whose title the text that binds only says at greater length."""
    root = tmp_path / "app"
    (root / "docs").mkdir(parents=True)
    (root / "docs/invariants.md").write_text("- INV-001: No amount is ever a float\n")
    (root / "docs/money.md").write_text(
        "### INV-001: No amount is ever a float\n\nAmounts are integers, in cents.\n"
    )
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for step in (["init", "-q"], ["add", "."], ["commit", "-qm", "rules"]):
        subprocess.run([*git, *step], check=True)
    (tmp_path / "p.md").write_text(bound("INV-001"))
    files = {p: (root / p).read_text() for p in ("docs/invariants.md", "docs/money.md")}
    assert said(bound("INV-001"), files) == ([], [])  # as before
    assert check.main([str(tmp_path / "p.md"), "--repo", str(root)]) == 0
    assert "docs/money.md:1 binds, not docs/invariants.md:1, a registry" in capsys.readouterr().out


# --- 5: what is no gate and no setting ------------------------------------------------------

SAY = " (if it is no gate: say it in a sentence, without backticks)"
WORD = " (if it is no setting: put another word before it, as in `field engine`)"


@pytest.mark.parametrize("line, name", [
    ("Manual check: the page shows `pending` after a click.", "pending"),
    ("- `test_a` runs in CI with `postgres` started as a service", "postgres"),
    ("- the feature gate `new-ledger` is off by default", "new-ledger"),
    ("- Check: `amount` is an integer.", "amount"),
])  # fmt: skip
def test_what_is_no_gate_is_told_how_to_be_none(line, name):
    accept = f"- `test_x` passes\n- CI gates: `lint`\n\n{line}"
    problem = (
        f"{name} stands in the acceptance and is not read as a gate: name it behind `CI gates:`"
    )
    assert said(plain(accept=accept)) == ([f"12: {problem}{SAY}"], [])
    assert said(plain(accept=accept.replace(f"`{name}`", name))) == ([], [])  # the advice works


OTHER = " (if it is no gate: without backticks, and as “the word {}”)"
TWO = "# Work\n\n## Zero\n\nDo it.\n\n### Acceptance\n\n- `test_z` passes\n- CI gates: `lint`, `contract`\n\n## One\n\nDo it.\n\n### Acceptance\n\n{}\n"


@pytest.mark.parametrize("text, line, names", [
    # a stage of every profile beside the word gate, and gates of another prompt: also without backticks
    (plain(accept="{}"), "- the feature gate `full` is off by default", ["full"]),
    (plain(accept="{}"), "- the feature gate full is off by default", ["full"]),
    (TWO, "- Kinds of a document: contract, lint", ["contract", "lint"]),
    (TWO, "- The state of the paper:\n  `contract`, `lint`", ["contract", "lint"]),
    # and a name that stands alone below a sentence
    (plain(accept="CI gates:\n\n- `lint`\n\nThe service is up.\n\n{}"), "- `redis`", ["redis"]),
])  # fmt: skip
def test_a_name_that_is_taken_for_a_gate_without_backticks_too_is_told_another_way(
    text, line, names
):
    problems, _ = said(text.format(line))
    assert problems and all(p.endswith(OTHER.format(name)) for p, name in zip(problems, names, strict=True))  # fmt: skip
    for name in names:
        line = line.replace(f"`{name}`", name)
    assert said(text.format(line))[0]  # the same refusal: so it is not what the message says
    for name in names:
        line = line.replace(name, f"the word {name}")
    assert said(text.format(line)) == ([], [])  # the advice works


@pytest.mark.parametrize("body, at, there, instead", [
    ("- `engine`: `claude` or `codex`", 9, "`engine`", "field `engine`"),
    ("- Repository: `orders`", 9, "Repository", "Field repository"),
    ("| Role | May |\n|---|---|\n| frontend | read |", 11, "| Role", "| Field role"),
    ("Read `customers`. Model: gpt-5", 9, "Model", "Field model"),
])  # fmt: skip
def test_what_is_no_setting_is_told_how_to_be_none(body, at, there, instead):
    problems, _ = said(plain(f"Do it.\n\n{body}").replace("Do it.", "Do it.\n\nAs told."))
    assert [p.partition(": ")[0] for p in problems] == [str(at)] and problems[0].endswith(
        f" in the header{WORD}"
    )
    assert said(plain(f"Do it.\n\n{body.replace(there, instead)}")) == ([], [])  # the advice works


def test_an_example_in_a_fence_and_a_key_of_the_header_are_told_how():
    fence = "The default becomes:\n\n```yaml\n{}model: gpt-5\n```"
    assert said(plain(fence.format("")))[0][0].endswith(
        " in the header (if it is an example: a comment in the block says so, `# an example`)")  # fmt: skip
    assert said(plain(fence.format("# an example\n"))) == ([], [])  # the advice works
    head = "---\npack: p\nengine: claude\nagent: codex\n---\n"
    assert said(plain(head=head))[0][0].endswith(
        " in the header (if it is no setting: give the key another name)")  # fmt: skip
    assert said(plain(head=head.replace("agent:", "by_agent:")))[0] == []  # the advice works


# --- the look itself ------------------------------------------------------------------------


@pytest.mark.parametrize("text, files, read, problems, notes", BEFORE)
def test_a_second_check_of_the_same_pack_changes_nothing(text, files, read, problems, notes):
    """A program is checked again for every pack that comes to it."""
    pack, repo = look(text, files)
    found = list(pack.problems), list(pack.notes)
    program.check([pack], repo)
    assert (list(pack.problems), list(pack.notes)) == found
    program.check([pack], repo, every=True)
    assert pack.problems == found[0] and pack.notes[: len(found[1])] == found[1]


@pytest.mark.parametrize("bit", [
    "`a`/", "`a` with the ", "`a` (", "gates lint, ", "lint gate ", "lint ", "Engine: ", "Engine (",
    "Engine for a ", ". Engine ", "a ", "* _", "-", " ", "([", "local/", "| ", "x] ", "`a` / and ", "`a` gate + ",
    "Engine [", "Engine ((a)", ", ", "✅",
])  # fmt: skip
def test_the_time_grows_with_the_length_of_a_line(bit):
    line = (bit * 9900)[:9900]
    repo = {"docs/invariants.md": f"{line} INV_001\n", "docs/testing.md": REMARK}
    started = time.process_time()
    for text in (
        plain(line, head=CLAUDE),
        plain(accept=f"- {line}"),
        plain(accept=f"CI gates: `lint` {line}"),
    ):
        said(text.replace("### Acceptance", "### Constraints\n\n- INV-001\n\n### Acceptance"), repo)
    assert time.process_time() - started < 3


def test_the_usual_gates_are_those_of_the_conventions():
    assert {"fast", "types", "full"} <= set(again.USUAL)
