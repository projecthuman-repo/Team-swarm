# Row B6: built, tested, committed

Worktree `/home/user/lanes/b6`, branch `wip/b6`, base `7a16290`, head `dea0430`, tree clean. Nothing was pushed.

**What to know first**
- The local route, ladder, caps, reviewer and api-tier path ran against the real LiteLLM v1.115.1 image. Providers and the model server were stand-ins. **No real provider and no real Ollama was called.**
- Whole suite: 1735 passed, 25 skipped, **1 failed**. The failure is not from this row: `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of` calls `Prompt.digest(pack)`, but `agent/packs/model.py` has `digest(self)`. Both files are unchanged from the base commit.
- The live proof is still yours: `make litellm`, then `make litellm-smoke`, on the real swarm.
- The migration is number **019**. If B5 also took 019, one of the two must move.
- `make litellm` still imports LiteLLM's enterprise package at start (see Corrections). I did not change that.

## What was built
**Gateway (`deploy/litellm/`)**
- `config.yaml`, `entrypoint.sh`: the fallback entry is taken out when its flag is off; no price-list download at start; `HOSTED_ROUTES=1` starts the gateway with routes.
- `routes.toml`: `anthropic`, then `openai`.
- `swarm_gateway/`: `routes.py` (data, on/off), `bao.py` (key leases), `ledger.py` (caps), `ladder.py` (order, holds), `server.py` (LiteLLM provider, key check), `start.py`.

**Database:** `db/migrations/019_hosted_routes.sql`, mirrored in `db/schema.sql`, named in RUNBOOK §2 and in the lists of `tests/test_lane_b_contract.py`.

**Compose**
- `deploy/compose.routes.yaml`, `deploy/compose.api-tier.yaml`.
- `deploy/compose.yaml`: `GATEWAY_URL` (marked line) and the generated `REVIEW_ROUTE`.
- `deploy/agent-settings.toml` and the generated `deploy/k8s/agent-settings.yaml`, `.env.example`.

**Agent side**
- `agent/gateway.py`, `agent/hosted/api_tier.py`, `agent/hosted/routes_status.py` (in `PARTS`).
- Marked lines in `agent/verifier.py`.

**Commands**
- `make litellm-routes`, `litellm-smoke`, `api-tier`, `api-tier-stop` in `mk/lane-b.mk`.
- `scripts/{litellm_routes,gateway_smoke,api_tier,gateway_lib}.sh`; one marked line in `scripts/stop.sh`; three lines in `scripts/lane_b_status.sh`.

**Extensions:** kind `hosted-route`, `anthropic` and `openai`, in `conventions/extensions.d/lane-b.toml`.

**Tests:** `tests/test_lane_b_gateway.py` (124, no LiteLLM needed), `tests/test_lane_b_gateway_real.py` (42, real image through docker), `tests/hosted_route_standins.py`.

## Decisions (for DECISIONS.md)
**The caps' ledger is in Postgres.** Valkey has no volume, so it would forget spending. The most a request can cost is held in one compare-and-set statement before it is sent, then replaced by the provider's token count at the file's prices. LiteLLM's own budgets check afterwards, do not hold under concurrency, and count an unknown model as free.

**Our own ladder behind one LiteLLM deployment per name.** LiteLLM's `order` does try deployments in order. But a failed one goes on cooldown, so later requests skip it, and only the last error is told. Our ladder goes on after a provider error, a full cap or a request too long. After the last route it says what each one said. Status is 402 if all are capped, 503 if a retry may help, else 424.

