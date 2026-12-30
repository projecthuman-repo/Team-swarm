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

## Prompt 2 — A gate that is not here

### Context

The checks of this repository have no gate of the name below. It is named on purpose: no change of the
code can meet this prompt, whoever writes it.

### Objective

A function `whisper(text: str) -> str` in `tracker/utils.py`.

### Constraints

None.

### Steps

1. Add `whisper` to `tracker/utils.py`. It returns `text.lower()`.
2. Write the new file `tests/test_whisper.py` with one test, `test_whisper`: `whisper("A b")` equals `"a b"`.

### Acceptance

- Tests: `tests/test_whisper.py::test_whisper`
- Gates: `a-gate-nobody-has`

### Out of scope

Every other file.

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
