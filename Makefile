# Overnight Agent Swarm v4.0 — Tier A developer entry points.
# `make quickstart` = up + bootstrap.

# `make cloud-model up|status|down` (docs/CLOUD.md): up, status and down are words of that
# command then. The targets of those names do not exist for it, so that none can run
FOR_CLOUD := $(filter cloud-model,$(MAKECMDGOALS))

# Podman where both are installed; RUNTIME=docker, on the line or in the shell, is the other
ifeq ($(RUNTIME),)
RUNTIME := $(shell command -v podman || command -v docker)
endif
# `python` of the developer's targets is the one `uv sync` made, unless a venv of your own is active
ifeq ($(VIRTUAL_ENV)$(filter-out base,$(CONDA_DEFAULT_ENV)),)
ifneq ($(wildcard .venv/bin/python),)
export PATH := $(CURDIR)/.venv/bin:$(PATH)
endif
endif
COMPOSE := $(RUNTIME) compose -f deploy/compose.yaml
COMPOSE_LITE := $(RUNTIME) compose -f deploy/compose.lite.yaml
# HOSTPORTS=1 (review R5): also attach the port-publishing spine services to
# the non-internal `swarm-host` network — for runtimes that do not forward
# ports of internal-only containers (rootful Podman, Docker). Agents and the
# relay never join it. scripts/lite_smoke_modes.sh tells you whether this
# host needs it. Published ports bind to SWARM_BIND_ADDR (default 127.0.0.1).
# `make start` writes the answer into deploy/.env, so that every later command
# keeps the network the spine is on.
HOSTPORTS ?= $(shell ./scripts/dotenv_value.sh HOSTPORTS)
ifeq ($(HOSTPORTS),1)
COMPOSE += -f deploy/compose.hostports.yaml
COMPOSE_LITE += -f deploy/compose.hostports.lite.yaml
HOSTPORTS_NET := ./scripts/hostports_network.sh
else
HOSTPORTS_NET := @true
endif
# R19: the compose agents get a pids / memory limit only when one is set —
# on the make command line, in the environment, or in deploy/.env (which
# compose reads as well; scripts/dotenv_value.sh reads it here)
AGENT_PIDS_LIMIT ?= $(shell ./scripts/dotenv_value.sh AGENT_PIDS_LIMIT)
AGENT_MEM_LIMIT ?= $(shell ./scripts/dotenv_value.sh AGENT_MEM_LIMIT)
ifneq ($(AGENT_PIDS_LIMIT),)
COMPOSE += -f deploy/compose.agent-pids-limit.yaml
endif
ifneq ($(AGENT_MEM_LIMIT),)
COMPOSE += -f deploy/compose.agent-mem-limit.yaml
endif
# F3: where the model server runs (container | container-nvidia | host), the
# context window it loads a model with (OLLAMA_CONTEXT_LENGTH), whether the agents
# name that window too (MODEL_ONE_WINDOW) and what a machine
# behind a proxy hands to image builds and model pulls — each on the make command
# line, in the environment or in deploy/.env; scripts/runtime_inputs.sh says what
# they mean. Unset, every command is what it was. Before AGENT_IMAGE's override,
# which takes the agents' build away again.
MODEL_SERVER ?= $(shell ./scripts/dotenv_value.sh MODEL_SERVER)
OLLAMA_CONTEXT_LENGTH ?= $(shell ./scripts/dotenv_value.sh OLLAMA_CONTEXT_LENGTH)
MODEL_ONE_WINDOW ?= $(shell ./scripts/dotenv_value.sh MODEL_ONE_WINDOW)
FETCH_PROXY ?= $(shell ./scripts/dotenv_value.sh FETCH_PROXY)
FETCH_CA ?= $(shell ./scripts/dotenv_value.sh FETCH_CA)
FETCH_NETWORK ?= $(shell ./scripts/dotenv_value.sh FETCH_NETWORK)
ifneq ($(MODEL_SERVER)$(OLLAMA_CONTEXT_LENGTH)$(FETCH_PROXY)$(FETCH_CA)$(FETCH_NETWORK),)
RUNTIME_INPUTS = $(shell MODEL_SERVER='$(MODEL_SERVER)' \
  OLLAMA_CONTEXT_LENGTH='$(OLLAMA_CONTEXT_LENGTH)' MODEL_ONE_WINDOW='$(MODEL_ONE_WINDOW)' FETCH_PROXY='$(FETCH_PROXY)' \
  FETCH_CA='$(FETCH_CA)' FETCH_NETWORK='$(FETCH_NETWORK)' \
  ./scripts/runtime_inputs.sh $(1) || echo refused-by-runtime_inputs.sh)
