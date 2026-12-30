```yaml
pack: ledger-2
program: ledger
number: 2
depends_on: ledger-1
gates:
  - lint
  - unit
  - contract
  - types
adrs:
  - id: ADR-0003
    title: Statements are files
```

# Pack 2 — Statements

## PROMPT 4/5: Statement files
#### Context
Pack 1 is merged.
#### Objective
Statements are written to files, as ADR-0003 says.
#### Constraints
- INV-010
- ADR-0002
#### Steps
1. Write `db/migrations/0005_statement_files.sql`.
#### Acceptance Criteria
##### Tests
- `tests/test_files.py`
##### CI gates
- lint
- unit
- contract
- types
#### Out-of-scope
Mail.
#### Idempotency Note
The same statement writes the same file.

## PROMPT 5/5: Documentation
#### Context
The files exist.
#### Objective
`docs/statements.md` says how they are made.
#### Constraints
None.
#### Steps
1. Write it.
#### Acceptance Criteria
Tests: none
CI gates: lint
#### Out-of-scope
Everything else.
#### Idempotency Note
A document.

## Completion checklist
1. `docs/statements.md` exists

**STOP.** Do not go on.
