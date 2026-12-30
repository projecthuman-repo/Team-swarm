# Row B6: final report (replaces the first one)

Worktree `/home/user/lanes/b6`, branch `wip/b6`, base `7a16290`, head `0753051` (one commit on top of `dea0430`). The tree is clean and nothing was pushed.

**What to know first**
- All ten findings were true, and all ten are fixed, with tests. I also fixed the same mistake in places the reviewer did not name.
- Everything ran against the real LiteLLM v1.115.1 image with stand-in providers and a stand-in model server. **No real provider and no real Ollama was called.**
- Whole suite: 1809 passed, 25 skipped, 1 failed. The failure is not this row's: `tests/test_lane_b_packs_read.py::test_the_digest_changes_with_what_the_task_is_made_of` calls `digest(pack)`, but the method takes no argument. Both files are unchanged from the base.
- **For the owner to know:** an HTTP 500, 502 or 52x, an unreadable answer or a lost one now keeps its hold for good. That is up to about $0.71 on the Anthropic route and $0.35 on OpenAI for a request that names no limit. A provider with a bad day can use up a cap without billing it. The way out is a higher cap; there is no command that gives holds back.
- Live proof still to do on the real swarm: `make litellm`, then `make litellm-smoke`.

## Findings, one line each
1. **Paid unreadable answer counted as free: fixed.** Only 4xx (except 408), 503, 529 and calls that were never sent give the hold back. Everything else stays held, is not sent again, and the next route is asked. I read the provider's own status from the exception chain. The reviewer's fix by LiteLLM's status would have wrongly held Anthropic's 529, which LiteLLM reports as 500.
   - Also found: a broken Anthropic 200 whose text says "prompt is too long" became a free 400.
   - Also found: LiteLLM silently sends again after a refused connection, so a lost second try looked like "never sent".
   - Also found: a mix of lost and "try later" made LiteLLM's router ask the lost route again.
2. **Stream settled with LiteLLM's guess: fixed.** Streams are settled with `final_usage()`; without it the hold stays.
3. **$5 cap blocks reviews: fixed.** A request waits up to 120 s for room that calls which are out hold, after trying the other routes first. Lost holds are not waited for. The message now says what holds the cap. A reviewer names `max_tokens` 16000, not the suggested 8000, because this model's thinking cannot be turned off and counts in the limit.
4. **`tier:api` refused, label missing: fixed.** `make task` takes `tier:api`; other tiers stay refused. `make api-tier` makes the label in the active repository. `make task` says so when no api agent runs.
5. **api agents stay in the old repository: fixed.** `make add-repo` and `make start` renew them, or stop them and say why when no route is on. If neither works, the command fails.
6. **Enterprise code loaded: fixed.** The block now comes before anything imports litellm. In the real image no `litellm_enterprise` module is loaded, with a route on or off.
7. **REVIEW_ROUTE alone reviews nothing: fixed.** The texts name `RUBRIC_ENABLED=1` and `CODEX_REVIEW=1`, and `make litellm-routes` prints a note when neither is set.
8. **Empty 200 stream counts as an answer: fixed.** An answer begins with text, or with an end plus the provider's own count. Otherwise the next route is asked. A streamed refusal is still an answer.
9. **Cut OpenBao answer crashes the gateway: fixed.** An answer that is no HTTP, is cut off or is no JSON counts as "does not answer". Same mistake fixed for `routes.toml`: a missing file, invalid UTF-8, `[route]`, `uses = 5`, `nan` and `inf` now turn the hosted routes off instead of crashing.
10. **Tests fail below a directory named tmp: fixed.** The row's unit, contract and check tests pass from a clone below `/tmp` (226 passed, 2 skipped).

**Expectations I changed in this row's own tests** (stricter, because of finding 1):
- HTTP 500 is now expected held, no longer released.
- "500 then 400" is now expected as 424. The 503 case uses 529.
- The error doubles carry the provider's status as the real chain does, and the test ladder waits 0 s unless a test sets it.