BUILD_INPUTS := $(call RUNTIME_INPUTS,build)
COMPOSE += $(call RUNTIME_INPUTS,compose)
endif
# Q8: the agents run a target image (make target-image) when AGENT_IMAGE is set
AGENT_IMAGE ?= $(shell ./scripts/dotenv_value.sh AGENT_IMAGE)
ifneq ($(AGENT_IMAGE),)
COMPOSE += -f deploy/compose.agent-image.yaml
endif

.PHONY: openbao-keys help doctor start add-repo task status results stop quickstart up down bootstrap swarm forgejo chat vllm qdrant \
        observability openobserve headroom litellm strix codex-engine \
        relay relay-cdc agent graph crew verify-diff codex-review \
        codex-audit agents-md-check escalation ingest inject qualify dlq dlq-replay \
        sla seed index-repo shadow-eval shadow-eval-engines strix-findings strix-scan \
        doomloop morning speculative test lint gate gen \
        models models-35b models-bf16 migrate logs footprint \
        verify-integration tools ingest-container lock sync torch-cpu-lock \
        ci-local hooks up-lite down-lite ollama clean disk-usage perses-migrate \
        profile-init target-image mine-pack review-eval engine-image engines eval-images \
        baseline compare compare-all finish-check finish-up \
        forgejo-provision product-check compose forgejo-gates \
        images-check images-verify images-update

# --- the user's commands (docs/USER_GUIDE.md) -------------------------------------
help: ## what there is, the seven commands of a user first
	@./scripts/help.sh

doctor: ## what this machine has, what is missing, the exact command for each; changes nothing
	@./scripts/doctor.sh

start: ## everything up from nothing; safe to repeat
	@./scripts/start.sh

# only NAME=… on the command line: WSL sets it in the environment to the host's name
ifneq ($(origin NAME),command line)
unexport NAME
endif
add-repo: ## a copy of a repository for the swarm: SRC=<a checkout, or an address> [NAME=]; each further one is served beside it
	@./scripts/add_repo.sh

# the user's own words: make expands nothing in them
override TITLE := $(value TITLE)
export TITLE
task: ## give the swarm a task: TITLE="…" [BODY=<file>] [ROLE=backend] [LABELS="…"]
	@./scripts/task.sh

ifeq ($(FOR_CLOUD),)
status: ## tasks, pull requests, what needs a human [TASK=<id>]
	@./scripts/status.sh
endif

results: ## the merged work, as the branch swarm-integration in your own checkout
	@./scripts/results.sh

stop: ## everything down, the data kept
	@./scripts/stop.sh

# --- everything else ----------------------------------------------------------------
quickstart: up bootstrap ## start infra and bootstrap everything

ifeq ($(FOR_CLOUD),)
openbao-keys: # each reader of the secret store has a token of its own (A5b)
	@[ ! -x scripts/openbao_access.sh ] || ./scripts/openbao_access.sh keys
	@chmod a+r db/schema.sql deploy/model_forward.py 2> /dev/null || true # a checkout made under umask 077: containers read these two

up: openbao-keys ## start the Tier A spine (nats, postgres, apicurio, valkey, seaweedfs, openbao, ollama); HOSTPORTS=1 for host-reachable ports
	$(HOSTPORTS_NET)
	$(COMPOSE) up -d

