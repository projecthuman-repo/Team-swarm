# TERN — Swarm Pack 06: Tickets

```yaml
pack: "06"
title: "Tickets"
depends-on: ["04", "05"]
```

## Prompt-06-A: A ticket is a row

**Context.** Crossings exist.

**Objective.** Tickets are sold for a crossing.

**Acceptance criteria.** `tests/test_tickets.py::test_a_ticket_has_a_crossing` passes.

**Idempotency.** The number of a ticket is given once.

## Prompt-06-B: Refunds

**Context.** Tickets are sold.

**Objective.** A ticket is refunded until its boat leaves.

**Acceptance criteria.** `tests/test_tickets.py::test_no_refund_at_sea` passes.

**Idempotency.** A second refund changes nothing.

## Pack 06 Completion Checklist

- [ ] Refunds are booked.

**STOP — confirm before Pack 07 (Harbour office).**
