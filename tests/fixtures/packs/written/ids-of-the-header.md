# TERN — Swarm Pack 09: Night watch

## Fixed Metadata Header

```yaml
pack:
  number: "09"
  title: "Night watch"
  product: tern
  depends-on: none
  invariants-in-scope:
    - TRN-004   # a line has two ends
    - INV-061 (a light burns at every berth)
    - INV-062
  adrs-introduced:
    - ADR-0012: The watch is called by a bell
  ci-gates-to-satisfy:
    - lint
```

## Context

The pier is empty at night. TRN-004 holds on every line.

## Prompt 09-A — The lamps

**Context.** Each berth has a lamp.

**Your task.** Write `watch/lamps.py`.

**Constraints (by ID).** TRN-004, INV-061, INV-062.

**Acceptance criteria.** `tests/test_lamps.py::test_every_berth_has_a_light` passes.

## Prompt 09-B — The bell

**Context.** One bell for the pier.

**Your task.** Write `watch/bell.py` and `docs/adr/0012-bell.md`.

**Constraints (by ID).** INV-061; ADR-0012; INV-099.

**Acceptance criteria.** `tests/test_bell.py::test_the_bell_rings_once` passes.

## Pack 09 Completion Checklist

- [ ] Both prompts are merged

**STOP.** A person reads the log.
