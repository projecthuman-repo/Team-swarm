# Lane D — ledger

Every file, command, variable or default this lane touched. Nothing is removed.

| item | status (kept / extended / new) | row, and the switch where a default is new |
|---|---|---|
| `make lane-d-check`, `scripts/lane_d_check.sh`, `mk/lane-d.mk` | new | D0 |
| `Makefile` | extended | D0 — its last line includes `mk/*.mk`; every target is what it was |
| `scripts/finish_record.sh` | extended | D0 — for this lane's table everything but documents and reports is code, as for the product round's; the other tables as before |
| `conventions/extensions.d/lane-d.toml` | new | D0 |
| `tests/test_lane_d_check.py` | new | D0 |
| `docs/loop/lane-d/` | new | D0 |
