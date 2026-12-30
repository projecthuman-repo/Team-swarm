# Prompt packs

A pack is one Markdown file of numbered prompts. One prompt is one task and one pull request into
`integration`; prompt k+1 starts when the pull request of prompt k is merged. `make pack-check
FILE=<pack>` reads a pack and starts nothing; `make pack FILE=<pack>` reads it the same way first and
starts nothing that has a problem. Running packs: `docs/PACKS.md`.

What cannot be read is a problem with its line, never a guess: the command names it and exits 1. A
note says what is there and not used; it stops nothing.

## The forms

The first form that recognises a file reads it, in this order. A header's `form:` decides it instead.

### `chained` — a header, chained prompts, a checklist, a STOP gate

A YAML header (between two `---` at the top, or the first fenced `yaml` block above the first
second-level heading), then the prompts, the checklist and the gate. Every part is needed.

```markdown
---
pack: ledger-1            # its name
program: ledger           # packs of one program are checked together
number: 1                 # its place in the program
repository: swarm/app
engine: claude            # local (default), claude, codex
model: claude-opus-5
adrs:
  ADR-0002: One ledger table per tenant      # numbers this pack assigns
invariants:
  INV-010: A posted entry is never changed   # invariants this pack adds
gates: [lint, unit, contract]                # the CI gates, all of them
allow_missing_gates: [contract]              # named, and allowed not to exist yet
migrations: [db/migrations/0004_ledger.sql]  # optional; otherwise read from the prompts
---

## Prompt 1 — The ledger table

Engine: codex             (optional, as are Model:, Repository: and Role:)

### Context
### Objective
### Constraints
- INV-001
- ADR-0002
### Steps
### Acceptance Criteria
Tests:
- `tests/test_ledger.py::test_post_writes_one_entry`

CI gates: `lint`, `unit`
### Out-of-scope
### Idempotency Note

## Pack Completion Checklist
- [ ] `tests/test_ledger.py::test_post_writes_one_entry` passes on `integration`

## STOP gate
Pack 2 starts only when a person says so.
```

- **Prompts** begin with a heading `Prompt <n>` or `P<n>` and a title. The numbers rise by one; they
  need not begin at 1 (a program may count through). A prompt may stand in one fenced block, ready to
  be copied.
- **Sections** are named by a heading, in bold, or as `Name:` alone at the start of a line.
- **Constraints** are IDs only. Their text comes from the repository's registries and travels with
  the task; prose without an ID is a problem, words beside an ID are a note. `INV-001 to INV-004`
  names four.
- **Acceptance Criteria** name exact tests and the CI gates. A prompt without either says so:
  `Tests: none`.
- **Checklist items** and the **STOP gate** come after the last prompt, the gate last.

### `charter` — one prompt per row

`**P3 · title.** … *Accept:* …`: one to four letters and a number, the title in bold up to its full
stop. A row reaches to the next row or heading. The text above the first row goes to every prompt.
Numbers rise; gaps are allowed. A row without *Accept:* is a note: only the repository's own checks
judge it.

### `six-part` — a task in six parts

Goal, You will need, Steps, Expected, If it fails, Acceptance. One task a file, or several, each under
a heading of its own. All six are needed.

### `plain` — any other Markdown

Every second-level heading starts one prompt; the text above the first goes to all of them. A section
`Acceptance` in it is read as above.

## Refused: packs for a design tool

A pack written for Claude Design, Figma or Lovable is no code work. It is recognised by its header
(`engine: Figma`), its title (`… — prompts for Lovable`) or its instructions (`paste each prompt into
Claude Design`), not by a mention.

## Exact names

| what | read as a test |
|---|---|
| `tests/test_a.py::test_b`, `tests/test_a.py::TestA::test_b[one two]` | one test |
| `tests/test_a.py`, `src/a.test.ts` | every test of the file |
| `src/a.test.ts::adds up`, `src/a.test.ts > adds up` | the test with this title in the file |
| `test_b`, `TestA`, `TestA::test_b`, `testAddsUp` | the test of this name, wherever it is |
| `"adds up"` in a code span | the test with this title |

`tests/test_a*.py`, `test_…` and `<name>` are not exact: a problem. Gates are the stages of the
repository's profile (`fast`, `types`, `full`) or its checks; `conventions/checks-profile.md`.

## IDs and where they resolve

An ID is upper case, a dash and a number: `INV-027`, `ADR-0041`, `SEC-API-3`; leading zeros do not
count. It is looked up in the last commit of `REPO=<checkout>`, or of the active repository's
`integration`: ADR files (`docs/adr/0041-….md` defines ADR-0041), files and directories named after
invariants, ADRs or decisions, then `docs/`, `conventions/` and the Markdown files at the top. A
heading, a list item, a table row or an `id:` entry that begins with the ID defines it; a mention does
not. Other places are named in the repository's `.swarm/packs.toml`:

```toml
registries = ["architecture/rules/**"]
```

## Several packs of one program

`FILE=` takes several packs or their directory. They are read in the order of `number:`.

- An ADR number is assigned once — in the program and in the repository — and never orphaned: the
  pack that assigns it has a prompt that uses it.
- Every invariant and ADR named anywhere exists: in the repository, or assigned by this pack or one
  before it.
- The gate list only grows: a later pack leaves out no gate of an earlier one.
- Migration numbers rise, each used once, none below the repository's last.

## Another form

One more entry of `FORMS` in `agent/packs/forms.py`: how it is recognised and how it is read, a
fixture in `tests/fixtures/packs/`, and a row in `conventions/extensions.d/lane-b.toml`.
