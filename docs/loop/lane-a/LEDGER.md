# Ledger of lane A

What was added, what was extended, and how each thing goes back to what it was. Nothing of
4.4 is removed. Folded into `docs/loop/LEDGER.md` at the close (A5).

| what | how | row — and what restores it |
|---|---|---|
| `mk/lane-a.mk`, `scripts/lane_a_check.sh`, `scripts/release_check.sh`, `tests/test_lane_a_check.py`, `docs/loop/lane-a/` | generated (new) | A0 |
| `scripts/services_lib.sh`, `tests/test_lane_a_join.py`; `CHECK_SERVICES` is worked out for all repositories that are served | generated (new) / extended | A5, LA-4 — a line of the user's own in `deploy/.env` stays |
| packs and engine lanes for every repository that is served; `make engine-lane REPO=`; `db/migrations/028_lane_repository.sql`; `tests/test_lane_a_join_packs.py` | extended / generated (new) | A5, LA-5 — with one repository nothing differs |
| `make start` takes the strongest model that fits a graphics card or a Mac, and writes `AIDER_MODEL` and `OLLAMA_CONTEXT_LENGTH` | extended (new default) | A1, LA-6 — `MODEL_AUTO=0` in `deploy/.env`: the product's default, as 4.4; a line of the user's own wins in any case |
| `deploy/models.catalog.toml`, `scripts/models.sh`, `scripts/models_lib.sh`, `scripts/model_qualify.py`, `docs/MODELS.md`, `tests/test_lane_a_models.py`; `make model-add`, `model-use`, `model-qualify` | generated (new) | A1 |
| `make models` prints the catalogue against this machine and pulls the models that are in use, not always the default | extended | A1 — with nothing chosen it pulls what it pulled |
| `make models-bf16` pulls `ornith:9b-bf16`; the tag it had never existed. `scripts/evaluate.py` names the same | repaired | A1 |
| `MODEL_PROFILES` (`deploy/agent-settings.toml`, `agent/sandbox.py model_settings`, `agent/engines sampling`) | extended | A1 — empty, the default: Ornith's settings alone, as before |
| `make doctor` lists the graphics cards, what fits and the choice; `$LOCAL/speed` names the model when it is another than the default; the time limits `make start` wrote are written anew when the model or the mode changes | extended | A1 |
| the self-test's second swarm takes the first one's model | extended | A1 |
| `MODEL_SERVER=remote`, `MODEL_SSH`, `MODEL_SSH_KEY`, `MODEL_HOLD_S`; `deploy/Containerfile.tunnel`, `deploy/model_tunnel.py`, `deploy/compose.ollama-remote.yaml`, `scripts/model_remote.sh`, `tests/test_lane_a_remote.py` | generated (new) | A2 — any other `MODEL_SERVER`: nothing of it is built or started |
| `MODEL_WAIT` (`agent/model_there.py`, `agent/put_back.py`); the engine lanes' `GivenBack` uses the same way back | generated (new) | A2 — 0, the default everywhere but with `MODEL_SERVER=remote`: nobody asks whether the model server is there |
| the agents' containers get `OPENAI_API_BASE=http://ollama:11434/v1`, `OPENAI_API_KEY=none` | extended | A2 — read with an `openai/…` model and by the planner of `make graph`, whose default was the container itself |
| `make cloud-model up\|status\|down`, `scripts/cloud_model.sh`, `scripts/cloud_standin.sh`, `deploy/cloud/`, `docs/CLOUD.md`, `CLOUD_*`, `tests/test_lane_a_cloud.py` | generated (new) | A3, LA-8 — off until `CLOUD_BUDGET_USD` or `CLOUD_CORE_HOURS` is set |
| `up`, `down` and `status` of the Makefile do not exist on a line with `cloud-model` | extended | A3 — on every other line they are as they were |
| `deploy/forgejo/pre-receive-swarm-human.sh`, `reference-transaction-swarm-human.sh`, `forgejo_admin.py bounds`, `tests/test_lane_a_bounds.py` | extended (new default) | A5a, LA-9 — `SWARM_BOT_BOUNDED=0`: main and integration alone are closed to the bot, as in 4.4 |
| `agent/engines/aider_inside.py`, `tests/test_lane_a_inside.py` | generated (new default) | A5c, LA-10 — `AIDER_PATHS_INSIDE=0`: aider itself, as in 4.4 |
| the product's commands drop the addresses a shell holds; `tests/test_lane_a_shell.py` | repaired | A5d, LA-11 — the developer's commands take them as before |
| the looks for secrets in a log go into the folders of `deploy/.secrets` | extended | A2 |
| `scripts/openbao_access.sh`, `make openbao-keys` (part of `make up`), `tests/test_lane_a_access.py`; the containers' `OPENBAO_TOKEN` comes from `deploy/.secrets/openbao/`; `dev-root` is gone | repaired | A5b, LA-12 — no switch: the owner's row |
| lane G's findings: `make doctor`'s disk, `RUNTIME=` in every script, `.venv`'s Python, `ESCALATION_MAX_USD`, `ESCALATION_CALL_TIMEOUT_S` and the rest; `tests/test_lane_a_findings.py` | repaired | A5, LA-13 |
| version 4.5.0, `docs/RELEASE_NOTES-4.5.0.md`, README, user guide, changelog, troubleshooting | extended | A5 |
