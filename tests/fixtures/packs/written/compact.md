# Tern pack 17 — Lost property

**Goal:** what is found on a boat finds its owner.
**Depends on:** pack 12.
**Exit gate:** a found umbrella is on the list within a minute.

Every prompt inherits the contract of `docs/contracts/WORKING.md`.

### P17.1 — The shelf of found things

A table `found` with what, where and when, and `report(thing, boat)` in `lost/found.py`.

**Done when:** `tests/test_found.py` passes; a thing without a boat is refused; the migration runs twice.

### P17.2 — The search

`search(words)` finds things by their words, the newest first.

**Done when:** `tests/test_search.py` passes; an empty search finds nothing.

### P17.3 — The letter

The owner gets a letter with the shelf's number.

**Done when:** `tests/test_letter.py` passes.
