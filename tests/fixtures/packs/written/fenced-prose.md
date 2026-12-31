# Tern harbour: Claude Code prompts

Paste the blocks one after the other. What stands outside of them is for you.

## P1.1 — Berth repository

This one is short. It asks for the class only, because the service comes next.

```text
You are working in the repository `tern`. Read `harbour/boats.py` first.

You may touch only these files:
- harbour/berths.py
- tests/test_berths.py

Do the following:
1. Write `BerthRepository` with `take` and `free`.
2. Write its tests.

## Notes on style
Keep it as small as `BoatRepository`.

Verification before declaring complete:
- `pytest tests/test_berths.py` passes
- `ruff check harbour` is clean
```

If it writes more than two files, stop it and paste the block again.

## P1.2 — Berth service

The service is where the rule lives.

```text
Write `BerthService.take(boat)`. A berth holds one boat.

You may touch only these files:
- harbour/service.py

Verification before declaring complete:
- `pytest tests/test_service.py::test_one_boat_a_berth` passes
```

## P1.3 — The guide

The block holds the whole file.

````text
Write `docs/berths.md` with exactly this text:

```markdown
# Berths

## P9.9 — how a berth is numbered
From the east.

## Prompt 7 — what the guide says of itself
Nothing.
```
````

Read it once yourself.