## What was built
- **Gateway (`deploy/litellm/`):**
  - `config.yaml`, `entrypoint.sh`: the fallback entry is removed when its flag is off, LiteLLM fetches nothing itself, and `HOSTED_ROUTES=1` starts it with routes.
  - `routes.toml`: `anthropic` = `anthropic/claude-opus-5-6` at 4.40/22.00, then `openai` = `openai/gpt-6.2-sol` at 2.75/11.00 (dollars per million tokens in/out).
  - `swarm_gateway/`: `routes.py`, `bao.py`, `ledger.py`, `ladder.py`, `server.py`, `start.py`.
- **Database:** `db/migrations/019_hosted_routes.sql`, mirrored in `db/schema.sql`, a row in RUNBOOK §2, the lists in `tests/test_lane_b_contract.py`. B5's worktree has no 019.
- **Compose and settings:** `deploy/compose.routes.yaml`, `deploy/compose.api-tier.yaml`; `GATEWAY_URL` (marked line) and the generated `REVIEW_ROUTE` in `deploy/compose.yaml`; `deploy/agent-settings.toml`, `deploy/k8s/agent-settings.yaml` (generated), `.env.example`.
- **Agent side:** `agent/gateway.py`, `agent/hosted/api_tier.py`, `agent/hosted/routes_status.py`, marked lines in `agent/verifier.py`.
- **Commands:**
  - `make litellm-routes`, `litellm-smoke`, `api-tier`, `api-tier-stop` in `mk/lane-b.mk`.
  - `scripts/{litellm_routes,gateway_smoke,api_tier,gateway_lib}.sh`.
  - Marked lines in `scripts/{stop,add_repo,start,task}.sh` and `ingest/new_task.py`; a `label` command in `scripts/forgejo_admin.py`; lines in `scripts/lane_b_status.sh`.
- **Extensions:** kind `hosted-route` (`anthropic`, `openai`) in `conventions/extensions.d/lane-b.toml`.
- **Tests:** `tests/test_lane_b_gateway.py` (164, without LiteLLM), `tests/test_lane_b_gateway_real.py` (74, the real image), `tests/hosted_route_standins.py`.