down:
	$(COMPOSE) down
endif

up-lite: openbao-keys ## lite spine: nats, postgres+pgvector, valkey, openbao (no apicurio/seaweedfs/ollama); HOSTPORTS=1 for host-reachable ports
	$(HOSTPORTS_NET)
	$(COMPOSE_LITE) up -d

down-lite: ## stop the lite spine (and the add-ons started on it: ollama, forgejo); keeps volumes
	$(COMPOSE_LITE) down --remove-orphans

ollama: ## start only the ollama service of the full compose file (lite path); MODEL_SERVER=container|container-nvidia|host
	$(COMPOSE) up -d ollama

clean: ## system prune + remove dangling volumes (keeps the swarm's own data volumes)
	./scripts/clean.sh

disk-usage: ## container disk usage (images, containers, volumes, build cache)
	$(RUNTIME) system df

bootstrap: ## schema + JetStream streams/consumers + dev secrets + Apicurio schemas
	./scripts/bootstrap.sh

swarm: ## start the containerized relay + all four role agents
	$(COMPOSE) --profile swarm up -d --build

forgejo-provision: ## make the local Forgejo ready for the swarm (F4): installed, admin, swarm/sandbox-repo, bot and its token in OpenBao, branch protection; idempotent
	./scripts/forgejo_provision.sh

compose: ## compose with this machine's settings: ARGS="--profile '*' ps"
	@$(COMPOSE) $(ARGS)

forgejo-gates: ## the local check of pull requests (P2): runner, checker, sandbox and the rule on `integration` for the active repository; SWARM_LOCAL_CI=0 takes them away; idempotent
	./scripts/forgejo_gates.sh

forgejo: ## self-hosted git + Actions (GPLv3, isolated service)
	$(COMPOSE) --profile forgejo up -d forgejo

chat: ## Telegram/Slack/Discord ingress (CHAT_SOURCES, TELEGRAM_ALLOWED_CHATS in deploy/.env)
	$(COMPOSE) --profile chat up -d --build

vllm: ## Tier-A vLLM (inference upgrade past ~5 concurrent agents; GPU)
	$(COMPOSE) --profile vllm up -d

qdrant: ## optional vector-store upgrade (then VECTOR_BACKEND=qdrant)
	$(COMPOSE) --profile qdrant up -d

observability: ## OpenSearch logs · Jaeger traces · Prometheus + Perses dashboards · Langfuse LLM traces
	$(COMPOSE) --profile observability up -d

PERSES_URL ?= http://localhost:8090
perses-migrate: ## convert grafana-sla.json with percli against the compose Perses (refinement aid)
	percli login $(PERSES_URL)
	percli migrate -f deploy/observability/grafana-sla.json --online -o json

openobserve: ## optional single-binary observability swap
	$(COMPOSE) --profile openobserve up -d

headroom: ## token-compression proxy sidecar (v4.1; seed assets first)
	$(COMPOSE) --profile headroom up -d --build

litellm: ## model gateway: local primary, opt-in API fallback (v4.1)
	@LITELLM_MASTER_KEY="$$(./scripts/gateway_key.sh)" && export LITELLM_MASTER_KEY && \
	  $(COMPOSE) --profile litellm up -d

strix: ## Strix security lane (v4.2; augments bandit, opt-in): the Strix CLI from the locked `security` group — STRIX_SCAN_MODE, STRIX_TARGET
	./scripts/strix_quick_scan.sh

codex-engine: ## Codex engine lane (v4.2 T7.3; R16): sealed on swarm-internal; CODEX_EGRESS=1 adds controlled egress (audit FAIL)
	$(COMPOSE) $(if $(filter 1,$(CODEX_EGRESS)),-f deploy/compose.codex-egress.yaml) --profile codex up -d --build

