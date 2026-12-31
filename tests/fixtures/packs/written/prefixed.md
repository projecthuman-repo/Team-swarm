# TERN — Swarm Pack 07: Harbour office

```yaml
pack:
  number: 7
  title: Harbour office
```

## Prompt X-07-A — The desk

### Context
Tickets exist.

### Objective
A page for the desk.

### Acceptance Criteria
- `tests/test_desk.py::test_the_desk_lists_tickets` passes.

### Idempotency Note
A page.

## Prompt X-07-B — The board

### Context
The desk exists.

### Objective
A board of the day's crossings.

### Acceptance Criteria
- `tests/test_board.py::test_the_board_lists_crossings` passes.

### Idempotency Note
A page.

## Pack 07 Completion Checklist
- [ ] The desk is used for a day.

**STOP — confirm before Pack 08.**
