# Ledger of lane C

What was added, what was extended, and how each thing goes back to what it was. Nothing
of 4.4 is removed. Lane A folds it into `docs/loop/LEDGER.md`.

| what | how | row — and what restores it |
|---|---|---|
| `Makefile`: `-include mk/*.mk` as the last line | extended | C0 — every lane adds the same line |
| `mk/lane-c.mk`, `scripts/lane_c_check.sh`, `tests/test_lane_c_check.py`, `docs/loop/lane-c/` | generated (new) | C0 |
| `scripts/help.sh` lists the targets of `mk/*.mk` too | extended | C0 — the first seven lines are as they were |
