# TERN — Swarm Pack 08: The tide table

```yaml
pack: 08
title: The tide table — read, kept, shown: one table a harbour
repo: tern
depends-on: [05, 06, 07]
repo-paths-touched:
  - services/tides/
invariants-in-scope:
  - TRN-008 (a tide is never guessed) — introduced here, active
gates-introduced:
  - tide-check
gate-stack-at-close (4): lint, typecheck, unit, tide-check
prompts: 3 (P08-A..P08-C), one prompt = one PR
```

## Prompt P08-A — The table of a year

### Context

The harbour has its tides on paper.

### Objective

One row for each high and each low water.

### Constraints (by ID)

- TRN-008

### Implementation Steps

1. Write the migration.
2. Write the reader of the file.

### Acceptance Criteria

- Test `tide_is_never_guessed` passes in CI (a day without a row, a day with one).
- Test `tide_file_round_trip` passes in CI.
- CI gates: `lint`, `unit`.

### Idempotency Note

The same file read twice gives the same rows.

## Prompt P08-B — The next tide

### Context

The table stands.

### Objective

`next_tide(harbour, now)`.

### Constraints (by ID)

- TRN-008

### Implementation Steps

1. Write the function.

### Acceptance Criteria

Tests in `tests/pack08/test_tides.py`: `test_next_tide_is_the_first_after_now`, `test_no_row_is_an_error`. CI gates green: `lint`, `typecheck`, `unit`.

### Idempotency Note

It writes nothing.

## Prompt P08-C — The gate

**Context.** Both stand.

**Objective.** A check that finds a day without a tide.

**Constraints (by ID).** TRN-008.

**Steps.** Write the check and its stage.

**Acceptance criteria.** Tests `gap_is_found` and `whole_year_is_green` pass in CI. CI gates: `lint`, `unit`, `tide-check`.

**Idempotency.** A check changes nothing.

## Pack 08 Completion Checklist

- [ ] Three pull requests are merged.

**STOP — confirm before Pack 09 (the weather).**
