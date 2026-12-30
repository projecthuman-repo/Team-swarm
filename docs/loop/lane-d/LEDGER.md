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
| `conventions/canon.toml`, `agent/canon.py`, `agent/manifests.py`, `tests/test_lane_d_canon.py`, `docs/STACKS.md` | new | D4 |
| the gate's stage `canon`, before fast | new | D4 — **on by default for a repository with a checks profile; `SWARM_CANON=0` leaves out the stage and the guidance** |
| `SWARM_CANON` | new | D4 — `deploy/agent-settings.toml`, `.env.example`; read by the agents, the gate's sandbox and the sealed gate |
| `.swarm/checks.toml` | extended | D4 — `[canon]` (`allow`, `[[canon.entry]]`); a profile without it means what it did |
| the guidance the model reads | extended | D4 — the canon beside AGENTS.md, only with a checks profile |
| `agent/sandbox.py`, `agent/ci_sandbox.py`, `agent/sealed_gate.py`, `agent/checks_profile.py` | extended | D4 — marked lines that call `agent/canon.py`; a red canon is the pull request's stage `canon` |
| `scripts/lane_d_proofs.sh` | new | D4 — `canon` |
| `docs/RUNBOOK.md`, `conventions/checks-profile.md` | extended | D4 |
