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
| `agent/packs/`: the four forms, the registries, the checks across packs, the closing look (`leftover.py`) and the second one (`again.py`), which only adds | generated (new) | B1 — LB-4, LB-5, LB-6 |
| `ingest/engine_route.py`: the names of the engines | generated (new) | B1 |
| `make pack-check`, `scripts/pack.sh` | generated (new) | B1 |
| `conventions/packs.md` | generated (new) | B1 |
| `tests/test_lane_b_packs_read.py`, `_exact.py`, `_registry.py`, `_good.py`, `_again.py`, `tests/fixtures/packs/` | generated (new) | B1 |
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
| the gate, after the repository's checks: the tests and gates a pack's prompt names | extended — `SWARM_ACCEPTANCE=0` | B3 — LB-9 |
| the sealed gate's protocol; without names as before | extended — `SWARM_ACCEPTANCE=0` | B3 — LB-9 |
| the local check of pull requests: names, and for those pull requests the agents' `QUALITY_*` checks too | extended — `SWARM_ACCEPTANCE=0` | B3 — `deploy/compose.acceptance.yaml` |
| `POST /accept` of `gate-checker`: named tests and gates on the tip of `integration` | generated (new) — `SWARM_ACCEPTANCE=0` answers 503 | B3 |
| the local check waits a run out when its caller has gone | extended, no switch: the next check was red for no reason of its own | B3 |
| pull requests of the escalation lane carry the same sections as the agents' | extended, no switch: sections only | B3 |
| `make graph` splits `swarm-hard` tasks, but none that is held to names | kept, extended — `SWARM_ACCEPTANCE=0` | B3 |
| `agent/test_runners/`: pytest, unittest, vitest, jest, `node --test`, go | generated (new) | B3 |
| a repair of a task that is held to names hears which test files were put back, beside the names that are missing | extended — `SWARM_ACCEPTANCE=0`: as in 4.4 | B3 — LB-9 |
| `tests/test_lane_b_acceptance.py`, `_acceptance_graph.py`, `_runners.py` | generated (new) | B3 |
| `make litellm`: the local route alone, and the drill with `ROUTE_API_FALLBACK` | kept | B6 |
| LiteLLM fetches no price list and no list of headers | extended, no switch: nothing used them, and it was a way out nobody had turned on | B6 — LB-11 |
| `make litellm-routes`, `deploy/litellm/routes.toml`, `deploy/litellm/swarm_gateway/`, `deploy/compose.routes.yaml` | generated (new) — off without a key and a cap; `make litellm` turns all routes off | B6 — LB-11 |
| migration 019 (`hosted_routes`, `hosted_route_calls`), in `db/schema.sql` too | generated (new) — unused without routes | B6 |
| `make api-tier`, `make api-tier-stop`, `deploy/compose.api-tier.yaml`, `agent/hosted/api_tier.py` | generated (new) | B6 |
| the verifier's lenses and the rubric can ask a hosted route | extended — `REVIEW_ROUTE` empty, the default | B6 |
| `make stop`, `make start`, `make add-repo` take the api agents along where they run | extended | B6 |
| `make task` takes the label `tier:api` | extended — as before without it | B6 |
| `make litellm-smoke` | generated (new) | B6 |
| `make status`: routes, what they spent, `tier:api` tasks that wait; nothing where there are none | extended | B6 |
| `tests/test_lane_b_gateway.py`, `test_lane_b_gateway_real.py`, `tests/hosted_route_standins.py` | generated (new) | B6 |
| `make engine-lane`, `agent/hosted/` | generated (new) — off unless `HOSTED_ENGINES` names an engine | B5 — LB-10 |
| paid by an API key: `HOSTED_AUTH_*=key`, `HOSTED_BUDGET_USD`, `HOSTED_TASK_USD`, `agent/hosted/prices.toml` | generated (new) — off: both sums are 0 | B5 — LB-10 |
| `make hosted-key` | generated (new) — runs only when typed | B5 |
| each engine reviews what the other wrote | generated (new) — name only one engine | B5 — LB-10 |
| the proof of the tool's sandbox at each start | generated (new) — `HOSTED_SANDBOX=off` (and then no sandbox) | B5 — LB-10 |
| `sandbox.run_escalated_patch` takes a clone, a runner and a last look before the push | extended — its defaults leave the escalation lane's result as it was | B5 |
| the escalation lane's git gets the bot's token through its environment, not its arguments | extended, no switch: same clone, same push | B5 — LB-10 |
| `SWARM_BLOCKED.md` of every engine: a link is no note, NUL characters are dropped | extended, no switch: a link sent a file of the host to an issue | B5 — LB-10 |
| the worker loop: `RUNNER`, `put_back`, `stop_on_sigterm(*more)` | extended — `RUNNER=None` is the way of 4.4 | B5 |
| `make dlq-replay` gives a hosted task its turns, minutes and tokens again | extended — nothing changes for a task without hosted runs | B5 |
| two JetStream consumers for the engine lanes | generated (new), no switch: idle without such tasks | B5 |
| the labels `engine:claude`, `engine:codex` | generated (new) — `HOSTED_ENGINES` empty makes none | B5 |
| `swarm-hard` issues may go to an engine lane | extended — `SWARM_HARD_ENGINE` empty: as in 4.4 | B5 |
| `docs/HOSTED_ENGINES.md` | generated (new) | B5, B6 |
| `tests/test_lane_b_engine*.py`, `tests/hosted_tools.py` | generated (new) | B5 |
| `make pack-write`, `agent/packs/write.py` | generated (new) | B4 — LB-8 |
| `scripts/lane_b_proofs.sh`, `docs/loop/lane-b/proofs/`: the live proofs of B2, B4 and B6 | generated (new) — run only when typed | B2, B4, B6 |
| `tests/test_lane_b_packs_write.py` | generated (new) | B4 |
