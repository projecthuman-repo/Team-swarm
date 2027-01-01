# TERN — Swarm Pack 04: Crossings

```yaml
pack:
  number: "04"
  title: "Crossings"
  depends-on: ["03"]
  repo-paths-touched:
    - "services/crossings/"
    - "docs/adr/"
  invariants-in-scope:
    - "TRN-004"   # a berth holds one boat at a time
    - "TRN-011"
  adrs-introduced:
    - "0007"
```

This pack gives the harbour its crossings: a boat leaves a berth, crosses, and takes another.

## Prompt 04-A — The crossing table

### Context
Pack 03 left `services/harbour/` with boats and berths.

### Objective
A table of crossings and the function that opens one.

### Constraints
- TRN-004: a berth holds one boat at a time.
- ADR-0007

### Steps
1. Write `docs/adr/0007-crossings-are-rows.md`.
2. Write `services/crossings/table.py` with `open_crossing(boat, berth)`.

### Acceptance Criteria
- `tests/test_crossings.py::test_a_berth_takes_one_boat` passes.
- CI gates: lint, unit

### Out-of-scope
Prices.

### Idempotency Note
Opening the same crossing twice returns the first one.

## Prompt 04-B — Arrivals

### Context
04-A wrote the table.

### Objective
`arrive(crossing)` frees the berth the boat left.

### Constraints
- TRN-011

### Steps
1. Write `arrive` in `services/crossings/table.py`.

```sh
## Prompt 04-Z — a comment in a script
make unit
```

### Acceptance Criteria
- `tests/test_crossings.py::test_arrival_frees_the_berth` passes.
- CI gates: lint, unit

### Out-of-scope
Delays.

### Idempotency Note
A second arrival changes nothing.

## Pack 04 Completion Checklist

- [ ] Both prompts are merged.
- [ ] `docs/adr/0007-crossings-are-rows.md` exists.

**STOP — confirm before Pack 05 (Timetables).**
