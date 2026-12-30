---
pack: sample-red
title: The second of three prompts cannot be met
repository: swarm/sandbox-repo
engine: local
role: backend
---

# The second of three prompts cannot be met

## Prompt 1 — A title in capitals

### Context

`tracker/utils.py` has the text helpers `slug` and `shorten`.

### Objective

A function `shout(text: str) -> str`.

### Constraints

None.

### Steps

1. Add `shout` to `tracker/utils.py`. It returns `text.upper()`.
2. Write the new file `tests/test_shout.py` with one test, `test_shout`: `shout("a b")` equals `"A B"`.

### Acceptance

- Tests: `tests/test_shout.py::test_shout`
- Gates: none

### Out of scope

`slug` and `shorten`.

### Idempotency note

Where `shout` is there already, it is not added twice.

## Prompt 2 — A test nobody writes

### Context

`tracker/utils.py` has the text helper `shout`. The test that is named below is left out on purpose, so
that this prompt cannot be accepted.

### Objective

A function `whisper(text: str) -> str`.

### Constraints

None.

### Steps

1. Add `whisper` to `tracker/utils.py`. It returns `text.lower()`.
2. Write no test.

### Acceptance

- Tests: `tests/test_nobody_writes_this.py::test_nobody_writes_this`
- Gates: none

### Out of scope

Every test file.

### Idempotency note

Where `whisper` is there already, it is not added twice.

## Prompt 3 — Never released

### Context

`tracker/utils.py` has the text helpers of the prompts before.

### Objective

A function `quiet(text: str) -> str`.

### Constraints

None.

### Steps

1. Add `quiet` to `tracker/utils.py`. It returns `text.strip()`.

### Acceptance

- Tests: none
- Gates: none

### Out of scope

Every other file.

### Idempotency note

Where `quiet` is there already, it is not added twice.

## Completion checklist

- [ ] `tests/test_shout.py::test_shout` passes

## STOP gate

A person looks at why the pack stands.
