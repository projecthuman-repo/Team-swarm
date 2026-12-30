# Lane B of the PHC-fit round: prompt packs and hosted engines
# (docs/PACKS.md, docs/HOSTED_ENGINES.md). Included by the last line of the Makefile.
.PHONY: lane-b-check pack-check engine-lane hosted-key

# What is typed reaches the script as it is: make expands nothing in it. Not as variables of
# the target: `override export` there stops GNU Make 3.81, the one a Mac has, in every target.
ifneq ($(filter pack-check engine-lane hosted-key,$(MAKECMDGOALS)),)
# the Makefile's own ENGINE (engine-image) is not an answer: only a typed one counts
override ENGINE := $(if $(filter file,$(origin ENGINE)),,$(value ENGINE))
override FILE := $(value FILE)
override REPO := $(value REPO)
override PROVIDER := $(value PROVIDER)
export ENGINE FILE REPO PROVIDER
endif

lane-b-check: ## decide every row of lane B's charter from artifacts (READY, OWNER <n> or OPEN <n>)
	@./scripts/lane_b_check.sh

pack-check: ## read prompt packs without running them: FILE=<pack or directory> [REPO=<checkout> their IDs are looked up in]
	@./scripts/pack.sh check

# a pass on the host sees deploy/.env's engine for swarm-hard issues, as the containers do
ingest: export SWARM_HARD_ENGINE ?= $(shell ./scripts/dotenv_value.sh SWARM_HARD_ENGINE)

engine-lane: ## run a hosted engine on the tasks that ask for it, on this machine, until stopped: ENGINE=claude|codex (off until HOSTED_ENGINES names it)
	@./scripts/engine_lane.sh

hosted-key: ## store a provider's API key in OpenBao, from FILE=<file> or typed and not shown: PROVIDER=anthropic|openai|…
	@./scripts/hosted_key.sh
