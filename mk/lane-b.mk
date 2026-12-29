# Lane B of the PHC-fit round: prompt packs and hosted engines
# (docs/PACKS.md, docs/HOSTED_ENGINES.md). Included by the last line of the Makefile.
.PHONY: lane-b-check

lane-b-check: ## decide every row of lane B's charter from artifacts (READY, OWNER <n> or OPEN <n>)
	@./scripts/lane_b_check.sh
