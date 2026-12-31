# Tern phase 9 — Fares

Phase 9 gives every crossing a price.

### Prompt 9.1 — The fare table

**Objective.** A fare for each line.

**Context.** Lines exist since phase 4.

**Preconditions.** `make unit` is green.

**Invariants in force.** TRN-004, TRN-021 (a fare is never negative).

**Task.**
1. Write `fares/table.py`.
2. Write its tests.

**Files you may create or modify.**
- `fares/table.py`
- `tests/test_fares.py`

**You must NOT.** Change `lines/`.

**Acceptance criteria.**
- `tests/test_fares.py::test_a_line_has_a_fare` passes.

**Verification.**

```bash
pytest tests/test_fares.py
ruff check fares
```

**STOP conditions.**
- A line has two fares already.

**Commit.** `feat(fares): a table of fares`

### Prompt 9.2 — Discounts

**Objective.** Children pay half.

**Context.** The table exists.

**Preconditions.** Prompt 9.1 is merged.

**Invariants in force.** TRN-021.

**Task.** Write `fares/discount.py`.

**Files you may create or modify.**
- `fares/discount.py`

**You must NOT.** Round up.

**Acceptance criteria.**
- `tests/test_discount.py::test_children_pay_half` passes.

**Verification.**

```bash
pytest tests/test_discount.py
```

**STOP conditions.**
- Nobody says who is a child.

**Commit.** `feat(fares): discounts`