ENGINE ?= mini
# Q16 (C33): the engine image carries the agent code of its base, so swarm-agent:dev is
# rebuilt from the tree (the layer cache keeps it cheap); a target image (AGENT_IMAGE) as built
AGENT_BASE_BUILD = $(if $(AGENT_IMAGE),,$(RUNTIME) build -f deploy/Containerfile.agent -t swarm-agent:dev .$(if $(BUILD_INPUTS), $(BUILD_INPUTS)))
engine-image: ## build the sealed engine image (Q12): ENGINE=mini on AGENT_IMAGE (default swarm-agent:dev, rebuilt from the tree); openhands is not evaluable
	$(AGENT_BASE_BUILD)
	$(RUNTIME) build -f deploy/Containerfile.engine --build-arg ENGINE=$(ENGINE) \
	  --build-arg AGENT_IMAGE=$(or $(AGENT_IMAGE),swarm-agent:dev) -t swarm-engine-$(ENGINE):dev . $(BUILD_INPUTS)

eval-images: ## the images comparisons 7a and 7b run in (Codex's, mini-swe-agent's), on the pack's target image: AGENT_IMAGE=<it>, by default deploy/.env's
	AGENT_IMAGE="$(AGENT_IMAGE)" ./scripts/eval_images.sh

engines: ## run the sealed mini-swe-agent worker (Q12): the `engines` profile, swarm-internal only (on AGENT_IMAGE, default swarm-agent:dev rebuilt from the tree)
	$(AGENT_BASE_BUILD)
	$(COMPOSE) --profile engines up -d --build mini-engine

relay: ## run the outbox relay on the host (needs node 22: cd relay && npm install)
	cd relay && npm start

relay-cdc: ## CDC relay option: tail logical replication instead of polling
	cd relay && npm run start:cdc

# an agent on the host names the window under the same switch as one in a container
ONE_WINDOW = OLLAMA_CONTEXT_LENGTH='$(if $(filter 1,$(MODEL_ONE_WINDOW)),$(OLLAMA_CONTEXT_LENGTH))'
agent: ## run one agent worker on the host (AGENT_ROLE=backend|frontend|review|triage)
	AIDER_SHOW_MODEL_WARNINGS=false $(ONE_WINDOW) AGENT_ROLE=$(or $(ROLE),backend) python -m agent.agent_worker

graph: ## LangGraph orchestration option (HIL=1 to pause before work)
	$(ONE_WINDOW) AGENT_ROLE=$(or $(ROLE),backend) python -m agent.orchestrator_langgraph

crew: ## CrewAI role-modeling option (declarative planning crew)
	python -m agent.crew_roles "$(or $(TITLE),demo: add a /healthz endpoint)"

ingest: ## one issue-sync pass (Forgejo swarm-ready issues -> tasks)
	python -m ingest.forgejo_issue_sync

ingest-container: ## build the ingest image (headroom-ai inside) and run one issue sync in it
	$(COMPOSE) --profile chat build chat-ingress
	$(COMPOSE) --profile chat run --rm chat-ingress python -m ingest.forgejo_issue_sync

tools: ## isolated CLI tools: headroom (learn loop), pinned by uv.lock — never installed into the agent env
	uv tool install --constraints requirements-headroom-proxy.txt headroom-ai==0.31.0

inject: ## inject a synthetic task through the outbox
	python scripts/inject_task.py --role backend --title "synthetic task"

qualify: ## stage-1 qualification checks (after: inject_task.py --count 100)
	python scripts/qualify_stage1.py

dlq: ## triage pass: drain SWARM_DLQ, then one needs-human issue per failed task (Stage 4; R13)
	python scripts/dlq_triage.py

dlq-replay: ## re-inject a fixed task: by stream sequence (SEQ=<n>) or by task id (TASK=<id>)
	python scripts/dlq_triage.py $(if $(TASK),--replay-task $(TASK),--replay $(SEQ))

sla: ## operational SLA report (completion, latency, green rate, headroom savings)
	python scripts/sla_report.py

seed: ## seed vector memory from knowledge/ (Appendix C packs)
	python scripts/seed_knowledge.py

