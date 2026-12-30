---
pack: plan-1
program: plan
number: 1
title: "Plan: due dates for the task tracker"
repository: swarm/sandbox-repo
engine: local
adrs:
  ADR-0001: "Add optional `due` field to `Task` and `Store.add`"
  ADR-0002: "Add `Store.overdue(today)` method"
  ADR-0003: "Add `late_report(store, today)` function in `tracker/report.py`"
gates: ["fast", "full"]
---

# Pack plan-1

## Prompt 1 — Add optional `due` field to `Task` and `Store.add`

### Context

The repository is a simple task tracker in Python. It has a `Store` class in `tracker/store.py` that manages tasks. Each task has an `id`, `title`, `description`, `status` (one of 'open', 'done'), and `created` (a `datetime.datetime`). The store has methods: `add(title, description, status='open')`, `get(id)`, `list()`, `done(id)`, `count_open()`, `has_next()`. There is a `tracker/report.py` module with a `full_page(store)` function that returns a formatted string of all tasks. The `tracker/__init__.py` exports `Store` and `full_page`. Tests are in `tests/`. Use only the standard library. The existing tests are: `tests/test_count_open.py`, `tests/test_full_page.py`, `tests/test_has_next.py`, `tests/test_shout.py`, `tests/test_tracker.py`.

### Objective

Add an optional `due` field to the `Task` dataclass and the `Store.add` method. The `due` field should be a `datetime.date` or `None`. When `due` is `None`, the task behaves as before. Add a new test file `tests/test_due.py` that verifies: 1) `Task` has a `due` attribute, 2) `Store.add` accepts an optional `due` parameter, 3) tasks without `due` work as before, 4) tasks with `due` store it correctly.

### Constraints

none

### Steps

1. Read `tracker/store.py` to understand the current `Task` dataclass and `Store.add` method.
2. Modify `Task` to include an optional `due: datetime.date = None` field.
3. Modify `Store.add` to accept an optional `due` parameter and pass it to `Task`.
4. Update `tracker/__init__.py` if needed to export any new functionality (though `Task` is likely not exported directly).
5. Create `tests/test_due.py` with tests covering: `Task` has `due` attribute, `Store.add` with `due`, `Store.add` without `due`, and `Store.add` with invalid `due` type raises error.
6. Run `pytest tests/test_due.py` to ensure all tests pass.

### Acceptance Criteria

Tests:
- `tests/test_due.py`

CI gates: `fast`

### Out-of-scope

- Adding overdue logic
- Adding report functions

### Idempotency Note

none

## Prompt 2 — Add `Store.overdue(today)` method

### Context

The repository is a simple task tracker in Python. The previous pack added an optional `due` field (a `datetime.date` or `None`) to the `Task` dataclass and the `Store.add` method. The `Store` class has methods: `add(title, description, status='open', due=None)`, `get(id)`, `list()`, `done(id)`, `count_open()`, `has_next()`. There is a `tracker/report.py` module with a `full_page(store)` function. Tests are in `tests/`. Use only the standard library.

### Objective

Add a `Store.overdue(today)` method that returns a list of open tasks whose `due` date is before `today` (a `datetime.date`), sorted by `due` date ascending (oldest first). Tasks without a `due` date should not be included. Add a new test file `tests/test_overdue.py` that verifies: 1) `Store.overdue` returns correct list for tasks with `due` before `today`, 2) tasks with `due` on or after `today` are excluded, 3) tasks without `due` are excluded, 4) tasks that are done are excluded, 5) results are sorted by `due` date.

### Constraints

- ADR-0001

### Steps

1. Read `tracker/store.py` to understand the current `Store` class and `Task` dataclass.
2. Add the `overdue(today)` method to `Store` that filters open tasks with `due` before `today` and sorts by `due`.
3. Create `tests/test_overdue.py` with tests covering: overdue tasks returned, non-overdue tasks excluded, tasks without `due` excluded, done tasks excluded, sorting order.
4. Run `pytest tests/test_overdue.py` to ensure all tests pass.

### Acceptance Criteria

Tests:
- `tests/test_overdue.py`

CI gates: `fast`

### Out-of-scope

- Adding report functions
- Modifying `Store.add`

### Idempotency Note

none

## Prompt 3 — Add `late_report(store, today)` function in `tracker/report.py`

### Context

The repository is a simple task tracker in Python. The previous packs added an optional `due` field to `Task` and `Store.add`, and a `Store.overdue(today)` method. The `Store` class has methods: `add(title, description, status='open', due=None)`, `get(id)`, `list()`, `done(id)`, `count_open()`, `has_next()`, `overdue(today)`. There is a `tracker/report.py` module with a `full_page(store)` function. Tests are in `tests/`. Use only the standard library.

### Objective

Add a function `late_report(store, today)` in `tracker/report.py` that returns a string. For each open task in `store.overdue(today)`, format a line: `Task {id}: {title} is {days_late} days late`. If there are no overdue tasks, return the string `nothing is late`. Add a new test file `tests/test_late_report.py` that verifies: 1) `late_report` returns correct lines for overdue tasks, 2) `late_report` returns `nothing is late` when no tasks are overdue, 3) done tasks are not reported, 4) tasks without `due` are not reported.

### Constraints

- ADR-0002

### Steps

1. Read `tracker/report.py` to understand the current `full_page` function.
2. Add the `late_report(store, today)` function to `tracker/report.py` that uses `store.overdue(today)` and formats the output string.
3. Create `tests/test_late_report.py` with tests covering: overdue tasks reported correctly, `nothing is late` when none overdue, done tasks excluded, tasks without `due` excluded.
4. Run `pytest tests/test_late_report.py` to ensure all tests pass.

### Acceptance Criteria

Tests:
- `tests/test_late_report.py`

CI gates: `fast`

### Out-of-scope

- Modifying `Store`
- Modifying `Store.overdue`

### Idempotency Note

none

## Pack Completion Checklist

- [ ] tests/test_count_open.py
- [ ] tests/test_full_page.py
- [ ] tests/test_has_next.py
- [ ] tests/test_shout.py
- [ ] tests/test_tracker.py
- [ ] tests/test_due.py
- [ ] tests/test_overdue.py
- [ ] tests/test_late_report.py
- [ ] tracker/__init__.py
- [ ] tracker/pages.py
- [ ] tracker/store.py
- [ ] tracker/utils.py

## STOP gate

A person reads what was merged.

<!-- pack-write: a draft that the check refused. Put right what it found, then take this comment away:
- line 11: ADR-0003 is assigned and no prompt uses it  [ADR-0003: "Add `late_report(store, today)` function in `tracker/report.py`"]
-->