**A cap comes only from the owner (differs from the brief's field list).** `routes.toml` has no cap field and refuses one, so a repository change cannot spend. `HOSTED_ROUTE_CAPS=anthropic=5,openai=2.50`, in the shell or `deploy/.env`, is a total and not per month. Raise it and run `make litellm-routes`. One unreadable entry turns every route off.

**Prices are in the file, at the highest rate.** They include surcharges, so spending shown should not be below the bill if the prices are right. Look them up again before turning a route on.

**A lost call stays held.** A refusal or a connection never made releases its hold. A timeout, a cut connection or a broken stream keeps it. A broken stream reaches the client as an error, not as a finished answer.

**Provider keys live only in the gateway's memory.** They are leased at start from `secret/data/swarm/hosted-<provider>`. A new key needs `make litellm-routes`. If OpenBao does not answer, every hosted route is off and the local route works.

**The agents get a second, restricted key.** It is derived from the master key (HMAC), put in OpenBao at `swarm/gateway-agents`, and leased when used. It opens the model list and a chat with a hosted name, nothing else: no other path, field, `x-litellm-*` header or local model.

**The engine of the api tier gets no key at all.** The worker runs a small server on its container's loopback that adds the key. There are four agents, one per role, on `swarm-internal` only, with `WORKER_TIERS=api` and aider on `openai/swarm-api`.

**Hosted routes take text only.** Sampling parameters are dropped, because the newest models refuse them. Tools, images, `n>1` and unknown parameters get a 400, because no hold covers them.

**REVIEW_ROUTE never falls back to the local model.** Off, capped, empty or refused is a reviewer ERROR, which blocks as today. `VERIFIER_API_BASE` and `VERIFIER_MODEL` win. Which tasks are reviewed is unchanged.

**The Anthropic route is `claude-opus-5-6`.** Anthropic keeps what is sent to it for 30 days. An organisation with zero data retention uses `claude-opus-5-5` at the same price; `routes.toml` says so.

**A provider's words that quote the request are left out.** LiteLLM logs the text of a refusal.

**Kubernetes stays local-only.** Its ConfigMap and manifest are untouched and nothing sets the switch.

## Ledger rows
| item | state — switch that restores | where |
|---|---|---|
| `make litellm`, local route | kept; local-only | `deploy/litellm/config.yaml`, `entrypoint.sh` |
| `ROUTE_API_FALLBACK` drill | kept | `entrypoint.sh` |
| Hosted routes | generated (new) — no cap, or `make litellm` | `routes.toml`, `swarm_gateway/`, `compose.routes.yaml` |
| Spending ledger | generated (new) — unused without routes | migration 019 |
| `api` tier agents | generated (new) — `make api-tier-stop` | `compose.api-tier.yaml`, `agent/hosted/api_tier.py` |
| Verifier lenses and rubric | extended — `REVIEW_ROUTE` empty (default) | `agent/verifier.py`, `agent/gateway.py` |
| `make status` lane-B part | extended — silent without routes or `tier:api` tasks | `agent/hosted/routes_status.py` |
| `make stop` | extended — also stops the api agents | `scripts/stop.sh` |
| `make litellm-smoke` | generated (new) | `scripts/gateway_smoke.sh` |

## Corrections
- `compose.yaml` says the gateway's egress is "used ONLY with the opt-in flag". That was untrue: LiteLLM fetched its price list from GitHub at each start. Now it does not.
- With the fallback off, LiteLLM logged a traceback at every start about the empty `swarm-api-fallback`. Fixed.
- **Licence fact:** `licensing.md:82` and `compose.yaml` say `enterprise/` is unused. In the pinned image, importing LiteLLM's proxy loads `litellm_enterprise` modules, and that is what `make litellm` starts. With routes on I block that import (checked: none loaded). The local-only path is as in 4.4; whether to block it there too is your call.
- `claude-opus-5-6` is not in 1.115.1's price list. `claude-opus-5-5` and `gpt-6.2-sol` are.
- The ghcr.io blob host `pkg-containers.githubusercontent.com` is refused here (403). I pulled the same digest from `docker.io/litellm/litellm` and tagged it with the ghcr name.
- `deploy/images.lock` is untouched. After the live proof, LiteLLM's "not proven here since" text may change.

## Verified
**Suite.** Run once in 3 processes with `REQUIRE_POSTGRES=1`: 552+531+652 passed, result above. Afterwards I changed `server.py` (one annotation), `gateway_smoke.sh` (one grep) and the two gateway test files. I then reran:
- `test_lane_b_gateway_real.py`: 42 passed.
- gateway, contract, check, f5, q1 and hostports files: 257 passed, 2 skipped (B7's documents).

**Against real LiteLLM 1.115.1 (`test_lane_b_gateway_real.py`; providers, OpenBao and model server are stand-ins, Postgres is real)**
- Local route: 401 without a key, answer, streaming, usage; local-only start passes `gateway_smoke.sh`; fallback drill.
- Ladder: first route with its own key, error goes to the second, streams, broken streams.
- Caps: 24 requests at once at $1 per route gave 4 + 8 sent and 12 refused with 402. A restart changed nothing; a higher cap opened the route again.
- Agents' key: 18 forbidden requests and 6 forbidden reads refused, none reached a provider.
- No key in log, `docker inspect`, arguments, process environment or files; no prompt in the log.
- Reviewer through the route, and capped = ERROR. aider edited a file through desk, gateway and provider with its proxy settings pointing nowhere.

**Without LiteLLM (`test_lane_b_gateway.py`):** route selection (no key, no cap, both, OpenBao down), ledger under concurrency and restart, ladder, entrypoint, rendered compose, `make -n`, and the scripts with a stand-in container runtime.

**By hand, with the repository's compose files in a throwaway project** (real OpenBao 2.5.0, Postgres and NATS, stand-in providers):
- Routes off without keys, on with them; OpenBao stopped = local-only.
- Postgres stopped = 503 and nothing sent; back = works.
- `TIERS=api` made the four `<role>-api` consumers. The api worker, run from the checkout, subscribed to `['api']`, and its desk answered.
- `HOSTED_ROUTE_CAPS` in `deploy/.env` reaches the container.

**Linters:** ruff, shellcheck, mypy on my modules and bandit are clean. My five bash scripts parse with bash 3.2.57.

## Not verified
- Any real provider: model names, prices, real error shapes.
- `swarm-local` through a real Ollama.
- `make litellm-routes`, `make api-tier` and `make stop` against a real started swarm (stand-in runtime only).
- The api agents in their own image (`swarm-agent:dev` is not on this machine), and a `tier:api` task from issue to merge.
- Kubernetes and podman.

## Limits to write down
- In the development setup every agent holds OpenBao's root token, so it could read a provider's key. It has no way out to use it.
- With routes on, the gateway container gets the swarm's database URL.
- OpenBao in dev mode forgets its secrets on restart: store the keys again.
- Lanes run on the host that should honour `REVIEW_ROUTE` reach the gateway and OpenBao on localhost.

## Text for docs/HOSTED_ENGINES.md
> **Hosted routes of the model gateway.** Off by default. To turn one on: store its key with `make hosted-key`, put `HOSTED_ROUTE_CAPS=anthropic=5` (US dollars, in all) in `deploy/.env`, run `make litellm-routes`. It prints one line per route: on, or off and why. `make litellm` turns them all off. The routes, their order and prices are in `deploy/litellm/routes.toml`; check the prices first. Raise a cap by changing the number and running `make litellm-routes` again; what was spent stays counted.
> `make api-tier` starts agents for tasks labelled `tier:api`; `make api-tier-stop` ends them. `REVIEW_ROUTE=swarm-review` lets a hosted model read the changes; without an answer the change is blocked.
> **What leaves the machine:** for `tier:api` tasks, the task, the guidance and the files the engine reads; for reviews, the task's text and the diff. Anthropic keeps what is sent to `claude-opus-5-6` for 30 days.
> **Not verified:** no real provider has been called.

`make hosted-key` is B5's; I assumed it writes `secret/data/swarm/hosted-<provider>`, field `api_key`.

## Left on this machine
My containers, networks, volumes and the test schema are removed. These images stay for the live proof: LiteLLM (ghcr tag), `openbao:2.5.0`, `nats-box`. `finish-test-pg` was not touched.
