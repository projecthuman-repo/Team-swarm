# Tern — Claude Code Prompt Pack

Build the ferry company's booking service. Each prompt is one session.

## Gap audit

What the brief asks for and nobody has written:

### Blockers
- P0: no table of boats
### Later
- P2: no logo

## PHASE 1 — Foundations (weeks 1–2)

Everything in this phase goes into `services/harbour/`.

### PROMPT-T01 — Boat schema

Write the table of boats with a migration.

**Acceptance:** `tests/test_boats.py::test_a_boat_has_a_name` passes.

### PROMPT-T02 — Berth service

A boat takes a berth, and only one.

**Acceptance:** `tests/test_berths.py::test_one_boat_a_berth` passes.

## PHASE 2 — Passengers

Pages stand in `web/`; no page talks to the database.

### PROMPT-T03 — Booking page

A page that books a crossing.

#### Hints
Look at the desk's page.

**Acceptance:** `tests/test_page.py::test_a_booking_is_shown` passes.

## Running this pack

Open a session for each prompt and paste it. After Phase 1, look at the tables yourself.

### When something goes wrong
Start the session again.
