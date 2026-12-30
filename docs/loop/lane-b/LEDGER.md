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
| `agent/packs/`: the four forms, the registries, the checks across packs | generated (new) | B1 — LB-4, LB-5 |
| `ingest/engine_route.py`: the names of the engines | generated (new) | B1 |
| `make pack-check`, `scripts/pack.sh` | generated (new) | B1 |
| `conventions/packs.md` | generated (new) | B1 |
| `tests/test_lane_b_packs_read.py`, `_exact.py`, `_registry.py`, `_good.py`, `tests/fixtures/packs/` | generated (new) | B1 |
| `Task` message: `engine` 12, `model` 13, `pack` 14 (`PackPrompt`); a message without them reads as before | extended | B2 |
| migrations 016 (`packs`, `pack_prompts`), 017 (`tasks.engine`, `tasks.model`), 018 (`hosted_runs`), in `db/schema.sql` too | generated (new) | B2 |
| the ingester, the triage of dead letters and the worker's graph send a task that names a hosted engine to that engine's lane; one that names none goes where it went | extended | B2 — LB-7 |
| `make pack`, `make pack-continue`, `make pack-status`; `agent/packs/{start,runner,release,checklist,status,forge}.py` | generated (new) | B2 — LB-7 |
| `deploy/compose.packs.yaml`: the service `pack-runner`, started by `make pack` only | generated (new) | B2 — LB-7 |
| `make start`, `make stop`, `make add-repo` take the pack runner along, where one was started; else they do nothing more | extended | B2 |
| `make status` ends with the packs that are not done and the engine lanes; nothing more where there are none | extended | B2 |
| issues of a pack's prompts that add a test to an old test file get `swarm-tests-change`; `PACK_TESTS_CHANGE=0` does not give it | generated (new) | B2 — LB-7 |
| `tests/test_lane_b_packs_run.py`, `tests/test_lane_b_contract.py`, `tests/lane_b_forge.py` | generated (new) | B2 |
| `docs/PACKS.md` | generated (new) | B2 |
| `scripts/forgejo_setup.sh` ends its list of labels at a page that repeats the one before | extended, no switch: against a server that knows no pages it went on by chance for up to a minute | B2 |