index-repo: ## RAG-index a repo's files + signatures (REPO=/path)
	python scripts/seed_knowledge.py --index-repo $(or $(REPO),.)

shadow-eval: ## compare a candidate config vs default on the golden pack
	python scripts/shadow_eval.py $(foreach kv,$(CANDIDATE),--candidate $(kv))

shadow-eval-engines: ## cross-engine eval: aider (default) vs codex (v4.2 T7.6)
	env AGENT_ENGINE=aider python scripts/shadow_eval.py --single engine-aider
	env AGENT_ENGINE=codex python scripts/shadow_eval.py --single engine-codex
	python scripts/shadow_eval.py --report eval/engine-aider.json eval/engine-codex.json

morning: ## Morning Operator Routine: dlq + sla + verifier audit + learn
	./scripts/morning_routine.sh

speculative: ## multi-candidate patch fan-out for a swarm-hard task (TASK=<id>)
	python scripts/speculative_patch.py $(TASK)

verify-diff: ## independent verifier over a diff+spec (DIFF=<f> SPEC=<f>)
	python -m agent.verifier --diff $(DIFF) --spec $(SPEC)

codex-review: ## Codex as a 2nd independent reviewer over a diff (v4.2 T7.4)
	python -m agent.codex_review --base $(or $(BASE),integration)

codex-audit: ## Codex offline egress audit — sealed vs lane (v4.2 T7.1)
	./scripts/codex_egress_audit.sh

agents-md-check: ## AGENTS.md <= 32 KiB cross-tool constitution (v4.2 T7.5)
	python .forgejo/scripts/agents_md_gate.py

escalation: ## escalation lane (v4.2 T7.7; R11): HOST-RUN worker for swarm-hard tasks handed off after repair — needs ROUTE_API_FALLBACK=1 and the Claude key in OpenBao; never in a container or an image
	./scripts/escalation_lane.sh

strix-scan: ## same lane as `make strix` (one script): a quick scan of this repo; needs Docker + the model gateway
	./scripts/strix_quick_scan.sh

strix-findings: ## route a Strix JSON report -> lessons + issues (REPORT=<f>)
	python scripts/strix_findings.py --report $(REPORT)

doomloop: ## measure Ornith doom-loop + snowball rate (v4.2 T9.2)
	python scripts/doomloop_probe.py --snowball-rate

