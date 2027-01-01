# Tracker — prompt pack for Claude Code

## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)

Work on one prompt at a time. Use the standard library only. Keep the existing functions as they are.

## Phase 1 — Priorities

A task has a title and is open or done. This phase gives it a priority, a number from 1 to 3.

### Prompt 1.1 — The words for a priority

**Objective.** Turn a priority into a word and back.

**Context.** The package `tracker` holds the code. There is no module for priorities.

**Task.** Create `tracker/priority.py` with two functions:

- `word(priority: int) -> str` returns "high" for 1, "normal" for 2 and "low" for 3. Any other number
  raises `ValueError`.
- `number(word: str) -> int` is the way back. Any other word raises `ValueError`.

Create `tests/test_priority.py` with the tests `test_word_and_number` and `test_an_unknown_priority`.

**Files you may create or modify.** `tracker/priority.py`, `tests/test_priority.py`

**You must NOT.** Change `tracker/store.py`.

**Acceptance criteria.** `tests/test_priority.py::test_word_and_number` and
`tests/test_priority.py::test_an_unknown_priority` pass.

**Verification.**

```bash
python -c "from tracker.priority import word; assert word(1) == 'high'"
pytest -q tests/test_priority.py
```

**STOP conditions.** The repository already has a module for priorities.

**Commit.** `feat: words for a priority`, on the branch `feat/priority`. Open a pull request.

### Prompt 1.2 — The next priority

**Objective.** A function that makes a priority more urgent by one step.

**Context.** `tracker/priority.py` has `word` and `number`.

**Task.** Add `raised(priority: int) -> int` to `tracker/priority.py`. It returns `max(1, priority - 1)`.
Create `tests/test_raised.py` with the test `test_raised`: `raised(3)` is 2 and `raised(1)` is 1.

**Files you may create or modify.** `tracker/priority.py`, `tests/test_raised.py`

**Acceptance criteria.** `tests/test_raised.py::test_raised` passes.

**Verification.**

```bash
pytest -q tests/test_raised.py tests/test_priority.py
```

**STOP conditions.** `tracker/priority.py` is not there.

**Commit.** `feat: raise a priority`

## Phase 2 — Sorting

### Prompt 2.1 — The most urgent first

**Objective.** Sort pairs of a title and a priority, the most urgent first.

**Context.** A pair is `(title, priority)`.

**Task.** Create `tracker/order.py` with `by_priority(pairs: list[tuple[str, int]]) -> list[tuple[str, int]]`.
It returns a new list, sorted by the priority. Pairs of the same priority keep their order. Create
`tests/test_order.py` with the test `test_by_priority`: `[("a", 3), ("b", 1), ("c", 3)]` becomes
`[("b", 1), ("a", 3), ("c", 3)]`.

**Files you may create or modify.** `tracker/order.py`, `tests/test_order.py`

**Acceptance criteria.** `tests/test_order.py::test_by_priority` passes.

**Verification.**

```bash
pytest -q tests/test_order.py
```

**STOP conditions.** The package `tracker` is not there.

**Commit.** `feat: sort by priority`

## Running this pack

Paste one prompt after the other. Review each pull request before the next.