## Decisions (for DECISIONS.md)
1. **The caps' ledger is in Postgres.** Valkey has no volume. The most a request can cost is held in one compare-and-set before it is sent, then replaced by the provider's token count at the file's prices. LiteLLM's own budgets check afterwards, do not hold under concurrency and count unknown models as free.
2. **A ladder of our own behind one LiteLLM deployment per name.** LiteLLM's `order` cools failed deployments down and tells only the last error. Ours goes on after an error, a full cap or a request that is too long, and says what each route said. The status is 402 when all are capped, 503 when asking again may help and nothing was lost, else 424.
3. **A cap comes only from the owner.** `routes.toml` refuses a cap field (this differs from the brief's field list). `HOSTED_ROUTE_CAPS=anthropic=5,openai=2.50` goes in the shell or `deploy/.env`. It is a total, not per month. To raise it, change it and run `make litellm-routes`. One unreadable entry turns every route off.
4. **Prices are in the file at the highest rate, surcharges included.** Look them up again before turning a route on.
5. **Only a sure "no" is free.** The hold goes back when the provider itself refused (4xx except 408, 503, 529) or no connection was made. I found no Anthropic text saying a 500 is unbilled, so 500, 502, 504, 52x, unreadable answers and cut connections stay held and are not repeated.
6. **A stream is settled with the provider's count only.** LiteLLM guesses one when it is missing, and hidden thinking is not in the guess.
7. **What other calls hold is waited for, up to 120 s.** The gateway remembers in memory which holds are out; the ledger cannot tell them from lost ones. A cap that is really reached is refused at once.
8. **A reviewer's request has a limit of 16,000 tokens.** A lens then holds $0.35 plus its input instead of $0.70 plus its input. A cut answer without a verdict blocks.
9. **Provider keys are only in the gateway's memory,** leased at its start from `secret/data/swarm/hosted-<provider>`. A new key needs `make litellm-routes`. With OpenBao silent, hosted routes are off and the local one works.
10. **Agents get a second, restricted key** (HMAC of the master, at `swarm/gateway-agents`). It opens the model list and a hosted chat, nothing else.
11. **The api tier's engine gets no key.** Its worker runs a loopback server that adds it. There are four agents, one per role, on `swarm-internal` only, with `WORKER_TIERS=api` and aider on `openai/swarm-api`.
12. **The api agents follow the swarm.** `make add-repo` and `make start` renew them; if they cannot be renewed they are stopped, so none works in the old repository.
13. **`tier:api` is the only tier `make task` takes.** Its label is made by `make api-tier`, not in every repository.
14. **Hosted routes take text only.** Sampling settings are dropped. Tools, images, n>1 and unknown parameters get 400.
15. **REVIEW_ROUTE never falls back to the local model.** Off, capped, empty or refused is an ERROR, which blocks. `VERIFIER_API_BASE` and `VERIFIER_MODEL` win. Which tasks are reviewed is unchanged.
16. **The Anthropic route is `claude-opus-5-6`.** It has 30-day retention; an organisation with zero data retention uses `claude-opus-5-5` at the same price.
17. **A provider's words that quote the request are left out,** because LiteLLM logs refusals.
18. **LiteLLM runs offline.** `LITELLM_OFFLINE_MODE=true` and the local price list are set in `entrypoint.sh`, for the local-only gateway too.
19. **Kubernetes gets no hosted route.** It uses the same `entrypoint.sh`, so the offline setting applies there.

## Ledger rows
| item | kept / extended / generated (new) — switch that restores | where |
|---|---|---|
| `make litellm`, local route | kept; local-only | `deploy/litellm/config.yaml`, `entrypoint.sh` |
| `ROUTE_API_FALLBACK` drill | kept | `entrypoint.sh` |
| Hosted routes | generated (new) — no cap, or `make litellm` | `routes.toml`, `swarm_gateway/`, `compose.routes.yaml` |
| Spending ledger | generated (new) — unused without routes | migration 019 |
| `api` tier agents | generated (new) — `make api-tier-stop` | `compose.api-tier.yaml`, `agent/hosted/api_tier.py`, `scripts/api_tier.sh` |
| Verifier lenses and rubric | extended — `REVIEW_ROUTE` empty (default) | `agent/verifier.py`, `agent/gateway.py` |
| `make status`, lane-B part | extended — silent without routes or `tier:api` tasks | `agent/hosted/routes_status.py` |
| `make stop` | extended — also stops the api agents | `scripts/stop.sh` |
| `make add-repo`, `make start` | extended — as before when no api agent runs | `scripts/add_repo.sh`, `scripts/start.sh` |
| `make task` | extended — as before without `tier:api` | `ingest/new_task.py`, `scripts/task.sh` |
| `make litellm-smoke` | generated (new) | `scripts/gateway_smoke.sh` |

## Corrections of the charter and tool facts
- `compose.yaml` says the gateway's way out is "used ONLY with the opt-in flag". That was untrue: LiteLLM fetched its price list from GitHub at each start, and a list of Anthropic headers with the first Anthropic request. My first report said the fetching had stopped; the second fetch was still there. It is off now, and a test with a recording proxy sees no request.
- With the fallback off, LiteLLM logged a traceback about the empty `swarm-api-fallback` (fixed).
- `licensing.md:82` and `compose.yaml` say `enterprise/` is unused. Importing LiteLLM's proxy in the pinned image loads `litellm_enterprise` modules. With routes on they are now blocked. The local-only gateway still loads them, as in 4.4; **blocking there is the lead's call.**
- LiteLLM's status is not the provider's: 529 from Anthropic becomes 500, 413 becomes 400, an unreadable 200 becomes 500 or 400.
- `claude-opus-5-6` is not in 1.115.1's price list; `claude-opus-5-5` and `gpt-6.2-sol` are.
- ghcr's blob host refused the pull here (403). The same digest came from `docker.io/litellm/litellm` and was tagged with the ghcr name. `deploy/images.lock` is untouched; its "not proven here since" text may change after the live proof.

## Verified, and how
- **Row's unit tests** (`tests/test_lane_b_gateway.py`): 164 passed on Postgres.
- **Real image** (`tests/test_lane_b_gateway_real.py`): 74 passed within the whole-suite run. They cover:
  - the local route, smoke script and fallback drill;
  - the ladder with 500, 502, 503, 520, 524, 529, unreadable and empty 200, plain and streamed;
  - streams without a count, caps under 24 requests at once and over a restart;
  - nine lenses at once under a $1 cap: all PASS, nine times $0.00616;
  - the agents' key (18 forbidden requests, 6 reads), and no key or prompt in the log, container settings, arguments, environment or files;
  - aider editing a file through a route.
- **The tests fail without the fixes:** the old code fails 24 of the 32 new real-image cases. The other 8 describe behaviour that was already right. With 13 fixes taken out one at a time, unit tests failed each time.
- **Whole suite** in 3 processes: 1809 passed, 25 skipped, 1 failed (see top).
- **Lint and types:** ruff check and format, mypy on the row's modules and bandit are clean. Shellcheck is clean except SC2337 in `scripts/add_repo.sh:61`, a line this row did not write. The five scripts changed now parse with bash 3.2.57.
- **By hand in the first round, not repeated:** the repository's compose files with real OpenBao 2.5.0, Postgres and NATS and stand-in providers. Covered: routes on and off, OpenBao stopped, Postgres stopped (503, nothing sent), four `<role>-api` consumers, and a worker on `['api']`.

## Not verified
- Any real provider; `swarm-local` through a real Ollama.
- `make litellm-routes`, `api-tier`, `add-repo`, `start` and `stop` against a real started swarm. Tests run these scripts with stand-ins for the container runtime; the `start.sh` lines are checked by their text only.
- The label command against a real Forgejo.
- The api agents in their own image (`swarm-agent:dev` is not on this machine), and a `tier:api` task from issue to merge.
- Kubernetes and podman.

## Limits
- A provider that sends no count in streams keeps the whole hold of every stream, so its cap fills fast.
- Waiting for room uses part of the client's 600 s.
- In development every agent holds OpenBao's root token and could read a provider's key; it has no way out.
- With routes on, the gateway container gets the swarm's database address.
- OpenBao in development mode forgets secrets on a restart. The next `make start` then stops the api agents and says why.
- Lanes run on the host reach the gateway and OpenBao on localhost for `REVIEW_ROUTE`.

## Text for docs/HOSTED_ENGINES.md
> **Hosted routes of the model gateway.** Off by default. Store a key with `make hosted-key`, put `HOSTED_ROUTE_CAPS=anthropic=5` (US dollars, in all) in `deploy/.env`, and run `make litellm-routes`; it prints which routes are on. `make litellm` turns all of them off. Routes, order and prices are in `deploy/litellm/routes.toml`. To raise a cap, change the number and run the command again; what is spent stays counted. A call that failed without a clear refusal counts at the most it could have cost, because it may be billed.
>
> **Tasks.** `make api-tier` starts four agents for tasks labelled `tier:api` and makes the label: `make task TITLE="…" LABELS=tier:api`. `make api-tier-stop` ends them. After `make add-repo` they work in the new repository.
>
> **Reviews.** `REVIEW_ROUTE=swarm-review` says who reads, not whether anybody does. Switch the review step on with `RUBRIC_ENABLED=1` (every task) or `CODEX_REVIEW=1` (`swarm-hard` tasks). Without an answer the change is blocked. A review waits up to two minutes when other calls hold the cap.
>
> **What leaves the machine.** `tier:api`: the task, the guidance and the files the engine reads. Reviews: the task's text and the diff. Anthropic keeps them for 30 days. No real provider has been called in testing.

`make hosted-key` is B5's; the reviewer confirmed that the secret's name and field match.

## Left on the machine
The LiteLLM image (ghcr tag), `openbao:2.5.0` and `nats-box`. No container of this row runs. `finish-test-pg` and the other lanes' containers were not touched.