# Lane B of the PHC-fit round: prompt packs and hosted engines
# (docs/PACKS.md, docs/HOSTED_ENGINES.md). Included by the last line of the Makefile.
.PHONY: lane-b-check pack-check pack pack-continue pack-status pack-write

# What is typed reaches the script as it is: make expands nothing in it. Not as variables of
# the target: `override export` there stops GNU Make 3.81, the one a Mac has, in every target.
ifneq ($(filter pack-check pack pack-continue pack-status pack-write,$(MAKECMDGOALS)),)
# PACK and ENGINE have defaults of other targets in the Makefile: only what is typed counts
PACK_GIVEN := $(if $(filter command environment,$(origin PACK)),$(value PACK))
ENGINE_GIVEN := $(if $(filter command environment,$(origin ENGINE)),$(value ENGINE))
override FILE := $(value FILE)
override REPO := $(value REPO)
override FROM := $(value FROM)
override TO := $(value TO)
override MODEL := $(value MODEL)
override SPEC := $(value SPEC)
override OUT := $(value OUT)
export FILE REPO FROM TO MODEL ANYWAY PACK_GIVEN ENGINE_GIVEN SPEC OUT
endif

lane-b-check: ## decide every row of lane B's charter from artifacts (READY, OWNER <n> or OPEN <n>)
	@./scripts/lane_b_check.sh

pack-check: ## read prompt packs without running them: FILE=<pack or directory> [REPO=<checkout> their IDs are looked up in]
	@./scripts/pack.sh check

pack: ## run a prompt pack, one pull request after the other: FILE=<pack or directory> [FROM=] [TO=] [ENGINE=] [MODEL=] [REPO=]
	@./scripts/pack.sh start

pack-continue: ## past the STOP gate, the red prompt or the TO= of a pack: PACK=<name>
	@./scripts/pack.sh continue

pack-status: ## where every pack stands [PACK=<name>]
	@./scripts/pack.sh status

# `make down` takes the containers of the full compose file; the runner is in a file of its own
down: pack-runner-gone
.PHONY: pack-runner-gone
pack-runner-gone:
	-@./scripts/pack.sh runner-gone

pack-write: ## draft a pack from a plan, checked, never started: SPEC=<plan or brief> [REPO=<checkout>] [OUT=<file or directory>] [ENGINE=]
	@./scripts/pack.sh write
