# Lane B — state

Branch `feature/packs`, from `origin/feature/code-quality` (`1a99134`, 4.4.0). This table is for
reading: `make lane-b-check` decides every row from artifacts.

| id | row | status | evidence |
|---|---|---|---|
| B0 | Orient, and the lane's check | DONE, `902471b` | `scripts/lane_b_check.sh`, `tests/test_lane_b_check.py`; its result is recorded on the commit |
| B1 | Packs are read exactly | DONE on `836f343` | `tests/test_lane_b_packs_{read,exact,registry,good,again}.py` |
| B2 | Packs are run | DONE on `836f343`, both live proofs | `tests/test_lane_b_packs_run.py`, `test_lane_b_contract.py`, `docs/loop/lane-b/proofs/` |
| B3 | Acceptance is checked | DONE on `836f343` | `tests/test_lane_b_acceptance.py`, `_acceptance_graph.py`, `_runners.py` |
| B4 | Packs are written | DONE on `836f343`; the recorded draft of the local model did not pass and says why, two trials before it passed | `tests/test_lane_b_packs_write.py`, `docs/loop/lane-b/proofs/plan.md`, `draft-by-the-local-model.md` |
| B5 | Engine lanes | DONE on `836f343`; **not verified:** a real run, which is lane G's | `tests/test_lane_b_engine*.py`, `docs/HOSTED_ENGINES.md`, `docs/loop/lane-b/proofs/images.sh` (Claude Code is in no image; Codex only in 4.4's own `swarm-codex`) |
| B6 | The model gateway | DONE on `836f343`, the local route live; **not verified:** a real provider | `tests/test_lane_b_gateway.py`, `test_lane_b_gateway_real.py` |
| B7 | Close | DONE | `docs/PACKS.md`, `docs/HOSTED_ENGINES.md`; `make ci-local` and the suite with Postgres in `evidence.tsv` |

## Second round: every pack the owner has already written

Branch `feature/packs-real`, from `origin/feature/phc-fit` (`889b436`, 4.5.0). The post is `CHARTER-2.md`.

| id | row | status | evidence |
|---|---|---|---|
| B8 | Find the prompts, all of them and nothing else | DONE | `tests/test_lane_b_packs_real.py`, `test_lane_b_packs_outline.py`, `tests/fixtures/packs/written/` |
| B9 | The header as it is written | DONE | `tests/test_lane_b_packs_header.py` |
| B10 | IDs | DONE | `tests/test_lane_b_packs_known.py`, `test_lane_b_packs_run_real.py` |
| B11 | The older layouts run | next | |
| B12 | A verdict for each prompt | in work | |
| B13 | PDFs | in work | |
| B14 | Close | open | |