migrate: ## apply db/migrations/*.sql in order (idempotent; optional/ is applied by hand)
	for f in db/migrations/*.sql; do \
	  $(RUNTIME) exec -i $$($(RUNTIME) ps -qf name=postgres | head -1) \
	    psql -v ON_ERROR_STOP=1 -U postgres -d swarm < $$f || exit 1; done

EMBED_MODEL ?= all-minilm
REVIEW_MODEL ?=
MODELS_HERE = $(shell [ ! -x scripts/models.sh ] || ./scripts/models.sh tags)
models: ## the models that are known, against this machine (docs/MODELS.md); pulls the one in use, the embedding model (EMBED_MODEL) and, with REVIEW_MODEL=<tag>, a second model for the reviewers (Q11) into the model server (MODEL_SERVER)
	@[ ! -x scripts/models.sh ] || ./scripts/models.sh list || true
	$(if $(MODELS_HERE),$(foreach tag,$(MODELS_HERE),./scripts/model_server.sh ollama pull $(tag) &&) true)
	$(if $(MODELS_HERE),@: )./scripts/model_server.sh ollama pull maxwell1500/ornith-9b:Q4_K_M
	./scripts/model_server.sh ollama pull $(EMBED_MODEL)
	$(if $(REVIEW_MODEL),./scripts/model_server.sh ollama pull $(REVIEW_MODEL))
	@./scripts/images.sh models

images-check: ## every image the tree names is in deploy/images.lock, by digest, and none floats (offline)
	./scripts/images.sh check

images-verify: ## the images and models on this machine are the recorded ones (deploy/images.lock, deploy/models.lock)
	./scripts/images.sh verify

images-update: ## ask the registries again and rewrite the locks and every reference; IMAGE=<name:tag in the lock> TO=<tag> moves one image
	./scripts/images.sh update $(IMAGE) $(TO)

models-35b: ## 35B MoE Q4 for 24GB+ nodes (both architect and editor roles)
	./scripts/model_server.sh ollama pull maxwell1500/ornith-35b:Q4_K_M

models-bf16: ## 9B bf16 for 48-80GB nodes (T4.5 lineup; higher fidelity)
	./scripts/model_server.sh ollama pull ornith:9b-bf16

test:
	pytest -q

lint:
	ruff check .

ci-local: ## the gates of .forgejo/workflows/ci.yaml, same commands (license gate deferred without syft)
	./scripts/ci_local.sh

hooks: ## install the developer pre-commit hooks (ruff, ruff-format, uv-lock, hygiene)
	uv run --no-sync pre-commit install

gate: ## license gate zones C (fail-closed) + B (denylist), Zone A table (needs syft)
	python .forgejo/scripts/license_gate.py --zone C
	python .forgejo/scripts/license_gate.py --zone B
	python .forgejo/scripts/license_gate.py --zone A

profile-init: ## propose a checks profile (.swarm/checks.toml) for TARGET=<checkout> from its manifests and print it (Q5)
	@test -n "$(TARGET)" || { echo "usage: make profile-init TARGET=<checkout>" >&2; exit 2; }
	python scripts/profile_init.py $(TARGET)

target-image: ## build a target image for TARGET=<checkout>: the agent image + the profile's [toolchain] (node, python) + a dependency cache per lockfile (Q8); TARGET_IMAGE=<tag>
	@test -n "$(TARGET)" || { echo "usage: make target-image TARGET=<checkout> [TARGET_IMAGE=<tag>]" >&2; exit 2; }
	python scripts/target_image.py $(TARGET) $(if $(TARGET_IMAGE),--tag $(TARGET_IMAGE))

PACK ?=
MAX ?= 100
mine-pack: ## mine a task pack with held-out tests from TARGET=<checkout>'s history into eval/packs/PACK (Q9, Q16; a rerun replaces it); run where the target's dependencies are installed (a target image, or its own virtualenv)
	@test -n "$(TARGET)" -a -n "$(PACK)" || { echo "usage: make mine-pack TARGET=<checkout> PACK=<name> [MAX=100]" >&2; exit 2; }
	python scripts/mine_pack.py $(TARGET) --pack $(PACK) --max $(MAX)

baseline: ## Q13 (owner's host): record the environment and run PACK=<name>|smoke under today's defaults; RUNS=3 [MIRROR=<checkout>]
	@test -n "$(PACK)" || { echo "usage: make baseline PACK=<name>|smoke [RUNS=3]" >&2; exit 2; }
	python scripts/evaluate.py baseline --pack $(PACK) --runs $(RUNS) $(if $(MIRROR),--mirror $(MIRROR))

compare: ## Q13: one paired comparison — PACK=<name> A="K=V,…" B="K=V,…" [NAME=] [RUNS=3]; report in eval/reports, a row in eval/reports/DECISIONS.md
	@test -n "$(PACK)" -a -n "$(B)" || { echo 'usage: make compare PACK=<name> [A="K=V,..."] B="K=V,..."' >&2; exit 2; }
	python scripts/evaluate.py compare --pack $(PACK) --a "$(A)" --b "$(B)" --runs $(RUNS) $(if $(NAME),--name $(NAME)) $(if $(MIRROR),--mirror $(MIRROR))

compare-all: ## Q13: the eleven comparisons in order, resumable, with a time estimate — PACK=<name> [RUNS=3] [DRY_RUN=1 lists them]
	@test -n "$(PACK)" || { echo "usage: make compare-all PACK=<name> [RUNS=3] [DRY_RUN=1]" >&2; exit 2; }
	python scripts/evaluate.py compare-all --pack $(PACK) --runs $(RUNS) $(if $(DRY_RUN),--dry-run) $(if $(MIRROR),--mirror $(MIRROR))

REVIEWER ?= lenses
RUNS ?= 3
review-eval: ## reviewer catch rate on eval/review (Q11): REVIEWER=lenses[,rubric][,codex] RUNS=3 [LABEL=]; REPORT="A.jsonl [B.jsonl]" prints the report
	$(if $(REPORT),python scripts/review_eval.py --report $(REPORT),python scripts/review_eval.py --reviewer $(REVIEWER) --runs $(RUNS) $(if $(LABEL),--label $(LABEL)))

gen: ## regenerate protobuf code from proto/ (needs grpcio-tools; or use buf)
	python -m grpc_tools.protoc -Iproto \
	  --python_out=agent/gen --pyi_out=agent/gen \
	  proto/swarm/v1/task.proto proto/swarm/v1/event.proto

logs:
	$(COMPOSE) logs -f --tail=100

footprint: ## wheel sizes per requirement set (+ image sizes when a runtime is up)
	./scripts/footprint_report.sh

GROUPS ?= agent dev
EXTRAS ?=

lock: ## uv lock + regenerate every requirements*.txt from uv.lock (idempotent)
	./scripts/lock_export.sh

sync: ## the source's new commits into the swarm's copy [REPO=<name>]; for its developers: uv sync --frozen GROUPS="agent dev" EXTRAS="embeddings" (never agent + ingest)
	$(if $(call sync-skips,python),,uv sync --frozen $(foreach g,$(GROUPS),--group $(g)) $(foreach e,$(EXTRAS),--extra $(e)))
	$(if $(call sync-skips,source),,$(SYNC_SOURCE))

torch-cpu-lock: ## enable CPU torch wheels for the torch extras and re-lock (needs download.pytorch.org)
	./scripts/torch_cpu_lock.sh

finish-check: ## finish loop: decide every row of docs/loop/FINISH.md from artifacts; last line FINISH-CHECK: COMPLETE | OWNER <n> | OPEN <n>
	@./scripts/finish_check.sh

product-check: ## product round: decide every row of docs/loop/PRODUCT.md from artifacts; last line PRODUCT-CHECK: READY | OWNER <n> | OPEN <n>
	@./scripts/product_check.sh

finish-up: ## finish loop: a whole machine from nothing: container daemon, syft and percli, images, spine, Forgejo, models; safe to repeat
	@./scripts/finish_up.sh

# Every check that needs a runtime host (Podman, GPU, the running spine).
# Tasks that cannot prove their acceptance in a dev session append their
# exact command here; deferred is not skipped — this target must pass on
# the owner's runtime host. Each step runs through scripts/vi_step.sh (one
# failure never hides the rest); scripts/vi_summary.sh fails at the end.
VI := ./scripts/vi_step.sh
verify-integration: ## run every deferred integration check (runtime host)
	@$(VI) --reset
	@$(VI) "L0.1 footprint (wheels + images + disk + SLA latency)" $(MAKE) --no-print-directory footprint
	@$(VI) "L0.2/L0.4/L1.4/R1 images build within size targets" ./scripts/image_sizes.sh
	@$(VI) "R1 Headroom proxy image starts: /health 200" ./scripts/headroom_image_smoke.sh
	@$(VI) "L1.1 CPU-only torch for the torch extras" $(MAKE) --no-print-directory torch-cpu-lock
	@$(VI) "L1.2/L3.1/R2 license gate zone C (publisher metadata + syft over code and the npm lock, fail-closed)" uv run --no-sync python .forgejo/scripts/license_gate.py --zone C
	@$(VI) "L3.1/R2 license gate zone B (publisher metadata + syft over the repository, denylist)" uv run --no-sync python .forgejo/scripts/license_gate.py --zone B
	@$(VI) "L1.5/R5 lite spine: host reaches the ports, spine has no egress (HOSTPORTS=1 only if needed), one task reaches done" ./scripts/lite_smoke_modes.sh
	@$(VI) "L2.2+ real-Postgres tests (hybrid retrieval SQL) on the spine" env REQUIRE_POSTGRES=1 uv run --no-sync pytest -q
	@$(VI) "R12 queue on a throwaway nats:2.12: long task delivered once, killed holder taken over, transient failure retried, five failures in SWARM_DLQ; R20 a stalled holder that lost its claim leaves no outcome; R13 a terminated task is not in SWARM_DLQ and is triaged" ./scripts/r12_queue_scenarios.sh
	@$(VI) "L2.3 fastembed option embeds: embed('hello') is a 384-vector" env EMBEDDING_BACKEND=fastembed EMBEDDING_MODEL=BAAI/bge-small-en-v1.5 uv run --frozen --group agent --extra embeddings python -c "from agent.lessons import embed; v = embed('hello'); assert v is not None and len(v) == 384, v; print('384-dim ok')"
	@$(VI) "R4 api embedder against the spine's Ollama: embed('hello') is a 384-vector" env EMBEDDING_BACKEND=api EMBEDDING_API_BASE=$${OLLAMA_API_BASE:-http://localhost:11434}/v1 EMBEDDING_MODEL=$(EMBED_MODEL) uv run --no-sync python -c "from agent.lessons import embed; v = embed('hello'); assert v is not None and len(v) == 384, v; print('384-dim ok')"
	@$(VI) "L2.3/L3.3/R4 shadow-eval, full ten-task golden pack per embedder: api default and fastembed first-pass green rate >= the v4.1 baseline" ./scripts/embeddings_shadow.sh
	@$(VI) "L3.2 observability: gauges scraped, task span in Jaeger, Perses dashboard" ./scripts/observability_smoke.sh
	@$(VI) "L3.2 percli lint of the Perses dashboard (needs percli)" percli lint -f deploy/observability/perses-sla.json
	@$(VI) "R13 triage on the running spine: a task with verify_cmd false ends failed with a reason, its MSG_TERMINATED advisory is published, make dlq opens a needs-human issue for it" uv run --no-sync python scripts/r13_triage_smoke.py
	@$(VI) "R7 v4.2 Codex lane image builds (the build itself runs codex --version)" $(RUNTIME) build -f deploy/Containerfile.codex -t swarm-codex:dev . $(BUILD_INPUTS)
	@$(VI) "R7 v4.2 Codex offline-egress audit (the lane image on the internal network; needs the spine's Ollama with a model)" ./scripts/codex_egress_audit.sh
	@$(VI) "R7 v4.2 Strix quick scan from the locked security group (needs Docker + the model gateway)" ./scripts/strix_quick_scan.sh
	@$(VI) "R15 the escalation lane's sealed gate: a patch whose test opens a socket and looks for a host process is red (container mode; builds swarm-agent:dev when absent)" ./scripts/escalation_lane.sh --sealed-check
	@$(VI) "R11/R15 v4.2 real escalation run, the gate sealed in a container: staged hand-off -> lane -> gate -> feature/* branch (SKIP unless ROUTE_API_FALLBACK=1 and the Claude key lease succeeds; needs the spine with the relay and Forgejo)" ./scripts/escalation_lane.sh --smoke
	@$(VI) "Q8 target image for the TypeScript fixture builds; a scripted task passes fast, types (tsc --noEmit) and full (node --test) inside it with --network none" ./scripts/target_image_smoke.sh
	@$(VI) "Q12 engine image for mini-swe-agent builds; inside it (--network none, read-only) the swarm's invocation completes a task against a scripted model on loopback; ENGINE=openhands refuses to build" ./scripts/engine_image_smoke.sh
	@$(VI) "Q13 the baseline on the smoke pack, one run: the environment record (capacity, ollama show, engine versions) and the smoke runner under today's defaults" $(MAKE) --no-print-directory baseline PACK=smoke RUNS=1
	@./scripts/vi_summary.sh

# every lane of the PHC-fit round keeps its targets in a file of its own
-include mk/*.mk
