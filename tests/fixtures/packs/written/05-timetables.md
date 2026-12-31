# TERN — Swarm Pack 05: Timetables

## Fixed Metadata Header

```yaml
pack: 05
title: Timetables v0 — the plan of a day: one boat, one line
repo: tern
depends-on: [00, 01, 02, 03, 04]
invariants-in-scope:
  - TRN-004 (a berth holds one boat at a time) — introduced in Pack 04, active
  - TRN-012 (a boat is on one line at a time) — introduced here, active
adrs-delivered:
  - ADR-0008 (timetables are files)
repo-paths-touched:
  - services/timetable/ (new)
  - docs/adr/0008-timetables-are-files.md
gates-introduced:
  - timetable-check
gate-stack-at-close (6): lint, typecheck, unit, license-gate, schema-lint, timetable-check
prompts: 3 (P05-A..P05-C), one prompt = one PR
```

---

## Prompt P05-A — The file of a day

**Context.** Pack 04 wrote crossings; nothing plans them.

**Objective.** A day's plan is a file `plans/<date>.toml`.

**Constraints (by ID).** TRN-004, TRN-012.

**Steps.**
1. Write ADR-0008.
2. Write `services/timetable/plan.py`.

**Acceptance criteria.** `tests/test_plan.py::test_a_plan_is_read` passes; gates lint, typecheck, unit are green.

**Out of scope.** Weekends.

**Idempotency.** Reading a file changes nothing.

---

## Prompt P05-B — One boat, one line

**Context.** Plans are read, not checked.

**Objective.** A plan with one boat on two lines is refused.

**Constraints (by ID).** TRN-012.

**Acceptance criteria.** `tests/test_plan.py::test_one_boat_one_line` passes.

**Idempotency.** A check writes nothing.

---

## Prompt P05-C — The gate

**Context.** The check exists as a function.

**Objective.** `timetable-check` runs in CI.

**Constraints (by ID).** TRN-012.

**Acceptance criteria.** The gate is red on a plan with one boat on two lines.

**Idempotency.** The gate only reads.

---

## Pack 05 Completion Checklist

- [ ] P05-A, P05-B and P05-C are merged, one pull request each.
- [ ] The gate stack at close is the one in the header.

**STOP — confirm before Pack 06 (Tickets).**
