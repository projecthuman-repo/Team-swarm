# Tern — Prompt Pack

One prompt, one pull request.

## Prompt 1 — The buoy list

**Repository:** `tern-buoys` (existing monorepo, separate from the harbour's site)

**Context.** The buoys are on a map and in no file.

**Your task.** Write `buoys/list.py`, which reads `buoys.csv`.

**Definition of done.** `ruff check .` exits successfully, and `test_buoys_are_read` passes.

## Prompt 2 — The closing gate

**Repository:** `tern-buoys` (existing monorepo, separate from the harbour's site)

**Context.** The list stands.

**Build / verify (no new features — this is the gate):**

1. Run the whole suite on an empty folder.
2. Write `docs/closing.md` with what was measured.

**Acceptance:** `test_whole_harbour` passes; `make lint` is green.
