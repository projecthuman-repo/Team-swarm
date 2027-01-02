# Operations runbook

Condensed from the v4.0 build runbook. Follow top to bottom; every section
ends with its **Verify** step. Tier A (Podman) is the dev path; Tier B
(k3s + Istio ambient) is production. Same repo, contracts, and code.

**The developer's targets** (`make inject`, `dlq-replay`, `target-image`, `sla-report` and the like) call the
`python` of your shell. After `uv sync --frozen --group agent --group dev` run `source .venv/bin/activate` in
every shell you use them from. The user's commands need none of this.

## Version pins

| Tool | Pin |
|---|---|
| NATS Server | 2.12.x |
| Apicurio Registry | 3.3.x |
| PostgreSQL | 16 + pgvector |
| OpenBao | 2.5.0 |
| Valkey | 9.0 |
| SeaweedFS | 4.59 |
| k3s / Istio / Helm | 1.36.8 / 1.32.2 (ambient) / 4.3.3 (§14) |
| Node / Python | 22 / 3.12 |
| uv | 0.11 (lock written by 0.11.32) |
| Jaeger / Prometheus / Perses | 2.22.0 / v3.15.1 / v0.55.1 |
| fastembed / prometheus-client | 0.9.x / 0.26.x |

**Images and models are fixed by digest** (product round P4). `deploy/images.lock`
has the exact version and digest of every image the tree names, and says which of
them ran here; `deploy/models.lock` has the models as they ran.

- `make images-check` — every reference is the recorded one and none floats
  (offline; `tests/test_p4_images.py` runs it).
- `make images-verify` — what this machine has is what is recorded; exit 1 when
  not. After `make models` a different model is reported and used all the same.
- `make images-update` — the one command to update: it asks the registries again and
  rewrites the locks, every reference and the Zone A table;
  `make images-update IMAGE=nats:2.12.15 TO=2.12.16` moves one image to another
  version. Then bring the machine up and run the suites: a new digest is not
  proven by being written down.

