---
pack: ledger-1
program: ledger
number: 1
title: The ledger
repository: swarm/sandbox-repo
engine: claude
model: claude-opus-5
adrs:
  ADR-0002: One ledger table per tenant
invariants:
  INV-010: A posted entry is never changed
gates: [lint, unit, contract]
allow_missing_gates: [contract]
---

# Pack 1 — The ledger

Paste nothing by hand: `make pack` runs this file, one pull request per prompt.

## Prompt 1 — The ledger table

### Context
The service has accounts and no ledger. See `app/accounts.py`.

### Objective
A table that holds every entry, and the function that posts one.

### Constraints
- INV-001
- ADR-0002, ADR-1

### Steps
1. Write `docs/adr/0002-one-ledger-table-per-tenant.md` from ADR-0002.
2. Write `db/migrations/0004_ledger.sql`.
3. Write `post(entry)` in `app/ledger.py`.

### Acceptance Criteria
Tests:
- `tests/test_ledger.py::test_post_writes_one_entry`
- `tests/test_ledger.py::test_post_refuses_an_unbalanced_entry`

CI gates: `lint`, `unit`

### Out-of-scope
Reports.

### Idempotency Note
Running this prompt again changes nothing: the migration uses IF NOT EXISTS.

## Prompt 2 — Balances

Engine: codex
Model: gpt-5.2-codex

**Context.** Prompt 1 wrote the ledger.

**Objective.** `balance(account)` reads the ledger.

**Constraints**
- INV-001 · INV-010

**Steps**
1. Write `balance` in `app/ledger.py`.

```sh
# Prompt 9 — a line of a script is no heading
```

**Acceptance Criteria**
- Exact test names: `test_balance_adds_up`, `test_balance_of_an_empty_account_is_zero`.
- CI gates (all green): lint, unit

**Out of scope.** Caching.

**Idempotency Note.** A pure function: nothing to repeat.

## Prompt 3 — The statement

```text
Context: balances work.

Objective: a statement as CSV.

Constraints:
- INV-010

Steps:
1. Write `statement(account)`.

Acceptance Criteria:
- Tests: `tests/test_statement.py::TestStatement::test_rows[one two]`
- CI gates: lint, unit, contract

Out-of-scope:
- PDF

Idempotency Note:
Reads only.
```

## Pack Completion Checklist

- [ ] `tests/test_ledger.py::test_post_writes_one_entry` passes on `integration`
- [ ] gate `unit` is green
- [ ] `db/migrations/0004_ledger.sql` exists
- [ ] The finance lead has read a statement
      and signed it

## STOP gate

Pack 2 starts only when a person says so.
