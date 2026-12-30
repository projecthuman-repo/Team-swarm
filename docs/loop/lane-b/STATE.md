# Lane B — state

Branch `feature/packs`, from `origin/feature/code-quality` (`1a99134`, 4.4.0). This table is for
reading: `make lane-b-check` decides every row from artifacts.

| id | row | status | evidence |
|---|---|---|---|
| B0 | Orient, and the lane's check | DONE, `902471b` | `scripts/lane_b_check.sh`, `tests/test_lane_b_check.py`; its result is recorded on the commit |
| B1 | Packs are read exactly | COMMITTED | `tests/test_lane_b_packs_{read,exact,registry,good,again}.py` |
| B2 | Packs are run | COMMITTED, live proofs to do | `tests/test_lane_b_packs_run.py`, `test_lane_b_contract.py`, `docs/loop/lane-b/proofs/` |
| B3 | Acceptance is checked | COMMITTED | `tests/test_lane_b_acceptance.py`, `_acceptance_graph.py`, `_runners.py` |
| B4 | Packs are written | COMMITTED, live proof to do | `tests/test_lane_b_packs_write.py`, `docs/loop/lane-b/proofs/plan.md` |
| B5 | Engine lanes | COMMITTED, real runs are lane G's | `tests/test_lane_b_engine*.py`, `docs/HOSTED_ENGINES.md`, `docs/loop/lane-b/proofs/images.sh` (Claude Code is in no image; Codex only in 4.4's own `swarm-codex`) |
| B6 | The model gateway | COMMITTED, live proof to do | `tests/test_lane_b_gateway.py`, `test_lane_b_gateway_real.py` |
| B7 | Close | OPEN | |
