# Lane B of the PHC-fit round: prompt packs and hosted engines
# (docs/PACKS.md, docs/HOSTED_ENGINES.md). Included by the last line of the Makefile.
.PHONY: lane-b-check pack-check

# What is typed reaches the script as it is: make expands nothing in it. Not as variables of
# the target: `override export` there stops GNU Make 3.81, the one a Mac has, in every target.
ifneq ($(filter pack-check,$(MAKECMDGOALS)),)
override FILE := $(value FILE)
override REPO := $(value REPO)
export FILE REPO
endif

lane-b-check: ## decide every row of lane B's charter from artifacts (READY, OWNER <n> or OPEN <n>)
	@./scripts/lane_b_check.sh

pack-check: ## read prompt packs without running them: FILE=<pack or directory> [REPO=<checkout> their IDs are looked up in]
	@./scripts/pack.sh check
