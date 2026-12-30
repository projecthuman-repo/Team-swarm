---
pack: sample-1
title: Three small steps on the sample repository
program: sample
number: 1
repository: swarm/sandbox-repo
engine: local
role: backend
---

# Three small steps on the sample repository

## Prompt 1 — A full page holds per_page items

### Context

`paginate` in `tracker/pages.py` returns one item too many whenever a further page follows: its slice
ends at `start + per_page + 1`.

### Objective

A full page has exactly `per_page` items.

### Constraints

None.

### Steps

1. In `tracker/pages.py`, let the slice in `paginate` end at `start + per_page`.
2. Write the new file `tests/test_full_page.py` with one test, `test_a_full_page_holds_per_page_items`:
   `paginate(list(range(25)), 1)` equals `list(range(10))`.

### Acceptance

- Tests: `tests/test_full_page.py::test_a_full_page_holds_per_page_items`
- Gates: none

### Out of scope

`page_count`, and every other file.

### Idempotency note

Where the slice ends at `start + per_page` already, only the test is added.

## Prompt 2 — Whether a further page follows

### Context

`tracker/pages.py` has `paginate` and `page_count`. A reader of a page cannot ask whether another follows.

### Objective

A function `has_next(total: int, page: int, per_page: int = 10) -> bool`.

### Constraints

None.

### Steps

1. Add `has_next` to `tracker/pages.py`. It returns `page < page_count(total, per_page)`.
2. Write the new file `tests/test_has_next.py` with one test, `test_has_next`: `has_next(11, 1)` is true,
   `has_next(11, 2)` is false and `has_next(0, 1)` is false.

### Acceptance

- Tests: `tests/test_has_next.py::test_has_next`
- Gates: none

### Out of scope

`paginate` and `page_count` stay as they are.

### Idempotency note

Where `has_next` is there already, it is not added twice.

## Prompt 3 — How many tasks are open

### Context

`Store` in `tracker/store.py` lists the open tasks and does not count them.

### Objective

A method `Store.count_open(self) -> int`.

### Constraints

None.

### Steps

1. Add `count_open` to the class `Store` in `tracker/store.py`. It returns `len(self.open_tasks())`.
2. Write the new file `tests/test_count_open.py` with one test, `test_count_open`: a `Store` with two added
   tasks counts 2, and 1 after `finish(1)`.

### Acceptance

- Tests: `tests/test_count_open.py::test_count_open`
- Gates: none

### Out of scope

The other methods of `Store`.

### Idempotency note

Where `count_open` is there already, it is not added twice.

## Completion checklist

- [ ] `tests/test_full_page.py::test_a_full_page_holds_per_page_items` passes
- [ ] `tests/test_has_next.py::test_has_next` passes
- [ ] `tests/test_count_open.py::test_count_open` passes
- [ ] `tracker/pages.py` is there

## STOP gate

A person reads the three pull requests.
