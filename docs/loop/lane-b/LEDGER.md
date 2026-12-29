# Lane B — ledger

Nothing of 4.4 is removed. `kept / extended / generated (new)`; a new default behaviour names the
switch that restores the old one.

| item | status | where |
|---|---|---|
| `Makefile` `-include mk/*.mk`, last line | extended | B0 |
| `mk/lane-b.mk` | generated (new) | B0 |
| `scripts/lane_b_check.sh`, `make lane-b-check` | generated (new) | B0 — LB-1 |
| `scripts/help.sh` lists the targets of `mk/*.mk` too | extended | B0 — LB-2 |
| `conventions/extensions.d/lane-b.toml` | generated (new) | B0 |
| `tests/test_lane_b_check.py` | generated (new) | B0 |
| `scripts/finish_record.sh` calls the same things code for this lane's table as for the product round's | extended | B0 — LB-1 |
