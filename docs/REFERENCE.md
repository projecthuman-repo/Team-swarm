# Reference

What the README held up to 4.3: the architecture, the bring-up step by step, the hard
rules, every option with its switch, what each version added, Tier B. A user needs the
[README](../README.md) and the [user guide](USER_GUIDE.md); the daily work of an
operator is in the [runbook](RUNBOOK.md); what changed when is in the
[changelog](../CHANGELOG.md).

## Architecture

A self-hosted, licence-clean multi-agent coding swarm: autonomous agents
(backend / frontend / review / triage) pick up tasks overnight, write code
with [aider](https://github.com/Aider-AI/aider) + **Ornith-1.0** on local
inference, open PRs on your own Forgejo, and merge to `integration` only
when every CI gate is green. No cloud calls, no agent egress, and everything
that ships is permissively licensed (Apache/MIT/BSD/MPL — a fail-closed gate;
the three licence zones are in [conventions/licensing.md](../conventions/licensing.md)).

```
                          ┌─────────────────────────────────────────────┐
                          │  Forgejo (Git + Actions + API auto-merge)    │
                          │  feature/* ──checks──▶ integration (never main)
                          └───────────────▲──────────────┬──────────────┘
                                          │ push/PR      │ webhook (status)
   ┌──────────┐                 ┌─────────┴──────────────▼───────────────┐
   │ Telegram │──outbox write──▶│ Postgres (tasks · outbox · lessons)     │
   │ /issues  │                 │ pgvector (vector memory, writable)      │
   └──────────┘                 └───────────────┬────────────────────────┘
                                                ▼
                              ┌─────────────────────────────┐
                              │ Outbox Relay (TS/Node 22)    │ FOR UPDATE SKIP LOCKED
                              │ the ONLY JetStream publisher │ Nats-Msg-Id dedupe
                              └───────────────┬─────────────┘
                                              ▼
   ┌──────────── NATS JetStream (work-queue + durable pull consumers) ─────────────┐
   │ swarm.tasks.backend  swarm.tasks.frontend  swarm.tasks.review  swarm.tasks.triage
   │ swarm.events.>       SWARM_DLQ (MAX_DELIVERIES advisory)                      │
   └───▲────────────▲───────────────▲───────────────▲──────────────────────────────┘
  ┌────┴───┐   ┌────┴────┐    ┌─────┴────┐    ┌─────┴────┐
  │backend │   │frontend │    │ reviewer │    │ triage   │  Python 3.12 workers
  │ agent  │   │ agent   │    │  agent   │    │  agent   │  running aider (Ornith-1.0)
  └───┬────┘   └────┬────┘    └────┬─────┘    └────┬─────┘  in sandboxed containers
      ▼             ▼              ▼               ▼
  OpenBao (leased secrets)  SeaweedFS (artifacts)  Valkey (locks · budgets)
   OpenSearch (logs) · Jaeger (traces) · Prometheus + Perses (SLA dashboards) · Langfuse
```

## Quickstart (Tier A — one laptop, Podman, no Kubernetes)

Prereqs: [Podman](https://podman.io) (or Docker) with `compose`, Python 3.12,
Node 22 (only if you run the relay on the host), about 38 GB of free disk
(`make doctor` counts what is missing), a 6 GB+ GPU (or patience on CPU).

```bash
git clone <this-repo> && cd Team-swarm

make quickstart     # start nats/postgres/apicurio/valkey/seaweedfs/openbao/ollama,
                    # apply the DB schema, create JetStream streams + consumers,
                    # seed dev secrets, register Protobuf schemas
make models         # pull Ornith-1.0-9B (Q4, fits a 12GB GPU)
make forgejo-provision # local Forgejo: installed, bot account, swarm/sandbox-repo
make swarm          # build + start the outbox relay and the four role agents
make inject         # inject a synthetic task through the outbox
make logs           # watch it flow: outbox -> relay -> JetStream -> agent
```

**Where the model runs.** By default Ollama is a container that computes on the
processor, whatever the machine has (about 3 tokens a second on 4 cores: a small
task takes 10 to 25 minutes). Set `MODEL_SERVER` in `deploy/.env`:

| `MODEL_SERVER` | the model server | needs |
|---|---|---|
| `container` (default) | the `ollama` service, on the processor | nothing |
| `container-nvidia` | the same service with the machine's NVIDIA GPUs | the NVIDIA Container Toolkit |
| `remote` | a tunnel to the model server of another machine (`docs/MODELS.md`) | `MODEL_SSH`, and Ollama or vLLM there |
| `host` | Ollama on the machine itself, as on a Mac (no container can use its GPU); the service only forwards that one port to it | Ollama installed; on Linux see `deploy/compose.ollama-host.yaml` |

Codex needs a larger context window than Ollama's default on the processor or a
GPU below 24 GB: set `OLLAMA_CONTEXT_LENGTH=16384` there too (with
`MODEL_SERVER=host`, where that Ollama is started). aider asks for its own, or
with `MODEL_ONE_WINDOW=1`, which `make start` writes, for this one: then its
prompts and answers must fit into it too.

**Behind a proxy**, set `FETCH_PROXY`, `FETCH_CA` and `FETCH_NETWORK`
(`scripts/runtime_inputs.sh` explains them): image builds and model pulls use
them; no image, service or agent keeps them.

### Lite path (smallest footprint)

Four spine services instead of seven — no Apicurio, no SeaweedFS, and Ollama
only when you ask for it. Same images, volumes and networks as the full file
(`deploy/compose.lite.yaml`), so `make up` later just adds the rest.

```bash
make up-lite && make bootstrap && make ollama && make forgejo && make agent ROLE=backend
make relay                # second terminal — the outbox relay is the only JetStream publisher
make inject               # third terminal — one synthetic task
```

Published ports bind to `127.0.0.1` (`SWARM_BIND_ADDR`). If your runtime does
not forward ports of containers on the internal network (rootful Podman,
Docker) and `localhost:5432` does not answer, use `make up-lite HOSTPORTS=1`
(and `make up HOSTPORTS=1`); see RUNBOOK, "Host ports and isolation".

`make bootstrap` detects the lite spine and skips Protobuf schema registration
(the `proto-compat` CI job still guards compatibility). `make down-lite` stops
it; `make disk-usage` shows container disk use and `make clean` prunes it
(keeping the swarm's own data volumes).

Run components on the host instead of in containers (nicer for hacking):

```bash
cp .env.example .env
#   nothing reads .env by itself: ( set -a; . ./.env; set +a; make relay )
uv sync --frozen --group agent --group dev   # pyproject.toml + uv.lock are the source of truth
#   fallback without uv: pip install -r requirements.txt -r requirements-dev.txt
#   (the requirements*.txt files are generated from uv.lock by `make lock`)
make hooks   # pre-commit: ruff, ruff-format, uv-lock, hygiene (developer machines only —
             # swarm agents have no egress; their in-container ruff gate is the equivalent)
(cd relay && npm install)
make relay                # terminal 1 — outbox relay
make agent ROLE=backend   # terminal 2 — one agent worker
make inject               # terminal 3
```

Point it at real work: run your own Forgejo, store a bot token in OpenBao
(`secret/data/swarm/forgejo`), label issues `swarm-ready` (+ `role:backend`
etc.), and schedule `make ingest`. See [docs/RUNBOOK.md](RUNBOOK.md).

## Repo layout

```
AGENTS.md identity.md user.md guardrails.md   # agent context (+ conventions/)
karpathy-guidelines.md # vendored coding guidelines (Appendix D; scripts/update_karpathy.sh)
proto/swarm/v1/        # Protobuf contracts (Task, AgentEvent) + buf config
agent/                 # Python 3.12 worker: claim -> aider -> outbox emit
agent/gen/             # checked-in generated protobuf code (make gen to refresh)
relay/                 # TypeScript outbox relay — the ONLY JetStream publisher
ingest/                # Forgejo issue sync (primary) + Telegram chat ingress
skills/                # sandboxed executable skills + seccomp'd runner
db/schema.sql          # tasks · outbox · lessons (pgvector, writable memory)
deploy/compose.yaml    # Tier A stack;  deploy/k8s/ = Tier B (k3s + Istio ambient)
deploy/ios-build/      # optional macOS iOS-build runner (Appendix A)
.forgejo/              # CI gates: ruff, pytest+cov, bandit, diff-size,
                       #   headroom-ai compression gate, license gate
scripts/               # bootstrap, schema registration, task injection, qualification
```

## Hard rules (enforced — see `guardrails.md`)

1. Agents have **no internet egress** and no `.ssh`/host mounts.
2. The **transactional outbox is the only publisher** into JetStream.
3. Task claiming is **atomic** (Postgres compare-and-set / `SKIP LOCKED`).
4. The bot pushes **only to `feature/*`**; `main`/`integration` are protected.
5. Auto-merge targets **`integration` only**, never `main`.
6. Skills run **inside a sandbox** (gVisor/Kata on Tier B; podman
   `--network=none --read-only --cap-drop=ALL` + seccomp on Tier A).
7. Secrets are **leased from OpenBao**, never baked into images or env files.
8. Test environments use **synthetic data only**.
9. **Three-zone license gate** on every PR (`conventions/licensing.md`):
   everything that ships — our code and every image's contents (Zone C) — is
   Apache/MIT/BSD/MPL/ISC/0BSD only, and that gate is **fail-closed**; nothing
   linked anywhere in the repo may be AGPL/SSPL/BUSL/Commons Clause (Zone B);
   network services we only call over a socket, unmodified in their own
   container (Forgejo, OpenObserve, Grafana …), may carry any OSI license (Zone A).

## Failure semantics

| Failure | Response |
|---|---|
| Two agents grab the same task | compare-and-set claim → exactly one owner |
| Skill throws repeatedly | `max-deliver=5` + the workers' nak ladder (1s→10m) → `MAX_DELIVERIES` → `SWARM_DLQ` |
| Agent crashes mid-task | heartbeat stops → message redelivered after the ack wait (90 s) → the stale claim is taken over |
| Task runs for minutes | in-progress ack + `heartbeat_at` every 20 s keep the message; a duplicate never deletes it (review R12) |
| Event published but state lost | impossible — state + event commit in one tx |
| Relay crashes mid-batch | `Nats-Msg-Id` + 2m dupe window dedupes at the server |
| Leaked secret | short-TTL OpenBao lease, auto-revoked |
| AGPL/SSPL dep sneaks in | license gate blocks the PR |

## Models (lineup by hardware tier — v4.1 T4.5)

| Hardware | Model / tier | Serving |
|---|---|---|
| 8–12 GB GPU | Ornith-1.0-9B Q4 (`9b-q4`) | `make models` |
| 24 GB | Ornith-1.0-35B Q4_K_M (`35b-q4` — MoE ~3B active: faster *and* better) | `make models-35b` / vLLM |
| 48–80 GB | Ornith-1.0-9B bf16 (`9b-bf16`) / 35B FP8 | `make models-bf16` / vLLM |
| 8×80 GB or API | Ornith-1.0-397B | vLLM multi-GPU, or hosted via the LiteLLM opt-in fallback |
| Fallback | gpt-oss:20b or qwen2.5-coder (Apache-2.0) | Ollama |
| Embeddings (any hardware, CPU) | `all-minilm` (384-dim) served by the inference server's `/v1/embeddings` — the default, `EMBEDDING_BACKEND=api`; options: in-process fastembed `BAAI/bge-small-en-v1.5` (ONNX, no torch) or `BAAI/bge-m3` (1024) | `make models` pulls it; options: `make sync EXTRAS="embeddings"` |

KV-cache headroom matters at 256K context: the tier thresholds in
`agent/capacity.py` (`9b-q4` ≈8 GB, `35b-q4` ≈24 GB, `9b-bf16` ≈22 GB
free VRAM) include it — a node never advertises a tier it would spill on
(Ollama CPU spill is detected and demotes the node; spill is 5–30×
slower). vLLM needs the model's parsers: `--tool-call-parser qwen3_xml
--reasoning-parser qwen3`. Cutover rule: switch Ollama → vLLM past ~5
concurrent agents.

> **License note:** Ornith-1.0 is plain MIT and passes the gate. It is
> post-trained on Gemma 4 (non-OSI upstream terms); counsel has reviewed
> and cleared the MIT release for production use under the fail-closed
> policy. Pin the exact release — the 2026 model field is full of non-OSI
> "community"/"modified MIT" look-alikes the gate will (correctly) block.

## Every documented option is executable

The baseline is always on; each optional swap/enhancement from the design
docs ships runnable:

| Option (docs) | Baseline | Run the option |
|---|---|---|
| vLLM inference (>5 agents) | Ollama | `make vllm`, then `AIDER_MODEL=openai/Ornith-1.0-9B OPENAI_API_BASE=http://localhost:8000/v1` (Tier B: `deploy/k8s/vllm.yaml`) |
| Ornith-1.0-35B (24 GB+) | 9B | `make models-35b` + `AIDER_MODEL=ollama/maxwell1500/ornith-35b:Q4_K_M` |
| Fallback models | Ornith-1.0 | `AIDER_MODEL=ollama/gpt-oss:20b` or `ollama/qwen2.5-coder:7b` |
| nano-claude-code engine | aider | `AGENT_ENGINE=nano-claude-code` (custom: `AGENT_ENGINE_CMD="tool {message}"`) |
| Qdrant vector store (>5–10M vectors) | pgvector | `make qdrant` + `VECTOR_BACKEND=qdrant` (`pip install -r requirements-vector.txt`) |
| Chroma local-tier retrieval (retained v3.0 option) | pgvector | `VECTOR_BACKEND=chroma` |
| fastembed embeddings (in-process ONNX, no torch, no inference server needed) | `api` backend: Ollama `all-minilm` (384) | `make sync EXTRAS="embeddings"` + `EMBEDDING_BACKEND=fastembed` (default model `BAAI/bge-small-en-v1.5`, 384), then **mandatory** `scripts/seed_knowledge.py --reembed`; for host processes — the agent image carries no embedder |
| bge-m3 embeddings (quality > speed) | `api` backend: Ollama `all-minilm` (384) | apply `db/migrations/optional/001_bge_m3_embeddings.sql` by hand (`make migrate` never runs it), set `EMBEDDING_BACKEND=fastembed EMBEDDING_MODEL=BAAI/bge-m3 EMBEDDING_DIM=1024` (served by fastembed from the ONNX export), then **mandatory** `scripts/seed_knowledge.py --reembed` |
| sentence-transformers embeddings (torch) | `api` backend: Ollama `all-minilm` (384) | `make sync EXTRAS="embeddings-torch"` + `EMBEDDING_BACKEND=sentence-transformers` (default model all-MiniLM-L6-v2, 384), then **mandatory** `scripts/seed_knowledge.py --reembed` |
| LangGraph orchestration (durable graphs, HIL) | bespoke loop | `make graph` (`HIL=1` pauses before work; `requirements-orchestration.txt`) |
| CrewAI declarative crews | bespoke roles | `make crew TITLE="..."` |
| CDC outbox relay (higher throughput) | 250ms poll | `make relay-cdc` (publication ships in `db/schema.sql`) |
| Canonical observability: OpenSearch logs · Jaeger traces · Prometheus + **Perses** SLA dashboard · Langfuse LLM traces | log lines | `make observability` (agents export OTLP to Jaeger and serve `/metrics`; Perses on :8090, Jaeger on :16686) + `LANGFUSE_*`/`OPENSEARCH_URL` envs (`agent/tracing.py` fans out) |
| Grafana SLA dashboard (AGPL-3.0, Zone A) | Perses | import `deploy/observability/grafana-sla.json` into your Grafana; `make perses-migrate` converts it for Perses |
| OpenObserve single-binary swap | OpenSearch+Langfuse | `make openobserve` + `OTEL_EXPORTER_OTLP_ENDPOINT` |
| OTel tracing (Laminar/OpenLLMetry-style) | Langfuse | `OTEL_EXPORTER_OTLP_ENDPOINT` towards any collector |
| Kata/Firecracker sandbox (dedicated kernel) | gVisor | `runtimeClassName: kata` (`deploy/k8s/runtimeclass-gvisor.yaml` ships both) |
| Ollama's calls to ollama.com: its catalogue, cloud models, web search (P3) | none (pulls still work) | `OLLAMA_NO_CLOUD=0` in `deploy/.env`; with `MODEL_SERVER=host` it is that Ollama's own setting |
| Strix on this directory as it is, `deploy/.secrets` included (P3) | a clean copy of the committed tree | `STRIX_TARGET=./` |
| Slack / Discord ingress | Telegram | `make chat` with `CHAT_SOURCES=telegram,slack,discord` + channel ids |
| More agent roles | 4 roles | all four run under `make swarm` / `deploy/k8s/agent-roles.yaml`; add a fifth per Appendix B |
| Forgejo self-hosted git | external git | `make forgejo-provision` (local), or `make forgejo`, then `scripts/forgejo_setup.sh` + `scripts/forgejo_automerge.sh <pr>` |
| iOS build container | Linux CI only | `deploy/ios-build/` (macOS runner workflow) |
| Confluent ccompat SerDes | direct Protobuf | `agent/ccompat.py` (`requirements-ccompat.txt`) |
| DLQ → human triage (Stage 4) | — | `make dlq` (opens `needs-human` Forgejo issues) |
| SLA tracking (≥70% / <10 min) | — | `make sla` |
| Knowledge-pack seeding (Appendix C) | — | `make seed` after dropping docs in `knowledge/` |
| Karpathy coding guidelines (Appendix D) | — | vendored as `karpathy-guidelines.md`, imported by `AGENTS.md` + aider; refresh with `scripts/update_karpathy.sh` |
| Guidance off (code-quality round Q2) | the swarm's guidance + the target's `AGENTS.md` given to every engine | `SWARM_GUIDANCE_FILES=` (empty) |
| aider's own sampling (Q2) | the maker's sampling for Ornith | `SWARM_MODEL_SETTINGS=0` |
| Engine commits only (Q3) | the sandbox commits the engine's work | `SWARM_COMMIT_WORK=0`; `ALLOW_EMPTY_CHANGE=1` gates an unchanged tree |
| Only the v4.1 metrics, only after a success (Q3) | a failed run's metrics and the round's columns are written | `SWARM_ROUND_METRICS=0` (with `SWARM_OPEN_PR=0` and one candidate the change is not measured either) |
| No pull request / no auto-merge (Q4) | one pull request into `integration`, armed when checks are required | `SWARM_OPEN_PR=0` / `SWARM_AUTO_MERGE=0`; `FORGEJO_BASE_BRANCH` |
| Push not forced (Q4) | a redelivered task's push replaces its own `feature/<task_id>` | `SWARM_PUSH_FORCE=0` (a branch with other commits is left alone; the push fails) |
| A repository's own checks (Q5) | `QUALITY_FAST_CHECK` / `QUALITY_CHECKS` | commit `.swarm/checks.toml` (`make profile-init TARGET=<checkout>`); `SWARM_CHECKS_PROFILE=0` ignores it |
| No stack canon (lane D, D4) | `conventions/canon.toml` is given to the model, and what a change adds against it is red, in a repository with a checks profile | `SWARM_CANON=0`; for one repository `[canon] allow` in its profile (`docs/STACKS.md`) |
| The profile proposed before lane D (D1) | tools, services, further suites and the canon's answers of the stack that is found | `PROFILE_STACK=0` for `make add-repo` and `make profile-init` |
| Forgejo 11 (D5) | 15, the LTS | `FORGEJO_SERIES=11 make start`: with its own data; `FORGEJO_SERIES=15` goes back |
| Existing tests editable (Q6) | protected, restored from the base | `PROTECT_TESTS=0`; per task: label `swarm-tests-change` |
| No fail-to-pass / no blocked exit (Q7) | a bug fix's new test must fail on the base; `SWARM_BLOCKED.md` ends the task | `REPRO_ENFORCE=0` / `BLOCKED_EXIT=0` |
| A test file without a test passes (P3) | red when pytest or unittest collects nothing from a test file the change added or edited | `TESTS_MUST_COLLECT=0` |
| aider may name a file outside its clone; an empty one was left there and the edit was lost (A5c) | refused, and the model is told | `AIDER_PATHS_INSIDE=0` |
| A repair that changed nothing is repeated as it was (P3) | the next repair says so, and aider skips a listing equal to its file | `REPAIR_NOOP_FALLBACK=0` |
| The engine's own commits under its placeholder name (P3) | the clone's git identity is the bot's | `SWARM_ENGINE_IDENTITY=0` |
| Target image (Q8) | the agent image | `make target-image TARGET=<checkout>` + `AGENT_IMAGE=<tag>` |
| Target image and miner before their Q16 fixes | a lockfile-followed manifest's dependency fields, the shallowest venv; helpers that fail at the fix are not tests; a node range's first number | `SWARM_DEPS_Q16=0` / `MINE_PACK_Q16=0` / `TARGET_NODE_Q16=0` |
| Architect mode off (Q13) | `--architect` | `SWARM_ARCHITECT=0` |
| The evaluation before its Q16 fixes | pack runs apply the context pack and lessons (kept in the side's own pass), start from the base alone, survive a timeout; reviewer verdicts weigh clean changes and errors; one DECISIONS row per comparison | `EVAL_Q16=0` |
| mini-swe-agent engine, sealed (Q12) | aider | `make engine-image ENGINE=mini` + `make engines` (`AGENT_ENGINE=mini-swe-agent`; on a host only with `ENGINE_ON_HOST=1`) |
| Candidates for swarm-hard tasks (Q14) | one run | `SPECULATIVE_CANDIDATES=3` (`make speculative TASK=<id>` for one task) |
| Lessons from outcomes (Q15) | none | `LESSONS_FROM_OUTCOMES=1` (`LESSONS_MAX_PER_TAG`) |
| Pull requests checked and merged on this machine (P2) | on after `make start` | `SWARM_LOCAL_CI=0`: they wait for the status `gates` of a runner you provide |
| The local Forgejo refuses the bot every branch but `feature/*`, and every tag (A5a) | on | `SWARM_BOT_BOUNDED=0` in `deploy/.env`, then `make start`: as in 4.4 |
| Tasks take turns at the model (P1) | `make start` writes `MODEL_TURNS=1`; without it 0, no turns | `MODEL_TURNS=0` in `deploy/.env`; more for a server that answers several at once |
| One context window for every request of a task (F-10) | `make start` writes `MODEL_ONE_WINDOW=1`: the agents name `OLLAMA_CONTEXT_LENGTH`, where it is set (by itself in mode `container` only); without it aider names a window for each request, and Ollama loads the model anew for each | `MODEL_ONE_WINDOW=0` in `deploy/.env` |

## v4.3 code-quality round — the work committed, judged by the target, measured

| Area | What runs |
|---|---|
| Settings | one list, `deploy/agent-settings.toml`, generates the compose agents' environment, the Kubernetes ConfigMap and `.env.example` |
| What the engine is given | the swarm's guidance and the target's `AGENTS.md`, in each engine's own form; the model maker's sampling for Ornith |
| What reaches the branch | the engine's work is committed; an unchanged tree is red and never pushed |
| Pull requests | a green task becomes one pull request into `integration`, armed to merge when its required checks pass |
| Judged by the target | `.swarm/checks.toml` (read from the base commit) — fast, types, full stages; existing tests are protected; a bug fix's new test must fail on the base; an impossible task writes `SWARM_BLOCKED.md` |
| The target's stack | a target image per repository: its toolchain and dependency caches, no network at task time |
| Measured | mined task packs with held-out tests; resolved rate over repeated runs with Miller's paired comparison and its interval; the reviewers' catch rate; a baseline and eleven comparisons; a default changes only on `ADOPT` (`conventions/evaluation.md`) |
| Engines to compare | mini-swe-agent, sealed in its own image; OpenHands kept but not evaluable (licence gate) |
| Off by default | candidates for swarm-hard tasks (`SPECULATIVE_CANDIDATES`), lessons from outcomes (`LESSONS_FROM_OUTCOMES`) |

| Target | Does |
|---|---|
| `make profile-init TARGET=<checkout>` | propose a checks profile from the repository's manifests |
| `make target-image TARGET=<checkout>` | build a target image (`AGENT_IMAGE=<tag>` for the agents) |
| `make mine-pack TARGET=<checkout> PACK=<name> [MAX=100]` | mine a task pack with held-out tests |
| `make baseline PACK=<name>\|smoke [RUNS=3]` | record the environment and run the pack under today's defaults |
| `make compare PACK=<name> [A="K=V,…"] B="K=V,…" [NAME=]` | one paired comparison: a report and a row in `eval/reports/DECISIONS.md` |
| `make compare-all PACK=<name> [DRY_RUN=1]` | the eleven comparisons, in order, resumable, with a time estimate |
| `make review-eval [REVIEWER=lenses,rubric,codex] [RUNS=3] [REPORT="A B"]` | the reviewers' catch and false-block rates on `eval/review/` |
| `make models REVIEW_MODEL=<tag>` | also pull a second model for the reviewers |
| `make engine-image [ENGINE=mini]` / `make engines` | build / run the sealed mini-swe-agent worker (on `AGENT_IMAGE` when set, else `swarm-agent:dev` rebuilt from the tree) |
| `make speculative TASK=<id>` | candidates for one swarm-hard task (the flow's own function) |

## v4.1.1 "Lean & Precise" — smaller footprint, sharper code generation

Nothing from v4.0/v4.1 was removed; every option above still runs. What
changed (task-by-task evidence: [docs/loop/STATE.md](loop/STATE.md),
decisions: [docs/loop/DECISIONS.md](loop/DECISIONS.md), ledger:
[docs/loop/LEDGER.md](loop/LEDGER.md), sizes:
[docs/footprint-baseline.md](footprint-baseline.md)):

| Area | What runs |
|---|---|
| Toolchain | `pyproject.toml` + `uv.lock` are the source of truth (`make lock`, `make sync`); `requirements*.txt` are generated for the pip fallback; CI installs from the lock with a cache; `make ci-local` runs the same gates; `make hooks` installs pre-commit |
| Images | `.dockerignore`, multi-stage agent/ingest/relay images (uv/npm builders, slim and distroless runtimes); headroom-ai lives only in the ingest image (it cannot co-resolve with aider) |
| Lite path | `make up-lite` (nats, postgres+pgvector, valkey, openbao) + `make ollama`; `make clean`, `make disk-usage`; capped sandbox tmpfs and orphan-workdir reaping |
| Quality gate | two stages — a fast lint of the Python files the task changed, then the full checks + the task's verify command (`QUALITY_FAST_CHECK`); stage timings in `make sla`. Fails closed: a configured check whose tool is missing is red, and a worker without its gate tools exits at start-up (`QUALITY_ALLOW_MISSING_TOOLS=1` is the development escape) |
| Retrieval | hybrid lesson search (pgvector + Postgres full-text, RRF); embeddings over the inference server's `/v1/embeddings` by default, so dense search works inside the agent containers; each vector records its embedder and dense search stays within one; signature index for Python/TS/JS/Go/Rust/Java, incremental (`make index-repo`) |
| Storage | morning routine prunes published outbox rows (`OUTBOX_RETENTION_DAYS`) and runs `VACUUM (ANALYZE)` |
| Licensing | three-zone gate: Zone C (ships) fail-closed permissive, Zone B (linked) denylist, Zone A (network services) any OSI licence — `make gate` |
| Observability | Jaeger + Prometheus + Perses beside OpenSearch and Langfuse; agents serve the SLA gauges on `/metrics` |
| Evaluation | ten-task golden pack, two per role (`python scripts/shadow_eval.py --dry-run`), per-role deltas |

Developer and operator targets added in v4.1.1:

| Target | Does |
|---|---|
| `make lock` | `uv lock` + regenerate every `requirements*.txt` (idempotent) |
| `make sync` | `uv sync --frozen` — `GROUPS="agent dev"`, `EXTRAS="embeddings"` (never agent + ingest together) |
| `make hooks` | install the pre-commit hooks (ruff, ruff-format, uv-lock, hygiene) |
| `make ci-local` | every CI gate with the same commands |
| `make up-lite` / `make down-lite` / `make ollama` | the lite spine and on-demand Ollama |
| `make up HOSTPORTS=1` / `make up-lite HOSTPORTS=1` | the same, with the port-publishing spine services also on the non-internal `swarm-host` network — for runtimes that do not forward ports of internal-only containers; ports bind to `SWARM_BIND_ADDR` (default `127.0.0.1`) |
| `make clean` | prune stopped containers, dangling images and volumes (keeps the swarm's data volumes) |
| `make disk-usage` | container disk usage |
| `make footprint` | wheel sizes per requirement set (+ image sizes when a runtime is up). Image size targets, checked by `make verify-integration`: agent ≤ 850 MB, ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB |
| `make gate` | license gate zones C and B, and the Zone A services table |
| `make perses-migrate` | convert the Grafana dashboard with `percli` |
| `make tools` / `make ingest-container` | the isolated `headroom` CLI (pinned by `requirements-headroom-proxy.txt`) / one issue sync inside the ingest image |
| `make torch-cpu-lock` | re-lock the torch extras to CPU-only wheels (needs download.pytorch.org) |
| `make forgejo-provision` | the local Forgejo ready for the swarm, idempotent: installed without its web installer, an admin, `swarm/sandbox-repo`, the bot and its token in OpenBao, branch protection |
| `make finish-up` | a whole machine from nothing, safe to repeat: container daemon, syft and percli, images, spine, Forgejo, models |
| `make finish-check` | what of the finish loop (`docs/loop/FINISH.md`) is done, decided from recorded results and live probes |
| `make images-check` / `make images-verify` / `make images-update` | every image is fixed by digest in `deploy/images.lock`, the models in `deploy/models.lock`: the tree agrees with them / this machine has them / update them and every reference (`IMAGE=<name:tag> TO=<tag>` for one) |
| `make verify-integration` | every check that needs a container runtime, GPU or the running spine — run it on the runtime host |

Upgrading from v4.1: `make start` does it (the release notes of 4.4.0). By hand:
`make migrate` (applies 002–015, all idempotent; new since v4.1 are 006–015; it
never applies the optional bge-m3 switch), re-run
`make bootstrap`, `make models` (it now also pulls the embedding model),
then `python scripts/seed_knowledge.py --reembed` (the default embedder
changed, and stored vectors only match once they carry the current
embedder) and `make index-repo REPO=<path>` to rebuild the signature index.

## v4.1 "Elevation" — best code as output

Every item of the v4.1 development plan is implemented (26/26 coverage
matrix). The north-star metrics: first-pass green rate (`make sla`),
reviewer catch rate (`make morning`), tokens per merged PR (Headroom),
and the protected SLAs (dashboard: `deploy/observability/grafana-sla.json`).

| Workstream | What runs |
|---|---|
| Headroom compression (T1.1–T1.9) | CI gate on fixtures (`.forgejo/scripts/headroom_gate.py`), proxy sidecar (`make headroom`, offline assets via `scripts/seed_headroom_assets.sh`), agent wiring (`HEADROOM_ENABLED=1`), `headroom learn` → PR (`scripts/morning_headroom_learn.py`), output shaper + measured savings in `make sla`, cross-process Valkey hand-off compressed in flight by the proxy (`agent/shared_context.py`), ingest compression with SeaweedFS originals (`ingest/compress_util.py`), compression attrs in traces |
| Code quality (T2.1–T2.6) | green-build gate + grounded repair loop in `agent/sandbox.py` (`MAX_REPAIR_CYCLES`, red never pushes), repro-test-first policy (`conventions/repro-tests.md`), independent verifier (`agent/verifier.py`, Architect/Security/QA lenses), bounded repo RAG (`make index-repo`, `CONTEXT_PACK=1`), speculative patches (`make speculative TASK=<id>`), repair-cap → `failed` → morning triage's `needs-human` issue (review R13) |
| Planner–executor–verifier (T3.1–T3.3) | verification-aware DAG in `make graph` (subtasks carry `parent_task_id`+`verify_cmd`; replans on verify-fail), single-agent-default policy (`conventions/orchestration.md`), Postgres checkpoints (`GRAPH_CHECKPOINT=postgres`; the package is in the `orchestration` extra since review R18) |
| Capacity + routing (T4.1–T4.5) | node capacity probe (`agent/capacity.py`, `WORKER_TIERS=auto`), tier subjects `swarm.tasks.<role>.<tier>` (backward-compatible default), LiteLLM gateway with structural local-primary (`make litellm`, `ROUTE_API_FALLBACK` opt-in), RouteLLM proposal (`ROUTER_ENABLED=1`), hardware lineup above |
| Hardening + observability (T5.1–T5.3) | backoff ladder 1s→10m + `UNIQUE(msg_id)` + DLQ replay (`make dlq-replay SEQ=<n>`, or by task id `TASK=<id>` since review R13), OTel GenAI spans + Grafana SLA dashboard, expensive-failure circuit breaker (`reason=snowball`) |
| Evaluation + ops (T6.1–T6.4) | shadow-eval harness gates every default flip (`make shadow-eval CANDIDATE=KEY=VAL`), morning verifier audit (`make morning`), skills as MIT modules (`skills/*/skill.yaml` + LICENSE), context-management policy (`conventions/context.md`) |

Honest caveats (from the plan): Headroom saves 15–20% on coding-agent
workloads — the 60–95% headline is for JSON tool outputs; judge on the
`make sla` measured numbers. The proxy adds a hop — watch p95 latency and
bypass per-role with `HEADROOM_ENABLED=0`. Existing deployments: run
`make migrate` (migrations 002–005) and re-run `make bootstrap`
(tier consumers + backoff ladder; the stream subject widens to
`swarm.tasks.>`).

## v4.2 "Elevation+" — engines, security depth, model improvement

A strict superset of v4.1 (nothing removed): three new workstreams add a
second/third coding engine, a dynamic security lane, and an offline
model-improvement track. All are **opt-in and shadow-eval-gated**; `aider`
stays the default engine, `bandit` stays the always-on static gate.

| Workstream | What runs |
|---|---|
| Codex engine (T7.1–T7.6) | `AGENT_ENGINE=codex` runs Ornith self-hosted via `codex exec --oss --local-provider ollama -m <CODEX_MODEL>` with Codex's own sandbox off — the container is the boundary (`agent/sandbox.py`, engine-aware token parser); offline egress audit (`make codex-audit`) decides sealed-container vs. the `codex-engine` lane (`make codex-engine`); Codex as a 2nd heterogeneous reviewer (`make codex-review`, `agent/codex_review.py`); cross-engine shadow eval (`make shadow-eval-engines`) — promote only on a win; AGENTS.md ≤32 KiB cross-tool constitution (`make agents-md-check`, CI gate) |
| Claude Code / SDK (T7.7–T7.8) | Claude Opus 4.8 escalation for the hard ~5% on the **API-fallback lane only** (`agent/escalation_claude.py`, behind `ROUTE_API_FALLBACK=1`, OpenBao-leased key, never sealed); its patch re-enters the green-build gate. Enforcement patterns mirrored onto swarm machinery (`conventions/enforcement-patterns.md`) incl. a rubric grader that forces exactly one revision (`grade_rubric()` in `agent/verifier.py`). **Wired into the task flow, all off by default** (`conventions/escalation.md`): with `ROUTE_API_FALLBACK=1` a `swarm-hard` task that exhausts its repair budget goes to the escalation lane — the host-run worker `make escalation`, never a container — instead of failing, at most once; `RUBRIC_ENABLED=1` grades every green change before the push (one forced revision, then escalation or needs-human); `CODEX_REVIEW=1` adds Codex as a fourth reviewer on `swarm-hard` reviews |
| Strix security lane (T8.1–T8.5) | `usestrix/strix` dynamic pentest **augmenting** bandit: `make strix` — the Strix CLI from the locked `security` group, with its pinned sandbox image (`STRIX_IMAGE`); advisory CI workflow (`.forgejo/workflows/security.yaml`, promotes to blocking after burn-in), validated findings → `lessons(tag='strix')` + needs-human issues (`scripts/strix_findings.py`), scope guardrail (`conventions/security-scope.md`, in-org repos only) |
| Antidoom offline (T9.1–T9.5) | FTPO/LoRA anti-doom-loop adapter for local Ornith 9B/35B, **off the critical path** on a GPU host (`deploy/antidoom/`); doom-loop baseline probe (`make doomloop`, `scripts/doomloop_probe.py`) correlated with `reason=snowball`; promote the merged (MIT-derivative) checkpoint only on a measured doom-loop + tokens/PR drop with no green-rate regression |

Placement rule that governs the two CLIs: the sealed agent container is
egress-free (Hard Rule 1), so **Claude Code/SDK can never run inside it**
(Claude-model-only + Anthropic egress → API-fallback lane only). **Codex
runs Ornith locally** and may be sealed *iff* `make codex-audit` proves it
egress-free; otherwise it runs on the `codex-engine` lane — decided by the
audit spike, never silently. Audit PASS → `make codex-engine` (sealed:
`swarm-internal` only, the default since review R16); audit FAIL →
`CODEX_EGRESS=1 make codex-engine` (controlled egress; commands the model
runs can reach the internet, since Codex's own sandbox is off there). New external deps (`strix-agent`,
`claude-agent-sdk`, the `codex` binary, `antidoom`) are all optional and
guarded — the build stays green when they're absent.

Since v4.2.0 they follow the lean toolchain: `claude-agent-sdk` is the extra
`escalation` and `strix-agent` the dependency group `security`, both pinned
in `uv.lock` (`requirements-escalation.txt` and `requirements-security.txt`
are generated by `make lock`) and neither is in any image; the Codex lane
image builds from the lock with `@openai/codex` pinned; `make strix-scan`
runs Strix from the locked group; `make codex-review` fails closed. The
runtime checks of v4.2 — the Codex lane image, `make codex-audit`,
`make strix-scan`, one real escalation run (skipped unless
`ROUTE_API_FALLBACK=1`) — are steps of `make verify-integration`.
`make escalation` starts the host-run escalation lane. Antidoom stays
its own offline target on a separate GPU host.

## Tier B (production: k3s + Istio ambient)

Same repo, same contracts, same code. `deploy/k8s/install.sh` brings up
k3s (no Traefik) + Istio ambient (mind `global.platform=k3s`), the platform
services via Helm (JetStream `Replicas: 3`), default-deny egress (public names
included), gVisor `RuntimeClass` for skills, the OpenBao injector for secrets, and vLLM for
inference. `SINGLE_NODE=1` makes it fit one machine, `scripts/k8s_node.sh up`
gives a node in a container, `scripts/k8s_task.sh` takes one task through both
with a scripted model. What has run and what has not: [runbook, §14](RUNBOOK.md#14-kubernetes-tier-b).

## Qualification gates (pass before unattended overnight runs)

1. **Spine** — 100 synthetic tasks (`scripts/inject_task.py --count 100`),
   then `scripts/qualify_stage1.py`: zero dual-write losses, zero
   duplicate claims; one clean `feature/*` → `integration` cycle.
2. **Boundary** — `skills/run_skill.sh hello --prove-isolation` shows no
   network/host FS from the sandbox; a deliberate AGPL dep is blocked in CI.
3. **Scale** — p95 task-pickup latency flat from 4 → 16 agents on vLLM.
4. **Autonomy** — full traceability, Valkey budgets enforced, DLQ→human
   triage path works. SLAs (tuning signals): ≥70% of tasks done in 24h,
   average message latency < 10 min.

**Pause autonomy if:** a task fails for a non-transient reason (a `needs-human` issue from `make dlq`), an agent
busts its budget more than once a night, or an `integration` merge is one
a human would reject. Fix the rule/guardrail/skill — not the code.

## Notes on deviations from the runbook

- `postgres:16` → **`pgvector/pgvector:pg16`** (the schema needs
  `CREATE EXTENSION vector`).
- The relay is plain Node 22 + TypeScript (`nats` + `pg`), matching the
  runbook's relay code; adopt NestJS if you grow service structure.
- Generated protobuf code is **checked in** (`agent/gen/`) so a fresh
  clone runs without `buf`; regenerate with `make gen` (or `buf generate`).
- Tier A JetStream defaults to `REPLICAS=1` (single node); use
  `REPLICAS=3` on Tier B.
