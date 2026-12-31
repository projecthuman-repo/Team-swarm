# Tern — prompt pack: the harbour's web page

## STANDING INSTRUCTIONS (paste once; governs every prompt in this pack)

Write tests first. Never add a dependency.

### Style
Two spaces.

## Phase 0 — Ground

### Prompt 0.1 — The page

**Implements:** R-1
**Read first:** `docs/page.md`
**Build:** `web/index.html` with the harbour's name.
**Constraints:** no script.
**Acceptance:** the page has one heading.
**Done:** `tests/test_page.py` passes.

### Prompt 0.2 — The list

**Implements:** R-2
**Read first:** `web/index.html`
**Build:** a list of boats.
**Constraints:** no script.
**Acceptance:** an empty harbour says so.
**Done:** `tests/test_list.py` passes.

## Phase 1 — Movement

### Prompt 1.1 — The clock

**Implements:** R-3
**Read first:** `web/index.html`
**Build:** a clock.
**Constraints:** one script.
**Acceptance:** the clock shows minutes.
**Done:** `tests/test_clock.py` passes.
