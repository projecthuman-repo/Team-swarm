# Tern lane T9 — Development plan for the night boats

One boat crosses at night. This plan says how the software learns it.

## 1. Why
People miss the last boat.

## 2. What exists
### 2.1 Services
`services/crossings/`.
### 2.2 Gaps
No light on the board.

## 3. Domain
A night crossing begins after 22:00.

## 4. Architecture
```text
board -> crossings -> night
```

## 5. Data
| table | why |
|---|---|
| night_crossings | one row a night |

## 6. Interfaces
`GET /night`.

## 7. Risks
Fog.

## 8. Tests
Each pack brings its own.

## 9. Order of work
Pack T9-00 first, then T9-01 and T9-02.

## 10. Prompt Pack for Agentic Swarm

Every pack below is one pull request.

### Pack T9-00 — Lane bootstrap

## Context
The plan above.

## Objective
The lane has a folder of its own.

## Constraints
- TRN-004

## Steps
1. Write `services/night/part_00.py`.

## Files Touched
`services/night/`

## Acceptance Criteria
- `tests/test_night_00.py` passes.

## Out-of-scope
Everything else.

## Idempotency Note
Running it again changes nothing.

### Pack T9-01 — Night crossings

## Context
The plan above.

## Objective
A crossing after 22:00 is marked.

## Constraints
- TRN-004

## Steps
1. Write `services/night/part_01.py`.

## Files Touched
`services/night/`

## Acceptance Criteria
- `tests/test_night_01.py` passes.

## Out-of-scope
Everything else.

## Idempotency Note
Running it again changes nothing.

### Pack T9-02 — The light on the board

## Context
The plan above.

## Objective
The board shows the night boat.

## Constraints
- TRN-004

## Steps
1. Write `services/night/part_02.py`.

## Files Touched
`services/night/`

## Acceptance Criteria
- `tests/test_night_02.py` passes.

## Out-of-scope
Everything else.

## Idempotency Note
Running it again changes nothing.

## 11. Afterwards
The harbour master looks at the board for a week.
