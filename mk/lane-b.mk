# Lane B of the PHC-fit round: prompt packs and hosted engines
# (docs/PACKS.md, docs/HOSTED_ENGINES.md). Included by the last line of the Makefile.
.PHONY: lane-b-check pack-check pack pack-continue pack-status pack-write pack-import
.PHONY: litellm-routes litellm-smoke api-tier api-tier-stop

# What is typed reaches the script as it is: make expands nothing in it. Not as variables of
# the target: `override export` there stops GNU Make 3.81, the one a Mac has, in every target.
ifneq ($(filter pack-check pack pack-continue pack-status pack-write pack-import engine-lane hosted-key,\
  $(MAKECMDGOALS)),)
# PACK and ENGINE have defaults of other targets in the Makefile: only what is typed counts
PACK_GIVEN := $(if $(filter command environment,$(origin PACK)),$(value PACK))
ENGINE_GIVEN := $(if $(filter command environment,$(origin ENGINE)),$(value ENGINE))
override PACK := $(PACK_GIVEN)
override ENGINE := $(ENGINE_GIVEN)
override ANYWAY := $(value ANYWAY)
override FILE := $(value FILE)
override REPO := $(if $(filter command,$(firstword $(origin REPO))),$(value REPO))
override FROM := $(value FROM)
override TO := $(value TO)
override MODEL := $(value MODEL)
override SPEC := $(value SPEC)
override OUT := $(value OUT)
override PROVIDER := $(value PROVIDER)
override STRICT := $(value STRICT)
export FILE REPO FROM TO MODEL ANYWAY PACK_GIVEN ENGINE_GIVEN SPEC OUT PROVIDER STRICT
endif

# B3: the switch, and what a gate's name means to the agents, reach the local check
# (gate-checker) only when one of them is set. Only that is asked here: compose reads the
# values itself
NAMED_GATES_SET := $(strip $(foreach name,SWARM_ACCEPTANCE SWARM_CHECKS_PROFILE \
  QUALITY_FAST_CHECK QUALITY_CHECKS,$(if $(filter environment command,$(origin $(name))),$(name),$(if \
  $(shell ./scripts/dotenv_value.sh $(name)),$(name)))))
ifneq ($(NAMED_GATES_SET),)
COMPOSE += -f deploy/compose.acceptance.yaml
endif

lane-b-check: ## decide every row of lane B's charter from artifacts (READY, OWNER <n> or OPEN <n>)
	@./scripts/lane_b_check.sh

pack-check: ## read prompt packs without running them: FILE=<pack or directory> [REPO=<checkout> their IDs are looked up in] [STRICT=1]
	@./scripts/pack.sh check

pack: ## run a prompt pack, one pull request after the other: FILE=<pack or directory> [FROM=] [TO=] [ENGINE=] [MODEL=] [REPO=] [STRICT=1]
	@./scripts/pack.sh start

pack-continue: ## past the STOP gate, the red prompt or the TO= of a pack: PACK=<name>
	@./scripts/pack.sh continue

pack-status: ## where every pack stands [PACK=<name>]
	@./scripts/pack.sh status

# `make down` takes the containers of the full compose file; the runner is in a file of its own
ifeq ($(FOR_CLOUD),)
down: pack-runner-gone
endif
.PHONY: pack-runner-gone
pack-runner-gone:
	-@./scripts/pack.sh runner-gone

pack-write: ## draft a pack from a plan, checked, never started: SPEC=<plan or brief> [REPO=<checkout>] [OUT=<file or directory>] [ENGINE=]
	@./scripts/pack.sh write

pack-import: ## a Markdown pack from a PDF, written beside it, to be compared with its pages: FILE=<pdf or directory> [OUT=<file or directory>]
	@./scripts/pack.sh import

# --- the model gateway's hosted routes (row B6; deploy/litellm/routes.toml) ----------------
litellm-routes: ## model gateway with the hosted routes you turned on: a key in OpenBao and HOSTED_ROUTE_CAPS=<route>=<US dollars>
	@./scripts/litellm_routes.sh

litellm-smoke: ## is the running gateway local-only, closed without its key, and does the local model answer?
	@./scripts/gateway_smoke.sh

api-tier: ## agents for the tasks labelled tier:api, on the gateway's hosted routes
	@./scripts/api_tier.sh start

api-tier-stop: ## end them; their tasks wait
	@./scripts/api_tier.sh stop

# --- hosted engines (row B5; docs/HOSTED_ENGINES.md) --------------------------------------
.PHONY: engine-lane hosted-key
# a pass on the host sees deploy/.env's engine for swarm-hard issues, as the containers do
ingest: export SWARM_HARD_ENGINE ?= $(shell ./scripts/dotenv_value.sh SWARM_HARD_ENGINE)

engine-lane: ## run a hosted engine on the tasks that ask for it, on this machine, until stopped: ENGINE=claude|codex [REPO=] (off until HOSTED_ENGINES names it)
	@ENGINE="$$ENGINE_GIVEN" ./scripts/engine_lane.sh

hosted-key: ## store a provider's API key in OpenBao, from FILE=<file> or typed and not shown: PROVIDER=anthropic|openai|…
	@./scripts/hosted_key.sh