The Helm charts of `deploy/k8s/install.sh` each have a full version on their line, and
the installer gives every one its images by digest. A new chart version usually wants
other images: change both (Istio's image tags are its chart version).

## Bringing a machine up

`make finish-up` does all of it and may be repeated at any time; the parts:

1. **The runtime.** Docker or Podman with `compose`. Docker (rootful) does not
   forward ports of internal networks: use `HOSTPORTS=1` with `make up`;
   `make finish-up` and `make verify-integration` find that out themselves.
2. **`MODEL_SERVER`**, in `deploy/.env`: `container` (default, on the
   processor), `container-nvidia` (install the NVIDIA Container Toolkit first)
   or `host` (Ollama on the machine itself; the service `ollama` becomes a
   forwarder of that one port, `deploy/model_forward.py`). Agents reach
   `http://ollama:11434` in every mode and have no way out in any.
   `OLLAMA_CONTEXT_LENGTH` (tokens) is the window for requests that name none,
   and with `MODEL_ONE_WINDOW=1` for aider's; the Codex engine needs 16384.
3. **Behind a proxy**, also in `deploy/.env`: `FETCH_PROXY` (its URL, no
   credentials), `FETCH_CA` (absolute path of a PEM bundle to trust besides
   the public roots) and `FETCH_NETWORK=host` when the proxy listens on this
   machine's loopback. They are build inputs and pull inputs, nothing else.
4. **`make up`, `make bootstrap`, `make models`.** Bootstrap also creates the
   databases Apicurio and Langfuse keep to themselves.
5. **`make forgejo-provision`**: the local Forgejo, its accounts and
   `swarm/sandbox-repo`. The generated secrets are in `deploy/.secrets/`
   (git-ignored) and the bot's token in OpenBao — whose development server
   forgets it on restart: run the target again. Where another program has port
   2222 (every GitHub codespace), run `make start` once first, or set
   `FORGEJO_SSH_PORT` in `deploy/.env`.
6. **`make finish-check`** says what is proven on this machine.

A Docker daemon that `make finish-up` started keeps the proxy it was started
with. Where that address changes (a cloud session that was restarted), pulls
fail with "proxyconnect … connection refused": stop that `dockerd` and run
`make finish-up` again. Images and volumes stay.

## 1. Contracts

`proto/swarm/v1/*.proto` are the wire contracts. Regenerate code with
`make gen` (grpcio-tools) or `buf generate`. CI registers them with
Apicurio (`scripts/register_schemas.sh`) where a BACKWARD compatibility
rule rejects breaking changes.

*Python SerDes caveat:* Apicurio has no first-class Python SerDes — agents
use the generated Protobuf classes directly (this repo's approach). For
Confluent wire-compatibility, point confluent-kafka's Protobuf SerDes at
Apicurio's ccompat endpoint (`/apis/ccompat/v7`,
`apicurio.registry.headers.enabled=false`).

**Verify:** `make gen` is a no-op diff; schema POST returns 200 and the
artifacts appear in the Apicurio UI (http://localhost:8081).

## 2. Database

`db/schema.sql` — applied automatically on first `make up` (initdb mount)
and idempotently by `make bootstrap`.

**Verify:** `\dt` lists `tasks`, `outbox`, `lessons`; `\d lessons` shows
`vector(384)` and the hnsw index.

**Migrations (v4.1.1).** Existing databases run `make migrate`; fresh
installs get everything from `db/schema.sql`. All are idempotent, and the
target stops at the first error. It applies only the files directly in
`db/migrations/` (002–009). The bge-m3 switch,
`db/migrations/optional/001_bge_m3_embeddings.sql`, resizes
`lessons.embedding` to 1024 dimensions and clears every embedding, so it
is applied by hand and never by `make migrate`.

| migration | adds |
|---|---|
| `006_gate_timing.sql` | `tasks.gate_stage1_ms`, `tasks.gate_stage2_ms` — first-pass timings of the two-stage gate |
| `007_lessons_fts.sql` | `lessons.fts` (generated tsvector) + GIN index + `match_lessons_hybrid()` (dense + full-text, RRF) |
| `008_lessons_source.sql` | `lessons.source`, `lessons.content_sha` + a unique index on `source` for `tag='codex-index'` (incremental signature index) |
| `009_task_tokens.sql` | `tasks.tokens_spent` (source of the `swarm_tokens_per_merged_pr` gauge) |
| `011_escalation.sql` | `tasks.labels` (issue labels as ingested), `tasks.rubric_misses`, `tasks.escalated_at`; table `escalations` (one row per escalated task: reason, failing diff, gate output, outcome) — review R11 |
| `012_task_heartbeat.sql` | `tasks.heartbeat_at` (the holder's last heartbeat), `tasks.claim_seq` (the stream sequence of the message the claim was made from) — review R12; after it, re-run `make bootstrap`, which brings the existing consumers to the new ack wait in place |
| `013_task_triage.sql` | `tasks.failure_reason`, `tasks.triaged_at`, `tasks.triage_issue` (morning triage: one `needs-human` issue per failed task), `tasks.payload` (the serialized task as published, for `make dlq-replay TASK=<id>`) — review R13. Rows ingested before it have no payload |
| `014_code_quality.sql` | `tasks.changed_files`, `tasks.changed_lines` (the change against its base commit, Q3) and the code-quality round's other task columns — the round adds to this one file |
| `015_product.sql` | `tasks.repo` (the repository the task's issue is in), `tasks.last_error` (why the last attempt was given back), `tasks.gate_output` (the end of the gate's output) — what `make task` and `make status` need (product round P1) |
| `016_packs.sql` | `packs` and `pack_prompts`: which prompts of a prompt pack are released, merged or red, and where the pack stands (lane B, `docs/PACKS.md`) |
| `017_task_engine.sql` | `tasks.engine`, `tasks.model`: the hosted engine a task is routed to and the model it is asked for; empty for the agents' own (lane B) |
| `018_hosted_runs.sql` | `hosted_runs`: every run of a hosted engine, its cost as the tool reports it, what is held for the ones still running, and what counts against its task's limits; `hosted_lanes`: the engine lanes that run now (lane B, `docs/HOSTED_ENGINES.md`) |
| `019_hosted_routes.sql` | `hosted_routes` and `hosted_route_calls`: the model gateway's hosted routes, what each has spent under its cap and what is held for requests that are out (lane B, `docs/HOSTED_ENGINES.md`) |
| `020_task_reports.sql` | table `task_reports` (one row per task whose result was written outside the swarm: the comment on its GitHub issue, what it says, the state of the task it was written of) — lane C, C4 |
| `028_lane_repository.sql` | `hosted_lanes.repo`: the repository an engine lane works for, where several are served (integration of the PHC-fit round) |
| `010_lessons_embedder.sql` | `lessons.embedder` (`<backend>:<model>` that wrote each vector); `match_lessons_hybrid()` takes the caller's embedder and ranks dense candidates only among its rows (the four-argument function is dropped) |

**Verify:** `\df match_lessons_hybrid` lists the function; `make
index-repo REPO=.` twice reports every record unchanged the second time.

**Embeddings (L2.3, R4).** The default embedder is `EMBEDDING_BACKEND=api`:
`POST ${EMBEDDING_API_BASE}/embeddings`, the OpenAI-compatible shape
Ollama, vLLM and LiteLLM serve. It is the default because it works where
the agents run — their image carries no embedding library and they have no
egress to fetch a model. Defaults: base `${OLLAMA_API_BASE}/v1`, model
`all-minilm` (384-dim, matching `vector(384)`); `make models` pulls it into
the Ollama container. Tier B gets the same model from `deploy/k8s/embeddings.yaml`;
its pod makes the pull itself, which the default-deny egress policy blocks,
so the one-time pull goes through a temporary policy for that pod alone —
applied only while no agent pod runs, because agents can call that pod:
`kubectl apply -f deploy/k8s/embeddings-model-pull.yaml`, then
`kubectl exec -n swarm deploy/embeddings -- ollama pull all-minilm`, then
`kubectl delete -f deploy/k8s/embeddings-model-pull.yaml`. The registry's
name takes a second one, `deploy/k8s/embeddings-model-pull-dns.yaml`, applied
and deleted with the first.
A failed call or a vector of the wrong length logs an error and that
lesson is stored or searched text-only — it never fails a task.

Options, unchanged: `EMBEDDING_BACKEND=fastembed` (in-process ONNX Runtime,
no torch — extra `embeddings`; `BAAI/bge-small-en-v1.5`, or
`EMBEDDING_MODEL=BAAI/bge-m3 EMBEDDING_DIM=1024` after the optional
migration 001) and `EMBEDDING_BACKEND=sentence-transformers` (extra
`embeddings-torch`; default model all-MiniLM-L6-v2). They only help
processes that have the library — host scripts, not the agent containers.

Every vector is stored with its embedder (`lessons.embedder`), and dense
search ranks only rows written by the current one; rows from another
embedder, and rows from before migration 010, are still found by full-text.
So after any switch of backend or model `python scripts/seed_knowledge.py
--reembed` is what brings the old rows back into dense search (it rewrites
the column, and refuses to null a vector when the embedder is down).
`make sla` prints the lessons per embedder.

## 3. JetStream

`scripts/bootstrap_jetstream.sh` creates:

- `SWARM_TASKS` — work-queue retention, `swarm.tasks.*`, 2m dupe window;
- one durable pull consumer per role and tier (`max_deliver` 5, ack wait
  `TASK_ACK_WAIT_S` = 90 s, no server-side backoff, `max_ack_pending` 8).
  A re-run brings existing consumers to these settings in place (review
  R12): the workers keep a running task's message with an in-progress ack
  every `TASK_HEARTBEAT_S` (20 s) and nak a transient failure with the
  ladder 1 s, 5 s, 1 m, 5 m, 10 m themselves (`TASK_RETRY_LADDER_S`) —
  a consumer backoff replaces the ack wait, and its 1 s first step had a
  running task's message redelivered after one second;
- the durable consumer `escalation` on `swarm.tasks.escalation` — bound
  only by the host-run `make escalation` worker (v4.2 T7.7); nothing is
  published there unless `ROUTE_API_FALLBACK=1`;
- `SWARM_EVENTS` — limits retention, 168h;
- `SWARM_DLQ` — captures the `MAX_DELIVERIES` advisory (JetStream has no
  built-in DLQ). Only that: a task a worker ends with `term()` (poison, the
  snowball breaker, the review step, the escalation lane) is removed from
  the work queue and raises a `MSG_TERMINATED` advisory, which this stream
  does not capture. Such a task is `failed` with its reason in
  `tasks.failure_reason`, and morning triage finds it there (review R13).

Semantics: work-queue + durable pull = at-least-once with load-balancing;
"exactly-once" is really at-least-once **plus** the outbox dedupe
(`Nats-Msg-Id`) and the compare-and-set claim. Never assume the bus alone.

**Verify:** `nats stream ls` shows all three; `nats consumer ls
SWARM_TASKS` shows one consumer per role.

## 4. Relay

`relay/relay.ts` — the only publisher (Hard Rule 2). Safe to run multiple
instances (`FOR UPDATE SKIP LOCKED`).

**Verify:** insert an outbox row manually; within ~250 ms `published_at`
is set and `nats stream view SWARM_TASKS` shows the message.

## 5. Agents

`agent/agent_worker.py`, one process per role via `AGENT_ROLE`. Add a role
(Appendix B): use subject `swarm.tasks.<role>`, add a durable consumer,
deploy a worker with `AGENT_ROLE=<role>` — bus, outbox, relay unchanged.

**Settings (code-quality round Q1).** Every documented agent setting — the
models, the target repository (`FORGEJO_OWNER`, `FORGEJO_REPO`), the engine,
the gate and repair settings, the opt-in flags, the delivery settings — is
listed once, in `deploy/agent-settings.toml`. `python scripts/agent_settings.py`
generates from it the compose agents' environment (each `${NAME:-<default>}`:
set it in the shell or `deploy/.env` for `make swarm`), the ConfigMap the
Kubernetes agents read (`deploy/k8s/agent-settings.yaml`, `envFrom`) and the
"Agent settings" section of `.env.example`. Unset, every agent behaves as
before. Service addresses stay fixed in the containers. The reviewers follow
the agent: unset `VERIFIER_API_BASE` / `VERIFIER_MODEL` mean the agent's model
endpoint (Headroom when enabled) and the agent's model under that endpoint's
naming (`ollama/<tag>` -> `<tag>`, `openai/<name>` -> `<name>`).

**Guidance and sampling (Q2).** Every engine is given the swarm's guidance
files (`SWARM_GUIDANCE_FILES`, default `AGENTS.md` and its four imports, from
the agent's own code) and the target repository's own `AGENTS.md` when its
base commit has one, together within 32 KiB — the target's file has the bound
first, the swarm's files fill what is left (Q16): aider as `--read` files,
Codex as an untracked, git-excluded `AGENTS.override.md` (never committed,
counted as a change, handed to a fast check or pushed, whatever the target's
`.gitignore` says; a
target `AGENTS.md` over 32 KiB alone gets no override, so Codex reads it
itself), mini-swe-agent in its system template, OpenHands as its system
message suffix. With `BLOCKED_EXIT=0` or `PROTECT_TESTS=0` the engine gets
a copy of `AGENTS.md` without the rule that switch turns off (rule 7 as
before Q7; rule 8 left out). For an Ornith model
the maker's documented sampling (temperature 0.6, top_p 0.95, top_k 20, the
`<think>` reasoning tag) is passed as an aider model-settings file.
`SWARM_GUIDANCE_FILES=` (empty) and `SWARM_MODEL_SETTINGS=0` restore the
flow before.

**The checks profile (Q5).** A target repository says how its changes are
judged in `.swarm/checks.toml` (`conventions/checks-profile.md`): the fast
stage (lint the changed files), types, the full stage (tests), its test
paths and test command, protected paths, timeouts and `[toolchain]`. The
gate reads it **from the task's base commit**, never from the working tree,
so a task cannot weaken its own gate; stages run canon → fast → types → full →
`verify_cmd` (canon: `conventions/canon.toml`, `SWARM_CANON=0` leaves it out), a red stage returns at once with its own output, and an
invalid profile is red. Without a profile the gate is exactly the one
before (`QUALITY_FAST_CHECK`, `QUALITY_CHECKS`); `SWARM_CHECKS_PROFILE=0`
ignores a profile, so the gate is that one everywhere. Reads from the base
ignore `git replace` objects (`GIT_NO_REPLACE_OBJECTS=1` in the engine's and
the gate's environment). `make profile-init
TARGET=<checkout>` proposes one from the repository's manifests and prints
it — review it and commit it to that repository.

**What reaches the branch (Q3).** After every engine run the sandbox commits
whatever the engine left uncommitted — one commit, the bot's identity, the
task's first title line — so Codex's or a custom engine's work is on the
branch, not only aider's auto-commits. A run that leaves the tree equal to
the base commit is red without running a check ("the engine changed
nothing"), counts as a repair cycle, and after the cap the task fails with
`no change produced` (a swarm-hard task can be handed to the escalation lane
as for any failure); a branch equal to its base is never pushed (checked on
the commit that would be pushed, so an engine's uncommitted edits with
`SWARM_COMMIT_WORK=0` are no change either). aider's own files (`.aider*`) are
excluded in the clone, so aider leaves the target's `.gitignore` alone and
its bookkeeping is no change. `tasks.changed_files` / `changed_lines` record
the change's size, also for a failed run. `SWARM_COMMIT_WORK=0` and
`ALLOW_EMPTY_CHANGE=1` restore the flow before; `SWARM_ROUND_METRICS=0`
restores the metrics writes before (only the v4.1 columns, only after a
success), and with `SWARM_OPEN_PR=0` and one candidate the change is not
measured at all (no `git diff --numstat`, Q16 D-084).

**Existing tests are read-only (Q6).** Before the gate, every protected file
a run modified, deleted or renamed is restored from the base commit and the
restore committed: the files at the base matching the profile's
`tests.paths` (without a profile: `tests/**`, `test/**`, `**/test_*.py`,
`**/*_test.py`, `**/*.test.*`, `**/*.spec.*`, `**/__tests__/**`), the
profile itself, the CI workflow directories and the profile's
`protected.paths` (a protected config file the run added is removed). The
gate output and so the repair prompt name the restored files; new test files
are kept. A task labelled `swarm-tests-change` (or with
`[swarm-tests-change]` in its title) may change existing tests — never the
profile or CI — and its pull request lists them. `tasks.protected_restored`
counts restores (`swarm_protected_restored_total` on `/metrics`, a line in
`make sla`). When the change touches a file that can change what pytest
collects (`conftest.py`, `__init__.py`, `pytest.ini`, `pyproject.toml`,
`tox.ini`, `setup.cfg`, …), a green gate is followed by a pass-to-pass run:
every test that passes on the base must run and pass with the change, so a
new `conftest.py` cannot skip or leave out an existing test. Whether to run
it is decided before the gate runs the change's code, and the change's tests
run on a scratch worktree of the commit as gated, so a file that removes or
rewrites itself while the gate runs is still checked. The escalation lane
restores protected files in its patch and runs the same checks (in the
sealed container, their worktrees are made before the gate, and one changed
while the gate ran is red). `PROTECT_TESTS=0` restores the flow before.

**A bug fix proves its test; an impossible task says so (Q7).** For a bug
task (label `bug`, or a title starting `Bug:`) a green gate also needs the
change's new test files — run with the profile's `tests.run` (else
`pytest -q`) on a scratch worktree of the base plus only those files — to
fail there; if they pass, or no test was added, the gate is red with that
reason. With pytest only the new Python files are run and only a test
failure (exit 1) counts — a collection or usage error does not, so the new
test must fail as a test (the repair prompt says which happened: an import
of a name the fix adds belongs inside the test function). The escalation
lane enforces the same. Every other task's new tests are run the same way and the result
recorded (`tasks.new_tests_fail_on_base`). The task message tells the
engine: if the task cannot be done as specified, change nothing else and
write `SWARM_BLOCKED.md` at the repository root with the reason. Finding it,
the sandbox runs no gate and no repair and pushes nothing; the task is
`failed` with `blocked: <reason>` (the triage issue carries the text),
`tasks.blocked`, `swarm_blocked_total`. An escalated patch that carries
`SWARM_BLOCKED.md` is the same: not gated, not pushed, `failed` with
`blocked: <reason>`. `REPRO_ENFORCE=0` and `BLOCKED_EXIT=0` restore the flow
before.

**What the real tasks showed (P3).** *A repair that changed nothing is not
repeated the same way.* When a repair ends well and the tree is as it was, the
next prompt says so, and aider runs through `agent/engines/aider_noop.py`: of
several listings of one file, one that equals the file no longer wins — with
the edit format `whole` aider applies the first (D-100). The first attempt and
every other repair are as before; `python scripts/noop_repair_proof.py
[--live]` replays the recorded case. *A test file that tests nothing is red*
(`conventions/checks-profile.md`), in the escalation lane too; an escalation
image older than this needs `make escalation`. *The engine's own commits carry
the bot's identity*, set in the clone before the engine runs.
`REPAIR_NOOP_FALLBACK=0`, `TESTS_MUST_COLLECT=0` and `SWARM_ENGINE_IDENTITY=0`
restore the flow before.

**A target image (Q8).** For a repository whose checks need more than the
agent image's Python, `make target-image TARGET=<checkout>
[TARGET_IMAGE=<tag>]` builds `deploy/Containerfile.target`: the agent image
plus the profile's `[toolchain]` (Node — the `node` binary only — and
Python; `uv_groups` and `uv_extras` of the `uv.lock` nearest the root; Debian
packages under `apt`; anything else stops the build naming it) and a dependency cache per
lockfile, keyed by the lockfile's SHA-256. The build has network; the
agents do not. Build it again after `make finish-up` or an update rebuilt
`swarm-agent:dev`, on which it stands. A repository whose tests write scripts
and run them also needs `SANDBOX_TMPFS_SIZE=4g,exec`: the workspace is mounted
noexec otherwise. Set `AGENT_IMAGE=<tag>` (shell, `make` call or `deploy/.env`:
`make up` then adds `deploy/compose.agent-image.yaml`; Kubernetes:
`deploy/k8s/install.sh` sets the image; the sealed escalation gate follows
it — `scripts/escalation_lane.sh` reads `deploy/.env` too, and never builds
a missing target image: the lane refuses to start and names `make
target-image`). At task time the sandbox links each cache whose key matches
a lockfile at the base commit (`SWARM_DEPS_ROOT`; with several Python
lockfiles the shallowest one's venv is first on `PATH`); a lockfile without
one fails the task at once (`no dependency cache for <file>`), and so does a
change to a lockfile or to a manifest's dependency fields (`dependency
change needs a rebuilt target image`) where a lockfile follows that
manifest (beside it, or a workspace root's above it); any other manifest
edit — a `[tool.ruff]` table, a `package.json` script, a fixture's
`package.json` — goes to the gate. `SWARM_DEPS_Q16=0` restores Q8's rule
(any manifest edit) and venv order (the last lockfile's).
Commands in a TypeScript profile run tools with `node` (no npm in the
image): `node node_modules/typescript/bin/tsc --noEmit`, `node --test
"build/test/**/*.test.js"`.

**Engines that run commands the model writes (Q12).** `AGENT_ENGINE=mini-swe-agent`
(mini-swe-agent 2.4.6) and `AGENT_ENGINE=openhands` (the OpenHands SDK 1.65.0)
are there to be compared, never defaults. Each is locked in its own
dependency group and installed in its own environment; both run in process
on the task's clone, with steps = the task's budget / `ENGINE_STEP_TOKENS`
and wall time `TASK_TIMEOUT_S` less `ENGINE_TIME_MARGIN_S` (120 s, at most
half; Q16), so the engine stops itself and its tokens are counted before the
sandbox kills it (OpenHands then exits 124: the task fails, charged what
it spent). mini reads its own `mini.yaml` by its absolute path, never
one in the target's clone; litellm uses the model cost map it ships
(`LITELLM_LOCAL_MODEL_COST_MAP=True`), so neither engine looks up a host at
start (Q16). They run only in the sealed engine image
(`make engine-image ENGINE=mini`, then `make engines`: the `mini-engine`
service on `swarm-internal` only, built on `AGENT_IMAGE` when it is set —
the agents' target image — else on `swarm-agent:dev` rebuilt from the tree);
anywhere else the worker refuses to start
and the sandbox refuses the task, unless `ENGINE_ON_HOST=1`. OpenHands is
not evaluable: the license gate refuses its closure, so no image is built
for it (`docs/loop/OWNER_STOP.md`).

**Candidates (Q14).** `SPECULATIVE_CANDIDATES=3` (default 1) makes a
swarm-hard task, when its budget passes the pre-check, run that many times,
each in its own workspace and through the whole gate. Among the green
candidates the one that passes most of the others' new test files wins,
then the smaller change, then the lower token cost; only the winner is
pushed, on the task's own branch, and its pull request lists every
candidate and its score. A rejected push fails the task (as one run's
does); a cross-test that does not finish scores 0; a later candidate the
budget stops ends the fan-out, and the green ones before it stand; the
task's tokens are every candidate's, green or not; each candidate gets its
own forced rubric revision; the candidates' workspaces are `task-*`
directories, reaped after a killed worker (Q16). `make speculative TASK=<id>`
runs the same function for one task (three candidates when the variable is
unset), under the task's claim: a `failed` task is claimed with the
workers' compare-and-set and released `failed` after; any other task is
refused, and nothing runs — a `pending` task or a stale claim still has its
message queued, and the workers run it (Q16).

**Lessons from outcomes (Q15).** `LESSONS_FROM_OUTCOMES=1` (default 0): a
task red at its first check and then green writes one lesson, tagged with
its role, from a fixed template (the check that failed, its first error
lines, the files the repair changed); the morning routine turns the closing
comment of each closed `needs-human` issue into a lesson tagged
`human-triage:<role>`. A text already present for its tag is not written
again; `LESSONS_MAX_PER_TAG` (50) caps them per tag, oldest dropped — the
morning step reads only each role's newest that many closed issues, and an
issue it cannot read skips only itself (Q16). They reach an engine only
through the context pack (`CONTEXT_PACK=1`), and with the flag off the pack
adds no human-triage lesson, even one stored earlier (Q16).

**Verify:** start two backend workers, inject one task: exactly one claims
it, and it is delivered once however long it runs. Kill a worker mid-task:
its heartbeat stops, the message is redelivered after the ack wait, and the
other worker takes the stale claim over (`TASK_CLAIM_STALE_S`, default the
ack wait) — within two ack waits. The trace shows `takeover` naming the
worker taken over from. `./scripts/r12_queue_scenarios.sh` runs these
checks on a throwaway server (a `make verify-integration` step).

Review R12, the rules a worker follows when its claim is lost (another
worker holds the task): row finished → ack (a duplicate); row `claimed`,
heartbeat fresh, another stream sequence → ack (a duplicate message, the
holder's own is intact); same sequence → nak by one ack wait (the holder is
alive and this is its message). Any exception the worker does not name is a
transient failure: the row goes back to `pending` and the message is nak'd
on the ladder; nothing ends the worker. The task lock in Valkey lives for
`TASK_CLAIM_STALE_S` and is extended by the heartbeat, so a dead worker's
lock expires with its claim.

Review R20, a worker whose claim was taken over while it was still alive
(a stall longer than `TASK_CLAIM_STALE_S`) touches nothing: every outcome —
the row, the event, the hand-off, the ack / nak / term — is written by one
statement guarded by `status = 'claimed' AND claimed_by = <this worker>`,
and a beat that finds another worker holding the row cancels the running
step (its commands' process groups are killed; the sealed gate's container
is removed). It writes a `claim-lost` trace naming the new holder and
leaves the row and the message to it. The same in `make agent`,
`make escalation` and `make graph`.

**Limits (review R19).** The compose agents have no pids or memory limit
unless `AGENT_PIDS_LIMIT` / `AGENT_MEM_LIMIT` is set — as a variable of the
`make` call, in the shell, or in `deploy/.env`; then `make up` / `make swarm` (and
the lite and observability smokes) add `deploy/compose.agent-pids-limit.yaml`
/ `deploy/compose.agent-mem-limit.yaml` and that limit applies to every agent
(`codex-engine` excepted, which never had one).
Task workdirs live in the agents' `/tmp` tmpfs (`SANDBOX_TMPFS_SIZE`, 4g),
and **tmpfs pages count against a memory limit**: a limit below
`SANDBOX_TMPFS_SIZE` plus the processes' own memory ends tasks early — the
kernel's OOM killer, not the tmpfs cap. The escalation lane's sealed gate
always has limits: 512 pids and 2g, or the two variables when set.

## 6. Skills

`skills/run_skill.sh <name>` — Tier A podman sandbox (no network,
read-only, no caps, seccomp). Tier B: `deploy/k8s/skill-runner.yaml`
(gVisor; swap to `kata` for a dedicated kernel).

**Verify:** `skills/run_skill.sh hello --prove-isolation` reports the
sandbox blocked network and writes.

## 7. Secrets (OpenBao)

Tier A: dev server + `make bootstrap` seeds placeholder paths — replace:

```bash
# asks for the token: paste it and press Enter; it reaches no command line and no history
read -rs BOT_TOKEN && printf '{"data":{"token":"%s"}}' "$BOT_TOKEN" \
  | curl -X POST http://localhost:8200/v1/secret/data/swarm/forgejo \
      -H @<(printf 'X-Vault-Token: %s\n' "$(./scripts/openbao_access.sh token root)") -d @-
```

Tier B: once OpenBao is initialised and unsealed (§14),

```bash
deploy/k8s/openbao.sh < <file with the root token>
```

makes the store at `secret/`, the Kubernetes login with its configuration, and the policy:
the service account `swarm-agent` may read `secret/swarm/forgejo` and nothing else, for 15
minutes at a time. Then put the bot's token there, on standard input as well and without its
line end: `tr -d '\n' < <file> | bao kv put -mount=secret swarm/forgejo token=-`. The
chart's injector is HashiCorp's `vault-k8s`: it reads annotations `vault.hashicorp.com/*` and
passes over `openbao.org/*` without a word.

**Verify:** token TTL ≤ 15m; revoke the lease and the agent's next Forgejo
call 401s.

## 8. Forgejo wiring

1. Protect `main` and `integration`; the bot account may push only to
   `feature/*`.
2. Run the Actions runner as a non-privileged container on a separate
   host/node from the Forgejo server (label `docker`).
3. The bot token comes from OpenBao — never stored in the repo.
4. Auto-merge `feature/*` → `integration` only when all checks pass:

```bash
curl -X POST "$FORGEJO/api/v1/repos/$OWNER/$REPO/pulls/$PR/merge" \
  -H @<(printf 'Authorization: token %s\n' "$FORGEJO_TOKEN") \
  -d '{"Do":"merge","merge_when_checks_succeed":true}'
```

**Verify:** a PR to `integration` merges only after green checks; a bot
push to `main` is rejected; auto-merge to `main` is never configured.

**The task flow opens the pull request (code-quality round Q4).** The worker
and the escalation lane build on `FORGEJO_BASE_BRANCH` (default
`integration`) and, after pushing `feature/<task_id>`, call
`agent/pull_requests.py`: an open pull request for that head is reused,
otherwise one is created (title from the task; body with the task id, the
source issue, the gate summary, repair cycles, the size of the change).
The call above is then made — merge-when-checks-succeed — only when the base
is `integration` **and** its branch protection requires at least one status
check (`forgejo_setup.sh` requires `gates`); otherwise the pull request
stays open and its body says why. `PR_OPENED` carries the number
(`AgentEvent.pr_number`), `tasks.pr_number` stores it. A pull request that
cannot be opened after three tries fails the task with `pr-not-opened` and
the branch name (morning triage opens its issue); a create refused because
the pull request exists (409, after a lost response or from another run of
the task) reuses the open one. A redelivered task rebuilds its own branch
and replaces it (`push --force` of `feature/<task_id>` only), reusing its
open pull request.
`SWARM_OPEN_PR=0` restores push-only from the default branch;
`SWARM_AUTO_MERGE=0` opens without arming; `SWARM_PUSH_FORCE=0` pushes
without `--force`, as before (a branch carrying other commits is left alone
and the task fails). `scripts/forgejo_automerge.sh`
stays for arming one by hand.

## 9. Task ingestion

- **Primary:** `ingest/forgejo_issue_sync.py` on a schedule — `swarm-ready`
  labelled issues become tasks (role from `role:<name>`, dedupe on
  `ext_id`, idempotent re-runs).
- **Chat:** `ingest/chat_ingress.py` — Telegram baseline (Slack/Discord
  follow the same pattern): message → triage task through the outbox.

**Verify:** label a synthetic issue `swarm-ready` + `role:backend` → a
task row appears within one cron tick, the relay publishes to
`swarm.tasks.backend`, the backend agent claims it; re-running the sync
creates no duplicate.

## 10. CI gates

All required, any non-zero exit blocks auto-merge: `ruff`, `pytest --cov`
(floor), `bandit`, diff-size (`.forgejo/scripts/diff_size_gate.sh`),
the Headroom compression gate (headroom-ai fixtures), and the fail-closed license gate
(`.forgejo/scripts/license_gate.py`, needs [syft](https://github.com/anchore/syft)).

**Locked CI (v4.1.1).** The `gates` job installs from the lockfile
(`uv sync --frozen --group agent --group dev`, uv cache keyed on
`uv.lock`) and fails if the lock is stale (`uv lock --check`), if the
`embeddings` extra pulls torch, if `requirements*.txt` differ from a fresh
`make lock`, or if `agent/gen/` differs from a fresh protoc run. Every gate
runs with `uv run --no-sync`. The Headroom gate runs in its own venv
(headroom-ai cannot co-resolve with aider). `make ci-local` runs the same
commands on a developer machine; `make hooks` adds the pre-commit subset.
Required checks on the protected branches: `gates` and `proto-compat`.

**License zones.** The gate runs twice (`conventions/licensing.md`).
`--zone C` — what is distributed, permissive allowlist, fail-closed:
- *Python.* For every package in `uv.lock` the gate reads the publisher's
  metadata on pypi.org for the locked version (cached in
  `.cache/license-gate/`): the SPDX `license_expression`, else an SPDX id in
  `license`, else the trove classifiers. The closures of the agent, ingest
  and headroom images (`uv export`, by name and version) are judged by the
  allowlist; lock entries in no image by the Zone B denylist.
  `--python-only` runs just this, without syft — `make ci-local` does.
- *Everything else.* syft scans `agent ingest relay skills scripts`,
  `relay/package-lock.json` and `deploy/codex/package-lock.json` (the npm
  payload of the Codex lane image).
- A package with no declared license blocks unless it has a reviewed row in
  "License overrides". A row cannot launder: publisher text or classifiers
  naming a copyleft or proprietary family block whatever the row says. The
  only way past that is a version-pinned row in "Bundled-runtime
  acknowledgements" (numpy, scipy: the GCC runtime libraries in the wheel).
- A failed metadata fetch, a failed `uv export`, a missing path, a failed
  scan or a scan that finds nothing is exit 2. The gate needs pypi.org or a
  warm cache.

`--zone B` — the whole repo and every lock entry: AGPL/SSPL/BUSL/Commons
Clause denylist. `--zone A` prints the network-services table (Forgejo
GPL-3.0-or-later, OpenObserve and Grafana AGPL-3.0, …) and exits 0.
`make gate` runs all three.

**Diff size.** Measured against `integration` when it exists, else `main`;
enforced on the auto-merge path (`integration`), reported for PRs into
`main`; `uv.lock`, the requirements files `make lock` writes and the protoc
outputs under `agent/gen/` are excluded by exact name because CI proves
they are generated — any other file beside them is counted.

**Verify:** add an AGPL dep to the `agent` group on a test branch (`uv add`,
so it is in `uv.lock`) → zone C and zone B both exit 1, merge blocked; add
a GPL-3.0 dep → zone C exits 1, zone B passes; add the same GPL-3.0 dep to
an opt-in extra instead → both pass (it ships in no image); run
`--zone C --python-only` with pypi.org blocked and an empty cache → exit 2,
never 0.

## 11. Observability

Emit every agent action/prompt/diff/token-count/check-result to the
canonical stack (Lean & Precise L3.2), all in the `observability` compose
profile (`make observability`):

| signal | backend | where |
|---|---|---|
| logs | OpenSearch | `OPENSEARCH_URL`, index `swarm-logs` |
| traces | **Jaeger** (`jaegertracing/jaeger:2.22.0`) | agents export OTLP/HTTP to `http://jaeger:4318` (compose default of `OTEL_EXPORTER_OTLP_ENDPOINT`); one trace per task (trace id = task id), one span per event; UI/API on :16686 |
| metrics | **Prometheus** (`prom/prometheus:v3.15.1`) | scrapes every agent's `/metrics` (health port 8080 — the SLA gauges of `agent/sla_metrics.py`, refreshed every 60 s) and the relay (`:9464`) — `deploy/observability/prometheus.yml` |
| dashboards | **Perses** (`persesdev/perses:v0.55.1`) | `deploy/observability/perses-sla.json` provisioned into project `swarm` on :8090 (70 %/24 h and 10-minute SLA thresholds) |
| LLM traces | Langfuse | `LANGFUSE_HOST` + keys |

Options: OpenObserve (`make openobserve`, single binary; point
`OTEL_EXPORTER_OTLP_ENDPOINT` at it) and Grafana (import
`deploy/observability/grafana-sla.json`; AGPL-3.0, Zone A).
`make perses-migrate` converts the Grafana dashboard with `percli` against
the compose Perses when refining the Perses one. The gauges:
`swarm_tasks_done_24h_ratio`, `swarm_pickup_latency_p95_seconds`,
`swarm_first_pass_green_ratio`, `swarm_tokens_per_merged_pr`,
`swarm_headroom_savings_ratio`, `swarm_dlq_depth`, `swarm_snowball_total`,
`swarm_gate_stage1_ms_median`, `swarm_outbox_rows` — `make sla` prints the
same numbers from the same queries.

**Verify:** for any merged diff you can reconstruct the originating
prompt, token spend, and check results from the trace.

## 12. Optional upgrade triggers (all runnable — see the options matrix in REFERENCE.md)

| Layer | Baseline | Swap to | When | How |
|---|---|---|---|---|
| Inference | Ollama | vLLM | >5 concurrent agents | `make vllm` / `deploy/k8s/vllm.yaml` |
| Vector store | pgvector | Qdrant | >5–10M vectors / heavy filtered search | `make qdrant` + `VECTOR_BACKEND=qdrant` |
| Local retrieval | pgvector | Chroma (retained v3.0 option) | laptop-only runs | `VECTOR_BACKEND=chroma` |
| Orchestration | bespoke loop | LangGraph | durable resumable graphs / HIL | `make graph` (`HIL=1`) |
| Roles | bespoke | CrewAI | declarative crews (weaker observability) | `make crew` |
| Sandbox | gVisor | Kata/Firecracker | dedicated-kernel threat model | `runtimeClassName: kata` |
| Observability | OpenSearch+Langfuse | OpenObserve | storage cost / tool sprawl | `make openobserve` + OTLP env |
| Tracing | Langfuse | OTel (Laminar/OpenLLMetry-style) | vendor-neutral instrumentation | `OTEL_EXPORTER_OTLP_ENDPOINT` |
| Embeddings | `api`: Ollama `all-minilm` (384) over `/v1/embeddings` | fastembed bge-small (in-process, no torch); bge-m3 via fastembed (1024); sentence-transformers (torch) | no inference server reachable, or retrieval quality > speed | `EMBEDDING_BACKEND` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` (migration 001 for 1024), then `seed_knowledge.py --reembed` |
| Relay | 250ms poll | logical-replication CDC | outbox throughput | `make relay-cdc` |
| Engine | aider | nano-claude-code | lightweight runtime | `AGENT_ENGINE=nano-claude-code` |
| Chat ingress | Telegram | +Slack/Discord | team-channel task initiation | `CHAT_SOURCES=telegram,slack,discord` |

`make graph` (review R14) runs the same task flow as `make agent`: its
`work` node is the worker's own post-claim function (`run_claimed` —
circuit breaker, the opt-in escalation / rubric / Codex flow, context pack,
lock, lease, sandbox, quality, gate-timing and token columns, and the
outcome's row state, event, trace and ack / nak / term), with the claim,
heartbeat and lost-claim rules of §5. Decomposition looks at the task's
stored labels as well as its title; a decomposed task completes through its
subtasks and fails with a reason when a subtask fails again after its one
replan. `HIL=1` waits for the operator off the event loop, so the heartbeat
keeps the message while the prompt is open.

Stage-4 operational tooling: `make dlq` (one pass: drain `SWARM_DLQ`, then
one `needs-human` Forgejo issue per `failed` task not yet triaged — whatever
failed it; review R13), `make sla` (completion rate, publish→claim latency, p95 pickup),
`make seed` (Appendix C knowledge packs into vector memory).

## 14. Kubernetes (Tier B)

`deploy/k8s/install.sh` brings up k3s, Istio's ambient mesh, NATS, PostgreSQL, Valkey,
OpenBao, OpenSearch and the swarm. Run it again at any time: it changes only what differs.
It installs k3s where the machine has systemd or openrc and no cluster; `KUBECONFIG=<file>`
gives it a k3s cluster that is there. `IPV6=0` is for machines whose kernel has IPv6 switched off:
ztunnel does not start on them otherwise (`scripts/k8s_node.sh env` says so by itself).

**What has run, and what has not.** On 2026-12-30 one task went through a cluster of one
node, in a container of this machine, to a pushed `feature/…` branch: `scripts/k8s_task.sh`,
with a **scripted model** that gives one fixed edit. That proves the path (outbox, relay,
stream, agent, its checks, the bot's push, no way out for the agent, no push to `main`), and
nothing about a model's work.

Without `SINGLE_NODE=1` the installer came to its end that day on the same node: three NATS
servers, Valkey with replicas, OpenSearch, and an OpenBao initialised and unsealed by hand,
which then gave an agent's pod its token. The embeddings server and litellm were left out
for want of disk, and no task ran there: the swarm's images need a registry. After the last
ways out were closed (below) it came to its end once more; that time nobody unsealed OpenBao.

One skill ran under gVisor (release-20261230.0) on that node by hand, with
`deploy/k8s/skill-runner.yaml` as it is; gVisor's shim had to be told to write its OOM score
elsewhere, which this machine forbids. The installer does not bring gVisor.

Not run here at all: more than one node, k3s's own installer under systemd, a GPU and vLLM,
a registry, Kata, Podman, a proxy that is not on the machine's loopback, and the
embeddings server, litellm and headroom on the cluster.

| Command | What it does |
|---|---|
| `scripts/k8s_task.sh` (target `k8s-task`) | everything from nothing: node, installer (twice), one task, the checks, and all of it taken away; about 5 minutes here. `KEEP=1` leaves the cluster |
| `scripts/k8s_node.sh up` (target `k8s-node`) | only the node, in the **privileged** container `swarm-k8s`; `down` (`DOWN=1`) takes it away. It says what it needs: rootful Docker or Podman, 5 GiB of memory, 10 GiB of disk, the images of `make start` |
| `SINGLE_NODE=1 deploy/k8s/install.sh` | the swarm on one machine: one pod of each, small requests, this machine's images, a Forgejo, OpenBao in **development mode** (in memory: after a restart of its pod run the installer again; the agents get the new token by themselves). No vLLM, OpenSearch, embeddings, litellm or headroom |

**No way out of the namespace `swarm`.** `networkpolicy-default-deny.yaml` lets its pods reach
each other and one name server, `swarm-dns`, which knows the cluster's names and no others: the
cluster's own passes a public name on to the internet, and a name can carry anything out. It
is a second port of k3s's CoreDNS (`coredns-custom.yaml`: one key in the ConfigMap of that name,
which other clusters do not read, so the installer refuses them); other namespaces notice
nothing but one restart of CoreDNS, and keys of yours in that ConfigMap stay.
`openbao-to-apiserver` is the one exception, for OpenBao and its injector. Policies add up, and
an agent can act through every pod it may call: PostgreSQL's (`COPY … FROM PROGRAM`) and
Valkey's (`MIGRATE`) had a way out by their charts' own policies, which are switched off
(`deploy/k8s/values/`); the installer stops when a chart brings another one, and the proof
asks through both. A pod that does need a public address gets a policy of its own, while no
agent runs or where none can call it; for its name also the two parts of
`deploy/k8s/embeddings.yaml` and `embeddings-model-pull-dns.yaml`.

Three things a policy does not do on k3s:

- It lets a **ping** out whatever the policies say, and a ping carries text. The pods in which an
  agent's code can run (the agents, PostgreSQL, a skill) may not send any
  (`net.ipv4.ping_group_range`).
- It puts a policy into force a moment **after** a pod has started (about 50 ms were seen). The
  first container of those pods, `no-way-out`, lets nothing else of them start before NATS
  answers and two servers that the policy closes, the API server and the cluster's name server,
  do not, three times in a row. On a cluster whose network enforces no policies that does not
  happen, also not while k3s restarts and its API server is away; the pods then stay in `Init`,
  and the container's log says so.
- It opens the **node's own ports for NodePort services** to every pod, both ways: whatever listens
  there on the node itself, an agent reaches. The installer gives a new k3s the smallest range
  it takes, 32766 to 32767, in `/etc/rancher/k3s/config.yaml.d/00-swarm.yaml`
  (`deploy/k8s/node/k3s.yaml`), unless your settings there name a range already; so let nothing
  on the machine listen on those two. To change it later, change that file: k3s reads it after
  `config.yaml`, and the last word counts. A k3s that was there before has 30000 to 32767: put
  the file there and **restart the machine** (each one, where the cluster has several), or let
  nothing listen on any of them. A restart of k3s
  alone leaves the old rules in force; `iptables -S KUBE-ROUTER-INPUT | grep 'node ports'` has
  to name `32766:32767` and no other range. A service of your own of the kind NodePort or
  LoadBalancer takes a port of that range: for more of them write another range into the file,
  and restart the machine.

The other pods of the namespace run no code of an agent. A skill under gVisor
(`skill-runner.yaml`) can still ping: gVisor has a network stack of its own, which asks for no
group. `[runsc_config] network = "none"` in its `runsc.toml` gives it no network at all, as Tier A
has; take `no-way-out` out of the pod then, for NATS would not answer it either. That setting
was not tried here.

In development mode (`SINGLE_NODE=1`) OpenBao's root token, made at random, is in the Secret
`openbao-dev`, in Helm's Secret of the release, and in the environment and **the log** of the
pod `openbao-0`: who may read those may read every secret of the swarm. The agents' account
has no rights in the cluster's API, and their policy no way to it.

By hand, on that node:

```bash
scripts/k8s_node.sh up && eval "$(scripts/k8s_node.sh env)"
SINGLE_NODE=1 deploy/k8s/install.sh
kubectl apply -f deploy/k8s/single-node/front-door.yaml          # what `make task` is
kubectl wait -n swarm --for=condition=Ready pod/front-door
kubectl exec -i -n swarm front-door -c ingest -- \
  env TASK_TITLE="…" python -m ingest.new_task < <file with the task>
```

The agents ask for their model at `http://vllm:8000/v1`; without a service of that name in
the namespace `swarm` the task fails.

Without `SINGLE_NODE=1` the installer ends with what is left for a person; until then the
pods named do not start:

1. **A registry** at `localhost:5000` that every node resolves, with `swarm-agent`,
   `swarm-relay` and `swarm-headroom` in it. The streams wait for it too: their Job runs in
   the agent image, and by itself once that is there.
2. **OpenBao**: `bao operator init`, unseal, then §7. The agents wait for it.
3. **Forgejo** as the service `forgejo:3000` in the namespace `swarm`, or another
   `FORGEJO_URL` in the agents' manifests (§8). That takes two things in the namespace: a
   network policy that lets the agents reach its address, and an Istio `ServiceEntry` with its
   host name and that address, because no other public name resolves there.
4. **A GPU** for vLLM (`nvidia.com/gpu`), and the models (`deploy/k8s/embeddings.yaml`,
   `scripts/seed_headroom_assets.sh`).

PostgreSQL and Valkey are Bitnami's charts around the images compose uses: Bitnami publishes
its own only as `latest`, which nothing here may name.

**Verify:** `scripts/k8s_task.sh` ends with `K8S-TASK: PASS …`. On a cluster of your own:
`istioctl ztunnel-config workloads` lists the agents with HBONE, the page the installer
names at its end does not answer from an agent's pod, and
`kubectl logs -n swarm deploy/agent-backend -c no-way-out` says `closed after …`.

## Code-quality round operations (v4.3)

**Onboarding a target repository.** For each repository the swarm writes
code for, on the owner's host:

1. `make profile-init TARGET=<checkout>` — review the proposed
   `.swarm/checks.toml` and commit it to that repository (on `integration`).
2. `make target-image TARGET=<checkout> [TARGET_IMAGE=<tag>]` — the agent
   image plus its toolchain and a dependency cache per lockfile; rebuild it
   whenever a lockfile changes (a task that changes one, or a manifest's
   dependency fields, fails with `dependency change needs a rebuilt target
   image`). `[toolchain] node` is a major version (`"22"`); anything else
   stops the build (`TARGET_NODE_Q16=0`: passed unchecked, as before).
3. Set `FORGEJO_OWNER`, `FORGEJO_REPO` and `AGENT_IMAGE=<tag>` for the
   agents (`deploy/.env`, or the ConfigMap and `install.sh` on Kubernetes).
4. Protect that repository's `integration` branch with required status
   checks: the swarm arms auto-merge only where checks are required, and
   never into any other branch.

**The pull-request flow.** A green task's branch becomes one pull request
into `FORGEJO_BASE_BRANCH` (default `integration`), armed to merge when its
checks pass — only into `integration`, only where its protection requires
a status check; the body says why when it is not armed. A redelivered task
rebuilds its own branch from the base and reuses its open pull request.
`SWARM_OPEN_PR=0` / `SWARM_AUTO_MERGE=0` / `SWARM_PUSH_FORCE=0` restore the
flow before (§8).

**Baseline and comparisons** (`conventions/evaluation.md`). A default
changes only on an `ADOPT` from a paired comparison on a mined pack:

1. `make mine-pack TARGET=<checkout> PACK=<name> MAX=100` — tasks with
   held-out tests from the repository's history; aim for fifty or more
   valid ones (`eval/packs/<name>/`, the rejects in `rejected.jsonl`; a
   rerun replaces the pack's instances). Run it where the target's
   dependencies are installed: a target image (each scratch worktree gets its
   caches), or the target's own virtualenv (the worktree's code is imported
   ahead of an editable install; a checkout's `node_modules` is linked in).
   A plain clone is mined from `origin/integration` when there is no local
   `integration`; the branch walked is printed. `MINE_PACK_Q16=0` mines as
   Q9 did.
2. `make baseline PACK=<name> [RUNS=3]` — records the environment
   (`eval/reports/<name>/environment.json`: capacity probe, `ollama show`,
   vLLM arguments, engine versions, settings) and runs the pack under
   today's defaults.
3. `make compare-all PACK=<name> DRY_RUN=1` lists the eleven comparisons
   with their settings and the time estimate; `make compare-all
   PACK=<name>` runs them overnight, resumable (rerun the same command after
   an interruption). One comparison: `make compare PACK=<name>
   B="K=V,…" [A="K=V,…"] [NAME=<report>]`. Comparisons that need a second
   model read `EVAL_REVIEW_MODEL` (pulled with `make models
   REVIEW_MODEL=<tag>`) and `EVAL_MAKER_MODEL`. Comparisons 6 and 10 (the
   context pack, lessons) read and write the database at `DATABASE_URL` —
   start the spine first, or they are skipped. The lessons a side writes
   stay in schemas `pack_eval_<digest>_r<run>` (a copy of the lessons and
   outbox tables per pass), dropped when the side completes and kept while
   it can resume; nothing reaches the live tables. A side in an engine's own
   image (7a, 7b) gets this shell's agent settings, `DATABASE_URL` with a
   local host as the `postgres` service, and each task's base alone,
   written from the pack's repository (or the checkout `MIRROR=` names)
   into `eval/runs/<pack>/<label>.bases` for the side's duration. A run
   past its timeout is recorded as failed.
4. Reports: `eval/reports/<name>/<comparison>.md`; one row per comparison
   in `eval/reports/DECISIONS.md` (a rerun replaces it). Paste that file into the build session:
   each `ADOPT` becomes one commit changing that default, with its row as
   evidence. `REJECT` and `NO DIFFERENCE DETECTED` change nothing.

The reviewers are measured apart: `make review-eval REVIEWER=lenses
RUNS=3` (catch rate on 20 seeded defects, false-block rate on 10 clean
changes, `eval/review/`), and `make review-eval REPORT="A.jsonl B.jsonl"`
for the paired comparison of two reviewer models. `EVAL_Q16=0` runs the
evaluation as Q10–Q13 did (D-081).

## v4.1 operations

- **Migrations:** existing DBs run `make migrate` (002 lessons.tag,
  003 task quality, 004 node_caps, 005 outbox UNIQUE); fresh installs get
  everything from `db/schema.sql`. Re-run `make bootstrap` after
  upgrading — the task stream subject widens to `swarm.tasks.>` (edit the
  stream with `nats stream edit SWARM_TASKS --subjects='swarm.tasks.>'`
  on live deployments) and consumers gain the 1s→10m backoff ladder +
  tier consumers. (Since review R12 the ladder is applied by the workers'
  nak delays and the consumers have an ack wait and no backoff; re-running
  `make bootstrap` updates existing consumers — see §3.)
- **Headroom chain:** `scripts/seed_headroom_assets.sh` (egress host) →
  `make headroom` → per-role `HEADROOM_ENABLED=1`. Budgets meter what the
  engine actually sends (post-compression); the pre/post pair in traces
  is observability, not billing (T1.9). Verify no-egress: the proxy
  compresses while attached only to swarm-internal.
- **Fallback drill (T4.3):** stop Ollama; with `ROUTE_API_FALLBACK=1` +
  a stub `FALLBACK_API_BASE`, requests land on the stub; with the flag
  off they fail closed to JetStream retry and never egress.
- **Duplicate-delivery drill (T5.1):** force a redelivery (kill a worker
  mid-task); the CAS claim + `UNIQUE(msg_id)` mean no double-claim and no
  duplicate outbox row. Replay a DLQ'd task: `make dlq-replay SEQ=<n>`, or
  any failed task by id: `make dlq-replay TASK=<task_id>` (from the payload
  stored at ingest; a task ingested before migration 013 has none and is
  refused — re-inject it from its source).
- **Adoption rule:** any default flip (model, scaffold, flag) must first
  beat the current default on `make shadow-eval` — leaderboards don't
  transfer.
- **Morning Operator Routine:** `make morning` = triage (`SWARM_DLQ`, then
  every untriaged `failed` task → one `needs-human` issue) → SLA report
  (green rate + measured Headroom savings) → verifier audit of last
  night's merges → `headroom learn` dry-run (corrections ship as a
  feature/* PR, never a direct context write).

## Footprint (v4.1.1)

`make footprint` prints compressed wheel sizes per requirement set and,
with a container runtime, image sizes, `system df` and the SLA latency
lines; the per-phase tables are in `docs/footprint-baseline.md`.

- **Targets:** agent image ≤ 850 MB (it carries ruff and pytest for the
  quality gate), ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB
  (`scripts/image_sizes.sh`, run by `make verify-integration`).
- **Keeping it small:** the default embedder is an HTTP call to the
  inference server (no library in the image); in-process fastembed (the
  `embeddings` set, ~60 MB of wheels) and the torch route
  (`embeddings-torch`, CPU-only wheels with `make torch-cpu-lock`) are opt-in;
  images are multi-stage with a `.dockerignore`; the relay ships as an
  esbuild bundle on distroless.
- **Lite path:** `make up-lite` runs four services instead of seven;
  `make ollama` adds inference on demand.
- **Host ports and isolation (R5):** every published port binds to
  `SWARM_BIND_ADDR` (default `127.0.0.1`; `0.0.0.0` is the old behaviour).
  The spine sits on the `internal: true` network, and rootful Podman and
  Docker do not forward ports for such containers (rootless Podman does,
  today). Where the host cannot reach `localhost:5432`, start with
  `make up HOSTPORTS=1` / `make up-lite HOSTPORTS=1`: the port-publishing
  spine services also join `swarm-host`, a non-internal network created by
  `scripts/hostports_network.sh` with outbound NAT off (Docker:
  `enable_ip_masquerade=false`; Podman: `no_default_route=true`). Agents and
  the relay never join it. Neither option is a firewall — the header of
  `deploy/compose.hostports.yaml` states the limits — so the lite smoke
  proves both properties on the actual host: the host reaches 5432, 4222,
  6379 and 8200, and an outbound connection from the postgres container
  fails. `make verify-integration` tries the default first, falls back to
  `HOSTPORTS=1` only when the ports are unreachable, and prints the mode
  the host needs.
- **Disk hygiene:** `make disk-usage`, `make clean` (never removes the
  swarm's data volumes), agent `/tmp` capped by `SANDBOX_TMPFS_SIZE`,
  orphaned task workdirs reaped on worker boot, and the morning routine
  prunes published outbox rows (`OUTBOX_RETENTION_DAYS`) and vacuums.
- **Runtime-host checks:** `make verify-integration` runs everything a dev
  session cannot (image builds and sizes, syft scans, lite and
  observability smokes, real-Postgres tests, the embedder shadow-eval) and
  fails if any step fails.

## v4.2 operations (Elevation+ — engines, security, model improvement)

Additive to everything above; `aider` stays default, `bandit` stays on.

- **Codex egress audit (T7.1, do first):** `make codex-audit` — the lane
  image on `swarm-internal` alone. **PASS** → `make codex-engine`: the
  `codex-engine` service runs sealed, on `swarm-internal` only (the default
  since review R16 — exactly what the audit tested), or `AGENT_ENGINE=codex`
  in an agent container. **FAIL** (any auth/telemetry callout) →
  `CODEX_EGRESS=1 make codex-engine`: the controlled-egress lane, the
  override `deploy/compose.codex-egress.yaml` adding the `egress` network.
  Codex's own sandbox is off in the container, so on that lane commands the
  model runs can reach the internet as well; the worker logs it at start.
  The decision is recorded, never silent. Needs the `codex` binary (see
  `requirements-codex.md`).
- **Cross-engine adoption (T7.6):** `make shadow-eval-engines` compares
  aider vs codex on the golden pack. Promote Codex to default **only** on a
  green-rate win within the token threshold — otherwise it stays opt-in.
- **Codex review lane (T7.4):** `make codex-review BASE=integration` adds a
  second heterogeneous reviewer whose findings feed the verifier
  `aggregate()`. It runs `codex exec … -s read-only --json --output-schema`
  with a review prompt that names the merge base, and reads the JSON
  document in the final message. `codex exec review --base` is not used: its
  `--json` stream carries the review only as rendered text, so a clean
  review cannot be told from one that failed to parse. Optional, and
  fail-closed: PASS needs a completed turn whose document says "patch is
  correct" with no finding at or above `CODEX_REVIEW_BLOCK_PRIORITY`
  (default 1: P0 and P1 block). A missing `codex`, a non-zero exit, a failed
  turn, an `error` event or a document that cannot be validated is an ERROR
  finding, never a PASS.
- **Codex engine (T7.2), what the defaults mean:** `AGENT_ENGINE=codex`
  runs `codex exec --oss --local-provider ollama -m <CODEX_MODEL>
  --sandbox danger-full-access --skip-git-repo-check --color never` and five
  `-c` settings (`CODEX_LOCAL_FLAGS` in `agent/sandbox.py`): the provider, and
  no second system message, which Ornith's chat template refuses. The model
  server needs `OLLAMA_CONTEXT_LENGTH=16384` or more on the processor or a GPU
  below 24 GB. The review gets the same through a `CODEX_HOME` of its own.
  `CODEX_MODEL` defaults to the swarm's model as Ollama lists it; without
  `-m` the CLI uses its own `gpt-oss:20b` and asks Ollama to pull it.
  `CODEX_OSS_BASE_URL` (set in the `codex-engine` service) is where the
  `ollama` provider is; Ollama must be 0.13.4 or newer. Codex's own sandbox
  is bubblewrap with user namespaces, which the hardened containers do not
  allow, so it is off and the container is the boundary — as it is for
  aider. The lane image carries the offline profile at
  `/etc/codex/config.toml` (analytics, feedback, metrics export and the
  plugins sync off — `deploy/codex/config.toml`); `make codex-audit` checks
  the same profile on the internal network. Keep `CODEX_API_KEY` and
  `CODEX_ACCESS_TOKEN` unset there: with a credential Codex also calls its
  hosted backend.
- **Claude escalation (T7.7):** only with `ROUTE_API_FALLBACK=1` and the
  Claude key leased into OpenBao (`secret/data/swarm/claude`, field
  `api_key`). The escalated patch re-enters the green-build gate before any
  PR. With the flag off it fails closed to local retry — no egress.
  *The flow (review R11, `conventions/escalation.md`):* a `swarm-hard` task
  (issue label, or `[swarm-hard]` in the title) whose gate is still red
  after its repair budget is handed to the escalation lane instead of
  failing. One Postgres transaction sets the task to `escalated`, stores the
  failing diff and the gate output in `escalations`, and writes the outbox
  row on `swarm.tasks.escalation` (durable consumer `escalation`, created
  by `make bootstrap`). The lane is a **host-run** worker:
  `ROUTE_API_FALLBACK=1 make escalation` (environment
  `uv sync --group agent --extra escalation`; never a container, never an
  image). It claims the task by compare-and-set, calls the SDK, applies
  the patch to a fresh clone, runs the same two-stage gate once, and on
  green pushes `feature/<task_id>` and emits `PR_OPENED` with
  `escalated=1`. A patch that does not apply, a red gate, a missing SDK or
  a failed key lease is `FAILED` with the reason (status `failed`, the
  event, `escalations.outcome`), nothing pushed. At
  most one escalation per task. The lane's gate runs model-written code
  **sealed in a container** from the agent image (review R15,
  `ESCALATION_GATE=container`, the default): no network, read-only, no
  capabilities, the clone its only writable mount; `make escalation` builds
  `swarm-agent:dev` when absent, and without a container runtime the lane
  refuses to start. `ESCALATION_GATE=host` runs the gate on the lane's host
  instead (allowlisted environment, each check in its own process group,
  the push from a second clone that code never ran in — no sandbox; the
  lane says so at start). `scripts/escalation_lane.sh --sealed-check`
  proves the seal: a patch whose test opens a socket and looks for a host
  process must be red.
  `psql -c "SELECT e.task_id, t.status, e.outcome FROM escalations e JOIN
  tasks t USING (task_id)"` shows what the lane did. No outcome and status
  `escalated`: waiting for `make escalation`. No outcome and status
  `claimed`: a lane is working on it — or was killed while it did (a lane
  stopped with Ctrl-C or SIGTERM gives the task back; a killed one cannot).
  To fail such a task by hand once no lane runs: `UPDATE tasks SET
  status='failed' WHERE status='claimed' AND claimed_by LIKE 'escalation-%'`.
- **Rubric (T7.8):** `RUBRIC_ENABLED=1` adds a pre-push review step that
  grades every green change (`grade_rubric`, threshold
  `RUBRIC_PASS_THRESHOLD`). First MISS: exactly one revision carrying the
  grader's notes. Second MISS: the escalation lane when it is enabled for
  the task, otherwise `failed` → morning triage's needs-human issue. The counter is
  `tasks.rubric_misses`; there is never a third round.
- **Codex as the fourth reviewer (T7.4):** `CODEX_REVIEW=1` adds
  `codex_review.review` to `swarm-hard` reviews beside Architect, Security
  and QA, in the same pre-push step. A BLOCK from any of the four stops the
  push. A Codex ERROR (CLI missing, output unparseable) is recorded and
  does not block unless `CODEX_REVIEW_REQUIRED=1`.
- **Strix security lane (T8):** `make strix` (and `make strix-scan` — one
  script, `scripts/strix_quick_scan.sh`) runs the Strix CLI from the locked
  `security` dependency group on the security-lane host: `STRIX_SCAN_MODE`
  (default `quick`), `STRIX_TARGET` (default a clean copy of this
  repository's committed tree, without `deploy/.env` and `deploy/.secrets`;
  `./` = the directory as it is), the model
  gateway `LLM_API_BASE` / `STRIX_LLM`, telemetry off. Needs Docker: the CLI
  runs the target in its sandbox container, `STRIX_IMAGE`, pinned to the tag
  the locked strix-agent declares (`ghcr.io/usestrix/strix-sandbox:1.3.0`).
  CI runs `.forgejo/workflows/security.yaml` through the same script,
  **advisory** first (findings printed in the job log, PR not blocked). A
  completed scan is exit 0 whatever it finds; to promote the job to
  blocking once the false-positive rate is acceptable, remove
  `continue-on-error` **and** set `STRIX_FAIL_ON` (critical | high | medium
  | low | info) — findings at or above it are then exit 2. Strix writes `strix_runs/<run>/vulnerabilities.json`; validated
  findings become `lessons(tag='strix')`, and
  `make strix-findings REPORT=<that file>` also opens needs-human issues.
  There is no Strix compose service or Kubernetes Job any more: v4.2's named
  `ghcr.io/usestrix/strix:latest`, which upstream does not publish, and the
  compose one mounted the host's container socket into a container with
  egress (DECISIONS D-043).
  Targets are in-org repos only (`conventions/security-scope.md`).
- **v4.2 dependencies:** `claude-agent-sdk` is the extra `escalation`,
  `strix-agent` the group `security` (conflicts with `agent`, `ingest` and
  `headroom-proxy`, so it never shares an environment with them). Neither
  is in an image. The Codex lane image builds from `uv.lock` with
  `@openai/codex` pinned (`deploy/Containerfile.codex`).
- **Deferred v4.2 checks** (`make verify-integration`): the Codex lane
  image build, `make codex-audit`, `make strix-scan`, and one real
  escalation run (`scripts/escalation_lane.sh --smoke`) — reported as SKIP,
  with the reason, unless `ROUTE_API_FALLBACK=1` and the Claude key lease
  succeeds.
- **Antidoom (T9, offline GPU host only):** `deploy/antidoom/` — measure the
  baseline (`make doomloop`), train (`deploy/antidoom/train.sh`), then serve
  behind a distinct tag and `make shadow-eval CANDIDATE=AIDER_MODEL=<tag>`.
  Promote only on a measured doom-loop + tokens/PR drop with no green-rate
  regression. Never on the runtime path; 9B/35B only, never LFM2.

## Agent coding guidelines (Appendix D)

`karpathy-guidelines.md` is vendored from `multica-ai/andrej-karpathy-skills`
(MIT — passes the §19 gate) and imported into every agent's context via
`AGENTS.md` and aider's `read:` list, so it applies to aider and
nano-claude-code alike. Its four principles map onto controls the swarm
already enforces:

| Principle | Demands | Reinforces |
|---|---|---|
| Think Before Coding | state assumptions; ask when ambiguous | "teacher not doer"; fewer bad diffs |
| Simplicity First | minimum code, no speculative abstractions | diff-size gate (§10) |
| Surgical Changes | touch only what the task requires; flag dead code, don't remove it | diff-size gate; guards against silent-drop regressions |
| Goal-Driven Execution | define success criteria; loop until verified | CI gates + qualification SLAs |

Agents have no egress, so the file is vendored — refresh it from a host
with `scripts/update_karpathy.sh`, never at runtime.

**Verify:** an agent given an ambiguous ticket opens a clarifying question
instead of guessing; its PR touches only files the task names and contains
no drive-by refactors of adjacent code.

## Model licensing status

Ornith-1.0 is plain MIT and passes the gate. Its Gemma 4 upstream terms
(non-OSI) have been **reviewed and cleared by counsel** for production use
under the fail-closed policy. Keep the exact release pinned; the gate
still blocks non-OSI look-alike releases.

## Known gotchas

- **k3s + Istio-CNI paths:** k3s keeps its CNI files in places of its own. The charts'
  `global.platform=k3s` sets both (`cniConfDir`, `cniBinDir`): keep it.
- **Forgejo is GPLv3:** fine as an isolated network service; never link it
  into a shipped artifact.
- **Benchmarks are directional:** re-measure Ollama vs vLLM on your own
  hardware before the Tier-B cutover.
