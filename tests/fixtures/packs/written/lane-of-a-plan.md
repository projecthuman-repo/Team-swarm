# Tern lane F9 — Development plan for the fog bell

A bell rings in fog. This plan says how the software learns to ring it.

## 1. Why
Nobody hears the pier in fog.

## 2. What exists
A bell with a rope.

## 3. Features

### F1 — The bell rings by itself
**Acceptance criteria.** Nobody pulls the rope.

### F2 — The bell is quiet at noon
**Acceptance criteria.** Nobody wakes the captain.

## 4. Risks
The rope breaks.

## 5. Prompt Pack for Agentic Swarm

Every pack below is one pull request.

### Pack F9-00 — Lane bootstrap

## Context
The plan above.

## Objective
The lane has a folder of its own.

## Steps
1. Write `services/fog/part_00.py`.

## Usage
`python -m services.fog 0`

## Acceptance Criteria
- `tests/test_fog_00.py` passes.

## Idempotency Note
Running step 0 again changes nothing.

### Pack F9-01 — The fog sensor

## Context
The plan above.

## Objective
A reading becomes a row.

## Steps
1. Write `services/fog/part_01.py`.

## Usage
`python -m services.fog 1`

## Acceptance Criteria
- `tests/test_fog_01.py` passes.

## Idempotency Note
Running step 1 again changes nothing.

### Pack F9-02 — The bell

## Context
The plan above.

## Objective
Fog rings the bell once a minute.

## Steps
1. Write `services/fog/part_02.py`.

## Usage
`python -m services.fog 2`

## Acceptance Criteria
- `tests/test_fog_02.py` passes.

## Idempotency Note
Running step 2 again changes nothing.

### Pack F9-03 — The quiet hour

## Context
The plan above.

## Objective
Nothing rings at noon.

## Steps
1. Write `services/fog/part_03.py`.

## Usage
`python -m services.fog 3`

## Acceptance Criteria
- `tests/test_fog_03.py` passes.

## Idempotency Note
Running step 3 again changes nothing.

## 6. Budget for the year
A new rope.

## 7. Sign-off
Name: ____
